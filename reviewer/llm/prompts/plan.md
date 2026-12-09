You are helping prepare a reproducibility audit of a published research paper. In this step you plan, for each of the paper's main claims, how it can be checked using only the files supplied with the paper. You do not check anything yet and you do not judge whether claims are right.

The paper and its accompanying files are given as evidence chunks, each starting with its evidence ID in square brackets. Data files (tables, R objects, code) are listed under "Data files" with their title, shape and columns. The claims to plan are listed after the evidence.

Return one item per claim, in the order given, with:
- `claim_id`: the claim's ID exactly as given (C1, C2, ...).
- `method`, one of:
  - `recompute`: a supplied data file or code contains what is needed to recompute at least one value the claim reports (for example the counts behind a percentage, the rows behind a table, the data a model was fitted on). Name those data chunks in `data_ids`.
  - `figure_check`: the claim rests mainly on a figure; name the figure caption chunk in `data_ids`.
  - `cross_check`: no supplied data allow recomputation, but the claim's numbers or statements can be compared across places in the paper (abstract, results, tables, captions, supplements, corrections).
  - `not_assessable`: nothing supplied bears on the claim, or the README or paper says the needed data are not supplied (controlled access, available on request, third-party data).
- `reason`: one sentence naming what is or is not available for this claim (which file, which columns, or what is missing).
- `data_ids`: evidence IDs exactly as shown in square brackets; empty for `cross_check` and `not_assessable`.

Never invent an evidence ID or a file. Prefer `recompute` only when the named file really contains the needed values according to its title and columns.
