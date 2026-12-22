"""共用：設定檔、介面語言、帳號 token 存放、curl、評分、用量 log、表格輸出。

設定檔：~/.config/ai-usage/config.json（選單列 App 也讀同一份）
{
  "claude": {"default": "personal", "order": ["personal", "work"], "weights": {"work": 5}},
  "codex":  {"default": "personal", "order": [], "weights": {}},
  "agy":    {"order": [], "weights": {}}
}
- default：原生登入（~/.claude 或 ~/.codex）在這套工具裡的名稱
- order：*-alt 輪替與列表的順序（沒列到的帳號排在後面）
- weights：方案額度倍數，給 *-auto 比較不同方案用（沒列到的 = 1）
最上層另外可以有 "lang"（"zh" / "en"）、"update_check"、"auto"（ai-auto 用）。
"""
import fcntl, json, os, re, subprocess, sys, threading, time, unicodedata

IS_MAC = sys.platform == "darwin"
HOME = os.path.expanduser("~")
CONFIG = os.path.expanduser(os.environ.get("AI_USAGE_CONFIG", "~/.config/ai-usage/config.json"))
CACHE_DIR = f"{HOME}/.cache/ai-usage"          # 固定路徑：選單列 App 也讀寫這裡
LOG_DIR = f"{HOME}/.local/state/ai-usage"
TOKEN_DIR = os.path.join(os.path.dirname(CONFIG), "tokens")       # Linux：帳號 token 檔（權限 600）
CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or f"{HOME}/.claude"

# 自動選帳號：週額度到期沒用完就浪費了，所以優先用「剩餘週額度 ÷ 距週重置時數」最大的帳號；
# 5 小時窗快滿的帳號開了很快就會被擋，所以按 5 小時剩餘比例打折；完全不能用的直接排除。
MIN_5H_LEFT = 10    # 5 小時窗剩不到 10% → 排除（除非 30 分鐘內重置）
MIN_7D_LEFT = 3     # 週額度剩不到 3% → 排除
FULL_5H = 40        # 5 小時剩 ≥ 40% 視為不打折，以下線性打折


def _lang():
    """介面語言 "zh" 或 "en"。順序：環境變數 AI_USAGE_LANG → 設定檔最上層的 "lang" →
    終端機的語言（LC_ALL / LC_MESSAGES / LANG）→ macOS 的偏好語言（終端機沒指定時）→ 英文。"""
    def norm(v):
        v = v.strip().lower() if isinstance(v, str) else ""
        return "zh" if v.startswith("zh") else "en" if v.startswith("en") else None

    forced = norm(os.environ.get("AI_USAGE_LANG"))
    if not forced:
        try:
            forced = norm(json.load(open(CONFIG)).get("lang"))
        except (OSError, ValueError, AttributeError):
            pass
    if forced:
        return forced
    for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(k, "")
        if v:
            if v in ("C", "POSIX") or v.startswith(("C.", "POSIX.")):
                break                                  # 有設，但沒有指定語言
            return "zh" if v.lower().startswith("zh") else "en"
    if IS_MAC:
        try:
            import plistlib
            with open(f"{HOME}/Library/Preferences/.GlobalPreferences.plist", "rb") as f:
                first = (plistlib.load(f).get("AppleLanguages") or [""])[0]
            if str(first).lower().startswith("zh"):
                return "zh"
        except Exception:
            pass
    return "en"


ZH = _lang() == "zh"


def tr(zh, en):
    """依介面語言回傳中文或英文。兩種寫在一起，改訊息時不會漏掉另一種。"""
    return zh if ZH else en


# 使用者打的是哪個名字：aub 和 ai-usage 是同一支程式，訊息裡的指令跟著使用者打的寫。
SELF = "aub" if os.path.basename(sys.argv[0] if sys.argv else "") == "aub" else "ai-usage"


def cmd(verb, tool):
    """訊息裡提到的指令：用 aub 執行時是 "aub as claude"，否則是舊的寫法 "claude-as"。"""
    if SELF == "aub":
        return f"aub {verb} {tool}"
    return f"{tool}-{verb}"


def config(tool):
    try:
        c = json.load(open(CONFIG)).get(tool)
    except (OSError, ValueError, AttributeError):
        c = None
    c = c if isinstance(c, dict) else {}
    if not isinstance(c.get("default"), str) or not c["default"]:
        c["default"] = "personal"
    if not isinstance(c.get("order"), list):
        c["order"] = []
    if not isinstance(c.get("weights"), dict):
        c["weights"] = {}
    return c


