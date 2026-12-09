"""Figure check: render the page holding a figure and ask a vision model whether it agrees with the claim.

Spec: specs/ai-robotix-hackathon-8en.2-figure-check.md
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pymupdf
from pydantic import BaseModel

from reviewer.llm.gateway import LlmError, get_gateway
from reviewer.schemas import (
    Chunk, Citation, Claim, CrossChecks, DataCheck, FigureCheck, FigureChecks, FigureValue, Plan,
    Reproductions,
)

if TYPE_CHECKING:
    from reviewer.evidence.store import EvidenceStore
    from reviewer.pipeline import StageContext
    from reviewer.report import UsageMeter

log = logging.getLogger("reviewer")

FIGURES_FILENAME = "05_figures.json"
MAX_FIGURE_CLAIMS = 3
DPI = 100
MAX_SIDE = 1400
QUOTE_WORDS = 25


class ModelFigureValue(BaseModel):
    name: str
    claimed: str
    read_from_figure: str


class ModelFigure(BaseModel):
    status: Literal["consistent", "inconsistent", "unreadable"]
    observation: str
    values: list[ModelFigureValue]


def _caption(eid: str, store: EvidenceStore) -> Chunk | None:
    chunk = store.resolve(eid.strip().strip("[]"))
    return chunk if chunk is not None and chunk.kind == "figure_caption" else None


def select_figure_claims(claims: list[Claim], plan: Plan | None, crosschecks: CrossChecks | None,
                         store: EvidenceStore, repro: Reproductions | None = None
                         ) -> list[tuple[Claim, Chunk]]:
    settled = {r.claim_id for r in (repro.items if repro else []) if r.status in ("match", "mismatch")}
    tiers: list[list[tuple[Claim, Chunk]]] = [[], [], []]
    later: list[tuple[Claim, Chunk]] = []   # settled by a reproduction: ranked last
    for c in claims:
        p = plan.for_claim(c.id) if plan else None
        x = crosschecks.for_claim(c.id) if crosschecks else None
        sources = [
            p.data_ids if p is not None and p.method == "figure_check" else [],
            [q.evidence_id for q in c.citations],
            [m.citation.evidence_id for m in (x.mentions if x else [])],
        ]
        for tier, ids in zip(tiers, sources):
            cap = next((ch for ch in (_caption(i, store) for i in ids) if ch is not None), None)
            if cap is not None:
                (later if c.id in settled else tier).append((c, cap))
                break
    return ([item for tier in tiers for item in tier] + later)[:MAX_FIGURE_CLAIMS]


def render_page(pdf_path: Path, page: int, dpi: int = DPI, max_side: int = MAX_SIDE) -> bytes:
    """PNG of one page (1-based), at dpi, scaled down so the longer side is at most max_side."""
    with pymupdf.open(pdf_path) as doc:
        if page < 1 or page > doc.page_count:
            raise ValueError(f"page {page} not in {pdf_path.name} ({doc.page_count} pages)")
        pg = doc[page - 1]
        zoom = dpi / 72
        longest = max(pg.rect.width, pg.rect.height) * zoom
        if longest > max_side:
            zoom *= max_side / longest
        return pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


FIGURE_PAGE_TEXT = 200
FIGURE_PAGE_IMAGE_SHARE = 0.25
FIGURE_PAGE_DRAWINGS = 20


def figure_pages(pdf_path: Path) -> list[int]:
    """1-based pages that are mostly a figure: little text and a large image or many drawings."""
    out = []
    with pymupdf.open(pdf_path) as doc:
        for i, pg in enumerate(doc):
            if len(pg.get_text().strip()) >= FIGURE_PAGE_TEXT:
                continue
            area = pg.rect.width * pg.rect.height
            big = any((b[2] - b[0]) * (b[3] - b[1]) >= FIGURE_PAGE_IMAGE_SHARE * area
                      for b in (im["bbox"] for im in pg.get_image_info()))
            if big or len(pg.get_drawings()) >= FIGURE_PAGE_DRAWINGS:
                out.append(i + 1)
    return out


def separate_figure_page(pdf_path: Path, caption: Chunk, store: EvidenceStore | None) -> int | None:
    """The image-only page holding this caption's figure, for manuscript-style PDFs (spec 8en.2)."""
    fig = caption.location.figure
    if store is None or fig is None:
        return None
    numbers = sorted({c.location.figure for c in store.chunks
                      if c.kind == "figure_caption" and c.location.file == caption.location.file
                      and c.location.figure is not None})
    try:
        pages = figure_pages(pdf_path)
    except Exception:  # noqa: BLE001
        return None
    if not pages or len(pages) != len(numbers) or caption.location.page in pages:
        return None
    return pages[numbers.index(fig)]


def figure_prompt(claim: Claim, caption: Chunk, crosscheck=None, figure_page: int | None = None) -> str:
    intro = ("The image above is the page that holds the figure." if figure_page is None else
             f"Image 1 is page {caption.location.page}, which holds the caption; image 2 is page "
             f"{figure_page}, which probably holds the figure itself.")
    out = [intro, "",
           f"Claim {claim.id}: {claim.text}", "", f"Figure caption [{caption.id}]:", caption.text.strip()]
    if crosscheck is not None and crosscheck.mentions:
        out += ["", "Values the paper reports for this claim elsewhere:"]
        out += [f"- {m.value_name} = {m.value} [{m.citation.evidence_id}]" for m in crosscheck.mentions]
    out += ["", "Does the figure agree with the claim and these values? Follow your instructions."]
    return "\n".join(out)


