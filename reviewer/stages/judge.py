"""Judge stage: verdicts, data/code checks, gaps, questions, recommendation.

Specs: specs/ai-robotix-hackathon-o0q.4-judge.md
       specs/ai-robotix-hackathon-het.4-repro-scripts.md (reproduction results and data checks)
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from reviewer.checks.figures import figure_checks, figure_lines, load_figures
from reviewer.checks.reproduce import RESULT_RE, full_store, load_repro
from reviewer.evidence.store import EvidenceStore
from reviewer.llm.gateway import get_gateway
from reviewer.pipeline import StageContext
from reviewer.schemas import (
    Citation, Claim, Confidence, CrossChecks, DataCheck, DataCheckStatus, FigureChecks, Finding,
    JudgedClaim, Judgment,
    Plan, Recommendation, Reproduction, Reproductions, Verdict,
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


class ModelRejectedRepro(BaseModel):
    claim_id: str
    reason: str


class ModelJudgment(BaseModel):
    claims: list[ModelJudgedClaim]
    data_code_checks: list[ModelDataCheck]
    reporting_gaps: list[ModelFinding]
    missing_information: list[ModelFinding]
    questions: list[str]
    recommendation: Recommendation
    confidence: Confidence
    recommendation_rationale: str
    rejected_reproductions: list[ModelRejectedRepro]  # spec het.8


def repro_lines(r: Reproduction) -> list[str]:
    out = [f"  Reproduction: {r.status}. {r.summary}".rstrip()]
    for v in r.values:
        line = f"    - {v.name}: reported {v.reported or '(none)'} vs recomputed {v.recomputed or '(none)'}"
        if v.definition == "different":
            line += ": different definition" + (f" ({v.definition_note})" if v.definition_note else "")
        elif v.comparison:
            line += f": {v.comparison.status}" + (f" ({v.comparison.note})" if v.comparison.note else "")
        out.append(line)
    if r.output_id:
        out.append(f"    - script output: [{r.output_id}]; script: [{r.script_id}]")
    return out


def evidence_block(claims: list[Claim], plan: Plan | None, checks: CrossChecks | None,
                   repro: Reproductions | None = None, figs: FigureChecks | None = None) -> str:
    out = ["## Claims and check results"]
    for c in claims:
        out += ["", claim_line(c)]
        p = plan.for_claim(c.id) if plan else None
        if p:
            ids = f" (files: {', '.join(p.data_ids)})" if p.data_ids else ""
            out.append(f"  Plan: {p.method}{ids}. {p.reason}")
        else:
            out.append("  Plan: none available.")
        r = repro.for_claim(c.id) if repro else None
        if r is not None:
            out += repro_lines(r)
        f = figs.for_claim(c.id) if figs else None
        if f is not None:
            out += figure_lines(f)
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


def _value_text(v) -> str:
    if v.definition == "different":
        note = f" ({v.definition_note})" if v.definition_note else ""
        return (f"{v.name}: recomputed {v.recomputed or '(none)'} under a different definition{note}; "
                f"reported {v.reported or '(none)'}")
    return (f"{v.name} reported {v.reported or '(none)'}, recomputed {v.recomputed or '(none)'}"
            + (f" ({v.comparison.status})" if v.comparison else ""))


def repro_checks(repro: Reproductions, rejected: dict[str, str] | None = None) -> list[DataCheck]:
    """Data checks made by code from the reproduction results (spec het.4, het.8)."""
    status_map = {"match": "verified", "mismatch": "failed"}
    rejected = rejected or {}
    out = []
    for r in repro.items:
        text = f"{r.claim_id}: {r.summary}".strip()
        if r.claim_id in rejected:
            text = (f"{r.claim_id}: Not counted as a check: the reproduction measured a different "
                    f"quantity ({rejected[r.claim_id]}). {r.summary}").strip()
        if r.status == "not_comparable" and r.values:
            text = (f"{r.claim_id}: Recomputed a related quantity, not directly comparable with the "
                    f"reported value. {r.summary}").strip()
        if r.values:
            vals = "; ".join(_value_text(v) for v in r.values)
            text += f" Values: {vals}."
        if r.script_id:
            text += f" Script: {r.script_id.split('#')[0]}."
        cits = []
        if r.output_id:
            out_chunks = [c for c in repro.chunks if c.location.file == r.output_id.split("#")[0]]
            m = next((RESULT_RE.search(c.text) for c in out_chunks if RESULT_RE.search(c.text)), None)
            if m:
                chunk = next(c for c in out_chunks if m.group(0) in c.text)
                cits.append(Citation(evidence_id=chunk.id, quote=m.group(0).strip()))
        status = "could_not_run" if r.claim_id in rejected else status_map.get(r.status, "could_not_run")
        out.append(DataCheck(text=text, status=status, citations=cits))
    return out


def clean_judgment(raw: ModelJudgment, claims: list[Claim], plan: Plan | None,
                   store: EvidenceStore, repro: Reproductions | None = None,
                   figs: FigureChecks | None = None) -> Judgment:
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
    done = {r.claim_id for r in repro.items} if repro else set()
    rejected: dict[str, str] = {}
    compared = {r.claim_id for r in (repro.items if repro else []) if r.status in ("match", "mismatch")}
    for rj in getattr(raw, "rejected_reproductions", None) or []:
        cid = rj.claim_id.strip()
        if cid not in compared:
            notes.append(f"dropped rejection of reproduction {cid}: no compared reproduction")
        elif cid not in rejected:
            rejected[cid] = rj.reason.strip().rstrip(".") or "no reason given"
    if repro:
        checks.extend(repro_checks(repro, rejected))
    if figs:
        checks.extend(figure_checks(figs, store))
    if plan:
        for p in plan.items:
            if p.method == "recompute" and p.claim_id not in done:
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
        rejected_reproductions=rejected,
    )


def judge(ctx: StageContext) -> Judgment:
    store = full_store(ctx)
    u = load_claims(ctx)
    if store is None or u is None or not u.claims:
        return Judgment(notes=["no claims to judge"])
    repro = load_repro(ctx)
    figs = load_figures(ctx)
    plan = (Plan.model_validate_json(ctx.path("plan").read_text(encoding="utf-8"))
            if ctx.has("plan") else None)
    checks = (CrossChecks.model_validate_json(ctx.path("crosscheck").read_text(encoding="utf-8"))
              if ctx.has("crosscheck") else None)
    data_ids = list(dict.fromkeys(i for p in (plan.items if plan else []) for i in p.data_ids))
    data = data_block(data_ids + repro_output_ids(repro), store)
    prompt = evidence_block(u.claims, plan, checks, repro, figs) + ("\n\n" + data if data else "") + "\n\n" + TASK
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
    return clean_judgment(result.output, u.claims, plan, store, repro, figs)


def repro_output_ids(repro: Reproductions | None) -> list[str]:
    if repro is None:
        return []
    return [c.id for c in repro.chunks if c.kind == "text_file"]
