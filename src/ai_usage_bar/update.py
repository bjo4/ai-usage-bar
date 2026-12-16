"""檢查有沒有新版。

看的是 GitHub 最新 Release 的版本號（releases/latest 轉址到哪個 tag），請求裡不帶任何資料。
一天最多查一次，結果存在 ~/.cache/ai-usage/update.json，選單列 App 共用同一份。
看表格的指令（ai-usage、ai-usage watch、claude-usage、codex-usage、agy-usage）有新版時會在最後多印一行；
給程式讀的輸出（--json、--pick、line、statusline）不查也不印。`ai-usage version` 隨時可以手動查。

關掉自動檢查：環境變數 AI_USAGE_NO_UPDATE_CHECK=1，或設定檔最上層加 "update_check": false。
"""
import json, os, re, shlex, subprocess, sys, time

from . import __version__
from .common import CACHE_DIR, CONFIG, HOME, tr

REPO = "bjo4/ai-usage-bar"
RELEASES = f"https://github.com/{REPO}/releases"
CACHE = f"{CACHE_DIR}/update.json"
TTL = 86400          # 查到之後一天內不再查
RETRY = 3600         # 查失敗：一小時後再試


def parse(v):
    """"v1.4.0" → (1, 4, 0)；看不懂 → ()。"""
    m = re.match(r"v?(\d+(?:\.\d+)*)", (v or "").strip())
    if not m:
        return ()
    t = [int(x) for x in m.group(1).split(".")]
    while len(t) > 1 and t[-1] == 0:      # 1.4 和 1.4.0 是同一版
        t.pop()
    return tuple(t)


def enabled():
    if os.environ.get("AI_USAGE_NO_UPDATE_CHECK"):
        return False
    try:
        return json.load(open(CONFIG)).get("update_check", True) is not False
    except (OSError, ValueError, AttributeError):
        return True


def fetch_latest(timeout=5):
    """問 GitHub 最新 Release 的版本號（不含 v）；查不到 → None。"""
    try:
        r = subprocess.run(["curl", "-sI", "-m", str(timeout), "-o", "/dev/null", "-w", "%{redirect_url}",
                            f"{RELEASES}/latest"], capture_output=True, text=True, timeout=timeout + 2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"/releases/tag/v?(\d+(?:\.\d+)*)\s*$", r.stdout)
    return m.group(1) if m else None


def _save(checked, latest):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = CACHE + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"checked": int(checked), "latest": latest}, f)
        os.replace(tmp, CACHE)
    except OSError:
        pass


def latest(force=False, timeout=3):
    """最新版本號（可能是快取的）。force=True 一定重查，查不到回 None；
    否則一天查一次，查失敗就沿用上次查到的。"""
    try:
        c = json.load(open(CACHE))
        c = c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        c = {}
    now = time.time()
    old = c.get("latest") if isinstance(c.get("latest"), str) else None
    if not force:
        try:
            if 0 <= now - float(c.get("checked", 0)) < TTL:
                return old
        except (TypeError, ValueError):
            pass
    v = fetch_latest(5 if force else timeout)
    if v:
        _save(now, v)
        return v
    if force:
        return None
    _save(now - TTL + RETRY, old)       # 連不上時不要每次執行都卡在這裡
    return old


def available(force=False):
    """比目前版本新的版本號；沒有、查不到、或不知道自己的版本 → None。"""
    cur = parse(__version__)
    if not any(cur):
        return None
    v = latest(force)
    return v if v and parse(v) > cur else None


def how_to_upgrade():
    """依安裝方式給升級指令。"""
    here = os.path.realpath(__file__)
    root = os.path.dirname(os.path.dirname(os.path.dirname(here)))      # src/ai_usage_bar/ 的上兩層

    def short(p):
        s = "~" + p[len(HOME):] if p.startswith(HOME + "/") else p
        return s if re.fullmatch(r"[\w@%+=:,./~-]+", s) else shlex.quote(p)

    if os.path.isdir(os.path.join(root, ".git")):
        return f"git -C {short(root)} pull"
    if "/Cellar/" in here:
        return "brew upgrade ai-usage-bar"
    if "/uv/tools/" in here:
        return "uv tool upgrade ai-usage-bar"
    if "/pipx/" in here:
        return "pipx upgrade ai-usage-bar"
    if os.path.isfile(os.path.join(root, "install.sh")):
        return f"curl -fsSL https://raw.githubusercontent.com/{REPO}/main/install.sh | zsh"
    if "-packages" + os.sep in here:                                    # site-packages / dist-packages
        return f"{short(sys.executable)} -m pip install --upgrade ai-usage-bar"
    return tr(f"到 {RELEASES}/latest 下載", f"download it from {RELEASES}/latest")


def notice():
    """有新版時的一行提示；沒有新版、關掉了、查不到 → None。任何錯誤都不影響主流程。"""
    try:
        if not enabled():
            return None
        v = available()
        if not v:
            return None
        return tr(f"有新版 {v}（目前 {__version__}）　升級：{how_to_upgrade()}",
                  f"Version {v} is available (you have {__version__}). Upgrade: {how_to_upgrade()}")
    except Exception:
        return None


def show():
    """表格印完後呼叫：有新版就在 stderr 多印一行。"""
    n = notice()
    if n:
        sys.stdout.flush()      # 輸出被導到檔案或 pipe 時，提示才會排在表格後面
        print("\n↑ " + n, file=sys.stderr)


def report():
    """ai-usage version：目前版本，當場查一次最新版。"""
    cur = parse(__version__)
    print(f"ai-usage {__version__ if any(cur) else tr('（版本不明）', '(unknown version)')}")
    v = latest(force=True)
    if not v:
        print(tr(f"查不到最新版本（連不上 GitHub）。可以到 {RELEASES} 看",
                 f"Could not find the latest version (GitHub is unreachable). See {RELEASES}"), file=sys.stderr)
        return 1
    if not any(cur):
        print(tr(f"最新版本 {v}：{RELEASES}/latest", f"Latest version {v}: {RELEASES}/latest"))
    elif parse(v) > cur:
        print(tr(f"有新版 {v}\n升級：{how_to_upgrade()}", f"Version {v} is available\nUpgrade: {how_to_upgrade()}"))
    elif parse(v) == cur:
        print(tr("已是最新版", "You are up to date"))
    else:
        print(tr(f"已是最新版（最新發佈的是 {v}）", f"You are up to date (the latest release is {v})"))
    return 0
