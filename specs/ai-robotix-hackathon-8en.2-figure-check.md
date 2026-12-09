# Spec: Figure check with vision

- **Beads ID:** `ai-robotix-hackathon-8en.2` (file name: `specs/ai-robotix-hackathon-8en.2-figure-check.md`)
- **Epic:** `ai-robotix-hackathon-8en` · **Architecture:** `notes/architecture.md` § checks
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
The hackathon asks the system to check figures against the paper's claims. So far the pipeline reads only figure captions, never the figure itself.

This adds a `figures` stage. For a few claims that rest on a figure, it renders the PDF page holding that figure and asks a vision model whether what the figure shows agrees with the claim and with the numbers in the text. The judge receives the result as evidence. The dossier lists each figure check under "Data and code check", citing the figure caption with page and figure number.

Budget matters: at most 3 checks per paper, one page image each, modest resolution, and low effort.

## 2. Scope
**In:**
- Claim selection by code.
- Page rendering with pymupdf.
- One vision call per selected claim.
- `05_figures.json`.
- Judge evidence lines.
- Dossier data checks.

**Out:**
- Extracting figure pixels or bounding boxes.
- Digitizing plots.
- Figures that exist only in supplements. Supplement PDFs are checked only if their caption chunk is in the store, like the main paper.
- Changing the plan stage. The plan stays as it is, so existing plans are not rerun.

## 3. Interfaces
```python
# reviewer/schemas.py: additions
FigureStatus = Literal["consistent", "inconsistent", "unreadable", "could_not_run"]
class FigureValue(BaseModel):
    name: str; claimed: str = ""; read_from_figure: str = ""
class FigureCheck(BaseModel):
    claim_id: str
    caption_id: str                    # figure caption chunk ID (the citation target)
    page: int                          # 1-based page of the caption (rendered)
    figure_page: int | None = None     # separate figure page also rendered, if any
    status: FigureStatus
    observation: str = ""              # what the figure shows, in the model's words
    values: list[FigureValue] = []
    refused: bool = False
    notes: list[str] = []
class FigureChecks(BaseModel):         # 05_figures.json
    items: list[FigureCheck] = []
    notes: list[str] = []
    def for_claim(self, claim_id) -> FigureCheck | None

# reviewer/checks/figures.py
FIGURES_FILENAME = "05_figures.json"; MAX_FIGURE_CLAIMS = 3; DPI = 100; MAX_SIDE = 1400
def select_figure_claims(claims, plan, crosschecks, store, repro=None) -> list[tuple[Claim, Chunk]]   # pure
def render_page(pdf_path: Path, page: int, dpi=DPI, max_side=MAX_SIDE) -> bytes          # PNG bytes
def figure_pages(pdf_path: Path) -> list[int]                                             # image-only pages
def separate_figure_page(pdf_path, caption, store) -> int | None
def check_figure(claim, caption, paper_dir, *, meter, crosscheck=None) -> FigureCheck   # renders, then calls
def figures(ctx) -> FigureChecks                                                          # the stage
def load_figures(ctx) -> FigureChecks | None
def figure_checks(f: FigureChecks, store) -> list[DataCheck]                              # for the dossier

# reviewer/llm/gateway.py: Gateway.call gains  images: list[bytes] | None = None  (PNG)
# reviewer/llm/prompts/figures.md
```

## 4. Behavior
- **Selection (code, deterministic).**
  - Candidates are claims that point to a `figure_caption` chunk, in this order:
    1. the plan's `figure_check` items, through their `data_ids`;
    2. the claim's own citations;
    3. its cross-check mentions.
  - A claim takes the first figure caption found. At most `MAX_FIGURE_CLAIMS` claims, in that priority and then in claim order. Each claim is checked once.
  - Claims whose reproduction already gave `match` or `mismatch` are not skipped, since a figure can still disagree with the data. They rank after all other candidates, so unsettled claims get the slots first.
  - The figure is looked for on the caption's page (`location.page`), in the caption's `location.file` under the paper folder.
  - **Separate figure pages** (found on Parsons, notes/failures.md F5): manuscript-style PDFs put the figures on image-only pages at the end, apart from their captions. The rule:
    - A page is a *figure page* when it has fewer than 200 characters of text and either an image covering at least 25% of the page or at least 20 vector drawings.
    - The figure pages count only if their number equals the number of distinct figure numbers among the file's `figure_caption` chunks, and the caption's page is not itself a figure page.
    - When they count, the figure page at the same rank as the caption's figure number goes along as a second image, after the caption page.
    - Otherwise only the caption page is sent.
