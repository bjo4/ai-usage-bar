"""Token 記錄：Claude Code、Codex、Antigravity 每次請求用了哪個模型、多少 tokens（ai-usage tokens）。

資料來源是這些工具自己寫在本機的對話記錄，這裡只讀其中的用量數字，不讀對話內容、不連網：
- Claude Code：~/.claude/projects/**/*.jsonl，每則回應的 message.usage
- Codex：~/.codex/sessions/**/*.jsonl 的 token_usage_record（舊版沒有這種行，改用 token_count 的累計值相減）
- Antigravity（試驗性）：~/.gemini/antigravity-cli/conversations/*.db，格式與帳號的認法見 agy_tokens.py
這些記錄會被工具自己清掉（Claude Code 預設留 30 天），所以每次掃描把數字加進
~/.local/state/ai-usage/tokens.db：按「日、工具、帳號、模型」加總，長期保存。

掃描只讀每個檔案上次之後新增的部分。同一則回應在記錄裡會出現很多次（一個內容區塊一行、
subagent 與主對話各一份、接續對話時整段複製），所以每則回應的 ID 都記下來，只算一次。

帳號：記錄裡只有帳號的 ID，沒有這套工具取的名稱，所以資料庫存 ID，顯示時才換成名稱
（之後才知道對應關係、或帳號改名，舊記錄也跟著對）。對應關係的來源見 _learn_all()。

狀態列每次更新都會 import 這個模組（note_session、scan_later），所以 sqlite3、hashlib 用到才載入。
"""
import json, os, subprocess, sys, time
from datetime import date, datetime, timedelta, timezone

from . import prices
from .common import CACHE_DIR, CLAUDE_DIR, CONFIG, HOME, LOG_DIR, SELF, cmd, config, pad, renamed, tr, width, write_json

