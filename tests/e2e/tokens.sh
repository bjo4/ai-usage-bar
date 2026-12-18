#!/bin/bash
# End to end: the token log. The real commands read made-up session files of Claude Code and Codex, count every
# request once, and name the accounts in them through the native login, the usage query and the status line.
# The status line and the launchers start the scan in the background; a rename carries the records along.
# Antigravity's conversation files (SQLite + protobuf, built by tests/agy_files.py) are read the same way.
. "$(dirname "$0")/lib.sh"
sandbox_setup
export TZ=UTC
SH="$(command -v zsh >/dev/null && echo zsh || echo bash)"
DB="$L/tokens.db"
STAMP="$HOME/.cache/ai-usage/token-scan"
OUT="$SBX/tokens.json"
T="$(date -u +%Y-%m-%d)T00:00:01.000Z"
P="$HOME/.claude/projects/-work-app"
S1=11111111-1111-4111-8111-111111111111; S2=22222222-2222-4222-8222-222222222222; S3=33333333-3333-4333-8333-333333333333
A1=aaaaaaaa-0000-4000-8000-000000000001; O1=0a0a0a0a-0000-4000-8000-000000000001      # the native login
A2=bbbbbbbb-0000-4000-8000-000000000002; O2=0b0b0b0b-0000-4000-8000-000000000002      # stored as "work"
A3=cccccccc-0000-4000-8000-000000000003; O3=0c0c0c0c-0000-4000-8000-000000000003      # stored as "team"

owner() { echo "{\"type\":\"session-owner\",\"accountUuid\":\"$1\",\"organizationUuid\":\"$2\",\"sessionId\":\"$3\"}"; }
msg() {         # message id, model, output tokens
  echo "{\"type\":\"assistant\",\"timestamp\":\"$T\",\"message\":{\"id\":\"$1\",\"model\":\"$2\",\"usage\":{\"input_tokens\":0,\"output_tokens\":$3}}}"
}
rows() {        # account:model:requests:cost of every row `ai-usage tokens --json` printed, on one line
  j "$OUT" '" ".join("%s:%s:%d:%.2f" % (r["account"], r["model"], r["requests"], r["cost"]) for r in d["rows"])'
}
recorded() {    # output tokens in the database so far (read without going through the command)
  python3 -c 'import sqlite3, sys
print(sqlite3.connect("file:" + sys.argv[1] + "?mode=ro", uri=True).execute("select coalesce(sum(out), 0) from usage").fetchone()[0])' "$DB" 2>/dev/null
}
wait_for() { local i; for i in $(seq 1 50); do [ "$(recorded)" = "$1" ] && return 0; sleep 0.2; done; return 1; }
probes() { grep -c "/v1/messages" "$FAKE_CURL_DIR/argv.log" 2>/dev/null || true; }
headers() {     # token, organization id ("" = the answer does not carry one)
  { printf 'HTTP/2 200\nanthropic-ratelimit-unified-status: allowed\nanthropic-ratelimit-unified-5h-utilization: 0.25\n'
    printf 'anthropic-ratelimit-unified-5h-reset: 2000000000\n'
    [ -n "$2" ] && printf 'anthropic-organization-id: %s\n' "$2"; } > "$FAKE_CURL_DIR/claude-$1.headers"
}

cat > "$C" <<'J'
{ "claude": { "default": "personal", "order": ["personal", "work", "team"], "weights": {} } }
J
echo "{\"oauthAccount\": {\"accountUuid\": \"$A1\", \"organizationUuid\": \"$O1\"}}" > "$HOME/.claude.json"
echo "sk-ant-oat01-FAKE-work-000" | claude-usage --add work 2>/dev/null
headers sk-ant-oat01-FAKE-work-000 "$O2"
mkdir -p "$P/$S1/subagents" "$HOME/.codex/sessions/2026/12"
echo '{"tokens": {"access_token": "native", "account_id": "acct-1"}}' > "$HOME/.codex/auth.json"
{ owner "$A1" "$O1" "$S1"; msg m1 claude-opus-5-5 1000000; msg m1 claude-opus-5-5 1000000; } > "$P/$S1.jsonl"
{ msg s1 claude-sonnet-5-5 100000; msg m1 claude-opus-5-5 1000000; } > "$P/$S1/subagents/agent-a1.jsonl"
{ owner "$A2" "$O2" "$S2"; msg m2 claude-fable-5-2 100000; } > "$P/$S2.jsonl"
cat > "$HOME/.codex/sessions/2026/12/rollout-1.jsonl" <<J
{"timestamp":"$T","type":"session_meta","payload":{"id":"c1","creator_account_id":"acct-1","creator_user_id":"user-1"}}
{"timestamp":"$T","type":"token_usage_record","payload":{"response_id":"r1","model":"gpt-6.3-astra","usage":{"input_tokens":100000,"cached_input_tokens":0,"output_tokens":10000}}}
J