- **Rendering.** pymupdf renders the whole page at `DPI`, scaled down so the longer side is at most `MAX_SIDE` pixels, as PNG. A missing file or page gives `could_not_run`, with a note, and no model call.
- **Model call.** One per claim: `tier="strong"`, `effort="low"`, `max_tokens=8000`, `system=figures.md`.
  - The content holds the page image (two images when a separate figure page applies; the text then says which is which), then the text: claim ID and text, the caption text, and the claim's cross-check mentions (value name, value and evidence ID).
  - Output (`ModelFigure`): `status` (consistent | inconsistent | unreadable), `observation` (at most 3 sentences), and `values` ([{name, claimed, read_from_figure}]).
  - **Prompt rules:**
    - Read only what is visible on the page. Plot readings are approximate, so call something inconsistent only when the difference is clearly larger than reading error, or the direction or ordering differs.
    - Use `unreadable` if the figure is not on the page, or is too small or ambiguous to read.
    - Do not use outside knowledge.
- **Failures.** A refusal or `LlmError` gives `could_not_run`, with a note. The stage is `tolerant` and never fails a paper. No candidates means an empty `FigureChecks` with no note.
- **Stage.** It runs as `figures`, version 2 (separate figure pages), with output `05_figures.json` and inputs (ingest, understand, plan, reproduce, crosscheck). It uses the LLM and is tolerant. It comes after `crosscheck` and before `judge`. The judge (v4) and dossier (v7) add `figures` to their inputs.
- **Judge evidence.** In `evidence_block`, each checked claim gets this line:
  `Figure check (vision, approximate; page N, caption [caption_id]): <status>. <observation> Values: name claimed X, read Y; …`
- **Dossier data checks.** `clean_judgment` appends one `DataCheck` per figure check:
  - The text is `"<claim_id>: Figure check (vision, approximate): <observation> Values: …"`.
  - The status maps consistent → verified, inconsistent → failed, and unreadable or could_not_run → could_not_run.
  - The citation is the caption chunk, quoting its first sentence or its first 25 words. The quote must be an exact substring of the chunk text. The rendered location reads `paper.pdf, p.N, Fig. K`.
- **Judge prompt** (`judge.md`): figure checks are approximate visual readings. A consistent figure is supporting evidence. An inconsistent one is a reason to examine the claim, and by itself never makes a claim Contradicted unless the text or data agree with it. Do not repeat figure checks in `data_code_checks`.
- **Cost.** Recorded through the meter under stage `figures`. That's about 1.5k image tokens plus 1k text in and up to about 1.5k out per check: roughly $0.05 per check, and at most about $0.15 per paper.

## 5. Dependencies
- Plan (`o0q.1`), cross-check (`o0q.2`), reproduce (`het.4`), judge (`o0q.4`), gateway, and the pymupdf renderer.

## 6. Acceptance criteria
- [ ] Offline: selection picks figure-cited claims, honours the cap and ranks settled reproductions last; rendering gives a PNG within `MAX_SIDE`; the fake model reply produces a `FigureCheck` and a cited `DataCheck` that passes the citation gate.
- [ ] Offline: a missing page gives `could_not_run` without a model call; a refusal gives `could_not_run`.
- [ ] Live (user approval, one paper): figure checks with page + figure citations; cost within the cap.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_figures.py` | selection: plan figure_check, claim citation, mention; cap of 3; matched reproduction ranked last | order and count as specified |
| | `render_page` on the fake paper PDF | PNG bytes; longer side ≤ `MAX_SIDE` |
| | separate figure pages: PDF with 2 captions on text pages and 2 image-only pages at the end | Fig 2 → last page; two images sent; count mismatch → none |
| | `check_figure` with a fake reply | status, values, observation; image block sent in the request |
| | missing page | `could_not_run`, no request |
| | refusal | `could_not_run`, `refused=True` |
| | `figure_checks` → gate | citation passes `check_citation`; status mapping |
| | judge `evidence_block` with figures | contains the "Figure check (vision" line |
| | pipeline `--no-llm` / stage list | the stage list includes `figures`; counts updated |

## 8. Open questions
- None.
