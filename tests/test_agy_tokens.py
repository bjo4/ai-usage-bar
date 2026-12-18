"""The token log for Antigravity (experimental). Antigravity keeps each conversation in a SQLite file whose rows
are protobuf messages, and says who is signed in only in the log of each run. The files here are built by hand
in the same shape (agy_files.py), with made-up ids and addresses; nothing real is read."""
import calendar, json, os, sqlite3, time

import pytest

import agy_files
from agy_files import SECRET, gen, pb
from ai_usage_bar import agy_tokens as agy, tokens
from conftest import HOME, write_config
from test_tokens import main_file, msg, native_login, owner, put, utc  # noqa: F401

BASE = f"{HOME}/.gemini/antigravity-cli"
CONV, LOGS, RECORDS = f"{BASE}/conversations", f"{BASE}/log", f"{HOME}/.gemini/agy-accounts"
T = calendar.timegm((2026, 12, 10, 8, 0, 0))          # 2026-12-10 08:00:00 UTC
HOUR = 3600
ONE, TWO = "one@example.com", "two@example.com"
written = [0]


@pytest.fixture(autouse=True)
def all_tests_use_utc(utc):
    """File names of the logs and the days in the ledger are local time."""


def conv(name, gens, steps=None, start=0):
    path = agy_files.conv(HOME, name, gens, steps, start)
    written[0] += 1                                    # every write shows in the modification time
    os.utime(path, (T + written[0], T + written[0]))
    return path


def log(stamp, email=None, form="both"):
    return agy_files.log(HOME, stamp, email, form)


def record(name, email):
    agy_files.record(HOME, name, email, T)


def got():
    """{(day, account, model): (requests, input, cached, output)} of Antigravity, after a scan."""
    tokens.scan()
    return {(r["day"], r["account"], r["model"]): (r["n"], r["in"], r["cr"], r["out"])
            for r in tokens.rows() if r["tool"] == "agy"}


def out_by_account():
    tokens.scan()
    acc = {}
    for r in tokens.rows():
        if r["tool"] == "agy":
            acc[r["account"]] = acc.get(r["account"], 0) + r["out"]
    return acc


# ---- the protobuf reader -------------------------------------------------------------
def test_fields_lists_one_level_of_a_message():
    inner = pb((1, 7))
    assert list(agy.fields(pb((1, 150), (2, "abc"), (3, inner), (16, 1)))) == [
        (1, 0, 150), (2, 2, b"abc"), (3, 2, inner), (16, 0, 1)]
    assert list(agy.fields(b"")) == []


def test_fields_steps_over_fixed_width_numbers():
    b = b"\x09" + b"\x01" * 8 + b"\x15" + b"\x02" * 4 + pb((3, 9))       # field 1: 8 bytes, field 2: 4 bytes
    assert [(f, w) for f, w, _ in agy.fields(b)] == [(1, 1), (2, 5), (3, 0)]
    assert list(agy.fields(b))[-1] == (3, 0, 9)


@pytest.mark.parametrize("bad", [b"\x0a\x05ab", b"\x08", b"\x0b\x01", b"\x08" + b"\xff" * 11, b"\x09\x01", b"\x00\x01"])
def test_fields_refuses_what_is_not_a_message(bad):
    with pytest.raises(ValueError):
        list(agy.fields(bad))


# ---- one request ---------------------------------------------------------------------
def test_a_request_gives_its_id_model_step_and_token_counts():
    r = agy.request(gen("req-1", "gemini-4-neon", step=7, inp=1200, cached=80000, out=900, thinking=300))
    assert r == {"rid": "req-1", "model": "gemini-4-neon", "step": 7, "in": 1200, "cr": 80000, "out": 900}


def test_cached_input_is_not_part_of_the_input_count():
    r = agy.request(gen(inp=10, cached=1000, out=1))
    assert (r["in"], r["cr"]) == (10, 1000)


def test_a_request_that_failed_before_using_any_token_is_nothing():
    assert agy.request(gen("req-1", model=None)) is None


