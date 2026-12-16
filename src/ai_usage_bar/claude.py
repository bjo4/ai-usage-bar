"""列出每個 Claude Code 帳號的 5 小時 / 7 天使用量，或挑出最佳帳號。

用法：claude-usage [--json | --pick | --list | --default] [--fresh] [帳號名 ...]
      claude-usage --add <名稱>      從 stdin 讀 token 存起來（claude-add 用）
      claude-usage --token <名稱>    印出帳號的 token（claude-as 用）
      claude-usage --rename <舊名> <新名>   帳號改名（claude-rename 用）：token、設定檔、快取、用量記錄一起改
- 原生登入（設定檔 claude.default，預設 personal）：macOS 讀 Keychain「Claude Code-credentials」，
  Linux / WSL 讀 ~/.claude/.credentials.json；查 /api/oauth/usage（不耗額度，但容易被限流）
- 其他帳號：claude-token-<名稱>（claude setup-token 產生；macOS 存 Keychain，Linux 存
  ~/.config/ai-usage/tokens/，權限 600），送 1 token 的 Haiku 請求，從回應 header 讀使用率
結果快取在 ~/.cache/ai-usage/claude-usage.json（選單列 App 共用）：
--json 10 分鐘、--pick 2 分鐘、表格 1 分鐘；--fresh 不用快取。被 429 後 15 分鐘內不再查，改用上次成功的結果。
網路一律走 curl（系統憑證庫，公司內部 CA 也能用）。
"""
import fcntl, json, os, subprocess, sys, time
from datetime import datetime

from .common import (CACHE_DIR, CLAUDE_DIR, bar, check_name, claude_native_token, config, load_config_file,
                     log_usage, note_rename, ordered, pad, print_pick, rename_shared, score, secret_delete,
                     secret_get, secret_list, secret_set, window_left)

PROBE_MODEL = "claude-haiku-5-5"
STATE = f"{CLAUDE_DIR}/.current-account"
CACHE = f"{CACHE_DIR}/claude-usage.json"
TTL = 600
BACKOFF = 900
COL = 30
CFG = config("claude")
DEFAULT = CFG["default"]


def curl(args):
    r = subprocess.run(["curl", "-sS", "-m", "30"] + args, capture_output=True, text=True)
    return r.stdout, r.stderr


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
        return {"error": "找不到 Claude Code 登入（先執行 claude 登入）"}
    out, _ = curl(["-w", "\n%{http_code}", "https://api.anthropic.com/api/oauth/usage",
                   "-H", f"Authorization: Bearer {token}", "-H", "anthropic-beta: oauth-2025-04-20"])
    body, _, code = out.rpartition("\n")
    if code != "200":
        return {"error": f"HTTP {code}" + ("（token 過期，開一次 claude 會自動更新）" if code == "401" else "")}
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
        return {"error": f"沒有 claude-token-{name}（claude-add {name}）"}
    payload = json.dumps({"model": PROBE_MODEL, "max_tokens": 1,
                          "system": "You are Claude Code, Anthropic's official CLI for Claude.",
                          "messages": [{"role": "user", "content": "hi"}]})
    out, err = curl(["-o", "/dev/null", "-D", "-", "https://api.anthropic.com/v1/messages",
                     "-H", f"Authorization: Bearer {token}", "-H", "anthropic-beta: oauth-2025-04-20",
                     "-H", "anthropic-version: 2023-06-01", "-H", "content-type: application/json", "-d", payload])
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


