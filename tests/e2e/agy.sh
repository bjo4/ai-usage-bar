#!/bin/bash
# End to end (macOS only): Antigravity accounts.
# agy keeps ONE login in the Keychain (service gemini). Switching account means saving that login under
# agy-token-<current> and copying agy-token-<target> into its place, so only one account can be in use
# at a time and nothing may be switched while an agy is running.
. "$(dirname "$0")/lib.sh"
[ "$OS" = Darwin ] || { echo "skip: switching Antigravity accounts is macOS only"; exit 0; }
sandbox_setup
run() { in_shell zsh "$1"; }
tok() { printf 'x:%s' "$(printf '{"id_token_email":"%s"}' "$1" | base64 | tr -d '\n')"; }
slot() { security find-generic-password -s gemini -a antigravity-unified -w 2>/dev/null; }
iso() { date -u -r $(( NOW + $1 * 3600 )) +%Y-%m-%dT%H:%M:%SZ; }
calls() { grep -c "^$1\$" "$FAKE_AGY_DIR/calls.log" 2>/dev/null || true; }
R="$HOME/.gemini/agy-accounts"
mkdir -p "$R"
agy_now() {    # the signed-in account: name, Gemini weekly % left, hours until the reset (what `agy usage` prints)
  local name="${1:?}"
  printf 'Gemini Models\tFive Hour Limit\t100%%\t\nGemini Models\tWeekly Limit\t%s%%\t%s\n' "$2" "$(iso "$3")" > "$FAKE_AGY_DIR/usage.txt"
  rm -f "${R:?}/${name}.json"      # drop the reading kept for two minutes, so the next query asks agy again
}
agy_rec() {    # the last reading of an account that is not signed in: name, Gemini weekly % left, hours until the reset
  local name="${1:?}"
  echo "{\"name\": \"$name\", \"email\": \"$name@example.com\", \"at\": $((NOW - 600)), \"usage\": {\"gemini\": {\"5h\": {\"left\": 100.0, \"resetsAt\": null}, \"7d\": {\"left\": $2, \"resetsAt\": $((NOW + $3 * 3600))}}}}" > "$R/$name.json"
}

cat > "$C" <<'J'
{
  "claude": { "default": "personal", "order": ["personal"], "weights": {} },
  "codex":  { "default": "personal", "order": ["personal"], "weights": {} },
  "agy":    { "order": ["personal", "work"], "weights": {} }
}
J
security add-generic-password -U -s agy-token-personal -a antigravity-unified -w "$(tok personal@example.com)"
security add-generic-password -U -s agy-token-work -a antigravity-unified -w "$(tok work@example.com)"
security add-generic-password -U -s gemini -a antigravity-unified -w "$(tok personal@example.com)"
cat > "$L/usage-2026-12.jsonl" <<J
{"t": 5, "tool": "agy", "account": "work", "family": "gemini", "h5": 7.0, "src": "cli"}
{"t": 6, "tool": "claude", "account": "work", "h5": 41.0, "src": "cli"}
J
echo '{"agy/work/gemini": {"t": 5, "sig": [7.0, null]}, "claude/work": {"t": 6, "sig": [41.0, null]}}' > "$L/last.json"

echo "== accounts and usage"
chk "saved accounts in the configured order; personal is signed in" '[[ "$(agy-account list --names | tr "\n" " ")" == "personal work " && "$(agy-account current)" == personal ]]'
agy_now personal 90 60; agy_rec work 80 20        # personal 90/60 = 1.50; work 80/20 = 4.00
out="$(run 'agy-usage' 2>&1)"
chk "agy-usage lists both accounts and marks the signed-in one" '[[ "$out" == *"▶ personal"*"personal@example.com"*work* ]]'
chk "the signed-in account's reading is recorded" '[[ "$(j "$R/personal.json" "d[\"name\"], d[\"email\"], d[\"usage\"][\"gemini\"][\"7d\"][\"left\"]")" == "('"'"'personal'"'"', '"'"'personal@example.com'"'"', 90.0)" ]]'
n="$(calls usage)"
agy-account usage >/dev/null 2>&1; ai-usage pick >/dev/null 2>&1; agy-account usage --pick >/dev/null 2>&1
chk "within two minutes the reading is reused (\`agy usage\` takes seconds): still $n call" '[[ "$(calls usage)" == "$n" ]]'
agy-account usage --fresh >/dev/null 2>&1
chk "--fresh asks agy again" '[[ "$(calls usage)" == "$((n + 1))" ]]'

