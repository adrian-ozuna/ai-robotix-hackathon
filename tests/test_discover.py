import pytest

from reviewer.evidence.discover import classify, discover


@pytest.mark.parametrize(
    "path,kind",
    [
        ("README.md", "readme"),
        ("data/readme.txt", "readme"),
        ("paper.pdf", "pdf"),
        ("x/Paper.PDF", "pdf"),
        ("data/a.csv", "table"),
        ("data/a.tsv", "table"),
        ("data/a.xlsx", "table"),
        ("data/a.xls", "table"),
        ("data/x.rda", "rdata"),
        ("data/x.RData", "rdata"),
        ("data/x.rds", "rdata"),
        ("code/run.py", "code"),
        ("code/analysis.R", "code"),
        ("Snakefile", "code"),
        ("docs/x.Rd", "text"),
        ("DESCRIPTION", "text"),
        ("LICENSE", "text"),
        ("notes.txt", "text"),
        ("fig.png", "other"),
        ("data.zip", "other"),
    ],
)
def test_classify(path, kind):
    assert classify(path) == kind


def _touch(root, rel, size=10):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)


def test_discover_standard_layout(tmp_path):
    for rel in ["paper.pdf", "README.md", "supplements/si.pdf", "data/t.csv", "code/run.py",
                ".hidden", ".git/config", "__pycache__/a.pyc"]:
        _touch(tmp_path, rel)
    inv = discover(tmp_path)
    paths = [f.path for f in inv.files]
    assert paths == sorted(paths)
    assert paths == ["README.md", "code/run.py", "data/t.csv", "paper.pdf", "supplements/si.pdf"]
    assert inv.main_paper == "paper.pdf"
    kinds = {f.path: f.kind for f in inv.files}
    assert kinds["paper.pdf"] == "paper_pdf"
    assert kinds["supplements/si.pdf"] == "pdf"
    assert inv.paper_id == tmp_path.name
    assert [f.path for f in inv.of_kind("table", "code")] == ["code/run.py", "data/t.csv"]


def test_discover_main_paper_without_fixed_name(tmp_path):
    _touch(tmp_path, "Smith2020.pdf", 100)
    _touch(tmp_path, "Smith2020_supplement.pdf", 1000)
    assert discover(tmp_path).main_paper == "Smith2020.pdf"


def test_discover_main_paper_nested(tmp_path):
    _touch(tmp_path, "supplementary/big.pdf", 1000)
    _touch(tmp_path, "article/main.pdf", 100)
    assert discover(tmp_path).main_paper == "article/main.pdf"


def test_discover_empty_and_missing(tmp_path):
    inv = discover(tmp_path)
    assert inv.files == [] and inv.main_paper is None
    with pytest.raises(ValueError):
        discover(tmp_path / "nope")


def test_starter_set(starter_papers):
    for folder in starter_papers:
        inv = discover(folder)
        assert inv.main_paper == "paper.pdf", folder
        kinds = {f.path: f.kind for f in inv.files}
        assert kinds["README.md"] == "readme"
        assert "other" not in kinds.values(), kinds
        for path, kind in kinds.items():
            if path.endswith(".rda"):
                assert kind == "rdata"
            if path.endswith((".Rd", "DESCRIPTION", "LICENSE")):
                assert kind == "text"
            if path.endswith((".csv", ".xlsx", ".xls")):
                assert kind == "table"
            if path.startswith("supplements/"):
                assert kind == "pdf"
