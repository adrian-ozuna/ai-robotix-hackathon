import json

import pytest

from reviewer.pipeline import MANIFEST, RunOptions, Stage, run_paper, run_stages
from reviewer.report import RunReport
from reviewer.schemas import Dossier
from reviewer.stages.core import STAGES


def statuses(results):
    return [r.status for r in results]


def test_core_stages_run_then_skip(fake_paper, tmp_path):
    out = tmp_path / "out"
    r1 = run_stages(fake_paper, out, STAGES, RunOptions())
    assert statuses(r1) == ["ran"] * 10
    r2 = run_stages(fake_paper, out, STAGES, RunOptions())
    assert statuses(r2) == ["skipped"] * 10
    md = (out / "dossier.md").read_text()
    assert md.startswith("# Review dossier: Fake paper\n")
    assert md.count("\n## ") == 7
    assert Dossier.model_validate_json((out / "dossier.json").read_text()).errors == []


def test_edit_store_reruns_ingest(fake_paper, tmp_path):
    out = tmp_path / "out"
    run_stages(fake_paper, out, STAGES, RunOptions())
    (out / "00_store.json").write_text((out / "00_store.json").read_text() + " ")
    r = run_stages(fake_paper, out, STAGES, RunOptions())
    # ingest reruns (hash mismatch) and reproduces the same store, so later stages stay valid
    assert statuses(r) == ["skipped", "ran"] + ["skipped"] * 8


def test_paper_folder_change_reruns_ingest(fake_paper, tmp_path):
    out = tmp_path / "out"
    run_stages(fake_paper, out, STAGES, RunOptions())
    (fake_paper / "data/more.csv").write_text("a,b\n1,2\n")
    r = run_stages(fake_paper, out, STAGES, RunOptions())
    assert statuses(r) == ["ran"] * 10  # new store -> dossier and render read it
    assert "data/more.csv" in (out / "00_store.json").read_text()


def make_toy(calls, versions=None, fail=None, outputs=None):
    versions = versions or {}
    outputs = outputs or {}

    def runner(name):
        def run(ctx):
            calls.append(name)
            if fail == name:
                raise RuntimeError(f"{name} broke")
            return outputs.get(name, f"{name} output")
        return run

    return [
        Stage("a", "a.txt", versions.get("a", "1"), runner("a")),
        Stage("b", "b.txt", versions.get("b", "1"), runner("b"), inputs=("a",)),
        Stage("c", "c.txt", versions.get("c", "1"), runner("c"), inputs=("b",), tolerant=True),
    ]


def test_version_bump_invalidates_downstream(tmp_path):
    calls = []
    run_stages(tmp_path, tmp_path / "o", make_toy(calls), RunOptions())
    calls.clear()
    r = run_stages(tmp_path, tmp_path / "o", make_toy(calls, {"b": "2"}), RunOptions())
    assert statuses(r) == ["skipped", "ran", "skipped"]  # b's output identical -> c still valid
    calls.clear()
    r = run_stages(tmp_path, tmp_path / "o",
                   make_toy(calls, {"b": "3"}, outputs={"b": "new"}), RunOptions())
    assert statuses(r) == ["skipped", "ran", "ran"] and calls == ["b", "c"]


def test_force_and_from(tmp_path):
    calls = []
    run_stages(tmp_path, tmp_path / "o", make_toy(calls), RunOptions())
    calls.clear()
    r = run_stages(tmp_path, tmp_path / "o", make_toy(calls), RunOptions(force=True))
    assert statuses(r) == ["ran"] * 3
    calls.clear()
    r = run_stages(tmp_path, tmp_path / "o", make_toy(calls), RunOptions(from_stage="b"))
    assert statuses(r) == ["skipped", "ran", "ran"] and calls == ["b", "c"]
    with pytest.raises(ValueError):
        run_stages(tmp_path, tmp_path / "o", make_toy(calls), RunOptions(from_stage="zzz"))


def test_failure_and_retry(tmp_path):
    calls = []
    r = run_stages(tmp_path, tmp_path / "o", make_toy(calls, fail="b"), RunOptions())
    assert statuses(r) == ["ran", "failed", "ran"]  # c is tolerant
    assert r[1].error == "RuntimeError: b broke"
    manifest = json.loads((tmp_path / "o" / MANIFEST).read_text())
    assert "b" not in manifest
    calls.clear()
    r = run_stages(tmp_path, tmp_path / "o", make_toy(calls), RunOptions())
    assert statuses(r) == ["skipped", "ran", "ran"]


def test_missing_input_and_no_llm(tmp_path):
    calls = []
    stages = make_toy(calls, fail="a")
    r = run_stages(tmp_path, tmp_path / "o", stages, RunOptions())
    assert statuses(r) == ["failed", "not_run", "ran"]
    assert r[1].reason == "missing input: a"
    llm = [Stage("x", "x.txt", "1", lambda ctx: "x", uses_llm=True)]
    r = run_stages(tmp_path, tmp_path / "o2", llm, RunOptions(no_llm=True))
    assert statuses(r) == ["not_run"] and r[0].reason == "--no-llm"


def test_tolerant_with_missing_input_never_skipped(tmp_path):
    calls = []
    run_stages(tmp_path, tmp_path / "o", make_toy(calls, fail="a"), RunOptions())
    calls.clear()
    r = run_stages(tmp_path, tmp_path / "o", make_toy(calls, fail="a"), RunOptions())
    assert statuses(r) == ["failed", "not_run", "ran"]


def test_corrupt_manifest(tmp_path):
    calls = []
    run_stages(tmp_path, tmp_path / "o", make_toy(calls), RunOptions())
    (tmp_path / "o" / MANIFEST).write_text("{not json")
    r = run_stages(tmp_path, tmp_path / "o", make_toy(calls), RunOptions())
    assert statuses(r) == ["ran"] * 3


def test_run_paper_writes_run_json(fake_paper, tmp_path):
    o = run_paper(fake_paper, tmp_path / "out", RunOptions(no_llm=True))
    assert o.dossier_ok and o.errors == []
    rep = RunReport.model_validate_json((tmp_path / "out" / "fake_paper" / "run.json").read_text())
    assert [s.name for s in rep.stages] == ["fetch", "ingest", "understand", "plan", "reproduce", "crosscheck", "figures", "judge",
                                             "dossier", "render"]
    assert rep.stages[2].status == "not_run" and rep.stages[2].reason == "--no-llm"
    assert rep.llm.calls == 0 and rep.dossier_written and rep.options["no_llm"] is True
    assert rep.finished_at and rep.wall_seconds >= 0
