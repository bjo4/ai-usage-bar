#!/bin/bash
# End to end: open the (fake) tools through the shell functions, the way a user does.
#   tests/e2e/launch.sh zsh|bash|fish
# The functions only forward to `ai-usage as|alt|auto|native|add`, so the three shells must behave the same.
. "$(dirname "$0")/lib.sh"
SH="${1:?usage: launch.sh zsh|bash|fish}"
command -v "$SH" >/dev/null || { echo "skip: $SH is not installed"; exit 0; }
sandbox_setup
run() { in_shell "$SH" "$1"; }
echo "== $SH ($("$SH" --version 2>&1 | head -1))"

cat > "$C" <<'J'
{
  "claude": { "default": "personal", "order": ["personal", "work"], "weights": { "work": 5 } },
  "codex":  { "default": "personal", "order": ["personal", "work"], "weights": {} },
  "agy":    { "order": ["personal", "work"], "weights": {} }
}
J
mkdir -p "$HOME/.codex"
echo '{"tokens":{"access_token":"native"}}' > "$HOME/.codex/auth.json"
echo 'model = "x"' > "$HOME/.codex/config.toml"

echo "-- adding accounts"
out="$(echo sk-ant-oat01-FAKEWORK | run 'claude-add work' 2>&1)"; rc=$?
chk "claude-add work reads the token from stdin → $out" '(( rc == 0 )) && [[ "$(secret claude-token-work)" == sk-ant-oat01-FAKEWORK ]]'
out="$(echo not-a-token | run 'claude-add other' 2>&1)"; rc=$?
chk "claude-add refuses something that is not a token" '(( rc != 0 )) && ! has_secret claude-token-other'
out="$(run 'claude-add' 2>&1)"; rc=$?
chk "claude-add without a name: usage" '(( rc != 0 )) && [[ "$out" == "用法：claude-add"* ]]'
out="$(run 'codex-add work' 2>&1)"; rc=$?
chk "codex-add work signs in inside its own directory" '(( rc == 0 )) && [[ "$out" == "CODEX login home=$HOME/.codex-accounts/work" && -L "$HOME/.codex-accounts/work/config.toml" ]]'
chk "the new Codex account has its own login, not a link to the native one" '[[ ! -L "$HOME/.codex-accounts/work/auth.json" && "$(cat "$HOME/.codex/auth.json")" == *native* ]]'
chk "both tools now list personal and work" '[[ "$(claude-usage --list | tr "\n" " ")$(codex-usage --list | tr "\n" " ")" == "personal work personal work " ]]'

echo "-- Claude Code"
out="$(run "claude -p 'a b' --help" 2>&1)"
chk "claude: native login, arguments untouched (--help reaches claude)" '[[ "$out" == "CLAUDE acct=personal tok=none args=-p a b --help" && "$(cat "$HOME/.claude/.current-account")" == personal ]]'
out="$(CLAUDE_CODE_OAUTH_TOKEN=outer run 'claude' 2>&1)"
chk "claude started inside another account's session keeps that session's token" '[[ "$out" == "CLAUDE acct=personal tok=outer args=" ]]'
out="$(run "claude-as work -c '修這個 bug'" 2>&1)"; rc=$?
chk "claude-as work: token and account set, arguments with spaces kept" '(( rc == 0 )) && [[ "$out" == "CLAUDE acct=work tok=sk-ant-oat01-FAKEWORK args=-c 修這個 bug" && "$(cat "$HOME/.claude/.current-account")" == work ]]'
out="$(CLAUDE_CODE_OAUTH_TOKEN=outer run 'claude-as personal' 2>&1)"
chk "claude-as <native login> drops a token inherited from outside" '[[ "$out" == "CLAUDE acct=personal tok=none args=" ]]'
out="$(run 'claude-as nope' 2>&1)"; rc=$?
chk "claude-as nope: says so, lists the accounts, starts nothing" '(( rc == 1 )) && [[ "$out" == *"找不到帳號 nope"*personal*work* && "$out" != *CLAUDE* ]]'
out="$(run 'claude-as' 2>&1)"; rc=$?
chk "claude-as alone: usage and the current account" '(( rc == 1 )) && [[ "$out" == "用法：claude-as <帳號名>"*"目前：personal"* ]]'
out="$(run 'claude-as -c' 2>&1)"; rc=$?
chk "claude-as -c (account forgotten): usage, not an account called -c" '(( rc == 1 )) && [[ "$out" == "用法：claude-as"* && "$out" != *CLAUDE* ]]'
echo work > "$HOME/.claude/.current-account"
out="$(run 'claude-alt -c' 2>&1)"
chk "claude-alt: work → personal (wraps around)" '[[ "$out" == *"Claude 帳號：work → personal"*"CLAUDE acct=personal tok=none args=-c" ]]'
out="$(run 'claude-alt' 2>&1)"
chk "claude-alt again: personal → work" '[[ "$out" == *"Claude 帳號：personal → work"*"CLAUDE acct=work tok=sk-ant-oat01-FAKEWORK args=" ]]'
claude_cache 50 100 20 40          # personal 50/100 = 0.50; work 5 × 80/40 = 10.00
out="$(run 'claude-auto -c' 2>"$SBX/err")"
chk "claude-auto picks work (10.00 against 0.50) and says why" '[[ "$out" == "CLAUDE acct=work tok=sk-ant-oat01-FAKEWORK args=-c" && "$(awk "{print \$1}" "$SBX/err" | tr "\n" " ")" == "10.00 0.50 → " ]] && grep -q "^→ 使用 work$" "$SBX/err"'
claude_cache 20 10 99 40           # personal 80/10 = 8.00; work has 1% of the week left
out="$(run 'claude-auto' 2>"$SBX/err")"
chk "claude-auto skips an account that is used up" '[[ "$out" == "CLAUDE acct=personal tok=none args=" ]] && grep -q "✗ *work" "$SBX/err"'
claude_cache 99 40 99 40
out="$(run 'claude-auto' 2>"$SBX/err")"; rc=$?
chk "claude-auto with nothing usable: exit 1, nothing started" '(( rc == 1 )) && [[ -z "$out" ]] && grep -q "沒有可用的帳號" "$SBX/err"'
out="$(FAKE_EXIT=7 run 'claude-as work' 2>&1)"; rc=$?
chk "the tool's exit status comes back" '(( rc == 7 ))'

