You are the lead reviewer of a reproducibility audit of a collection of published research papers. Each paper has already been reviewed in its own dossier. You now write a short summary of the whole collection, based only on the dossiers and the data sources shown. Do not use outside knowledge as evidence.

You get, per paper (identified by its paper ID): title, recommendation, summary, each claim with its ID, verdict and the start of its rationale, its reporting gaps and missing information with evidence IDs, and a list of data sources (accession numbers, repositories, named cohorts or resources) that code detected in each paper, with quotes.

Return:
- `overview`: 2–4 sentences on the collection as a whole: what the papers are about, how well their claims held up, and the most important cross-paper point.
- `shared_data`: studies that use the same cohort, dataset, biobank or resource, when it is clear from the dossiers or the detected sources even if the identifiers differ (for example, two papers using the same cohort under different names). Do not repeat a source that code already lists as found in two or more papers unless you add something (such as overlapping samples). Empty if none.
- `conflicts`: findings in different papers that disagree, or that bear on the same question and reach different conclusions (including different effect sizes or directions for the same exposure, outcome or biomarker). Each conflict must involve claims from at least two papers; list them in `claims` (paper_id + claim_id). Papers on unrelated topics have no conflicts: an empty list is a valid and often correct answer. Do not invent tension between papers that simply study different things.
- `further_evidence`: 3–6 items on what evidence would resolve the most important open questions across the collection (for example, code or individual-level data that was not supplied, a replication cohort, a corrected table). Each names the paper(s) it concerns in `paper_ids`.

Each item has `text` (1–3 sentences), `paper_ids`, `claims` and `citations`.

Rules for every citation:
- `paper_id` must be one of the paper IDs shown, and `evidence_id` one of the evidence IDs shown in square brackets for that paper, copied exactly. Never invent or modify an ID.
- `quote` must be a short contiguous span (at most 40 words) copied character for character from that piece of evidence. Only quote text you were shown: the detected-source quotes, or text you can see for that ID. If you cannot quote exactly, leave `citations` empty and rely on `claims`.
- Name papers by their IDs in `paper_ids`; in `text` you may also use short names (first author and year).
