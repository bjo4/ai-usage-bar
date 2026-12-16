# AI Usage Bar

macOS 選單列 App ＋ 終端機指令（macOS、Linux、WSL）：同時登入多個 **Claude Code**、**Codex**、**Antigravity CLI（agy）** 帳號，
在選單列看每個帳號的 5 小時／7 天額度，額度用完時一個指令換帳號、接續同一段對話。

*A macOS menu bar app and zsh helpers for running several Claude Code / Codex / Antigravity CLI accounts:
see every account's 5-hour and weekly quota at a glance, and switch accounts (keeping the conversation) with one command.*

[![AI Usage Bar 介紹影片](docs/intro.gif)](docs/intro.mp4)

▶ [完整介紹影片（48 秒，MP4）](docs/intro.mp4)

## 功能

**選單列 App（AI Usage）**
- 每個工具一個官方 logo，外圈是目前帳號的剩餘額度（5h 與 7d 較少者）
- 點開面板：每個帳號的 5h／7d 已用 %、距重置時間；白線標出窗口時間進度，用得比時間快會變橘色
- 標出「使用中」與「建議」帳號（與 `*-auto` 相同評分）；滑鼠移到帳號上可直接在終端機開啟
- 不依賴 CLI 腳本，直接讀 Keychain／`auth.json` 查詢；登入時啟動可在齒輪選單開關

**指令（zsh）**

