"""The question "update now? [Y/n]": asked after the tables, by `ai-usage version` and before a tool is opened, and
only when a person is at the terminal. The commands run in a pseudo-terminal and the answers are really typed.
The copy under test looks like a `uv tool` install; the fake `uv` plays the upgrade."""
import fcntl, json, os, pty, select, signal, subprocess, termios, time

import pytest

from ai_usage_bar import update
from conftest import FAKEBIN, HOME, write_config
from test_update import install

QUESTION = "現在更新嗎？[Y/n]"
UPGRADE = """#!/bin/sh
echo "uv $*" >> "{log}"
echo 1.9.0 > "{root}/VERSION"
echo 'import sys; print("NEW CODE RUNNING", file=sys.stderr)' >> "{root}/src/ai_usage_bar/__init__.py"
"""


def at_a_terminal():
    """In the child: make the pseudo-terminal its own terminal, and let Ctrl-C work as in a shell (a test run
    started in the background with `&` would pass on "ignore Ctrl-C")."""
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    signal.signal(signal.SIGINT, signal.SIG_DFL)


class Old:
    """An installed 1.2.0 while 1.9.0 is the latest release."""
    def __init__(self, tmp_path, fake_curl):
        self.curl, self.log = fake_curl, tmp_path / "uv.log"
        self.root = install(str(tmp_path / "uv/tools/ai-usage-bar"))
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        (fake_curl / "latest").write_text("v1.9.0")
        self.uv(UPGRADE)
        self.env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), FAKEBIN, os.environ["PATH"]]), TERM="xterm")
        for k in ("AI_USAGE_NO_UPDATE_CHECK", "CI"):       # CI: set on the runners, where nobody can answer
            self.env.pop(k, None)

    def uv(self, script):
        path = self.bin / "uv"
        path.write_text(script.format(log=self.log, root=self.root))
        path.chmod(0o755)

    def upgrades(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def know(self, version="1.9.0", age=0):
        """The version check has been done already."""
        os.makedirs(os.path.dirname(update.CACHE), exist_ok=True)
        json.dump({"checked": int(time.time() - age), "latest": version}, open(update.CACHE, "w"))

    def run(self, *cmd, typed=None, **env):
        """Run it in a terminal; `typed` is entered when the question appears. → (exit status, everything shown)"""
        master, slave = pty.openpty()
        p = subprocess.Popen([os.path.join(self.root, "bin", cmd[0]), *cmd[1:]], env=dict(self.env, **env),
                             stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                             preexec_fn=at_a_terminal)
        os.close(slave)
        out = b""
        try:
            while True:
                if not select.select([master], [], [], 30)[0]:
                    pytest.fail("still waiting; shown so far:\n" + out.decode(errors="replace"))
                try:
                    chunk = os.read(master, 4096)
                except OSError:                            # Linux: the other end is closed
                    break
                if not chunk:
                    break
                out += chunk
                if typed is not None and b"[Y/n]" in out:
                    os.write(master, typed.encode())
                    typed = None
            return p.wait(30), out.decode().replace("\r\n", "\n")
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            os.close(master)


@pytest.fixture
def old(tmp_path, fake_curl):
    return Old(tmp_path, fake_curl)


# ---- after the tables --------------------------------------------------------------------
@pytest.mark.parametrize("typed", ["\n", "y\n", "Y\n", " yes \n"])
def test_enter_or_y_updates(old, typed):
    code, out = old.run("codex-usage", typed=typed)
    assert "↑ 有新版 1.9.0（目前 1.2.0）\n  更新指令：uv tool upgrade ai-usage-bar\n  " + QUESTION in out
    assert out.index("▶ = 目前帳號") < out.index(QUESTION), "the table comes first"
    assert old.upgrades() == ["uv tool upgrade ai-usage-bar"]
    assert code == 0 and "✓ 已更新到 1.9.0" in out


def test_every_table_asks(old):
    assert QUESTION in old.run("ai-usage", typed="n\n")[1]
    os.remove(update.ASKED)
    assert QUESTION in old.run("claude-usage", typed="n\n")[1]


@pytest.mark.parametrize("typed", ["n\n", "N\n", "no\n", "what?\n", "\x04"])
def test_any_other_answer_changes_nothing(old, typed):
    code, out = old.run("codex-usage", typed=typed)
    assert code == 0 and QUESTION in out and old.upgrades() == []


def test_after_a_no_the_same_version_is_not_asked_again_that_day(old):
    old.run("codex-usage", typed="n\n")
    out = old.run("codex-usage")[1]
    assert QUESTION not in out and "↑ 有新版 1.9.0（目前 1.2.0）　升級：uv tool upgrade ai-usage-bar" in out
    asked = json.load(open(update.ASKED))
    json.dump(dict(asked, day="2020-01-01"), open(update.ASKED, "w"))
    assert QUESTION in old.run("codex-usage", typed="n\n")[1], "the next day"
    assert QUESTION not in old.run("codex-usage")[1]
    old.know("1.10.0")
    assert "有新版 1.10.0" in old.run("codex-usage", typed="n\n")[1].split(QUESTION)[0], "a newer version"


@pytest.mark.parametrize("content", ["", "[]", '{"version": 5}'])
def test_a_broken_record_of_the_last_question_means_ask(old, content):
    os.makedirs(os.path.dirname(update.ASKED), exist_ok=True)
    open(update.ASKED, "w").write(content)
    assert QUESTION in old.run("codex-usage", typed="n\n")[1]


def test_ctrl_c_stops_without_updating(old):
    code, out = old.run("codex-usage", typed="\x03")
    assert code == 130 and old.upgrades() == [] and "Traceback" not in out


def test_an_update_that_fails_says_so(old):
    old.uv('#!/bin/sh\necho "no network" >&2; exit 3\n')
    code, out = old.run("codex-usage", typed="\n")
    assert code == 0 and "no network" in out and "✓" not in out
    assert "更新沒有成功（結束碼 3），目前還是 1.2.0" in out


def test_an_update_that_changes_nothing_is_not_called_a_success(old):
    old.uv('#!/bin/sh\necho "Nothing to upgrade"\n')
    out = old.run("codex-usage", typed="\n")[1]
    assert "✓" not in out and "版本還是 1.2.0" in out


def test_an_update_that_leaves_a_broken_install_is_not_called_a_success(old):
    old.uv('#!/bin/sh\necho "syntax error" > "{root}/src/ai_usage_bar/__init__.py"\n')
    out = old.run("codex-usage", typed="\n")[1]
    assert "✓" not in out and "版本還是" not in out and "無法確認" in out


def test_nobody_is_asked_without_a_terminal_or_when_switched_off(old):
    r = subprocess.run([os.path.join(old.root, "bin", "codex-usage")], env=old.env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True)
    assert "有新版 1.9.0" in r.stderr and "[Y/n]" not in r.stdout + r.stderr
    assert "[Y/n]" not in old.run("codex-usage", CI="true")[1]
    assert "有新版" not in old.run("codex-usage", AI_USAGE_NO_UPDATE_CHECK="1")[1]
    write_config({"update_check": False})
    assert "有新版" not in old.run("codex-usage")[1]
    assert "有新版" not in old.run("ai-usage", "native", "claude")[1]


def test_output_for_programs_never_asks(old):
    for cmd in (["codex-usage", "--json"], ["ai-usage", "--json"], ["ai-usage", "line"], ["ai-usage", "log"],
                ["ai-usage", "--version"]):
        assert "有新版" not in old.run(*cmd)[1], cmd


def test_unknown_install_is_told_where_to_download(old, tmp_path):
    old.root = install(str(tmp_path / "plain"))
    out = old.run("codex-usage")[1]
    assert "[Y/n]" not in out and "releases/latest 下載" in out


def test_in_english(old):
    out = old.run("codex-usage", typed="\n", AI_USAGE_LANG="en")[1]
    assert ("↑ Version 1.9.0 is available (you have 1.2.0)\n  Update command: uv tool upgrade ai-usage-bar\n"
            "  Update now? [Y/n]") in out and "✓ Updated to 1.9.0" in out


# ---- ai-usage version ----------------------------------------------------------------------
def test_version_always_asks(old):
    """Checking by hand: also after a "no" today, and with the automatic check switched off."""
    write_config({"update_check": False})
    for _ in range(2):
        assert QUESTION in old.run("ai-usage", "version", typed="n\n")[1]
    code, out = old.run("ai-usage", "version", typed="\n")
    assert code == 0 and "✓ 已更新到 1.9.0" in out
    assert "[Y/n]" not in old.run("ai-usage", "version")[1], "up to date now"


# ---- before a tool is opened ------------------------------------------------------------------
def test_opening_a_tool_updates_first_and_goes_on_with_the_new_version(old):
    old.know()
    code, out = old.run("ai-usage", "native", "claude", "-c", "a b", typed="\n")
    assert code == 0 and old.upgrades() == ["uv tool upgrade ai-usage-bar"]
    steps = [QUESTION, "✓ 已更新到 1.9.0", "NEW CODE RUNNING", "CLAUDE acct=personal tok=none args=-c a b"]
    assert [out.count(s) for s in steps] == [1, 1, 1, 1], out
    assert sorted(steps, key=out.index) == steps


def test_aub_updates_and_goes_on_as_aub(old):
    old.know()
    code, out = old.run("aub", "as", "claude", "personal", "-c", typed="\n")
    assert code == 0 and "✓ 已更新到 1.9.0" in out and "CLAUDE acct=personal tok=none args=-c" in out
    assert "[Y/n]" not in old.run("aub", "rename", "codex", "x", "y")[1]


def test_opening_a_tool_after_a_no(old):
    old.know()
    out = old.run("ai-usage", "as", "claude", "personal", typed="n\n")[1]
    assert QUESTION in out and "CLAUDE acct=personal" in out and old.upgrades() == []
    out = old.run("ai-usage", "alt", "codex")[1]
    assert "有新版" not in out and "CODEX home=native" in out, "asked once a day, whatever is opened"


def test_a_failed_update_still_opens_the_tool(old):
    old.know()
    old.uv("#!/bin/sh\nexit 3\n")
    out = old.run("ai-usage", "native", "claude", typed="\n")[1]
    assert "更新沒有成功" in out and out.count("[Y/n]") == 1 and "CLAUDE acct=personal" in out


def test_ctrl_c_does_not_open_the_tool(old):
    old.know()
    code, out = old.run("ai-usage", "native", "claude", typed="\x03")
    assert code == 130 and "CLAUDE" not in out and old.upgrades() == []


@pytest.mark.parametrize("args", [["native", "claude", "-p", "hi"], ["native", "claude", "mcp", "list"],
                                  ["native", "claude", "--version"], ["native", "codex", "exec", "hi"],
                                  ["native", "codex", "-m", "x", "exec", "hi"], ["add", "codex", "work"],
                                  ["as", "claude"], ["as", "nope", "x"], ["rename", "codex", "x", "y"]])
def test_no_question_when_no_session_is_opened(old, args):
    old.know()
    assert "[Y/n]" not in old.run("ai-usage", *args)[1]


@pytest.mark.parametrize("args", [["native", "codex", "resume", "--last"], ["native", "claude", "fix this bug"]])
def test_sessions_opened_with_arguments_ask(old, args):
    old.know()
    assert QUESTION in old.run("ai-usage", *args, typed="n\n")[1]


def test_opening_a_tool_never_waits_for_github(old):
    """An old answer is refreshed in the background; the question comes with the next tool that is opened."""
    old.know("1.2.0", age=90000)
    out = old.run("ai-usage", "native", "claude")[1]
    assert "[Y/n]" not in out and "CLAUDE acct=personal" in out
    end = time.time() + 20
    while json.load(open(update.CACHE))["latest"] != "1.9.0":
        assert time.time() < end, "the background check did not run"
        time.sleep(0.05)
    assert QUESTION in old.run("ai-usage", "native", "claude", typed="n\n")[1]


def test_homebrew_removes_the_old_version_while_it_runs(old, tmp_path):
    """`brew upgrade` puts the new version in another directory, moves the links and deletes the old one."""
    cellar, links = tmp_path / "brew/Cellar/ai-usage-bar", tmp_path / "brew/bin"
    old.root = install(str(cellar / "1.2.0/libexec"), version=None)
    links.mkdir()
    for name in ("ai-usage", "claude-usage"):
        (links / name).symlink_to(cellar / "1.2.0/libexec/bin" / name)
    brew = old.bin / "brew"
    brew.write_text(f"""#!/bin/sh
echo "brew $*" >> "{old.log}"
[ "$1" = upgrade ] || exit 0
cp -R "{cellar}/1.2.0" "{cellar}/1.9.0"
for f in ai-usage claude-usage; do ln -sf "{cellar}/1.9.0/libexec/bin/$f" "{links}/$f"; done
rm -rf "{cellar}/1.2.0"
""")
    brew.chmod(0o755)
    old.know()
    old.root = str(tmp_path / "brew")
    code, out = old.run("ai-usage", "native", "claude", "-c", typed="\n")
    assert old.upgrades() == ["brew update", "brew upgrade ai-usage-bar"]
    assert code == 0 and "✓ 已更新到 1.9.0" in out and "CLAUDE acct=personal tok=none args=-c" in out
    assert "Traceback" not in out
