# Spec: Compute the paper's stated definition before flagging "different"

- **Beads ID:** `ai-robotix-hackathon-het.7` (file name: `specs/ai-robotix-hackathon-het.7-repro-stated-definition.md`)
- **Epic:** `ai-robotix-hackathon-het` · **Architecture:** `notes/architecture.md` § 3 Reproduction agent
- **Status:** implemented (offline); live check pending user approval
- **Amends:** `het.6` (the prompt rule for `definition`)

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
The `definition: "different"` flag from `het.6` must not absorb real discrepancies.

In the live rerun (failure F4, `notes/failures.md`), the agent on Parsons C8 reported pathway fractions over all 23 sample IDs and flagged them all `different`. The paper's denominator of 22 was evident from the paper, and the agent even printed the over-22 fractions. The one-tumor mismatches (TP53 59% vs 64%, RB1 73% vs 68%) went uncompared, so their data check became `could_not_run` instead of `failed`.

The rule is: when the paper states the definition or denominator, compute that value and mark it `as_reported`, even if the exact samples are uncertain. Use `different` only for quantities the data genuinely cannot express in the paper's terms.

## 2. Scope
**In:**
- The prompt rule in `reviewer/llm/prompts/reproduce.md`.
- A matching sentence in the `submit_result` tool description.
- A version bump of the `reproduce` stage, because a prompt change is not part of the stage fingerprint.
- An offline test that the rule is present.

**Out:**
- Code changes to comparison or status (`het.6` behaviour is unchanged).
- The live rerun, which needs explicit user approval.

## 3. Interfaces
- No new functions.
- `reproduce` stage version "2" → "3". Every later stage reruns through the fingerprint chain.

## 4. Behavior
Prompt rule (in step 4, replacing the `het.6` bullets):

- If the paper states the definition, denominator or subset (for example "n = 22", "excluding sample X", "per Mb sequenced"), compute the value that way and mark it `as_reported`.
  - Do this even if you cannot tell exactly which samples the paper used.
  - Put the uncertainty in the summary, not in the flag.
  - When your data has a different number of samples from the paper's stated count, use the paper's stated denominator if that is meaningful. Say in the summary which samples you could not match.
- Use `definition: "different"` only when the data cannot express the paper's definition at all. Examples: a category the paper counts is missing from the data; only summary rows exist where the paper used individual records. Say exactly what differs in `definition_note`.
- You may add extra values for related quantities, such as an alternative denominator, as separate `different` values with their own names. They must not replace the `as_reported` value.
- Never mark a value `as_reported` just to get a comparison, and never pair a related quantity with the paper's value as if it were the same thing.

The tool description for `submit_result` adds: "If the paper states the definition or denominator, compute it that way and use 'as_reported' even when the exact samples are uncertain."

## 5. Dependencies
- `het.6`.

## 6. Acceptance criteria
- [ ] The prompt rule and tool description are in place, and `reproduce` is at version 3.
- [ ] Offline tests pass.
- [ ] Live (**only after the user approves the rerun**): Parsons C8 has TP53 and RB1 `as_reported` and compared (expected `mismatch`); C6 is still `different`.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_reproduce.py` | the prompt text | contains the stated-definition rule and "only when the data cannot express" |
| | the `submit_result` description | mentions using 'as_reported' when the paper states the denominator |
| (live, with approval) | Parsons `--from reproduce` | C8 TP53/RB1 compared; C6 `different` |

## 8. Open questions
- None.
