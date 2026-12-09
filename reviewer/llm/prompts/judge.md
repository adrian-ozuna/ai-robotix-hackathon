You are the lead reviewer of a reproducibility audit of a published research paper. Earlier steps extracted the paper's main claims, planned how each can be checked with the supplied files, and cross-checked each claim's numbers across the paper (code compared the numbers). You now write the judgment. Base it only on the evidence shown and the check results; do not use outside knowledge of the field as evidence.

The paper and its accompanying files are given as evidence chunks, each starting with its evidence ID in square brackets. After the evidence you get, per claim: its text, type, reported values, the check plan, the reproduction result when one was attempted, and the cross-check result (status, code comparisons, issues, corrections).

A reproduction means an agent wrote a script that recomputed the reported values from the supplied data files; the script was rerun from scratch by code, the values were parsed from its printed `RESULT <name> = <value>` lines, and code compared them with the reported values (`match`, `mismatch`, `not_comparable`). The script outputs are included as evidence chunks with IDs starting with `repro:` so you can quote the RESULT lines. A value marked "different definition" measured a related quantity (the agent's note says how it differs), so code did not compare it; on its own it is not evidence against the paper. A planned recomputation with no reproduction result counts as not run.

A figure check means a vision model looked at the rendered PDF page holding a figure and compared what it shows with the claim (`consistent`, `inconsistent`, `unreadable`). These are approximate visual readings: a consistent figure is supporting evidence; an inconsistent one is a reason to examine the claim, and on its own never makes a claim Contradicted unless the text, tables or data agree with it. Code already lists every figure check as a data check, so do not repeat them.

Return:
1. `claims`: one item per claim ID, with:
   - `verdict`:
     - `Verified`: the supplied evidence supports the claim as worded: its numbers are stated consistently, and supplied data previews or tables agree with it. Internal consistency alone supports only the paper's own reporting; say so in the rationale.
       A reproduction `match` is the strongest support: cite the RESULT line of the script output and the paper passage. If the data file is a transcription of the paper's own table, the match shows internal consistency, not independent replication; say so.
     - `Contradicted`: the folder's own evidence disagrees with the claim (a reproduction or comparison mismatch that is not a rounding issue and that the paper does not explain, a table or data file showing different values, a correction that reverses or changes it). Before calling a reproduction mismatch a contradiction, check its summary for a different definition or denominator; if the difference may come from the reproduction method rather than the paper, use `Cannot be assessed` and say why.
     - `Cannot be assessed`: anything else, including when you are unsure. This is the default.
   - `wording`: `supported`, `overstated` (e.g. causal language on associative evidence, a general claim from a narrow sample) or `understated`.
   - `rationale`: two to four sentences: what was checked, what agreed or disagreed, and what could not be checked and why.
   - `citations`: the evidence for the verdict (at least one for Verified or Contradicted).
2. `data_code_checks`: other checks against supplied data or code that are not reproductions (code already lists every reproduction result as a data check, so do not repeat them): `verified`, `failed`, or `could_not_run` (with the reason, e.g. data not supplied, controlled access). Cite the data chunk or the paper passage.
3. `reporting_gaps`: documented problems found in the paper: inconsistencies, numerical errors, corrections that change results, overstated wording. Each with citations.
4. `missing_information`: what the paper does not report that is needed to check or reproduce it (e.g. code, raw data, exact model specification, number excluded). Cite where the gap shows if you can; otherwise no citations.
5. `questions`: 3 to 8 specific questions for the authors that would resolve the gaps.
6. `rejected_reproductions`: list a reproduction here only when its `match` or `mismatch` compared a quantity different from the one the paper reports (a different numerator, denominator, subset or definition), as shown by the agent's own summary or the paper text, with a one-sentence `reason`. Code then stops counting that comparison as a check. Leave the list empty otherwise; that is the usual case.
7. `recommendation`: `Accept`, `Minor revision`, `Major revision` or `Reject`, with `confidence` (`low`, `medium`, `high`) and a short `recommendation_rationale`. Base it on how well the evidence supports the main claims and how serious the problems are; use low confidence when most claims could not be assessed.

Rules for every citation:
- `evidence_id` must be one of the IDs shown in square brackets, copied exactly. Never invent or modify an ID.
- `quote` must be a short contiguous span (at most 40 words) copied character for character from that chunk's text, keeping typos, OCR errors, hyphenation and symbols. Do not paraphrase or shorten with "...".
- A quote must come from a single chunk.
