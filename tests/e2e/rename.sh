#!/bin/bash
# End to end: renaming accounts (Claude Code and Codex). A rename has to move the login, the config entries,
# the cache, the current-account marker and the usage log together, and change nothing when it is refused.
. "$(dirname "$0")/lib.sh"
sandbox_setup
SH="$(command -v zsh >/dev/null && echo zsh || echo bash)"
PY="$(command -v python3)"

cat > "$C" <<'J'
{
  "claude": {
    "default": "personal",
    "order": ["personal", "work", "team"],
    "weights": { "personal": 1, "work": 5, "team": 10 }
  },
  "codex": {
    "default": "personal",
    "order": ["personal", "work"],
    "weights": { "personal": 1, "work": 5 }
  },
  "agy": {
    "order": ["personal", "work"],
    "weights": {}
  }
}
J
echo "sk-ant-oat01-FAKE-work-000" | claude-usage --add work 2>/dev/null
echo "sk-ant-oat01-FAKE-team-111" | claude-usage --add team 2>/dev/null
K="$HOME/.cache/ai-usage/claude-usage.json"
cat > "$K" <<J
{"personal": {"at": $NOW, "r": {"h5": {"pct": 2.0, "resetsAt": $((NOW+3600))}, "d7": {"pct": 20.0, "resetsAt": $((NOW+86400))}}},
 "work": {"at": $NOW, "r": {"h5": {"pct": 41.0, "resetsAt": $((NOW+3600))}, "d7": {"pct": 37.0, "resetsAt": $((NOW+86400))}}, "backoff_until": 5},
 "team": {"at": $NOW, "r": {"h5": {"pct": 9.0, "resetsAt": $((NOW+3600))}, "d7": {"pct": 60.0, "resetsAt": $((NOW+86400))}}}}
J
echo work > "$HOME/.claude/.current-account"
cat > "$L/usage-2026-11.jsonl" <<J
{"t": 1, "tool": "claude", "account": "work", "h5": 10.0, "h5_reset": 5, "d7": 3.0, "d7_reset": 9, "src": "cli"}
{"t":2,"tool":"claude","account":"work","h5":11,"src":"app"}
{"t": 3, "tool": "claude", "account": "team", "h5": 1.0, "src": "cli"}
this line is not json
{"t": 4, "tool": "codex", "account": "work", "h5": 7.0, "src": "cli"}
J
cat > "$L/usage-2026-12.jsonl" <<J
{"t": 5, "tool": "agy", "account": "work", "family": "gemini", "h5": 7.0, "src": "cli"}
{"t": 6, "tool": "claude", "account": "work", "h5": 41.0, "d7": 37.0, "src": "statusline"}
J
echo '{"claude/work": {"t": 6, "sig": [41.0, 37.0]}, "claude/team": {"t": 3, "sig": [1.0, null]}, "codex/work": {"t": 4, "sig": [7.0, null]}, "agy/work/gemini": {"t": 5, "sig": [7.0, null]}}' > "$L/last.json"
echo '{"at": 1}' > "$HOME/.cache/ai-usage/overview.json"

echo "== Claude: refused renames change nothing"
snap() { cat "$C" "$K" "$L"/usage-*.jsonl "$L/last.json" | cksum; secret_names claude-token-; }
before="$(snap)"
for args in "nope x" "work team" "work personal" "work work" "work" "work a b" "work bad/name" "work .hidden" "work -x" "work 'a b'" "work 'a\"b'"; do
  out="$(eval "claude-usage --rename $args" 2>&1)"; rc=$?
  chk "refused: --rename $args  →  $out" '(( rc != 0 ))'
done
if [ "$OS" = Darwin ]; then
  out="$(claude-usage --rename work 團隊 2>&1)"; rc=$?
  chk "refused on macOS (the Keychain cannot list non-ASCII names): --rename work 團隊" '(( rc != 0 ))'
fi
cp "$C" "$SBX/config.good"; echo '{ "claude": { broken' > "$C"
out="$(claude-usage --rename work office 2>&1)"; rc=$?
chk "refused while the config file is broken; the token stays where it was" '(( rc != 0 )) && has_secret claude-token-work && ! has_secret claude-token-office'
cp "$SBX/config.good" "$C"
chk "nothing changed after all the refusals" '[[ "$(snap)" == "$before" ]]'

