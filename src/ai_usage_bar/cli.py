"""ai-usage：一次看 Claude Code / Codex / Antigravity 所有帳號的用量，以及用指定的帳號開啟這些工具。"""
import fcntl, json, os, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

from . import __version__, update
from .common import (CACHE_DIR, CLAUDE_DIR, IS_MAC, LOG_DIR, SELF, config, log_usage, pad, read_log, renamed,
                     score_account, status_blocks, tr, weight, width)

HELP = tr("""一次看 Claude Code / Codex / Antigravity 所有帳號的用量，以及用指定的帳號開啟這些工具。

  aub [--fresh]                    一張表列出所有帳號（--json 輸出 JSON）
  aub pick [--tools 工具,…]        所有工具的帳號一起比，印出 aub auto 會開哪個（只看不開）
  aub watch [秒數]                 在終端機持續更新（預設 60 秒，最少 30 秒），Ctrl-C 離開
  aub line [--ansi|--tmux]         一行摘要，給 tmux / Starship / p10k 等狀態列用（快取 2 分鐘）
  aub statusline [-- 指令…]        Claude Code 的 statusLine；`--` 後面可接原本的 statusLine 指令，
                                   它的輸出照常顯示，這一行接在最後
  aub statusline --install         寫進 ~/.claude/settings.json（原本有 statusLine 就自動串在前面）
  aub statusline --uninstall       還原成原本的 statusLine
  aub log [--days N] [--tool T] [--account A]
                                   用量記錄：每個帳號的用量曲線（預設 7 天）；--raw 逐筆、--csv 匯出、--path 位置
  aub tokens [--days N | --all] [--daily] [--tool T] [--account A] [--model M]
                                   token 記錄：每個帳號、每個模型用了多少 tokens，以及等同 API 價格（預設 7 天）；
                                   --daily 每天一行、--json / --csv 匯出、--path 位置
  aub init zsh|bash|fish           印出載入 shell 函式和 Tab 補全的指令：eval "$(aub init zsh)"
  aub version                      目前版本，並檢查有沒有新版（--version 只印版本，不連網）

開啟工具（工具 = claude、codex、agy）：                                                  舊的寫法
  aub as <工具> <帳號> [參數]      用指定帳號開啟                                    <工具>-as
  aub alt <工具> [參數]            換「目前帳號的下一個」開啟                        <工具>-alt
  aub auto [工具] [參數]           依剩餘額度挑帳號；沒寫工具 = 所有工具一起比       <工具>-auto、ai-auto
  aub native <工具> [參數]         用原生登入開啟（claude、codex）
  aub add <工具> <名稱>            新增帳號                                          <工具>-add
  aub rename <工具> <舊名> <新名>  帳號改名：登入資料、設定檔、記錄一起改            <工具>-rename

aub 是 ai-usage 的短名，兩個是同一支程式。舊的寫法（claude-as、codex-alt、ai-auto…）是 shell 函式，照常可用。

表格：▶ 目前帳號　★ 該工具的 auto 會選的帳號　┃ 時間進度（這個窗口過了多久）
顏色：藍 = 正常　橘 = 用得比時間快　紅 = 用了 90% 以上

statusline 不連網：目前帳號的用量直接取自 Claude Code 傳進來的資料（同時寫進共用快取，
選單列 App 和 claude-usage 就不必再查這個帳號），其他帳號讀快取。
目前帳號的名稱取自環境變數 AI_USAGE_ACCOUNT（aub as／alt／auto、claude-as 等指令和 claude 函式會設定）；
沒有這個變數（例如直接執行 claude 執行檔）時，名稱後面加「?」，只顯示、不寫快取和記錄。

token 記錄（Claude Code、Codex、Antigravity）讀的是這些工具存在這台電腦上的對話記錄
（~/.claude/projects、~/.codex/sessions、~/.gemini/antigravity-cli/conversations），只取模型名稱和 tokens 數字，
按天加總存在 ~/.local/state/ai-usage/tokens.db；不讀對話內容、不連網。工具會自己清掉舊的對話記錄，所以狀態列、
開啟工具、aub、選單列 App 都會順便讀一次（背景最多 5 分鐘一次）。等同 API 價格是照公開定價估算的，
訂閱方案不是這樣收費。Antigravity 是試驗性的：它的記錄格式沒有文件，帳號是從它每次執行的 log 回推的
（它只留最近一段時間的 log，更早的用量列在「未知」），也沒有快取寫入的數字。

設定檔 ~/.config/ai-usage/config.json 最上層可以加：
  "auto": { "tools": ["claude", "codex"], "weights": { "claude": 2 } }
      aub auto 用。tools = 哪些工具參與（沒寫 = 裝了的都算；同分時排前面的優先）；weights = 工具的分數倍數（沒寫 = 1）
  "lang": "zh" 或 "en"
      介面語言。沒寫 = 依系統語言（中文環境顯示中文，其餘英文）；環境變數 AI_USAGE_LANG 優先
  "update_check": false
      不自動檢查新版，也不問要不要更新（平常一天最多向 GitHub 查一次版本號，有新版時在表格最後和開工具之前
      問一次「現在更新嗎？[Y/n]」；回答 n 當天就不再問，只留一行提示）；環境變數 AI_USAGE_NO_UPDATE_CHECK=1 也可以
  "token_log": false
      不在背景自動記錄 token 用量（aub tokens 執行時還是會讀）；環境變數 AI_USAGE_NO_TOKEN_LOG=1 也可以
  "prices": { "模型名稱": { "in": 3, "out": 15, "cache_read": 0.3, "cache_write": 3.75, "cache_write_1h": 6 } }
      補上或改掉某個模型的 API 價格（美元 / 每百萬 tokens），aub tokens 估價用。
      in、out 必填；cache_read、cache_write 沒寫 = 輸入價，cache_write_1h 沒寫 = cache_write
""", """See the usage of every Claude Code / Codex / Antigravity account at once, and open those tools with a chosen account.

  aub [--fresh]                    one table with every account (--json for JSON)
  aub pick [--tools tool,…]        compare the accounts of all tools and print what aub auto would open (does not open it)
  aub watch [seconds]              keep the table updated in the terminal (default 60 s, minimum 30 s); Ctrl-C to quit
  aub line [--ansi|--tmux]         one-line summary for tmux / Starship / p10k status bars (cached for 2 minutes)
  aub statusline [-- cmd…]         statusLine for Claude Code; a previous statusLine command can follow `--`:
                                   its output is shown as before and this line is added after it
  aub statusline --install         write it into ~/.claude/settings.json (an existing statusLine is chained in front)
  aub statusline --uninstall       restore the previous statusLine
  aub log [--days N] [--tool T] [--account A]
                                   usage history: one curve per account (7 days by default); --raw lists records,
                                   --csv exports, --path prints where the log is
  aub tokens [--days N | --all] [--daily] [--tool T] [--account A] [--model M]
                                   token log: how many tokens each account and model used, and what that would
                                   cost at API prices (7 days by default); --daily gives one row per day,
                                   --json / --csv export, --path prints where the log is
  aub init zsh|bash|fish           print the command that loads the shell functions and Tab completion:
                                   eval "$(aub init zsh)"
  aub version                      current version, and check for a newer one (--version only prints it, offline)

Opening a tool (tool = claude, codex, agy):                                            older name
  aub as <tool> <account> [args]   open with that account                            <tool>-as
  aub alt <tool> [args]            open with the account after the current one       <tool>-alt
  aub auto [tool] [args]           pick an account by remaining quota;               <tool>-auto, ai-auto
                                   without a tool: compare every tool
  aub native <tool> [args]         open with the native login (claude, codex)
  aub add <tool> <name>            add an account                                    <tool>-add
  aub rename <tool> <old> <new>    rename an account (login, config, logs)           <tool>-rename

aub is the short name of ai-usage; they are the same program. The older names (claude-as, codex-alt, ai-auto…)
are shell functions and keep working.

Table: ▶ current account   ★ the account auto would pick for that tool   ┃ time elapsed in the window
Colours: blue = fine   orange = using quota faster than time passes   red = 90% or more used

The statusline never goes online: the current account's usage comes from the data Claude Code passes in (and is
written to the shared cache, so the menu bar app and claude-usage need not query that account); other accounts are
read from the cache. The current account's name comes from the environment variable AI_USAGE_ACCOUNT (set by
aub as / alt / auto, claude-as and the others, and the claude function); without it (for example when the claude
binary is run directly) the name is followed by "?" and nothing is written to the cache or the log.

The token log (Claude Code, Codex and Antigravity) is read from the session files those tools keep on this
computer (~/.claude/projects, ~/.codex/sessions, ~/.gemini/antigravity-cli/conversations). Only model names and
token counts are taken, added up per day in ~/.local/state/ai-usage/tokens.db; the conversations themselves are not
read and nothing goes online. The tools delete old session files themselves, so the status line, the launchers,
aub and the menu bar app read them as they go (in the background at most every 5 minutes). The API price is
an estimate from the public price lists; a subscription is not billed this way. Antigravity is experimental: the
format of its files is undocumented, the account is worked out from the log of each of its runs (it keeps those
only for a while, so older usage is listed as "unknown"), and it records no cache-write tokens.

Top-level keys you can add to ~/.config/ai-usage/config.json:
  "auto": { "tools": ["claude", "codex"], "weights": { "claude": 2 } }
      for aub auto. tools = which tools take part (default: every installed one; earlier wins a tie);
      weights = a multiplier for that tool's scores (default 1)
  "lang": "zh" or "en"
      interface language. Default: follow the system language (Chinese in a Chinese locale, English otherwise);
      the environment variable AI_USAGE_LANG takes precedence
  "update_check": false
      do not check for new versions automatically and do not ask to update (normally GitHub is asked for the
      version number at most once a day; when a newer one exists, "Update now? [Y/n]" is asked after a table or
      before a tool is opened; after an n only a line is shown for the rest of the day);
      AI_USAGE_NO_UPDATE_CHECK=1 works too
  "token_log": false
      do not record token usage in the background (aub tokens still reads it when run);
      AI_USAGE_NO_TOKEN_LOG=1 works too
  "prices": { "model-name": { "in": 3, "out": 15, "cache_read": 0.3, "cache_write": 3.75, "cache_write_1h": 6 } }
      add or replace the API price of a model (USD per million tokens), used by aub tokens.
      in and out are required; cache_read and cache_write default to the input price, cache_write_1h to cache_write
""")

