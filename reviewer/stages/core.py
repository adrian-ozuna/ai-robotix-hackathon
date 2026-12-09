"""Pipeline stages: ingest -> understand -> plan -> reproduce -> crosscheck -> judge -> dossier -> render.

Specs: specs/ai-robotix-hackathon-26p.1-stage-runner.md (section "Step-2 stages")
       specs/ai-robotix-hackathon-2s4.5-understand.md (understand stage, dossier summary/claims)
       specs/ai-robotix-hackathon-9lz.2-verification-gate.md (gate inside the dossier stage)
       specs/ai-robotix-hackathon-o0q.{1,2,4}-*.md (plan, cross-check, judge; dossier sections 3-7)
       specs/ai-robotix-hackathon-het.{3,4}-*.md (reproduce stage; repro chunks in the store)
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from reviewer.evidence.store import STORE_FILENAME, EvidenceStore, build_store
from reviewer.pipeline import DOSSIER_JSON, DOSSIER_MD, Stage, StageContext, stage_error_lines
from reviewer.render.render import atomic_write, render_markdown
from reviewer.checks.figures import FIGURES_FILENAME, figures
from reviewer.fetch.fetch import EXT_DIR, FETCH_FILENAME, fetch, load_fetch
from reviewer.checks.reproduce import REPRODUCE_FILENAME, full_store, load_repro, reproduce
from reviewer.schemas import (
    ClaimAssessment, CrossChecks, Dossier, Judgment, Plan, Understanding,
)
from reviewer.stages.crosscheck import crosscheck
from reviewer.stages.judge import judge
from reviewer.stages.plan import plan
from reviewer.stages.understand import understand
from reviewer.verify.gate import VERIFICATION_FILENAME, apply_gate

CLAIMS_FILENAME = "02_claims.json"
PLAN_FILENAME = "03_plan.json"
CROSSCHECK_FILENAME = "04_crosscheck.json"
JUDGMENT_FILENAME = "05_judgment.json"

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
    store = build_store(ctx.paper_dir)
    ext = ctx.out_dir / EXT_DIR
    if ext.is_dir() and any(ext.iterdir()):  # spec 8en.3: files fetched from cited resources
        add_fetched(store, build_store(ext))
    return store


def add_fetched(store: EvidenceStore, ext_store: EvidenceStore) -> None:
    """Append the fetched files' chunks under ext/ with recomputed IDs."""
    seen = {c.id for c in store.chunks}
    for rec in ext_store.files:
        rec.path = f"{EXT_DIR}/{rec.path}"
        store.files.append(rec)
    for c in ext_store.chunks:
        c.location.file = f"{EXT_DIR}/{c.location.file}"
        c.id = c.location.to_id()
        c.meta["source"] = "fetched"
        if c.id not in seen:
            seen.add(c.id)
            store.chunks.append(c)
    store.errors.extend(f"{EXT_DIR}/{e}" for e in ext_store.errors)


def _load(ctx: StageContext, stage: str, model):
    return model.model_validate_json(ctx.path(stage).read_text(encoding="utf-8"))


def _apply_judgment(dossier: Dossier, j: Judgment) -> None:
    by_id = {jc.claim_id: jc for jc in j.claims}
    for a in dossier.claims:
        jc = by_id.get(a.claim.id)
        if jc is not None:
            a.verdict, a.rationale, a.citations = jc.verdict, jc.rationale, jc.citations
    dossier.data_code_checks = j.data_code_checks
    dossier.reporting_gaps = j.reporting_gaps
    dossier.missing_information = j.missing_information
    dossier.questions = j.questions
    dossier.recommendation = j.recommendation
    dossier.confidence = j.confidence
    dossier.recommendation_rationale = j.recommendation_rationale


def assemble_dossier(ctx: StageContext) -> Dossier:
    store = full_store(ctx)
    errors = [f"ingest: {e}" for e in store.errors] if store else []
    fr = load_fetch(ctx.out_dir) if ctx.has("fetch") else None
    for it in (fr.items if fr else []):
        if it.status == "downloaded":
            errors.append(f"fetch: {it.source}: downloaded {len(it.files)} file(s) under ext/"
                          + (f" ({it.reason})" if it.reason else ""))
        elif it.status in ("controlled_access", "blocked", "failed", "disabled"):
            errors.append(f"fetch: {it.source}: {it.status.replace('_', ' ')}: {it.reason}")
    dossier = Dossier(paper_id=ctx.paper_id, title=paper_title(ctx.paper_dir, store))
    if ctx.has("understand"):
        u = Understanding.model_validate_json(ctx.path("understand").read_text(encoding="utf-8"))
        dossier.summary = u.summary
        dossier.summary_citations = u.summary_citations
        dossier.claims = [ClaimAssessment(claim=c, rationale="Not yet assessed.") for c in u.claims]
        errors += [f"understand: {n}" for n in u.notes]
    if ctx.has("plan"):
        errors += [f"plan: {n}" for n in _load(ctx, "plan", Plan).notes]
    repro = load_repro(ctx)
    if repro is not None:
        errors += [f"reproduce: {n}" for n in repro.notes]
        for r in repro.items:
            errors += [f"reproduce: {r.claim_id}: {n}" for n in r.notes]
    if ctx.has("crosscheck"):
        for x in _load(ctx, "crosscheck", CrossChecks).items:
            errors += [f"crosscheck: {x.claim_id}: {n}" for n in x.notes]
    if ctx.has("judge") and dossier.claims:
        _apply_judgment(dossier, _load(ctx, "judge", Judgment))
        errors += [f"judge: {n}" for n in _load(ctx, "judge", Judgment).notes]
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
    return render_markdown(dossier, full_store(ctx))


STAGES: list[Stage] = [
    Stage(name="fetch", output=FETCH_FILENAME, version="1", run=fetch, tolerant=True),
    Stage(name="ingest", output=STORE_FILENAME, version="2", run=ingest, inputs=("fetch",),
          tolerant=True),
    Stage(name="understand", output=CLAIMS_FILENAME, version="2", run=understand,
          inputs=("ingest",), uses_llm=True),
    Stage(name="plan", output=PLAN_FILENAME, version="1", run=plan,
          inputs=("ingest", "understand"), uses_llm=True),
    Stage(name="reproduce", output=REPRODUCE_FILENAME, version="3", run=reproduce,
          inputs=("ingest", "understand", "plan"), uses_llm=True, tolerant=True),
    Stage(name="crosscheck", output=CROSSCHECK_FILENAME, version="1", run=crosscheck,
          inputs=("ingest", "understand", "plan"), uses_llm=True, tolerant=True),
    Stage(name="figures", output=FIGURES_FILENAME, version="2", run=figures,
          inputs=("ingest", "understand", "plan", "reproduce", "crosscheck"), uses_llm=True,
          tolerant=True),
    Stage(name="judge", output=JUDGMENT_FILENAME, version="5", run=judge,
          inputs=("ingest", "understand", "plan", "reproduce", "crosscheck", "figures"),
          uses_llm=True, tolerant=True),
    Stage(name="dossier", output=DOSSIER_JSON, version="9", run=assemble_dossier,
          inputs=("fetch", "ingest", "understand", "plan", "reproduce", "crosscheck", "figures",
                  "judge"),
          tolerant=True),
    Stage(name="render", output=DOSSIER_MD, version="3", run=render,
          inputs=("dossier", "ingest", "reproduce"), tolerant=True),
]
