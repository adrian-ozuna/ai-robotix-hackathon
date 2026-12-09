# Spec: Plan stage: how each claim can be checked

- **Beads ID:** `ai-robotix-hackathon-o0q.1` (file name: `specs/ai-robotix-hackathon-o0q.1-plan.md`)
- **Epic:** `ai-robotix-hackathon-o0q` · **Architecture:** `notes/architecture.md` § Overview stage 4
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
For every claim, decide how it can be checked with what the paper folder contains: recompute it from supplied data/code, cross-check it against other places in the paper, check a figure, or mark it not assessable with a reason (e.g. data under controlled access). The plan tells the judge what was and was not possible, and later tells the reproduction agent which files to use.

## 2. Scope
**In:** `plan` stage (fast model, one call per paper) writing `03_plan.json`, code clean-up.
**Out:** running any check (`o0q.2`, `het.*`, `8en.2`).

## 3. Interfaces
```python
# reviewer/schemas.py — additions
CheckMethod = Literal["recompute", "cross_check", "figure_check", "not_assessable"]

class ClaimPlan(BaseModel):
    claim_id: str
    method: CheckMethod
    reason: str
    data_ids: list[str] = []          # evidence IDs of data/code/figure chunks to use

class Plan(BaseModel):                # 03_plan.json
    items: list[ClaimPlan] = []
    refused: bool = False
    refusal_category: str | None = None
    notes: list[str] = []

# reviewer/stages/plan.py
def plan(ctx: StageContext) -> Plan
def clean_plan(raw: ModelPlan, claims: list[Claim], store: EvidenceStore) -> Plan    # pure
def claims_block(claims: list[Claim]) -> str     # shared with cross-check and judge

# model-facing: ModelPlanItem(claim_id, method, reason, data_ids), ModelPlan(items)
# reviewer/llm/prompts/plan.md
```
Stage: `plan` → `03_plan.json`, version 1, inputs `ingest`, `understand`, `uses_llm`.

## 4. Behavior
- No claims (or understand refused) → empty `Plan`, no call.
- Call: `tier="fast"`, `system=plan.md`, `context=prompt_view(store)` (identical to understand, so the cached prefix is reused), prompt = `claims_block(claims)` + task. `claims_block` lists each claim as `C<n> [<type>] <text>` with its reported values (`name: value`).
- Prompt rules: one item per claim; `recompute` only when supplied data or code contain what is needed to recompute a reported value (name the data chunk IDs); `figure_check` when the claim rests on a figure that has a caption chunk (name it); `cross_check` when the claim's numbers can only be compared across places in the text/tables; `not_assessable` when nothing in the folder bears on it, or the README says the data are not supplied (controlled access, on request); `reason` one sentence naming what is or is not available.
- Clean-up: items for unknown claim IDs dropped (note); duplicate items → first kept; `data_ids` that do not resolve dropped (note); `recompute`/`figure_check` left with no `data_ids` → `cross_check`, reason suffixed ` (no usable file named)`; claims with no item → `not_assessable`, reason `No plan was returned for this claim.` (note). Items ordered as the claims.
- Refusal → every claim `not_assessable` with reason `Planning was refused by the model.`, `refused=True`, note.

## 5. Dependencies
- `2s4.5` (claims, `prompt_view`, `Quote` style), gateway.

## 6. Acceptance criteria
- [ ] Live: `03_plan.json` for all 5 papers; claims with no supporting data are `not_assessable` with a reason.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_plan.py` | `clean_plan` with unknown claim, bad data ID, recompute without data, missing claim | dropped, dropped, cross_check, not_assessable; notes |
| | stage with fake client | `03_plan.json` written, fast model, same context block as understand |
| | refusal | all not_assessable |