HOME_DIR = os.path.expanduser("~")
OVERVIEW = f"{CACHE_DIR}/overview.json"
CLAUDE_CACHE = f"{CACHE_DIR}/claude-usage.json"
CLAUDE_STATE = f"{CLAUDE_DIR}/.current-account"
SPAN = {"h5": 5 * 3600, "d7": 7 * 86400}
TOOLS = (("claude", "Claude Code"), ("codex", "Codex"), ("agy", "Antigravity"))
FAMILIES = (("gemini", "Gemini"), ("claude", "Claude·GPT"))
METER = 14

# ---- 顏色 ----------------------------------------------------------------------
COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def paint(code, text):
    return f"\033[{code}m{text}\033[0m" if COLOR else text


BLUE, ORANGE, RED, DIM, BOLD, GREEN = "38;5;39", "38;5;214", "38;5;196", "2", "1", "38;5;42"


def pace(pct, elapsed):
    """同選單列 App：≥90% 紅；用量比時間進度快 10% 以上橘；其餘藍。"""
    if pct >= 90:
        return RED
    if elapsed is not None and pct / 100 > elapsed + 0.1:
        return ORANGE
    return BLUE


def elapsed_of(w, span, now):
    if not w or not w.get("resetsAt") or w["resetsAt"] <= now:
        return None
    return max(0.0, min(1.0, 1 - (w["resetsAt"] - now) / span))


