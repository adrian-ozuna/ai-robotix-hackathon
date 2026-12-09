from reviewer.llm.cache import ResponseCache


def test_key_is_canonical_and_sensitive():
    a = ResponseCache.key({"model": "m", "system": "s", "messages": [1, 2]})
    assert a == ResponseCache.key({"messages": [1, 2], "system": "s", "model": "m"})
    assert a != ResponseCache.key({"model": "m", "system": "s!", "messages": [1, 2]})
    assert len(a) == 64


def test_put_get_and_corrupt(tmp_path):
    cache = ResponseCache(tmp_path)
    key = ResponseCache.key({"x": 1})
    assert cache.get(key) is None
    cache.put(key, {"output": {"value": 1}, "model": "m"})
    assert cache.get(key)["output"] == {"value": 1}
    (tmp_path / key[:2] / f"{key}.json").write_text("{not json")
    assert cache.get(key) is None
