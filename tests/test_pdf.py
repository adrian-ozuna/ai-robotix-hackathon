import pymupdf
import pytest

from reviewer.evidence.pdf import chunk_pdf, detect_caption, normalize_text, order_blocks


def test_normalize_text():
    assert normalize_text("follow-\ning elution\n") == "follow-ing elution"
    assert normalize_text("a\tb\xa0 c\n\n d ") == "a b c d"
    assert normalize_text("  \n \t") == ""


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Table 1. Characteristics of participants", ("table", "Table 1", True)),
        ("Table 3. (Continued.)", ("table", "Table 3", True)),
        ("Fig. 1 | Cell-type-specific changes", ("figure", "Fig. 1", True)),
        ("FIG. 4. Photomicrographs", ("figure", "FIG. 4", True)),
        ("Figure 2 Distribution of scores", ("figure", "Figure 2", True)),
        ("Table 2", ("table", "Table 2", True)),
        ("Extended Data Fig. 7 | See next page", ("figure", "Extended Data Fig. 7", False)),
        ("Table S4. Mutations", ("table", "Table S4", False)),
        ("Fig. 2 shows the ROC curve", None),
        ("Table 1 lists the participants", None),
        ("The Table 1. thing", None),
        ("Figs. 2 and 3", None),
    ],
)
def test_detect_caption(text, expected):
    assert detect_caption(text) == expected


def test_order_blocks_two_columns():
    W = 600
    blocks = [
        (50, 700, 550, 720, "footer"),
        (310, 100, 550, 200, "right1"),
        (50, 100, 290, 200, "left1"),
        (50, 20, 550, 60, "title"),
        (50, 210, 290, 300, "left2"),
        (310, 210, 550, 300, "right2"),
        (50, 400, 550, 450, "wide figure caption"),
        (50, 460, 290, 600, "left3"),
        (310, 460, 550, 600, "right3"),
    ]
    order = [b[4] for b in order_blocks(blocks, W)]
    assert order == [
        "title", "left1", "left2", "right1", "right2",
        "wide figure caption", "left3", "right3", "footer",
    ]


def _make_pdf(path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Results were significant (P < 0.01).")
    page.insert_text((72, 300), "Table 1. Allele frequencies")
    doc.new_page()  # blank page
    doc.save(path)


def test_chunk_generated_pdf(tmp_path):
    _make_pdf(tmp_path / "paper.pdf")
    r = chunk_pdf(tmp_path, "paper.pdf")
    assert r.error is None and r.pages == 2
    ids = [c.id for c in r.chunks]
    assert ids == ["paper.pdf#p1.b1", "paper.pdf#p1.tab1"]
    assert r.chunks[0].text == "Results were significant (P < 0.01)."
    assert r.chunks[1].kind == "table_caption" and r.chunks[1].meta["label"] == "Table 1"
    assert r.chunks[1].location.render() == "paper.pdf, p.1, Table 1"
    assert r.needs_ocr == [2]
    assert chunk_pdf(tmp_path, "paper.pdf") == r


def test_chunk_corrupt_pdf(tmp_path):
    (tmp_path / "bad.pdf").write_bytes(b"not a pdf at all")
    r = chunk_pdf(tmp_path, "bad.pdf")
    assert r.error and r.chunks == []
    assert chunk_pdf(tmp_path, "missing.pdf").error


EXPECTED_CAPTIONS = {
    "01_Meigs": ["p2.tab1", "p3.tab2", "p6.fig1", "p7.tab3", "p8.tab3", "p9.tab4"],
    "02_Cohen": ["p2.fig1", "p3.fig2", "p4.fig3"],
    "03_Strittmatter": ["p2.fig1", "p3.fig2", "p3.fig3", "p4.fig4", "p4.tab1"],
    "04_Parsons": ["p6.fig1", "p7.fig2", "p8.tab1", "p9.tab2", "p10.tab3", "p11.tab4"],
    "05_Mathys": ["p2.fig1", "p3.fig2", "p4.fig3", "p5.fig4"],
}


def test_starter_papers(starter_papers):
    for folder in starter_papers:
        pdfs = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.pdf"))
        for rel in pdfs:
            r = chunk_pdf(folder, rel)
            assert r.error is None, (rel, r.error)
            pages_with_chunks = {c.location.page for c in r.chunks}
            assert pages_with_chunks | set(r.needs_ocr) == set(range(1, r.pages + 1))
            ids = [c.id for c in r.chunks]
            assert len(ids) == len(set(ids)), rel
            assert chunk_pdf(folder, rel) == r
        main = chunk_pdf(folder, "paper.pdf")
        prefix = folder.name.split("_")[0] + "_" + folder.name.split("_")[1]
        found = {c.id.split("#")[1] for c in main.chunks if c.location.table or c.location.figure}
        for frag in EXPECTED_CAPTIONS[prefix]:
            assert frag in found, (prefix, frag, sorted(found))
        if prefix == "04_Parsons":
            assert main.needs_ocr == [12, 13]
        if prefix == "05_Mathys":
            labels = [c.meta.get("label") for c in main.chunks]
            assert "Extended Data Fig. 10" in labels
