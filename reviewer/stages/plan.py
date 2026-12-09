"""Plan stage: how each claim can be checked with the supplied files.

Spec: specs/ai-robotix-hackathon-o0q.1-plan.md
"""

from __future__ import annotations

from importlib import resources

from pydantic import BaseModel

from reviewer.evidence.store import EvidenceStore
from reviewer.llm.gateway import get_gateway
from reviewer.pipeline import StageContext
from reviewer.schemas import CheckMethod, Claim, ClaimPlan, Plan, Understanding
from reviewer.stages.understand import prompt_view

TASK = "Plan how each claim above can be checked, following the rules in your instructions."


class ModelPlanItem(BaseModel):
    claim_id: str
    method: CheckMethod
    reason: str
    data_ids: list[str]


class ModelPlan(BaseModel):
    items: list[ModelPlanItem]


def load_prompt(name: str) -> str:
    return resources.files("reviewer.llm").joinpath(f"prompts/{name}.md").read_text(encoding="utf-8")


def load_claims(ctx: StageContext) -> Understanding | None:
    if not ctx.has("understand"):
        return None
    return Understanding.model_validate_json(ctx.path("understand").read_text(encoding="utf-8"))


def claim_line(c: Claim) -> str:
    out = f"{c.id} [{c.claim_type or 'unspecified'}] {c.text}"
    for v in c.reported_values:
        out += f"\n  - {v.name}: {v.value}"
    return out


def claims_block(claims: list[Claim]) -> str:
    return "## Claims\n\n" + "\n".join(claim_line(c) for c in claims)


def clean_plan(raw: ModelPlan, claims: list[Claim], store: EvidenceStore) -> Plan:
    notes: list[str] = []
    known = {c.id for c in claims}
    by_id: dict[str, ClaimPlan] = {}
    for item in raw.items:
        cid = item.claim_id.strip()
        if cid not in known:
            notes.append(f"dropped plan item for unknown claim {cid}")
            continue
        if cid in by_id:
            continue
        ids = []
        for eid in item.data_ids:
            if store.resolve(eid) is None:
                notes.append(f"dropped unknown data ID {eid.strip()} ({cid})")
            else:
                ids.append(eid.strip())
        method, reason = item.method, item.reason.strip()
        if method in ("recompute", "figure_check") and not ids:
            method, reason = "cross_check", reason + " (no usable file named)"
        if method in ("cross_check", "not_assessable"):
            ids = []
        by_id[cid] = ClaimPlan(claim_id=cid, method=method, reason=reason, data_ids=ids)
    items = []
    for c in claims:
        if c.id not in by_id:
            notes.append(f"no plan returned for {c.id}")
            items.append(ClaimPlan(claim_id=c.id, method="not_assessable",
                                   reason="No plan was returned for this claim."))
        else:
            items.append(by_id[c.id])
    return Plan(items=items, notes=notes)


def plan(ctx: StageContext) -> Plan:
    store = ctx.load_store()
    u = load_claims(ctx)
    if store is None or u is None or not u.claims:
        return Plan()
    result = get_gateway().call(
        stage="plan", tier="fast", system=load_prompt("plan"), context=prompt_view(store),
        prompt=claims_block(u.claims) + "\n\n" + TASK, output=ModelPlan,
        max_tokens=16000, meter=ctx.meter,
    )
    if result.refused:
        cat = result.refusal_category or "none"
        return Plan(
            items=[ClaimPlan(claim_id=c.id, method="not_assessable",
                             reason="Planning was refused by the model.") for c in u.claims],
            refused=True, refusal_category=result.refusal_category,
            notes=[f"model refused (category {cat}); every claim marked not assessable"],
        )
    return clean_plan(result.output, u.claims, store)
