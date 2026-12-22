"""等同 API 價格：公開定價表（美元 / 每百萬 tokens），以及「這些用量照 API 計費要多少錢」的計算。

訂閱方案不會被收這筆錢；這只是把用量換算成同一個單位，方便比較不同模型、不同工具用了多少。
價格取自 platform.claude.com/docs/en/about-claude/pricing、developers.openai.com/api/docs/pricing 與
ai.google.dev/gemini-api/docs/pricing（Gemini：Antigravity 用的模型，2026-12-18 查的）。
Anthropic 的部分 2026-12-22 重新核對過（加入 Opus 5.6、Sonnet 5.6，其餘沒有變）。
表裡沒有的模型（新出的）不估價；可以在設定檔最上層的 "prices" 自己補，見 table()。
"""
import json, re

from .common import CONFIG

AS_OF = "2026-12-17"                    # 這份價格表是哪一天查的
KINDS = ("in", "cw", "cw1h", "cr", "out")
US_ONLY = 1.1                           # inference_geo = us：每一種 token 都乘 1.1
WEB_SEARCH = 0.01                       # 每次網頁搜尋（$10 / 1000 次）


def _claude(inp, cr, out, fast=None, long=None):
    """快取寫入：5 分鐘 = 輸入價 × 1.25，1 小時 = 輸入價 × 2。fast = 快速模式的倍數。"""
    p = {"in": inp, "cw": inp * 1.25, "cw1h": inp * 2, "cr": cr, "out": out, "ws": WEB_SEARCH}
    if fast:
        p["fast"] = fast
    if long:
        over, (linp, lcr, lout) = long
        p["over"], p["long"] = over, {"in": linp, "cw": linp * 1.25, "cw1h": linp * 2, "cr": lcr, "out": lout}
    return p


def _openai(inp, cr, out, write=True, long=True):
    """快取寫入：30 分鐘 = 輸入價 × 1.25，12 小時 = 輸入價 × 2.5（沒有列寫入價的舊模型照輸入價算）。
    輸入超過 272,000 tokens 的請求：輸入類 × 2、輸出 × 1.5。"""
    p = {"in": inp, "cw": inp * (1.25 if write else 1), "cw1h": inp * (2.5 if write else 1), "cr": cr, "out": out}
    if long:
        p["over"] = 272_000
        p["long"] = {k: v * (1.5 if k == "out" else 2) for k, v in p.items() if k in KINDS}
    return p


def _gemini(inp, cr, out, long=None, then=None):
    """Gemini 沒有另外的快取寫入價（照輸入價算）。long = 提示超過幾個 tokens 改用哪組價格；
    then = (生效日, (輸入, 快取, 輸出))：已經公告、那一天起改用的價格。"""
    def row(i, c, o):
        return {"in": i, "cw": i, "cw1h": i, "cr": c, "out": o}
    p = row(inp, cr, out)
    if long:
        p["over"], p["long"] = long[0], row(*long[1])
    if then:
        p["then"] = (then[0], row(*then[1]))
    return p


BUILT_IN = {
    # ---- Anthropic：輸入、快取讀取、輸出 ----
    "claude-fable-5-2": _claude(8, 0.20, 40, fast=2),
    "claude-mythos-5-2": _claude(8, 0.20, 40, fast=2),
    "claude-fable-5-1": _claude(10, 0.25, 50),
    "claude-mythos-5-1": _claude(10, 0.25, 50),
    "claude-fable-5": _claude(10, 1, 50),
    "claude-mythos-5": _claude(10, 1, 50),
    "claude-opus-5-6": _claude(4, 0.20, 20, fast=2),
    "claude-opus-5-5": _claude(4, 0.20, 20, fast=2),
    "claude-opus-5": _claude(5, 0.50, 25, fast=2),
    "claude-opus-4-8": _claude(5, 0.50, 25),
    "claude-opus-4-7": _claude(5, 0.50, 25),
    "claude-opus-4-6": _claude(5, 0.50, 25),
    "claude-opus-4-5": _claude(5, 0.50, 25),
    "claude-opus-4-1": _claude(15, 1.50, 75),
    "claude-opus-4": _claude(15, 1.50, 75),
    "claude-sonnet-5-6": _claude(2, 0.10, 10),
    "claude-sonnet-5-5": _claude(2, 0.10, 10),
    "claude-sonnet-5": _claude(2, 0.20, 10),
    "claude-sonnet-4-6": _claude(3, 0.30, 15),
    "claude-sonnet-4-5": _claude(3, 0.30, 15),
    "claude-sonnet-4": _claude(3, 0.30, 15),
    "claude-haiku-5-5": _claude(0.10, 0.01, 0.50, long=(100_000, (0.50, 0.05, 2.50))),   # 提示超過 10 萬 tokens 另一個價
    "claude-haiku-4-5": _claude(1, 0.10, 5),
    # ---- OpenAI：輸入、快取輸入、輸出 ----
    "gpt-6.3-astra": _openai(8, 0.40, 40),
    "gpt-6.2-astra": _openai(8, 0.40, 40),
    "gpt-6-astra": _openai(10, 1, 50),
    "gpt-6.2-sol": _openai(2, 0.10, 10),
    "gpt-6.1-sol": _openai(2, 0.10, 10),
    "gpt-6-sol": _openai(2, 0.20, 10),
    "gpt-6.1-terra": _openai(1, 0.05, 5),
    "gpt-6-luna": _openai(0.10, 0.01, 0.50),
    "gpt-5.6-sol": _openai(5, 0.50, 30),
    "gpt-5.6-terra": _openai(2, 0.20, 12),
    "gpt-5.6-luna": _openai(0.20, 0.02, 1.20),
    "gpt-5.5": _openai(5, 0.50, 30, write=False),
    "gpt-5.4": _openai(2.50, 0.25, 15, write=False),
    "gpt-5.4-mini": _openai(0.75, 0.075, 4.50, write=False, long=False),
    "gpt-5.4-nano": _openai(0.20, 0.02, 1.25, write=False, long=False),
    "gpt-5.3-codex": _openai(1.75, 0.175, 14, write=False, long=False),
    "gpt-5.2": _openai(1.75, 0.175, 14, write=False, long=False),
    "gpt-5.1": _openai(1.25, 0.125, 10, write=False, long=False),
    # ---- Google：輸入、快取輸入、輸出（含思考）----
    "gemini-4-carbon": _gemini(4, 0.20, 20),
    "gemini-4-neon": _gemini(3, 0.15, 15),
    "gemini-4-hydrogen": _gemini(1.50, 0.075, 7.50),
    "gemini-3.8-flash": _gemini(0.75, 0.075, 3.75, then=("2027-01-01", (1.50, 0.15, 7.50))),
    "gemini-3.6-flash": _gemini(0.75, 0.075, 3.75, then=("2027-01-01", (1.50, 0.15, 7.50))),
    "gemini-3.5-flash-lite": _gemini(0.30, 0.03, 2.50),
    "gemini-3.1-pro-preview": _gemini(2, 0.20, 12, long=(200_000, (4, 0.40, 18))),
    "gemini-3.1-flash-lite": _gemini(0.25, 0.025, 1.50),
    "gemini-3-flash-preview": _gemini(0.50, 0.05, 3),
    "gemini-2.5-flash-lite": _gemini(0.10, 0.01, 0.40),
}
EFFORT = re.compile(r"-(?:minimal|low|medium|high|xhigh|max|thinking)$")


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < float("inf")


