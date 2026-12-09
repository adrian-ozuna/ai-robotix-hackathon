"""Shared data models: evidence IDs, locations, chunks, citations, claims, dossier.

Spec: specs/ai-robotix-hackathon-ae1.1-schemas.md

Evidence ID grammar: ``<file>`` or ``<file>#<fragment>`` where fragment is one of
``pN``, ``pN.bM``, ``pN.tabK``, ``pN.figK``, ``sheet:Name``, ``obj:Name``, ``LA-B``.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

EvidenceID = str
"""An evidence ID string, e.g. ``paper.pdf#p4.b12`` (see module docstring)."""

_PAGE_RE = re.compile(r"p([1-9]\d*)(?:\.(b|tab|fig)([1-9]\d*))?")
_LINES_RE = re.compile(r"L([1-9]\d*)-([1-9]\d*)")


class Location(BaseModel):
    """Where a piece of evidence lives inside the paper folder."""

    file: str
    page: int | None = None
    block: int | None = None
    table: int | None = None
    figure: int | None = None
    sheet: str | None = None
    obj: str | None = None
    line_start: int | None = None
    line_end: int | None = None

    def to_id(self) -> EvidenceID:
        return format_evidence_id(self)

    def render(self) -> str:
        """Human-readable location, as shown in the dossier."""
        format_evidence_id(self)  # validates the shape
        parts = [self.file]
        if self.page is not None:
            parts.append(f"p.{self.page}")
            if self.table is not None:
                parts.append(f"Table {self.table}")
            elif self.figure is not None:
                parts.append(f"Fig. {self.figure}")
        elif self.sheet is not None:
            parts.append(f"sheet {self.sheet}")
        elif self.obj is not None:
            parts.append(f"object {self.obj}")
        elif self.line_start is not None:
            parts.append(f"L{self.line_start}–{self.line_end}")
        return ", ".join(parts)


def _parse_fragment(frag: str) -> dict[str, Any] | None:
    if frag.startswith("sheet:") and len(frag) > len("sheet:"):
        return {"sheet": frag[len("sheet:"):]}
    if frag.startswith("obj:") and len(frag) > len("obj:"):
        return {"obj": frag[len("obj:"):]}
    m = _PAGE_RE.fullmatch(frag)
    if m:
        out: dict[str, Any] = {"page": int(m.group(1))}
        kind, num = m.group(2), m.group(3)
        if kind:
            out[{"b": "block", "tab": "table", "fig": "figure"}[kind]] = int(num)
        return out
    m = _LINES_RE.fullmatch(frag)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a <= b:
            return {"line_start": a, "line_end": b}
    return None


def parse_evidence_id(eid: str) -> Location:
    """Parse an evidence ID into a Location. Raises ValueError if malformed."""
    if not isinstance(eid, str) or not eid:
        raise ValueError(f"empty evidence ID: {eid!r}")
    if "#" not in eid:
        return Location(file=eid)
    pos = eid.find("#")
    while pos != -1:
        file, frag = eid[:pos], eid[pos + 1:]
        fields = _parse_fragment(frag)
        if fields is not None:
            if not file:
                break
            return Location(file=file, **fields)
        pos = eid.find("#", pos + 1)
    raise ValueError(f"malformed evidence ID: {eid!r}")


def format_evidence_id(loc: Location) -> EvidenceID:
    """Format a Location as an evidence ID. Raises ValueError on an invalid shape."""
    if not loc.file:
        raise ValueError("location has no file")
    set_fields = {
        k for k in ("page", "block", "table", "figure", "sheet", "obj", "line_start", "line_end")
        if getattr(loc, k) is not None
    }
    if not set_fields:
        return loc.file
    if set_fields == {"page"}:
        return f"{loc.file}#p{loc.page}"
    if set_fields == {"page", "block"}:
        return f"{loc.file}#p{loc.page}.b{loc.block}"
    if set_fields == {"page", "table"}:
        return f"{loc.file}#p{loc.page}.tab{loc.table}"
    if set_fields == {"page", "figure"}:
        return f"{loc.file}#p{loc.page}.fig{loc.figure}"
    if set_fields == {"sheet"} and loc.sheet:
        return f"{loc.file}#sheet:{loc.sheet}"
    if set_fields == {"obj"} and loc.obj:
        return f"{loc.file}#obj:{loc.obj}"
    if set_fields == {"line_start", "line_end"} and 1 <= loc.line_start <= loc.line_end:  # type: ignore[operator]
        return f"{loc.file}#L{loc.line_start}-{loc.line_end}"
    raise ValueError(f"invalid location shape: {loc!r}")


