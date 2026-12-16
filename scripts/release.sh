#!/bin/zsh
# Release the version in VERSION:  scripts/release.sh [--skip-tests] [--skip-ci] [--no-tap]
#
#   1. checks: clean tree, CHANGELOG.md has a section for the version, the commit is on origin/main and
#      its CI run passed, the local tests pass (tests/run.sh all)
#   2. builds the universal app (dist/AI-Usage-<version>.zip) and the Python package
#   3. tags v<version>, pushes the tag and creates the GitHub Release; the notes are that version's
#      section of CHANGELOG.md followed by how to install
#   4. publishes to PyPI (token from UV_PUBLISH_TOKEN or the Keychain item `pypi-token`; never printed)
#   5. updates the Homebrew tap (formula url + sha256, cask version + sha256), commits and pushes it.
#      The tap is expected in ~/Projects/homebrew-tap; set AI_USAGE_TAP to use another clone.
#
# 發佈 VERSION 裡的版本：檢查 → 編譯 → tag 與 GitHub Release（說明取自 CHANGELOG.md）→ PyPI → 更新 Homebrew tap。
set -e
cd "${0:A:h}/.."
V="$(cat VERSION)"; TAG="v$V"; REPO="bjo4/ai-usage-bar"
TAP="${AI_USAGE_TAP:-$HOME/Projects/homebrew-tap}"
TESTS=1; CI=1; DO_TAP=1
for a in "$@"; do
  case $a in
    --skip-tests) TESTS=0 ;;
    --skip-ci) CI=0 ;;
    --no-tap) DO_TAP=0 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done
die() { echo "release: $*" >&2; exit 1 }

# ---- 1. checks ------------------------------------------------------------------
[[ -z "$(git status --porcelain)" ]] || die "there are uncommitted changes"
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null && die "tag $TAG already exists"
NOTES="$(awk -v v="$V" '/^## / { if (on) exit; on = ($2 == v); next } on' CHANGELOG.md | sed -e '/./,$!d')"
[[ -n $NOTES ]] || die "CHANGELOG.md has no section \"## $V\""
git fetch -q origin main
[[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]] || die "HEAD is not origin/main (push first)"
if (( DO_TAP )); then
  [[ -d $TAP/.git ]] || die "no clone of the Homebrew tap at $TAP (set AI_USAGE_TAP, or use --no-tap)"
  [[ -z "$(git -C "$TAP" status --porcelain)" ]] || die "the tap at $TAP has uncommitted changes"
fi
if (( CI )); then
  state="$(gh run list --repo "$REPO" --workflow test.yml --commit "$(git rev-parse HEAD)" --limit 1 --json status,conclusion --jq '.[0] | "\(.status) \(.conclusion)"' 2>/dev/null || true)"
  [[ $state == "completed success" ]] || die "CI has not passed for this commit (${state:-no run found}); wait for it, or use --skip-ci"
fi
if (( TESTS )); then
  tests/run.sh all || die "tests failed"
fi

# ---- 2. build ---------------------------------------------------------------------
rm -rf dist; mkdir dist
app/build.sh --universal --no-open --out dist
ditto -c -k --sequesterRsrc --keepParent "dist/AI Usage.app" "dist/AI-Usage-$V.zip"
uv build -q --out-dir dist .        # wheel + sdist

# ---- 3. tag and GitHub Release ---------------------------------------------------
git tag -a "$TAG" -m "AI Usage Bar $V"
git push origin "$TAG"
gh release create "$TAG" "dist/AI-Usage-$V.zip" dist/ai_usage_bar-"$V"-py3-none-any.whl dist/ai_usage_bar-"$V".tar.gz --repo "$REPO" --title "AI Usage Bar $V" --notes-file - <<NOTES
$NOTES

## Install

