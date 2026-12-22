"""`aub`: one short command for everything. It is the same program as `ai-usage`; the older names keep working and
keep their own wording. What the shells do with it (functions, Tab) is in tests/e2e/launch.sh."""
import json, os, re, subprocess, sys, time

import pytest

from ai_usage_bar import __version__
from conftest import FAKEBIN, HOME, ROOT, write_config


def run(name, *args, **env):
    e = dict(os.environ, PATH=FAKEBIN + os.pathsep + os.environ["PATH"], NO_COLOR="1", **env)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", name), *args], env=e, capture_output=True, text=True)
    assert "Traceback" not in r.stderr, r.stderr
    return r


def test_same_program_under_its_own_name():
    assert run("aub", "--version").stdout == f"aub {__version__}\n"
    assert run("ai-usage", "--version").stdout == f"ai-usage {__version__}\n", "other programs read this line"
    assert run("aub", "init", "zsh").stdout == run("ai-usage", "init", "zsh").stdout


def test_every_way_of_installing_brings_aub():
    assert os.access(os.path.join(ROOT, "bin", "aub"), os.X_OK)
    read = lambda name: open(os.path.join(ROOT, name), encoding="utf-8").read()
    assert 'aub = "ai_usage_bar.cli:main"' in read("pyproject.toml")
    for script in ("install.sh", "uninstall.sh"):
        assert re.search(r"^ *for f in aub ai-usage claude-usage codex-usage agy-account\b", read(script), re.M), script


def test_help_is_about_aub_and_names_the_older_commands():
    for lang in ("zh", "en"):
        text = run("aub", "--help", AI_USAGE_LANG=lang).stdout
        for sub in ("as <", "alt <", "auto [", "add <", "rename <", "pick", "watch", "line", "statusline", "log",
                    "tokens", "init", "version"):
            assert f"\n  aub {sub}" in text, (lang, sub)
        assert "ai-usage" in text and "claude-as" in text and "ai-auto" in text


@pytest.mark.parametrize("args, old, new", [
    (["as", "claude"], "用法：claude-as <帳號名>", "用法：aub as claude <帳號名>"),
    (["as", "codex"], "用法：codex-as <帳號名>", "用法：aub as codex <帳號名>"),
    (["as", "claude", "nope"], "新增：claude-add nope", "新增：aub add claude nope"),
    (["as", "codex", "nope"], "新增請用：codex-add nope", "新增請用：aub add codex nope"),
    (["add", "claude"], "用法：claude-add <名稱>", "用法：aub add claude <名稱>"),
    (["rename", "claude"], "用法：claude-rename <舊名> <新名>", "用法：aub rename claude <舊名> <新名>"),
    (["as", "x"], "用法：ai-usage as <claude|codex|agy>", "用法：aub as <claude|codex|agy>")])
def test_hints_use_the_name_that_was_typed(file_secrets, args, old, new):
    r = run("ai-usage", *args)
    assert r.returncode == 1 and old in r.stderr
    r = run("aub", *args)
    assert r.returncode == 1 and new in r.stderr and not re.search(r"(claude|codex)-(as|add|rename)", r.stderr)


def test_hints_in_the_tables():
    assert "codex-as personal login" in run("codex-usage").stdout
    assert "codex-as personal login" in run("ai-usage").stdout
    assert "aub as codex personal login" in run("aub").stdout


def test_status_line_set_up_through_aub_can_be_removed_again():
    """What goes into Claude Code's settings is always `ai-usage`: that is how both --uninstall and uninstall.sh
    recognise it. Here ai-usage is not on PATH, so the path comes from the running program."""
    os.makedirs(f"{HOME}/.claude", exist_ok=True)
    env = dict(os.environ, PATH="/usr/bin:/bin")
    call = lambda flag: subprocess.run([sys.executable, os.path.join(ROOT, "bin", "aub"), "statusline", flag],
                                       env=env, capture_output=True, text=True, check=True)
    call("--install")
    command = json.load(open(f"{HOME}/.claude/settings.json"))["statusLine"]["command"]
    assert command == os.path.join(ROOT, "bin", "ai-usage") + " statusline"
    call("--uninstall")
    assert "statusLine" not in json.load(open(f"{HOME}/.claude/settings.json"))


