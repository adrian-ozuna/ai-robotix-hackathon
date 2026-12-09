# Spec: Validate reproduction on CancerSEEK and APOE

- **Beads ID:** `ai-robotix-hackathon-het.5` (file name: `specs/ai-robotix-hackathon-het.5-repro-validation.md`)
- **Epic:** `ai-robotix-hackathon-het` · **Architecture:** `notes/architecture.md` § Build order step 6
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Run the reproduction stage live on the starter set. Confirm that CancerSEEK's sensitivity and specificity and APOE's ε4 frequencies and significance are recomputed from the supplied files. Check the results against the papers by hand, and record the discrepancies, the cost and the failures. This gives evidence for the write-up and the "documented failure" section.

## 2. Scope
**In:**
- A live run of `--from reproduce` on all 5 papers.
- A hand check of the CancerSEEK and APOE results (an independent check with pandas in the scratchpad, not by the agent).
- Notes in beads (results, cost, time, failures).
- Prompt fixes if the hand check finds agent errors (spec first).

**Out:**
- New features.

## 3. Interfaces
None. This task uses the CLI: `python -m reviewer <papers> --from reproduce`.

## 4. Behavior
- Run the whole starter set from `reproduce` (the cache keeps ingest, understand and plan).
- For 02 Cohen:
  - Is overall sensitivity (~62%) and specificity (>99%) recomputed from the per-sample sheet (Table S4)?
  - Do the agent's numbers match an independent pandas computation?
- For 03 Strittmatter:
  - Are the ε4 allele frequencies recomputed from `table_1_allele_frequencies.csv`?
  - Is the significance recomputed (chi-square)?
  - Is the second file's different case set noticed?
- For every paper: the count of `match` / `mismatch` / `not_comparable` / `could_not_run`, the cost of the `reproduce` stage, its wall time, and whether verdicts in the dossier changed because of reproduction.
- Mismatches are checked by hand and classed as either a real discrepancy in the paper or an agent error. Agent errors are recorded as failures for the write-up (`3e1.3`).

## 5. Dependencies
- `het.3`, `het.4`.

## 6. Acceptance criteria
- [ ] Results and any discrepancies are recorded in beads notes on `het.5`.
- [ ] The CancerSEEK and APOE dossiers show the recomputed values in their data checks, with citations to `repro:code/…` that pass the gate.
- [ ] Verdicts in the dossiers reflect the reproduction results.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| (live run) | 02 and 03 | at least one `match` each, with saved scripts that rerun |
| (live run) | all 5 papers | dossiers are valid; the citation pass rate stays 100% |

## 8. Open questions
- None.