def test_attempts_that_failed_first_are_not_counted_on_top():
    r = agy.request(gen("req-1", inp=100, out=10, failed=3))
    assert (r["in"], r["out"]) == (100, 10)


@pytest.mark.parametrize("blob", [b"", b"\x00\x01garbage", pb((2, "x")), pb((1, "\xff\xff")), None, "text", 5])
def test_what_cannot_be_read_is_nothing(blob):
    assert agy.request(blob) is None


def test_the_conversation_text_next_to_the_numbers_is_not_taken_apart():
    r = agy.request(gen("req-1", inp=5, out=6, prompt=b"\xff\xff\xff this is no protobuf"))
    assert (r["in"], r["out"]) == (5, 6)


def test_numbers_no_request_could_have_are_not_believed():
    assert agy.request(gen("req-1", inp=10 ** 12, out=5)) is None


def test_a_request_without_a_model_name_or_id_still_counts():
    blob = pb((1, pb((4, pb((2, 5), (3, 6))))))
    assert agy.request(blob) == {"rid": None, "model": "unknown", "step": None, "in": 5, "cr": 0, "out": 6}


# ---- one conversation file -----------------------------------------------------------
def test_reading_a_conversation_file():
    p = conv("c1", [gen("r1", step=0, inp=10, out=1), gen("r2", step=2, inp=20, out=2)], {0: T, 1: T + 30, 2: T + 60})
    reqs, last = agy.read(p)
    assert [(r["rid"], r["t"], r["in"], r["out"]) for r in reqs] == [("r1", T, 10, 1), ("r2", T + 60, 20, 2)]
    assert last == 1


def test_a_request_without_an_id_is_named_after_its_place_in_the_file():
    p = conv("c1", [gen(None, out=1)], {0: T})
    assert [r["rid"] for r in agy.read(p)[0]] == ["c1:0"]


def test_a_request_whose_step_has_no_time_has_no_time():
    p = conv("c1", [gen("r1", step=0, out=1), gen("r2", step=5, out=1), gen("r3", step=None, out=1)], {0: None})
    assert [r["t"] for r in agy.read(p)[0]] == [None, None, None]


def test_reading_on_looks_at_the_last_few_rows_again():
    """A row can be written before the answer (and its token counts) has arrived."""
    p = conv("c1", [gen(f"r{i}", out=1) for i in range(60)], {0: T})
    reqs, last = agy.read(p, 59)
    assert last == 59
    assert [r["rid"] for r in reqs] == [f"r{i}" for i in range(60 - agy.REDO, 60)]
    conv("c1", [gen("r60", out=1), gen("r61", out=1)], start=60)
    reqs, last = agy.read(p, 59)
    assert last == 61
    assert [r["rid"] for r in reqs][-2:] == ["r60", "r61"] and len(reqs) == agy.REDO + 2


def test_a_file_with_fewer_rows_than_were_read_before_is_read_from_the_start():
    p = conv("c1", [gen("r1", out=1), gen("r2", out=1), gen("r3", out=1)], {0: T})
    reqs, last = agy.read(p, 59)
    assert [r["rid"] for r in reqs] == ["r1", "r2", "r3"] and last == 2


def test_an_empty_conversation():
    p = conv("c1", [], {0: T})
    assert agy.read(p) == ([], None)
    assert agy.read(p, 7) == ([], None)


def test_rows_that_cannot_be_read_are_skipped():
    p = conv("c1", [gen("r1", out=1), b"\x00\x01garbage", None, gen("r2", out=2)], {0: T})
    reqs, last = agy.read(p)
    assert [r["rid"] for r in reqs] == ["r1", "r2"] and last == 3


@pytest.mark.parametrize("suffix", ["-journal", "-wal"])
def test_a_file_that_is_being_written_is_left_for_later(suffix):
    p = conv("c1", [gen("r1", out=1)], {0: T})
    put(p + suffix, "x")
    assert agy.read(p) is None
    os.remove(p + suffix)
    assert agy.read(p) is not None


