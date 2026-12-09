"""The only module that calls the Anthropic SDK.

Specs: specs/ai-robotix-hackathon-2s4.1-llm-gateway.md (client, routing, structured output)
       specs/ai-robotix-hackathon-2s4.2-refusal-handling.md (fallbacks, refused results)
       specs/ai-robotix-hackathon-2s4.4-cost-meter.md (cost per call, shared limiter)
       specs/ai-robotix-hackathon-2s4.3-caching.md (context block, on-disk response cache)
"""

from __future__ import annotations

import base64
import copy
import logging
import threading
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Any, Generic, Literal, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from reviewer.config import Config, load_config
from reviewer.llm.cache import CACHE_VERSION, ResponseCache
from reviewer.llm.cost import cost_usd
from reviewer.report import LlmCall, UsageMeter

log = logging.getLogger("reviewer.llm")

Tier = Literal["fast", "strong"]
T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LlmError(RuntimeError):
    """A model call that produced no usable output (API error, truncated, invalid)."""


@dataclass
class LlmResult(Generic[T]):
    output: T | None
    refused: bool
    model: str
    stop_reason: str | None
    refusal_category: str | None = None
    calls: list[LlmCall] = field(default_factory=list)  # one per model attempt
    fallback: Literal["server", "client"] | None = None
    response: Any = field(default=None, repr=False)     # raw SDK message of the final attempt


def _output_config(output: type[BaseModel], effort: str) -> dict:
    schema = anthropic.transform_schema(output.model_json_schema())
    return {"effort": effort, "format": {"type": "json_schema", "schema": schema}}


def _get(obj: Any, name: str, default: Any = None) -> Any:
    value = getattr(obj, name, default)
    return default if value is None else value


def _usage_calls(stage: str, response: Any) -> list[LlmCall]:
    """One record per model attempt in this response (several after a server-side fallback)."""
    usage = _get(response, "usage")
    refused = response.stop_reason == "refusal"
    final_category = _get(_get(response, "stop_details"), "category")
    entries = [e for e in _get(usage, "iterations", []) or []
               if _get(e, "type") in ("message", "fallback_message")]
    if not entries:
        entries = [usage]
    served_by_fallback = any(_get(e, "type") == "fallback_message" for e in entries)
    triggers = [_get(_get(b, "trigger"), "category") for b in response.content
                if _get(b, "type") == "fallback"]
    calls = []
    for i, e in enumerate(entries):
        last = i == len(entries) - 1
        if last:
            is_refused, category = refused, final_category if refused else None
        else:
            is_refused = served_by_fallback or refused
            category = triggers[i] if i < len(triggers) else None
        model = _get(e, "model") or response.model
        tokens = dict(
            input_tokens=_get(e, "input_tokens", 0),
            output_tokens=_get(e, "output_tokens", 0),
            cache_read_tokens=_get(e, "cache_read_input_tokens", 0),
            cache_write_tokens=_get(e, "cache_creation_input_tokens", 0),
        )
        calls.append(LlmCall(stage=stage, model=model, **tokens, cost_usd=cost_usd(model, **tokens),
                             refused=is_refused, refusal_category=category))
    return calls


def _texts(response: Any) -> list[str]:
    """Candidate output texts: all text blocks, then only those after the last fallback block."""
    blocks = list(response.content)
    all_text = "".join(b.text for b in blocks if _get(b, "type") == "text")
    cut = max((i for i, b in enumerate(blocks) if _get(b, "type") == "fallback"), default=None)
    if cut is None:
        return [all_text]
    after = "".join(b.text for b in blocks[cut + 1:] if _get(b, "type") == "text")
    return [all_text, after]


