"""Plan (o0q.1), cross-check (o0q.2) and judge (o0q.4) stages."""

import json

from fake_llm import message

from reviewer.evidence.store import EvidenceStore
from reviewer.pipeline import RunOptions, run_paper, run_stages
from reviewer.schemas import (
    Chunk, Citation, Claim, ClaimPlan, CrossChecks, Dossier, Judgment, Location, Plan,
    ReportedValue, Verdict,
)
from reviewer.stages.core import STAGES
from reviewer.stages.crosscheck import ModelCrossCheck, data_block, finish
from reviewer.stages.judge import NO_CITATION, ModelJudgment, clean_judgment
from reviewer.stages.plan import ModelPlan, clean_plan
from reviewer.verify.gate import VERIFICATION_FILENAME, VerificationReport

TEXT = "Sensitivity was 70% (95% CI 63-76%) among the 626 cancers."


def store():
    return EvidenceStore(paper_id="p", main_paper="paper.pdf", chunks=[
        Chunk(id="paper.pdf#p1.b1", kind="text", location=Location(file="paper.pdf"), text=TEXT),
        Chunk(id="paper.pdf#p2.b1", kind="text", location=Location(file="paper.pdf"),
              text="Overall sensitivity was 62% across all stages."),
        Chunk(id="data/t.csv", kind="table", location=Location(file="data/t.csv"),
              text="data/t.csv\nShape: 2 rows\n" + "x" * 7000),
    ])


def claims():
    q = Citation(evidence_id="paper.pdf#p1.b1", quote="Sensitivity was 70%")
    return [Claim(id="C1", text="Sensitivity was 70%.", citations=[q],
                  reported_values=[ReportedValue(name="sensitivity", value="70%")]),
            Claim(id="C2", text="Something else.", citations=[q])]


def test_clean_plan():
    raw = ModelPlan.model_validate({"items": [
        {"claim_id": "C1", "method": "recompute", "reason": "Table.", "data_ids": ["nope.csv"]},
        {"claim_id": "C9", "method": "cross_check", "reason": "x", "data_ids": []},
    ]})
    p = clean_plan(raw, claims(), store())
    assert [(i.claim_id, i.method) for i in p.items] == [("C1", "cross_check"), ("C2", "not_assessable")]
    assert p.items[0].reason.endswith("(no usable file named)") and p.items[0].data_ids == []
    assert any("nope.csv" in n for n in p.notes) and any("C9" in n for n in p.notes)
    assert any("no plan returned for C2" in n for n in p.notes)


def test_cite_repairs_ids():
    from reviewer.stages.crosscheck import cite
    from reviewer.stages.understand import Quote
    notes = []
    got = cite([Quote(evidence_id="p1.b1", quote="a"), Quote(evidence_id="[data/t.csv]", quote="b"),
                Quote(evidence_id="p9.b9", quote="c")], store(), "C1", notes)
    assert [c.evidence_id for c in got] == ["paper.pdf#p1.b1", "data/t.csv"] and len(notes) == 1


def test_data_block_caps():
    b = data_block(["data/t.csv", "paper.pdf#p1.b1"], store())
    assert b.startswith("## Data previews") and "[…truncated]" in b and TEXT not in b


def test_finish_comparator():
    raw = ModelCrossCheck.model_validate({
        "mentions": [
            {"value_name": "Sensitivity", "value": "70%",
             "citation": {"evidence_id": "paper.pdf#p1.b1", "quote": "70%"}},
            {"value_name": "sensitivity", "value": "62%",
             "citation": {"evidence_id": "paper.pdf#p2.b1", "quote": "62%"}},
            {"value_name": "sensitivity", "value": "70%",
             "citation": {"evidence_id": "ghost#p1", "quote": "70%"}},
        ],
        "issues": [], "correction": "", "correction_citations": [], "status": "consistent"})
    x = finish(claims()[0], raw, store())
    assert len(x.mentions) == 2 and x.status == "inconsistent"
    assert [c.status for c in x.comparisons] == ["match", "mismatch"]
    assert x.issues[0].source == "comparator" and "62%" in x.issues[0].text
    assert any("ghost#p1" in n for n in x.notes)