def dur(secs):
    secs = int(secs)
    if secs >= 86400:
        return f"{secs // 86400}d{secs % 86400 // 3600}h"
    if secs >= 3600:
        return f"{secs // 3600}h{secs % 3600 // 60:02d}m"
    return f"{max(1, secs // 60)}m"


def meter(pct, elapsed):
    fill = max(0, min(METER, round(pct / 100 * METER)))
    mark = None if elapsed is None else min(METER - 1, int(elapsed * METER))
    col = pace(pct, elapsed)
    out = []
    for i in range(METER):
        if i == mark:
            out.append(paint("1;97", "┃"))
        elif i < fill:
            out.append(paint(col, "━"))
        else:
            out.append(paint("38;5;240", "─"))
    return "".join(out)


def cell(w, span, now, none="—"):
    """一個窗口：長條 + 已用 % + 距重置時間；沒開窗 = —（none：這個帳號根本沒有這種額度時改顯示的字）。"""
    if not w:
        return paint(DIM, pad(none, METER + 13))
    pct = w["pct"]
    if w.get("resetsAt") and w["resetsAt"] <= now:     # 已過重置時間 → 全新窗口
        pct = 0.0
    e = elapsed_of(w, span, now)
    left = dur(w["resetsAt"] - now) if e is not None else ""
    return f"{meter(pct, e)} {paint(pace(pct, e), f'{pct:3.0f}%')} {paint(DIM, f'{left:<7}')}"


# ---- 取資料 --------------------------------------------------------------------
def report(tool, fresh, claude_ttl=None):
    """一個工具的查詢結果。出錯時回傳 {"failed": 原因}：其他工具照常顯示，而且看得到是什麼錯。"""
    try:
        if tool == "claude":
            from . import claude
            return claude.report(fresh, claude_ttl)
        if tool == "codex":
            from . import codex
            return codex.report()
        from . import agy
        return agy.report(fresh)
    except Exception as e:
        return {"failed": f"{type(e).__name__}: {e}"[:160]}


def available(tool):
    if tool == "claude":
        return True
    if tool == "codex":
        return bool(shutil.which("codex")) or os.path.isdir(os.path.expanduser("~/.codex"))
    return IS_MAC and bool(shutil.which("agy"))     # agy 多帳號目前只支援 macOS


def fetch(fresh=False, only=None, claude_ttl=None):
    """三個工具（或 only 列的那幾個）一起查，整理成同一種格式：
    {tool: {"accounts": [{name, current, plan, error, note, groups: [(標籤, {h5, d7})]}], "best": 名稱}}"""
    tools = [t for t, _ in TOOLS if available(t) and (only is None or t in only)]
    with ThreadPoolExecutor(max(1, len(tools))) as ex:
        raw = dict(zip(tools, ex.map(lambda t: report(t, fresh, claude_ttl), tools)))
    now = time.time()
    out = {}
    for t in tools:
        d = raw.get(t)
        if not d or d.get("failed"):
            why = (d or {}).get("failed")
            out[t] = {"accounts": [], "error": tr(f"查詢失敗（{why}）", f"query failed ({why})") if why
                      else tr("查詢失敗", "query failed")}
            continue
        accts = []
        for a in d.get("accounts", []):
            if t == "agy":
                groups = []
                for fam, label in FAMILIES:
                    u = (a.get("usage") or {}).get(fam) or {}
                    groups.append((label, {k: {"pct": 100 - u[w]["left"], "resetsAt": u[w]["resetsAt"]}
                                           for k, w in (("h5", "5h"), ("d7", "7d")) if u.get(w)}))
                note = None if a.get("live") else (
                    tr(f"{dur(now - a['at'])}前的記錄", f"recorded {dur(now - a['at'])} ago") if a.get("at")
                    else tr("沒有記錄（用這個帳號開一次 agy）", "no record (start agy once with this account)"))
                accts.append({"name": a["name"], "current": a.get("current"), "plan": None,
                              "error": None, "note": note, "groups": groups})
            else:
                note = None
                if a.get("cachedAt") and now - a["cachedAt"] > 90:
                    note = tr(f"{dur(now - a['cachedAt'])}前", f"{dur(now - a['cachedAt'])} ago")
                if t == "claude" and a.get("stale"):   # 沿用舊數字：說明為什麼查不到新的
                    from . import claude
                    why = claude.stale_reason(a["name"], a["stale"])
                    note = (note + tr("（", " (") + why + tr("）", ")")) if note else why
                if a.get("status"):                    # ⚠ 開頭 = 現在不能用，scores() 靠它排除；allowed_warning 還能用
                    note = (("⚠ " if status_blocks(a["status"]) else "") + a["status"]
                            + (tr("，", ", ") + note if note else ""))
                accts.append({"name": a["name"], "current": a.get("current"), "plan": a.get("plan"),
                              "error": a.get("error"), "note": note, "no5h": bool(a.get("no5h")),
                              "groups": [(None, {k: a[k] for k in ("h5", "d7") if a.get(k)})]})
        out[t] = {"accounts": accts, "best": best(t, accts, now)}
    return {"at": int(now), "tools": out}


