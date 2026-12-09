"""Reproduction agent and saved scripts. Specs: het.3, het.4 (offline, scripted fake model)."""

import json
import os
import subprocess
import sys

from fake_llm import message, reply_for, tool_message

import reviewer.checks.reproduce as rp
from reviewer.checks.reproduce import (
    TOOLS, finalize, full_store, reproduce_claim, result_lines,
)
from reviewer.evidence.store import build_store
from reviewer.llm.gateway import get_gateway
from reviewer.pipeline import RunOptions, run_stages
from reviewer.schemas import (
    Citation, Claim, ClaimPlan, DataCheck, Dossier, ReportedValue, Reproductions,
)
from reviewer.stages.core import STAGES
from reviewer.stages.judge import repro_checks
from reviewer.verify.gate import apply_gate

SCRIPT = ("import os, pandas as pd\n"
          "df = pd.read_csv(os.path.join(os.environ['PAPER_DIR'], 'data/results.csv'))\n"
          "print('rows', len(df))\n"
          "print(f\"RESULT n = {int(df['n'].sum())}\")\n")


def _claim():
    return Claim(id="C1", text="We observed a strong effect (n = 40).",
                 reported_values=[ReportedValue(name="n", value="40")])


def _plan():
    return ClaimPlan(claim_id="C1", method="recompute", reason="counts supplied",
                     data_ids=["data/results.csv"])


def _submit(script=SCRIPT, reported="40", id="tu_9"):
    return tool_message("submit_result", {"status": "recomputed", "summary": "Summed n.",
                                          "values": [{"name": "n", "reported": reported}],
                                          "script": script}, id=id)


def _run(fake_paper, tmp_path):
    store = build_store(fake_paper)
    out = tmp_path / "out"
    return reproduce_claim(_claim(), _plan(), store, fake_paper, out / "work", out), out


def _results(request):
    """tool_result blocks of the last user message of a request."""
    content = request["messages"][-1]["content"]
    return [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]


def test_tools_strict():
    for t in TOOLS:
        s = t["input_schema"]
        assert t["strict"] is True and s["additionalProperties"] is False
        assert set(s["required"]) == set(s["properties"])


def test_loop_runs_code_and_submits(fake_paper, tmp_path, fake_llm):
    fake_llm.script = [tool_message("run_python", {"code": "print('hi')"}, id="tu_1"), _submit()]
    (r, chunks), out = _run(fake_paper, tmp_path)
    assert r.status == "match" and r.tool_calls == 2
    assert r.values[0].recomputed == "40" and r.values[0].comparison.status == "match"
    assert all(q["tool_choice"] == {"type": "auto"} for q in fake_llm.requests)
    first = _results(fake_llm.requests[1])[0]
    assert first["tool_use_id"] == "tu_1" and "hi" in first["content"]
    assert (out / "code/C1.py").read_text().startswith("# Reproduction script for claim C1")
    assert "RESULT n = 40" in (out / "code/C1.out.txt").read_text()
    assert r.script_id == "repro:code/C1.py#L1-7"
    assert r.output_id.startswith("repro:code/C1.out.txt#L1-")
    assert {c.kind for c in chunks} == {"code", "text_file"}


def test_mismatch(fake_paper, tmp_path, fake_llm):
    fake_llm.script = [_submit(reported="44")]
    (r, _), _ = _run(fake_paper, tmp_path)
    assert r.status == "mismatch"


def test_no_tool_call(fake_paper, tmp_path, fake_llm):
    fake_llm.script = [message("thinking aloud", model="claude-opus-5-5")] * 2
    (r, chunks), _ = _run(fake_paper, tmp_path)
    assert r.status == "could_not_run" and "without submitting" in r.notes[0]
    assert fake_llm.requests[1]["messages"][-1]["content"][-1]["text"].startswith("Call submit_result")
    assert chunks == []