def test_clean_judgment():
    raw = ModelJudgment.model_validate({
        "claims": [
            {"claim_id": "C1", "verdict": "Verified", "wording": "overstated", "rationale": "R.",
             "citations": [{"evidence_id": "ghost#p1", "quote": "x"}]},
            {"claim_id": "C7", "verdict": "Verified", "wording": "supported", "rationale": "", "citations": []},
        ],
        "data_code_checks": [], "reporting_gaps": [{"text": "gap", "citations": [{"evidence_id": "ghost", "quote": "q"}]}],
        "missing_information": [{"text": "No code.", "citations": []}],
        "questions": ["Q?", " "], "recommendation": "Major revision", "confidence": "low",
        "recommendation_rationale": "Because.", "rejected_reproductions": []})
    plan = Plan(items=[ClaimPlan(claim_id="C2", method="recompute", reason="t", data_ids=["data/t.csv"])])
    j = clean_judgment(raw, claims(), plan, store())
    c1, c2 = j.claims
    assert c1.verdict == Verdict.CANNOT_BE_ASSESSED and c1.rationale.startswith(NO_CITATION)
    assert c1.rationale.endswith("Wording: overstated relative to the evidence.")
    assert c2.verdict == Verdict.CANNOT_BE_ASSESSED and c2.rationale == "Not assessed by the judge."
    assert j.reporting_gaps == [] and [f.text for f in j.missing_information] == ["No code."]
    assert j.questions == ["Q?"]
    assert j.data_code_checks[-1].status == "could_not_run" and "C2" in j.data_code_checks[-1].text
    assert any("C7" in n for n in j.notes)


def test_full_pipeline(fake_paper, tmp_path, fake_llm):
    out = tmp_path / "out"
    run_stages(fake_paper, out, STAGES, RunOptions())
    models = [r["model"] for r in fake_llm.requests]
    assert models == ["claude-haiku-5-5"] * 3 + ["claude-opus-5-5"]
    ctx_blocks = {json.dumps(r["messages"][0]["content"][0]) for r in fake_llm.requests}
    assert len(ctx_blocks) == 1  # same cached paper view for every stage
    assert Plan.model_validate_json((out / "03_plan.json").read_text()).items[0].claim_id == "C1"
    assert CrossChecks.model_validate_json((out / "04_crosscheck.json").read_text()).items[0].mentions
    assert Judgment.model_validate_json((out / "05_judgment.json").read_text()).recommendation
    d = Dossier.model_validate_json((out / "dossier.json").read_text())
    assert d.recommendation.value == "Minor revision" and d.questions
    assert d.claims[0].verdict == Verdict.VERIFIED and d.claims[0].citations[0].verified is True
    rep = VerificationReport.model_validate_json((out / VERIFICATION_FILENAME).read_text())
    assert rep.failed == 0


def _script(cross_reply):
    from fake_llm import reply_for

    def reply(request):
        content = "\n\n".join(b["text"] for b in request["messages"][0]["content"])
        if "mentions" in request["output_config"]["format"]["schema"]["properties"]:
            return cross_reply(request)
        return message(reply_for(request, content), model=request["model"])
    return [reply] * 10


def test_crosscheck_refusal_isolated(fake_paper, tmp_path, fake_llm):
    fake_llm.script = _script(lambda r: message(stop="refusal", category="cyber"))
    o = run_paper(fake_paper, tmp_path / "out", RunOptions())
    x = CrossChecks.model_validate_json((tmp_path / "out/fake_paper/04_crosscheck.json").read_text())
    assert x.items[0].status == "not_checked" and "refused" in x.items[0].notes[0]
    assert o.dossier_ok


def test_crosscheck_error_isolated(fake_paper, tmp_path, fake_llm):
    fake_llm.script = _script(lambda r: message("{}", stop="max_tokens", model=r["model"]))
    run_paper(fake_paper, tmp_path / "out", RunOptions())
    out = tmp_path / "out/fake_paper"
    x = CrossChecks.model_validate_json((out / "04_crosscheck.json").read_text())
    assert x.items[0].status == "not_checked" and "model call failed" in x.items[0].notes[0]
    assert (out / "05_judgment.json").is_file()
