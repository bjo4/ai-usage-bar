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

from .common import (CACHE_DIR, CLAUDE_DIR, bar, check_name, claude_native_login, cmd, config, curl, load_config_file,
                     log_usage, note_rename, ordered, pad, rank, rename_shared, score_account, secret_delete,
                     secret_get, secret_list, secret_set, status_blocks, tr, weight, write_json)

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
--json 10 分鐘、--pick 2 分鐘、表格 1 分鐘；--fresh 不用快取。
查不到新數字時沿用上次成功的結果，並註明原因：
- 被 429：照伺服器回的 retry-after 等（沒回就等 15 分鐘；最少 1 分鐘、最多 6 小時），這段時間不再查
- 原生登入的 token 過期：不送查詢。這個 token 只有 Claude Code 會更新，用該帳號開一次 claude 就好
沒有 5 小時額度的方案（回應裡只有 7 天的數字）會標成「沒有 5 小時額度」。使用中的帳號，快取由狀態列更新，
而狀態列拿到的資料看不出方案有沒有這種額度，所以會查一次來確認，之後沿用這個答案。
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
10 minutes for --json, 2 for --pick, 1 for the table; --fresh skips the cache.
When new numbers cannot be had, the last good result is shown together with the reason:
- HTTP 429: nothing is queried for as long as the server's retry-after header says (15 minutes without
  one; never less than 1 minute or more than 6 hours)
- the native login's token has expired: no query is sent. Only Claude Code renews that token, so start
  claude once with that account
