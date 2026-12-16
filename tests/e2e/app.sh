#!/bin/bash
# End to end (macOS only): the menu bar app's binary against the same data the commands use.
#   tests/e2e/app.sh <path to the AIUsage executable>
# Checks that the app scores accounts exactly like the commands do, reads the cache the commands write,
# and takes the same locks. The app runs inside the sandbox (CFFIXED_USER_HOME) and cannot go online
# (requests are sent to a proxy address nobody listens on).
. "$(dirname "$0")/lib.sh"
[ "$OS" = Darwin ] || { echo "skip: the menu bar app is macOS only"; exit 0; }
BIN="${1:?usage: app.sh <path to AIUsage>}"
[ -x "$BIN" ] || { echo "not an executable: $BIN" >&2; exit 2; }
case "$BIN" in /*) ;; *) BIN="$PWD/$BIN" ;; esac
sandbox_setup
export CFFIXED_USER_HOME="$HOME"
export HTTPS_PROXY=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 ALL_PROXY=http://127.0.0.1:9
K="$HOME/.cache/ai-usage/claude-usage.json"
seconds() { python3 -c 'import time; print(time.time())'; }
took() { python3 -c 'import sys, time; print(time.time() - float(sys.argv[1]) >= float(sys.argv[2]))' "$1" "$2"; }

echo "== scoring: the same cases as the commands"
out="$("$BIN" --selftest "$REPO/tests/score_vectors.json" 2>&1)"; rc=$?
chk "hand-checked cases (tests/score_vectors.json) → $out" '(( rc == 0 )) && [[ "$out" == "ok: "* ]]'
python3 "$REPO/tests/random_vectors.py" 3000 > "$SBX/random.json"
out="$("$BIN" --selftest "$SBX/random.json" 2>&1)"; rc=$?
chk "3000 random accounts and 750 random rankings scored by Python → $(echo "$out" | tail -1)" '(( rc == 0 )) && [[ "$out" == "ok: 3750 checks" ]]'
python3 - "$SBX/random.json" "$SBX/wrong.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
c = next(c for c in d["cases"] if c["score"])
c["score"] *= 1.001
json.dump(d, open(sys.argv[2], "w"))
PY
out="$("$BIN" --selftest "$SBX/wrong.json" 2>&1)"; rc=$?
chk "a score that is off by 0.1% is reported" '(( rc == 1 )) && [[ "$out" == *"1 of 3750 checks failed" ]]'

echo "== the app reads what the commands write"
echo sk-ant-oat01-FAKEWORK | claude-usage --add work 2>/dev/null
echo "{\"checked\": $NOW, \"latest\": \"0.0.1\"}" > "$HOME/.cache/ai-usage/update.json"
NOW="$(date +%s)"          # the times below are checked as "1h59m": count them from this moment
IN='{"rate_limits":{"five_hour":{"used_percentage":41,"resets_at":'$((NOW+7200))'},"seven_day":{"used_percentage":37,"resets_at":'$((NOW+90000))'}}}'
echo "$IN" | AI_USAGE_ACCOUNT=work ai-usage statusline >/dev/null
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1)"
chk "numbers stored by the status line show up in the app (59% and 63% left)" '[[ "$out" == *"work"*"5h=59%/"*"7d=63%/"* ]]'
chk "English: units and notes" '[[ "$out" == *"5h=59%/1h59m"* && "$out" == *"Codex (not detected)"* && "$out" == *"no newer version"* ]]'
out="$(AI_USAGE_LANG=zh "$BIN" --dump 2>&1)"
chk "Chinese: units and notes" '[[ "$out" == *"5h=59%/1時59分"* && "$out" == *"Codex（未偵測到）"* && "$out" == *"沒有新版"* ]]'
echo '{"lang": "zh"}' > "$C"
out="$(env -u AI_USAGE_LANG "$BIN" --dump 2>&1)"
chk "\"lang\" in the config file is honoured" '[[ "$out" == *"Codex（未偵測到）"* ]]'
echo '{"lang": "en"}' > "$C"
out="$(env -u AI_USAGE_LANG "$BIN" --dump 2>&1)"
chk "…both ways" '[[ "$out" == *"Codex (not detected)"* ]]'
rm -f "${C:?}"

echo "== the app takes the same locks as the commands"
t="$(seconds)"
"$BIN" --dump >/dev/null 2>&1
chk "baseline: a dump from the cache does not wait for anything" '[[ "$(took "$t" 2.0)" == False ]]'
python3 - "$K.lock" <<'PY' &
import fcntl, sys, time
f = open(sys.argv[1], "w")
fcntl.flock(f, fcntl.LOCK_EX)
time.sleep(3.5)
PY
sleep 0.5; t="$(seconds)"
out="$("$BIN" --dump 2>&1)"
chk "data lock held by a command for a few seconds: the app waits for it" '[[ "$(took "$t" 2.0)" == True && "$out" == *"5h=59%/"* ]]'
wait
# The cache entry is stale and a command is busy querying that account: the app must wait for it and use
# what it stored, not start a second query (which, offline, would show an error instead of the numbers).
python3 - "$K" <<'PY'
import json, sys, time
d = json.load(open(sys.argv[1]))
d["work"]["at"] = time.time() - 700
json.dump(d, open(sys.argv[1], "w"))
PY
python3 - "$HOME/.cache/ai-usage" <<'PY' &
import fcntl, json, os, sys, time
d = sys.argv[1]
q = open(f"{d}/claude-query-work.lock", "w")
fcntl.flock(q, fcntl.LOCK_EX)                 # "I am querying work"
time.sleep(3.5)
with open(f"{d}/claude-usage.json.lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    cache = json.load(open(f"{d}/claude-usage.json"))
    cache["work"] = {"at": time.time(), "r": {"h5": {"pct": 77, "resetsAt": int(time.time()) + 7200}, "d7": {"pct": 12, "resetsAt": int(time.time()) + 90000}}}
    json.dump(cache, open(f"{d}/claude-usage.json.tmp", "w"))
    os.replace(f"{d}/claude-usage.json.tmp", f"{d}/claude-usage.json")
PY
sleep 0.5; t="$(seconds)"
out="$("$BIN" --dump 2>&1)"
chk "query lock held by a command: the app waits, then uses that command's result (23% and 88% left)" '[[ "$(took "$t" 2.0)" == True && "$out" == *"5h=23%/"*"7d=88%/"* && "$out" != *HTTP* ]]'
wait
chk "the cache file is still valid JSON with one entry" '[[ "$(j "$K" "sorted(d), d[\"work\"][\"r\"][\"h5\"][\"pct\"]")" == "(['"'"'work'"'"'], 77)" ]]'
echo "== Antigravity: both programs write and read the account records"
# ~/.gemini/agy-accounts/<name>.json is written by whichever program asked agy last, and read by both.
tok() { printf 'x:%s' "$(printf '{"id_token_email":"%s"}' "$1" | base64 | tr -d '\n')"; }
iso() { date -u -r $(( NOW + $1 * 3600 )) +%Y-%m-%dT%H:%M:%SZ; }
asked() { grep -c '^usage$' "$FAKE_AGY_DIR/calls.log" 2>/dev/null || true; }      # how often `agy usage` ran
REC="$HOME/.gemini/agy-accounts"
mkdir -p "$HOME/.local/bin"; ln -sf "$FAKEBIN/agy" "$HOME/.local/bin/agy"          # where the app looks for agy
echo '{"agy": {"order": ["personal", "work"], "weights": {}}}' > "$C"
security add-generic-password -U -s agy-token-personal -a antigravity-unified -w "$(tok personal@example.com)"
security add-generic-password -U -s agy-token-work -a antigravity-unified -w "$(tok work@example.com)"
security add-generic-password -U -s gemini -a antigravity-unified -w "$(tok work@example.com)"      # signed in: work
# The 5-hour window has not started, so agy prints no reset time for it.
printf 'Gemini Models\tFive Hour Limit\t100%%\t\nGemini Models\tWeekly Limit\t70%%\t%s\n' "$(iso 20)" > "$FAKE_AGY_DIR/usage.txt"
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1)"
chk "the app asks agy about the signed-in account (work: 70% of the week left)" '[[ "$out" == *"▶ work"*"Gemini5h=100%/-"*"Gemini7d=70%/"* && "$(asked)" == 1 ]]'
chk "the record the app writes has both fields in every window (no reset time = null)" '[[ "$(j "$REC/work.json" "sorted(sorted(w) for f in d[\"usage\"].values() for w in f.values()), d[\"usage\"][\"gemini\"][\"5h\"][\"resetsAt\"], d[\"name\"]")" == "([['"'left'"', '"'resetsAt'"'], ['"'left'"', '"'resetsAt'"']], None, '"'work'"')" ]]'
out="$(agy-account usage --json 2>&1)"; rc=$?
chk "the commands read the app's record…" '(( rc == 0 )) && [[ "$(echo "$out" | python3 -c "import json,sys; a=[x for x in json.load(sys.stdin)[\"accounts\"] if x[\"name\"]==\"work\"][0]; print(a[\"live\"], a[\"usage\"][\"gemini\"][\"7d\"][\"left\"], a[\"usage\"][\"gemini\"][\"5h\"])")" == "True 70.0 {'"'left'"': 100.0, '"'resetsAt'"': None}" ]]'
chk "…and do not ask agy again within two minutes" '[[ "$(asked)" == 1 ]]'
out="$(AI_USAGE_LANG=en ai-usage 2>&1)"
chk "ai-usage shows it (30% of the week used), with no failed query" '[[ "$out" == *"work · Gemini"*"30%"* && "$out" != *"query failed"* ]]'
out="$(ai-usage pick --tools agy 2>/dev/null)"
chk "ai-usage pick scores it" '[[ "$out" == "agy work" ]]'
# The app up to 1.5 left resetsAt out when there was no reset time. The commands may be newer than the app.
echo "{\"name\": \"work\", \"email\": \"work@example.com\", \"at\": $(date +%s), \"usage\": {\"gemini\": {\"5h\": {\"left\": 100}, \"7d\": {\"left\": 60, \"resetsAt\": $((NOW + 72000))}}}}" > "$REC/work.json"
out="$(AI_USAGE_LANG=en ai-usage 2>&1)"; rc=$?
chk "a record written by an older app (no resetsAt field) is read as well" '(( rc == 0 )) && [[ "$out" == *"work · Gemini"*"40%"* && "$out" != *"query failed"* && "$(asked)" == 1 ]]'
agy-account usage --fresh >/dev/null 2>&1
chk "--fresh asks agy and the commands write the record" '[[ "$(asked)" == 2 && "$(j "$REC/work.json" "d[\"usage\"][\"gemini\"][\"7d\"][\"left\"], d[\"usage\"][\"gemini\"][\"5h\"]")" == "(70.0, {'"'left'"': 100.0, '"'resetsAt'"': None})" ]]'
agy-account switch personal >/dev/null 2>&1
printf 'Gemini Models\tFive Hour Limit\t40%%\t%s\nGemini Models\tWeekly Limit\t90%%\t%s\n' "$(iso 2)" "$(iso 100)" > "$FAKE_AGY_DIR/usage.txt"
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1)"
chk "after switching, the app shows personal live and work from the record the commands wrote" '[[ "$out" == *"▶ personal"*"Gemini5h=40%/"*"Gemini7d=90%/"* && "$out" == *"work  recorded "*"Gemini5h=100%/-"*"Gemini7d=70%/"* ]]'
chk "no temporary files left behind" '[[ -z "$(find "$HOME" -name "*.tmp")" ]]'
finish