echo "-- Codex"
out="$(run 'codex exec hi' 2>&1)"
chk "codex: native login" '[[ "$out" == "CODEX home=native args=exec hi" && "$(cat "$HOME/.codex-accounts/.current")" == personal ]]'
out="$(run 'codex-as work resume --last' 2>&1)"
chk "codex-as work: its own CODEX_HOME, --no-daemon added" '[[ "$out" == "CODEX home=$HOME/.codex-accounts/work args=--no-daemon resume --last" && "$(cat "$HOME/.codex-accounts/.current")" == work ]]'
out="$(CODEX_HOME=/somewhere/else run 'codex-as personal x' 2>&1)"
chk "codex-as <native login> drops a CODEX_HOME inherited from outside" '[[ "$out" == "CODEX home=native args=x" ]]'
out="$(run 'codex-as work logout' 2>&1)"
chk "logout: no --no-daemon, the current account is not changed" '[[ "$out" == "CODEX home=$HOME/.codex-accounts/work args=logout" && "$(cat "$HOME/.codex-accounts/.current")" == personal ]]'
out="$(run 'codex-as nope' 2>&1)"; rc=$?
chk "codex-as nope: says so, creates nothing" '(( rc == 1 )) && [[ "$out" == *"沒有帳號 nope"* && ! -e "$HOME/.codex-accounts/nope" ]]'
out="$(run 'codex-as' 2>&1)"; rc=$?
chk "codex-as alone: usage" '(( rc == 1 )) && [[ "$out" == "用法：codex-as <帳號名>"*personal*work* ]]'
out="$(run 'codex-alt' 2>&1)"
chk "codex-alt: personal → work" '[[ "$out" == *"Codex 帳號：personal → work"*"CODEX home=$HOME/.codex-accounts/work args=--no-daemon" ]]'
codex_resp native 40 30; codex_resp work 10 9        # personal 60/30 = 2.00; work 90/9 = 10.00
out="$(run 'codex-auto exec' 2>"$SBX/err")"
chk "codex-auto picks work (10.00 against 2.00)" '[[ "$out" == "CODEX home=$HOME/.codex-accounts/work args=--no-daemon exec" ]] && grep -q "^→ 使用 work$" "$SBX/err"'
chk "the access tokens reached curl over stdin, never on its command line" 'grep -q "Authorization: Bearer work" "$FAKE_CURL_DIR/stdin.log" && ! grep -q "Bearer" "$FAKE_CURL_DIR/argv.log"'

