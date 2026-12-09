# reviewer: an AI reproducibility reviewer for scientific papers

`reviewer` reads a paper folder: the paper PDF, its README, and any data, supplements and code. It extracts the main claims, then checks each claim against the supplied evidence:
- it re-runs the analysis on the data in a Python sandbox where it can;
- it reads the figures;
- it cross-checks numbers across the text and tables.

It writes a **review dossier** in which every finding cites its exact source: page, block, table, figure, or file and line. For a folder of papers it also writes a **collection summary**.

It is built for the AI Robotix Hackathon (December 2026) and works on any paper in the same folder format.

```bash
python -m reviewer path/to/paper_or_collection_folder
```

---

## 1. Setup

Requirements: **Python 3.10 or newer** (developed on 3.14) and an **Anthropic API key**. No other services or system packages are needed. Developed and tested on Linux, and macOS should behave the same. On Windows the reproduction sandbox runs without its memory limit and process-group kill; this is untested.

```bash
git clone https://github.com/adrian-ozuna/ai-robotix-hackathon.git
cd ai-robotix-hackathon
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e .
export ANTHROPIC_API_KEY=sk-ant-...  # Windows (PowerShell): $env:ANTHROPIC_API_KEY="sk-ant-..."
```

The key is read only from the environment, by the Anthropic SDK. It is never stored in the repository. Instead of `export`, you can either:
- copy `.env.example` to `.env` and put the key there (`.env` is git-ignored), or
- run `ant auth login` once.

## 2. Run

```bash
# one paper folder (contains paper.pdf, README.md, optional data/ and supplements/)
python -m reviewer papers/04_Parsons_2008_Glioblastoma

# a collection: a folder whose subfolders are paper folders
python -m reviewer papers/

# offline smoke test: no API calls; the pipeline runs end to end and writes a dossier skeleton
# (no claims or verdicts) plus the collection summary's code-detected data sources
python -m reviewer papers/ --no-llm
```

The `reviewer` console script is the same command (`reviewer papers/`).

**Output** goes to `output/` (change it with `--out DIR`):

```
output/
  collection_summary.md        # collection: shared data, conflicting findings, further evidence needed
  collection_summary.json
  <paper_id>/
    dossier.md                 # the review dossier (human-readable)
    dossier.json               # the same, structured
    run.json                   # models, tokens, cost and time per stage
    06_verification.json       # every citation and whether it was verified
    code/                      # the reproduction scripts and their outputs, rerunnable on their own
    ext/                       # public data and code the paper cites, downloaded by the fetch stage
    00_store.json ... 05_*.json  # intermediate results of each stage
```

The collection summary is written when the command processed two or more papers.

| Option | Meaning |
|---|---|
| `--out DIR` | output folder (default `output`) |
| `--no-llm` | no model calls (offline); stages that need the model are marked not run |
| `--jobs N` | papers reviewed in parallel (default 3) |
| `--force` | rerun every stage, ignoring saved results |
| `--from STAGE` | rerun from this stage onward (`fetch`, `ingest`, `understand`, `plan`, `reproduce`, `crosscheck`, `figures`, `judge`, `dossier`, `render`) |
| `-v` | progress log |

Reruns are incremental. A stage is skipped when its inputs and version are unchanged. Model answers are cached under `cache/`, so an identical request is never paid twice. Delete `cache/` and `output/` for a fully fresh run.

The command exits with 0 when every paper got a dossier. A dossier is always written, even when a stage fails or the model refuses. Failures are listed in the dossier's "Pipeline notes".

## 3. Models and providers

All model calls go to the **Anthropic API** (provider: Anthropic). No other provider or model is used.

| Role | Model (default) | Used by |
|---|---|---|
| Strong | `claude-opus-5-5` (Claude Opus 5.5) | reproduction agent (effort `medium`), figure check (vision, effort `low`), judge (effort `high`), collection summary |
| Fast | `claude-haiku-5-5` (Claude Haiku 5.5) | claim extraction, check planning, number cross-check (effort `medium`) |
| Fallback | `claude-opus-5` (Claude Opus 5) | retried only when a call is refused |

