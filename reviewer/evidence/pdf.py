"""PDF chunking: text blocks and captions with stable evidence IDs.

Spec: specs/ai-robotix-hackathon-ae1.3-pdf-chunking.md
Reading order and page furniture: specs/ai-robotix-hackathon-ae1.9-pdf-columns.md
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pymupdf
from pydantic import BaseModel, Field

from reviewer.schemas import Chunk, Location

MARGIN_BAND = 0.08          # top/bottom fraction of page height
EDGE_BAND = 0.07            # left/right fraction of page width (rotated watermarks)
COLUMN_MIN_CHARS = 100
COLUMN_MIN_TOTAL = 400
COLUMN_MAX_WIDTH = 0.6
COLUMN_GROUP_GAP = 0.05
COLUMN_TOL = 0.02


@dataclass(frozen=True)
class RawBlock:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    rotated: bool = False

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


def furniture_key(text: str) -> str:
    """Text with digits and whitespace removed, lowercased (page numbers vary)."""
    return re.sub(r"[\d\s]+", "", text).lower()


def _in_margin(b: RawBlock, height: float) -> bool:
    return b.y1 <= MARGIN_BAND * height or b.y0 >= (1 - MARGIN_BAND) * height


def find_furniture(
    pages: list[list[RawBlock]], heights: list[float], widths: list[float]
) -> list[set[int]]:
    """Per page, indices of running headers/footers, page numbers and edge watermarks."""
    pages_with_key: Counter[str] = Counter()
    for blocks, h in zip(pages, heights):
        keys = {furniture_key(b.text) for b in blocks if _in_margin(b, h)}
        pages_with_key.update(k for k in keys if k)
    out: list[set[int]] = []
    for blocks, h, w in zip(pages, heights, widths):
        found: set[int] = set()
        for i, b in enumerate(blocks):
            margin = _in_margin(b, h)
            key = furniture_key(b.text)
            if margin and key and pages_with_key[key] >= 2:
                found.add(i)
            elif margin and b.text.strip().isdigit():
                found.add(i)
            elif b.rotated and (b.x1 <= EDGE_BAND * w or b.x0 >= (1 - EDGE_BAND) * w):
                found.add(i)
        out.append(found)
    return out


def detect_columns(blocks: list[RawBlock], page_width: float) -> list[float]:
    """Sorted left edges of text columns (empty or one value: single column)."""
    cands = sorted(
        (b.x0, len(b.text)) for b in blocks
        if not b.rotated
        and len(b.text) >= COLUMN_MIN_CHARS
        and (b.x1 - b.x0) <= COLUMN_MAX_WIDTH * page_width
    )
    groups: list[list[tuple[float, int]]] = []
    for x, n in cands:
        if groups and x - groups[-1][-1][0] < COLUMN_GROUP_GAP * page_width:
            groups[-1].append((x, n))
        else:
            groups.append([(x, n)])
    return [g[0][0] for g in groups if sum(n for _, n in g) >= COLUMN_MIN_TOTAL]


def order_blocks(blocks: list[RawBlock], page_width: float) -> list[RawBlock]:
    """Reading order for 1-, 2- and 3-column pages (body blocks only)."""
    key = lambda b: (b.y0, b.x0)  # noqa: E731
    edges = detect_columns(blocks, page_width)
    if len(edges) < 2:
        return sorted(blocks, key=key)
    tol = COLUMN_TOL * page_width

    def column(b: RawBlock) -> int:
        col = 0
        for i, e in enumerate(edges):
            if b.x0 >= e - tol:
                col = i
        return col

    full = sorted(
        (b for b in blocks if column(b) == 0 and b.x1 > edges[-1] + tol), key=key
    )
    full_ids = {id(b) for b in full}
    centres = [(b.y0 + b.y1) / 2 for b in full]

    def band(b: RawBlock) -> int:
        c = (b.y0 + b.y1) / 2
        return sum(1 for fc in centres if fc <= c)

    rest = [b for b in blocks if id(b) not in full_ids]
    out: list[RawBlock] = []
    for k in range(len(full) + 1):
        in_band = [b for b in rest if band(b) == k]
        for col in range(len(edges)):
            out.extend(sorted((b for b in in_band if column(b) == col), key=key))
        if k < len(full):
            out.append(full[k])
    return out


def _page_blocks(page: pymupdf.Page) -> list[RawBlock]:
    out: list[RawBlock] = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        lines = b.get("lines", [])
        raw = "\n".join("".join(s["text"] for s in ln.get("spans", [])) for ln in lines)
        text = normalize_text(raw)
        if not text:
            continue
        rotated = any(abs(ln["dir"][0] - 1) > 1e-3 or abs(ln["dir"][1]) > 1e-3 for ln in lines)
        x0, y0, x1, y1 = b["bbox"]
        out.append(RawBlock(x0, y0, x1, y1, text, rotated))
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
        pages = [doc[i] for i in range(doc.page_count)]
        blocks = [_page_blocks(p) for p in pages]
        furniture = find_furniture(
            blocks, [p.rect.height for p in pages], [p.rect.width for p in pages]
        )
        for pno, (page, page_blocks, furn) in enumerate(zip(pages, blocks, furniture)):
            n = pno + 1
            if not page_blocks:
                result.needs_ocr.append(n)
                continue
            body = [b for i, b in enumerate(page_blocks) if i not in furn]
            extra = sorted(
                (b for i, b in enumerate(page_blocks) if i in furn), key=lambda b: (b.y0, b.x0)
            )
            ordered = [(b, False) for b in order_blocks(body, page.rect.width)]
            ordered += [(b, True) for b in extra]
            seen: set[tuple[str, str]] = set()
            for m, (b, is_furniture) in enumerate(ordered, 1):
                meta: dict = {
                    "bbox": [round(b.x0, 1), round(b.y0, 1), round(b.x1, 1), round(b.y1, 1)]
                }
                if is_furniture:
                    meta["furniture"] = True
                cap = None if is_furniture else detect_caption(b.text)
                kind = "text"
                loc = Location(file=rel_path, page=n, block=m)
                if cap:
                    ckind, label, is_main = cap
                    kind = f"{ckind}_caption"
                    meta["label"] = label
                    num = re.search(r"\d+$", label).group()  # type: ignore[union-attr]
                    if is_main and (ckind, num) not in seen:
                        seen.add((ckind, num))
                        loc = Location(file=rel_path, page=n, **{ckind: int(num)})
                result.chunks.append(
                    Chunk(id=loc.to_id(), kind=kind, location=loc, text=b.text, meta=meta)
                )
    except Exception as exc:  # noqa: BLE001
        result.error = f"error while reading PDF: {exc}"
    finally:
        doc.close()
    return result
