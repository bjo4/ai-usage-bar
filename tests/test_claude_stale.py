"""When a Claude account's usage cannot be refreshed, the last numbers stay and the tables say why:
- the native login's access token has expired. Only Claude Code renews it, so nothing is sent until it has
  (the usage endpoint answers an expired token with HTTP 429, which looked like a rate limit);
- the server answers HTTP 429: nothing is sent again until the time its retry-after header names.
And an account whose plan has no 5-hour limit is shown as that, not as a window that has not started."""
import io, json, os, sys, time

import pytest

from ai_usage_bar import claude, cli, common
from conftest import HOME, TESTS

NATIVE = "sk-ant-oat01-NATIVE"
RESULT = {"h5": {"pct": 10.0, "resetsAt": 2000000000}, "d7": {"pct": 59.0, "resetsAt": 2000300000}}
WEEK_ONLY = ("HTTP/2 200\nanthropic-ratelimit-unified-status: allowed\nanthropic-ratelimit-unified-7d-utilization: 0.83\n"
             "anthropic-ratelimit-unified-7d-reset: 2000300000\nanthropic-ratelimit-unified-overage-status: rejected\n")
BOTH = WEEK_ONLY + "anthropic-ratelimit-unified-5h-status: allowed\nanthropic-ratelimit-unified-5h-utilization: 0.19\n" \
                   "anthropic-ratelimit-unified-5h-reset: 2000000000\n"


@pytest.fixture(autouse=True)
def files_not_keychain(file_secrets, fake_curl):
    """Logins are files under the test HOME, and every request goes to the fake curl."""
    return fake_curl


def native(expires_in=3600, **extra):
    """The native login, as Claude Code stores it. expires_in: seconds from now (None = no expiry recorded)."""
    oauth = {"accessToken": NATIVE, "refreshToken": "r", **extra}
    if expires_in is not None:
        oauth["expiresAt"] = int((time.time() + expires_in) * 1000)
    os.makedirs(f"{HOME}/.claude", exist_ok=True)
    json.dump({"claudeAiOauth": oauth}, open(f"{HOME}/.claude/.credentials.json", "w"))


def stored(name=None):
    c = json.load(open(claude.CACHE))
    return c[name] if name else c


def keep(name, age=700, r=RESULT, **extra):
    """A result stored `age` seconds ago."""
    os.makedirs(os.path.dirname(claude.CACHE), exist_ok=True)
    cache = stored() if os.path.exists(claude.CACHE) else {}
    cache[name] = {"at": time.time() - age, "r": r, **extra}
    json.dump(cache, open(claude.CACHE, "w"))


def requests(fake_curl):
    try:
        return len((fake_curl / "argv.log").read_text().splitlines())
    except OSError:
        return 0


def token_account(fake_curl, name, headers):
    common.secret_set(f"claude-token-{name}", f"sk-ant-oat01-{name}")
    (fake_curl / f"claude-sk-ant-oat01-{name}.headers").write_text(headers)


# ---- the native login's token has expired ----------------------------------------------
def test_an_expired_native_login_is_not_queried(fake_curl):
    native(expires_in=-3600)
    keep("personal")
    r, at = claude.cached("personal", 600)
    assert r == dict(RESULT, stale="expired") and at is not None
    assert requests(fake_curl) == 0
    assert "backoff_until" not in stored("personal"), "it is tried again as soon as Claude Code has renewed the token"


def test_an_expired_native_login_with_nothing_stored_says_what_to_do(fake_curl):
    native(expires_in=-1)
    r, at = claude.cached("personal", 600)
    assert "過期" in r["error"] and "claude-as personal" in r["error"] and at is None
    assert requests(fake_curl) == 0


def test_a_renewed_native_login_is_queried_again(fake_curl):
    native(expires_in=-3600)
    keep("personal")
    claude.cached("personal", 600)
    native(expires_in=3600)                                          # Claude Code was opened and renewed it
    (fake_curl / f"claude-{NATIVE}.json").write_text(json.dumps({"seven_day": {"utilization": 61, "resets_at": 2000300000}}))
    r, at = claude.cached("personal", 600)
    assert r == {"d7": {"pct": 61.0, "resetsAt": 2000300000}} and at is None
    assert requests(fake_curl) == 1


