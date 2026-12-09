"""Per-paper run report (run.json) and the LLM usage meter.

Spec: specs/ai-robotix-hackathon-26p.5-run-report.md
"""

from __future__ import annotations

import threading
from pathlib import Path

from pydantic import BaseModel, Field


RUN_REPORT = "run.json"


class LlmCall(BaseModel):
    stage: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    refused: bool = False
    refusal_category: str | None = None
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
    models: list[str] = Field(default_factory=list)
    refusals_by: dict[str, int] = Field(default_factory=dict)  # "<model>:<category>" -> count

    def add(self, call: LlmCall) -> None:
        self.calls += int(not call.cached_locally)  # local cache hits are not API calls
        self.input_tokens += call.input_tokens
        self.output_tokens += call.output_tokens
        self.cache_read_tokens += call.cache_read_tokens
        self.cache_write_tokens += call.cache_write_tokens
        self.cost_usd += call.cost_usd
        self.refusals += int(call.refused)
        if call.refused:
            key = f"{call.model}:{call.refusal_category or 'none'}"
            self.refusals_by[key] = self.refusals_by.get(key, 0) + 1
        self.local_cache_hits += int(call.cached_locally)
        if call.model not in self.models:
            self.models = sorted([*self.models, call.model])


class StageTiming(BaseModel):
    name: str
    status: str
    seconds: float
    reason: str = ""
    error: str | None = None


class RunReport(BaseModel):
    paper_id: str
    reviewer_version: str
    python: str
    platform: str
    options: dict
    started_at: str
    finished_at: str | None = None
    wall_seconds: float = 0.0
    stages: list[StageTiming] = Field(default_factory=list)
    llm: LlmUsage = Field(default_factory=LlmUsage)
    llm_by_stage: dict[str, LlmUsage] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    dossier_written: bool = False


class UsageMeter:
    """Thread-safe accumulator of LLM calls for one paper run."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total = LlmUsage()
        self._by_stage: dict[str, LlmUsage] = {}

    def record(self, call: LlmCall) -> None:
        with self._lock:
            self._total.add(call)
            self._by_stage.setdefault(call.stage, LlmUsage()).add(call)

    def totals(self) -> LlmUsage:
        with self._lock:
            return self._total.model_copy(deep=True)

    def by_stage(self) -> dict[str, LlmUsage]:
        with self._lock:
            return {k: v.model_copy(deep=True) for k, v in sorted(self._by_stage.items())}


def write_run_report(report: RunReport, out_dir: Path) -> Path:
    path = Path(out_dir) / RUN_REPORT
    from reviewer.render.render import atomic_write  # lazy: render imports schemas, which import this

    atomic_write(path, report.model_dump_json(indent=2))
    return path