DB = f"{LOG_DIR}/tokens.db"
SESSIONS = f"{LOG_DIR}/claude-sessions.json"    # 狀態列記下的 {對話 ID: {"n": 帳號名稱, "t": 時間, "x": 換過帳號}}
KEEP_SESSIONS = 300
STAMP = f"{CACHE_DIR}/token-scan"               # 上次在背景掃描的時間（檔案的修改時間）
EVERY = 300                                     # 背景掃描最多多久一次（秒）
ASK_EVERY = 86400                               # 對不上名稱的 Claude 帳號，多久才再問一次
CODEX_ACCOUNTS = f"{HOME}/.codex-accounts"
TOOLS = (("claude", "Claude Code"), ("codex", "Codex"), ("agy", "Antigravity"))
AGY_LOGINS = "agy:logins"                       # meta 表：Antigravity 什麼時候換成誰登入（agy_tokens.logins 的 state）
COUNTS = ("n", "in", "cw", "cw1h", "cr", "out", "ws")      # 請求數、輸入、快取寫入（短 / 長）、快取讀取、輸出、網頁搜尋
EXPORT = ("requests", "input", "cache_write", "cache_write_1h", "cache_read", "output", "web_searches")

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, ino INTEGER, size INTEGER, mtime INTEGER, pos INTEGER,
                                  state TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS seen (id BLOB PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS usage (day TEXT, tool TEXT, account TEXT, model TEXT, variant TEXT,
                                  n INTEGER, inp INTEGER, cw INTEGER, cw1h INTEGER, cr INTEGER, out INTEGER, ws INTEGER,
                                  PRIMARY KEY (day, tool, account, model, variant)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS ids (tool TEXT, key TEXT, name TEXT, t INTEGER, PRIMARY KEY (tool, key, name)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT) WITHOUT ROWID;
"""


# ---- 資料庫 --------------------------------------------------------------------
def _open(timeout=30):
    """開啟（沒有就建立）資料庫；timeout = 別的行程正在寫的時候最多等幾秒。
    壞掉的檔案改名留著，重新建一個：對話記錄還在的部分會重新算回來。"""
    import sqlite3
    os.makedirs(LOG_DIR, exist_ok=True)
    for attempt in (0, 1):
        if not os.path.exists(DB):
            os.close(os.open(DB, os.O_WRONLY | os.O_CREAT, 0o600))      # 裡面有帳號 ID 和檔案路徑，只給自己讀
        db = sqlite3.connect(DB, timeout=timeout, isolation_level=None)
        try:
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                db.executescript("BEGIN IMMEDIATE;" + SCHEMA + "PRAGMA user_version = 1; COMMIT;")
            return db
        except sqlite3.OperationalError:               # 別的行程正在寫
            db.close()
            raise
        except sqlite3.DatabaseError:
            db.close()
            if attempt:
                raise
            os.replace(DB, f"{DB}.damaged-{int(time.time())}")


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def _epoch(ts):
    """記錄裡的時間（ISO 字串，UTC）→ epoch 秒；看不懂 → None。"""
    if not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts[:-1] + "+00:00" if ts.endswith("Z") else ts)
    except ValueError:
        try:                                           # 小數位數不是 3 或 6 位，舊版 Python 讀不了：只取到秒
            dt = datetime.fromisoformat(ts[:19])
        except ValueError:
            return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


def _day(epoch):
    return time.strftime("%Y-%m-%d", time.localtime(epoch))


def _long(model, prompt, cache={}):
    """這個請求的提示長度有沒有超過該模型「長上下文另一個價」的門檻。"""
    if model not in cache:
        cache[model] = prices.long_over(model)
    return cache[model] is not None and prompt > cache[model]


# ---- 掃描 ----------------------------------------------------------------------
class _Scan:
    def __init__(self, db):
        from hashlib import blake2b
        self.db, self.blake2b = db, blake2b
        self.add = {}              # (日, 工具, 帳號 ID, 模型, 計價條件) → [各項累加]
        self.requests = 0
        self.sessions = _sessions()
        self.owners = {}           # Claude 對話 ID → [[開始時間, 帳號 ID], …]（主對話檔的擁有者，依時間）
        self.agy_logins = {}       # Antigravity：什麼時候換成誰登入

    def new(self, tool, rid):
        """這個請求以前沒算過 → True（同時記下來）。"""
        h = self.blake2b(f"{tool}:{rid}".encode(), digest_size=8).digest()
        return self.db.execute("INSERT OR IGNORE INTO seen VALUES (?)", (h,)).rowcount == 1

    def count(self, day, tool, account, model, variant, c):
        row = self.add.setdefault((day, tool, account, model, variant), [0] * len(COUNTS))
        row[0] += 1
        for i, v in enumerate(c, 1):
            row[i] += v
        self.requests += 1

    def fallback(self, sid):
        """記錄裡沒有擁有者：用狀態列記下的名稱（只在那個對話從頭到尾都是同一個帳號時）。"""
        e = self.sessions.get(sid) or {}
        return "name:" + renamed("claude", e["n"]) if e.get("n") and not e.get("x") else ""

    # ---- Claude Code ----
    def claude_usage(self, d):
        """一行記錄 → (時間, 模型, 計價條件, 各項數字)；不是一次請求、或已經算過 → None。"""
        m = d.get("message")
        u = m.get("usage") if d.get("type") == "assistant" and isinstance(m, dict) else None
        model = m.get("model") if isinstance(u, dict) else None
        if not isinstance(model, str) or not model or model.startswith("<"):     # <synthetic>：Claude Code 自己補的訊息
            return None
        inp, out, cr = _int(u.get("input_tokens")), _int(u.get("output_tokens")), _int(u.get("cache_read_input_tokens"))
        split = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
        h1, m5 = _int(split.get("ephemeral_1h_input_tokens")), _int(split.get("ephemeral_5m_input_tokens"))
        written = _int(u.get("cache_creation_input_tokens")) or h1 + m5
        h1 = min(h1, written)
        tools = u.get("server_tool_use") if isinstance(u.get("server_tool_use"), dict) else {}
        ws = _int(tools.get("web_search_requests"))
        t = _epoch(d.get("timestamp"))
        rid = m.get("id") or d.get("requestId") or d.get("uuid")
        if t is None or not rid or not (inp or out or cr or written or ws) or not self.new("claude", rid):
            return None
        variant = "+".join(v for v, on in (("fast", u.get("speed") == "fast"), ("long", _long(model, inp + cr + written)),
                                           ("us", u.get("inference_geo") == "us")) if on)
        return t, model, variant, (inp, written - h1, h1, cr, out, ws)

    def claude_main(self, sid, lines, st):
        early = []                                     # 擁有者那一行之前的請求：等知道是誰再記
        owners = st.setdefault("owners", [])
        for raw in lines:
            if b'"usage"' not in raw and b"session-owner" not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            if d.get("type") == "session-owner":
                a, o = d.get("accountUuid"), d.get("organizationUuid")
                who = f"{a}/{o if isinstance(o, str) else ''}" if isinstance(a, str) and a else None
                if who and who != st.get("owner"):
                    owners.append([None if owners else 0, who])        # 換人的時間：下一個請求的時間
                    st["owner"] = who
                    for t, model, variant, c in early:
                        self.count(_day(t), "claude", who, model, variant, c)
                    early = []
                continue
            got = self.claude_usage(d)
            if not got:
                continue
            if owners and owners[-1][0] is None:
                owners[-1][0] = got[0]
            if st.get("owner"):
                self.count(_day(got[0]), "claude", st["owner"], *got[1:])
            else:
                early.append(got)
        for t, model, variant, c in early:
            self.count(_day(t), "claude", self.fallback(sid), model, variant, c)
        self.owners[sid] = owners

    def claude_sub(self, sid, lines):
        """subagent 的記錄檔沒有擁有者那一行：用主對話當時的擁有者。"""
        owners = [o for o in self.owners.get(sid) or [] if o[0] is not None]
        for raw in lines:
            if b'"usage"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            got = self.claude_usage(d) if isinstance(d, dict) else None
            if not got:
                continue
            who = next((o[1] for o in reversed(owners) if o[0] <= got[0]), owners[0][1] if owners else self.fallback(sid))
            self.count(_day(got[0]), "claude", who, *got[1:])

    # ---- Codex ----
    def codex(self, name, lines, st):
        for raw in lines:
            head = raw[:200] + raw[-200:]              # 行的種類寫在開頭（或結尾）；中間可能是很長的對話內容，不用找
            if (b"token_usage_record" not in head and b"token_count" not in head and b"session_meta" not in head
                    and b"turn_context" not in head):
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            p = d.get("payload") if isinstance(d, dict) else None
            if not isinstance(p, dict):
                continue
            kind = d.get("type")
            if kind == "session_meta":
                a, u = p.get("creator_account_id"), p.get("creator_user_id")
                if isinstance(a, str) and a or "id" not in st:
                    st["id"] = f"{a}/{u if isinstance(u, str) else ''}" if isinstance(a, str) and a else ""
                st.setdefault("sid", p.get("id") or p.get("session_id") or name)
            elif kind == "turn_context":
                if isinstance(p.get("model"), str) and p["model"]:
                    st["model"] = p["model"]
            elif kind == "token_usage_record":
                st["rec"] = True                       # 這個檔有逐次記錄，累計值就不用了（兩種都算會重複）
                u, rid = p.get("usage"), p.get("response_id")
                if isinstance(u, dict) and rid:
                    self.codex_usage(d, st, p.get("model"), f"r:{rid}", _int(u.get("input_tokens")),
                                     _int(u.get("cached_input_tokens")), _int(u.get("cache_write_input_tokens")),
                                     _int(u.get("output_tokens")))
            elif kind == "event_msg" and p.get("type") == "token_count" and not st.get("rec"):
                u = p["info"].get("total_token_usage") if isinstance(p.get("info"), dict) else None
                if not isinstance(u, dict):
                    continue
                cur = [_int(u.get("input_tokens")), _int(u.get("cached_input_tokens")), _int(u.get("output_tokens"))]
                prev = st.get("cum")
                if cur == prev:
                    continue                           # 同一個累計值會重複出現
                if prev and all(c >= b for c, b in zip(cur, prev)):
                    delta = [c - b for c, b in zip(cur, prev)]
                else:                                  # 累計值變小 = 重新算起
                    delta, st["gen"] = cur, st.get("gen", 0) + (1 if prev else 0)
                st["cum"] = cur
                self.codex_usage(d, st, None, f"c:{st.get('sid', name)}:{st.get('gen', 0)}:{cur[0] + cur[2]}",
                                 delta[0], delta[1], 0, delta[2])

    def codex_usage(self, d, st, model, rid, inp, cached, written, out):
        """Codex 的 input 包含快取讀取與寫入，拆開來記。"""
        t = _epoch(d.get("timestamp"))
        model = model if isinstance(model, str) and model else st.get("model") or "unknown"
        if t is None or not (inp or out) or not self.new("codex", rid):
            return
        self.count(_day(t), "codex", st.get("id", ""), model, "long" if _long(model, inp) else "",
                   (max(0, inp - cached - written), written, 0, cached, out, 0))


def _agy(s, mod, reqs, saved):
    """Antigravity：一個對話檔裡這次讀到的請求（agy_tokens.read）。沒有時間的用前一個請求的時間，
    再沒有就用檔案存檔的時間 saved。agy 不回報快取寫入。"""
    t = None
    for r in reqs:
        t = r["t"] if r["t"] is not None else saved if t is None else t
        key = (_day(t), "agy", mod.account(s.agy_logins, t), r["model"],
               "long" if _long(prices.base(r["model"]), r["in"] + r["cr"]) else "")
        if s.new("agy", r["rid"]):
            s.count(*key, (r["in"], 0, 0, r["cr"], r["out"], 0))


def _claude_files():
    """[(路徑, "main" / "sub", 對話 ID)]，主對話排前面（subagent 要用它的擁有者）。"""
    out = []
    for base, _dirs, names in os.walk(f"{CLAUDE_DIR}/projects"):
        parts = base.split(os.sep)
        for n in names:
            if not n.endswith(".jsonl"):
                continue
            if "subagents" in parts:
                out.append((os.path.join(base, n), "sub", parts[parts.index("subagents") - 1]))
            else:
                out.append((os.path.join(base, n), "main", n[:-6]))
    return sorted(out, key=lambda f: (f[1] != "main", f[0]))


def _codex_homes():
    """[(帳號名稱, 目錄)]：原生登入 ~/.codex 與 ~/.codex-accounts/<名稱>。"""
    homes = [(config("codex")["default"], f"{HOME}/.codex")]
    try:
        homes += [(n, f"{CODEX_ACCOUNTS}/{n}") for n in sorted(os.listdir(CODEX_ACCOUNTS))
                  if not n.startswith(".") and os.path.isdir(f"{CODEX_ACCOUNTS}/{n}")]
    except OSError:
        pass
    return homes


def _codex_files():
    roots, out = [], []
    for _name, home in _codex_homes():
        for sub in ("sessions", "archived_sessions"):  # 各帳號的目錄通常 symlink 回 ~/.codex，同一個目錄只走一次
            real = os.path.realpath(f"{home}/{sub}")
            if real not in roots and os.path.isdir(real):
                roots.append(real)
    for root in roots:
        for base, _dirs, names in os.walk(root):
            out += [(os.path.join(base, n), "codex", n) for n in names if n.endswith(".jsonl")]
    return sorted(set(out))


def _lines(path, at):
    """從位置 at[0] 開始一行一行讀；每給出一行，at[0] 就前進到下一行的開頭。最後一行還沒寫完（沒有換行）
    就留到下次。一次只有一行在記憶體裡：帶圖片的對話記錄可以到幾百 MB。"""
    with open(path, "rb") as f:
        f.seek(at[0])
        for raw in f:
            if not raw.endswith(b"\n"):
                return
            at[0] += len(raw)
            yield raw


def scan(wait=True):
    """把對話記錄裡新增的用量加進資料庫。回傳 {"files": 讀了幾個檔, "requests": 新增幾次請求}；
    wait=False 時，別的行程正在掃就不等、回傳 None。"""
    import sqlite3
    try:
        db = _open(30 if wait else 0)
        db.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        if wait:
            raise
        return None
    try:
        s = _Scan(db)
        known = {r[0]: r for r in db.execute("SELECT path, ino, size, mtime, pos, state FROM files")}
        read = 0
        from . import agy_tokens
        agy_files = agy_tokens.files()
        if agy_files:                                  # 誰在什麼時候登入：agy 會刪舊的 log，所以每次掃描都接著讀
            try:
                row = db.execute("SELECT v FROM meta WHERE k = ?", (AGY_LOGINS,)).fetchone()
                s.agy_logins = json.loads(row[0]) if row else {}
            except (ValueError, TypeError):
                pass
            if not isinstance(s.agy_logins, dict):
                s.agy_logins = {}
            if agy_tokens.logins(s.agy_logins):
                db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (AGY_LOGINS, json.dumps(s.agy_logins)))
        listed = _claude_files() + _codex_files() + agy_files
        for path, kind, sid in listed:
            try:
                info = os.stat(path)
            except OSError:
                continue
            old = known.get(path)
            st = json.loads(old[5]) if old else {}
            if kind == "main":
                s.owners[sid] = st.get("owners") or []
            if old and (old[1], old[2], old[3]) == (info.st_ino, info.st_size, info.st_mtime_ns):
                continue
            if kind == "agy":
                st = st if old and old[1] == info.st_ino else {}
                try:
                    got = agy_tokens.read(path, st.get("idx"))
                    if got is None:                    # agy 正在寫這個檔：下次再讀
                        continue
                    _agy(s, agy_tokens, got[0], info.st_mtime)
                except Exception:                      # 沒有文件的格式：這個檔讀不了，不能拖累其他工具的記錄
                    continue
                if got[1] is not None:
                    st["idx"] = got[1]
                read += 1
                db.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?)",
                           (path, info.st_ino, info.st_size, info.st_mtime_ns, 0, json.dumps(st)))
                continue
            pos = old[4] if old and old[1] == info.st_ino and info.st_size >= old[4] else 0
            if not pos:
                st = {}                                # 新檔，或被換掉 / 截短：從頭讀（算過的請求不會再算一次）
            at = [pos]
            try:
                if kind == "main":
                    s.claude_main(sid, _lines(path, at), st)
                elif kind == "sub":
                    s.claude_sub(sid, _lines(path, at))
                else:
                    s.codex(sid, _lines(path, at), st)
            except OSError:                            # 讀不了：不記位置，下次從原處重讀（算過的請求不會再算一次）
                continue
            read += 1
            db.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?)",
                       (path, info.st_ino, info.st_size, info.st_mtime_ns, at[0], json.dumps(st)))
        here = {f[0] for f in listed}
        db.executemany("DELETE FROM files WHERE path = ?", [(p,) for p in known if p not in here])
        for key, c in s.add.items():
            done = db.execute("UPDATE usage SET n = n + ?, inp = inp + ?, cw = cw + ?, cw1h = cw1h + ?, cr = cr + ?, "
                              "out = out + ?, ws = ws + ? WHERE day = ? AND tool = ? AND account = ? AND model = ? "
                              "AND variant = ?", (*c, *key)).rowcount
            if not done:
                db.execute("INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (*key, *c))
        _learn_all(db, s)
        db.execute("COMMIT")
        return {"files": read, "requests": s.requests}
    except BaseException:
        try:
            db.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        db.close()


# ---- 帳號 ID → 名稱 ------------------------------------------------------------
# ids 表：(工具, key, 名稱, 時間)。用量記的帳號 ID：Claude 是「帳號 UUID/組織 UUID」，Codex 是「帳號 ID/使用者 ID」。
# key 的種類：
#   Claude  a:<帳號/組織>   原生登入（~/.claude.json 寫著現在登入的是誰）
#           o:<組織>        查用量時 API 回應標頭帶的組織 ID（claude.probe 記下）；同組織有兩個帳號就不能用
#           s:<帳號/組織>   狀態列說「這個對話是某某帳號」，而那個對話的記錄從頭到尾只有這一個擁有者
#   Codex   u:<帳號/使用者>、w:<帳號>   各帳號 auth.json 裡的 ID（w: 給沒有使用者 ID 的記錄，同樣要唯一才用）
#   Agy     e:<email 的雜湊>        存過的帳號（agy_tokens.names；指令列出帳號時也會記，見 agy.usage_rows）
def _put(db, tool, key, name, t=None):
    if key[2:].strip("/") and name:
        db.execute("INSERT OR REPLACE INTO ids VALUES (?, ?, ?, ?)", (tool, key, name, int(t or time.time())))


def learn(tool, key, name):
    """記下一筆「這個 ID 是這個帳號」。查用量的途中呼叫，所以資料庫正忙就算了（下次查用量再記），出錯也不影響呼叫端。"""
    try:
        db = _open(2)
        try:
            known = db.execute("SELECT t FROM ids WHERE tool = ? AND key = ? AND name = ?", (tool, key, name)).fetchone()
            if not known or time.time() - known[0] > 86400:
                _put(db, tool, key, name)
        finally:
            db.close()
    except Exception:
        pass


def _learn_all(db, s):
    for path in (f"{CLAUDE_DIR}/.claude.json", f"{HOME}/.claude.json"):         # 原生登入
        try:
            me = json.load(open(path)).get("oauthAccount")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(me, dict) and isinstance(me.get("accountUuid"), str):
            default, org = config("claude")["default"], me.get("organizationUuid")
            org = org if isinstance(org, str) else ""
            _put(db, "claude", f"a:{me['accountUuid']}/{org}", default)
            _put(db, "claude", "o:" + org, default)
            break
    for sid, e in s.sessions.items():                                           # 狀態列記下的對話
        who = {o[1] for o in s.owners.get(sid) or []}
        if len(who) == 1 and e.get("n") and not e.get("x"):
            _put(db, "claude", "s:" + who.pop(), renamed("claude", e["n"]), e.get("t"))
    for name, home in _codex_homes():                                           # Codex 的登入
        try:
            tok = json.load(open(f"{home}/auth.json"))["tokens"]
            acct = tok.get("account_id")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if not isinstance(acct, str) or not acct:
            continue
        _put(db, "codex", "w:" + acct, name)
        try:
            import base64
            claims = json.loads(base64.urlsafe_b64decode(tok["id_token"].split(".")[1] + "=="))
            auth = claims.get("https://api.openai.com/auth") or {}
            user = auth.get("chatgpt_user_id") or auth.get("user_id")
        except Exception:
            user = None
        if isinstance(user, str) and user:
            _put(db, "codex", f"u:{acct}/{user}", name)
    from . import agy_tokens
    for who, name in agy_tokens.names().items():                                # Antigravity 存過的帳號
        _put(db, "agy", "e:" + who, name)


def _ids(db):
    out = {}
    for tool, key, name, t in db.execute("SELECT tool, key, name, t FROM ids"):
        out.setdefault((tool, key), {})[name] = t
    return out


def _name(tool, ident, ids):
    """帳號 ID → 這套工具裡的名稱；對不上 → None。"""
    if ident.startswith("name:"):
        return renamed(tool, ident[5:])
    a, _, b = ident.partition("/")
    if tool == "claude":
        tries = (("a:" + ident, False), ("o:" + b, True), ("s:" + ident, False))
    elif tool == "agy":
        tries = (("e:" + ident, False),)
    else:
        tries = (("u:" + ident, False), ("w:" + a, True))
    for key, unique in tries:
        names = ids.get((tool, key))
        if names and key[2:].strip("/") and (len(names) == 1 or not unique):
            return max(names, key=names.get)
    return None


def _unknown(ident):
    short = ident.partition("/")[0][:6] if ident and not ident.startswith("name:") else ""
    return tr("未知", "unknown") + (f"·{short}" if short else "")


def _sessions():
    try:
        m = json.load(open(SESSIONS))
        return {k: e for k, e in m.items() if isinstance(e, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def note_session(sid, name):
    """狀態列呼叫：這個 Claude Code 對話現在是用哪個帳號開的。同一個對話換了帳號（claude-alt -c）就標記起來，
    之後不拿它來認帳號。已經記過就不寫檔（狀態列每次更新都會呼叫）。"""
    if not isinstance(sid, str) or not sid or not name:
        return
    try:
        m = _sessions()
        e = m.get(sid)
        if e and e.get("n") == name:
            return
        m[sid] = {"n": name, "t": int(time.time())}
        if e:
            m[sid]["x"] = 1
        if len(m) > KEEP_SESSIONS:
            m = dict(sorted(m.items(), key=lambda kv: kv[1].get("t") or 0)[-KEEP_SESSIONS:])
        os.makedirs(LOG_DIR, exist_ok=True)
        write_json(SESSIONS, m)
    except Exception:
        pass


def rename(tool, old, new):
    """帳號改名：ID 的對應改指向新名稱（用量本身存的是 ID，不用動）。回傳改了幾筆對應。"""
    n = 0
    if os.path.exists(DB):
        db = _open()
        try:
            db.execute("BEGIN IMMEDIATE")
            moved = db.execute("SELECT key, t FROM ids WHERE tool = ? AND name = ?", (tool, old)).fetchall()
            for key, t in moved:
                db.execute("INSERT OR REPLACE INTO ids VALUES (?, ?, ?, ?)", (tool, key, new, t))
            db.execute("DELETE FROM ids WHERE tool = ? AND name = ?", (tool, old))
            db.execute("UPDATE meta SET k = ? WHERE k = ?", (f"asked:{tool}:{new}", f"asked:{tool}:{old}"))
            db.execute("COMMIT")
            n = len(moved)
        finally:
            db.close()
    if tool == "claude":
        m = _sessions()
        mine = [e for e in m.values() if e.get("n") == old]
        if mine:
            for e in mine:
                e["n"] = new
            write_json(SESSIONS, m)
            n += len(mine)
    return n


def _ask_claude():
    """有對不上名稱的 Claude 帳號時：向還不知道組織 ID 的帳號各查一次用量（就是平常查用量的那個請求），
    回應會帶組織 ID，claude.probe 會記下來。每個帳號一天最多問一次。回傳有沒有問。"""
    from . import claude
    from .common import secret_list
    now = time.time()
    db = _open()
    try:
        known = {r[0] for r in db.execute("SELECT DISTINCT name FROM ids WHERE tool = 'claude' AND key LIKE 'o:%'")}
        asked = dict(db.execute("SELECT k, v FROM meta WHERE k LIKE 'asked:claude:%'"))
        todo = []
        for name in secret_list("claude-token-"):
            try:
                last = float(asked.get("asked:claude:" + name) or 0)
            except ValueError:
                last = 0
            if name != claude.DEFAULT and name not in known and now - last > ASK_EVERY:
                todo.append(name)
                db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", ("asked:claude:" + name, str(int(now))))
    finally:
        db.close()
    if not todo:
        return False

    def ask(name):
        try:
            claude.cached(name, 0)
        except Exception:
            pass
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(len(todo)) as ex:
        list(ex.map(ask, todo))
    return True


# ---- 背景掃描 ------------------------------------------------------------------
def enabled():
    """要不要自動在背景更新記錄（設定檔 "token_log": false 或環境變數 AI_USAGE_NO_TOKEN_LOG=1 關掉）。"""
    if os.environ.get("AI_USAGE_NO_TOKEN_LOG"):
        return False
    try:
        return json.load(open(CONFIG)).get("token_log", True) is not False
    except (OSError, ValueError, AttributeError):
        return True


def scan_later():
    """在背景掃描一次，最多 EVERY 秒一次。狀態列、開啟工具、ai-usage 都會呼叫：對話記錄會被工具自己清掉，
    要趁還在的時候讀進來。不等它跑完；啟動不了也不影響呼叫端。"""
    try:
        if not enabled():
            return
        try:
            if time.time() - os.stat(STAMP).st_mtime < EVERY:
                return
        except OSError:
            pass
        os.makedirs(CACHE_DIR, exist_ok=True)
        open(STAMP, "w").close()
        src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in (src, os.environ.get("PYTHONPATH")) if p))
        subprocess.Popen([sys.executable, "-m", "ai_usage_bar.tokens"], env=env, cwd=HOME, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass


# ---- 讀出來 --------------------------------------------------------------------
def rows(since=None, until=None):
    """[{day, tool, id, account, known, model, variant, n, in, cw, cw1h, cr, out, ws, cost}]，依日期排序。
    account 是帳號名稱（known = 對得上；對不上的寫「未知」），cost 是等同 API 價格（美元；沒有該模型的價格 → None）。"""
    db = _open()
    try:
        ids = _ids(db)
        got = db.execute("SELECT day, tool, account, model, variant, n, inp, cw, cw1h, cr, out, ws FROM usage "
                         "WHERE day >= ? AND day <= ? ORDER BY day, tool, account, model, variant",
                         (since or "", until or "9999")).fetchall()
    finally:
        db.close()
    table, out = prices.table(), []
    for day, tool, ident, model, variant, *c in got:
        name = _name(tool, ident, ids) if ident else None
        r = {"day": day, "tool": tool, "id": ident, "account": name or _unknown(ident), "known": bool(name),
             "model": model, "variant": variant}
        r.update(zip(COUNTS, c))
        # Antigravity 的模型名稱後面接著思考強度（claude-sonnet-5-5-high）：照沒有強度的那個模型計價
        r["cost"] = prices.cost(prices.base(model, table) if tool == "agy" else model, variant, r, table, day)
        out.append(r)
    return out


def _total(rs):
    """加總；cost 只加有價格的（一筆都沒有 → None）。"""
    t = dict.fromkeys(COUNTS, 0)
    t["cost"] = None
    for r in rs:
        for k in COUNTS:
            t[k] += r[k]
        if r["cost"] is not None:
            t["cost"] = (t["cost"] or 0) + r["cost"]
    return t


def _group(rs, key):
    out = {}
    for r in rs:
        out.setdefault(key(r), []).append(r)
    return out


# ---- ai-usage tokens -----------------------------------------------------------
USAGE = tr("用法：ai-usage tokens [--days N | --all] [--daily] [--tool claude|codex|agy] [--account 名稱] [--model 字串]\n"
           "                       [--json | --csv] [--path]",
           "Usage: ai-usage tokens [--days N | --all] [--daily] [--tool claude|codex|agy] [--account NAME] [--model TEXT]\n"
           "                       [--json | --csv] [--path]").replace("ai-usage tokens", f"{SELF} tokens")
COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
DIM, BOLD = "2", "1"


def _paint(code, text):
    return f"\033[{code}m{text}\033[0m" if COLOR else text


def _num(v):
    """1234567 → 1.2M；0 → —"""
    if not v:
        return "—"
    for unit, size in (("", 1), ("K", 1e3), ("M", 1e6), ("B", 1e9)):
        if v < size * 999.95 or unit == "B":
            return str(v) if not unit else f"{v / size:.1f}{unit}"


def _money(v):
    if v is None:
        return "—"
    return "<$0.01" if 0 < v < 0.005 else f"${v:,.2f}"


def _cells(t):
    return [f"{t['n']:,}", _num(t["in"]), _num(t["cw"] + t["cw1h"]), _num(t["cr"]), _num(t["out"]), _money(t["cost"])]


def _args(argv):
    def bad(msg):
        sys.exit(f"{msg}\n{USAGE}")
    o = {"days": "7", "tool": None, "account": None, "model": None, "format": "table"}
    it = iter(argv)
    for a in it:
        if a in ("--days", "--tool", "--account", "--model"):
            o[a[2:]] = next(it, None)
            if o[a[2:]] is None:
                bad(tr(f"{a} 後面要接一個值", f"{a} needs a value"))
        elif a in ("--json", "--csv"):
            o["format"] = a[2:]
        elif a in ("--all", "--daily", "--path"):
            o[a[2:]] = True
        else:
            bad(tr(f"看不懂的參數：{a}", f"Unknown argument: {a}"))
    if not o["days"].isdigit() or int(o["days"]) < 1:
        bad(tr("--days 要接天數（1 以上的整數）", "--days takes a number of days (a whole number, 1 or more)"))
    if o["tool"] not in (None, *(t for t, _ in TOOLS)):
        bad(tr("--tool 只能是 claude、codex 或 agy", "--tool is claude, codex or agy"))
    return o


def _layout(left, body, total):
    """排成對齊的幾行。left = 左邊幾欄的標題；body = ("title", 文字) 或 ("row", [左邊各欄], [數字各欄])；
    total = 合計那一行的數字。文字欄靠左、數字欄靠右，欄寬依內容。"""
    head = [tr("請求", "requests"), tr("輸入", "input"), tr("快取寫入", "cache write"), tr("快取讀取", "cache read"),
            tr("輸出", "output"), tr("API 價格", "API price")]
    data = [b for b in body if b[0] == "row"]
    lw = [max([width(left[i])] + [width(b[1][i]) for b in data]) + 2 for i in range(len(left))]
    nw = [max([width(head[i]), width(total[i])] + [width(b[2][i]) for b in data]) + 2 for i in range(len(head))]

    def nums(cells):
        return "".join(" " * (w - width(c)) + c for c, w in zip(cells, nw))
    out = [_paint(DIM, "    " + "".join(pad(t, w) for t, w in zip(left, lw)) + nums(head))]
    for b in body:
        out.append(_paint(BOLD, b[1]) if b[0] == "title"
                   else "    " + "".join(pad(t, w) for t, w in zip(b[1], lw)) + nums(b[2]))
    out += ["", _paint(BOLD, pad(tr("合計", "Total"), 4 + sum(lw)) + nums(total))]
    return out


def _by_account(rs):
    """工具 → 帳號（設定檔的順序，其餘依金額）→ 模型（依金額）。"""
    body = []
    for tool, title in TOOLS:
        mine = [r for r in rs if r["tool"] == tool]
        if not mine:
            continue
        body.append(("title", title))
        order = config(tool)["order"]
        accounts = _group(mine, lambda r: r["account"])

        def rank(name):
            return (order.index(name) if name in order else len(order), not accounts[name][0]["known"],
                    -(_total(accounts[name])["cost"] or 0), name)
        for name in sorted(accounts, key=rank):
            models = [(m + (f" [{v}]" if v else ""), _total(g))
                      for (m, v), g in _group(accounts[name], lambda r: (r["model"], r["variant"])).items()]
            models.sort(key=lambda x: (x[1]["cost"] is None, -(x[1]["cost"] or 0), -x[1]["out"], x[0]))
            for i, (label, t) in enumerate(models):
                body.append(("row", [name if i == 0 else "", label], _cells(t)))
    return _layout([tr("帳號", "account"), tr("模型", "model")], body, _cells(_total(rs)))


def _by_day(rs):
    body = [("row", [day], _cells(_total(g))) for day, g in sorted(_group(rs, lambda r: r["day"]).items())]
    return _layout([tr("日期", "day")], body, _cells(_total(rs)))


def _export(rs):
    """匯出用：同一天、同帳號、同模型的合成一筆；不含帳號 ID。"""
    out = []
    for (day, tool, account, model, variant), g in sorted(
            _group(rs, lambda r: (r["day"], r["tool"], r["account"], r["model"], r["variant"])).items()):
        t = _total(g)
        row = {"day": day, "tool": tool, "account": account, "model": model, "variant": variant}
        row.update(zip(EXPORT, (t[k] for k in COUNTS)))
        row["cost"] = t["cost"]
        out.append(row)
    return out


def main(argv):
    o = _args(argv)
    if o.get("path"):
        return print(DB)
    try:
        scan()
    except Exception as e:                             # 記錄更新不了（例如磁碟滿了）還是把已經有的印出來
        print(tr(f"這次沒能更新 token 記錄（{e}），以下是之前記下的", f"Could not update the token log ({e}); showing what was recorded before"),
              file=sys.stderr)
    today = date.today()
    since = None if o.get("all") else (today - timedelta(days=int(o["days"]) - 1)).isoformat()
    try:
        got = rows(since, today.isoformat())
        if any(r["tool"] == "claude" and r["id"] and not r["known"] for r in got) and _ask_claude():
            got = rows(since, today.isoformat())
    except Exception as e:
        sys.exit(tr(f"讀不到 token 記錄 {DB}（{e}）", f"Cannot read the token log {DB} ({e})"))
    nothing = not got
    got = [r for r in got if (not o["tool"] or r["tool"] == o["tool"]) and (not o["account"] or r["account"] == o["account"])
           and (not o["model"] or o["model"].lower() in r["model"].lower())]
    if o["format"] == "json":
        return print(json.dumps({"from": since, "to": today.isoformat(), "prices_as_of": prices.AS_OF,
                                 "rows": _export(got)}, ensure_ascii=False))
    if o["format"] == "csv":
        import csv
        w = csv.writer(sys.stdout)
        w.writerow(["day", "tool", "account", "model", "variant", *EXPORT, "cost_usd"])
        for r in _export(got):
            w.writerow([r["day"], r["tool"], r["account"], r["model"], r["variant"], *(r[k] for k in EXPORT),
                        "" if r["cost"] is None else f"{r['cost']:.4f}"])
        return
    span = tr("全部", "all time") if o.get("all") else tr(f"最近 {o['days']} 天", f"last {o['days']} day{'' if o['days'] == '1' else 's'}")
    print(_paint(BOLD, tr("Token 用量", "Token usage")) + _paint(DIM, f" · {span}" + (tr("（每日）", " (per day)") if o.get("daily") else "")))
    if not got:
        if nothing and o.get("all"):
            return print(tr("還沒有記錄。用過 Claude Code、Codex 或 Antigravity 之後就會有（讀的是它們存在這台電腦上的對話記錄）。",
                            "No records yet. They appear once Claude Code, Codex or Antigravity has been used (they are "
                            "read from the session files those tools keep on this computer)."))
        return print(tr(f"這段期間沒有記錄。全部期間：{SELF} tokens --all",
                        f"No records in this period. Everything: {SELF} tokens --all")
                     if nothing else tr("沒有記錄符合這些條件。", "No records match these filters."))
    print("\n".join(_by_day(got) if o.get("daily") else _by_account(got)))
    notes = [tr(f"API 價格：照 {prices.AS_OF} 的公開定價估算（美元）。訂閱方案不是這樣收費，這只是把用量換算成同一個單位方便比較。",
                f"API price: an estimate from the public price lists as of {prices.AS_OF} (USD). A subscription is not "
                "billed this way; it only puts the usage into one unit so it can be compared.")]
    free = sorted({r["model"] for r in got if r["cost"] is None})
    if free:
        notes.append(tr("沒有價格的模型（不算進金額）： ", "Models without a price (left out of the amount): ") + ", ".join(free)
                     + tr(f"  可以在設定檔的 \"prices\" 補上，見 {SELF} --help",
                          f"  - add them under \"prices\" in the config file, see {SELF} --help"))
    agy = [r for r in got if r["tool"] == "agy"]
    rest = [r for r in got if r["tool"] != "agy"]      # 最後兩則說的是 Claude Code 與 Codex；Antigravity 的另外說
    if agy:
        notes.append(tr("Antigravity（試驗性）：讀的是它存在這台電腦上、沒有文件說明的記錄，它改版後可能讀不到。"
                        "它沒有記下快取寫入的 tokens，所以透過它用 Claude 模型的金額偏低。",
                        "Antigravity (experimental): read from the files it keeps on this computer in an undocumented "
                        "format, so a new version of it may stop this working. It does not record cache-write tokens, "
                        "so the amount for Claude models used through it is on the low side."))
    if any(not r["known"] and r["id"] for r in agy):
        notes.append(tr("Antigravity 的「未知·xxxxxx」：那時登入的不是現在存著的帳號。存過、且查過一次用量就對得上：agy-usage",
                        "Antigravity \"unknown·xxxxxx\": the login of that time is none of the saved accounts. A saved "
                        "account is matched once its usage has been listed: agy-usage"))
    if any(not r["known"] and not r["id"] for r in agy):
        notes.append(tr("Antigravity 的「未知」：它的對話記錄沒有寫帳號，是從它每次執行的 log 回推的；它只留最近一段時間的 log，"
                        "更早的用量認不出是哪個帳號。",
                        "Antigravity \"unknown\": its conversation files do not name the account; that is worked out from "
                        "the log of each of its runs, and it keeps those only for a while, so older usage cannot be "
                        "put under an account."))
    if any(not r["known"] and r["id"] for r in rest):
        notes.append(tr("「未知·xxxxxx」：記錄裡的帳號對不上現在的帳號名稱（例如已經移除的帳號）。"
                        f"Claude 的帳號查過一次用量就對得上：{SELF} --fresh",
                        "\"unknown·xxxxxx\": the account in the records matches none of the current account names (a removed "
                        f"account, for example). Claude accounts are matched once their usage has been queried: {SELF} --fresh"))
    if any(not r["known"] and not r["id"] for r in rest):
        notes.append(tr(f"「未知」：這些對話的記錄沒有寫是哪個帳號。Claude Code 裝了狀態列（{SELF} statusline --install）"
                        f"並用 {cmd('as', 'claude')} 等指令開啟，之後的對話就認得出來。",
                        "\"unknown\": the session files do not say which account made these requests. With the status line "
                        f"installed in Claude Code ({SELF} statusline --install) and sessions opened through {cmd('as', 'claude')} and "
                        "the other launchers, later sessions are recognised."))
    notes.append(tr(f"每日：{SELF} tokens --daily　全部期間：--all　匯出：--json、--csv",
                    f"Per day: {SELF} tokens --daily   Everything: --all   Export: --json, --csv"))
    print(_paint(DIM, "\n" + "\n".join(notes)))


if __name__ == "__main__":     # python -m ai_usage_bar.tokens：scan_later() 啟動的背景掃描
    try:
        os.nice(10)
    except (OSError, AttributeError):
        pass
    try:
        scan(wait=False)
    except Exception:
        pass
