#!/bin/bash
# End to end: the token log. The real commands read made-up session files of Claude Code and Codex, count every
# request once, and name the accounts in them through the native login, the usage query and the status line.
# The status line and the launchers start the scan in the background; a rename carries the records along.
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
out="$(ai-usage tokens --tool agy 2>&1)"; rc=$?
chk "a tool without a token log is refused with the usage" '(( rc != 0 )) && [[ "$out" == *"用法：ai-usage tokens"* ]]'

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
finish
