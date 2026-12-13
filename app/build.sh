#!/bin/zsh
# 編譯並安裝到 ~/Applications/AI Usage.app（需要 Xcode Command Line Tools）
set -e
cd "${0:A:h}"
APP="${AI_USAGE_APP:-$HOME/Applications/AI Usage.app}"
BUILD="$(mktemp -d)"
swiftc -O -parse-as-library -target "$(uname -m)-apple-macos14.0" Sources/*.swift -o "$BUILD/AIUsage"
pkill -x AIUsage 2>/dev/null || true
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
mv "$BUILD/AIUsage" "$APP/Contents/MacOS/"
cp icons/*.svg "$APP/Contents/Resources/"
cp Info.plist "$APP/Contents/Info.plist"
codesign -s - --force "$APP" 2>/dev/null
rm -rf "$BUILD"
[[ "$1" == --no-open ]] || open "$APP"
echo "已安裝：$APP"
