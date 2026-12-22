"""The English interface is complete: with AI_USAGE_LANG=en no command prints Chinese (or full-width
punctuation), whatever it is asked to do. The same commands in Chinese are checked to really be Chinese,
so this test cannot pass just because a command printed nothing."""
import json, os, re, subprocess, sys, time

import pytest

from conftest import FAKEBIN, HOME, ROOT
from test_agy_tokens import conv as agy_conv, gen as agy_request, log as agy_log

CJK = re.compile(r"[　-〿㐀-鿿＀-￯]")
NOW = int(time.time())
LIVE = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 95, "resets_at": NOW + 9000},
                                   "seven_day": {"used_percentage": 38, "resets_at": NOW + 80000}}})

# (command, stdin, must it say something in prose?)
COMMANDS = [
    (["ai-usage", "--help"], "", True), (["claude-usage", "--help"], "", True), (["codex-usage", "--help"], "", True),
    (["agy-account", "--help"], "", True),
    (["ai-usage"], "", True), (["ai-usage", "--json"], "", False), (["ai-usage", "pick"], "", True),
    (["ai-usage", "pick", "--tools"], "", True), (["ai-usage", "pick", "--tools", "nope"], "", True),
    (["ai-usage", "line"], "", False), (["ai-usage", "log"], "", True), (["ai-usage", "log", "--raw"], "", False),
    (["ai-usage", "statusline"], LIVE, True), (["ai-usage", "statusline", "--uninstall"], "", True),
    (["ai-usage", "version"], "", True), (["ai-usage", "bogus"], "", True), (["ai-usage", "init", "tcsh"], "", True),
    (["claude-usage"], "", True), (["claude-usage", "--pick"], "", True), (["claude-usage", "--rename", "a", "b"], "", True),
    (["claude-usage", "--rename", "personal", "personal"], "", True), (["claude-usage", "--rename"], "", True),
    (["claude-usage", "--add", "a/b"], "x", True), (["claude-usage", "--add", "work"], "not-a-token", True),
    (["codex-usage"], "", True), (["codex-usage", "--pick"], "", True), (["codex-usage", "--rename", "nope", "x"], "", True),
    (["codex-usage", "--rename", "work", "personal"], "", True), (["codex-usage", "--rename"], "", True),
    (["ai-usage", "as", "claude"], "", True), (["ai-usage", "as", "claude", "nope"], "", True),
    (["ai-usage", "as", "codex"], "", True), (["ai-usage", "as", "codex", "nope"], "", True),
    (["ai-usage", "alt", "nope"], "", True), (["ai-usage", "alt", "codex", "x"], "", True),
    (["ai-usage", "auto", "codex", "x"], "", True), (["ai-usage", "auto", "all", "x"], "", True),
    (["ai-usage", "add", "claude"], "", True), (["ai-usage", "add", "codex"], "", True),
    (["ai-usage", "add", "agy"], "", True), (["ai-usage", "as", "agy"], "", sys.platform != "darwin"),
    (["ai-usage", "as", "agy", "nope"], "", True), (["ai-usage", "alt", "agy"], "", True),
    (["ai-usage", "auto", "agy"], "", True),
    (["aub", "--help"], "", True), (["aub"], "", True), (["aub", "as", "claude"], "", True), (["aub", "auto", "x"], "", True),
    (["aub", "rename", "claude"], "", True), (["aub", "rename", "codex", "nope", "x"], "", True),
    (["aub", "rename", "agy"], "", True), (["aub", "auto"], "", True),
    (["agy-account", "usage"], "", False), (["agy-account", "list"], "", False), (["agy-account", "current"], "", True),
    (["agy-account", "switch"], "", True), (["agy-account", "switch", "nope"], "", True),
    (["agy-account", "rename", "a", "b"], "", True), (["agy-account", "save"], "", True),
    (["agy-account", "bogus"], "", True),
    (["ai-usage", "tokens"], "", True), (["ai-usage", "tokens", "--daily", "--all"], "", True),
    (["ai-usage", "tokens", "--account", "nobody"], "", True), (["ai-usage", "tokens", "--json"], "", False),
    (["ai-usage", "tokens", "--csv"], "", False), (["ai-usage", "tokens", "--days", "0"], "", True),
    (["ai-usage", "tokens", "--tool", "agy"], "", True), (["ai-usage", "tokens", "--tool", "nope"], "", True),
    (["ai-usage", "tokens", "--days"], "", True),
    (["ai-usage", "tokens", "--bogus"], "", True),
]


