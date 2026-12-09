"""Live smoke test of the gateway: ``python -m reviewer.llm.smoke``.

Makes 4 small API calls (local response cache off):
1-2. one structured-output call per tier (spec 2s4.1, and 2s4.2's fallbacks parameter);
3-4. the same long context twice on the fast tier; the second must read the API prompt
     cache (spec 2s4.3).
Specs: specs/ai-robotix-hackathon-2s4.1-llm-gateway.md, specs/ai-robotix-hackathon-2s4.3-caching.md
"""

from __future__ import annotations

import dataclasses
import sys

from pydantic import BaseModel

from reviewer.config import load_config
from reviewer.llm.gateway import Gateway, LlmError
from reviewer.report import UsageMeter


class SmokeAnswer(BaseModel):
    capital: str
    population_millions: float


class Count(BaseModel):
    lines: int


# ~6k tokens, above every model's minimum cacheable prefix.
CONTEXT = "\n".join(f"Line {i}: the quick brown fox jumps over the lazy dog." for i in range(1, 501))


def main() -> int:
    gw = Gateway(dataclasses.replace(load_config(), llm_cache=False))
    meter = UsageMeter()
    ok = True
    for tier in ("fast", "strong"):
        try:
            r = gw.call(
                stage="smoke", tier=tier, meter=meter, max_tokens=2000,
                system="Answer briefly and accurately.",
                prompt="What is the capital of France, and its population in millions?",
                output=SmokeAnswer,
            )
        except LlmError as e:
            print(f"{tier}: FAILED {e}")
            ok = False
            continue
        c = r.calls[-1]
        print(f"{tier}: model={r.model} stop={r.stop_reason} refused={r.refused} "
              f"fallback={r.fallback} output={r.output!r} in={c.input_tokens} out={c.output_tokens} "
              f"cost=${c.cost_usd:.5f}")
        ok = ok and not r.refused and r.output is not None and c.input_tokens > 0

    reads = []
    for attempt in (1, 2):
        try:
            r = gw.call(stage="smoke-cache", tier="fast", meter=meter, max_tokens=2000,
                        system="Count precisely.", context=CONTEXT,
                        prompt="How many numbered lines are in the text above?", output=Count)
        except LlmError as e:
            print(f"prompt cache call {attempt}: FAILED {e}")
            ok = False
            break
        c = r.calls[-1]
        reads.append(c.cache_read_tokens)
        print(f"prompt cache call {attempt}: output={r.output!r} cache_write={c.cache_write_tokens} "
              f"cache_read={c.cache_read_tokens}")
    if len(reads) == 2 and reads[1] == 0:
        print("prompt cache: second call read nothing from the cache")
        ok = False

    print(f"total: {meter.totals().model_dump()}")
    print("OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
