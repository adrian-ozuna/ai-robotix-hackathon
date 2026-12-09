# Spec: run.json run report

- **Beads ID:** `ai-robotix-hackathon-26p.5` (file name: `specs/ai-robotix-hackathon-26p.5-run-report.md`)
- **Epic:** `ai-robotix-hackathon-26p` · **Architecture:** `notes/architecture.md` § Data contracts (`run.json`), § 2 LLM gateway (cost meter)
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Write `output/<paper_id>/run.json` for every paper and every run: what ran, how long each stage took, which models were used, tokens, cost, refusals and errors. It feeds the Speed and Cost numbers (20 pts) and the disclosure of models required by the rules.

## 2. Scope
**In:** the `RunReport` model, a thread-safe LLM usage accumulator the gateway will call, writing `run.json`.
**Out:** pricing tables and token counting (gateway / cost meter `2s4.4`); collection-level totals (CLI prints a summary; `3e1.2` measures).

## 3. Interfaces
```python
# reviewer/report.py
class LlmCall(BaseModel):
    stage: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    refused: bool = False
    cached_locally: bool = False

class LlmUsage(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    refusals: int = 0
    local_cache_hits: int = 0
    models: list[str] = []          # sorted, unique

class StageTiming(BaseModel):
    name: str
    status: str                     # StageResult.status
    seconds: float
    reason: str = ""
    error: str | None = None

class RunReport(BaseModel):
    paper_id: str
    reviewer_version: str
    python: str
    platform: str
    options: dict                   # force, from_stage, no_llm
    started_at: str                 # ISO-8601 UTC
    finished_at: str | None = None
    wall_seconds: float = 0.0
    stages: list[StageTiming] = []
    llm: LlmUsage = LlmUsage()
    llm_by_stage: dict[str, LlmUsage] = {}
    errors: list[str] = []
    dossier_written: bool = False

class UsageMeter:                   # thread-safe; one per paper run, passed in StageContext.meter
    def record(self, call: LlmCall) -> None
    def totals(self) -> LlmUsage
    def by_stage(self) -> dict[str, LlmUsage]

def write_run_report(report: RunReport, out_dir: Path) -> Path      # run.json, atomic
```
`StageContext` (from `26p.1`) gains `meter: UsageMeter`.

## 4. Behavior
- `run_paper` (`26p.4`) creates the report at start, fills `stages` from the runner's `StageResult`s, copies `meter.totals()` / `by_stage()`, sets `errors` (the dossier's errors plus any last-resort errors), `dossier_written`, `finished_at`, `wall_seconds`, and writes `run.json` in a `finally` block, so it exists even after a crash.
- `UsageMeter.record` adds a call under a lock; `models` collects distinct model IDs; `refused` increments `refusals`; `cached_locally` increments `local_cache_hits`.
- `--no-llm` runs: `llm` is all zeros, stages that need the LLM appear with status `not_run` / reason `--no-llm`.
- `run.json` is overwritten on every run (it describes the latest run; timestamps allowed). It is not a stage output and is not fingerprinted.
- `reviewer_version` from `reviewer.__version__`; `python` = `platform.python_version()`; `platform` = `platform.platform()`.

## 5. Dependencies
- `26p.1` (StageResult, StageContext). Used later by `2s4.4` (cost meter) and `3e1.2` (measurements).

## 6. Acceptance criteria
- [ ] `run.json` written for every paper, including `--no-llm` runs and runs where a stage fails.
- [ ] Usage meter sums calls correctly across threads.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_report.py` | meter: 100 calls from 4 threads, 2 models, 1 refusal | totals exact, models sorted, per-stage split |
| | `write_run_report` | valid JSON loads back into `RunReport` |
| `tests/test_pipeline.py` | `run_paper` on fake paper with `no_llm` | `run.json` with 3 stage timings, zero LLM usage, `dossier_written` true |

## 8. Open questions
- None.
