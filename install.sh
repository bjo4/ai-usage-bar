#!/bin/zsh
# 安裝：CLI 指令 → ~/.local/bin（symlink）、zsh 函式 → ~/.zshrc、選單列 App → ~/Applications
set -e
ROOT="${0:A:h}"
BIN="$HOME/.local/bin"
CONFIG="$HOME/.config/ai-usage/config.json"

command -v python3 >/dev/null || { echo "需要 python3" >&2; exit 1; }

mkdir -p "$BIN"
for f in claude-usage codex-usage agy-account aiu_common.py; do
  if [[ -e "$BIN/$f" && ! -L "$BIN/$f" ]]; then
    mv "$BIN/$f" "$BIN/$f.bak"; echo "已備份舊的 $BIN/$f → $f.bak"
  fi
  ln -sf "$ROOT/bin/$f" "$BIN/$f"
done
echo "✓ 指令：$BIN/{claude-usage,codex-usage,agy-account}"

if [[ ! -f $CONFIG ]]; then
  mkdir -p "${CONFIG:h}"
  cat > "$CONFIG" <<'JSON'
{
  "claude": { "default": "personal", "order": ["personal"], "weights": {} },
  "codex":  { "default": "personal", "order": ["personal"], "weights": {} },
  "agy":    { "order": [], "weights": {} }
}
JSON
  echo "✓ 設定檔：$CONFIG（範例見 config.example.json）"
fi

LINE="source \"$ROOT/shell/ai-usage.zsh\""
if ! grep -q "shell/ai-usage.zsh" "$HOME/.zshrc" 2>/dev/null; then
  { echo; echo "# Claude Code / Codex / Antigravity 多帳號切換（ai-usage-bar）"; echo "$LINE"; } >> "$HOME/.zshrc"
  echo "✓ 已加到 ~/.zshrc（開新終端機或 source ~/.zshrc 生效）"
fi
[[ ":$PATH:" == *":$BIN:"* ]] || echo "⚠ $BIN 不在 PATH，請在 ~/.zshrc 加上 export PATH=\"$BIN:\$PATH\""

if command -v swiftc >/dev/null && [[ "$1" != --no-app ]]; then
  "$ROOT/app/build.sh"
else
  echo "略過 App（需要 Xcode Command Line Tools：xcode-select --install）"
fi