echo "== agy-as / agy-alt / agy-auto"
out="$(run 'agy-as work -i hello' 2>"$SBX/err")"; rc=$?
chk "agy-as work: runs agy with the arguments → $(tr "\n" " " < "$SBX/err")" '(( rc == 0 )) && [[ "$out" == "AGY args=-i hello" ]] && grep -q "Antigravity 帳號：personal → work" "$SBX/err"'
chk "the Keychain login is now work's; personal's was saved back" '[[ "$(slot)" == "$(tok work@example.com)" && "$(secret agy-token-personal)" == "$(tok personal@example.com)" ]]'
sleep 1.5                                          # after agy exits its usage is recorded in the background
chk "work's usage was recorded after agy exited" '[[ "$(j "$R/work.json" "d[\"name\"], d[\"email\"]")" == "('"'"'work'"'"', '"'"'work@example.com'"'"')" ]]'
out="$(run 'agy-as work' 2>&1)"; rc=$?
chk "agy-as with the account that is already signed in" '(( rc == 0 )) && [[ "$out" == *"AGY args="* && "$(slot)" == "$(tok work@example.com)" ]]'
out="$(run 'agy-alt x' 2>/dev/null)"
chk "agy-alt: work → personal (wraps around)" '[[ "$out" == "AGY args=x" && "$(slot)" == "$(tok personal@example.com)" ]]'
sleep 1.5
agy_now personal 90 60; agy_rec work 80 20
out="$(run 'agy-auto -c' 2>"$SBX/err")"
chk "agy-auto picks work (4.00 against 1.50), by Gemini quota" '[[ "$out" == "AGY args=-c" && "$(slot)" == "$(tok work@example.com)" ]] && grep -q "依 Gemini" "$SBX/err" && grep -q "^→ 使用 work$" "$SBX/err"'
sleep 1.5
out="$(run 'agy-as nope' 2>&1)"; rc=$?
chk "agy-as nope: says so, login untouched → $(echo "$out" | tail -1)" '(( rc != 0 )) && [[ "$out" == *"沒有帳號 nope"* && "$out" != *"AGY args"* && "$(slot)" == "$(tok work@example.com)" ]]'
out="$(run 'agy-as' 2>&1)"; rc=$?
chk "agy-as alone: usage and the accounts" '(( rc == 1 )) && [[ "$out" == "用法：agy-as <帳號名>"*personal*"▶ work"* ]]'
touch "$FAKE_AGY_DIR/login-invalid"
out="$(run 'agy-as personal' 2>&1)"; rc=$?
chk "a saved login that is no longer valid: refused, previous login restored" '(( rc != 0 )) && [[ "$out" == *"personal 的登入已失效"*"已還原成 work"* && "$out" != *"AGY args"* && "$(slot)" == "$(tok work@example.com)" ]]'
rm -f "${FAKE_AGY_DIR:?}/login-invalid"
out="$(in_shell bash 'agy-as work y' 2>/dev/null)"
chk "the bash functions can open agy too" '[[ "$out" == "AGY args=y" ]]'
sleep 1.5

echo "== while an agy is running"
mkdir -p "$SBX/running"; ln -sf /bin/sleep "$SBX/running/agy"      # a process whose name is agy
"$SBX/running/agy" 60 & AP=$!; sleep 0.5
out="$(run 'agy-as personal' 2>&1)"; rc=$?
chk "switching to another account is refused → $(echo "$out" | tail -1)" '(( rc != 0 )) && [[ "$out" == *"先關掉再切換"* && "$out" != *"AGY args"* && "$(slot)" == "$(tok work@example.com)" ]]'
out="$(run 'agy-as work z' 2>/dev/null)"; rc=$?
chk "the signed-in account can be opened again" '(( rc == 0 )) && [[ "$out" == "AGY args=z" && "$(slot)" == "$(tok work@example.com)" ]]'
agy_now work 80 20; agy_rec personal 90 6          # personal would score 15.00 but cannot be switched to
out="$(ai-usage pick 2>"$SBX/err")"
chk "ai-auto only considers the signed-in agy account" '[[ "$out" == "agy work" ]] && grep -q "✗.*personal.*有 agy 正在執行，不能換帳號" "$SBX/err"'
out="$(run 'agy-add other' 2>&1)"; rc=$?
chk "agy-add is refused as well" '(( rc != 0 )) && [[ "$(slot)" == "$(tok work@example.com)" ]]'
kill $AP; wait $AP 2>/dev/null
out="$(ai-usage pick 2>/dev/null)"
chk "once it is closed, personal (15.00) can be picked again" '[[ "$out" == "agy personal" ]]'
out="$(run 'ai-auto -i hi' 2>"$SBX/err")"; rc=$?
chk "ai-auto opens agy with personal" '(( rc == 0 )) && [[ "$out" == "AGY args=-i hi" && "$(slot)" == "$(tok personal@example.com)" ]] && grep -q "^→ 使用 agy-as personal$" "$SBX/err"'
sleep 1.5