def test_a_file_that_changed_while_it_was_read_is_left_for_later(monkeypatch):
    p = conv("c1", [gen("r1", out=1)], {0: T})
    real = sqlite3.connect

    def connect_then_write(*a, **kw):
        db = real(*a, **kw)
        os.utime(p, (T + 5000, T + 5000))              # Antigravity saved something in the meantime
        return db
    monkeypatch.setattr(sqlite3, "connect", connect_then_write)
    assert agy.read(p) is None


def test_the_file_is_opened_without_taking_a_lock():
    """Antigravity must never find its own file locked. A reader that asks for no lock still reads
    while another connection holds the write lock."""
    p = conv("c1", [gen("r1", out=1)], {0: T})
    writer = sqlite3.connect(p, isolation_level=None)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        assert [r["rid"] for r in agy.read(p)[0]] == ["r1"]
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def test_a_file_that_is_no_database_raises():
    p = put(f"{CONV}/c1.db", "this is not SQLite at all" * 100)
    with pytest.raises(sqlite3.Error):
        agy.read(p)


def test_a_path_with_odd_characters_can_be_read():
    p = conv("odd name ?#%41", [gen("r1", out=1)], {0: T})
    assert [r["out"] for r in agy.read(p)[0]] == [1]


def test_only_conversation_files_are_listed():
    conv("c2", [gen("r1", out=1)])
    conv("c1", [gen("r2", out=1)])
    put(f"{CONV}/notes.txt", "x")
    put(f"{CONV}/c1.db-journal", "x")
    os.makedirs(f"{CONV}/folder.db")
    assert agy.files() == [(f"{CONV}/c1.db", "agy", "c1"), (f"{CONV}/c2.db", "agy", "c2")]


def test_no_antigravity_no_files():
    assert agy.files() == []


# ---- who was signed in ---------------------------------------------------------------
def test_who_is_a_short_hash_of_the_address():
    assert agy.who(ONE) == agy.who(" One@Example.COM ") != agy.who(TWO)
    assert len(agy.who(ONE)) == 12 and all(c in "0123456789abcdef" for c in agy.who(ONE))


def test_the_logs_tell_who_was_signed_in_when():
    log("20261210_080000", ONE)
    log("20261210_090000", ONE)
    log("20261210_100000", TWO)
    st = {}
    assert agy.logins(st) is True
    assert st["at"] == [[T, agy.who(ONE)], [T + 2 * HOUR, agy.who(TWO)]]          # only the changes are kept
    assert agy.account(st, T - 1) == ""                                            # before the first log: nobody knows
    assert agy.account(st, T) == agy.account(st, T + 2 * HOUR - 1) == agy.who(ONE)
    assert agy.account(st, T + 2 * HOUR) == agy.account(st, T + 99 * HOUR) == agy.who(TWO)
    assert agy.account({}, T) == ""


@pytest.mark.parametrize("form", ["apply", "oauth"])
def test_either_sign_in_line_is_enough(form):
    log("20261210_080000", ONE, form)
    st = {}
    agy.logins(st)
    assert st["at"] == [[T, agy.who(ONE)]]


def test_logs_are_read_once_and_remembered_after_antigravity_deletes_them():
    log("20261210_080000", ONE)
    st = {}
    agy.logins(st)
    os.remove(f"{LOGS}/cli-20261210_080000.log")
    log("20261210_100000", TWO)
    assert agy.logins(st) is True
    assert st["at"] == [[T, agy.who(ONE)], [T + 2 * HOUR, agy.who(TWO)]]
    assert agy.logins(st) is False                                                 # nothing new: nothing to save


def test_an_older_log_that_shows_up_later_does_not_rewrite_the_past():
    log("20261210_100000", TWO)
    st = {}
    agy.logins(st)
    log("20261210_080000", ONE)
    assert agy.logins(st) is False
    assert st["at"] == [[T + 2 * HOUR, agy.who(TWO)]]


