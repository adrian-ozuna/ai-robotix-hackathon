"""Figure check. Spec: specs/ai-robotix-hackathon-8en.2-figure-check.md (offline)."""

import json

import pymupdf
from fake_llm import message

from reviewer.checks.figures import (
    MAX_FIGURE_CLAIMS, MAX_SIDE, caption_quote, check_figure, figure_checks, figure_lines,
    render_page, select_figure_claims,
)
from reviewer.evidence.store import EvidenceStore
from reviewer.schemas import (
    Chunk, Citation, Claim, ClaimPlan, CrossCheck, CrossChecks, FigureChecks, Location, Mention,
    Plan, Reproduction, Reproductions,
)
from reviewer.stages.judge import evidence_block
from reviewer.verify.citations import check_citation

CAPTION = "Figure 1. Mean score by group. Group A (n = 20) scores higher than group B."


def _paper(tmp_path, pages=2):
    root = tmp_path / "paper"
    root.mkdir()
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {i + 1}")
    page.draw_rect(pymupdf.Rect(100, 200, 300, 400), fill=(0, 0, 1))
    page.insert_text((72, 450), CAPTION)
    doc.save(root / "paper.pdf")
    return root


def _store(page=2, n_figs=4):
    chunks = [Chunk(id="paper.pdf#p1.b1", kind="text",
                    location=Location(file="paper.pdf", page=1, block=1), text="Group A scored 7.1.")]
    for k in range(1, n_figs + 1):
        loc = Location(file="paper.pdf", page=page, figure=k)
        chunks.append(Chunk(id=loc.to_id(), kind="figure_caption", location=loc,
                            text=CAPTION.replace("Figure 1", f"Figure {k}")))
    return EvidenceStore(paper_id="p", main_paper="paper.pdf", chunks=chunks)


def _claim(cid, *eids):
    return Claim(id=cid, text=f"claim {cid}", citations=[Citation(evidence_id=e, quote="x") for e in eids])


def test_selection_order_cap_and_settled():
    """Unsettled claims first (plan > own citation > mention), settled ones after; cap applies."""
    store = _store()
    claims = [_claim("C1", "paper.pdf#p1.b1"),                 # via mention
              _claim("C2", "paper.pdf#p2.fig2"),               # own citation
              _claim("C3", "paper.pdf#p1.b1"),                 # via plan figure_check
              _claim("C4", "paper.pdf#p2.fig4"),               # settled by reproduction: last
              _claim("C5", "paper.pdf#p1.b1"),                 # no figure at all
              _claim("C6", "paper.pdf#p2.fig3")]               # own citation, over the cap
    plan = Plan(items=[ClaimPlan(claim_id="C3", method="figure_check", reason="r",
                                 data_ids=["paper.pdf#p2.fig1"])])
    xc = CrossChecks(items=[CrossCheck(claim_id="C1", status="consistent", mentions=[
        Mention(value_name="v", value="1", citation=Citation(evidence_id="paper.pdf#p2.fig1", quote="q"))])])
    repro = Reproductions(items=[Reproduction(claim_id="C4", status="match")])
    got = select_figure_claims(claims, plan, xc, store, repro)
    assert [(c.id, cap.id) for c, cap in got] == [
        ("C3", "paper.pdf#p2.fig1"), ("C2", "paper.pdf#p2.fig2"), ("C6", "paper.pdf#p2.fig3")]
    assert len(got) == MAX_FIGURE_CLAIMS
    import reviewer.checks.figures as fm
    old, fm.MAX_FIGURE_CLAIMS = fm.MAX_FIGURE_CLAIMS, 10
    try:
        everything = fm.select_figure_claims(claims, plan, xc, store, repro)
    finally:
        fm.MAX_FIGURE_CLAIMS = old
    assert [c.id for c, _ in everything] == ["C3", "C2", "C6", "C1", "C4"]


def test_render_page(tmp_path):
    png = render_page(_paper(tmp_path) / "paper.pdf", 2, dpi=300)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pix = pymupdf.Pixmap(png)
    assert max(pix.width, pix.height) <= MAX_SIDE


def test_check_figure_with_reply(tmp_path, fake_llm):
    root = _paper(tmp_path)
    cap = _store().resolve("paper.pdf#p2.fig1")
    fake_llm.script = [lambda r: message(json.dumps({
        "status": "inconsistent", "observation": "Panel A shows B higher than A.",
        "values": [{"name": "A vs B", "claimed": "A higher", "read_from_figure": "B higher"}]}),
        model=r["model"])]
    f = check_figure(_claim("C1"), cap, root)
    assert f.status == "inconsistent" and f.page == 2 and f.values[0].read_from_figure == "B higher"
    req = fake_llm.requests[-1]
    kinds = [b["type"] for b in req["messages"][0]["content"]]
    assert kinds == ["image", "text"] and req["model"] == "claude-opus-5-5"
    assert req["output_config"]["effort"] == "low"
    assert "Figure 1. Mean score" in req["messages"][0]["content"][-1]["text"]


