"""開啟工具：<工具>-as / -alt / -auto、ai-auto、claude / codex（原生登入）、<工具>-add 的實作。

shell 函式（zsh / bash / fish）只是轉呼叫 `ai-usage as|alt|auto|native|add …`，邏輯都在這裡，
所以各種 shell 的行為一樣；直接打 `aub as|alt|auto|native|add|rename …` 也是到這裡。
Claude Code 和 Codex 用 exec 直接換成工具本身（不留一層 Python）；
agy 結束後還要記下用量，所以是等它結束。
"""
import os, re, signal, subprocess, sys

from . import update
from .common import HOME, IS_MAC, SELF, check_name, cmd, rank, secret_get, tr

TOOLS = ("claude", "codex", "agy")


def _say(*lines):
    print("\n".join(lines), file=sys.stderr)


def _die(*lines, code=1):
    _say(*lines)
    sys.exit(code)


def _missing(tool):
    _die(tr(f"找不到 {tool} 指令（還沒安裝，或不在 PATH 上）", f"Cannot find the {tool} command (not installed, or not on PATH)"),
         code=127)


def _exec(tool, args, env):
    """換成工具本身：這個行程之後就是 claude / codex。"""
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.execvpe(tool, [tool] + list(args), env)
    except OSError:
        _missing(tool)


def _run(tool, args, env=None):
    """執行工具、等它結束，回傳結束碼。Ctrl-C、Ctrl-\\ 是給工具的：這裡接住但不處理，
    等工具自己決定要不要結束（接住的訊號在子行程會還原成預設行為）。"""
    sys.stdout.flush()
    sys.stderr.flush()
    old = {s: signal.signal(s, lambda *a: None) for s in (signal.SIGINT, signal.SIGQUIT)}
    try:
        rc = subprocess.Popen([tool] + list(args), env=env).wait()
    except OSError:
        _missing(tool)
    finally:
        for s, h in old.items():
            signal.signal(s, h)
    return rc if rc >= 0 else 128 - rc


def _mark(module, name):
    try:
        module.mark_current(name)
    except OSError:          # 記不下「目前帳號」不影響開啟
        pass


def _next(names, cur):
    """names 裡 cur 的下一個；找不到 cur → 第一個。"""
    return names[(names.index(cur) + 1) % len(names)] if cur in names else names[0]


# ---- Claude Code ---------------------------------------------------------------
# 原生登入 = 設定檔 claude.default；其他帳號的 token（claude setup-token）存在 claude-token-<名稱>。
# 所有帳號共用 ~/.claude，所以 -c / -r 可以接續其他帳號的對話。
# AI_USAGE_ACCOUNT 給 ai-usage statusline 認帳號（同時開多個帳號時，狀態檔只記得最後一個）。
def claude_native(args):
    from . import claude
    _mark(claude, claude.DEFAULT)
    _exec("claude", args, dict(os.environ, AI_USAGE_ACCOUNT=claude.DEFAULT))


def claude_as(name, args):
    from . import claude
    env = dict(os.environ, AI_USAGE_ACCOUNT=name)
    if name == claude.DEFAULT:
        env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)       # 可能是從別的帳號的 Claude Code 裡開的
    else:
        token = secret_get(f"claude-token-{name}")
        if not token:
            _die(tr(f"找不到帳號 {name}（claude-token-{name}）。新增：{cmd('add', 'claude')} {name}。可用帳號：",
                    f"No account {name} (claude-token-{name}). Add it with: {cmd('add', 'claude')} {name}. Accounts:"),
                 *("  " + n for n in claude.discover()))
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    _mark(claude, name)
    _exec("claude", args, env)


def claude_usage():
    from . import claude
    _die(tr(f"用法：{cmd('as', 'claude')} <帳號名> [claude 參數]，例如 {cmd('as', 'claude')} work -c",
            f"Usage: {cmd('as', 'claude')} <account> [claude arguments], e.g. {cmd('as', 'claude')} work -c"),
         tr(f"可用帳號（目前：{claude.current_name() or '未知'}）：",
            f"Accounts (current: {claude.current_name() or 'unknown'}):"),
         *("  " + n for n in claude.discover()))


def claude_alt(args):
    from . import claude
    cur = claude.current_name()
    nxt = _next(claude.discover(), cur)
    _say(tr(f"Claude 帳號：{cur or '未知'} → {nxt}", f"Claude account: {cur or 'unknown'} → {nxt}"))
    claude_as(nxt, args)


def claude_auto(args):
    from . import claude
    best = rank(claude.pick_rows())
    _say(tr(f"→ 使用 {best}", f"→ using {best}"))
    claude_as(best, args)