def test_a_run_that_did_not_sign_in_tells_nothing():
    log("20261210_080000", ONE)
    log("20261210_090000")                               # `agy --version`, or signed out
    st = {}
    agy.logins(st)
    assert st["at"] == [[T, agy.who(ONE)]] and st["last"] == "cli-20261210_090000.log"
    assert agy.account(st, T + 5 * HOUR) == agy.who(ONE)


def test_a_log_that_has_only_just_been_started_is_read_again():
    log("20261210_080000", ONE)
    log("20261210_090000")                               # agy is starting: the sign-in line is not there yet
    log("20261210_090010", ONE)
    st = {}
    agy.logins(st, now=T + HOUR + 30)
    assert st["last"] == "cli-20261210_080000.log"       # stops in front of the unfinished one
    log("20261210_090000", TWO)
    assert agy.logins(st, now=T + HOUR + 40) is True
    assert st["at"] == [[T, agy.who(ONE)], [T + HOUR, agy.who(TWO)], [T + HOUR + 10, agy.who(ONE)]]
    assert st["last"] == "cli-20261210_090010.log"


def test_other_files_in_the_log_folder_are_ignored():
    log("20261210_080000", ONE)
    put(f"{LOGS}/cli-20261210_090000.txt", f"OAuth: authenticated successfully as {TWO}")
    put(f"{LOGS}/cli-latest.log", f"OAuth: authenticated successfully as {TWO}")
    put(f"{LOGS}/cli-20269999_999999.log", f"OAuth: authenticated successfully as {TWO}")     # no such day
    st = {}
    agy.logins(st)
    assert st["at"] == [[T, agy.who(ONE)]]


def test_no_address_is_kept():
    log("20261210_080000", ONE)
    st = {}
    agy.logins(st)
    assert "@" not in json.dumps(st) and "example" not in json.dumps(st)


def test_no_log_folder():
    st = {}
    assert agy.logins(st) is False and agy.account(st, T) == ""


def test_a_state_that_makes_no_sense_starts_over():
    log("20261210_080000", ONE)
    for st in ({"last": 5, "at": "x"}, {"at": [[1]]}, {"last": "cli-20261210_090000.log", "at": [["a", "b"]]}):
        agy.logins(st)
        assert st["at"] == [[T, agy.who(ONE)]], st


# ---- into the token log --------------------------------------------------------------
def test_antigravity_requests_reach_the_token_log():
    conv("c1", [gen("r1", "gemini-4-neon", 0, inp=1000, cached=5000, out=200, thinking=50),
                gen("r2", "claude-sonnet-5-5-high", 1, inp=10, out=20)], {0: T, 1: T + 24 * HOUR})
    assert tokens.scan() == {"files": 1, "requests": 2}
    assert got() == {("2026-12-10", "未知", "gemini-4-neon"): (1, 1000, 5000, 200),
                     ("2026-12-11", "未知", "claude-sonnet-5-5-high"): (1, 10, 0, 20)}


def test_the_api_price_of_antigravity_usage():
    conv("c1", [gen("r1", "gemini-4-neon", 0, inp=1_000_000, cached=2_000_000, out=100_000),
                gen("r2", "claude-sonnet-5-5-high", 0, inp=1_000_000, cached=1_000_000, out=1_000_000),
                gen("r3", "gemini-4-argon-trial", 0, inp=1_000_000, out=1_000_000)], {0: T})
    tokens.scan()
    cost = {r["model"]: r["cost"] for r in tokens.rows()}
    assert cost["gemini-4-neon"] == pytest.approx(3 + 2 * 0.15 + 0.1 * 15)
    assert cost["claude-sonnet-5-5-high"] == pytest.approx(2 + 0.10 + 10)          # priced as claude-sonnet-5-5
    assert cost["gemini-4-argon-trial"] is None                                     # not on any price list


def test_a_price_that_changes_with_the_new_year_follows_the_day_of_the_request():
    new_year = calendar.timegm((2027, 1, 1, 0, 0, 0))
    conv("c1", [gen("r1", "gemini-3.8-flash", 0, out=1_000_000), gen("r2", "gemini-3.8-flash", 1, out=1_000_000)],
         {0: new_year - 1, 1: new_year})
    tokens.scan()
    assert {r["day"]: r["cost"] for r in tokens.rows()} == {"2026-12-31": pytest.approx(3.75), "2027-01-01": pytest.approx(7.50)}


