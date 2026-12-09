# Spec: Cost meter and shared rate limiter

- **Beads ID:** `ai-robotix-hackathon-2s4.4` (file name: `specs/ai-robotix-hackathon-2s4.4-cost-meter.md`)
- **Epic:** `ai-robotix-hackathon-2s4` · **Architecture:** `notes/architecture.md` § Components 2, § Concurrency
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Cost is 10 rubric points and the writeup must report time and cost per paper. Every model attempt gets a USD cost computed from its token counts, so `run.json` totals (already summed by `UsageMeter`, `26p.5`) are real dollars. Papers and claims run in parallel, so one limiter in the gateway caps how many model calls are in flight across all of them.

## 2. Scope
**In:** `reviewer/llm/cost.py` (price table, `cost_usd`), filling `LlmCall.cost_usd` in the gateway, a process-wide semaphore of `LLM_CONCURRENCY` around each attempt.
**Out:** rate-limit retries (the SDK already retries 429/5xx `LLM_MAX_RETRIES` times); the local response cache (`2s4.3`, whose hits will cost 0); time/cost measurement for the writeup (`3e1.2`).

## 3. Interfaces
```python
# reviewer/llm/cost.py
@dataclass(frozen=True)
class Price:                 # USD per million tokens
    input: float
    output: float
    cache_read: float
    cache_write: float       # 5-minute TTL write (1.25 × input)

PRICES: dict[str, Price]                      # first-party API list prices, Dec 2026
LONG_PROMPT_PRICES: dict[str, tuple[int, Price]]   # model -> (prompt-token threshold, price above it)
def price_for(model: str, prompt_tokens: int) -> Price | None
def cost_usd(model: str, input_tokens: int, output_tokens: int,
             cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float

# reviewer/llm/gateway.py
class Gateway:
    limiter: threading.BoundedSemaphore       # size config.llm_concurrency; one per Gateway
```

## 4. Behavior
**Prices** (USD / MTok: input, output, cache read, cache write):

| Model | in | out | read | write |
|---|---|---|---|---|
| `claude-opus-5-5` | 4 | 20 | 0.20 | 5 |
| `claude-opus-5` | 5 | 25 | 0.50 | 6.25 |
| `claude-sonnet-5-5` | 2 | 10 | 0.10 | 2.50 |
| `claude-sonnet-5` | 2 | 10 | 0.20 | 2.50 |
| `claude-haiku-5-5` (prompt ≤ 100K tokens) | 0.10 | 0.50 | 0.01 | 0.125 |
| `claude-haiku-5-5` (prompt > 100K tokens) | 0.50 | 2.50 | 0.05 | 0.625 |
| `claude-opus-4-8` | 5 | 25 | 0.50 | 6.25 |

Sources: claude-api reference (models.md, prompt-caching.md: writes 1.25×, reads 0.05× on Opus/Sonnet 5.5, 0.1× elsewhere). Haiku 5.5's cache-read price is not published there; 0.1× is assumed and noted in the code.

**`cost_usd`**: prompt tokens = input + cache read + cache write; pick the price (long-prompt tier if above the threshold); cost = Σ tokens × rate / 1e6. A model id not in the table (matched exactly, or by stripping a trailing `-YYYYMMDD`) → `0.0` and one WARNING per model per process (`no price for <model>; cost reported as 0`).

**Gateway**: each `LlmCall` built from usage gets `cost_usd=cost_usd(model, …)` for its own model and tokens (so a server-side fallback hop is priced at the fallback model's rate). The meter sums them; nothing else changes in `run.json`.

**Limiter**: `Gateway.__init__` creates `BoundedSemaphore(config.llm_concurrency)`. Each attempt (one streamed request, `2s4.2`) holds it from before the request until the final message is read. The shared `get_gateway()` means every paper and claim worker in the process shares one limiter.

## 5. Dependencies
- `2s4.1`, `2s4.2` (gateway and per-attempt `LlmCall`s), `26p.5` (`UsageMeter`, `run.json`), `4g6.3` (`LLM_CONCURRENCY`).

## 6. Acceptance criteria
- [ ] Cost totals in the meter equal the sum of per-call costs computed from the price table.
- [ ] With `LLM_CONCURRENCY=2` and 8 threads calling a slow fake client, at most 2 requests are ever in flight.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_cost.py` | Opus 5.5, 1M in / 1M out | 24.0 |
| | cache read/write tokens on Opus 5.5 | 0.20 / 5.0 per MTok |
| | Haiku 5.5 at 100K vs 100,001 prompt tokens (cache tokens count toward the prompt) | low vs high tier |
| | dated id `claude-opus-5-5-20260101` | priced as `claude-opus-5-5` |
| | unknown model | 0.0, one warning |
| `tests/test_gateway.py` | server-side fallback response | each call priced at its own model; meter total = sum |
| | 8 threads, concurrency 2, fake client sleeping | max in-flight == 2 |

## 8. Open questions
- Haiku 5.5 cache-read price (assumed 0.1× input). Harmless until `2s4.3` makes cache reads common; recheck on the pricing page then.