def weight(weights, name):
    """設定檔裡的倍數：要是 ≥ 0 的數字，其他（沒寫、字串、true/false、負數）當成 1。
    選單列 App 的 Score.weight 是同一套規則。"""
    v = weights.get(name, 1) if isinstance(weights, dict) else 1
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < float("inf")
    return v if ok else 1


def ordered(names, order):
    """依設定的順序排列，沒列到的照原順序放後面。"""
    return [n for n in order if n in names] + [n for n in names if n not in order]


def check_name(name):
    """帳號名稱會變成 Keychain 項目名、檔名、目錄名：只收字母、數字、. _ -，不能以 . 或 - 開頭。
    macOS 只收英數（security dump-keychain 列不出非 ASCII 的項目名，存了也找不到）。"""
    if not re.fullmatch(r"\w[\w.-]{0,63}", name or "", re.ASCII if IS_MAC else 0):
        sys.exit(tr(f"帳號名稱不合法：{name!r}（可用{'英文' if IS_MAC else ''}字母、數字、. _ -，開頭不能是 . 或 -，最長 64 字）",
                    f"Invalid account name: {name!r} (use {'ASCII ' if IS_MAC else ''}letters, digits, . _ -; "
                    "it cannot start with . or -; at most 64 characters)"))
    return name


# ---- curl ----------------------------------------------------------------------
def curl(args, headers=None, timeout=30):
    """執行系統的 curl（走系統憑證庫，公司內部 CA 也能用），回傳 (stdout, stderr)。
    headers 會帶 token，所以寫成 curl 的設定檔、從 stdin 傳進去（-K -），不放在指令列：
    指令列的內容，同一台機器上的其他使用者用 ps 就看得到。"""
    cfg = ""
    for k, v in (headers or {}).items():
        line = f"{k}: {v}"
        if "\n" in line or "\r" in line:
            raise ValueError("header contains a line break")
        cfg += 'header = "' + line.replace("\\", "\\\\").replace('"', '\\"') + '"\n'
    r = subprocess.run(["curl", "-sS", "-m", str(timeout), "-K", "-"] + list(args),
                       input=cfg, capture_output=True, text=True)
    return r.stdout, r.stderr


# ---- 帳號 token：macOS 用 Keychain，Linux / WSL 用權限 600 的檔案 -----------------------
# （和 Claude Code 自己在 Linux 上存登入的方式相同；沒有桌面的伺服器也能用）
def _security(*args, input=None):
    return subprocess.run(["security", *args], capture_output=True, text=True, input=input)


def _token_path(service):
    if "/" in service or service.startswith("."):
        raise ValueError(f"bad name: {service}")
    return os.path.join(TOKEN_DIR, service)


def secret_get(service):
    if IS_MAC:
        r = _security("find-generic-password", "-s", service, "-w")
        return r.stdout.strip() if r.returncode == 0 else None
    try:
        return open(_token_path(service)).read().strip() or None
    except OSError:
        return None


def secret_set(service, value, account=None):
    if '"' in value or "\n" in value or "\\" in value:
        sys.exit("unexpected credential format; refusing to write")
    if IS_MAC:
        acct = account or os.environ.get("USER", "ai-usage")
        r = _security("-i", input=f'add-generic-password -U -s "{service}" -a "{acct}" -w "{value}"\n')
        if r.returncode != 0 or secret_get(service) != value:
            sys.exit(tr(f"寫入 Keychain 失敗：{service} {r.stderr.strip()}",
                        f"Could not write to the Keychain: {service} {r.stderr.strip()}"))
        return
    os.makedirs(TOKEN_DIR, mode=0o700, exist_ok=True)
    os.chmod(TOKEN_DIR, 0o700)
    path = _token_path(service)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value + "\n")
    os.replace(tmp, path)


def secret_delete(service):
    if IS_MAC:
        return _security("delete-generic-password", "-s", service).returncode == 0
    try:
        os.remove(_token_path(service))
        return True
    except OSError:
        return False


def secret_list(prefix):
    """名稱以 prefix 開頭的項目，回傳去掉 prefix 的名稱（排序）。"""
    if IS_MAC:
        out = _security("dump-keychain").stdout
        found = re.findall(r'"svce"<blob>="' + re.escape(prefix) + r'([^"]+)"', out)
    else:
        try:
            found = [f[len(prefix):] for f in os.listdir(TOKEN_DIR) if f.startswith(prefix) and not f.endswith(".tmp")]
        except OSError:
            found = []
    return sorted(set(found))


