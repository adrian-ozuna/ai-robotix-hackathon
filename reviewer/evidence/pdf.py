"""PDF chunking: text blocks and captions with stable evidence IDs.

Spec: specs/ai-robotix-hackathon-ae1.3-pdf-chunking.md
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import pymupdf
from pydantic import BaseModel, Field

from reviewer.schemas import Chunk, Location

Block = tuple[float, float, float, float, str]

_WS_RE = re.compile(r"\s+")
_CAPTION_RE = re.compile(
    r"^(?P<prefix>Extended Data |Supplementary |Suppl\. )?"
    r"(?P<word>Table|TABLE|Tab\.|Figure|FIGURE|Fig\.|Fig|FIG\.)\s*"
    r"(?P<num>S?\d+)"
    r"(?=\s*[.:|(]|$|\s+[A-Z])"
)


class PdfResult(BaseModel):
    file: str
    pages: int = 0
    chunks: list[Chunk] = Field(default_factory=list)
    needs_ocr: list[int] = Field(default_factory=list)
    error: str | None = None


def normalize_text(raw: str) -> str:
    """Join lines (no space after a trailing hyphen) and collapse whitespace."""
    lines = [ln.strip() for ln in raw.splitlines()]
    out = ""
    for ln in lines:
        if not ln:
            continue
        if not out:
            out = ln
        elif out.endswith("-"):
            out += ln
        else:
            out += " " + ln
    return _WS_RE.sub(" ", out).strip()


def detect_caption(text: str) -> tuple[Literal["table", "figure"], str, bool] | None:
    """Return (kind, label, is_main) if text starts like a table/figure caption."""
    m = _CAPTION_RE.match(text)
    if not m:
        return None
    word = m.group("word")
    kind: Literal["table", "figure"] = "table" if word.lower().startswith("tab") else "figure"
    prefix = m.group("prefix") or ""
    num = m.group("num")
    label = f"{prefix}{word} {num}"
    is_main = not prefix and not num.startswith("S")
    return kind, label, is_main


def order_blocks(blocks: list[Block], page_width: float) -> list[Block]:
    """Column-aware reading order for 1- and 2-column pages."""
    mid = page_width / 2
    tol = 0.04 * page_width
    left: list[Block] = []
    right: list[Block] = []
    span: list[Block] = []
    for b in blocks:
        x0, _, x1, _, _ = b
        if x1 <= mid + tol:
            left.append(b)
        elif x0 >= mid - tol:
            right.append(b)
        else:
            span.append(b)
    span.sort(key=lambda b: (b[1], b[0]))
    span_centres = [(b[1] + b[3]) / 2 for b in span]

    def band(b: Block) -> int:
        c = (b[1] + b[3]) / 2
        return sum(1 for sc in span_centres if sc <= c)

    out: list[Block] = []
    key = lambda b: (b[1], b[0])  # noqa: E731
    for k in range(len(span) + 1):
        out.extend(sorted((b for b in left if band(b) == k), key=key))
        out.extend(sorted((b for b in right if band(b) == k), key=key))
        if k < len(span):
            out.append(span[k])
    return out


def chunk_pdf(root: Path, rel_path: str) -> PdfResult:
    """Chunk one PDF (path relative to the paper folder). Never raises on bad input."""
    result = PdfResult(file=rel_path)
    try:
        doc = pymupdf.open(Path(root) / rel_path)
    except Exception as exc:  # noqa: BLE001
        result.error = f"cannot open PDF: {exc}"
        return result
    try:
        if doc.needs_pass:
            result.error = "PDF is password-protected"
            return result
        result.pages = doc.page_count
        for pno in range(doc.page_count):
            page = doc[pno]
            n = pno + 1
            raw = []
            for b in page.get_text("blocks"):
                if b[6] != 0:
                    continue
                text = normalize_text(b[4])
                if text:
                    raw.append((b[0], b[1], b[2], b[3], text))
            if not raw:
                result.needs_ocr.append(n)
                continue
            seen: set[tuple[str, str]] = set()
            for m, (x0, y0, x1, y1, text) in enumerate(order_blocks(raw, page.rect.width), 1):
                meta: dict = {"bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)]}
                cap = detect_caption(text)
                kind = "text"
                loc = Location(file=rel_path, page=n, block=m)
                if cap:
                    ckind, label, is_main = cap
                    kind = f"{ckind}_caption"
                    meta["label"] = label
                    num = re.search(r"\d+$", label).group()  # type: ignore[union-attr]
                    key = (ckind, num)
                    if is_main and key not in seen:
                        seen.add(key)
                        loc = Location(file=rel_path, page=n, **{ckind: int(num)})
                result.chunks.append(
                    Chunk(id=loc.to_id(), kind=kind, location=loc, text=text, meta=meta)
                )
    except Exception as exc:  # noqa: BLE001
        result.error = f"error while reading PDF: {exc}"
    finally:
        doc.close()
    return result
