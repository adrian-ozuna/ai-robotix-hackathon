import pymupdf
import pytest

from reviewer.evidence.pdf import (
    RawBlock,
    chunk_pdf,
    detect_caption,
    detect_columns,
    find_furniture,
    normalize_text,
    order_blocks,
)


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


LONG = "x" * 450


def _blk(x0, y0, x1, y1, name, rotated=False):
    # long text so the block counts towards column detection; name kept as prefix
    return RawBlock(x0, y0, x1, y1, f"{name} {LONG}", rotated)


def _names(blocks):
    return [b.text.split()[0] for b in blocks]


def test_order_blocks_two_columns():
    W = 600
    blocks = [
        _blk(310, 100, 550, 200, "right1"),
        _blk(50, 100, 290, 200, "left1"),
        _blk(50, 20, 550, 60, "title"),
        _blk(50, 210, 290, 300, "left2"),
        _blk(310, 210, 550, 300, "right2"),
        _blk(50, 400, 550, 450, "wide"),
        _blk(50, 460, 290, 600, "left3"),
        _blk(310, 460, 550, 600, "right3"),
    ]
    assert _names(order_blocks(blocks, W)) == [
        "title", "left1", "left2", "right1", "right2", "wide", "left3", "right3",
    ]


def test_order_blocks_three_columns():
    W = 600
    blocks = [
        _blk(40, 20, 560, 40, "title"),
        _blk(220, 50, 380, 300, "c2a"),
        _blk(40, 50, 200, 300, "c1a"),
        _blk(400, 50, 560, 300, "c3a"),
        _blk(40, 310, 200, 700, "c1b"),
        _blk(220, 600, 560, 700, "caption23"),  # spans columns 2-3: stays in column 2
        _blk(220, 310, 380, 590, "c2b"),
        _blk(400, 310, 560, 590, "c3b"),
    ]
    assert detect_columns(blocks, W) == [40, 220, 400]
    assert _names(order_blocks(blocks, W)) == [
        "title", "c1a", "c1b", "c2a", "c2b", "caption23", "c3a", "c3b",
    ]


def test_detect_columns():
    W = 600
    assert detect_columns([_blk(50, 0, 550, 10, "a"), _blk(60, 20, 550, 30, "b")], W) == []
    one = [_blk(50, 0, 300, 10, "a"), _blk(55, 20, 300, 30, "b")]  # indent merges
    assert detect_columns(one, W) == [50]
    two = [_blk(50, 0, 290, 10, "a"), _blk(310, 0, 550, 10, "b")]
    assert detect_columns(two, W) == [50, 310]
    # a single short block (e.g. a figure gene list) does not make a column
    lone = two + [RawBlock(200, 0, 280, 10, "GENE " * 25)]
    assert detect_columns(lone, W) == [50, 310]


def test_find_furniture():
    W, H = 600, 800
    pages = []
    for n in (1, 2, 3):
        page = [
            RawBlock(50, 100, 550, 200, "Body text of the page."),
            RawBlock(50, 760, 400, 775, f"Journal 12 | page {n}"),  # repeated footer
            RawBlock(580, 300, 590, 500, "Downloaded from x", rotated=True),  # edge
            RawBlock(200, 300, 210, 400, "axis label", rotated=True),  # inside page
        ]
        if n == 1:
            page.append(RawBlock(300, 745, 550, 760, "Abbreviations: ApoE."))  # unique
            page.append(RawBlock(290, 780, 310, 790, "1977"))  # page number
        pages.append(page)
    furn = find_furniture(pages, [H] * 3, [W] * 3)
    assert furn[0] == {1, 2, 5}
    assert furn[1] == furn[2] == {1, 2}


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
            _assert_follows(main, 3, "in contrast with the cell-type", "specificity that we observed")
            assert main.chunks[-1].meta.get("furniture")
        if prefix == "02_Cohen":
            p2 = [c for c in main.chunks if c.location.page == 2 and not c.meta.get("furniture")]
            col1 = ["fourth, for implemen", "On the basis of thes", "Armed with this smal",
                    "The second component", "stage tumors do not "]
            pos = [next(i for i, c in enumerate(p2) if c.text.startswith(t)) for t in col1]
            assert pos == sorted(pos) and pos[1:4] == [pos[0] + 1, pos[0] + 2, pos[0] + 3]
            for page in range(1, 6):
                furn = [c.text for c in main.chunks if c.location.page == page and c.meta.get("furniture")]
                assert any("Downloaded from" in t for t in furn), page
        if prefix == "03_Strittmatter":
            furn = {c.text for c in main.chunks if c.meta.get("furniture")}
            assert not any(t.startswith("Abbreviations") for t in furn)
            assert any("Medical Sciences: Strittmatter et al." in t for t in furn)


def _assert_follows(result, page, end_text, next_start):
    chunks = [c for c in result.chunks if c.location.page == page]
    i = next(i for i, c in enumerate(chunks) if c.text.endswith(end_text))
    assert chunks[i + 1].text.startswith(next_start), chunks[i + 1].text[:60]
