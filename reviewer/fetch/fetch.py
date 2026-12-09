"""Fetch public resources the paper itself cites (rule 5a-ii); never search; block rule-5b sources.

Spec: specs/ai-robotix-hackathon-8en.3-fetch.md
"""

from __future__ import annotations

import io
import logging
import re
import shutil
import zipfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote, urlparse

import httpx
import pymupdf
from pydantic import BaseModel, Field

from reviewer import __version__
from reviewer.evidence.discover import classify as classify_file, discover

if TYPE_CHECKING:
    from reviewer.pipeline import StageContext

log = logging.getLogger("reviewer")

FETCH_FILENAME = "01_fetch.json"
EXT_DIR = "ext"
MAX_SOURCES = 5
MAX_DOWNLOAD_BYTES = 100 * 1024**2
MAX_FILE_BYTES = 20 * 1024**2
MAX_FILES_PER_SOURCE = 60
TIMEOUT = httpx.Timeout(60.0, connect=15.0)
USER_AGENT = f"reviewer/{__version__} (research reproducibility tool)"

FetchStatus = Literal["downloaded", "controlled_access", "blocked", "skipped", "failed", "disabled"]
SourceKind = Literal["github", "zenodo", "geo", "dbgap", "synapse", "ega", "url"]

BLOCKED_HOSTS = {"pubpeer.com", "retractionwatch.com", "retractiondatabase.org", "publons.com",
                 "scite.ai", "f1000research.com", "hypothes.is"}
BLOCKED_WORDS = ("retract", "erratum", "correction", "comment", "reply", "peer-review", "review")
CONTROLLED_HOSTS = ("dbgap.ncbi.nlm.nih.gov", "synapse.org", "ega-archive.org")
SKIP_PARTS = {"node_modules", "vendor", "third_party"}
KEEP_KINDS = {"table", "rdata", "code", "readme", "text", "pdf"}

