import logging

import pytest

from reviewer.llm import cost as cost_mod
from reviewer.llm.cost import cost_usd


def test_opus_55_input_output():
    assert cost_usd("claude-opus-5-5", 1_000_000, 1_000_000) == pytest.approx(24.0)


def test_cache_rates():
    assert cost_usd("claude-opus-5-5", 0, 0, cache_read_tokens=1_000_000) == pytest.approx(0.20)
    assert cost_usd("claude-opus-5-5", 0, 0, cache_write_tokens=1_000_000) == pytest.approx(5.0)


def test_haiku_long_prompt_tier_counts_cache_tokens():
    assert cost_usd("claude-haiku-5-5", 100_000, 0) == pytest.approx(0.01)
    assert cost_usd("claude-haiku-5-5", 100_001, 0) == pytest.approx(100_001 * 0.50 / 1e6)
    # 60K input + 50K cache read = 110K prompt -> high tier for both
    assert cost_usd("claude-haiku-5-5", 60_000, 0, cache_read_tokens=50_000) == pytest.approx(
        (60_000 * 0.50 + 50_000 * 0.05) / 1e6)


def test_dated_model_id():
    assert cost_usd("claude-opus-5-5-20260101", 1_000_000, 0) == pytest.approx(4.0)


def test_unknown_model_warns_once(caplog, monkeypatch):
    monkeypatch.setattr(cost_mod, "_warned", set())
    with caplog.at_level(logging.WARNING):
        assert cost_usd("mystery-model", 10, 10) == 0.0
        assert cost_usd("mystery-model", 10, 10) == 0.0
    assert caplog.text.count("no price for mystery-model") == 1
