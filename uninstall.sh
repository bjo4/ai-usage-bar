#!/bin/zsh
# 解除安裝 AI Usage Bar：移除指令、~/.zshrc 裡的 source 行、選單列 App。
# 不會刪除：設定檔 ~/.config/ai-usage、Keychain 裡的帳號 token、~/.codex-accounts。
#   curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/uninstall.sh | zsh
BIN="$HOME/.local/bin"
# Claude Code 的 statusLine 有用 ai-usage → 先還原成原本的
if grep -q 'ai-usage.* statusline' "$HOME/.claude/settings.json" 2>/dev/null && [[ -x "$BIN/ai-usage" ]]; then
  "$BIN/ai-usage" statusline --uninstall
fi
for f in ai-usage claude-usage codex-usage agy-account aiu_common.py; do
  [[ -L "$BIN/$f" && "$(readlink "$BIN/$f")" == *ai-usage-bar* ]] && rm -f "$BIN/$f" && echo "已移除 $BIN/$f"
done
if grep -q "shell/ai-usage.zsh" "$HOME/.zshrc" 2>/dev/null; then
  cp "$HOME/.zshrc" "$HOME/.zshrc.bak-ai-usage-uninstall"
  sed -i '' -e '/# Claude Code \/ Codex \/ Antigravity 多帳號切換/d' -e '/shell\/ai-usage.zsh/d' "$HOME/.zshrc"
  echo "已從 ~/.zshrc 移除（備份：~/.zshrc.bak-ai-usage-uninstall）"
fi
pkill -x AIUsage 2>/dev/null
for app in "$HOME/Applications/AI Usage.app" "/Applications/AI Usage.app"; do
  [[ -d $app ]] && rm -rf "$app" && echo "已移除 $app"
done
[[ -d "$HOME/.local/share/ai-usage-bar" ]] && rm -rf "$HOME/.local/share/ai-usage-bar" && echo "已移除 ~/.local/share/ai-usage-bar"
echo "完成。設定檔與 Keychain 裡的帳號沒有刪除。"
