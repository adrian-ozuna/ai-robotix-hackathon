"""Citation checker: resolve evidence IDs and fuzzy-match quotes against the store.

Spec: specs/ai-robotix-hackathon-9lz.1-citation-checker.md
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from reviewer.evidence.store import EvidenceStore
from reviewer.schemas import Chunk, Citation, parse_evidence_id

MATCH_THRESHOLD = 90.0
MIN_FUZZY_CHARS = 12

CheckReason = Literal["ok", "unknown_id", "empty_quote", "quote_mismatch", "number_mismatch",
                      "negation_mismatch"]
MatchedIn = Literal["chunk", "chunk+next", "column"]


class CitationCheck(BaseModel):
    evidence_id: str
    quote: str
    passed: bool
    reason: CheckReason
    score: float = 0.0
    matched_in: MatchedIn | None = None
    missing_numbers: list[str] = Field(default_factory=list)


_DASHES = str.maketrans({c: "-" for c in "‐‑‒–—−"})
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})
_HYPHEN_JOIN = re.compile(r"([^\W\d_])-\s*([^\W\d_])")
_WS = re.compile(r"\s+")
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_NEGATION = re.compile(r"\b(?:not|no|nor|neither|never|without|cannot)\b")


def normalize(text: str) -> str:
    """Normalize text for matching (applied to quote and evidence alike)."""
    if not isinstance(text, str):
        return ""
    t = unicodedata.normalize("NFKC", text).replace("­", "")
    t = t.translate(_DASHES).translate(_QUOTES)
    t = _HYPHEN_JOIN.sub(r"\1\2", t)
    t = _HYPHEN_JOIN.sub(r"\1\2", t)  # overlapping matches such as "a-b-c"
    return _WS.sub(" ", t).strip().lower()


def resolve_text(evidence_id: str, store: EvidenceStore) -> tuple[Chunk, str] | None:
    """The chunk an ID points at and the text it covers, or None."""
    if not isinstance(evidence_id, str):
        return None
    chunk = store.resolve(evidence_id)
    if chunk is not None:
        return chunk, chunk.text
    try:
        loc = parse_evidence_id(evidence_id.strip())
    except ValueError:
        return None
    if loc.line_start is None or loc.line_end is None:
        return None
    for c in store.chunks:
        cl = c.location
        if (
            c.kind in ("code", "text_file")
            and cl.file == loc.file
            and cl.line_start is not None
            and cl.line_end is not None
            and cl.line_start <= loc.line_start
            and loc.line_end <= cl.line_end
        ):
            lines = c.text.split("\n")
            a, b = loc.line_start - cl.line_start, loc.line_end - cl.line_start + 1
            return c, "\n".join(lines[a:b])
    return None


def _next_chunk(chunk: Chunk, store: EvidenceStore) -> Chunk | None:
    for i, c in enumerate(store.chunks):
        if c.id == chunk.id:
            if i + 1 < len(store.chunks) and store.chunks[i + 1].location.file == chunk.location.file:
                return store.chunks[i + 1]
            return None
    return None


def _widen(nt: str, a: int, b: int) -> str:
    while a > 0 and not nt[a - 1].isspace():
        a -= 1
    while b < len(nt) and not nt[b].isspace():
        b += 1
    return nt[a:b]


def _score(nq: str, nt: str) -> tuple[float, str]:
    """Best score of the quote against the text, and the span of the text it matched."""
    if not nt:
        return 0.0, ""
    if len(nq) < MIN_FUZZY_CHARS:
        i = nt.find(nq)
        return (100.0, _widen(nt, i, i + len(nq))) if i >= 0 else (0.0, "")
    if len(nq) <= len(nt):
        al = fuzz.partial_ratio_alignment(nq, nt)
        if al is None:
            return 0.0, ""
        return float(al.score), _widen(nt, al.dest_start, al.dest_end)
    return float(fuzz.ratio(nq, nt)), nt


def _missing(pattern: re.Pattern, quote: str, span: str) -> list[str]:
    have = Counter(pattern.findall(span))
    need = Counter(pattern.findall(quote))
    return [tok for tok, n in need.items() if have[tok] < n]


def check_citation(citation: Citation, store: EvidenceStore) -> CitationCheck:
    """Check one citation. Never raises on bad input."""
    eid = citation.evidence_id if isinstance(citation.evidence_id, str) else ""
    quote = citation.quote if isinstance(citation.quote, str) else ""

    def result(reason: CheckReason, **kw) -> CitationCheck:
        return CitationCheck(evidence_id=eid, quote=quote, passed=reason == "ok", reason=reason, **kw)

    resolved = resolve_text(eid, store)
    if resolved is None:
        return result("unknown_id")
    chunk, text = resolved
    nq = normalize(quote)
    if not nq:
        return result("empty_quote")

    candidates: list[tuple[MatchedIn, str]] = [("chunk", normalize(text))]
    nxt = _next_chunk(chunk, store)
    if nxt is not None:
        candidates.append(("chunk+next", normalize(text + " " + nxt.text)))

    best, matched = 0.0, None
    for where, nt in candidates:
        s, span = _score(nq, nt)
        if s >= MATCH_THRESHOLD:
            best, matched = s, (where, span)
            break
        best = max(best, s)

    if matched is None:
        if chunk.kind in ("table", "rdata"):
            cols = chunk.meta.get("columns") or []
            if any(normalize(str(col)) == nq for col in cols):
                return result("ok", score=100.0, matched_in="column")
        return result("quote_mismatch", score=round(best, 1))

    where, span = matched
    score = round(best, 1)
    missing = _missing(_NUMBER, nq, span)
    if missing:
        return result("number_mismatch", score=score, matched_in=where, missing_numbers=missing)
    if _missing(_NEGATION, nq, span):
        return result("negation_mismatch", score=score, matched_in=where)
    return result("ok", score=score, matched_in=where)