@pytest.mark.parametrize("installed, hint", [(True, "aub auto claude -c（work）"), (False, "claude-auto -c（work）")])
def test_status_line_suggests_a_command_that_exists(tmp_path, installed, hint):
    """`aub` works without the shell functions, `claude-auto` does not; installs from before 1.9.0 may lack `aub`."""
    now = int(time.time())
    window = lambda used: {"pct": used, "resetsAt": now + 9000}
    os.makedirs(f"{HOME}/.cache/ai-usage")
    json.dump({"work": {"at": now, "r": {"h5": window(5.0), "d7": window(10.0)}}},
              open(f"{HOME}/.cache/ai-usage/claude-usage.json", "w"))
    if installed:
        os.symlink(os.path.join(ROOT, "bin", "aub"), tmp_path / "aub")
    live = {"rate_limits": {"five_hour": {"used_percentage": 95, "resets_at": now + 9000},
                            "seven_day": {"used_percentage": 38, "resets_at": now + 80000}}}
    env = dict(os.environ, PATH=f"{tmp_path}:/usr/bin:/bin", NO_COLOR="1", AI_USAGE_ACCOUNT="personal")
    out = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "ai-usage"), "statusline"], input=json.dumps(live),
                         env=env, capture_output=True, text=True, check=True).stdout
    assert f"/exit 後 {hint}" in out


# ---- aub rename -------------------------------------------------------------------------
def test_rename_codex():
    os.makedirs(f"{HOME}/.codex-accounts/work")
    json.dump({"tokens": {"access_token": "work"}}, open(f"{HOME}/.codex-accounts/work/auth.json", "w"))
    write_config({"codex": {"default": "personal", "order": ["personal", "work"]}})
    r = run("aub", "rename", "codex", "work", "team")
    assert r.returncode == 0, r.stderr
    assert os.path.isdir(f"{HOME}/.codex-accounts/team") and run("codex-usage", "--list").stdout == "personal\nteam\n"


def test_rename_the_native_claude_login():
    write_config({"claude": {"default": "personal", "order": ["personal"]}})
    assert run("aub", "rename", "claude", "personal", "main").returncode == 0
    assert run("claude-usage", "--default").stdout == "main\n"


@pytest.mark.parametrize("args", [["work"], ["a", "b", "c"], ["nope", "x"], ["personal", "bad/name"]])
def test_rename_refuses(args):
    r = run("aub", "rename", "codex", *args)
    assert r.returncode == 1 and r.stderr.strip() and run("codex-usage", "--list").stdout == "personal\n"


# ---- aub auto ----------------------------------------------------------------------------
@pytest.fixture
def quota(fake_curl):
    """Codex is the only tool with quota left."""
    os.makedirs(f"{HOME}/.codex")
    json.dump({"tokens": {"access_token": "native"}}, open(f"{HOME}/.codex/auth.json", "w"))
    window = lambda used, span: {"used_percent": used, "limit_window_seconds": span, "reset_at": 4102444800}
    (fake_curl / "codex-native.json").write_text(json.dumps({"plan_type": "plus", "rate_limit": {
        "primary_window": window(5, 18000), "secondary_window": window(40, 604800)}}))
    write_config({"auto": {"tools": ["codex"]}})


@pytest.mark.parametrize("args, passed", [([], ""), (["-c", "x"], "-c x"), (["all", "hi"], "hi"), (["codex", "hi"], "hi")])
def test_auto_without_a_tool_compares_every_tool(quota, args, passed):
    r = run("aub", "auto", *args)
    assert r.returncode == 0 and r.stdout == f"CODEX home=native args={passed}\n", r.stderr
    if args[:1] != ["codex"]:
        assert "→ 使用 aub as codex personal" in r.stderr
        assert "→ 使用 codex-as personal" in run("ai-usage", "auto", *args).stderr


@pytest.mark.parametrize("args", [["--help"], ["-h"], ["cluade"]])
def test_auto_with_something_that_is_not_a_tool_opens_nothing(quota, args):
    r = run("aub", "auto", *args)
    assert r.returncode == 1 and r.stdout == "" and "用法：aub auto" in r.stderr
