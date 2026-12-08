import pytest

from reviewer.schemas import (
    Chunk,
    Citation,
    Claim,
    ClaimAssessment,
    Dossier,
    Finding,
    Location,
    Verdict,
    format_evidence_id,
    parse_evidence_id,
)

CASES = [
    ("README.md", {}, "README.md"),
    ("paper.pdf#p4", {"page": 4}, "paper.pdf, p.4"),
    ("paper.pdf#p4.b12", {"page": 4, "block": 12}, "paper.pdf, p.4"),
    ("paper.pdf#p5.tab2", {"page": 5, "table": 2}, "paper.pdf, p.5, Table 2"),
    ("paper.pdf#p3.fig1", {"page": 3, "figure": 1}, "paper.pdf, p.3, Fig. 1"),
    ("data/S.xlsx#sheet:Table S1", {"sheet": "Table S1"}, "data/S.xlsx, sheet Table S1"),
    ("data/S.xlsx#sheet:a#b", {"sheet": "a#b"}, "data/S.xlsx, sheet a#b"),
    ("data/x.rda#obj:GeneAlterGBM", {"obj": "GeneAlterGBM"}, "data/x.rda, object GeneAlterGBM"),
    ("code/a.R#L40-62", {"line_start": 40, "line_end": 62}, "code/a.R, L40–62"),
    ("code/a.R#L7-7", {"line_start": 7, "line_end": 7}, "code/a.R, L7–7"),
]


@pytest.mark.parametrize("eid,fields,rendered", CASES)
def test_parse_format_render(eid, fields, rendered):
    loc = parse_evidence_id(eid)
    assert loc.model_dump(exclude_none=True) == {"file": eid.split("#")[0], **fields}
    assert format_evidence_id(loc) == eid
    assert loc.to_id() == eid
    assert loc.render() == rendered


@pytest.mark.parametrize(
    "bad", ["", "#p1", "x.pdf#", "x.pdf#p0", "x.pdf#q3", "x.pdf#p1.c2", "x#L9-3", "x#sheet:", "x#obj:"]
)
def test_malformed_ids(bad):
    with pytest.raises(ValueError):
        parse_evidence_id(bad)


def test_invalid_location_shape():
    with pytest.raises(ValueError):
        format_evidence_id(Location(file="x.pdf", block=3))
    with pytest.raises(ValueError):
        format_evidence_id(Location(file="x.pdf", page=1, block=2, table=3))
    with pytest.raises(ValueError):
        format_evidence_id(Location(file="x", line_start=3))


def test_chunk_round_trip():
    c = Chunk(
        id="paper.pdf#p1.b1",
        kind="text",
        location=parse_evidence_id("paper.pdf#p1.b1"),
        text="Hello",
        meta={"bbox": [0.0, 1.0, 2.0, 3.0]},
    )
    assert Chunk.model_validate_json(c.model_dump_json()) == c


def test_dossier_round_trip_and_schema():
    cit = Citation(evidence_id="paper.pdf#p2.b3", quote="we found X")
    d = Dossier(
        paper_id="01_x",
        title="T",
        summary="S",
        summary_citations=[cit],
        claims=[
            ClaimAssessment(
                claim=Claim(id="C1", text="X holds", citations=[cit]),
                verdict=Verdict.VERIFIED,
                rationale="r",
            )
        ],
        reporting_gaps=[Finding(text="gap", citations=[cit])],
        questions=["why?"],
    )
    assert Dossier.model_validate_json(d.model_dump_json()) == d
    assert '"Cannot be assessed"' in ClaimAssessment(claim=Claim(id="C2", text="t")).model_dump_json()
    for model in (Citation, Claim, Finding, ClaimAssessment, Dossier):
        assert model.model_json_schema()["type"] == "object"