## 4. Environment variables

Only `ANTHROPIC_API_KEY` is required. The other variables are optional, and the defaults are the configuration used for the submission. See `.env.example`.

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | (none) | API key, read by the Anthropic SDK (or use `ant auth login`) |
| `REVIEW_MODEL` | `claude-opus-5-5` | strong model |
| `FAST_MODEL` | `claude-haiku-5-5` | fast model |
| `FALLBACK_MODEL` | `claude-opus-5` | client-side retry after a refusal |
| `SERVER_FALLBACKS` | `1` | let the API retry refusals on its default fallback model |
| `REVIEW_EFFORT` | `high` | effort of the strong model (judge, collection) |
| `FAST_EFFORT` | `medium` | effort of the fast model |
| `REPRO_EFFORT` | `medium` | effort of the reproduction agent |
| `REPRO_MAX_CLAIMS` | `10` | claims the reproduction agent attempts per paper |
| `LLM_CONCURRENCY` | `4` | model calls in flight, across all papers |
| `LLM_TIMEOUT` | `600` | seconds per request |
| `LLM_MAX_RETRIES` | `2` | SDK retries on rate limits, server and network errors |
| `REVIEWER_CACHE_DIR` | `cache` | local cache folder |
| `LLM_CACHE` | `1` | reuse saved answers to identical requests |
| `PROMPT_CACHE` | `1` | use API prompt caching for the paper text |
| `FETCH` | `1` | download public data and code the paper cites (GitHub, Zenodo, GEO metadata); `0` turns it off |

## 5. How it works

Each paper goes through ten stages. Every stage writes a file, and the next stage reads it.

```
fetch → ingest → understand → plan → reproduce → crosscheck → figures → judge → dossier → render
code    code     fast model   fast   strong agent  fast + code  strong     strong   code      code
                                                                (vision)
```

0. **Fetch (code, no model).** It finds the resources the paper itself cites, in the paper PDF and the folder README: URLs and accession numbers. Then it handles them by type:
   - **Public data and code are downloaded** into `output/<paper>/ext/`: GitHub repositories (only data, code and text files), Zenodo records, and GEO series metadata.
   - **Controlled-access sources** (dbGaP, Synapse, EGA) are recorded as "could not be run" without contacting them.
   - **Sites that could hold assessments of the paper are blocked and never contacted** (rule 5b): PubPeer, Retraction Watch, and URLs mentioning review, comment, correction or retraction.
   - **Everything else**, such as journal pages and DOIs, is skipped.

   The stage never searches. `01_fetch.json` records each source with its status and reason, and the dossier's pipeline notes list them.

1. **Ingest (code, no model).** Every file in the folder, plus every fetched file (IDs starting with `ext/`), becomes an *evidence store* of chunks, each with a stable ID that is its citation address:
   - **PDFs** are split into text blocks, table captions and figure captions with pymupdf: `paper.pdf#p3.b12`, `paper.pdf#p7.fig2`.
   - **Spreadsheets and CSVs** become table previews with shape, header and rows: `data/x.xlsx#sheet:Table S4`, `data/t.csv`.
   - **R data files** are previewed per object: `data/x.rda#obj:GeneAlterGBM`.
   - **Code and text files** are split into line ranges: `code/analysis.R#L10-40`, `README.md#L1-9`.
   - **READMEs** are read the same way.
