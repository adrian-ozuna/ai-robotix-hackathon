# Spec: Spike: measure refusal rate on the starter set

- **Beads ID:** `ai-robotix-hackathon-2s4.6` (file name: `specs/ai-robotix-hackathon-2s4.6-refusal-rate.md`)
- **Epic:** `ai-robotix-hackathon-2s4` · **Architecture:** `notes/summary.md` § Refusal risk
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Find out whether the bio safety classifiers refuse our calls on the 5 starter papers, so we know whether prompts or model routing need to change before more model stages are built.

## 2. Scope
**In:** reading the refusal counts that `run.json` records for every model attempt (`2s4.2`) from a live run of the pipeline on the 5 starter papers; recording the counts and a decision in the bead.
**Out:** the judge stage's refusal rate. Judge does not exist yet; it is measured during E5 (`o0q.4`) from the same `run.json` fields. No code changes.

## 3. Interfaces
None new. Reads `output/<paper>/run.json` → `llm.refusals`, `llm.refusals_by` (`"<model>:<category>"` → count), `llm_by_stage`.

## 4. Behavior
1. Run `python -m reviewer <starter collection>` with live credentials (understand on `FAST_MODEL`).
2. Per paper and in total: count refused attempts by stage, model and category; note whether any call needed a server-side or client-side fallback.
3. Decision rule: 0 refusals → no change; refusals only rescued by fallbacks → keep routing, log for the writeup; any final `refused` result → change the prompt wording or route that stage to the fallback model.

## 5. Dependencies
- `2s4.2` (refusal counts in `run.json`), `2s4.5` (understand stage).

## 6. Acceptance criteria
- [ ] Refusal counts recorded in the bead's Findings section.
- [ ] Decision documented.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| — | live run on the 5 starter papers | counts read from `run.json` |

## 8. Open questions
- Judge-stage refusals (strong model, longer reasoning about biomedical content) are measured in E5.
