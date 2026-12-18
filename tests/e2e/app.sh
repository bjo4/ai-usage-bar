#!/bin/bash
# End to end (macOS only): the menu bar app's binary against the same data the commands use.
#   tests/e2e/app.sh <path to the AIUsage executable>
# Checks that the app scores accounts exactly like the commands do, reads the cache the commands write,
# takes the same locks, and shows the token usage the ai-usage command counts. The app runs inside the
# sandbox (CFFIXED_USER_HOME) and cannot go online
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
python3 - "$REPO/tests/score_vectors.json" "$SBX/wrong-wait.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
d["backoffs"][1]["wait"] += 1
json.dump(d, open(sys.argv[2], "w"))
PY
out="$("$BIN" --selftest "$SBX/wrong-wait.json" 2>&1)"; rc=$?
chk "a wait after HTTP 429 that is off by a second is reported" '(( rc == 1 )) && [[ "$out" == *"FAIL backoff"*"1 of "*" checks failed" ]]'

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
echo "== old numbers come with the reason, in the app and in the commands"
# The app cannot go online here: whatever it shows for these accounts comes from the cache and the Keychain.
sent() { if [ -f "$FAKE_CURL_DIR/argv.log" ]; then wc -l < "$FAKE_CURL_DIR/argv.log" | tr -d ' '; else echo 0; fi; }   # requests the commands sent
edit() { python3 -c 'import json, sys, time; d = json.load(open(sys.argv[1])); now = time.time(); exec(sys.argv[2]); json.dump(d, open(sys.argv[1], "w"))' "$K" "$1"; }
# A plan without a 5-hour limit: the answer carries weekly numbers only. The commands store that; the app reads it.
echo sk-ant-oat01-FAKETEAM | claude-usage --add team 2>/dev/null
printf 'HTTP/2 200\nanthropic-ratelimit-unified-status: allowed\nanthropic-ratelimit-unified-7d-utilization: 0.75\nanthropic-ratelimit-unified-7d-reset: %s\n' "$((NOW + 90000))" > "$FAKE_CURL_DIR/claude-sk-ant-oat01-FAKETEAM.headers"
out="$(AI_USAGE_LANG=en claude-usage --fresh team 2>&1)"
chk "the commands: an answer without 5-hour numbers is a plan with no 5-hour limit" '[[ "$out" == *"team"*"no 5-hour limit"*"75%"* && "$(j "$K" "d[\"team\"][\"r\"][\"no5h\"]")" == True && "$(sent)" == 1 ]]'
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1)"
chk "the app shows the same from the cache, not \"0% of 5 hours used\"" '[[ "$out" == *"team"*"5h=none 7d=25%/"* ]]'
# HTTP 429 some minutes ago: both wait until the time stored with the entry, and say why the numbers are old.
edit 'd["work"]["at"] = now - 700; d["work"]["backoff_until"] = now + 1200'
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1)"
chk "the app, waiting after HTTP 429: the last numbers and the reason" '[[ "$out" == *"work"*"5h=23%/"*"7d=88%/"*"[HTTP 429, will ask again later]"* ]]'
out="$(AI_USAGE_LANG=en claude-usage work 2>&1)"
chk "the commands: the same, and nothing is sent" '[[ "$out" == *"work"*"77%"*"12%"*"(11 min old: HTTP 429, will ask again later)"* && "$(sent)" == 1 ]]'
# The native login's token has expired. Only Claude Code renews it: neither program sends it anywhere.
security add-generic-password -U -s "Claude Code-credentials" -a test -w "{\"claudeAiOauth\":{\"accessToken\":\"sk-ant-oat01-FAKENATIVE\",\"refreshToken\":\"x\",\"expiresAt\":$(( (NOW - 3600) * 1000 ))}}"
edit 'd["personal"] = {"at": now - 7200, "r": {"h5": {"pct": 30, "resetsAt": int(now) + 3600}, "d7": {"pct": 40, "resetsAt": int(now) + 90000}}}'
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1)"
chk "the app, expired native login: the last numbers and how to renew it" '[[ "$out" == *"personal"*"5h=70%/"*"7d=60%/"*"[login token expired; run claude-as personal once to renew it]"* ]]'
out="$(AI_USAGE_LANG=en claude-usage personal 2>&1)"
chk "the commands: the same, and nothing is sent" '[[ "$out" == *"personal"*"30%"*"40%"*"(120 min old: login token expired; run claude-as personal once to renew it)"* && "$(sent)" == 1 ]]'
out="$(AI_USAGE_LANG=en ai-usage 2>&1)"
chk "ai-usage shows all three" '[[ "$out" == *"personal"*"login token expired; run claude-as personal once to renew it"* && "$out" == *"work"*"HTTP 429, will ask again later"* && "$out" == *"team"*"no 5-hour limit"* && "$(sent)" == 1 ]]'
chk "the login in the Keychain was only read" '[[ "$(secret "Claude Code-credentials")" == *"sk-ant-oat01-FAKENATIVE"*"\"refreshToken\":\"x\""* ]]'
# Versions before this one tried the expired token every 15 minutes and were told HTTP 429 each time, so a
# wait is usually pending as well. "Expired" is the reason to show: it is the one the user can act on.
edit 'd["personal"]["backoff_until"] = now + 1200'
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1 | grep " personal ")"
chk "the app, expired and waiting after a 429: the reason shown is the expired token" '[[ "$out" == *"5h=70%/"*"[login token expired; run claude-as personal once to renew it]"* && "$out" != *429* ]]'
out="$(AI_USAGE_LANG=en claude-usage personal 2>&1 | grep " personal ")"
chk "the commands: the same" '[[ "$out" == *"login token expired; run claude-as personal once to renew it"* && "$out" != *429* && "$(sent)" == 1 ]]'
security delete-generic-password -s "Claude Code-credentials" >/dev/null 2>&1
edit 'del d["personal"]'
# "allowed_warning" means close to a limit and still usable: numbers as usual, and still in the running.
edit 'd["near"] = {"at": now, "r": {"h5": {"pct": 20, "resetsAt": int(now) + 7200}, "d7": {"pct": 88, "resetsAt": int(now) + 3600}, "status": "allowed_warning", "no5h": False}}'
echo sk-ant-oat01-FAKENEAR | claude-usage --add near 2>/dev/null
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1 | grep " near ")"
chk "the app shows an account with a warning like any other (it was shown as failed)" '[[ "$out" == *"5h=80%/"*"7d=12%/"* && "$out" != *"status"* ]]'
out="$(claude-usage --pick near work 2>/dev/null)"
chk "claude-auto can pick it (12% of the week left, reset in an hour)" '[[ "$out" == near ]]'
edit 'd["near"]["r"]["status"] = "rejected"'
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1 | grep " near ")"; pick="$(claude-usage --pick near work 2>/dev/null)"
chk "a rejected account is still reported as that, and not picked" '[[ "$out" == *"status rejected"* && "$pick" != near && "$(sent)" == 1 ]]'
edit 'del d["near"]'
security delete-generic-password -s claude-token-near >/dev/null 2>&1
# While an account is in use only the status line feeds its entry, and that data cannot say whether the plan
# has a 5-hour limit. Whoever reads such an entry asks once; when that fails, the fresh numbers are shown as
# they are and nobody asks again for an hour.
edit 'd["team"] = {"at": now, "r": {"d7": {"pct": 75, "resetsAt": int(now) + 90000}}}'
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1 | grep " team ")"; asked1="$(j "$K" "d[\"team\"][\"asked5h\"]")"
chk "the app (offline) could not ask about the plan: fresh numbers, no error, and a note of when it tried" '[[ "$out" == *"5h=100%/- 7d=25%/"* && "$out" != *HTTP* && "$asked1" == [0-9]* ]]'
"$BIN" --dump >/dev/null 2>&1
out="$(AI_USAGE_LANG=en claude-usage team 2>&1)"
chk "neither the app nor the commands try again within the hour" '[[ "$(j "$K" "d[\"team\"][\"asked5h\"]")" == "$asked1" && "$(sent)" == 1 && "$out" != *"no 5-hour limit"* ]]'
edit 'd["team"]["asked5h"] = now - 3700'
out="$(AI_USAGE_LANG=en claude-usage team 2>&1)"
chk "an hour later the commands ask, and the answer is stored" '[[ "$out" == *"team"*"no 5-hour limit"* && "$(sent)" == 2 && "$(j "$K" "d[\"team\"][\"r\"][\"no5h\"]")" == True ]]'
echo '{"rate_limits":{"seven_day":{"used_percentage":76,"resets_at":'$((NOW+90000))'}}}' | AI_USAGE_ACCOUNT=team ai-usage statusline >/dev/null
out="$(AI_USAGE_LANG=en "$BIN" --dump 2>&1)"
chk "the status line keeps the answer, and the app reads it (no 5-hour limit, 24% of the week left)" '[[ "$out" == *"team"*"5h=none 7d=24%/"* && "$(sent)" == 2 ]]'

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

