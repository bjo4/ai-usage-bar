"""Antigravity CLI（agy）多帳號：替換 Keychain 裡唯一那筆登入（service gemini / account antigravity）。

所有 agy 共用那一筆登入，所以同一時間只能用一個帳號；各帳號的副本存在 agy-token-<名稱>。
token 內容從不輸出；寫 Keychain 透過 `security -i` 的 stdin，不放在指令列。
目前只支援 macOS（agy 在 Linux 上把登入存在哪裡還沒確認）。
"""
import base64, json, os, re, subprocess, sys, time
from datetime import datetime

from .common import (IS_MAC, check_name, cmd, config, load_config_file, log_usage, ordered, rank, rename_shared,
                     score_account, tr, weight, write_json)

HELP = tr("""Antigravity CLI（agy）多帳號：替換 Keychain 裡唯一那筆登入（service gemini / account antigravity）。

  agy-account current            目前登入的帳號名（依 email 對應）
  agy-account list [--names]     列出已存的帳號（依設定檔 agy.order 排序；--names 只印名稱）
  agy-account save <名稱>        把目前登入另存成 <名稱>（Keychain: agy-token-<名稱>）
  agy-account switch <名稱>      先存回目前帳號的最新 token，再換成 <名稱>（有 agy 在跑就拒絕）
  agy-account clear              存回目前帳號後清空登入（給 agy login 新帳號用）
  agy-account rename <舊名> <新名>   帳號改名：Keychain、用量快取、設定檔、用量記錄一起改
  agy-account record             以 `agy usage` 記下目前帳號的用量（快取）
  agy-account usage [--json | --pick [gemini|claude]] [--fresh]
                                 目前帳號查 `agy usage`（2 分鐘內查過就用上次的結果，--fresh 一定重查）；
                                 其他帳號用最後一次記錄（已過重置時間的窗口視為全滿）

token 內容從不輸出；寫 Keychain 透過 `security -i` 的 stdin，不放在指令列。
目前只支援 macOS（agy 在 Linux 上把登入存在哪裡還沒確認）。
""", """Several Antigravity CLI (agy) accounts: swaps the single login kept in the Keychain
(service gemini / account antigravity).

  agy-account current            name of the account that is signed in (matched by email)
  agy-account list [--names]     saved accounts (in the order of agy.order in the config file; --names prints names only)
  agy-account save <name>        save the current login as <name> (Keychain: agy-token-<name>)
  agy-account switch <name>      store the current account's latest token, then switch to <name>
                                 (refused while agy is running)
  agy-account clear              store the current account, then clear the login (before `agy login` for a new account)
  agy-account rename <old> <new>   rename an account: Keychain, usage cache, config and usage log move together
  agy-account record             record the current account's usage from `agy usage` (cache)
  agy-account usage [--json | --pick [gemini|claude]] [--fresh]
                                 the current account is read from `agy usage` (reused for 2 minutes; --fresh
                                 always asks again); other accounts show their last record (a window past its
                                 reset time counts as full)

Token values are never printed; the Keychain is written through the stdin of `security -i`, not the command line.
macOS only for now (where agy keeps its login on Linux is not confirmed).
""")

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
        sys.exit(tr(f"寫入 Keychain 失敗：{service}/{account} {r.stderr.strip()}",
                    f"Could not write to the Keychain: {service}/{account} {r.stderr.strip()}"))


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


def current(accounts=None):
    """(帳號名, email)：目前登入的是哪個已存的帳號。沒存過 → (None, email)；沒登入 → (None, None)。"""
    _, v = read_slot()
    if not v:
        return None, None
    e = email_of(v)
    for n, se in (saved() if accounts is None else accounts).items():
        if se and se == e:
            return n, e
    return None, e


def _agy_processes():
    """[(pid, 指令列)]：執行檔叫 agy 的所有行程。"""
    r = subprocess.run(["ps", "-axo", "pid=,comm="], capture_output=True, text=True)
    pids = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and os.path.basename(parts[1].strip()) == "agy":
            pids.append(parts[0])
    if not pids:
        return []
    r = subprocess.run(["ps", "-o", "pid=,args=", "-p", ",".join(pids)], capture_output=True, text=True)
    procs = []
    for line in r.stdout.splitlines():                 # 這時已經結束的行程不會出現
        parts = line.split(None, 1)
        if parts and parts[0] in pids:
            procs.append((parts[0], parts[1].strip() if len(parts) == 2 else ""))
    return procs


