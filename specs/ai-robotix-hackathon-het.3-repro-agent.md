# Spec: Reproduction agent loop and tools

- **Beads ID:** `ai-robotix-hackathon-het.3` (file name: `specs/ai-robotix-hackathon-het.3-repro-agent.md`)
- **Epic:** `ai-robotix-hackathon-het` · **Architecture:** `notes/architecture.md` § 3 Reproduction agent (stage 5a)
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
For every claim the plan marks `recompute`, an agent writes Python and runs it on the supplied data. The aim is to recompute the reported values; the agent ends with a result or a clear "could not be run" reason. This is the organizer's core ask ("an agent that reproduces them"). It turns planned recomputations into real data checks.

## 2. Scope
**In:**
- A gateway method for one tool-use turn (metering, limiter, local cache, refusal).
- A manual agent loop with the tools `list_evidence`, `read_evidence`, `inspect_table`, `run_python` and `submit_result`.
- Per-claim limits.
- The `reproduce` stage, which writes `04_reproduce.json`.
- Claims run in parallel.

**Out:**
- `run_r` (`het.2`; never offered in this version).
- Saving scripts as evidence and feeding the results to the judge and dossier (`het.4`).
- Validation on the starter papers (`het.5`).

## 3. Interfaces
```python
# reviewer/config.py: new settings (and .env.example)
repro_effort: str = "medium"   # REPRO_EFFORT
repro_max_claims: int = 10     # REPRO_MAX_CLAIMS: recompute claims attempted per paper

# reviewer/llm/gateway.py
@dataclass
class TurnResult:
    content: list[dict]          # assistant content blocks, as plain dicts, to append to history
    stop_reason: str | None
    model: str
    refused: bool
    refusal_category: str | None
    output_tokens: int

def Gateway.turn(self, *, stage: str, tier: Tier, system: str, messages: list[dict],
                 tools: list[dict], max_tokens: int = 16000, effort: str | None = None,
                 meter: UsageMeter | None = None) -> TurnResult

# reviewer/schemas.py: additions
ReproStatus = Literal["match", "mismatch", "not_comparable", "could_not_run"]
class ReproValue(BaseModel):
    name: str
    reported: str = ""              # as written in the paper ("" if none)
    recomputed: str = ""            # parsed from the final script's output
    comparison: Comparison | None = None
class Reproduction(BaseModel):
    claim_id: str
    status: ReproStatus
    summary: str = ""               # the agent's account of what it computed and how
    values: list[ReproValue] = []
    script_id: str | None = None    # set by het.4
    output_id: str | None = None    # set by het.4
    tool_calls: int = 0
    seconds: float = 0.0
    refused: bool = False
    notes: list[str] = []
class Reproductions(BaseModel):     # 04_reproduce.json
    items: list[Reproduction] = []
    chunks: list[Chunk] = []        # het.4
    notes: list[str] = []           # stage-level notes (no plan, no claims)
    def for_claim(self, claim_id) -> Reproduction | None

# reviewer/checks/reproduce.py
MAX_TOOL_CALLS = 16; CLAIM_SECONDS = 900; MAX_OUTPUT_TOKENS = 60_000
TOOLS: list[dict]                   # strict JSON-schema tool definitions
def reproduce_claim(claim: Claim, plan: ClaimPlan, store: EvidenceStore, paper_dir: Path,
                    work_root: Path, out_dir: Path, meter: UsageMeter | None) -> tuple[Reproduction, list[Chunk]]
    # returns the result and the repro chunks of its saved script and output (het.4)
def reproduce(ctx: StageContext) -> Reproductions        # the stage
# reviewer/llm/prompts/reproduce.md
```
Stage `reproduce` → `04_reproduce.json`, version 1. It sits after `plan` and before `crosscheck`, with inputs `ingest`, `understand` and `plan`. It is `uses_llm` and tolerant. With no store, claims or plan, it writes an empty `Reproductions` (no note, like `crosscheck`).

