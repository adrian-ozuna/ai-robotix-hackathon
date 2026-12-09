import threading
import time
from types import SimpleNamespace

import anthropic
import httpx2 as httpx
import pytest
from pydantic import BaseModel

from reviewer.config import Config
from reviewer.llm.cache import ResponseCache
from reviewer.llm.cost import cost_usd
from reviewer.llm import gateway as gw_mod
from reviewer.llm.gateway import Gateway, LlmError, get_gateway, set_gateway
from reviewer.report import UsageMeter


class Answer(BaseModel):
    value: int


def make_response(text='{"value": 7}', stop="end_turn", model="m", category=None,
                  content=None, iterations=None):
    if content is None:
        content = [SimpleNamespace(type="thinking", thinking="")]
        if text is not None:
            content.append(SimpleNamespace(type="text", text=text))
    return SimpleNamespace(
        model=model, stop_reason=stop, content=content,
        stop_details=SimpleNamespace(category=category) if stop == "refusal" else None,
        usage=SimpleNamespace(input_tokens=100, output_tokens=20, iterations=iterations,
                              cache_read_input_tokens=None, cache_creation_input_tokens=5),
    )


def refusal(model="fast-m", category="bio"):
    return make_response(text=None, stop="refusal", model=model, category=category)


class FakeStream:
    def __init__(self, response):
        self.response = response

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.response


class FakeClient:
    """Returns the given responses in order (the last one repeats); exceptions are raised."""

    def __init__(self, *responses, error=None):
        self.requests = []
        self.responses = list(responses) or [error]
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.requests.append(kwargs)
        item = self.responses[min(len(self.requests), len(self.responses)) - 1]
        if isinstance(item, Exception):
            raise item
        return FakeStream(item)


CFG = Config(fast_model="fast-m", review_model="strong-m", fast_effort="low",
             review_effort="high", fallback_model="fb-m", llm_cache=False)


def call(client, cfg=CFG, **kw):
    args = dict(stage="understand", tier="fast", system="sys", prompt="hello", output=Answer)
    args.update(kw)
    return Gateway(cfg, client=client).call(**args)


@pytest.mark.parametrize("tier,model,effort", [("fast", "fast-m", "low"), ("strong", "strong-m", "high")])
def test_routing_and_request_shape(tier, model, effort):
    client = FakeClient(make_response())
    call(client, tier=tier)
    req = client.requests[0]
    assert req["model"] == model
    assert req["output_config"]["effort"] == effort
    fmt = req["output_config"]["format"]
    assert fmt["type"] == "json_schema" and "value" in fmt["schema"]["properties"]
    assert req["system"] == "sys"
    assert req["messages"] == [{"role": "user", "content": "hello"}]
    assert not {"thinking", "temperature", "tool_choice"} & set(req)


def test_explicit_effort_overrides_tier():
    client = FakeClient(make_response())
    call(client, effort="max")
    assert client.requests[0]["output_config"]["effort"] == "max"


def test_good_response_parsed_and_recorded():
    meter = UsageMeter()
    r = call(FakeClient(make_response(model="claude-haiku-5-5")), meter=meter)
    assert r.output == Answer(value=7) and not r.refused
    (c,) = r.calls
    assert c.input_tokens == 100 and c.cache_write_tokens == 5 and c.cache_read_tokens == 0
    assert r.fallback is None
    t = meter.totals()
    assert t.calls == 1 and t.output_tokens == 20 and t.models == ["claude-haiku-5-5"]
    assert meter.by_stage()["understand"].calls == 1


def test_first_attempt_asks_for_server_fallbacks():
    client = FakeClient(make_response())
    call(client)
    assert client.requests[0]["betas"] == [gw_mod.FALLBACK_BETA]
    assert client.requests[0]["fallbacks"] == "default"
    client = FakeClient(make_response())
    call(client, cfg=Config(server_fallbacks=False, llm_cache=False))
    assert "fallbacks" not in client.requests[0] and "betas" not in client.requests[0]