2. **Understand (fast model).** It extracts a ≤150-word summary and the main claims. Each claim carries its reported values and verbatim quotes as citations.
3. **Plan (fast model).** For each claim it decides how the claim can be checked: recompute from supplied data, cross-check within the paper, check a figure, or not assessable. It also names the data files involved.
4. **Reproduce (strong model, tool-using agent).** For each claim marked "recompute", an agent explores the supplied files with tools: list and read evidence, inspect a table, run Python. It then writes a script that recomputes the reported values.
   - **Sandbox.** The script runs in a separate Python process. The paper folder is read-only, network and subprocesses are blocked, and memory and time are limited.
   - **Rerun by code.** The pipeline then reruns the final script from scratch, saves it and its output under `code/`, and parses the printed `RESULT name = value` lines.
   - **Comparison by code.** Code, not the model, compares the recomputed values with the reported ones (rounding, percentages, ranges, p-value bounds).
   - **Definitions.** A value computed under a different definition from the paper's (for example another denominator) is flagged and not compared.
   - The script output becomes citable evidence (`repro:code/C4.out.txt#L1-6`).
5. **Cross-check (fast model + code).** It finds every place the paper reports each claim's numbers (text, tables, supplements), and code compares them for internal consistency.
6. **Figures (strong model, vision).** For up to 3 claims per paper that rest on a figure, it renders the PDF page holding the figure and asks whether the figure shows what the claim and the text say. Manuscript-style PDFs that put figures on separate pages are handled too. Readings are labelled approximate.
7. **Judge (strong model).** It reads the paper and all check results, then writes for each claim:
   - a verdict: **Verified**, **Contradicted** or **Cannot be assessed** (the default when unsure);
   - a rationale and citations.

   It also writes reporting gaps, missing information, questions for the authors, and a recommendation (Accept / Minor / Major revision / Reject) with confidence. It can reject a reproduction that measured a different quantity from the paper's.
8. **Dossier (code): citation verification.** Every citation is checked against the evidence store. The ID must exist, and the quote must appear in that chunk, with tolerance for whitespace, hyphenation and OCR noise but none for numbers or negations.
   - A verdict whose citations all fail is downgraded to Cannot be assessed.
   - Unverifiable findings are dropped.
   - The result is recorded in `06_verification.json`.
9. **Render (code).** It writes `dossier.md` with these sections: Summary · Main claims · Evidence check · Data and code check · Reporting gaps · Questions for the authors · Recommendation · Pipeline notes.

**Collection summary.**
- **Code** finds the data sources each paper names: accessions (dbGaP, GEO, SRA/ENA, Synapse, ClinicalTrials.gov, ArrayExpress, EGA), code repositories, and named cohorts such as Framingham, ROSMAP, TCGA or UK Biobank. It reports those shared by two or more papers.
- **One strong-model call** over all dossiers writes the overview, conflicting findings across papers, and further evidence needed. Its citations are verified the same way.

**Design choices.**
- **The model proposes; code decides what can be checked mechanically.** That covers numeric comparisons, rerunning scripts and verifying citations.
- **Conservative verdicts.** "Cannot be assessed" is the default, and "Contradicted" needs evidence from the folder itself.
- **Guaranteed output.** Every paper gets a valid dossier even when stages fail.

## 6. Time and cost

Costs are for a fresh run with an empty cache, at Anthropic list prices (December 2026). They grow with the number of claims that can be recomputed and the size of the paper.

**Measured fresh run** (clean clone, empty cache), on `03_Strittmatter_1993_APOE_Alzheimers` (6 claims, 2 reproduced, 2 figure checks): **$0.46, 2 min 15 s, 18 API calls.** By stage:
- judge: $0.26 and 62 s;
- reproduce: $0.15 and 31 s;
- figures: $0.03 and 11 s;
- crosscheck, plan and understand together: $0.02 and 28 s.

**Per paper**, assembled from live stage measurements on 2026-12-09 at list prices. APOE was measured end to end. For the other papers, each stage's latest live run is added up, with the fast-model stages estimated where not measured. Measured costs come from `run.json`; times are approximate.

