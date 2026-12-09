# Spec: Collection summary

- **Beads ID:** `ai-robotix-hackathon-8en.1` (file name: `specs/ai-robotix-hackathon-8en.1-collection-summary.md`)
- **Epic:** `ai-robotix-hackathon-8en` · **Architecture:** `notes/architecture.md` § Overview step 9 (COLLECTION)
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
The hackathon requires a short summary of the whole collection, written after all dossiers: "conflicting findings across papers, studies that share the same data, and what further evidence is needed" (`notes/hackathon.md`).

This delivers `output/collection_summary.md` and `output/collection_summary.json`, split into two kinds of work:
- **Code** finds the data sources each paper names, such as accession IDs and named cohorts or resources, and which of them two or more papers share.
- **One model call** over the finished dossiers writes the conflicts and the further evidence needed.

Every item names its papers. Every citation is verified against the cited paper's evidence, like the dossiers. The summary always gets written, also with `--no-llm`, after a model failure, or when nothing is shared.

## 2. Scope
**In:**
- Data-source detection (code).
- The collection model call (strong tier).
- Verification of paper, claim and citation references.
- Rendering; CLI integration; guaranteed output.

**Out:**
- Fetching the cited resources (`8en.3`).
- Comparing data files across papers by content.
- Per-paper stage changes.

## 3. Interfaces
```python
# reviewer/schemas.py: additions
class CollectionCitation(BaseModel):
    paper_id: str
    evidence_id: str
    quote: str
    verified: bool | None = None

class ClaimRef(BaseModel):
    paper_id: str
    claim_id: str

class DataSource(BaseModel):          # code-detected
    name: str                         # e.g. "dbGaP phs000007", "Framingham Heart Study"
    kind: Literal["accession", "named_resource", "repository"]
    paper_ids: list[str]
    citations: list[CollectionCitation] = []   # one per paper: first chunk where it appears

class CollectionItem(BaseModel):      # model-written, verified by code
    text: str
    paper_ids: list[str]
    claims: list[ClaimRef] = []
    citations: list[CollectionCitation] = []

class PaperLine(BaseModel):
    paper_id: str
    title: str | None
    recommendation: str | None
    confidence: str | None
    verdicts: dict[str, int]          # Verified / Contradicted / Cannot be assessed counts
    dossier_ok: bool

class CollectionSummary(BaseModel):   # collection_summary.json
    papers: list[PaperLine] = []
    overview: str = ""
    data_sources: list[DataSource] = []        # every detected source, shared or not
    shared_data: list[CollectionItem] = []     # model: studies sharing data (beyond identifiers)
    conflicts: list[CollectionItem] = []
    further_evidence: list[CollectionItem] = []
    model_run: bool = False
    errors: list[str] = []
    usage: LlmUsage | None = None

# reviewer/stages/collection.py
COLLECTION_JSON = "collection_summary.json"; COLLECTION_MD = "collection_summary.md"
def detect_sources(stores: dict[str, EvidenceStore]) -> list[DataSource]          # pure
def collection_prompt(dossiers: dict[str, Dossier], sources: list[DataSource]) -> str
def clean_items(raw: list[ModelItem], dossiers, stores, where: str, notes: list[str]) -> list[CollectionItem]
def render_collection(summary: CollectionSummary, stores) -> str
def build_summary(...) -> tuple[CollectionSummary, dict[str, EvidenceStore]]   # summary + stores (for rendering)
def write_collection_summary(paper_ids: list[str], out_root: Path, *, use_llm: bool)
        -> tuple[Path, CollectionSummary | None]   # never raises; None after the last-resort fallback
# reviewer/llm/prompts/collection.md
```

