# Spec: Judge can reject a reproduction that measured a different quantity

- **Beads ID:** `ai-robotix-hackathon-het.8` (file name: `specs/ai-robotix-hackathon-het.8-judge-rejects-repro.md`)
- **Epic:** `ai-robotix-hackathon-het` · **Related:** `het.4`, `het.6`, `het.7`, `notes/failures.md` F1 and F5
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.

## 1. Goal
On Parsons C6 (F5), the reproduction agent marked a value `as_reported` that used a different numerator and denominator. Code compared it, found a "match", and the dossier's data check said `verified`. The judge saw the definition difference and gave Cannot be assessed, so the dossier contradicted itself. The definition flag is self-reported, and prompt wording alone cannot make it reliable (het.6 over-flagged, het.7 under-flagged).

The fix gives the judge, which sees the paper, the claim and the agent's summary together, a structured way to reject a reproduction result. Code then downgrades that data check.

## 2. Scope
**In:**
- One new judge output field.
- Code handling in `clean_judgment` / `repro_checks`.
- The judge prompt rule.
- Judge version bump.

**Out:**
- Changing the reproduction agent or the comparator.
- Rerunning anything. It takes effect at the next judge run.

## 3. Interfaces
```python
# reviewer/stages/judge.py
class ModelRejectedRepro(BaseModel):
    claim_id: str
    reason: str
class ModelJudgment(BaseModel):
    ...
    rejected_reproductions: list[ModelRejectedRepro]     # new, required (strict output)
def repro_checks(repro, rejected: dict[str, str] | None = None) -> list[DataCheck]

# reviewer/schemas.py
class Judgment: + rejected_reproductions: dict[str, str] = {}   # claim_id -> reason
```

## 4. Behavior
- **Prompt rule** (`judge.md`, new item 6, `rejected_reproductions`; recommendation becomes item 7): list a reproduction here only when its `match` or `mismatch` compared a quantity different from the one the paper reports, such as a different numerator, denominator, subset or definition. The agent's own summary or the paper text must show this. Give a one-sentence reason. Leave the list empty otherwise; this is the usual case.
- **Code:**
  - Entries for claim IDs with no reproduction are dropped, with a note.
  - So are entries whose reproduction status is neither `match` nor `mismatch`.
  - The first entry per claim wins.
- **`repro_checks`:** for a rejected claim, the data check's status becomes `could_not_run`. Its text starts with `"<id>: Not counted as a check: the reproduction measured a different quantity (<reason>)."`, followed by the usual summary, values and script. The citation stays, so the reader can see the RESULT line.
- **Judgment** stores the accepted map in `rejected_reproductions`. The dossier is unchanged, since data checks already carry the effect.
- **Version:** judge v5. Dossier v8, because its input changed.

## 5. Acceptance criteria
- [ ] Strict output schema includes `rejected_reproductions` (all properties required).
- [ ] A rejected `match` gives a `could_not_run` data check with the "Not counted" text; unrejected ones are unchanged.
- [ ] Rejections for unknown claims or non-compared statuses are dropped with a note.

## 6. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_reproduce.py` | `repro_checks` with rejected map | status and text as specified |
| | `clean_judgment` with a rejection for a match, an unknown claim, and a `could_not_run` reproduction | one accepted; two notes |
| | judge output schema | has the field, strict |
