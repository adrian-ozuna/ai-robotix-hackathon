# Spec: Refusal handling with fallbacks

- **Beads ID:** `ai-robotix-hackathon-2s4.2` (file name: `specs/ai-robotix-hackathon-2s4.2-refusal-handling.md`)
- **Epic:** `ai-robotix-hackathon-2s4` · **Architecture:** `notes/architecture.md` § Components 2; `notes/summary.md` § Refusal risk
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Our papers are biomedical, and the 5.5 models run a `bio` safety classifier. A refusal must never empty a dossier or crash a run. The gateway tries, in order: the API's server-side fallback, one client-side retry on `FALLBACK_MODEL` (`claude-opus-5`, no bio classifier), then returns a `refused` result that stages turn into "Cannot be assessed". Every refusal is logged with model and category so the spike (`2s4.6`) can count them.

## 2. Scope
**In:** changes to `reviewer/llm/gateway.py` (`Gateway.call`), per-attempt usage records, refusal counts by model and category in `reviewer/report.py`, one new config variable.
**Out:** turning a refused result into "Cannot be assessed" in a stage (each LLM stage, starting with `2s4.5`); fallback credit tokens (`fallback-credit-*` beta); cost (`2s4.4`).

## 3. Interfaces
```python
# reviewer/config.py — new field
server_fallbacks: bool = True        # SERVER_FALLBACKS: send fallbacks="default" on first attempts

# reviewer/report.py
class LlmCall(BaseModel):            # + one field; one record per model attempt
    refusal_category: str | None = None
class LlmUsage(BaseModel):           # + one field
    refusals_by: dict[str, int] = {}     # "<model>:<category or 'none'>" -> count

# reviewer/llm/gateway.py
FALLBACK_BETA = "server-side-fallback-2026-07-01"

@dataclass
class LlmResult(Generic[T]):
    output: T | None
    refused: bool
    model: str                       # model that produced the final response
    stop_reason: str | None
    refusal_category: str | None = None
    calls: list[LlmCall] = field(default_factory=list)   # replaces `call`
    fallback: Literal["server", "client"] | None = None  # how the output was obtained, if not by the first model
```

## 4. Behavior
**Attempt 1** (requested model): the `2s4.1` request, plus — when `config.server_fallbacks` — `betas=[FALLBACK_BETA]` and `fallbacks="default"`. On models without server-side fallback (Haiku 5.5) the API runs the request on that model alone, so the same request is sent for every tier.

**Attempt 2** (client-side): only if attempt 1 ends with `stop_reason == "refusal"`, `config.fallback_model` is non-empty, and it differs from the model that refused. Same request on `fallback_model`, without `betas`/`fallbacks`. If it raises `LlmError` (e.g. model unavailable), log a WARNING and return the refused result from attempt 1 — never raise because of a retry.

**Result:** the last response is classified as in `2s4.1` (refusal → `refused=True`, with `refusal_category` = the first non-null category of any refused attempt; `max_tokens` / invalid → `LlmError`; else parsed output). `fallback="client"` when attempt 2 produced the output; `"server"` when attempt 1's `usage.iterations` contains a `fallback_message` entry and it did not end in refusal.

**Output text with a server-side fallback:** a mid-stream fallback leaves the declined model's partial text, then a `fallback` block, then the fallback model's text. Validate the join of all text blocks; if that fails, validate the join of text blocks after the last `fallback` block; `LlmError` only if both fail.

**Usage records (`calls`)**, one per model attempt:
- Response with `usage.iterations` containing `message`/`fallback_message` entries: one `LlmCall` per entry, with that entry's model (falling back to `response.model`) and tokens. In a fallback-served turn, every `message` entry before the `fallback_message` is a declined hop: `refused=True`, category from the matching `fallback` content block's `trigger.category` (in order), else `None`.
- Otherwise: one `LlmCall` from top-level usage.
- The final entry of a response that ends in refusal: `refused=True`, `refusal_category=stop_details.category`.
- All records go to the meter. `LlmUsage.add` increments `refusals_by["<model>:<category or none>"]` for refused records.

**Logging:** every refused attempt logs WARNING `refusal: stage=… model=… category=…`; a final refused result logs WARNING `refused after fallbacks: stage=…`.

## 5. Dependencies
- `2s4.1` gateway. SDK types: `usage.iterations` (`BetaMessageIterationUsage`, `BetaFallbackMessageIterationUsage`), `BetaFallbackBlock.trigger.category`, `stop_details.category`.

## 6. Acceptance criteria
- [ ] A simulated refusal triggers the client-side retry and, if that also refuses, ends in a logged `refused` result with per-model refusal counts — never an exception.
- [ ] Offline unit tests pass.
- [ ] Live (with credentials): `python -m reviewer.llm.smoke` still passes, i.e. the `fallbacks` parameter is accepted on both tiers.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_gateway.py` | first attempt | carries `betas=[FALLBACK_BETA]`, `fallbacks="default"`; not when `server_fallbacks=False` |
| | refusal, then retry succeeds | 2 requests, 2nd on `fallback_model` without `fallbacks`; output parsed, `fallback="client"`; meter: 1 refusal, `refusals_by` keyed by first model |
| | refusal, retry refuses | `refused=True`, 2 refusals counted, WARNING logged |
| | refusal, retry raises API error | `refused=True`, no exception |
| | refusal on the fallback model itself, or `fallback_model=""` | no retry |
| | server-side fallback response (iterations: `message` + `fallback_message`, fallback block with trigger `bio`) | `fallback="server"`, 2 calls with their own models, first refused with `bio` |
| | mid-stream: partial text + fallback block + full JSON | output parsed from text after the block |
| `tests/test_report.py` | `LlmUsage.add` of refused calls | `refusals_by` counts |

## 8. Open questions
- Whether `fallbacks="default"` is accepted on Haiku 5.5 is confirmed by the live smoke run; `SERVER_FALLBACKS=0` turns it off if not.
