# Spec: LLM gateway: client, routing, structured output

- **Beads ID:** `ai-robotix-hackathon-2s4.1` (file name: `specs/ai-robotix-hackathon-2s4.1-llm-gateway.md`)
- **Epic:** `ai-robotix-hackathon-2s4` · **Architecture:** `notes/architecture.md` § Components 2 (LLM gateway)
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
One module is the only place that calls the Anthropic SDK. Stages ask it for a Pydantic object from a tier (`fast` or `strong`), not for a model or an HTTP call. This keeps model choice, effort, structured output, streaming and usage accounting in one place, so refusal fallbacks (`2s4.2`), caching (`2s4.3`) and cost/rate limiting (`2s4.4`) are added there without touching stages.

## 2. Scope
**In:** `reviewer/llm/gateway.py`: client construction from `Config`, tier → model/effort routing, streamed structured-output calls validated against a Pydantic model, detection of refusals and truncation, a `LlmCall` usage record per call into a `UsageMeter`, a process-wide shared gateway, a live smoke script.

**Out:**
- Server-side fallbacks, client-side retry on `FALLBACK_MODEL`, refusal logging details → `2s4.2`. Here a refusal only ends the call as `refused`.
- `cost_usd` (stays `0.0`) and the shared concurrency limiter → `2s4.4`.
- `cache_control` and the on-disk response cache → `2s4.3`.
- Tool use / agent loops → `het.3`. Images → `8en.2`.

## 3. Interfaces
```python
# reviewer/llm/gateway.py
Tier = Literal["fast", "strong"]
T = TypeVar("T", bound=BaseModel)

class LlmError(RuntimeError): ...          # API error, truncated output, invalid output

@dataclass
class LlmResult(Generic[T]):
    output: T | None                        # None only when refused
    refused: bool
    model: str                              # model that produced the response
    stop_reason: str | None
    refusal_category: str | None = None     # stop_details.category when refused
    call: LlmCall | None = None             # usage record; replaced by `calls` in 2s4.2

class Gateway:
    def __init__(self, config: Config, client: Any | None = None): ...
        # client defaults to anthropic.Anthropic(timeout=config.llm_timeout,
        #                                        max_retries=config.llm_max_retries)
    def model_for(self, tier: Tier) -> str          # fast_model | review_model
    def effort_for(self, tier: Tier) -> str         # fast_effort | review_effort
    def call(self, *, stage: str, tier: Tier, system: str, prompt: str,
             output: type[T], max_tokens: int = 32000, effort: str | None = None,
             meter: UsageMeter | None = None) -> LlmResult[T]

def get_gateway() -> Gateway        # lazily built once per process from load_config(); thread-safe
def set_gateway(gw: Gateway | None) -> None   # tests / CLI override

# reviewer/llm/smoke.py  —  python -m reviewer.llm.smoke   (live; makes 2 small API calls)
```

## 4. Behavior
**Request** (`call`): one streamed request
`client.beta.messages.stream(model=model_for(tier), max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": prompt}], output_config={"effort": effort or effort_for(tier), "format": {"type": "json_schema", "schema": anthropic.transform_schema(output.model_json_schema())}})`, then `get_final_message()`; the reply's text blocks are joined and validated with `output.model_validate_json` **after** the stop-reason checks below. (Not the SDK's `output_format=` helper: it validates each text block as it streams, before `stop_reason` is known, so a truncated or refused reply would raise instead of being classified.) The beta namespace is used from the start because `2s4.2` adds `betas`/`fallbacks` there. `thinking` is not sent: Opus 5.5 and Haiku 5.5 run adaptive thinking by default, and effort is always explicit (Opus 5.5 would otherwise default to `medium`). No `temperature`, no prefill, no forced `tool_choice`.

**Result handling**, in this order:
1. `stop_reason == "refusal"` → `LlmResult(output=None, refused=True, refusal_category=stop_details.category if present)`. Logged at WARNING with stage, model and category. Not an exception.
2. `stop_reason == "max_tokens"` → `LlmError("output truncated at max_tokens=…")`.
3. No text, or `model_validate_json` fails → `LlmError("invalid structured output: …")`.
4. Otherwise `LlmResult(output=<validated object>, refused=False)`.

**Usage**: every response that arrives (cases 1–4) produces `LlmCall(stage, model=response.model, input_tokens, output_tokens, cache_read_tokens=usage.cache_read_input_tokens or 0, cache_write_tokens=usage.cache_creation_input_tokens or 0, refused=…)`, recorded in `meter` if given and attached to the result. Cost stays `0.0` until `2s4.4`.

**Errors**: SDK exceptions (`anthropic.APIError` family, after the SDK's own retries) are re-raised as `LlmError("<ExceptionType>: <message>")` chained to the original. A stage that gets `LlmError` fails; the stage runner already turns that into a logged failure and a degraded dossier (`26p.1`, `26p.4`). The gateway never retries itself.

**Shared gateway**: `get_gateway()` builds one `Gateway(load_config())` under a lock on first use; papers and claims share it (and so share the client, and later the limiter and cache). Constructing it does not call the API and does not require credentials; a missing credential (the SDK raises `TypeError` "Could not resolve authentication method") surfaces as `LlmError` on the first call.

**Smoke script**: for each tier, asks for a tiny `SmokeAnswer(capital: str, population_millions: float)` about France with `max_tokens=2000`, prints model, parsed object, stop reason and usage; exits non-zero if either call fails or is refused.

## 5. Dependencies
- `4g6.3` (`reviewer/config.py`), `26p.5` (`LlmCall`, `UsageMeter`).
- `anthropic` SDK (installed 2.18): `client.beta.messages.stream(...)` + `get_final_message()`, `anthropic.transform_schema`.

## 6. Acceptance criteria
- [ ] Live: `python -m reviewer.llm.smoke` returns a validated object from both `claude-haiku-5-5` and `claude-opus-5-5`; usage tokens are non-zero.
- [ ] Offline unit tests pass with a fake client (no API calls).

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_gateway.py` | fast / strong tier | request uses the configured model and effort, `output_config.format` carries the model's JSON schema, system and prompt passed through |
| | explicit `effort=` | overrides the tier effort |
| | good response | `output` is the parsed object; `LlmCall` recorded in meter with token counts |
| | refusal with category `bio` | `refused=True`, `output=None`, category set, meter shows 1 refusal, no exception |
| | `max_tokens` stop | `LlmError` |
| | text that fails validation; no text block | `LlmError` |
| | SDK raises `APIConnectionError` | `LlmError`, chained |
| | no credential in env | `LlmError` mentioning the credential |
| | `get_gateway()` twice | same object; `set_gateway(None)` resets |

## 8. Open questions
- None. (The live smoke run needs a credential: `ANTHROPIC_API_KEY` or `ant auth login`.)