def test_a_long_prompt_is_marked_on_the_models_priced_by_length():
    conv("c1", [gen("r1", "gemini-3.1-pro-preview", 0, inp=1000, cached=199_000, out=1),
                gen("r2", "gemini-3.1-pro-preview", 0, inp=1001, cached=199_000, out=1),
                gen("r3", "gemini-4-neon", 0, inp=900_000, out=1)], {0: T})
    tokens.scan()
    assert sorted((r["model"], r["variant"], r["n"]) for r in tokens.rows()) == [
        ("gemini-3.1-pro-preview", "", 1), ("gemini-3.1-pro-preview", "long", 1), ("gemini-4-neon", "", 1)]


def test_scanning_again_counts_nothing_twice():
    conv("c1", [gen("r1", out=5)], {0: T})
    tokens.scan()
    assert tokens.scan() == {"files": 0, "requests": 0}
    assert got() == {("2026-12-10", "未知", "gemini-4-neon"): (1, 0, 0, 5)}


def test_requests_added_to_a_conversation_are_counted_once_each():
    conv("c1", [gen(f"r{i}", out=1) for i in range(30)], {0: T})
    tokens.scan()
    conv("c1", [gen("r30", out=1), gen("r31", out=1)], start=30)
    assert tokens.scan() == {"files": 1, "requests": 2}
    assert got() == {("2026-12-10", "未知", "gemini-4-neon"): (32, 0, 0, 32)}


def test_a_request_whose_numbers_arrive_later_is_counted_when_they_do():
    conv("c1", [gen("r1", out=1), gen("r2", model=None)], {0: T})
    assert tokens.scan()["requests"] == 1
    conv("c1", [gen("r2", out=7)], start=1)
    assert tokens.scan()["requests"] == 1
    assert got() == {("2026-12-10", "未知", "gemini-4-neon"): (2, 0, 0, 8)}


def test_the_same_request_in_two_files_counts_once():
    conv("c1", [gen("r1", out=5)], {0: T})
    conv("c2", [gen("r1", out=5), gen("r2", out=1)], {0: T})
    assert got() == {("2026-12-10", "未知", "gemini-4-neon"): (2, 0, 0, 6)}


def test_a_conversation_that_is_being_written_is_counted_once_it_is_saved():
    p = conv("c1", [gen("r1", out=5)], {0: T})
    put(p + "-journal", "x")
    assert tokens.scan() == {"files": 0, "requests": 0}
    os.remove(p + "-journal")
    assert tokens.scan() == {"files": 1, "requests": 1}


def test_a_file_replaced_by_another_is_read_from_the_start():
    p = conv("c1", [gen(f"r{i}", out=1) for i in range(40)], {0: T})
    tokens.scan()
    os.rename(p, p + ".old")
    conv("c1", [gen("n1", out=100)], {0: T})
    assert tokens.scan()["requests"] == 1
    assert got() == {("2026-12-10", "未知", "gemini-4-neon"): (41, 0, 0, 140)}


def test_a_request_without_a_time_takes_the_time_of_the_one_before_it():
    conv("c1", [gen("r1", step=0, out=1), gen("r2", step=9, out=2)], {0: T + 48 * HOUR})
    assert got() == {("2026-12-12", "未知", "gemini-4-neon"): (2, 0, 0, 3)}


def test_a_request_without_any_time_takes_the_day_the_file_was_saved():
    p = conv("c1", [gen("r1", step=None, out=1)])
    os.utime(p, (T + 72 * HOUR, T + 72 * HOUR))
    assert got() == {("2026-12-13", "未知", "gemini-4-neon"): (1, 0, 0, 1)}


