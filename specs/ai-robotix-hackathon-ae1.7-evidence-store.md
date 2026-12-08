# Spec: Evidence store serialization and resolve(id)

- **Beads ID:** `ai-robotix-hackathon-ae1.7` (file name: `specs/ai-robotix-hackathon-ae1.7-evidence-store.md`)
- **Epic:** `ai-robotix-hackathon-ae1` · **Architecture:** `notes/architecture.md` § 1. Evidence store, § Data contracts
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Build one evidence store per paper folder from all ingesters, save it as `output/<paper_id>/00_store.json`, and expose `resolve(evidence_id)`. This is the single source of truth for citations: an ID that does not resolve cannot pass verification.

## 2. Scope
**In:** routing files to ingesters, the `EvidenceStore` model, save/load, resolve, a developer CLI to build stores.
**Out:** stage runner, fingerprints and invalidation (`26p.1`); quote matching (verification gate, step 4); fetched external evidence (`8en.3`).

## 3. Interfaces
```python
# reviewer/evidence/store.py
STORE_FILENAME = "00_store.json"
STORE_VERSION = 1

class FileRecord(BaseModel):
    path: str
    kind: FileKind                # from discover
    size: int
    pages: int | None = None      # PDFs only
    needs_ocr: list[int] = []     # PDFs only
    n_chunks: int = 0
    errors: list[str] = []

class EvidenceStore(BaseModel):
    store_version: int = STORE_VERSION
    paper_id: str
    main_paper: str | None
    files: list[FileRecord]
    chunks: list[Chunk]
    errors: list[str]             # all file errors, flattened
    def resolve(self, evidence_id: str) -> Chunk | None
    def chunks_for(self, file: str) -> list[Chunk]
    def save(self, path: Path) -> None
    @classmethod
    def load(cls, path: Path) -> "EvidenceStore"

def build_store(folder: Path) -> EvidenceStore
def build_and_save(folder: Path, out_root: Path = Path("output")) -> Path   # returns the JSON path
# python -m reviewer.evidence.store <paper-or-collection-folder> [--out output]
```

## 4. Behavior
- `build_store`: `discover(folder)`, then per file by kind: `paper_pdf`/`pdf` → `chunk_pdf`; `table` → `ingest_table`; `rdata` → `ingest_rdata`; `code` → `ingest_lines(kind="code")`; `text`/`readme` → `ingest_lines(kind="text_file")`; `other` → no chunks, no error.
- File order: main paper first, then the rest in path order; chunks follow file order, each file's chunks in ingester order.
- An unexpected exception inside an ingester is caught and recorded as that file's error. Errors are also copied (in order) to `EvidenceStore.errors`. Nothing raises except a non-folder input (`ValueError`).
- Duplicate chunk IDs (should not happen): first kept, later ones dropped with an error.
- `resolve(id)`: strip whitespace; exact lookup in an ID index (built lazily, not serialized); unknown, malformed or non-chunk IDs (e.g. a page `paper.pdf#p4`, a workbook without sheet) → `None`. Returned chunk carries its `Location`.
- `save`: UTF-8 JSON (`model_dump_json(indent=1)`), parent directories created. Output contains no timestamps or absolute paths, so the same folder gives a byte-identical file. `load` validates with Pydantic.
- `build_and_save`: writes `<out_root>/<paper_id>/00_store.json`.
- CLI: if the folder contains a PDF at top level it is one paper; otherwise every non-hidden subfolder is a paper. Prints one line per paper: ID, files, chunks, errors, OCR pages. No API calls.

## 5. Dependencies
- `ae1.2` discover, `ae1.3` pdf, `ae1.4` tables, `ae1.5` rdata, `ae1.6` code.

## 6. Acceptance criteria
- [ ] Store built and saved for all 5 starter papers with no errors.
- [ ] `resolve()` returns the right chunk for sampled IDs (`paper.pdf#p9.tab2` Parsons, `data/supplementary_tables_S1_to_S11.xlsx#sheet:Table S6`, `data/ParsonsGBM08.rda#obj:GeneAlterGBM`, a README line range); unknown IDs return `None`.
- [ ] Save → load round-trip equal; two builds byte-identical.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_store.py` | tmp fake paper (generated PDF, CSV, R script, README, PNG) | chunk kinds per file; main paper first; `other` file listed without chunks |
| | resolve known / unknown / malformed / page-only IDs | chunk / None / None / None |
| | corrupt PDF in folder | file error recorded, store still built |
| | save/load round-trip; two builds equal bytes | equal |
| | starter set (skip if absent) | §6 |

## 8. Open questions
- Build time is dominated by Mathys table 02 (~13 s); parallel ingestion can come later if speed matters.