echo "-- ai-auto (every tool together)"
claude_cache 50 100 20 40; codex_resp work 10 90     # claude work 10.00, codex personal 2.00, codex work 1.00
out="$(run "ai-auto 'a b' -x" 2>"$SBX/err")"; rc=$?
chk "ai-auto opens Claude Code with work" '(( rc == 0 )) && [[ "$out" == "CLAUDE acct=work tok=sk-ant-oat01-FAKEWORK args=a b -x" && "$(tail -1 "$SBX/err")" == "→ 使用 claude-as work" ]]'
chk "ai-usage pick prints the same choice and opens nothing" '[[ "$(run "ai-usage pick" 2>/dev/null)" == "claude work" ]]'
claude_cache 99 40 99 40; codex_resp work 10 9       # Claude used up; codex work 90/9 = 10.00
out="$(run 'ai-auto resume --last' 2>"$SBX/err")"
chk "with Claude used up, ai-auto opens Codex with work" '[[ "$out" == "CODEX home=$HOME/.codex-accounts/work args=--no-daemon resume --last" && "$(grep -c "✗.*Claude Code" "$SBX/err")" == 2 ]]'
codex_resp work 99 9; codex_resp native 99 9
out="$(run 'ai-auto hi' 2>"$SBX/err")"; rc=$?
chk "nothing usable anywhere: exit 1, nothing started" '(( rc == 1 )) && [[ -z "$out" ]] && grep -q "沒有可用的帳號" "$SBX/err"'

echo "-- the rest of the functions"
out="$(run 'claude-rename work office' 2>&1)"; rc=$?
chk "claude-rename work office → $out" '(( rc == 0 )) && [[ "$(claude-usage --list | tr "\n" " ")" == "personal office " ]]'
out="$(run 'claude-as office' 2>&1)"
chk "the renamed account opens with the same token" '[[ "$out" == "CLAUDE acct=office tok=sk-ant-oat01-FAKEWORK args=" ]]'
out="$(run 'codex-rename work office' 2>&1)"; rc=$?
chk "codex-rename work office" '(( rc == 0 )) && [[ "$(codex-usage --list | tr "\n" " ")" == "personal office " ]]'
out="$(run 'codex-as office' 2>&1)"
chk "the renamed Codex account opens" '[[ "$out" == "CODEX home=$HOME/.codex-accounts/office args=--no-daemon" ]]'
chk "claude-usage / codex-usage / ai-usage still run with the functions loaded" 'run "claude-usage --list; codex-usage --list; ai-usage --version" >/dev/null 2>&1'
echo "-- aub: one command for all of it"
out="$(run "aub as claude office -c 'a b'" 2>&1)"
chk "aub as claude office" '[[ "$out" == "CLAUDE acct=office tok=sk-ant-oat01-FAKEWORK args=-c a b" ]]'
out="$(run 'aub alt claude' 2>&1)"
chk "aub alt claude: office → personal" '[[ "$out" == *"Claude 帳號：office → personal"*"CLAUDE acct=personal tok=none args=" ]]'
out="$(run 'aub add codex extra' 2>&1)"; rc=$?
chk "aub add codex extra signs in inside its own directory" '(( rc == 0 )) && [[ "$out" == "CODEX login home=$HOME/.codex-accounts/extra" ]]'
out="$(run 'aub rename codex extra spare' 2>&1)"; rc=$?
chk "aub rename codex extra spare" '(( rc == 0 )) && [[ -d "$HOME/.codex-accounts/spare" && ! -e "$HOME/.codex-accounts/extra" ]]'
rm -rf "${HOME:?}/.codex-accounts/spare"
out="$(run 'aub rename claude office work && aub rename claude work office' 2>&1)"; rc=$?
chk "aub rename claude moves the token there and back" '(( rc == 0 )) && [[ "$(secret claude-token-office)" == sk-ant-oat01-FAKEWORK ]] && ! has_secret claude-token-work'
codex_resp native 40 30
out="$(run 'aub auto' 2>"$SBX/err")"
chk "aub auto compares every tool, like ai-auto" '[[ "$out" == "CODEX home=native args=" && "$(tail -1 "$SBX/err")" == "→ 使用 aub as codex personal" ]]'
out="$(run 'aub auto codex hi' 2>/dev/null)"
chk "aub auto codex: only that tool's accounts" '[[ "$out" == "CODEX home=native args=hi" ]]'
chk "aub shows the table and the same version as ai-usage" '[[ "$(run "aub" 2>/dev/null)" == *"Claude Code"*office*Codex* && "$(run "aub --version")" == "aub $(run "ai-usage --version" | cut -d" " -f2)" ]]'
mkdir -p "$SBX/only"; ln -s "$(command -v ai-usage)" "$SBX/only/ai-usage"
case "$SH" in
  fish) out="$(fish --no-config -c "set PATH '$SBX/only' '$FAKEBIN' (dirname (command -s python3)) /usr/bin /bin; ai-usage init fish | source; type -t aub; aub as codex personal hi" 2>&1)" ;;
  *)    out="$(PATH="$SBX/only:$FAKEBIN:$(dirname "$(command -v python3)"):$(dirname "$(command -v "$SH")"):/usr/bin:/bin" run 'aub as codex personal hi' 2>&1)" ;;