def cached(name, ttl):
    """回傳 (結果, 快取時間或 None)。成功的結果寫入快取；被 429 時改用上次成功的結果。"""
    now = time.time()
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(CACHE + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            cache = json.load(open(CACHE))
        except (OSError, ValueError):
            cache = {}
        e = cache.get(name) or {}
        good = e.get("r") if e.get("at") else None
        if good is not None and now - e["at"] < ttl:
            return good, e["at"]
        if e.get("backoff_until", 0) > now:
            return (good, e["at"]) if good is not None else ({"error": "HTTP 429（稍後再查）"}, None)
        r = personal() if name == DEFAULT else probe(name)
        if r.get("error"):
            if "429" in r["error"]:
                e["backoff_until"] = now + BACKOFF
                cache[name] = e
                json.dump(cache, open(CACHE, "w"))
                if good is not None:
                    return good, e["at"]
            return r, None
        cache[name] = {"at": now, "r": r}
        json.dump(cache, open(CACHE, "w"))
        log_usage("claude", name, r.get("h5"), r.get("d7"))
        return r, None


def discover():
    """原生登入 + 存起來的 claude-token-*，依設定檔 order 排序。"""
    found = secret_list("claude-token-")
    return ordered([DEFAULT] + [n for n in found if n != DEFAULT], CFG["order"])


def add_token(name):
    check_name(name)
    token = sys.stdin.readline().strip()
    if not token.startswith("sk-ant-") or any(c.isspace() or c in '"\\' for c in token):
        sys.exit("格式不對（應為 sk-ant-oat…），未儲存")
    secret_set(f"claude-token-{name}", token)
    note_rename("claude", name, None)      # 這個名字以前若是別的帳號的舊名，對照作廢
    print(f"已存成 claude-token-{name}", file=sys.stderr)


def rename(old, new):
    """帳號改名。原生登入只是換設定檔裡的名稱；其他帳號連 token 一起搬。"""
    names = discover()
    if old not in names:
        sys.exit(f"沒有帳號 {old}；現有：{'、'.join(names)}")
    check_name(new)
    if new == old:
        sys.exit("新舊名稱一樣")
    if new in names or secret_get(f"claude-token-{new}"):
        sys.exit(f"已經有帳號 {new}")
    load_config_file()
    if old != DEFAULT:
        token = secret_get(f"claude-token-{old}") or sys.exit(f"讀不到 claude-token-{old}")
        secret_set(f"claude-token-{new}", token)          # 先寫新的、確認寫成功，才刪舊的
        if not secret_delete(f"claude-token-{old}"):
            sys.exit(f"新名稱已存好，但刪不掉舊的 claude-token-{old}（兩個名稱現在都能用）")
    notes = rename_shared("claude", old, new)
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(CACHE + ".lock", "w") as lk:                # 快取：舊名稱的資料搬到新名稱
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            cache = json.load(open(CACHE))
        except (OSError, ValueError):
            cache = {}
        if old in cache:
            cache[new] = cache.pop(old)
            json.dump(cache, open(CACHE, "w"))
    if current_name() == old:
        with open(STATE, "w") as f:
            f.write(new + "\n")
    note_rename("claude", old, new)
    print(f"Claude 帳號：{old} → {new}" + (f"（一併更新：{'、'.join(notes)}）" if notes else ""), file=sys.stderr)


def collect(names, current, ttl):
    out = []
    for n in names:
        r, at = cached(n, ttl)
        out.append({"name": n, "current": n == current, "error": r.get("error"), "status": r.get("status"),
                    "h5": r.get("h5"), "d7": r.get("d7"), "cachedAt": int(at) if at else None})
    return out


def current_name():
    try:
        return open(STATE).read().strip()
    except OSError:
        return ""


def report(fresh=False, ttl=None):
    """給 ai-usage 用：同 --json。ttl = 快取最多可以多舊（秒），沒給 = 10 分鐘。"""
    ttl = 0 if fresh else TTL if ttl is None else ttl
    return {"at": int(time.time()), "accounts": collect(discover(), current_name(), ttl)}


def main():
    args = sys.argv[1:]
    flags = {a for a in args if a.startswith("--")}
    if "--default" in flags:
        return print(DEFAULT)
    if "--rename" in flags:
        pos = [a for a in args if not a.startswith("--")]
        if len(pos) != 2:
            sys.exit("用法：claude-rename <舊名> <新名>")
        return rename(*pos)
    if flags & {"--add", "--token"}:
        name = next((a for a in args if not a.startswith("--")), None) or sys.exit("缺少帳號名稱")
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
        rows = []
        for a in collect(names, current, 120 if ttl is None else ttl):
            if a["error"] or a["status"]:
                rows.append((a["name"], None, a["error"] or f"狀態 {a['status']}"))
                continue
            l5, h5 = window_left(a["h5"], 5, now)
            l7, h7 = window_left(a["d7"], 168, now)
            rows.append((a["name"], *score(l5, h5, l7, h7, CFG["weights"].get(a["name"], 1))))
        return print_pick(rows)

    w = max(len(n) for n in names) + 2
    print("  " + pad("帳號", w) + pad("5 小時", COL) + "7 天")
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
            extra += f"  （{int((now - a['cachedAt']) // 60)} 分鐘前的資料）"
        print(f"{mark}{a['name']:<{w}}{pad(cols[0], COL)}{cols[1]}{extra}")
    print("\n▶ = 目前帳號；時間為重置時間（本地時區）；5 小時窗未開始時顯示 —")
    from . import update
    update.show()


if __name__ == "__main__":
    main()
