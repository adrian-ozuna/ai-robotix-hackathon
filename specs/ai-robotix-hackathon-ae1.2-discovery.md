# Spec: Folder discovery and file classification

- **Beads ID:** `ai-robotix-hackathon-ae1.2` (file name: `specs/ai-robotix-hackathon-ae1.2-discovery.md`)
- **Epic:** `ai-robotix-hackathon-ae1` · **Architecture:** `notes/architecture.md` § 1. Evidence store (INGEST: discover)
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Inventory a paper folder without assuming fixed file names, so the ingesters know what to parse and the pipeline knows which PDF is the main paper. Judging papers may use different layouts.

## 2. Scope
**In:** recursive walk, classification by file name, main-paper selection, deterministic order.
**Out:** parsing file contents (ae1.3–ae1.6); collection-vs-paper folder detection (pipeline, `26p`).

## 3. Interfaces
```python
# reviewer/evidence/discover.py
FileKind = Literal["paper_pdf", "pdf", "table", "rdata", "code", "readme", "text", "other"]

class DiscoveredFile(BaseModel):
    path: str      # relative to the paper folder, "/" separators
    kind: FileKind
    size: int      # bytes

class Inventory(BaseModel):
    paper_id: str            # folder name
    root: str                # absolute folder path
    main_paper: str | None   # relative path of the main PDF, None if no PDF
    files: list[DiscoveredFile]   # sorted by path
    def of_kind(self, *kinds: FileKind) -> list[DiscoveredFile]: ...

def classify(rel_path: str) -> FileKind      # by name only (main paper decided later)
def discover(folder: Path) -> Inventory
```

## 4. Behavior
- Walk recursively; skip names starting with `.` (files and directories) and `__pycache__`; do not follow symlinked directories.
- `classify` (case-insensitive extension):
  - `readme`: file stem is `readme` (any extension or none).
  - `pdf`: `.pdf`.
  - `table`: `.csv .tsv .xlsx .xlsm .xls`.
  - `rdata`: `.rda .rdata .rds`.
  - `code`: `.py .r .rmd .qmd .ipynb .jl .m .sh .sql .js .ts .c .cc .cpp .h .hpp .java .scala .go .rs .pl .do .sas .stan .f90 .nf .smk`, plus `Snakefile`, `Makefile`, `Dockerfile`.
  - `text`: `.txt .md .rst .rd .tex .bib .json .yaml .yml .toml .xml .html .htm .cfg .ini`, and any file with no extension (e.g. `DESCRIPTION`, `LICENSE`).
  - anything else: `other` (images, archives, binaries).
- Main paper among PDFs, first rule that yields a candidate:
  1. a top-level file named `paper.pdf` (case-insensitive);
  2. top-level PDFs whose name contains none of `supplement`, `suppl`, `correction`, `erratum`, `reporting`, `review`, `response`, `appendix`, `si_` → the largest;
  3. any top-level PDF → the largest;
  4. PDFs anywhere not under a directory whose name contains `supplement` → the largest;
  5. any PDF → the largest.
  The chosen file's kind becomes `paper_pdf`. Ties break on path order.
- Empty folder → `Inventory` with no files and `main_paper=None`. Missing folder or a file instead of a folder → `ValueError`.
- `os.stat` failure on a file → size `0`, file still listed.

## 5. Dependencies
- `ai-robotix-hackathon-ae1.1` (schemas). Standard library + pydantic.

## 6. Acceptance criteria
- [ ] All files in the 5 starter folders classified correctly (PDFs, CSVs, XLSX/XLS, `.rda`, `.Rd`/`DESCRIPTION`/`LICENSE` as text, READMEs); `paper.pdf` is the main paper in each.
- [ ] Unit tests on a fixture folder, including a layout with no `paper.pdf`.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_discover.py` | `classify` table of names | kinds per §4 |
| | tmp folder with `paper.pdf`, `supplements/si.pdf`, data, `.hidden`, `code/run.py` | hidden skipped; sorted; `paper.pdf` main |
| | tmp folder with `Smith2020.pdf` (small) + `Smith2020_supplement.pdf` (large) | `Smith2020.pdf` main |
| | empty folder; missing folder | empty inventory; `ValueError` |
| | starter set (skipped if `papers/` absent) | each main paper is `paper.pdf`; `.rda` is `rdata`; `.Rd` is `text` |

## 8. Open questions
- None.