def claude_add(name):
    """新增帳號：把 `claude setup-token` 產生的 token 存起來。"""
    from . import claude
    if not name:
        _die(tr(f"用法：{cmd('add', 'claude')} <名稱>（先在瀏覽器登入該帳號，執行 claude setup-token 取得 token）",
                f"Usage: {cmd('add', 'claude')} <name> (sign in to that account in the browser, then run claude setup-token to get a token)"))
    check_name(name)
    if sys.stdin.isatty():
        import getpass
        try:
            token = getpass.getpass(tr(f"貼上 {name} 的 token（sk-ant-oat…，不會顯示）：",
                                       f"Paste the token for {name} (sk-ant-oat…, it will not be shown): "))
        except (EOFError, KeyboardInterrupt):
            _die("")
    else:
        token = sys.stdin.readline()
    claude.add_token(name, token)


# ---- Codex ---------------------------------------------------------------------
# 原生登入 = ~/.codex（設定檔 codex.default）；其他帳號 = ~/.codex-accounts/<名稱>。
# 每個帳號只有自己的 auth.json，其餘（config、sessions、history…）symlink 回 ~/.codex，
# 所以 codex-alt resume --last 可以接續同一段對話。
def codex_native(args, env=None):
    from . import codex
    _mark(codex, codex.DEFAULT)
    _exec("codex", args, os.environ.copy() if env is None else env)


def codex_as(name, args):
    from . import codex
    if name == codex.DEFAULT:
        env = os.environ.copy()
        env.pop("CODEX_HOME", None)                    # 可能是從別的帳號的 Codex 裡開的
        return codex_native(args, env)
    directory = f"{codex.ACCOUNTS_DIR}/{name}"
    first = args[0] if args else ""
    if not os.path.isdir(directory):
        if first != "login":
            _die(tr(f"沒有帳號 {name}。新增請用：{cmd('add', 'codex')} {name}", f"No account {name}. Add it with: {cmd('add', 'codex')} {name}"))
        check_name(name)
    codex.sync(directory)
    env = dict(os.environ, CODEX_HOME=directory)
    if first in ("login", "logout"):
        _exec("codex", args, env)
    _mark(codex, name)
    _exec("codex", ["--no-daemon"] + list(args), env)  # 背景服務會沿用第一個開的帳號，所以不用


def codex_usage():
    from . import codex
    _die(tr(f"用法：{cmd('as', 'codex')} <帳號名> [codex 參數]；新帳號：{cmd('add', 'codex')} <名稱>",
            f"Usage: {cmd('as', 'codex')} <account> [codex arguments]; new account: {cmd('add', 'codex')} <name>"),
         tr(f"可用帳號（目前：{codex.current_name() or '未知'}）：",
            f"Accounts (current: {codex.current_name() or 'unknown'}):"),
         *("  " + n for n in codex.discover()))


def codex_alt(args):
    from . import codex
    cur = codex.current_name()
    nxt = _next(codex.discover(), cur)
    _say(tr(f"Codex 帳號：{cur or '未知'} → {nxt}", f"Codex account: {cur or 'unknown'} → {nxt}"))
    codex_as(nxt, args)


def codex_auto(args):
    from . import codex
    best = rank(codex.pick_rows())
    _say(tr(f"→ 使用 {best}", f"→ using {best}"))
    codex_as(best, args)


def codex_add(name):
    if not name:
        _die(tr(f"用法：{cmd('add', 'codex')} <名稱>（會開啟 codex 的登入流程）", f"Usage: {cmd('add', 'codex')} <name> (starts the codex sign-in flow)"))
    codex_as(name, ["login"])


# ---- Antigravity CLI（agy）-----------------------------------------------------
# 所有 agy 共用 Keychain 裡同一筆登入，切換 = 替換那筆 → 同一時間只能用一個帳號，
# 有 agy 在跑時不能換到別的帳號。
def _agy():
    if not IS_MAC:
        _die(tr("Antigravity 的多帳號切換目前只支援 macOS", "Switching Antigravity accounts only works on macOS for now"))
    from . import agy
    return agy


