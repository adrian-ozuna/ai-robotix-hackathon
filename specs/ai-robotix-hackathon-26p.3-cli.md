# Spec: CLI: single command on a paper or collection folder

- **Beads ID:** `ai-robotix-hackathon-26p.3` (file name: `specs/ai-robotix-hackathon-26p.3-cli.md`)
- **Epic:** `ai-robotix-hackathon-26p` · **Architecture:** `notes/architecture.md` § Concurrency, § Saved-output rules
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
One command reviews one paper folder or a whole collection: `python -m reviewer <path>` (or `reviewer <path>`). Reproducibility (10 pts) is judged on exactly this.

## 2. Scope
**In:** argument parsing, paper-vs-collection detection, running papers in parallel, console summary, exit codes, logging setup.
**Out:** the collection summary file (`8en.1`); `.env` / config (`4g6.3`); README instructions (`3e1.1`).

## 3. Interfaces
```python
# reviewer/cli.py
def find_papers(folder: Path) -> list[Path]
def build_parser() -> argparse.ArgumentParser
def main(argv: list[str] | None = None) -> int
```
```
reviewer <folder> [--out DIR] [--no-llm] [--force] [--from STAGE] [--jobs N] [-v] [--version]
```

## 4. Behavior
- **Options:** `--out` (default `output`); `--no-llm` (stages that use the model are not run; no API calls); `--force` (rerun every stage); `--from STAGE` (choices: stage names in `STAGES`); `--jobs N` (papers in parallel, default 3, min 1); `-v` (INFO logging; default WARNING), logs to stderr as `LEVEL reviewer: message`.
- **Paper detection** (`find_papers`):
  1. A folder with a PDF directly inside it is one paper → `[folder]`.
  2. Otherwise, its non-hidden subfolders that contain a PDF anywhere inside are papers (sorted by name); if there is at least one, the folder is a collection.
  3. Otherwise the folder itself is treated as one paper (so a folder without PDFs still gets a dossier).
- Not a directory → error message on stderr, exit code 2 (argparse error).
- `--out` resolving to a paper folder or a path inside one → error, exit code 2 (outputs would be ingested as evidence and change the paper's fingerprint).
- Papers run with a `ThreadPoolExecutor(max_workers=jobs)` calling `run_paper(paper, out, options)`.
- **Console output** (stdout), one line per paper as it finishes, then a total:
  `<paper_id>: dossier OK|MISSING · stages ran/skipped/failed/not_run · <errors> errors · <s>s -> <out>/<paper_id>/dossier.md`
  `Done: <n> papers, <m> dossiers, <t>s`
- **Exit code:** 0 if every paper has a dossier (even with errors), 1 otherwise.
- `python -m reviewer` and the `reviewer` console script both call `main`.

## 5. Dependencies
- `26p.1`, `26p.4` (`run_paper`), `26p.5`.

## 6. Acceptance criteria
- [ ] Running on the starter collection root processes all 5 papers and writes `dossier.json`, `dossier.md`, `run.json`, `00_store.json` for each; exit code 0.
- [ ] `--no-llm` makes no API calls (no client is constructed; step-2 pipeline has no LLM stages, and `uses_llm` stages are not run).
- [ ] `--force` and `--from` reach the runner; a second run skips finished stages.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_cli.py` | `find_papers`: paper folder, collection with README + 2 papers + `docs/` without PDF, folder without PDFs | `[folder]`, 2 papers, `[folder]` |
| | `main([fake_collection, --out tmp, --no-llm])` | exit 0, outputs per paper, summary lines |
| | rerun; `--force`; `--from render` | stages skipped; ran; only render ran |
| | missing folder; `--out` inside the paper folder | exit 2 |
| | starter collection (skip if absent) | 5 dossiers, exit 0 |

## 8. Open questions
- None.
