# Spec: Dossier renderer (JSON to Markdown)

- **Beads ID:** `ai-robotix-hackathon-26p.2` (file name: `specs/ai-robotix-hackathon-26p.2-renderer.md`)
- **Epic:** `ai-robotix-hackathon-26p` · **Architecture:** `notes/architecture.md` § Overview stage 8 (RENDER), § Data contracts
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
`dossier.json` is the canonical review; `dossier.md` is rendered from it with the 7 sections the hackathon requires, always present even when empty, and with every citation shown as the paper ID plus an exact, resolved location and its quote. This is what judges read; traceability (25 pts) is judged here.

## 2. Scope
**In:** small `Dossier` schema extensions needed by the 7 sections (amends `ae1.1`), Jinja2 template, render and write functions, a template-free fallback renderer.
**Out:** deciding content (understand/judge stages); dropping invalid citations (verification gate `9lz`); the collection summary (`8en.1`).

## 3. Interfaces
```python
# reviewer/schemas.py (additions)
class Recommendation(str, Enum):
    ACCEPT = "Accept"; MINOR = "Minor revision"; MAJOR = "Major revision"; REJECT = "Reject"
Confidence = Literal["low", "medium", "high"]
DataCheckStatus = Literal["verified", "failed", "could_not_run"]

class DataCheck(BaseModel):
    text: str
    status: DataCheckStatus
    citations: list[Citation] = []

class Dossier(BaseModel):            # changed fields only
    data_code_checks: list[DataCheck] = []          # was list[Finding]
    recommendation: Recommendation | None = None    # was str | None
    confidence: Confidence | None = None            # new
    recommendation_rationale: str = ""              # new

# reviewer/render/render.py
def format_citation(c: Citation, paper_id: str, store: EvidenceStore | None) -> str
def render_markdown(dossier: Dossier, store: EvidenceStore | None = None) -> str     # Jinja2
def render_fallback(dossier: Dossier, extra_notes: list[str] | None = None) -> str  # plain, no store; extra_notes go to Pipeline notes
def write_dossier(dossier: Dossier, out_dir: Path, store: EvidenceStore | None = None) -> tuple[Path, Path]
# template: reviewer/render/dossier.md.j2
```

## 4. Behavior
**Layout of `dossier.md`** (headings fixed, in this order):
```
# Review dossier: <title or paper_id>
Paper ID: `<paper_id>`
## 1. Summary
## 2. Main claims          numbered list "C1. text"
## 3. Evidence check       per claim: "**C1 — <Verdict>.** rationale" + citation bullets
## 4. Data and code check  three sub-lists: Verified / Failed / Could not run
## 5. Reporting gaps       "### Documented problems" (reporting_gaps) and "### Missing information" (missing_information)
## 6. Questions for the authors   numbered
## 7. Recommendation       "**<Recommendation>** (confidence: <confidence>)" + rationale
## Pipeline notes          only when errors exist: bullet per error
```
- **Empty sections** show a fixed sentence instead of disappearing: summary `_No summary available._`; claims `_No claims were extracted._`; evidence check `_No claims to assess._`; data/code `_No data or code checks were run._`; each gap sub-list `_None identified._`; questions `_None._`; recommendation `**Not determined** (confidence: not stated)` plus `_The review could not reach a recommendation; see pipeline notes._` when there is no rationale.
- **Citations** (`format_citation`): `` `<paper_id>` · <location> — "<quote>" `` where location is `store.resolve(id).location.render()` when the ID resolves, else `<evidence_id> (unresolved)`. Quotes are cut to 300 characters with `…`. Empty quote → no quote part. A citation with `verified is False` is rendered with the suffix ` (not verified)`.
- Summary citations are listed under the summary as `Sources:` bullets.
- Text fields are inserted as-is (Markdown allowed); newlines in single-line fields (claim text, verdict rationale first line) are kept.
- `render_fallback` produces the same headings and empty-section sentences using only the dossier (citations as raw IDs), with no Jinja2, so it works even if the template is broken.
- `write_dossier` writes `dossier.json` (`model_dump_json(indent=2)`) and `dossier.md` (UTF-8) into `out_dir` (created), each via a temporary file then rename (atomic). If `render_markdown` raises, `render_fallback` is used and the error message is appended to the Markdown's Pipeline notes (not to the JSON).
- Output is deterministic (no timestamps).

## 5. Dependencies
- `ai-robotix-hackathon-ae1.1` (schemas), `ae1.7` (`EvidenceStore.resolve`). Jinja2 (template shipped via package data `render/*.j2`).

## 6. Acceptance criteria
- [ ] A full dossier (claims, all verdicts, data checks of every status, gaps, questions, recommendation) and an empty dossier both render; all 7 numbered sections are always present.
- [ ] Citations render as paper ID + resolved location + quote; unknown IDs marked `(unresolved)`.
- [ ] Fallback renderer output has the same 7 headings.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_render.py` | empty `Dossier(paper_id="x")` | 7 headings, empty-section sentences, no Pipeline notes |
| | full dossier + store from fake paper | verdict lines, location `paper.pdf, p.1, Table 1`, quote, sub-lists, recommendation + confidence |
| | unknown citation ID; `verified=False` | `(unresolved)`; `(not verified)` |
| | dossier with errors | Pipeline notes section |
| | `render_fallback` | same headings |
| | `write_dossier` | both files; JSON round-trips to the same `Dossier` |
| | template rendering raises (monkeypatched) | fallback Markdown written, note included |

## 8. Open questions
- None.
