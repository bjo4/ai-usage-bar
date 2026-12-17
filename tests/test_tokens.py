"""The token log: reading what Claude Code and Codex wrote into their own session files, counting every
request once, and working out which account made it. Every file here is made up; nothing real is read."""
import base64, json, os, sqlite3, time

import pytest

from ai_usage_bar import common, tokens
from conftest import HOME, write_config

PROJ = f"{HOME}/.claude/projects/-work-app"
S1 = "11111111-1111-4111-8111-111111111111"
S2 = "22222222-2222-4222-8222-222222222222"
A1, O1 = "aaaaaaaa-0000-4000-8000-000000000001", "0a0a0a0a-0000-4000-8000-000000000001"
A2, O2 = "bbbbbbbb-0000-4000-8000-000000000002", "0b0b0b0b-0000-4000-8000-000000000002"
T0 = "2026-12-10T08:00:00.000Z"
CODEX = f"{HOME}/.codex/sessions/2026/12/10"


@pytest.fixture(autouse=True)
def utc():
    """Days are local days; pin the time zone so the expected dates do not depend on the machine."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    time.tzset()
    yield
    os.environ.pop("TZ") if old is None else os.environ.update(TZ=old)
    time.tzset()


def put(path, *lines, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as f:
        for line in lines:
            f.write((line if isinstance(line, str) else json.dumps(line)) + "\n")
    return path


def main_file(sid=S1):
    return f"{PROJ}/{sid}.jsonl"


def sub_file(sid=S1, name="agent-a1"):
    return f"{PROJ}/{sid}/subagents/{name}.jsonl"


def owner(acct=A1, org=O1, sid=S1):
    return {"type": "session-owner", "accountUuid": acct, "organizationUuid": org, "sessionId": sid}


def msg(mid, ts=T0, model="claude-opus-5-5", sid=S1, inp=0, out=0, cr=0, cw5=0, cw1h=0, **extra):
    usage = {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr,
             "cache_creation_input_tokens": cw5 + cw1h,
             "cache_creation": {"ephemeral_5m_input_tokens": cw5, "ephemeral_1h_input_tokens": cw1h},
             "service_tier": "standard", "speed": "standard", "inference_geo": "global"}
    usage.update(extra)
    return {"type": "assistant", "sessionId": sid, "timestamp": ts, "requestId": "req_" + mid, "uuid": "u-" + mid,
            "message": {"id": mid, "model": model, "role": "assistant", "content": [{"type": "text", "text": "hi"}],
                        "usage": usage}}


def meta(acct="acct-1", user="user-1", sid="c1"):
    return {"timestamp": T0, "type": "session_meta",
            "payload": {"id": sid, "session_id": sid, "creator_account_id": acct, "creator_user_id": user}}


def ctx(model="gpt-6.3-astra"):
    return {"timestamp": T0, "type": "turn_context", "payload": {"model": model}}


def rec(rid, ts=T0, model="gpt-6.3-astra", inp=0, cached=0, out=0, cw=0):
    u = {"input_tokens": inp, "cached_input_tokens": cached, "cache_write_input_tokens": cw, "output_tokens": out,
         "reasoning_output_tokens": 0, "total_tokens": inp + out}
    return {"timestamp": ts, "type": "token_usage_record",
            "payload": {"response_id": rid, "model": model, "usage": u, "turn_token_usage": u, "thread_token_usage": u}}


def count(inp, cached, out, ts=T0):
    """A token_count event; the three numbers are the totals of the conversation so far."""
    u = {"input_tokens": inp, "cached_input_tokens": cached, "cache_write_input_tokens": 0, "output_tokens": out,
         "reasoning_output_tokens": 0, "total_tokens": inp + out}
    return {"timestamp": ts, "type": "event_msg",
            "payload": {"type": "token_count", "info": {"total_token_usage": u, "last_token_usage": u}, "rate_limits": {}}}


def scanned():
    tokens.scan()
    return tokens.rows()


def one():
    rows = scanned()
    assert len(rows) == 1, rows
    return rows[0]


def total(key, **where):
    return sum(r[key] for r in scanned() if all(r[k] == v for k, v in where.items()))


# ---- Claude Code: what is counted ----------------------------------------------------
def test_one_request_with_every_kind_of_token():
    put(main_file(), msg("m1", inp=120, out=45, cr=8000, cw5=300, cw1h=700))
    r = one()
    assert (r["day"], r["tool"], r["model"], r["variant"]) == ("2026-12-10", "claude", "claude-opus-5-5", "")
    assert (r["n"], r["in"], r["out"], r["cr"], r["cw"], r["cw1h"], r["ws"]) == (1, 120, 45, 8000, 300, 700, 0)


def test_nothing_to_read_is_fine():
    assert tokens.scan() == {"files": 0, "requests": 0}
    assert tokens.rows() == []


def test_a_message_written_on_several_lines_counts_once():
    # Claude Code writes one line per content block; each repeats the usage of the whole message
    put(main_file(), msg("m1", inp=10, out=5), msg("m1", inp=10, out=5), msg("m2", inp=1, out=2), msg("m1", inp=10, out=5))
    assert tokens.scan()["requests"] == 2
    assert (total("n"), total("in"), total("out")) == (2, 11, 7)


def test_a_message_copied_into_another_file_counts_once():
    put(main_file(), msg("m1", inp=10, out=5))
    put(sub_file(), msg("m1", inp=10, out=5, ts="2026-12-10T08:00:07.000Z"), msg("m2", inp=3, out=4))
    put(main_file(S2), msg("m1", inp=10, out=5, sid=S2))            # a resumed conversation copies the old lines
    assert (total("n"), total("in"), total("out")) == (2, 13, 9)


def test_requests_are_grouped_by_day_model_and_account():
    put(main_file(), owner(), msg("m1", out=1), msg("m2", out=2),
        msg("m3", out=4, model="claude-sonnet-5-5"), msg("m4", out=8, ts="2026-12-11T00:00:00.000Z"))
    rows = scanned()
    assert [(r["day"], r["model"], r["n"], r["out"]) for r in rows] == [
        ("2026-12-10", "claude-opus-5-5", 2, 3), ("2026-12-10", "claude-sonnet-5-5", 1, 4),
        ("2026-12-11", "claude-opus-5-5", 1, 8)]


def test_days_are_local_days():
    os.environ["TZ"] = "Asia/Taipei"
    time.tzset()
    put(main_file(), msg("m1", out=1, ts="2026-12-10T15:59:59.000Z"), msg("m2", out=2, ts="2026-12-10T16:00:00.000Z"))
    assert [(r["day"], r["out"]) for r in scanned()] == [("2026-12-10", 1), ("2026-12-11", 2)]


def test_lines_that_are_not_requests_are_ignored():
    put(main_file(),
        {"type": "user", "message": {"role": "user", "content": 'the word "usage" in a prompt'}},
        {"type": "attachment", "note": '"usage"'},
        msg("m1", model="<synthetic>"),                              # Claude Code's own placeholder messages
        msg("m2"),                                                   # nothing was used
        '{"type": "assistant", "message": {"id": "m3", "usage": ',   # broken JSON
        {"type": "assistant", "message": {"id": "m4", "model": "claude-opus-5-5", "usage": "n/a"}},
        {"type": "assistant", "message": "text"},
        [1, 2, 3], "null", "",
        msg("m5", out=7))
    r = one()
    assert (r["n"], r["out"]) == (1, 7)


def test_odd_values_in_a_request_do_not_stop_the_scan():
    weird = msg("m1", out=5)
    weird["message"]["usage"].update(input_tokens=None, cache_read_input_tokens="12", cache_creation="x",
                                     cache_creation_input_tokens=40, server_tool_use=None)
    put(main_file(), weird, msg("m2", out=1, ts="not a time"), msg("m3", out=2, ts=None), msg("m4", out=3))
    rows = scanned()
    assert sum(r["n"] for r in rows) == 2                            # m1 and m4; requests without a time are skipped
    assert sum(r["out"] for r in rows) == 8
    assert sum(r["cw"] for r in rows) == 40                          # no 5 min / 1 h split given: counted as 5 min
    assert sum(r["in"] + r["cr"] for r in rows) == 0


def test_cache_writes_follow_the_total_when_the_split_disagrees():
    put(main_file(), msg("m1", out=1, cw5=10, cw1h=30, cache_creation_input_tokens=100))
    r = one()
    assert (r["cw"], r["cw1h"]) == (70, 30)


def test_web_searches_are_counted():
    put(main_file(), msg("m1", out=1, server_tool_use={"web_search_requests": 3, "web_fetch_requests": 9}))
    assert one()["ws"] == 3


@pytest.mark.parametrize("extra, model, expected", [
    ({"speed": "fast"}, "claude-opus-5-5", "fast"),
    ({"inference_geo": "us"}, "claude-opus-5-5", "us"),
    ({"speed": "fast", "inference_geo": "us"}, "claude-opus-5-5", "fast+us"),
    ({"cr": 99_000, "inp": 1_001}, "claude-haiku-5-5", "long"),      # the whole prompt is over 100,000 tokens
    ({"cr": 99_000, "inp": 1_000}, "claude-haiku-5-5", ""),
    ({"cr": 900_000}, "claude-opus-5-5", ""),                        # one price for any length
])
def test_conditions_that_change_the_price_are_recorded(extra, model, expected):
    put(main_file(), msg("m1", out=1, model=model, **extra))
    assert one()["variant"] == expected


# ---- Claude Code: reading the files ---------------------------------------------------
def test_only_new_lines_are_read_the_next_time():
    put(main_file(), msg("m1", out=1))
    assert tokens.scan() == {"files": 1, "requests": 1}
    assert tokens.scan() == {"files": 0, "requests": 0}             # nothing changed: the file is not opened
    put(main_file(), msg("m2", out=2), mode="a")
    assert tokens.scan() == {"files": 1, "requests": 1}
    assert (total("n"), total("out")) == (2, 3)


def test_a_line_still_being_written_waits_for_the_rest():
    whole = json.dumps(msg("m2", out=2))
    put(main_file(), msg("m1", out=1))
    with open(main_file(), "a") as f:
        f.write(whole[:60])
    assert tokens.scan()["requests"] == 1
    with open(main_file(), "a") as f:
        f.write(whole[60:] + "\n")
    assert tokens.scan()["requests"] == 1
    assert (total("n"), total("out")) == (2, 3)


def test_a_file_that_was_replaced_is_read_again_without_counting_twice():
    put(main_file(), msg("m1", out=1), msg("m2", out=2), msg("m3", out=4))
    tokens.scan()
    put(main_file(), msg("m2", out=2), msg("m9", out=8))             # shorter than before
    assert tokens.scan()["requests"] == 1
    assert (total("n"), total("out")) == (4, 15)
    os.remove(main_file())                                           # a new file under the same name, and longer
    put(main_file(), msg("m1", out=1), msg("m2", out=2), msg("m3", out=4), msg("m9", out=8), msg("m10", out=16))
    assert tokens.scan()["requests"] == 1
    assert (total("n"), total("out")) == (5, 31)


def test_usage_stays_after_the_session_file_is_deleted():
    put(main_file(), msg("m1", out=1))
    put(main_file(S2), msg("m2", out=2, sid=S2))
    tokens.scan()
    os.remove(main_file())                                           # Claude Code cleans up old sessions itself
    tokens.scan()
    assert (total("n"), total("out")) == (2, 3)
    with sqlite3.connect(tokens.DB) as db:
        assert [os.path.basename(p) for (p,) in db.execute("select path from files")] == [f"{S2}.jsonl"]


def test_a_second_scan_at_the_same_time_does_not_wait_or_count_twice():
    put(main_file(), msg("m1", out=1))
    tokens.scan()
    put(main_file(), msg("m2", out=2), mode="a")
    other = sqlite3.connect(tokens.DB, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")                                 # somebody else is in the middle of a scan
    try:
        t = time.time()
        assert tokens.scan(wait=False) is None
        assert time.time() - t < 2
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert tokens.scan(wait=False) == {"files": 1, "requests": 1}


def test_a_damaged_database_is_set_aside_and_rebuilt():
    put(main_file(), msg("m1", out=1))
    os.makedirs(os.path.dirname(tokens.DB), exist_ok=True)
    with open(tokens.DB, "w") as f:
        f.write("this is not a database" * 100)
    assert tokens.scan()["requests"] == 1
    assert total("out") == 1
    assert [f for f in os.listdir(os.path.dirname(tokens.DB)) if f.startswith("tokens.db.damaged-")]


def test_the_database_is_private():
    tokens.scan()
    assert os.stat(tokens.DB).st_mode & 0o077 == 0


# ---- Claude Code: whose request it was ----------------------------------------------
def test_requests_belong_to_the_account_that_owns_the_session():
    put(main_file(), owner(A1, O1), msg("m1", out=1))
    assert one()["id"] == f"{A1}/{O1}"


def test_requests_written_before_the_owner_line_get_that_owner():
    put(main_file(), msg("m1", out=1), owner(A1, O1), msg("m2", out=2))
    r = one()
    assert (r["id"], r["n"]) == (f"{A1}/{O1}", 2)


def test_a_conversation_continued_with_another_account_is_split_between_them():
    put(main_file(), owner(A1, O1), msg("m1", out=1), owner(A1, O1), msg("m2", out=2),
        owner(A2, O2), msg("m3", out=4), msg("m4", out=8))
    assert {r["id"]: r["out"] for r in scanned()} == {f"{A1}/{O1}": 3, f"{A2}/{O2}": 12}
    put(main_file(), msg("m5", out=16), mode="a")                    # the next scan remembers who is talking
    assert {r["id"]: r["out"] for r in scanned()} == {f"{A1}/{O1}": 3, f"{A2}/{O2}": 28}


def test_subagent_files_take_the_owner_of_their_session():
    put(sub_file(), msg("s1", out=1))                                # no owner line of its own
    put(main_file(), owner(A1, O1), msg("m1", out=2))
    r = one()
    assert (r["id"], r["n"], r["out"]) == (f"{A1}/{O1}", 2, 3)


def test_subagent_requests_follow_the_owner_at_that_time():
    put(main_file(), owner(A1, O1), msg("m1", out=1, ts="2026-12-10T08:00:00.000Z"),
        owner(A2, O2), msg("m2", out=2, ts="2026-12-10T10:00:00.000Z"))
    put(sub_file(), msg("s1", out=4, ts="2026-12-10T08:30:00.000Z"), msg("s2", out=8, ts="2026-12-10T10:30:00.000Z"),
        msg("s0", out=16, ts="2026-12-10T07:00:00.000Z"))
    assert {r["id"]: r["out"] for r in scanned()} == {f"{A1}/{O1}": 1 + 4 + 16, f"{A2}/{O2}": 2 + 8}


def test_nested_subagent_folders_are_found():
    put(f"{PROJ}/{S1}/subagents/workflows/w1/agent-x.jsonl", msg("s1", out=1))
    put(main_file(), owner(A1, O1), msg("m1", out=2))
    r = one()
    assert (r["id"], r["out"]) == (f"{A1}/{O1}", 3)


def test_a_session_without_an_owner_is_unknown():
    put(main_file(), msg("m1", out=1))
    r = one()
    assert (r["id"], r["account"]) == ("", "未知")


# ---- Claude Code: account names -----------------------------------------------------
def native_login(acct=A1, org=O1):
    put(f"{HOME}/.claude.json", {"oauthAccount": {"accountUuid": acct, "organizationUuid": org}, "projects": {}})


def test_the_native_login_is_the_default_account():
    write_config({"claude": {"default": "home"}})
    native_login()
    put(main_file(), owner(A1, O1), msg("m1", out=1))
    assert one()["account"] == "home"


def test_an_account_nobody_has_named_shows_part_of_its_id():
    put(main_file(), owner(A2, O2), msg("m1", out=1))
    assert one()["account"] == "未知·bbbbbb"


def test_the_organization_seen_while_asking_for_usage_names_the_account():
    put(main_file(), owner(A2, O2), msg("m1", out=1))
    tokens.scan()
    tokens.learn("claude", "o:" + O2, "work")                        # learnt later: the old records get the name too
    assert tokens.rows()[0]["account"] == "work"


def test_two_accounts_of_one_organization_are_not_guessed():
    put(main_file(), owner(A1, O1), msg("m1", out=1))
    put(main_file(S2), owner(A2, O1, S2), msg("m2", out=2, sid=S2))
    tokens.learn("claude", "o:" + O1, "work")
    tokens.learn("claude", "o:" + O1, "team")
    assert sorted(r["account"] for r in scanned()) == ["未知·aaaaaa", "未知·bbbbbb"]


def test_the_status_line_tells_which_account_a_session_is():
    put(main_file(), owner(A1, O1), msg("m1", out=1))
    put(main_file(S2), owner(A1, O1, S2), msg("m2", out=2, sid=S2))  # another session of the same account
    tokens.learn("claude", "o:" + O1, "work")                        # the organization alone cannot tell them apart
    tokens.learn("claude", "o:" + O1, "team")
    tokens.note_session(S1, "team")
    rows = scanned()
    assert {r["account"] for r in rows} == {"team"}
    assert sum(r["out"] for r in rows) == 3


def test_a_session_used_by_two_accounts_teaches_nothing():
    tokens.note_session(S1, "work")
    tokens.note_session(S1, "team")                                  # claude-alt -c: same conversation, next account
    put(main_file(), owner(A1, O1), msg("m1", out=1))
    assert one()["account"] == "未知·aaaaaa"
    tokens.note_session(S2, "team")
    put(main_file(S2), owner(A1, O1, S2), msg("m2", out=2, sid=S2), owner(A2, O2, S2), msg("m3", out=4, sid=S2))
    assert {r["account"] for r in scanned()} == {"未知·aaaaaa", "未知·bbbbbb"}


def test_the_native_login_and_the_organization_win_over_the_status_line():
    write_config({"claude": {"default": "home"}})
    native_login(A1, O1)
    tokens.learn("claude", "o:" + O2, "work")
    tokens.note_session(S1, "wrong")
    tokens.note_session(S2, "wrong")
    put(main_file(), owner(A1, O1), msg("m1", out=1))
    put(main_file(S2), owner(A2, O2, S2), msg("m2", out=2, sid=S2))
    assert {r["account"]: r["out"] for r in scanned()} == {"home": 1, "work": 2}


def test_without_owner_lines_the_status_line_name_is_used():
    tokens.note_session(S1, "work")                                  # an older Claude Code that writes no owner line
    put(main_file(), msg("m1", out=1))
    put(sub_file(), msg("s1", out=2))
    r = one()
    assert (r["account"], r["out"]) == ("work", 3)


def test_noting_the_same_session_again_does_not_rewrite_the_file():
    tokens.note_session(S1, "work")
    before = os.stat(tokens.SESSIONS).st_mtime_ns
    time.sleep(0.01)
    tokens.note_session(S1, "work")
    assert os.stat(tokens.SESSIONS).st_mtime_ns == before
    tokens.note_session("", "work")
    tokens.note_session(None, "work")
    tokens.note_session(S2, "")
    assert list(json.load(open(tokens.SESSIONS))) == [S1]


def test_only_the_newest_sessions_are_remembered():
    for i in range(tokens.KEEP_SESSIONS + 5):
        tokens.note_session(f"s{i}", "work")
    kept = json.load(open(tokens.SESSIONS))
    assert len(kept) == tokens.KEEP_SESSIONS
    assert "s0" not in kept and f"s{tokens.KEEP_SESSIONS + 4}" in kept


def test_renaming_an_account_renames_its_token_records():
    tokens.note_session(S2, "work")
    put(main_file(), owner(A2, O2), msg("m1", out=1))
    put(main_file(S2), msg("m2", out=2, sid=S2))                     # no owner line: stored under the name itself
    tokens.learn("claude", "o:" + O2, "work")
    assert {r["account"] for r in scanned()} == {"work"}
    common.note_rename("claude", "work", "office")
    tokens.rename("claude", "work", "office")
    assert {r["account"] for r in tokens.rows()} == {"office"}
    put(main_file(), msg("m3", out=4), mode="a")
    assert {r["account"] for r in scanned()} == {"office"}


# ---- Codex ----------------------------------------------------------------------------
def test_codex_requests():
    put(f"{CODEX}/rollout-1.jsonl", meta(), ctx(), rec("r1", inp=15000, cached=10000, out=100),
        count(15000, 10000, 100), rec("r2", inp=20000, cached=18000, out=300, model="gpt-6.1-sol"), count(35000, 28000, 400))
    rows = scanned()
    assert [(r["tool"], r["day"], r["model"], r["n"], r["in"], r["cr"], r["out"], r["cw"], r["cw1h"]) for r in rows] == [
        ("codex", "2026-12-10", "gpt-6.1-sol", 1, 2000, 18000, 300, 0, 0),
        ("codex", "2026-12-10", "gpt-6.3-astra", 1, 5000, 10000, 100, 0, 0)]
    assert {r["id"] for r in rows} == {"acct-1/user-1"}


def test_codex_cache_writes_are_part_of_the_input():
    put(f"{CODEX}/rollout-1.jsonl", meta(), rec("r1", inp=1000, cached=600, cw=300, out=5))
    r = one()
    assert (r["in"], r["cr"], r["cw"]) == (100, 600, 300)


def test_codex_requests_over_the_long_prompt_limit():
    put(f"{CODEX}/rollout-1.jsonl", meta(), rec("r1", inp=272_001, cached=270_000, out=5), rec("r2", inp=272_000, out=5))
    assert sorted((r["variant"], r["n"]) for r in scanned()) == [("", 1), ("long", 1)]


def test_older_codex_files_are_counted_from_the_running_totals():
    # no token_usage_record lines: only the totals so far, repeated now and then
    put(f"{CODEX}/rollout-1.jsonl", meta(), ctx("gpt-5.3-codex"), count(1000, 400, 50), count(1000, 400, 50),
        {"timestamp": T0, "type": "event_msg", "payload": {"type": "token_count", "info": None}},
        count(3000, 1400, 150, ts="2026-12-11T01:00:00.000Z"), ctx("gpt-5.4"), count(3500, 1400, 160, ts="2026-12-11T01:00:00.000Z"))
    rows = scanned()
    assert [(r["day"], r["model"], r["n"], r["in"], r["cr"], r["out"]) for r in rows] == [
        ("2026-12-10", "gpt-5.3-codex", 1, 600, 400, 50), ("2026-12-11", "gpt-5.3-codex", 1, 1000, 1000, 100),
        ("2026-12-11", "gpt-5.4", 1, 500, 0, 10)]
    put(f"{CODEX}/rollout-1.jsonl", count(4000, 1500, 170, ts="2026-12-11T02:00:00.000Z"), mode="a")
    assert (total("n"), total("in"), total("cr"), total("out")) == (4, 2500, 1500, 170)


def test_codex_totals_that_start_over_count_from_zero():
    put(f"{CODEX}/rollout-1.jsonl", meta(), ctx(), count(5000, 0, 100), count(800, 0, 20))
    assert (total("n"), total("in"), total("out")) == (2, 5800, 120)


def test_codex_files_are_read_once_wherever_they_are_linked_from():
    put(f"{CODEX}/rollout-1.jsonl", meta(), rec("r1", inp=10, out=1))
    put(f"{HOME}/.codex/archived_sessions/rollout-2.jsonl", meta(sid="c2"), rec("r2", inp=20, out=2))
    os.makedirs(f"{HOME}/.codex-accounts/work")
    os.symlink(f"{HOME}/.codex/sessions", f"{HOME}/.codex-accounts/work/sessions")           # shared with ~/.codex
    put(f"{HOME}/.codex-accounts/team/sessions/2026/rollout-3.jsonl", meta("acct-2", "user-2", "c3"), rec("r3", inp=40, out=4),
        rec("r1", inp=10, out=1))                                    # its own folder, with a copied request
    assert tokens.scan() == {"files": 3, "requests": 3}
    assert (total("n"), total("in"), total("out")) == (3, 70, 7)


def test_codex_lines_that_are_not_requests_are_ignored():
    put(f"{CODEX}/rollout-1.jsonl", meta(), '{"timestamp": "x", "type": "token_usage_record", "payload": ',
        {"timestamp": T0, "type": "token_usage_record", "payload": {"response_id": "r0", "model": "gpt-6.3-astra", "usage": None}},
        {"timestamp": T0, "type": "token_usage_record", "payload": "x"},
        {"timestamp": T0, "type": "response_item", "payload": {"text": '"token_usage_record" in a message'}},
        rec("r1", inp=10, out=1), rec("r2"))
    r = one()
    assert (r["n"], r["in"], r["out"]) == (1, 10, 1)


# ---- Codex: account names -----------------------------------------------------------
def codex_login(directory, acct, user):
    claims = base64.urlsafe_b64encode(json.dumps(
        {"https://api.openai.com/auth": {"chatgpt_account_id": acct, "chatgpt_user_id": user}}).encode()).decode().rstrip("=")
    put(f"{directory}/auth.json", {"tokens": {"account_id": acct, "id_token": f"h.{claims}.s", "access_token": "x"}})


def test_codex_accounts_are_named_from_their_logins():
    write_config({"codex": {"default": "home"}})
    codex_login(f"{HOME}/.codex", "acct-1", "user-1")
    codex_login(f"{HOME}/.codex-accounts/work", "acct-2", "user-2")
    put(f"{CODEX}/rollout-1.jsonl", meta("acct-1", "user-1"), rec("r1", out=1))
    put(f"{CODEX}/rollout-2.jsonl", meta("acct-2", "user-2", "c2"), rec("r2", out=2))
    put(f"{CODEX}/rollout-3.jsonl", meta("acct-3", "user-3", "c3"), rec("r3", out=4))
    put(f"{CODEX}/rollout-4.jsonl", {"timestamp": T0, "type": "session_meta", "payload": {"id": "c4"}}, rec("r4", out=8))
    assert {r["account"]: r["out"] for r in scanned()} == {"home": 1, "work": 2, "未知·acct-3": 4, "未知": 8}


def test_two_people_in_one_chatgpt_workspace_are_told_apart():
    codex_login(f"{HOME}/.codex", "team", "user-1")
    codex_login(f"{HOME}/.codex-accounts/work", "team", "user-2")
    put(f"{CODEX}/rollout-1.jsonl", meta("team", "user-2"), rec("r1", out=1))
    put(f"{CODEX}/rollout-2.jsonl", meta("team", "", "c2"), rec("r2", out=2))               # no user: cannot tell
    assert {r["account"]: r["out"] for r in scanned()} == {"work": 1, "未知·team": 2}


def test_a_codex_session_without_a_user_id_is_matched_by_the_workspace():
    codex_login(f"{HOME}/.codex", "acct-1", "user-1")
    put(f"{CODEX}/rollout-1.jsonl", meta("acct-1", ""), rec("r1", out=1))
    assert one()["account"] == "personal"


def test_a_removed_codex_account_keeps_its_name_in_old_records():
    codex_login(f"{HOME}/.codex-accounts/work", "acct-2", "user-2")
    put(f"{CODEX}/rollout-1.jsonl", meta("acct-2", "user-2"), rec("r1", out=1))
    assert one()["account"] == "work"
    os.remove(f"{HOME}/.codex-accounts/work/auth.json")
    os.rmdir(f"{HOME}/.codex-accounts/work")
    assert one()["account"] == "work"
    tokens.rename("codex", "work", "office")
    assert tokens.rows()[0]["account"] == "office"


# ---- cost ---------------------------------------------------------------------------
def test_rows_carry_what_they_would_cost_on_the_api():
    put(main_file(), msg("m1", inp=1_000_000, out=1_000_000), msg("m2", out=1_000_000, model="some-new-model"))
    put(f"{CODEX}/rollout-1.jsonl", meta(), rec("r1", inp=200_000, cached=200_000, out=1_000_000),
        rec("r2", inp=1_000_000, cached=1_000_000, out=1_000_000, model="gpt-6.1-sol"))      # over 272,000: long prices
    assert {r["model"]: r["cost"] for r in scanned()} == {
        "claude-opus-5-5": pytest.approx(4 + 20), "some-new-model": None,
        "gpt-6.3-astra": pytest.approx(0.2 * 0.40 + 40), "gpt-6.1-sol": pytest.approx(0.20 + 15)}


def test_rows_can_be_limited_to_a_range_of_days():
    put(main_file(), msg("m1", out=1, ts="2026-12-08T12:00:00.000Z"), msg("m2", out=2, ts="2026-12-09T12:00:00.000Z"),
        msg("m3", out=4, ts="2026-12-10T12:00:00.000Z"))
    tokens.scan()
    assert sum(r["out"] for r in tokens.rows(since="2026-12-09")) == 6
    assert sum(r["out"] for r in tokens.rows(since="2026-12-09", until="2026-12-09")) == 2


def test_a_file_that_cannot_be_read_is_tried_again_next_time():
    put(main_file(), msg("m1", out=1))
    put(main_file(S2), msg("m2", out=2, sid=S2))
    os.chmod(main_file(), 0)
    try:
        if os.access(main_file(), os.R_OK):
            pytest.skip("running as a user who can read every file")
        assert tokens.scan() == {"files": 1, "requests": 1}
    finally:
        os.chmod(main_file(), 0o644)
    assert tokens.scan() == {"files": 1, "requests": 1}
    assert (total("n"), total("out")) == (2, 3)
