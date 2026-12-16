"""列出每個 Codex 帳號的 5 小時 / 7 天使用量，或挑出最佳帳號。

用法：codex-usage [--json | --pick | --list | --default] [帳號名 ...]
      codex-usage --rename <舊名> <新名>   帳號改名（codex-rename 用）：目錄、設定檔、用量記錄一起改
- 原生登入（設定檔 codex.default，預設 personal）：~/.codex
- 其他帳號：~/.codex-accounts/<名稱>/auth.json（由 codex-as <名稱> login 產生）
查 chatgpt.com/backend-api/wham/usage（Codex /status 用的同一支），不耗額度。
不主動 refresh token（會輪替 refresh token），過期時請開一次該帳號的 codex。
"""
import base64, json, os, subprocess, sys, time
from datetime import datetime

from .common import (HOME, bar, check_name, config, load_config_file, log_usage, ordered, pad, print_pick,
                     rename_shared, score, window_left)

ACCOUNTS_DIR = f"{HOME}/.codex-accounts"
STATE = f"{ACCOUNTS_DIR}/.current"
CFG = config("codex")
DEFAULT = CFG["default"]
COL = 30


def home_of(name):
    return f"{HOME}/.codex" if name == DEFAULT else f"{ACCOUNTS_DIR}/{name}"


def discover():
    names = [DEFAULT]
    if os.path.isdir(ACCOUNTS_DIR):
        names += sorted(n for n in os.listdir(ACCOUNTS_DIR)
                        if not n.startswith(".") and n != DEFAULT and os.path.isdir(f"{ACCOUNTS_DIR}/{n}"))
    return ordered(names, CFG["order"])


def query(name):
    try:
        tok = json.load(open(f"{home_of(name)}/auth.json"))["tokens"]
    except Exception:
        return {"error": f"尚未登入（codex-as {name} login）"}
    r = subprocess.run(["curl", "-sS", "-m", "20", "-w", "\n%{http_code}", "https://chatgpt.com/backend-api/wham/usage",
                        "-H", f"Authorization: Bearer {tok['access_token']}",
                        "-H", f"ChatGPT-Account-Id: {tok.get('account_id', '')}",
                        "-H", "User-Agent: codex-cli"], capture_output=True, text=True)
    body, _, code = r.stdout.rpartition("\n")
    if code != "200":
        return {"error": f"HTTP {code}" + ("（token 過期，開一次 codex 會自動更新）" if code == "401" else "")}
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
        sys.exit(f"沒有帳號 {old}；現有：{'、'.join(names)}")
    check_name(new)
    if new == old:
        sys.exit("新舊名稱一樣")
    if new in names or os.path.lexists(f"{ACCOUNTS_DIR}/{new}"):
        sys.exit(f"已經有帳號 {new}")
    load_config_file()
    if old != DEFAULT:
        src = f"{ACCOUNTS_DIR}/{old}"
        pids = using(src)
        if pids:      # 正在跑的 codex 還指著舊目錄，改了它會找不到登入、把對話寫到別處
            sys.exit(f"有 codex 正在用 {old}（PID {'、'.join(pids)}），先關掉再改名")
        os.rename(src, f"{ACCOUNTS_DIR}/{new}")
    notes = rename_shared("codex", old, new)
    try:
        if open(STATE).read().strip() == old:
            with open(STATE, "w") as f:
                f.write(new + "\n")
    except OSError:
        pass
    print(f"Codex 帳號：{old} → {new}" + (f"（一併更新：{'、'.join(notes)}）" if notes else ""), file=sys.stderr)


def rows_for(names):
    try:
        current = open(STATE).read().strip()
    except OSError:
        current = ""
    rows = []
    for n in names:
        r = query(n)
        rows.append({"name": n, "current": n == current, "plan": r.get("plan"), "email": r.get("email"),
                     "error": r.get("error"), "status": r.get("status"), "h5": r.get("h5"), "d7": r.get("d7")})
    return rows


def report():
    """給 ai-usage 用：同 --json。"""
    return {"at": int(time.time()), "accounts": rows_for(discover())}


def main():
    args = sys.argv[1:]
    flags = {a for a in args if a.startswith("--")}
    if "--default" in flags:
        return print(DEFAULT)
    if "--rename" in flags:
        pos = [a for a in args if not a.startswith("--")]
        if len(pos) != 2:
            sys.exit("用法：codex-rename <舊名> <新名>")
        return rename(*pos)
    names = [a for a in args if not a.startswith("--")] or discover()
    if "--list" in flags:
        return print("\n".join(names))
    rows = rows_for(names)
    now = time.time()

    if "--json" in flags:
        return print(json.dumps({"at": int(now), "accounts": rows}))
    if "--pick" in flags:
        sc = []
        for a in rows:
            if a["error"] or a["status"]:
                sc.append((a["name"], None, a["error"] or f"狀態 {a['status']}"))
                continue
            l5, h5 = window_left(a["h5"], 5, now)
            l7, h7 = window_left(a["d7"], 168, now)
            sc.append((a["name"], *score(l5, h5, l7, h7, CFG["weights"].get(a["name"], 1))))
        return print_pick(sc)

    w = max(len(n) for n in names) + 2
    print("  " + pad("帳號", w) + pad("方案", 8) + pad("5 小時", COL) + "7 天")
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
    print("\n▶ = 目前帳號；時間為重置時間（本地時區）")
    from . import update
    update.show()


if __name__ == "__main__":
    main()
