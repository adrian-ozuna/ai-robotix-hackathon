import re

from reviewer.evidence.store import build_store
from reviewer.render import render as render_mod
from reviewer.render.render import render_fallback, render_markdown, write_dossier
from reviewer.schemas import (
    Citation,
    Claim,
    ClaimAssessment,
    DataCheck,
    Dossier,
    Finding,
    Recommendation,
    Verdict,
)

HEADINGS = [
    "## 1. Summary",
    "## 2. Main claims",
    "## 3. Evidence check",
    "## 4. Data and code check",
    "## 5. Reporting gaps",
    "## 6. Questions for the authors",
    "## 7. Recommendation",
]


def _headings(md):
    return [ln for ln in md.splitlines() if re.match(r"## \d\. ", ln)]


def _full_dossier():
    tab = Citation(evidence_id="paper.pdf#p1.tab1", quote="Table 1. Summary of results")
    body = Citation(evidence_id="paper.pdf#p1.b1", quote="We observed a strong effect (n = 40).")
    csv = Citation(evidence_id="data/results.csv", quote="A,20")
    return Dossier(
        paper_id="fake_paper",
        title="A Fake Paper",
        summary="The paper reports a strong effect.",
        summary_citations=[body],
        claims=[
            ClaimAssessment(claim=Claim(id="C1", text="Strong effect."), verdict=Verdict.VERIFIED,
                            rationale="Recomputed from the CSV.", citations=[body, csv]),
            ClaimAssessment(claim=Claim(id="C2", text="Table shows X."), verdict=Verdict.CONTRADICTED,
                            rationale="Numbers differ.", citations=[tab]),
            ClaimAssessment(claim=Claim(id="C3", text="Mechanism Y.")),
        ],
        data_code_checks=[
            DataCheck(text="Group sizes match (20/20).", status="verified", citations=[csv]),
            DataCheck(text="Script failed to run.", status="failed"),
        ],
        reporting_gaps=[Finding(text="Table 1 omits CIs.", citations=[tab])],
        missing_information=[Finding(text="No code provided.")],
        questions=["Why n = 40?", "Where are CIs?"],
        recommendation=Recommendation.MAJOR,
        confidence="medium",
        recommendation_rationale="One contradicted claim.",
    )


def test_empty_dossier():
    md = render_markdown(Dossier(paper_id="x"))
    assert _headings(md) == HEADINGS
    for s in ["_No summary available._", "_No claims were extracted._", "_No claims to assess._",
              "_No data or code checks were run._", "_None identified._", "_None._",
              "**Not determined** (confidence: not stated)"]:
        assert s in md
    assert "Pipeline notes" not in md
    assert md.startswith("# Review dossier: x\n")


def test_full_dossier(fake_paper):
    store = build_store(fake_paper)
    md = render_markdown(_full_dossier(), store)
    assert _headings(md) == HEADINGS
    assert "# Review dossier: A Fake Paper" in md
    assert "**C1 — Verified.** Recomputed from the CSV." in md
    assert "**C2 — Contradicted.**" in md and "**C3 — Cannot be assessed.**" in md
    assert '`fake_paper` · paper.pdf, p.1, Table 1 — "Table 1. Summary of results"' in md
    assert "`fake_paper` · data/results.csv" in md
    assert "### Verified" in md and "### Failed" in md and "### Could not run" in md
    assert "### Documented problems\n\n- Table 1 omits CIs." in md
    assert "1. Why n = 40?\n2. Where are CIs?" in md
    assert "**Major revision** (confidence: medium)" in md
    assert "Sources:" in md


def test_citation_marks():
    d = Dossier(paper_id="p", summary="s", summary_citations=[
        Citation(evidence_id="nope.pdf#p1.b1", quote="q"),
        Citation(evidence_id="x", quote="y" * 400, verified=False),
    ])
    md = render_markdown(d, None)
    assert "nope.pdf#p1.b1 (unresolved)" in md
    assert "y" * 300 + "…\" (not verified)" in md


def test_errors_and_fallback():
    d = Dossier(paper_id="p", errors=["ingest: boom"])
    md = render_markdown(d)
    assert "## Pipeline notes\n\n- ingest: boom" in md
    fb = render_fallback(_full_dossier(), ["extra"])
    assert _headings(fb) == HEADINGS
    assert "- extra" in fb and "**C2 — Contradicted.** Numbers differ." in fb


def test_write_dossier(tmp_path, monkeypatch):
    d = _full_dossier()
    jp, mp = write_dossier(d, tmp_path / "out")
    assert Dossier.model_validate_json(jp.read_text()) == d
    assert _headings(mp.read_text()) == HEADINGS

    def boom(*a, **k):
        raise RuntimeError("template broken")

    monkeypatch.setattr(render_mod, "render_markdown", boom)
    _, mp = write_dossier(d, tmp_path / "out2")
    md = mp.read_text()
    assert _headings(md) == HEADINGS and "template broken" in md