def scores(tool, accts, now, group=0):
    """和 *-auto 同一套評分：[(帳號, 分數, 說明)]，分數 None = 不可用。
    agy 每個帳號有兩組額度，group 指定看哪一組（0 = Gemini）。"""
    weights = config(tool)["weights"]
    rows = []
    for a in accts:
        if a["error"]:
            rows.append((a["name"], None, a["error"]))
            continue
        if (a["note"] or "").startswith("⚠"):
            rows.append((a["name"], None, a["note"][1:].strip()))
            continue
        g = a["groups"][group][1] if group < len(a["groups"]) else None
        if g is None or (tool == "agy" and not g):
            rows.append((a["name"], None, tr("沒有用量資料", "no usage data")
                         + (tr("（用這個帳號開一次 agy 就會記錄）", " (start agy once with this account to record it)")
                            if tool == "agy" else "")))
            continue
        rows.append((a["name"], *score_account(g.get("h5"), g.get("d7"), weight(weights, a["name"]), now)))
    return rows


def best(tool, accts, now):
    """該工具的 *-auto 會選的帳號；agy 看 Gemini 額度。"""
    ok = [r for r in scores(tool, accts, now) if r[1] is not None]
    return max(ok, key=lambda r: r[1])[0] if ok else None


# ---- 跨工具挑選（ai-auto）------------------------------------------------------
def launchable(tool):
    """ai-auto 選了就要開得起來：執行檔在 PATH 上；agy 的多帳號切換只支援 macOS。"""
    return bool(shutil.which(tool)) and (tool != "agy" or IS_MAC)


def choose(a):
    """所有工具的帳號一起比：排名印到 stderr，回傳 (工具, 帳號)；沒有可用的 → exit 1。"""
    known = [t for t, _ in TOOLS]
    cfg = config("auto")
    want = cfg.get("tools") or known
    if not isinstance(want, list):
        sys.exit(tr('設定檔的 auto.tools 要是陣列，例如 ["claude", "codex"]',
                    'auto.tools in the config file must be an array, e.g. ["claude", "codex"]'))
    bad = [t for t in want if t not in known]
    if bad:
        print(tr(f"設定檔 auto.tools 有不認得的工具：{'、'.join(map(str, bad))}（可用：{'、'.join(known)}）",
                 f"auto.tools in the config file has unknown tools: {', '.join(map(str, bad))} (known: {', '.join(known)})"),
              file=sys.stderr)
    if "--tools" in a:                                 # 只在這幾個工具裡選
        i = a.index("--tools")
        only = a[i + 1].split(",") if i + 1 < len(a) else sys.exit(
            tr(f"用法：{SELF} pick --tools claude,codex", f"Usage: {SELF} pick --tools claude,codex"))
        want = [t for t in want if t in only]
    tools = [t for i, t in enumerate(want) if t in known and t not in want[:i]]
    missing = [t for t in tools if not launchable(t)]
    tools = [t for t in tools if t not in missing]
    if not tools:
        sys.exit(tr("沒有可以開的工具", "No tool can be opened")
                 + (tr(f"（找不到指令：{'、'.join(missing)}）", f" (commands not found: {', '.join(missing)})") if missing else ""))

    data = fetch(fresh="--fresh" in a, only=tools, claude_ttl=120)["tools"]
    now = time.time()
    title = dict(TOOLS)
    agy_group = 1 if os.environ.get("AGY_FAMILY") == "claude" else 0
    rows = []                                          # (工具, 帳號, 分數, 說明)
    for t in tools:
        d = data.get(t) or {"accounts": [], "error": tr("查詢失敗", "query failed")}
        if d.get("error"):
            rows.append((t, "", None, d["error"]))
            continue
        tw = weight(cfg["weights"], t)
        locked = None
        if t == "agy":                                 # 所有 agy 共用一個登入：有 agy 在跑就不能換帳號
            from . import agy
            if agy.agy_running():
                locked = {x["name"] for x in d["accounts"] if not x["current"]}
        for name, sc, why in scores(t, d["accounts"], now, agy_group if t == "agy" else 0):
            if sc is not None and locked and name in locked:
                sc, why = None, tr("有 agy 正在執行，不能換帳號", "agy is running, so the account cannot be switched")
            elif sc is not None and tw != 1:
                sc, why = sc * tw, f"{why}{tr('，', ', ')}{title[t]} ×{tw:g}"
            rows.append((t, name, sc, why))

    rows.sort(key=lambda r: -(r[2] if r[2] is not None else -1))     # 同分照 tools、帳號原本的順序
    wt = max(width(title[r[0]]) for r in rows) + 2 if rows else 0
    wn = max([width(r[1]) for r in rows] + [0]) + 2
    for t, name, sc, why in rows:
        print(f"  {'  ✗  ' if sc is None else f'{sc:5.2f}'}  {pad(title[t], wt)}{pad(name, wn)}{why}", file=sys.stderr)
    ok = [r for r in rows if r[2] is not None]
    if not ok:
        print(tr("沒有可用的帳號", "No usable account"), file=sys.stderr)
        sys.exit(1)
    return ok[0][0], ok[0][1]