def test_a_login_without_an_expiry_time_is_queried(fake_curl):
    native(expires_in=None)
    (fake_curl / f"claude-{NATIVE}.json").write_text(json.dumps({"seven_day": {"utilization": 5, "resets_at": None}}))
    assert claude.personal() == {"d7": {"pct": 5.0, "resetsAt": None}}
    native(expires_in=None, expiresAt="soon")                       # not a number: not trusted, so ask
    assert claude.personal() == {"d7": {"pct": 5.0, "resetsAt": None}}
    assert requests(fake_curl) == 2


def test_expiry_time_in_seconds_is_understood_too(fake_curl):
    native(expires_in=None, expiresAt=int(time.time()) - 60)       # Claude Code writes milliseconds; be lenient
    assert claude.personal().get("expired") and requests(fake_curl) == 0
    native(expires_in=None, expiresAt=int(time.time()) + 3600)
    (fake_curl / f"claude-{NATIVE}.json").write_text(json.dumps({"seven_day": {"utilization": 5, "resets_at": None}}))
    assert claude.personal() == {"d7": {"pct": 5.0, "resetsAt": None}}


def test_a_broken_login_file_is_no_login(fake_curl):
    os.makedirs(f"{HOME}/.claude", exist_ok=True)
    for text in ("[]", '{"claudeAiOauth": []}', '{"claudeAiOauth": "x"}', "not json", '{"claudeAiOauth": {}}'):
        open(f"{HOME}/.claude/.credentials.json", "w").write(text)
        assert "找不到 Claude Code 登入" in claude.personal()["error"], text
    assert requests(fake_curl) == 0


def test_a_token_the_server_rejects_keeps_the_last_numbers(fake_curl):
    native(expires_in=3600)                                          # not expired by our clock, but the answer is 401
    keep("personal")
    r, at = claude.cached("personal", 600)
    assert r == dict(RESULT, stale="expired") and at is not None
    assert requests(fake_curl) == 1


def test_expired_is_the_reason_even_while_waiting_after_a_429(fake_curl):
    """Before the expiry check existed, the expired token earned an HTTP 429 every 15 minutes. "Rate limited,
    will ask again later" is true then, but "expired" is what the user can do something about."""
    native(expires_in=-3600)
    keep("personal", backoff_until=time.time() + 1000)
    r, at = claude.cached("personal", 600)
    assert r == dict(RESULT, stale="expired") and at is not None and requests(fake_curl) == 0
    os.remove(claude.CACHE)
    keep("other", backoff_until=time.time() + 1000)                  # nothing stored for personal, only a wait
    cache = stored()
    cache["personal"] = {"backoff_until": time.time() + 1000}
    json.dump(cache, open(claude.CACHE, "w"))
    r, at = claude.cached("personal", 600)
    assert r.get("expired") and "claude-as personal" in r["error"] and at is None
    native(expires_in=3600)                                          # renewed, but the server's wait still holds
    keep("personal", backoff_until=time.time() + 1000)
    assert claude.cached("personal", 600)[0] == dict(RESULT, stale="429")
    assert requests(fake_curl) == 0


def test_an_account_with_old_numbers_can_still_be_picked(fake_curl):
    native(expires_in=-3600)
    keep("personal")
    (name, score, _why), = claude.pick_rows(names=["personal"])
    assert name == "personal" and score is not None                  # opening it is what renews the token


# ---- HTTP 429: wait as long as the server says -----------------------------------------
VECTORS = json.load(open(os.path.join(TESTS, "score_vectors.json")))


@pytest.mark.parametrize("c", VECTORS["backoffs"], ids=lambda c: c["name"])
def test_backoff(c):
    assert claude.backoff(c["retry_after"]) == c["wait"]


def test_backoff_takes_what_a_header_parser_may_hand_over():
    assert claude.backoff(120) == 120 and claude.backoff(["x"]) == 900 and claude.backoff(True) == 900
    assert len(VECTORS["backoffs"]) >= 12


def test_the_native_query_waits_as_long_as_the_server_says(fake_curl):
    native()
    keep("personal")
    (fake_curl / f"claude-{NATIVE}.status").write_text("429\nRetry-After: 2377\n")
    r, at = claude.cached("personal", 600)
    assert r == dict(RESULT, stale="429") and at is not None
    assert 2370 < stored("personal")["backoff_until"] - time.time() <= 2377
    r, at = claude.cached("personal", 600)
    assert r == dict(RESULT, stale="429"), "still the old numbers, and still marked, while waiting"
    assert requests(fake_curl) == 1, "nothing is sent during the wait"


