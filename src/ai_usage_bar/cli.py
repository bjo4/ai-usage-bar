"""一次看 Claude Code / Codex / Antigravity 所有帳號的用量。

  ai-usage [--fresh]               一張表列出所有帳號（--json 輸出 JSON）
  ai-usage pick [--tools 工具,…]   所有工具的帳號一起比，印出 ai-auto 會開哪個（只看不開）
  ai-usage watch [秒數]            在終端機持續更新（預設 60 秒，最少 30 秒），Ctrl-C 離開
  ai-usage line [--ansi|--tmux]    一行摘要，給 tmux / Starship / p10k 等狀態列用（快取 2 分鐘）
  ai-usage statusline [-- 指令…]   Claude Code 的 statusLine；`--` 後面可接原本的 statusLine 指令，
                                   它的輸出照常顯示，這一行接在最後
  ai-usage statusline --install    寫進 ~/.claude/settings.json（原本有 statusLine 就自動串在前面）
  ai-usage statusline --uninstall  還原成原本的 statusLine
  ai-usage log [--days N] [--tool T] [--account A]
                                   用量記錄：每個帳號的用量曲線（預設 7 天）；--raw 逐筆、--csv 匯出、--path 位置
  ai-usage init zsh|bash           印出載入 claude-as 等 shell 函式的指令：eval "$(ai-usage init zsh)"
  ai-usage version                 目前版本，並檢查有沒有新版（--version 只印版本，不連網）

表格：▶ 目前帳號　★ 該工具的 *-auto 會選的帳號　┃ 時間進度（這個窗口過了多久）
顏色：藍 = 正常　橘 = 用得比時間快　紅 = 用了 90% 以上

statusline 不連網：目前帳號的用量直接取自 Claude Code 傳進來的資料（同時寫進共用快取，
選單列 App 和 claude-usage 就不必再查這個帳號），其他帳號讀快取。
目前帳號的名稱取自環境變數 AI_USAGE_ACCOUNT（claude / claude-as / claude-alt / claude-auto 會設定）；
沒有這個變數（例如直接執行 claude 執行檔）時，名稱後面加「?」，只顯示、不寫快取和記錄。

有新版時，表格最後會多一行提示（一天最多向 GitHub 查一次版本號）。
關掉：AI_USAGE_NO_UPDATE_CHECK=1，或設定檔最上層加 "update_check": false。

ai-auto（shell 函式）= 開 ai-usage pick 選中的工具與帳號，參數原樣傳過去。評分和 *-auto 一樣，
只是所有工具放在一起比。設定檔最上層可以加：
  "auto": { "tools": ["claude", "codex"], "weights": { "claude": 2 } }
tools = 哪些工具參與（沒寫 = 裝了的都算；同分時排前面的優先）；weights = 工具的分數倍數（沒寫 = 1）。
"""
import fcntl, json, os, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

from . import __version__, update
from .common import (CACHE_DIR, CLAUDE_DIR, IS_MAC, LOG_DIR, config, log_usage, pad, read_log, renamed,
                     score, width, window_left)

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


def cell(w, span, now):
    """一個窗口：長條 + 已用 % + 距重置時間；沒開窗 = —。"""
    if not w:
        return paint(DIM, pad("—", METER + 13))
    pct = w["pct"]
    if w.get("resetsAt") and w["resetsAt"] <= now:     # 已過重置時間 → 全新窗口
        pct = 0.0
    e = elapsed_of(w, span, now)
    left = dur(w["resetsAt"] - now) if e is not None else ""
    return f"{meter(pct, e)} {paint(pace(pct, e), f'{pct:3.0f}%')} {paint(DIM, f'{left:<7}')}"


