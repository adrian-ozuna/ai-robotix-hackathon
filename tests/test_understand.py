import json

from fake_llm import message

from reviewer.evidence.store import EvidenceStore
from reviewer.pipeline import RunOptions, run_paper, run_stages
from reviewer.schemas import Chunk, Dossier, Location, Understanding
from reviewer.stages.core import STAGES
from reviewer.stages.understand import (
    ModelClaim, ModelUnderstanding, Quote, clean, prompt_view, system_prompt,
)


def chunk(cid, kind, text, file="paper.pdf", **meta):
    return Chunk(id=cid, kind=kind, location=Location(file=file), text=text, meta=meta)


def make_store():
    return EvidenceStore(paper_id="p", main_paper="paper.pdf", chunks=[
        chunk("paper.pdf#p1.b1", "text", "We observed a strong effect in 40 patients."),
        chunk("paper.pdf#p1.b2", "text", "Fig. 2"),                              # tiny
        chunk("paper.pdf#p1.b3", "text", "Journal of Things 2008; 12:34-56", furniture=True),
        chunk("paper.pdf#p1.fig1", "figure_caption", "Figure 1."),               # short caption kept
        chunk("README.md#L1-3", "text_file", "# Title\nData in data/.", file="README.md"),
        chunk("corr.pdf#p1.b1", "text", "Correction: Table 2 was wrong.", file="corr.pdf"),
        chunk("si.pdf#p1.b1", "text", "x" * 6000, file="si.pdf"),
        chunk("data/t.csv", "table", "Title: T\nShape: 2 rows x 2 columns\nColumns: a; b\nrow1\nrow2",
              file="data/t.csv"),
    ])


def test_prompt_view():
    v = prompt_view(make_store())
    assert v.startswith("## Paper (paper.pdf)\n\n[paper.pdf#p1.b1] We observed")
    assert "p1.b2" not in v and "Journal of Things" not in v
    assert "[paper.pdf#p1.fig1] Figure 1." in v
    assert "[README.md#L1-3] # Title\nData in data/." in v
    assert "[corr.pdf#p1.b1] Correction" in v
    assert "si.pdf: 1 chunks, not shown" in v and "xxxx" not in v
    assert "[data/t.csv] Title: T | Shape: 2 rows x 2 columns | Columns: a; b" in v
    assert "row1" not in v
    assert v.index("## Other documents") < v.index("## Data files")


def mc(text, *ids):
    return ModelClaim(text=text, claim_type="descriptive", reported_values=[],
                      citations=[Quote(evidence_id=i, quote="q") for i in ids])


def test_clean_drops_and_renumbers():
    raw = ModelUnderstanding(
        summary="Short summary.", summary_citations=[Quote(evidence_id=" paper.pdf#p1.b1 ", quote="q")],
        claims=[mc("A", "paper.pdf#p1.b1", "paper.pdf#p9.b9"), mc("B", "nope#p1"), mc("C", "data/t.csv")],
    )
    u = clean(raw, make_store())
    assert [(c.id, c.text) for c in u.claims] == [("C1", "A"), ("C2", "C")]
    assert [c.evidence_id for c in u.claims[0].citations] == ["paper.pdf#p1.b1"]
    assert u.summary_citations[0].evidence_id == "paper.pdf#p1.b1"
    assert any("paper.pdf#p9.b9" in n for n in u.notes)
    assert any(n.startswith("dropped claim without valid citation: B") for n in u.notes)


def test_clean_cuts_long_summary():
    summary = " ".join(["word"] * 140) + " end. " + " ".join(["more"] * 30) + "."
    u = clean(ModelUnderstanding(summary=summary, summary_citations=[], claims=[]), make_store())
    assert u.summary.endswith("end.") and len(u.summary.split()) == 141
    assert u.notes == ["summary cut from 171 to 141 words"]


def test_stage_writes_claims(fake_paper, tmp_path, fake_llm):
    out = tmp_path / "out"
    run_stages(fake_paper, out, STAGES, RunOptions())
    u = Understanding.model_validate_json((out / "02_claims.json").read_text())
    assert u.claims[0].id == "C1" and u.claims[0].citations[0].evidence_id.startswith("paper.pdf#p1")
    req = fake_llm.requests[0]
    assert req["model"] == "claude-haiku-5-5" and req["system"] == system_prompt()
    assert req["output_config"]["format"]["type"] == "json_schema"
    d = Dossier.model_validate_json((out / "dossier.json").read_text())
    assert d.summary == u.summary and d.claims[0].claim.id == "C1"
    assert d.claims[0].verdict.value == "Verified"  # from the fake judge
    assert "There is a strong effect." in (out / "dossier.md").read_text()


def test_stage_refusal_degrades(fake_paper, tmp_path, fake_llm):
    fake_llm.script = [message(stop="refusal", category="bio"),
                       message(stop="refusal", model="claude-opus-5")]
    o = run_paper(fake_paper, tmp_path / "out", RunOptions())
    out = tmp_path / "out" / "fake_paper"
    u = Understanding.model_validate_json((out / "02_claims.json").read_text())
    assert u.refused and u.claims == [] and u.refusal_category == "bio"
    assert o.dossier_ok
    d = Dossier.model_validate_json((out / "dossier.json").read_text())
    assert any("model refused (category bio)" in e for e in d.errors)
    run = json.loads((out / "run.json").read_text())
    assert run["llm"]["refusals"] == 2


def test_empty_store_makes_no_call(tmp_path, fake_llm):
    (tmp_path / "empty").mkdir()
    run_paper(tmp_path / "empty", tmp_path / "out", RunOptions())
    assert fake_llm.requests == []
    u = Understanding.model_validate_json((tmp_path / "out/empty/02_claims.json").read_text())
    assert u == Understanding()


def test_second_forced_run_uses_local_cache(fake_paper, tmp_path, fake_llm):
    run_paper(fake_paper, tmp_path / "out", RunOptions())
    n = len(fake_llm.requests)
    assert n == 4  # understand, plan, one cross-check, judge
    run_paper(fake_paper, tmp_path / "out", RunOptions(force=True))
    assert len(fake_llm.requests) == n
    run = json.loads((tmp_path / "out/fake_paper/run.json").read_text())
    assert run["llm"]["calls"] == 0 and run["llm"]["local_cache_hits"] == 4


def test_understand_sends_view_as_cached_context(fake_paper, tmp_path, fake_llm):
    run_stages(fake_paper, tmp_path / "out", STAGES, RunOptions())
    first, task = fake_llm.requests[0]["messages"][0]["content"]
    assert first["text"].startswith("## Paper (paper.pdf)") and "cache_control" in first
    assert task["text"].startswith("Extract the summary")


def test_dossier_citations_verified(fake_paper, tmp_path):
    from reviewer.verify.gate import VERIFICATION_FILENAME, VerificationReport

    out = tmp_path / "out"
    run_stages(fake_paper, out, STAGES, RunOptions())
    rep = VerificationReport.model_validate_json((out / VERIFICATION_FILENAME).read_text())
    d = Dossier.model_validate_json((out / "dossier.json").read_text())
    cits = d.summary_citations + [c for a in d.claims for c in a.claim.citations + a.citations]
    assert rep.total >= 1 and cits and all(c.verified is True for c in cits)