def test_limit(fake_paper, tmp_path, fake_llm, monkeypatch):
    monkeypatch.setattr(rp, "MAX_TOOL_CALLS", 2)
    fake_llm.script = [tool_message("list_evidence", {"query": ""}, id=f"t{i}") for i in range(4)]
    (r, _), _ = _run(fake_paper, tmp_path)
    assert r.status == "could_not_run" and "limit reached" in r.notes[0]
    assert len(fake_llm.requests) == 3  # two calls, then one last chance after the reminder
    last = fake_llm.requests[-1]["messages"][-1]["content"]
    assert last[-1]["type"] == "text" and last[-1]["text"].startswith("Limit reached (2 tool calls)")


def test_refusal(fake_paper, tmp_path, fake_llm):
    fake_llm.script = [message(stop="refusal", category="bio", model="claude-opus-5-5")]
    (r, _), _ = _run(fake_paper, tmp_path)
    assert r.status == "could_not_run" and r.refused


def test_unknown_evidence_is_error(fake_paper, tmp_path, fake_llm):
    fake_llm.script = [tool_message("read_evidence", {"evidence_id": "nope#p9"}, id="a"), _submit()]
    (r, _), _ = _run(fake_paper, tmp_path)
    res = _results(fake_llm.requests[1])[0]
    assert res["is_error"] is True and "Unknown evidence ID" in res["content"]
    assert r.status == "match"


def test_failing_final_script_goes_back(fake_paper, tmp_path, fake_llm):
    fake_llm.script = [_submit(script="raise SystemExit(3)", id="a"),
                       _submit(script="print('no result')", id="b"), _submit(id="c")]
    (r, _), out = _run(fake_paper, tmp_path)
    errs = [_results(q)[0] for q in fake_llm.requests[1:3]]
    assert all(e["is_error"] for e in errs)
    assert "failed when rerun" in errs[0]["content"] and "no 'RESULT" in errs[1]["content"]
    assert r.status == "match"


def test_inspect_table(fake_paper, tmp_path, fake_llm):
    fake_llm.script = [tool_message("inspect_table", {"file": "data/results.csv", "sheet": ""}, id="a"),
                       _submit()]
    _run(fake_paper, tmp_path)
    res = _results(fake_llm.requests[1])[0]
    assert "is_error" not in res and "shape (2, 2)" in res["content"]


def test_finalize_and_standalone_rerun(fake_paper, tmp_path):
    run, values, chunks = finalize("C3", SCRIPT, tmp_path / "out", fake_paper, tmp_path / "w")
    assert run.ok and values == {"n": "40"}
    script = tmp_path / "out/code/C3.py"
    env = {"PATH": os.environ["PATH"], "PAPER_DIR": str(fake_paper)}
    rerun = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True)
    assert result_lines(rerun.stdout) == values
    run, values, chunks = finalize("C4", "print(1)", tmp_path / "out", fake_paper, tmp_path / "w")
    assert values == {} and chunks == [] and not (tmp_path / "out/code/C4.py").exists()


def test_result_lines():
    text = "x\nRESULT sens all = 62.3%\nRESULT a = 1\nnoise RESULT b = 2\nRESULT a = 2\n"
    assert result_lines(text) == {"sens all": "62.3%", "a": "2"}


def test_repro_checks_and_gate(fake_paper, tmp_path):
    store = build_store(fake_paper)
    _, _, chunks = finalize("C1", SCRIPT, tmp_path / "out", fake_paper, tmp_path / "w")
    from reviewer.schemas import ReproValue, Reproduction
    repro = Reproductions(chunks=chunks, items=[
        Reproduction(claim_id="C1", status="match", summary="ok.",
                     values=[ReproValue(name="n", reported="40", recomputed="40")],
                     script_id=chunks[0].id, output_id=chunks[-1].id),
        Reproduction(claim_id="C2", status="mismatch", summary="off."),
        Reproduction(claim_id="C3", status="could_not_run", summary="no data."),
    ])
    checks = repro_checks(repro)
    assert [c.status for c in checks] == ["verified", "failed", "could_not_run"]
    cit = checks[0].citations[0]
    assert cit.quote == "RESULT n = 40" and cit.evidence_id.startswith("repro:code/C1.out.txt")
    assert "Script: repro:code/C1.py" in checks[0].text
    store.chunks.extend(chunks)
    d = Dossier(paper_id="x", data_code_checks=[DataCheck(
        text="t", status="verified",
        citations=[cit, Citation(evidence_id="repro:code/C1.out.txt#L2-2", quote="RESULT n = 40")])])
    _, rep = apply_gate(d, store)
    assert rep.failed == 0 and rep.passed == 2


