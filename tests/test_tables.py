import numpy as np
import openpyxl
import pandas as pd

from reviewer.evidence.tables import describe_frame, detect_header, ingest_table


def test_detect_header_under_title_rows():
    raw = pd.DataFrame(
        [
            ["Table S2. Mutations identified", None, None],
            [None, None, None],
            ["Patient", "Age", "AF"],
            ["P1", 50, 0.25],
            ["P2", 61, 0.5],
        ],
        dtype=object,
    )
    df, preamble, header_row = detect_header(raw)
    assert header_row == 1  # after empty-row cleanup
    assert preamble == "Table S2. Mutations identified"
    assert list(df.columns) == ["Patient", "Age", "AF"]
    assert df.shape == (2, 3)
    assert str(df["Age"].dtype).startswith("int") and df["AF"].dtype == float


def test_blank_and_duplicate_columns():
    raw = pd.DataFrame([["x", "", "x"], ["1", "2", "3"]], dtype=object)
    df, _, _ = detect_header(raw)
    assert list(df.columns) == ["x", "col_2", "x.2"]


def test_describe_large_frame_shows_sample():
    df = pd.DataFrame({"a": np.arange(100), "b": ["t"] * 100})
    text, meta = describe_frame(df, "data/x.csv")
    assert "Shape: 100 rows x 2 columns" in text and "Rows 1-10 of 100:" in text
    assert meta["rows_shown"] == 10 and meta["dtypes"] == {"a": "int", "b": "text"}


def test_small_csv(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/t.csv").write_text("model,c_statistic\nage+sex,0.534\nfull,0.903\n")
    r = ingest_table(tmp_path, "data/t.csv")
    assert r.errors == []
    [c] = r.chunks
    assert c.id == "data/t.csv" and c.kind == "table"
    assert c.location.render() == "data/t.csv"
    assert "All rows:" in c.text and "full,0.903" in c.text
    assert c.meta["dtypes"] == {"model": "text", "c_statistic": "float"}
    assert ingest_table(tmp_path, "data/t.csv") == r


def test_xlsx_two_sheets(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Table S1"
    ws.append(["Table S1. Title"])
    ws.append([])
    ws.append(["gene", "n"])
    ws.append(["TP53", 3])
    ws2 = wb.create_sheet("Empty")
    del ws2
    wb.save(tmp_path / "s.xlsx")
    r = ingest_table(tmp_path, "s.xlsx")
    assert r.errors == []
    assert [c.id for c in r.chunks] == ["s.xlsx#sheet:Table S1", "s.xlsx#sheet:Empty"]
    assert r.chunks[0].meta["preamble"] == "Table S1. Title"
    assert "TP53,3" in r.chunks[0].text
    assert "Shape: 0 rows x 0 columns" in r.chunks[1].text


def test_bad_files(tmp_path):
    (tmp_path / "bad.xlsx").write_bytes(b"garbage")
    r = ingest_table(tmp_path, "bad.xlsx")
    assert r.chunks == [] and r.errors
    (tmp_path / "empty.csv").write_text("")
    r = ingest_table(tmp_path, "empty.csv")
    assert r.errors == [] and "Shape: 0 rows x 0 columns" in r.chunks[0].text
    assert ingest_table(tmp_path, "missing.csv").errors


def test_starter_set(starter_papers):
    seen = {}
    for folder in starter_papers:
        for p in sorted(folder.rglob("*")):
            if p.suffix.lower() in {".csv", ".xlsx", ".xls"}:
                rel = p.relative_to(folder).as_posix()
                r = ingest_table(folder, rel)
                assert r.errors == [], r.errors
                assert r.chunks
                seen[f"{folder.name[:2]}/{rel}"] = r
    cohen = seen["02/data/supplementary_tables_S1_to_S11.xlsx"]
    assert len(cohen.chunks) == 11
    s2 = cohen.chunks[1]
    assert s2.id.endswith("#sheet:Table S2") and s2.meta["preamble"].startswith("Table S2.")
    assert s2.meta["columns"][0] == "Patient ID #"
    m02 = seen["05/data/supplementary_table_02.xlsx"]
    assert len(m02.chunks) == 9
    assert len(seen["05/data/supplementary_table_08.xls"].chunks) == 2