def pick(a):
    """ai-usage pick：把 choose 的結果印成「工具 帳號」。"""
    print(*choose(a))


def save_overview(data):
    os.makedirs(CACHE_DIR, exist_ok=True)
    try:
        os.remove(OVERVIEW + ".refreshing")
    except OSError:
        pass
    tmp = OVERVIEW + ".tmp"
    json.dump(data, open(tmp, "w"))
    os.replace(tmp, OVERVIEW)


def load_overview(ttl):
    """快取太舊就在背景更新、先回舊資料（給狀態列用，不能卡住）；完全沒有快取才當場查。"""
    try:
        d = json.load(open(OVERVIEW))
    except (OSError, ValueError):
        d = None
    if d and time.time() - d.get("at", 0) < ttl:
        return d
    if d is None:
        d = fetch()
        save_overview(d)
        return d
    flag = OVERVIEW + ".refreshing"
    try:
        busy = time.time() - os.path.getmtime(flag) < 120
    except OSError:
        busy = False
    if not busy:
        open(flag, "w").close()
        subprocess.Popen([sys.executable, "-m", "ai_usage_bar.cli", "--json"],
                         env={**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(__file__)))},
                         cwd=HOME_DIR, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return d


# ---- 表格 ----------------------------------------------------------------------
def table(data):
    now = time.time()
    rows = []
    names = [a["name"] + (f" · {g[0]}" if g[0] else "")
             for t in data["tools"].values() for a in t["accounts"] for g in a["groups"] or [(None,)]]
    w = max([len(n) for n in names] + [12]) + 2
    gap = " " * 3
    rows.append(paint(DIM, "    " + pad("", w) + pad(tr("5 小時", "5 hours"), METER + 13) + gap + tr("7 天", "7 days")))
    for tool, title in TOOLS:
        t = data["tools"].get(tool)
        if t is None:
            continue
        rows.append(paint(BOLD, title))
        if t.get("error"):
            rows.append("    " + paint(RED, t["error"]))
        for a in t["accounts"]:
            mark = paint(GREEN, "▶") if a["current"] else " "
            star = paint(ORANGE, "★") if a["name"] == t.get("best") else " "
            if a["error"]:
                rows.append(f" {mark}{star} {pad(a['name'], w)}{paint(RED, a['error'])}")
                continue
            for i, (label, g) in enumerate(a["groups"]):
                shown = a["name"] if i == 0 else " " * len(a["name"])
                vis = len(shown) + (3 + len(label) if label else 0)
                name = shown + (paint(DIM, f" · {label}") if label else "")
                lead = f" {mark}{star} " if i == 0 else "    "
                extra = []
                if i == 0 and a.get("plan"):
                    extra.append(a["plan"])
                if i == 0 and a.get("note"):
                    extra.append(a["note"])
                tail = paint(DIM, "  " + tr("，", ", ").join(extra)) if extra else ""
                none = tr("沒有 5 小時額度", "no 5-hour limit") if a.get("no5h") else "—"
                rows.append(lead + name + " " * max(1, w - vis)
                            + cell(g.get("h5"), SPAN["h5"], now, none) + gap + cell(g.get("d7"), SPAN["d7"], now) + tail)
    rows.append("")
    rows.append(paint(DIM, tr("▶ 目前帳號  ★ auto 會選  ┃ 時間進度  ", "▶ current  ★ auto pick  ┃ time elapsed  "))
                + paint(BLUE, tr("藍", "blue")) + paint(DIM, tr(" 正常 ", " fine  "))
                + paint(ORANGE, tr("橘", "orange")) + paint(DIM, tr(" 用得比時間快 ", " ahead of time  "))
                + paint(RED, tr("紅", "red")) + paint(DIM, " ≥90%"))
    return "\n".join(rows)


def watch(interval):
    import signal
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.default_int_handler)   # 被關掉時也還原畫面
    out = sys.stdout
    out.write("\033[?1049h\033[?25l")
    try:
        while True:
            data = fetch()
            save_overview(data)
            stamp = time.strftime("%H:%M:%S")
            note = update.notice()
            out.write("\033[H\033[J" + table(data)
                      + paint(DIM, tr(f"\n每 {interval} 秒更新 · 上次 {stamp} · Ctrl-C 離開",
                                      f"\nupdates every {interval} s · last {stamp} · Ctrl-C to quit"))
                      + (paint(ORANGE, "\n↑ " + note) if note else "") + "\n")
            out.flush()
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
    finally:
        out.write("\033[?25h\033[?1049l")
        out.flush()


# ---- 一行摘要 ------------------------------------------------------------------
SHORT = {"claude": "Claude", "codex": "Codex", "agy": "Gemini"}


def line(data, style):
    """每個工具的目前帳號（沒有就第一個）：5 小時 / 7 天已用 %。"""
    now = time.time()
    parts = []
    for tool, _ in TOOLS:
        t = data["tools"].get(tool)
        if not t or not t["accounts"]:
            continue
        a = next((x for x in t["accounts"] if x["current"]), t["accounts"][0])
        if a["error"] or not a["groups"]:
            continue
        g = a["groups"][0][1]
        vals = []
        for k in ("h5", "d7"):
            w = g.get(k)
            pct = 0.0 if not w or (w.get("resetsAt") and w["resetsAt"] <= now) else w["pct"]
            vals.append((pct, pace(pct, elapsed_of(w, SPAN[k], now))))
        worst = max(vals, key=lambda v: v[0])[1]
        h5 = "—" if a.get("no5h") and not g.get("h5") else f"{vals[0][0]:.0f}"      # 這個方案沒有 5 小時額度
        text = f"{SHORT[tool]} {h5}·{vals[1][0]:.0f}%"
        if style == "ansi":
            text = f"\033[{worst}m{text}\033[0m"
        elif style == "tmux":
            text = {RED: "#[fg=red]", ORANGE: "#[fg=colour214]"}.get(worst, "") + text + "#[default]"
        parts.append(text)
    return "  ".join(parts)