def test_turn_cache_control_on_copy_and_local_cache(fake_llm):
    gw = get_gateway()
    msgs = [{"role": "user", "content": "hello"}]
    a = gw.turn(stage="reproduce", tier="strong", system="s", messages=msgs, tools=TOOLS)
    assert msgs == [{"role": "user", "content": "hello"}]
    req = fake_llm.requests[0]
    assert req["messages"][0]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    b = gw.turn(stage="reproduce", tier="strong", system="s", messages=msgs, tools=TOOLS)
    assert len(fake_llm.requests) == 1 and b.content == a.content
    assert a.content[0]["type"] == "tool_use" and a.content[0]["name"] == "submit_result"


def _recompute_plan_script():
    state = {"n": 0}

    def reply(request):
        if "tools" in request:
            state["n"] += 1
            return _submit(id=f"s{state['n']}")
        content = request["messages"][0]["content"]
        text = "\n\n".join(b["text"] for b in content) if isinstance(content, list) else content
        props = request["output_config"]["format"]["schema"]["properties"]
        if "items" in props:
            return message(json.dumps({"items": [{"claim_id": "C1", "method": "recompute",
                                                  "reason": "counts", "data_ids": ["data/results.csv"]}]}),
                           model=request["model"])
        return message(reply_for(request, text), model=request["model"])
    return [reply] * 20


def test_full_pipeline_with_reproduction(fake_paper, tmp_path, fake_llm):
    fake_llm.script = _recompute_plan_script()
    out = tmp_path / "out"
    run_stages(fake_paper, out, STAGES, RunOptions())
    repro = Reproductions.model_validate_json((out / "04_reproduce.json").read_text())
    assert repro.items[0].claim_id == "C1" and repro.chunks
    judge_req = next(r for r in fake_llm.requests
                     if r.get("output_config", {}).get("format", {}).get("schema", {})
                     .get("properties", {}).get("recommendation"))
    prompt = judge_req["messages"][0]["content"][1]["text"]
    assert "Reproduction: " in prompt and "[repro:code/C1.out.txt#L1-" in prompt
    d = Dossier.model_validate_json((out / "dossier.json").read_text())
    rc = [c for c in d.data_code_checks if c.citations and c.citations[0].evidence_id.startswith("repro:")]
    assert rc and rc[0].citations[0].verified is True
    assert "repro:code/C1.out.txt" in (out / "dossier.md").read_text()
    # full_store sees the reproduction chunks
    from reviewer.pipeline import StageContext
    ctx = StageContext(paper_dir=fake_paper, out_dir=out, paper_id="fake_paper", options=RunOptions(),
                       outputs={s.name: s.output for s in STAGES}, available={"ingest", "reproduce"})
    assert full_store(ctx).resolve(repro.items[0].output_id) is not None


# --- het.6: values computed under a different definition ------------------------------------

def _submit_values(values, id="tu_d"):
    return tool_message("submit_result", {"status": "recomputed", "summary": "Related quantity.",
                                          "values": values, "script": SCRIPT}, id=id)


def test_tool_schema_requires_definition():
    item = next(t for t in TOOLS if t["name"] == "submit_result")["input_schema"]["properties"]["values"]["items"]
    assert set(item["required"]) == {"name", "reported", "definition", "definition_note"}
    assert item["properties"]["definition"]["enum"] == ["as_reported", "different"]


