# Spec: Code file ingestion with line ranges

- **Beads ID:** `ai-robotix-hackathon-ae1.6` (file name: `specs/ai-robotix-hackathon-ae1.6-code-ingestion.md`)
- **Epic:** `ai-robotix-hackathon-ae1` · **Architecture:** `notes/architecture.md` § 1. Evidence store
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Split code files into line-range chunks (`file#L1-60`) so findings can cite an exact file and lines. The same ingester also chunks plain-text and README files (e.g. `.Rd`, `DESCRIPTION`, `README.md`), so they are citable too. The starter set has no code, but judging papers may.

## 2. Scope
**In:** files classified `code`, `text` or `readme` by discovery (`ae1.2`).
**Out:** parsing code structure (functions, notebooks' cells); running code (step 6).

## 3. Interfaces
```python
# reviewer/evidence/code.py
MAX_LINES_PER_CHUNK = 60
MAX_FILE_BYTES = 2_000_000

def split_lines(lines: list[str], max_lines: int = MAX_LINES_PER_CHUNK) -> list[tuple[int, int]]
    # 1-based inclusive (start, end) ranges covering every line exactly once
def ingest_lines(root: Path, rel_path: str, kind: Literal["code", "text_file"]) -> IngestResult
def read_lines(root: Path, rel_path: str, start: int, end: int) -> str
    # exact text of lines start..end, for resolution checks
```

## 4. Behavior
- **Decoding:** bytes containing a NUL byte → error `binary file`. Else UTF-8 (BOM stripped), fallback latin-1. Files over `MAX_FILE_BYTES` → error `too large`, no chunks.
- **Lines:** `str.splitlines()` (line endings removed).
- **Ranges** (`split_lines`): from the current line `s`, the window is `s .. s+59` (clipped to the end). If that window does not reach the end of the file and contains a blank line among its last 20 lines, the range ends at the last such blank line; otherwise at the window end. Ranges are contiguous, non-overlapping, and cover every line.
- **Chunk:** ID `file#LA-B`, location `line_start=A, line_end=B`, text = lines A..B joined with `\n` (exact, no line numbers), kind `code` or `text_file`, `meta={"n_lines": total lines in file}`.
- Empty file (no lines) → no chunks, no error.
- `read_lines` returns exactly the chunk text for the chunk's range.
- Errors are recorded in `IngestResult.errors`, never raised.

## 5. Dependencies
- `ai-robotix-hackathon-ae1.1`, `ai-robotix-hackathon-ae1.4` (`IngestResult`).

## 6. Acceptance criteria
- [ ] Fixture code file chunked; every line range resolves to the exact lines.
- [ ] Starter `.Rd`, `DESCRIPTION`, `LICENSE`, `README.md` files chunked as `text_file`.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_code.py` | `split_lines` on 150 lines w/o blanks | (1,60),(61,120),(121,150) |
| | blank line at 50 | first range (1,50) |
| | fixture `tests/fixtures/analysis.R` | chunks' text == `read_lines` of range == file lines |
| | empty, binary, too-large files | no chunks / errors |

## 8. Open questions
- None.