# ---- Claude Code statusLine ----------------------------------------------------
def live_only(rl):
    """Claude Code 傳來的 rate_limits → {h5, d7}。"""
    r = {}
    for src, key in (("five_hour", "h5"), ("seven_day", "d7")):
        w = rl.get(src) or {}
        if w.get("used_percentage") is not None:
            r[key] = {"pct": float(w["used_percentage"]),
                      "resetsAt": int(w["resets_at"]) if w.get("resets_at") else None}
    return r


def record_live(name, rl):
    """把 Claude Code 傳來的目前帳號用量寫進共用快取（同 claude-usage / 選單列 App 的格式）。"""
    r = live_only(rl)
    if not r:
        return None
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(CLAUDE_CACHE + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            cache = json.load(open(CLAUDE_CACHE))
        except (OSError, ValueError):
            cache = {}
        e = cache.get(name) or {}
        # no5h = 這個方案有沒有 5 小時額度。Claude Code 傳來的資料看不出來（沒有額度和窗口還沒開始都是
        # 沒有 five_hour），要靠查詢得知（claude.probe）；這裡沿用查到的答案，免得每次更新都把它蓋掉。
        old = e.get("r") if isinstance(e.get("r"), dict) else {}
        if "h5" in r:
            r["no5h"] = False      # 有 5 小時的數字 = 有這種額度
        elif "no5h" in old:
            r["no5h"] = old["no5h"]
        if e.get("r") != r or time.time() - e.get("at", 0) > 60:
            e.update(at=time.time(), r=r)
            cache[name] = e
            tmp = CLAUDE_CACHE + ".tmp"
            json.dump(cache, open(tmp, "w"))
            os.replace(tmp, CLAUDE_CACHE)
    log_usage("claude", name, r.get("h5"), r.get("d7"), src="statusline")
    return r


SETTINGS = os.path.expanduser("~/.claude/settings.json")


def token_log(session=None, name=None):
    """Token 記錄（tokens.py）：在背景把新的用量記下來（幾分鐘最多一次）。狀態列另外記下「這個對話是哪個帳號」，
    之後才對得上對話記錄裡的帳號 ID。只是順便做的事，出錯不影響呼叫端。"""
    try:
        from . import tokens
        if session and name:
            tokens.note_session(session, name)
        tokens.scan_later()
    except Exception:
        pass


def install_statusline(remove=False):
    import shlex
    try:
        st = json.load(open(SETTINGS))
    except FileNotFoundError:
        st = {}
    except ValueError:
        sys.exit(tr(f"{SETTINGS} 不是合法 JSON，未修改", f"{SETTINGS} is not valid JSON; nothing was changed"))
    cur = (st.get("statusLine") or {}).get("command", "")
    # 用 PATH 上的路徑（Homebrew 的 Cellar 路徑升級後會變）。一律寫 ai-usage，用 aub 執行時也是：移除時靠這個名字認
    mine = shlex.quote(shutil.which("ai-usage")
                       or os.path.join(os.path.dirname(os.path.realpath(sys.argv[0])), "ai-usage")) + " statusline"
    ours = "ai-usage" in cur and " statusline" in cur
    if remove:
        if not ours:
            return print(tr("statusLine 沒有使用 ai-usage，不用移除", "statusLine does not use ai-usage; nothing to remove"))
        prev = cur.split(" -- ", 1)[1] if " -- " in cur else ""
        if prev:
            st["statusLine"]["command"] = prev
        else:
            st.pop("statusLine", None)
        msg = tr(f"已還原成：{prev}", f"Restored: {prev}") if prev else tr("已移除 statusLine", "Removed statusLine")
    else:
        if ours:
            return print(tr("已經裝好了：", "Already installed: ") + cur)
        st["statusLine"] = {**(st.get("statusLine") or {}), "type": "command",
                            "command": mine + (f" -- {cur}" if cur else "")}
        msg = tr("已設定 statusLine" + (f"（原本的 {cur} 照常顯示）" if cur else "") + "；新開的 Claude Code 就會看到",
                 "statusLine is set" + (f" (the previous {cur} is still shown)" if cur else "")
                 + "; newly started Claude Code sessions will show it")
    if os.path.exists(SETTINGS):
        shutil.copy2(SETTINGS, SETTINGS + ".bak-ai-usage")
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    tmp = SETTINGS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, SETTINGS)
    print(msg)


