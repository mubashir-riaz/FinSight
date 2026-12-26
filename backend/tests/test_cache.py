import json

from app.data.cache import JsonFileCache


def test_cache_roundtrip(tmp_path):
    cache = JsonFileCache(tmp_path, ttl_seconds=60)
    key = JsonFileCache.make_key("FMP", "profile", {"symbol": "TSTC"})
    assert cache.get(key) is None
    cache.set(key, [{"symbol": "TSTC"}])
    assert cache.get(key) == [{"symbol": "TSTC"}]


def test_cache_entry_expires(tmp_path):
    now = [1_000.0]
    cache = JsonFileCache(tmp_path, ttl_seconds=60, clock=lambda: now[0])
    cache.set("k", [1])
    now[0] += 61
    assert cache.get("k") is None


def test_cache_ignores_corrupt_file(tmp_path):
    cache = JsonFileCache(tmp_path, ttl_seconds=60)
    (tmp_path / "k.json").write_text("{not json", encoding="utf-8")
    assert cache.get("k") is None
    (tmp_path / "k.json").write_text(json.dumps({"data": [1]}), encoding="utf-8")
    assert cache.get("k") is None  # missing stored_at


def test_cache_key_is_stable_and_order_independent():
    a = JsonFileCache.make_key("FMP", "income-statement", {"symbol": "X", "limit": 5})
    b = JsonFileCache.make_key("FMP", "income-statement", {"limit": 5, "symbol": "X"})
    c = JsonFileCache.make_key("FMP", "income-statement", {"symbol": "Y", "limit": 5})
    assert a == b
    assert a != c
