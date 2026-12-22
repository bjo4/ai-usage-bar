#!/bin/zsh
# Uninstall AI Usage Bar: removes the commands, the `source` line in ~/.zshrc and the menu bar app.
# Kept: the config file ~/.config/ai-usage, the account tokens in the Keychain, ~/.codex-accounts.
# 解除安裝：移除指令、~/.zshrc 裡的 source 行、選單列 App；設定檔、Keychain 裡的帳號 token、~/.codex-accounts 不會刪除。
#   curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/uninstall.sh | zsh
BIN="$HOME/.local/bin"
CONFIG="$HOME/.config/ai-usage/config.json"
LANG_PICK="${AI_USAGE_LANG:-}"
[[ -n $LANG_PICK ]] || LANG_PICK="$(sed -n 's/.*"lang" *: *"\([A-Za-z]*\)".*/\1/p' "$CONFIG" 2>/dev/null | head -1)"
if [[ -z $LANG_PICK ]]; then
  LANG_PICK="${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}"
  [[ -n $LANG_PICK && $LANG_PICK != C && $LANG_PICK != POSIX && $LANG_PICK != C.* && $LANG_PICK != POSIX.* ]] ||
    LANG_PICK="$(defaults read -g AppleLanguages 2>/dev/null | sed -n 's/^ *"\{0,1\}\([A-Za-z-]*\).*/\1/p' | sed -n '2p')"
fi
[[ ${LANG_PICK:l} == zh* ]] && ZH=1 || ZH=0
say() { if (( ZH )); then print -r -- "$1"; else print -r -- "$2"; fi }      # say "中文" "English"

# Claude Code's statusLine uses ai-usage → put the previous one back first.
if grep -q 'ai-usage.* statusline' "$HOME/.claude/settings.json" 2>/dev/null && [[ -x "$BIN/ai-usage" ]]; then
  "$BIN/ai-usage" statusline --uninstall
fi
for f in aub ai-usage claude-usage codex-usage agy-account aiu_common.py; do
  [[ -L "$BIN/$f" && "$(readlink "$BIN/$f")" == *ai-usage-bar* ]] && rm -f "$BIN/$f" && say "已移除 $BIN/$f" "Removed $BIN/$f"
done
if grep -q "shell/ai-usage.zsh" "$HOME/.zshrc" 2>/dev/null; then
  cp "$HOME/.zshrc" "$HOME/.zshrc.bak-ai-usage-uninstall"
  sed -i '' -e '/# Claude Code \/ Codex \/ Antigravity 多帳號切換/d' -e '/^# ai-usage-bar: several Claude Code/d' \
            -e '/shell\/ai-usage.zsh/d' "$HOME/.zshrc"
  say "已從 ~/.zshrc 移除（備份：~/.zshrc.bak-ai-usage-uninstall）" "Removed from ~/.zshrc (backup: ~/.zshrc.bak-ai-usage-uninstall)"
fi
pkill -x AIUsage 2>/dev/null
for app in "$HOME/Applications/AI Usage.app" "/Applications/AI Usage.app"; do
  [[ -d $app ]] && rm -rf "$app" && say "已移除 $app" "Removed $app"
done
[[ -d "$HOME/.local/share/ai-usage-bar" ]] && rm -rf "$HOME/.local/share/ai-usage-bar" && say "已移除 ~/.local/share/ai-usage-bar" "Removed ~/.local/share/ai-usage-bar"
say "完成。設定檔與 Keychain 裡的帳號沒有刪除。" "Done. The config file and the accounts in the Keychain were not removed."