def test_refusal_then_client_retry_succeeds():
    meter = UsageMeter()
    client = FakeClient(refusal(), make_response(model="fb-m"))
    r = call(client, meter=meter)
    assert [q["model"] for q in client.requests] == ["fast-m", "fb-m"]
    assert "fallbacks" not in client.requests[1] and "betas" not in client.requests[1]
    assert client.requests[1]["output_config"] == client.requests[0]["output_config"]
    assert r.output == Answer(value=7) and not r.refused and r.fallback == "client"
    assert r.model == "fb-m" and len(r.calls) == 2
    t = meter.totals()
    assert t.calls == 2 and t.refusals == 1 and t.refusals_by == {"fast-m:bio": 1}


def test_refusal_everywhere_is_a_logged_result(caplog):
    meter = UsageMeter()
    r = call(FakeClient(refusal(), refusal(model="fb-m", category=None)), meter=meter)
    assert r.refused and r.output is None and r.fallback is None
    assert r.refusal_category == "bio"  # first non-null category wins
    assert meter.totals().refusals_by == {"fast-m:bio": 1, "fb-m:none": 1}
    assert "refused after fallbacks" in caplog.text


def test_retry_error_returns_first_refusal():
    err = anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))
    r = call(FakeClient(refusal(), err))
    assert r.refused and r.refusal_category == "bio" and r.model == "fast-m"


@pytest.mark.parametrize("cfg,model", [(CFG, "fb-m"), (Config(fast_model="fast-m", fallback_model="fast-m", llm_cache=False), "fast-m")])
def test_no_retry_on_the_fallback_model_itself(cfg, model):
    client = FakeClient(refusal(model=model))
    r = call(client, cfg=cfg)
    assert r.refused and len(client.requests) == 1


def test_server_side_fallback_usage_and_marker():
    meter = UsageMeter()
    resp = make_response(
        model="claude-opus-5",
        content=[
            SimpleNamespace(type="fallback", trigger=SimpleNamespace(category="bio")),
            SimpleNamespace(type="text", text='{"value": 3}'),
        ],
        iterations=[
            SimpleNamespace(type="message", model="fast-m", input_tokens=50, output_tokens=0,
                            cache_read_input_tokens=0, cache_creation_input_tokens=0),
            SimpleNamespace(type="fallback_message", model="claude-opus-5", input_tokens=50,
                            output_tokens=9, cache_read_input_tokens=0, cache_creation_input_tokens=0),
        ],
    )
    r = call(FakeClient(resp), meter=meter)
    assert r.output == Answer(value=3) and r.fallback == "server"
    assert [(c.model, c.refused, c.refusal_category) for c in r.calls] == [
        ("fast-m", True, "bio"), ("claude-opus-5", False, None)]
    assert meter.totals().refusals_by == {"fast-m:bio": 1}


def test_calls_priced_at_their_own_model():
    meter = UsageMeter()
    resp = make_response(
        model="claude-opus-5",
        iterations=[
            SimpleNamespace(type="message", model="claude-haiku-5-5", input_tokens=50_000,
                            output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0),
            SimpleNamespace(type="fallback_message", model="claude-opus-5", input_tokens=50_000,
                            output_tokens=1_000, cache_read_input_tokens=0, cache_creation_input_tokens=0),
        ],
    )
    r = call(FakeClient(resp), meter=meter)
    expected = [cost_usd("claude-haiku-5-5", 50_000, 0), cost_usd("claude-opus-5", 50_000, 1_000)]
    assert [c.cost_usd for c in r.calls] == pytest.approx(expected)
    assert meter.totals().cost_usd == pytest.approx(sum(expected))


