"""Made-up Antigravity files for the tests, in the shape Antigravity 1.6 writes them. A conversation is a SQLite
file whose gen_metadata rows are protobuf messages, one per request to a model; the log of each run names the
address that was signed in. Used by test_agy_tokens.py, and from the shell by the end-to-end scripts:

  python3 tests/agy_files.py <home> log <YYYYMMDD_HHMMSS> [address]
  python3 tests/agy_files.py <home> record <account name> <address>
  python3 tests/agy_files.py <home> conv <name> <first row> <time> <id:model:input:cached:output>...
"""
import json, os, sqlite3, sys

SECRET = b"SECRET-CONVERSATION-TEXT"
# The two tables that are read, as Antigravity creates them.
SCHEMA = """
CREATE TABLE IF NOT EXISTS `steps` (`idx` integer,`step_type` integer NOT NULL DEFAULT 0,`status` integer NOT NULL DEFAULT 0,
  `has_subtrajectory` numeric NOT NULL DEFAULT false,`metadata` blob,`error_details` blob,`permissions` blob,
  `task_details` blob,`render_info` blob,`step_payload` blob,`step_format` integer NOT NULL DEFAULT 0,PRIMARY KEY (`idx`));
CREATE TABLE IF NOT EXISTS `gen_metadata` (`idx` integer,`data` blob,`size` integer NOT NULL DEFAULT 0,PRIMARY KEY (`idx`));
"""


def vint(n):
    out = bytearray()
    while True:
        out.append(n & 0x7F | (0x80 if n > 0x7F else 0))
        n >>= 7
        if not n:
            return bytes(out)


def pb(*pairs):
    """A protobuf message from (field number, value): an int becomes a varint, bytes / str are length-delimited."""
    out = b""
    for field, v in pairs:
        if isinstance(v, int):
            out += vint(field << 3) + vint(v)
        else:
            v = v.encode() if isinstance(v, str) else v
            out += vint(field << 3 | 2) + vint(len(v)) + v
    return out


def gen(rid="r1", model="gemini-4-neon", step=0, inp=0, cached=0, out=0, thinking=0, prompt=SECRET, failed=0):
    """One row of gen_metadata: one request to a model. model=None: it failed before any token was used.
    failed = how many attempts failed before the one that answered."""
    counts = [(2, inp), (3, out), (5, cached), (6, 24), (7, f"resp-{rid}"), (9, thinking), (10, out - thinking)]
    usage = pb((1, 1532), *[(f, v) for f, v in counts if v != 0 and model is not None])    # proto3 leaves out zeros
    body = [(2, prompt), (4, usage)]
    body += [(17, pb((2, pb((1, 1532))), (3, "the model is overloaded")))] * failed + [(17, pb((2, usage)))]
    if model is not None:
        body.append((19, model))
    pairs = {"cascade_id": "casc-1", "request_id": rid, "last_step_index": None if step is None else str(step),
             "model_enum": "MODEL_PLACEHOLDER_M532"}
    body += [(20, pb((1, k), (2, v))) for k, v in pairs.items() if v is not None]
    return pb((1, pb(*body)))


def conv(home, name, gens, steps=None, start=0):
    """Write, or add to, the conversation file <name>.db. gens: rows of gen_metadata, numbered from `start`;
    steps: {step number: time in epoch seconds, or None for a step without a time}."""
    folder = f"{home}/.gemini/antigravity-cli/conversations"
    os.makedirs(folder, exist_ok=True)
    path = f"{folder}/{name}.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for i, g in enumerate(gens, start):
        db.execute("INSERT OR REPLACE INTO gen_metadata (idx, data, size) VALUES (?, ?, ?)", (i, g, len(g or b"")))
    for i, t in (steps or {}).items():
        meta = pb((3, 1)) if t is None else pb((1, pb((1, t), (2, 5))), (3, 1))
        db.execute("INSERT OR REPLACE INTO steps (idx, metadata, step_payload) VALUES (?, ?, ?)", (i, meta, SECRET))
    db.commit()
    db.close()
    return path


def log(home, stamp, email=None, form="both"):
    """The log of one run of agy, log/cli-<stamp>.log. The sign-in lines have the shape of the real ones."""
    lines = ["I1210 08:00:00.201341      66 server.go:3502] Starting language server process with pid 21609"]
    lines += ["I1210 08:00:00.300000      66 server.go:100] " + "x" * 100] * 90         # about 9 KB come first
    if email and form in ("both", "apply"):
        lines.append(f"I1210 08:00:01.000000      66 server_oauth.go:382] applyAuthResult: email={email}, "
                     "authMethod=consumer, quotaProject=")
    if email and form in ("both", "oauth"):
        lines.append(f"I1210 08:00:01.000100      66 server_oauth.go:400] OAuth: authenticated successfully as {email}")
    folder = f"{home}/.gemini/antigravity-cli/log"
    os.makedirs(folder, exist_ok=True)
    path = f"{folder}/cli-{stamp}.log"
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return path


def record(home, name, email, at=0):
    """What agy-account and the menu bar app keep about a saved account."""
    os.makedirs(f"{home}/.gemini/agy-accounts", exist_ok=True)
    with open(f"{home}/.gemini/agy-accounts/{name}.json", "w") as f:
        json.dump({"name": name, "email": email, "at": at, "usage": {}}, f)


if __name__ == "__main__":
    home, what, *rest = sys.argv[1:]
    if what == "log":
        log(home, *rest)
    elif what == "record":
        record(home, *rest)
    elif what == "conv":
        name, start, when, *specs = rest
        rows = []
        for spec in specs:
            rid, model, inp, cached, out = spec.split(":")
            rows.append(gen(rid, model, 0, int(inp), int(cached), int(out)))
        conv(home, name, rows, {0: int(when)}, int(start))
    else:
        sys.exit(__doc__)
