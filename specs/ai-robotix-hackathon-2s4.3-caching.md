# Spec: Prompt caching and local response cache

- **Beads ID:** `ai-robotix-hackathon-2s4.3` (file name: `specs/ai-robotix-hackathon-2s4.3-caching.md`)
- **Epic:** `ai-robotix-hackathon-2s4` · **Architecture:** `notes/architecture.md` § Components 2 (prompt caching, local response cache)
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Two savings. **Prompt caching** (API side): the paper's evidence view is sent as a fixed leading block marked `cache_control`, so the many per-claim calls of later stages read it from the cache at 0.05–0.1× the input price. **Local response cache** (our side): a successful answer is stored on disk under a hash of the full request, so rerunning the same request during development costs nothing and makes no API call.

## 2. Scope
**In:** a `context` argument on `Gateway.call`; the on-disk cache in `reviewer/llm/cache.py`; two config variables; `understand` passing its view as `context`; cache hits recorded in the meter.
**Out:** cache pre-warming, 1-hour TTL, sharing one cached prefix across stages that use different system prompts or models (caches are per model and prefix; later stages can opt in by reusing a system prompt).

## 3. Interfaces
```python
# reviewer/config.py — new fields
llm_cache: bool = True          # LLM_CACHE: on-disk response cache under <cache_dir>/llm/
prompt_cache: bool = True       # PROMPT_CACHE: cache_control on the context block

# reviewer/llm/cache.py
CACHE_VERSION = 1
class ResponseCache:
    def __init__(self, root: Path): ...                       # <cache_dir>/llm
    @staticmethod
    def key(payload: dict) -> str                             # sha256 of canonical JSON
    def get(self, key: str) -> dict | None                    # None on miss or unreadable entry
    def put(self, key: str, entry: dict) -> None              # atomic write

# reviewer/llm/gateway.py
class Gateway:
    def __init__(self, config: Config, client: Any | None = None, cache: ResponseCache | None = None)
        # cache defaults to ResponseCache(config.cache_dir / "llm") when config.llm_cache, else None
    def call(self, *, stage, tier, system, prompt, output, max_tokens=32000, effort=None,
             meter=None, context: str | None = None) -> LlmResult[T]

# reviewer/report.py
LlmUsage.add: a call with cached_locally=True counts in local_cache_hits, not in calls
```

## 4. Behavior
**Context block.** With `context`, the user message is two text blocks: `{"type": "text", "text": context, "cache_control": {"type": "ephemeral"}}` (no `cache_control` when `prompt_cache` is off) then `{"type": "text", "text": prompt}`. Without it, the message is the plain prompt string as before. Callers put the paper view in `context` and the stage's task in `prompt`; repeated calls with the same model, system and context then hit the API cache (`usage.cache_read_input_tokens > 0`, recorded by `2s4.2`/`2s4.4`).

**Cache key.** `ResponseCache.key` of `{"v": CACHE_VERSION, "model": model_for(tier), "fallback_model", "server_fallbacks", "max_tokens", "system", "messages", "output_config"}` — everything that shapes the answer, including the JSON schema. Canonical JSON: `sort_keys=True`, `ensure_ascii=False`.

**Lookup** (before any request, when a cache is configured): a hit is an entry whose `output` validates against `output` → return `LlmResult(output, refused=False, model=entry["model"], stop_reason=entry["stop_reason"], fallback=entry["fallback"], calls=[LlmCall(stage, model, cached_locally=True)])`, record that call in the meter, make no API call. An entry that fails to read or validate is a miss.

**Store.** Only results with a validated output are stored (`{"v", "model", "stop_reason", "fallback", "output": output.model_dump(mode="json"), "created_at"}`). Refusals and errors are never stored, so they are retried on the next run.

**Files.** `<cache_dir>/llm/<key[:2]>/<key>.json`, written atomically. `cache/` is already gitignored. Deleting the folder clears the cache.

**Understand** (`2s4.5`, version → 2): `context=prompt_view(store)`, `prompt=TASK` (the task line without the leading separator).

## 5. Dependencies
- `2s4.1`, `2s4.2`, `2s4.4` (gateway, `LlmCall`, meter), `4g6.3` (`cache_dir`), `2s4.5`.

## 6. Acceptance criteria
- [ ] A second identical run makes zero API calls (fake client: request count unchanged; meter shows local cache hits).
- [ ] Live: two calls with the same context on the same model show `cache_read_input_tokens > 0` on the second.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_llm_cache.py` | `key` | stable for equal dicts in any key order; differs when any field differs |
| | put/get; corrupt file | round-trip; corrupt → `None` |
| `tests/test_gateway.py` | same call twice with a cache | 1 request; 2nd result equal output, `calls[0].cached_locally`, meter `calls == 1`, `local_cache_hits == 1` |
| | refusal not cached | 2nd call makes requests again |
| | different prompt / tier | cache miss |
| | `context` given | two text blocks, first with `cache_control`; none when `prompt_cache=False` |
| | `llm_cache=False` | no files written |
| `tests/test_understand.py` | full run twice with `force` | second run makes no API request |

## 8. Open questions
- None.