def test_broken_files_do_not_stop_the_scan():
    put(f"{CONV}/broken.db", "this is not SQLite at all" * 100)
    db = sqlite3.connect(f"{CONV}/other.db")              # a database, but not a conversation
    db.execute("CREATE TABLE t (x)")
    db.commit()
    db.close()
    conv("c1", [b"\x00garbage", gen("r1", out=5)], {0: T})
    put(main_file(), owner(), msg("m1", out=3))
    assert tokens.scan()["requests"] == 2
    assert got() == {("2026-12-10", "未知", "gemini-4-neon"): (1, 0, 0, 5)}
    assert tokens.scan() == {"files": 0, "requests": 0}


# ---- which account -------------------------------------------------------------------
def test_requests_go_to_whoever_was_signed_in_at_the_time():
    log("20261210_070000", ONE)
    log("20261210_090000", TWO)
    record("home", ONE)
    record("work", TWO)
    conv("c1", [gen("r0", step=0, out=1), gen("r1", step=1, out=2), gen("r2", step=2, out=4)],
         {0: T - 2 * HOUR, 1: T, 2: T + 2 * HOUR})
    assert out_by_account() == {"未知": 1, "home": 2, "work": 4}


def test_an_address_no_saved_account_has_shows_part_of_its_hash():
    log("20261210_070000", ONE)
    conv("c1", [gen("r1", out=1)], {0: T})
    assert out_by_account() == {"未知·" + agy.who(ONE)[:6]: 1}
    record("home", ONE)                                  # saved later: the old requests get the name
    assert out_by_account() == {"home": 1}


def test_the_account_of_old_requests_survives_the_logs_being_deleted():
    log("20261210_070000", ONE)
    record("home", ONE)
    conv("c1", [gen("r1", out=1)], {0: T})
    tokens.scan()
    os.remove(f"{LOGS}/cli-20261210_070000.log")
    conv("c1", [gen("r2", out=2)], start=1)
    assert out_by_account() == {"home": 3}


def test_a_renamed_account_keeps_its_antigravity_records():
    log("20261210_070000", ONE)
    record("work", ONE)
    conv("c1", [gen("r1", out=1)], {0: T})
    tokens.scan()
    os.remove(f"{RECORDS}/work.json")
    record("office", ONE)                                # agy-account rename moves the record
    assert tokens.rename("agy", "work", "office") == 1
    assert out_by_account() == {"office": 1}


def test_the_account_list_shown_by_the_commands_names_the_accounts_too(monkeypatch):
    from ai_usage_bar import agy as accounts
    monkeypatch.setattr(accounts, "saved", lambda: {"home": ONE, "work": TWO})
    monkeypatch.setattr(accounts, "current", lambda a=None: (None, None))
    log("20261210_070000", TWO)
    conv("c1", [gen("r1", out=1)], {0: T})
    tokens.scan()
    accounts.usage_rows()
    assert out_by_account() == {"work": 1}


def test_the_ledger_holds_no_address_and_no_conversation_text():
    log("20261210_070000", ONE)
    record("home", ONE)
    conv("c1", [gen("r1", out=1)], {0: T})
    tokens.scan()
    raw = open(tokens.DB, "rb").read()
    assert b"example.com" not in raw and b"one@" not in raw and SECRET not in raw
    assert agy.who(ONE).encode() in raw


def test_claude_and_codex_are_untouched_by_antigravity_names():
    write_config({"claude": {"default": "home"}})
    record("home", ONE)
    put(main_file(), owner(), msg("m1", out=3))
    tokens.scan()
    assert [(r["tool"], r["account"]) for r in tokens.rows()] == [("claude", "未知·aaaaaa")]