echo "== Claude: work → office"
out="$(claude-usage --rename work office 2>&1)"; rc=$?
echo "  output: $out"
chk "exit 0" '(( rc == 0 ))'
chk "the token is stored under the new name with the same value" '[[ "$(secret claude-token-office)" == sk-ant-oat01-FAKE-work-000 ]]'
chk "the old name is gone, the other account is untouched" '! has_secret claude-token-work && [[ "$(secret claude-token-team)" == sk-ant-oat01-FAKE-team-111 ]]'
chk "--list = personal office team" '[[ "$(claude-usage --list | tr "\n" " ")" == "personal office team " ]]'
chk "--token works for office and fails for work" '[[ "$(claude-usage --token office)" == sk-ant-oat01-FAKE-work-000 ]] && ! claude-usage --token work >/dev/null 2>&1'
chk "config: claude.order" '[[ "$(j "$C" "d[\"claude\"][\"order\"]")" == "['"'"'personal'"'"', '"'"'office'"'"', '"'"'team'"'"']" ]]'
chk "config: claude.weights keeps its order" '[[ "$(j "$C" "list(d[\"claude\"][\"weights\"].items())")" == "[('"'"'personal'"'"', 1), ('"'"'office'"'"', 5), ('"'"'team'"'"', 10)]" ]]'
chk "config: claude.default unchanged; codex / agy entries called work untouched" '[[ "$(j "$C" "d[\"claude\"][\"default\"], d[\"codex\"][\"order\"], d[\"codex\"][\"weights\"], d[\"agy\"][\"order\"]")" == "('"'"'personal'"'"', ['"'"'personal'"'"', '"'"'work'"'"'], {'"'"'personal'"'"': 1, '"'"'work'"'"': 5}, ['"'"'personal'"'"', '"'"'work'"'"'])" ]]'
chk "config: the file keeps its layout (order still on one line)" 'grep -q "\"order\": \[\"personal\", \"office\", \"team\"\]" "$C"'
chk "cache: moved to office with its back-off, work is gone" '[[ "$(j "$K" "sorted(d), d[\"office\"][\"r\"][\"d7\"][\"pct\"], d[\"office\"][\"backoff_until\"]")" == "(['"'"'office'"'"', '"'"'personal'"'"', '"'"'team'"'"'], 37.0, 5)" ]]'
chk "current-account marker = office" '[[ "$(cat "$HOME/.claude/.current-account")" == office ]]'
chk "log: the three claude/work records now say office" '[[ "$(cat "$L"/usage-*.jsonl | grep -c "\"account\": \"office\"")" == 3 && "$(cat "$L"/usage-*.jsonl | grep claude | grep -c work)" == 0 ]]'
chk "log: codex/work, agy/work, team and the broken line are kept as they were" '[[ "$(grep -c "\"tool\": \"codex\", \"account\": \"work\"" "$L/usage-2026-11.jsonl")" == 1 && "$(grep -c "\"tool\": \"agy\", \"account\": \"work\"" "$L/usage-2026-12.jsonl")" == 1 && "$(grep -c "this line is not json" "$L/usage-2026-11.jsonl")" == 1 && "$(grep -c "\"account\": \"team\"" "$L/usage-2026-11.jsonl")" == 1 ]]'
chk "log: same number of lines (5 + 2)" '[[ "$(wc -l < "$L/usage-2026-11.jsonl" | tr -d " ")" == 5 && "$(wc -l < "$L/usage-2026-12.jsonl" | tr -d " ")" == 2 ]]'
chk "last.json: the key moved, the others did not" '[[ "$(j "$L/last.json" "sorted(d), d[\"claude/office\"][\"t\"]")" == "(['"'"'agy/work/gemini'"'"', '"'"'claude/office'"'"', '"'"'claude/team'"'"', '"'"'codex/work'"'"'], 6)" ]]'
chk "the overview cache is dropped" '[[ ! -e "$HOME/.cache/ai-usage/overview.json" ]]'
chk "renamed.json = {claude: {work: office}}" '[[ "$(j "$L/renamed.json" "d")" == "{'"'"'claude'"'"': {'"'"'work'"'"': '"'"'office'"'"'}}" ]]'

