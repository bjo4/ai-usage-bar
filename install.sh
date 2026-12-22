#!/bin/zsh
# AI Usage Bar installer (macOS)   安裝程式
#
#   One line, no git or Xcode needed:
#     curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/install.sh | zsh
#   Options (after `| zsh -s --`):
#     --no-app       commands and zsh functions only
#     --app-only     menu bar app only
#     --build        build the app from source (needs the Xcode Command Line Tools)
#     --version vX   a specific version (default: the latest release)
#   From a clone: ./install.sh (the app is built from source)
#
# What it does: links the commands into ~/.local/bin, adds one `source` line to ~/.zshrc, creates
# ~/.config/ai-usage/config.json and puts the app in ~/Applications. To remove it all: uninstall.sh.
# 會做的事：指令 symlink 到 ~/.local/bin、~/.zshrc 加一行 source、建立設定檔、App 裝到 ~/Applications。
set -e
REPO="bjo4/ai-usage-bar"
BIN="$HOME/.local/bin"
CONFIG="$HOME/.config/ai-usage/config.json"

# Messages in Chinese or English, chosen like the commands do:
# AI_USAGE_LANG, "lang" in the config file, the terminal's locale, the macOS language.
LANG_PICK="${AI_USAGE_LANG:-}"
[[ -n $LANG_PICK ]] || LANG_PICK="$(sed -n 's/.*"lang" *: *"\([A-Za-z]*\)".*/\1/p' "$CONFIG" 2>/dev/null | head -1)"
if [[ -z $LANG_PICK ]]; then
  LANG_PICK="${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}"
  [[ -n $LANG_PICK && $LANG_PICK != C && $LANG_PICK != POSIX && $LANG_PICK != C.* && $LANG_PICK != POSIX.* ]] ||
    LANG_PICK="$(defaults read -g AppleLanguages 2>/dev/null | sed -n 's/^ *"\{0,1\}\([A-Za-z-]*\).*/\1/p' | sed -n '2p')"
fi
[[ ${LANG_PICK:l} == zh* ]] && ZH=1 || ZH=0
say() { if (( ZH )); then print -r -- "$1"; else print -r -- "$2"; fi }      # say "中文" "English"
die() { say "$1" "$2" >&2; exit 1 }

WANT_CLI=1; WANT_APP=1; BUILD=0; TAG=""
while (( $# )); do
  case $1 in
    --no-app) WANT_APP=0 ;;
    --app-only) WANT_CLI=0 ;;
    --build) BUILD=1 ;;
    --version) TAG="$2"; shift ;;
    *) die "未知選項：$1" "Unknown option: $1" ;;
  esac; shift
done
if [[ $(uname) != Darwin ]]; then
  say "這個安裝程式只支援 macOS。Linux / WSL 請用：" "This installer is for macOS. On Linux / WSL use:" >&2
  print -r -- "  uv tool install ai-usage-bar        # or: pipx install ai-usage-bar" >&2
  print -r -- "  echo 'eval \"\$(aub init bash)\"' >> ~/.bashrc" >&2
  exit 1
fi

# Run from a clone → use the local files; run as `curl | zsh` → download the release.
SCRIPT="${(%):-%x}"   # not a file path when run as curl | zsh
ROOT="${SCRIPT:A:h}"
if [[ -f "$SCRIPT" && "${SCRIPT:t}" == install.sh && -f "$ROOT/bin/claude-usage" ]]; then
  LOCAL=1
  (( WANT_APP )) && BUILD=1
else
  LOCAL=0
  if [[ -z $TAG ]]; then
    # Where releases/latest redirects to (the API would work too, but it is rate limited per IP address).
    TAG="$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$REPO/releases/latest" 2>/dev/null | sed -n 's#.*/releases/tag/##p')"
    [[ $TAG == v[0-9]* ]] || die "查不到最新版本（連不上 GitHub？）。可以用 --version v1.7.0 指定版本" \
                                 "Cannot find the latest version (is GitHub reachable?). You can name one with --version v1.7.0"
  fi
  ROOT="$HOME/.local/share/ai-usage-bar"
  say "下載 AI Usage Bar $TAG…" "Downloading AI Usage Bar $TAG…"
  TMP="$(mktemp -d)"
  curl -fsSL "https://github.com/$REPO/archive/refs/tags/$TAG.tar.gz" | tar -xz -C "$TMP"
  [[ -f "$(print -r -- "$TMP"/ai-usage-bar-*/bin/ai-usage(N[1]))" ]] || die "下載失敗：$TAG" "Download failed: $TAG"
  rm -rf "${ROOT:?}"; mkdir -p "${ROOT:h}"
  mv "$TMP"/ai-usage-bar-* "$ROOT"
  rm -rf "${TMP:?}"
