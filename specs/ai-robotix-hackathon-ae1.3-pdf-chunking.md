# Spec: PDF chunking with evidence IDs

- **Beads ID:** `ai-robotix-hackathon-ae1.3` (file name: `specs/ai-robotix-hackathon-ae1.3-pdf-chunking.md`)
- **Epic:** `ai-robotix-hackathon-ae1` · **Architecture:** `notes/architecture.md` § 1. Evidence store
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Turn every PDF in a paper folder into text-block chunks with stable IDs (`file#pN.bM`), give table and figure captions their own IDs (`file#pN.tabK`, `file#pN.figK`), and flag pages that have no text layer. This is what the model will quote and what the verification gate will match quotes against.

## 2. Scope
**In:** text extraction per page with PyMuPDF, reading order for 1- and 2-column pages, text normalization, caption detection, OCR-needed flag.
**Out:** OCR itself; rendering page images (figure check, stage 5c); table-body structure extraction; quality review (spike `ae1.8`).

## 3. Interfaces
```python
# reviewer/evidence/pdf.py
class PdfResult(BaseModel):
    file: str                 # relative path
    pages: int = 0
    chunks: list[Chunk] = []
    needs_ocr: list[int] = [] # 1-based pages with no extractable text
    error: str | None = None

def normalize_text(raw: str) -> str
def detect_caption(text: str) -> tuple[Literal["table", "figure"], str, bool] | None
    # (kind, label, is_main) e.g. ("table", "Table 3", True); ("figure", "Extended Data Fig. 1", False)
def order_blocks(blocks: list[tuple[float, float, float, float, str]], page_width: float) -> list[...]
def chunk_pdf(root: Path, rel_path: str) -> PdfResult
```
Uses `Chunk`, `Location` from `reviewer/schemas.py`. `import pymupdf` (not `fitz`).

## 4. Behavior
1. Open with `pymupdf.open`. Open failure, encrypted/password-protected file → `PdfResult(error=...)`, no chunks, no exception.
2. Per page: `page.get_text("blocks")` (default order, **not** `sort=True`, which interleaves columns); keep text blocks (type 0) whose normalized text is non-empty.
3. **Reading order** — *superseded by `specs/ai-robotix-hackathon-ae1.9-pdf-columns.md` (N columns, page furniture); original rule kept for history* (`order_blocks`): `mid = width/2`, `tol = 0.04*width`. A block is *left* if `x1 <= mid + tol`, else *right* if `x0 >= mid - tol`, else *spanning*. Spanning blocks sorted by `y0` cut the page into bands; a non-spanning block belongs to the band given by its vertical centre relative to the spanning blocks' vertical centres. Output per band: left blocks by `(y0, x0)`, then right blocks by `(y0, x0)`, then the spanning block that closes the band.
4. **Normalization**: lines joined with a space, except a line ending in `-` is joined with no space (hyphen kept); then every whitespace run (incl. tabs, NBSP) becomes one space; strip.
5. **IDs**: `M` is the 1-based position of the block in reading order on page `N`. Block → `file#pN.bM`, kind `text`.
6. **Captions** (`detect_caption`, on normalized text): regex
   `^(Extended Data |Supplementary |Suppl\. )?(Table|TABLE|Tab\.|Figure|FIGURE|Fig\.|Fig|FIG\.)\s*(S?\d+)` followed by optional whitespace and `.`, `:`, `|` or `(`; or end of text;, or whitespace + uppercase letter. Kind is `table` or `figure`; label is the matched prefix + word + number (e.g. `Fig. 1`, `Extended Data Fig. 7`).
   - *Main* caption (no prefix, number without `S`), first on its page for that kind+number → ID `file#pN.tabK` / `file#pN.figK`, kind `table_caption` / `figure_caption`.
   - Other captions (Extended Data, Supplementary, `S`-numbered, or a repeat on the same page) keep the block ID `pN.bM` with the caption kind.
   - All captions carry `meta["label"]`.
   In-text references (`Fig. 2 shows…`) do not match.
7. `meta["bbox"]`: block bbox rounded to 1 decimal.
8. A page with no kept block → page number appended to `needs_ocr`.
9. Same file → byte-identical chunk list on every run (deterministic).

## 5. Dependencies
- `ai-robotix-hackathon-ae1.1` (schemas). PyMuPDF.

## 6. Acceptance criteria
- [ ] Every page of the 5 starter papers (and supplement PDFs) is chunked or listed in `needs_ocr` (Parsons p12–13).
- [ ] Known captions found: Meigs Tables 1–4 (Table 3 on p7 and p8) and Fig. 1; Cohen Figs 1–3; Strittmatter Figs 1–4, Table 1; Parsons Figs 1–2, Tables 1–4; Mathys Figs 1–4 (+ Extended Data Figs as labelled `bM` captions).
- [ ] IDs unique within a file and identical across two runs.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_pdf.py` | `normalize_text` hyphen/tab/NBSP cases | per §4.4 |
| | `detect_caption` on caption and in-text strings | per §4.6 |
| | `order_blocks` on synthetic 2-column + spanning title/footer | left column, right column, footer last |
| | generated 2-page PDF (pymupdf, in tmp): text, `Table 1.` caption, blank page | `p1.b1`, `p1.tab1`, `needs_ocr == [2]` |
| | corrupt file | `error` set, no exception |
| | starter set (skip if absent) | §6 captions; unique + stable IDs |

## 8. Open questions
- Sentences split across blocks/pages and table bodies broken into many small blocks: measured in spike `ae1.8`.
