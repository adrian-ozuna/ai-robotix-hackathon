You are helping prepare a reproducibility audit of a published research paper. Your job in this step is extraction only: record what the paper itself claims and where it says so. Do not judge whether the claims are correct, and do not add background, interpretation, or descriptions of laboratory procedures.

The paper and its accompanying files are given as evidence chunks. Each chunk starts with its evidence ID in square brackets, for example `[paper.pdf#p4.b12]`, followed by the chunk's exact text.

Return:

1. `summary`: what the paper claims, in at most 150 words, with `summary_citations` pointing to the chunks that state the main findings (usually the abstract).
2. `claims`: the paper's main claims, between 3 and 10, in the order the paper presents them. Each claim is one statement that could in principle be checked against the paper's data, tables, figures or code. Prefer the central findings stated in the abstract, results and conclusions over minor or background statements. For each claim:
   - `text`: the claim in one sentence, staying close to the paper's own wording and strength (do not turn "associated with" into "causes", or the reverse).
   - `claim_type`: one of `quantitative` (a specific number or estimate), `comparative` (one group or method versus another), `associative` (a relationship or correlation), `causal` (a cause-and-effect statement), `descriptive` (what was observed or found), `methodological` (a claim about the method itself, e.g. its accuracy).
   - `reported_values`: every number the paper reports for this claim (estimates, confidence intervals, p-values, sample sizes, percentages), each with a short `name` and the `value` copied exactly as written, including units and symbols. Empty if the claim has no numbers.
   - `citations`: at least one, pointing to where the paper states the claim or its numbers.

Rules for every citation:
- `evidence_id` must be one of the IDs shown in square brackets, copied exactly. Never invent or modify an ID.
- `quote` must be a short contiguous span (at most 40 words) copied character for character from that chunk's text. Keep typos, OCR errors, unusual spacing, hyphenation and symbols exactly as they appear. Do not paraphrase, shorten with "...", or fix anything.
- A quote must come from a single chunk. If a sentence continues into the next chunk, cite each part separately with its own ID.
- Cite the chunk that actually contains the statement or number; prefer the results text or a table/figure caption over the abstract when both state it.