def statusline(argv):
    global COLOR
    if "--install" in argv or "--uninstall" in argv:
        return install_statusline(remove="--uninstall" in argv)
    COLOR = not os.environ.get("NO_COLOR")
    raw = sys.stdin.read()
    if "--" in argv:                                   # 先跑原本的 statusLine
        chained = argv[argv.index("--") + 1:]
        if chained:
            try:
                r = subprocess.run(chained, input=raw, capture_output=True, text=True, timeout=5)
                if r.stdout.strip():
                    print(r.stdout.rstrip("\n"))
            except (OSError, subprocess.TimeoutExpired):
                pass
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    cfg = config("claude")
    # 只相信 claude / claude-as 設的 AI_USAGE_ACCOUNT。Claude Code 不會把 CLAUDE_CODE_OAUTH_TOKEN
    # 傳給 statusLine，狀態檔又只記得最後開的帳號，所以認不出帳號時只顯示、不寫快取和記錄，
    # 免得把別的帳號的數字記到這個帳號頭上。
    name = os.environ.get("AI_USAGE_ACCOUNT")
    sure = bool(name)
    if sure:
        name = renamed("claude", name)                 # 開著的時候帳號被 claude-rename 改了名
    if not name:
        try:
            name = open(CLAUDE_STATE).read().strip() or cfg["default"]
        except OSError:
            name = cfg["default"]
    rl = (data.get("rate_limits") or {}) if isinstance(data, dict) else {}
    live = record_live(name, rl) if sure else live_only(rl)
    try:
        cache = json.load(open(CLAUDE_CACHE))
    except (OSError, ValueError):
        cache = {}
    now = time.time()

    def usage(n):
        return live if n == name and live else (cache.get(n) or {}).get("r") or {}

    def pct(w):
        return 0.0 if not w or (w.get("resetsAt") and w["resetsAt"] <= now) else w["pct"]

    def fmt(r, compact=False):
        bits = []
        for k, label in (("h5", "5h"), ("d7", "7d")):
            w = r.get(k)
            if k == "h5" and not w and r.get("no5h"):  # 這個方案沒有 5 小時額度：不顯示成 0%
                if compact:
                    bits.append(paint(DIM, "—"))
                continue
            p = pct(w)
            col = pace(p, elapsed_of(w, SPAN[k], now))
            bits.append(paint(col, f"{p:.0f}%") if compact else f"{label} " + paint(col, f"{p:.0f}%"))
        return "/".join(bits) if compact else " ".join(bits)

    me = usage(name)
    parts = [paint(GREEN, f"● {name}" + ("" if sure else "?")) + " " + fmt(me)]
    others = [n for n in cache if n != name]
    order = cfg["order"]
    others.sort(key=lambda n: order.index(n) if n in order else len(order))
    if others:
        parts.append(paint(DIM, tr("其他 ", "others ")) + "  ".join(f"{n} {fmt(cache[n].get('r') or {}, True)}" for n in others))
    # 目前帳號快不能用時才提示，平常不吵
    if me and (100 - pct(me.get("h5")) < 15 or 100 - pct(me.get("d7")) < 10):
        cand = []
        for n in others:
            r = cache[n].get("r") or {}
            sc, _ = score_account(r.get("h5"), r.get("d7"), weight(cfg["weights"], n), now)
            if sc is not None:
                cand.append((sc, n))
        if cand:
            auto = "aub auto claude" if shutil.which("aub") else "claude-auto"      # 後者要載入 shell 函式才有
            parts.append(paint(ORANGE, tr(f"額度快用完 → /exit 後 {auto} -c（{max(cand)[1]}）",
                                          f"quota almost used up → /exit, then {auto} -c ({max(cand)[1]})")))
        else:
            parts.append(paint(RED, tr("所有帳號額度都快用完", "every account is almost out of quota")))
    print(paint(DIM, " │ ").join(parts))
    token_log(data.get("session_id") if isinstance(data, dict) else None, name if sure else None)


# ---- 用量記錄 ------------------------------------------------------------------
SPARK = "▁▂▃▄▅▆▇█"


def spark(recs, key, start, end, n):
    """把 [start, end) 切成 n 格，每格取該格最高的已用 %；空格沿用前一筆（窗口重置了就算 0）。"""
    step = (end - start) / n
    out, i, last = [], 0, None
    for b in range(n):
        lo, hi = start + b * step, start + (b + 1) * step
        vals = []
        while i < len(recs) and recs[i]["t"] < hi:
            if recs[i].get(key) is not None:
                last = recs[i]
                if recs[i]["t"] >= lo:
                    vals.append(recs[i][key])
            i += 1
        if not vals and last is not None:
            reset = last.get(key + "_reset")
            vals = [0.0 if reset and reset <= lo else last[key]]
        if not vals:
            out.append(paint(DIM, "·"))
            continue
        v = max(vals)
        out.append(paint(pace(v, None), SPARK[min(7, int(v / 100 * 8))]))
    return "".join(out)


