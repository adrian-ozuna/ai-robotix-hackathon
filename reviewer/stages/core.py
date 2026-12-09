"""Pipeline stages: ingest -> understand -> dossier -> render.

Specs: specs/ai-robotix-hackathon-26p.1-stage-runner.md (section "Step-2 stages")
       specs/ai-robotix-hackathon-2s4.5-understand.md (understand stage, dossier summary/claims)
       specs/ai-robotix-hackathon-9lz.2-verification-gate.md (gate inside the dossier stage)
Later epics insert stages (plan, checks, judge, verify) before "dossier".
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from reviewer.evidence.store import STORE_FILENAME, EvidenceStore, build_store
from reviewer.pipeline import DOSSIER_JSON, DOSSIER_MD, Stage, StageContext, stage_error_lines
from reviewer.render.render import atomic_write, render_markdown
from reviewer.schemas import ClaimAssessment, Dossier, Understanding
from reviewer.stages.understand import understand
from reviewer.verify.gate import VERIFICATION_FILENAME, apply_gate

CLAIMS_FILENAME = "02_claims.json"

_HEADING_RE = re.compile(r"^#\s+(.+?)\s*#*\s*$")


def paper_title(paper_dir: Path, store: EvidenceStore | None) -> str | None:
    """README's first '# ' heading, else the main PDF's metadata title (>= 3 words)."""
    paper_dir = Path(paper_dir)
    try:
        readmes = sorted(
            p for p in paper_dir.iterdir() if p.is_file() and p.stem.lower() == "readme"
        )
    except OSError:
        readmes = []
    for readme in readmes:
        try:
            for line in readme.read_text(encoding="utf-8", errors="replace").splitlines():
                m = _HEADING_RE.match(line)
                if m:
                    return m.group(1).strip()
        except OSError:
            continue
    if store is not None and store.main_paper:
        try:
            with pymupdf.open(paper_dir / store.main_paper) as doc:
                title = (doc.metadata or {}).get("title") or ""
            if len(title.split()) >= 3:
                return title.strip()
        except Exception:  # noqa: BLE001
            pass
    return None


def ingest(ctx: StageContext) -> EvidenceStore:
    return build_store(ctx.paper_dir)


def assemble_dossier(ctx: StageContext) -> Dossier:
    store = ctx.load_store()
    errors = [f"ingest: {e}" for e in store.errors] if store else []
    dossier = Dossier(paper_id=ctx.paper_id, title=paper_title(ctx.paper_dir, store))
    if ctx.has("understand"):
        u = Understanding.model_validate_json(ctx.path("understand").read_text(encoding="utf-8"))
        dossier.summary = u.summary
        dossier.summary_citations = u.summary_citations
        dossier.claims = [ClaimAssessment(claim=c, rationale="Not yet assessed.") for c in u.claims]
        errors += [f"understand: {n}" for n in u.notes]
    dossier, report = apply_gate(dossier, store)
    atomic_write(ctx.out_dir / VERIFICATION_FILENAME, report.model_dump_json(indent=1))
    errors += [f"verify: {a}" for a in report.actions]
    if report.failed:
        errors.append(f"verify: {report.failed} of {report.total} citations failed verification "
                      f"and were removed (see {VERIFICATION_FILENAME})")
    dossier.errors = errors + stage_error_lines(ctx.results)
    return dossier


def render(ctx: StageContext) -> str:
    dossier = ctx.load_dossier()
    if dossier is None:
        raise RuntimeError("no dossier to render")
    return render_markdown(dossier, ctx.load_store())


STAGES: list[Stage] = [
    Stage(name="ingest", output=STORE_FILENAME, version="1", run=ingest),
    Stage(name="understand", output=CLAIMS_FILENAME, version="2", run=understand,
          inputs=("ingest",), uses_llm=True),
    Stage(name="dossier", output=DOSSIER_JSON, version="3", run=assemble_dossier,
          inputs=("ingest", "understand"), tolerant=True),
    Stage(name="render", output=DOSSIER_MD, version="1", run=render,
          inputs=("dossier", "ingest"), tolerant=True),
]
