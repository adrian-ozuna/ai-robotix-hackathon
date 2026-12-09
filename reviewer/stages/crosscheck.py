"""Cross-check stage: is each claim stated consistently across the paper folder?

Spec: specs/ai-robotix-hackathon-o0q.2-cross-check.md
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel

from reviewer.checks.compare import compare
from reviewer.evidence.store import EvidenceStore
from reviewer.llm.gateway import LlmError, get_gateway
from reviewer.pipeline import StageContext
from reviewer.schemas import (
    Citation, Claim, ConsistencyIssue, CrossCheck, CrossChecks, Mention, Plan,
)
from reviewer.stages.plan import claim_line, load_claims, load_prompt
from reviewer.stages.understand import Quote, prompt_view

log = logging.getLogger("reviewer")

MAX_WORKERS = 4
DATA_PREVIEW_CHARS = 6000
TASK = "Cross-check the claim above, following the rules in your instructions."


class ModelMention(BaseModel):
    value_name: str
    value: str
    citation: Quote


class ModelIssue(BaseModel):
    text: str
    citations: list[Quote]


class ModelCrossCheck(BaseModel):
    mentions: list[ModelMention]
    issues: list[ModelIssue]
    correction: str
    correction_citations: list[Quote]
    status: Literal["consistent", "inconsistent", "single_source"]


def cite(quotes: list[Quote], store: EvidenceStore, where: str, notes: list[str]) -> list[Citation]:
    """Model quotes → citations; unknown IDs dropped with a note."""
    out = []
    for q in quotes:
        eid = q.evidence_id.strip().strip("[]").strip()
        if store.resolve(eid) is None and "#" not in eid and store.main_paper:
            if store.resolve(f"{store.main_paper}#{eid}") is not None:
                eid = f"{store.main_paper}#{eid}"
        if store.resolve(eid) is None:
            notes.append(f"dropped citation to unknown ID {eid} ({where})")
            continue
        out.append(Citation(evidence_id=eid, quote=q.quote))
    return out


def data_block(ids: list[str], store: EvidenceStore) -> str:
    parts = []
    for eid in ids:
        c = store.resolve(eid)
        if c is None or c.kind not in ("table", "rdata", "code", "text_file"):
            continue
        text = c.text if len(c.text) <= DATA_PREVIEW_CHARS else c.text[:DATA_PREVIEW_CHARS] + "\n[…truncated]"
        parts.append(f"[{c.id}]\n{text}")
    return ("## Data previews\n\n" + "\n\n".join(parts)) if parts else ""


def claim_prompt(claim: Claim, data: str) -> str:
    lines = ["## Claim to check", "", claim_line(claim), "", "Taken from:"]
    lines += [f'- [{c.evidence_id}] "{c.quote}"' for c in claim.citations]
    if data:
        lines += ["", data]
    return "\n".join(lines) + "\n\n" + TASK


def _key(name: str) -> str:
    return " ".join(name.lower().split())


def finish(claim: Claim, raw: ModelCrossCheck, store: EvidenceStore) -> CrossCheck:
    notes: list[str] = []
    where = claim.id
    mentions = []
    for m in raw.mentions:
        cits = cite([m.citation], store, where, notes)
        if cits:
            mentions.append(Mention(value_name=m.value_name.strip(), value=m.value, citation=cits[0]))
    issues = [ConsistencyIssue(text=i.text.strip(), citations=cite(i.citations, store, where, notes))
              for i in raw.issues if i.text.strip()]
    status = raw.status
    comparisons = []
    reported = {_key(v.name): v for v in claim.reported_values}
    for m in mentions:
        rv = reported.get(_key(m.value_name))
        if rv is None:
            continue
        cmp = compare(rv.value, m.value)
        comparisons.append(cmp)
        if cmp.status == "mismatch":
            issues.append(ConsistencyIssue(
                text=f"{rv.name}: reported {rv.value}, stated as {m.value} at {m.citation.evidence_id}",
                citations=[m.citation], source="comparator"))
            status = "inconsistent"
    if issues and status != "inconsistent":
        status = "inconsistent"
    return CrossCheck(
        claim_id=claim.id, status=status, mentions=mentions, comparisons=comparisons,
        issues=issues, correction=raw.correction.strip(),
        correction_citations=cite(raw.correction_citations, store, where, notes), notes=notes,
    )


def _check_one(claim: Claim, store: EvidenceStore, context: str, plan: Plan | None,
               ctx: StageContext) -> CrossCheck:
    item = plan.for_claim(claim.id) if plan else None
    data = data_block(item.data_ids, store) if item else ""
    try:
        result = get_gateway().call(
            stage="crosscheck", tier="fast", system=load_prompt("crosscheck"), context=context,
            prompt=claim_prompt(claim, data), output=ModelCrossCheck, max_tokens=16000,
            meter=ctx.meter,
        )
    except LlmError as exc:
        log.warning("%s: cross-check %s failed: %s", ctx.paper_id, claim.id, exc)
        return CrossCheck(claim_id=claim.id, status="not_checked", notes=[f"model call failed: {exc}"])
    if result.refused:
        return CrossCheck(claim_id=claim.id, status="not_checked",
                          notes=[f"model refused (category {result.refusal_category or 'none'})"])
    return finish(claim, result.output, store)


def crosscheck(ctx: StageContext) -> CrossChecks:
    store = ctx.load_store()
    u = load_claims(ctx)
    if store is None or u is None or not u.claims:
        return CrossChecks()
    plan = (Plan.model_validate_json(ctx.path("plan").read_text(encoding="utf-8"))
            if ctx.has("plan") else None)
    context = prompt_view(store)
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        items = list(pool.map(lambda c: _check_one(c, store, context, plan, ctx), u.claims))
    return CrossChecks(items=items)