def _is_query(args):
    """指令列是不是單純的 `agy usage`：查用量，幾秒內自己結束。"""
    head, sep, last = args.rpartition(" ")
    return bool(sep) and last == "usage" and os.path.basename(head.strip()) == "agy"


def agy_running(wait=5.0):
    """還在執行的 agy 的 PID（有的話就不能換登入）。
    `agy usage` 只是查用量、幾秒內自己結束：選單列 App 每幾分鐘跑一次，agy 結束後的背景記錄也會跑。
    只剩這種行程時最多等 wait 秒讓它跑完，不要因為剛好撞上就說「有 agy 正在執行」。"""
    deadline = time.time() + wait
    while True:
        procs = _agy_processes()
        if not procs or not all(_is_query(a) for _, a in procs) or time.time() >= deadline:
            return [pid for pid, _ in procs]
        time.sleep(0.2)


def save_current(quiet=False):
    acct, v = read_slot()
    n, e = current()
    if v and n:
        save_copy(n, acct, v)                # 存回最新（可能已 refresh）的 token
        if not quiet:
            print(tr(f"已存回 {n}", f"Stored {n}"), file=sys.stderr)
    return n, e


def save(name):
    """把目前的登入另存成 name。"""
    acct, v = read_slot()
    if not v:
        sys.exit(tr("目前沒有登入", "Nobody is signed in"))
    check_name(name)
    save_copy(name, acct, v)
    print(tr(f"已把 {email_of(v)} 存成 {name}", f"Saved {email_of(v)} as {name}"))


def _prepare_change(target=None):
    """換登入前的檢查：有 agy 在跑就不能動（所有 agy 共用同一個登入）；目前的登入要先存回去。
    回傳目前的帳號名；target 就是目前帳號而且有 agy 在跑 → 回傳 target（什麼都不用動）。"""
    if agy_running():
        if target is not None and target == current()[0]:
            return target                    # 已經是這個帳號：登入不用動，可以再開一個
        sys.exit(tr("有 agy 正在執行，先關掉再切換（所有 agy 共用同一個登入）",
                    "agy is running; close it before switching (every agy shares one login)"))
    n, e = save_current()
    if n is None and e:
        sys.exit(tr(f"目前登入的 {e} 還沒存成帳號，先執行 agy-account save <名稱>",
                    f"The current login {e} is not saved as an account yet; run agy-account save <name> first"))
    return n


def clear():
    """存回目前帳號後清空登入（接著 agy login 新帳號）。"""
    _prepare_change()
    for x in SLOTS:
        delete(SERVICE, x)
    print(tr("已清空登入，接著執行 agy login", "Login cleared; run agy login next"), file=sys.stderr)


def switch(target):
    """換成 target 帳號。"""
    busy = bool(agy_running())
    n = _prepare_change(target)
    if busy:
        return                               # _prepare_change 沒有結束程式 = 已經是這個帳號
    v = read(PREFIX + target)
    if not v:
        sys.exit(tr(f"沒有帳號 {target}；已存：{', '.join(saved()) or '無'}",
                    f"No account {target}; saved: {', '.join(saved()) or 'none'}"))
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
            why = (st.stdout + st.stderr).strip()
            sys.exit(tr(f"{target} 的登入已失效（{why}）；已還原成 {n or '原本的登入'}。請用 {cmd('add', 'agy')} {target} 重新登入",
                        f"The login for {target} is no longer valid ({why}); restored {n or 'the previous login'}. "
                        f"Sign in again with {cmd('add', 'agy')} {target}"))
    print(tr(f"Antigravity 帳號：{n or '?'} → {target}", f"Antigravity account: {n or '?'} → {target}"), file=sys.stderr)


def rename(old, new):
    names = list(saved())
    if old not in names:
        sys.exit(tr(f"沒有帳號 {old}；已存：{'、'.join(names) or '無'}", f"No account {old}; saved: {', '.join(names) or 'none'}"))
    check_name(new)
    if new == old:
        sys.exit(tr("新舊名稱一樣", "The new name is the same as the old one"))
    if new in names:
        sys.exit(tr(f"已經有帳號 {new}", f"Account {new} already exists"))
    load_config_file()
    v = read(PREFIX + old) or sys.exit(tr(f"讀不到 {PREFIX}{old}", f"Cannot read {PREFIX}{old}"))
    save_copy(new, copy_slot(old), v)                     # 先寫新的、確認寫成功，才刪舊的
    if sec("delete-generic-password", "-s", PREFIX + old).returncode != 0:
        sys.exit(tr(f"新名稱已存好，但刪不掉舊的 {PREFIX}{old}（兩個名稱現在都能用）",
                    f"The new name is saved, but the old {PREFIX}{old} could not be deleted (both names work now)"))
    try:                                                  # 最後一次記下的用量跟著搬
        d = json.load(open(f"{CACHE_DIR}/{old}.json"))
        d["name"] = new
        write_json(f"{CACHE_DIR}/{new}.json", d)
        os.remove(f"{CACHE_DIR}/{old}.json")
    except (OSError, ValueError):
        pass
    notes = rename_shared("agy", old, new)
    print(tr(f"Antigravity 帳號：{old} → {new}" + (f"（一併更新：{'、'.join(notes)}）" if notes else ""),
             f"Antigravity account: {old} → {new}" + (f" (also updated: {', '.join(notes)})" if notes else "")), file=sys.stderr)


