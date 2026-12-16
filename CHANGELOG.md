# Changelog

What changed in each release, newest first. Dates are YYYY-MM-DD. How to upgrade: see [Updating](README.md#updating).

<!-- One line per item: GitHub shows line breaks inside release notes as they are, and scripts/release.sh copies the section of the version being released into the release notes. -->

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
- **Faster.** Claude and Codex accounts are queried at the same time, and the Antigravity result is reused for 2 minutes instead of running `agy usage` (about 2 s) every time. With one Antigravity account, `ai-usage` and `ai-usage pick` take about 0.4 s when run again within two minutes (about 2.7 s before).
- Claude usage cache: the lock is no longer held while a query is on the network, so the status line, the app and the commands do not wait for each other's queries. Two programs that need the same account at the same moment still send one query, not two.
- Cache files shared by the app and the commands are replaced in one step, so a reader never sees a half-written file.
- When the query for one tool fails, the table says why (it only said "query failed"), and the other tools are still shown.

### Fixed
- **Security:** the commands passed the Claude and Codex tokens to `curl` as command-line arguments, where other processes of the same user could read them (for example with `ps`) while the request ran. They are now sent over stdin, as the app already did.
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
