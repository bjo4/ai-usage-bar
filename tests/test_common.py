"""Shared helpers: config file handling, the curl wrapper, language detection, account names, the usage log."""
import json, os, plistlib, subprocess, sys

import pytest

from ai_usage_bar import common
from conftest import HOME, ROOT, write_config


# ---- config ----------------------------------------------------------------------
@pytest.mark.parametrize("content", [None, "", "{ broken", "[]", '"text"', '{"claude": "x"}', '{"claude": []}',
                                     '{"claude": {"default": 5, "order": "a", "weights": [1]}}',
                                     '{"claude": {"default": "", "order": null, "weights": null}}'])
def test_config_survives_bad_files(content):
    if content is not None:
        os.makedirs(os.path.dirname(common.CONFIG), exist_ok=True)
        open(common.CONFIG, "w").write(content)
    assert common.config("claude") == {"default": "personal", "order": [], "weights": {}}


def test_config_reads_values():
    write_config({"claude": {"default": "home", "order": ["work", "home"], "weights": {"work": 5}}})
    assert common.config("claude") == {"default": "home", "order": ["work", "home"], "weights": {"work": 5}}
    assert common.config("codex")["default"] == "personal"


def test_ordered():
    assert common.ordered(["a", "b", "c"], ["c", "x", "a"]) == ["c", "a", "b"]


# ---- curl: credentials go in on stdin, never on the command line -------------------
def test_curl_sends_headers_on_stdin(fake_curl):
    (fake_curl / "codex-SECRET-TOKEN.json").write_text('{"ok": true}')
    out, err = common.curl(["-w", "\n%{http_code}", "https://chatgpt.com/backend-api/wham/usage"],
                           {"Authorization": "Bearer SECRET-TOKEN", "User-Agent": "test"})
    assert out == '{"ok": true}\n200'
    argv = (fake_curl / "argv.log").read_text()
    assert "SECRET-TOKEN" not in argv and "Authorization" not in argv
    assert "-K -" in argv
    assert 'header = "Authorization: Bearer SECRET-TOKEN"' in (fake_curl / "stdin.log").read_text()


def test_curl_escapes_quotes_and_backslashes(fake_curl):
    common.curl(["https://chatgpt.com/backend-api/wham/usage"], {"X-Test": 'a"b\\c'})
    assert 'header = "X-Test: a\\"b\\\\c"' in (fake_curl / "stdin.log").read_text()


@pytest.mark.parametrize("value", ["a\nb", "a\rb"])
def test_curl_rejects_line_breaks(fake_curl, value):
    """A line break would start a second line in curl's config, i.e. an injected option."""
    with pytest.raises(ValueError):
        common.curl(["https://chatgpt.com/backend-api/wham/usage"], {"X-Test": value})
    assert not (fake_curl / "argv.log").exists()


# ---- interface language ------------------------------------------------------------
@pytest.fixture
def lang_env(monkeypatch):
    for k in ("AI_USAGE_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def test_lang_defaults_to_english(lang_env):
    assert common._lang() == "en"


@pytest.mark.parametrize("env, expected", [
    ({"LANG": "zh_TW.UTF-8"}, "zh"), ({"LANG": "zh_CN.UTF-8"}, "zh"), ({"LANG": "en_US.UTF-8"}, "en"),
    ({"LANG": "ja_JP.UTF-8"}, "en"), ({"LANG": "zh_TW.UTF-8", "LC_ALL": "en_US.UTF-8"}, "en"),
    ({"LANG": "en_US.UTF-8", "LC_MESSAGES": "zh_TW.UTF-8"}, "zh"),
    ({"LANG": "en_US.UTF-8", "AI_USAGE_LANG": "zh"}, "zh"), ({"LANG": "zh_TW.UTF-8", "AI_USAGE_LANG": "en"}, "en"),
    ({"LANG": "zh_TW.UTF-8", "AI_USAGE_LANG": "klingon"}, "zh"), ({"AI_USAGE_LANG": " ZH-Hant "}, "zh"),
])
def test_lang_from_environment(lang_env, env, expected):
    for k, v in env.items():
        lang_env.setenv(k, v)
    assert common._lang() == expected


def test_lang_config_beats_locale_and_env_beats_config(lang_env):
    lang_env.setenv("LANG", "en_US.UTF-8")
    write_config({"lang": "zh"})
    assert common._lang() == "zh"
    lang_env.setenv("AI_USAGE_LANG", "en")
    assert common._lang() == "en"


@pytest.mark.parametrize("bad", ['{"lang": 5}', '{"lang": "fr"}', "[]", "{ broken"])
def test_lang_ignores_unusable_config(lang_env, bad):
    os.makedirs(os.path.dirname(common.CONFIG), exist_ok=True)
    open(common.CONFIG, "w").write(bad)
    lang_env.setenv("LANG", "zh_TW.UTF-8")
    assert common._lang() == "zh"


@pytest.mark.skipif(not common.IS_MAC, reason="macOS language preference")
@pytest.mark.parametrize("locale", [None, "C", "C.UTF-8", "POSIX"])
def test_lang_falls_back_to_macos_preference(lang_env, locale):
    """A terminal that says nothing about language (unset, or C) follows the macOS language list."""
    if locale:
        lang_env.setenv("LANG", locale)
    os.makedirs(f"{HOME}/Library/Preferences")
    with open(f"{HOME}/Library/Preferences/.GlobalPreferences.plist", "wb") as f:
        plistlib.dump({"AppleLanguages": ["zh-Hant-TW", "en-TW"]}, f)
    assert common._lang() == "zh"
    with open(f"{HOME}/Library/Preferences/.GlobalPreferences.plist", "wb") as f:
        plistlib.dump({"AppleLanguages": ["en-TW", "zh-Hant-TW"]}, f)
    assert common._lang() == "en"


@pytest.mark.parametrize("lang, expected", [("zh", "一次看"), ("en", "See the usage")])
def test_help_follows_the_language(lang, expected):
    env = dict(os.environ, AI_USAGE_LANG=lang)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "ai-usage"), "--help"], env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.startswith(expected)


