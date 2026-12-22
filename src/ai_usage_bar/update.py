"""檢查有沒有新版，並問要不要現在更新。

看的是 GitHub 最新 Release 的版本號（releases/latest 轉址到哪個 tag），請求裡不帶任何資料。
一天最多查一次，結果存在 ~/.cache/ai-usage/update.json，選單列 App 共用同一份。
看表格的指令（ai-usage、ai-usage watch、claude-usage、codex-usage、agy-usage）有新版時會在最後多印一行；
給程式讀的輸出（--json、--pick、line、statusline）不查也不印。`ai-usage version` 隨時可以手動查。

真人在終端機前時（can_ask）會直接問「現在更新嗎？[Y/n]」：表格印完後（watch 除外）、ai-usage version、
以及用 claude-as、ai-auto 這些指令開工具之前。同一版一天只問一次。回答 Y 就執行畫面上那行更新指令。

關掉自動檢查：環境變數 AI_USAGE_NO_UPDATE_CHECK=1，或設定檔最上層加 "update_check": false。
"""
import json, os, re, shlex, subprocess, sys, time

from . import __version__
from .common import CACHE_DIR, CONFIG, HOME, SELF, tr, write_json

REPO = "bjo4/ai-usage-bar"
RELEASES = f"https://github.com/{REPO}/releases"
CACHE = f"{CACHE_DIR}/update.json"
ASKED = f"{CACHE_DIR}/update-asked.json"     # 上次問的是哪一版、哪一天（update.json 會被 App 整份改寫，所以分開放）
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


def _read(path):
    try:
        d = json.load(open(path))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _cached():
    """(上次查到的版本號或 None, 是不是一天內查的)"""
    c = _read(CACHE)
    try:
        fresh = 0 <= time.time() - float(c.get("checked", 0)) < TTL
    except (TypeError, ValueError):
        fresh = False
    return c.get("latest") if isinstance(c.get("latest"), str) else None, fresh


def latest(force=False, timeout=3):
    """最新版本號（可能是快取的）。force=True 一定重查，查不到回 None；
    否則一天查一次，查失敗就沿用上次查到的。"""
    now = time.time()
    old, fresh = _cached()
    if fresh and not force:
        return old
    v = fetch_latest(5 if force else timeout)
    if v:
        _save(now, v)
        return v
    if force:
        return None
    _save(now - TTL + RETRY, old)       # 連不上時不要每次執行都卡在這裡
    return old


def _newer(v):
    """v 比目前版本新 → v；否則（或不知道自己的版本）→ None。"""
    cur = parse(__version__)
    return v if v and any(cur) and parse(v) > cur else None


def available():
    """比目前版本新的版本號；沒有、查不到、或不知道自己的版本 → None。"""
    return _newer(latest()) if any(parse(__version__)) else None


def upgrade_command():
    """依安裝方式給更新指令（一行 shell，照著執行就會更新）；看不出是怎麼裝的 → None。"""
    here = os.path.realpath(__file__)
    root = os.path.dirname(os.path.dirname(os.path.dirname(here)))      # src/ai_usage_bar/ 的上兩層

    def short(p):
        s = "~" + p[len(HOME):] if p.startswith(HOME + "/") else p
        return s if re.fullmatch(r"[\w@%+=:,./~-]+", s) else shlex.quote(p)

    if os.path.isdir(os.path.join(root, ".git")):
        return f"git -C {short(root)} pull --ff-only"
    if "/Cellar/" in here:                      # 先 update：brew 自己一天才更新一次清單，會以為沒有新版
        return "brew update && brew upgrade ai-usage-bar"
    if "/uv/tools/" in here:
        return "uv tool upgrade ai-usage-bar"
    if "/pipx/" in here:
        return "pipx upgrade ai-usage-bar"
    if os.path.isfile(os.path.join(root, "install.sh")):
        app = os.path.isdir(f"{HOME}/Applications/AI Usage.app")        # 沒裝 App 的，更新時不要多裝
        return f"curl -fsSL https://raw.githubusercontent.com/{REPO}/main/install.sh | zsh" + ("" if app else " -s -- --no-app")
    if "-packages" + os.sep in here:                                    # site-packages / dist-packages
        return f"{short(sys.executable)} -m pip install --upgrade ai-usage-bar"
    return None


def how_to_upgrade():
    return upgrade_command() or tr(f"到 {RELEASES}/latest 下載", f"download it from {RELEASES}/latest")


def pending():
    """自動檢查：有新版就回傳版本號；沒有新版、關掉了、查不到 → None。任何錯誤都不影響主流程。"""
    try:
        return available() if enabled() else None
    except Exception:
        return None


def _line(v):
    return tr(f"有新版 {v}（目前 {__version__}）　升級：{how_to_upgrade()}",
              f"Version {v} is available (you have {__version__}). Upgrade: {how_to_upgrade()}")


def notice():
    """有新版時的一行提示，否則 None。"""
    v = pending()
    return _line(v) if v else None


# ---- 問要不要更新 ----------------------------------------------------------------
def can_ask():
    """有沒有真人在終端機前：輸入輸出都是終端機、不在背景執行、不是 CI。"""
    if os.environ.get("CI"):
        return False
    try:
        if not all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)):
            return False
    except (AttributeError, ValueError):        # 被關掉了
        return False
    try:
        return os.tcgetpgrp(sys.stdin.fileno()) == os.getpgrp()
    except OSError:
        return True


def _asked_today(v):
    a = _read(ASKED)
    return a.get("version") == v and a.get("day") == time.strftime("%Y-%m-%d")


def _note_asked(v):
    try:
        write_json(ASKED, {"version": v, "day": time.strftime("%Y-%m-%d")})
    except OSError:
        pass


