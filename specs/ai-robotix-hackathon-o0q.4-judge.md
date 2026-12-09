# Spec: Judge stage: verdicts, gaps, questions, recommendation

- **Beads ID:** `ai-robotix-hackathon-o0q.4` (file name: `specs/ai-robotix-hackathon-o0q.4-judge.md`)
- **Epic:** `ai-robotix-hackathon-o0q` · **Architecture:** `notes/architecture.md` § 4 Judge
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
The strong model reads the paper, the plan and the cross-check results (including the code comparisons) and writes the judgment: a verdict per claim with citations, whether the wording matches the strength of the evidence, data/code checks, reporting gaps (documented problems separate from missing information), questions for the authors, and a recommendation with confidence. Unsure → "Cannot be assessed". This fills dossier sections 3–7.

## 2. Scope
**In:** `judge` stage (strong model, one call per paper) → `05_judgment.json`; code clean-up; dossier assembly from it (dossier version 4).
**Out:** reproduction results (`het.*`; the judge treats planned recomputations as not run).

## 3. Interfaces
```python
# reviewer/schemas.py — additions
class JudgedClaim(BaseModel):
    claim_id: str
    verdict: Verdict
    rationale: str
    citations: list[Citation] = []

class Judgment(BaseModel):            # 05_judgment.json
    claims: list[JudgedClaim] = []
    data_code_checks: list[DataCheck] = []
    reporting_gaps: list[Finding] = []
    missing_information: list[Finding] = []
    questions: list[str] = []
    recommendation: Recommendation | None = None
    confidence: Confidence | None = None
    recommendation_rationale: str = ""
    refused: bool = False
    refusal_category: str | None = None
    notes: list[str] = []

# reviewer/stages/judge.py
def judge(ctx: StageContext) -> Judgment
def evidence_block(claims, plan: Plan | None, checks: CrossChecks | None) -> str
def clean_judgment(raw: ModelJudgment, claims: list[Claim], plan: Plan | None, store) -> Judgment   # pure
# model-facing: ModelJudgedClaim(claim_id, verdict, wording, rationale, citations: list[Quote]),
#   ModelDataCheck(text, status, citations), ModelFinding(text, citations), ModelJudgment(...)
# reviewer/llm/prompts/judge.md
```
Stage: `judge` → `05_judgment.json`, version 1, inputs `ingest`, `understand`, `plan`, `crosscheck`, `uses_llm`, tolerant (plan/crosscheck optional; no store or claims → empty Judgment with note).

## 4. Behavior
- Call: `tier="strong"`, `system=judge.md`, `context=prompt_view(store)`, prompt = `evidence_block` (per claim: text, type, reported values, plan method + reason + data IDs, cross-check status, comparisons with status and numbers, issues, correction) + data previews of planned data chunks (`data_block`) + task. `max_tokens=32000`.
- Prompt rules: verdict `Verified` only when the folder's evidence (consistent statements, supplied data previews, matching comparisons) supports the claim as worded; `Contradicted` when the folder's own evidence disagrees (e.g. comparator mismatch, a correction that reverses it); otherwise `Cannot be assessed` with the reason; no outside knowledge as evidence; `wording` = `supported` / `overstated` / `understated` (causal language on associative evidence → overstated); cite ID + verbatim quote; data/code checks state what was verified / failed / could not be run (recomputation is not run in this version); `reporting_gaps` = documented problems (inconsistencies, errors, corrections), `missing_information` = what the paper does not report; 3–8 specific questions; recommendation + confidence + rationale.
- Clean-up (code): unknown-ID citations dropped (note); judged claims for unknown IDs dropped, duplicates → first; missing claims → `Cannot be assessed`, rationale `Not assessed by the judge.`; a `Verified`/`Contradicted` verdict with no citation left → `Cannot be assessed`, rationale prefixed `No citation supports this verdict. `; `wording` `overstated`/`understated` → rationale suffixed ` Wording: <wording> relative to the evidence.`; empty rationale → `No reason given.`; findings and data checks left without citations are kept only if they had none from the model (missing information may cite nothing); for each claim planned `recompute`, add a `could_not_run` data check `<id>: recomputation from <data ids> was planned but not run in this version.` citing nothing.
- Refusal → `Judgment(refused=True)` with note; dossier claims stay "Cannot be assessed".
- **Dossier** (`assemble_dossier`, version 4): judged claims applied by ID (verdict, rationale, citations); remaining sections copied; judge notes → `judge: <note>` errors; plan/crosscheck notes → `plan:`/`crosscheck:` errors. Then the gate (`9lz.2`) runs as before.

## 5. Dependencies
- `o0q.1`, `o0q.2`, `o0q.3`, `9lz.2`, gateway.

## 6. Acceptance criteria
- [ ] Live: `05_judgment.json` and full dossiers (all 7 sections) for all 5 papers; every verdict has a citation or an explicit reason.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_judge.py` | `clean_judgment`: Verified without citation, unknown claim, missing claim, overstated wording, planned recompute | downgraded, dropped, CBA, suffix, could_not_run check |
| | stage with fake client | strong model, `05_judgment.json` |
| | full STAGES on fake paper | dossier has verdicts, recommendation, all citations verified |