echo "== ai-usage tokens reads the session files"
ai-usage tokens --json > "$OUT"; rc=$?
got="$(rows)"
chk "every request once, each under its account, with the API price → $got" '(( rc == 0 )) && [[ "$got" == "personal:claude-opus-5-5:1:20.00 personal:claude-sonnet-5-5:1:1.00 work:claude-fable-5-2:1:4.00 personal:gpt-6.3-astra:1:1.20" ]]'
chk "the account nobody could name was asked once for its usage, which told its organization" '[[ "$(probes)" == 1 ]]'
chk "the token never appears in the arguments of curl" '! grep -q "sk-ant" "$FAKE_CURL_DIR/argv.log"'
chk "the database is private" '[[ "$(python3 -c "import os,sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777))" "$DB")" == 0o600 ]]'
chk "--path prints where it is" '[[ "$(ai-usage tokens --path)" == "$DB" ]]'
out="$(ai-usage tokens)"
chk "the table: total \$26.20, no unknown account → $(echo "$out" | grep 合計 | tr -s ' ')" '[[ "$(echo "$out" | grep 合計 | awk "{print \$NF}")" == "\$26.20" && "$out" != *未知* && "$out" == *"Claude Code"*Codex* ]]'
chk "nobody was asked again" '[[ "$(probes)" == 1 ]]'
out="$(AI_USAGE_LANG=en ai-usage tokens --daily)"
chk "in English, one row per day" '[[ "$(echo "$out" | grep Total | awk "{print \$NF}")" == "\$26.20" && "$out" == *"last 7 days"* && "$out" != *合計* ]]'
out="$(ai-usage tokens --tool nope 2>&1)"; rc=$?
chk "a tool that does not exist is refused with the usage" '(( rc != 0 )) && [[ "$out" == *"用法：ai-usage tokens"*"claude|codex|agy"* ]]'

echo "== the status line notes the session and starts a scan in the background"
echo "sk-ant-oat01-FAKE-team-111" | claude-usage --add team 2>/dev/null
headers sk-ant-oat01-FAKE-team-111 ""
{ owner "$A3" "$O3" "$S3"; msg m3 claude-sonnet-5-5 200000; } > "$P/$S3.jsonl"
msg m9 claude-opus-5-5 500000 >> "$P/$S1.jsonl"
out="$(echo "{\"session_id\": \"$S3\"}" | env -u AI_USAGE_NO_TOKEN_LOG AI_USAGE_ACCOUNT=team ai-usage statusline)"
chk "the status line is shown as before → $out" '[[ "$out" == "● team "* ]]'
chk "the session is noted as team" '[[ "$(j "$L/claude-sessions.json" "d[\"$S3\"][\"n\"]")" == team ]]'
chk "the new requests reach the database without running any command" 'wait_for 1910000'
msg m10 claude-opus-5-5 5 >> "$P/$S1.jsonl"
echo '{}' | env -u AI_USAGE_NO_TOKEN_LOG AI_USAGE_ACCOUNT=team ai-usage statusline >/dev/null
sleep 1
chk "a second scan is not started within a few minutes" '[[ "$(recorded)" == 1910000 ]]'
ai-usage tokens --json > "$OUT"
got="$(rows)"
chk "team is named through its session (its usage query tells no organization) → $got" '[[ "$got" == "personal:claude-opus-5-5:3:30.00 personal:claude-sonnet-5-5:1:1.00 team:claude-sonnet-5-5:1:2.00 work:claude-fable-5-2:1:4.00 personal:gpt-6.3-astra:1:1.20" ]]'
chk "still nobody was asked again" '[[ "$(probes)" == 1 ]]'

echo "== the launchers start a scan too; the switches turn it off"
rm -f "${STAMP:?}"; msg m11 claude-opus-5-5 5 >> "$P/$S1.jsonl"
out="$(env -u AI_USAGE_NO_TOKEN_LOG "$SH" -c 'ai-usage as claude work -p hi' 2>&1)"
chk "claude-as opens the tool as before → $out" '[[ "$out" == "CLAUDE acct=work tok=sk-ant-oat01-FAKE-work-000 args=-p hi" ]]'
chk "and the usage left by earlier sessions is recorded" 'wait_for 1910010'
rm -f "${STAMP:?}"
echo '{}' | ai-usage statusline >/dev/null
chk "AI_USAGE_NO_TOKEN_LOG=1: no scan" '[[ ! -e "$STAMP" ]]'
cp "$C" "$SBX/config.keep"
echo '{ "claude": { "default": "personal", "order": ["personal", "work", "team"] }, "token_log": false }' > "$C"
echo '{}' | env -u AI_USAGE_NO_TOKEN_LOG ai-usage statusline >/dev/null
chk "\"token_log\": false in the config file: no scan" '[[ ! -e "$STAMP" ]]'
cp "$SBX/config.keep" "$C"