def show_log(a):
    def opt(flag, default=None):
        return a[a.index(flag) + 1] if flag in a and a.index(flag) + 1 < len(a) else default
    if "--path" in a:
        return print(LOG_DIR)
    days = float(opt("--days", 7))
    tool, account = opt("--tool"), opt("--account")
    now = time.time()
    recs = [r for r in read_log(now - days * 86400)
            if (not tool or r["tool"] == tool) and (not account or r["account"] == account)]
    if "--csv" in a:
        import csv
        w = csv.writer(sys.stdout)
        cols = ["t", "tool", "account", "family", "h5", "h5_reset", "d7", "d7_reset", "src"]
        w.writerow(["time"] + cols[1:])
        for r in recs:
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["t"]))]
                       + [r.get(c) if not c.endswith("_reset") or not r.get(c)
                          else time.strftime("%Y-%m-%d %H:%M", time.localtime(r[c])) for c in cols[1:]])
        return
    if "--raw" in a:
        for r in recs:
            who = "/".join(x for x in (r["tool"], r["account"], r.get("family")) if x)
            vals = "  ".join(f"{k} {r[k]:5.1f}%" for k in ("h5", "d7") if r.get(k) is not None)
            print(f"{time.strftime('%m/%d %H:%M', time.localtime(r['t']))}  {pad(who, 34)}{vals}  {paint(DIM, r.get('src', ''))}")
        return
    if not recs:
        return print(tr(f"還沒有記錄（{LOG_DIR}）。查詢用量時會自動記錄：ai-usage、*-usage、選單列 App、Claude Code 狀態列。",
                        f"No records yet ({LOG_DIR}). Usage is recorded whenever it is queried: ai-usage, *-usage, "
                        "the menu bar app and the Claude Code status line."))
    series = {}
    for r in recs:
        series.setdefault((r["tool"], r["account"], r.get("family")), []).append(r)
    n7 = 28
    names = {k: k[1] + (f" · {dict(FAMILIES).get(k[2], k[2])}" if k[2] else "") for k in series}
    w = max(width(v) for v in names.values()) + 2
    head7 = tr(f"7 天用量（最近 {days:g} 天）", f"7-day usage (last {days:g} days)")
    head5 = tr("5 小時用量（最近 24 小時）", "5-hour usage (last 24 hours)")
    print(paint(DIM, f"    {pad('', w)}{pad(head7, n7 + 7)}   {head5}"))
    for tool, title in TOOLS:
        keys = [k for k in series if k[0] == tool]
        if not keys:
            continue
        print(paint(BOLD, title))
        order = config(tool)["order"]
        keys.sort(key=lambda k: (order.index(k[1]) if k[1] in order else len(order), k[1], k[2] or ""))
        for k in keys:
            rs = series[k]
            latest = rs[-1]
            d7 = spark(rs, "d7", now - days * 86400, now, n7)
            h5 = spark(rs, "h5", now - 86400, now, 24)
            cur = []
            for key in ("d7", "h5"):
                v, reset = latest.get(key), latest.get(key + "_reset")
                v = 0.0 if v is not None and reset and reset <= now else v
                cur.append("  —" if v is None else f"{v:3.0f}%")
            count = tr(f"{len(rs)} 筆", f"{len(rs)} record{'' if len(rs) == 1 else 's'}")
            print(f"    {pad(names[k], w)}{d7} {cur[0]}   {h5} {cur[1]}  {paint(DIM, count)}")
    print(paint(DIM, tr("\n左邊是最舊、右邊是現在；▁→█ = 0→100% 已用。逐筆：ai-usage log --raw　匯出：ai-usage log --csv > usage.csv",
                        "\nOldest on the left, now on the right; ▁→█ = 0→100% used. "
                        "Records: ai-usage log --raw   Export: ai-usage log --csv > usage.csv")))


def shell_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(here, "shell"), os.path.join(here, "..", "..", "shell")):
        if os.path.isdir(d):
            d = os.path.realpath(d)
            # Homebrew：Cellar/<名稱>/<版本>/ 升級後會變，改用固定的 opt/<名稱>/
            import re
            opt = re.sub(r"/Cellar/([^/]+)/[^/]+/", r"/opt/\1/", d)
            return opt if opt != d and os.path.isdir(opt) else d
    sys.exit(tr("找不到 shell 函式檔", "Cannot find the shell function files"))


def init(a):
    sh = a[0] if a else os.path.basename(os.environ.get("SHELL", "zsh"))
    if sh not in ("zsh", "bash", "fish"):
        sys.exit(tr(f"用法：{SELF} init zsh|bash|fish", f"Usage: {SELF} init zsh|bash|fish"))
    import shlex
    print(f"source {shlex.quote(os.path.join(shell_dir(), 'ai-usage.' + sh))}")


# ---- main ----------------------------------------------------------------------
def main():
    a = sys.argv[1:]
    cmd = a[0] if a and not a[0].startswith("-") else "table"
    if cmd in ("as", "alt", "auto", "native", "add", "rename"):  # 後面的參數是給工具的（包括 --help），所以最先處理
        from . import launch
        return launch.main(cmd, a[1:])
    if cmd in ("help", "-h", "--help") or "-h" in a or "--help" in a:
        return print(HELP)
    if a and a[0] in ("--version", "-V"):
        return print(f"{SELF} {__version__}")
    if cmd == "version":
        sys.exit(update.report())
    if cmd == "statusline":
        return statusline(a[1:])
    if cmd == "log":
        return show_log(a[1:])
    if cmd == "tokens":
        from . import tokens
        return tokens.main(a[1:])
    if cmd == "pick":
        return pick(a[1:])
    if cmd == "init":
        return init(a[1:])
    if cmd == "line":
        style = "ansi" if "--ansi" in a else "tmux" if "--tmux" in a else "plain"
        print(line(load_overview(120), style))
        return token_log()
    if cmd == "watch":
        n = next((int(x) for x in a[1:] if x.isdigit()), 60)
        return watch(max(30, n))
    if cmd != "table":
        print(HELP)
        sys.exit(1)
    if "--json" in a:
        data = fetch(fresh="--fresh" in a)
        save_overview(data)
        print(json.dumps(data, ensure_ascii=False))
        return token_log()
    with ThreadPoolExecutor(1) as ex:                  # 查新版和查用量同時跑，不多等
        newer = ex.submit(update.pending)
        data = fetch(fresh="--fresh" in a)
    save_overview(data)
    print(table(data))
    token_log()
    if newer.result():
        update.show(newer.result(), lambda s: paint(ORANGE, s))


if __name__ == "__main__":     # python -m ai_usage_bar.cli（背景更新用）
    main()