esac
chk "installed before aub existed and updated with git pull: a function stands in → $out" '[[ "$out" == *"CODEX home=native args=hi" ]]'

if [ "$OS" != Darwin ]; then
  out="$(run 'agy-as work' 2>&1)"; rc=$?
  chk "agy-as outside macOS explains itself" '(( rc == 1 )) && [[ "$out" == *"只支援 macOS"* ]]'
fi

echo "-- completion"
case "$SH" in
  zsh)
    out="$(zsh -fc 'autoload -Uz compinit; compinit -u -d "$HOME/.zcompdump"; eval "$(ai-usage init zsh)"; print -r -- "$_comps[claude-as] $_comps[codex-rename] $_comps[agy-as] $_comps[aub] $_comps[ai-usage]"' 2>&1)"
    chk "completion functions are registered" '[[ "$out" == "_aiu_claude _aiu_codex _aiu_agy _aiu_main _aiu_main" ]]'
    # what Tab would offer: compadd replaced by one that prints
    out="$(zsh -fc 'autoload -Uz compinit; compinit -u -d "$HOME/.zcompdump"; eval "$(ai-usage init zsh)"; compadd() { shift; print -r -- "$*"; }
      t() { words=("$@"); CURRENT=$#; _aiu_main; }; t aub ""; t aub as ""; t aub as claude ""; t aub rename codex ""; t aub native ""; t aub tokens ""; t aub as claude personal ""' 2>&1)"
    chk "Tab after aub: subcommands, tools, accounts" '[[ "$out" == "as alt auto add rename "*$'"'"'\nclaude codex agy\npersonal office\npersonal office\nclaude codex'"'"' ]]' ;;
  bash)
    out="$(run 'COMP_WORDS=(claude-as ""); COMP_CWORD=1; _aiu_claude; echo "${COMPREPLY[*]}"; COMP_WORDS=(codex-as of); _aiu_codex; echo "${COMPREPLY[*]}"; complete -p agy-rename' 2>&1)"
    chk "completion offers the account names" '[[ "$out" == "personal office"$'"'"'\n'"'"'"office"$'"'"'\n'"'"'*"_aiu_agy agy-rename" ]]'
    out="$(run 't() { COMP_WORDS=("$@"); COMP_CWORD=$(($# - 1)); _aiu_main; echo "${COMPREPLY[*]}"; }; t aub re; t aub as ""; t aub as claude ""; t aub rename codex of; t aub native ""; t aub tokens ""; complete -p aub ai-usage' 2>&1)"
    chk "Tab after aub: subcommands, tools, accounts" '[[ "$out" == $'"'"'rename\nclaude codex agy\npersonal office\noffice\nclaude codex\n\n'"'"'*"_aiu_main aub"*"_aiu_main ai-usage" ]]' ;;
  fish)
    out="$(run "complete -C 'claude-as '; echo ====; complete -C 'codex-rename of'" 2>&1)"
    chk "completion offers the account names (fish sorts them)" '[[ "${out%%====*}" == *personal* && "${out%%====*}" == *office* && "${out##*====}" == *office* && "${out##*====}" != *personal* ]]'
    out="$(run "complete -C 'aub re'; echo ====; complete -C 'aub as '; echo ====; complete -C 'aub as claude '; echo ====; complete -C 'aub rename codex of'" 2>&1 | tr "\n" " ")"
    chk "Tab after aub: subcommands, tools, accounts → $out" '[[ "$out" == "rename"*"==== agy claude codex ==== office personal ==== office " ]]' ;;
esac

echo "-- ai-usage is gone (uninstalled) but the functions are still loaded"
case "$SH" in
  fish) out="$(run "set PATH '$FAKEBIN' /usr/bin /bin; claude x; codex y" 2>&1)" ;;
  *)    out="$(run "PATH='$FAKEBIN:/usr/bin:/bin'; hash -r; claude x; codex y" 2>&1)" ;;
esac
chk "claude and codex fall back to the real commands" '[[ "$out" == "CLAUDE acct= tok=none args=x"$'"'"'\n'"'"'"CODEX home=native args=y" ]]'

chk "no temporary files left behind" '[[ -z "$(find "$HOME" -name "*.tmp")" ]]'
finish
