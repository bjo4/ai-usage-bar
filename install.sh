#!/bin/zsh
# AI Usage Bar 安裝程式
#
#   一行安裝（不用 git、不用 Xcode）：
#     curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/install.sh | zsh
#   選項（放在 | zsh -s -- 後面）：
#     --no-app       只裝指令與 zsh 函式
#     --app-only     只裝選單列 App
#     --build        App 從原始碼編譯（需要 Xcode Command Line Tools）
#     --version vX   指定版本（預設最新 Release）
#   從 clone 下來的資料夾執行：./install.sh（App 會從原始碼編譯）
#
# 會做的事：指令 symlink 到 ~/.local/bin、~/.zshrc 加一行 source、建立 ~/.config/ai-usage/config.json、
# App 裝到 ~/Applications。解除安裝：uninstall.sh。
set -e
REPO="bjo4/ai-usage-bar"
BIN="$HOME/.local/bin"
CONFIG="$HOME/.config/ai-usage/config.json"
WANT_CLI=1; WANT_APP=1; BUILD=0; TAG=""
while (( $# )); do
  case $1 in
    --no-app) WANT_APP=0 ;;
    --app-only) WANT_CLI=0 ;;
    --build) BUILD=1 ;;
    --version) TAG="$2"; shift ;;
    *) echo "未知選項：$1" >&2; exit 1 ;;
  esac; shift
done
[[ $(uname) == Darwin ]] || {
  echo "這個安裝程式只支援 macOS。Linux / WSL 請用：" >&2
  echo "  uv tool install git+https://github.com/$REPO    （或 pipx install git+https://github.com/$REPO）" >&2
  echo "  echo 'eval \"\$(ai-usage init bash)\"' >> ~/.bashrc" >&2
  exit 1; }

# 從 clone 的資料夾執行 → 用本地檔案；用 curl | zsh 執行 → 下載 Release
SCRIPT="${(%):-%x}"   # 用 curl | zsh 執行時不是檔案路徑
ROOT="${SCRIPT:A:h}"
if [[ -f "$SCRIPT" && "${SCRIPT:t}" == install.sh && -f "$ROOT/bin/claude-usage" ]]; then
  LOCAL=1
  (( WANT_APP )) && BUILD=1
else
  LOCAL=0
  if [[ -z $TAG ]]; then
    TAG="$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -1)"
    [[ -n $TAG ]] || { echo "查不到最新版本（GitHub API 失敗）" >&2; exit 1; }
  fi
  ROOT="$HOME/.local/share/ai-usage-bar"
  echo "下載 AI Usage Bar $TAG…"
  TMP="$(mktemp -d)"
  curl -fsSL "https://github.com/$REPO/archive/refs/tags/$TAG.tar.gz" | tar -xz -C "$TMP"
  rm -rf "$ROOT"; mkdir -p "${ROOT:h}"
  mv "$TMP"/ai-usage-bar-* "$ROOT"
  rm -rf "$TMP"
fi

if (( WANT_CLI )); then
  command -v python3 >/dev/null || { echo "需要 python3（xcode-select --install 或 brew install python）" >&2; exit 1; }
  mkdir -p "$BIN"
  rm -f "$BIN/aiu_common.py"   # 1.1.0 以前的檔案
  for f in ai-usage claude-usage codex-usage agy-account; do
    if [[ -e "$BIN/$f" && ! -L "$BIN/$f" ]]; then
      mv "$BIN/$f" "$BIN/$f.bak"; echo "已備份舊的 $BIN/$f → $f.bak"
    fi
    ln -sf "$ROOT/bin/$f" "$BIN/$f"
  done
  echo "✓ 指令：ai-usage、claude-usage、codex-usage、agy-account（$BIN）"

  if [[ ! -f $CONFIG ]]; then
    mkdir -p "${CONFIG:h}"
    cat > "$CONFIG" <<'JSON'
{
  "claude": { "default": "personal", "order": ["personal"], "weights": {} },
  "codex":  { "default": "personal", "order": ["personal"], "weights": {} },
  "agy":    { "order": [], "weights": {} }
}
JSON
    echo "✓ 設定檔：$CONFIG"
  fi

  if ! grep -q "shell/ai-usage.zsh" "$HOME/.zshrc" 2>/dev/null; then
    { echo; echo "# Claude Code / Codex / Antigravity 多帳號切換（ai-usage-bar）"; echo "source \"$ROOT/shell/ai-usage.zsh\""; } >> "$HOME/.zshrc"
    echo "✓ zsh 函式：已加到 ~/.zshrc"
  fi
  [[ ":$PATH:" == *":$BIN:"* ]] || {
    grep -q 'export PATH="$HOME/.local/bin:$PATH"' "$HOME/.zshrc" 2>/dev/null ||
      echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.zshrc"
    echo "✓ 已把 ~/.local/bin 加到 PATH"
  }
fi

if (( WANT_APP )); then
  if (( BUILD )); then
    command -v swiftc >/dev/null || { echo "編譯 App 需要 Xcode Command Line Tools：xcode-select --install" >&2; exit 1; }
    "$ROOT/app/build.sh" ${AI_USAGE_NO_OPEN:+--no-open}
  else
    ZIP="AI-Usage-${TAG#v}.zip"
    TMP="$(mktemp -d)"
    curl -fsSL -o "$TMP/$ZIP" "https://github.com/$REPO/releases/download/$TAG/$ZIP"
    mkdir -p "$HOME/Applications"
    pkill -x AIUsage 2>/dev/null || true
    rm -rf "$HOME/Applications/AI Usage.app"
    ditto -x -k "$TMP/$ZIP" "$HOME/Applications"
    xattr -dr com.apple.quarantine "$HOME/Applications/AI Usage.app" 2>/dev/null || true
    rm -rf "$TMP"
    echo "✓ App：~/Applications/AI Usage.app"
    [[ -n $AI_USAGE_NO_OPEN ]] || open "$HOME/Applications/AI Usage.app"
  fi
fi

echo
echo "完成。開新的終端機（或執行 source ~/.zshrc）後可用 claude-as / codex-as / agy-as 等指令。"
echo "帳號設定：$CONFIG"