def parse_usage(text):
    out = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or "%" not in parts[2]:
            continue
        fam = next((k for k, v in FAMILIES.items() if v == parts[0].strip()), parts[0].strip())
        win = "7d" if "Weekly" in parts[1] else "5h" if "Five Hour" in parts[1] else parts[1]
        try:
            left = float(parts[2].strip().rstrip("%"))
        except ValueError:
            continue                                   # 不是數字的一行（格式變了）：略過，不要整個失敗
        reset = None
        if len(parts) > 3 and parts[3].strip():
            try:
                reset = int(datetime.fromisoformat(parts[3].strip().replace("Z", "+00:00")).timestamp())
            except ValueError:
                pass                                   # 看不懂的時間：當成沒有重置時間
        out.setdefault(fam, {})[win] = {"left": left, "resetsAt": reset}
    return out


def clean_usage(usage):
    """記錄檔裡的用量整理成固定形狀：{組: {窗口: {"left": 數字, "resetsAt": 秒數或 None}}}。
    這個檔案選單列 App 也會寫（1.5 以前的 App 在沒有重置時間時不寫 resetsAt），所以讀的時候不假設欄位都在；
    形狀不對的窗口丟掉。"""
    def number(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    out = {}
    for fam, wins in usage.items() if isinstance(usage, dict) else ():
        for k, w in wins.items() if isinstance(wins, dict) else ():
            left = number(w.get("left")) if isinstance(w, dict) else None
            if left is not None:
                out.setdefault(fam, {})[k] = {"left": float(left), "resetsAt": number(w.get("resetsAt"))}
    return out


LIVE = 120       # 目前帳號的記錄在這個秒數內算「即時」，不重查（`agy usage` 一次要兩秒左右）


def record(name=None, email=None):
    """執行 `agy usage`，把目前帳號的用量記下來（name 沒給就自己查目前是誰）。"""
    n, e = (name, email) if name else current()
    if not n:
        return None
    try:
        r = subprocess.run(["agy", "usage"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    u = parse_usage(r.stdout)
    if not u:
        return None
    os.makedirs(CACHE_DIR, exist_ok=True)
    data = {"name": n, "email": e, "at": int(time.time()), "usage": u}
    for fam, w in u.items():
        log_usage("agy", n, *[{"pct": 100 - w[k]["left"], "resetsAt": w[k]["resetsAt"]} if w.get(k) else None
                              for k in ("5h", "7d")], family=fam)
    write_json(f"{CACHE_DIR}/{n}.json", data)
    return data


def _recorded(name):
    """帳號的最後一次記錄（選單列 App 或這裡寫的），整理成固定形狀；沒有或讀不懂 → None。"""
    try:
        d = json.load(open(f"{CACHE_DIR}/{name}.json"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("usage"), dict):
        return None
    at = d.get("at")
    d["at"] = at if isinstance(at, (int, float)) and not isinstance(at, bool) else None
    d["usage"] = clean_usage(d["usage"])
    return d


def usage_rows(ttl=LIVE):
    """每個帳號的用量。目前帳號：記錄在 ttl 秒內就直接用，否則執行 `agy usage`；其他帳號用最後一次記錄。"""
    accounts = saved()
    cur, _ = current(accounts)
    rows = []
    for n, e in accounts.items():
        if e:                                 # token 記錄靠 email 認出那時登入的是哪個帳號（agy_tokens.py）
            from . import agy_tokens, tokens
            tokens.learn("agy", "e:" + agy_tokens.who(e), n)
        d = _recorded(n)
        if n == cur and not (d and d.get("at") and 0 <= time.time() - d["at"] < ttl):
            d = record(n, e) or d
        if d is None:
            d = {"name": n, "email": e, "at": None, "usage": {}}
        now = time.time()
        for fam in d["usage"].values():       # 已過重置時間的窗口 → 全滿
            for w in fam.values():
                if w["resetsAt"] and w["resetsAt"] <= now:
                    w["left"], w["resetsAt"] = 100.0, None
        rows.append({**d, "name": n, "current": n == cur,
                     "live": bool(n == cur and d.get("at") and now - d["at"] < LIVE)})
    return rows


def score(row, fam, now):
    u = row["usage"].get(fam)
    if not u:
        return None, tr("沒有用量資料（用這個帳號開一次 agy 就會記錄）",
                        "no usage data yet (start agy once with this account to record it)")
    h5, d7 = ({"pct": 100.0 - u[k]["left"], "resetsAt": u[k].get("resetsAt")} if u.get(k) else None for k in ("5h", "7d"))
    return score_account(h5, d7, weight(CFG["weights"], row["name"]), now)


def pick_rows(fam=None, ttl=LIVE):
    """([(帳號, 分數或 None, 說明)], 看的是哪一組額度)，給 agy-auto 用。"""
    fam = fam if fam in FAMILIES else os.environ.get("AGY_FAMILY", "gemini")
    fam = fam if fam in FAMILIES else "gemini"
    now = time.time()
    return [(r["name"], *score(r, fam, now)) for r in usage_rows(ttl)], fam


def fmt(w):
    if not w:
        return "—"
    t = datetime.fromtimestamp(w["resetsAt"]).strftime("%m/%d %H:%M") if w["resetsAt"] else ""
    return tr(f"剩 {w['left']:3.0f}% {t}", f"{w['left']:3.0f}% left {t}")


def report(fresh=False):
    """給 ai-usage 用：同 usage --json。"""
    return {"at": int(time.time()), "accounts": usage_rows(0 if fresh else LIVE)}


def main():
    a = sys.argv[1:]
    if "-h" in a or "--help" in a:
        return print(HELP)
    if not IS_MAC:
        sys.exit(tr("agy-account 目前只支援 macOS", "agy-account only supports macOS for now"))
    cmd = a[0] if a else "usage"
    if cmd == "current":
        n, e = current()
        print(n or (tr(f"(未存) {e}", f"(unsaved) {e}") if e else tr("(未登入)", "(not signed in)")))
    elif cmd == "list":
        accounts = saved()
        if "--names" in a:
            return print("\n".join(accounts)) if accounts else None
        cur, _ = current(accounts)
        for n, e in accounts.items():
            print(f"{'▶' if n == cur else ' '} {n:<18}{e or '?'}")
    elif cmd == "rename":
        if len(a) != 3:
            sys.exit(tr("用法：agy-rename <舊名> <新名>", "Usage: agy-rename <old> <new>"))
        rename(a[1], a[2])
    elif cmd == "save" and len(a) == 2:
        save(a[1])
    elif cmd == "clear":
        clear()
    elif cmd == "switch":
        if len(a) < 2:
            sys.exit(tr("用法：agy-account switch <名稱>", "Usage: agy-account switch <name>"))
        switch(a[1])
    elif cmd == "record":
        d = record()
        print("ok" if d else "skip")
    elif cmd == "usage":
        fresh = "--fresh" in a
        if "--json" in a:
            return print(json.dumps(report(fresh)))
        if "--pick" in a:
            sc, fam = pick_rows(next((x for x in a if x in FAMILIES), None), 0 if fresh else LIVE)
            print(tr(f"  依 {FAMILIES[fam]} 額度：", f"  By {FAMILIES[fam]} quota:"), file=sys.stderr)
            return print(rank(sc))
        for r in usage_rows(0 if fresh else 60):
            hours = (time.time() - r["at"]) / 3600 if r["at"] else 0
            age = tr("即時", "live") if r["live"] else (tr(f"{hours:.1f}h 前", f"{hours:.1f}h ago") if r["at"]
                                                       else tr("無資料", "no data"))
            print(f"{'▶' if r['current'] else ' '} {r['name']}  ({r['email'] or '?'}{tr('，', ', ')}{age})")
            for fam, label in FAMILIES.items():
                u = r["usage"].get(fam, {})
                print(f"    {label:<24} 5h {fmt(u.get('5h')):<22} {tr('週', 'week')} {fmt(u.get('7d'))}")
        from . import update
        update.show()
    else:
        print(HELP)
        sys.exit(1)


if __name__ == "__main__":
    main()