def test_a_token_account_waits_as_long_as_the_server_says(fake_curl):
    token_account(fake_curl, "work", "HTTP/2 429\nretry-after: 120\n")
    keep("work")
    r, at = claude.cached("work", 600)
    assert r == dict(RESULT, stale="429")
    assert 110 < stored("work")["backoff_until"] - time.time() <= 120


def test_without_a_retry_after_header_the_wait_is_15_minutes(fake_curl):
    native()
    (fake_curl / f"claude-{NATIVE}.status").write_text("429\n")
    r, at = claude.cached("personal", 600)
    assert "429" in r["error"] and at is None
    assert 890 < stored("personal")["backoff_until"] - time.time() <= 900


def test_a_successful_answer_is_not_confused_by_its_headers(fake_curl):
    native()
    (fake_curl / f"claude-{NATIVE}.json").write_text(json.dumps({"five_hour": {"utilization": 24, "resets_at": 2000000000}}))
    assert claude.personal() == {"h5": {"pct": 24.0, "resetsAt": 2000000000}}
    assert NATIVE not in (fake_curl / "argv.log").read_text()


# ---- an account without a 5-hour limit -------------------------------------------------
def test_an_answer_with_no_five_hour_headers_means_no_five_hour_limit(fake_curl):
    token_account(fake_curl, "ultra", WEEK_ONLY)
    assert claude.probe("ultra") == {"d7": {"pct": pytest.approx(83.0), "resetsAt": 2000300000}, "no5h": True}
    token_account(fake_curl, "max", BOTH)
    r = claude.probe("max")
    assert r["h5"]["pct"] == pytest.approx(19.0) and r["no5h"] is False
    # the limit exists but the answer gives no number for it: that is not "no limit"
    token_account(fake_curl, "idle", WEEK_ONLY + "anthropic-ratelimit-unified-5h-status: allowed\n")
    assert claude.probe("idle")["no5h"] is False and "h5" not in claude.probe("idle")


# While an account is in use, the status line keeps its cache entry fresh, so no query would ever run. But what
# Claude Code hands the status line does not say whether the plan has a 5-hour limit: that takes one query.
LIVE = {"d7": {"pct": 77.0, "resetsAt": 2000300000}}                 # as the status line stores it


def tick(account, rate_limits):
    """One refresh of the status line for a session of that account."""
    return cli.record_live(account, rate_limits)


def test_a_plan_is_asked_about_once_when_only_the_status_line_fed_the_cache(fake_curl):
    token_account(fake_curl, "ultra", WEEK_ONLY)
    keep("ultra", age=5, r=LIVE)
    r, at = claude.cached("ultra", 600)
    assert r["no5h"] is True and at is None and requests(fake_curl) == 1
    tick("ultra", WEEK)
    assert stored("ultra")["r"] == {"d7": {"pct": 78.0, "resetsAt": 2000300000}, "no5h": True}
    r, at = claude.cached("ultra", 600)
    assert r["no5h"] is True and at is not None
    assert requests(fake_curl) == 1, "known now: the fresh entry is enough"


def test_a_plan_with_a_five_hour_limit_is_not_asked_about_again_when_its_window_ends(fake_curl):
    token_account(fake_curl, "max", BOTH)
    keep("max", age=5, r=LIVE)
    r, _ = claude.cached("max", 600)
    assert r["h5"]["pct"] == pytest.approx(19.0) and r["no5h"] is False and requests(fake_curl) == 1
    tick("max", WEEK)                                               # the window ended: Claude Code reports the week only
    assert stored("max")["r"] == {"d7": {"pct": 78.0, "resetsAt": 2000300000}, "no5h": False}
    r, at = claude.cached("max", 600)
    assert "h5" not in r and at is not None and requests(fake_curl) == 1


def test_a_five_hour_number_from_the_status_line_settles_it_without_a_query(fake_curl):
    token_account(fake_curl, "max", BOTH)
    tick("max", dict(WEEK, five_hour={"used_percentage": 41, "resets_at": 2000000000}))
    tick("max", WEEK)
    assert stored("max")["r"]["no5h"] is False
    claude.cached("max", 600)
    assert requests(fake_curl) == 0