def test_limiter_caps_requests_in_flight():
    lock, state = threading.Lock(), {"now": 0, "max": 0}

    class SlowStream(FakeStream):
        def get_final_message(self):
            with lock:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
            time.sleep(0.05)
            with lock:
                state["now"] -= 1
            return self.response

    client = FakeClient(make_response())
    client.beta.messages.stream = lambda **kw: SlowStream(make_response())
    gw = Gateway(Config(llm_concurrency=2, llm_cache=False), client=client)
    threads = [threading.Thread(target=gw.call, kwargs=dict(
        stage="s", tier="fast", system="s", prompt="p", output=Answer)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert state["max"] == 2


def test_mid_stream_fallback_uses_text_after_block():
    resp = make_response(content=[
        SimpleNamespace(type="text", text='{"val'),
        SimpleNamespace(type="fallback", trigger=SimpleNamespace(category="bio")),
        SimpleNamespace(type="text", text='{"value": 5}'),
    ])
    assert call(FakeClient(resp)).output == Answer(value=5)


@pytest.mark.parametrize("resp", [
    make_response(text='{"value": ', stop="max_tokens"),
    make_response(text='{"value": "x"}'),
    make_response(text=None),
])
def test_unusable_output_raises(resp):
    meter = UsageMeter()
    with pytest.raises(LlmError):
        call(FakeClient(resp), meter=meter)
    assert meter.totals().calls == 1  # usage still recorded; no retry for non-refusals  # usage still recorded


def test_api_error_wrapped():
    err = anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))
    with pytest.raises(LlmError) as exc:
        call(FakeClient(error=err))
    assert exc.value.__cause__ is err


def test_missing_credential_is_llm_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("HOME", "/nonexistent")
    with pytest.raises(LlmError, match="credential"):
        Gateway(CFG).call(stage="s", tier="fast", system="s", prompt="p", output=Answer)


def test_shared_gateway(monkeypatch):
    monkeypatch.setattr(gw_mod, "load_config", lambda: CFG)
    set_gateway(None)
    try:
        g = get_gateway()
        assert g is get_gateway() and g.config is CFG
        set_gateway(None)
        assert get_gateway() is not g
    finally:
        set_gateway(None)


def test_local_cache_hit_makes_no_request(tmp_path):
    client = FakeClient(make_response(model="fast-m"))
    gw = Gateway(CFG, client=client, cache=ResponseCache(tmp_path))
    meter = UsageMeter()
    args = dict(stage="understand", tier="fast", system="sys", prompt="hello", output=Answer, meter=meter)
    first = gw.call(**args)
    second = gw.call(**args)
    assert len(client.requests) == 1
    assert second.output == first.output and second.model == "fast-m"
    assert second.calls[0].cached_locally and second.calls[0].cost_usd == 0
    t = meter.totals()
    assert t.calls == 1 and t.local_cache_hits == 1
    gw.call(**{**args, "prompt": "other"})
    gw.call(**{**args, "tier": "strong"})
    assert len(client.requests) == 3


def test_refusal_not_cached(tmp_path):
    client = FakeClient(refusal())
    gw = Gateway(CFG, client=client, cache=ResponseCache(tmp_path))
    for _ in range(2):
        assert gw.call(stage="s", tier="fast", system="s", prompt="p", output=Answer).refused
    assert len(client.requests) == 4  # first attempt + retry, twice
    assert not any(tmp_path.rglob("*.json"))


def test_context_block(tmp_path):
    client = FakeClient(make_response())
    call(client, context="PAPER", prompt="TASK")
    content = client.requests[0]["messages"][0]["content"]
    assert content == [{"type": "text", "text": "PAPER", "cache_control": {"type": "ephemeral"}},
                       {"type": "text", "text": "TASK"}]
    client = FakeClient(make_response())
    call(client, cfg=Config(prompt_cache=False, llm_cache=False), context="PAPER", prompt="TASK")
    assert "cache_control" not in client.requests[0]["messages"][0]["content"][0]


def test_llm_cache_off_writes_nothing(tmp_path):
    gw = Gateway(Config(llm_cache=False, cache_dir=tmp_path), client=FakeClient(make_response()))
    assert gw.cache is None
    gw.call(stage="s", tier="fast", system="s", prompt="p", output=Answer)
    assert not any(tmp_path.rglob("*"))
