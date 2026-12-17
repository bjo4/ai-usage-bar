"""The Claude usage cache and its two locks.

- data lock: held only while the cache file is read or written. The Claude Code status line takes it on every
  refresh, so it must never be held across a network request.
- query lock (one per account): held during the request, so only one process asks about an account at a time
  and the others reuse what it stored.
The menu bar app (ClaudeFetch in Fetch.swift) follows the same protocol on the same files."""
import json, os, threading, time

import pytest

from ai_usage_bar import claude, cli, common

RESULT = {"h5": {"pct": 10.0, "resetsAt": 2000000000}, "d7": {"pct": 20.0, "resetsAt": 2000300000}}


class Probe:
    """Stands in for the network query: counts calls, can be slow, can fail."""
    def __init__(self, monkeypatch, delay=0.0, result=None):
        self.calls, self.delay, self.result = [], delay, result or RESULT
        self.lock = threading.Lock()
        monkeypatch.setattr(claude, "probe", self)
        monkeypatch.setattr(claude, "personal", lambda: self("<native>"))

    def __call__(self, name):
        with self.lock:
            self.calls.append(name)
        time.sleep(self.delay)
        return dict(self.result)


def stored():
    return json.load(open(claude.CACHE))


def put(name, age=0, **extra):
    os.makedirs(os.path.dirname(claude.CACHE), exist_ok=True)
    cache = stored() if os.path.exists(claude.CACHE) else {}
    cache[name] = {"at": time.time() - age, "r": RESULT, **extra}
    json.dump(cache, open(claude.CACHE, "w"))


def test_fresh_entry_is_used_without_a_query(monkeypatch):
    probe = Probe(monkeypatch)
    put("work", age=30)
    r, at = claude.cached("work", 600)
    assert r == RESULT and at is not None and probe.calls == []


def test_stale_entry_is_refreshed_and_stored(monkeypatch):
    probe = Probe(monkeypatch)
    put("work", age=700)
    r, at = claude.cached("work", 600)
    assert r == RESULT and at is None and probe.calls == ["work"]
    assert time.time() - stored()["work"]["at"] < 5
    assert [(x["tool"], x["account"], x["h5"], x["d7"]) for x in common.read_log()] == [("claude", "work", 10.0, 20.0)]


def test_native_login_uses_the_other_query(monkeypatch):
    probe = Probe(monkeypatch)
    claude.cached(claude.DEFAULT, 600)
    assert probe.calls == ["<native>"]


def test_ttl_zero_always_queries(monkeypatch):
    probe = Probe(monkeypatch)
    put("work", age=1)
    claude.cached("work", 0)
    assert probe.calls == ["work"]


def test_two_callers_one_query(monkeypatch):
    """The second caller waits for the first one's query and takes its result from the cache."""
    probe = Probe(monkeypatch, delay=0.4)
    out = []
    threads = [threading.Thread(target=lambda: out.append(claude.cached("work", 600))) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert probe.calls == ["work"]
    assert [r for r, _ in out] == [RESULT] * 4
    assert sum(at is None for _, at in out) == 1, "one caller queried, three read the cache"


def test_data_lock_is_free_while_a_query_runs(monkeypatch):
    """What the status line does (cli.record_live) must not wait for somebody else's network request."""
    Probe(monkeypatch, delay=1.5)
    worker = threading.Thread(target=lambda: claude.cached("work", 0))
    worker.start()
    time.sleep(0.3)                                   # the query is now in flight
    t = time.time()
    live = {"five_hour": {"used_percentage": 55, "resets_at": 2000000000}}
    assert cli.record_live("personal", live) == {"h5": {"pct": 55.0, "resetsAt": 2000000000}, "no5h": False}
    waited = time.time() - t
    worker.join()
    assert waited < 0.8, f"the data lock was held during the query ({waited:.2f}s)"
    assert set(stored()) == {"personal", "work"}, "neither write was lost"


def test_accounts_are_queried_in_parallel(monkeypatch):
    probe = Probe(monkeypatch, delay=0.5)
    t = time.time()
    rows = claude.collect(["a", "b", "c"], "b", 600)
    assert time.time() - t < 1.2, "three 0.5 s queries one after another would take 1.5 s"
    assert sorted(probe.calls) == ["a", "b", "c"]
    assert [(r["name"], r["current"]) for r in rows] == [("a", False), ("b", True), ("c", False)]
    assert set(stored()) == {"a", "b", "c"}, "parallel writers do not overwrite each other"


def test_rate_limited_falls_back_to_the_last_result(monkeypatch):
    probe = Probe(monkeypatch, result={"error": "HTTP 429"})
    put("work", age=700)
    r, at = claude.cached("work", 600)
    assert r == dict(RESULT, stale="429") and at is not None, "the last numbers, marked with the reason"
    assert stored()["work"]["backoff_until"] > time.time() + 800
    assert stored()["work"]["r"] == RESULT, "the mark is not written into the cache"
    claude.cached("work", 600)
    assert probe.calls == ["work"], "no second request during the back-off"


def test_rate_limited_with_nothing_stored(monkeypatch):
    probe = Probe(monkeypatch, result={"error": "HTTP 429"})
    r, at = claude.cached("work", 600)
    assert r == {"error": "HTTP 429"} and at is None
    r, at = claude.cached("work", 600)
    assert "429" in r["error"] and probe.calls == ["work"]


def test_other_errors_are_not_stored(monkeypatch):
    probe = Probe(monkeypatch, result={"error": "HTTP 500"})
    put("work", age=700)
    r, at = claude.cached("work", 600)
    assert r == {"error": "HTTP 500"} and at is None
    assert "backoff_until" not in stored()["work"]
    claude.cached("work", 600)
    assert probe.calls == ["work", "work"], "the next call tries again"


def test_broken_cache_file_is_replaced(monkeypatch):
    Probe(monkeypatch)
    os.makedirs(os.path.dirname(claude.CACHE))
    open(claude.CACHE, "w").write("{ not json")
    assert claude.cached("work", 600)[0] == RESULT
    assert stored()["work"]["r"] == RESULT


@pytest.mark.parametrize("name, expected", [("work", "claude-query-work.lock"), ("a/b", "claude-query-a_b.lock")])
def test_query_lock_path(name, expected):
    assert os.path.basename(claude.query_lock(name)) == expected
    assert os.path.dirname(claude.query_lock(name)) == os.path.dirname(claude.CACHE)


def test_no_temporary_files_left(monkeypatch):
    Probe(monkeypatch)
    claude.collect(["a", "b"], "", 600)
    assert not [f for f in os.listdir(os.path.dirname(claude.CACHE)) if f.endswith(".tmp")]