## 4. Behavior
- **When.** The CLI calls `write_collection_summary` after all papers finish, when it processed **two or more** papers. With one paper it prints `collection summary: skipped (single paper)`. It runs every time; the local response cache makes an unchanged rerun free.
- **Inputs.** For each paper ID: `output/<id>/dossier.json` and the full store (`00_store.json` plus reproduction chunks, the same as `full_store`). A paper whose dossier is missing or invalid is listed with `dossier_ok=False` and is left out of the model input.
- **Source detection (code, case-sensitive regexes over every chunk's text):**
  - Accessions (`kind="accession"`): dbGaP `phs\d{6}`; GEO `GSE\d{3,}`; SRA/ENA `(SRP|SRR|SRX|ERP|ERR|PRJNA|PRJEB)\d{5,}`; Synapse `syn\d{6,}`; ClinicalTrials.gov `NCT\d{8}`; ArrayExpress `E-[A-Z]{4}-\d+`; EGA `EGA[SDC]\d{11}`; PDB is not detected.
  - Repositories (`kind="repository"`): `github.com/<owner>/<repo>` and `zenodo.org/record(s)/<n>`, normalized to lowercase without a trailing `.git` or `/`.
  - Named resources (`kind="named_resource"`), from a fixed list matched as whole words: Framingham, ROSMAP, Religious Orders Study, Rush Memory and Aging Project, ADNI, TCGA (also "The Cancer Genome Atlas"), UK Biobank, COSMIC, 1000 Genomes, gnomAD, GTEx, ENCODE, NHANES, Women's Health Initiative, ARIC, MESA, Nurses' Health Study, CCLE, HapMap, dbSNP, GWAS Catalog, Allen Brain Atlas, ClinVar, Human Cell Atlas. Synonyms map to one name: ROSMAP, Religious Orders Study and Rush Memory and Aging Project → `ROSMAP (Religious Orders Study / Rush Memory and Aging Project)`; "The Cancer Genome Atlas" → `TCGA`.
  - Each source records the papers where it appears. Each paper gets one citation: the first matching chunk, with a quote that is an exact substring of the chunk text (the match plus up to 60 characters of context on each side, trimmed to word boundaries).
  - **Shared** means two or more papers. Sources are sorted shared first, then by name.
- **Model call** (`tier="strong"`, `system=collection.md`, `max_tokens=16000`, no paper context block). The prompt holds:
  - per paper: ID, title, recommendation and confidence, the summary, and each claim as `ID [verdict] text` with the first 300 characters of its rationale and its first citation, as `[evidence ID] "quote"` (the verdict's citation, else the claim's), so the model can quote verbatim;
  - the first 8 reporting gaps and missing-information items, each with its first citation as `[evidence ID] "quote"`;
  - the code-detected sources (shared and per paper).

  Output (`ModelCollection`):
  - `overview`: 2–4 sentences;
  - `shared_data`: studies using the same cohorts or datasets, beyond identical identifiers;
  - `conflicts`: findings across papers that disagree, or that bear on the same question with different conclusions;
  - `further_evidence`: what would resolve the main open questions across the collection.

  Each item has `text`, `paper_ids`, `claims` (paper_id + claim_id) and `citations` (paper_id + evidence_id + verbatim quote).
- **Prompt rules** (`collection.md`):
  - Use only the dossiers and sources shown.
  - Do not invent conflicts. Papers on different topics have no conflicts, and an empty list is a valid answer.
  - A conflict needs claims from at least two papers.
  - Name papers by their IDs. Cite with IDs and quotes copied from what is shown.
  - Further evidence names the paper(s) it concerns.
- **Verification (code, `clean_items`):**
  - Unknown paper IDs are removed. Claim refs to an unknown paper or claim are dropped, with a note.
  - Citations are checked with `check_citation` against the cited paper's full store. Failed ones are dropped, with a note. Passing ones are marked `verified=True`.
  - A **conflict** left with fewer than two papers is dropped. So is any item left with no papers.
  - Notes go to `errors` as `collection: …`.
- **Failure handling.** `--no-llm`, a refusal or `LlmError` each give `model_run=False`, with a matching line in `errors`. The code sections (papers, sources) are still written. The model sections then say `Not available: <reason>.` `write_collection_summary` catches every exception. As a last resort it writes a minimal markdown file listing the papers and the error.
- **Rendering** (`collection_summary.md`):
  - `# Collection summary`; the date; `N papers`.
  - `## Papers`: a table of ID, title, recommendation (confidence), and V/C/CBA counts.
  - `## Overview`.
  - `## Conflicting findings across papers`.
  - `## Studies that share data`: first the code-detected shared sources (with citations), then the model's `shared_data` items. When nothing is shared: `No data source was found in more than one paper.`, followed by a sub-list `Data sources and code repositories by paper` (repositories can be software, not data).
  - `## Further evidence needed`.
  - `## Notes`: errors.
  - Citations render as `` `paper_id` · location — "quote" ``, the same format as the dossiers.
- **Cost.** Recorded in `usage` (the meter for the collection call) and printed in the CLI line: `collection summary: <path> · <n> shared sources · <k> conflicts · $<cost>`.

## 5. Dependencies
- Finished dossiers (`o0q.4`, `het.4`), `check_citation` (`9lz.1`), gateway.

## 6. Acceptance criteria
- [ ] Offline: `--no-llm` on the starter collection writes `collection_summary.md` with the papers table and the data sources by paper (Framingham/dbGaP for Meigs; ROSMAP/Synapse for Mathys; COSMIC and the CancerSEEKv1 GitHub repository for Cohen. "TCGA" appears in Cohen only inside a primer sequence, which the whole-word rule correctly ignores).
- [ ] Live (with user approval): `collection_summary.md` lists shared data, conflicts and further evidence, with paper IDs; every citation passes verification.
- [ ] Offline unit tests pass; nothing raises when dossiers are missing.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_collection.py` | `detect_sources` on two fake stores sharing `phs000007` and "Framingham", plus one with `syn18485` | shared dbGaP and Framingham with both IDs; Synapse for one paper; quotes are exact substrings |
| | synonyms | "Religious Orders Study" and "ROSMAP" → one source |
| | `clean_items` | unknown paper dropped; unknown claim dropped; bad quote dropped; conflict with one paper left dropped; good citation `verified=True` |
| | `write_collection_summary` `use_llm=False` | md has the papers table, the sources section and "Not available"; json is valid |
| | missing dossier for one paper | listed with `dossier_ok=False`; no exception |
| | fake model reply | items rendered with paper IDs and citations |
| | CLI on 2 papers (`--no-llm`) | `collection_summary.md` exists; 1 paper → skipped |
| | starter stores (if present) | Meigs: dbGaP + Framingham; Mathys: ROSMAP + Synapse; Cohen: COSMIC + github.com/cristomasetti/cancerseekv1; no TCGA |

## 8. Open questions
- None.
