# AI Usage Bar

[![tests](https://github.com/bjo4/ai-usage-bar/actions/workflows/test.yml/badge.svg)](https://github.com/bjo4/ai-usage-bar/actions/workflows/test.yml)
[![PyPI](https://img.shields.io/pypi/v/ai-usage-bar)](https://pypi.org/project/ai-usage-bar/)

[English](README.md) | 繁體中文

同時使用多個 **Claude Code**、**Codex**、**Antigravity CLI（agy）** 帳號。macOS 選單列 App 加上終端機指令 `aub`（macOS、Linux、WSL），
可以看每個帳號的 5 小時／7 天額度；目前帳號額度用完時，一個指令換另一個帳號重開，接續同一段對話。

[![AI Usage Bar 介紹影片](docs/intro.gif)](docs/intro.mp4)

▶ [完整介紹影片（48 秒，MP4）](docs/intro.mp4)

## 功能

**選單列 App（AI Usage）**
- 每個工具一個 logo，外圈是目前帳號的剩餘額度（5 小時與 7 天較少者）
- 點開面板：每個帳號的 5 小時／7 天已用 %、距重置時間；白線標出窗口時間進度，用得比時間快會變橘色
- 標出「使用中」與「建議」帳號（與 `aub auto` 相同評分）；滑鼠移到帳號上可直接在終端機開啟
- 面板最下面一列是 token 用量：今天與最近 7 天的用量照 API 定價是多少錢；點進去可以切換今天／7 天／30 天，
  看每個工具、每個帳號用了多少，再點帳號看各模型
- 額度不需要安裝指令，App 自己讀 Keychain／`auth.json` 查詢；token 用量那一列由 `ai-usage` 指令計算，
  要裝指令才有。「登入時啟動」在齒輪選單

**指令（zsh、bash、fish）**

只有一個指令 `aub`（AI Usage Bar 的縮寫）。`<工具>` 是 `claude`、`codex` 或 `agy`（agy 只支援 macOS）。

| 指令 | 作用 |
|---|---|
| `aub` | 三個工具所有帳號一張表：長條、時間進度、建議帳號（`--json`、`--fresh`） |
| `aub as <工具> <帳號> [參數]` | 用指定帳號開啟，例如 `aub as claude work -c` |
| `aub alt <工具> [參數]` | 換「目前帳號的下一個」開啟（額度用完：`/exit` → `aub alt claude -c`） |
| `aub auto <工具> [參數]` | 依剩餘額度與重置時間自動挑帳號 |
| `aub auto [參數]` | 沒寫工具：三個工具的帳號一起比，開最適合的工具與帳號（見[跨工具](#跨工具aub-auto)） |
| `aub pick` | 只顯示 `aub auto` 會選誰和每個帳號的分數，不開啟 |
| `aub add <工具> <名稱>` | 新增帳號（Claude 貼上 `claude setup-token` 產生的 token；其他工具會開啟登入流程） |
| `aub rename <工具> <舊名> <新名>` | 帳號改名，登入資料、設定檔、用量記錄一起改（見[帳號改名](#帳號改名)） |
| `aub watch [秒數]` | 同一張表，在終端機持續更新（預設 60 秒） |
| `aub tokens` | Token 記錄：每個帳號、每個模型用了多少 tokens，以及等同 API 價格（`--daily`、`--all`、`--json`、`--csv`） |
| `aub log` | 用量記錄：每個帳號一條曲線（`--raw` 逐筆、`--csv` 匯出） |
| `aub statusline --install` | 在 Claude Code 底部狀態列顯示目前帳號與其他帳號用量 |
| `aub line` | 一行摘要，給 tmux／Starship／p10k 用（`--tmux`、`--ansi`） |
| `aub version` | 目前版本，並檢查有沒有新版（見[更新](#更新)） |

`aub` 從 1.9.0 開始提供。舊的名稱作用相同，照常可用：

| 舊的名稱 | 等同 |
|---|---|
| `ai-usage …` | `aub …`（同一支程式） |
| `claude-as`、`claude-alt`、`claude-auto`、`claude-add`、`claude-rename` | `aub as claude`、`aub alt claude`、`aub auto claude`、`aub add claude`、`aub rename claude` |
| `codex-as` …、`agy-as` … | 同上，工具換成 `codex`、`agy` |
| `ai-auto` | `aub auto` |
| `claude-usage`、`codex-usage`、`agy-usage` | 只看單一工具各帳號的用量（`--json`、`--pick`） |

## 安裝

App 需要 macOS 14 以上，同時支援 Apple Silicon 與 Intel。指令需要 python3（3.9 以上；macOS 內建，或 `xcode-select --install`）。

### 方法一：一行安裝（macOS，推薦）

不需要 git 或 Xcode，會下載最新 Release，安裝指令、zsh 函式與選單列 App：

```zsh
curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/install.sh | zsh
```

只要指令：`… | zsh -s -- --no-app`；只要 App：`… | zsh -s -- --app-only`。再執行一次同一行就是更新。

### 方法二：Homebrew

```zsh
brew install bjo4/tap/ai-usage-bar        # 指令＋shell 函式
brew install --cask bjo4/tap/ai-usage     # 選單列 App
```

裝完就能用 `aub`。要 Tab 補全和舊的名稱，再載入 shell 函式（見 [Shell 函式](#shell-函式zshbashfish)）。

### 方法三：只下載 App

到 [Releases](https://github.com/bjo4/ai-usage-bar/releases/latest) 下載 `AI-Usage-<版本>.zip`，解壓縮後拖到「應用程式」。
App 沒有經過 Apple 公證，第一次開啟請在 Finder 對它按右鍵 →「打開」，或執行：

```zsh
xattr -dr com.apple.quarantine "/Applications/AI Usage.app"
```

### 方法四：Linux／WSL（只有指令）

從 [PyPI](https://pypi.org/project/ai-usage-bar/) 安裝（[uv](https://docs.astral.sh/uv/) 或 pipx），再載入 shell 函式：

```bash
uv tool install ai-usage-bar                       # 或 pipx install ai-usage-bar
echo 'eval "$(aub init bash)"' >> ~/.bashrc
```

支援 Claude Code 與 Codex（切換帳號、用量表、狀態列、用量記錄、token 記錄）；Antigravity 的多帳號切換目前只支援 macOS。
Claude 原生登入讀 `~/.claude/.credentials.json`；用 `aub add claude` 加入的其他帳號 token 存在 `~/.config/ai-usage/tokens/`（權限 600，和 Claude Code 在 Linux 上存登入的方式相同）。
macOS 也可以用這個方法只裝指令。

### 方法五：從原始碼

```zsh
git clone https://github.com/bjo4/ai-usage-bar.git ~/Projects/ai-usage-bar
~/Projects/ai-usage-bar/install.sh        # App 會從原始碼編譯（需要 Xcode Command Line Tools）
```

### Shell 函式（zsh、bash、fish）

`aub` 是一般的指令，不用載入任何東西。Shell 函式另外提供三樣：Tab 補全（子指令、工具、帳號名稱）、舊的名稱（`claude-as`、`codex-alt`、`ai-auto`…），
以及會記住目前用哪個帳號的 `claude`、`codex`。選單列 App 的「在終端機開啟」按鈕也要有這些函式才能用。
一行安裝會自動加到 `~/.zshrc`；其他安裝方式請在 shell 的啟動檔加一行：

| Shell | 要加的一行 | 檔案 |
|---|---|---|
| zsh | `eval "$(aub init zsh)"` | `~/.zshrc` |
| bash | `eval "$(aub init bash)"` | `~/.bashrc` |
| fish | `aub init fish \| source` | `~/.config/fish/config.fish` |

這些函式只是轉呼叫（`claude-as work -c` 就是執行 `ai-usage as claude work -c`），所以三種 shell 的行為一樣。

### 更新

有新版時會主動提示，不用自己去查：

- **指令**：直接問你要不要更新。時機是 `aub`、`claude-usage`、`codex-usage`、`agy-usage` 印完表格之後，以及 `aub as`、`aub auto`、`claude` 等指令開工具之前：

  ```
  ↑ 有新版 1.9.0（目前 1.8.1）
    更新指令：brew update && brew upgrade ai-usage-bar
    現在更新嗎？[Y/n]
  ```

  按 Enter 或 `y` 就執行畫面上那行指令（依你的安裝方式而定），更新完接著做原本要做的事。回答 `n` 的話當天不再問，只在表格最後留一行提示。Ctrl-C 則全部取消。
  腳本不會被卡住：只有真人在終端機前才會問，`claude -p`、`codex exec` 這類跑完就結束的用法也不問。隨時可以執行 `aub version` 手動檢查。
- **選單列 App**：面板上方出現「有新版」，按「下載」開啟下載頁。齒輪選單的「檢查更新」可以手動查。

| 安裝方式 | 升級 |
|---|---|
| 一行安裝 | 重新執行安裝指令 |
| Homebrew | `brew upgrade ai-usage-bar`、`brew upgrade --cask ai-usage` |
| uv／pipx | `uv tool upgrade ai-usage-bar`、`pipx upgrade ai-usage-bar` |
| 原始碼 | `git pull`，App 再執行一次 `app/build.sh`（從 1.8.1 以前升上來的，執行一次 `./install.sh --no-app` 才會有 `aub`） |

檢查方式是向 GitHub 查最新 Release 的版本號，一天最多一次，請求裡不帶任何帳號或用量資料。開工具時不會等它：在背景檢查，下次開的時候才問。給程式讀的輸出（`--json`、`aub line`、狀態列）不檢查也不顯示。
每一版改了什麼：[CHANGELOG.md](CHANGELOG.md)（英文）。

不想自動檢查、也不想被問：在設定檔最上層加 `"update_check": false`（指令和 App 都會關掉），或設環境變數 `AI_USAGE_NO_UPDATE_CHECK=1`（只關指令）。關掉後仍可手動檢查。

### 解除安裝

```zsh
curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/uninstall.sh | zsh
```

會移除指令、`~/.zshrc` 裡的那一行與 App；設定檔與 Keychain 裡的帳號 token 不會刪除。

## 設定檔

`~/.config/ai-usage/config.json`（App 與指令共用，範例見 [`config.example.json`](config.example.json)）：

```json
{
  "claude": { "default": "personal", "order": ["personal", "work"], "weights": { "work": 5 } },
  "codex":  { "default": "personal", "order": ["personal", "work"], "weights": { "work": 5 } },
  "agy":    { "order": ["personal", "work"], "weights": {} }
}
```

- `default`：原生登入（`~/.claude`、`~/.codex`）在這套工具裡叫什麼名字
- `order`：`aub alt` 輪替與列表順序
- `weights`：方案額度倍數（例如 Max 5x = 5），讓 `aub auto` 能比較不同方案；沒寫 = 1

寫在最上層（和 `claude`、`codex` 同一層）的設定：

- `lang`：`"zh"` 或 `"en"`，介面語言（見[語言](#語言)）
- `update_check`：設成 `false` 就不自動檢查新版
- `token_log`：設成 `false` 就不在背景記錄 token 用量，選單列 App 也不顯示那一列；`prices`：補上或修改某個模型的
  API 價格（見 Token 記錄）
- `auto`：調整 `aub auto` 怎麼選（見[跨工具](#跨工具aub-auto)）；沒寫 = 裝了的工具都參與、不加權

### 語言

指令和 App 都有繁體中文與英文兩種介面，預設跟著系統：指令看終端機的語系（`LC_ALL`／`LC_MESSAGES`／`LANG`），
語系沒指定時看 macOS 的語言；App 看 macOS 的語言。中文語系顯示中文，其他一律英文。

想自己指定：在設定檔加 `"lang": "zh"`（或 `"en"`），指令和 App 都會套用；或設環境變數 `AI_USAGE_LANG`，它優先於設定檔。

> 很多人的 macOS 是中文介面，但終端機的 `LANG` 是 `en_US.UTF-8`，這時指令會顯示英文。加上 `"lang": "zh"` 就會固定用中文。

### 帳號改名

```zsh
aub rename claude work team      # codex、agy 用法相同
```

帳號名稱不只寫在設定檔，所以改名請用指令，不要直接改設定檔。指令會把這些一起換成新名稱：

- 登入資料：Keychain 項目或 token 檔（Claude、Antigravity）、`~/.codex-accounts/` 下的目錄（Codex）
- 設定檔裡的 `default`／`order`／`weights`
- 用量快取與用量記錄（`aub log` 的曲線會接起來，不會變成兩個帳號）
- Token 記錄（`aub tokens` 會把這個帳號之前的用量列在新名稱下）

原生登入也能改名（只是換設定檔的 `default`）。名稱可用英文字母、數字與 `. _ -`。

- 已經開著的 Claude Code 不受影響，狀態列會自動改用新名稱。
- Codex 帳號還有 codex 在執行時會拒絕改名（它還指著舊目錄），先關掉再改。

## 終端機

不想裝 App 的話，指令本身就能看到所有資訊（方法一加 `--no-app`，或 Homebrew 只裝 `ai-usage-bar`）。

```zsh
aub                 # 三個工具所有帳號一張表
aub watch           # 持續更新，Ctrl-C 離開
```

```
                  5 小時                        7 天
Claude Code
 ▶  personal      ━───────┃─────  10% 1h59m     ━━━━━┃━───────  50% 4d3h
  ★ work          ━───────┃─────  10% 1h59m     ━━━───────┃───  20% 1d15h
Codex
  ★ personal      ━──────┃──────   5% 2h29m     ━━━━━━─────┃──  40% 1d5h     plus
    work          ━──────┃──────   5% 2h29m     ━━━━━━━━━┃━━━━  99% 2d1h     plus

▶ 目前帳號  ★ auto 會選  ┃ 時間進度  藍 正常 橘 用得比時間快 紅 ≥90%
```

▶ 是目前帳號、★ 是 `aub auto` 會選的帳號；長條上的 ┃ 是時間進度（這個窗口過了多久），
藍色正常、橘色表示用得比時間快、紅色表示用了 90% 以上，和 App 一樣。百分比是已用量，時間是距離重置還有多久。

**Claude Code 狀態列**

```zsh
aub statusline --install      # 還原：aub statusline --uninstall
```

在 Claude Code 底部顯示目前帳號的 5 小時／7 天用量與其他帳號的用量；目前帳號快用完時提示 `aub auto claude -c` 會換到哪個帳號。
原本設定了別的 statusLine 也沒關係，它會被串在前面照常顯示。
狀態列不連網：目前帳號的數字直接取自 Claude Code 傳進來的資料，並順手寫進共用快取，所以 App 和 `claude-usage` 也少查一個帳號。
帳號名稱來自 `aub as`／`aub alt`／`aub auto` 與 `claude` 函式設定的環境變數；直接執行 claude 執行檔時名稱後面會加「?」，只顯示、不記錄。

**用量記錄**

每次查到用量（`aub`、`*-usage`、選單列 App、Claude Code 狀態列）都會記一筆到
`~/.local/state/ai-usage/usage-<年-月>.jsonl`；數字沒變時最多每 30 分鐘記一筆。

```zsh
aub log                       # 每個帳號最近 7 天的 7 天用量曲線、最近 24 小時的 5 小時用量曲線
aub log --days 30 --tool claude
aub log --raw                 # 逐筆
aub log --csv > usage.csv     # 匯出（試算表用）
```

**Token 記錄**

`aub tokens` 列出每個帳號、每個模型用了多少 tokens，以及這些用量照 API 計價要多少錢
（Claude Code、Codex，以及試驗性的 Antigravity）。選單列 App 的面板最下面也看得到。

```
Token 用量 · 最近 7 天
    帳號      模型                  請求  輸入  快取寫入  快取讀取    輸出  API 價格
Claude Code
    personal  claude-opus-5-5      1,204  3.6K      6.2M    310.6M    1.4M   $139.68
              claude-haiku-5-5        18    36    208.8K    120.6K   70.2K     $0.06
    work      claude-sonnet-5-5    2,310  4.6K      9.9M    465.9M    2.3M   $109.66
              claude-fable-5-2        96   288      1.4M     22.4M  403.2K    $42.26
Codex
    personal  gpt-6.3-astra          640  1.2M         —     75.3M  245.1K    $49.64

合計                               4,268  1.2M     17.7M    874.3M    4.4M   $341.31
```

```zsh
aub tokens                       # 最近 7 天：工具 → 帳號 → 模型
aub tokens --daily --days 30     # 每天一行
aub tokens --all --tool claude --account work    # --tool：claude、codex、agy
aub tokens --model opus          # 只看名稱含 opus 的模型
aub tokens --csv > tokens.csv    # 每天、每個帳號、每個模型一列（--json 輸出 JSON）
```

- **資料來源**：這些工具本來就會把每次請求的 tokens 數字寫進自己存在這台電腦上的對話記錄
  （`~/.claude/projects`、`~/.codex/sessions`、`~/.gemini/antigravity-cli/conversations`）。這裡只讀模型名稱和數字，
  不讀對話內容，也不會傳到任何地方；按天加總後存在 `~/.local/state/ai-usage/tokens.db`。
- **在背景自動更新**：工具會自己清掉舊的對話記錄（Claude Code 預設留 30 天），所以狀態列更新、用 `aub as`
  等指令開啟工具、執行 `aub` 時，都會順便把新的用量讀進來（最多 5 分鐘一次）；選單列 App 開著的時候每 10 分鐘讀一次。
  記下來的數字在對話記錄被清掉後仍然保留；第一次執行會把還留著的對話記錄全部讀進來。
- **每次請求只算一次**：對話記錄裡同一次請求會重複出現（回應的每個部分各一行、subagent 的記錄檔、接續對話時的複製）。
- **欄位**：輸入＝沒有走快取的輸入；快取寫入／快取讀取＝prompt caching；輸出包含思考（thinking）。
- **API 價格**是照公開定價估算的（表格下方會寫是哪一天的價格），快取價、快速模式、長上下文的加價都有算。
  訂閱方案不是這樣收費，這個金額只是把不同模型的用量換算成同一個單位。價目表裡沒有的模型不估價；
  可以在設定檔自己補上或改價（美元／每百萬 tokens）：

  ```json
  { "prices": { "some-new-model": { "in": 3, "out": 15, "cache_read": 0.3, "cache_write": 3.75 } } }
  ```
- **帳號**：對話記錄裡只有帳號的 ID，要對回你取的帳號名稱。依據有：原生登入、查 Claude 用量時回應帶的組織 ID、
  Claude Code 狀態列（`aub statusline --install`）、Codex 各帳號的 `auth.json`。對不上的用量列在「未知」。
  Claude 的對話中途換帳號接續（`aub alt claude -c`）會分別記到兩個帳號；Codex 的對話算在開啟它的帳號上。
- **Antigravity（試驗性）**：它的對話檔格式沒有文件說明，這裡的讀法是從資料看出來的，它改版後可能讀不到（讀不懂的一律跳過，
  不會亂算）。檔案以唯讀、不上鎖的方式開啟，不會卡住正在執行的 agy。和另外兩個工具不同的地方：
  - 對話檔沒有寫帳號。帳號是從 agy 每次執行的 log 回推的（那個時間點登入的是誰）；agy 只留最近一段時間的 log，
    更早的用量列在「未知」。記錄裡只存 email 的雜湊，不存 email。
  - 沒有快取寫入的數字，所以透過它用 Claude 模型的金額會偏低。
  - 模型名稱後面接著思考強度（`claude-sonnet-5-5-high`），照沒有強度的那個模型計價；公開價目表上沒有的名稱
    （例如試用中的模型）不估價，可以用 `"prices"` 自己補。
- **選單列 App**：面板最下面一列顯示今天與最近 7 天的金額，點進去是今天／7 天／30 天各工具、帳號、模型的用量。
  App 不自己讀對話記錄，而是執行 `ai-usage tokens --days 30 --json`（啟動時與之後每 10 分鐘），所以要裝指令（1.7.0 以上；
  `~/.local/bin`、`/opt/homebrew/bin` 或 `/usr/local/bin`）；沒裝的話那一列會提示。只開 App 也會持續記錄。
- **關閉**：設定檔最上層加 `"token_log": false`，或設環境變數 `AI_USAGE_NO_TOKEN_LOG=1`，就不在背景讀取，
  選單列 App 也不顯示那一列；執行 `aub tokens` 時還是會讀。

**tmux／Starship／p10k**

`aub line` 輸出一行摘要（各工具目前帳號的 5 小時·7 天已用 %，快取 2 分鐘），例如 `Claude 27·18%  Codex 0·14%  Gemini 0·10%`。

```tmux
set -g status-right '#(aub line --tmux)'
```

```toml
# ~/.config/starship.toml
[custom.ai_usage]
command = "aub line"
when = true
```

## 運作方式

| 工具 | 帳號存放 | 用量來源 |
|---|---|---|
| Claude Code | 原生登入；其他帳號的長效 token 存在 `claude-token-<名稱>`（macOS：Keychain；Linux：`~/.config/ai-usage/tokens/`），以 `CLAUDE_CODE_OAUTH_TOKEN` 開啟。所有帳號共用 `~/.claude`，所以 `-c`／`-r` 可接續其他帳號的對話 | 原生登入查 `/api/oauth/usage`；token 帳號送 1 個 token 的 Haiku 請求，讀回應的 rate-limit header（每次會用到極少量額度） |
| Codex | `~/.codex-accounts/<名稱>`，只有 `auth.json` 是自己的，其餘 symlink 回 `~/.codex`，以 `CODEX_HOME` 開啟 | `chatgpt.com/backend-api/wham/usage`（與 `/status` 相同，不耗額度） |
| Antigravity CLI | agy 只有一個登入位置（Keychain `gemini`），切換＝替換那筆；各帳號的副本存在 `agy-token-<名稱>`。**同一時間只能用一個帳號** | `agy usage`（只能查目前帳號；其他帳號顯示最後一次記錄） |

- Claude 的查詢結果快取在 `~/.cache/ai-usage/claude-usage.json`（App、指令、狀態列共用），最多沿用 10 分鐘（`claude-usage` 的表格 1 分鐘、`aub auto` 2 分鐘）。
- 查不到新的 Claude 數字時，沿用上次的數字，並在旁邊註明原因。被限流（HTTP 429）後照伺服器回的 `retry-after` 等（沒回就等 15 分鐘；最少 1 分鐘、最多 6 小時），這段時間不再查。
  原生登入的 token 只有 Claude Code 會更新：過期後不送查詢，表格會提示用該帳號開一次 `claude`。存在電腦裡的登入只讀不寫。
- 沒有 5 小時額度的 Claude 方案（回應只有 7 天的數字）顯示為「沒有 5 小時額度」；`aub auto` 評分時，它的 5 小時視為沒用過。
  Claude Code 給狀態列的資料分不出「沒有這種額度」和「5 小時窗還沒開始」，所以使用中的帳號會查一次來確認，之後沿用這個答案。
- Antigravity 的結果沿用 2 分鐘。`aub --fresh`、`claude-usage --fresh`、`agy-usage --fresh` 會略過快取；Codex 每次都查。
- 各帳號同時查詢，而且連網的時候不佔著鎖，所以 App、指令、狀態列不會互相卡住。兩邊同時要查同一個 Claude 帳號時只會送一次請求，兩邊用同一個結果。
- App 每 10 分鐘更新 Claude、每 3 分鐘更新 Codex／Antigravity。
- 網路請求一律透過系統的 `curl`（使用系統憑證庫，公司內部 CA 也能用）；token 只經由 stdin 傳給 curl，不會出現在指令列或記錄中。

### 自動選帳號（`aub auto` 與「建議」）

週額度到期沒用完就浪費了，所以優先用「剩餘週額度 ÷ 距週重置小時數 × 方案倍數」最大的帳號；
5 小時剩不到 40% 時按比例打折；週剩不到 3%，或 5 小時剩不到 10%（30 分鐘內會重置的除外）的帳號直接排除。
服務回報已被限制的帳號（Claude 的 `rejected`、Codex 的 `limit_reached`）也排除；Claude 的 `allowed_warning` 只是「接近上限」，照數字評分，不排除。

### 跨工具（`aub auto`）

`aub auto claude`、`aub auto codex`、`aub auto agy` 各自只在同一個工具的帳號裡選；不寫工具的 `aub auto` 把三個工具的所有帳號放在一起，
用同一套評分比，開分數最高的那個（等於幫你執行 `aub as <工具> <帳號>`）。所以 Claude 還有額度時也可能開 Codex：
它的週額度快到期又剩比較多。

```zsh
aub pick      # 只看會選誰：每個帳號的分數與原因，不開啟
aub auto      # 開啟
```

```
  10.00  Claude Code  work      ×5  週剩 80%／40h 後重置，5h 剩 90%
   2.00  Codex        personal  ×1  週剩 60%／30h 後重置，5h 剩 95%
   0.50  Claude Code  personal  ×1  週剩 50%／100h 後重置，5h 剩 90%
    ✗    Codex        work      週額度剩 1%，50h 後重置
→ 使用 aub as claude work
```

不同工具的分數要怎麼換算，在設定檔最上層的 `auto` 調整：

```json
{ "auto": { "tools": ["claude", "codex"], "weights": { "claude": 2 } } }
```

- `tools`：哪些工具參與，同分時排前面的優先；沒寫 = `claude`、`codex`、`agy` 裡有安裝的都算
- `weights`：工具的分數倍數，例如 `"claude": 2` = Claude 的分數乘 2 再比；沒寫 = 1

其他細節：

- 參數原樣傳給被選中的工具，但各工具的參數不一樣（接續對話：`claude`／`agy` 是 `-c`，`codex` 是 `resume --last`），
  所以要帶參數時先用 `aub pick` 看會選誰，或直接寫明工具：`aub auto codex resume --last`。
- Antigravity 同時只能登入一個帳號：有 agy 在跑時，只有目前登入的帳號會參與；看哪一組額度同 `aub auto agy`（預設 Gemini，`AGY_FAMILY=claude` 改看 Claude／GPT）。
- Linux／WSL 上只在 Claude Code 與 Codex 之間選。

## 開發

```zsh
tests/run.sh             # 單元測試＋端到端測試（zsh、bash、fish，有裝的都跑）
tests/run.sh all         # 再加上編譯選單列 App 並測試（macOS）
app/build.sh             # 編譯、安裝並重新啟動 App
uv build                 # Python 套件（src/ai_usage_bar；bin/ 是從原始碼執行用的包裝）
scripts/release.sh       # 發佈 VERSION 裡的版本：檢查、GitHub Release、PyPI、Homebrew tap
"$HOME/Applications/AI Usage.app/Contents/MacOS/AIUsage" --dump          # 印出抓到的資料
"$HOME/Applications/AI Usage.app/Contents/MacOS/AIUsage" --render /tmp/x # 把面板與選單列圖示存成 PNG
```

測試不連網、也不碰真實帳號：全部在暫時的家目錄裡跑（macOS 上另外建一個暫時的 Keychain），用 `tests/fakebin` 裡假的
`claude`、`codex`、`agy`、`curl`。需要 `pytest`（或 [uv](https://docs.astral.sh/uv/)，會自動抓）。
每次 push，GitHub Actions 會在 Linux（Python 3.9 與 3.13）和 macOS 上跑一遍。

帳號評分有兩份：指令用的 Python（`src/ai_usage_bar/common.py`）和 App 用的 Swift（`app/Sources/Score.swift`）。靠兩個檢查保持一致：

- `tests/score_vectors.json` 是人工驗算過的案例。`tests/test_score.py` 拿它跑 Python 那份，
  `AIUsage --selftest tests/score_vectors.json` 拿它跑 Swift 那份。
- `tests/random_vectors.py` 隨機產生幾千個帳號，附上 Python 算出的分數，App 必須算出一樣的數字（`tests/e2e/app.sh`）。

改評分時兩個檔案都要改，並在 `score_vectors.json` 加一個案例。

介面文字在程式裡中英並列，中文在前：Python 是 `tr("中文", "English")`，Swift 是 `L("中文", "English")`。

### 介紹影片

`video/intro.html` 是用 HTML／CSS 做的動畫，每一格都是時間的函式；`video/render.mjs` 用無頭 Chrome 逐格截圖，
`video/encode.swift` 用 AVFoundation 編成 MP4、ImageIO 輸出 GIF（不需要 ffmpeg）。影片裡的帳號與數字都是示範資料。

```zsh
cd video && npm install && npm run render && npm run encode
```

## 授權

MIT。圖示來自 [LobeHub Icons](https://github.com/lobehub/lobe-icons)（MIT，見 `app/icons/LICENSE-LobeHub.txt`）；
Claude、Codex、Antigravity 為各自公司的商標，本專案與 Anthropic、OpenAI、Google 無關。
