# Changelog

What changed in each release, newest first. Dates are YYYY-MM-DD. How to upgrade: see [Updating](README.md#updating).

<!-- One line per item: GitHub shows line breaks inside release notes as they are, and scripts/release.sh copies the section of the version being released into the release notes. -->

## 1.9.0 — 2026-12-22

### Added
- **`aub`: one short command for everything.** `aub` (AI Usage Bar) is the same program as `ai-usage`, and the tools are now opened through it as well: `aub as claude work -c`, `aub alt codex`, `aub auto claude`, `aub add claude work`, `aub rename claude work team`; `aub auto` without a tool compares every tool, like `ai-auto`. It is an ordinary command, so it works in scripts and without loading the shell functions. With them, Tab completes subcommands, tools and account names in zsh, bash and fish.
- **"Update now? [Y/n]"** When a newer version exists, the commands now ask whether to update instead of only printing the command: after the tables of `aub`, `claude-usage`, `codex-usage` and `agy-usage`, in `aub version`, and before `aub as`, `aub auto`, `claude`, `claude-as` and the others open a tool. Enter runs the update command for the way you installed, checks that the version really changed, and goes on with what you were doing.
- After an `n` the same version is not asked about again that day. Nobody is asked without a terminal, in the background, on CI, or for uses that end by themselves (`claude -p`, `codex exec`, `--json`…). `"update_check": false` and `AI_USAGE_NO_UPDATE_CHECK=1` turn the question off together with the check.

### Changed
- Opening a tool now also checks for a newer version, in the background and at most once a day like the tables; it never waits for the answer.
- The update command for a git clone is `git pull --ff-only`, for Homebrew `brew update && brew upgrade ai-usage-bar`, and the one-line installer is run with `--no-app` when the menu bar app is not in `~/Applications`.
- The help and the README use `aub`. When it is installed, the status line suggests `aub auto claude -c` instead of `claude-auto -c`.

### Notes
- Every older name keeps working as before: `ai-usage`, `claude-as`, `codex-alt`, `agy-auto`, `ai-auto`, `claude-usage` and the others.
- The question appears from this version on, so updating to 1.9.0 itself still takes the update command once.
- Installed from a git clone: `git pull` does not add the new command. Run `./install.sh --no-app` once; until then the shell functions provide `aub`.

## 1.8.1 — 2026-12-22

### Added
- API prices for Claude Opus 5.6 and Claude Sonnet 5.6 (released 2026-12-21). Usage already in the token log is priced as well; it was listed without an amount until now.

## 1.8.0 — 2026-12-18

### Added
- **Token log for Antigravity (experimental).** `ai-usage tokens` now includes Antigravity: requests, input, cached input and output per account and model, with the API price of the Gemini and Claude models it runs. `--tool agy` shows it alone.
- **The menu bar app shows token usage.** The last row of the panel gives what today's and the last 7 days' usage would cost at API prices; clicking it opens a page with today / 7 days / 30 days per tool and account, and each account opens to its models.
- API prices for the Gemini models on Google's price list, including the higher price of Gemini 3.1 Pro for prompts over 200,000 tokens and the new prices of Gemini 3.8 Flash and 3.6 Flash from 2027-01-01: usage is priced by the day it happened.

### Notes
- Antigravity's conversation files are in an undocumented format, so a new version of it may stop this working; what cannot be read is skipped. The files are opened read-only without a lock, and only token counts and model names are taken.
- Antigravity does not say which account made a request. That is worked out from the log of each of its runs, which it keeps only for a while: older usage is listed as "unknown". Only a hash of the address is stored. Cache-write tokens are not recorded by it.
- Model names from Antigravity carry the thinking effort (`claude-sonnet-5-5-high`) and are priced as the model without it. Models on no public price list (trial models, for example) have no price; `"prices"` in the config file adds one.
- The app gets the numbers by running the `ai-usage` command (1.7.0 or newer), when it starts and every 10 minutes, so running only the app now keeps the token log up to date. Without the command the row says so. `"token_log": false` hides the row.
- The panel is one row taller.

## 1.7.0 — 2026-12-18

### Added
- **Token log: `ai-usage tokens`.** Shows how many tokens each account and each model used (requests, input, cache write, cache read, output) for Claude Code and Codex, and what that usage would cost at API prices. `--daily` gives one row per day, `--days N` / `--all` set the period, `--tool`, `--account` and `--model` filter, `--json` and `--csv` export.
- The numbers come from the session files Claude Code and Codex already keep on this computer; only model names and token counts are read, not the conversations, and nothing goes online. Each request is counted once, however often the files repeat it. The sums per day are kept in `~/.local/state/ai-usage/tokens.db`, so they stay after the tools delete their old session files (Claude Code does after 30 days by default).
- The log is brought up to date in the background, at most every 5 minutes, when the Claude Code status line refreshes, when a tool is opened with `claude-as` and the other launchers, and when `ai-usage` runs. To turn that off: `"token_log": false` in the config file or `AI_USAGE_NO_TOKEN_LOG=1`.
- API prices are built in (as of 2026-12-17) and follow cache prices, fast mode and the higher prices for long prompts. `"prices"` in the config file adds a model that is missing or changes a price.
- Renaming an account carries its token records to the new name.
- `claude-usage --json` has two more fields per account: `stale` (`"429"`, `"expired"` or null: why the numbers are old) and `no5h` (the plan has no 5-hour limit).

### Changed
- **Old Claude numbers now come with the reason.** When usage cannot be refreshed, the last numbers are shown as before, and `claude-usage`, `ai-usage` and the menu bar app now say why next to them. Until now they were shown without a word, however old they were.
- After an HTTP 429 the wait follows the server's `retry-after` header (never less than 1 minute or more than 6 hours; 15 minutes when there is no header). It was always 15 minutes, so a longer wait asked for by the server was ignored.
- A Claude plan without a 5-hour limit is shown as "no 5-hour limit" in the tables and in the app, and the status line leaves the 5-hour figure out. It used to look like a 5-hour window with 0% used. An account that is in use is queried once to find out which kind of plan it has (the status line's data cannot tell); the answer is kept.

### Fixed
- **Native Claude login whose token had expired.** Only Claude Code renews that token, so it expires when all recent sessions ran on other accounts. The usage query then got HTTP 429, which was taken for a rate limit: it was tried again every 15 minutes and the table showed numbers that could be a day old. The expiry time is now checked first, no request is sent, and the table says to run `claude-as <name>` once. The stored login is only read, never changed.
- **An account close to a limit was treated as unusable.** Claude reports such an account as `allowed_warning`: still usable. `claude-auto` and `ai-auto` left it out, and the menu bar app showed "status allowed_warning" in place of its numbers. It is now scored and shown like any other account; only a status that does not start with `allowed` (such as `rejected`) takes an account out.

### Notes
- Antigravity is not in the token log yet: it keeps its usage in a format that is not documented.
- The menu bar app does not show tokens yet, and running only the app does not record them.
- Usage is matched to your account names through the native login, the organization ID returned with a Claude usage query, the Claude Code status line and each Codex account's `auth.json`. Usage that cannot be matched is listed as `unknown`.

## 1.6.0 — 2026-12-17

### Added
- **English interface.** The commands and the menu bar app now speak English and Traditional Chinese and follow the system language (the commands look at the terminal's `LANG` first). To force one, put `"lang": "zh"` or `"lang": "en"` at the top level of `~/.config/ai-usage/config.json`, or set `AI_USAGE_LANG`. The README is now in English, with a Chinese version in `README.zh-TW.md`.
- **fish support**: `ai-usage init fish | source`.
- **bash can use Antigravity accounts** (`agy-as`, `agy-alt`, `agy-auto`, `agy-add`, `agy-rename`), and `ai-auto` in bash now compares Antigravity accounts too (macOS).
- New subcommands `ai-usage as | alt | auto | native | add <tool>`. The logic that opens a tool with an account moved from the shell files into Python; `claude-as`, `codex-alt`, `ai-auto` and the others are now one-line functions that call these, so zsh, bash and fish behave the same.
- `agy-usage --fresh` asks Antigravity again instead of using the last result.
- `codex-add <name>` adds a Codex account (the same as `codex-as <name> login`, which still works).
- Tests in the repository (`tests/run.sh`), run on Linux and macOS for every push. The app (Swift) and the commands (Python) each have their own copy of the account scoring; both are now checked against the same cases (`tests/score_vectors.json`), and the app is also checked against thousands of random cases scored by the commands.
- This changelog. Release notes now list what changed.

### Changed
- **Faster.** Claude and Codex accounts are queried at the same time, and the Antigravity result is reused for 2 minutes instead of running `agy usage` (about 2 s) every time. With Antigravity signed in, `ai-usage` and `ai-usage pick` take about 0.4 s when run again within two minutes (about 2.7 s before).
- Claude usage cache: the lock is no longer held while a query is on the network, so the status line, the app and the commands do not wait for each other's queries. Two programs that need the same account at the same moment still send one query, not two.
- Cache files shared by the app and the commands are replaced in one step, so a reader never sees a half-written file.
- When the query for one tool fails, the table says why (it only said "query failed"), and the other tools are still shown.

### Fixed
- **Security:** the commands passed the Claude and Codex tokens to `curl` as command-line arguments, where any process on the machine could read them (for example with `ps`) while the request ran. They are now sent over stdin, as the app already did.
- `agy-as`, `agy-alt`, `agy-auto` and `ai-auto` could refuse to switch with "agy is running" when no agy was open: a usage query running in the background (the menu bar app sends one every few minutes, and one runs right after an agy session ends) was counted as a running agy. They now wait the few seconds it takes to finish.
- The app and the commands could score an account differently in unusual cases (a window whose reset time has passed, usage without a reset time, a weight that is not a number). Both now follow the same rules.

### Upgrading
- On a system set to English the output is now English. To keep Chinese: add `"lang": "zh"` to the config file.
- Open a new terminal after upgrading, so the new shell functions are loaded.

## 1.5.0 — 2026-12-17

### Added
- `ai-auto [args]`: compares the accounts of Claude Code, Codex and Antigravity with one score and opens the best one. `ai-usage pick` shows the ranking without opening anything.
- Top-level `auto` in the config file: which tools take part (`tools`) and a multiplier per tool (`weights`).

### Changed
- While an `agy` process is running, only the signed-in Antigravity account can be picked, and `agy-as <the signed-in account>` opens it instead of refusing.

## 1.4.1 — 2026-12-16

### Fixed
- The "new version" notice is printed after the table when the output is piped (it could appear in the middle).

## 1.4.0 — 2026-12-16

### Added
- Update check: the tables and the menu bar app say when a newer version exists and how to upgrade. `ai-usage version` checks on demand. At most one request a day, with no account or usage data in it; turn it off with `"update_check": false` or `AI_USAGE_NO_UPDATE_CHECK=1`.

## 1.3.0 — 2026-12-16

### Added
- Rename an account: `claude-rename`, `codex-rename`, `agy-rename <old> <new>`. The login, the config file, the caches and the usage records move together.

## 1.2.1 — 2026-12-14

### Added
- Published on PyPI as `ai-usage-bar`.

### Fixed
- `ai-usage init` printed a Homebrew path that stopped existing after the next `brew upgrade`.

## 1.2.0 — 2026-12-14

### Added
- Linux and WSL support for Claude Code and Codex (`uv tool install` / `pipx install`), with `ai-usage init bash`.
- Usage history: every reading is recorded, and `ai-usage log` draws it (`--raw`, `--csv`).

### Changed
- The commands are now a Python package (`src/ai_usage_bar`).

## 1.1.0 — 2026-12-14

### Added
- `ai-usage`: every account of every tool in one table, `ai-usage watch`, `ai-usage line` for tmux / Starship, and a status line for Claude Code (`ai-usage statusline --install`).

## 1.0.0 — 2026-12-14

First release.
- Menu bar app showing the 5-hour and weekly quota of every Claude Code, Codex and Antigravity account.
- `claude-as`, `claude-alt`, `claude-auto`, `claude-usage`, `claude-add` and the Codex and Antigravity equivalents (zsh).
- One-line installer, Homebrew tap, universal app build.
