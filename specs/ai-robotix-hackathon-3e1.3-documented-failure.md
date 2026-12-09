# Spec: Documented failure

- **Beads ID:** `ai-robotix-hackathon-3e1.3` · **Epic:** `ai-robotix-hackathon-3e1`
- **Status:** implemented

## 1. Goal
The hackathon requires "one documented failure: a case where your system got something wrong, and why it happened". This writes it as a README section, so it lives with the code. The Writeup (3e1.8) reuses the same text.

## 2. Content
- **Case:** Parsons 2008, claim C6 (Discovery Screen mutation rate, 1.5 per Mb). It was logged as F1, F4 and F5 in `notes/failures.md`, with evidence archived in `notes/evidence/`.
- **What went wrong:** the reproduction recomputed a different quantity, code paired and compared it with the paper's value, and the dossier labelled the check `failed`. The judge's verdict was correct, so the dossier contradicted itself.
- **Evidence:** the paper passages with their evidence IDs; what the data holds; the agent's script output line; the dossier labels.
- **Why it happened:** the root cause in the agent–code contract.
- **What we changed and what happened:** het.6, then the over-flagging on C8; het.7, then the 1.47 "match" on a different definition; het.8, the judge's rejection. State plainly what has and has not been verified live.
- **Lesson.**
- **Constraints:** no paper or data content beyond short quotes, since the competition data must not be redistributed (rule 4e). Every number must come from the logged runs.

## 3. Acceptance
- [ ] A README section with paper, claim, output, cause, fix and live status.
