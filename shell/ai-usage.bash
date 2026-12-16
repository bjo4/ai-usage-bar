# ai-usage-bar: several Claude Code / Codex / Antigravity CLI accounts side by side (bash).
# Load:  eval "$(ai-usage init bash)"   (put it in ~/.bashrc)
#
#   <tool>-as <account> [args]   open the tool with that account, e.g. claude-as work -c
#   <tool>-alt [args]            open with the account after the current one
#                                (out of quota: /exit, then claude-alt -c continues the conversation)
#   <tool>-auto [args]           pick the account by remaining quota and reset time
#   <tool>-usage                 usage of every account
#   <tool>-add <name>            add an account
#   <tool>-rename <old> <new>    rename an account (login, config and usage log move together)
#   ai-auto [args]               compare the accounts of every tool and open the best one
#   ai-usage [watch]             every account of every tool in one table
# tool = claude, codex, agy (agy: macOS only).   Accounts, order, plan weights: ~/.config/ai-usage/config.json
#
# The logic lives in `ai-usage` (Python); these functions only forward to it, so zsh, bash and fish
# behave the same. 邏輯都在 ai-usage（Python）裡，這些函式只是轉呼叫。

# `claude` and `codex` go through ai-usage as well, so the account in use is recorded.
# If ai-usage is no longer installed they fall back to the real command.
claude() { if command -v ai-usage >/dev/null 2>&1; then command ai-usage native claude "$@"; else command claude "$@"; fi; }
codex()  { if command -v ai-usage >/dev/null 2>&1; then command ai-usage native codex "$@"; else command codex "$@"; fi; }

claude-as()     { command ai-usage as claude "$@"; }
claude-alt()    { command ai-usage alt claude "$@"; }
claude-auto()   { command ai-usage auto claude "$@"; }
claude-add()    { command ai-usage add claude "$@"; }
claude-rename() { command claude-usage --rename "$@"; }

codex-as()      { command ai-usage as codex "$@"; }
codex-alt()     { command ai-usage alt codex "$@"; }
codex-auto()    { command ai-usage auto codex "$@"; }
codex-add()     { command ai-usage add codex "$@"; }
codex-rename()  { command codex-usage --rename "$@"; }

# Antigravity keeps a single login, so only one account can be in use at a time (macOS only).
agy-as()        { command ai-usage as agy "$@"; }
agy-alt()       { command ai-usage alt agy "$@"; }
agy-auto()      { command ai-usage auto agy "$@"; }   # Gemini quota by default; AGY_FAMILY=claude for Claude/GPT
agy-add()       { command ai-usage add agy "$@"; }
agy-usage()     { command agy-account usage "$@"; }
agy-rename()    { command agy-account rename "$@"; }

ai-auto()       { command ai-usage auto all "$@"; }

# ---- Tab completion: account names --------------------------------------------
_aiu_complete() {   # $1 = command that lists the account names (no mapfile: macOS ships bash 3.2)
  COMPREPLY=()
  (( COMP_CWORD == 1 )) || return 0
  COMPREPLY=($(compgen -W "$($1 2>/dev/null)" -- "${COMP_WORDS[1]}"))
}
_aiu_claude() { _aiu_complete "command claude-usage --list"; }
_aiu_codex()  { _aiu_complete "command codex-usage --list"; }
_aiu_agy()    { _aiu_complete "command agy-account list --names"; }
complete -F _aiu_claude claude-as claude-rename
complete -F _aiu_codex codex-as codex-rename
complete -F _aiu_agy agy-as agy-rename