A plan without a 5-hour limit (the answer carries 7-day numbers only) is shown as "no 5-hour limit". For an
account that is in use the status line keeps the cache fresh, but its data cannot tell whether the plan has
such a limit, so one query is sent to find out; the answer is kept from then on.
All requests go through curl (system certificate store, so a corporate CA works).
""")

PROBE_MODEL = "claude-haiku-5-5"
STATE = f"{CLAUDE_DIR}/.current-account"
CACHE = f"{CACHE_DIR}/claude-usage.json"
LOCK = CACHE + ".lock"       # 資料鎖：讀寫快取檔的那一下才握（狀態列、選單列 App 用同一把）
TTL = 600
BACKOFF = 900                              # 被 429、伺服器沒說要等多久時
BACKOFF_MIN, BACKOFF_MAX = 60, 21600
ASK_5H = 3600                              # 問不到「這個方案有沒有 5 小時額度」時，隔多久再問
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


def backoff(retry_after):
    """被 429 之後幾秒內不再查：照回應的 retry-after（整數秒），最少 1 分鐘、最多 6 小時；
    沒有這個 header、或不是整數秒 = 15 分鐘。
    選單列 App 的 ClaudeFetch.backoff 是同一套規則，共用案例在 tests/score_vectors.json 的 backoffs。"""
    v = retry_after
    if isinstance(v, str):
        v = v.strip()
        if not (v.isascii() and v.isdigit()):
            return BACKOFF
        try:
            v = int(v)
        except ValueError:                             # 位數多到 Python 不肯轉
            return BACKOFF_MAX
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        return BACKOFF
    return max(BACKOFF_MIN, min(BACKOFF_MAX, v))


def stale_reason(name, stale):
    """沿用舊數字的原因（cached() 結果裡的 stale）→ 給人看的說明。"""
    if stale == "expired":
        return tr(f"登入的 token 過期了，執行 {cmd('as', 'claude')} {name} 一次就會更新",
                  f"login token expired; run {cmd('as', 'claude')} {name} once to renew it")
    if stale == "429":
        return tr("HTTP 429，晚點再查", "HTTP 429, will ask again later")
    return None


def _headers(text):
    """curl -D 的輸出 → ({小寫名稱: 值}, 最後一個狀態碼)。"""
    h, status = {}, ""
    for line in text.splitlines():
        if line.startswith("HTTP/"):
            status = (line.split() + [""])[1]
        elif ":" in line:
            k, v = line.split(":", 1)
            h[k.strip().lower()] = v.strip()
    return h, status


def _native_expired():
    token, expires = claude_native_login()
    return bool(token) and expires is not None and expires <= time.time()


def personal():
    token, expires = claude_native_login()
    if not token:
        return {"error": tr("找不到 Claude Code 登入（先執行 claude 登入）",
                            "No Claude Code login found (run claude and sign in first)")}
    if expires is not None and expires <= time.time():
        # 過期的 token 送出去只會換來 429（看起來像被限流），而且只有 Claude Code 會更新它：不送
        return {"expired": True, "error": stale_reason(DEFAULT, "expired")}
    out, err = curl(["-D", "/dev/stderr", "-w", "\n%{http_code}", "https://api.anthropic.com/api/oauth/usage"],
                    {"Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20"})
    body, _, code = out.rpartition("\n")
    if code == "401":
        return {"expired": True, "error": "HTTP 401" + tr("（", " (") + stale_reason(DEFAULT, "expired") + tr("）", ")")}
    if code == "429":
        return {"error": "HTTP 429", "retry_after": _headers(err)[0].get("retry-after")}
    if code != "200":
        return {"error": f"HTTP {code}"}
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
        return {"error": tr(f"沒有 claude-token-{name}（{cmd('add', 'claude')} {name}）",
                            f"No claude-token-{name} (run {cmd('add', 'claude')} {name})")}
    payload = json.dumps({"model": PROBE_MODEL, "max_tokens": 1,
                          "system": "You are Claude Code, Anthropic's official CLI for Claude.",
                          "messages": [{"role": "user", "content": "hi"}]})
    out, err = curl(["-o", "/dev/null", "-D", "-", "https://api.anthropic.com/v1/messages", "-d", payload],
                    {"Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20",
                     "anthropic-version": "2023-06-01", "content-type": "application/json"})
    h, status = _headers(out)
    if h.get("anthropic-organization-id"):             # token 記錄靠它認出對話記錄裡的帳號是哪一個（tokens.py）
        from . import tokens
        tokens.learn("claude", "o:" + h["anthropic-organization-id"], name)
    p = "anthropic-ratelimit-unified-"
    if p + "status" not in h:
        r = {"error": f"HTTP {status or '?'} {err.strip()}".strip()}
        if status == "429":
            r["retry_after"] = h.get("retry-after")
        return r
    res = {}
    for w, key in (("5h", "h5"), ("7d", "d7")):
        u = h.get(f"{p}{w}-utilization")
        if u is not None:
            res[key] = {"pct": float(u) * 100, "resetsAt": ts(h.get(f"{p}{w}-reset"))}
    # 回應裡完全沒有 5 小時的 header = 這個方案沒有 5 小時額度。
    # 有的話一定會回報：剛送出的這個請求本身就會讓 5 小時窗開始。
    res["no5h"] = not any(k.startswith(p + "5h-") for k in h)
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


def _ask_5h(name, e, good, now):
    """快取還新，但看不出這個方案有沒有 5 小時額度 → 值得查一次問清楚。
    帳號使用中的時候，快取一直由狀態列更新，輪不到查詢；而 Claude Code 給狀態列的資料分不出
    「沒有 5 小時額度」和「5 小時窗還沒開始」。查到之後 no5h 留在結果裡，狀態列會沿用（cli.record_live）。
    原生登入不問：它的回應一樣分不出來。"""
    asked = e.get("asked5h")
    return (name != DEFAULT and not good.get("h5") and "no5h" not in good
            and not (isinstance(asked, (int, float)) and now - asked < ASK_5H))


def _peek(name, ttl):
    """不用連網就有答案 → (結果, 快取時間)；需要重查 → None。"""
    now = time.time()
    with _locked(LOCK):
        e = _read_cache().get(name) or {}
    good = e.get("r") if e.get("at") and isinstance(e.get("r"), dict) else None
    fresh = good is not None and now - e["at"] < ttl
    waiting = e.get("backoff_until", 0) > now
    if fresh and (waiting or not _ask_5h(name, e, good, now)):
        return good, e["at"]
    if waiting and not fresh:
        if name == DEFAULT and _native_expired():
            # 還在等，但真正的原因是 token 過期（過期的 token 每送一次就換來一個 429）：說這個，使用者才有辦法處理
            if good is not None:
                return dict(good, stale="expired"), e["at"]
            return {"expired": True, "error": stale_reason(name, "expired")}, None
        if good is not None:
            return dict(good, stale="429"), e["at"]
        mins = int((e["backoff_until"] - now) // 60) + 1
        return {"error": tr(f"HTTP 429（約 {mins} 分鐘後再查）", f"HTTP 429 (next try in about {mins} min)")}, None
    return None


def cached(name, ttl):
    """回傳 (結果, 快取時間或 None)。成功的結果寫入快取。
    查不到新的（被 429、原生登入的 token 過期）而手上有上次成功的結果：回傳那份，多一個
    stale = "429" | "expired" 說明原因（只在回傳值裡，不寫進快取）。"""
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
            good = e.get("r") if e.get("at") and isinstance(e.get("r"), dict) else None
            if r.get("error"):
                fresh = good is not None and now - e["at"] < ttl
                limited = "429" in r["error"] and not r.get("expired")
                if limited:
                    e["backoff_until"] = now + backoff(r.get("retry_after"))
                if fresh:                              # 數字還新，這次只是想問方案有沒有 5 小時額度（_ask_5h）
                    e["asked5h"] = now
                if limited or fresh:
                    cache[name] = e
                    write_json(CACHE, cache)
                if fresh:
                    return good, e["at"]
                if r.get("expired"):                   # 不記等待時間：Claude Code 一更新 token，下一次就查得到
                    return (dict(good, stale="expired"), e["at"]) if good is not None else (r, None)
                if limited and good is not None:
                    return dict(good, stale="429"), e["at"]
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
             "h5": r.get("h5"), "d7": r.get("d7"), "cachedAt": int(at) if at else None,
             "stale": r.get("stale"), "no5h": bool(r.get("no5h"))}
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
        if a["error"] or status_blocks(a["status"]):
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
            none = tr("沒有 5 小時額度", "no 5-hour limit") if k == "h5" and a["no5h"] else "—"
            cols.append(none if not x else f"{bar(x['pct'])} {x['pct']:3.0f}%  "
                        + (datetime.fromtimestamp(x["resetsAt"]).strftime("%m/%d %H:%M") if x["resetsAt"] else ""))
        extra = f"  ⚠ {a['status']}" if a["status"] else ""
        if a["cachedAt"]:
            mins = int((now - a["cachedAt"]) // 60)
            why = stale_reason(a["name"], a["stale"])
            extra += (tr(f"  （{mins} 分鐘前的資料：{why}）", f"  ({mins} min old: {why})") if why
                      else tr(f"  （{mins} 分鐘前的資料）", f"  ({mins} min old)"))
        print(f"{mark}{a['name']:<{w}}{pad(cols[0], COL)}{cols[1]}{extra}")
    print(tr("\n▶ = 目前帳號；時間為重置時間（本地時區）；5 小時窗未開始時顯示 —",
             "\n▶ = current account; times are reset times (local time zone); — = the 5-hour window has not started"))
    from . import update
    update.show()


if __name__ == "__main__":
    main()
