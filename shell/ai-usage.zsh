# ai-usage：Claude Code / Codex / Antigravity CLI 多帳號切換
# 在 ~/.zshrc 加上：source /path/to/ai-usage-bar/shell/ai-usage.zsh
# 帳號順序、原生登入的名稱、方案倍數：~/.config/ai-usage/config.json
#
#   <工具>-as <帳號> [參數]   用指定帳號開啟，例如 claude-as work -c
#   <工具>-alt [參數]         換「目前帳號的下一個」開啟（額度用完時 /exit 後 claude-alt -c 接續對話）
#   <工具>-auto [參數]        依剩餘額度與重置時間自動挑帳號
#   <工具>-usage              列出各帳號用量
#   <工具>-rename <舊名> <新名>  帳號改名（登入資料、設定檔、用量記錄一起改）
#   ai-auto [參數]            三個工具的帳號一起比，開最適合的工具與帳號（只看不開：ai-usage pick）
#   ai-usage [watch]          三個工具所有帳號一起看（watch = 持續更新）
# 工具：claude、codex、agy

# ---- Claude Code -------------------------------------------------------------
# 原生登入 = 設定檔 claude.default；其他帳號的 token（claude setup-token）存在 claude-token-<名稱>
# （macOS：Keychain；Linux / WSL：~/.config/ai-usage/tokens/，權限 600）
# 所有帳號共用 ~/.claude，所以 -c / -r 可以接續其他帳號的對話。
CLAUDE_ACCOUNT_STATE="$HOME/.claude/.current-account"
_claude_accounts() { command claude-usage --list; }
_claude_default() { command claude-usage --default; }
# AI_USAGE_ACCOUNT 給 ai-usage statusline 認帳號（同時開多個帳號時，狀態檔只記得最後一個）
claude() { local d; d="$(_claude_default)"; echo "$d" >| "$CLAUDE_ACCOUNT_STATE"; AI_USAGE_ACCOUNT="$d" command claude "$@"; }
claude-as() {
  local name="$1"; shift 2>/dev/null
  if [[ -z "$name" ]]; then
    echo "用法：claude-as <帳號名> [claude 參數]，例如 claude-as work -c" >&2
    echo "可用帳號（目前：$(cat "$CLAUDE_ACCOUNT_STATE" 2>/dev/null || echo 未知)）：" >&2
    _claude_accounts | sed 's/^/  /' >&2
    return 1
  fi
  if [[ "$name" == "$(_claude_default)" ]]; then
    echo "$name" >| "$CLAUDE_ACCOUNT_STATE"
    AI_USAGE_ACCOUNT="$name" env -u CLAUDE_CODE_OAUTH_TOKEN command claude "$@"; return
  fi
  local token
  token="$(command claude-usage --token "$name" 2>/dev/null)" || {
    echo "找不到帳號 $name（claude-token-$name）。新增：claude-add $name。可用帳號：" >&2
    _claude_accounts | sed 's/^/  /' >&2; return 1; }
  echo "$name" >| "$CLAUDE_ACCOUNT_STATE"
  AI_USAGE_ACCOUNT="$name" CLAUDE_CODE_OAUTH_TOKEN="$token" command claude "$@"
}
claude-add() {   # 新增帳號：執行 claude setup-token 後把 token 貼上，存進 Keychain
  [[ -z "$1" ]] && { echo "用法：claude-add <名稱>（先在瀏覽器登入該帳號，執行 claude setup-token 取得 token）" >&2; return 1; }
  local token
  read -rs "token?貼上 $1 的 token（sk-ant-oat…，不會顯示）：" || return 1; echo >&2
  print -r -- "$token" | command claude-usage --add "$1"
}
claude-rename() { command claude-usage --rename "$@"; }
claude-alt() {
  local -a accts; accts=(${(f)"$(_claude_accounts)"})
  local cur; cur="$(cat "$CLAUDE_ACCOUNT_STATE" 2>/dev/null)"
  local next=${accts[$(( ${accts[(Ie)$cur]} % ${#accts} + 1 ))]}   # 找不到目前帳號時 → 第 1 個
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
# 每個帳號只有自己的 auth.json，其餘（config、sessions、history…）symlink 回 ~/.codex，
# 所以 codex-alt resume --last 可以接續同一段對話。新帳號：codex-as <名稱> login
CODEX_ACCOUNTS_DIR="$HOME/.codex-accounts"
CODEX_ACCOUNT_STATE="$CODEX_ACCOUNTS_DIR/.current"
# 不共用：登入資料、lock、背景服務（daemon 會沿用第一個開的帳號）
_CODEX_PRIVATE=(auth.json auth.json.lock auth.lock app-server-daemon app-server-control ipc .DS_Store)
_codex_accounts() { command codex-usage --list; }
_codex_default() { command codex-usage --default; }
_codex_sync() {   # 補上 ~/.codex 新出現的項目、清掉失效的 symlink
  local dir="$1" f n
  mkdir -p "$dir"
  for f in "$HOME/.codex"/*(DN) "$HOME/.codex"/.*(DN); do
    n=${f:t}
    (( ${_CODEX_PRIVATE[(Ie)$n]} )) && continue
    [[ -e "$dir/$n" || -L "$dir/$n" ]] || ln -s "$f" "$dir/$n"
  done
  for f in "$dir"/*(D@N); do [[ -e $f ]] || rm -f "$f"; done
}
codex() { mkdir -p "$CODEX_ACCOUNTS_DIR"; _codex_default >| "$CODEX_ACCOUNT_STATE"; command codex "$@"; }
codex-as() {
  local name="$1"; shift 2>/dev/null
  if [[ -z "$name" ]]; then
    echo "用法：codex-as <帳號名> [codex 參數]；新帳號：codex-as <名稱> login" >&2
    echo "可用帳號（目前：$(cat "$CODEX_ACCOUNT_STATE" 2>/dev/null || echo 未知)）：" >&2
    _codex_accounts | sed 's/^/  /' >&2; return 1
  fi
  if [[ $name == "$(_codex_default)" ]]; then codex "$@"; return; fi
  local dir="$CODEX_ACCOUNTS_DIR/$name"
  if [[ ! -d $dir && "$1" != login ]]; then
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
  local -a accts; accts=(${(f)"$(_codex_accounts)"})
  local cur; cur="$(cat "$CODEX_ACCOUNT_STATE" 2>/dev/null)"
  local next=${accts[$(( ${accts[(Ie)$cur]} % ${#accts} + 1 ))]}
  echo "Codex 帳號：${cur:-未知} → $next" >&2
  codex-as "$next" "$@"
}
codex-auto() {
  local best; best="$(command codex-usage --pick)" || return 1
  echo "→ 使用 $best" >&2
  codex-as "$best" "$@"
}

# ---- Antigravity CLI（agy）---------------------------------------------------
# 所有 agy 共用 Keychain 裡同一筆登入，切換 = 替換那筆 → 同一時間只能用一個帳號，
# 有 agy 在跑時 agy-as 會拒絕切換。邏輯在 agy-account。
_agy_accounts() { command agy-account list | awk '{print $(NF-1)}'; }
agy-as() {
  local name="$1"; shift 2>/dev/null
  if [[ -z "$name" ]]; then
    echo "用法：agy-as <帳號名> [agy 參數]；新增帳號：agy-add <名稱>" >&2
    command agy-account list >&2; return 1
  fi
  command agy-account switch "$name" || return 1
  command agy "$@"
  local rc=$?
  ( command agy-account record >/dev/null 2>&1 & )   # 記下用量給 agy-usage / agy-auto
  return $rc
}
agy-alt() {
  local -a accts; accts=(${(f)"$(_agy_accounts)"})
  local cur; cur="$(command agy-account current)"
  local next=${accts[$(( ${accts[(Ie)$cur]} % ${#accts} + 1 ))]}
  agy-as "$next" "$@"
}
agy-auto() {   # 預設看 Gemini 額度，AGY_FAMILY=claude 改看 Claude/GPT
  local best; best="$(command agy-account usage --pick)" || return 1
  echo "→ 使用 $best" >&2
  agy-as "$best" "$@"
}
agy-usage() { command agy-account usage "$@"; }
agy-rename() { command agy-account rename "$@"; }
agy-add() {   # 新增帳號：存回目前帳號 → 清空 → agy login → 存成 <名稱>；失敗就還原
  [[ -z "$1" ]] && { echo "用法：agy-add <名稱>" >&2; return 1; }
  local prev; prev="$(command agy-account current)"
  command agy-account clear || return 1
  if command agy login && command agy-account save "$1"; then
    command agy-account record >/dev/null
  else
    echo "登入未完成，還原成 $prev" >&2
    [[ -n $prev && $prev != \(* ]] && command agy-account switch "$prev"
    return 1
  fi
}

# ---- 跨工具 ------------------------------------------------------------------
# 所有工具的帳號用 *-auto 的評分一起比，開分數最高的那個。參與的工具、工具倍數：設定檔的 auto。
# 參數原樣傳給被選中的工具，而各工具的參數不一樣（接續對話：claude / agy 是 -c，codex 是 resume --last），
# 所以帶參數時先用 ai-usage pick 看會選誰，或直接用該工具的 *-auto。
ai-auto() {
  local pick; pick="$(command ai-usage pick)" || return 1
  local tool="${pick%% *}" name="${pick#* }"
  echo "→ 使用 ${tool}-as $name" >&2
  "${tool}-as" "$name" "$@"
}

# ---- Tab 補全 ----------------------------------------------------------------
if (( $+functions[compdef] )); then
  _claude_as_complete() { (( CURRENT == 2 )) && compadd -- ${(f)"$(_claude_accounts)"}; }
  _codex_as_complete() { (( CURRENT == 2 )) && compadd -- ${(f)"$(_codex_accounts)"}; }
  _agy_as_complete() { (( CURRENT == 2 )) && compadd -- ${(f)"$(_agy_accounts)"}; }
  compdef _claude_as_complete claude-as claude-rename
  compdef _codex_as_complete codex-as codex-rename
  compdef _agy_as_complete agy-as agy-rename
fi