def test_missing_page_no_call(tmp_path, fake_llm):
    root = _paper(tmp_path, pages=1)
    cap = _store(page=5).resolve("paper.pdf#p5.fig1")
    f = check_figure(_claim("C1"), cap, root)
    assert f.status == "could_not_run" and "could not render" in f.notes[0]
    assert fake_llm.requests == []


def test_refusal(tmp_path, fake_llm):
    root = _paper(tmp_path)
    fake_llm.script = [message(stop="refusal", category="bio", model="claude-opus-5-5"),
                       message(stop="refusal", model="claude-opus-5")]
    f = check_figure(_claim("C1"), _store().resolve("paper.pdf#p2.fig1"), root)
    assert f.status == "could_not_run" and f.refused


def test_figure_checks_cited_and_gate():
    store = _store()
    figs = FigureChecks(items=[
        {"claim_id": "C1", "caption_id": "paper.pdf#p2.fig1", "page": 2, "status": "consistent",
         "observation": "Bars agree."},
        {"claim_id": "C2", "caption_id": "paper.pdf#p2.fig2", "page": 2, "status": "unreadable"},
        {"claim_id": "C3", "caption_id": "paper.pdf#p2.fig3", "page": 2, "status": "inconsistent"},
    ])
    checks = figure_checks(figs, store)
    assert [c.status for c in checks] == ["verified", "could_not_run", "failed"]
    for c in checks:
        assert check_citation(c.citations[0], store).passed
    assert checks[0].citations[0].quote == "Figure 1. Mean score by group."
    assert store.resolve(checks[0].citations[0].evidence_id).location.render().endswith("Fig. 1")


def test_caption_quote_long():
    text = " ".join(f"w{i}" for i in range(60))
    q = caption_quote(text)
    assert q in text and len(q.split()) == 25


def test_judge_evidence_line():
    figs = FigureChecks(items=[{"claim_id": "C1", "caption_id": "paper.pdf#p2.fig1", "page": 2,
                                "status": "consistent", "observation": "Bars agree."}])
    block = evidence_block([_claim("C1")], None, None, None, figs)
    assert "Figure check (vision, approximate; page 2, caption [paper.pdf#p2.fig1]): consistent." in block
    assert figure_lines(figs.items[0])[0] in block


def _manuscript(tmp_path):
    """Two text pages with captions, then two image-only figure pages (Science Express layout)."""
    root = tmp_path / "ms"
    root.mkdir()
    doc = pymupdf.open()
    for i in (1, 2):
        page = doc.new_page()
        page.insert_text((72, 72), (f"Fig. {i}. Caption of figure {i}. " * 10))
    for _ in (1, 2):
        page = doc.new_page()
        for k in range(25):
            page.draw_line((50, 50 + 10 * k), (400, 50 + 10 * k))
    doc.save(root / "paper.pdf")
    chunks = []
    for i in (1, 2):
        loc = Location(file="paper.pdf", page=i, figure=i)
        chunks.append(Chunk(id=loc.to_id(), kind="figure_caption", location=loc, text=f"Fig. {i}. Caption."))
    return root, EvidenceStore(paper_id="ms", main_paper="paper.pdf", chunks=chunks)


def test_separate_figure_pages(tmp_path, fake_llm):
    from reviewer.checks.figures import figure_pages, separate_figure_page
    root, store = _manuscript(tmp_path)
    pdf = root / "paper.pdf"
    assert figure_pages(pdf) == [3, 4]
    cap2 = store.resolve("paper.pdf#p2.fig2")
    assert separate_figure_page(pdf, cap2, store) == 4
    f = check_figure(_claim("C1"), cap2, root, store=store)
    assert f.figure_page == 4 and f.page == 2
    content = fake_llm.requests[-1]["messages"][0]["content"]
    assert [b["type"] for b in content] == ["image", "image", "text"]
    assert "image 2 is page 4" in content[-1]["text"]
    assert "figure on page 4" in figure_lines(f)[0]
    # count mismatch (3 captions, 2 figure pages) -> caption page only
    loc = Location(file="paper.pdf", page=1, figure=3)
    store.chunks.append(Chunk(id=loc.to_id(), kind="figure_caption", location=loc, text="Fig. 3. X."))
    assert separate_figure_page(pdf, cap2, store) is None
    # no store -> caption page only (old behaviour)
    assert separate_figure_page(pdf, cap2, None) is None