| Paper | Recomputed claims | Figure checks | API cost | Time |
|---|---|---|---|---|
| 01 Meigs 2008 | 4 | 0 | ≈ $0.52 | ≈ 2 min |
| 02 Cohen 2018 | 6 | 3 | ≈ $0.77 | ≈ 3.5 min (incl. ~1 min downloading the cited GitHub repository) |
| 03 Strittmatter 1993 | 2 | 2 | **$0.46 (measured)** | **2 min 15 s (measured)** |
| 04 Parsons 2008 | 5 | 1 | ≈ $0.95 | ≈ 4 min |
| 05 Mathys 2019 | 10 | 3 | ≈ $1.29 | ≈ 5.5 min |
| Collection summary | | | $0.14 (measured) | ≈ 1 min |
| **Starter collection** | | | **≈ $4.1 (≈ $0.80 per paper)** | **≈ 9–12 min** with `--jobs 3` |

Most of the cost is the judge (one Opus call, $0.26–0.47 per paper) and the reproduction agent (about $0.06–0.08 per recomputed claim, at most 10 claims per paper). The fast-model stages cost a few cents per paper. Figure checks cost about $0.015 each, and the collection summary about $0.15. `run.json` in each paper folder reports the exact tokens, cost and time per stage. Cached reruns are free.

## 7. Limitations

- **Only Python is executed.** Supplied code in other languages (R, MATLAB, Julia, ...) is read and cited but not run. Analyses that need such code are reported as "could not run".
- **Fetching is limited to an allowlist** of GitHub repositories, Zenodo records and GEO series metadata (not GEO supplementary files). It downloads at most 5 sources, 60 files and 100 MB per source. Links broken across lines in the PDF can be missed. Controlled-access data (dbGaP, Synapse, EGA) cannot be fetched, and checks that need it are "could not run".
- **Figure readings are approximate.** A figure check alone never makes a claim Contradicted.
- **Definitions are self-reported.** Whether a reproduction computed the same quantity as the paper is the agent's own judgement, and it is not always right. The judge can reject such reproductions, and the dossier then does not count them as checks.
- **Scanned PDFs without a text layer** are not OCRed. Such pages are detected and recorded in the evidence store, but their content is not reviewed.

## 8. Rules compliance

- Each paper is reviewed only from the files in its own folder, plus public data and code that the paper itself cites (rule 5a-ii), downloaded from an allowlist.
- The system never searches the web. Sites that could hold assessments of the paper (peer reviews, comments, corrections, retractions) are blocked and never contacted (rule 5b).
- No credentials are stored in the code or repository. The key is read from the environment.
- Output is produced entirely by the system, with no manual edits.

## 9. Tests

```bash
pip install -e ".[dev]"
pytest
```

The tests are fully offline: a fake model client replaces the API, so they need no key and cost nothing. Without the starter papers, 8 tests are skipped and the suite takes about 10 seconds. With `papers/` present it takes about 2 minutes.

## 10. Documented failure: a reproduction that measured the wrong quantity

**Paper:** `04_Parsons_2008_Glioblastoma` (Parsons et al., *Science* 2008) · **Claim C6:** "The mutation frequency in the Discovery Screen was 1.5 mutations per Mb".

### What the paper and data say
The paper's rate counts **all 993 somatic mutations**, silent ones included, over the sequenced tumor DNA:
- "The 993 somatic mutations … representing 1.51 mutations per Mb" (`paper.pdf#p2.b6`).
- Table 1 lists "Synonymous 245" (`paper.pdf#p8.b2`).

The supplied R data (`data/ParsonsGBM08.rda`) contains only the **748 nonsilent** Discovery mutations (993 − 245) and the coverage: 662 Mb sequenced, of which 509.6 Mb is "at risk" of a nonsilent change. So the paper's exact numerator cannot be counted from the files. The paper itself is consistent: 993 / 662 Mb = 1.50.

### What the system got wrong
**First run.**
- The reproduction agent computed 748 / 662 Mb and printed `RESULT mutation_frequency_discovery_per_Mb = 1.13` (`repro:code/C6.out.txt`).
- Its own summary explained that the paper counts silent mutations and the data does not. It still submitted 1.13 under the paper's value name.
- Code compared 1.13 with 1.5, found a **mismatch**, and the dossier listed the check as **failed**: a data check that reads as "the paper is wrong".
- The judge read the agent's summary and gave **Cannot be assessed**: "the mismatch comes from the reproduction's definition, not the paper". So the dossier contradicted itself.

