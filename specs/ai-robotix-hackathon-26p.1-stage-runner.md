# Spec: Stage runner with saved outputs and invalidation

- **Beads ID:** `ai-robotix-hackathon-26p.1` (file name: `specs/ai-robotix-hackathon-26p.1-stage-runner.md`)
- **Epic:** `ai-robotix-hackathon-26p` · **Architecture:** `notes/architecture.md` § Design principles 3–4, § Saved-output rules
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Run a paper through an ordered list of stages, each saving one output file, so runs can resume, be debugged and avoid paying twice. A stage is skipped when its saved output is still valid; anything upstream that changes makes it and everything after it rerun. The step-2 pipeline is `ingest → dossier → render`; later epics insert stages (understand, plan, checks, judge, verify) between `ingest` and `dossier`.

## 2. Scope
**In:** the generic runner, fingerprints, the stage manifest, `--force` / `--from`, the three step-2 stages, title extraction.
**Out:** per-stage failure handling details and the last-resort dossier (`26p.4`); `run.json` (`26p.5`); CLI and parallelism (`26p.3`); LLM stages.

## 3. Interfaces
```python
# reviewer/pipeline.py
@dataclass(frozen=True)
class Stage:
    name: str                       # "ingest"
    output: str                     # file name in the paper's output dir, e.g. "00_store.json"
    version: str                    # bump when code or prompt changes
    inputs: tuple[str, ...] = ()    # names of upstream stages whose outputs it reads
    run: Callable[["StageContext"], str | bytes | BaseModel]
    uses_llm: bool = False          # skipped under --no-llm
    tolerant: bool = False          # runs even when an input is missing (failed/skipped)

@dataclass
class RunOptions:
    force: bool = False
    from_stage: str | None = None
    no_llm: bool = False

@dataclass
class StageContext:
    paper_dir: Path
    out_dir: Path
    paper_id: str
    options: RunOptions
    outputs: dict[str, str]         # stage name -> output file name
    available: set[str]             # stages with a valid output in this run
    results: list[StageResult]      # results of the stages run so far (for error notes)
    meter: UsageMeter               # from 26p.5
    def path(self, stage: str) -> Path
    def has(self, stage: str) -> bool
    def load_store(self) -> EvidenceStore | None
    def load_dossier(self) -> Dossier | None

@dataclass
class StageResult:
    name: str
    status: Literal["ran", "skipped", "failed", "not_run"]
    seconds: float
    error: str | None = None
    reason: str = ""                # why skipped / not run

MANIFEST = "_stages.json"
def source_fingerprint(paper_dir: Path) -> str
def run_stages(paper_dir: Path, out_dir: Path, stages: list[Stage], options: RunOptions,
               meter: UsageMeter | None = None) -> list[StageResult]
def stage_error_lines(results: list[StageResult]) -> list[str]   # shared by dossier stage and run_paper

# reviewer/stages/core.py
def ingest(ctx) -> EvidenceStore          # build_store(paper_dir)
def assemble_dossier(ctx) -> Dossier      # paper_id, title; errors from store and earlier stages
def render(ctx) -> str                    # Markdown from dossier.json (+ store)
def paper_title(paper_dir: Path, store: EvidenceStore | None) -> str | None
STAGES: list[Stage]   # ingest(00_store.json) → dossier(dossier.json, tolerant) → render(dossier.md, tolerant)
```

## 4. Behavior
**Fingerprint** of a stage = SHA-256 of canonical JSON `{stage, version, inputs: {upstream: sha256 of its output file or "missing"}}`; for `ingest` also `source`: `source_fingerprint(paper_dir)` = SHA-256 over every discovered file's relative path and content (same discovery rules as `ae1.2`).

**Manifest** `<out_dir>/_stages.json`: `{stage: {"fingerprint", "output_sha256", "version"}}` for stages whose last run succeeded. (Deviation from architecture wording "each saved file records a fingerprint": one manifest instead, so output files keep their own schemas.)

**Validity:** a stage's saved output is valid when the manifest has an entry, the output file exists, its SHA-256 equals `output_sha256`, and the entry's fingerprint equals the freshly computed one.

**Run loop** (stages in list order):
1. `forced` = `options.force`, or the stage is `options.from_stage` or after it; once a stage is forced every later stage is forced. Unknown `from_stage` → `ValueError` before anything runs.
2. `uses_llm` and `no_llm` → `not_run` (reason `--no-llm`), output treated as missing.
3. A non-`tolerant` stage with a missing input (upstream failed / not run / no valid output) → `not_run` (reason `missing input: <name>`).
4. Not forced, all inputs available, and valid → `skipped` (reason `up to date`), added to `available`. (A tolerant stage running with a missing input is never skipped, so its error notes are always current.)
5. Otherwise run it: the return value is written to `output` (BaseModel → `model_dump_json(indent=1)`, str → UTF-8, bytes as-is) via temp file + rename; manifest entry updated; status `ran`. Because downstream fingerprints include this output's hash, a changed output makes every later stage invalid; an identical output keeps them valid.
6. An exception → `failed` with `"<ExceptionType>: <message>"`, logged; its manifest entry removed (so it retries next run); the old output file, if any, is not used this run.

The manifest is written after every stage (atomic). A corrupt or unreadable manifest is treated as empty.

**Step-2 stages** (`reviewer/stages/core.py`):
- `ingest` (v1): `build_store(paper_dir)`.
- `dossier` (v1, tolerant, inputs `ingest`): `Dossier(paper_id, title=paper_title(...))`; `errors` = store errors (file-level ingest errors, prefixed `ingest: `) + this run's failed/not-run stages before it (`<stage>: <error or reason>`, excluding `--no-llm` skips). Later epics extend it with claims, verdicts, etc.
- `render` (v1, tolerant, inputs `dossier`, `ingest`): `render_markdown(dossier, store)` (store may be `None`).
- `paper_title`: first Markdown `# ` heading of a top-level README, else the main PDF's metadata title if it has ≥ 3 words, else `None`.

## 5. Dependencies
- `ae1.7` (store), `26p.2` (renderer, `Dossier` fields).

## 6. Acceptance criteria
- [ ] First run: all stages `ran`; second run: all `skipped`.
- [ ] Changing an upstream output (editing `00_store.json` or bumping a stage version) reruns that stage and everything after it; a rerun that reproduces identical output leaves later stages `skipped`.
- [ ] `force` reruns all; `from_stage="dossier"` reruns `dossier` and `render` only.
- [ ] Changing a file in the paper folder reruns `ingest`.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_pipeline.py` | fake paper, `STAGES`, run twice | ran×3 then skipped×3; `dossier.md` has 7 sections and README title |
| | edit `00_store.json` | ingest reruns (hash mismatch), then dossier/render rerun only if output changed |
| | toy stages with counters: bump version of middle stage | middle + last rerun, first skipped |
| | `force`, `from_stage`, unknown `from_stage` | as §4 |
| | add a file to the paper folder | ingest reruns |
| | toy stage raising | `failed`, non-tolerant downstream `not_run`, tolerant downstream runs; next run retries it |
| | `uses_llm` stage with `no_llm` | `not_run`, reason `--no-llm` |

## 8. Open questions
- None.
