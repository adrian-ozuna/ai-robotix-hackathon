"""Collection summary: shared data sources (code) + conflicts and further evidence (one model call).

Spec: specs/ai-robotix-hackathon-8en.1-collection-summary.md
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from reviewer.checks.reproduce import REPRODUCE_FILENAME
from reviewer.evidence.store import STORE_FILENAME, EvidenceStore
from reviewer.llm.gateway import LlmError, get_gateway
from reviewer.pipeline import DOSSIER_JSON
from reviewer.render.render import atomic_write
from reviewer.report import UsageMeter
from reviewer.schemas import (
    Citation, ClaimRef, CollectionCitation, CollectionItem, CollectionSummary, DataSource, Dossier,
    PaperLine, Reproductions, Verdict,
)
from reviewer.stages.plan import load_prompt
from reviewer.verify.citations import check_citation

log = logging.getLogger("reviewer")

COLLECTION_JSON = "collection_summary.json"
COLLECTION_MD = "collection_summary.md"
CONTEXT_CHARS = 60
MAX_FINDINGS = 8
RATIONALE_CHARS = 300

_ACCESSIONS: list[tuple[str, re.Pattern]] = [
    ("dbGaP", re.compile(r"\bphs\d{6}\b")),
    ("GEO", re.compile(r"\bGSE\d{3,}\b")),
    ("SRA/ENA", re.compile(r"\b(?:SRP|SRR|SRX|ERP|ERR|PRJNA|PRJEB)\d{5,}\b")),
    ("Synapse", re.compile(r"\bsyn\d{6,}\b")),
    ("ClinicalTrials.gov", re.compile(r"\bNCT\d{8}\b")),
    ("ArrayExpress", re.compile(r"\bE-[A-Z]{4}-\d+\b")),
    ("EGA", re.compile(r"\bEGA[SDC]\d{11}\b")),
]
_REPO = re.compile(r"\b(github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+|zenodo\.org/records?/\d+)",
                   re.I)
_ROSMAP = "ROSMAP (Religious Orders Study / Rush Memory and Aging Project)"
_NAMED: dict[str, str] = {  # surface form -> canonical name
    "Framingham": "Framingham", "ROSMAP": _ROSMAP, "Religious Orders Study": _ROSMAP,
    "Rush Memory and Aging Project": _ROSMAP, "ADNI": "ADNI", "TCGA": "TCGA",
    "The Cancer Genome Atlas": "TCGA", "UK Biobank": "UK Biobank", "COSMIC": "COSMIC",
    "1000 Genomes": "1000 Genomes", "gnomAD": "gnomAD", "GTEx": "GTEx", "ENCODE": "ENCODE",
    "NHANES": "NHANES", "Women's Health Initiative": "Women's Health Initiative", "ARIC": "ARIC",
    "MESA": "MESA", "Nurses' Health Study": "Nurses' Health Study", "CCLE": "CCLE",
    "HapMap": "HapMap", "dbSNP": "dbSNP", "GWAS Catalog": "GWAS Catalog",
    "Allen Brain Atlas": "Allen Brain Atlas", "ClinVar": "ClinVar",
    "Human Cell Atlas": "Human Cell Atlas",
}
_NAMED_RE = re.compile(r"\b(" + "|".join(re.escape(k) for k in
                                        sorted(_NAMED, key=len, reverse=True)) + r")\b")


# --- code: data sources ----------------------------------------------------------------------

def _context(text: str, start: int, end: int) -> str:
    """The match plus up to CONTEXT_CHARS each side, trimmed to word boundaries (exact substring)."""
    a, b = max(0, start - CONTEXT_CHARS), min(len(text), end + CONTEXT_CHARS)
    if a > 0:
        sp = text.find(" ", a, start)
        a = sp + 1 if sp != -1 else start
    if b < len(text):
        sp = text.rfind(" ", end, b)
        b = sp if sp != -1 else end
    return text[a:b].strip()


def detect_sources(stores: dict[str, EvidenceStore]) -> list[DataSource]:
    found: dict[tuple[str, str], DataSource] = {}

    def add(name: str, kind: str, pid: str, chunk, m: re.Match) -> None:
        src = found.setdefault((kind, name), DataSource(name=name, kind=kind, paper_ids=[]))
        if pid in src.paper_ids:
            return
        src.paper_ids.append(pid)
        src.citations.append(CollectionCitation(
            paper_id=pid, evidence_id=chunk.id, quote=_context(chunk.text, m.start(), m.end())))

    for pid, store in stores.items():
        for chunk in store.chunks:
            if chunk.meta.get("source") == "reproduction" or chunk.location.file.startswith("ext/"):
                continue
            text = chunk.text
            for label, pat in _ACCESSIONS:
                for m in pat.finditer(text):
                    add(f"{label} {m.group(0)}", "accession", pid, chunk, m)
            for m in _REPO.finditer(text):
                name = m.group(1).lower().rstrip("/.")
                name = name[:-4] if name.endswith(".git") else name
                add(name, "repository", pid, chunk, m)
            for m in _NAMED_RE.finditer(text):
                add(_NAMED[m.group(1)], "named_resource", pid, chunk, m)
    return sorted(found.values(), key=lambda s: (len(s.paper_ids) < 2, s.name.lower()))


# --- model call --------------------------------------------------------------------------------

class ModelCitation(BaseModel):
    paper_id: str
    evidence_id: str
    quote: str


class ModelItem(BaseModel):
    text: str
    paper_ids: list[str]
    claims: list[ClaimRef]
    citations: list[ModelCitation]


class ModelCollection(BaseModel):
    overview: str
    shared_data: list[ModelItem]
    conflicts: list[ModelItem]
    further_evidence: list[ModelItem]


def _first(cits) -> str:
    return f' [{cits[0].evidence_id}] "{cits[0].quote.strip()}"' if cits else ""


def collection_prompt(dossiers: dict[str, Dossier], sources: list[DataSource]) -> str:
    out = ["## Papers in the collection"]
    for pid, d in dossiers.items():
        rec = d.recommendation.value if d.recommendation else "none"
        out += ["", f"### {pid}", f"Title: {d.title or pid}",
                f"Recommendation: {rec} (confidence {d.confidence or 'none'})",
                f"Summary: {d.summary.strip() or '(none)'}", "Claims:"]
        for a in d.claims:
            out.append(f"- {a.claim.id} [{a.verdict.value}] {a.claim.text}")
            first = _first(a.citations or a.claim.citations)
            if first:
                out.append(f"  Cited:{first}")
            if a.rationale:
                out.append(f"  Rationale: {a.rationale[:RATIONALE_CHARS]}")
        for label, items in (("Reporting gaps", d.reporting_gaps),
                             ("Missing information", d.missing_information)):
            if items:
                out.append(f"{label}:")
                out += [f"- {f.text}" + (f"\n  Cited:{_first(f.citations)}" if f.citations else "")
                        for f in items[:MAX_FINDINGS]]
    out += ["", "## Data sources detected by code (accessions, repositories, named resources)"]
    if not sources:
        out.append("None detected.")
    for s in sources:
        cits = "; ".join(f'{c.paper_id} [{c.evidence_id}] "{c.quote}"' for c in s.citations)
        out.append(f"- {s.name} ({s.kind}): {', '.join(s.paper_ids)}. {cits}")
    out += ["", "Write the collection summary, following the rules in your instructions."]
    return "\n".join(out)


def _load_store(out_dir: Path) -> EvidenceStore | None:
    try:
        store = EvidenceStore.load(out_dir / STORE_FILENAME)
    except Exception:  # noqa: BLE001
        return None
    try:
        repro = Reproductions.model_validate_json((out_dir / REPRODUCE_FILENAME).read_text(encoding="utf-8"))
        seen = {c.id for c in store.chunks}
        store.chunks.extend(c for c in repro.chunks if c.id not in seen)
    except Exception:  # noqa: BLE001
        pass
    return store


def clean_items(raw: list[ModelItem], dossiers: dict[str, Dossier],
                stores: dict[str, EvidenceStore], where: str, notes: list[str]) -> list[CollectionItem]:
    out = []
    for item in raw:
        text = item.text.strip()
        if not text:
            continue
        papers = []
        for pid in item.paper_ids:
            pid = pid.strip()
            if pid in dossiers and pid not in papers:
                papers.append(pid)
            elif pid not in dossiers:
                notes.append(f"collection: {where}: dropped unknown paper {pid}")
        claims = []
        for ref in item.claims:
            d = dossiers.get(ref.paper_id.strip())
            if d is None or ref.claim_id.strip() not in {a.claim.id for a in d.claims}:
                notes.append(f"collection: {where}: dropped unknown claim {ref.paper_id}/{ref.claim_id}")
                continue
            claims.append(ClaimRef(paper_id=ref.paper_id.strip(), claim_id=ref.claim_id.strip()))
            if claims[-1].paper_id not in papers:
                papers.append(claims[-1].paper_id)
        cits = []
        for c in item.citations:
            pid = c.paper_id.strip()
            store = stores.get(pid)
            if store is None or pid not in dossiers:
                notes.append(f"collection: {where}: dropped citation to unknown paper {pid}")
                continue
            eid = c.evidence_id.strip().strip("[]").strip()
            chk = check_citation(Citation(evidence_id=eid, quote=c.quote), store)
            if not chk.passed:
                notes.append(f"collection: {where}: dropped citation {pid} {eid} ({chk.reason})")
                continue
            cits.append(CollectionCitation(paper_id=pid, evidence_id=eid, quote=c.quote, verified=True))
            if pid not in papers:
                papers.append(pid)
        if not papers or (where == "conflict" and len(papers) < 2):
            notes.append(f"collection: {where}: dropped item with too few papers: {text[:80]}")
            continue
        out.append(CollectionItem(text=text, paper_ids=papers, claims=claims, citations=cits))
    return out


# --- assemble, render, write ------------------------------------------------------------------

def _paper_line(pid: str, d: Dossier | None) -> PaperLine:
    if d is None:
        return PaperLine(paper_id=pid, dossier_ok=False)
    counts = {v.value: 0 for v in Verdict}
    for a in d.claims:
        counts[a.verdict.value] += 1
    return PaperLine(paper_id=pid, title=d.title,
                     recommendation=d.recommendation.value if d.recommendation else None,
                     confidence=d.confidence, verdicts=counts)


def build_summary(paper_ids: list[str], out_root: Path, *, use_llm: bool
                  ) -> tuple[CollectionSummary, dict[str, EvidenceStore]]:
    out_root = Path(out_root)
    dossiers: dict[str, Dossier] = {}
    stores: dict[str, EvidenceStore] = {}
    summary = CollectionSummary()
    for pid in paper_ids:
        d = None
        try:
            d = Dossier.model_validate_json((out_root / pid / DOSSIER_JSON).read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            summary.errors.append(f"collection: {pid}: no valid dossier ({type(exc).__name__})")
        summary.papers.append(_paper_line(pid, d))
        store = _load_store(out_root / pid)
        if store is not None:
            stores[pid] = store
        if d is not None:
            dossiers[pid] = d
    summary.data_sources = detect_sources(stores)
    if not use_llm:
        summary.errors.append("collection: model not run (--no-llm)")
        return summary, stores
    if not dossiers:
        summary.errors.append("collection: model not run (no valid dossiers)")
        return summary, stores
    meter = UsageMeter()
    try:
        result = get_gateway().call(
            stage="collection", tier="strong", system=load_prompt("collection"),
            prompt=collection_prompt(dossiers, summary.data_sources), output=ModelCollection,
            max_tokens=16000, meter=meter)
    except LlmError as exc:
        summary.errors.append(f"collection: model call failed: {exc}")
        summary.usage = meter.totals()
        return summary, stores
    summary.usage = meter.totals()
    if result.refused:
        summary.errors.append(f"collection: model refused (category {result.refusal_category or 'none'})")
        return summary, stores
    raw = result.output
    summary.model_run = True
    summary.overview = raw.overview.strip()
    notes: list[str] = []
    summary.shared_data = clean_items(raw.shared_data, dossiers, stores, "shared data", notes)
    summary.conflicts = clean_items(raw.conflicts, dossiers, stores, "conflict", notes)
    summary.further_evidence = clean_items(raw.further_evidence, dossiers, stores,
                                           "further evidence", notes)
    summary.errors += notes
    return summary, stores


def _cite(c: CollectionCitation, stores: dict[str, EvidenceStore]) -> str:
    store = stores.get(c.paper_id)
    chunk = store.resolve(c.evidence_id) if store else None
    loc = chunk.location.render() if chunk else c.evidence_id
    quote = c.quote.strip()
    if len(quote) > 300:
        quote = quote[:300].rstrip() + "…"
    return f'`{c.paper_id}` · {loc} — "{quote}"'


def _items(items: list[CollectionItem], stores, empty: str) -> list[str]:
    if not items:
        return [empty]
    out = []
    for i, it in enumerate(items, 1):
        out.append(f"{i}. {it.text}")
        out.append(f"   - Papers: {', '.join(f'`{p}`' for p in it.paper_ids)}")
        if it.claims:
            out.append("   - Claims: " + ", ".join(f"`{c.paper_id}` {c.claim_id}" for c in it.claims))
        out += [f"   - {_cite(c, stores)}" for c in it.citations]
    return out


def render_collection(s: CollectionSummary, stores: dict[str, EvidenceStore]) -> str:
    na = "Not available: " + next((e.split(": ", 1)[1] for e in s.errors
                                   if e.startswith("collection: model")), "the model was not run") + "."
    lines = ["# Collection summary", "", f"{date.today().isoformat()} · {len(s.papers)} papers", "",
             "## Papers", "", "| Paper | Title | Recommendation | Verified / Contradicted / Cannot be assessed |",
             "|---|---|---|---|"]
    for p in s.papers:
        if not p.dossier_ok:
            lines.append(f"| `{p.paper_id}` | (no valid dossier) | | |")
            continue
        rec = f"{p.recommendation} ({p.confidence})" if p.recommendation else "none"
        v = p.verdicts
        lines.append(f"| `{p.paper_id}` | {(p.title or '').replace('|', '/')} | {rec} | "
                     f"{v.get('Verified', 0)} / {v.get('Contradicted', 0)} / {v.get('Cannot be assessed', 0)} |")
    lines += ["", "## Overview", "", s.overview if s.model_run else na, "",
              "## Conflicting findings across papers", ""]
    lines += _items(s.conflicts, stores, "No conflicting findings were identified across papers.") \
        if s.model_run else [na]
    lines += ["", "## Studies that share data", ""]
    shared = [d for d in s.data_sources if len(d.paper_ids) >= 2]
    if shared:
        lines.append("Data sources found by code in more than one paper:")
        lines.append("")
        for d in shared:
            lines.append(f"- **{d.name}** ({d.kind}): {', '.join(f'`{p}`' for p in d.paper_ids)}")
            lines += [f"  - {_cite(c, stores)}" for c in d.citations]
    else:
        lines.append("No data source was found in more than one paper.")
    if s.model_run and s.shared_data:
        lines += ["", "Shared cohorts or datasets noted by the reviewer:", ""]
        lines += _items(s.shared_data, stores, "")
    single = [d for d in s.data_sources if len(d.paper_ids) == 1]
    if single:
        lines += ["", "### Data sources and code repositories by paper", ""]
        by_paper: dict[str, list[DataSource]] = {}
        for d in single:
            by_paper.setdefault(d.paper_ids[0], []).append(d)
        for pid in [p.paper_id for p in s.papers if p.paper_id in by_paper]:
            lines.append(f"- `{pid}`: " + "; ".join(d.name for d in by_paper[pid]))
            lines += [f"  - {_cite(d.citations[0], stores)}" for d in by_paper[pid]]
    lines += ["", "## Further evidence needed", ""]
    lines += _items(s.further_evidence, stores, "None listed.") if s.model_run else [na]
    if s.errors:
        lines += ["", "## Notes", ""] + [f"- {e}" for e in s.errors]
    return "\n".join(lines) + "\n"


def write_collection_summary(paper_ids: list[str], out_root: Path, *, use_llm: bool
                             ) -> tuple[Path, CollectionSummary | None]:
    """Write collection_summary.{json,md} under out_root. Never raises."""
    out_root = Path(out_root)
    md_path = out_root / COLLECTION_MD
    try:
        summary, stores = build_summary(paper_ids, out_root, use_llm=use_llm)
        atomic_write(out_root / COLLECTION_JSON, summary.model_dump_json(indent=1))
        atomic_write(md_path, render_collection(summary, stores))
        return md_path, summary
    except Exception as exc:  # noqa: BLE001
        log.warning("collection summary failed: %s", exc)
        try:
            out_root.mkdir(parents=True, exist_ok=True)
            body = ["# Collection summary", "", "The collection summary could not be built.", "",
                    f"Error: {type(exc).__name__}: {exc}", "", "## Papers", ""]
            body += [f"- `{p}`" for p in paper_ids]
            atomic_write(md_path, "\n".join(body) + "\n")
        except Exception:  # noqa: BLE001
            pass
        return md_path, None
