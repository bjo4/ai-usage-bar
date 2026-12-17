# Shared setup for the end-to-end tests (bash 3.2 or newer). Source it, then call sandbox_setup.
#
# Everything runs in a throw-away HOME with the fake claude / codex / agy / curl from tests/fakebin first
# on PATH, so nothing goes online and no real account is involved. On macOS the sandbox also gets its own
# temporary Keychain: the real login Keychain is never read or written.
set -u
E2E="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$E2E/../.." && pwd)"
FAKEBIN="$REPO/tests/fakebin"
BIN_DIR="${AI_USAGE_TEST_BIN:-$REPO/bin}"      # set AI_USAGE_TEST_BIN to test an installed copy instead of the checkout
OS="$(uname)"
fail=0
passed=0

ok()  { passed=$((passed + 1)); echo "  ok   $1"; }
bad() { fail=1; echo "  FAIL $1"; }
chk() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }      # chk "what is expected" 'bash test'
finish() { echo "$passed passed$( ((fail)) && echo ", SOME FAILED")"; exit $fail; }
j() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))" "$1" "$2"; }

sandbox_setup() {
  SBX="$(mktemp -d "${TMPDIR:-/tmp}/ai-usage-e2e.XXXXXX")"
  SBX="$(cd "$SBX" && pwd -P)"
  export HOME="$SBX/home"
  export PATH="$FAKEBIN:$BIN_DIR:$PATH"
  export AI_USAGE_LANG=zh AI_USAGE_NO_UPDATE_CHECK=1 NO_COLOR=1 FAKE_CURL_DIR="$SBX/curl" FAKE_AGY_DIR="$SBX/agy"
  export AI_USAGE_NO_TOKEN_LOG=1                # no background scans of session files; tokens.sh turns them on where it tests them
  export FAKE_PS_KEEP="$SBX/"                   # tests/fakebin/ps hides every agy process outside the sandbox
  unset AI_USAGE_ACCOUNT AI_USAGE_CONFIG CLAUDE_CONFIG_DIR CLAUDE_CODE_OAUTH_TOKEN CODEX_HOME AGY_FAMILY FAKE_EXIT
  C="$HOME/.config/ai-usage/config.json"
  L="$HOME/.local/state/ai-usage"
  mkdir -p "$HOME/.config/ai-usage" "$HOME/.cache/ai-usage" "$HOME/.claude" "$L" "$FAKE_CURL_DIR" "$FAKE_AGY_DIR"
  NOW="$(date +%s)"
  trap sandbox_cleanup EXIT
  if [ "$OS" = Darwin ]; then
    KEYCHAIN="$HOME/Library/Keychains/test.keychain-db"
    mkdir -p "$HOME/Library/Keychains" "$HOME/Library/Preferences"
    security create-keychain -p test "$KEYCHAIN"
    security unlock-keychain -p test "$KEYCHAIN"
    security set-keychain-settings "$KEYCHAIN"
    security list-keychains -d user -s "$KEYCHAIN" >/dev/null
    security default-keychain -d user -s "$KEYCHAIN"
    case "$(security default-keychain -d user 2>&1)" in
      *"$KEYCHAIN"*) ;;
      *) echo "the sandbox Keychain is not the default one; refusing to run" >&2; exit 2 ;;
    esac
  fi
}

sandbox_cleanup() {
  case "$HOME" in "${SBX:?}"/*) ;; *) return ;; esac        # only ever delete inside the sandbox
  [ "$OS" = Darwin ] && security delete-keychain "$KEYCHAIN" 2>/dev/null
  rm -rf "${SBX:?}"
}

# ---- stored tokens: Keychain on macOS, files elsewhere -----------------------------
secret() {          # the stored value ("" if there is none)
  if [ "$OS" = Darwin ]; then security find-generic-password -s "$1" -w 2>/dev/null
  else cat "$HOME/.config/ai-usage/tokens/$1" 2>/dev/null; fi
}
has_secret() { [ -n "$(secret "$1")" ]; }
secret_names() {    # stored names that start with $1, on one line
  if [ "$OS" = Darwin ]; then security dump-keychain | sed -n 's/.*"svce"<blob>="\('"$1"'[^"]*\)".*/\1/p' | sort -u | tr '\n' ' '
  else ls "$HOME/.config/ai-usage/tokens" 2>/dev/null | grep "^$1" | sort | tr '\n' ' '; fi
}

# ---- fake usage data -----------------------------------------------------------------
# Reset times count from the moment the data is written (not from the start of the script), so the scores
# the tests expect do not drift on a slow machine.
claude_cache() {    # personal: weekly % used, hours until the reset; then the same two for work
  local now; now="$(date +%s)"
  cat > "$HOME/.cache/ai-usage/claude-usage.json" <<J
{"personal": {"at": $now, "r": {"h5": {"pct": 10, "resetsAt": $((now + 7200))}, "d7": {"pct": $1, "resetsAt": $((now + $2 * 3600))}}},
 "work":     {"at": $now, "r": {"h5": {"pct": 10, "resetsAt": $((now + 7200))}, "d7": {"pct": $3, "resetsAt": $((now + $4 * 3600))}}}}
J
}
codex_resp() {      # access token, weekly % used, hours until the reset
  local now; now="$(date +%s)"
  cat > "$FAKE_CURL_DIR/codex-$1.json" <<J
{"plan_type": "plus", "email": "x@example.com", "rate_limit": {
  "primary_window": {"used_percent": 5, "limit_window_seconds": 18000, "reset_at": $((now + 9000))},
  "secondary_window": {"used_percent": $2, "limit_window_seconds": 604800, "reset_at": $((now + $3 * 3600))}}}
J
}

# ---- run a command line in zsh / bash / fish with the functions loaded the documented way ----
in_shell() {
  case "$1" in
    zsh)  zsh -fc 'eval "$(ai-usage init zsh)"; '"$2" ;;
    bash) bash --noprofile --norc -c 'eval "$(ai-usage init bash)"; '"$2" ;;
    fish) fish --no-config -c 'ai-usage init fish | source; '"$2" ;;
    *) echo "unknown shell: $1" >&2; return 2 ;;
  esac
}