fi

if (( WANT_CLI )); then
  command -v python3 >/dev/null || die "需要 python3（xcode-select --install 或 brew install python）" \
                                       "python3 is needed (xcode-select --install, or brew install python)"
  mkdir -p "$BIN"
  rm -f "$BIN/aiu_common.py"   # a file from before 1.1.0
  for f in aub ai-usage claude-usage codex-usage agy-account; do
    if [[ -e "$BIN/$f" && ! -L "$BIN/$f" ]]; then
      mv "$BIN/$f" "$BIN/$f.bak"; say "已備份舊的 $BIN/$f → $f.bak" "Kept the old $BIN/$f as $f.bak"
    fi
    ln -sf "$ROOT/bin/$f" "$BIN/$f"
  done
  say "✓ 指令：aub（ai-usage、claude-usage、codex-usage、agy-account 也都在）（$BIN）" \
      "✓ Commands: aub (also ai-usage, claude-usage, codex-usage, agy-account) ($BIN)"

  if [[ ! -f $CONFIG ]]; then
    mkdir -p "${CONFIG:h}"
    cat > "$CONFIG" <<'JSON'
{
  "claude": { "default": "personal", "order": ["personal"], "weights": {} },
  "codex":  { "default": "personal", "order": ["personal"], "weights": {} },
  "agy":    { "order": [], "weights": {} }
}
JSON
    say "✓ 設定檔：$CONFIG" "✓ Config file: $CONFIG"
  fi

  if ! grep -q "shell/ai-usage.zsh" "$HOME/.zshrc" 2>/dev/null; then
    { echo; echo "# ai-usage-bar: several Claude Code / Codex / Antigravity accounts (claude-as, codex-alt, ai-auto…)"
      echo "source \"$ROOT/shell/ai-usage.zsh\""; } >> "$HOME/.zshrc"
    say "✓ zsh 函式：已加到 ~/.zshrc" "✓ zsh functions: added to ~/.zshrc"
  fi
  [[ ":$PATH:" == *":$BIN:"* ]] || {
    grep -q 'export PATH="$HOME/.local/bin:$PATH"' "$HOME/.zshrc" 2>/dev/null ||
      echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.zshrc"
    say "✓ 已把 ~/.local/bin 加到 PATH" "✓ Added ~/.local/bin to PATH"
  }
fi

if (( WANT_APP )); then
  if (( BUILD )); then
    command -v swiftc >/dev/null || die "編譯 App 需要 Xcode Command Line Tools：xcode-select --install" \
                                        "Building the app needs the Xcode Command Line Tools: xcode-select --install"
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
    rm -rf "${TMP:?}"
    say "✓ App：~/Applications/AI Usage.app" "✓ App: ~/Applications/AI Usage.app"
    [[ -n $AI_USAGE_NO_OPEN ]] || open "$HOME/Applications/AI Usage.app"
  fi
fi

echo
if (( WANT_CLI )); then
  say "完成。開新的終端機（或執行 source ~/.zshrc）後可以開始用：aub（所有帳號的用量）、aub as claude <帳號>、aub auto；全部指令：aub --help" \
      "Done. Open a new terminal (or run: source ~/.zshrc) to start: aub (usage of every account), aub as claude <account>, aub auto. All commands: aub --help"
  say "用 bash 或 fish：把 eval \"\$(aub init bash)\" 加到 ~/.bashrc，或把 aub init fish | source 加到 ~/.config/fish/config.fish。" \
      "bash or fish: add  eval \"\$(aub init bash)\"  to ~/.bashrc, or  aub init fish | source  to ~/.config/fish/config.fish."
  say "帳號設定：$CONFIG" "Accounts and options: $CONFIG"
else
  say "完成。" "Done."
fi
