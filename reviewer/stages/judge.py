"""Judge stage: verdicts, data/code checks, gaps, questions, recommendation.

Spec: specs/ai-robotix-hackathon-o0q.4-judge.md
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from reviewer.evidence.store import EvidenceStore
from reviewer.llm.gateway import get_gateway
from reviewer.pipeline import StageContext
from reviewer.schemas import (
    Claim, Confidence, CrossChecks, DataCheck, DataCheckStatus, Finding, JudgedClaim, Judgment,
    Plan, Recommendation, Verdict,
)
from reviewer.stages.crosscheck import cite, data_block
from reviewer.stages.plan import claim_line, load_claims, load_prompt
from reviewer.stages.understand import Quote, prompt_view

TASK = "Write the judgment for the claims above, following the rules in your instructions."
NO_CITATION = "No citation supports this verdict. "


class ModelJudgedClaim(BaseModel):
    claim_id: str
    verdict: Verdict
    wording: Literal["supported", "overstated", "understated"]
    rationale: str
    citations: list[Quote]


class ModelDataCheck(BaseModel):
    text: str
    status: DataCheckStatus
    citations: list[Quote]


class ModelFinding(BaseModel):
    text: str
    citations: list[Quote]


class ModelJudgment(BaseModel):
    claims: list[ModelJudgedClaim]
    data_code_checks: list[ModelDataCheck]
    reporting_gaps: list[ModelFinding]
    missing_information: list[ModelFinding]
    questions: list[str]
    recommendation: Recommendation
    confidence: Confidence
    recommendation_rationale: str


def evidence_block(claims: list[Claim], plan: Plan | None, checks: CrossChecks | None) -> str:
    out = ["## Claims and check results"]
    for c in claims:
        out += ["", claim_line(c)]
        p = plan.for_claim(c.id) if plan else None
        if p:
            ids = f" (files: {', '.join(p.data_ids)})" if p.data_ids else ""
            out.append(f"  Plan: {p.method}{ids}. {p.reason}")
        else:
            out.append("  Plan: none available.")
        x = checks.for_claim(c.id) if checks else None
        if x is None:
            out.append("  Cross-check: not available.")
            continue
        out.append(f"  Cross-check: {x.status}; {len(x.mentions)} mention(s).")
        for m in x.mentions:
            out.append(f"    - {m.value_name} = {m.value} at [{m.citation.evidence_id}]")
        for cmp in x.comparisons:
            out.append(f"    - comparison: reported {cmp.reported} vs {cmp.observed}: {cmp.status}"
                       + (f" ({cmp.note})" if cmp.note else ""))
        for i in x.issues:
            ids = ", ".join(f"[{q.evidence_id}]" for q in i.citations)
            out.append(f"    - issue ({i.source}): {i.text} {ids}".rstrip())
        if x.correction:
            out.append(f"    - correction: {x.correction}")
        for n in x.notes:
            out.append(f"    - note: {n}")
    return "\n".join(out)


def clean_judgment(raw: ModelJudgment, claims: list[Claim], plan: Plan | None,
                   store: EvidenceStore) -> Judgment:
    notes: list[str] = []
    known = {c.id for c in claims}
    judged: dict[str, JudgedClaim] = {}
    for j in raw.claims:
        cid = j.claim_id.strip()
        if cid not in known:
            notes.append(f"dropped verdict for unknown claim {cid}")
            continue
        if cid in judged:
            continue
        cits = cite(j.citations, store, cid, notes)
        verdict, rationale = j.verdict, j.rationale.strip() or "No reason given."
        if verdict != Verdict.CANNOT_BE_ASSESSED and not cits:
            verdict, rationale = Verdict.CANNOT_BE_ASSESSED, NO_CITATION + rationale
        if j.wording in ("overstated", "understated"):
            rationale += f" Wording: {j.wording} relative to the evidence."
        judged[cid] = JudgedClaim(claim_id=cid, verdict=verdict, rationale=rationale, citations=cits)
    out_claims = [
        judged.get(c.id) or JudgedClaim(claim_id=c.id, verdict=Verdict.CANNOT_BE_ASSESSED,
                                        rationale="Not assessed by the judge.")
        for c in claims
    ]

    def findings(items: list[ModelFinding], where: str) -> list[Finding]:
        out = []
        for f in items:
            cits = cite(f.citations, store, where, notes)
            if f.citations and not cits:
                notes.append(f"dropped {where} item without valid citation: {f.text[:80]}")
                continue
            if f.text.strip():
                out.append(Finding(text=f.text.strip(), citations=cits))
        return out

    checks = []
    for d in raw.data_code_checks:
        cits = cite(d.citations, store, "data check", notes)
        if d.citations and not cits:
            notes.append(f"dropped data check without valid citation: {d.text[:80]}")
            continue
        checks.append(DataCheck(text=d.text.strip(), status=d.status, citations=cits))
    if plan:
        for p in plan.items:
            if p.method == "recompute":
                checks.append(DataCheck(
                    text=f"{p.claim_id}: recomputation from {', '.join(p.data_ids)} was planned "
                         f"but not run in this version.", status="could_not_run"))
    return Judgment(
        claims=out_claims, data_code_checks=checks,
        reporting_gaps=findings(raw.reporting_gaps, "reporting gap"),
        missing_information=findings(raw.missing_information, "missing information"),
        questions=[q.strip() for q in raw.questions if q.strip()],
        recommendation=raw.recommendation, confidence=raw.confidence,
        recommendation_rationale=raw.recommendation_rationale.strip(), notes=notes,
    )


def judge(ctx: StageContext) -> Judgment:
    store = ctx.load_store()
    u = load_claims(ctx)
    if store is None or u is None or not u.claims:
        return Judgment(notes=["no claims to judge"])
    plan = (Plan.model_validate_json(ctx.path("plan").read_text(encoding="utf-8"))
            if ctx.has("plan") else None)
    checks = (CrossChecks.model_validate_json(ctx.path("crosscheck").read_text(encoding="utf-8"))
              if ctx.has("crosscheck") else None)
    data_ids = list(dict.fromkeys(i for p in (plan.items if plan else []) for i in p.data_ids))
    data = data_block(data_ids, store)
    prompt = evidence_block(u.claims, plan, checks) + ("\n\n" + data if data else "") + "\n\n" + TASK
    result = get_gateway().call(
        stage="judge", tier="strong", system=load_prompt("judge"), context=prompt_view(store),
        prompt=prompt, output=ModelJudgment, max_tokens=32000, meter=ctx.meter,
    )
    if result.refused:
        cat = result.refusal_category or "none"
        return Judgment(
            claims=[JudgedClaim(claim_id=c.id, verdict=Verdict.CANNOT_BE_ASSESSED,
                                rationale="The judge model refused; not assessed.") for c in u.claims],
            refused=True, refusal_category=result.refusal_category,
            notes=[f"model refused (category {cat}); verdicts cannot be assessed"],
        )
    return clean_judgment(result.output, u.claims, plan, store)