def check_figure(claim: Claim, caption: Chunk, paper_dir: Path, *, meter: UsageMeter | None = None,
                 crosscheck=None, store: EvidenceStore | None = None) -> FigureCheck:
    page = caption.location.page or 0
    pdf = Path(paper_dir) / caption.location.file
    base = dict(claim_id=claim.id, caption_id=caption.id, page=page)
    try:
        pngs = [render_page(pdf, page)]
        fpage = separate_figure_page(pdf, caption, store)
        if fpage is not None:
            pngs.append(render_page(pdf, fpage))
            base["figure_page"] = fpage
    except Exception as exc:  # noqa: BLE001
        return FigureCheck(**base, status="could_not_run",
                           notes=[f"could not render page: {type(exc).__name__}: {exc}"])
    from reviewer.stages.plan import load_prompt

    try:
        result = get_gateway().call(
            stage="figures", tier="strong", effort="low", system=load_prompt("figures"),
            prompt=figure_prompt(claim, caption, crosscheck, base.get("figure_page")),
            output=ModelFigure, max_tokens=8000, meter=meter, images=pngs)
    except LlmError as exc:
        return FigureCheck(**base, status="could_not_run", notes=[f"model call failed: {exc}"])
    if result.refused:
        return FigureCheck(**base, status="could_not_run", refused=True,
                           notes=[f"model refused (category {result.refusal_category or 'none'})"])
    raw = result.output
    return FigureCheck(**base, status=raw.status, observation=raw.observation.strip(),
                       values=[FigureValue(**v.model_dump()) for v in raw.values])


def figures(ctx: StageContext) -> FigureChecks:
    from reviewer.checks.reproduce import load_repro
    from reviewer.stages.plan import load_claims

    store = ctx.load_store()
    u = load_claims(ctx)
    if store is None or u is None or not u.claims:
        return FigureChecks()
    plan = (Plan.model_validate_json(ctx.path("plan").read_text(encoding="utf-8"))
            if ctx.has("plan") else None)
    xc = (CrossChecks.model_validate_json(ctx.path("crosscheck").read_text(encoding="utf-8"))
          if ctx.has("crosscheck") else None)
    out = FigureChecks()
    for claim, cap in select_figure_claims(u.claims, plan, xc, store, load_repro(ctx)):
        try:
            out.items.append(check_figure(claim, cap, ctx.paper_dir, meter=ctx.meter,
                                          crosscheck=xc.for_claim(claim.id) if xc else None,
                                          store=store))
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: figure check %s failed: %s", ctx.paper_id, claim.id, exc)
            out.items.append(FigureCheck(claim_id=claim.id, caption_id=cap.id,
                                         page=cap.location.page or 0, status="could_not_run",
                                         notes=[f"internal error: {type(exc).__name__}: {exc}"]))
    return out


def load_figures(ctx: StageContext) -> FigureChecks | None:
    if not ctx.has("figures"):
        return None
    try:
        return FigureChecks.model_validate_json(ctx.path("figures").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _values(f: FigureCheck) -> str:
    vals = "; ".join(f"{v.name} claimed {v.claimed or '(none)'}, read {v.read_from_figure or '(none)'}"
                     for v in f.values)
    return f" Values: {vals}." if vals else ""


def figure_lines(f: FigureCheck) -> list[str]:
    """Judge evidence lines (spec 8en.2)."""
    where = f"page {f.page}" + (f", figure on page {f.figure_page}" if f.figure_page else "")
    text = f"  Figure check (vision, approximate; {where}, caption [{f.caption_id}]): {f.status}."
    if f.observation:
        text += f" {f.observation}"
    return [text + _values(f)]


def caption_quote(text: str) -> str:
    """First sentence of the caption or its first QUOTE_WORDS words, as an exact substring."""
    text = text.strip()
    m = re.search(r"[.!?](\s|$)", text[10:])
    end = 10 + m.start() + 1 if m else len(text)
    words = list(re.finditer(r"\S+", text))
    if len(words) > QUOTE_WORDS:
        end = min(end, words[QUOTE_WORDS - 1].end())
    return text[:end]


def figure_checks(f: FigureChecks, store: EvidenceStore) -> list[DataCheck]:
    status_map = {"consistent": "verified", "inconsistent": "failed"}
    out = []
    for item in f.items:
        text = f"{item.claim_id}: Figure check (vision, approximate):"
        if item.observation:
            text += f" {item.observation}"
        elif item.notes:
            text += f" not run ({item.notes[0]})."
        text += _values(item)
        cap = store.resolve(item.caption_id)
        cits = [Citation(evidence_id=cap.id, quote=caption_quote(cap.text))] if cap else []
        out.append(DataCheck(text=text, status=status_map.get(item.status, "could_not_run"),
                             citations=cits))
    return out
