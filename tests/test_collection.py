"""Collection summary. Spec: specs/ai-robotix-hackathon-8en.1-collection-summary.md (offline)."""

import json
import shutil

import pytest
from conftest import STARTER_PAPERS
from fake_llm import message

from reviewer.cli import main
from reviewer.evidence.store import EvidenceStore, build_store
from reviewer.schemas import (
    ClaimAssessment, Chunk, Claim, CollectionSummary, Dossier, Location, Verdict,
)
from reviewer.stages.collection import (
    COLLECTION_JSON, COLLECTION_MD, ModelCitation, ModelItem, clean_items, detect_sources,
    write_collection_summary,
)


def _store(pid, *texts):
    chunks = []
    for i, t in enumerate(texts, 1):
        loc = Location(file="paper.pdf", page=1, block=i)
        chunks.append(Chunk(id=loc.to_id(), kind="text", location=loc, text=t))
    return EvidenceStore(paper_id=pid, main_paper="paper.pdf", chunks=chunks)


def test_detect_sources_shared_and_single():
    stores = {
        "A": _store("A", "Data from the Framingham Offspring Study (dbGaP phs000007) were used."),
        "B": _store("B", "We used Framingham participants; see phs000007.v29 for access."),
        "C": _store("C", "Reads are on Synapse (syn18485175) under ROSMAP terms.",
                    "Samples came from the Religious Orders Study."),
    }
    src = {s.name: s for s in detect_sources(stores)}
    assert src["dbGaP phs000007"].paper_ids == ["A", "B"]
    assert src["Framingham"].paper_ids == ["A", "B"]
    assert src["Synapse syn18485175"].paper_ids == ["C"]
    ros = [s for s in src.values() if s.name.startswith("ROSMAP")]
    assert len(ros) == 1 and ros[0].paper_ids == ["C"]
    # shared first
    assert all(len(s.paper_ids) >= 2 for s in detect_sources(stores)[:2])
    for s in src.values():
        for c in s.citations:
            text = stores[c.paper_id].resolve(c.evidence_id).text
            assert c.quote in text


def _dossier(pid, *claim_ids):
    return Dossier(paper_id=pid, title=pid, claims=[
        ClaimAssessment(claim=Claim(id=c, text=f"{pid} {c}"), verdict=Verdict.VERIFIED)
        for c in claim_ids])


def test_clean_items():
    stores = {"A": _store("A", "APOE e4 frequency was 0.50 in patients."),
              "B": _store("B", "APOE was upregulated in microglia.")}
    dossiers = {"A": _dossier("A", "C1"), "B": _dossier("B", "C2")}
    notes = []
    raw = [
        ModelItem(text="APOE findings differ.", paper_ids=["A", "B", "Z"],
                  claims=[{"paper_id": "A", "claim_id": "C1"}, {"paper_id": "B", "claim_id": "C9"}],
                  citations=[ModelCitation(paper_id="A", evidence_id="paper.pdf#p1.b1",
                                           quote="APOE e4 frequency was 0.50"),
                             ModelCitation(paper_id="B", evidence_id="paper.pdf#p1.b1",
                                           quote="APOE was downregulated everywhere")]),
        ModelItem(text="Only one paper.", paper_ids=["A"], claims=[], citations=[]),
    ]
    out = clean_items(raw, dossiers, stores, "conflict", notes)
    assert len(out) == 1
    it = out[0]
    assert it.paper_ids == ["A", "B"] and [c.claim_id for c in it.claims] == ["C1"]
    assert len(it.citations) == 1 and it.citations[0].verified is True
    assert any("unknown paper Z" in n for n in notes)
    assert any("unknown claim B/C9" in n for n in notes)
    assert any("dropped citation B" in n for n in notes)
    assert any("too few papers" in n for n in notes)
    # further evidence may concern one paper
    assert clean_items([raw[1]], dossiers, stores, "further evidence", []) != []


def _out_with_papers(tmp_path, fake_paper, n=2, missing=None):
    out = tmp_path / "out"
    ids = []
    for i in range(n):
        pid = f"p{i}"
        ids.append(pid)
        if pid == missing:
            continue
        d = out / pid
        d.mkdir(parents=True)
        build_store(fake_paper).save(d / "00_store.json")
        (d / "dossier.json").write_text(_dossier(pid, "C1").model_dump_json())
    return out, ids