class Gateway:
    def __init__(self, config: Config, client: Any | None = None,
                 cache: ResponseCache | None = None) -> None:
        self.config = config
        self._client = client
        if cache is None and config.llm_cache:
            cache = ResponseCache(config.cache_dir / "llm")
        self.cache = cache
        # One limiter per gateway; get_gateway() shares it across all paper and claim workers.
        self.limiter = threading.BoundedSemaphore(config.llm_concurrency)

    @property
    def client(self) -> Any:
        # Built lazily so constructing a gateway never needs credentials.
        if self._client is None:
            self._client = anthropic.Anthropic(
                timeout=self.config.llm_timeout, max_retries=self.config.llm_max_retries
            )
        return self._client

    def model_for(self, tier: Tier) -> str:
        return self.config.fast_model if tier == "fast" else self.config.review_model

    def effort_for(self, tier: Tier) -> str:
        return self.config.fast_effort if tier == "fast" else self.config.review_effort

    def call(
        self,
        *,
        stage: str,
        tier: Tier,
        system: str,
        prompt: str,
        output: type[T],
        max_tokens: int = 32000,
        effort: str | None = None,
        meter: UsageMeter | None = None,
        context: str | None = None,
        images: list[bytes] | None = None,
    ) -> LlmResult[T]:
        effort = effort or self.effort_for(tier)
        if context is None and not images:
            content: Any = prompt
        else:
            content = []
            if context is not None:
                block: dict = {"type": "text", "text": context}
                if self.config.prompt_cache:
                    block["cache_control"] = {"type": "ephemeral"}
                content.append(block)
            for png in images or []:  # spec 8en.2: PNG page images before the prompt
                content.append({"type": "image", "source": {
                    "type": "base64", "media_type": "image/png",
                    "data": base64.b64encode(png).decode("ascii")}})
            content.append({"type": "text", "text": prompt})
        request = dict(
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config=_output_config(output, effort),
        )
        model = self.model_for(tier)
        key = None
        if self.cache is not None:
            key = ResponseCache.key({
                "v": CACHE_VERSION, "model": model, "fallback_model": self.config.fallback_model,
                "server_fallbacks": self.config.server_fallbacks, **request,
            })
            hit = self._from_cache(key, stage, output, meter)
            if hit is not None:
                return hit
        result = self._call_api(stage, model, request, output, max_tokens, meter)
        if key is not None and result.output is not None:
            self.cache.put(key, {
                "model": result.model, "stop_reason": result.stop_reason, "fallback": result.fallback,
                "output": result.output.model_dump(mode="json"),
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            })
        return result

    def _from_cache(self, key: str, stage: str, output: type[T],
                    meter: UsageMeter | None) -> LlmResult[T] | None:
        entry = self.cache.get(key)
        if entry is None:
            return None
        try:
            parsed = output.model_validate(entry["output"])
            model = entry["model"]
        except (ValidationError, KeyError, TypeError):
            return None
        call = LlmCall(stage=stage, model=model, cached_locally=True)
        if meter is not None:
            meter.record(call)
        log.info("local cache hit: stage=%s model=%s", stage, model)
        return LlmResult(parsed, False, model, entry.get("stop_reason"), None, [call],
                         fallback=entry.get("fallback"))

    def _call_api(self, stage: str, model: str, request: dict, output: type[T], max_tokens: int,
                  meter: UsageMeter | None) -> LlmResult[T]:
        first = self._attempt(stage, model, request, self.config.server_fallbacks, meter)
        calls = list(first.calls)
        result = first
        fb = self.config.fallback_model
        if first.refused and fb and fb != first.model:
            try:
                retry = self._attempt(stage, fb, request, False, meter)
            except LlmError as e:
                log.warning("fallback retry failed: stage=%s model=%s: %s", stage, fb, e)
                retry = None
            if retry is not None:
                calls += retry.calls
                result = retry
                if not retry.refused:
                    result.fallback = "client"
        result.calls = calls
        if result.refused:
            # Report the most informative category: the first one any attempt gave.
            result.refusal_category = next(
                (c.refusal_category for c in calls if c.refused and c.refusal_category), None)
            log.warning("refused after fallbacks: stage=%s", stage)
            return result
        return self._finish(result, output, stage, max_tokens)

    def _attempt(self, stage: str, model: str, request: dict, server_fallbacks: bool,
                 meter: UsageMeter | None) -> LlmResult:
        extra = {"betas": [FALLBACK_BETA], "fallbacks": "default"} if server_fallbacks else {}
        try:
            with self.limiter, self.client.beta.messages.stream(model=model, **request, **extra) as stream:
                response = stream.get_final_message()
        except anthropic.APIError as e:
            raise LlmError(f"{type(e).__name__}: {e}") from e
        except TypeError as e:
            # The SDK raises TypeError when no credential (API key or profile) is found.
            if "authentication" not in str(e):
                raise
            raise LlmError(f"no Anthropic credential: set ANTHROPIC_API_KEY or run `ant auth login` ({e})") from e

        calls = _usage_calls(stage, response)
        for c in calls:
            if meter is not None:
                meter.record(c)
            if c.refused:
                log.warning("refusal: stage=%s model=%s category=%s", stage, c.model, c.refusal_category)
        refused = response.stop_reason == "refusal"
        result = LlmResult(None, refused, response.model, response.stop_reason,
                           calls[-1].refusal_category if refused else None, calls,
                           response=response)
        if not refused and any(_get(e, "type") == "fallback_message"
                               for e in _get(_get(response, "usage"), "iterations", []) or []):
            result.fallback = "server"
        return result

    @staticmethod
    def _finish(result: LlmResult, output: type[T], stage: str, max_tokens: int) -> LlmResult[T]:
        response = result.response
        if result.stop_reason == "max_tokens":
            raise LlmError(f"output truncated at max_tokens={max_tokens} ({stage}, {result.model})")
        texts = [t for t in _texts(response) if t.strip()]
        if not texts:
            raise LlmError(f"invalid structured output: no text ({stage}, {result.model})")
        error: ValidationError | None = None
        for text in texts:
            try:
                result.output = output.model_validate_json(text)
                return result
            except ValidationError as e:
                error = error or e
        raise LlmError(f"invalid structured output ({stage}, {result.model}): {error}") from error


    # --- tool-use turns (spec: ai-robotix-hackathon-het.3) -----------------------------------

    def turn(self, *, stage: str, tier: Tier, system: str, messages: list[dict],
             tools: list[dict], max_tokens: int = 16000, effort: str | None = None,
             meter: UsageMeter | None = None) -> TurnResult:
        """One turn of a manual tool loop. History is never modified."""
        model = self.model_for(tier)
        msgs = copy.deepcopy(messages)
        if self.config.prompt_cache and msgs:
            last = msgs[-1]
            if isinstance(last.get("content"), str):
                last["content"] = [{"type": "text", "text": last["content"]}]
            if last.get("content"):
                last["content"][-1]["cache_control"] = {"type": "ephemeral"}
        sys_block: dict = {"type": "text", "text": system}
        if self.config.prompt_cache:
            sys_block["cache_control"] = {"type": "ephemeral"}
        request = dict(
            max_tokens=max_tokens, system=[sys_block], messages=msgs, tools=tools,
            tool_choice={"type": "auto"},
            output_config={"effort": effort or self.effort_for(tier)},
        )
        key = None
        if self.cache is not None:
            key = ResponseCache.key({"v": CACHE_VERSION, "kind": "turn", "model": model, **request})
            entry = self.cache.get(key)
            if entry is not None and isinstance(entry.get("content"), list):
                call = LlmCall(stage=stage, model=entry.get("model", model), cached_locally=True)
                if meter is not None:
                    meter.record(call)
                return TurnResult(entry["content"], entry.get("stop_reason"),
                                  entry.get("model", model), False, None, 0)
        try:
            with self.limiter, self.client.beta.messages.stream(model=model, **request) as stream:
                response = stream.get_final_message()
        except anthropic.APIError as e:
            raise LlmError(f"{type(e).__name__}: {e}") from e
        except TypeError as e:
            if "authentication" not in str(e):
                raise
            raise LlmError(f"no Anthropic credential: set ANTHROPIC_API_KEY or run `ant auth login` ({e})") from e
        calls = _usage_calls(stage, response)
        for c in calls:
            if meter is not None:
                meter.record(c)
        refused = response.stop_reason == "refusal"
        content = [_block_dict(b) for b in response.content]
        result = TurnResult(content, response.stop_reason, response.model, refused,
                            calls[-1].refusal_category if refused else None,
                            int(_get(_get(response, "usage"), "output_tokens", 0)))
        if refused:
            log.warning("refusal: stage=%s model=%s category=%s", stage, model, result.refusal_category)
        elif key is not None and response.stop_reason in ("tool_use", "end_turn"):
            self.cache.put(key, {
                "model": response.model, "stop_reason": response.stop_reason, "content": content,
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            })
        return result


@dataclass
class TurnResult:
    content: list[dict]
    stop_reason: str | None
    model: str
    refused: bool
    refusal_category: str | None
    output_tokens: int


def _block_dict(block: Any) -> dict:
    """An SDK content block as a plain dict without null fields (to replay in history)."""
    if isinstance(block, dict):
        return {k: v for k, v in block.items() if v is not None}
    fn = getattr(block, "to_dict", None)
    if callable(fn):
        try:
            return fn(exclude_none=True)
        except TypeError:
            pass
    return {k: v for k, v in vars(block).items() if v is not None and not k.startswith("_")}


_lock = threading.Lock()
_gateway: Gateway | None = None


def get_gateway() -> Gateway:
    global _gateway
    with _lock:
        if _gateway is None:
            _gateway = Gateway(load_config())
        return _gateway


def set_gateway(gw: Gateway | None) -> None:
    global _gateway
    with _lock:
        _gateway = gw
