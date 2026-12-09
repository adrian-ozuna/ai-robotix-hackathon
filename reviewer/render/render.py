"""Render dossier.json to dossier.md (7 required sections).

Spec: specs/ai-robotix-hackathon-26p.2-renderer.md
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import jinja2

from reviewer.schemas import Citation, Dossier

if TYPE_CHECKING:
    from reviewer.evidence.store import EvidenceStore

TEMPLATE = "dossier.md.j2"
MAX_QUOTE = 300
NO_RECOMMENDATION_NOTE = "_The review could not reach a recommendation; see pipeline notes._"
CHECK_SECTIONS = (("Verified", "verified"), ("Failed", "failed"), ("Could not run", "could_not_run"))

_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(Path(__file__).parent),
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
    autoescape=False,
    undefined=jinja2.StrictUndefined,
)


def format_citation(c: Citation, paper_id: str, store: EvidenceStore | None) -> str:
    """`paper_id` · location — "quote"."""
    chunk = store.resolve(c.evidence_id) if store is not None else None
    location = chunk.location.render() if chunk else f"{c.evidence_id} (unresolved)"
    out = f"`{paper_id}` · {location}"
    quote = (c.quote or "").strip()
    if quote:
        if len(quote) > MAX_QUOTE:
            quote = quote[:MAX_QUOTE].rstrip() + "…"
        out += f' — "{quote}"'
    if c.verified is False:
        out += " (not verified)"
    return out


def _view(d: Dossier, cite) -> dict:
    def items(findings):
        return [{"text": f.text, "citations": [cite(c) for c in f.citations]} for f in findings]

    return {
        "title": d.title or d.paper_id,
        "paper_id": d.paper_id,
        "summary": d.summary.strip(),
        "summary_citations": [cite(c) for c in d.summary_citations],
        "claims": [
            {
                "id": a.claim.id,
                "text": a.claim.text,
                "verdict": a.verdict.value,
                "rationale": a.rationale.strip(),
                "citations": [cite(c) for c in a.citations],
            }
            for a in d.claims
        ],
        "has_checks": bool(d.data_code_checks),
        "checks": [
            (label, items([x for x in d.data_code_checks if x.status == status]))
            for label, status in CHECK_SECTIONS
        ],
        "gaps": [
            ("Documented problems", items(d.reporting_gaps)),
            ("Missing information", items(d.missing_information)),
        ],
        "questions": d.questions,
        "recommendation": d.recommendation.value if d.recommendation else "Not determined",
        "confidence": d.confidence or "not stated",
        "rationale": d.recommendation_rationale.strip() or NO_RECOMMENDATION_NOTE,
        "errors": d.errors,
    }


def render_markdown(dossier: Dossier, store: EvidenceStore | None = None) -> str:
    view = _view(dossier, lambda c: format_citation(c, dossier.paper_id, store))
    return _env.get_template(TEMPLATE).render(**view)


def render_fallback(dossier: Dossier, extra_notes: list[str] | None = None) -> str:
    """Same headings as the template, plain string building, no store."""
    v = _view(dossier, lambda c: format_citation(c, dossier.paper_id, None))
    out = [f"# Review dossier: {v['title']}", "", f"Paper ID: `{v['paper_id']}`", ""]
    out += ["## 1. Summary", "", v["summary"] or "_No summary available._", ""]
    if v["summary_citations"]:
        out += ["Sources:"] + [f"- {c}" for c in v["summary_citations"]] + [""]
    out += ["## 2. Main claims", ""]
    out += [f"- **{a['id']}.** {a['text']}" for a in v["claims"]] or ["_No claims were extracted._"]
    out += ["", "## 3. Evidence check", ""]
    if not v["claims"]:
        out += ["_No claims to assess._", ""]
    for a in v["claims"]:
        line = f"**{a['id']} — {a['verdict']}.**" + (f" {a['rationale']}" if a["rationale"] else "")
        out += [line, ""] + [f"- {c}" for c in a["citations"]] + ([""] if a["citations"] else [])
    out += ["## 4. Data and code check", ""]
    if not v["has_checks"]:
        out += ["_No data or code checks were run._", ""]
    else:
        for label, its in v["checks"]:
            out += [f"### {label}", ""]
            out += [f"- {i['text']}" for i in its] or ["_None._"]
            out += [""]
    out += ["## 5. Reporting gaps", ""]
    for label, its in v["gaps"]:
        out += [f"### {label}", ""]
        out += [f"- {i['text']}" for i in its] or ["_None identified._"]
        out += [""]
    out += ["## 6. Questions for the authors", ""]
    out += [f"{i}. {q}" for i, q in enumerate(v["questions"], 1)] or ["_None._"]
    out += ["", "## 7. Recommendation", "",
            f"**{v['recommendation']}** (confidence: {v['confidence']})", "", v["rationale"]]
    notes = list(v["errors"]) + list(extra_notes or [])
    if notes:
        out += ["", "## Pipeline notes", ""] + [f"- {e}" for e in notes]
    return "\n".join(out) + "\n"


def atomic_write(path: Path, data: str | bytes) -> None:
    """Write via a temporary file in the same directory, then rename."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_dossier(
    dossier: Dossier, out_dir: Path, store: EvidenceStore | None = None
) -> tuple[Path, Path]:
    """Write dossier.json and dossier.md; falls back to the plain renderer on template errors."""
    out_dir = Path(out_dir)
    json_path, md_path = out_dir / "dossier.json", out_dir / "dossier.md"
    atomic_write(json_path, dossier.model_dump_json(indent=2))
    try:
        md = render_markdown(dossier, store)
    except Exception as exc:  # noqa: BLE001
        md = render_fallback(dossier, [f"render: template failed, plain layout used ({exc})"])
    atomic_write(md_path, md)
    return json_path, md_path
