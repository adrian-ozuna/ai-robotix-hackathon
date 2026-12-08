# Spec: Tabular ingestion (CSV/XLSX/XLS)

- **Beads ID:** `ai-robotix-hackathon-ae1.4` (file name: `specs/ai-robotix-hackathon-ae1.4-tables.md`)
- **Epic:** `ai-robotix-hackathon-ae1` · **Architecture:** `notes/architecture.md` § 1. Evidence store
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Make every table in a paper folder citable and readable by the model: one chunk per CSV/TSV file or per spreadsheet sheet, describing shape, columns, types and sample rows (all rows for small tables, so published extracts can be quoted in full). Unreadable files become recorded errors, never crashes.

## 2. Scope
**In:** `.csv .tsv .xlsx .xlsm .xls`; header-row detection under title rows; a frame-description helper reused by R data (`ae1.5`).
**Out:** statistics and full-data access (reproduction agent's `inspect_table`, step 6); R data (`ae1.5`).

## 3. Interfaces
```python
# reviewer/evidence/tables.py
class IngestResult(BaseModel):          # shared by tables, rdata, code ingesters
    file: str
    chunks: list[Chunk] = []
    errors: list[str] = []

def detect_header(raw: pd.DataFrame) -> tuple[pd.DataFrame, str, int | None]
    # raw has no header (header=None); returns (frame with column names, preamble text, header row index)
def describe_frame(df: pd.DataFrame, heading: str, preamble: str = "") -> tuple[str, dict]
    # returns (chunk text, meta)
def ingest_table(root: Path, rel_path: str) -> IngestResult
```

## 4. Behavior
- **Reading.** Excel: `pd.read_excel(sheet_name=None, header=None)` (openpyxl for xlsx/xlsm, xlrd for xls). CSV/TSV: Python `csv` reader (delimiter: `\t` for `.tsv`, else `csv.Sniffer` on the first 64 KiB among `, ; \t |`, fallback `,`), encoding `utf-8-sig`, fallback `latin-1`; ragged rows padded.
- **Cleanup.** Drop rows and columns that are entirely empty (NaN or blank strings).
- **Header detection** (`detect_header`): among the first 20 rows, the header is the first row whose count of non-empty cells is ≥ max(50% of the largest such count in those rows, min(2, largest count)). Non-empty rows above it form the preamble (each row's non-empty cells joined with ` | `, rows joined with newline). Column names: cell text stripped; blank → `col_<i>` (1-based position); duplicates get `.2`, `.3`… suffixes. Data = rows below the header. No rows at all → empty frame, `header_row None`.
- **Types.** Each text column is converted with `pd.to_numeric` if every non-empty value converts. Reported dtype: `int`, `float`, `bool`, `datetime`, `category` (pandas categorical, added by `ae1.5`), or `text`.
- **Chunk text** (`describe_frame`):
  ```
  <heading>                      e.g. "data/S.xlsx, sheet Table S2" or "data/t.csv"
  Title: <preamble>              only if non-empty
  Shape: <R> rows x <C> columns
  Columns: <name> (<dtype>); ...   (first 200, then "... (<n> more)")
  All rows: | Rows 1-10 of <R>:
  <CSV text of the rows, first 40 columns, cells cut to 60 chars>
  ```
  All rows are shown when `R <= 50` and `C <= 40`; otherwise the first 10.
- **meta:** `n_rows`, `n_cols`, `columns`, `dtypes` (name → dtype), `header_row` (0-based row in the sheet after empty-row cleanup), `preamble`, `rows_shown`, and `sheet` for spreadsheets.
- **IDs.** Spreadsheet sheet → `file#sheet:<sheet name>`; CSV/TSV → `file` (whole file). Kind `table`. Location renders as `data/S.xlsx, sheet Table S2` / `data/t.csv`.
- **Errors.** File that cannot be opened → `errors=["<file>: <reason>"]`, no chunks. Sheet that fails → its error recorded, other sheets still ingested. Empty sheet → a chunk with `Shape: 0 rows x 0 columns`.
- Deterministic output for the same file.

## 5. Dependencies
- `ai-robotix-hackathon-ae1.1`. pandas, openpyxl, xlrd.

## 6. Acceptance criteria
- [ ] All CSV/XLSX/XLS in the starter set ingested with no errors: Cohen 11 sheets, Mathys tables 01–08 (incl. the 24 MB table 02 and legacy `.xls`), the CSV extracts in 01/03/04.
- [ ] Cohen `Table S2` header found under its title row, preamble starts `Table S2.`.
- [ ] Unreadable files recorded as errors, not crashes.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_tables.py` | `detect_header` with 2 title rows + blank row | header row found, preamble, data rows |
| | blank and duplicate column names | `col_2`, `x.2` |
| | small CSV (5 rows) | whole-file ID, all rows shown, numeric dtypes |
| | xlsx with two sheets written by openpyxl in tmp | two `#sheet:` chunks |
| | corrupt `.xlsx`, empty CSV | error recorded / empty chunk; no exception |
| | starter set (skip if absent) | §6 |

## 8. Open questions
- Footnote rows under a table turn numeric columns into `text`; acceptable for now (agent inspects data directly).
