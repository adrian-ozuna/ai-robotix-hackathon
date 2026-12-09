"""Command-line entry point: ``python -m reviewer <folder>``.

Spec: specs/ai-robotix-hackathon-26p.3-cli.md
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from reviewer import __version__
from reviewer.pipeline import PaperOutcome, RunOptions, run_paper
from reviewer.stages.collection import write_collection_summary
from reviewer.stages.core import STAGES


def _has_pdf_directly(folder: Path) -> bool:
    return any(p.is_file() and p.suffix.lower() == ".pdf" for p in folder.iterdir())


def _has_pdf_anywhere(folder: Path) -> bool:
    return any(
        p.suffix.lower() == ".pdf"
        and p.is_file()
        and not any(part.startswith(".") for part in p.relative_to(folder).parts)
        for p in folder.rglob("*")
    )


def find_papers(folder: Path) -> list[Path]:
    """One paper folder, or the paper folders of a collection."""
    folder = Path(folder)
    if _has_pdf_directly(folder):
        return [folder]
    subs = sorted(
        p for p in folder.iterdir()
        if p.is_dir() and not p.name.startswith(".") and _has_pdf_anywhere(p)
    )
    return subs or [folder]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reviewer",
        description="Review a paper folder, or a collection of paper folders, "
        "and write a dossier for each paper.",
    )
    parser.add_argument(
        "folder",
        type=Path,
        help="a paper folder or a folder containing paper folders",
    )
    parser.add_argument("--out", type=Path, default=Path("output"),
                        help="output folder (default: output)")
    parser.add_argument("--no-llm", action="store_true",
                        help="do not run stages that call the model (no API calls)")
    parser.add_argument("--force", action="store_true", help="rerun every stage")
    parser.add_argument("--from", dest="from_stage", choices=[s.name for s in STAGES],
                        help="rerun from this stage onward")
    parser.add_argument("--jobs", type=int, default=3, help="papers in parallel (default: 3)")
    parser.add_argument("-v", "--verbose", action="store_true", help="log progress (INFO)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _inside(path: Path, folder: Path) -> bool:
    path, folder = path.resolve(), folder.resolve()
    return path == folder or folder in path.parents


def _summary_line(o: PaperOutcome) -> str:
    counts = {k: 0 for k in ("ran", "skipped", "failed", "not_run")}
    for r in o.stages:
        counts[r.status] += 1
    stages = "/".join(str(counts[k]) for k in counts)
    status = "OK" if o.dossier_ok else "MISSING"
    return (f"{o.paper_id}: dossier {status} · stages ran/skipped/failed/not_run {stages} · "
            f"{len(o.errors)} errors · {o.seconds:.1f}s -> {o.out_dir / 'dossier.md'}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    if not args.folder.is_dir():
        parser.error(f"not a folder: {args.folder}")
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    papers = find_papers(args.folder)
    for paper in papers:
        if _inside(args.out, paper):
            parser.error(f"--out {args.out} is inside the paper folder {paper}")
    options = RunOptions(force=args.force, from_stage=args.from_stage, no_llm=args.no_llm)
    t0 = time.monotonic()
    outcomes: list[PaperOutcome] = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(run_paper, p, args.out, options) for p in papers]
        for fut in as_completed(futures):
            outcome = fut.result()
            outcomes.append(outcome)
            print(_summary_line(outcome), flush=True)
    ok = sum(o.dossier_ok for o in outcomes)
    if len(papers) >= 2:
        path, summary = write_collection_summary(
            [p.resolve().name for p in papers], args.out, use_llm=not args.no_llm)
        if summary is None:
            print(f"collection summary: FAILED (minimal file written) -> {path}")
        else:
            shared = sum(len(d.paper_ids) >= 2 for d in summary.data_sources)
            cost = summary.usage.cost_usd if summary.usage else 0.0
            print(f"collection summary: {path} · {shared} shared sources · "
                  f"{len(summary.conflicts)} conflicts · ${cost:.2f}")
    else:
        print("collection summary: skipped (single paper)")
    print(f"Done: {len(outcomes)} papers, {ok} dossiers, {time.monotonic() - t0:.1f}s")
    return 0 if ok == len(papers) else 1
