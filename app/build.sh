#!/bin/zsh
# Build the menu bar app (needs the Xcode Command Line Tools).   編譯選單列 App
#   app/build.sh                 build for this machine, install into ~/Applications and open it
#   app/build.sh --universal     build for arm64 and x86_64
#   app/build.sh --out <folder>  put the .app in that folder (~/Applications is left alone)
#   app/build.sh --no-open       do not open it afterwards
set -e
OUT="$HOME/Applications"; OPEN=1; UNIVERSAL=0
while (( $# )); do
  case $1 in
    --universal) UNIVERSAL=1 ;;
    --no-open) OPEN=0 ;;
    --out) OUT="${2:A}"; shift ;;
  esac; shift
done
cd "${0:A:h}"
VERSION="$(cat ../VERSION 2>/dev/null || echo 0.0.0)"
APP="$OUT/AI Usage.app"
BUILD="$(mktemp -d)"
if (( UNIVERSAL )); then
  for arch in arm64 x86_64; do
    swiftc -O -parse-as-library -target "$arch-apple-macos14.0" Sources/*.swift -o "$BUILD/AIUsage-$arch"
  done
  lipo -create "$BUILD/AIUsage-arm64" "$BUILD/AIUsage-x86_64" -output "$BUILD/AIUsage"
else
  swiftc -O -parse-as-library -target "$(uname -m)-apple-macos14.0" Sources/*.swift -o "$BUILD/AIUsage"
fi
[[ $OUT == "$HOME/Applications" ]] && { pkill -x AIUsage 2>/dev/null || true; }
mkdir -p "$OUT"; rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
mv "$BUILD/AIUsage" "$APP/Contents/MacOS/"
cp icons/*.svg "$APP/Contents/Resources/"
cp Info.plist "$APP/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$APP/Contents/Info.plist"
codesign -s - --force "$APP" 2>/dev/null
rm -rf "$BUILD"
(( OPEN )) && open "$APP"
echo "Built $APP (v$VERSION)"
