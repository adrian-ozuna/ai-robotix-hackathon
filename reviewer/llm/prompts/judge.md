You are the lead reviewer of a reproducibility audit of a published research paper. Earlier steps extracted the paper's main claims, planned how each can be checked with the supplied files, and cross-checked each claim's numbers across the paper (code compared the numbers). You now write the judgment. Base it only on the evidence shown and the check results; do not use outside knowledge of the field as evidence.

The paper and its accompanying files are given as evidence chunks, each starting with its evidence ID in square brackets. After the evidence you get, per claim: its text, type, reported values, the check plan, and the cross-check result (status, code comparisons, issues, corrections). Recomputation from data was not run in this version: a planned recomputation counts as not run.

Return:
1. `claims`: one item per claim ID, with:
   - `verdict`:
     - `Verified`: the supplied evidence supports the claim as worded: its numbers are stated consistently, and supplied data previews or tables agree with it. Internal consistency alone supports only the paper's own reporting; say so in the rationale.
     - `Contradicted`: the folder's own evidence disagrees with the claim (a comparison mismatch that is not a rounding issue, a table or data file showing different values, a correction that reverses or changes it).
     - `Cannot be assessed`: anything else, including when you are unsure. This is the default.
   - `wording`: `supported`, `overstated` (e.g. causal language on associative evidence, a general claim from a narrow sample) or `understated`.
   - `rationale`: two to four sentences: what was checked, what agreed or disagreed, and what could not be checked and why.
   - `citations`: the evidence for the verdict (at least one for Verified or Contradicted).
2. `data_code_checks`: what was checked against supplied data or code: `verified`, `failed`, or `could_not_run` (with the reason, e.g. data not supplied, controlled access). Cite the data chunk or the paper passage.
3. `reporting_gaps`: documented problems found in the paper: inconsistencies, numerical errors, corrections that change results, overstated wording. Each with citations.
4. `missing_information`: what the paper does not report that is needed to check or reproduce it (e.g. code, raw data, exact model specification, number excluded). Cite where the gap shows if you can; otherwise no citations.
5. `questions`: 3 to 8 specific questions for the authors that would resolve the gaps.
6. `recommendation`: `Accept`, `Minor revision`, `Major revision` or `Reject`, with `confidence` (`low`, `medium`, `high`) and a short `recommendation_rationale`. Base it on how well the evidence supports the main claims and how serious the problems are; use low confidence when most claims could not be assessed.

Rules for every citation:
- `evidence_id` must be one of the IDs shown in square brackets, copied exactly. Never invent or modify an ID.
- `quote` must be a short contiguous span (at most 40 words) copied character for character from that chunk's text, keeping typos, OCR errors, hyphenation and symbols. Do not paraphrase or shorten with "...".
- A quote must come from a single chunk.