def test_asking_about_the_plan_never_hides_fresh_numbers(fake_curl):
    token_account(fake_curl, "down", "HTTP/2 500\n")
    keep("down", age=5, r=LIVE)
    assert claude.cached("down", 600)[0] == LIVE, "no error and no mark: the numbers are fresh"
    assert claude.cached("down", 600)[0] == LIVE
    assert requests(fake_curl) == 1, "and it is not tried again for an hour"
    token_account(fake_curl, "busy", "HTTP/2 429\nretry-after: 7200\n")
    keep("busy", age=5, r=LIVE)
    assert claude.cached("busy", 600)[0] == LIVE
    assert stored("busy")["backoff_until"] > time.time() + 7000
    assert claude.cached("busy", 600)[0] == LIVE and requests(fake_curl) == 2
    e = stored("busy")
    e["asked5h"] = time.time() - 3700                                # an hour later: still inside the server's wait
    keep("busy", age=5, r=LIVE, asked5h=e["asked5h"], backoff_until=e["backoff_until"])
    assert claude.cached("busy", 600)[0] == LIVE and requests(fake_curl) == 2


def test_an_hour_after_a_failed_try_the_plan_is_asked_about_again(fake_curl):
    token_account(fake_curl, "down", "HTTP/2 500\n")
    keep("down", age=5, r=LIVE, asked5h=time.time() - 3700)
    claude.cached("down", 600)
    assert requests(fake_curl) == 1 and stored("down")["asked5h"] > time.time() - 60


def test_the_native_login_is_not_asked_about_its_plan(fake_curl):
    native()
    keep("personal", age=5, r=LIVE)                                  # its answer cannot tell "no limit" from "not started"
    assert claude.cached("personal", 600) == (LIVE, pytest.approx(time.time() - 5, abs=2))
    assert requests(fake_curl) == 0


def test_an_entry_with_a_five_hour_number_needs_no_question(fake_curl):
    token_account(fake_curl, "max", BOTH)
    keep("max", age=5)                                               # RESULT has a 5-hour number
    assert claude.cached("max", 600)[0] == RESULT and requests(fake_curl) == 0


# ---- "allowed_warning": close to a limit, and still usable -------------------------------
NEAR = BOTH.replace("unified-status: allowed", "unified-status: allowed_warning")
OUT = BOTH.replace("unified-status: allowed", "unified-status: rejected")


def test_a_warning_does_not_take_an_account_out_of_the_running(fake_curl):
    token_account(fake_curl, "near", NEAR)
    token_account(fake_curl, "out", OUT)
    rows = {name: (score, why) for name, score, why in claude.pick_rows(names=["near", "out"])}
    assert rows["near"][0] is not None, "allowed_warning is still allowed"
    assert rows["out"][0] is None and "rejected" in rows["out"][1]


def test_the_overview_scores_an_account_with_a_warning(fake_curl):
    token_account(fake_curl, "near", NEAR)
    token_account(fake_curl, "out", OUT)
    native(expires_in=-1)                                            # personal: no usable login, nothing stored
    data = cli.fetch(only=["claude"])["tools"]["claude"]
    notes = {a["name"]: a["note"] for a in data["accounts"]}
    assert "allowed_warning" in notes["near"] and not notes["near"].startswith("⚠")
    assert notes["out"].startswith("⚠ rejected")
    assert data["best"] == "near"
    scores = {name: score for name, score, _ in cli.scores("claude", data["accounts"], time.time())}
    assert scores["near"] is not None and scores["out"] is None and scores["personal"] is None


def table(monkeypatch, capsys, *argv):
    monkeypatch.setattr(sys, "argv", ["claude-usage", *argv])
    claude.main()
    return capsys.readouterr().out


def row(text, name):
    found = [l for l in text.splitlines() if name in l.split()[:2]]
    assert len(found) == 1, f"{name}: {found}\n{text}"
    return found[0]


