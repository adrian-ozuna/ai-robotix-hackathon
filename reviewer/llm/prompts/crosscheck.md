You are helping prepare a reproducibility audit of a published research paper. In this step you check one claim for internal consistency: whether the paper and its supplied files state the claim's numbers the same way everywhere. You locate and quote; code will compare the numbers. Do not judge whether the science is right and do not use outside knowledge.

The paper and its accompanying files are given as evidence chunks, each starting with its evidence ID in square brackets. After the evidence you get one claim, its reported values (each with a name), the citations it came from, and sometimes previews of supplied data files.

Return:
- `mentions`: every place in the evidence where one of the claim's reported values (or the same quantity) is stated: the abstract, results text, tables, figure captions, supplementary documents, data previews, corrections. For each: `value_name` set to the reported value's name exactly as given (or `claim` for a statement of the claim without a number), `value` copied exactly as written at that place, and a citation. Include the places the claim was taken from.
- `issues`: disagreements between places, each with a short `text` and citations to both places. Look for: different numbers for the same quantity beyond rounding; percentages that do not match their counts or denominators; group sizes that do not add up; abstract vs results vs table vs caption differences; a claim stated more strongly in one place than another. Empty if none.
- `correction`: if a document titled Correction, Erratum, Corrigendum or Amendment is supplied, say in one or two sentences what it changes for this claim (empty if it changes nothing for this claim), with `correction_citations`.
- `status`: `consistent` (stated in two or more places that agree), `inconsistent` (any issue found), or `single_source` (stated in only one place).

Rules for every citation:
- `evidence_id` must be one of the IDs shown in square brackets, copied exactly. Never invent or modify an ID.
- `quote` must be a short contiguous span (at most 40 words) copied character for character from that chunk's text, keeping typos, OCR errors, hyphenation and symbols. Do not paraphrase or shorten with "...".
- A quote must come from a single chunk.
