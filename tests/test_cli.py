import shutil

import pytest

from reviewer.cli import find_papers, main
from reviewer.report import RunReport

from conftest import STARTER, STARTER_PAPERS


@pytest.fixture
def collection(fake_paper, tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    (root / "README.md").write_text("# Collection\n")
    shutil.copytree(fake_paper, root / "01_first")
    shutil.copytree(fake_paper, root / "02_second")
    (root / "docs").mkdir()
    (root / "docs" / "notes.txt").write_text("no pdf here")
    return root


def test_find_papers(collection, fake_paper, tmp_path):
    assert find_papers(fake_paper) == [fake_paper]
    assert find_papers(collection) == [collection / "01_first", collection / "02_second"]
    nopdf = tmp_path / "nopdf"
    (nopdf / "data").mkdir(parents=True)
    (nopdf / "data" / "x.csv").write_text("a\n1\n")
    assert find_papers(nopdf) == [nopdf]


def _stage_statuses(out, paper):
    rep = RunReport.model_validate_json((out / paper / "run.json").read_text())
    return {s.name: s.status for s in rep.stages}


def test_main_collection(collection, tmp_path, capsys):
    out = tmp_path / "out"
    assert main([str(collection), "--out", str(out), "--no-llm"]) == 0
    printed = capsys.readouterr().out
    assert "Done: 2 papers, 2 dossiers" in printed
    assert printed.count("dossier OK") == 2
    for paper in ("01_first", "02_second"):
        for f in ("dossier.json", "dossier.md", "run.json", "00_store.json"):
            assert (out / paper / f).is_file()
    assert not (out / "docs").exists()

    # with the (fake) model on, a second run skips everything
    assert main([str(collection), "--out", str(out)]) == 0
    assert main([str(collection), "--out", str(out)]) == 0
    assert set(_stage_statuses(out, "01_first").values()) == {"skipped"}
    assert main([str(collection), "--out", str(out), "--force", "--jobs", "1"]) == 0
    assert set(_stage_statuses(out, "01_first").values()) == {"ran"}
    assert main([str(collection), "--out", str(out), "--from", "render"]) == 0
    assert _stage_statuses(out, "02_second") == {
        "fetch": "skipped", "ingest": "skipped", "understand": "skipped", "plan": "skipped", "reproduce": "skipped", "crosscheck": "skipped", "figures": "skipped", "judge": "skipped", "dossier": "skipped", "render": "ran"}


def test_usage_errors(fake_paper, tmp_path):
    with pytest.raises(SystemExit) as e:
        main([str(tmp_path / "missing")])
    assert e.value.code == 2
    with pytest.raises(SystemExit) as e:
        main([str(fake_paper), "--out", str(fake_paper / "output")])
    assert e.value.code == 2
    with pytest.raises(SystemExit) as e:
        main([str(fake_paper), "--from", "nope"])
    assert e.value.code == 2


@pytest.mark.skipif(not STARTER_PAPERS, reason="starter papers not present")
def test_starter_collection(tmp_path, capsys):
    out = tmp_path / "out"
    assert main([str(STARTER), "--out", str(out), "--no-llm"]) == 0
    assert "Done: 5 papers, 5 dossiers" in capsys.readouterr().out
    for p in STARTER_PAPERS:
        assert (out / p.name / "dossier.md").read_text().startswith("# Review dossier: ")
