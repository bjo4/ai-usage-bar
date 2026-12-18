"""`ai-usage tokens`, and the places that keep the token log up to date: the status line, the launchers,
and the usage query that tells which Claude account an organization id belongs to."""
import csv, io, json, os, subprocess, sys, time

import pytest

from ai_usage_bar import claude, cli, common, launch, prices, tokens
from conftest import HOME, ROOT, write_config
from test_tokens import A1, A2, CODEX, O1, O2, S1, S2, codex_login, main_file, meta, msg, native_login, owner, put, rec, utc  # noqa: F401


@pytest.fixture(autouse=True)
def files_not_keychain(file_secrets):
    """Looking up account names lists the stored tokens; keep that away from the Keychain."""


def day(ago=0):
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() - ago * 86400))


def at(ago=0):
    return day(ago) + "T00:00:01.000Z"


def sample():
    """Two Claude accounts and one Codex account, over the last ten days. Worked out by hand:
      home  opus    today: 1,000 in + 3M cache read + 40,000 written (1 h) + 2,000 out = $0.964; 3 days ago: 1M out = $20
      home  sonnet  today: 500,000 out = $5        home  some-new-model  today: no price
      work  fable   today: 10 in + 100,000 out = $4.00008;  opus 10 days ago: 1M out = $20
      codex astra   today, two requests (each under the long-prompt limit): 500,000 in, 400,000 of it cached,
                    10,000 out = $0.80 + $0.16 + $0.40 = $1.36"""
    write_config({"claude": {"default": "home", "order": ["home", "work"]}})
    native_login(A1, O1)
    tokens.learn("claude", "o:" + O2, "work")
    codex_login(f"{HOME}/.codex", "acct-1", "user-1")
    put(main_file(), owner(A1, O1), msg("m1", at(), inp=1000, out=2000, cr=3_000_000, cw1h=40_000),
        msg("m2", at(), model="claude-sonnet-5-5", out=500_000), msg("m3", at(3), out=1_000_000),
        msg("m6", at(), model="some-new-model", out=5))
    put(main_file(S2), owner(A2, O2, S2), msg("m4", at(), model="claude-fable-5-2", sid=S2, inp=10, out=100_000),
        msg("m5", at(10), sid=S2, out=1_000_000))
    put(f"{CODEX}/rollout-1.jsonl", meta(), rec("r1", at(), inp=250_000, cached=200_000, out=5_000),
        rec("r2", at(), inp=250_000, cached=200_000, out=5_000))


def show(capsys, *argv):
    tokens.main(list(argv))
    return capsys.readouterr().out


def line(text, *needles):
    found = [l for l in text.splitlines() if all(n in l for n in needles)]
    assert len(found) == 1, f"{needles}: {found}\n{text}"
    return found[0].split()


def row(text, first):
    """The table row that starts with this word (a date can also show up in the notes under the table)."""
    found = [l.split() for l in text.splitlines() if l.split()[:1] == [first]]
    assert len(found) == 1, f"{first}: {found}\n{text}"
    return found[0]


# ---- the table -------------------------------------------------------------------------
def test_the_table_lists_every_account_and_model(capsys):
    sample()
    text = show(capsys)
    assert "最近 7 天" in text
    heads = [l.strip() for l in text.splitlines() if l.strip() in ("Claude Code", "Codex")]
    assert heads == ["Claude Code", "Codex"]
    # requests, input, cache write, cache read, output, API price
    assert line(text, "home", "claude-opus-5-5")[-6:] == ["2", "1.0K", "40.0K", "3.0M", "1.0M", "$20.96"]
    assert line(text, "claude-sonnet-5-5")[-6:] == ["1", "—", "—", "—", "500.0K", "$5.00"]
    assert row(text, "some-new-model")[-6:] == ["1", "—", "—", "—", "5", "—"]
    assert line(text, "work", "claude-fable-5-2")[-6:] == ["1", "10", "—", "—", "100.0K", "$4.00"]
    assert line(text, "personal", "gpt-6.3-astra")[-6:] == ["2", "100.0K", "—", "400.0K", "10.0K", "$1.36"]
    assert line(text, "合計")[-6:] == ["7", "101.0K", "40.0K", "3.4M", "1.6M", "$31.32"]
    assert text.count("claude-opus-5-5") == 1                        # the one from ten days ago is outside the range


def test_the_table_explains_the_price_and_what_has_none(capsys):
    sample()
    text = show(capsys)
    assert prices.AS_OF in text and "訂閱" in text
    assert "some-new-model" in line(text, "沒有價格")
    assert "未知" not in text