# ---- 取資料 --------------------------------------------------------------------
def report(tool, fresh, claude_ttl=None):
    try:
        if tool == "claude":
            from . import claude
            return claude.report(fresh, claude_ttl)
        if tool == "codex":
            from . import codex
            return codex.report()
        from . import agy
        return agy.report()
    except Exception:
        return None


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
        if not d:
            out[t] = {"accounts": [], "error": "查詢失敗"}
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
                    f"{dur(now - a['at'])}前的記錄" if a.get("at") else "沒有記錄（用這個帳號開一次 agy）")
                accts.append({"name": a["name"], "current": a.get("current"), "plan": None,
                              "error": None, "note": note, "groups": groups})
            else:
                note = f"{dur(now - a['cachedAt'])}前" if a.get("cachedAt") and now - a["cachedAt"] > 90 else None
                if a.get("status"):
                    note = f"⚠ {a['status']}" + (f"，{note}" if note else "")
                accts.append({"name": a["name"], "current": a.get("current"), "plan": a.get("plan"),
                              "error": a.get("error"), "note": note,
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
            rows.append((a["name"], None, "沒有用量資料" + ("（用這個帳號開一次 agy 就會記錄）" if tool == "agy" else "")))
            continue
        l5, h5 = window_left(g.get("h5"), 5, now)
        l7, h7 = window_left(g.get("d7"), 168, now)
        rows.append((a["name"], *score(l5, h5, l7, h7, weights.get(a["name"], 1))))
    return rows


def best(tool, accts, now):
    """該工具的 *-auto 會選的帳號；agy 看 Gemini 額度。"""
    ok = [r for r in scores(tool, accts, now) if r[1] is not None]
    return max(ok, key=lambda r: r[1])[0] if ok else None


# ---- 跨工具挑選（ai-auto）------------------------------------------------------
def launchable(tool):
    """ai-auto 選了就要開得起來：執行檔在 PATH 上；agy 的多帳號切換只支援 macOS。"""
    return bool(shutil.which(tool)) and (tool != "agy" or IS_MAC)


def pick(a):
    """所有工具的帳號一起比。說明印到 stderr，「工具 帳號」印到 stdout（給 ai-auto 用）；沒有可用的 → exit 1。"""
    known = [t for t, _ in TOOLS]
    cfg = config("auto")
    want = cfg.get("tools") or known
    if not isinstance(want, list):
        sys.exit('設定檔的 auto.tools 要是陣列，例如 ["claude", "codex"]')
    bad = [t for t in want if t not in known]
    if bad:
        print(f"設定檔 auto.tools 有不認得的工具：{'、'.join(map(str, bad))}（可用：{'、'.join(known)}）", file=sys.stderr)
    if "--tools" in a:                                 # shell 函式能開的工具（bash 版沒有 agy-as）
        i = a.index("--tools")
        only = a[i + 1].split(",") if i + 1 < len(a) else sys.exit("用法：ai-usage pick --tools claude,codex")
        want = [t for t in want if t in only]
    tools = [t for i, t in enumerate(want) if t in known and t not in want[:i]]
    missing = [t for t in tools if not launchable(t)]
    tools = [t for t in tools if t not in missing]
    if not tools:
        sys.exit("沒有可以開的工具" + (f"（找不到指令：{'、'.join(missing)}）" if missing else ""))

    data = fetch(fresh="--fresh" in a, only=tools, claude_ttl=120)["tools"]
    now = time.time()
    title = dict(TOOLS)
    agy_group = 1 if os.environ.get("AGY_FAMILY") == "claude" else 0
    rows = []                                          # (工具, 帳號, 分數, 說明)
    for t in tools:
        d = data.get(t) or {"accounts": [], "error": "查詢失敗"}
        if d.get("error"):
            rows.append((t, "", None, d["error"]))
            continue
        tw = cfg["weights"].get(t, 1) if isinstance(cfg["weights"], dict) else 1
        tw = tw if isinstance(tw, (int, float)) and not isinstance(tw, bool) and tw >= 0 else 1
        locked = None
        if t == "agy":                                 # 所有 agy 共用一個登入：有 agy 在跑就不能換帳號
            from . import agy
            if agy.agy_running():
                locked = {x["name"] for x in d["accounts"] if not x["current"]}
        for name, sc, why in scores(t, d["accounts"], now, agy_group if t == "agy" else 0):
            if sc is not None and locked and name in locked:
                sc, why = None, "有 agy 正在執行，不能換帳號"
            elif sc is not None and tw != 1:
                sc, why = sc * tw, f"{why}，{title[t]} ×{tw:g}"
            rows.append((t, name, sc, why))

    rows.sort(key=lambda r: -(r[2] if r[2] is not None else -1))     # 同分照 tools、帳號原本的順序
    wt = max(width(title[r[0]]) for r in rows) + 2 if rows else 0
    wn = max([width(r[1]) for r in rows] + [0]) + 2
    for t, name, sc, why in rows:
        print(f"  {'  ✗  ' if sc is None else f'{sc:5.2f}'}  {pad(title[t], wt)}{pad(name, wn)}{why}", file=sys.stderr)
    ok = [r for r in rows if r[2] is not None]
    if not ok:
        print("沒有可用的帳號", file=sys.stderr)
        sys.exit(1)
    print(ok[0][0], ok[0][1])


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
    rows.append(paint(DIM, "    " + pad("", w) + pad("5 小時", METER + 13) + gap + "7 天"))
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
                tail = paint(DIM, "  " + "，".join(extra)) if extra else ""
                rows.append(lead + name + " " * max(1, w - vis)
                            + cell(g.get("h5"), SPAN["h5"], now) + gap + cell(g.get("d7"), SPAN["d7"], now) + tail)
    rows.append("")
    rows.append(paint(DIM, "▶ 目前帳號  ★ *-auto 會選  ┃ 時間進度  ") + paint(BLUE, "藍") + paint(DIM, " 正常 ")
                + paint(ORANGE, "橘") + paint(DIM, " 用得比時間快 ") + paint(RED, "紅") + paint(DIM, " ≥90%"))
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
                      + paint(DIM, f"\n每 {interval} 秒更新 · 上次 {stamp} · Ctrl-C 離開")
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
        text = f"{SHORT[tool]} {vals[0][0]:.0f}·{vals[1][0]:.0f}%"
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
        if e.get("r") != r or time.time() - e.get("at", 0) > 60:
            e.update(at=time.time(), r=r)
            cache[name] = e
            tmp = CLAUDE_CACHE + ".tmp"
            json.dump(cache, open(tmp, "w"))
            os.replace(tmp, CLAUDE_CACHE)
    log_usage("claude", name, r.get("h5"), r.get("d7"), src="statusline")
    return r


SETTINGS = os.path.expanduser("~/.claude/settings.json")


def install_statusline(remove=False):
    import shlex
    try:
        st = json.load(open(SETTINGS))
    except FileNotFoundError:
        st = {}
    except ValueError:
        sys.exit(f"{SETTINGS} 不是合法 JSON，未修改")
    cur = (st.get("statusLine") or {}).get("command", "")
    # 用 PATH 上的路徑（Homebrew 的 Cellar 路徑升級後會變）
    mine = shlex.quote(shutil.which("ai-usage") or os.path.realpath(sys.argv[0])) + " statusline"
    ours = "ai-usage" in cur and " statusline" in cur
    if remove:
        if not ours:
            return print("statusLine 沒有使用 ai-usage，不用移除")
        prev = cur.split(" -- ", 1)[1] if " -- " in cur else ""
        if prev:
            st["statusLine"]["command"] = prev
        else:
            st.pop("statusLine", None)
        msg = f"已還原成：{prev}" if prev else "已移除 statusLine"
    else:
        if ours:
            return print("已經裝好了：" + cur)
        st["statusLine"] = {**(st.get("statusLine") or {}), "type": "command",
                            "command": mine + (f" -- {cur}" if cur else "")}
        msg = "已設定 statusLine" + (f"（原本的 {cur} 照常顯示）" if cur else "") + "；新開的 Claude Code 就會看到"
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
        parts.append(paint(DIM, "其他 ") + "  ".join(f"{n} {fmt(cache[n].get('r') or {}, True)}" for n in others))
    # 目前帳號快不能用時才提示，平常不吵
    l5, h5 = window_left(me.get("h5"), 5, now)
    l7, h7 = window_left(me.get("d7"), 168, now)
    if me and (l5 < 15 or l7 < 10):
        cand = []
        for n in others:
            r = cache[n].get("r") or {}
            a5, b5 = window_left(r.get("h5"), 5, now)
            a7, b7 = window_left(r.get("d7"), 168, now)
            sc, _ = score(a5, b5, a7, b7, cfg["weights"].get(n, 1))
            if sc is not None:
                cand.append((sc, n))
        if cand:
            parts.append(paint(ORANGE, f"額度快用完 → /exit 後 claude-auto -c（{max(cand)[1]}）"))
        else:
            parts.append(paint(RED, "所有帳號額度都快用完"))
    print(paint(DIM, " │ ").join(parts))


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
        return print(f"還沒有記錄（{LOG_DIR}）。查詢用量時會自動記錄：ai-usage、*-usage、選單列 App、Claude Code 狀態列。")
    series = {}
    for r in recs:
        series.setdefault((r["tool"], r["account"], r.get("family")), []).append(r)
    n7 = 28
    names = {k: k[1] + (f" · {dict(FAMILIES).get(k[2], k[2])}" if k[2] else "") for k in series}
    w = max(width(v) for v in names.values()) + 2
    print(paint(DIM, f"    {pad('', w)}{pad(f'7 天用量（最近 {days:g} 天）', n7 + 7)}   5 小時用量（最近 24 小時）"))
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
            print(f"    {pad(names[k], w)}{d7} {cur[0]}   {h5} {cur[1]}  {paint(DIM, f'{len(rs)} 筆')}")
    print(paint(DIM, f"\n左邊是最舊、右邊是現在；▁→█ = 0→100% 已用。逐筆：ai-usage log --raw　匯出：ai-usage log --csv > usage.csv"))


def shell_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(here, "shell"), os.path.join(here, "..", "..", "shell")):
        if os.path.isdir(d):
            d = os.path.realpath(d)
            # Homebrew：Cellar/<名稱>/<版本>/ 升級後會變，改用固定的 opt/<名稱>/
            import re
            opt = re.sub(r"/Cellar/([^/]+)/[^/]+/", r"/opt/\1/", d)
            return opt if opt != d and os.path.isdir(opt) else d
    sys.exit("找不到 shell 函式檔")


def init(a):
    sh = a[0] if a else os.path.basename(os.environ.get("SHELL", "zsh"))
    if sh not in ("zsh", "bash"):
        sys.exit("用法：ai-usage init zsh|bash")
    import shlex
    print(f"source {shlex.quote(os.path.join(shell_dir(), 'ai-usage.' + sh))}")


# ---- main ----------------------------------------------------------------------
def main():
    a = sys.argv[1:]
    cmd = a[0] if a and not a[0].startswith("-") else "table"
    if cmd in ("help", "-h", "--help") or "-h" in a or "--help" in a:
        return print(__doc__)
    if a and a[0] in ("--version", "-V"):
        return print(f"ai-usage {__version__}")
    if cmd == "version":
        sys.exit(update.report())
    if cmd == "statusline":
        return statusline(a[1:])
    if cmd == "log":
        return show_log(a[1:])
    if cmd == "pick":
        return pick(a[1:])
    if cmd == "init":
        return init(a[1:])
    if cmd == "line":
        style = "ansi" if "--ansi" in a else "tmux" if "--tmux" in a else "plain"
        return print(line(load_overview(120), style))
    if cmd == "watch":
        n = next((int(x) for x in a[1:] if x.isdigit()), 60)
        return watch(max(30, n))
    if cmd != "table":
        print(__doc__)
        sys.exit(1)
    if "--json" in a:
        data = fetch(fresh="--fresh" in a)
        save_overview(data)
        return print(json.dumps(data, ensure_ascii=False))
    with ThreadPoolExecutor(1) as ex:                  # 查新版和查用量同時跑，不多等
        note = ex.submit(update.notice)
        data = fetch(fresh="--fresh" in a)
    save_overview(data)
    print(table(data))
    if note.result():
        sys.stdout.flush()
        print(paint(ORANGE, "↑ " + note.result()), file=sys.stderr)


if __name__ == "__main__":     # python -m ai_usage_bar.cli（背景更新用）
    main()