def claude_native_login():
    """Claude Code 原生登入 → (access token, 到期時間 epoch 秒)。沒有登入 = (None, None)；沒記到期時間 = None。
    macOS 在 Keychain，Linux / WSL 在 ~/.claude/.credentials.json。
    只讀不寫：這個 token 只有 Claude Code 自己會更新（更新時 refresh token 會換新，別的程式不該碰）。"""
    raw = None
    if IS_MAC:
        raw = secret_get("Claude Code-credentials")
    if not raw:
        try:
            raw = open(f"{CLAUDE_DIR}/.credentials.json").read()
        except OSError:
            return None, None
    try:
        login = json.loads(raw)["claudeAiOauth"]
        token, exp = login["accessToken"], login.get("expiresAt")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, None
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not exp > 0:
        return token, None                             # 看不懂就當成沒記：照常去查
    return token, exp / 1000 if exp > 1e11 else float(exp)     # Claude Code 記的是毫秒


def status_blocks(status):
    """用量查詢回報的狀態，代表這個帳號現在不能用嗎？
    Claude 的 allowed_warning 是「還能用，只是快到上限」：照數字評分，不排除。"""
    return bool(status) and not str(status).startswith("allowed")


# ---- 用量 log ------------------------------------------------------------------
# ~/.local/state/ai-usage/usage-YYYY-MM.jsonl，一行一筆：
# {"t": 時間, "tool": "claude", "account": 名稱, ["family": "gemini",] "h5": 已用%, "h5_reset": 時間,
#  "d7": 已用%, "d7_reset": 時間, "src": "cli" | "statusline" | "app"}
# 數字有變才寫；沒變時每 30 分鐘最多寫一筆，讓曲線連續。選單列 App 寫同一個檔、用同一把鎖。
LOG_HEARTBEAT = 1800


