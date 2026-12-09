"""Fetch cited resources. Spec: specs/ai-robotix-hackathon-8en.3-fetch.md (offline, mock transport)."""

import io
import json
import zipfile

import httpx
import pymupdf
import pytest

from reviewer.evidence.store import build_store
from reviewer.fetch import fetch as fm
from reviewer.fetch.fetch import classify, fetch_sources, find_sources
from reviewer.stages.core import add_fetched
from reviewer.stages.understand import prompt_view
from reviewer.verify.citations import check_citation
from reviewer.schemas import Citation

PAPER_TEXT = ("Code is at https://github.com/Lab/Tool.git and data at https://zenodo.org/records/123. "
              "Expression data: GEO GSE55555. Genotypes: dbGaP phs000007. See also syn1234567 and "
              "https://pubpeer.com/publications/ABC and https://journal.org/article/1.")


def _paper(tmp_path, readme="# Paper\nMore code: github.com/lab/other\n"):
    root = tmp_path / "paper"
    root.mkdir()
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for sentence in PAPER_TEXT.split(". "):  # one sentence per line: URLs are not wrapped
        page.insert_text((20, y), sentence, fontsize=8)
        y += 14
    doc.save(root / "paper.pdf")
    (root / "README.md").write_text(readme)
    return root


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _client(routes: dict[str, httpx.Response], seen: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen.append(url)
        host = request.url.host
        if any(h in host for h in ("pubpeer", "dbgap", "synapse", "journal.org")):
            raise AssertionError(f"request to a host that must never be contacted: {url}")
        for prefix, resp in routes.items():
            if url.startswith(prefix):
                return resp
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_find_sources(tmp_path):
    got = find_sources(_paper(tmp_path))
    kinds = [(k, s) for k, s, _ in got]
    assert ("github", "github.com/lab/tool") in kinds and ("github", "github.com/lab/other") in kinds
    assert ("zenodo", "zenodo 123") in kinds and ("geo", "GEO GSE55555") in kinds
    assert ("dbgap", "dbGaP phs000007") in kinds and ("synapse", "Synapse syn1234567") in kinds
    assert any(k == "url" and "pubpeer" in s for k, s in kinds)
    assert [s for _, s, _ in got].index("github.com/lab/tool") < [s for _, s, _ in got].index("github.com/lab/other")
    assert got[0][2] == "paper.pdf p.1"


def test_classify():
    assert classify("url", "https://pubpeer.com/x")[0] == "blocked"
    assert classify("url", "https://journal.org/articles/retraction-notice")[0] == "blocked"
    assert classify("url", "https://journal.org/doi/10.1/comment")[0] == "blocked"
    assert classify("url", "https://dbgap.ncbi.nlm.nih.gov/study/phs000007")[0] == "controlled_access"
    assert classify("synapse", "Synapse syn1")[0] == "controlled_access"
    assert classify("url", "https://journal.org/article/1")[0] == "skipped"
    assert classify("github", "github.com/a/b") == (None, "")


def test_fetch_all_kinds(tmp_path, monkeypatch):
    monkeypatch.setattr(fm, "MAX_FILES_PER_SOURCE", 3)
    files = {"analysis.R": b"x <- 1\n", "data/t.csv": b"a,b\n1,2\n", ".github/ci.yml": b"x",
             "node_modules/m.js": b"x", "image.png": b"\x89PNG", "README.md": b"# Tool\n",
             "extra.py": b"print(1)\n"}
    tree = {"tree": [{"path": k, "type": "blob", "size": len(v)} for k, v in files.items()]
            + [{"path": "data", "type": "tree"}, {"path": "big.csv", "type": "blob", "size": 10**9}]}
    seen = []
    routes = {"https://api.github.com/repos/lab/tool/git/trees/HEAD": httpx.Response(200, json=tree)}
    routes.update({f"https://raw.githubusercontent.com/lab/tool/HEAD/{k}": httpx.Response(200, content=v)
                   for k, v in files.items()})
    routes.update({
        "https://zenodo.org/api/records/123": httpx.Response(200, json={"files": [
            {"key": "counts.csv", "size": 8, "links": {"self": "https://zenodo.org/f/counts.csv"}}]}),
        "https://zenodo.org/f/counts.csv": httpx.Response(200, content=b"g,n\nA,1\n"),
        "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE55555": httpx.Response(200, content=b"^SERIES = GSE55555\n"),
    })
    client = _client(routes, seen)
    out = tmp_path / "out"
    rep = fetch_sources(_paper(tmp_path), out, client=client)
    by = {i.source: i for i in rep.items}
    tool = by["github.com/lab/tool"]
    assert tool.status == "downloaded"
    assert tool.files == ["ext/github_com_lab_tool/analysis.R", "ext/github_com_lab_tool/data/t.csv",
                          "ext/github_com_lab_tool/README.md"]
    assert "dropped 2 file" in tool.reason                       # big.csv (size) and extra.py (count)
    assert not any("big.csv" in u or "image.png" in u or "ci.yml" in u for u in seen)
    assert (out / "ext/github_com_lab_tool/analysis.R").read_bytes() == b"x <- 1\n"
    assert by["zenodo 123"].files == ["ext/zenodo_123/counts.csv"]
    assert by["GEO GSE55555"].files == ["ext/GEO_GSE55555/GSE55555_series.txt"]
    assert by["github.com/lab/other"].status == "failed" and "404" in by["github.com/lab/other"].reason
    assert not (out / "ext/github_com_lab_other").exists()
    assert by["dbGaP phs000007"].status == "controlled_access"
    assert by["Synapse syn1234567"].status == "controlled_access"
    assert next(i for i in rep.items if "pubpeer" in i.source).status == "blocked"
    assert next(i for i in rep.items if "journal.org" in i.source).status == "skipped"
    assert not any("pubpeer" in u or "dbgap" in u for u in seen)


def test_oversize_and_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(fm, "MAX_FILE_BYTES", 10)
    seen = []
    client = _client({"https://api.github.com/repos/lab/tool/": httpx.Response(200, json={"tree": [
        {"path": "a.csv", "type": "blob", "size": 5}]}),
        "https://raw.githubusercontent.com/lab/tool/HEAD/a.csv": httpx.Response(200, content=b"x" * 100),
        "https://www.ncbi.nlm.nih.gov/geo/": httpx.Response(200, content=b"x" * 100)}, seen)
    root = _paper(tmp_path, readme="# r\n")
    rep = fetch_sources(root, tmp_path / "o", client=client)
    tool = next(i for i in rep.items if i.source == "github.com/lab/tool")
    assert tool.status == "failed" and "dropped 1 file" in tool.reason   # listed 5 B, served 100 B
    geo = next(i for i in rep.items if i.kind == "geo")
    assert geo.status == "failed" and "too large" in geo.reason
    seen.clear()
    rep = fetch_sources(root, tmp_path / "o2", client=client, enabled=False)
    assert seen == []
    assert {i.status for i in rep.items if i.kind in ("github", "zenodo", "geo")} == {"disabled"}


def test_source_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(fm, "MAX_SOURCES", 1)
    client = _client({}, [])
    rep = fetch_sources(_paper(tmp_path), tmp_path / "o", client=client)
    assert any(i.reason == "per-paper source limit" for i in rep.items)


def test_ingest_ext_and_prompt_view(fake_paper, tmp_path):
    ext = tmp_path / "ext" / "github_com_lab_tool"
    ext.mkdir(parents=True)
    (ext / "analysis.R").write_text("x <- read.csv('t.csv')\nsummary(x)\n")
    (ext / "t.csv").write_text("a,b\n1,2\n")
    store = build_store(fake_paper)
    add_fetched(store, build_store(tmp_path / "ext"))
    ids = [c.id for c in store.chunks if c.location.file.startswith("ext/")]
    assert "ext/github_com_lab_tool/analysis.R#L1-2" in ids
    code = store.resolve("ext/github_com_lab_tool/analysis.R#L1-2")
    assert code.meta["source"] == "fetched"
    assert check_citation(Citation(evidence_id=code.id, quote="summary(x)"), store).passed
    view = prompt_view(store)
    assert "## Files fetched from resources the paper cites" in view
    assert "- ext/github_com_lab_tool/analysis.R (code, 1 chunk(s)) [ext/github_com_lab_tool/analysis.R#L1-2]" in view
    assert "read.csv" not in view                                # listed, not shown
    assert any(f.path == "ext/github_com_lab_tool/t.csv" for f in store.files)


def test_sandbox_ext_dir(tmp_path):
    from reviewer.sandbox.python_runner import run_python
    paper, ext = tmp_path / "paper", tmp_path / "ext"
    paper.mkdir(); ext.mkdir()
    (ext / "t.csv").write_text("a\n1\n")
    r = run_python("import os;print(open(os.path.join(os.environ['EXT_DIR'],'t.csv')).read())",
                   tmp_path / "w", paper, ext_dir=ext)
    assert r.ok and "a\n1" in r.stdout
    r = run_python("import os;open(os.path.join(os.environ['EXT_DIR'],'x'),'w')", tmp_path / "w", paper,
                   ext_dir=ext)
    assert not r.ok and "read-only" in r.stderr


def test_stage_records_report(fake_paper, tmp_path):
    from reviewer.pipeline import RunOptions, run_paper
    (fake_paper / "README.md").write_text("# Fake paper\nData: dbGaP phs000007.\n")
    o = run_paper(fake_paper, tmp_path / "out", RunOptions(no_llm=True))
    rep = json.loads((tmp_path / "out/fake_paper/01_fetch.json").read_text())
    assert rep["items"][0]["status"] == "controlled_access"
    assert any("fetch: dbGaP phs000007: controlled access" in e for e in o.errors) or \
        "controlled access" in (tmp_path / "out/fake_paper/dossier.md").read_text()


def test_wrapped_urls_ignored(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "README.md").write_text("see https://github.com/owner/multicore-\nTSNE and github.com/a/b-\n")
    assert find_sources(root) == []
