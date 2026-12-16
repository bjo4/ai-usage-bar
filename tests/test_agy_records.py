"""The record of an Antigravity account (~/.gemini/agy-accounts/<name>.json) is written by two programs,
the commands and the menu bar app, and read by both. The commands reuse a record that is less than two
minutes old, so they must cope with whatever the app wrote: up to 1.5 the app left "resetsAt" out when a
window had no reset time. (tests/e2e/app.sh checks the same thing with the real app.)"""
import json, os, time

import pytest

from ai_usage_bar import agy, cli

NOW = int(time.time())
WEEK_RESET = NOW + 72000                     # in 20 hours


def write_record(name, usage, at=NOW, **extra):
    os.makedirs(agy.CACHE_DIR, exist_ok=True)
    with open(f"{agy.CACHE_DIR}/{name}.json", "w") as f:
        json.dump({"name": name, "email": f"{name}@example.com", "at": at, "usage": usage, **extra}, f)


@pytest.fixture
def accounts(monkeypatch):
    """Two saved accounts, work signed in, without touching a Keychain. `asked` counts `agy usage` runs."""
    asked = []
    monkeypatch.setattr(agy, "saved", lambda: {"personal": "personal@example.com", "work": "work@example.com"})
    monkeypatch.setattr(agy, "current", lambda accounts=None: ("work", "work@example.com"))
    monkeypatch.setattr(agy, "record", lambda name=None, email=None: asked.append(name))
    return asked


OLD_APP = {"gemini": {"5h": {"left": 100}, "7d": {"left": 70, "resetsAt": WEEK_RESET}}}       # app ≤ 1.5
NEW = {"gemini": {"5h": {"left": 100.0, "resetsAt": None}, "7d": {"left": 70.0, "resetsAt": WEEK_RESET}}}


def test_a_missing_reset_time_is_read_as_none():
    assert agy.clean_usage(OLD_APP) == NEW
    assert agy.clean_usage(NEW) == NEW


@pytest.mark.parametrize("usage, expected", [
    ({"gemini": {"5h": None, "7d": {"left": 70}}}, {"gemini": {"7d": {"left": 70.0, "resetsAt": None}}}),
    ({"gemini": {"5h": {"resetsAt": 5}, "7d": {"left": "70"}}}, {}),                 # no usable "left"
    ({"gemini": {"7d": {"left": True}}}, {}),
    ({"gemini": {"7d": {"left": 70, "resetsAt": "soon"}}}, {"gemini": {"7d": {"left": 70.0, "resetsAt": None}}}),
    ({"gemini": "broken", "claude": {"7d": {"left": 1}}}, {"claude": {"7d": {"left": 1.0, "resetsAt": None}}}),
    ([], {}), (None, {}), ("text", {}),
])
def test_windows_that_make_no_sense_are_dropped(usage, expected):
    assert agy.clean_usage(usage) == expected


def test_a_fresh_record_from_an_older_app_is_used_without_asking_agy(accounts):
    """This used to raise KeyError('resetsAt') and the whole Antigravity section said "query failed"."""
    write_record("work", OLD_APP)
    rows = {r["name"]: r for r in agy.usage_rows()}
    assert accounts == [], "the record is two minutes fresh: agy must not be asked again"
    assert rows["work"]["live"] and rows["work"]["current"]
    assert rows["work"]["usage"] == NEW
    assert rows["personal"]["usage"] == {} and not rows["personal"]["live"]


def test_ai_usage_shows_it(accounts, monkeypatch):
    write_record("work", OLD_APP)
    monkeypatch.setattr(cli, "available", lambda tool: tool == "agy")
    tool = cli.fetch()["tools"]["agy"]
    assert not tool.get("error")
    work = next(a for a in tool["accounts"] if a["name"] == "work")
    gemini = dict(work["groups"])["Gemini"]
    assert gemini["d7"] == {"pct": 30.0, "resetsAt": WEEK_RESET}
    assert gemini["h5"] == {"pct": 0.0, "resetsAt": None}
    assert tool["best"] == "work"
    assert "30%" in cli.table({"tools": {"agy": tool}})


def test_agy_auto_scores_it(accounts):
    write_record("work", OLD_APP)
    rows, family = agy.pick_rows()
    scores = {name: score for name, score, _ in rows}
    assert family == "gemini"
    assert scores["work"] == pytest.approx(70 / 20, rel=0.01)       # 70% left ÷ 20 hours
    assert scores["personal"] is None


def test_a_window_past_its_reset_time_counts_as_full(accounts):
    write_record("personal", {"gemini": {"7d": {"left": 5, "resetsAt": NOW - 60}}}, at=NOW - 9000)
    write_record("work", NEW)
    rows = {r["name"]: r for r in agy.usage_rows()}
    assert rows["personal"]["usage"]["gemini"]["7d"] == {"left": 100.0, "resetsAt": None}


@pytest.mark.parametrize("content", ["", "not json", "[]", '{"usage": []}', '{"at": 5}'])
def test_an_unreadable_record_counts_as_no_record(accounts, content):
    os.makedirs(agy.CACHE_DIR, exist_ok=True)
    with open(f"{agy.CACHE_DIR}/personal.json", "w") as f:
        f.write(content)
    write_record("work", NEW)
    rows = {r["name"]: r for r in agy.usage_rows()}
    assert rows["personal"]["usage"] == {} and rows["personal"]["at"] is None


def test_a_record_with_a_strange_time_is_not_fresh(accounts):
    write_record("work", NEW, at="yesterday")
    agy.usage_rows()
    assert accounts == ["work"], "without a usable time the record cannot be trusted as fresh"


# ---- what `agy usage` prints ---------------------------------------------------------
def test_usage_output():
    text = ("Gemini Models\tFive Hour Limit\t100%\t\n"
            "Gemini Models\tWeekly Limit\t70%\t2026-12-18T01:02:03Z\n"
            "Claude and GPT models\tWeekly Limit\t12.5%\t2026-12-18T01:02:03+00:00\n")
    u = agy.parse_usage(text)
    assert u["gemini"]["5h"] == {"left": 100.0, "resetsAt": None}
    assert u["gemini"]["7d"]["left"] == 70.0 and u["gemini"]["7d"]["resetsAt"] == u["claude"]["7d"]["resetsAt"]
    assert u["claude"]["7d"]["left"] == 12.5


def test_lines_that_cannot_be_read_do_not_break_the_rest():
    text = ("A newer version of agy is available\n"
            "Gemini Models\tFive Hour Limit\tn/a%\t\n"                      # not a number: skipped
            "Gemini Models\tWeekly Limit\t70%\tnext Tuesday\n"                # odd time: no reset time
            "\t\t\n")
    assert agy.parse_usage(text) == {"gemini": {"7d": {"left": 70.0, "resetsAt": None}}}
    assert agy.parse_usage("") == {}


# ---- when a tool's query does fail, say why, and keep showing the others --------------
def test_a_failing_tool_says_why_and_the_others_still_show(monkeypatch):
    from ai_usage_bar import codex
    monkeypatch.setattr(cli, "available", lambda tool: tool in ("codex", "agy"))
    monkeypatch.setattr(agy, "report", lambda fresh=False: {"at": NOW, "accounts": []})

    def broken():
        raise KeyError("resetsAt")
    monkeypatch.setattr(codex, "report", broken)
    tools = cli.fetch()["tools"]
    assert tools["codex"]["error"] == "查詢失敗（KeyError: 'resetsAt'）"
    assert tools["codex"]["accounts"] == [] and not tools["agy"].get("error")
