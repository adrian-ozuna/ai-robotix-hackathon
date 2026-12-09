# Spec: Fetch public resources the paper cites

- **Beads ID:** `ai-robotix-hackathon-8en.3` (file name: `specs/ai-robotix-hackathon-8en.3-fetch.md`)
- **Epic:** `ai-robotix-hackathon-8en` · **Rules:** `notes/rules.md` §5a-ii (allowed), §5b (forbidden)
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.

## 1. Goal
Rule 5a-ii allows "public datasets, code, or records that the paper itself cites (for example, a dataset accession number listed in the paper), when needed to redo its analysis."

This adds a `fetch` stage. It finds such resources in the paper and the folder README, downloads the public ones from a small allowlist, and makes them evidence that is citable, visible to the models and readable by reproduction scripts. Everything else is recorded with a reason:
- controlled access, so it could not be run;
- blocked under rule 5b;
- not allowlisted.

The stage never searches.

## 2. Scope
**In:**
- Link and accession extraction from `paper.pdf` (the main paper) and the root `README.md`.
- Classification.
- Downloads with caps.
- `01_fetch.json`.
- Ingest of `ext/`.
- A compact model view.
- Sandbox read access.

**Out:**
- Searching.
- Following links found inside fetched files.
- Logging in to anything.
- Sources other than those listed below.
- R execution.

## 3. Interfaces
```python
# reviewer/fetch/fetch.py
FETCH_FILENAME = "01_fetch.json"; EXT_DIR = "ext"
FetchStatus = Literal["downloaded", "controlled_access", "blocked", "skipped", "failed", "disabled"]
class FetchItem(BaseModel):
    source: str          # normalized, e.g. "github.com/cristomasetti/cancerseekv1", "GEO GSE12345"
    kind: Literal["github", "zenodo", "geo", "dbgap", "synapse", "ega", "url"]
    found_in: str        # evidence location text where it was found, e.g. "README.md" / "paper.pdf p.9"
    status: FetchStatus
    reason: str = ""
    files: list[str] = []        # paths under ext/
    bytes: int = 0
class FetchReport(BaseModel):    # 01_fetch.json
    items: list[FetchItem] = []
    notes: list[str] = []
def find_sources(paper_dir: Path) -> list[tuple[str, str, str]]          # (kind, source/url, found_in); pure, no network
def classify(kind: str, source: str) -> tuple[FetchStatus | None, str]   # None = fetchable
def fetch_sources(paper_dir: Path, out_dir: Path, *, client: httpx.Client | None = None,
                  enabled: bool = True) -> FetchReport
def fetch(ctx) -> FetchReport                                             # the stage

# reviewer/config.py: fetch: bool = True   (FETCH)
# reviewer/sandbox/python_runner.run_python(..., ext_dir: Path | None = None) -> env EXT_DIR, read-only too
```