echo "== tokens: the app shows what the ai-usage command counts"
# The app does not read session files itself: it runs `ai-usage tokens --days 30 --json` and adds up the rows.
P="$HOME/.claude/projects/-work-app"; mkdir -p "$P"
A1=aaaaaaaa-0000-4000-8000-000000000001; O1=0a0a0a0a-0000-4000-8000-000000000001
echo "{\"oauthAccount\": {\"accountUuid\": \"$A1\", \"organizationUuid\": \"$O1\"}}" > "$HOME/.claude.json"
msg() {         # message id, model, output tokens, how many days ago
  python3 -c 'import json, sys, time
t = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - int(sys.argv[4]) * 86400))
print(json.dumps({"type": "assistant", "timestamp": t, "message": {"id": sys.argv[1], "model": sys.argv[2],
                  "usage": {"input_tokens": 0, "output_tokens": int(sys.argv[3])}}}))' "$@"
}
# personal: Opus today ($20), 3 days ago ($10) and 40 days ago; Sonnet 10 days ago ($10); a model without a price today
{ echo "{\"type\":\"session-owner\",\"accountUuid\":\"$A1\",\"organizationUuid\":\"$O1\",\"sessionId\":\"s1\"}"
  msg m1 claude-opus-5-5 1000000 0; msg m2 claude-opus-5-5 500000 3; msg m3 claude-sonnet-5-5 1000000 10
  msg m4 claude-opus-5-5 1000000 40; msg m5 some-new-model 7 0; } > "$P/s1.jsonl"
