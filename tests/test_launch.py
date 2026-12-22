"""Pieces of the launch logic that can be checked without starting a tool. The full flows (claude-as, codex-alt,
ai-auto … through the zsh / bash / fish functions) are in tests/e2e/."""
import os, subprocess, sys

import pytest

from ai_usage_bar import codex, launch
from conftest import HOME, ROOT


@pytest.mark.parametrize("names, current, expected", [
    (["a", "b", "c"], "a", "b"), (["a", "b", "c"], "c", "a"), (["a", "b", "c"], "", "a"),
    (["a", "b", "c"], "gone", "a"), (["only"], "only", "only")])
def test_next_account(names, current, expected):
    assert launch._next(names, current) == expected


def test_codex_sync_links_everything_but_the_login():
    """An extra Codex account has its own auth.json; config, sessions, history… are links to ~/.codex,
    so `codex-alt resume --last` continues the same conversation."""
    main = f"{HOME}/.codex"
    os.makedirs(f"{main}/sessions")
    for name, text in (("auth.json", "native login"), ("config.toml", 'model = "x"'), ("history.jsonl", "")):
        open(f"{main}/{name}", "w").write(text)
    account = f"{HOME}/.codex-accounts/work"
    codex.sync(account)
    assert not os.path.lexists(f"{account}/auth.json"), "the login is never shared"
    assert os.path.islink(f"{account}/config.toml") and open(f"{account}/config.toml").read() == 'model = "x"'
    assert os.path.islink(f"{account}/sessions") and os.path.isdir(f"{account}/sessions")
    open(f"{account}/auth.json", "w").write("work login")
    open(f"{main}/new-file", "w").close()
    codex.sync(account)                                    # running it again picks up new files, keeps the login
    assert os.path.islink(f"{account}/new-file") and open(f"{account}/auth.json").read() == "work login"
    assert open(f"{main}/auth.json").read() == "native login"


def run(*args, env=None):
    e = dict(os.environ, PATH=os.path.join(ROOT, "tests", "fakebin") + os.pathsep + os.environ["PATH"])
    e.update(env or {})
    return subprocess.run([sys.executable, os.path.join(ROOT, "bin", "ai-usage"), *args], env=e,
                          capture_output=True, text=True)


@pytest.mark.parametrize("args", [["as"], ["as", "nope", "x"], ["alt"], ["alt", "nope"], ["auto", "nope"], ["native"],
                                  ["native", "agy"], ["add"], ["add", "nope", "x"], ["rename"], ["rename", "nope"]])
def test_bad_tool_prints_usage(args):
    r = run(*args)
    assert r.returncode == 1 and r.stdout == "" and r.stderr.startswith(f"用法：ai-usage {args[0]} <")


def test_auto_usage_lists_all():
    assert "claude|codex|agy|all" in run("auto", "x").stderr


def test_native_claude_and_codex_run_the_real_command():
    r = run("native", "claude", "-p", "a b", "--help")
    assert r.returncode == 0 and r.stdout == "CLAUDE acct=personal tok=none args=-p a b --help\n"
    assert open(f"{HOME}/.claude/.current-account").read() == "personal\n"
    r = run("native", "codex", "exec", "hi")
    assert r.stdout == "CODEX home=native args=exec hi\n"
    assert open(f"{HOME}/.codex-accounts/.current").read().strip() == "personal"


def test_native_claude_keeps_an_outer_token():
    """Plain `claude` inside a session started by claude-as stays on that session's account."""
    r = run("native", "claude", env={"CLAUDE_CODE_OAUTH_TOKEN": "outer"})
    assert r.stdout == "CLAUDE acct=personal tok=outer args=\n"


def test_exit_status_is_the_tools():
    assert run("native", "claude", env={"FAKE_EXIT": "7"}).returncode == 7


def test_tool_not_installed(tmp_path):
    env = {"PATH": f"{os.path.dirname(sys.executable)}:/usr/bin:/bin"}
    e = dict(os.environ)
    e.update(env)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "ai-usage"), "native", "claude"], env=e,
                       capture_output=True, text=True)
    if "CLAUDE" in r.stdout or r.returncode == 0:
        pytest.skip("a real claude is installed in a system directory")
    assert r.returncode == 127 and "找不到 claude 指令" in r.stderr


def test_arguments_after_the_tool_belong_to_the_tool():
    """`claude --help` must reach claude, not print ai-usage's own help."""
    r = run("native", "claude", "--help")
    assert r.stdout == "CLAUDE acct=personal tok=none args=--help\n"
    r = run("native", "claude", "-h")
    assert r.stdout == "CLAUDE acct=personal tok=none args=-h\n"


def test_as_without_an_account_lists_them():
    r = run("as", "codex")
    assert r.returncode == 1 and "用法：codex-as <帳號名>" in r.stderr and "  personal" in r.stderr
    r = run("as", "codex", "-c")
    assert r.returncode == 1 and "用法：codex-as <帳號名>" in r.stderr, "forgot the account: -c is not an account"


def test_codex_as_unknown_account():
    r = run("as", "codex", "nope", "resume")
    assert r.returncode == 1 and r.stdout == "" and "沒有帳號 nope" in r.stderr
    assert not os.path.exists(f"{HOME}/.codex-accounts/nope")


def test_codex_as_native_drops_codex_home():
    r = run("as", "codex", "personal", "x", env={"CODEX_HOME": "/somewhere/else"})
    assert r.stdout == "CODEX home=native args=x\n"


def test_codex_login_creates_the_account_then_as_uses_it():
    os.makedirs(f"{HOME}/.codex")
    open(f"{HOME}/.codex/config.toml", "w").write('model = "x"')
    r = run("add", "codex", "work")
    assert r.returncode == 0 and r.stdout == f"CODEX login home={HOME}/.codex-accounts/work\n"
    assert os.path.islink(f"{HOME}/.codex-accounts/work/config.toml")
    assert not os.path.exists(f"{HOME}/.codex-accounts/.current"), "signing in does not change the current account"
    r = run("as", "codex", "work", "resume", "--last")
    assert r.stdout == f"CODEX home={HOME}/.codex-accounts/work args=--no-daemon resume --last\n"
    assert open(f"{HOME}/.codex-accounts/.current").read().strip() == "work"
    r = run("as", "codex", "work", "logout")
    assert r.stdout == f"CODEX home={HOME}/.codex-accounts/work args=logout\n", "no --no-daemon for login / logout"
    r = run("alt", "codex", "x")
    assert r.stdout == "CODEX home=native args=x\n" and "Codex 帳號：work → personal" in r.stderr
    r = run("alt", "codex")
    assert "Codex 帳號：personal → work" in r.stderr


@pytest.mark.parametrize("name", ["a/b", ".x", "-x", "a b"])
def test_codex_add_rejects_bad_names(name):
    r = run("add", "codex", name)
    assert r.returncode != 0 and "CODEX" not in r.stdout
    assert not os.path.exists(f"{HOME}/.codex-accounts")


def test_agy_needs_macos():
    r = run("as", "agy", "work")
    if sys.platform == "darwin":
        pytest.skip("covered by tests/e2e on macOS")
    assert r.returncode == 1 and "只支援 macOS" in r.stderr
