# Spec: Run measurements (time and cost)

- **Beads ID:** `ai-robotix-hackathon-3e1.2` · **Epic:** `ai-robotix-hackathon-3e1`
- **Status:** implemented

## 1. Goal
Report the estimated time and API cost per paper and per collection (rules §5e) from measured data.

## 2. Constraint and method
A fresh full run of the collection costs about $4–5, and about $1.31 of API credit is left. So the numbers are **assembled from the live stage measurements** recorded in `run.json` files today (2026-12-09), at the current stage versions where available.
- **End to end:** APOE only, in a clean clone with an empty cache (3e1.5).
- **Other papers:** per stage, the latest live measurement of that stage for that paper:
  - reproduce and judge: today's runs, including archived `run.json` files;
  - figures: today's runs;
  - fast-model stages (understand, plan, crosscheck): measured on APOE ($0.018) and on Meigs (dc6, $0.024), and assumed at about $0.03 per paper elsewhere.
  - Where no current-version measurement exists, the source says so (Meigs judge is from dc6, before reproduction evidence).
- **Time per paper:** the sum of measured stage seconds plus estimates for the unmeasured fast stages. **Collection wall time:** an estimate for `--jobs 3`.
- Each number is labelled *measured* or *estimated*, with its source.

## 3. Output
- `notes/measurements.md`: the per-paper, per-stage table with sources.
- README §6: a per-paper table plus the collection total, replacing the earlier rough range.

## 4. Acceptance
- [ ] Numbers recorded in README and notes, each marked measured or estimated.
