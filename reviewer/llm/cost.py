"""USD cost of a model call from its token counts.

Spec: specs/ai-robotix-hackathon-2s4.4-cost-meter.md
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass

log = logging.getLogger("reviewer.llm")


@dataclass(frozen=True)
class Price:
    """USD per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float  # 5-minute TTL write: 1.25 x input


# First-party API list prices, Dec 2026 (claude-api reference: models.md, prompt-caching.md).
PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(4.0, 20.0, 0.20, 5.0),
    "claude-opus-5": Price(5.0, 25.0, 0.50, 6.25),
    "claude-sonnet-5-5": Price(2.0, 10.0, 0.10, 2.50),
    "claude-sonnet-5": Price(2.0, 10.0, 0.20, 2.50),
    # Haiku 5.5 cache-read price is not published in the reference; 0.1 x input assumed.
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),
    "claude-opus-4-8": Price(5.0, 25.0, 0.50, 6.25),
}

# model -> (prompt-token threshold, price for prompts above it)
LONG_PROMPT_PRICES: dict[str, tuple[int, Price]] = {
    "claude-haiku-5-5": (100_000, Price(0.50, 2.50, 0.05, 0.625)),
}

_DATE_SUFFIX = re.compile(r"-\d{8}$")
_warned: set[str] = set()
_warn_lock = threading.Lock()


def price_for(model: str, prompt_tokens: int) -> Price | None:
    key = model if model in PRICES else _DATE_SUFFIX.sub("", model)
    if key not in PRICES:
        return None
    long = LONG_PROMPT_PRICES.get(key)
    if long and prompt_tokens > long[0]:
        return long[1]
    return PRICES[key]


def cost_usd(model: str, input_tokens: int, output_tokens: int,
             cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float:
    prompt = input_tokens + cache_read_tokens + cache_write_tokens
    price = price_for(model, prompt)
    if price is None:
        with _warn_lock:
            if model not in _warned:
                _warned.add(model)
                log.warning("no price for %s; cost reported as 0", model)
        return 0.0
    return (input_tokens * price.input + output_tokens * price.output
            + cache_read_tokens * price.cache_read + cache_write_tokens * price.cache_write) / 1e6
