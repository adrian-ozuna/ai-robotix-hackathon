# Spec: Guaranteed output on any failure

- **Beads ID:** `ai-robotix-hackathon-26p.4` (file name: `specs/ai-robotix-hackathon-26p.4-guaranteed-output.md`)
- **Epic:** `ai-robotix-hackathon-26p` · **Architecture:** `notes/architecture.md` § Design principle 4 ("Nothing stops the pipeline")
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
A paper with no review scores zero, so every paper must end with a valid `dossier.json` and `dossier.md`, whatever fails: a stage, the renderer, the folder itself. Failures become listed errors and, for claims, "Cannot be assessed".

## 2. Scope
**In:** `run_paper` (the per-paper entry point used by the CLI), the last-resort dossier, error propagation into the dossier and `run.json`.
**Out:** per-call timeouts and retries (LLM gateway `2s4`); claim-level failure handling inside future stages (each stage spec must leave failed claims as "Cannot be assessed"; the `dossier` stage already defaults every verdict to it via `ClaimAssessment`).

## 3. Interfaces
```python
# reviewer/pipeline.py
@dataclass
class PaperOutcome:
    paper_id: str
    out_dir: Path
    stages: list[StageResult]
    errors: list[str]
    dossier_ok: bool
    seconds: float

def run_paper(paper_dir: Path, out_root: Path, options: RunOptions,
              stages: list[Stage] | None = None) -> PaperOutcome      # never raises
def ensure_dossier(out_dir: Path, paper_id: str, errors: list[str]) -> bool
```

## 4. Behavior
- `paper_id` = folder name; `out_dir = out_root / paper_id`.
- `run_paper` wraps everything in `try/except BaseException` (re-raising only `KeyboardInterrupt`/`SystemExit` after writing outputs): stage runner exceptions (e.g. unreadable folder, invalid `from_stage`) are caught and recorded as `pipeline: <Type>: <message>`.
- After the stages, `ensure_dossier` checks the output dir:
  - `dossier.json` missing or not a valid `Dossier` → write `Dossier(paper_id, errors=[...])` with all collected errors (stage failures/not-run reasons except `--no-llm`, plus pipeline errors).
  - `dossier.json` valid but missing some of the collected errors → the missing errors are appended and the JSON rewritten.
  - `dossier.md` missing or empty, or the JSON was (re)written → render with `render_markdown` (using `00_store.json` if it loads, else no store), falling back to `render_fallback`.
  - Returns True if both files exist and `dossier.json` validates afterwards. Uses `write_dossier` / atomic writes. Any exception inside `ensure_dossier` itself → last attempt writes `render_fallback` output and a minimal JSON with plain `open().write`; returns whether that succeeded.
- When `ensure_dossier` had to repair outputs, it removes the `dossier`/`render` manifest entries so the next run regenerates them normally.
- Errors are logged (`logging.getLogger("reviewer")`) at WARNING with the paper ID.
- `run.json` (`26p.5`) is written in `finally`, with `dossier_written = dossier_ok`.
- Claims: the `dossier` stage builds `ClaimAssessment`s whose verdict defaults to `Cannot be assessed`; when later stages fail, affected claims keep that default and the dossier lists the error (applies once claim stages exist).

## 5. Dependencies
- `26p.1` (runner), `26p.2` (renderer, fallback), `26p.5` (run report).

## 6. Acceptance criteria
- [ ] Injected failure in each stage (`ingest`, `dossier`, `render`) and in the runner itself still leaves a valid `dossier.json` + `dossier.md` with the error listed in the dossier (Pipeline notes) and `run.json`.
- [ ] A paper folder that does not exist or has no files still gets a dossier.
- [ ] Next run after a repaired failure regenerates normally.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_guaranteed.py` | monkeypatch each stage's `run` to raise | dossier files valid; error text in `dossier.md` Pipeline notes and `run.json.errors` |
| | `render_markdown` raising inside `render` stage and `ensure_dossier` | fallback Markdown with 7 headings |
| | missing folder; empty folder | dossier written, error listed (missing) / no error (empty) |
| | repaired run then normal run | second run: `dossier` + `render` ran, no errors |

## 8. Open questions
- None.
