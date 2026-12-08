import shutil
from pathlib import Path

import pymupdf
import pytest

from reviewer.evidence.store import STORE_FILENAME, EvidenceStore, build_and_save, build_store

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fake_paper(tmp_path):
    root = tmp_path / "fake_paper"
    (root / "data").mkdir(parents=True)
    (root / "code").mkdir()
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "We observed a strong effect (n = 40).")
    page.insert_text((72, 300), "Table 1. Summary of results")
    doc.save(root / "paper.pdf")
    (root / "README.md").write_text("# Fake paper\nData in data/.\n")
    (root / "data/results.csv").write_text("group,n\nA,20\nB,20\n")
    shutil.copy(FIXTURES / "analysis.R", root / "code/analysis.R")
    (root / "figure.png").write_bytes(b"\x89PNG\r\n")
    return root


def test_build_fake_paper(fake_paper):
    s = build_store(fake_paper)
    assert s.paper_id == "fake_paper" and s.main_paper == "paper.pdf"
    assert s.errors == []
    assert [f.path for f in s.files][0] == "paper.pdf"
    assert s.chunks[0].id == "paper.pdf#p1.b1"
    kinds = {f.path: (f.kind, f.n_chunks) for f in s.files}
    assert kinds["figure.png"] == ("other", 0)
    assert kinds["data/results.csv"] == ("table", 1)
    assert kinds["README.md"][0] == "readme"
    by_kind = {c.kind for c in s.chunks}
    assert by_kind == {"text", "table_caption", "table", "code", "text_file"}
    assert next(f for f in s.files if f.path == "paper.pdf").pages == 1


def test_resolve(fake_paper):
    s = build_store(fake_paper)
    c = s.resolve("paper.pdf#p1.tab1")
    assert c is not None and c.location.render() == "paper.pdf, p.1, Table 1"
    assert s.resolve(" data/results.csv ").kind == "table"
    assert s.resolve("README.md#L1-2").text == "# Fake paper\nData in data/."
    assert s.resolve("code/analysis.R#L1-1") is None  # not a chunk boundary
    for bad in ["paper.pdf#p1", "paper.pdf#p9.b1", "nope.pdf#p1.b1", "garbage##", "", None]:
        assert s.resolve(bad) is None
    assert [c.id for c in s.chunks_for("data/results.csv")] == ["data/results.csv"]


def test_corrupt_pdf_recorded(fake_paper):
    (fake_paper / "supplement.pdf").write_bytes(b"broken")
    s = build_store(fake_paper)
    assert any("supplement.pdf" in e for e in s.errors)
    assert s.resolve("paper.pdf#p1.b1") is not None


def test_save_load_deterministic(fake_paper, tmp_path):
    p1 = build_and_save(fake_paper, tmp_path / "out1")
    p2 = build_and_save(fake_paper, tmp_path / "out2")
    assert p1 == tmp_path / "out1" / "fake_paper" / STORE_FILENAME
    assert p1.read_bytes() == p2.read_bytes()
    assert str(fake_paper) not in p1.read_text()
    loaded = EvidenceStore.load(p1)
    assert loaded == build_store(fake_paper)
    assert loaded.resolve("paper.pdf#p1.b1").text.startswith("We observed")


def test_not_a_folder(tmp_path):
    with pytest.raises(ValueError):
        build_store(tmp_path / "missing")


SAMPLES = {
    "04_": [
        ("paper.pdf#p9.tab2", "Table 2. Most frequently altered GBM CAN- genes"),
        ("data/ParsonsGBM08.rda#obj:GeneAlterGBM", "data/ParsonsGBM08.rda, object GeneAlterGBM"),
        ("README.md#L1-", None),
    ],
    "02_": [
        ("data/supplementary_tables_S1_to_S11.xlsx#sheet:Table S6",
         "data/supplementary_tables_S1_to_S11.xlsx, sheet Table S6"),
    ],
}


def test_starter_set(starter_papers, tmp_path):
    for folder in starter_papers:
        path = build_and_save(folder, tmp_path)
        s = EvidenceStore.load(path)
        assert s.errors == [], s.errors
        assert s.main_paper == "paper.pdf" and s.chunks
        assert s.resolve("paper.pdf#p1.b1") is not None
        assert s.resolve("paper.pdf#p999.b1") is None
        for eid, start in SAMPLES.get(folder.name[:3], []):
            if eid.endswith("#L1-"):
                readme = s.chunks_for("README.md")[0]
                assert s.resolve(readme.id) is readme
                continue
            c = s.resolve(eid)
            assert c is not None and c.text.startswith(start), eid
        if folder.name.startswith("04_"):
            assert build_store(folder).model_dump_json(indent=1) == path.read_text()
