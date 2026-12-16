"""Antigravity CLI（agy）多帳號：替換 Keychain 裡唯一那筆登入（service gemini / account antigravity）。

  agy-account current            目前登入的帳號名（依 email 對應）
  agy-account list               列出已存的帳號（依設定檔 agy.order 排序）
  agy-account save <名稱>        把目前登入另存成 <名稱>（Keychain: agy-token-<名稱>）
  agy-account switch <名稱>      先存回目前帳號的最新 token，再換成 <名稱>（有 agy 在跑就拒絕）
  agy-account clear              存回目前帳號後清空登入（給 agy login 新帳號用）
  agy-account rename <舊名> <新名>   帳號改名：Keychain、用量快取、設定檔、用量記錄一起改
  agy-account record             以 `agy usage` 記下目前帳號的用量（快取）
  agy-account usage [--json | --pick [gemini|claude]]
                                 目前帳號即時查；其他帳號用最後一次快取（已過重置時間的窗口視為全滿）

token 內容從不輸出；寫 Keychain 透過 `security -i` 的 stdin，不放在指令列。
目前只支援 macOS（agy 在 Linux 上把登入存在哪裡還沒確認）。
"""
import base64, json, os, re, subprocess, sys, time
from datetime import datetime

from .common import (IS_MAC, check_name, config, load_config_file, log_usage, ordered, print_pick, rename_shared,
                     score as score_of)

# 新版 agy 存在 gemini/antigravity-unified，舊版登入在 gemini/antigravity；先讀新的。
SLOTS = ("antigravity-unified", "antigravity")
SERVICE = "gemini"
PREFIX = "agy-token-"
CACHE_DIR = os.path.expanduser("~/.gemini/agy-accounts")
FAMILIES = {"gemini": "Gemini Models", "claude": "Claude and GPT models"}
CFG = config("agy")


def sec(*args, input=None):
    return subprocess.run(["security", *args], capture_output=True, text=True, input=input)


def read(service, account=None):
    args = ["find-generic-password", "-s", service] + (["-a", account] if account else []) + ["-w"]
    r = sec(*args)
    return r.stdout.strip() if r.returncode == 0 else None


def copy_slot(name):
    """存檔的帳號原本在哪個 slot（存在 Keychain 的 account 欄位；舊存法 "agy" = 舊 slot）。"""
    r = sec("find-generic-password", "-s", PREFIX + name)
    m = re.search(r'"acct"<blob>="([^"]*)"', r.stdout + r.stderr)
    acct = m.group(1) if m else "agy"
    return acct if acct in SLOTS else "antigravity"


def read_slot():
    for acct in SLOTS:
        v = read(SERVICE, acct)
        if v:
            return acct, v
    return None, None


def write_slot(acct, value):
    for a in SLOTS:
        delete(SERVICE, a)
    write(SERVICE, acct, value)


def save_copy(name, acct, value):
    sec("delete-generic-password", "-s", PREFIX + name)   # account 欄位可能不同，先刪
    write(PREFIX + name, acct, value)


def write(service, account, value):
    if '"' in value or "\n" in value:
        sys.exit("unexpected credential format; refusing to write")
    r = sec("-i", input=f'add-generic-password -U -s "{service}" -a "{account}" -w "{value}"\n')
    if r.returncode != 0 or read(service, account) != value:
        sys.exit(f"寫入 Keychain 失敗：{service}/{account} {r.stderr.strip()}")


def delete(service, account):
    sec("delete-generic-password", "-s", service, "-a", account)


def email_of(value):
    try:
        return json.loads(base64.b64decode(value.split(":", 1)[1] + "=="))["id_token_email"]
    except Exception:
        return None


def saved():
    """{名稱: email}，依設定檔 agy.order 排序。"""
    r = sec("dump-keychain")
    names = ordered(sorted(set(re.findall(r'"svce"<blob>="' + PREFIX + r'([^"]+)"', r.stdout))), CFG["order"])
    return {n: email_of(read(PREFIX + n) or "") for n in names}


def current():
    _, v = read_slot()
    if not v:
        return None, None
    e = email_of(v)
    for n, se in saved().items():
        if se and se == e:
            return n, e
    return None, e