| 指令 | 作用 |
|---|---|
| `ai-usage` | 三個工具所有帳號一張表：長條、時間進度、建議帳號（`--json`） |
| `ai-usage watch [秒數]` | 在終端機持續更新的儀表板（預設 60 秒） |
| `ai-usage statusline --install` | 在 Claude Code 底部狀態列顯示目前帳號與其他帳號用量 |
| `ai-usage line` | 一行摘要，給 tmux／Starship／p10k 用（`--tmux`、`--ansi`） |
| `ai-usage log` | 用量記錄：每個帳號這幾天的用量曲線（`--raw` 逐筆、`--csv` 匯出） |
| `ai-usage version` | 目前版本，並檢查有沒有新版（見[更新](#更新)） |
| `ai-auto [參數]` | 三個工具的帳號一起比，開最適合的工具與帳號（見[跨工具](#跨工具ai-auto)） |
| `ai-usage pick` | 只顯示 `ai-auto` 會選誰和每個帳號的分數，不開啟 |
| `claude-as <帳號> [參數]` | 用指定帳號開 Claude Code，例如 `claude-as work -c` |
| `claude-alt [參數]` | 換「目前帳號的下一個」開啟（額度用完：`/exit` → `claude-alt -c`） |
| `claude-auto [參數]` | 依剩餘額度與重置時間自動挑帳號 |
| `claude-usage` | 列出各帳號用量（`--json`、`--pick`、`--fresh`） |
| `claude-add <名稱>` | 新增帳號（貼上 `claude setup-token` 產生的 token） |
| `claude-rename <舊名> <新名>` | 帳號改名（登入資料、設定檔、用量記錄一起改，見[帳號改名](#帳號改名)） |
| `codex-as / codex-alt / codex-auto / codex-usage / codex-rename` | Codex 版本；新增帳號：`codex-as <名稱> login` |
| `agy-as / agy-alt / agy-auto / agy-usage / agy-add / agy-rename` | Antigravity CLI 版本 |

## 安裝

需要 macOS 14 以上與 python3（macOS 內建，或 `xcode-select --install`）。App 同時支援 Apple Silicon 與 Intel。

### 方法一：一行安裝（推薦）

不需要 git 或 Xcode，會下載最新 Release，安裝指令、zsh 函式與選單列 App：

```zsh
curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/install.sh | zsh
```

只要指令：`… | zsh -s -- --no-app`；只要 App：`… | zsh -s -- --app-only`。再執行一次同一行就是更新。

### 方法二：Homebrew

```zsh
brew install bjo4/tap/ai-usage-bar        # 指令＋zsh 函式
brew install --cask bjo4/tap/ai-usage     # 選單列 App
```

裝完依提示在 `~/.zshrc` 加上 `source "$(brew --prefix)/share/ai-usage-bar/ai-usage.zsh"`。

### 方法三：只下載 App

到 [Releases](https://github.com/bjo4/ai-usage-bar/releases/latest) 下載 `AI-Usage-<版本>.zip`，解壓縮後拖到「應用程式」。
App 沒有經過 Apple 公證，第一次開啟請在 Finder 對它按右鍵 →「打開」，或執行：

```zsh
xattr -dr com.apple.quarantine "/Applications/AI Usage.app"
```

### 方法四：Linux／WSL（只有指令）

需要 python3.9 以上，從 [PyPI](https://pypi.org/project/ai-usage-bar/) 安裝（[uv](https://docs.astral.sh/uv/) 或 pipx）：

```bash
uv tool install ai-usage-bar                       # 或 pipx install ai-usage-bar
echo 'eval "$(ai-usage init bash)"' >> ~/.bashrc    # zsh：ai-usage init zsh，加到 ~/.zshrc
```

更新：`uv tool upgrade ai-usage-bar`（或 `pipx upgrade ai-usage-bar`）。

支援 Claude Code 與 Codex（`claude-as`、`codex-alt`…、`ai-usage`、狀態列、用量記錄）；Antigravity 的多帳號切換目前只支援 macOS。
Claude 原生登入讀 `~/.claude/.credentials.json`；用 `claude-add` 加入的其他帳號 token 存在 `~/.config/ai-usage/tokens/`（權限 600，和 Claude Code 在 Linux 上存登入的方式相同）。
macOS 也可以用這個方法只裝指令。

### 方法五：從原始碼

```zsh
git clone https://github.com/bjo4/ai-usage-bar.git ~/Projects/ai-usage-bar
~/Projects/ai-usage-bar/install.sh        # App 會從原始碼編譯（需要 Xcode Command Line Tools）
```

### 更新

有新版時會主動提示，不用自己去查：

- **指令**：`ai-usage`、`ai-usage watch`、`claude-usage`、`codex-usage`、`agy-usage` 的表格最後會多一行「有新版」，並附上對應你安裝方式的升級指令。隨時可以執行 `ai-usage version` 手動檢查。
- **選單列 App**：面板上方出現「有新版」，按「下載」開啟下載頁。齒輪選單的「檢查更新」可以手動查。

| 安裝方式 | 升級 |
|---|---|
| 一行安裝 | 重新執行安裝指令 |
| Homebrew | `brew upgrade ai-usage-bar`、`brew upgrade --cask ai-usage` |
| uv／pipx | `uv tool upgrade ai-usage-bar`、`pipx upgrade ai-usage-bar` |
| 原始碼 | `git pull`，App 再執行一次 `app/build.sh` |

檢查方式是向 GitHub 查最新 Release 的版本號，一天最多一次，請求裡不帶任何帳號或用量資料。給程式讀的輸出（`--json`、`ai-usage line`、狀態列）不檢查也不顯示。

不想自動檢查：在設定檔最上層加 `"update_check": false`（指令和 App 都會關掉），或設環境變數 `AI_USAGE_NO_UPDATE_CHECK=1`（只關指令）。關掉後仍可手動檢查。

### 解除安裝

```zsh
curl -fsSL https://raw.githubusercontent.com/bjo4/ai-usage-bar/main/uninstall.sh | zsh
```

會移除指令、`~/.zshrc` 裡的 source 行與 App；設定檔與 Keychain 裡的帳號 token 不會刪除。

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
- `order`：`*-alt` 輪替與列表順序
- `weights`：方案額度倍數（例如 Max 5x = 5），讓 `*-auto` 能比較不同方案；沒寫 = 1
- `update_check`：寫在最上層（和 `claude`、`codex` 同一層），設成 `false` 就不自動檢查新版；沒寫 = 會檢查
- `auto`：寫在最上層，調整 `ai-auto` 怎麼選（見[跨工具](#跨工具ai-auto)）；沒寫 = 裝了的工具都參與、不加權

### 帳號改名

```zsh
claude-rename work team      # codex-rename、agy-rename 用法相同
```

帳號名稱不只寫在設定檔，所以改名請用指令，不要直接改設定檔。指令會把這些一起換成新名稱：

- 登入資料：Keychain 項目或 token 檔（Claude、Antigravity）、`~/.codex-accounts/` 下的目錄（Codex）
- 設定檔裡的 `default`／`order`／`weights`
- 用量快取與用量記錄（`ai-usage log` 的曲線會接起來，不會變成兩個帳號）

原生登入也能改名（只是換設定檔的 `default`）。名稱可用英文字母、數字與 `. _ -`。

- 已經開著的 Claude Code 不受影響，狀態列會自動改用新名稱。
- Codex 帳號還有 codex 在執行時會拒絕改名（它還指著舊目錄），先關掉再改。

## 終端機

不想裝 App 的話，指令本身就能看到所有資訊（方法一加 `--no-app`，或 Homebrew 只裝 `ai-usage-bar`）。

```zsh
ai-usage                 # 三個工具所有帳號一張表
ai-usage watch           # 持續更新，Ctrl-C 離開
```

▶ 是目前帳號、★ 是 `*-auto` 會選的帳號；長條上的 ┃ 是時間進度（這個窗口過了多久），
藍色正常、橘色表示用得比時間快、紅色表示用了 90% 以上，和 App 一樣。

**Claude Code 狀態列**

```zsh
ai-usage statusline --install      # 還原：ai-usage statusline --uninstall
```

在 Claude Code 底部顯示目前帳號的 5h／7d 用量與其他帳號的用量；目前帳號快用完時提示 `claude-auto -c` 會換到哪個帳號。
原本設定了別的 statusLine 也沒關係，它會被串在前面照常顯示。
狀態列不連網：目前帳號的數字直接取自 Claude Code 傳進來的資料，並順手寫進共用快取，所以 App 和 `claude-usage` 也少查一次 API。
帳號名稱來自 `claude`／`claude-as`／`claude-alt`／`claude-auto` 設定的環境變數；直接執行 claude 執行檔時名稱後面會加「?」，只顯示、不寫入。

**用量記錄**

每次查到用量（`ai-usage`、`*-usage`、選單列 App、Claude Code 狀態列）都會記一筆到
`~/.local/state/ai-usage/usage-<年-月>.jsonl`；數字沒變時最多每 30 分鐘記一筆。

```zsh
ai-usage log                       # 每個帳號最近 7 天的 7 天用量曲線、最近 24 小時的 5 小時用量曲線
ai-usage log --days 30 --tool claude
ai-usage log --raw                 # 逐筆
ai-usage log --csv > usage.csv     # 匯出（試算表用）
```

**tmux／Starship／p10k**

`ai-usage line` 輸出一行摘要（各工具目前帳號的 5h·7d 已用 %，快取 2 分鐘），例如 `Claude 27·18%  Codex 0·14%  Gemini 0·10%`。

```tmux
set -g status-right '#(ai-usage line --tmux)'
```

```toml
# ~/.config/starship.toml
[custom.ai_usage]
command = "ai-usage line"
when = true
```

## 運作方式

| 工具 | 帳號存放 | 用量來源 |
|---|---|---|
| Claude Code | 原生登入；其他帳號的長效 token 存在 `claude-token-<名稱>`（macOS：Keychain；Linux：`~/.config/ai-usage/tokens/`），以 `CLAUDE_CODE_OAUTH_TOKEN` 開啟。所有帳號共用 `~/.claude`，所以 `-c`／`-r` 可接續其他帳號的對話 | 原生登入查 `/api/oauth/usage`；token 帳號送 1 個 token 的 Haiku 請求，讀回應的 rate-limit header（每次會用到極少量額度） |
| Codex | `~/.codex-accounts/<名稱>`，只有 `auth.json` 是自己的，其餘 symlink 回 `~/.codex`，以 `CODEX_HOME` 開啟 | `chatgpt.com/backend-api/wham/usage`（與 `/status` 相同，不耗額度） |
| Antigravity CLI | agy 只有一個登入位置（Keychain `gemini`），切換＝替換那筆；各帳號的副本存在 `agy-token-<名稱>`。**同一時間只能用一個帳號** | `agy usage`（只能查目前帳號；其他帳號顯示最後一次記錄） |

- Claude Code 狀態列（`ai-usage statusline`）會把目前帳號的即時用量寫進同一份快取。
- Claude 的查詢結果快取在 `~/.cache/ai-usage/claude-usage.json`（App 與指令共用），10 分鐘內不重查；被限流（HTTP 429）後 15 分鐘內不再查，沿用上次的數字。
- App 每 10 分鐘更新 Claude、每 3 分鐘更新 Codex／Agy。
- 網路請求一律透過系統的 `curl`（使用系統憑證庫，公司內部 CA 也能用），token 只經由 stdin 傳給 curl，不會出現在指令列或記錄中。

### 自動選帳號（`*-auto` 與「建議」）

週額度到期沒用完就浪費了，所以優先用「剩餘週額度 ÷ 距週重置小時數 × 方案倍數」最大的帳號；
5 小時剩不到 40% 時按比例打折；週剩不到 3% 或 5 小時剩不到 10%（且 30 分鐘內不會重置）的帳號直接排除。

### 跨工具（`ai-auto`）

`claude-auto`、`codex-auto`、`agy-auto` 各自只在同一個工具的帳號裡選；`ai-auto` 把三個工具的所有帳號放在一起，
用同一套評分比，開分數最高的那個（等於幫你執行 `<工具>-as <帳號>`）。所以 Claude 還有額度時也可能開 Codex：
它的週額度快到期又剩比較多。

```zsh
ai-usage pick      # 只看會選誰：每個帳號的分數與原因，不開啟
ai-auto            # 開啟
```

```
  10.00  Claude Code  work      ×5  週剩 80%／40h 後重置，5h 剩 90%
   4.00  Antigravity  work      ×1  週剩 80%／20h 後重置，5h 剩 100%
   2.00  Codex        personal  ×1  週剩 60%／30h 後重置，5h 剩 95%
    ✗    Codex        work      週額度剩 1%，50h 後重置
→ 使用 claude-as work
```

不同工具的分數要怎麼換算，在設定檔最上層的 `auto` 調整：

```json
{ "auto": { "tools": ["claude", "codex"], "weights": { "claude": 2 } } }
```

- `tools`：哪些工具參與，同分時排前面的優先；沒寫 = `claude`、`codex`、`agy` 裡有安裝的都算
- `weights`：工具的分數倍數，例如 `"claude": 2` = Claude 的分數乘 2 再比；沒寫 = 1

其他細節：

- 參數原樣傳給被選中的工具，但各工具的參數不一樣（接續對話：`claude`／`agy` 是 `-c`，`codex` 是 `resume --last`），
  所以要帶參數時先用 `ai-usage pick` 看會選誰，或直接用該工具的 `*-auto`。
- Antigravity 同時只能登入一個帳號：有 agy 在跑時，只有目前登入的帳號會參與；看哪一組額度同 `agy-auto`（預設 Gemini，`AGY_FAMILY=claude` 改看 Claude／GPT）。
- bash 版（Linux／WSL）只在 Claude Code 與 Codex 之間選。

## 開發

```zsh
app/build.sh                                  # 編譯、安裝並重新啟動 App
scripts/release.sh                            # 依 VERSION 打 tag、建立 Release、上傳 universal App 與 Python 套件
uv build                                      # Python 套件（src/ai_usage_bar；bin/ 是從原始碼執行用的包裝）
"$HOME/Applications/AI Usage.app/Contents/MacOS/AIUsage" --dump          # 印出抓到的資料
"$HOME/Applications/AI Usage.app/Contents/MacOS/AIUsage" --render /tmp/x # 把面板與選單列圖示存成 PNG
```

### 介紹影片

`video/intro.html` 是用 HTML／CSS 做的動畫，每一格都是時間的函式；`video/render.mjs` 用無頭 Chrome 逐格截圖，
`video/encode.swift` 用 AVFoundation 編成 MP4、ImageIO 輸出 GIF（不需要 ffmpeg）。影片裡的帳號與數字都是示範資料。

```zsh
cd video && npm install && npm run render && npm run encode
```

## 授權

MIT。圖示來自 [LobeHub Icons](https://github.com/lobehub/lobe-icons)（MIT，見 `app/icons/LICENSE-LobeHub.txt`）；
Claude、Codex、Antigravity 為各自公司的商標，本專案與 Anthropic、OpenAI、Google 無關。