**One line** (commands, shell functions and the menu bar app; no git or Xcode needed). Run it again to update.
\`\`\`zsh
curl -fsSL https://raw.githubusercontent.com/$REPO/main/install.sh | zsh
\`\`\`

**Homebrew**
\`\`\`zsh
brew install bjo4/tap/ai-usage-bar        # commands and shell functions
brew install --cask bjo4/tap/ai-usage     # menu bar app
\`\`\`

**App only**: download \`AI-Usage-$V.zip\` below, unzip it and drag the app to Applications. The app is not notarized by Apple: the first time, right-click it in Finder and choose Open, or run \`xattr -dr com.apple.quarantine "/Applications/AI Usage.app"\`.

**Linux / WSL** (commands only)
\`\`\`bash
uv tool install ai-usage-bar      # or: pipx install ai-usage-bar
echo 'eval "\$(ai-usage init bash)"' >> ~/.bashrc
\`\`\`

The app needs macOS 14 or later and runs on Apple Silicon and Intel. [All changes](https://github.com/$REPO/blob/main/CHANGELOG.md) · [中文說明](https://github.com/$REPO/blob/main/README.zh-TW.md)
NOTES

# ---- 4. PyPI ----------------------------------------------------------------------
[[ -n $UV_PUBLISH_TOKEN ]] || UV_PUBLISH_TOKEN="$(security find-generic-password -s pypi-token -w 2>/dev/null || true)"
if [[ -n $UV_PUBLISH_TOKEN ]]; then
  if UV_PUBLISH_TOKEN="$UV_PUBLISH_TOKEN" uv publish dist/ai_usage_bar-"$V"-py3-none-any.whl dist/ai_usage_bar-"$V".tar.gz; then
    echo "Published on PyPI: https://pypi.org/project/ai-usage-bar/$V/"
  else
    echo "release: publishing to PyPI FAILED; the GitHub Release exists. Retry with: uv publish dist/ai_usage_bar-$V*" >&2
  fi
else
  echo "release: no PyPI token (Keychain item pypi-token), skipped PyPI" >&2
fi

# ---- 5. Homebrew tap ---------------------------------------------------------------
ZIP_SHA="$(shasum -a 256 "dist/AI-Usage-$V.zip" | cut -d' ' -f1)"
curl -fsSL "https://github.com/$REPO/archive/refs/tags/$TAG.tar.gz" -o dist/src.tar.gz
SRC_SHA="$(shasum -a 256 dist/src.tar.gz | cut -d' ' -f1)"
echo
echo "sha256  app zip  $ZIP_SHA"
echo "sha256  source   $SRC_SHA"
if (( DO_TAP )); then
  git -C "$TAP" pull -q --ff-only
  python3 - "$TAP" "$V" "$ZIP_SHA" "$SRC_SHA" <<'PY'
import re, sys
tap, version, zip_sha, src_sha = sys.argv[1:]


def edit(path, changes):
    text = open(path).read()
    for pattern, replacement in changes:
        text, n = re.subn(pattern, replacement, text, count=1, flags=re.M)
        if n != 1:
            sys.exit(f"{path}: nothing matches {pattern}")
    open(path, "w").write(text)


edit(f"{tap}/Formula/ai-usage-bar.rb", [
    (r'(^  url ".*/archive/refs/tags/)v[^"/]+(\.tar\.gz")', rf"\g<1>v{version}\g<2>"),
    (r'(^  sha256 ")[0-9a-f]{64}(")', rf"\g<1>{src_sha}\g<2>")])
edit(f"{tap}/Casks/ai-usage.rb", [
    (r'(^  version ")[^"]+(")', rf"\g<1>{version}\g<2>"),
    (r'(^  sha256 ")[0-9a-f]{64}(")', rf"\g<1>{zip_sha}\g<2>")])
PY
  RUBY=/usr/bin/ruby; [[ -x $RUBY ]] || RUBY=ruby
  for f in Formula/ai-usage-bar.rb Casks/ai-usage.rb; do
    "$RUBY" -c "$TAP/$f" >/dev/null || die "$f is not valid Ruby after the edit; the tap was not pushed"
  done
  if git -C "$TAP" diff --quiet; then
    echo "Homebrew tap: already at $V"
  else
    git -C "$TAP" commit -qam "ai-usage-bar $V"
  fi
  git -C "$TAP" push -q
  echo "Homebrew tap updated: $(git -C "$TAP" log -1 --format='%h %s')"
fi
echo
echo "Released $TAG: https://github.com/$REPO/releases/tag/$TAG"