msg m6 claude-opus-5-5 100000 0 > "$P/s2.jsonl"                                   # nobody knows whose: $2 today
# Antigravity, signed in as personal@example.com (saved as "personal" above): Neon today ($15)
python3 "$REPO/tests/agy_files.py" "$HOME" log "$(python3 -c 'import time; print(time.strftime("%Y%m%d_%H%M%S", time.localtime(time.time() - 3000)))')" personal@example.com
python3 "$REPO/tests/agy_files.py" "$HOME" conv c1 0 $(( $(date +%s) - 600 )) r1:gemini-4-neon:0:0:1000000
printf '#!/bin/sh\necho "$*" >> "%s/cli.log"\nexec "%s/ai-usage" "$@"\n' "$SBX" "$BIN_DIR" > "$SBX/cli"; chmod +x "$SBX/cli"
printf '#!/bin/sh\necho "ai-usage: cannot open the token log" >&2\nexit 2\n' > "$SBX/broken-cli"; chmod +x "$SBX/broken-cli"
# up to 1.6 there was no `tokens`: the command printed its help instead
printf '#!/bin/sh\n[ "$1" = --version ] && { echo "ai-usage 1.6.0"; exit 0; }\necho "See the usage of every account at once"\nexit 2\n' > "$SBX/old-cli"; chmod +x "$SBX/old-cli"
printf '#!/bin/sh\necho "this is not JSON"\n' > "$SBX/odd-cli"; chmod +x "$SBX/odd-cli"
tok() {         # the token part of the app's dump: language, command to run (default: the real one, logged)
  env -u AI_USAGE_NO_TOKEN_LOG AI_USAGE_LANG="${1:-en}" AI_USAGE_CLI="${2:-$SBX/cli}" "$BIN" --dump 2>&1 | sed -n '/^== Tokens/,$p'
}
cli_cost() {    # what the command itself says the last N days cost
  ai-usage tokens --days "$1" --json | python3 -c 'import json, sys; print("$%.2f" % sum(r["cost"] or 0 for r in json.load(sys.stdin)["rows"]))'
}
out="$(AI_USAGE_CLI="$SBX/cli" "$BIN" --dump 2>&1)"
chk "with the token log switched off (AI_USAGE_NO_TOKEN_LOG) the app does not run the command" '[[ "$out" == *"== Tokens: off"* && ! -e "$SBX/cli.log" ]]'
out="$(tok en)"
chk "the app ran: ai-usage tokens --days 30 --json" '[[ "$(cat "$SBX/cli.log")" == "tokens --days 30 --json" ]]'
chk "today, 7 days and 30 days add up to what the command says → $(echo "$out" | grep -E "^ +(today|7d|30d) [$]" | tr -s " " | cut -d" " -f2-3 | tr "\n" " ")" \
  '[[ "$out" == *" today \$37.00 "* && "$out" == *" 7d \$47.00 "* && "$out" == *" 30d \$57.00 "* && "$(cli_cost 1) $(cli_cost 7) $(cli_cost 30)" == "\$37.00 \$47.00 \$57.00" ]]'