def test_accounts_follow_the_configured_order_and_models_the_cost(capsys):
    sample()
    rows = [l.split()[0] for l in show(capsys).splitlines() if ("$" in l or "some-new-model" in l) and "沒有價格" not in l]
    assert rows == ["home", "claude-sonnet-5-5", "some-new-model", "work", "personal", "合計"]


def test_longer_and_shorter_ranges(capsys):
    sample()
    assert line(show(capsys, "--all"), "合計")[-1] == "$51.32"
    assert "全部" in show(capsys, "--all")
    assert line(show(capsys, "--days", "1"), "合計")[-1] == "$11.32"
    assert line(show(capsys, "--days", "4"), "合計")[-1] == "$31.32"
    assert line(show(capsys, "--days", "3"), "合計")[-1] == "$11.32"   # today and the two days before it


def test_one_row_per_day(capsys):
    sample()
    text = show(capsys, "--daily")
    assert row(text, day(0))[-6:] == ["6", "101.0K", "40.0K", "3.4M", "612.0K", "$11.32"]
    assert row(text, day(3))[-6:] == ["1", "—", "—", "—", "1.0M", "$20.00"]
    assert line(text, "合計")[-1] == "$31.32"
    assert day(10) not in text and "claude-opus-5-5" not in text
    assert row(show(capsys, "--daily", "--all"), day(10))[-1] == "$20.00"


def test_filters(capsys):
    sample()
    codex = show(capsys, "--tool", "codex")
    assert "Claude Code" not in codex and line(codex, "合計")[-1] == "$1.36"
    work = show(capsys, "--account", "work", "--all")
    assert "home" not in work and line(work, "合計")[-1] == "$24.00"
    assert line(show(capsys, "--model", "opus"), "合計")[-1] == "$20.96"
    assert line(show(capsys, "--daily", "--model", "sonnet"), "合計")[-1] == "$5.00"
    assert "沒有記錄" in show(capsys, "--account", "nobody")


def test_conditions_that_change_the_price_are_shown(capsys):
    put(main_file(), msg("m1", at(), out=1_000_000, speed="fast"), msg("m2", at(), out=1_000_000))
    text = show(capsys)
    assert line(text, "claude-opus-5-5", "[fast]")[-1] == "$40.00"
    assert line(text, "合計")[-1] == "$60.00"


def test_unknown_accounts_are_explained(capsys):
    put(main_file(), owner(A2, O2), msg("m1", at(), out=1))
    text = show(capsys)
    assert line(text, "未知·bbbbbb", "claude-opus-5-5")
    assert "ai-usage --fresh" in text and "statusline --install" not in text


def test_sessions_that_name_no_account_are_explained(capsys):
    put(main_file(), msg("m1", at(), out=1))                         # no owner line, and no status line saw the session
    text = show(capsys)
    assert line(text, "未知", "claude-opus-5-5")
    assert "statusline --install" in text and "ai-usage --fresh" not in text


def test_nothing_recorded_yet(capsys):
    text = show(capsys)
    assert "沒有記錄" in text and "$" not in text


def test_wrong_arguments(capsys):
    for argv in (["--days", "x"], ["--days", "0"], ["--days"], ["--tool", "nope"], ["--tool"], ["--bogus"]):
        with pytest.raises(SystemExit) as e:
            tokens.main(argv)
        assert e.value.code not in (0, None), argv


def test_where_the_log_is(capsys):
    assert show(capsys, "--path").strip() == tokens.DB


# ---- export ----------------------------------------------------------------------------
def test_json(capsys):
    sample()
    d = json.loads(show(capsys, "--json"))
    assert (d["from"], d["to"], d["prices_as_of"]) == (day(6), day(0), prices.AS_OF)
    assert sum(r["cost"] or 0 for r in d["rows"]) == pytest.approx(31.32408)
    r = next(r for r in d["rows"] if r["model"] == "claude-opus-5-5" and r["day"] == day(0))
    assert r == {"day": day(0), "tool": "claude", "account": "home", "model": "claude-opus-5-5", "variant": "",
                 "requests": 1, "input": 1000, "cache_write": 0, "cache_write_1h": 40000, "cache_read": 3000000,
                 "output": 2000, "web_searches": 0, "cost": pytest.approx(0.964)}
    assert next(r for r in d["rows"] if r["model"] == "some-new-model")["cost"] is None
    assert json.loads(show(capsys, "--json", "--all"))["from"] is None
    assert json.loads(show(capsys, "--json", "--tool", "codex", "--days", "1"))["rows"][0]["account"] == "personal"


