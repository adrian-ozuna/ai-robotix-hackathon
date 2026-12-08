# Spec: R data ingestion via pyreadr

- **Beads ID:** `ai-robotix-hackathon-ae1.5` (file name: `specs/ai-robotix-hackathon-ae1.5-rdata.md`)
- **Epic:** `ai-robotix-hackathon-ae1` · **Architecture:** `notes/architecture.md` § 1. Evidence store
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Read `.rda`/`.RData`/`.rds` files without R installed and make each data-frame object a citable chunk (`file#obj:Name`) with the same description format as tables, so processed study data (e.g. Parsons' Bioconductor objects) is visible to the model.

## 2. Scope
**In:** pyreadr read; one chunk per object; row names kept.
**Out:** non-data-frame R objects (lists, S4) beyond recording an error; R execution (`run_r`, step 6).

## 3. Interfaces
```python
# reviewer/evidence/rdata.py
def ingest_rdata(root: Path, rel_path: str) -> IngestResult   # IngestResult from evidence/tables.py
```
Reuses `describe_frame` from `reviewer/evidence/tables.py`.

## 4. Behavior
- `pyreadr.read_r(path)`; each `(name, frame)` in file order → one chunk.
- Object name: the key from pyreadr; for `.rds` (key `None`) use the file stem.
- Row names: if the index is neither a default `RangeIndex` nor R's default row names (`"1".."n"`), it is moved into a first column named `rownames`; otherwise it is dropped.
- Chunk: ID `file#obj:<name>`, kind `rdata`, text from `describe_frame(df, location.render())` (heading `data/x.rda, object Name`), meta from `describe_frame` plus `object`.
- `describe_frame` reports pandas categorical columns (R factors) as dtype `category` (small extension of the `ae1.4` type list).
- Any pyreadr error (unsupported object, corrupt file) → `errors=["<file>: <reason>"]`, no exception. A file with no data-frame objects → error `"<file>: no data frames found"`.

## 5. Dependencies
- `ai-robotix-hackathon-ae1.1`, `ai-robotix-hackathon-ae1.4` (`describe_frame`, `IngestResult`). pyreadr.

## 6. Acceptance criteria
- [ ] `ParsonsGBM08.rda` → 4 chunks (`BackRatesGBM` 3×26 incl. `rownames`, `GeneAlterGBM` 875×7, `GeneCovGBM` 372078×5, `GeneSampGBM` 41342×3) with shapes and columns.
- [ ] Corrupt file recorded as an error.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_rdata.py` | `.rds` written by `pyreadr.write_rds` in tmp | one chunk named after the stem, `category`/`float` dtypes |
| | corrupt `.rda` | error, no chunks |
| | Parsons `.rda` (skip if absent) | §6 shapes and IDs |

## 8. Open questions
- None.
