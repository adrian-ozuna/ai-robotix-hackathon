# Spec: Reproduction values computed under a different definition

- **Beads ID:** `ai-robotix-hackathon-het.6` (file name: `specs/ai-robotix-hackathon-het.6-repro-definitions.md`)
- **Epic:** `ai-robotix-hackathon-het` · **Architecture:** `notes/architecture.md` § 3 Reproduction agent, § 4 Judge
- **Status:** implemented
- **Amends:** `het.3` (`submit_result`, status), `het.4` (data checks, judge evidence block)

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Stop a reproduction from reporting a paper as wrong when the agent measured a *different quantity*. Failure F1 in `notes/failures.md` is the motivating case. In Parsons C6, the agent computed the nonsilent-only mutation rate (1.13/Mb), because the data has no silent mutations. It submitted that next to the paper's all-mutations rate (1.5/Mb). The comparator called it a mismatch, and the dossier showed a `failed` data check, although the paper is right. The agent knew the definitions differed; the contract had no way to say so.

## 2. Scope
**In:**
- A per-value definition flag and note in `submit_result` and `ReproValue`.
- The comparator runs only on values computed as the paper defines them.
- The reproduction status uses only those values.
- Data-check text, the judge's evidence block and one line in `judge.md` show the definition.
- The prompt rule.
- A regression test.

**Out:**
- The judge overriding data-check labels (F1 fix 2).
- "Mixed" consistency checks that use the paper's own counts (F1 fix 3).

Both stay as proposals in `notes/failures.md`.

## 3. Interfaces
```python
# reviewer/schemas.py
class ReproValue(BaseModel):
    name: str
    reported: str = ""
    recomputed: str = ""
    definition: Literal["as_reported", "different"] = "as_reported"
    definition_note: str = ""          # how the computed quantity differs (when "different")
    comparison: Comparison | None = None

# reviewer/checks/reproduce.py: submit_result value items (strict; every property required)
{"name": str, "reported": str,
 "definition": "as_reported" | "different",
 "definition_note": str}
```
Stage versions: `reproduce` "2", `judge` "3", `dossier` "6", `render` "3". The tool schema and the output shape changed.

## 4. Behavior
- **Comparison.** `compare(reported, recomputed)` runs only when `definition == "as_reported"` and both strings are non-empty. A `different` value gets `comparison=None`.
- **Status.** Taken over the compared values only:
  - any `mismatch` → `mismatch`;
  - else any `match` → `match`;
  - else `not_comparable`. This includes the case where every value is `different`.
- **Data checks** (`repro_checks`). The status mapping is unchanged: `match → verified`, `mismatch → failed`, otherwise `could_not_run`. Because a `different` value is never compared, it can never produce `failed`. In the text:
  - a `different` value is written `name: recomputed x under a different definition (note); reported r`;
  - a `not_comparable` reproduction that has values starts with `Recomputed a related quantity, not directly comparable with the reported value.`
- **Judge evidence block** (`repro_lines`). A `different` value is shown as `name: reported r vs recomputed x: different definition (note)`.
- **Prompt** (`reproduce.md`):
  - Set `definition: "as_reported"` only when the computation measures the same quantity as the paper: same numerator, denominator, subset and units.
  - If the files only allow a related quantity, report it with `definition: "different"` and a `definition_note` saying what differs. The prompt's example is deliberately generic (a follow-up subset vs all enrolled patients), not the Parsons case, so the live check is not primed.
  - Never mark a value `as_reported` just to get a comparison.
- **Judge prompt** (`judge.md`): one sentence added. A value marked "different definition" was not compared, and on its own is not evidence against the paper.
- **Old files.** A `04_reproduce.json` written before this change loads with `definition="as_reported"` (the schema default). The version bump makes the stage rerun anyway.

## 5. Dependencies
- `het.3`, `het.4`, `o0q.3`.

## 6. Acceptance criteria
- [ ] A value flagged `different` is never compared, and never yields a `failed` data check.
- [ ] Offline regression test passes; existing tests still pass.
- [ ] Live: rerun Parsons from `reproduce`. C6's data check is no longer `failed`; if the agent flags the nonsilent rate as `different`, its status is `not_comparable`.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_reproduce.py` | submit a value `definition="different"` whose number differs from reported | `comparison is None`; status `not_comparable`; `repro_checks` status `could_not_run`; text says "different definition" |
| | one `as_reported` match plus one `different` value | status `match` |
| | the tool schema | value items require `definition` (enum) and `definition_note` |
| | judge evidence block | shows "different definition (note)" |

## 8. Open questions
- None.
