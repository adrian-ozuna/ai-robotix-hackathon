# Spec: Gate: drop invalid citations, downgrade findings

- **Beads ID:** `ai-robotix-hackathon-9lz.2` (file name: `specs/ai-robotix-hackathon-9lz.2-verification-gate.md`)
- **Epic:** `ai-robotix-hackathon-9lz` · **Architecture:** `notes/architecture.md` § 5 Verification gate, stage 7
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
No citation that fails the checker (`9lz.1`) reaches a dossier. Failed citations are removed; anything left without the evidence it relied on is downgraded or removed; every decision is written to `06_verification.json`, which gives the citation pass rate.

## 2. Scope
**In:** a pure gate over a whole `Dossier`, run inside the dossier stage as its last step, writing `06_verification.json`; dossier error lines for removals/downgrades.
**Out:** measuring pass rates across papers (`9lz.3`); producing verdicts, gaps, data checks (`o0q.*`, `het.*`), which the gate covers automatically once they are in the dossier.

**Design choice:** the gate runs on the assembled dossier, not on each stage's output, so every section is covered whichever stage filled it, and later stages need no gate code. `06_verification.json` is written by the dossier stage next to `dossier.json` (same inputs, so it is always regenerated with it).

## 3. Interfaces
```python
# reviewer/verify/gate.py
VERIFICATION_FILENAME = "06_verification.json"

class CitationRecord(CitationCheck):   # from reviewer.verify.citations
    where: str                         # "summary", "C3 claim", "C3 assessment", "data_code_checks[0]", "reporting_gaps[1]", "missing_information[0]"

class VerificationReport(BaseModel):
    total: int = 0
    passed: int = 0
    failed: int = 0
    by_reason: dict[str, int] = {}     # failures only
    records: list[CitationRecord] = []
    actions: list[str] = []            # removals and downgrades, human-readable

def apply_gate(dossier: Dossier, store: EvidenceStore | None) -> tuple[Dossier, VerificationReport]   # pure, returns a copy
```
`reviewer/stages/core.py`: `assemble_dossier` calls `apply_gate` last (before adding stage error lines), writes the report with `atomic_write(ctx.out_dir / VERIFICATION_FILENAME, …)`, and adds `verify: <action>` error lines plus one `verify: <failed> of <total> citations failed verification and were removed (see 06_verification.json)` line when any failed. Dossier stage version → 3.

## 4. Behavior
Every citation is checked once; passing ones get `verified=True`, failing ones are removed. `store=None` → every citation fails as `unknown_id`.

| Section | After removing failed citations | Action text |
|---|---|---|
| `summary_citations` | summary kept as is | — |
| `claims[i].claim.citations` | had ≥ 1 and none left → whole claim assessment removed (IDs not renumbered) | `removed claim C3 (no verified citation): <first 80 chars>` |
| `claims[i].citations` (verdict evidence) | had ≥ 1, none left, verdict ≠ Cannot be assessed → verdict "Cannot be assessed", rationale prefixed `Downgraded: no supporting citation passed verification. ` | `downgraded C3 verdict <old> to Cannot be assessed` |
| `data_code_checks[i]` | had ≥ 1, none left, status `verified`/`failed` → `could_not_run`, text + ` (downgraded: citation did not verify)` | `downgraded data check <n>: <first 60 chars>` |
| `reporting_gaps[i]`, `missing_information[i]` | had ≥ 1 and none left → finding removed | `removed <section> finding: <first 80 chars>` |

Items that never had citations are left alone (not the gate's call). Record `where` uses the claim ID for claims and the original index for list sections. The gate never raises: a checker exception for one citation counts as `unknown_id` failure.

The renderer is unchanged: `(not verified)` can no longer appear, since failed citations are gone.

## 5. Dependencies
- `9lz.1` checker; `26p.1` stage runner; `2s4.5` dossier assembly.

## 6. Acceptance criteria
- [ ] `06_verification.json` written for each paper with every check; no citation with `verified` ≠ `True` in any `dossier.json`.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_gate.py` | dossier with good and bad summary citations | bad removed, good `verified=True`, counts |
| | claim with only bad citations | claim removed, action |
| | assessment Verified, only bad verdict citations | downgraded, rationale prefixed |
| | data check `verified`, bad citation | `could_not_run` |
| | gap with bad citation; gap with no citations | first removed, second kept |
| | `store=None` | all fail `unknown_id` |
| | input dossier not mutated | original unchanged |
| `tests/test_understand.py` / pipeline | full stages on fake paper with fake LLM | `06_verification.json` exists; all dossier citations verified |

## 8. Open questions
- None.