def agy_running():
    r = subprocess.run(["ps", "-axo", "pid=,comm="], capture_output=True, text=True)
    pids = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and os.path.basename(parts[1].strip()) == "agy":
            pids.append(parts[0])
    return pids


def save_current(quiet=False):
    acct, v = read_slot()
    n, e = current()
    if v and n:
        save_copy(n, acct, v)                # 存回最新（可能已 refresh）的 token
        if not quiet:
            print(f"已存回 {n}", file=sys.stderr)
    return n, e


def rename(old, new):
    names = list(saved())
    if old not in names:
        sys.exit(f"沒有帳號 {old}；已存：{'、'.join(names) or '無'}")
    check_name(new)
    if new == old:
        sys.exit("新舊名稱一樣")
    if new in names:
        sys.exit(f"已經有帳號 {new}")
    load_config_file()
    v = read(PREFIX + old) or sys.exit(f"讀不到 {PREFIX}{old}")
    save_copy(new, copy_slot(old), v)                     # 先寫新的、確認寫成功，才刪舊的
    if sec("delete-generic-password", "-s", PREFIX + old).returncode != 0:
        sys.exit(f"新名稱已存好，但刪不掉舊的 {PREFIX}{old}（兩個名稱現在都能用）")
    try:                                                  # 最後一次記下的用量跟著搬
        d = json.load(open(f"{CACHE_DIR}/{old}.json"))
        d["name"] = new
        json.dump(d, open(f"{CACHE_DIR}/{new}.json", "w"))
        os.remove(f"{CACHE_DIR}/{old}.json")
    except (OSError, ValueError):
        pass
    notes = rename_shared("agy", old, new)
    print(f"Antigravity 帳號：{old} → {new}" + (f"（一併更新：{'、'.join(notes)}）" if notes else ""), file=sys.stderr)


def parse_usage(text):
    out = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or "%" not in parts[2]:
            continue
        fam = next((k for k, v in FAMILIES.items() if v == parts[0].strip()), parts[0].strip())
        win = "7d" if "Weekly" in parts[1] else "5h" if "Five Hour" in parts[1] else parts[1]
        left = float(parts[2].strip().rstrip("%"))
        reset = None
        if len(parts) > 3 and parts[3].strip():
            reset = int(datetime.fromisoformat(parts[3].strip().replace("Z", "+00:00")).timestamp())
        out.setdefault(fam, {})[win] = {"left": left, "resetsAt": reset}
    return out


def record():
    n, e = current()
    if not n:
        return None
    r = subprocess.run(["agy", "usage"], capture_output=True, text=True, timeout=60)
    u = parse_usage(r.stdout)
    if not u:
        return None
    os.makedirs(CACHE_DIR, exist_ok=True)
    data = {"name": n, "email": e, "at": int(time.time()), "usage": u}
    for fam, w in u.items():
        log_usage("agy", n, *[{"pct": 100 - w[k]["left"], "resetsAt": w[k]["resetsAt"]} if w.get(k) else None
                              for k in ("5h", "7d")], family=fam)
    json.dump(data, open(f"{CACHE_DIR}/{n}.json", "w"))
    return data


def usage_rows():
    cur, _ = current()
    rows = []
    for n, e in saved().items():
        d = record() if n == cur else None
        if d is None:
            try:
                d = json.load(open(f"{CACHE_DIR}/{n}.json"))
            except Exception:
                d = {"name": n, "email": e, "at": None, "usage": {}}
        now = time.time()
        for fam in d["usage"].values():       # 已過重置時間的窗口 → 全滿
            for w in fam.values():
                if w["resetsAt"] and w["resetsAt"] <= now:
                    w["left"], w["resetsAt"] = 100.0, None
        rows.append({**d, "name": n, "current": n == cur, "live": n == cur and d.get("at") and now - d["at"] < 120})
    return rows


def score(row, fam, now):
    u = row["usage"].get(fam)
    if not u:
        return None, "沒有用量資料（用這個帳號開一次 agy 就會記錄）"
    left5 = u.get("5h", {}).get("left", 100.0)
    left7 = u.get("7d", {}).get("left", 100.0)
    r5, r7 = u.get("5h", {}).get("resetsAt"), u.get("7d", {}).get("resetsAt")
    h5 = (r5 - now) / 3600 if r5 else 5
    h7 = (r7 - now) / 3600 if r7 else 168
    return score_of(left5, h5, left7, h7, CFG["weights"].get(row["name"], 1))