## 4. Behavior
- **Gateway.turn.**
  - Request: model for the tier, effort (default: the tier's), `max_tokens`, system as one text block with `cache_control`, the tools, `tool_choice={"type":"auto"}`, and the messages. Forced `tool_choice` is not allowed on Opus 5.5.
  - The last content block of the last message gets `cache_control`, set on a copy so the history is never edited. This caches the growing prefix.
  - No server-side fallbacks (fallback blocks complicate replay). A refusal returns `refused=True` and ends the claim.
  - Calls are streamed under the shared limiter. Every call is recorded in the meter, as in `call()`.
  - The local response cache is keyed on the full request (plus a `"turn"` marker). A hit returns the saved content and records a `cached_locally` call.
  - Content blocks become plain dicts (`block.to_dict()` or `model_dump(exclude_none=True)`). Thinking blocks are passed back unchanged.
  - API errors raise `LlmError`.
- **Which claims.**
  - Plan items with `method == "recompute"` whose `data_ids` contain at least one ID present in the store, in claim order.
  - Items past `repro_max_claims` get `could_not_run` with the note `not attempted: per-paper limit of N reached`.
  - Claims run in parallel, 4 workers.
- **Prompt.**
  - System: `reproduce.md`.
  - First user message:
    - the claim line with its reported values and its citations' quotes;
    - the plan's reason and data IDs;
    - the folder's file list (path, kind, size, and each sheet with its approximate row count and evidence ID) and how to read data: `os.environ["PAPER_DIR"]`, then pandas, openpyxl/xlrd, pyreadr for `.rda`;
    - the task.
  - The paper text is not sent whole: the agent uses `read_evidence` and `list_evidence`.
- **Tools** (all `strict: true`, `additionalProperties: false`, every property required):
  - `list_evidence(query)`: chunks whose ID or text contains `query` (case-insensitive; `""` matches all), at most 60, as `ID · kind · first 100 chars`.
  - `read_evidence(evidence_id)`: the chunk text (bracket and main-paper ID repair as in `cite`), truncated to 8000 characters. An unknown ID is an error.
  - `inspect_table(file, sheet)`: runs a fixed pandas snippet in the sandbox.
    - It prints the shape, the columns with dtypes, `head(5)` and `describe(include="all")`, truncated.
    - Title rows above the header are detected in the sandbox (first of the first 30 rows with at least half the widest row's non-empty cells). The tool prints them and the exact `pandas` call with `header=N`. The store's `header_row` meta is not used: it counts rows after empty rows are dropped.
    - `sheet` is `""` for CSV or for the first sheet; `.rda` files list their objects.
    - The path must be a file in the store.
  - `run_python(code)`: `run_python(..., name="step")` in `work_root/<claim>/`. It returns the exit code, stdout and stderr, plus `TIMED OUT` if it timed out.
  - `submit_result(status, summary, values, script)`, where `status` ∈ `recomputed | could_not_run` and `values` is a list of `{name, reported}`.
    - With `recomputed`, the script must print one line `RESULT <name> = <value>` per value. The values themselves come from running the script, never from the model.
    - The final-script check, saving and parsing are in `het.4`. If the script fails, the error goes back as a tool error and the loop continues.
  - Tool errors come back as `tool_result` with `is_error: true`. All results of one turn go back in one user message.
- **Loop limits.**
  - It stops when `submit_result` succeeds, or when the model ends its turn without a tool call. In the second case one reminder is sent ("Call submit_result now"); a second end without one gives `could_not_run` ("agent ended without submitting").
  - Once tool calls exceed `MAX_TOOL_CALLS`, elapsed time exceeds `CLAIM_SECONDS`, or output tokens exceed `MAX_OUTPUT_TOKENS`, one final reminder is sent. Only `submit_result` is then accepted; any other tool returns an error saying the limit was reached.
  - If it still does not submit, the claim gets `could_not_run` with the note `limit reached: <which>`.
  - `max_tokens` truncation is treated like an end without submitting.
- **Status.**
  - `could_not_run` when the model submits it; the summary carries the reason.
  - With `recomputed`, `compare(reported, recomputed)` runs per value (`het.4`). Any mismatch → `mismatch`. Else any match → `match`. Else `not_comparable`.
- **Failures.** A refusal, `LlmError` or exception isolates to its claim: `could_not_run` with a note, and the stage still writes its file.
- **Prompt rules** (`reproduce.md`):
  - Compute from the supplied files; never type in numbers from the paper as results.
  - Say when the data is a transcription of the paper's own table (an internal consistency check, not independent replication).
  - Keep scripts self-contained (read from `PAPER_DIR`; no network).
  - Report percentages as written in the paper (for example `62.3%`).
  - Prefer one final script that recomputes every value.
  - Give up with a reason when the data cannot support the claim.

## 5. Dependencies
- `het.1` (sandbox), `o0q.1` (plan), `o0q.3` (comparator), gateway (`2s4.*`).

## 6. Acceptance criteria
- [ ] Live: the agent recomputes at least one claim for each data-bearing starter paper, or ends with a clear "could not be run" reason.
- [ ] Offline tests with a scripted fake model pass: a tool loop that runs code and submits; limits; refusal isolation; no tool call; tool error.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_reproduce.py` | scripted: `run_python`, then `submit_result` with a script printing `RESULT n = 40` | `match` against reported `40`; one tool call before submit |
| | the tool definitions | all strict; `tool_choice` auto in requests |
| | the model never calls a tool | one reminder, then `could_not_run` |
| | the tool-call limit | ends `could_not_run` with `limit reached` |
| | refusal | `could_not_run`, `refused=True`; other claims unaffected |
| | `read_evidence` with an unknown ID | `is_error` result, loop continues |
| | `Gateway.turn` | `cache_control` only on the last block of the copy; history unchanged; local cache hit on repeat |
| | full pipeline on `fake_paper` (fake plans `recompute`) | `04_reproduce.json` is written; stage order includes `reproduce` |

## 8. Open questions
- Cost per claim on Opus 5.5 at medium effort is unmeasured. `het.5` records it.
