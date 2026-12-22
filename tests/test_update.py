"""The update check: version comparison, the once-a-day cache, and the upgrade command for each way of installing.
GitHub is played by the fake curl (file `latest` = the tag that releases/latest redirects to)."""
import json, os, shutil, subprocess, sys, time

import pytest

from ai_usage_bar import update
from conftest import FAKEBIN, HOME, ROOT, write_config


@pytest.mark.parametrize("text, expected", [
    ("1.4.0", (1, 4)), ("v1.4.0", (1, 4)), ("1.4", (1, 4)), ("1.4.1", (1, 4, 1)), ("2", (2,)), ("0", (0,)),
    ("1.10.0", (1, 10)), (" v1.2.3\n", (1, 2, 3)), ("1.5.0rc1", (1, 5)), ("", ()), (None, ()), ("main", ())])
def test_parse(text, expected):
    assert update.parse(text) == expected


def test_versions_compare_by_number():
    assert update.parse("1.10.0") > update.parse("1.9.9")
    assert update.parse("1.4") == update.parse("1.4.0")


def calls(fake_curl):
    log = fake_curl / "argv.log"
    return len(log.read_text().splitlines()) if log.exists() else 0


def cache():
    return json.load(open(update.CACHE))


def test_fetch_latest(fake_curl):
    assert update.fetch_latest() is None, "offline"
    (fake_curl / "latest").write_text("v1.9.0")
    assert update.fetch_latest() == "1.9.0"
    (fake_curl / "latest").write_text("nightly")
    assert update.fetch_latest() is None, "a tag that is not a version"
    assert "releases/latest" in (fake_curl / "argv.log").read_text()


def test_latest_is_asked_once_a_day(fake_curl):
    (fake_curl / "latest").write_text("v1.9.0")
    assert update.latest() == "1.9.0" and calls(fake_curl) == 1
    assert update.latest() == "1.9.0" and calls(fake_curl) == 1, "second call reads the cache"
    assert update.latest(force=True) == "1.9.0" and calls(fake_curl) == 2
    json.dump({"checked": time.time() - 90000, "latest": "1.9.0"}, open(update.CACHE, "w"))
    (fake_curl / "latest").write_text("v2.0.0")
    assert update.latest() == "2.0.0", "a day-old answer is asked again"


def test_offline_is_quiet_and_retried_in_an_hour(fake_curl):
    assert update.latest() is None
    wait = cache()["checked"] + update.TTL - time.time()
    assert 3300 < wait <= 3600
    assert update.latest() is None and calls(fake_curl) == 1, "no request on every run while offline"
    assert update.latest(force=True) is None


def test_offline_keeps_the_last_known_version(fake_curl):
    os.makedirs(os.path.dirname(update.CACHE))
    json.dump({"checked": time.time() - 90000, "latest": "1.9.0"}, open(update.CACHE, "w"))
    assert update.latest() == "1.9.0"
    assert update.latest(force=True) is None, "a manual check reports that it could not reach GitHub"
    assert cache()["latest"] == "1.9.0"


@pytest.mark.parametrize("content", ["not json", "[]", '{"checked": "x", "latest": 5}'])
def test_broken_cache_file(fake_curl, content):
    os.makedirs(os.path.dirname(update.CACHE))
    open(update.CACHE, "w").write(content)
    (fake_curl / "latest").write_text("v1.9.0")
    assert update.latest() == "1.9.0"


@pytest.mark.parametrize("mine, theirs, expected", [("1.2.0", "v1.9.0", "1.9.0"), ("1.9.0", "v1.9.0", None),
                                                   ("99.0.0", "v1.9.0", None), ("0", "v1.9.0", None)])
def test_available(fake_curl, monkeypatch, mine, theirs, expected):
    monkeypatch.setattr(update, "__version__", mine)
    (fake_curl / "latest").write_text(theirs)
    assert update.available() == expected


def test_can_be_switched_off(fake_curl, monkeypatch):
    monkeypatch.delenv("AI_USAGE_NO_UPDATE_CHECK")
    monkeypatch.setattr(update, "__version__", "1.2.0")
    (fake_curl / "latest").write_text("v1.9.0")
    assert update.enabled() and "有新版 1.9.0（目前 1.2.0）" in update.notice()
    write_config({"update_check": False})
    assert not update.enabled() and update.notice() is None
    write_config({"update_check": True})
    monkeypatch.setenv("AI_USAGE_NO_UPDATE_CHECK", "1")
    assert not update.enabled() and update.notice() is None


def test_notice_never_raises(monkeypatch):
    monkeypatch.delenv("AI_USAGE_NO_UPDATE_CHECK")
    monkeypatch.setattr(update, "available", lambda: 1 / 0)
    assert update.notice() is None


# ---- `ai-usage version` for each way of installing ---------------------------------------
def install(dest, version="1.2.0", extra=()):
    """A copy of the source tree as an installer would leave it."""
    os.makedirs(dest)
    for d in ("bin", "src", "shell"):
        shutil.copytree(os.path.join(ROOT, d), os.path.join(dest, d), ignore=shutil.ignore_patterns("__pycache__"))
    if version:
        open(os.path.join(dest, "VERSION"), "w").write(version + "\n")
    for name in extra:
        path = os.path.join(dest, name)
        os.makedirs(path) if name == ".git" else open(path, "w").close()
    return dest


