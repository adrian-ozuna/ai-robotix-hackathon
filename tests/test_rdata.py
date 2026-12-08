import pandas as pd
import pyreadr

from reviewer.evidence.rdata import ingest_rdata


def test_rds_roundtrip(tmp_path):
    df = pd.DataFrame({"gene": pd.Categorical(["TP53", "IDH1"]), "n": [3.0, 12.0]})
    pyreadr.write_rds(str(tmp_path / "counts.rds"), df)
    r = ingest_rdata(tmp_path, "counts.rds")
    assert r.errors == []
    [c] = r.chunks
    assert c.id == "counts.rds#obj:counts" and c.kind == "rdata"
    assert c.location.render() == "counts.rds, object counts"
    assert c.meta["dtypes"] == {"gene": "category", "n": "float"}
    assert "IDH1,12" in c.text


def test_corrupt(tmp_path):
    (tmp_path / "x.rda").write_bytes(b"nope")
    r = ingest_rdata(tmp_path, "x.rda")
    assert r.chunks == [] and r.errors


def test_parsons(starter_papers):
    folder = next(p for p in starter_papers if p.name.startswith("04_"))
    r = ingest_rdata(folder, "data/ParsonsGBM08.rda")
    assert r.errors == []
    shapes = {c.meta["object"]: (c.meta["n_rows"], c.meta["n_cols"]) for c in r.chunks}
    assert shapes == {
        "BackRatesGBM": (3, 26),
        "GeneAlterGBM": (875, 7),
        "GeneCovGBM": (372078, 5),
        "GeneSampGBM": (41342, 3),
    }
    assert r.chunks[0].meta["columns"][0] == "rownames"
    assert r.chunks[1].id == "data/ParsonsGBM08.rda#obj:GeneAlterGBM"
