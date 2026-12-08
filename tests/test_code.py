from pathlib import Path

from reviewer.evidence.code import MAX_FILE_BYTES, ingest_lines, read_lines, split_lines
from reviewer.schemas import parse_evidence_id

FIXTURES = Path(__file__).parent / "fixtures"


def test_split_without_blanks():
    assert split_lines(["x"] * 150) == [(1, 60), (61, 120), (121, 150)]
    assert split_lines([]) == []
    assert split_lines(["x"] * 60) == [(1, 60)]


def test_split_prefers_blank_line():
    lines = ["x"] * 150
    lines[49] = ""  # line 50
    assert split_lines(lines)[0] == (1, 50)
    lines2 = ["x"] * 150
    lines2[9] = ""  # line 10: too early to break on
    assert split_lines(lines2)[0] == (1, 60)


def test_fixture_ranges_resolve_exactly():
    r = ingest_lines(FIXTURES, "analysis.R", "code")
    assert r.errors == [] and len(r.chunks) >= 2
    file_lines = (FIXTURES / "analysis.R").read_text().splitlines()
    covered = []
    for c in r.chunks:
        loc = parse_evidence_id(c.id)
        assert c.location == loc and c.kind == "code"
        a, b = loc.line_start, loc.line_end
        assert b - a + 1 <= 60
        assert c.text == read_lines(FIXTURES, "analysis.R", a, b) == "\n".join(file_lines[a - 1:b])
        covered.extend(range(a, b + 1))
    assert covered == list(range(1, len(file_lines) + 1))
    assert r.chunks[0].location.render().startswith("analysis.R, L1–")


def test_bad_files(tmp_path):
    (tmp_path / "empty.py").write_text("")
    assert ingest_lines(tmp_path, "empty.py", "code").model_dump()["chunks"] == []
    (tmp_path / "bin.dat").write_bytes(b"ab\x00cd")
    assert "binary" in ingest_lines(tmp_path, "bin.dat", "text_file").errors[0]
    (tmp_path / "big.txt").write_bytes(b"a\n" * (MAX_FILE_BYTES // 2 + 1))
    assert "too large" in ingest_lines(tmp_path, "big.txt", "text_file").errors[0]
    assert ingest_lines(tmp_path, "missing.R", "code").errors


def test_starter_text_files(starter_papers):
    folder = next(p for p in starter_papers if p.name.startswith("04_"))
    for rel in ["README.md", "data/bioconductor_documentation/DESCRIPTION",
                "data/bioconductor_documentation/GeneAlterGBM.Rd"]:
        r = ingest_lines(folder, rel, "text_file")
        assert r.errors == [] and r.chunks and r.chunks[0].kind == "text_file"
