"""Codex 多帳號：列出每個帳號的 5 小時 / 7 天使用量、挑出最佳帳號、準備帳號目錄。

- 原生登入（設定檔 codex.default，預設 personal）：~/.codex
- 其他帳號：~/.codex-accounts/<名稱>/auth.json（由 codex-add <名稱> 產生），
  其餘檔案 symlink 回 ~/.codex，所以對話、設定是共用的
查 chatgpt.com/backend-api/wham/usage（Codex /status 用的同一支），不耗額度。
不主動 refresh token（會輪替 refresh token），過期時請開一次該帳號的 codex。
"""
import base64, json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from .common import (HOME, bar, check_name, cmd, config, curl, load_config_file, log_usage, ordered, pad, rank,
                     rename_shared, score_account, tr, weight)

HELP = tr("""列出每個 Codex 帳號的 5 小時 / 7 天使用量，或挑出最佳帳號。

用法：codex-usage [--json | --pick | --list | --default] [帳號名 ...]
      codex-usage --rename <舊名> <新名>   帳號改名（codex-rename 用）：目錄、設定檔、用量記錄一起改
- 原生登入（設定檔 codex.default，預設 personal）：~/.codex
- 其他帳號：~/.codex-accounts/<名稱>/auth.json（由 codex-add <名稱> 產生）
查 chatgpt.com/backend-api/wham/usage（Codex /status 用的同一支），不耗額度。
不主動 refresh token（會輪替 refresh token），過期時請開一次該帳號的 codex。
""", """Show the 5-hour / 7-day usage of every Codex account, or pick the best one.

Usage: codex-usage [--json | --pick | --list | --default] [account ...]
       codex-usage --rename <old> <new>   rename an account (used by codex-rename): directory, config
                                          and usage log move together
- Native login (codex.default in the config file, "personal" by default): ~/.codex
- Other accounts: ~/.codex-accounts/<name>/auth.json (created by `codex-add <name>`)
Usage comes from chatgpt.com/backend-api/wham/usage (the endpoint behind Codex /status) and costs no quota.
Tokens are never refreshed here (that would rotate the refresh token); when one expires, start codex
with that account once.
""")

ACCOUNTS_DIR = f"{HOME}/.codex-accounts"
STATE = f"{ACCOUNTS_DIR}/.current"
CFG = config("codex")
DEFAULT = CFG["default"]
COL = 30
# 每個帳號自己的檔案，不共用：登入資料、lock、背景服務（daemon 會沿用第一個開的帳號）
PRIVATE = {"auth.json", "auth.json.lock", "auth.lock", "app-server-daemon", "app-server-control", "ipc", ".DS_Store"}


def home_of(name):
    return f"{HOME}/.codex" if name == DEFAULT else f"{ACCOUNTS_DIR}/{name}"


def discover():
    names = [DEFAULT]
    if os.path.isdir(ACCOUNTS_DIR):
        names += sorted(n for n in os.listdir(ACCOUNTS_DIR)
                        if not n.startswith(".") and n != DEFAULT and os.path.isdir(f"{ACCOUNTS_DIR}/{n}"))
    return ordered(names, CFG["order"])


def sync(directory):
    """帳號目錄：補上 ~/.codex 新出現的項目（symlink），清掉失效的 symlink。"""
    os.makedirs(directory, exist_ok=True)
    base = f"{HOME}/.codex"
    try:
        entries = os.listdir(base)
    except OSError:
        entries = []
    for n in entries:
        if n in PRIVATE:
            continue
        link = os.path.join(directory, n)
        if not os.path.lexists(link):
            os.symlink(os.path.join(base, n), link)
    for n in os.listdir(directory):
        link = os.path.join(directory, n)
        if os.path.islink(link) and not os.path.exists(link):
            os.remove(link)


def mark_current(name):
    os.makedirs(ACCOUNTS_DIR, exist_ok=True)
    with open(STATE, "w") as f:
        f.write(name + "\n")


def current_name():
    try:
        return open(STATE).read().strip()
    except OSError:
        return ""


def query(name):
    try:
        tok = json.load(open(f"{home_of(name)}/auth.json"))["tokens"]
    except Exception:
        return {"error": tr(f"尚未登入（{cmd('as', 'codex')} {name} login）",
                            f"Not signed in (run {cmd('as', 'codex')} {name} login)")}
    out, _ = curl(["-w", "\n%{http_code}", "https://chatgpt.com/backend-api/wham/usage"],
                  {"Authorization": f"Bearer {tok['access_token']}",
                   "ChatGPT-Account-Id": str(tok.get("account_id", "")), "User-Agent": "codex-cli"}, timeout=20)
    body, _, code = out.rpartition("\n")
    if code != "200":
        return {"error": f"HTTP {code}" + (tr("（token 過期，開一次 codex 會自動更新）",
                                              " (token expired; start codex once to refresh it)")
                                           if code == "401" else "")}
    d = json.loads(body)
    rl = d.get("rate_limit") or {}
    res = {"plan": d.get("plan_type"), "email": d.get("email")}
    if not res["email"]:
        try:
            res["email"] = json.loads(base64.urlsafe_b64decode(tok["id_token"].split(".")[1] + "=="))["email"]
        except Exception:
            pass
    # 依窗口長度分類（方案不同，primary 不一定是 5 小時：prolite 的 primary 就是 7 天）
    for key in ("primary_window", "secondary_window"):
        x = rl.get(key)
        if not x or x.get("used_percent") is None:
            continue
        secs = x.get("limit_window_seconds") or 0
        res["h5" if secs <= 6 * 3600 else "d7"] = {"pct": float(x["used_percent"]), "resetsAt": x.get("reset_at"),
                                                    "window_s": secs}
    if rl.get("limit_reached") or rl.get("allowed") is False:
        res["status"] = "limit_reached"
    log_usage("codex", name, res.get("h5"), res.get("d7"))
    return res


