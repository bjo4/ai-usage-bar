"""Antigravity（agy）的 token 用量（試驗性）：讀 agy 存在本機的對話檔，只讀其中的用量數字。

這個格式沒有文件，是從資料看出來的（agy 1.6）；agy 改版就可能讀不到。讀不懂的一律跳過，不猜。

~/.gemini/antigravity-cli/conversations/<對話 ID>.db 是 SQLite。gen_metadata 表每列是一次模型請求，data 欄是 protobuf：
  1       這次請求（下面幾項都在它裡面）
  1.4     用量：.2 沒有快取到的輸入 tokens、.3 輸出（含思考）、.5 快取讀取（不算在 .2 裡）
  1.19    模型名稱（gemini-4-neon、claude-sonnet-5-5-high…）
  1.20    很多組 {1: 名稱, 2: 值}，其中 request_id 是這次請求的 ID、last_step_index 是送出請求時對話走到第幾步
steps 表的 metadata 欄（protobuf）1.1 是那一步的時間（epoch 秒）。
重試過的請求在 1.17 多幾筆失敗的嘗試，失敗的沒有 token 數，1.4 就是有回應那一次的數字，所以只看 1.4。
同一則訊息的其他欄位是對話內容：整段跳過，不解開、不存。agy 不回報快取寫入，所以沒有那一項。

檔案用不上鎖的唯讀方式開（immutable=1）：agy 不會因為這裡在讀而被卡住。代價是可能讀到寫到一半的檔，所以旁邊有
-journal / -wal（正在寫）就先不讀，讀完再確認檔案沒被動過，否則這次讀到的不算、下次再讀。

帳號：對話檔沒有寫是誰。agy 每次執行會在 log/cli-<年月日_時分秒>.log 寫下登入的 email，所以「某個時間是哪個帳號」
= 那之前最後一次執行時登入的帳號（agy 同一時間只有一個登入）。agy 只留最近一段時間的 log，更早的用量認不出帳號。
這裡只留 email 的雜湊（who()），不存 email。
"""
import json, os, re, time
from hashlib import blake2b

from .common import HOME

BASE = f"{HOME}/.gemini/antigravity-cli"
CONVERSATIONS, LOGS = f"{BASE}/conversations", f"{BASE}/log"
ACCOUNTS = f"{HOME}/.gemini/agy-accounts"      # agy-account 與選單列 App 記下的 <名稱>.json：{"email": …, …}
REDO = 20            # 接著讀的時候，最後這幾列重看一次：請求送出時可能就寫了一列，回應到了才有數字
MOST = 10 ** 9       # 一次請求不會有這麼多 tokens：超過就是讀錯了
HEAD = 65536         # 登入那一行在 log 開頭 10 KB 左右
SETTLE = 120         # 剛開始的 log 可能還沒寫到登入那一行：這個秒數內沒找到，下次再看
LOG_NAME = re.compile(r"cli-(\d{8}_\d{6})\.log$")
SIGNED_IN = re.compile(rb"(?:authenticated successfully as |applyAuthResult: email=)([^\s,]+@[^\s,]+)")


# ---- protobuf ------------------------------------------------------------------
def _varint(b, i):
    n = shift = 0
    while True:
        if i >= len(b) or shift > 63:
            raise ValueError("varint")
        c = b[i]
        i += 1
        n |= (c & 0x7F) << shift
        if c < 0x80:
            return n, i
        shift += 7


def fields(b):
    """protobuf 訊息的第一層：(欄位編號, 型別, 值)。型別 0 = 數字；2 = 一段 bytes（字串，或下一層訊息：要不要再解開
    由呼叫端決定）；1 / 5 = 固定 8 / 4 bytes。不是合法的訊息 → ValueError。"""
    i, end = 0, len(b)
    while i < end:
        key, i = _varint(b, i)
        field, wire = key >> 3, key & 7
        if not field:
            raise ValueError("field 0")
        if wire == 0:
            v, i = _varint(b, i)
        elif wire in (1, 2, 5):
            if wire == 2:
                n, i = _varint(b, i)
            else:
                n = 8 if wire == 1 else 4
            v, i = b[i:i + n], i + n
            if i > end:
                raise ValueError("cut short")
        else:
            raise ValueError(f"wire type {wire}")
        yield field, wire, v


def _first(b, field):
    """第一層裡第一個這個編號的 bytes 欄位；沒有 → None。"""
    for f, w, v in fields(b):
        if f == field and w == 2:
            return v
    return None


def _text(v):
    try:
        return v.decode() if v else None
    except UnicodeDecodeError:
        return None


# ---- 一次請求、一個對話檔 --------------------------------------------------------
def request(data):
    """gen_metadata 的一列 → {"rid", "model", "step", "in", "cr", "out"}；沒有用到 token（失敗的請求）或讀不懂 → None。"""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        return None
    try:
        body = _first(bytes(data), 1)
        if body is None:
            return None
        usage = model = rid = step = None
        for f, w, v in fields(body):
            if w != 2:
                continue
            if f == 4:
                usage = v
            elif f == 19:
                model = v
            elif f == 20:
                pair = {pf: pv for pf, pw, pv in fields(v) if pw == 2}
                if pair.get(1) == b"request_id":
                    rid = pair.get(2)
                elif pair.get(1) == b"last_step_index":
                    step = pair.get(2)
        if usage is None:
            return None
        n = {f: v for f, w, v in fields(usage) if w == 0}
    except ValueError:
        return None
    inp, cr, out = n.get(2, 0), n.get(5, 0), n.get(3, 0)
    if not (inp or cr or out) or max(inp, cr, out) >= MOST:
        return None
    return {"rid": _text(rid), "model": _text(model) or "unknown", "step": int(step) if step and step.isdigit() else None,
            "in": inp, "cr": cr, "out": out}