def test_write_no_llm(tmp_path, fake_paper):
    out, ids = _out_with_papers(tmp_path, fake_paper)
    path, s = write_collection_summary(ids, out, use_llm=False)
    md = path.read_text()
    assert "## Papers" in md and "| `p0` |" in md and "Not available: model not run (--no-llm)." in md
    assert "## Studies that share data" in md and "## Further evidence needed" in md
    CollectionSummary.model_validate_json((out / COLLECTION_JSON).read_text())
    assert s.model_run is False


def test_missing_dossier(tmp_path, fake_paper):
    out, ids = _out_with_papers(tmp_path, fake_paper, n=3, missing="p1")
    path, s = write_collection_summary(ids, out, use_llm=True)
    assert [p.dossier_ok for p in s.papers] == [True, False, True]
    assert "(no valid dossier)" in path.read_text()


def test_fake_model_reply(tmp_path, fake_paper, fake_llm):
    out, ids = _out_with_papers(tmp_path, fake_paper)
    store = EvidenceStore.load(out / "p0/00_store.json")
    chunk = store.chunks[0]

    def reply(request):
        return message(json.dumps({
            "overview": "Two copies of one paper.", "shared_data": [],
            "conflicts": [{"text": "They disagree.", "paper_ids": ["p0", "p1"],
                           "claims": [{"paper_id": "p0", "claim_id": "C1"},
                                      {"paper_id": "p1", "claim_id": "C1"}],
                           "citations": [{"paper_id": "p0", "evidence_id": chunk.id,
                                          "quote": chunk.text[:30]}]}],
            "further_evidence": [{"text": "Share code.", "paper_ids": ["p1"], "claims": [],
                                  "citations": []}]}), model=request["model"])
    fake_llm.script = [reply]
    path, s = write_collection_summary(ids, out, use_llm=True)
    md = path.read_text()
    assert s.model_run and len(s.conflicts) == 1 and s.conflicts[0].citations[0].verified
    assert "They disagree." in md and "`p0` C1" in md and f'`p0` · {chunk.location.render()}' in md
    assert fake_llm.requests[-1]["model"] == "claude-opus-5-5"


def test_never_raises(tmp_path, monkeypatch):
    import reviewer.stages.collection as col
    monkeypatch.setattr(col, "build_summary", lambda *a, **k: 1 / 0)
    path, s = write_collection_summary(["a", "b"], tmp_path / "o", use_llm=False)
    assert s is None and "could not be built" in path.read_text()


def test_cli_collection_and_single(tmp_path, fake_paper, capsys):
    coll = tmp_path / "coll"
    coll.mkdir()
    shutil.copytree(fake_paper, coll / "01_a")
    shutil.copytree(fake_paper, coll / "02_b")
    main([str(coll), "--out", str(tmp_path / "out"), "--no-llm"])
    assert (tmp_path / "out" / COLLECTION_MD).exists()
    main([str(coll / "01_a"), "--out", str(tmp_path / "out1"), "--no-llm"])
    assert not (tmp_path / "out1" / COLLECTION_MD).exists()
    assert "collection summary: skipped (single paper)" in capsys.readouterr().out


@pytest.mark.skipif(not STARTER_PAPERS, reason="starter papers not present")
def test_starter_sources():
    stores = {p.name: build_store(p) for p in STARTER_PAPERS}
    by_paper = {}
    for s in detect_sources(stores):
        for pid in s.paper_ids:
            by_paper.setdefault(pid[:2], set()).add(s.name.split(" ")[0] if s.kind == "accession" else s.name)
    assert {"dbGaP", "Framingham"} <= by_paper["01"]
    assert "Synapse" in by_paper["05"] and any(n.startswith("ROSMAP") for n in by_paper["05"])
    assert {"COSMIC", "github.com/cristomasetti/cancerseekv1"} <= by_paper["02"]
    assert "TCGA" not in by_paper["02"]  # only inside a primer sequence in Table S1