def table():
    """內建價格 + 設定檔最上層的 "prices"（自己補新模型，或蓋掉內建的）：
      "prices": {"模型 ID": {"in": 8, "out": 40, "cache_read": 0.4, "cache_write": 10, "cache_write_1h": 20}}
    單位都是美元 / 每百萬 tokens。in、out 必填；cache_read、cache_write 沒寫就照 in 算，
    cache_write_1h 沒寫就照 cache_write 算。"""
    t = dict(BUILT_IN)
    try:
        extra = json.load(open(CONFIG)).get("prices")
    except (OSError, ValueError, AttributeError):
        extra = None
    for model, p in (extra.items() if isinstance(extra, dict) else ()):
        if not isinstance(p, dict) or not _num(p.get("in")) or not _num(p.get("out")):
            t.pop(model, None)                         # 寫壞了：寧可不估價，也不要用錯的價格
            continue
        cw = p["cache_write"] if _num(p.get("cache_write")) else p["in"]
        t[model] = {"in": p["in"], "out": p["out"], "cw": cw,
                    "cw1h": p["cache_write_1h"] if _num(p.get("cache_write_1h")) else cw,
                    "cr": p["cache_read"] if _num(p.get("cache_read")) else p["in"]}
    return t


def find(model, t=None):
    """這個模型的價格，沒有就 None。帶日期的 ID（claude-sonnet-4-5-20250929、…@20251101）用該模型的價格；
    其他名字像但不一樣的（新版本、變體）不猜。"""
    if not isinstance(model, str) or not model:
        return None
    t = BUILT_IN if t is None else t
    return t.get(model) or t.get(re.sub(r"[-@]\d{8}$", "", model))


def base(model, t=None):
    """Antigravity 把思考強度接在模型 ID 後面（claude-sonnet-5-5-high、claude-opus-4-6-thinking），價格不分強度。
    整個名稱沒有價格、拿掉強度之後有 → 回傳拿掉之後的名稱；其他一律原樣回傳（不猜）。"""
    t = BUILT_IN if t is None else t
    if not isinstance(model, str) or find(model, t):
        return model
    short = EFFORT.sub("", model)
    return short if short != model and find(short, t) else model


def long_over(model, t=None):
    """提示超過多少 tokens 改用長上下文價格；這個模型沒有這種分級就 None。"""
    p = find(model, t)
    return p.get("over") if p else None


def cost(model, variant, c, t=None, day=None):
    """c：{"in", "cw", "cw1h", "cr", "out", "ws"} 的 token 數（ws = 網頁搜尋次數）→ 美元；沒有這個模型的價格 → None。
    variant：記錄時判斷出來的計價條件，用 + 連接："fast"（快速模式）、"us"（限美國推論）、"long"（長提示）。
    day：用量是哪一天的（YYYY-MM-DD）；有公告調價日的模型，那一天起用新價。"""
    p = find(model, table() if t is None else t)
    if p is None:
        return None
    if day and p.get("then") and day >= p["then"][0]:
        p = p["then"][1]
    v = set(variant.split("+")) if variant else ()
    row = p["long"] if "long" in v and p.get("long") else p
    mult = (p.get("fast", 1) if "fast" in v else 1) * (US_ONLY if "us" in v else 1)
    return sum((c.get(k) or 0) * row[k] for k in KINDS) / 1e6 * mult + (c.get("ws") or 0) * p.get("ws", 0)
