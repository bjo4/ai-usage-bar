# ai-usage-bar: several Claude Code / Codex / Antigravity CLI accounts side by side (fish).
# Load:  ai-usage init fish | source   (put it in ~/.config/fish/config.fish)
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
function claude --description 'Claude Code with the native login (via ai-usage)'
    if command -q ai-usage
        command ai-usage native claude $argv
    else
        command claude $argv
    end
end
function codex --description 'Codex with the native login (via ai-usage)'
    if command -q ai-usage
        command ai-usage native codex $argv
    else
        command codex $argv
    end
end

function claude-as;     command ai-usage as claude $argv; end
function claude-alt;    command ai-usage alt claude $argv; end
function claude-auto;   command ai-usage auto claude $argv; end
function claude-add;    command ai-usage add claude $argv; end
function claude-rename; command claude-usage --rename $argv; end

function codex-as;      command ai-usage as codex $argv; end
function codex-alt;     command ai-usage alt codex $argv; end
function codex-auto;    command ai-usage auto codex $argv; end
function codex-add;     command ai-usage add codex $argv; end
function codex-rename;  command codex-usage --rename $argv; end

# Antigravity keeps a single login, so only one account can be in use at a time (macOS only).
function agy-as;        command ai-usage as agy $argv; end
function agy-alt;       command ai-usage alt agy $argv; end
function agy-auto;      command ai-usage auto agy $argv; end   # Gemini quota by default; AGY_FAMILY=claude for Claude/GPT
function agy-add;       command ai-usage add agy $argv; end
function agy-usage;     command agy-account usage $argv; end
function agy-rename;    command agy-account rename $argv; end

function ai-auto;       command ai-usage auto all $argv; end

# ---- Tab completion: account names (first argument only) -----------------------
set -l __aiu_first 'test (count (commandline -opc)) -eq 1'
for c in claude-as claude-rename
    complete -c $c -n $__aiu_first -f -a '(command claude-usage --list 2>/dev/null)'
end
for c in codex-as codex-rename
    complete -c $c -n $__aiu_first -f -a '(command codex-usage --list 2>/dev/null)'
end
for c in agy-as agy-rename
    complete -c $c -n $__aiu_first -f -a '(command agy-account list --names 2>/dev/null)'
end