echo "== Claude: a session started before the rename (AI_USAGE_ACCOUNT=work)"
IN='{"rate_limits":{"five_hour":{"used_percentage":55,"resets_at":'$((NOW+3000))'},"seven_day":{"used_percentage":38,"resets_at":'$((NOW+80000))'}}}'
out="$(echo "$IN" | AI_USAGE_ACCOUNT=work ai-usage statusline)"
chk "the status line shows office (no ?) → $out" '[[ "$out" == "● office 5h 55% 7d 38%"* ]]'
chk "its numbers go into the cache under office; work does not come back" '[[ "$(j "$K" "sorted(d), d[\"office\"][\"r\"][\"h5\"][\"pct\"]")" == "(['"'"'office'"'"', '"'"'personal'"'"', '"'"'team'"'"'], 55.0)" ]]'
chk "and into the log under office" '[[ "$(tail -1 "$L"/usage-$(date +%Y-%m).jsonl | python3 -c "import json,sys; r=json.loads(sys.stdin.read()); print(r[\"account\"], r[\"src\"], r[\"h5\"])")" == "office statusline 55.0" ]]'

echo "== Claude: renaming the native login (personal → home)"
out="$(claude-usage --rename personal home 2>&1)"; rc=$?
chk "exit 0 and --default = home → $out" '(( rc == 0 )) && [[ "$(claude-usage --default)" == home ]]'
chk "--list = home office team" '[[ "$(claude-usage --list | tr "\n" " ")" == "home office team " ]]'
chk "config: default, order and weights" '[[ "$(j "$C" "d[\"claude\"][\"default\"], d[\"claude\"][\"order\"], list(d[\"claude\"][\"weights\"])")" == "('"'"'home'"'"', ['"'"'home'"'"', '"'"'office'"'"', '"'"'team'"'"'], ['"'"'home'"'"', '"'"'office'"'"', '"'"'team'"'"'])" ]]'
chk "no token was created or removed" '[[ "$(secret_names claude-token-)" == "claude-token-office claude-token-team " ]]'
chk "cache: personal → home" '[[ "$(j "$K" "sorted(d)")" == "['"'"'home'"'"', '"'"'office'"'"', '"'"'team'"'"']" ]]'

echo "== Claude: chains of renames"
claude-usage --rename office hq 2>/dev/null
r() { python3 -c "import sys; sys.path.insert(0, '$REPO/src'); from ai_usage_bar.common import renamed; print(renamed('claude', sys.argv[1]))" "$1"; }
chk "work → office → hq: both old names lead to hq" '[[ "$(r work) $(r office) $(r hq) $(r team) $(r personal)" == "hq hq hq team home" ]]'
claude-usage --rename hq work 2>/dev/null
chk "back to work: work is a real account again and is not redirected" '[[ "$(r work) $(r office) $(r hq)" == "work work work" ]]'
echo "sk-ant-oat01-FAKE-new-222" | claude-usage --add office 2>/dev/null
chk "a new account called office cancels the old redirect" '[[ "$(r office)" == office && "$(r hq)" == work ]]'
out="$(echo "sk-ant-oat01-FAKE" | claude-usage --add 'a"b' 2>&1)"; rc=$?
chk "adding an account with an invalid name is refused → $out" '(( rc != 0 ))'
out="$(in_shell "$SH" 'claude-rename team team-max' 2>&1)"; rc=$?
chk "claude-rename ($SH function) → $out" '(( rc == 0 )) && [[ "$(claude-usage --list | tr "\n" " ")" == "home work team-max office " ]]'
chk "config: weights still on one line" 'grep -q "\"weights\": { \"home\": 1, \"work\": 5, \"team-max\": 10 }" "$C"'
out="$(in_shell "$SH" 'claude-rename' 2>&1)"; rc=$?
chk "claude-rename without arguments: usage → $out" '(( rc != 0 ))'
if [ "$OS" != Darwin ]; then
  T="$HOME/.config/ai-usage/tokens"
  out="$(claude-usage --rename team-max 團隊 2>&1)"; rc=$?
  chk "outside macOS a non-ASCII name is fine → $out" '(( rc == 0 )) && [[ "$(claude-usage --token 團隊)" == sk-ant-oat01-FAKE-team-111 ]]'
  chk "token files: mode 600 in a 700 directory" '[[ "$(stat -c %a "$T/claude-token-團隊")" == 600 && "$(stat -c %a "$T")" == 700 ]]'
  out="$(claude-usage --rename work ../x 2>&1)"; rc=$?
  chk "a name that would leave the token directory is refused" '(( rc != 0 )) && [[ -e "$T/claude-token-work" ]]'
  claude-usage --rename 團隊 team-max 2>/dev/null
fi

