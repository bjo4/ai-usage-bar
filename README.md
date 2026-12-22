# AI Usage Bar

[![tests](https://github.com/bjo4/ai-usage-bar/actions/workflows/test.yml/badge.svg)](https://github.com/bjo4/ai-usage-bar/actions/workflows/test.yml)
[![PyPI](https://img.shields.io/pypi/v/ai-usage-bar)](https://pypi.org/project/ai-usage-bar/)

English | [繁體中文](README.zh-TW.md)

Use several **Claude Code**, **Codex** and **Antigravity CLI (agy)** accounts side by side. A macOS menu bar
app and a terminal command, `aub` (macOS, Linux, WSL), show the 5-hour and weekly quota of every account, and
one command reopens the tool with another account when the current one runs out, continuing the same
conversation.

[![AI Usage Bar intro video](docs/intro.gif)](docs/intro.mp4)

▶ [Intro video (48 seconds, MP4; captions in Chinese)](docs/intro.mp4)

## Features

**Menu bar app (AI Usage)**
- One logo per tool; the ring around it is the quota left on the current account (the smaller of 5-hour and
  weekly).
- The panel lists every account: 5-hour and weekly usage and the time until each resets. A white line marks
  how much of the window has passed; the bar turns orange when quota is being used faster than time passes.
- Marks the account "in use" and the "suggested" one (same scoring as `aub auto`). Hover over an account to
  open it in a terminal.
- The last row of the panel is token usage: what today's and the last 7 days' usage would cost at API
  prices. Click it for today / 7 days / 30 days per tool and account, and click an account for its models.
- The limits do not need the commands: the app reads the Keychain and `auth.json` itself. The token row is
  worked out by the `ai-usage` command, so it needs the commands installed. "Open at login" is in the gear
  menu.

**Commands (zsh, bash, fish)**

One command, `aub` (short for AI Usage Bar). `<tool>` is `claude`, `codex` or `agy` (agy: macOS only).

| Command | What it does |
|---|---|
| `aub` | One table with every account of all three tools: usage bars, time elapsed, suggested account (`--json`, `--fresh`) |
| `aub as <tool> <account> [args]` | Opens the tool with that account, for example `aub as claude work -c` |
| `aub alt <tool> [args]` | Opens with the account after the current one (out of quota: `/exit`, then `aub alt claude -c`) |
| `aub auto <tool> [args]` | Picks the account by remaining quota and reset time |
| `aub auto [args]` | Without a tool: compares the accounts of all three tools and opens the best one (see [Across tools](#across-tools-aub-auto)) |
| `aub pick` | Shows what `aub auto` would open and every account's score, without opening anything |
| `aub add <tool> <name>` | Adds an account (Claude: paste the token that `claude setup-token` prints; the others: sign in) |
| `aub rename <tool> <old> <new>` | Renames an account; login, config and usage history move together (see [Renaming an account](#renaming-an-account)) |
| `aub watch [seconds]` | The table, kept up to date in the terminal (every 60 s by default) |
| `aub tokens` | Token log: tokens used per account and model, and the cost at API prices (`--daily`, `--all`, `--json`, `--csv`) |
| `aub log` | Usage history: one curve per account (`--raw` lists records, `--csv` exports) |
| `aub statusline --install` | Shows the current account and the other accounts in Claude Code's status line |
| `aub line` | One-line summary for tmux / Starship / p10k (`--tmux`, `--ansi`) |
| `aub version` | The installed version, and whether a newer one exists (see [Updating](#updating)) |

`aub` came with version 1.9.0. The older names do the same and keep working:

| Older name | Same as |
|---|---|
| `ai-usage …` | `aub …` (the same program) |
| `claude-as`, `claude-alt`, `claude-auto`, `claude-add`, `claude-rename` | `aub as claude`, `aub alt claude`, `aub auto claude`, `aub add claude`, `aub rename claude` |
| `codex-as` …, `agy-as` … | The same with `codex` and `agy` |
| `ai-auto` | `aub auto` |
| `claude-usage`, `codex-usage`, `agy-usage` | One tool only: usage of every account (`--json`, `--pick`) |

## Install

The app needs macOS 14 or later and runs on Apple Silicon and Intel. The commands need python3 (3.9 or later;
on macOS it comes with the system or with `xcode-select --install`).

### 1. One line (macOS, recommended)

No git or Xcode needed. Downloads the latest release and installs the commands, the zsh functions and the
menu bar app:

```zsh
curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/install.sh | zsh
```

Commands only: `… | zsh -s -- --no-app`. App only: `… | zsh -s -- --app-only`. Running the same line again
updates.

### 2. Homebrew

```zsh
brew install bjo4/tap/ai-usage-bar        # commands and shell functions
brew install --cask bjo4/tap/ai-usage     # menu bar app
```

`aub` works right away. For Tab completion and the older names, load the shell functions (see
[Shell functions](#shell-functions-zsh-bash-fish)).

### 3. The app only

Download `AI-Usage-<version>.zip` from [Releases](https://github.com/bjo4/ai-usage-bar/releases/latest),
unzip it and drag the app to Applications. The app is not notarized by Apple: the first time, right-click it
in Finder and choose Open, or run:

```zsh
xattr -dr com.apple.quarantine "/Applications/AI Usage.app"
```

### 4. Linux / WSL (commands only)

Install from [PyPI](https://pypi.org/project/ai-usage-bar/) with [uv](https://docs.astral.sh/uv/) or pipx,
then load the shell functions:

```bash
uv tool install ai-usage-bar                       # or: pipx install ai-usage-bar
echo 'eval "$(aub init bash)"' >> ~/.bashrc
```

Claude Code and Codex are supported (switching accounts, the table, the status line, the usage history, the token
log). Switching Antigravity accounts works on macOS only for now.
The native Claude login is read from `~/.claude/.credentials.json`; tokens of accounts added with
`aub add claude` are kept in `~/.config/ai-usage/tokens/` (mode 600, the same way Claude Code stores its login on
Linux). This method also works on macOS if you only want the commands.

### 5. From source

```zsh
git clone https://github.com/bjo4/ai-usage-bar.git ~/Projects/ai-usage-bar
~/Projects/ai-usage-bar/install.sh        # builds the app from source (needs the Xcode Command Line Tools)
```

### Shell functions (zsh, bash, fish)

`aub` is an ordinary command and needs nothing else. The shell functions add three things: Tab completion
(subcommands, tools, account names), the older names (`claude-as`, `codex-alt`, `ai-auto`…), and a `claude` and
`codex` that remember which account is in use. The buttons of the menu bar app that open an account in a terminal
need them too. The one-line installer adds them to `~/.zshrc` for you; otherwise add one line to your shell's
start-up file:

| Shell | Line | File |
|---|---|---|
| zsh | `eval "$(aub init zsh)"` | `~/.zshrc` |
| bash | `eval "$(aub init bash)"` | `~/.bashrc` |
| fish | `aub init fish \| source` | `~/.config/fish/config.fish` |

The functions only forward to the command (`claude-as work -c` runs `ai-usage as claude work -c`), so the three
shells behave the same.

### Updating

You are told when a newer version exists:

- **Commands**: you are asked whether to update, after the table of `aub`, `claude-usage`, `codex-usage` or
  `agy-usage`, and before `aub as`, `aub auto`, `claude` and the others open a tool:

  ```
  ↑ Version 1.9.0 is available (you have 1.8.1)
    Update command: brew update && brew upgrade ai-usage-bar
    Update now? [Y/n]
  ```

  Enter or `y` runs that command (the one for the way you installed) and then goes on with what you were doing.
  After an `n` you are not asked again that day; the tables show a line instead. Ctrl-C cancels everything.
  Scripts are never held up: the question only appears when a person is at the terminal, and not for uses that
  end by themselves, such as `claude -p` or `codex exec`. `aub version` checks on demand.
- **Menu bar app**: a banner at the top of the panel with a Download button. "Check for updates" is in the
  gear menu.

| Installed with | Upgrade |
|---|---|
| One line | run the install line again |
| Homebrew | `brew upgrade ai-usage-bar`, `brew upgrade --cask ai-usage` |
| uv / pipx | `uv tool upgrade ai-usage-bar`, `pipx upgrade ai-usage-bar` |
| Source | `git pull`, then `app/build.sh` for the app (coming from 1.8.1 or older: `./install.sh --no-app` once, which adds `aub`) |

The check asks GitHub for the version number of the latest release, at most once a day; the request carries no
account or usage data. Opening a tool never waits for it: that check runs in the background, and the question
comes the next time. Output meant for programs (`--json`, `aub line`, the status line) neither checks nor
shows the notice. What changed in each version: [CHANGELOG.md](CHANGELOG.md).

To turn the automatic check and the question off, put `"update_check": false` at the top level of the config file (commands
and app), or set `AI_USAGE_NO_UPDATE_CHECK=1` (commands only). Checking by hand still works.

### Uninstalling

```zsh
curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/uninstall.sh | zsh
```

Removes the commands, the line in `~/.zshrc` and the app. The config file and the account tokens in the
Keychain are kept.

## Configuration

`~/.config/ai-usage/config.json` is shared by the app and the commands (example:
[`config.example.json`](config.example.json)):

```json
{
  "claude": { "default": "personal", "order": ["personal", "work"], "weights": { "work": 5 } },
  "codex":  { "default": "personal", "order": ["personal", "work"], "weights": { "work": 5 } },
  "agy":    { "order": ["personal", "work"], "weights": {} }
}
```

- `default`: the name this tool gives to the native login (`~/.claude`, `~/.codex`)
- `order`: the order used by `aub alt` and in lists
- `weights`: how many times the base plan's quota an account has (Max 5x = 5), so that `aub auto` can compare
  different plans; 1 when missing

Top-level keys (next to `claude` and `codex`):

- `lang`: `"zh"` or `"en"`, the interface language (see [Language](#language))
- `update_check`: `false` stops the automatic check for new versions
- `token_log`: `false` stops recording token usage in the background and hides the token row in the menu bar
  app; `prices` adds or changes the API price of a model (see Token log under [In the terminal](#in-the-terminal))
- `auto`: how `aub auto` chooses (see [Across tools](#across-tools-aub-auto)); by default every installed tool
  takes part with no extra weight

### Language

The commands and the app speak English and Traditional Chinese. By default they follow the system: the
commands use the terminal's locale (`LC_ALL` / `LC_MESSAGES` / `LANG`) and, when that says nothing, the macOS
language; the app uses the macOS language. Chinese locales get Chinese, everything else English.

To choose yourself, add `"lang": "zh"` (or `"en"`) to the config file, which applies to the commands and the
app, or set the environment variable `AI_USAGE_LANG`, which wins over the config file.

### Renaming an account

```zsh
aub rename claude work team      # codex and agy work the same way
```

An account's name is stored in more places than the config file, so rename with the command instead of
editing the file. The command changes all of these together:

- the login: the Keychain item or token file (Claude, Antigravity), the directory under `~/.codex-accounts/`
  (Codex)
- `default` / `order` / `weights` in the config file
- the usage cache and the usage history (the curve in `aub log` continues instead of splitting in two)
- the token log (`aub tokens` shows the account's earlier usage under the new name)

The native login can be renamed too (only `default` changes). Names may contain letters, digits and `. _ -`.

- A Claude Code that is already open is not affected; its status line starts using the new name by itself.
- A Codex account cannot be renamed while a codex started with it is running (it still points at the old
  directory). Close it first.

## In the terminal

Everything the app shows is also available from `aub` (install method 1 with `--no-app`, or only the
`ai-usage-bar` formula).

```zsh
aub                 # every account of every tool in one table
aub watch           # keeps updating; Ctrl-C to quit
```

```
                  5 hours                       7 days
Claude Code
 ▶  personal      ━───────┃─────  10% 1h59m     ━━━━━┃━───────  50% 4d3h
  ★ work          ━───────┃─────  10% 1h59m     ━━━───────┃───  20% 1d15h
Codex
  ★ personal      ━──────┃──────   5% 2h29m     ━━━━━━─────┃──  40% 1d5h     plus
    work          ━──────┃──────   5% 2h29m     ━━━━━━━━━┃━━━━  99% 2d1h     plus

▶ current  ★ auto pick  ┃ time elapsed  blue fine  orange ahead of time  red ≥90%
```

▶ is the account in use and ★ the one `aub auto` would pick. The ┃ on a bar shows how much of the window has
passed. Blue is fine, orange means quota is being used faster than time passes, red means 90% or more is
used, the same as in the app. The percentage is how much is used; the time is how long until the reset.

**Claude Code status line**

```zsh
aub statusline --install      # undo: aub statusline --uninstall
```

Shows the current account's 5-hour and weekly usage and the other accounts at the bottom of Claude Code. When
the current account is nearly used up it says which account `aub auto claude -c` would move to.
If you already have a statusLine command, it keeps working: its output is shown first.
The status line never goes online. The current account's numbers come from the data Claude Code passes in,
and they are written to the shared cache, so the app and `claude-usage` have one account less to query.
The account's name comes from an environment variable set by `aub as`, `aub alt`, `aub auto` and the `claude`
shell function. When the claude binary is run directly, the name is followed by "?" and nothing is recorded.

**Usage history**

Every reading (`aub`, `*-usage`, the app, the Claude Code status line) is recorded in
`~/.local/state/ai-usage/usage-<year>-<month>.jsonl`; while the numbers do not change, at most one record is
written every 30 minutes.

```zsh
aub log                       # weekly usage over the last 7 days and 5-hour usage over the last 24 hours, per account
aub log --days 30 --tool claude
aub log --raw                 # every record
aub log --csv > usage.csv     # export for a spreadsheet
```

**Token log**

`aub tokens` shows how many tokens each account and each model used, and what that would cost at API
prices (Claude Code, Codex and, experimentally, Antigravity). The menu bar app shows it at the bottom of its
panel.

```
Token usage · last 7 days
    account   model                requests  input  cache write  cache read  output  API price
Claude Code
    personal  claude-opus-5-5         1,204   3.6K         6.2M      310.6M    1.4M    $139.68
              claude-haiku-5-5           18     36       208.8K      120.6K   70.2K      $0.06
    work      claude-sonnet-5-5       2,310   4.6K         9.9M      465.9M    2.3M    $109.66
              claude-fable-5-2           96    288         1.4M       22.4M  403.2K     $42.26
Codex
    personal  gpt-6.3-astra             640   1.2M            —       75.3M  245.1K     $49.64

Total                                 4,268   1.2M        17.7M      874.3M    4.4M    $341.31
```

```zsh
aub tokens                       # the last 7 days: tool → account → model
aub tokens --daily --days 30     # one row per day
aub tokens --all --tool claude --account work    # --tool: claude, codex or agy
aub tokens --model opus          # only models whose name contains "opus"
aub tokens --csv > tokens.csv    # one row per day, account and model (--json for JSON)
```

- **Where the numbers come from.** The tools write the token counts of every request into their own session
  files on this computer (`~/.claude/projects`, `~/.codex/sessions`,
  `~/.gemini/antigravity-cli/conversations`). Only the model name and the counts are read, not the
  conversation, and nothing is sent anywhere. The sums per day are kept in `~/.local/state/ai-usage/tokens.db`.
- **Kept up to date in the background.** The tools delete old session files themselves (Claude Code after 30
  days by default), so new usage is read at most every 5 minutes whenever the status line refreshes, a tool is
  opened with `aub as`, `aub alt` or `aub auto`, or the table is shown, and every 10 minutes while the menu bar
  app is open. What was recorded stays after the session files are gone. The first run takes in everything
  the session files still hold.
- **Every request is counted once**, although the session files repeat it (one line per part of an answer,
  copies in subagent files and in resumed conversations).
- **Columns.** input = input that was not read from the cache; cache write / cache read = prompt caching;
  output includes thinking.
- **API price** is an estimate from the public price lists, as of the date printed under the table. It
  follows the cache prices, fast mode and the higher prices for long prompts. A subscription is not billed
  this way; the amount only puts the usage of different models into one unit. A model that is not in the list
  is shown without a price; add it (or change a price) in the config file, in USD per million tokens:

  ```json
  { "prices": { "some-new-model": { "in": 3, "out": 15, "cache_read": 0.3, "cache_write": 3.75 } } }
  ```
- **Accounts.** The session files name the account by its ID. It is matched to your account names through
  the native login, the organization ID that comes back with a Claude usage query, the Claude Code status
  line (`aub statusline --install`) and each Codex account's `auth.json`. Usage that cannot be matched
  is listed as `unknown`. A Claude conversation continued with another account (`aub alt claude -c`) is split
  between the two; a Codex session counts for the account that started it.
- **Antigravity (experimental).** The format of its conversation files is not documented; how to read them
  was worked out from the data, so a new version of Antigravity may stop this working (anything that cannot be
  read is skipped, never guessed). The files are opened read-only and without a lock, so a running agy is never
  held up. What differs from the other two tools:
  - The conversation files do not name the account. It is worked out from the log of each run of agy (who was
    signed in at that time). agy keeps those logs only for a while, so older usage is listed as `unknown`.
    Only a hash of the address is stored, not the address.
  - Cache-write tokens are not recorded, so the amount for Claude models used through it is on the low side.
  - Model names carry the thinking effort (`claude-sonnet-5-5-high`) and are priced as the model without it.
    Names that are on no public price list (trial models, for example) get no price; add one under `"prices"`.
- **Menu bar app.** The last row of the panel shows the amount for today and the last 7 days; clicking it
  shows today / 7 days / 30 days per tool, account and model. The app does not read session files itself: it
  runs `ai-usage tokens --days 30 --json` (when it starts and every 10 minutes), so it needs the command
  (1.7.0 or newer, in `~/.local/bin`, `/opt/homebrew/bin` or `/usr/local/bin`); without it the row says so.
  Running only the app keeps the log up to date as well.
- **Turning it off.** `"token_log": false` at the top level of the config file, or `AI_USAGE_NO_TOKEN_LOG=1`,
  stops the background reading and hides the row in the menu bar app. `aub tokens` still reads the
  session files when you run it.

**tmux / Starship / p10k**

`aub line` prints a one-line summary: for each tool, the current account's 5-hour and weekly usage in
percent (cached for 2 minutes), for example `Claude 27·18%  Codex 0·14%  Gemini 0·10%`.

```tmux
set -g status-right '#(aub line --tmux)'
```

```toml
# ~/.config/starship.toml
[custom.ai_usage]
command = "aub line"
when = true
```

## How it works

| Tool | Where the accounts are | Where the usage comes from |
|---|---|---|
| Claude Code | The native login, plus one long-lived token per extra account, stored as `claude-token-<name>` (macOS: Keychain; Linux: `~/.config/ai-usage/tokens/`) and passed in `CLAUDE_CODE_OAUTH_TOKEN`. All accounts share `~/.claude`, so `-c` / `-r` continue a conversation that another account started | Native login: `/api/oauth/usage`. Token accounts: a 1-token Haiku request, and the rate-limit headers of the response (this uses a very small amount of quota each time) |
| Codex | `~/.codex-accounts/<name>`: only `auth.json` belongs to the account, everything else is a symlink to `~/.codex`. Opened with `CODEX_HOME` | `chatgpt.com/backend-api/wham/usage` (what `/status` uses; costs no quota) |
| Antigravity CLI | agy has a single login (Keychain item `gemini`), so switching means replacing it; each account's copy is kept as `agy-token-<name>`. **Only one account can be in use at a time** | `agy usage` (current account only; the other accounts show their last record) |

- Claude results are cached in `~/.cache/ai-usage/claude-usage.json`, shared by the app, the commands and the
  status line, and reused for up to 10 minutes (1 minute for the `claude-usage` table, 2 for `aub auto`).
- When new Claude numbers cannot be had, the last ones stay on screen with the reason next to them. After an
  HTTP 429 nothing is queried for as long as the server's `retry-after` header says (15 minutes when there is
  none; never less than 1 minute or more than 6 hours). The native login's token is renewed only by Claude
  Code: once it has expired no query is sent, and the table says to start `claude` with that account once.
  The stored login is only ever read.
- A Claude plan without a 5-hour limit (the answer carries weekly numbers only) is shown as
  `no 5-hour limit`. For `aub auto` its 5-hour window counts as unused. What Claude Code gives the status
  line cannot tell such a plan from a 5-hour window that has not started, so an account that is in use
  is queried once to find out; the answer is kept from then on.
- The Antigravity result is reused for 2 minutes. `aub --fresh`, `claude-usage --fresh` and
  `agy-usage --fresh` skip the caches. Codex is asked every time.
- Accounts are queried at the same time, and no lock is held while a request is on the network, so the app,
  the commands and the status line do not hold each other up. When two of them need the same Claude account
  at the same moment, one query is sent and both use its result.
- The app refreshes Claude every 10 minutes and Codex / Antigravity every 3 minutes.
- Every request goes through the system's `curl` (so the system certificate store is used and a corporate CA
  works). Tokens are passed to curl on stdin; they never appear on a command line or in a log.

### Picking an account automatically (`aub auto` and the "suggested" mark)

Weekly quota that is not used before the reset is lost, so the account with the largest
`weekly quota left ÷ hours until the weekly reset × plan weight` goes first. When less than 40% of the 5-hour
window is left, the score is reduced in proportion. Accounts with less than 3% of the week left, or less than
10% of the 5-hour window left (unless it resets within 30 minutes), are skipped. So is an account the service
reports as limited (`rejected` for Claude, `limit_reached` for Codex). Claude's `allowed_warning` only means
"close to a limit": such an account is scored by its numbers like any other.

### Across tools (`aub auto`)

`aub auto claude`, `aub auto codex` and `aub auto agy` each choose among the accounts of one tool. `aub auto`
without a tool puts the accounts of all three tools together, compares them with the same score and opens the highest one (it runs
`aub as <tool> <account>` for you). So it may open Codex while Claude still has quota: Codex's week may be about
to reset with more left.

```zsh
aub pick      # only show who would be picked: every account's score and the reason
aub auto      # open it
```

```
  10.00  Claude Code  work      ×5  weekly 80% left, resets in 40h; 5h 90% left
   2.00  Codex        personal  ×1  weekly 60% left, resets in 30h; 5h 95% left
   0.50  Claude Code  personal  ×1  weekly 50% left, resets in 100h; 5h 90% left
    ✗    Codex        work      weekly 1% left, resets in 50h
→ using aub as claude work
```

How scores of different tools compare can be adjusted with the top-level `auto` key in the config file:

```json
{ "auto": { "tools": ["claude", "codex"], "weights": { "claude": 2 } } }
```

- `tools`: which tools take part; on a tie the earlier one wins. Default: those of `claude`, `codex`, `agy`
  that are installed
- `weights`: a multiplier for a tool's scores, e.g. `"claude": 2` doubles Claude's scores before comparing.
  Default: 1

Details:

- Arguments are passed as they are to the tool that wins, but the tools take different arguments (continue a
  conversation: `-c` for `claude` and `agy`, `resume --last` for `codex`). When you need arguments, look at
  `aub pick` first, or name the tool: `aub auto codex resume --last`.
- Antigravity can only be signed in to one account at a time: while an agy is running, only the signed-in
  account takes part. Which quota is looked at is the same as for `aub auto agy` (Gemini by default,
  `AGY_FAMILY=claude` for Claude / GPT).
- On Linux and WSL the choice is between Claude Code and Codex.

## Development

```zsh
tests/run.sh             # unit tests and end-to-end tests (zsh, bash and fish, whichever are installed)
tests/run.sh all         # …and build the menu bar app and test it (macOS)
app/build.sh             # build, install and restart the app
uv build                 # the Python package (src/ai_usage_bar; bin/ holds wrappers for running from source)
scripts/release.sh       # release the version in VERSION: checks, GitHub Release, PyPI, Homebrew tap
"$HOME/Applications/AI Usage.app/Contents/MacOS/AIUsage" --dump          # print the data the app fetched
"$HOME/Applications/AI Usage.app/Contents/MacOS/AIUsage" --render /tmp/x # save the panel and the menu bar icons as PNG
```

The tests never go online and never touch real accounts: they run in a temporary home directory (with its own
temporary Keychain on macOS) against fake `claude`, `codex`, `agy` and `curl` commands in `tests/fakebin`.
They need `pytest` (or [uv](https://docs.astral.sh/uv/), which fetches it). GitHub Actions runs them on Linux
(Python 3.9 and 3.13) and macOS for every push.

The account scoring exists twice, in Python for the commands (`src/ai_usage_bar/common.py`) and in Swift for
the app (`app/Sources/Score.swift`). Two checks keep them the same:

- `tests/score_vectors.json` holds cases with hand-checked results. `tests/test_score.py` runs them through
  the Python code and `AIUsage --selftest tests/score_vectors.json` through the Swift code.
- `tests/random_vectors.py` generates thousands of random accounts with the scores Python gives them, and the
  app has to arrive at the same numbers (`tests/e2e/app.sh`).

When you change the scoring, change both files and add a case to `score_vectors.json`.

The interface texts are written next to each other in the code, Chinese first: `tr("中文", "English")` in
Python and `L("中文", "English")` in Swift.

### Intro video

`video/intro.html` is an animation made with HTML and CSS in which every frame is a function of time.
`video/render.mjs` takes a screenshot of each frame with headless Chrome, and `video/encode.swift` encodes
them to MP4 with AVFoundation and to GIF with ImageIO (no ffmpeg needed). The accounts and numbers in the
video are made up.

```zsh
cd video && npm install && npm run render && npm run encode
```

## License

MIT. The icons come from [LobeHub Icons](https://github.com/lobehub/lobe-icons) (MIT, see
`app/icons/LICENSE-LobeHub.txt`). Claude, Codex and Antigravity are trademarks of their owners; this project
is not affiliated with Anthropic, OpenAI or Google.
