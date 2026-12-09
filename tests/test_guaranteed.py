import dataclasses
import re

import pytest

from reviewer import pipeline
from reviewer.pipeline import RunOptions, run_paper
from reviewer.report import RunReport
from reviewer.schemas import Dossier
from reviewer.stages import core
from reviewer.stages.core import STAGES


def _outputs_ok(out):
    d = Dossier.model_validate_json((out / "dossier.json").read_text())
    md = (out / "dossier.md").read_text()
    assert len(re.findall(r"^## \d\. ", md, flags=re.M)) == 7
    rep = RunReport.model_validate_json((out / "run.json").read_text())
    return d, md, rep


def _broken(stage_name):
    def boom(ctx):
        raise RuntimeError(f"injected failure in {stage_name}")
    return [dataclasses.replace(s, run=boom) if s.name == stage_name else s for s in STAGES]


@pytest.mark.parametrize("stage", ["ingest", "dossier", "render"])
def test_injected_stage_failure(fake_paper, tmp_path, stage):
    o = run_paper(fake_paper, tmp_path / "out", RunOptions(), stages=_broken(stage))
    assert o.dossier_ok
    d, md, rep = _outputs_ok(tmp_path / "out" / "fake_paper")
    msg = f"{stage}: RuntimeError: injected failure in {stage}"
    assert msg in d.errors and msg in md and msg in rep.errors
    assert "## Pipeline notes" in md and rep.dossier_written


def test_runner_failure(fake_paper, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk on fire")
    monkeypatch.setattr(pipeline, "run_stages", boom)
    o = run_paper(fake_paper, tmp_path / "out", RunOptions())
    assert o.dossier_ok
    d, md, rep = _outputs_ok(tmp_path / "out" / "fake_paper")
    assert "pipeline: OSError: disk on fire" in d.errors and "disk on fire" in md
    assert rep.stages == []


def test_bad_from_stage(fake_paper, tmp_path):
    o = run_paper(fake_paper, tmp_path / "out", RunOptions(from_stage="nope"))
    assert o.dossier_ok and any("unknown stage" in e for e in o.errors)


def test_template_failure_everywhere(fake_paper, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("template broken")
    monkeypatch.setattr(core, "render_markdown", boom)
    monkeypatch.setattr(pipeline, "render_markdown", boom)
    o = run_paper(fake_paper, tmp_path / "out", RunOptions())
    assert o.dossier_ok
    d, md, rep = _outputs_ok(tmp_path / "out" / "fake_paper")
    assert "render: RuntimeError: template broken" in d.errors
    assert "plain layout used" in md


def test_missing_and_empty_folders(tmp_path):
    o = run_paper(tmp_path / "ghost", tmp_path / "out", RunOptions())
    assert o.dossier_ok
    d, md, _ = _outputs_ok(tmp_path / "out" / "ghost")
    assert any(e.startswith("ingest: ValueError") for e in d.errors)
    (tmp_path / "empty").mkdir()
    o = run_paper(tmp_path / "empty", tmp_path / "out", RunOptions())
    assert o.dossier_ok and o.errors == []
    _outputs_ok(tmp_path / "out" / "empty")


def test_recovery_after_repair(fake_paper, tmp_path):
    run_paper(fake_paper, tmp_path / "out", RunOptions(), stages=_broken("dossier"))
    o = run_paper(fake_paper, tmp_path / "out", RunOptions())
    assert o.errors == []
    st = {r.name: r.status for r in o.stages}
    assert st == {"fetch": "skipped", "ingest": "skipped", "understand": "skipped", "plan": "skipped", "reproduce": "skipped", "crosscheck": "skipped", "figures": "skipped", "judge": "skipped", "dossier": "ran", "render": "ran"}
    d, md, _ = _outputs_ok(tmp_path / "out" / "fake_paper")
    assert d.errors == [] and "Pipeline notes" not in md
