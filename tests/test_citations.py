from reviewer.evidence.store import EvidenceStore
from reviewer.schemas import Chunk, Citation, Location
from reviewer.verify.citations import check_citation, normalize, resolve_text


def ch(cid, text, kind="text", file="paper.pdf", loc=None, **meta):
    return Chunk(id=cid, kind=kind, location=loc or Location(file=file), text=text, meta=meta)


def store():
    return EvidenceStore(paper_id="p", main_paper="paper.pdf", chunks=[
        ch("paper.pdf#p1.b1", "Sensitivity was 82% in 40 pa-\ntients with stage I cancers, and the"),
        ch("paper.pdf#p1.b2", "specificity exceeded 99% among healthy controls."),
        ch("paper.pdf#p1.b3", "The assocition of APOE4 with late onset disease was strong."),
        ch("paper.pdf#p1.b4", "Short."),
        ch("data/t.xlsx#sheet:S1", "Title: T\nColumns: Gene; Region of interest length (bp)",
           kind="table", file="data/t.xlsx", columns=["Gene", "Region of interest length (bp)"]),
        ch("code/a.R#L1-4", "x <- 1\ny <- 2\nfit <- glm(y ~ x)\nsummary(fit)", kind="code",
           loc=Location(file="code/a.R", line_start=1, line_end=4)),
    ])


def chk(eid, quote):
    return check_citation(Citation(evidence_id=eid, quote=quote), store())


def test_normalize():
    assert normalize("pa-\n tients  Two–Sided “x”") == 'patients twosided "x"'
    assert normalize("0.886-0.916") == "0.886-0.916"
    assert normalize("pa­tients") == "patients"


def test_exact_and_hyphenation():
    r = chk("paper.pdf#p1.b1", "Sensitivity was 82% in 40 patients")
    assert r.passed and r.matched_in == "chunk" and r.score == 100
    assert chk(" paper.pdf#p1.b1 ", "82% in 40 pa- tients with stage I").passed


def test_ocr_typo_tolerated():
    r = chk("paper.pdf#p1.b3", "The association of APOE4 with late onset disease was strong.")
    assert r.passed and r.score >= 90


def test_unknown_id_and_empty_quote():
    assert chk("paper.pdf#p9.b9", "anything at all here").reason == "unknown_id"
    assert chk("paper.pdf#p1.b1", "   ").reason == "empty_quote"


def test_rewritten_quote_fails():
    r = chk("paper.pdf#p1.b1", "The test detected most early tumours in the cohort studied")
    assert not r.passed and r.reason == "quote_mismatch"


def test_changed_number_fails():
    r = chk("paper.pdf#p1.b1", "Sensitivity was 92% in 40 patients")
    assert r.reason == "number_mismatch" and r.missing_numbers == ["92"]


def test_changed_number_present_elsewhere_fails():
    r = chk("paper.pdf#p1.b1", "Sensitivity was 40% in 40 patients")
    assert r.reason == "number_mismatch" and r.missing_numbers == ["40"]


def test_inserted_negation_fails():
    r = chk("paper.pdf#p1.b2", "specificity not exceeded 99% among healthy controls")
    assert r.reason == "negation_mismatch"


def test_quote_spanning_next_chunk():
    r = chk("paper.pdf#p1.b1", "stage I cancers, and the specificity exceeded 99%")
    assert r.passed and r.matched_in == "chunk+next"


def test_short_quote_must_be_substring():
    assert chk("paper.pdf#p1.b1", "82% in 40").passed
    assert not chk("paper.pdf#p1.b1", "83% in 40").passed


def test_long_quote_over_short_chunk_fails():
    assert not chk("paper.pdf#p1.b4", "Short. And a lot of other text that is not there.").passed


def test_line_subrange():
    hit = resolve_text("code/a.R#L3-3", store())
    assert hit and hit[1] == "fit <- glm(y ~ x)"
    assert chk("code/a.R#L3-3", "fit <- glm(y ~ x)").passed
    assert not chk("code/a.R#L1-1", "fit <- glm(y ~ x)").passed
    assert resolve_text("code/a.R#L3-9", store()) is None


def test_csv_row_quote():
    s = EvidenceStore(paper_id="p", chunks=[ch(
        "d.csv", "a,b,c\nx,9.1e-06,0.606647549291564,0.879862435584497,0.001,True\ny,1,1", kind="table")])
    r = check_citation(Citation(evidence_id="d.csv", quote="x,9.1e-06,0.606647549291564,0.879862435584497"), s)
    assert r.passed, r
    r = check_citation(Citation(evidence_id="d.csv", quote="x,9.1e-06,0.606647549291564,0.879862435584498"), s)
    assert r.reason == "number_mismatch"


def test_table_column_name():
    r = chk("data/t.xlsx#sheet:S1", "region of interest length (bp)")
    assert r.passed
    r = chk("data/t.xlsx#sheet:S1", "Amplicon length (bp)")
    assert not r.passed