### Why it happened
- **The agent–code contract had no way to say "this is a related quantity, not the paper's".** The agent attaches a reported value to each recomputed value, and code compares them mechanically.
- **The comparator only sees two numbers and a name.** It cannot tell "the paper is wrong" from "we measured something else".
- **The judge couldn't fix the label.** Data checks from reproductions are produced by code, so the judge's correct reading could change the verdict but not relabel the check.

### What we changed, and what happened next
1. **A definition flag (spec het.6).** Each recomputed value is now marked `as_reported` or `different`, with a note, and only `as_reported` values are compared.
   - **Rerun:** C6 came back as `different` (1.13, "counts only nonsilent mutations"), and the check became "could not run". Fixed.
   - **New problem:** on claim C8 the agent then flagged *everything* as different, including pathway fractions where the paper states its denominator (n = 22). That hid a real one-tumor discrepancy behind "not comparable".
2. **"Use the paper's stated definition" (spec het.7).** If the paper states the denominator, compute it that way and mark it `as_reported`.
   - **Rerun:** C8 now compares over 22 tumors and shows the discrepancies (TP53 59% vs 64%, RB1 73% vs 68%, PI3K/PTEN 50% vs 50%). The judge traced them to a 23rd sample in the data, not in the paper's table.
   - **New problem on C6:** the agent now divided the 748 nonsilent mutations by the 509.6 Mb at-risk coverage, got **1.47**, and marked it `as_reported`. Code called it a **match** with 1.5, and the dossier listed the check as **verified**. The agent's own summary said "the match partly rests on that choice" of denominator. The judge again gave Cannot be assessed, noting the different definition, so the dossier contradicted itself in the opposite direction.
3. **The judge can reject a reproduction (spec het.8).** The judge sees the paper, the claim and the agent's explanation together. It now returns a structured list of reproductions that compared a different quantity, and code then marks those checks "Not counted as a check: the reproduction measured a different quantity (…)" instead of verified or failed. It is covered by offline tests.
   - **Live rerun of the judge on the same reproductions:** C6 is rejected ("divided 748 nonsilent mutations by at-risk bases, whereas the paper's 1.5/Mb is 993 total mutations per Mb sequenced"), and its check now reads "Not counted as a check". The dossier no longer contradicts itself. Verdict: Cannot be assessed; 61/61 citations verified.
   - **The judge also rejected C8 and C9.** Both recounts include a 23rd sample (BR28P) that is in the data but not in the paper's 22-tumor table. That is a defensible reason, but it moves the C8 discrepancy (TP53 59% vs 64%) out of the failed checks and into the rationale, where it is still stated. This is the same trade-off as step 1, now made by the component that sees the full context.

### Lesson
- **A numeric match is not evidence that the same quantity was measured.** A self-reported "same definition" flag is fragile: each prompt change moved the error rather than removing it, from false "failed" to false "not comparable" to false "verified".
- **What held throughout was the design.**
  - Code computes and compares.
  - The judge defaults to "Cannot be assessed" and checks the reproduction's method before calling a mismatch a contradiction.
  - Every number is traceable: `code/C6.py` reruns with `PAPER_DIR=<paper folder> python C6.py`, and its RESULT line is a verified citation.
- **No run ever reported this claim as Contradicted.** The final fix gives the decision about *what was measured* to the component that sees all the context, and leaves the arithmetic to code.

## 11. Credits

- Built with the Anthropic Python SDK and Claude models.
- Libraries:
  - PyMuPDF (PDF text and rendering);
  - pandas, openpyxl, xlrd and pyreadr (tables and R data);
  - pydantic (schemas and structured output);
  - RapidFuzz (quote matching);
  - Jinja2 (rendering);
  - python-dotenv and httpx (downloads);
  - NumPy, SciPy, statsmodels, scikit-learn and lifelines (available to reproduction scripts);
  - pytest.
- The starter papers and data belong to their authors and publishers. They are not included in this repository.