# ---- account names -----------------------------------------------------------------
@pytest.mark.parametrize("name", ["work", "team-max", "a.b_c", "A1", "x" * 64])
def test_check_name_accepts(name):
    assert common.check_name(name) == name


@pytest.mark.parametrize("name", ["", None, ".hidden", "-x", "a/b", "../x", "a b", 'a"b', "a\\b", "a\nb", "x" * 65])
def test_check_name_rejects(name):
    with pytest.raises(SystemExit):
        common.check_name(name)


def test_check_name_unicode_only_off_macos(monkeypatch):
    """macOS: `security dump-keychain` cannot list non-ASCII item names, so such an account would vanish."""
    monkeypatch.setattr(common, "IS_MAC", True)
    with pytest.raises(SystemExit):
        common.check_name("團隊")
    monkeypatch.setattr(common, "IS_MAC", False)
    assert common.check_name("團隊") == "團隊"


# ---- stored tokens (file backend) ------------------------------------------------------
def test_file_secrets_roundtrip(file_secrets):
    common.secret_set("claude-token-work", "sk-ant-oat01-FAKE")
    path = os.path.join(common.TOKEN_DIR, "claude-token-work")
    assert common.secret_get("claude-token-work") == "sk-ant-oat01-FAKE"
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    assert oct(os.stat(common.TOKEN_DIR).st_mode & 0o777) == "0o700"
    assert common.secret_list("claude-token-") == ["work"]
    assert common.secret_delete("claude-token-work") and common.secret_get("claude-token-work") is None
    assert not common.secret_delete("claude-token-work")


@pytest.mark.parametrize("value", ['a"b', "a\nb", "a\\b"])
def test_secret_set_refuses_odd_values(file_secrets, value):
    with pytest.raises(SystemExit):
        common.secret_set("claude-token-work", value)


@pytest.mark.parametrize("service", ["../x", "a/b", ".x"])
def test_secret_paths_cannot_escape(file_secrets, service):
    with pytest.raises(ValueError):
        common.secret_get(service)


# ---- files -------------------------------------------------------------------------
def test_write_json_replaces_atomically(tmp_path):
    p = tmp_path / "a.json"
    common.write_json(str(p), {"a": 1})
    common.write_json(str(p), {"a": 2})
    assert json.loads(p.read_text()) == {"a": 2}
    assert os.listdir(tmp_path) == ["a.json"], "no temporary file is left behind"


def test_usage_log_records_changes_only():
    w = {"pct": 10.0, "resetsAt": 2000000000}
    common.log_usage("claude", "work", w, None)
    common.log_usage("claude", "work", w, None)                       # same numbers: skipped
    common.log_usage("claude", "work", {"pct": 11.0, "resetsAt": 2000000000}, None)
    common.log_usage("codex", "work", w, w)
    recs = common.read_log()
    assert [(r["tool"], r["account"], r.get("h5")) for r in recs] == [
        ("claude", "work", 10.0), ("claude", "work", 11.0), ("codex", "work", 10.0)]
    assert recs[0]["src"] == "cli" and "d7" not in recs[0] and recs[2]["d7"] == 10.0


def test_usage_log_skips_broken_lines():
    common.log_usage("claude", "work", {"pct": 10.0, "resetsAt": None}, None)
    path = os.path.join(common.LOG_DIR, sorted(f for f in os.listdir(common.LOG_DIR) if f.endswith(".jsonl"))[0])
    with open(path, "a") as f:
        f.write("this is not json\n")
    assert len(common.read_log()) == 1


def test_width_and_pad():
    assert common.width("abc") == 3 and common.width("帳號") == 4
    assert common.pad("帳號", 6) == "帳號  " and common.pad("abcdef", 3) == "abcdef"


def test_write_json_from_many_threads_at_once(tmp_path):
    """Every writer uses its own temporary file, so writing the same file at the same moment cannot fail
    or leave a half-written file behind (accounts are queried in parallel since 1.6)."""
    import json
    from concurrent.futures import ThreadPoolExecutor
    path = str(tmp_path / "shared.json")
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(lambda i: common.write_json(path, {"writer": i, "pad": "x" * 20000}), range(200)))
    assert json.load(open(path))["writer"] in range(200)
    assert [p.name for p in tmp_path.iterdir()] == ["shared.json"]


def test_write_json_that_fails_leaves_nothing_behind(tmp_path):
    path = str(tmp_path / "shared.json")
    common.write_json(path, {"ok": 1})
    with pytest.raises(TypeError):
        common.write_json(path, {"bad": object()})
    assert [p.name for p in tmp_path.iterdir()] == ["shared.json"]
    assert open(path).read() == '{"ok": 1}'