def test_the_claude_table_says_why_numbers_are_old(fake_curl, monkeypatch, capsys):
    native(expires_in=-3600)
    keep("personal", age=3 * 3600)
    token_account(fake_curl, "ultra", WEEK_ONLY)
    token_account(fake_curl, "busy", "HTTP/2 429\nretry-after: 300\n")
    keep("busy", age=1200)
    text = table(monkeypatch, capsys)
    assert "180 分鐘前的資料" in row(text, "personal") and "過期" in row(text, "personal")
    assert "claude-as personal" in row(text, "personal")
    assert "沒有 5 小時額度" in row(text, "ultra") and "83%" in row(text, "ultra")
    assert "20 分鐘前的資料" in row(text, "busy") and "429" in row(text, "busy")
    assert "59%" in row(text, "personal"), "the last numbers are still shown"


def test_json_carries_the_reason(fake_curl, monkeypatch, capsys):
    native(expires_in=-3600)
    keep("personal")
    token_account(fake_curl, "ultra", WEEK_ONLY)
    rows = {a["name"]: a for a in json.loads(table(monkeypatch, capsys, "--json"))["accounts"]}
    assert (rows["personal"]["stale"], rows["personal"]["no5h"], rows["personal"]["d7"]["pct"]) == ("expired", False, 59.0)
    assert (rows["ultra"]["stale"], rows["ultra"]["no5h"], rows["ultra"]["h5"]) == (None, True, None)


def test_the_overview_table_says_the_same(fake_curl):
    native(expires_in=-3600)
    keep("personal", age=3 * 3600)
    token_account(fake_curl, "ultra", WEEK_ONLY)
    data = cli.fetch(only=["claude"])
    accounts = {a["name"]: a for a in data["tools"]["claude"]["accounts"]}
    assert "過期" in accounts["personal"]["note"] and "claude-as personal" in accounts["personal"]["note"]
    assert accounts["ultra"]["no5h"] and not accounts["personal"]["no5h"]
    text = cli.table(json.loads(json.dumps(data)))                   # as read back from the overview cache
    assert "沒有 5 小時額度" in row(text, "ultra") and "過期" in row(text, "personal")
    assert cli.line(data, "plain") == "Claude 10·59%"                     # the one-line summary: personal comes first
    data["tools"]["claude"]["accounts"].reverse()
    assert cli.line(data, "plain") == "Claude —·83%", "no 5-hour limit is not shown as 0%"


# ---- the status line ----------------------------------------------------------------------
def status_line(monkeypatch, capsys, account, rate_limits):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"rate_limits": rate_limits})))
    monkeypatch.setenv("AI_USAGE_ACCOUNT", account)
    monkeypatch.setenv("NO_COLOR", "1")
    cli.statusline([])
    return capsys.readouterr().out.strip()


WEEK = {"seven_day": {"used_percentage": 78, "resets_at": 2000300000}}


def test_the_status_line_leaves_out_a_five_hour_limit_that_does_not_exist(monkeypatch, capsys):
    keep("ultra", age=30, r={"d7": {"pct": 77.0, "resetsAt": 2000300000}, "no5h": True})
    keep("team", age=30, r={"d7": {"pct": 83.0, "resetsAt": 2000300000}, "no5h": True})
    keep("max", age=30, r={"d7": {"pct": 50.0, "resetsAt": 2000300000}})
    out = status_line(monkeypatch, capsys, "ultra", WEEK)
    assert out.startswith("● ultra 7d 78%") and "5h" not in out.split("│")[0]
    assert "team —/83%" in out and "max 0%/50%" in out
    assert stored("ultra")["r"] == {"d7": {"pct": 78.0, "resetsAt": 2000300000}, "no5h": True}, "what the query learnt is kept"


def test_the_status_line_shows_a_five_hour_limit_once_there_is_one(monkeypatch, capsys):
    keep("ultra", age=30, r={"d7": {"pct": 77.0, "resetsAt": 2000300000}, "no5h": True})
    out = status_line(monkeypatch, capsys, "ultra", dict(WEEK, five_hour={"used_percentage": 41, "resets_at": 2000000000}))
    assert out.startswith("● ultra 5h 41% 7d 78%")
    assert stored("ultra")["r"]["no5h"] is False, "a 5-hour number proves there is such a limit"


def test_an_account_nobody_has_queried_is_shown_as_before(monkeypatch, capsys):
    out = status_line(monkeypatch, capsys, "fresh", WEEK)
    assert out.startswith("● fresh 5h 0% 7d 78%")
    assert stored("fresh")["r"] == {"d7": {"pct": 78.0, "resetsAt": 2000300000}}