def fmt(w):
    if not w:
        return "—"
    t = datetime.fromtimestamp(w["resetsAt"]).strftime("%m/%d %H:%M") if w["resetsAt"] else ""
    return f"剩 {w['left']:3.0f}% {t}"


def report():
    """給 ai-usage 用：同 usage --json。"""
    return {"at": int(time.time()), "accounts": usage_rows()}


def main():
    if not IS_MAC:
        sys.exit("agy-account 目前只支援 macOS")
    a = sys.argv[1:]
    cmd = a[0] if a else "usage"
    if cmd == "current":
        n, e = current()
        print(n or (f"(未存) {e}" if e else "(未登入)"))
    elif cmd == "list":
        cur, _ = current()
        for n, e in saved().items():
            print(f"{'▶' if n == cur else ' '} {n:<18}{e or '?'}")
    elif cmd == "rename":
        if len(a) != 3:
            sys.exit("用法：agy-rename <舊名> <新名>")
        rename(a[1], a[2])
    elif cmd == "save" and len(a) == 2:
        acct, v = read_slot()
        if not v:
            sys.exit("目前沒有登入")
        check_name(a[1])
        save_copy(a[1], acct, v)
        print(f"已把 {email_of(v)} 存成 {a[1]}")
    elif cmd in ("switch", "clear"):
        if cmd == "switch" and len(a) < 2:
            sys.exit("用法：agy-account switch <名稱>")
        if agy_running():
            if cmd == "switch" and a[1] == current()[0]:
                return                       # 已經是這個帳號：登入不用動，可以再開一個
            sys.exit("有 agy 正在執行，先關掉再切換（所有 agy 共用同一個登入）")
        n, e = save_current()
        if n is None and e:
            sys.exit(f"目前登入的 {e} 還沒存成帳號，先執行 agy-account save <名稱>")
        if cmd == "clear":
            for x in SLOTS:
                delete(SERVICE, x)
            print("已清空登入，接著執行 agy login", file=sys.stderr)
            return
        target = a[1]
        v = read(PREFIX + target)
        if not v:
            sys.exit(f"沒有帳號 {target}；已存：{', '.join(saved()) or '無'}")
        if target != n:
            prev_acct, prev_v = read_slot()
            write_slot(copy_slot(target), v)
            st = subprocess.run(["agy", "login", "--status"], capture_output=True, text=True, timeout=60)
            if st.returncode != 0:
                if prev_v:
                    write_slot(prev_acct, prev_v)
                else:
                    for x in SLOTS:
                        delete(SERVICE, x)
                sys.exit(f"{target} 的登入已失效（{(st.stdout + st.stderr).strip()}）；"
                         f"已還原成 {n or '原本的登入'}。請用 agy-add {target} 重新登入")
        print(f"Antigravity 帳號：{n or '?'} → {target}", file=sys.stderr)
    elif cmd == "record":
        d = record()
        print("ok" if d else "skip")
    elif cmd == "usage":
        rows = usage_rows()
        if "--json" in a:
            print(json.dumps({"at": int(time.time()), "accounts": rows}))
            return
        if "--pick" in a:
            fam = next((x for x in a if x in FAMILIES), os.environ.get("AGY_FAMILY", "gemini"))
            now = time.time()
            sc = [(r["name"], *score(r, fam, now)) for r in rows]
            print(f"  依 {FAMILIES[fam]} 額度：", file=sys.stderr)
            return print_pick(sc)
        for r in rows:
            age = "即時" if r["live"] else (f"{(time.time() - r['at']) / 3600:.1f}h 前" if r["at"] else "無資料")
            print(f"{'▶' if r['current'] else ' '} {r['name']}  ({r['email'] or '?'}，{age})")
            for fam, label in FAMILIES.items():
                u = r["usage"].get(fam, {})
                print(f"    {label:<24} 5h {fmt(u.get('5h')):<22} 週 {fmt(u.get('7d'))}")
        from . import update
        update.show()
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