echo "== agy-add"
echo new@example.com > "$FAKE_AGY_DIR/login-email"
out="$(run 'agy-add new' 2>&1)"; rc=$?
chk "agy-add new: signs in and saves the login → $(echo "$out" | tail -1)" '(( rc == 0 )) && [[ "$(slot)" == "$(tok new@example.com)" && "$(secret agy-token-new)" == "$(tok new@example.com)" ]]'
chk "the account that was signed in before is still saved" '[[ "$(secret agy-token-personal)" == "$(tok personal@example.com)" && "$(agy-account list --names | tr "\n" " ")" == "personal work new " ]]'
rm -f "${FAKE_AGY_DIR:?}/login-email"
out="$(run 'agy-add broken' 2>&1)"; rc=$?
chk "a sign-in that does not finish: the previous login is put back" '(( rc == 1 )) && [[ "$out" == *"登入未完成，還原成 new"* && "$(slot)" == "$(tok new@example.com)" ]] && ! has_secret agy-token-broken'
out="$(run "agy-add 'bad/name'" 2>&1)"; rc=$?
chk "an invalid name is refused before anything is cleared" '(( rc != 0 )) && [[ "$(slot)" == "$(tok new@example.com)" ]]'
out="$(run 'agy-add' 2>&1)"; rc=$?
chk "agy-add alone: usage" '(( rc != 0 )) && [[ "$out" == "用法：agy-add"* ]]'

echo "== agy-rename"
for args in "nope x" "work personal" "work work" "work" "work a/b"; do
  out="$(eval "agy-account rename $args" 2>&1)"; rc=$?
  chk "refused: rename $args  →  $out" '(( rc != 0 ))'
done
agy_rec work 80 20
out="$(run 'agy-rename work office' 2>&1)"; rc=$?
echo "  output: $out"
chk "exit 0; the saved login moved with the same value" '(( rc == 0 )) && [[ "$(secret agy-token-office)" == "$(tok work@example.com)" ]] && ! has_secret agy-token-work'
chk "the Keychain item keeps its account field (where agy stores the login)" 'security find-generic-password -s agy-token-office 2>&1 | grep -q "\"acct\"<blob>=\"antigravity-unified\""'
chk "list: office is the same e-mail address" '[[ "$(agy-account list | tr -s " " | tr "\n" "|")" == *"office work@example.com|"* ]]'
chk "the recorded usage moved and carries the new name" '[[ ! -e "$R/work.json" && "$(j "$R/office.json" "d[\"name\"], d[\"usage\"][\"gemini\"][\"7d\"][\"left\"]")" == "('"'"'office'"'"', 80)" ]]'
chk "config: agy.order" '[[ "$(j "$C" "d[\"agy\"][\"order\"]")" == "['"'"'personal'"'"', '"'"'office'"'"']" ]]'
chk "log: agy/work → office with its family; claude's work untouched" '[[ "$(grep -c "\"tool\": \"agy\", \"account\": \"office\", \"family\": \"gemini\"" "$L/usage-2026-12.jsonl")" -ge 1 && "$(grep -c "\"tool\": \"claude\", \"account\": \"work\"" "$L/usage-2026-12.jsonl")" == 1 ]]'
chk "last.json: agy/office/gemini" '[[ "$(j "$L/last.json" "\"agy/office/gemini\" in d, \"agy/work/gemini\" in d, \"claude/work\" in d")" == "(True, False, True)" ]]'
out="$(run 'agy-as office' 2>/dev/null)"
chk "the renamed account opens" '[[ "$out" == "AGY args=" && "$(slot)" == "$(tok work@example.com)" ]]'
sleep 1.5

chk "no temporary files left behind" '[[ -z "$(find "$HOME" -name "*.tmp")" ]]'
finish