def version_cmd(root, fake_curl, lang="zh"):
    env = dict(os.environ, PATH=FAKEBIN + os.pathsep + os.environ["PATH"], FAKE_CURL_DIR=str(fake_curl),
               AI_USAGE_LANG=lang)
    env.pop("AI_USAGE_NO_UPDATE_CHECK", None)
    r = subprocess.run([sys.executable, os.path.join(root, "bin", "ai-usage"), "version"], env=env,
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def test_version_one_line_installer(fake_curl):
    (fake_curl / "latest").write_text("v1.9.0")
    code, out = version_cmd(install(f"{HOME}/.local/share/ai-usage-bar", extra=["install.sh"]), fake_curl)
    assert code == 0 and out.startswith("ai-usage 1.2.0\n有新版 1.9.0\n")
    line = "升級：curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/install.sh | zsh"
    assert out.rstrip().endswith(line + " -s -- --no-app"), "the app was not installed, so an update does not add it"
    os.makedirs(f"{HOME}/Applications/AI Usage.app")
    assert version_cmd(f"{HOME}/.local/share/ai-usage-bar", fake_curl)[1].rstrip().endswith(line)


def test_version_in_english(fake_curl):
    (fake_curl / "latest").write_text("v1.9.0")
    code, out = version_cmd(install(f"{HOME}/plain"), fake_curl, lang="en")
    assert out == ("ai-usage 1.2.0\nVersion 1.9.0 is available\n"
                   "Upgrade: download it from https://github.com/bjo4/ai-usage-bar/releases/latest\n")


def test_version_git_clone(fake_curl):
    (fake_curl / "latest").write_text("v1.9.0")
    assert version_cmd(install(f"{HOME}/code/my-clone", extra=[".git"]), fake_curl)[1].rstrip().endswith(
        "升級：git -C ~/code/my-clone pull --ff-only")
    spaced = install(f"{HOME}/my code/clone", extra=[".git"])
    assert version_cmd(spaced, fake_curl)[1].rstrip().endswith(f"升級：git -C '{spaced}' pull --ff-only")


def test_version_homebrew(fake_curl, tmp_path):
    """Homebrew installs no VERSION file; the version is read from the Cellar path."""
    (fake_curl / "latest").write_text("v1.9.0")
    root = install(str(tmp_path / "brew/Cellar/ai-usage-bar/1.2.0/libexec"), version=None)
    code, out = version_cmd(root, fake_curl)
    assert out.startswith("ai-usage 1.2.0\n有新版 1.9.0") and out.rstrip().endswith(
        "升級：brew update && brew upgrade ai-usage-bar")


def test_version_unknown_install_and_unknown_version(fake_curl, tmp_path):
    (fake_curl / "latest").write_text("v1.9.0")
    assert version_cmd(install(str(tmp_path / "plain")), fake_curl)[1].rstrip().endswith(
        "升級：到 https://github.com/bjo4/ai-usage-bar/releases/latest 下載")
    code, out = version_cmd(install(str(tmp_path / "noversion"), version=None), fake_curl)
    assert code == 0 and "版本不明" in out and "最新版本 1.9.0" in out and "有新版" not in out


def test_version_same_newer_and_offline(fake_curl, tmp_path):
    (fake_curl / "latest").write_text("v1.9.0")
    assert version_cmd(install(str(tmp_path / "same"), "1.9.0"), fake_curl) == (0, "ai-usage 1.9.0\n已是最新版\n")
    assert version_cmd(install(str(tmp_path / "dev"), "99.0.0"), fake_curl)[1].endswith("已是最新版（最新發佈的是 1.9.0）\n")
    (fake_curl / "latest").unlink()
    os.remove(update.CACHE)
    code, out = version_cmd(install(str(tmp_path / "offline")), fake_curl)
    assert code == 1 and "查不到最新版本" in out and not os.path.exists(update.CACHE)


def test_tables_mention_a_new_version_on_stderr_only(fake_curl, tmp_path):
    (fake_curl / "latest").write_text("v1.9.0")
    root = install(str(tmp_path / "old"))
    env = dict(os.environ, PATH=FAKEBIN + os.pathsep + os.environ["PATH"], FAKE_CURL_DIR=str(fake_curl))
    env.pop("AI_USAGE_NO_UPDATE_CHECK")

    def run(*cmd, stdin=""):
        return subprocess.run([sys.executable, os.path.join(root, "bin", cmd[0]), *cmd[1:]], env=env, input=stdin,
                              capture_output=True, text=True)

    r = run("codex-usage")
    assert "↑ 有新版 1.9.0（目前 1.2.0）" in r.stderr and "有新版" not in r.stdout
    for cmd in (["codex-usage", "--json"], ["codex-usage", "--list"], ["ai-usage", "--json"], ["ai-usage", "line"],
                ["ai-usage", "log"], ["ai-usage", "--version"]):
        r = run(*cmd)
        assert "有新版" not in r.stdout + r.stderr, cmd
    r = run("ai-usage", "statusline", stdin="{}")
    assert "有新版" not in r.stdout + r.stderr
