# Spec: Cross-check stage: internal consistency

- **Beads ID:** `ai-robotix-hackathon-o0q.2` (file name: `specs/ai-robotix-hackathon-o0q.2-cross-check.md`)
- **Epic:** `ai-robotix-hackathon-o0q` · **Architecture:** `notes/architecture.md` § Overview stage 5b
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Per claim, find every place the paper folder states the claim's numbers (abstract, results, tables, figure captions, supplied data previews, corrections) and check they agree. The model locates and quotes; code compares the numbers (`o0q.3`). Works without data files, so every claim gets some check.

## 2. Scope
**In:** `crosscheck` stage, one fast-model call per claim (parallel, shared limiter), code comparisons, `04_crosscheck.json`.
**Out:** recomputation (`het.*`), figure images (`8en.2`). Deviation from the architecture's `04_checks/<claim>.json`: one file, since the stage runner tracks one output per stage.

## 3. Interfaces
```python
# reviewer/schemas.py — additions
class Mention(BaseModel):
    value_name: str            # one of the claim's reported value names, or "claim"
    value: str                 # as written at this place
    citation: Citation

class ConsistencyIssue(BaseModel):
    text: str
    citations: list[Citation] = []
    source: Literal["model", "comparator"] = "model"

class CrossCheck(BaseModel):
    claim_id: str
    status: Literal["consistent", "inconsistent", "single_source", "not_checked"]
    mentions: list[Mention] = []
    comparisons: list[Comparison] = []     # reviewer.checks.compare
    issues: list[ConsistencyIssue] = []
    correction: str = ""                   # what a supplied correction changes for this claim
    correction_citations: list[Citation] = []
    notes: list[str] = []

class CrossChecks(BaseModel):              # 04_crosscheck.json
    items: list[CrossCheck] = []

# reviewer/stages/crosscheck.py
MAX_WORKERS = 4
DATA_PREVIEW_CHARS = 6000
def crosscheck(ctx: StageContext) -> CrossChecks
def data_block(ids: list[str], store: EvidenceStore) -> str           # full chunk text of planned data chunks, capped each
def finish(claim: Claim, raw: ModelCrossCheck, store: EvidenceStore) -> CrossCheck   # pure
# reviewer/llm/prompts/crosscheck.md
```
Stage: `crosscheck` → `04_crosscheck.json`, version 1, inputs `ingest`, `understand`, `plan`, `uses_llm`, tolerant (plan optional).

## 4. Behavior
- No store or no claims → empty `CrossChecks`.
- Per claim (thread pool of `MAX_WORKERS`; order of results = claim order): `tier="fast"`, `system=crosscheck.md`, `context=prompt_view(store)`, prompt = the claim (id, text, type, reported values, its citations) + `data_block(plan data_ids)` when the plan names data chunks + task.
- Prompt rules: for each reported value, list every place it (or the same quantity) is stated, value copied as written, cited with ID + verbatim quote; note disagreements between places (numbers, denominators/percentages that do not add up, text vs table vs caption, abstract vs results); read documents titled Correction/Erratum/Amendment and say what they change for this claim; `status` consistent / inconsistent / single_source (stated in only one place); no judgment of whether the science is right.
- `finish` (code): IDs are repaired before lookup: surrounding whitespace and `[` `]` stripped, and an ID with no file part (`p3.b4`, no `#`) is tried as `<main paper>#<id>`; citations whose IDs still do not resolve are dropped (note); mentions left without citation dropped. For each reported value of the claim, compare (`compare(reported.value, mention.value)`) every mention whose `value_name` equals the value's name (case/space-insensitive); each `mismatch` adds a comparator issue `<name>: reported <r>, stated as <m> at <id>` with the mention's citation, and status becomes `inconsistent`.
- Refusal for a claim → `not_checked`, note `model refused (category …)`. `LlmError` for a claim → `not_checked`, note with the error (other claims unaffected; the stage still succeeds).

## 5. Dependencies
- `o0q.1` plan (optional), `o0q.3` comparator, `2s4.5` view, gateway.

## 6. Acceptance criteria
- [ ] Live: a cross-check for every claim of the 5 papers; the corrections in papers 01 and 05 appear in `correction` for the claims they affect.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_crosscheck.py` | `finish` with matching and mismatching mentions, unknown ID | comparator issue + inconsistent; citation dropped |
| | stage with fake client (2 claims) | one call per claim, `04_crosscheck.json` in claim order |
| | one claim's call raises `LlmError` | that claim `not_checked`, other fine |
| | `data_block` | full chunk text, capped |
