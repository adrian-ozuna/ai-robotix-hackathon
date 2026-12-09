"""Understand stage: summary and main claims, each cited by evidence ID.

Spec: specs/ai-robotix-hackathon-2s4.5-understand.md
"""

from __future__ import annotations

import re
from importlib import resources

from pydantic import BaseModel, Field

from reviewer.evidence.store import EvidenceStore
from reviewer.llm.gateway import get_gateway
from reviewer.pipeline import StageContext
from reviewer.schemas import Citation, Claim, ClaimType, ReportedValue, Understanding

MIN_BLOCK_CHARS = 20
SMALL_FILE_CHARS = 5000
MAX_SUMMARY_WORDS = 150
DATA_LINES = 3
DATA_LINE_CHARS = 300

TASK = ("Extract the summary and the main claims of the paper above, "
        "following the rules in your instructions.")


# Model-facing schema: no fields that code assigns (claim IDs, verification flags).
class Quote(BaseModel):
    evidence_id: str = Field(description="Evidence ID exactly as shown in square brackets")
    quote: str = Field(description="Short span copied character for character from that chunk")


class ModelClaim(BaseModel):
    text: str
    claim_type: ClaimType
    reported_values: list[ReportedValue]
    citations: list[Quote]


class ModelUnderstanding(BaseModel):
    summary: str
    summary_citations: list[Quote]
    claims: list[ModelClaim]


def system_prompt() -> str:
    return resources.files("reviewer.llm").joinpath("prompts/understand.md").read_text(encoding="utf-8")


def _line(chunk_id: str, text: str) -> str:
    return f"[{chunk_id}] {text.strip()}"


def prompt_view(store: EvidenceStore) -> str:
    """The store as the model sees it: chunks labelled with their evidence IDs."""
    sections: list[str] = []
    main = store.main_paper
    if main:
        lines = []
        for c in store.chunks_for(main):
            if c.meta.get("furniture"):
                continue
            if c.kind == "text" and len(c.text.strip()) < MIN_BLOCK_CHARS:
                continue
            lines.append(_line(c.id, c.text))
        sections.append(f"## Paper ({main})\n\n" + "\n".join(lines))

    other: list[str] = []
    data: list[str] = []
    files = list(dict.fromkeys(c.location.file for c in store.chunks))
    fetched: list[str] = []
    for f in files:
        if f == main:
            continue
        if f.startswith("ext/"):  # spec 8en.3: fetched files are listed, not shown
            if len(fetched) < MAX_FETCHED_LINES:
                chunks = store.chunks_for(f)
                fetched.append(f"- {f} ({chunks[0].kind}, {len(chunks)} chunk(s)) [{chunks[0].id}]")
            continue
        chunks = store.chunks_for(f)
        docs = [c for c in chunks if c.kind in ("text", "table_caption", "figure_caption", "text_file")]
        pdf_text = [c for c in docs if c.kind != "text_file"]
        if pdf_text and sum(len(c.text) for c in pdf_text) > SMALL_FILE_CHARS:
            other.append(f"{f}: {len(pdf_text)} chunks, not shown")
        else:
            other += [_line(c.id, c.text) for c in pdf_text]
        other += [_line(c.id, c.text) for c in docs if c.kind == "text_file"]
        for c in chunks:
            if c.kind in ("table", "rdata", "code"):
                head = [ln[:DATA_LINE_CHARS] for ln in c.text.strip().splitlines()[:DATA_LINES]]
                data.append(f"[{c.id}] " + " | ".join(head))
    if other:
        sections.append("## Other documents\n\n" + "\n".join(other))
    if data:
        sections.append("## Data files\n\n" + "\n".join(data))
    if fetched:
        sections.append("## Files fetched from resources the paper cites\n\n" + "\n".join(fetched))
    return "\n\n".join(sections)


MAX_FETCHED_LINES = 80
_SENTENCE_END = re.compile(r"[.!?][\"')\]]?$")


def _cut_summary(summary: str) -> tuple[str, int, int]:
    words = summary.split()
    if len(words) <= MAX_SUMMARY_WORDS:
        return summary.strip(), len(words), len(words)
    kept = words[:MAX_SUMMARY_WORDS]
    end = max((i for i, w in enumerate(kept) if _SENTENCE_END.search(w)), default=None)
    if end is not None:
        cut = " ".join(kept[:end + 1])
        return cut, len(words), end + 1
    return " ".join(kept) + "…", len(words), MAX_SUMMARY_WORDS


def _citations(quotes: list[Quote], store: EvidenceStore, where: str, notes: list[str]) -> list[Citation]:
    out = []
    for q in quotes:
        eid = q.evidence_id.strip()
        if store.resolve(eid) is None:
            notes.append(f"dropped citation to unknown ID {eid} ({where})")
            continue
        out.append(Citation(evidence_id=eid, quote=q.quote))
    return out


def clean(raw: ModelUnderstanding, store: EvidenceStore) -> Understanding:
    """Code-side clean-up of the model's answer (spec §4 Clean-up)."""
    notes: list[str] = []
    summary, n_before, n_after = _cut_summary(raw.summary)
    if n_before != n_after:
        notes.append(f"summary cut from {n_before} to {n_after} words")
    summary_citations = _citations(raw.summary_citations, store, "summary", notes)
    claims: list[Claim] = []
    for i, mc in enumerate(raw.claims, start=1):
        cits = _citations(mc.citations, store, f"claim {i}", notes)
        if not cits:
            notes.append(f"dropped claim without valid citation: {mc.text[:80]}")
            continue
        claims.append(Claim(id=f"C{len(claims) + 1}", text=mc.text.strip(), citations=cits,
                            claim_type=mc.claim_type, reported_values=mc.reported_values))
    return Understanding(summary=summary, summary_citations=summary_citations,
                         claims=claims, notes=notes)


def understand(ctx: StageContext) -> Understanding:
    store = ctx.load_store()
    if store is None:
        raise RuntimeError("no evidence store")
    if not store.chunks:
        return Understanding()
    result = get_gateway().call(
        stage="understand", tier="fast", system=system_prompt(),
        context=prompt_view(store), prompt=TASK, output=ModelUnderstanding,
        max_tokens=32000, meter=ctx.meter,
    )
    if result.refused:
        category = result.refusal_category or "none"
        return Understanding(refused=True, refusal_category=result.refusal_category, notes=[
            f"model refused (category {category}); summary and claims cannot be assessed"])
    return clean(result.output, store)