@pytest.fixture
def sandbox(fake_curl):
    """A HOME with two Codex accounts, a Claude cache, some log records and a config file."""
    for name, token, used in (("", "native", 40), ("work", "work", 99)):
        d = f"{HOME}/.codex" if not name else f"{HOME}/.codex-accounts/{name}"
        os.makedirs(d)
        json.dump({"tokens": {"access_token": token}}, open(f"{d}/auth.json", "w"))
        (fake_curl / f"codex-{token}.json").write_text(json.dumps({"plan_type": "plus", "rate_limit": {
            "primary_window": {"used_percent": 95, "limit_window_seconds": 18000, "reset_at": NOW + 9000},
            "secondary_window": {"used_percent": used, "limit_window_seconds": 604800, "reset_at": NOW + 90000}}}))
    os.makedirs(f"{HOME}/.cache/ai-usage")
    json.dump({"personal": {"at": NOW - 200, "r": {"h5": {"pct": 95.0, "resetsAt": NOW + 9000},
                                                 "d7": {"pct": 99.0, "resetsAt": NOW + 90000}}}},
              open(f"{HOME}/.cache/ai-usage/claude-usage.json", "w"))
    os.makedirs(f"{HOME}/.local/state/ai-usage")
    with open(f"{HOME}/.local/state/ai-usage/usage-{time.strftime('%Y-%m')}.jsonl", "w") as f:
        for i in range(3):
            f.write(json.dumps({"t": NOW - 3600 * i, "tool": "claude", "account": "personal", "h5": 10.0 * i,
                                "d7": 5.0 * i, "src": "cli"}) + "\n")
    os.makedirs(f"{HOME}/.config/ai-usage")
    json.dump({"claude": {"default": "personal", "weights": {"personal": 5}}, "auto": {"tools": ["claude", "codex", "x"]}},
              open(f"{HOME}/.config/ai-usage/config.json", "w"))
    (fake_curl / "latest").write_text("v99.0.0")
    # session files for `ai-usage tokens`: an account without a name, a model without a price and a fast request,
    # so every note under the table is printed
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(NOW))
    os.makedirs(f"{HOME}/.claude/projects/-p")
    with open(f"{HOME}/.claude/projects/-p/s1.jsonl", "w") as f:
        f.write(json.dumps({"type": "session-owner", "accountUuid": "aaaaaaaa-1", "organizationUuid": "bbbbbbbb-1"}) + "\n")
        for i, (model, speed) in enumerate((("claude-opus-5-5", "fast"), ("some-new-model", "standard"))):
            f.write(json.dumps({"type": "assistant", "timestamp": stamp, "message": {"id": f"m{i}", "model": model, "usage": {
                "input_tokens": 1200, "output_tokens": 3400000, "cache_read_input_tokens": 5600, "speed": speed}}}) + "\n")
    # the same for Antigravity: a login nobody saved, and a request from before its logs begin
    agy_log(time.strftime("%Y%m%d_%H%M%S", time.localtime(NOW - 3000)), "one@example.com")
    agy_conv("c1", [agy_request("r0", out=5), agy_request("r1", "gemini-4-argon-trial", 1, out=5)], {0: NOW - 3600, 1: NOW - 600})
    env = dict(os.environ, PATH=FAKEBIN + os.pathsep + os.environ["PATH"], FAKE_CURL_DIR=str(fake_curl),
               FAKE_AGY_DIR=str(fake_curl), NO_COLOR="1", AI_USAGE_ACCOUNT="personal")
    env.pop("AI_USAGE_NO_UPDATE_CHECK", None)

    def run(cmd, stdin, lang):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", cmd[0]), *cmd[1:]], input=stdin,
                           env=dict(env, AI_USAGE_LANG=lang), capture_output=True, text=True, timeout=60)
        assert "Traceback" not in r.stderr, r.stderr
        return r.stdout + r.stderr
    return run


@pytest.mark.parametrize("cmd, stdin, prose", COMMANDS, ids=lambda v: " ".join(v) if isinstance(v, list) else "")
def test_no_chinese_in_english(sandbox, cmd, stdin, prose):
    english = sandbox(cmd, stdin, "en")
    leaked = sorted({line.strip() for line in english.splitlines() if CJK.search(line)})
    assert not leaked, "Chinese text in the English interface:\n" + "\n".join(leaked)
    if prose:
        assert english.strip(), "the command printed nothing"
        chinese = sandbox(cmd, stdin, "zh")
        assert CJK.search(chinese), f"expected Chinese output with AI_USAGE_LANG=zh, got:\n{chinese}"


def test_shell_files_are_plain_ascii_except_the_note():
    """The function files are shared by both languages; apart from one Chinese note they are English."""
    for name in ("ai-usage.zsh", "ai-usage.bash", "ai-usage.fish"):
        lines = [l for l in open(os.path.join(ROOT, "shell", name), encoding="utf-8") if CJK.search(l)]
        assert len(lines) <= 1, f"{name}: {lines}"
