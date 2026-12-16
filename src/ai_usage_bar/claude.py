"""Claude Code 多帳號：列出每個帳號的 5 小時 / 7 天使用量、挑出最佳帳號、管理帳號 token。

- 原生登入（設定檔 claude.default，預設 personal）：macOS 讀 Keychain「Claude Code-credentials」，
  Linux / WSL 讀 ~/.claude/.credentials.json；查 /api/oauth/usage（不耗額度，但容易被限流）
- 其他帳號：claude-token-<名稱>（claude setup-token 產生；macOS 存 Keychain，Linux 存
  ~/.config/ai-usage/tokens/，權限 600），送 1 token 的 Haiku 請求，從回應 header 讀使用率
結果快取在 ~/.cache/ai-usage/claude-usage.json（選單列 App、Claude Code 狀態列共用）。
網路一律走 curl（系統憑證庫，公司內部 CA 也能用）；token 從 stdin 傳給 curl，不出現在指令列。
"""
import fcntl, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from .common import (CACHE_DIR, CLAUDE_DIR, bar, check_name, claude_native_token, config, curl, load_config_file,
                     log_usage, note_rename, ordered, pad, rank, rename_shared, score_account, secret_delete,
                     secret_get, secret_list, secret_set, tr, weight, write_json)

HELP = tr("""列出每個 Claude Code 帳號的 5 小時 / 7 天使用量，或挑出最佳帳號。

用法：claude-usage [--json | --pick | --list | --default] [--fresh] [帳號名 ...]
      claude-usage --add <名稱>      從 stdin 讀 token 存起來
      claude-usage --token <名稱>    印出帳號的 token
      claude-usage --rename <舊名> <新名>   帳號改名（claude-rename 用）：token、設定檔、快取、用量記錄一起改
- 原生登入（設定檔 claude.default，預設 personal）：macOS 讀 Keychain「Claude Code-credentials」，
  Linux / WSL 讀 ~/.claude/.credentials.json；查 /api/oauth/usage（不耗額度，但容易被限流）
- 其他帳號：claude-token-<名稱>（claude setup-token 產生；macOS 存 Keychain，Linux 存
  ~/.config/ai-usage/tokens/，權限 600），送 1 token 的 Haiku 請求，從回應 header 讀使用率
結果快取在 ~/.cache/ai-usage/claude-usage.json（選單列 App 共用）：
--json 10 分鐘、--pick 2 分鐘、表格 1 分鐘；--fresh 不用快取。被 429 後 15 分鐘內不再查，改用上次成功的結果。
網路一律走 curl（系統憑證庫，公司內部 CA 也能用）。
""", """Show the 5-hour / 7-day usage of every Claude Code account, or pick the best one.

Usage: claude-usage [--json | --pick | --list | --default] [--fresh] [account ...]
       claude-usage --add <name>      read a token from stdin and store it
       claude-usage --token <name>    print an account's token
       claude-usage --rename <old> <new>   rename an account (used by claude-rename): token, config,
                                           cache and usage log move together
- Native login (claude.default in the config file, "personal" by default): read from the Keychain item
  "Claude Code-credentials" on macOS and ~/.claude/.credentials.json on Linux / WSL; queried through
  /api/oauth/usage (costs no quota, but is rate limited easily)
- Other accounts: claude-token-<name> (made by `claude setup-token`; stored in the Keychain on macOS and in
  ~/.config/ai-usage/tokens/ with mode 600 on Linux). A 1-token Haiku request is sent and the usage is
  read from the response headers
Results are cached in ~/.cache/ai-usage/claude-usage.json (shared with the menu bar app):
10 minutes for --json, 2 for --pick, 1 for the table; --fresh skips the cache. After an HTTP 429 nothing is
queried for 15 minutes and the last good result is used.
All requests go through curl (system certificate store, so a corporate CA works).
""")

PROBE_MODEL = "claude-haiku-5-5"
STATE = f"{CLAUDE_DIR}/.current-account"
CACHE = f"{CACHE_DIR}/claude-usage.json"
LOCK = CACHE + ".lock"       # 資料鎖：讀寫快取檔的那一下才握（狀態列、選單列 App 用同一把）
TTL = 600
BACKOFF = 900
COL = 30
CFG = config("claude")
DEFAULT = CFG["default"]