def _installed():
    """現在裝著的版本：執行同一個目錄裡的 ai-usage 問（這個行程載入的是舊版，不能問自己）。問不到 → None。"""
    exe = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "ai-usage")
    try:
        r = subprocess.run([exe if os.path.isfile(exe) else "ai-usage", "--version"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.match(r"ai-usage (\d\S*)", r.stdout)
    return m.group(1) if m else None


def _upgrade(v, cmd):
    """執行更新指令，再看版本是不是真的變了。"""
    rc = subprocess.run(["/bin/sh", "-c", cmd]).returncode
    now = _installed()
    if now and parse(now) >= parse(v):
        msg = tr(f"✓ 已更新到 {now}", f"✓ Updated to {now}")
    elif not now:
        msg = tr(f"更新指令結束了（結束碼 {rc}），但 ai-usage --version 沒有回應，無法確認有沒有更新。可以自己執行：{cmd}",
                 f"The update command ended (exit status {rc}), but ai-usage --version does not answer, so it is not "
                 f"certain that the update worked. To try it yourself: {cmd}")
    elif rc:
        msg = tr(f"更新沒有成功（結束碼 {rc}），目前還是 {now}。可以自己執行：{cmd}",
                 f"The update failed (exit status {rc}); you still have {now}. To try it yourself: {cmd}")
    else:
        msg = tr(f"更新指令跑完了，但版本還是 {now}（新版可能還沒送到這個安裝管道）。晚點可以再執行：{cmd}",
                 f"The update command finished, but the version is still {now} (the new one may not have reached this "
                 f"install channel yet). Try again later: {cmd}")
    print("\n" + msg, file=sys.stderr)


def _ask(v, cmd):
    """「現在更新嗎？[Y/n]」：Enter 或 y → 更新，回傳 True；其他回答 → False。Ctrl-C → 整個指令結束。"""
    sys.stdout.flush()
    print(tr("  現在更新嗎？[Y/n] ", "  Update now? [Y/n] "), end="", file=sys.stderr, flush=True)
    try:
        answer = sys.stdin.readline()
        _note_asked(v)
        if not answer:                          # Ctrl-D
            print(file=sys.stderr)
        if answer.strip().lower() not in ("", "y", "yes") or not answer:
            return False
        _upgrade(v, cmd)
        return True
    except KeyboardInterrupt:
        print(file=sys.stderr)
        sys.exit(130)


def _offer(v, paint=str):
    """今天還沒問過這一版、也問得到人 → 問要不要更新，回傳有沒有執行更新。不能問 → None。"""
    cmd = upgrade_command()
    if not cmd or not can_ask() or _asked_today(v):
        return None
    print(paint(tr(f"↑ 有新版 {v}（目前 {__version__}）", f"↑ Version {v} is available (you have {__version__})")) + "\n"
          + tr(f"  更新指令：{cmd}", f"  Update command: {cmd}"), file=sys.stderr)
    return _ask(v, cmd)


def show(v=None, paint=str):
    """表格印完後呼叫（要放在最後：更新會換掉程式檔）。有新版 → 問要不要更新，不能問就在 stderr 多印一行。
    v：已經查好的 pending()。"""
    v = v or pending()
    if v:
        sys.stdout.flush()      # 輸出被導到檔案或 pipe 時，提示才會排在表格後面
        print(file=sys.stderr)
        if _offer(v, paint) is None:
            print(paint("↑ " + _line(v)), file=sys.stderr)


def _check_later():
    """在背景查一次最新版（結果留給下一次用），不等它。"""
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in (src, os.environ.get("PYTHONPATH")) if p))
    subprocess.Popen([sys.executable, "-m", "ai_usage_bar.update"], env=env, cwd=HOME, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def before_launch():
    """開工具之前呼叫：有新版就問。只看上次查到的結果，不讓人等網路；太舊就在背景查，下次開的時候就知道。
    更新之後用新版重跑同一個指令：程式檔已經換掉（Homebrew 會刪掉舊版），接著跑會新舊混在一起。"""
    try:
        if not can_ask() or not enabled():
            return
        v, fresh = _cached()
        if not fresh:
            _check_later()
        v = _newer(v)
    except Exception:
        return
    if v and _offer(v):
        sys.stdout.flush()
        sys.stderr.flush()
        try:
            os.execv(sys.argv[0], sys.argv)
        except OSError:                         # 換不過去：用已經載入的版本繼續
            pass


def report():
    """ai-usage version：目前版本，當場查一次最新版。"""
    cur = parse(__version__)
    print(f"{SELF} {__version__ if any(cur) else tr('（版本不明）', '(unknown version)')}")
    v = latest(force=True)
    if not v:
        print(tr(f"查不到最新版本（連不上 GitHub）。可以到 {RELEASES} 看",
                 f"Could not find the latest version (GitHub is unreachable). See {RELEASES}"), file=sys.stderr)
        return 1
    if not any(cur):
        print(tr(f"最新版本 {v}：{RELEASES}/latest", f"Latest version {v}: {RELEASES}/latest"))
    elif parse(v) > cur:
        print(tr(f"有新版 {v}\n升級：{how_to_upgrade()}", f"Version {v} is available\nUpgrade: {how_to_upgrade()}"))
        if upgrade_command() and can_ask():     # 自己來查的：今天問過、關掉自動檢查都照問
            _ask(v, upgrade_command())
    elif parse(v) == cur:
        print(tr("已是最新版", "You are up to date"))
    else:
        print(tr(f"已是最新版（最新發佈的是 {v}）", f"You are up to date (the latest release is {v})"))
    return 0


if __name__ == "__main__":     # python -m ai_usage_bar.update：_check_later() 啟動的背景檢查
    latest()
