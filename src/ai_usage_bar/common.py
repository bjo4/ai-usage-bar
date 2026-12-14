"""共用：設定檔、帳號 token 存放、評分、用量 log、表格輸出。

設定檔：~/.config/ai-usage/config.json（選單列 App 也讀同一份）
{
  "claude": {"default": "personal", "order": ["personal", "work"], "weights": {"work": 5}},
  "codex":  {"default": "personal", "order": [], "weights": {}},
  "agy":    {"order": [], "weights": {}}
}
- default：原生登入（~/.claude 或 ~/.codex）在這套工具裡的名稱
- order：*-alt 輪替與列表的順序（沒列到的帳號排在後面）
- weights：方案額度倍數，給 *-auto 比較不同方案用（沒列到的 = 1）
"""
import fcntl, json, os, re, subprocess, sys, time, unicodedata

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


def config(tool):
    try:
        c = json.load(open(CONFIG)).get(tool) or {}
    except (OSError, ValueError):
        c = {}
    c.setdefault("default", "personal")
    c.setdefault("order", [])
    c.setdefault("weights", {})
    return c


def ordered(names, order):
    """依設定的順序排列，沒列到的照原順序放後面。"""
    return [n for n in order if n in names] + [n for n in names if n not in order]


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
            sys.exit(f"寫入 Keychain 失敗：{service} {r.stderr.strip()}")
        return
    os.makedirs(TOKEN_DIR, mode=0o700, exist_ok=True)
    os.chmod(TOKEN_DIR, 0o700)
    path = _token_path(service)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value + "\n")
    os.replace(tmp, path)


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


def claude_native_token():
    """Claude Code 原生登入的 access token：macOS 在 Keychain，Linux / WSL 在 ~/.claude/.credentials.json。"""
    raw = None
    if IS_MAC:
        raw = secret_get("Claude Code-credentials")
    if not raw:
        try:
            raw = open(f"{CLAUDE_DIR}/.credentials.json").read()
        except OSError:
            return None
    try:
        return json.loads(raw)["claudeAiOauth"]["accessToken"]
    except (ValueError, KeyError, TypeError):
        return None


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


# ---- 評分 / 輸出 -----------------------------------------------------------------
def score(left5, h5, left7, h7, weight):
    """回傳 (分數, 說明)；分數 None = 不可用。left 為剩餘 %，h 為距重置小時。"""
    if left7 < MIN_7D_LEFT:
        return None, f"週額度剩 {left7:.0f}%，{h7:.0f}h 後重置"
    if left5 < MIN_5H_LEFT and h5 > 0.5:
        return None, f"5h 剩 {left5:.0f}%，{h5:.1f}h 後重置"
    f5 = 1.0 if h5 <= 0.5 else min(1.0, left5 / FULL_5H)
    return weight * left7 / max(h7, 1) * f5, f"×{weight:g}  週剩 {left7:.0f}%／{h7:.0f}h 後重置，5h 剩 {left5:.0f}%"


def window_left(w, length_h, now):
    """{pct: 已用 %, resetsAt} → (剩餘 %, 距重置小時)；沒開窗或已重置 = 全滿。"""
    if not w or w.get("resetsAt") is None or w["resetsAt"] <= now:
        return 100.0, length_h
    return 100.0 - w["pct"], (w["resetsAt"] - now) / 3600


def print_pick(rows):
    """rows: [(名稱, 分數, 說明)]；說明印到 stderr，最佳帳號印到 stdout。"""
    for n, sc, why in sorted(rows, key=lambda r: -(r[1] if r[1] is not None else -1)):
        print(f"  {'  ✗' if sc is None else f'{sc:5.2f}'}  {n:<18}{why}", file=sys.stderr)
    ok = [r for r in rows if r[1] is not None]
    if not ok:
        print("沒有可用的帳號", file=sys.stderr)
        sys.exit(1)
    print(max(ok, key=lambda r: r[1])[0])


def width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def pad(text, w):
    """依顯示寬度補空白（中文字算 2 格）。"""
    return text + " " * max(0, w - width(text))


def bar(pct, w=10):
    n = max(0, min(w, round(pct / 100 * w)))
    return "█" * n + "·" * (w - n)
