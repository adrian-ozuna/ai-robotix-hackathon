"""Verification gate: drop failed citations, downgrade or remove what relied on them.

Spec: specs/ai-robotix-hackathon-9lz.2-verification-gate.md
"""

from __future__ import annotations

from collections import Counter

from pydantic import BaseModel, Field

from reviewer.evidence.store import EvidenceStore
from reviewer.schemas import Citation, Dossier, Verdict
from reviewer.verify.citations import CitationCheck, check_citation

VERIFICATION_FILENAME = "06_verification.json"
DOWNGRADE_PREFIX = "Downgraded: no supporting citation passed verification. "


class CitationRecord(CitationCheck):
    where: str


class VerificationReport(BaseModel):
    total: int = 0
    passed: int = 0
    failed: int = 0
    by_reason: dict[str, int] = Field(default_factory=dict)
    records: list[CitationRecord] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)


def _short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n].rstrip() + "…"


def apply_gate(
    dossier: Dossier, store: EvidenceStore | None
) -> tuple[Dossier, VerificationReport]:
    """Check every citation in a copy of the dossier; never mutates the input."""
    d = dossier.model_copy(deep=True)
    report = VerificationReport()

    def check(c: Citation, where: str) -> CitationCheck:
        if store is None:
            return CitationCheck(evidence_id=str(c.evidence_id), quote=str(c.quote),
                                 passed=False, reason="unknown_id")
        try:
            return check_citation(c, store)
        except Exception:  # noqa: BLE001
            return CitationCheck(evidence_id=str(c.evidence_id), quote=str(c.quote),
                                 passed=False, reason="unknown_id")

    def gate(cits: list[Citation], where: str) -> list[Citation]:
        kept = []
        for c in cits:
            r = check(c, where)
            report.records.append(CitationRecord(**r.model_dump(), where=where))
            if r.passed:
                kept.append(c.model_copy(update={"verified": True}))
        return kept

    d.summary_citations = gate(d.summary_citations, "summary")

    claims = []
    for a in d.claims:
        cid = a.claim.id
        had = bool(a.claim.citations)
        a.claim.citations = gate(a.claim.citations, f"{cid} claim")
        had_v = bool(a.citations)
        a.citations = gate(a.citations, f"{cid} assessment")
        if had and not a.claim.citations:
            report.actions.append(
                f"removed claim {cid} (no verified citation): {_short(a.claim.text, 80)}")
            continue
        if had_v and not a.citations and a.verdict != Verdict.CANNOT_BE_ASSESSED:
            report.actions.append(
                f"downgraded {cid} verdict {a.verdict.value} to Cannot be assessed")
            a.verdict = Verdict.CANNOT_BE_ASSESSED
            a.rationale = DOWNGRADE_PREFIX + a.rationale
        claims.append(a)
    d.claims = claims

    for i, chk in enumerate(d.data_code_checks):
        had = bool(chk.citations)
        chk.citations = gate(chk.citations, f"data_code_checks[{i}]")
        if had and not chk.citations and chk.status in ("verified", "failed"):
            report.actions.append(f"downgraded data check {i}: {_short(chk.text, 60)}")
            chk.status = "could_not_run"
            chk.text += " (downgraded: citation did not verify)"

    for section in ("reporting_gaps", "missing_information"):
        kept = []
        for i, f in enumerate(getattr(d, section)):
            had = bool(f.citations)
            f.citations = gate(f.citations, f"{section}[{i}]")
            if had and not f.citations:
                report.actions.append(f"removed {section} finding: {_short(f.text, 80)}")
                continue
            kept.append(f)
        setattr(d, section, kept)

    report.total = len(report.records)
    report.passed = sum(r.passed for r in report.records)
    report.failed = report.total - report.passed
    report.by_reason = dict(Counter(r.reason for r in report.records if not r.passed))
    return d, report