# ---- ai-usage tokens -----------------------------------------------------------------
@pytest.fixture
def recent(file_secrets):
    """Usage of the last hour. Antigravity: `home` on Neon ($4.80), on Claude ($10) and on a model without a price,
    and one request from before the logs begin ($15). Claude Code: one request ($20)."""
    now = int(time.time())
    write_config({"claude": {"default": "main"}})
    native_login()
    put(main_file(), owner(), msg("m1", iso(now - 600), out=1_000_000))
    log(stamp(now - 3000), ONE)
    record("home", ONE)
    conv("c1", [gen("r0", "gemini-4-neon", 0, out=1_000_000),
                gen("r1", "gemini-4-neon", 1, inp=1_000_000, cached=2_000_000, out=100_000),
                gen("r2", "claude-sonnet-5-5-high", 1, out=1_000_000),
                gen("r3", "gemini-4-argon-trial", 1, out=5)], {0: now - 3600, 1: now - 600})


def stamp(t):
    return time.strftime("%Y%m%d_%H%M%S", time.gmtime(t))          # these tests run in UTC


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def show(capsys, *argv):
    tokens.main(list(argv))
    return capsys.readouterr().out


def lines(text, *needles):
    return [l.split() for l in text.splitlines() if all(n in l for n in needles)]


def test_the_table_has_a_section_for_antigravity(capsys, recent):
    text = show(capsys)
    assert text.index("Claude Code") < text.index("Antigravity")
    assert lines(text, "claude-sonnet-5-5-high") == [["home", "claude-sonnet-5-5-high", "1", "—", "—", "—", "1.0M", "$10.00"]]
    assert ["gemini-4-neon", "1", "1.0M", "—", "2.0M", "100.0K", "$4.80"] in lines(text, "gemini-4-neon")
    assert ["未知", "gemini-4-neon", "1", "—", "—", "—", "1.0M", "$15.00"] in lines(text, "gemini-4-neon")
    assert lines(text, "合計")[0][-1] == "$49.80"


def test_the_notes_say_what_the_antigravity_numbers_are(capsys, recent):
    text = show(capsys)
    assert len(lines(text, "Antigravity", "試驗性")) == 1
    assert len(lines(text, "沒有價格的模型", "gemini-4-argon-trial")) == 1
    assert len(lines(text, "Antigravity", "未知", "log")) == 1           # why the early request has no account
    assert "ai-usage --fresh" not in text                                 # that advice is for Claude accounts


def test_without_antigravity_usage_nothing_is_said_about_it(capsys, recent):
    text = show(capsys, "--tool", "claude")
    assert "Antigravity" not in text and lines(text, "合計")[0][-1] == "$20.00"


def test_tool_agy_shows_antigravity_alone(capsys, recent):
    d = json.loads(show(capsys, "--tool", "agy", "--json"))
    assert {r["tool"] for r in d["rows"]} == {"agy"} and sum(r["requests"] for r in d["rows"]) == 4
    by = {(r["account"], r["model"]): r for r in d["rows"]}
    neon = by[("home", "gemini-4-neon")]
    assert (neon["input"], neon["cache_read"], neon["output"], neon["cache_write"], neon["cache_write_1h"]) == (
        1_000_000, 2_000_000, 100_000, 0, 0)
    assert neon["cost"] == pytest.approx(4.80)
    assert by[("未知", "gemini-4-neon")]["cost"] == pytest.approx(15)
    assert by[("home", "claude-sonnet-5-5-high")]["cost"] == pytest.approx(10)
    assert by[("home", "gemini-4-argon-trial")]["cost"] is None


def test_an_antigravity_login_that_was_never_saved_is_explained(capsys, file_secrets):
    now = int(time.time())
    log(stamp(now - 3000), TWO)
    conv("c1", [gen("r1", out=5)], {0: now - 600})
    text = show(capsys)
    assert lines(text, "未知·" + agy.who(TWO)[:6], "gemini-4-neon")
    assert len(lines(text, "Antigravity", "未知·xxxxxx", "agy-usage")) == 1
    assert "ai-usage --fresh" not in text and "statusline" not in text


def test_the_usage_text_names_the_three_tools():
    with pytest.raises(SystemExit) as e:
        tokens.main(["--tool", "nope"])
    assert "claude|codex|agy" in str(e.value) and "還沒有" not in str(e.value)


def test_nothing_recorded_yet_mentions_antigravity(capsys, file_secrets):
    assert "Antigravity" in show(capsys, "--all")
