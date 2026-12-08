# Spec: PDF chunker: N-column reading order and page furniture

- **Beads ID:** `ai-robotix-hackathon-ae1.9` (file name: `specs/ai-robotix-hackathon-ae1.9-pdf-columns.md`)
- **Epic:** `ai-robotix-hackathon-ae1` · **Architecture:** `notes/architecture.md` § 1. Evidence store
- **Status:** implemented
- **Amends:** `specs/ai-robotix-hackathon-ae1.3-pdf-chunking.md` §4.3 (reading order). Findings: `specs/ai-robotix-hackathon-ae1.8-chunking-quality.md` §8.

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Read PDF pages in true reading order for 1-, 2- and 3-column layouts, and move running headers, footers, page numbers and edge watermarks to the end of each page (tagged), so that text continuing across a column break ends up in adjacent chunks. This fixes Cohen (Science, 3 columns) and the footer/sidebar interruptions found in spike `ae1.8`.

## 2. Scope
**In:** column detection per page, furniture detection per document, new ordering, `meta.furniture` tag, store version bump.
**Out:** merging blocks across column breaks (verification `9lz.1` handles spanning quotes); hiding furniture/tiny blocks from prompts (`2s4.5`); figure-label detection.

## 3. Interfaces
```python
# reviewer/evidence/pdf.py
@dataclass(frozen=True)
class RawBlock:
    x0: float; y0: float; x1: float; y1: float
    text: str              # normalized
    rotated: bool          # any line with direction other than (1, 0)

def furniture_key(text: str) -> str               # lowercase, digits and whitespace removed
def find_furniture(pages: list[list[RawBlock]], heights: list[float], widths: list[float]) -> list[set[int]]
    # per page, indices of furniture blocks
def detect_columns(blocks: list[RawBlock], page_width: float) -> list[float]
    # sorted column left edges; [] or one value = single column
def order_blocks(blocks: list[RawBlock], page_width: float) -> list[RawBlock]   # body blocks only
```
`chunk_pdf` keeps its signature and `PdfResult`. `reviewer/evidence/store.py`: `STORE_VERSION = 2` (block IDs change once).

## 4. Behavior
**Extraction.** `page.get_text("dict")`; each text block's text is its lines joined with `\n` (spans of a line concatenated), then `normalize_text` as before. Rotated = any line `dir` not ≈ (1, 0). Image blocks and empty blocks dropped.

**Furniture** (`find_furniture`, whole document): a block is furniture if
1. it lies in a margin band (`y1 <= 0.08·H` or `y0 >= 0.92·H`) and its `furniture_key` is non-empty and occurs in a margin band on at least 2 pages; or
2. its text is only digits (page number) and it lies in a margin band; or
3. it is rotated and lies at the side edge (`x1 <= 0.07·W` or `x0 >= 0.93·W`).

**Columns** (`detect_columns`): candidate blocks are non-rotated body blocks with ≥ 100 characters and width ≤ 0.6·W. Sort their `x0`; group consecutive values closer than 0.05·W; a group whose candidates total ≥ 400 characters is a column, and its minimum `x0` is the column's left edge (a single long figure-label block, e.g. a Mathys gene list, is not a column). No column → single column.

**Order** (`order_blocks`), with left edges `e_1 < … < e_k` and `tol = 0.02·W`:
- A block's column is the last `i` with `x0 >= e_i - tol` (else column 1). It is *full-width* if `k >= 2` and it starts in column 1 and `x1 > e_k + tol`.
- Full-width blocks, sorted by `y0`, cut the page into bands; every other block belongs to the band given by its vertical centre relative to the full-width blocks' vertical centres (as in ae1.3).
- Within a band: column 1 blocks by `(y0, x0)`, then column 2, …; then the full-width block that closes the band.
- Single column: all blocks by `(y0, x0)`.

**Page output:** body blocks in that order, then furniture blocks by `(y0, x0)` with `meta["furniture"] = True`. Furniture blocks are never captions. Block numbering `bM`, captions, `needs_ocr`, determinism: unchanged from ae1.3 (a page whose only blocks are furniture is not `needs_ocr`).

## 5. Dependencies
- `ai-robotix-hackathon-ae1.3`, `ae1.7`. PyMuPDF.

## 6. Acceptance criteria
- [ ] Cohen p2 reads column 1 (`fourth, for implementation…` → `On the basis…` → `Armed with…` → `The second component…`), then column 2, then column 3; the `Downloaded from` sidebar and running header/footer are last and tagged on every page.
- [ ] Mathys p3: left-column text `…in contrast with the cell-type` is followed directly by right-column `specificity that we observed…`; footer last.
- [ ] Meigs, Parsons, Strittmatter body text still in column order; Strittmatter p1 footnotes (`Abbreviations: …`) not tagged furniture; running headers (`Medical Sciences: Strittmatter et al.`) tagged.
- [ ] All existing PDF/store tests pass (captions, OCR pages, unique and stable IDs); stores rebuilt with `store_version` 2.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_pdf.py` | synthetic 3-column page + full-width title + caption spanning cols 2–3 | col1, col2 (incl. caption), col3 order |
| | existing synthetic 2-column case (ported to `RawBlock`) | unchanged expectation |
| | `find_furniture` on 3 synthetic pages: repeated footer with page numbers, unique bottom footnote, edge rotated block | footer + rotated tagged, footnote not |
| | `detect_columns` on 1-, 2-, 3-column inputs | 1, 2, 3 edges |
| | starter set (skip if absent) | §6 |

## 8. Open questions
- Result on the starter set: Cohen p2 and Mathys p3 now read in column order; 109 furniture blocks tagged across the 5 papers (Strittmatter footnotes not tagged). Remaining interruptions are table/figure blocks inside a column (Meigs p3/p6, Strittmatter p3/p4).
- Figure-label blocks inside figures still interleave with body columns on figure pages (Mathys); they are short and handled by the prompt view (`2s4.5`).
