# Spec: Schemas: chunks, evidence IDs, citations, claims, dossier

- **Beads ID:** `ai-robotix-hackathon-ae1.1` (file name: `specs/ai-robotix-hackathon-ae1.1-schemas.md`)
- **Epic:** `ai-robotix-hackathon-ae1` · **Architecture:** `notes/architecture.md` § 1. Evidence store
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
One module of Pydantic v2 models shared by every stage: evidence IDs and locations, chunks, citations, claims, verdicts and a minimal dossier. Evidence IDs are the contract that makes "the model never invents a location" possible: ingestion produces them, the model cites them, code resolves and checks them.

## 2. Scope
**In:**
- Evidence ID grammar, parse and format.
- `Location` with human-readable rendering.
- `Chunk`, `Citation`, `Claim`, `Verdict`, `Finding`, `ClaimAssessment`, `Dossier`.

**Out:**
- Stage-specific schemas (plan, checks, judgment): added by those stages' issues.
- External/fetched evidence (`ext/...` IDs): `ai-robotix-hackathon-8en.3`.
- Dossier rendering: `ai-robotix-hackathon-26p.2` (may extend `Dossier`).

## 3. Interfaces
```python
# reviewer/schemas.py
EvidenceID = str  # alias, documented grammar below

class Location(BaseModel):
    file: str                      # path relative to the paper folder, "/" separators
    page: int | None = None        # 1-based PDF page
    block: int | None = None       # 1-based text block on the page
    table: int | None = None       # table number from its caption
    figure: int | None = None      # figure number from its caption
    sheet: str | None = None       # spreadsheet sheet / CSV table name
    obj: str | None = None         # R data object name
    line_start: int | None = None  # 1-based, inclusive
    line_end: int | None = None    # inclusive
    def to_id(self) -> EvidenceID: ...
    def render(self) -> str: ...

def parse_evidence_id(eid: str) -> Location   # raises ValueError if malformed
def format_evidence_id(loc: Location) -> EvidenceID

ChunkKind = Literal["text", "table_caption", "figure_caption", "table", "rdata", "code", "text_file"]

class Chunk(BaseModel):
    id: EvidenceID
    kind: ChunkKind
    location: Location
    text: str
    meta: dict[str, Any] = {}

class Citation(BaseModel):
    evidence_id: EvidenceID
    quote: str
    verified: bool | None = None   # set by the verification gate, never by the model

class Verdict(str, Enum):
    VERIFIED = "Verified"; CONTRADICTED = "Contradicted"; CANNOT_BE_ASSESSED = "Cannot be assessed"

class Claim(BaseModel):
    id: str            # "C1", "C2", ...
    text: str
    citations: list[Citation] = []

class Finding(BaseModel):
    text: str
    citations: list[Citation] = []

class ClaimAssessment(BaseModel):
    claim: Claim
    verdict: Verdict = Verdict.CANNOT_BE_ASSESSED
    rationale: str = ""
    citations: list[Citation] = []

class Dossier(BaseModel):
    paper_id: str
    title: str | None = None
    summary: str = ""
    summary_citations: list[Citation] = []
    claims: list[ClaimAssessment] = []
    data_code_checks: list[Finding] = []
    reporting_gaps: list[Finding] = []
    missing_information: list[Finding] = []
    questions: list[str] = []
    recommendation: str | None = None
    errors: list[str] = []
```

## 4. Behavior
**Evidence ID grammar:** `<file>` or `<file>#<fragment>`, fragment one of:

| Fragment | Location fields | Rendered |
|---|---|---|
| (none) | file | `README.md` |
| `pN` | page | `paper.pdf, p.N` |
| `pN.bM` | page, block | `paper.pdf, p.N` |
| `pN.tabK` | page, table | `paper.pdf, p.N, Table K` |
| `pN.figK` | page, figure | `paper.pdf, p.N, Fig. K` |
| `sheet:Name` | sheet (any text, may contain spaces) | `data/x.xlsx, sheet Name` |
| `obj:Name` | obj | `data/x.rda, object Name` |
| `LA-B` | line_start, line_end | `code/a.R, L40–62` |

- Parsing finds the first `#` whose remainder is a valid fragment, so `#` inside a sheet name still parses. A file part that is empty, or a remainder after `#` that matches no fragment, raises `ValueError`.
- Numbers are positive integers; `LA-B` requires `A <= B`.
- `format_evidence_id(parse_evidence_id(s)) == s` for every valid `s`.
- `Location` fields that do not form one of the shapes above (e.g. `block` without `page`) → `format_evidence_id` raises `ValueError`.
- All models round-trip through `model_dump_json` / `model_validate_json`. `Citation`, `Claim`, `Finding`, `ClaimAssessment`, `Dossier` produce a JSON schema via `model_json_schema()` (no arbitrary types), so they can serve as structured-output schemas.

## 5. Dependencies
- `ai-robotix-hackathon-4g6.1` (package scaffold, done). Library: pydantic ≥ 2.6.

## 6. Acceptance criteria
- [ ] Models validate round-trip JSON.
- [ ] Evidence ID parse/format tested for every fragment shape, including sheet names with spaces and `#`, and malformed IDs.
- [ ] `Location.render()` gives the strings in the table above.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_schemas.py` | parse/format each fragment shape | round-trips, correct fields |
| | `data/S.xlsx#sheet:Table S1`, sheet `a#b` | sheet parsed with space / `#` |
| | malformed: `""`, `#p1`, `x.pdf#p0`, `x.pdf#q3`, `x#L9-3` | `ValueError` |
| | `render()` per shape | strings from §4 table |
| | Dossier with claims and citations | JSON round-trip equal; JSON schema generated |

## 8. Open questions
- Amended by `26p.2`: `DataCheck`, `Recommendation`, `Confidence`; `Dossier.data_code_checks` is `list[DataCheck]`, `recommendation` is a `Recommendation`, plus `confidence` and `recommendation_rationale`.
- None blocking. The understand/judge stages may add fields (e.g. reported values per claim).