ChunkKind = Literal[
    "text", "table_caption", "figure_caption", "table", "rdata", "code", "text_file"
]


class Chunk(BaseModel):
    """One addressable piece of evidence."""

    id: EvidenceID
    kind: ChunkKind
    location: Location
    text: str
    meta: dict[str, Any] = Field(default_factory=dict)


class Citation(BaseModel):
    """A pointer to evidence plus the exact quote it supports."""

    evidence_id: EvidenceID = Field(description="Evidence ID of the chunk being cited")
    quote: str = Field(description="Exact text copied from the cited chunk")
    verified: bool | None = Field(
        default=None, description="Set by the verification gate; leave null"
    )


class Verdict(str, Enum):
    VERIFIED = "Verified"
    CONTRADICTED = "Contradicted"
    CANNOT_BE_ASSESSED = "Cannot be assessed"


ClaimType = Literal[
    "quantitative", "comparative", "associative", "causal", "descriptive", "methodological"
]


class ReportedValue(BaseModel):
    """A value the paper reports for a claim, copied as written."""

    name: str = Field(description="What the value measures")
    value: str = Field(description="The value exactly as written in the paper")


class Claim(BaseModel):
    id: str = Field(description='Claim ID such as "C1"')
    text: str
    citations: list[Citation] = Field(default_factory=list)
    claim_type: ClaimType | None = None
    reported_values: list[ReportedValue] = Field(default_factory=list)


class Understanding(BaseModel):
    """Output of the understand stage (02_claims.json). Spec: ai-robotix-hackathon-2s4.5."""

    summary: str = ""
    summary_citations: list[Citation] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    refused: bool = False
    refusal_category: str | None = None
    notes: list[str] = Field(default_factory=list)


class Finding(BaseModel):
    text: str
    citations: list[Citation] = Field(default_factory=list)


class ClaimAssessment(BaseModel):
    claim: Claim
    verdict: Verdict = Verdict.CANNOT_BE_ASSESSED
    rationale: str = ""
    citations: list[Citation] = Field(default_factory=list)


class Recommendation(str, Enum):
    ACCEPT = "Accept"
    MINOR = "Minor revision"
    MAJOR = "Major revision"
    REJECT = "Reject"


Confidence = Literal["low", "medium", "high"]
DataCheckStatus = Literal["verified", "failed", "could_not_run"]


class DataCheck(BaseModel):
    """One data/code check: what was verified, what failed, what could not be run."""

    text: str
    status: DataCheckStatus
    citations: list[Citation] = Field(default_factory=list)


class Dossier(BaseModel):
    paper_id: str
    title: str | None = None
    summary: str = ""
    summary_citations: list[Citation] = Field(default_factory=list)
    claims: list[ClaimAssessment] = Field(default_factory=list)
    data_code_checks: list[DataCheck] = Field(default_factory=list)
    reporting_gaps: list[Finding] = Field(default_factory=list)
    missing_information: list[Finding] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    recommendation: Recommendation | None = None
    confidence: Confidence | None = None
    recommendation_rationale: str = ""
    errors: list[str] = Field(default_factory=list)


# --- E5: plan, cross-check, judgment (specs o0q.1, o0q.2, o0q.4) ---------------------------

from reviewer.checks.compare import Comparison  # noqa: E402

CheckMethod = Literal["recompute", "cross_check", "figure_check", "not_assessable"]


class ClaimPlan(BaseModel):
    claim_id: str
    method: CheckMethod
    reason: str
    data_ids: list[str] = Field(default_factory=list)


class Plan(BaseModel):
    """03_plan.json. Spec: ai-robotix-hackathon-o0q.1."""

    items: list[ClaimPlan] = Field(default_factory=list)
    refused: bool = False
    refusal_category: str | None = None
    notes: list[str] = Field(default_factory=list)

    def for_claim(self, claim_id: str) -> ClaimPlan | None:
        return next((p for p in self.items if p.claim_id == claim_id), None)


class Mention(BaseModel):
    value_name: str
    value: str
    citation: Citation


class ConsistencyIssue(BaseModel):
    text: str
    citations: list[Citation] = Field(default_factory=list)
    source: Literal["model", "comparator"] = "model"


class CrossCheck(BaseModel):
    claim_id: str
    status: Literal["consistent", "inconsistent", "single_source", "not_checked"]
    mentions: list[Mention] = Field(default_factory=list)
    comparisons: list[Comparison] = Field(default_factory=list)
    issues: list[ConsistencyIssue] = Field(default_factory=list)
    correction: str = ""
    correction_citations: list[Citation] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class CrossChecks(BaseModel):
    """04_crosscheck.json. Spec: ai-robotix-hackathon-o0q.2."""

    items: list[CrossCheck] = Field(default_factory=list)

    def for_claim(self, claim_id: str) -> CrossCheck | None:
        return next((c for c in self.items if c.claim_id == claim_id), None)


