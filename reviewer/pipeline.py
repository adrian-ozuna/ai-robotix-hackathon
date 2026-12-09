"""Stage runner with saved outputs and invalidation, and the per-paper entry point.

Specs: specs/ai-robotix-hackathon-26p.1-stage-runner.md (runner)
       specs/ai-robotix-hackathon-26p.4-guaranteed-output.md (run_paper, ensure_dossier)
       specs/ai-robotix-hackathon-26p.5-run-report.md (run.json)
"""

from __future__ import annotations

import hashlib
import json
import logging
import platform
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

from pydantic import BaseModel

from reviewer import __version__
from reviewer.evidence.discover import discover
from reviewer.evidence.store import STORE_FILENAME, EvidenceStore
from reviewer.render.render import atomic_write, render_fallback, render_markdown
from reviewer.report import RunReport, StageTiming, UsageMeter, write_run_report
from reviewer.schemas import Dossier

log = logging.getLogger("reviewer")

MANIFEST = "_stages.json"
DOSSIER_JSON = "dossier.json"
DOSSIER_MD = "dossier.md"
NO_LLM_REASON = "--no-llm"

StageStatus = Literal["ran", "skipped", "failed", "not_run"]


@dataclass(frozen=True)
class Stage:
    name: str
    output: str
    version: str
    run: Callable[["StageContext"], "str | bytes | BaseModel"]
    inputs: tuple[str, ...] = ()
    uses_llm: bool = False
    tolerant: bool = False


@dataclass
class RunOptions:
    force: bool = False
    from_stage: str | None = None
    no_llm: bool = False


@dataclass
class StageResult:
    name: str
    status: StageStatus
    seconds: float = 0.0
    error: str | None = None
    reason: str = ""


@dataclass
class StageContext:
    paper_dir: Path
    out_dir: Path
    paper_id: str
    options: RunOptions
    outputs: dict[str, str] = field(default_factory=dict)   # stage name -> output file name
    available: set[str] = field(default_factory=set)
    results: list[StageResult] = field(default_factory=list)
    meter: UsageMeter = field(default_factory=UsageMeter)

    def path(self, stage: str) -> Path:
        return self.out_dir / self.outputs[stage]

    def has(self, stage: str) -> bool:
        return stage in self.available

    def load_store(self) -> EvidenceStore | None:
        if not self.has("ingest"):
            return None
        return EvidenceStore.load(self.path("ingest"))

    def load_dossier(self) -> Dossier | None:
        if not self.has("dossier"):
            return None
        return Dossier.model_validate_json(self.path("dossier").read_text(encoding="utf-8"))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def source_fingerprint(paper_dir: Path) -> str:
    """Hash of every discovered file's relative path and content."""
    inv = discover(paper_dir)
    root = Path(inv.root)
    h = hashlib.sha256()
    for f in inv.files:
        h.update(f.path.encode("utf-8") + b"\0")
        h.update(_sha256_file(root / f.path).encode("ascii") + b"\n")
    return h.hexdigest()