echo "== Codex"
mkdir -p "$HOME/.codex/sessions"; echo '{"tokens":{"access_token":"FAKE-native"}}' > "$HOME/.codex/auth.json"; echo 'model = "x"' > "$HOME/.codex/config.toml"
ai-usage add codex work >/dev/null 2>&1; echo '{"tokens":{"access_token":"FAKE-work"}}' > "$HOME/.codex-accounts/work/auth.json"
echo work > "$HOME/.codex-accounts/.current"
chk "setup: --list = personal work" '[[ "$(codex-usage --list | tr "\n" " ")" == "personal work " ]]'
for args in "nope x" "work personal" "work work" "work" "work a/b" "work .x"; do
  out="$(eval "codex-usage --rename $args" 2>&1)"; rc=$?
  chk "refused: --rename $args  →  $out" '(( rc != 0 ))'
done
touch "$HOME/.codex-accounts/afile"
out="$(codex-usage --rename work afile 2>&1)"; rc=$?
chk "refused: the new name is taken by a file → $out" '(( rc != 0 ))'; rm "$HOME/.codex-accounts/afile"
# a process that is using the account (python: on macOS the environment of system binaries cannot be read)
CODEX_HOME="$HOME/.codex-accounts/work" "$PY" -c 'import time; time.sleep(60)' & P1=$!
CODEX_HOME="$HOME/.codex-accounts/work-2" "$PY" -c 'import time; time.sleep(60)' & P2=$!
sleep 0.7
out="$(codex-usage --rename work office 2>&1)"; rc=$?
chk "refused while a process is using the account → ${out/$P1/<PID>}" '(( rc != 0 )) && [[ "$out" == *"$P1"* && -d "$HOME/.codex-accounts/work" ]]'
kill $P1; wait $P1 2>/dev/null
out="$(codex-usage --rename work office 2>&1)"; rc=$?
echo "  output: $out"
chk "allowed once it has exited (a process on work-2 does not count)" '(( rc == 0 ))'
kill $P2; wait $P2 2>/dev/null
chk "the directory moved, with its login" '[[ -d "$HOME/.codex-accounts/office" && ! -e "$HOME/.codex-accounts/work" && "$(cat "$HOME/.codex-accounts/office/auth.json")" == *FAKE-work* ]]'
chk "its links still work (config.toml, sessions)" '[[ -L "$HOME/.codex-accounts/office/config.toml" && "$(cat "$HOME/.codex-accounts/office/config.toml")" == "model = \"x\"" && -d "$HOME/.codex-accounts/office/sessions/" ]]'
chk "current-account marker = office; --list = personal office" '[[ "$(cat "$HOME/.codex-accounts/.current")" == office && "$(codex-usage --list | tr "\n" " ")" == "personal office " ]]'
chk "config: codex changed, claude and agy did not" '[[ "$(j "$C" "d[\"codex\"][\"order\"], list(d[\"codex\"][\"weights\"]), d[\"agy\"][\"order\"], d[\"claude\"][\"order\"]")" == "(['"'"'personal'"'"', '"'"'office'"'"'], ['"'"'personal'"'"', '"'"'office'"'"'], ['"'"'personal'"'"', '"'"'work'"'"'], ['"'"'home'"'"', '"'"'work'"'"', '"'"'team-max'"'"'])" ]]'
chk "log: codex/work → office; claude's own work is untouched" '[[ "$(grep -c "\"tool\": \"codex\", \"account\": \"office\"" "$L/usage-2026-11.jsonl")" == 1 && "$(cat "$L"/usage-*.jsonl | grep "\"tool\": *\"claude\"" | grep -c "\"account\": *\"work\"")" -ge 1 ]]'
chk "last.json: codex/office" '[[ "$(j "$L/last.json" "\"codex/office\" in d, \"codex/work\" in d")" == "(True, False)" ]]'
out="$(codex-usage --rename personal main 2>&1)"; rc=$?
chk "renaming the native login: --default = main, ~/.codex untouched, no new directory → $out" '(( rc == 0 )) && [[ "$(codex-usage --default)" == main && -f "$HOME/.codex/auth.json" && "$(ls "$HOME/.codex-accounts" | tr "\n" " ")" == "office " ]]'
chk "Claude's redirect table is not affected by Codex renames" '[[ "$(j "$L/renamed.json" "sorted(d)")" == "['"'"'claude'"'"']" ]]'
if [ "$OS" != Darwin ]; then
  out="$(agy-account rename a b 2>&1)"; rc=$?
  chk "agy-account outside macOS explains itself → $out" '(( rc != 0 ))'
fi

chk "no temporary files left behind" '[[ -z "$(find "$HOME" -name "*.tmp")" ]]'
finish