class JudgedClaim(BaseModel):
    claim_id: str
    verdict: Verdict
    rationale: str
    citations: list[Citation] = Field(default_factory=list)


class Judgment(BaseModel):
    """05_judgment.json. Spec: ai-robotix-hackathon-o0q.4."""

    claims: list[JudgedClaim] = Field(default_factory=list)
    data_code_checks: list[DataCheck] = Field(default_factory=list)
    reporting_gaps: list[Finding] = Field(default_factory=list)
    missing_information: list[Finding] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    recommendation: Recommendation | None = None
    confidence: Confidence | None = None
    recommendation_rationale: str = ""
    refused: bool = False
    refusal_category: str | None = None
    notes: list[str] = Field(default_factory=list)
    rejected_reproductions: dict[str, str] = Field(default_factory=dict)  # spec het.8


# --- E6: reproduction (specs het.3, het.4) --------------------------------------------------

ReproStatus = Literal["match", "mismatch", "not_comparable", "could_not_run"]


class ReproValue(BaseModel):
    name: str
    reported: str = ""
    recomputed: str = ""
    definition: Literal["as_reported", "different"] = "as_reported"  # spec het.6
    definition_note: str = ""
    comparison: Comparison | None = None


class Reproduction(BaseModel):
    claim_id: str
    status: ReproStatus
    summary: str = ""
    values: list[ReproValue] = Field(default_factory=list)
    script_id: str | None = None
    output_id: str | None = None
    tool_calls: int = 0
    seconds: float = 0.0
    refused: bool = False
    notes: list[str] = Field(default_factory=list)


class Reproductions(BaseModel):
    """04_reproduce.json. Spec: ai-robotix-hackathon-het.3, het.4."""

    items: list[Reproduction] = Field(default_factory=list)
    chunks: list[Chunk] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def for_claim(self, claim_id: str) -> Reproduction | None:
        return next((r for r in self.items if r.claim_id == claim_id), None)


# --- E7: collection summary (spec 8en.1) ----------------------------------------------------

from reviewer.report import LlmUsage  # noqa: E402


class CollectionCitation(BaseModel):
    paper_id: str
    evidence_id: str
    quote: str
    verified: bool | None = None


class ClaimRef(BaseModel):
    paper_id: str
    claim_id: str


class DataSource(BaseModel):
    name: str
    kind: Literal["accession", "named_resource", "repository"]
    paper_ids: list[str]
    citations: list[CollectionCitation] = Field(default_factory=list)


class CollectionItem(BaseModel):
    text: str
    paper_ids: list[str]
    claims: list[ClaimRef] = Field(default_factory=list)
    citations: list[CollectionCitation] = Field(default_factory=list)


class PaperLine(BaseModel):
    paper_id: str
    title: str | None = None
    recommendation: str | None = None
    confidence: str | None = None
    verdicts: dict[str, int] = Field(default_factory=dict)
    dossier_ok: bool = True


class CollectionSummary(BaseModel):
    """collection_summary.json. Spec: ai-robotix-hackathon-8en.1."""

    papers: list[PaperLine] = Field(default_factory=list)
    overview: str = ""
    data_sources: list[DataSource] = Field(default_factory=list)
    shared_data: list[CollectionItem] = Field(default_factory=list)
    conflicts: list[CollectionItem] = Field(default_factory=list)
    further_evidence: list[CollectionItem] = Field(default_factory=list)
    model_run: bool = False
    errors: list[str] = Field(default_factory=list)
    usage: LlmUsage | None = None


# --- E7: figure check (spec 8en.2) ---------------------------------------------------------

FigureStatus = Literal["consistent", "inconsistent", "unreadable", "could_not_run"]


class FigureValue(BaseModel):
    name: str
    claimed: str = ""
    read_from_figure: str = ""


class FigureCheck(BaseModel):
    claim_id: str
    caption_id: str
    page: int
    figure_page: int | None = None
    status: FigureStatus
    observation: str = ""
    values: list[FigureValue] = Field(default_factory=list)
    refused: bool = False
    notes: list[str] = Field(default_factory=list)


class FigureChecks(BaseModel):
    """05_figures.json. Spec: ai-robotix-hackathon-8en.2."""

    items: list[FigureCheck] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def for_claim(self, claim_id: str) -> FigureCheck | None:
        return next((f for f in self.items if f.claim_id == claim_id), None)