def _fingerprint(stage: Stage, ctx: StageContext, input_hashes: dict[str, str]) -> str:
    payload: dict = {"stage": stage.name, "version": stage.version, "inputs": input_hashes}
    if stage.name in ("fetch", "ingest"):  # both read the paper folder (spec 8en.3)
        payload["source"] = source_fingerprint(ctx.paper_dir)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _load_manifest(out_dir: Path) -> dict[str, dict]:
    try:
        data = json.loads((out_dir / MANIFEST).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001  (missing or corrupt manifest = empty)
        return {}


def _save_manifest(out_dir: Path, manifest: dict[str, dict]) -> None:
    atomic_write(out_dir / MANIFEST, json.dumps(manifest, indent=1, sort_keys=True))


def _serialize(value: str | bytes | BaseModel) -> bytes:
    if isinstance(value, BaseModel):
        return value.model_dump_json(indent=1).encode("utf-8")
    if isinstance(value, str):
        return value.encode("utf-8")
    if isinstance(value, bytes):
        return value
    raise TypeError(f"stage returned unsupported type {type(value).__name__}")


def stage_error_lines(results: list[StageResult]) -> list[str]:
    """Dossier/run.json error lines for failed and not-run stages (--no-llm skips excluded)."""
    lines = []
    for r in results:
        if r.status == "failed":
            lines.append(f"{r.name}: {r.error}")
        elif r.status == "not_run" and r.reason != NO_LLM_REASON:
            lines.append(f"{r.name}: not run ({r.reason})")
    return lines


def run_stages(
    paper_dir: Path,
    out_dir: Path,
    stages: list[Stage],
    options: RunOptions,
    meter: UsageMeter | None = None,
) -> list[StageResult]:
    """Run stages in order, skipping those whose saved output is still valid."""
    names = [s.name for s in stages]
    if options.from_stage is not None and options.from_stage not in names:
        raise ValueError(f"unknown stage {options.from_stage!r}; stages: {', '.join(names)}")
    paper_dir, out_dir = Path(paper_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx = StageContext(
        paper_dir=paper_dir,
        out_dir=out_dir,
        paper_id=paper_dir.resolve().name,
        options=options,
        outputs={s.name: s.output for s in stages},
        meter=meter or UsageMeter(),
    )
    manifest = _load_manifest(out_dir)
    forced = options.force
    for stage in stages:
        if stage.name == options.from_stage:
            forced = True
        t0 = time.monotonic()
        missing = [i for i in stage.inputs if i not in ctx.available]
        if stage.uses_llm and options.no_llm:
            result = StageResult(stage.name, "not_run", reason=NO_LLM_REASON)
        elif missing and not stage.tolerant:
            result = StageResult(stage.name, "not_run", reason=f"missing input: {missing[0]}")
        else:
            result = _run_one(stage, ctx, manifest, forced, missing)
        result.seconds = round(time.monotonic() - t0, 3)
        if result.status in ("ran", "skipped"):
            ctx.available.add(stage.name)
        else:
            manifest.pop(stage.name, None)
        if result.status == "failed":
            log.warning("%s: stage %s failed: %s", ctx.paper_id, stage.name, result.error)
        _save_manifest(out_dir, manifest)
        ctx.results.append(result)
    return ctx.results


def _run_one(
    stage: Stage, ctx: StageContext, manifest: dict[str, dict], forced: bool, missing: list[str]
) -> StageResult:
    out_path = ctx.out_dir / stage.output
    try:
        input_hashes = {
            i: (_sha256_file(ctx.path(i)) if i in ctx.available else "missing")
            for i in stage.inputs
        }
        fp = _fingerprint(stage, ctx, input_hashes)
    except Exception:  # noqa: BLE001  (cannot fingerprint: just run the stage)
        fp = None
    entry = manifest.get(stage.name)
    if (
        not forced
        and not missing
        and fp is not None
        and entry is not None
        and entry.get("fingerprint") == fp
        and out_path.is_file()
        and _sha256_file(out_path) == entry.get("output_sha256")
    ):
        return StageResult(stage.name, "skipped", reason="up to date")
    try:
        data = _serialize(stage.run(ctx))
        atomic_write(out_path, data)
    except Exception as exc:  # noqa: BLE001
        return StageResult(stage.name, "failed", error=f"{type(exc).__name__}: {exc}")
    manifest[stage.name] = {
        "fingerprint": fp,
        "output_sha256": hashlib.sha256(data).hexdigest(),
        "version": stage.version,
    }
    return StageResult(stage.name, "ran")


# --- guaranteed output (26p.4) -------------------------------------------------------------


@dataclass
class PaperOutcome:
    paper_id: str
    out_dir: Path
    stages: list[StageResult]
    errors: list[str]
    dossier_ok: bool
    seconds: float


def _load_valid_dossier(path: Path) -> Dossier | None:
    try:
        return Dossier.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def ensure_dossier(out_dir: Path, paper_id: str, errors: list[str]) -> bool:
    """Make sure a valid dossier.json and a non-empty dossier.md exist; list errors in them."""
    out_dir = Path(out_dir)
    json_path, md_path = out_dir / DOSSIER_JSON, out_dir / DOSSIER_MD
    dossier: Dossier | None = None
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        dossier = _load_valid_dossier(json_path)
        changed = False
        if dossier is None:
            dossier = Dossier(paper_id=paper_id, errors=list(errors))
            changed = True
        else:
            new = [e for e in errors if e not in dossier.errors]
            if new:
                dossier.errors.extend(new)
                changed = True
        if changed:
            atomic_write(json_path, dossier.model_dump_json(indent=1))
        md_missing = not md_path.is_file() or not md_path.read_text(encoding="utf-8").strip()
        if changed or md_missing:
            try:
                store = EvidenceStore.load(out_dir / STORE_FILENAME)
            except Exception:  # noqa: BLE001
                store = None
            try:
                md = render_markdown(dossier, store)
            except Exception as exc:  # noqa: BLE001
                md = render_fallback(dossier, [f"render: template failed, plain layout used ({exc})"])
            atomic_write(md_path, md)
        if changed or md_missing:
            manifest = _load_manifest(out_dir)
            for name in ("dossier", "render"):
                manifest.pop(name, None)
            _save_manifest(out_dir, manifest)
    except Exception as exc:  # noqa: BLE001  (last resort: plain writes)
        log.error("%s: ensure_dossier failed (%s); writing minimal dossier", paper_id, exc)
        try:
            d = dossier or Dossier(paper_id=paper_id, errors=list(errors))
            with open(json_path, "w", encoding="utf-8") as fh:
                fh.write(d.model_dump_json(indent=1))
            with open(md_path, "w", encoding="utf-8") as fh:
                fh.write(render_fallback(d, [f"pipeline: ensure_dossier: {exc}"]))
        except Exception:  # noqa: BLE001
            return False
    return _load_valid_dossier(json_path) is not None and md_path.is_file()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run_paper(
    paper_dir: Path,
    out_root: Path,
    options: RunOptions,
    stages: list[Stage] | None = None,
) -> PaperOutcome:
    """Review one paper folder. Never raises (except re-raising interrupts after writing)."""
    if stages is None:
        from reviewer.stages.core import STAGES

        stages = STAGES
    paper_dir = Path(paper_dir)
    paper_id = paper_dir.resolve().name
    out_dir = Path(out_root) / paper_id
    t0 = time.monotonic()
    meter = UsageMeter()
    report = RunReport(
        paper_id=paper_id,
        reviewer_version=__version__,
        python=platform.python_version(),
        platform=platform.platform(),
        options={"force": options.force, "from_stage": options.from_stage,
                 "no_llm": options.no_llm},
        started_at=_now(),
    )
    results: list[StageResult] = []
    pipeline_errors: list[str] = []
    interrupted: BaseException | None = None
    dossier_ok = False
    errors: list[str] = []
    try:
        try:
            results = run_stages(paper_dir, out_dir, stages, options, meter=meter)
        except (KeyboardInterrupt, SystemExit) as exc:
            interrupted = exc
            pipeline_errors.append(f"pipeline: interrupted ({type(exc).__name__})")
        except BaseException as exc:  # noqa: BLE001
            pipeline_errors.append(f"pipeline: {type(exc).__name__}: {exc}")
            log.warning("%s: %s", paper_id, pipeline_errors[-1])
        errors = stage_error_lines(results) + pipeline_errors
        dossier_ok = ensure_dossier(out_dir, paper_id, errors)
    finally:
        report.finished_at = _now()
        report.wall_seconds = round(time.monotonic() - t0, 3)
        report.stages = [
            StageTiming(name=r.name, status=r.status, seconds=r.seconds, reason=r.reason,
                        error=r.error)
            for r in results
        ]
        report.llm = meter.totals()
        report.llm_by_stage = meter.by_stage()
        report.dossier_written = dossier_ok
        dossier = _load_valid_dossier(out_dir / DOSSIER_JSON)
        report.errors = list(dossier.errors) if dossier else list(errors)
        for e in errors:
            if e not in report.errors:
                report.errors.append(e)
        try:
            write_run_report(report, out_dir)
        except Exception as exc:  # noqa: BLE001
            log.error("%s: cannot write run.json: %s", paper_id, exc)
    if interrupted is not None:
        raise interrupted
    return PaperOutcome(
        paper_id=paper_id,
        out_dir=out_dir,
        stages=results,
        errors=report.errors,
        dossier_ok=dossier_ok,
        seconds=report.wall_seconds,
    )