echo "== a rename carries the token records"
out="$(claude-usage --rename work office 2>&1)"; rc=$?
chk "claude-usage --rename work office mentions the token log → $out" '(( rc == 0 )) && [[ "$out" == *"token 記錄"* ]]'
ai-usage tokens --json > "$OUT"
got="$(rows)"
chk "the records are under office, none under work → $got" '[[ "$got" == *"office:claude-fable-5-2:1:4.00"* && "$got" != *work:* ]]'
out="$(claude-usage --rename team crew 2>&1)"
ai-usage tokens --json > "$OUT"
got="$(rows)"
chk "an account named through its session follows a rename as well → $got" '[[ "$got" == *"crew:claude-sonnet-5-5:1:2.00"* && "$got" != *team:* ]]'

echo "== Antigravity (experimental): its conversation files, and the logs that tell who was signed in"
agy_files() { python3 "$REPO/tests/agy_files.py" "$HOME" "$@"; }
stamp() { python3 -c 'import sys, time; print(time.strftime("%Y%m%d_%H%M%S", time.gmtime(int(sys.argv[1]))))' "$1"; }
agy_rows() {    # account:model:requests:cost of the Antigravity rows, on one line
  j "$OUT" '" ".join("%s:%s:%d:%s" % (r["account"], r["model"], r["requests"], "none" if r["cost"] is None else "%.2f" % r["cost"]) for r in d["rows"])'
}
sum_of() { cat "$1" | cksum; }
NOW="$(date +%s)"
AGY_DB="$HOME/.gemini/antigravity-cli/conversations/c1.db"
agy_files log "$(stamp $((NOW - 3000)))" one@example.com
agy_files record home one@example.com
agy_files conv c0 0 $((NOW - 3600)) r0:gemini-4-neon:0:0:1000000                       # before the first log
agy_files conv c1 0 $((NOW - 600)) r1:gemini-4-neon:1000000:2000000:100000 r2:claude-sonnet-5-5-high:0:0:1000000 r3:gemini-4-argon-trial:0:0:5
before="$(sum_of "$AGY_DB")"
ai-usage tokens --tool agy --json > "$OUT"; rc=$?
got="$(agy_rows)"
chk "each request under whoever was signed in, at the API price → $got" '(( rc == 0 )) && [[ "$got" == *"home:claude-sonnet-5-5-high:1:10.00"* && "$got" == *"home:gemini-4-argon-trial:1:none"* && "$got" == *"home:gemini-4-neon:1:4.80"* ]]'
chk "a request from before the first log has no account" '[[ "$got" == *"未知:gemini-4-neon:1:15.00"* ]]'
chk "Antigravity's file is exactly as it was, and nothing was left next to it" '[[ "$(sum_of "$AGY_DB")" == "$before" && "$(ls "$HOME/.gemini/antigravity-cli/conversations" | tr "\n" " ")" == "c0.db c1.db " ]]'
chk "neither the address nor any conversation text reached the database" '! grep -a -q -e "example.com" -e "SECRET" "$DB"'
agy_files conv c1 3 $((NOW - 600)) r4:gemini-4-neon:0:0:1000000
touch "$AGY_DB-journal"
ai-usage tokens --tool agy --json > "$OUT"
chk "a file Antigravity is writing is left alone → $(agy_rows)" '[[ "$(agy_rows)" == *"home:gemini-4-neon:1:4.80"* ]]'
rm -f "${AGY_DB:?}-journal"
ai-usage tokens --tool agy --json > "$OUT"
chk "and read once it is saved: the new request is added, the old ones are not counted again → $(agy_rows)" '[[ "$(agy_rows)" == *"home:gemini-4-neon:2:19.80"* && "$(agy_rows)" == *"home:claude-sonnet-5-5-high:1:10.00"* ]]'
out="$(ai-usage tokens --tool agy)"
chk "the table has an Antigravity section and says the numbers are experimental" '[[ "$out" == *"Antigravity"*"claude-sonnet-5-5-high"* && "$out" == *"試驗性"* && "$(echo "$out" | grep 合計 | awk "{print \$NF}")" == "\$44.80" ]]'
agy_files log "$(stamp $((NOW - 300)))" two@example.com
agy_files conv c2 0 $((NOW - 60)) r5:gemini-4-neon:0:0:1000000
ai-usage tokens --tool agy --json > "$OUT"
got="$(agy_rows)"
chk "after another address signs in, requests go to it; not saved under a name, it shows part of a hash → $got" '[[ "$got" == *"未知·"??????":gemini-4-neon:1:15.00"* && "$got" == *"home:gemini-4-neon:2:19.80"* ]]'
agy_files record work two@example.com
ai-usage tokens --tool agy --json > "$OUT"
got="$(agy_rows)"
chk "once that login is saved as an account, its requests carry the name → $got" '[[ "$got" == *"work:gemini-4-neon:1:15.00"* && "$got" != *"未知·"* ]]'
finish