_URL = re.compile(r"https?://[^\s<>\"'()\[\]{}]+")
_GITHUB = re.compile(r"(?<![\w.])github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.I)
_ZENODO = re.compile(r"zenodo\.org/records?/(\d+)|10\.5281/zenodo\.(\d+)", re.I)
_GSE = re.compile(r"\bGSE\d{3,}\b")
_PHS = re.compile(r"\bphs\d{6}\b")
_SYN = re.compile(r"\bsyn\d{6,}\b")
_EGA = re.compile(r"\bEGA[SD]\d{11}\b")


class FetchItem(BaseModel):
    source: str
    kind: SourceKind
    found_in: str
    status: FetchStatus
    reason: str = ""
    files: list[str] = Field(default_factory=list)
    bytes: int = 0


class FetchReport(BaseModel):
    """01_fetch.json. Spec: ai-robotix-hackathon-8en.3."""

    items: list[FetchItem] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# --- finding sources (no network) -------------------------------------------------------------

def _texts(paper_dir: Path) -> list[tuple[str, str]]:
    """(found_in, text) from the main paper PDF (with link URIs) and the root README.md."""
    out: list[tuple[str, str]] = []
    try:
        inv = discover(paper_dir)
        main = inv.main_paper
    except Exception:  # noqa: BLE001
        main = None
    if main:
        try:
            with pymupdf.open(Path(paper_dir) / main) as doc:
                for i, page in enumerate(doc, 1):
                    uris = " ".join(l.get("uri", "") for l in page.get_links() if l.get("uri"))
                    out.append((f"{main} p.{i}", page.get_text() + "\n" + uris))
        except Exception as exc:  # noqa: BLE001
            log.warning("fetch: could not read %s: %s", main, exc)
    readme = next((p for p in Path(paper_dir).iterdir() if p.is_file() and p.name.lower() == "readme.md"),
                  None) if Path(paper_dir).is_dir() else None
    if readme is not None:
        out.append((readme.name, readme.read_text(encoding="utf-8", errors="replace")))
    return out


def _clean_url(url: str) -> str:
    return url.rstrip(".,;:)]}>'\"")


def _repo(owner: str, repo: str) -> str:
    repo = repo.rstrip(".,;:)]}>'\"")
    repo = repo[:-4] if repo.lower().endswith(".git") else repo
    return f"github.com/{owner.lower()}/{repo.lower()}"


def find_sources(paper_dir: Path) -> list[tuple[str, str, str]]:
    """(kind, source, found_in) in order of first appearance, deduplicated by source."""
    found: list[tuple[int, int, str, str, str]] = []  # (text index, position, kind, source, where)
    for ti, (where, text) in enumerate(_texts(paper_dir)):
        def add(pos, kind, source):
            found.append((ti, pos, kind, source, where))
        for m in _URL.finditer(text):
            url = _clean_url(m.group(0))
            if url.endswith("-"):  # cut at a line break (spec 8en.3)
                continue
            low = url.lower()
            if _GITHUB.search(url):
                g = _GITHUB.search(url)
                if not g.group(2).endswith("-"):
                    add(m.start(), "github", _repo(g.group(1), g.group(2)))
            elif _ZENODO.search(url):
                z = _ZENODO.search(url)
                add(m.start(), "zenodo", f"zenodo {z.group(1) or z.group(2)}")
            elif "ncbi.nlm.nih.gov/geo" in low and _GSE.search(url):
                add(m.start(), "geo", f"GEO {_GSE.search(url).group(0)}")
            elif "dbgap" in low:
                p = _PHS.search(url)
                add(m.start(), "dbgap", f"dbGaP {p.group(0)}" if p else url)
            elif "synapse.org" in low:
                s = _SYN.search(url)
                add(m.start(), "synapse", f"Synapse {s.group(0)}" if s else url)
            else:
                add(m.start(), "url", url)
        for m in _GITHUB.finditer(text):
            if not m.group(2).endswith("-"):
                add(m.start(), "github", _repo(m.group(1), m.group(2)))
        for pat, kind, label in ((_GSE, "geo", "GEO"), (_PHS, "dbgap", "dbGaP"),
                                 (_SYN, "synapse", "Synapse"), (_EGA, "ega", "EGA")):
            for m in pat.finditer(text):
                add(m.start(), kind, f"{label} {m.group(0)}")
    out, seen = [], set()
    for _, _, kind, source, where in sorted(found, key=lambda f: (f[0], f[1])):
        if source not in seen:
            seen.add(source)
            out.append((kind, source, where))
    return out


def classify(kind: str, source: str) -> tuple[FetchStatus | None, str]:
    """(status, reason) for sources that are not fetched; (None, "") for fetchable ones."""
    if kind == "url":
        u = urlparse(source)
        host = (u.hostname or "").lower().removeprefix("www.")
        path = (u.path + "?" + u.query).lower()
        if host in BLOCKED_HOSTS or any(host.endswith("." + h) for h in BLOCKED_HOSTS) or \
                any(w in path for w in BLOCKED_WORDS):
            return "blocked", "rule 5b: possible assessment of the paper"
        if any(host == h or host.endswith("." + h) for h in CONTROLLED_HOSTS):
            return "controlled_access", "needs an approved data access request; could not be run"
        return "skipped", "not an allowlisted data or code source"
    if kind in ("dbgap", "synapse", "ega"):
        return "controlled_access", "needs an approved data access request; could not be run"
    return None, ""


# --- downloading ----------------------------------------------------------------------------

class _TooLarge(Exception):
    pass


def _download(client: httpx.Client, url: str, limit: int | None = None) -> bytes:
    limit = MAX_DOWNLOAD_BYTES if limit is None else limit
    with client.stream("GET", url, follow_redirects=True) as r:
        if r.status_code >= 400:
            raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
        buf = bytearray()
        for chunk in r.iter_bytes():
            buf += chunk
            if len(buf) > limit:
                raise _TooLarge(f"too large (over {limit // 1024**2} MB)")
        return bytes(buf)


def _slug(source: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", source).strip("_")


def _keep(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    if any(p.startswith(".") or p in SKIP_PARTS for p in parts):
        return False
    return classify_file(rel) in KEEP_KINDS


class _Saver:
    def __init__(self, ext_root: Path, slug: str):
        self.root = ext_root / slug
        self.slug = slug
        self.files: list[str] = []
        self.bytes = 0
        self.dropped: list[str] = []

    def save(self, rel: str, data: bytes) -> None:
        rel = str(PurePosixPath(rel))
        if rel.startswith("/") or ".." in PurePosixPath(rel).parts or not _keep(rel):
            return
        if len(data) > MAX_FILE_BYTES:
            self.dropped.append(f"{rel} (over {MAX_FILE_BYTES // 1024**2} MB)")
            return
        if len(self.files) >= MAX_FILES_PER_SOURCE:
            self.dropped.append(rel)
            return
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.files.append(f"{EXT_DIR}/{self.slug}/{rel}")
        self.bytes += len(data)

    def save_zip(self, data: bytes, strip_top: bool) -> None:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                if strip_top:
                    name = name.split("/", 1)[1] if "/" in name else name
                if not name or not _keep(name):
                    continue
                if info.file_size > MAX_FILE_BYTES:
                    self.dropped.append(f"{name} (over {MAX_FILE_BYTES // 1024**2} MB)")
                    continue
                self.save(name, zf.read(info))


def _fetch_one(client: httpx.Client, kind: str, source: str, saver: _Saver) -> None:
    if kind == "github":
        _, owner, repo = source.split("/")
        r = client.get(f"https://api.github.com/repos/{owner}/{repo}/git/trees/HEAD?recursive=1",
                       follow_redirects=True)
        if r.status_code >= 400:
            raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
        total = 0
        for entry in r.json().get("tree", []):
            path, size = entry.get("path", ""), int(entry.get("size") or 0)
            if entry.get("type") != "blob" or not _keep(path):
                continue
            if size > MAX_FILE_BYTES or total + size > MAX_DOWNLOAD_BYTES:
                saver.dropped.append(f"{path} (size caps)")
                continue
            if len(saver.files) >= MAX_FILES_PER_SOURCE:
                saver.dropped.append(path)
                continue
            try:
                data = _download(client, f"https://raw.githubusercontent.com/{owner}/{repo}/HEAD/"
                                         + quote(path), MAX_FILE_BYTES)
            except _TooLarge:  # the listed size was wrong: drop this file only
                saver.dropped.append(f"{path} (size caps)")
                continue
            total += len(data)
            saver.save(path, data)
    elif kind == "zenodo":
        rid = source.split()[-1]
        r = client.get(f"https://zenodo.org/api/records/{rid}", follow_redirects=True)
        r.raise_for_status()
        for f in r.json().get("files", []):
            key = f.get("key") or f.get("filename") or ""
            link = (f.get("links") or {}).get("self") or (f.get("links") or {}).get("content")
            if not key or not link:
                continue
            if key.lower().endswith(".zip"):
                saver.save_zip(_download(client, link), strip_top=False)
            elif _keep(key):
                if f.get("size", 0) > MAX_FILE_BYTES:
                    saver.dropped.append(f"{key} (over {MAX_FILE_BYTES // 1024**2} MB)")
                    continue
                saver.save(key, _download(client, link, MAX_FILE_BYTES))
    elif kind == "geo":
        gse = source.split()[-1]
        url = (f"https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc={gse}"
               "&targ=self&form=text&view=brief")
        saver.save(f"{gse}_series.txt", _download(client, url, MAX_FILE_BYTES))


def fetch_sources(paper_dir: Path, out_dir: Path, *, client: httpx.Client | None = None,
                  enabled: bool = True) -> FetchReport:
    report = FetchReport()
    ext_root = Path(out_dir) / EXT_DIR
    if ext_root.exists():
        shutil.rmtree(ext_root)
    try:
        sources = find_sources(paper_dir)
    except Exception as exc:  # noqa: BLE001
        report.notes.append(f"could not scan for sources: {type(exc).__name__}: {exc}")
        return report
    own = client is None
    if enabled and own and sources:
        client = httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
    fetchable = 0
    try:
        for kind, source, where in sources:
            item = FetchItem(source=source, kind=kind, found_in=where, status="skipped")
            status, reason = classify(kind, source)
            if status is not None:
                item.status, item.reason = status, reason
            elif not enabled:
                item.status, item.reason = "disabled", "fetching is off (FETCH=0)"
            elif fetchable >= MAX_SOURCES:
                item.status, item.reason = "skipped", "per-paper source limit"
            else:
                fetchable += 1
                saver = _Saver(ext_root, _slug(source))
                try:
                    _fetch_one(client, kind, source, saver)
                    item.files, item.bytes = saver.files, saver.bytes
                    item.status = "downloaded" if saver.files else "failed"
                    item.reason = "" if saver.files else "no files of a supported type"
                    if saver.dropped:
                        item.reason = (item.reason + "; " if item.reason else "") + \
                            f"dropped {len(saver.dropped)} file(s) over the caps"
                except _TooLarge as exc:
                    item.status, item.reason = "failed", str(exc)
                except (httpx.HTTPError, zipfile.BadZipFile, ValueError, KeyError) as exc:
                    item.status, item.reason = "failed", f"{type(exc).__name__}: {exc}"[:300]
                if item.status != "downloaded" and saver.root.exists():
                    shutil.rmtree(saver.root, ignore_errors=True)
            report.items.append(item)
    finally:
        if own and client is not None:
            client.close()
    return report


def fetch(ctx: StageContext) -> FetchReport:
    from reviewer.llm.gateway import get_gateway

    try:
        enabled = get_gateway().config.fetch
    except Exception:  # noqa: BLE001
        enabled = True
    return fetch_sources(ctx.paper_dir, ctx.out_dir, enabled=enabled)


def load_fetch(out_dir: Path) -> FetchReport | None:
    try:
        return FetchReport.model_validate_json((Path(out_dir) / FETCH_FILENAME).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