## 4. Behavior
- **Where links come from:**
  - the text of the main paper PDF, via pymupdf page text (with link annotations' URIs);
  - the root `README.md` of the paper folder.

  Supplements and data files are not scanned.
- **Extraction:**
  - URLs: `https?://\S+`, with trailing punctuation removed. PDF text hyphenation can split URLs, so only complete matches are used. A URL or repository match that ends in `-` was cut at a line break and is ignored.
  - Bare repository mentions: `github.com/<owner>/<repo>`.
  - Accessions: GEO `GSE\d{3,}`, dbGaP `phs\d{6}`, Synapse `syn\d{6,}`, EGA `EGA[SD]\d{11}`.
  - Duplicates (same normalized source) are kept once, with their first location.
- **Classification and fetching (order matters):**
  1. **Blocked (rule 5b).**
     - A host in {pubpeer.com, retractionwatch.com, retractiondatabase.org, publons.com, scite.ai, f1000research.com, hypothes.is} is blocked.
     - So is a URL whose lowercased path contains `retract`, `erratum`, `correction`, `comment`, `reply`, `peer-review` or `review`.
     - Result: `blocked`, "rule 5b: possible assessment of the paper".
  2. **Controlled access, with no network call.**
     - dbGaP `phs…`, `dbgap.ncbi.nlm.nih.gov`, Synapse `syn…`, `synapse.org`, EGA: `controlled_access`, "needs an approved data access request; could not be run".
  3. **GitHub** (`github.com/<owner>/<repo>`, with `.git` and any `/tree/...` stripped):
     - List the files with `https://api.github.com/repos/<owner>/<repo>/git/trees/HEAD?recursive=1`.
     - Download only the kept files, filtered and capped as below, from `https://raw.githubusercontent.com/<owner>/<repo>/HEAD/<path>`.
     - Whole-repository zips are not used: real repositories such as CancerSEEKv1 exceed 100 MB because of large data files.
     - The 100 MB cap applies to the sum of the files downloaded from one source.
  4. **Zenodo** (`zenodo.org/record(s)/<n>` or `doi.org/10.5281/zenodo.<n>`): fetch `https://zenodo.org/api/records/<n>`, then download each listed file.
  5. **GEO** (`GSE…`, or a `ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE…` URL): download the series metadata as text from `https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=<GSE>&targ=self&form=text&view=brief`, saved as `<GSE>_series.txt`. Supplementary files are not downloaded.
  6. **Anything else:** `skipped`, "not an allowlisted data or code source". This covers journal pages, doi.org outside Zenodo, software homepages and PubMed.
- **What gets kept:**
  - Zip archives (GitHub, or zips from Zenodo) are extracted.
  - Only files with an extension the evidence store ingests are kept (`discover`'s data, code and text kinds, plus `.pdf`).
  - Paths with a part that starts with `.` or equals `node_modules`, `vendor` or `third_party` are skipped.
  - Files land in `out_dir/ext/<slug>/…`, where `<slug>` is the normalized source with non-alphanumerics replaced by `_`.
- **Caps:**
  - At most 5 fetchable sources per paper, in order of appearance; the rest are `skipped`, "per-paper source limit".
  - Each download is at most 100 MB, streamed and aborted beyond that (`failed`, "too large").
  - At most 60 kept files per source and at most 20 MB per file. The rest are dropped, with a note in `reason`.
  - Timeouts: 15 s to connect, 60 s to read.
  - User-Agent: `reviewer/<version> (research reproducibility tool)`. No other identifying data is sent.
- **Failures:** an HTTP status ≥ 400, a network error or a bad zip gives `failed` with the reason. The stage never raises: it is tolerant, and the paper continues.
- **Disabled:** `FETCH=0` records every source as `disabled`, with no network calls.
- **Stage:**
  - `fetch` runs first: version 1, output `01_fetch.json`, no inputs, no LLM, tolerant. Like `ingest`, its fingerprint includes the paper folder's source fingerprint, so a changed folder reruns it.
  - `ingest` becomes version 2, with inputs `("fetch",)`. It is tolerant, so a missing fetch output still ingests the folder.
  - Before downloading, the stage deletes `out_dir/ext` to stay fresh. Reruns only happen when the stage reruns, through the fingerprint and `--force`.
- **Ingest.** After `build_store(paper_dir)`, if `out_dir/ext` exists, `build_store(out_dir/ext)` runs. Every chunk's `location.file` and every file record's path get the `ext/` prefix, and the IDs are recomputed with `to_id()`. Chunks get `meta.source = "fetched"`. They are appended to the store.
- **Model view** (`prompt_view`): files under `ext/` are not shown in full. A section `## Files fetched from resources the paper cites` lists each file with its kind and first chunk ID, at most 80 lines. The models can read them through `read_evidence` (reproduce) or the data block (judge, by ID).
- **Reproduction:**
  - `first_message` lists `ext/` files like the others, after this line: "Files under ext/ were downloaded from public resources the paper cites; in scripts read them from os.environ['EXT_DIR'] (path without the 'ext/' prefix)."
  - `run_python` and `inspect_table` pass `ext_dir=out_dir/ext` when it exists. `inspect_table` maps a file starting with `ext/` to `EXT_DIR`.
  - The sandbox bootstrap treats `EXT_DIR` as read-only, like `PAPER_DIR`.
- **Collection summary:** `detect_sources` ignores chunks whose file starts with `ext/`, so sources are those the paper names.
- **Dossier:** `assemble_dossier` adds one pipeline note per fetch item that is not `downloaded` or `skipped`, e.g. `fetch: dbGaP phs000007: controlled access, could not be run`. Downloaded items appear as a note with their file count.

## 5. Acceptance criteria
- [ ] `01_fetch.json` records downloaded, blocked, controlled-access, skipped and failed items with reasons. Blocked sources are never requested (tested with a transport that fails on any blocked host).
- [ ] Offline tests with `httpx.MockTransport`: a GitHub zip is extracted with filters and caps; Zenodo; GEO; errors; `FETCH=0`.
- [ ] Ingest adds `ext/` chunks with valid IDs that pass the citation checker; `prompt_view` lists them compactly.
- [ ] Live (network only, no API cost): Cohen `--no-llm` fetches `github.com/cristomasetti/cancerseekv1`; Meigs records dbGaP as controlled access.

## 6. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_fetch.py` | `find_sources` on a fake PDF + README with GitHub, Zenodo, GSE, phs, syn, pubpeer, a journal URL | kinds and order |
| | `classify` | blocked / controlled / skipped / fetchable |
| | GitHub tree + raw files via MockTransport | files under `ext/<slug>/`, hidden and vendor paths skipped, unknown extensions skipped, per-file and per-source caps |
| | Zenodo record JSON + file | downloaded |
| | GEO text | `<GSE>_series.txt` |
| | 404, and an oversize stream | `failed` with reason |
| | no request to blocked or controlled hosts | the transport raises if called for them |
| | `enabled=False` | all `disabled` |
| | ingest with `ext/` | prefixed IDs; `check_citation` passes; `prompt_view` compact section |
| | sandbox reads `EXT_DIR`; writing there fails | read ok, write PermissionError |
