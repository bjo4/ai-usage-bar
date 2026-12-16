# ai-usage：Claude Code / Codex 多帳號切換（bash 版，Linux / WSL）
# 在 ~/.bashrc 加上：eval "$(ai-usage init bash)"
# 帳號順序、原生登入的名稱、方案倍數：~/.config/ai-usage/config.json
#
#   <工具>-as <帳號> [參數]   用指定帳號開啟，例如 claude-as work -c
#   <工具>-alt [參數]         換「目前帳號的下一個」開啟（額度用完時 /exit 後 claude-alt -c 接續對話）
#   <工具>-auto [參數]        依剩餘額度與重置時間自動挑帳號
#   <工具>-usage              列出各帳號用量
#   <工具>-rename <舊名> <新名>  帳號改名（登入資料、設定檔、用量記錄一起改）
#   ai-auto [參數]            所有工具的帳號一起比，開最適合的工具與帳號（只看不開：ai-usage pick）
#   ai-usage [watch]          所有帳號一起看（watch = 持續更新）
# 工具：claude、codex（Antigravity 的多帳號切換目前只支援 macOS + zsh）

# 依序找出 $2.. 裡 $1 的下一個（找不到 → 第一個）
_aiu_next() {
  local cur="$1"; shift
  local i n=$#
  local -a a=("$@")
  for ((i = 0; i < n; i++)); do
    [[ "${a[i]}" == "$cur" ]] && { echo "${a[(i + 1) % n]}"; return; }
  done
  echo "${a[0]}"
}

# ---- Claude Code -------------------------------------------------------------
# 原生登入 = 設定檔 claude.default；其他帳號的 token 存在 ~/.config/ai-usage/tokens/claude-token-<名稱>
# 所有帳號共用 ~/.claude，所以 -c / -r 可以接續其他帳號的對話。
CLAUDE_ACCOUNT_STATE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/.current-account"
_claude_accounts() { command claude-usage --list; }
_claude_default() { command claude-usage --default; }
_claude_mark() { mkdir -p "${CLAUDE_ACCOUNT_STATE%/*}" && echo "$1" >| "$CLAUDE_ACCOUNT_STATE"; }
claude() {
  local d; d="$(_claude_default)"
  _claude_mark "$d"
  AI_USAGE_ACCOUNT="$d" command claude "$@"
}
claude-as() {
  local name="$1"; shift 2>/dev/null
  if [[ -z "$name" ]]; then
    echo "用法：claude-as <帳號名> [claude 參數]，例如 claude-as work -c" >&2
    echo "可用帳號（目前：$(cat "$CLAUDE_ACCOUNT_STATE" 2>/dev/null || echo 未知)）：" >&2
    _claude_accounts | sed 's/^/  /' >&2
    return 1
  fi
  if [[ "$name" == "$(_claude_default)" ]]; then
    _claude_mark "$name"
    env -u CLAUDE_CODE_OAUTH_TOKEN AI_USAGE_ACCOUNT="$name" claude "$@"   # env 執行的是 claude 執行檔，不是上面的函式
    return
  fi
  local token
  token="$(command claude-usage --token "$name" 2>/dev/null)" || {
    echo "找不到帳號 $name（claude-token-$name）。新增：claude-add $name。可用帳號：" >&2
    _claude_accounts | sed 's/^/  /' >&2; return 1; }
  _claude_mark "$name"
  AI_USAGE_ACCOUNT="$name" CLAUDE_CODE_OAUTH_TOKEN="$token" command claude "$@"
}
claude-add() {   # 新增帳號：執行 claude setup-token 後把 token 貼上
  [[ -z "$1" ]] && { echo "用法：claude-add <名稱>（先在瀏覽器登入該帳號，執行 claude setup-token 取得 token）" >&2; return 1; }
  local token
  read -rsp "貼上 $1 的 token（sk-ant-oat…，不會顯示）：" token || return 1; echo >&2
  printf '%s\n' "$token" | command claude-usage --add "$1"
}
claude-rename() { command claude-usage --rename "$@"; }
claude-alt() {
  local -a accts; mapfile -t accts < <(_claude_accounts)
  local cur; cur="$(cat "$CLAUDE_ACCOUNT_STATE" 2>/dev/null)"
  local next; next="$(_aiu_next "$cur" "${accts[@]}")"
  echo "Claude 帳號：${cur:-未知} → $next" >&2
  claude-as "$next" "$@"
}
claude-auto() {
  local best; best="$(command claude-usage --pick)" || return 1
  echo "→ 使用 $best" >&2
  claude-as "$best" "$@"
}