def log_usage(tool, account, h5, d7, src="cli", family=None):
    """h5 / d7：{"pct": 已用 %, "resetsAt": epoch} 或 None。失敗不影響主流程。"""
    if not h5 and not d7:
        return
    try:
        now = int(time.time())
        rec = {"t": now, "tool": tool, "account": account}
        if family:
            rec["family"] = family
        for k, w in (("h5", h5), ("d7", d7)):
            if w and w.get("pct") is not None:
                rec[k] = round(float(w["pct"]), 1)
                rec[k + "_reset"] = int(w["resetsAt"]) if w.get("resetsAt") else None
        rec["src"] = src
        key = "/".join(x for x in (tool, account, family) if x)
        # 只比已用 %：5 小時窗還沒開始時，回報的重置時間會一直往後推
        sig = [rec.get("h5"), rec.get("d7")]
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(f"{LOG_DIR}/.lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                last = json.load(open(f"{LOG_DIR}/last.json"))
            except (OSError, ValueError):
                last = {}
            prev = last.get(key) or {}
            if prev.get("sig") == sig and now - prev.get("t", 0) < LOG_HEARTBEAT:
                return
            with open(f"{LOG_DIR}/usage-{time.strftime('%Y-%m', time.localtime(now))}.jsonl", "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            last[key] = {"t": now, "sig": sig}
            tmp = f"{LOG_DIR}/last.json.tmp"
            json.dump(last, open(tmp, "w"))
            os.replace(tmp, f"{LOG_DIR}/last.json")
    except Exception:
        pass


def read_log(since=0):
    """since 之後的所有記錄（依時間排序）。"""
    out = []
    try:
        files = sorted(f for f in os.listdir(LOG_DIR) if f.startswith("usage-") and f.endswith(".jsonl"))
    except OSError:
        return out
    floor = time.strftime("%Y-%m", time.localtime(since)) if since else ""
    for fn in files:
        if fn[6:13] < floor:
            continue
        with open(f"{LOG_DIR}/{fn}") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("t", 0) >= since:
                    out.append(r)
    out.sort(key=lambda r: r["t"])
    return out


# ---- 帳號改名：設定檔、用量記錄、改名對照 ---------------------------------------------
# 各工具自己搬登入資料（token、目錄）和快取，這裡處理三個工具都一樣的部分。
RENAMED = f"{LOG_DIR}/renamed.json"      # {"claude": {舊名: 新名}}


class _log_lock:
    """用量記錄的鎖（log_usage、選單列 App 用同一把）。"""
    def __enter__(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        self.f = open(f"{LOG_DIR}/.lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *exc):
        self.f.close()


def write_json(path, data, **kw):
    """先寫暫存檔再換上去：不拿鎖的讀取端（狀態列、選單列 App）不會讀到寫一半的檔案。"""
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"      # 每個寫入者自己的暫存檔，同時寫也不會互踩
    try:
        with open(tmp, "w") as f:
            json.dump(data, f, ensure_ascii=False, **kw)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def load_config_file():
    """整份設定檔（沒有檔案 = {}）。壞掉就停下來，不要在看不懂的檔案上改名。
    改名會先呼叫一次確認讀得懂，才去動登入資料。"""
    try:
        full = json.load(open(CONFIG))
    except OSError:
        return {}
    except ValueError:
        full = None
    if not isinstance(full, dict):
        sys.exit(tr(f"{CONFIG} 不是合法的設定檔（JSON 格式有誤），什麼都沒改；修好後再執行一次",
                    f"{CONFIG} is not valid JSON; nothing was changed. Fix it and run this again"))
    return full


def rename_in_config(tool, old, new):
    """設定檔裡的 default / order / weights 換成新名稱；回傳有沒有改。"""
    full = load_config_file()
    c = full.get(tool) if isinstance(full.get(tool), dict) else {}
    before = json.dumps(c, sort_keys=True)
    if tool != "agy" and c.get("default", "personal") == old:
        c["default"] = new
    if isinstance(c.get("order"), list):
        c["order"] = [new if n == old else n for n in c["order"]]
    if isinstance(c.get("weights"), dict) and old in c["weights"]:
        c["weights"] = {(new if k == old else k): v for k, v in c["weights"].items()}
    if json.dumps(c, sort_keys=True) == before:
        return False
    full[tool] = c
    text = json.dumps(full, indent=2, ensure_ascii=False)
    # 維持手寫的樣子：只有純量的陣列和物件（order、weights）收回一行。
    # JSON 字串裡不會有真正的換行，所以這兩個樣式不會比對到字串內容。
    def one_line(gap):
        return lambda m: m.group(1) + gap + re.sub(r"\s*\n\s*", " ", m.group(2)) + gap + m.group(3)
    text = re.sub(r"(\[)\n\s*([^\[\]{}]*?)\n\s*(\])", one_line(""), text)
    text = re.sub(r"(\{)\n\s*([^\[\]{}]*?)\n\s*(\})", one_line(" "), text)
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w") as f:
        f.write(text + "\n")
    os.replace(tmp, CONFIG)
    return True


def rename_in_log(tool, old, new):
    """用量記錄裡這個帳號的舊資料改掛到新名稱（曲線才會接起來）；回傳改了幾筆。"""
    changed = 0
    with _log_lock():
        try:
            files = sorted(f for f in os.listdir(LOG_DIR) if f.startswith("usage-") and f.endswith(".jsonl"))
        except OSError:
            files = []
        for fn in files:
            path, out, n = f"{LOG_DIR}/{fn}", [], 0
            with open(path) as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        r = None
                    if isinstance(r, dict) and r.get("tool") == tool and r.get("account") == old:
                        r["account"] = new
                        line = json.dumps(r, ensure_ascii=False) + "\n"
                        n += 1
                    out.append(line)
            if n:
                tmp = path + ".tmp"
                with open(tmp, "w") as f:
                    f.writelines(out)
                os.replace(tmp, path)
                changed += n
        try:
            last = json.load(open(f"{LOG_DIR}/last.json"))
        except (OSError, ValueError):
            last = {}
        moved = {}
        for k in list(last):
            parts = k.split("/")
            if parts[0] == tool and len(parts) > 1 and parts[1] == old:
                parts[1] = new
                moved["/".join(parts)] = last.pop(k)
        if moved:
            last.update(moved)
            write_json(f"{LOG_DIR}/last.json", last)
    return changed


def note_rename(tool, old, new):
    """記下舊名 → 新名。改名前就開著的 Claude Code，環境變數 AI_USAGE_ACCOUNT 還是舊名，
    statusline 靠這份對照把用量記到新名稱下。new 為 None = 只清掉 old 的對照（有新帳號用了這個名字）。"""
    with _log_lock():
        try:
            m = json.load(open(RENAMED))
        except (OSError, ValueError):
            m = {}
        t = m.get(tool) if isinstance(m.get(tool), dict) else {}
        had = dict(t)
        if new is not None:
            t[old] = new
            t.pop(new, None)          # 新名稱現在是真的帳號，不再是誰的舊名
        else:
            t.pop(old, None)
        if t != had:
            m[tool] = t
            write_json(RENAMED, m)


def renamed(tool, name):
    """帳號現在的名稱（沒改過名就是原本的）。"""
    try:
        m = json.load(open(RENAMED)).get(tool) or {}
    except (OSError, ValueError, AttributeError):
        return name
    for _ in range(len(m)):
        if name not in m:
            break
        name = m[name]
    return name


def drop_overview():
    """ai-usage line 的快取裡還是舊名稱，刪掉讓它重查。"""
    try:
        os.remove(f"{CACHE_DIR}/overview.json")
    except OSError:
        pass


def rename_shared(tool, old, new):
    """設定檔 + 用量記錄 + 總覽快取；回傳給使用者看的說明。"""
    notes = []
    if rename_in_config(tool, old, new):
        notes.append(tr("設定檔", "config file"))
    try:
        n = rename_in_log(tool, old, new)
        if n:
            notes.append(tr(f"用量記錄 {n} 筆", f"{n} usage log records"))
    except OSError as e:          # 記錄只是輔助資料，改不了不擋改名
        print(tr(f"用量記錄沒改到（{e}），舊資料仍掛在 {old} 名下",
                 f"The usage log was not updated ({e}); old records stay under {old}"), file=sys.stderr)
    try:
        from . import tokens
        if tokens.rename(tool, old, new):
            notes.append(tr("token 記錄", "token log"))
    except Exception as e:        # 同上：token 記錄裡的名稱對照改不了，不擋改名
        print(tr(f"token 記錄沒改到（{e}），舊資料可能顯示成未知帳號",
                 f"The token log was not updated ({e}); old records may show as an unknown account"), file=sys.stderr)
    drop_overview()
    return notes


# ---- 評分 / 輸出 -----------------------------------------------------------------
def score(left5, h5, left7, h7, weight):
    """回傳 (分數, 說明)；分數 None = 不可用。left 為剩餘 %，h 為距重置小時。"""
    if left7 < MIN_7D_LEFT:
        return None, tr(f"週額度剩 {left7:.0f}%，{h7:.0f}h 後重置", f"weekly {left7:.0f}% left, resets in {h7:.0f}h")
    if left5 < MIN_5H_LEFT and h5 > 0.5:
        return None, tr(f"5h 剩 {left5:.0f}%，{h5:.1f}h 後重置", f"5h {left5:.0f}% left, resets in {h5:.1f}h")
    f5 = 1.0 if h5 <= 0.5 else min(1.0, left5 / FULL_5H)
    return weight * left7 / max(h7, 1) * f5, tr(
        f"×{weight:g}  週剩 {left7:.0f}%／{h7:.0f}h 後重置，5h 剩 {left5:.0f}%",
        f"×{weight:g}  weekly {left7:.0f}% left, resets in {h7:.0f}h; 5h {left5:.0f}% left")


def window_left(w, length_h, now):
    """{pct: 已用 %, resetsAt} → (剩餘 %, 距重置小時)。選單列 App 的 Score.windowLeft 是同一套規則，
    兩邊都用 tests/score_vectors.json 驗證。
    - 沒有這個窗口，或已過重置時間（窗口換新了）：全滿、整個窗口的長度
    - 有用量但沒有重置時間：照用量算，時間當成整個窗口的長度"""
    if not w or w.get("pct") is None:
        return 100.0, length_h
    if w.get("resetsAt") is None:
        return 100.0 - w["pct"], length_h
    if w["resetsAt"] <= now:
        return 100.0, length_h
    return 100.0 - w["pct"], (w["resetsAt"] - now) / 3600


def score_account(h5, d7, weight, now):
    """一個帳號的 (分數, 說明)：h5 / d7 是 {pct, resetsAt} 或 None。"""
    l5, t5 = window_left(h5, 5, now)
    l7, t7 = window_left(d7, 168, now)
    return score(l5, t5, l7, t7, weight)


def rank(rows):
    """rows: [(名稱, 分數, 說明)]。由高到低把說明印到 stderr，回傳最佳帳號；沒有可用的就結束（exit 1）。"""
    for n, sc, why in sorted(rows, key=lambda r: -(r[1] if r[1] is not None else -1)):
        print(f"  {'  ✗' if sc is None else f'{sc:5.2f}'}  {n:<18}{why}", file=sys.stderr)
    ok = [r for r in rows if r[1] is not None]
    if not ok:
        print(tr("沒有可用的帳號", "No usable account"), file=sys.stderr)
        sys.exit(1)
    return max(ok, key=lambda r: r[1])[0]


def width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def pad(text, w):
    """依顯示寬度補空白（中文字算 2 格）。"""
    return text + " " * max(0, w - width(text))


def bar(pct, w=10):
    n = max(0, min(w, round(pct / 100 * w)))
    return "█" * n + "·" * (w - n)