def using(home):
    """CODEX_HOME 指向這個目錄的行程 PID。Linux 讀 /proc；macOS 用 ps -E
    （系統內建程式的環境變數看不到，但 codex 不是內建程式，看得到）。"""
    needle = f"CODEX_HOME={home}"
    me, pids = str(os.getpid()), []
    if os.path.isdir("/proc/self"):
        for p in os.listdir("/proc"):
            if not p.isdigit() or p == me:
                continue
            try:
                env = open(f"/proc/{p}/environ", "rb").read().split(b"\0")
            except OSError:
                continue
            if needle.encode() in env:
                pids.append(p)
        return pids
    r = subprocess.run(["ps", "-axEww", "-o", "pid=,command="], capture_output=True, text=True)
    for line in r.stdout.splitlines():
        if f"{needle} " in line + " " and line.split()[0] != me:
            pids.append(line.split()[0])
    return pids


def rename(old, new):
    """帳號改名。原生登入（~/.codex）只是換設定檔裡的名稱；其他帳號連目錄一起改。"""
    names = discover()
    if old not in names:
        sys.exit(tr(f"沒有帳號 {old}；現有：{'、'.join(names)}", f"No account {old}; existing: {', '.join(names)}"))
    check_name(new)
    if new == old:
        sys.exit(tr("新舊名稱一樣", "The new name is the same as the old one"))
    if new in names or os.path.lexists(f"{ACCOUNTS_DIR}/{new}"):
        sys.exit(tr(f"已經有帳號 {new}", f"Account {new} already exists"))
    load_config_file()
    if old != DEFAULT:
        src = f"{ACCOUNTS_DIR}/{old}"
        pids = using(src)
        if pids:      # 正在跑的 codex 還指著舊目錄，改了它會找不到登入、把對話寫到別處
            sys.exit(tr(f"有 codex 正在用 {old}（PID {'、'.join(pids)}），先關掉再改名",
                        f"codex is running with {old} (PID {', '.join(pids)}); close it before renaming"))
        os.rename(src, f"{ACCOUNTS_DIR}/{new}")
    notes = rename_shared("codex", old, new)
    if current_name() == old:
        mark_current(new)
    print(tr(f"Codex 帳號：{old} → {new}" + (f"（一併更新：{'、'.join(notes)}）" if notes else ""),
             f"Codex account: {old} → {new}" + (f" (also updated: {', '.join(notes)})" if notes else "")), file=sys.stderr)


def rows_for(names):
    """每個帳號的用量。帳號之間同時查。"""
    current = current_name()
    with ThreadPoolExecutor(max(1, min(8, len(names)))) as ex:
        results = list(ex.map(query, names))
    return [{"name": n, "current": n == current, "plan": r.get("plan"), "email": r.get("email"),
             "error": r.get("error"), "status": r.get("status"), "h5": r.get("h5"), "d7": r.get("d7")}
            for n, r in zip(names, results)]


def report():
    """給 ai-usage 用：同 --json。"""
    return {"at": int(time.time()), "accounts": rows_for(discover())}


def pick_rows(names=None, rows=None):
    """[(帳號, 分數或 None, 說明)]，給 codex-auto 用。"""
    now = time.time()
    out = []
    for a in rows if rows is not None else rows_for(names or discover()):
        if a["error"] or a["status"]:
            out.append((a["name"], None, a["error"] or tr(f"狀態 {a['status']}", f"status {a['status']}")))
        else:
            out.append((a["name"], *score_account(a["h5"], a["d7"], weight(CFG["weights"], a["name"]), now)))
    return out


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
            sys.exit(tr("用法：codex-rename <舊名> <新名>", "Usage: codex-rename <old> <new>"))
        return rename(*pos)
    names = [a for a in args if not a.startswith("--")] or discover()
    if "--list" in flags:
        return print("\n".join(names))
    rows = rows_for(names)
    now = time.time()

    if "--json" in flags:
        return print(json.dumps({"at": int(now), "accounts": rows}))
    if "--pick" in flags:
        return print(rank(pick_rows(rows=rows)))

    w = max(len(n) for n in names) + 2
    print("  " + pad(tr("帳號", "Account"), w) + pad(tr("方案", "Plan"), 8) + pad(tr("5 小時", "5 hours"), COL) + tr("7 天", "7 days"))
    for a in rows:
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
        print(f"{mark}{a['name']:<{w}}{pad(a['plan'] or '?', 8)}{pad(cols[0], COL)}{cols[1]}{extra}")
    print(tr("\n▶ = 目前帳號；時間為重置時間（本地時區）", "\n▶ = current account; times are reset times (local time zone)"))
    from . import update
    update.show()


if __name__ == "__main__":
    main()