def test_csv(capsys):
    sample()
    got = list(csv.reader(io.StringIO(show(capsys, "--csv", "--all"))))
    assert got[0] == ["day", "tool", "account", "model", "variant", "requests", "input", "cache_write", "cache_write_1h",
                      "cache_read", "output", "web_searches", "cost_usd"]
    assert len(got) == 1 + 7
    assert [day(10), "claude", "work", "claude-opus-5-5", "", "1", "0", "0", "0", "0", "1000000", "0", "20.0000"] in got
    assert next(r for r in got if r[3] == "some-new-model")[-1] == ""


# ---- through the real command, in both languages ----------------------------------------
def run(*argv, lang="zh", **env):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "ai-usage"), *argv], capture_output=True, text=True,
                       timeout=60, env=dict(os.environ, AI_USAGE_LANG=lang, NO_COLOR="1", **env))
    assert "Traceback" not in r.stderr, r.stderr
    return r


def test_the_command_in_english():
    sample()
    text = run("tokens", lang="en").stdout
    assert "last 7 days" in text and "Claude Code" in text
    assert line(text, "home", "claude-opus-5-5")[-1] == "$20.96"
    assert line(text, "Total")[-1] == "$31.32"
    assert "subscription" in text


def test_the_command_is_in_the_help():
    for lang, word in (("zh", "等同 API 價格"), ("en", "API price")):
        text = run("--help", lang=lang).stdout
        assert "ai-usage tokens" in text and word in text and '"prices"' in text and '"token_log"' in text


# ---- keeping the log up to date --------------------------------------------------------
@pytest.fixture
def popen(monkeypatch):
    """Background scans switched on (the tests run with them off), with the process start recorded, not run."""
    monkeypatch.delenv("AI_USAGE_NO_TOKEN_LOG", raising=False)
    calls = []
    monkeypatch.setattr(tokens.subprocess, "Popen", lambda cmd, **kw: calls.append((cmd, kw)))
    return calls


def test_a_background_scan_is_started_at_most_every_few_minutes(popen):
    tokens.scan_later()
    tokens.scan_later()
    assert len(popen) == 1
    cmd, kw = popen[0]
    assert cmd == [sys.executable, "-m", "ai_usage_bar.tokens"]
    assert kw["start_new_session"] and kw["stdout"] == subprocess.DEVNULL and kw["stdin"] == subprocess.DEVNULL
    assert os.path.join(ROOT, "src") in kw["env"]["PYTHONPATH"].split(os.pathsep)
    old = time.time() - tokens.EVERY - 1
    os.utime(tokens.STAMP, (old, old))
    tokens.scan_later()
    assert len(popen) == 2


def test_background_scans_can_be_switched_off(popen, monkeypatch):
    write_config({"token_log": False})
    tokens.scan_later()
    assert popen == []
    write_config({"token_log": True})
    monkeypatch.setenv("AI_USAGE_NO_TOKEN_LOG", "1")
    tokens.scan_later()
    assert popen == []
    monkeypatch.delenv("AI_USAGE_NO_TOKEN_LOG")
    tokens.scan_later()
    assert len(popen) == 1


def test_a_background_scan_that_cannot_start_is_not_an_error(monkeypatch):
    monkeypatch.delenv("AI_USAGE_NO_TOKEN_LOG", raising=False)

    def fail(*a, **kw):
        raise OSError("no more processes")
    monkeypatch.setattr(tokens.subprocess, "Popen", fail)
    tokens.scan_later()


