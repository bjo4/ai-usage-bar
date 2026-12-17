#!/bin/bash
# Run the tests this machine can run. Nothing here goes online or touches real accounts:
# every test works in a throw-away HOME (with its own temporary Keychain on macOS) and fake tools.
#
#   tests/run.sh            unit tests + end-to-end tests
#   tests/run.sh unit       pytest only                      (needs pytest, or uv to fetch it)
#   tests/run.sh e2e        the shell functions in zsh / bash / fish (whichever are installed), renames, agy,
#                           the token log
#   tests/run.sh app        build the menu bar app and test it (macOS, needs swiftc)
#   tests/run.sh all        everything, including the app
set -u
cd "$(dirname "$0")/.."
want="${1:-default}"
failed=""
step() { echo; echo "──── $1"; shift; "$@" || failed="$failed
  $*"; }

unit() {
  if python3 -c 'import pytest' 2>/dev/null; then python3 -m pytest tests -q
  elif command -v uv >/dev/null; then uv run -q --no-project --with pytest python -m pytest tests -q
  else echo "pytest is not installed (pip install pytest, or install uv)"; return 1; fi
}

keychain() { [ "$(uname)" = Darwin ] && security default-keychain -d user 2>&1; }

e2e() {
  local rc=0 before; before="$(keychain)"
  for sh in zsh bash fish; do bash tests/e2e/launch.sh "$sh" || rc=1; done
  bash tests/e2e/rename.sh || rc=1
  bash tests/e2e/agy.sh || rc=1
  bash tests/e2e/tokens.sh || rc=1
  [ "$(keychain)" = "$before" ] || { echo "THE DEFAULT KEYCHAIN CHANGED: was $before, now $(keychain)"; rc=1; }
  return $rc
}

app() {
  [ "$(uname)" = Darwin ] || { echo "skip: the menu bar app is macOS only"; return 0; }
  command -v swiftc >/dev/null || { echo "swiftc not found (xcode-select --install)"; return 1; }
  local out rc=0; out="$(mktemp -d)"
  app/build.sh --out "$out" --no-open && bash tests/e2e/app.sh "$out/AI Usage.app/Contents/MacOS/AIUsage" || rc=1
  rm -rf "${out:?}"
  return $rc
}

case "$want" in
  unit) step "unit tests" unit ;;
  e2e)  step "end-to-end tests" e2e ;;
  app)  step "menu bar app" app ;;
  all)  step "unit tests" unit; step "end-to-end tests" e2e; step "menu bar app" app ;;
  default) step "unit tests" unit; step "end-to-end tests" e2e ;;
  *) sed -n '2,11p' "$0"; exit 2 ;;
esac
echo
if [ -n "$failed" ]; then echo "FAILED:$failed"; exit 1; fi
echo "All passed."
