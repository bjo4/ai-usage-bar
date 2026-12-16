"""`ai-usage pick` / `ai-auto`: every account of every tool is ranked together."""
import time

import pytest

from ai_usage_bar import agy, cli
from conftest import write_config

NOW = time.time()


def win(pct, hours):
    return {"pct": pct, "resetsAt": NOW + hours * 3600}


def acct(name, h5=None, d7=None, current=False, error=None, note=None, groups=None):
    g = groups if groups is not None else [(None, {k: v for k, v in (("h5", h5), ("d7", d7)) if v})]
    return {"name": name, "current": current, "plan": None, "error": error, "note": note, "groups": g}


CL = {"accounts": [acct("personal", win(10, 4), win(50, 100)),           # 1 × 50/100 = 0.50
                   acct("work", win(10, 4), win(20, 80))]}               # 5 × 80/80  = 5.00 (weight 5)
CX = {"accounts": [acct("personal", win(0, 5), win(40, 30)),             # 60/30 = 2.00
                   acct("work", win(0, 5), win(99, 50))]}                # weekly 1% left: unusable
AG = {"accounts": [acct("personal", current=True, groups=[("Gemini", {"h5": win(0, 5), "d7": win(10, 60)}),     # 1.50
                                                          ("Claude·GPT", {"d7": win(0, 10)})]),                 # 10.00
                   acct("work", groups=[("Gemini", {"h5": win(0, 5), "d7": win(20, 20)}),                       # 4.00
                                        ("Claude·GPT", {"d7": win(50, 100)})])]}                                # 0.50
ALL = {"claude": CL, "codex": CX, "agy": AG}
W = {"claude": {"weights": {"work": 5}}}


@pytest.fixture
def run(monkeypatch, capsys):
    """run(tools, args, cfg, on_path, agy_pids, env) -> (stdout, stderr, exit code, what fetch was asked for)."""
    def go(tools, args=(), cfg=None, on_path=("claude", "codex", "agy"), agy_pids=(), env=None):
        write_config(cfg or {})
        seen = {}

        def fake_fetch(fresh=False, only=None, claude_ttl=None):
            seen.update(fresh=fresh, only=only, claude_ttl=claude_ttl)
            return {"at": int(NOW), "tools": {t: v for t, v in tools.items() if only is None or t in only}}

        monkeypatch.setattr(cli, "fetch", fake_fetch)
        monkeypatch.setattr(time, "time", lambda: NOW)       # the scores below are exact only at this moment
        monkeypatch.setattr(cli, "launchable", lambda t: t in on_path)
        monkeypatch.setattr(agy, "agy_running", lambda: list(agy_pids))
        monkeypatch.delenv("AGY_FAMILY", raising=False)
        for k, v in (env or {}).items():
            monkeypatch.setenv(k, v)
        code = 0
        try:
            cli.pick(list(args))
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
            if isinstance(e.code, str):
                print(e.code, file=__import__("sys").stderr)
        out = capsys.readouterr()
        return out.out.strip(), out.err, code, seen
    return go


def test_highest_score_wins_across_tools(run):
    o, e, c, seen = run(ALL, cfg=W)
    assert (o, c) == ("claude work", 0)
    lines = [l for l in e.splitlines() if l.strip()]
    assert [l.split()[0] for l in lines] == ["5.00", "4.00", "2.00", "1.50", "0.50", "✗"]
    assert "Claude Code" in lines[0] and "work" in lines[0]
    assert "週額度剩 1%" in lines[-1] and "Codex" in lines[-1]
    assert seen == {"fresh": False, "only": ["claude", "codex", "agy"], "claude_ttl": 120}


def test_choose_returns_the_pair(run, monkeypatch):
    run(ALL, cfg=W)
    assert cli.choose([]) == ("claude", "work")


def test_fresh_is_passed_down(run):
    o, _, _, seen = run(ALL, args=["--fresh"], cfg=W)
    assert seen["fresh"] is True and o == "claude work"


def test_without_plan_weights(run):
    assert run(ALL)[0] == "agy work"


def test_tool_weight(run):
    o, e, _, _ = run(ALL, cfg={**W, "auto": {"weights": {"codex": 3}}})
    assert o == "codex personal" and "Codex ×3" in e and "6.00" in e
    assert [l for l in e.splitlines() if "✗" in l and "Codex" in l and "×3" not in l], "unusable stays unusable"


def test_fractional_tool_weight(run):
    o, e, _, _ = run(ALL, cfg={**W, "auto": {"weights": {"claude": 0.1}}})
    assert o == "agy work" and "Claude Code ×0.1" in e


@pytest.mark.parametrize("bad", ["x", -2, True, None, [1]])
def test_bad_tool_weight_counts_as_one(run, bad):
    o, e, _, _ = run(ALL, cfg={**W, "auto": {"weights": {"codex": bad}}})
    assert o == "claude work" and "Codex ×" not in e


def test_auto_weights_not_a_table(run):
    assert run(ALL, cfg={**W, "auto": {"weights": ["claude"]}})[0] == "claude work"


def test_auto_tools_limits_the_tools(run):
    o, e, _, seen = run(ALL, cfg={**W, "auto": {"tools": ["codex", "agy"]}})
    assert o == "agy work" and seen["only"] == ["codex", "agy"] and "Claude Code" not in e