def _record_later():
    """agy 結束後在背景記下用量（給 agy-usage / agy-auto 用），不讓使用者等那兩秒。"""
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in (src, os.environ.get("PYTHONPATH")) if p))
    try:
        subprocess.Popen([sys.executable, "-m", "ai_usage_bar.agy", "record"], env=env, cwd=HOME,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        pass


def agy_as(name, args):
    agy = _agy()
    agy.switch(name)                                   # 換不過去會自己說明原因並結束
    rc = _run("agy", args)
    _record_later()
    sys.exit(rc)


def agy_usage():
    agy = _agy()
    accounts = agy.saved()
    cur = agy.current(accounts)[0]
    _die(tr(f"用法：{cmd('as', 'agy')} <帳號名> [agy 參數]；新增帳號：{cmd('add', 'agy')} <名稱>",
            f"Usage: {cmd('as', 'agy')} <account> [agy arguments]; new account: {cmd('add', 'agy')} <name>"),
         *(f"{'▶' if n == cur else ' '} {n:<18}{e or '?'}" for n, e in accounts.items()))


def agy_alt(args):
    agy = _agy()
    accounts = agy.saved()
    if not accounts:
        _die(tr(f"還沒有存任何帳號；先執行 {cmd('add', 'agy')} <名稱>", f"No saved accounts yet; run {cmd('add', 'agy')} <name> first"))
    agy_as(_next(list(accounts), agy.current(accounts)[0]), args)


def agy_auto(args):
    agy = _agy()
    rows, fam = agy.pick_rows()
    _say(tr(f"  依 {agy.FAMILIES[fam]} 額度：", f"  By {agy.FAMILIES[fam]} quota:"))
    best = rank(rows)
    _say(tr(f"→ 使用 {best}", f"→ using {best}"))
    agy_as(best, args)


def agy_add(name):
    """新增帳號：存回目前帳號 → 清空登入 → agy login → 存成 <名稱>；沒完成就還原。"""
    agy = _agy()
    if not name:
        _die(tr(f"用法：{cmd('add', 'agy')} <名稱>", f"Usage: {cmd('add', 'agy')} <name>"))
    check_name(name)
    prev = agy.current()[0]
    agy.clear()
    ok = _run("agy", ["login"]) == 0
    if ok:
        try:
            agy.save(name)
        except SystemExit as e:
            if isinstance(e.code, str):
                _say(e.code)
            ok = False
    if ok:
        agy.record()
        return
    _say(tr(f"登入未完成，還原成 {prev or '（原本沒有登入）'}", f"Sign-in did not finish; restoring {prev or '(nobody was signed in)'}"))
    if prev:
        agy.switch(prev)
    sys.exit(1)


# ---- 分派 ----------------------------------------------------------------------
AS = {"claude": claude_as, "codex": codex_as, "agy": agy_as}
USAGE = {"claude": claude_usage, "codex": codex_usage, "agy": agy_usage}
ALT = {"claude": claude_alt, "codex": codex_alt, "agy": agy_alt}
AUTO = {"claude": claude_auto, "codex": codex_auto, "agy": agy_auto}
NATIVE = {"claude": claude_native, "codex": codex_native}
ADD = {"claude": claude_add, "codex": codex_add, "agy": agy_add}


def auto_all(args):
    """ai-auto：所有工具的帳號一起比，開分數最高的那個。"""
    from . import cli
    tool, name = cli.choose([])
    _say(tr(f"→ 使用 {cmd('as', tool)} {name}", f"→ using {cmd('as', tool)} {name}"))
    AS[tool](name, args)


def _token_log():
    """開工具之前，順便在背景把上次留下的 token 用量記下來（tokens.scan_later，幾分鐘最多一次）。"""
    try:
        from . import tokens
        tokens.scan_later()
    except Exception:
        pass


def rename(tool, names):
    """帳號改名：登入資料、設定檔、快取、記錄一起改（各工具的 rename）。"""
    if len(names) != 2:
        _die(tr(f"用法：{cmd('rename', tool)} <舊名> <新名>", f"Usage: {cmd('rename', tool)} <old> <new>"))
    if tool == "agy":
        return _agy().rename(*names)
    from . import claude, codex
    {"claude": claude, "codex": codex}[tool].rename(*names)


def _opens_session(args):
    """工具的參數看起來是要開互動畫面，不是跑完就結束的用法（-p、exec、mcp list…）。
    單獨一個小寫英文字當作子指令。拿不準就當作不是：只是這次不問要不要更新。"""
    if {"-p", "--print", "exec", "-h", "--help", "-v", "-V", "--version"} & set(args):
        return False
    return not args or args[0] == "resume" or not re.fullmatch(r"[a-z][a-z-]*", args[0])


def main(verb, a):
    """verb：as / alt / auto / native / add / rename；a：後面的參數（第一個是工具）。"""
    tool = a[0] if a else ""
    rest = a[1:]
    if verb == "auto" and tool not in ("-h", "--help") and (not tool or tool.startswith("-")):
        tool, rest = "all", a                          # aub auto [-c …]：沒寫工具 = 所有工具一起比
    table = {"as": AS, "alt": ALT, "auto": dict(AUTO, all=auto_all), "native": NATIVE, "add": ADD,
             "rename": dict.fromkeys(TOOLS)}[verb]
    if tool not in table:
        _die(tr(f"用法：{SELF} {verb} <{'|'.join(table)}> …", f"Usage: {SELF} {verb} <{'|'.join(table)}> …"))
    if verb == "rename":
        return rename(tool, rest)
    if verb == "add":
        return ADD[tool](rest[0] if rest else "")
    if verb == "as" and (not rest or rest[0].startswith("-")):      # 忘了寫帳號（例如 claude-as -c）
        return USAGE[tool]()
    if _opens_session(rest[1:] if verb == "as" else rest):
        update.before_launch()                         # 可能用新版重跑這個指令，所以放在最前面
    _token_log()
    if verb == "as":
        return AS[tool](rest[0], rest[1:])
    return table[tool](rest)
