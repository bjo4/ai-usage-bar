"""The three usage queries, against the fake curl. The important property: an access token is never put on
curl's command line (other users can read that with `ps`); it only travels over stdin."""
import json, os, time

import pytest

from ai_usage_bar import claude, codex, common
from conftest import HOME

CLAUDE_TOKEN = "sk-ant-oat01-NATIVE-SECRET"
PROBE_TOKEN = "sk-ant-oat01-WORK-SECRET"
CODEX_TOKEN = "codex-access-SECRET"


def no_token_in_argv(fake_curl, *tokens):
    argv = (fake_curl / "argv.log").read_text()
    stdin = (fake_curl / "stdin.log").read_text()
    for t in tokens:
        assert t not in argv, "token leaked onto the curl command line"
        assert t in stdin
    assert "Bearer" not in argv


def test_claude_native_usage(fake_curl, monkeypatch):
    monkeypatch.setattr(claude, "claude_native_login", lambda: (CLAUDE_TOKEN, None))
    (fake_curl / f"claude-{CLAUDE_TOKEN}.json").write_text(json.dumps({
        "five_hour": {"utilization": 24.0, "resets_at": "2030-01-01T00:00:00.123456+00:00"},
        "seven_day": {"utilization": 60, "resets_at": "2030-01-03T00:00:00Z"}}))
    assert claude.personal() == {"h5": {"pct": 24.0, "resetsAt": 1893456000},
                                 "d7": {"pct": 60.0, "resetsAt": 1893628800}}
    no_token_in_argv(fake_curl, CLAUDE_TOKEN)


def test_claude_native_window_not_started(fake_curl, monkeypatch):
    monkeypatch.setattr(claude, "claude_native_login", lambda: (CLAUDE_TOKEN, None))
    (fake_curl / f"claude-{CLAUDE_TOKEN}.json").write_text(json.dumps({
        "five_hour": None, "seven_day": {"utilization": 5, "resets_at": None}}))
    assert claude.personal() == {"d7": {"pct": 5.0, "resetsAt": None}}


def test_claude_native_errors(fake_curl, monkeypatch):
    monkeypatch.setattr(claude, "claude_native_login", lambda: (None, None))
    assert "找不到 Claude Code 登入" in claude.personal()["error"]
    assert not (fake_curl / "argv.log").exists(), "no login, no request"
    monkeypatch.setattr(claude, "claude_native_login", lambda: ("sk-ant-oat01-EXPIRED", None))
    assert claude.personal()["error"].startswith("HTTP 401")


def test_claude_probe(fake_curl, file_secrets):
    common.secret_set("claude-token-work", PROBE_TOKEN)
    (fake_curl / f"claude-{PROBE_TOKEN}.headers").write_text(
        "HTTP/2 200\r\n"
        "anthropic-ratelimit-unified-status: allowed\r\n"
        "anthropic-ratelimit-unified-5h-utilization: 0.41\r\n"
        "anthropic-ratelimit-unified-5h-reset: 1893456000\r\n"
        "anthropic-ratelimit-unified-7d-utilization: 0.37\r\n"
        "anthropic-ratelimit-unified-7d-reset: 1893628800\r\n\r\n")
    r = claude.probe("work")
    assert r["h5"] == {"pct": pytest.approx(41.0), "resetsAt": 1893456000}
    assert r["d7"] == {"pct": pytest.approx(37.0), "resetsAt": 1893628800}
    assert "status" not in r
    no_token_in_argv(fake_curl, PROBE_TOKEN)


def test_claude_probe_reports_a_limit(fake_curl, file_secrets):
    common.secret_set("claude-token-work", PROBE_TOKEN)
    (fake_curl / f"claude-{PROBE_TOKEN}.headers").write_text(
        "HTTP/2 429\nanthropic-ratelimit-unified-status: rejected\nanthropic-ratelimit-unified-7d-utilization: 1.0\n")
    assert claude.probe("work")["status"] == "rejected"


def test_claude_probe_errors(fake_curl, file_secrets):
    assert "claude-token-nobody" in claude.probe("nobody")["error"]
    assert not (fake_curl / "argv.log").exists()
    common.secret_set("claude-token-work", "sk-ant-oat01-REVOKED")
    assert claude.probe("work")["error"].startswith("HTTP 401")


def codex_account(name, token):
    d = f"{HOME}/.codex" if name == codex.DEFAULT else f"{HOME}/.codex-accounts/{name}"
    os.makedirs(d, exist_ok=True)
    with open(f"{d}/auth.json", "w") as f:
        json.dump({"tokens": {"access_token": token, "account_id": "acct-1"}}, f)


def test_codex_usage(fake_curl):
    now = int(time.time())
    codex_account("personal", CODEX_TOKEN)
    (fake_curl / f"codex-{CODEX_TOKEN}.json").write_text(json.dumps({
        "plan_type": "plus", "email": "x@example.com", "rate_limit": {
            "primary_window": {"used_percent": 5, "limit_window_seconds": 18000, "reset_at": now + 9000},
            "secondary_window": {"used_percent": 40, "limit_window_seconds": 604800, "reset_at": now + 90000}}}))
    r = codex.query("personal")
    assert r["plan"] == "plus"
    assert (r["h5"]["pct"], r["h5"]["resetsAt"]) == (5.0, now + 9000)
    assert (r["d7"]["pct"], r["d7"]["resetsAt"]) == (40.0, now + 90000)
    no_token_in_argv(fake_curl, CODEX_TOKEN)
    assert 'header = "ChatGPT-Account-Id: acct-1"' in (fake_curl / "stdin.log").read_text()


def test_codex_weekly_only_plan(fake_curl):
    """Some plans report the weekly window as `primary`; windows are sorted by their length, not their slot."""
    now = int(time.time())
    codex_account("work", CODEX_TOKEN)
    (fake_curl / f"codex-{CODEX_TOKEN}.json").write_text(json.dumps({"plan_type": "prolite", "rate_limit": {
        "primary_window": {"used_percent": 70, "limit_window_seconds": 604800, "reset_at": now + 90000}}}))
    r = codex.query("work")
    assert r["d7"]["pct"] == 70.0 and not r.get("h5")


def test_codex_errors(fake_curl):
    assert "尚未登入" in codex.query("nobody")["error"]
    assert not (fake_curl / "argv.log").exists()
    codex_account("work", "codex-EXPIRED")
    assert codex.query("work")["error"].startswith("HTTP 401")


def test_accounts_are_queried_at_the_same_time(monkeypatch):
    """Three accounts that each take 0.5 s come back in well under 1.5 s."""
    def slow(name):
        time.sleep(0.5)
        return {"plan": "plus", "email": None, "h5": None, "d7": {"pct": 10.0, "resetsAt": None}}
    monkeypatch.setattr(codex, "query", slow)
    t = time.time()
    rows = codex.rows_for(["a", "b", "c"])
    assert [r["name"] for r in rows] == ["a", "b", "c"], "results keep the order of the accounts"
    assert time.time() - t < 1.2