# ---- Codex -------------------------------------------------------------------
# 原生登入 = ~/.codex（設定檔 codex.default）；其他帳號 = ~/.codex-accounts/<名稱>
# 每個帳號只有自己的 auth.json，其餘 symlink 回 ~/.codex，所以 codex-alt resume --last 可以接續對話。
CODEX_ACCOUNTS_DIR="$HOME/.codex-accounts"
CODEX_ACCOUNT_STATE="$CODEX_ACCOUNTS_DIR/.current"
_CODEX_PRIVATE=" auth.json auth.json.lock auth.lock app-server-daemon app-server-control ipc .DS_Store . .. "
_codex_accounts() { command codex-usage --list; }
_codex_default() { command codex-usage --default; }
_codex_sync() {   # 補上 ~/.codex 新出現的項目、清掉失效的 symlink
  local dir="$1" f n
  mkdir -p "$dir"
  for f in "$HOME/.codex"/* "$HOME/.codex"/.*; do
    [[ -e "$f" ]] || continue
    n="${f##*/}"
    [[ "$_CODEX_PRIVATE" == *" $n "* ]] && continue
    [[ -e "$dir/$n" || -L "$dir/$n" ]] || ln -s "$f" "$dir/$n"
  done
  for f in "$dir"/* "$dir"/.*; do
    [[ -L "$f" && ! -e "$f" ]] && rm -f "$f"
  done
  return 0
}
codex() { mkdir -p "$CODEX_ACCOUNTS_DIR"; _codex_default >| "$CODEX_ACCOUNT_STATE"; command codex "$@"; }
codex-as() {
  local name="$1"; shift 2>/dev/null
  if [[ -z "$name" ]]; then
    echo "用法：codex-as <帳號名> [codex 參數]；新帳號：codex-as <名稱> login" >&2
    echo "可用帳號（目前：$(cat "$CODEX_ACCOUNT_STATE" 2>/dev/null || echo 未知)）：" >&2
    _codex_accounts | sed 's/^/  /' >&2; return 1
  fi
  if [[ "$name" == "$(_codex_default)" ]]; then codex "$@"; return; fi
  local dir="$CODEX_ACCOUNTS_DIR/$name"
  if [[ ! -d "$dir" && "$1" != login ]]; then
    echo "沒有帳號 $name。新增請用：codex-as $name login" >&2; return 1
  fi
  _codex_sync "$dir"
  case "$1" in
    login|logout) CODEX_HOME="$dir" command codex "$@" ;;
    *) echo "$name" >| "$CODEX_ACCOUNT_STATE"
       CODEX_HOME="$dir" command codex --no-daemon "$@" ;;
  esac
}
codex-rename() { command codex-usage --rename "$@"; }   # 該帳號有 codex 在跑時會拒絕
codex-alt() {
  local -a accts; mapfile -t accts < <(_codex_accounts)
  local cur; cur="$(cat "$CODEX_ACCOUNT_STATE" 2>/dev/null)"
  local next; next="$(_aiu_next "$cur" "${accts[@]}")"
  echo "Codex 帳號：${cur:-未知} → $next" >&2
  codex-as "$next" "$@"
}
codex-auto() {
  local best; best="$(command codex-usage --pick)" || return 1
  echo "→ 使用 $best" >&2
  codex-as "$best" "$@"
}

# ---- 跨工具 ------------------------------------------------------------------
# 所有工具的帳號用 *-auto 的評分一起比，開分數最高的那個。參與的工具、工具倍數：設定檔的 auto。
# 參數原樣傳給被選中的工具，而各工具的參數不一樣（接續對話：claude 是 -c，codex 是 resume --last），
# 所以帶參數時先用 ai-usage pick 看會選誰，或直接用該工具的 *-auto。
ai-auto() {
  local pick; pick="$(command ai-usage pick --tools claude,codex)" || return 1
  local tool="${pick%% *}" name="${pick#* }"
  echo "→ 使用 ${tool}-as $name" >&2
  "${tool}-as" "$name" "$@"
}

# ---- Tab 補全 ----------------------------------------------------------------
_claude_as_complete() { (( COMP_CWORD == 1 )) && mapfile -t COMPREPLY < <(compgen -W "$(_claude_accounts)" -- "${COMP_WORDS[1]}"); }
_codex_as_complete() { (( COMP_CWORD == 1 )) && mapfile -t COMPREPLY < <(compgen -W "$(_codex_accounts)" -- "${COMP_WORDS[1]}"); }
complete -F _claude_as_complete claude-as claude-rename
complete -F _codex_as_complete codex-as codex-rename