chk "tokens and requests are added up too (30 days: 6 requests, 3,600,007 output tokens)" '[[ "$(echo "$out" | grep "^ *30d \\$")" == *"requests=6 in=0 cached=0 out=3600007"* ]]'
chk "a model without a price is left out of the amount and marked" '[[ "$(echo "$out" | grep "^ *today \\$")" == *"unpriced"* && "$(echo "$out" | grep "^ *30d Claude / personal / some-new-model ")" == *" - requests=1"* ]]'
chk "per tool, account and model" '[[ "$out" == *" 30d Claude \$42.00 "* && "$out" == *" 30d Claude / personal \$40.00 "* && "$out" == *" 30d Claude / personal / claude-opus-5-5 \$30.00 "* && "$out" == *" 7d Claude / personal / claude-opus-5-5 \$30.00 "* && "$out" == *" today Claude / personal \$20.00 "* ]]'
chk "Antigravity's usage is under the account that was signed in" '[[ "$out" == *" 30d Antigravity / personal \$15.00 "* && "$out" == *" 30d Antigravity / personal / gemini-4-neon \$15.00 "* ]]'
chk "the account nobody knows is named in the app's language: English" '[[ "$out" == *" 30d Claude / unknown \$2.00 "* ]]'
out="$(tok zh)"
chk "…and Chinese" '[[ "$out" == *" 30d Claude / 未知 \$2.00 "* ]]'
out="$(tok en /nonexistent/ai-usage)"
chk "without the command the app says it is missing" '[[ "$out" == "== Tokens: the ai-usage command is not installed" ]]'
out="$(tok zh /nonexistent/ai-usage)"
chk "…in Chinese too" '[[ "$out" == "== Tokens: 沒有安裝 ai-usage 指令" ]]'
out="$(env -u AI_USAGE_NO_TOKEN_LOG AI_USAGE_LANG=en AI_USAGE_CLI="$SBX/broken-cli" "$BIN" --dump 2>&1)"
chk "a command that fails: the app gives its last words and still shows the accounts" '[[ "$out" == *"== Tokens: failed (ai-usage: cannot open the token log)"* && "$out" == *"== Claude"*"personal"* ]]'
out="$(tok en "$SBX/old-cli")"
chk "a command from before the token log: the app says which version it found and which it needs → $out" '[[ "$out" == "== Tokens: failed (the ai-usage command is version 1.6.0; token usage needs 1.7.0 or newer, please update it)" ]]'
out="$(tok en "$SBX/odd-cli")"
chk "an answer that is not JSON is a failure, not zero" '[[ "$out" == "== Tokens: failed ("*")" ]]'
cp "$C" "$SBX/config.keep"; echo '{"token_log": false}' > "$C"; rm -f "${SBX:?}/cli.log"
out="$(tok en)"
chk "\"token_log\": false in the config file switches it off in the app as well" '[[ "$out" == "== Tokens: off" && ! -e "$SBX/cli.log" ]]'
cp "$SBX/config.keep" "$C"
chk "no temporary files left behind" '[[ -z "$(find "$HOME" -name "*.tmp")" ]]'
finish