def test_the_background_scan_itself():
    put(main_file(), msg("m1", at(), out=7))
    r = subprocess.run([sys.executable, "-m", "ai_usage_bar.tokens"], capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src")))
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert sum(r["out"] for r in tokens.rows()) == 7


def status_line(monkeypatch, data, account=None):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
    monkeypatch.delenv("AI_USAGE_ACCOUNT", raising=False)
    if account:
        monkeypatch.setenv("AI_USAGE_ACCOUNT", account)
    cli.statusline([])


def test_the_status_line_notes_the_session_and_starts_a_scan(monkeypatch, capsys):
    scans = []
    monkeypatch.setattr(tokens, "scan_later", lambda: scans.append(1))
    status_line(monkeypatch, {"session_id": S1, "rate_limits": {}}, "work")
    assert json.load(open(tokens.SESSIONS))[S1]["n"] == "work"
    assert scans == [1]
    common.note_rename("claude", "work", "office")                   # renamed while that Claude Code is still open
    status_line(monkeypatch, {"session_id": S2}, "work")
    assert json.load(open(tokens.SESSIONS))[S2]["n"] == "office"
    assert "office" in capsys.readouterr().out


def test_the_status_line_does_not_guess_the_account(monkeypatch, capsys):
    scans = []
    monkeypatch.setattr(tokens, "scan_later", lambda: scans.append(1))
    status_line(monkeypatch, {"session_id": S1})                     # claude started without the launchers
    assert not os.path.exists(tokens.SESSIONS)
    assert scans == [1]                                              # the numbers are still recorded
    status_line(monkeypatch, {}, "work")
    status_line(monkeypatch, [], "work")
    assert not os.path.exists(tokens.SESSIONS)
    assert capsys.readouterr().out.count("\n") == 3


def test_opening_a_tool_starts_a_scan(monkeypatch):
    scans = []
    monkeypatch.setattr(tokens, "scan_later", lambda: scans.append(1))

    def gone(*a):
        raise SystemExit(0)
    monkeypatch.setattr(os, "execvpe", gone)
    with pytest.raises(SystemExit):
        launch.main("native", ["codex"])
    assert scans == [1]


# ---- which account an organization id belongs to ----------------------------------------
ALLOWED = ("HTTP/2 200\nanthropic-ratelimit-unified-status: allowed\nanthropic-ratelimit-unified-5h-utilization: 0.25\n"
           "anthropic-ratelimit-unified-5h-reset: 2000000000\n")


def account(fake_curl, name, org, headers=ALLOWED):
    common.secret_set(f"claude-token-{name}", f"sk-ant-oat-{name}")
    (fake_curl / f"claude-sk-ant-oat-{name}.headers").write_text(headers + (f"anthropic-organization-id: {org}\n" if org else ""))


def probes(fake_curl):
    try:
        return (fake_curl / "argv.log").read_text().count("/v1/messages")
    except OSError:
        return 0


def test_asking_for_usage_notes_the_organization(fake_curl):
    account(fake_curl, "work", O2)
    r, _ = claude.cached("work", 0)
    assert r == {"h5": {"pct": 25.0, "resetsAt": 2000000000}, "no5h": False}
    assert json.load(open(claude.CACHE))["work"]["r"] == r          # the id stays out of the cache the app reads
    put(main_file(), owner(A2, O2), msg("m1", at(), out=1))
    tokens.scan()
    assert tokens.rows()[0]["account"] == "work"


def test_the_organization_is_noted_even_when_the_query_is_refused(fake_curl):
    account(fake_curl, "work", O2, "HTTP/2 429\n")
    r, _ = claude.cached("work", 0)
    assert "429" in r["error"] and "org" not in r
    put(main_file(), owner(A2, O2), msg("m1", at(), out=1))
    tokens.scan()
    assert tokens.rows()[0]["account"] == "work"


def test_showing_tokens_asks_once_about_accounts_it_cannot_name(fake_curl, capsys):
    account(fake_curl, "work", O2)
    account(fake_curl, "team", None)                                # answers, but without an organization id
    put(main_file(), owner(A2, O2), msg("m1", at(), out=1))
    text = show(capsys)
    assert line(text, "work", "claude-opus-5-5") and "未知" not in text
    assert probes(fake_curl) == 2
    put(main_file(S2), owner(A1, O1, S2), msg("m2", at(), sid=S2, out=1))    # an account nobody can name
    assert "未知·aaaaaa" in show(capsys)
    assert probes(fake_curl) == 2                                    # asked today already: not again


def test_showing_tokens_asks_nobody_when_every_account_is_known(fake_curl, capsys):
    account(fake_curl, "work", O2)
    native_login(A1, O1)
    put(main_file(), owner(A1, O1), msg("m1", at(), out=1))
    put(f"{CODEX}/rollout-1.jsonl", meta("acct-9", "user-9"), rec("r1", at(), inp=5, out=1))    # Codex: nothing to ask
    assert "未知·acct-9" in show(capsys)
    assert probes(fake_curl) == 0
    assert show(capsys, "--json") and show(capsys, "--csv") and probes(fake_curl) == 0


# ---- renaming --------------------------------------------------------------------------
def test_renaming_an_account_carries_its_token_records(capsys):
    sample()
    common.rename_shared("claude", "work", "office")
    text = show(capsys, "--all")
    assert line(text, "office", "claude-opus-5-5") and "work" not in text
    assert line(text, "合計")[-1] == "$51.32"


def test_a_log_that_cannot_be_opened_is_reported_without_a_traceback(monkeypatch, capsys):
    os.makedirs(os.path.dirname(tokens.DB))
    os.mkdir(tokens.DB)                                              # something that is not a database is in the way
    with pytest.raises(SystemExit) as e:
        tokens.main([])
    assert tokens.DB in str(e.value.code)
    assert "沒能更新" in capsys.readouterr().err
