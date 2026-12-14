#!/bin/zsh
# 發佈新版本：scripts/release.sh（版本號取自 VERSION）
#   1. 編譯 universal App → dist/AI-Usage-<版本>.zip
#   2. 打 tag v<版本>、推上 GitHub、建立 Release 並上傳 zip
#   3. 印出 Homebrew formula / cask 要更新的 sha256
set -e
cd "${0:A:h}/.."
V="$(cat VERSION)"; TAG="v$V"; REPO="bjo4/ai-usage-bar"
[[ -z "$(git status --porcelain)" ]] || { echo "有未提交的變更" >&2; exit 1; }
rm -rf dist; mkdir dist
app/build.sh --universal --no-open --out dist
ditto -c -k --sequesterRsrc --keepParent "dist/AI Usage.app" "dist/AI-Usage-$V.zip"
uv build -q --out-dir dist .        # Python 套件（wheel + sdist）
git tag -a "$TAG" -m "AI Usage Bar $V"
git push origin "$TAG"
gh release create "$TAG" "dist/AI-Usage-$V.zip" dist/ai_usage_bar-"$V"-py3-none-any.whl dist/ai_usage_bar-"$V".tar.gz --repo "$REPO" --title "AI Usage Bar $V" --notes-file - <<NOTES
## 安裝

**一行安裝**（指令＋zsh 函式＋選單列 App，不需要 git 或 Xcode）
\`\`\`zsh
curl -fsSL https://raw.githubusercontent.com/$REPO/main/install.sh | zsh
\`\`\`

**Homebrew**
\`\`\`zsh
brew install bjo4/tap/ai-usage-bar        # 指令＋zsh 函式
brew install --cask bjo4/tap/ai-usage     # 選單列 App
\`\`\`

**只要 App**：下載下方的 \`AI-Usage-$V.zip\`，解壓縮後拖到「應用程式」。App 沒有經過 Apple 公證，第一次開啟請在 Finder 按右鍵 →「打開」，
或執行 \`xattr -dr com.apple.quarantine "/Applications/AI Usage.app"\`。

**Linux／WSL（只有指令）**
\`\`\`bash
uv tool install ai-usage-bar      # 或 pipx install ai-usage-bar
echo 'eval "\$(ai-usage init bash)"' >> ~/.bashrc
\`\`\`

App 需要 macOS 14 以上，同時支援 Apple Silicon 與 Intel。
NOTES
# PyPI：token 取自 UV_PUBLISH_TOKEN，或 Keychain 的 pypi-token（不會印出來）
[[ -n $UV_PUBLISH_TOKEN ]] || UV_PUBLISH_TOKEN="$(security find-generic-password -s pypi-token -w 2>/dev/null)"
if [[ -n $UV_PUBLISH_TOKEN ]]; then
  UV_PUBLISH_TOKEN="$UV_PUBLISH_TOKEN" uv publish dist/ai_usage_bar-"$V"-py3-none-any.whl dist/ai_usage_bar-"$V".tar.gz &&
    echo "已發佈到 PyPI：https://pypi.org/project/ai-usage-bar/$V/"
else
  echo "沒有 PyPI token（Keychain pypi-token），略過 PyPI" >&2
fi
echo
echo "sha256（更新 homebrew-tap 用）："
echo "  zip     $(shasum -a 256 "dist/AI-Usage-$V.zip" | cut -d' ' -f1)"
curl -fsSL "https://github.com/$REPO/archive/refs/tags/$TAG.tar.gz" -o dist/src.tar.gz
echo "  tar.gz  $(shasum -a 256 dist/src.tar.gz | cut -d' ' -f1)"
