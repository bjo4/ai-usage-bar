"""Is an agy running? Every agy shares one login, so switching accounts is refused while one runs.
A bare `agy usage` is different: it is a query that ends by itself within seconds (the menu bar app runs one
every few minutes, and so does the recorder after an agy session). Meeting one must not make `agy-as` fail."""
import time
import types

import pytest

from ai_usage_bar import agy


class FakePs:
    """Stands in for subprocess.run inside ai_usage_bar.agy: answers the two `ps` calls from a process table.
    table() returns [(pid, executable, command line)] and may change from call to call."""

    def __init__(self, monkeypatch, table):
        self.table = table
        monkeypatch.setattr(agy.subprocess, "run", self.run)

    def run(self, cmd, **kw):
        rows = self.table()
        if cmd == ["ps", "-axo", "pid=,comm="]:
            out = "".join(f"{pid:>5} {exe}\n" for pid, exe, _ in rows)
        else:
            assert cmd[:4] == ["ps", "-o", "pid=,args=", "-p"], cmd
            wanted = cmd[4].split(",")
            out = "".join(f"{pid:>5} {args}\n" for pid, _, args in rows if str(pid) in wanted)
        return types.SimpleNamespace(stdout=out, returncode=0)


OTHERS = [(1, "/sbin/launchd", "/sbin/launchd"), (50, "/usr/bin/agypsy", "agypsy usage"),
          (51, "/opt/tools/agy-helper", "/opt/tools/agy-helper"), (52, "/bin/zsh", "zsh -c agy usage")]
SESSION = (101, "/opt/homebrew/bin/agy", "agy -c")
QUERY = (202, "agy", "agy usage")


@pytest.mark.parametrize("args, expected", [
    ("agy usage", True),
    ("/opt/homebrew/bin/agy usage", True),
    ("/Users/some one/bin/agy usage", True),        # a space in the path
    ("agy  usage", True),
    ("agy", False),                                 # an interactive session
    ("agy -c", False),
    ("agy -i usage", False),                        # a prompt that happens to be the word usage
    ("agy usage --json", False),
    ("agy login", False),
    ("node usage", False),
    ("usage", False),
    ("", False),
])
def test_what_counts_as_a_usage_query(args, expected):
    assert agy._is_query(args) is expected


def test_nothing_called_agy(monkeypatch):
    FakePs(monkeypatch, lambda: OTHERS)
    t = time.time()
    assert agy.agy_running() == []
    assert time.time() - t < 2


def test_a_session_is_reported_at_once(monkeypatch):
    FakePs(monkeypatch, lambda: OTHERS + [SESSION])
    t = time.time()
    assert agy.agy_running() == ["101"]
    assert time.time() - t < 2, "an agy that is in use must not be waited for (waiting would take 5 s)"


def test_a_session_next_to_a_query_is_reported_at_once(monkeypatch):
    FakePs(monkeypatch, lambda: [QUERY, SESSION])
    t = time.time()
    assert sorted(agy.agy_running()) == ["101", "202"]
    assert time.time() - t < 2


def test_a_usage_query_is_waited_for(monkeypatch):
    """`agy usage` is running right now (the app's periodic query) and ends half a second later."""
    start = time.time()
    FakePs(monkeypatch, lambda: OTHERS + ([QUERY] if time.time() - start < 0.5 else []))
    assert agy.agy_running() == []
    assert 0.4 < time.time() - start < 3


def test_a_query_that_does_not_end_counts_as_running(monkeypatch):
    FakePs(monkeypatch, lambda: [QUERY])
    t = time.time()
    assert agy.agy_running(wait=0.6) == ["202"]
    assert 0.5 < time.time() - t < 3


def test_a_session_that_starts_while_waiting_is_reported(monkeypatch):
    start = time.time()
    FakePs(monkeypatch, lambda: [QUERY] + ([SESSION] if time.time() - start > 0.3 else []))
    assert sorted(agy.agy_running()) == ["101", "202"]
    assert time.time() - start < 2


def test_a_process_that_ends_between_the_two_ps_calls_is_not_reported(monkeypatch):
    calls = []

    def table():
        calls.append(1)
        return [SESSION] if len(calls) == 1 else []     # there for the first ps, gone for the second
    FakePs(monkeypatch, table)
    assert agy.agy_running() == []


def test_a_path_with_spaces(monkeypatch):
    FakePs(monkeypatch, lambda: [(7, "/Users/some one/bin/agy", "/Users/some one/bin/agy -c")])
    assert agy.agy_running() == ["7"]