def test_different_definition_not_compared(fake_paper, tmp_path, fake_llm):
    fake_llm.script = [_submit_values([{"name": "n", "reported": "55", "definition": "different",
                                        "definition_note": "subset only"}])]
    (r, chunks), _ = _run(fake_paper, tmp_path)
    v = r.values[0]
    assert v.definition == "different" and v.comparison is None and v.recomputed == "40"
    assert r.status == "not_comparable"
    check = repro_checks(Reproductions(items=[r], chunks=chunks))[0]
    assert check.status == "could_not_run"
    assert "under a different definition (subset only)" in check.text
    assert "not directly comparable" in check.text
    from reviewer.stages.judge import repro_lines
    assert any("different definition (subset only)" in line for line in repro_lines(r))


def test_as_reported_plus_different_is_match(fake_paper, tmp_path, fake_llm):
    script = SCRIPT + "print('RESULT half = 20')\n"
    fake_llm.script = [tool_message("submit_result", {
        "status": "recomputed", "summary": "s", "script": script, "values": [
            {"name": "n", "reported": "40", "definition": "as_reported", "definition_note": ""},
            {"name": "half", "reported": "99", "definition": "different", "definition_note": "one arm"}]})]
    (r, _), _ = _run(fake_paper, tmp_path)
    assert r.status == "match"
    assert [v.comparison is None for v in r.values] == [False, True]


# --- het.7: the paper's stated definition comes first ---------------------------------------

def test_prompt_stated_definition_rule():
    from reviewer.stages.plan import load_prompt
    text = load_prompt("reproduce")
    assert "If the paper states the definition, denominator or subset" in text
    assert "only when the data cannot express the paper's definition" in text
    desc = next(t for t in TOOLS if t["name"] == "submit_result")["description"]
    assert "use 'as_reported' even when the exact samples are uncertain" in desc


def test_judge_rejects_reproduction():
    """Spec het.8: a rejected match is not counted as a check."""
    from reviewer.stages.judge import ModelJudgment, clean_judgment, repro_checks
    from reviewer.schemas import Claim, Reproduction, Reproductions, ReproValue
    repro = Reproductions(items=[
        Reproduction(claim_id="C1", status="match", summary="Got 1.47.",
                     values=[ReproValue(name="rate", reported="1.5", recomputed="1.47")]),
        Reproduction(claim_id="C2", status="could_not_run", summary="No data."),
        Reproduction(claim_id="C3", status="mismatch", summary="Got 2."),
    ])
    checks = repro_checks(repro, {"C1": "different denominator"})
    assert checks[0].status == "could_not_run"
    assert checks[0].text.startswith("C1: Not counted as a check: the reproduction measured a "
                                     "different quantity (different denominator).")
    assert checks[2].status == "failed"
    raw = ModelJudgment.model_validate({
        "claims": [], "data_code_checks": [], "reporting_gaps": [], "missing_information": [],
        "questions": [], "recommendation": "Minor revision", "confidence": "low",
        "recommendation_rationale": "r",
        "rejected_reproductions": [{"claim_id": "C1", "reason": "different denominator."},
                                   {"claim_id": "C2", "reason": "x"}, {"claim_id": "C9", "reason": "y"}]})
    from reviewer.evidence.store import EvidenceStore
    j = clean_judgment(raw, [Claim(id=c, text="t") for c in ("C1", "C2", "C3")], None,
                       EvidenceStore(paper_id="p", main_paper="paper.pdf", chunks=[]), repro)
    assert j.rejected_reproductions == {"C1": "different denominator"}
    assert sum("dropped rejection" in n for n in j.notes) == 2
    by = {c.text.split(":")[0]: c.status for c in j.data_code_checks}
    assert by["C1"] == "could_not_run" and by["C3"] == "failed"


def test_judge_schema_has_rejections():
    from reviewer.llm.gateway import _output_config
    from reviewer.stages.judge import ModelJudgment
    schema = _output_config(ModelJudgment, "high")["format"]["schema"]
    assert "rejected_reproductions" in schema["required"]
