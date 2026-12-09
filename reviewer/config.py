"""Settings read from environment variables (and an optional ``.env`` file).

Bead: ai-robotix-hackathon-4g6.3. Every variable read here is listed in
``.env.example``. ``ANTHROPIC_API_KEY`` is not read here: the Anthropic SDK reads it
(or an ``ant auth login`` profile) itself, so no key ever passes through our code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path

EFFORTS = ("low", "medium", "high", "xhigh", "max")


@dataclass(frozen=True)
class Config:
    review_model: str = "claude-opus-5-5"   # REVIEW_MODEL: judgment, reproduction
    fast_model: str = "claude-haiku-5-5"    # FAST_MODEL: extraction, planning
    fallback_model: str = "claude-opus-5"   # FALLBACK_MODEL: client-side retry after a refusal
    server_fallbacks: bool = True           # SERVER_FALLBACKS: API-side fallbacks="default"
    review_effort: str = "high"             # REVIEW_EFFORT
    fast_effort: str = "medium"             # FAST_EFFORT
    llm_concurrency: int = 4                # LLM_CONCURRENCY: model calls in flight, all workers
    llm_timeout: float = 600.0              # LLM_TIMEOUT: seconds per request
    llm_max_retries: int = 2                # LLM_MAX_RETRIES: SDK retries on 429/5xx/network
    cache_dir: Path = Path("cache")         # REVIEWER_CACHE_DIR: local response cache etc.
    llm_cache: bool = True                  # LLM_CACHE: reuse saved answers to identical requests
    prompt_cache: bool = True               # PROMPT_CACHE: cache_control on the paper context block
    repro_effort: str = "medium"            # REPRO_EFFORT: reproduction agent (strong model)
    repro_max_claims: int = 10              # REPRO_MAX_CLAIMS: recompute claims attempted per paper
    fetch: bool = True                      # FETCH: download public resources the paper cites


# field name -> environment variable
ENV_VARS: dict[str, str] = {
    "review_model": "REVIEW_MODEL",
    "fast_model": "FAST_MODEL",
    "fallback_model": "FALLBACK_MODEL",
    "server_fallbacks": "SERVER_FALLBACKS",
    "review_effort": "REVIEW_EFFORT",
    "fast_effort": "FAST_EFFORT",
    "llm_concurrency": "LLM_CONCURRENCY",
    "llm_timeout": "LLM_TIMEOUT",
    "llm_max_retries": "LLM_MAX_RETRIES",
    "cache_dir": "REVIEWER_CACHE_DIR",
    "llm_cache": "LLM_CACHE",
    "prompt_cache": "PROMPT_CACHE",
    "repro_effort": "REPRO_EFFORT",
    "repro_max_claims": "REPRO_MAX_CLAIMS",
    "fetch": "FETCH",
}


def _convert(name: str, raw: str, default):
    raw = raw.strip()
    if isinstance(default, Path):
        return Path(raw)
    if isinstance(default, bool):
        return raw.lower() in {"1", "true", "yes", "on"}
    if isinstance(default, int):
        value = int(raw)
        if value < (1 if name == "llm_concurrency" else 0):
            raise ValueError(f"{ENV_VARS[name]} must be positive, got {raw!r}")
        return value
    if isinstance(default, float):
        value = float(raw)
        if value <= 0:
            raise ValueError(f"{ENV_VARS[name]} must be positive, got {raw!r}")
        return value
    if name.endswith("_effort") and raw not in EFFORTS:
        raise ValueError(f"{ENV_VARS[name]} must be one of {EFFORTS}, got {raw!r}")
    return raw


def load_config(env: dict[str, str] | None = None, dotenv: bool = True) -> Config:
    """Build the config from ``env`` (default: ``os.environ``, after loading ``.env``).

    Unset or empty variables keep their defaults. Invalid values raise ``ValueError``
    naming the variable.
    """
    if env is None:
        if dotenv:
            from dotenv import load_dotenv

            load_dotenv(override=False)
        env = dict(os.environ)
    defaults = Config()
    values = {}
    for f in fields(Config):
        raw = env.get(ENV_VARS[f.name], "")
        if raw.strip():
            values[f.name] = _convert(f.name, raw, getattr(defaults, f.name))
    return Config(**values)