def ts(v):
    """ISO 字串或數字 → epoch 秒。"""
    if v is None:
        return None
    if isinstance(v, str) and not v.replace(".", "").isdigit():
        return int(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp())
    return int(float(v))


def personal():
    token = claude_native_token()
    if not token:
        return {"error": tr("找不到 Claude Code 登入（先執行 claude 登入）",
                            "No Claude Code login found (run claude and sign in first)")}
    out, _ = curl(["-w", "\n%{http_code}", "https://api.anthropic.com/api/oauth/usage"],
                  {"Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20"})
    body, _, code = out.rpartition("\n")
    if code != "200":
        return {"error": f"HTTP {code}" + (tr("（token 過期，開一次 claude 會自動更新）",
                                              " (token expired; start claude once to refresh it)")
                                           if code == "401" else "")}
    d = json.loads(body)
    res = {}
    for key, name in (("five_hour", "h5"), ("seven_day", "d7")):
        w = d.get(key) or {}
        if w.get("utilization") is not None:
            res[name] = {"pct": float(w["utilization"]), "resetsAt": ts(w.get("resets_at"))}
    return res


def probe(name):
    token = secret_get(f"claude-token-{name}")
    if not token:
        return {"error": tr(f"沒有 claude-token-{name}（claude-add {name}）",
                            f"No claude-token-{name} (run claude-add {name})")}
    payload = json.dumps({"model": PROBE_MODEL, "max_tokens": 1,
                          "system": "You are Claude Code, Anthropic's official CLI for Claude.",
                          "messages": [{"role": "user", "content": "hi"}]})
    out, err = curl(["-o", "/dev/null", "-D", "-", "https://api.anthropic.com/v1/messages", "-d", payload],
                    {"Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20",
                     "anthropic-version": "2023-06-01", "content-type": "application/json"})
    h, status = {}, ""
    for line in out.splitlines():
        if line.startswith("HTTP/"):
            status = line.split()[1]
        elif ":" in line:
            k, v = line.split(":", 1)
            h[k.strip().lower()] = v.strip()
    p = "anthropic-ratelimit-unified-"
    if p + "status" not in h:
        return {"error": f"HTTP {status or '?'} {err.strip()}".strip()}
    res = {}
    for w, key in (("5h", "h5"), ("7d", "d7")):
        u = h.get(f"{p}{w}-utilization")
        if u is not None:
            res[key] = {"pct": float(u) * 100, "resetsAt": ts(h.get(f"{p}{w}-reset"))}
    if h[p + "status"] != "allowed":
        res["status"] = h[p + "status"]
    return res