def _step_time(meta):
    try:
        head = _first(bytes(meta), 1) if meta else None
        for f, w, v in fields(head) if head else ():
            if f == 1 and w == 0:
                return v if 10 ** 9 < v < 10 ** 10 else None       # 秒；別的單位就不信
    except (ValueError, TypeError):
        pass
    return None


def _state(path):
    st = os.stat(path)
    return st.st_ino, st.st_size, st.st_mtime_ns, os.path.exists(path + "-journal") or os.path.exists(path + "-wal")


def read(path, after=None):
    """讀一個對話檔裡第 after 列之後的請求，連同最後 REDO 列重看一次（after=None：從頭）。
    回傳 ([請求, …], 檔案裡最後一列的編號)：請求多了 "t"（時間，epoch 秒；不知道 → None），沒有 ID 的用「對話 ID:第幾列」。
    agy 正在寫這個檔 → None（下次再讀）。不是對話檔、壞了 → sqlite3.Error；讀不到 → OSError。"""
    import sqlite3
    from urllib.parse import quote
    before = _state(path)
    if before[3]:
        return None
    name, out, times = os.path.basename(path)[:-3], [], {}
    db = sqlite3.connect(f"file:{quote(path)}?mode=ro&immutable=1", uri=True)
    try:
        top = db.execute("SELECT max(idx) FROM gen_metadata").fetchone()[0]
        if isinstance(top, int):
            first = after - REDO + 1 if isinstance(after, int) and after <= top else 0      # 列數變少 = 不是同一個檔了
            for idx, data in db.execute("SELECT idx, data FROM gen_metadata WHERE idx >= ? ORDER BY idx", (first,)):
                r = request(data)
                if r:
                    r["rid"] = r["rid"] or f"{name}:{idx}"
                    out.append(r)
            want = sorted({r["step"] for r in out if r["step"] is not None})
            for i in range(0, len(want), 500):
                part = want[i:i + 500]
                marks = ",".join("?" * len(part))
                for idx, meta in db.execute(f"SELECT idx, metadata FROM steps WHERE idx IN ({marks})", part):
                    times[idx] = _step_time(meta)
        else:
            top = None
    finally:
        db.close()
    if _state(path) != before:
        return None
    for r in out:
        r["t"] = times.get(r["step"])
    return out, top


def files():
    """[(路徑, "agy", 對話 ID)]；沒用過 Antigravity → []。"""
    try:
        names = os.listdir(CONVERSATIONS)
    except OSError:
        return []
    return sorted((f"{CONVERSATIONS}/{n}", "agy", n[:-3]) for n in names
                  if n.endswith(".db") and os.path.isfile(f"{CONVERSATIONS}/{n}"))


# ---- 哪個帳號 ------------------------------------------------------------------
def who(email):
    """記錄裡代表這個帳號的字串：email 的雜湊（12 個十六進位字元）。"""
    return blake2b(email.strip().lower().encode(), digest_size=6).hexdigest()


def _sane(state):
    at = state.get("at")
    return isinstance(state.get("last"), str) and isinstance(at, list) and all(
        isinstance(e, list) and len(e) == 2 and isinstance(e[0], (int, float)) and not isinstance(e[0], bool)
        and isinstance(e[1], str) for e in at)


def logins(state, now=None):
    """讀還沒讀過的 log，把「什麼時候換成誰登入」接到 state 後面；回傳 state 有沒有變（要不要存起來）。
    state = {"last": 讀到哪個檔名, "at": [[時間, who], …]}，at 依時間排，只記帳號換了的時間點。
    agy 會刪掉舊的 log，所以讀過的要留在 state 裡。"""
    if not _sane(state):
        state.clear()
        state.update(last="", at=[])
    try:
        names = sorted(n for n in os.listdir(LOGS) if LOG_NAME.match(n) and n > state["last"])
    except OSError:
        return False
    now, changed = time.time() if now is None else now, False
    for n in names:
        try:
            t = time.mktime(time.strptime(LOG_NAME.match(n).group(1), "%Y%m%d_%H%M%S"))     # 檔名是本地時間
            with open(f"{LOGS}/{n}", "rb") as f:
                m = SIGNED_IN.search(f.read(HEAD))
        except (ValueError, OverflowError, OSError):
            continue
        if not m and now - t < SETTLE:
            break
        state["last"], changed = n, True
        if m:
            w = who(m.group(1).decode("utf-8", "replace"))
            if not state["at"] or state["at"][-1][1] != w:
                state["at"].append([int(t), w])
    return changed


def account(state, t):
    """時間 t 登入的是誰（who()）；比第一筆 log 還早 → ""（不知道）。"""
    found = ""
    for at, w in state.get("at") or ():
        if at > t:
            break
        found = w
    return found


def names():
    """{who: 帳號名稱}：存過的帳號（~/.gemini/agy-accounts/<名稱>.json 裡的 email）。"""
    out = {}
    try:
        listed = sorted(os.listdir(ACCOUNTS))
    except OSError:
        return out
    for n in listed:
        if not n.endswith(".json") or n.startswith("."):
            continue
        try:
            with open(f"{ACCOUNTS}/{n}") as f:
                email = json.load(f).get("email")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(email, str) and "@" in email:
            out[who(email)] = n[:-5]
    return out
