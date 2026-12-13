"""claude-usage / codex-usage / agy-account 共用：設定檔、評分、表格輸出。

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
import json, os, unicodedata

CONFIG = os.path.expanduser(os.environ.get("AI_USAGE_CONFIG", "~/.config/ai-usage/config.json"))
CACHE_DIR = os.path.expanduser("~/.cache/ai-usage")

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
    import sys
    for n, sc, why in sorted(rows, key=lambda r: -(r[1] if r[1] is not None else -1)):
        print(f"  {'  ✗' if sc is None else f'{sc:5.2f}'}  {n:<18}{why}", file=sys.stderr)
    ok = [r for r in rows if r[1] is not None]
    if not ok:
        print("沒有可用的帳號", file=sys.stderr)
        sys.exit(1)
    print(max(ok, key=lambda r: r[1])[0])


def pad(text, width):
    """依顯示寬度補空白（中文字算 2 格）。"""
    disp = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
    return text + " " * max(0, width - disp)


def bar(pct, width=10):
    n = max(0, min(width, round(pct / 100 * width)))
    return "█" * n + "·" * (width - n)