# ---- 快取 ----------------------------------------------------------------------
# 兩種鎖（選單列 App 的 ClaudeFetch 用同一套）：
# - 資料鎖 LOCK：只在讀、寫快取檔的那一下握著。Claude Code 的狀態列每次更新也要拿這把鎖，
#   所以連網時不能握著它，否則查詢的那幾秒狀態列會卡住。
# - 查詢鎖（每個帳號一把）：連網查詢的期間握著，讓同一個帳號同時只有一個行程去查；
#   其他行程等它查完、直接用它寫進快取的結果。
class _locked:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        os.makedirs(CACHE_DIR, exist_ok=True)
        self.f = open(self.path, "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *exc):
        self.f.close()


def query_lock(name):
    return f"{CACHE_DIR}/claude-query-{name.replace('/', '_')}.lock"


def _read_cache():
    try:
        c = json.load(open(CACHE))
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def _peek(name, ttl):
    """不用連網就有答案 → (結果, 快取時間)；需要重查 → None。"""
    now = time.time()
    with _locked(LOCK):
        e = _read_cache().get(name) or {}
    good = e.get("r") if e.get("at") else None
    if good is not None and now - e["at"] < ttl:
        return good, e["at"]
    if e.get("backoff_until", 0) > now:
        return (good, e["at"]) if good is not None else ({"error": tr("HTTP 429（稍後再查）", "HTTP 429 (retry later)")}, None)
    return None


def cached(name, ttl):
    """回傳 (結果, 快取時間或 None)。成功的結果寫入快取；被 429 時改用上次成功的結果。"""
    hit = _peek(name, ttl)
    if hit:
        return hit
    with _locked(query_lock(name)):
        hit = _peek(name, ttl)                 # 等查詢鎖的時候，別的行程可能已經查好了
        if hit:
            return hit
        r = personal() if name == DEFAULT else probe(name)
        now = time.time()
        with _locked(LOCK):
            cache = _read_cache()
            e = cache.get(name) or {}
            good = e.get("r") if e.get("at") else None
            if r.get("error"):
                if "429" in r["error"]:
                    e["backoff_until"] = now + BACKOFF
                    cache[name] = e
                    write_json(CACHE, cache)
                    if good is not None:
                        return good, e["at"]
                return r, None
            cache[name] = {"at": now, "r": r}
            write_json(CACHE, cache)
    log_usage("claude", name, r.get("h5"), r.get("d7"))
    return r, None


def discover():
    """原生登入 + 存起來的 claude-token-*，依設定檔 order 排序。"""
    found = secret_list("claude-token-")
    return ordered([DEFAULT] + [n for n in found if n != DEFAULT], CFG["order"])


def add_token(name, token=None):
    """token 沒給就從 stdin 讀一行。"""
    check_name(name)
    if token is None:
        token = sys.stdin.readline()
    token = token.strip()
    if not token.startswith("sk-ant-") or any(c.isspace() or c in '"\\' for c in token):
        sys.exit(tr("格式不對（應為 sk-ant-oat…），未儲存", "That does not look like a token (expected sk-ant-oat…); nothing was saved"))
    secret_set(f"claude-token-{name}", token)
    note_rename("claude", name, None)      # 這個名字以前若是別的帳號的舊名，對照作廢
    print(tr(f"已存成 claude-token-{name}", f"Saved as claude-token-{name}"), file=sys.stderr)


def rename(old, new):
    """帳號改名。原生登入只是換設定檔裡的名稱；其他帳號連 token 一起搬。"""
    names = discover()
    if old not in names:
        sys.exit(tr(f"沒有帳號 {old}；現有：{'、'.join(names)}", f"No account {old}; existing: {', '.join(names)}"))
    check_name(new)
    if new == old:
        sys.exit(tr("新舊名稱一樣", "The new name is the same as the old one"))
    if new in names or secret_get(f"claude-token-{new}"):
        sys.exit(tr(f"已經有帳號 {new}", f"Account {new} already exists"))
    load_config_file()
    if old != DEFAULT:
        token = secret_get(f"claude-token-{old}") or sys.exit(tr(f"讀不到 claude-token-{old}", f"Cannot read claude-token-{old}"))
        secret_set(f"claude-token-{new}", token)          # 先寫新的、確認寫成功，才刪舊的
        if not secret_delete(f"claude-token-{old}"):
            sys.exit(tr(f"新名稱已存好，但刪不掉舊的 claude-token-{old}（兩個名稱現在都能用）",
                        f"The new name is saved, but the old claude-token-{old} could not be deleted (both names work now)"))
    notes = rename_shared("claude", old, new)
    with _locked(LOCK):                                   # 快取：舊名稱的資料搬到新名稱
        cache = _read_cache()
        if old in cache:
            cache[new] = cache.pop(old)
            write_json(CACHE, cache)
    if current_name() == old:
        with open(STATE, "w") as f:
            f.write(new + "\n")
    note_rename("claude", old, new)
    print(tr(f"Claude 帳號：{old} → {new}" + (f"（一併更新：{'、'.join(notes)}）" if notes else ""),
             f"Claude account: {old} → {new}" + (f" (also updated: {', '.join(notes)})" if notes else "")), file=sys.stderr)


def collect(names, current, ttl):
    """每個帳號的用量。帳號之間同時查（各自連網，互不等待）。"""
    with ThreadPoolExecutor(max(1, min(8, len(names)))) as ex:
        results = list(ex.map(lambda n: cached(n, ttl), names))
    return [{"name": n, "current": n == current, "error": r.get("error"), "status": r.get("status"),
             "h5": r.get("h5"), "d7": r.get("d7"), "cachedAt": int(at) if at else None}
            for n, (r, at) in zip(names, results)]


def current_name():
    try:
        return open(STATE).read().strip()
    except OSError:
        return ""


def mark_current(name):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:
        f.write(name + "\n")


def report(fresh=False, ttl=None):
    """給 ai-usage 用：同 --json。ttl = 快取最多可以多舊（秒），沒給 = 10 分鐘。"""
    ttl = 0 if fresh else TTL if ttl is None else ttl
    return {"at": int(time.time()), "accounts": collect(discover(), current_name(), ttl)}


def pick_rows(ttl=120, names=None):
    """[(帳號, 分數或 None, 說明)]，給 claude-auto 用。"""
    now = time.time()
    rows = []
    for a in collect(names or discover(), current_name(), ttl):
        if a["error"] or a["status"]:
            rows.append((a["name"], None, a["error"] or tr(f"狀態 {a['status']}", f"status {a['status']}")))
        else:
            rows.append((a["name"], *score_account(a["h5"], a["d7"], weight(CFG["weights"], a["name"]), now)))
    return rows


def main():
    args = sys.argv[1:]
    if "-h" in args or "--help" in args:
        return print(HELP)
    flags = {a for a in args if a.startswith("--")}
    if "--default" in flags:
        return print(DEFAULT)
    if "--rename" in flags:
        pos = [a for a in args if not a.startswith("--")]
        if len(pos) != 2:
            sys.exit(tr("用法：claude-rename <舊名> <新名>", "Usage: claude-rename <old> <new>"))
        return rename(*pos)
    if flags & {"--add", "--token"}:
        name = next((a for a in args if not a.startswith("--")), None) or sys.exit(tr("缺少帳號名稱", "Missing account name"))
        if "--add" in flags:
            return add_token(name)
        token = secret_get(f"claude-token-{name}") or sys.exit(1)
        return print(token)
    names = [a for a in args if not a.startswith("--")] or discover()
    if "--list" in flags:
        return print("\n".join(names))
    ttl = 0 if "--fresh" in flags else None
    current = current_name()
    now = time.time()

    if "--json" in flags:
        rows = collect(names, current, TTL if ttl is None else ttl)
        return print(json.dumps({"at": int(now), "accounts": rows}))
    if "--pick" in flags:
        return print(rank(pick_rows(120 if ttl is None else ttl, names)))

    w = max(len(n) for n in names) + 2
    print("  " + pad(tr("帳號", "Account"), w) + pad(tr("5 小時", "5 hours"), COL) + tr("7 天", "7 days"))
    for a in collect(names, current, 60 if ttl is None else ttl):
        mark = "▶ " if a["current"] else "  "
        if a["error"]:
            print(f"{mark}{a['name']:<{w}}{a['error']}")
            continue
        cols = []
        for k in ("h5", "d7"):
            x = a[k]
            cols.append("—" if not x else f"{bar(x['pct'])} {x['pct']:3.0f}%  "
                        + (datetime.fromtimestamp(x["resetsAt"]).strftime("%m/%d %H:%M") if x["resetsAt"] else ""))
        extra = f"  ⚠ {a['status']}" if a["status"] else ""
        if a["cachedAt"]:
            mins = int((now - a["cachedAt"]) // 60)
            extra += tr(f"  （{mins} 分鐘前的資料）", f"  ({mins} min old)")
        print(f"{mark}{a['name']:<{w}}{pad(cols[0], COL)}{cols[1]}{extra}")
    print(tr("\n▶ = 目前帳號；時間為重置時間（本地時區）；5 小時窗未開始時顯示 —",
             "\n▶ = current account; times are reset times (local time zone); — = the 5-hour window has not started"))
    from . import update
    update.show()


if __name__ == "__main__":
    main()