def test_ties_follow_tool_then_account_order(run):
    tie = {"claude": {"accounts": [acct("a", None, win(50, 50)), acct("b", None, win(50, 50))]},
           "codex": {"accounts": [acct("x", None, win(50, 50))]}}
    assert run(tie)[0] == "claude a"
    assert run(tie, cfg={"auto": {"tools": ["codex", "claude"]}})[0] == "codex x"


def test_unknown_and_repeated_tools(run):
    o, e, _, _ = run(ALL, cfg={**W, "auto": {"tools": ["claude", "gemini", "codex", "claude"]}})
    assert o == "claude work" and "不認得的工具：gemini" in e
    assert len([l for l in e.splitlines() if "Claude Code" in l]) == 2


def test_auto_tools_must_be_a_list(run):
    o, e, c, _ = run(ALL, cfg={"auto": {"tools": "claude"}})
    assert (o, c) == ("", 1) and "要是陣列" in e


def test_auto_not_a_table(run):
    """A config with "auto": "x" used to end in a traceback."""
    assert run(ALL, cfg={**W, "auto": "x"})[0] == "claude work"


def test_tools_option(run):
    o, e, _, seen = run(ALL, args=["--tools", "claude,codex"])
    assert o == "codex personal" and seen["only"] == ["claude", "codex"] and "Antigravity" not in e
    o, _, _, seen = run(ALL, args=["--tools", "claude,codex"], cfg={"auto": {"tools": ["agy", "codex"]}})
    assert o == "codex personal" and seen["only"] == ["codex"]
    o, e, c, _ = run(ALL, args=["--tools", "claude"], cfg={"auto": {"tools": ["agy"]}})
    assert (o, c) == ("", 1) and "沒有可以開的工具" in e
    o, e, c, _ = run(ALL, args=["--tools"])
    assert (o, c) == ("", 1) and "用法" in e


def test_tools_that_are_not_installed(run):
    o, _, _, seen = run(ALL, cfg=W, on_path=("codex", "agy"))
    assert o == "agy work" and seen["only"] == ["codex", "agy"]
    o, e, c, _ = run(ALL, on_path=())
    assert (o, c) == ("", 1) and "找不到指令：claude、codex、agy" in e


def test_nothing_usable(run):
    dead = {"claude": {"accounts": [acct("personal", win(95, 3), win(50, 50)), acct("work", None, win(99, 9))]},
            "codex": {"accounts": [acct("personal", error="HTTP 401")]}}
    o, e, c, _ = run(dead, on_path=("claude", "codex"))
    assert (o, c) == ("", 1) and "沒有可用的帳號" in e and e.count("✗") == 3
    assert "5h 剩 5%" in e and "週額度剩 1%" in e and "HTTP 401" in e
    o, e, c, _ = run({"claude": {"accounts": []}, "codex": {"accounts": []}})
    assert (o, c) == ("", 1) and "沒有可用的帳號" in e


def test_a_tool_that_could_not_be_queried(run):
    o, e, _, _ = run({"claude": {"accounts": [], "error": "查詢失敗"}, "codex": CX})
    assert o == "codex personal" and "查詢失敗" in e


def test_warning_status_excludes_the_account(run):
    accounts = [acct("a", None, win(0, 10), note="⚠ limit_reached，3m前"), acct("b", None, win(90, 100), note="12m前")]
    o, e, _, _ = run({"claude": {"accounts": accounts}})
    assert o == "claude b" and "limit_reached" in e


def test_agy_running_locks_the_other_accounts(run):
    """agy keeps one login for every window, so the account cannot change while agy runs."""
    o, e, _, _ = run({"agy": AG, "codex": CX}, agy_pids=["123"])
    assert o == "codex personal" and "不能換帳號" in e and "1.50" in e and "4.00" not in e
    assert run({"agy": AG}, agy_pids=["123"])[0] == "agy personal"


def test_agy_family(run):
    o, e, _, _ = run({"agy": AG, "codex": CX}, env={"AGY_FAMILY": "claude"})
    assert o == "agy personal" and "10.00" in e


def test_agy_account_without_a_record(run):
    norec = {"agy": {"accounts": [acct("new", groups=[("Gemini", {}), ("Claude·GPT", {})])]}, "codex": CX}
    o, e, _, _ = run(norec)
    assert o == "codex personal" and "沒有用量資料" in e


def test_best_ignores_accounts_without_data_for_agy(monkeypatch):
    monkeypatch.setattr(cli, "config", lambda tool: {"default": "personal", "order": [], "weights": {}})
    accounts = [acct("new", groups=[("Gemini", {}), ("Claude·GPT", {})]),
                acct("old", groups=[("Gemini", {"d7": win(50, 100)}), ("Claude·GPT", {})])]
    assert cli.best("agy", accounts, NOW) == "old"
    assert cli.best("agy", accounts[:1], NOW) is None
    assert cli.best("claude", [], NOW) is None


def test_launchable(monkeypatch, tmp_path):
    exe = tmp_path / "claude"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert cli.launchable("claude") and not cli.launchable("codex")
    (tmp_path / "agy").write_text("#!/bin/sh\n")
    (tmp_path / "agy").chmod(0o755)
    assert cli.launchable("agy") == cli.IS_MAC, "switching agy accounts needs the macOS Keychain"
