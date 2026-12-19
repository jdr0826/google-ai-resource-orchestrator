# Google AI Resource Orchestrator (`google-ai-router`)

> **100% 官方合規、零封號風險、零公網隧道、可開箱即用** 的 Google AI 全資源統一樹狀指揮系統：整合 **Antigravity 原生 Plugin＋左側 Sidebar / 右側 Aux Pane 互動式 MCP App**、**三段式智慧分流（`off` / `rules` / `smart`）**、**三層跨工具控費聯防（Antigravity ＋ Claude Code）**，以及 **法規／合約／論文「零幻覺」雙軌實證稽核引擎（Gemini Notebook 官方 Remote MCP ＋ Gemini API File Search RAG）**。

---

## 1. 系統核心亮點

- **單一統一樹狀本機 Stdio MCP（16 個工具）**：透過 `google_route_task` 統一決策樹整合 Google 官方 API（Gemini 4 / Nano Banana 3 / Deep Research / Multimodal / File Search RAG）、官方 `gemini` CLI、Colab GPU、NotebookLM 打包與 Jules PR 任務單。
- **三段式智慧分流（由使用者於儀表板一鍵切換）**：
  - **`關閉（off）`**：不自動建議，僅於明確指定時才派工（`$0`）。
  - **`規則（rules，預設）`**：純本機關鍵字與任務型態決策樹（`$0` API 成本）。
  - **`智慧（smart）`**：規則優先（`$0`），僅在描述模糊時呼叫官方 **Gemini Decisions API（`gemini-decision-2`）**（Paid Tier `$0.10 / 1M` 輸入、輸出 `0 tokens` 免費，Free Tier 免費）；若信心度低於 `70%` 會回傳 `ask_user: true` 先向使用者確認，不自作主張花錢。
- **Antigravity 原生 Sidebar MCP App（SEP-1865）＋ 本機 Web 備援**：
  - 安裝 Plugin 後，Antigravity 左側 **Sidebar** 與右側 **Aux Pane「+」選單** 自動出現 **「Google AI 資源中心」** 原生互動面板（單檔 `557.9 KiB`、零外部 CDN）。
  - 內建 `rules/AGENTS.md` 常駐優先派工規則、跨專案 `google-ai-resource-orchestrator` Skill 與 3 個 `suggestedPrompts`，停用 Plugin 即一併關閉。
- **三層跨工具控費聯防與硬熔斷**：
  - **Stage 1（`stage1_credits_burn_down`）**：單次上限 `NT$50`、累積硬熔斷 **`NT$2,400`**（安全消耗 GCP 抵免額，保住預繳押金）。
  - **Stage 2（`stage2_monthly_free_grant`）**：單次上限 `NT$30`、每月硬熔斷 **`NT$300`**（對齊每月 `US$10` Developer Credits，零自費）。
  - **80% / 95% / 100% 警示與 `402`/`429` 煞停**：支援跨工具 AI Studio 外部花費一鍵校正。

```mermaid
flowchart TB
    AGY["Antigravity App (不填 BYOK：保留完整 Google AI Pro 額度 + Orchestrator + Claude 池)"]
    AGY --> SB["左側 Sidebar / 右側 Aux Pane 原生 MCP App\n「Google AI 資源中心」互動儀表板"]
    AGY --> SW["主代理 & /swarm Workers\n(內建 Plugin rules/AGENTS.md + 總控 Skill)"]
    CC["Claude Code (選配共用同一本地 MCP 帳本)"] -.-> MCP

    subgraph PLUGIN["Antigravity 本機 Plugin：google-ai-router (Stdio MCP，零隧道 / 免配對碼)"]
        MCP["google_route_task (三段式分流：off / rules / smart)"]
        MCP --> F1["API 代理分枝 (google_api_delegate / image_gen / deep_research / multimodal)"]
        MCP --> F2["法規／論文實證分枝 (google_rag_store_manage / google_rag_audit + Gemini Notebook MCP)"]
        MCP --> F3["本機與雲端算力分枝 (gemini_cli_delegate / colab_gpu_dispatch / jules_task_brief)"]
        MCP --> F4["帳本、控費與儀表板分枝 (open_resource_dashboard + ui://dashboard.html)"]
    end

    SB <-->|"SEP-1865 MCP App JSON-RPC"| F4
    SW --> MCP
    F4 <--> DB["SQLite 統一帳本 + budget_config.json\n(~/.local-agent-gateway/ 受 ACL 保護，永不進 Git)"]
    F1 -.->|"伺服器端硬鎖"| GCP["Google AI Studio Project Spend Cap\n+ GCP Billing Budget Email 告警"]
```

---

## 2. 專案目錄結構

| 路徑 | 用途 |
| :--- | :--- |
| `router_mcp/` | 統一樹狀 Stdio MCP Server、三段式智慧分流、三層控費 SQLite 帳本、File Search RAG 引擎與 `127.0.0.1:8788` 本機儀表板後端 |
| `ui/` | 單檔自包含（`< 10 MiB`、零外部 CDN）MCP App ＋ 獨立瀏覽器雙模互動儀表板（已預先打包 `ui/dashboard.html`，免裝 Node.js 即可直接使用） |
| `plugin_bundle/` | Antigravity 本機 Plugin 封裝（`plugin.json`、`mcp_config.json`、`rules/AGENTS.md`、`skills/`、`assets/logo.svg`、`examples/`） |
| `scripts/` | Windows PowerShell 5.1 安裝、金鑰設定、外掛部署、Notebook MCP 開關與唯讀資安稽核腳本 |
| `tests/` | 完整離線單元測試（含樹狀路由、三段式分流、PathJail、預算硬熔斷、`402`/`429` 煞停、MCP App 握手與代理 `404` 攔截） |

---

## 3. 入門者指南（Newer's Guide：剛下載 Antigravity Desktop App、尚未開通其他 Google 服務）

剛裝好 Antigravity Desktop App、還沒有任何 Google Cloud 帳單或 API Key？完全沒問題，照以下三階段循序開通，**零壓力也不怕誤扣費**：

- **階段 0（完全免辦 API Key、免綁卡）**：
  只要登入個人 Google 帳號，就能直接使用免費的 Antigravity Desktop App（預設模型為 `gemini-helium`）。此時即可直接安裝 `google-ai-router` Plugin（先跳過設定 API Key 的步驟），立即體驗純本機的**「規則式分流（`rules`）」**、**「Sidebar 儀表板」**與本機 **Skills 盤點**，全程**零 API 費用**。
- **階段 1（零風險免費 API）**：
  前往 [Google AI Studio](https://aistudio.google.com/apikey) 使用個人 `@gmail.com` 申請 Free Tier API Key（**完全免綁信用卡**），執行 `setup_api_keys.ps1` 存入 `GEMINI_API_KEY_FREE` 欄位，即可啟用免費的 `gemini-helium` / `gemini-decision-2` API 體驗（包含智慧分流 `smart` 模式與基礎文字委派）。
- **階段 2（進階：開通 Paid Tier 1 與抵免額）**：
  未來若需要使用 Nano Banana 3 生圖、Deep Research 深度研究，或將高用量工作外包給 API，再於 Google AI Studio / GCP 開通 Paid Tier 1、務必先設定 **Project Spend Cap**（伺服器端花費硬上限），並將付費金鑰存入 `GEMINI_API_KEY_PAID`。

### 遇到週額度見底或 `BLOCKED_100` 的白話自救 3 招
1. **切回免費池與省流工具**：Antigravity 週額度見底時，先將文件閱讀、法規／論文查證改交給免扣額度的 **Gemini Notebook（官方 Remote MCP）** 或 **AI Studio Free Tier（`GEMINI_API_KEY_FREE`）**；分流模式切回 `rules`（`$0`），主對話優先使用預設模型 `gemini-helium` 節省消耗。
2. **先看 Sidebar 儀表板確認停手原因**：出現 `BLOCKED_100` 代表系統已觸發您設定的「本機預算硬熔斷」（幫您守住荷包不超支）。打開左側「Google AI 資源中心」查看帳本明細，若只是外部帳務差異，可用儀表板的外部花費校正功能對齊。
3. **等額度重置或確認上限後再放行**：若處於 Stage 2（每月零自費 `NT$300`）觸頂，直接等下個月額度刷新最省心；若確定仍有 GCP 抵免額且已鎖好 **Project Spend Cap**，才由您手動調整預算階段，**切勿透過輪換多個帳號或關閉防線繞過限額**。

---

## 4. 快速安裝指南（家人與夥伴 5 分鐘上手）

> **環境需求**：Windows 10/11（PowerShell 5.1+）、Python 3.11+（建議安裝 [`uv`](https://docs.astral.sh/uv/)）。
> **重要合規提醒**：本工具完全免費開源，但**每位使用者必須使用自己的 Google 帳號與自己的 API Key**，切勿與他人共用同一組 `api_keys.env` 或把 Key 貼進 Antigravity Desktop App 的 BYOK 設定（會覆蓋 Pro 免費額度）。

### 步驟 1：下載專案並同步 Python 環境
```powershell
git clone https://github.com/jdr0826/google-ai-resource-orchestrator.git
cd google-ai-resource-orchestrator
uv sync
```

### 步驟 2：準備自己的 Google API Key 並安全寫入本機
1. 前往 [Google AI Studio](https://aistudio.google.com/apikey) 使用**自己的帳號**建立 API Key（有付費抵免額／Tier 1 可建 Paid Key 並務必設定 **Project Spend Cap**；零花費測試可先建免費 Free Tier Key）。
2. 執行隱碼設定腳本（透過 `Read-Host -AsSecureString` 寫入 `~/.local-agent-gateway/api_keys.env` 並鎖定 Windows 擁有者專屬 `icacls` ACL）：
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup_api_keys.ps1
```

### 步驟 3：一鍵安裝 Antigravity Plugin（含 Sidebar 面板與常駐規則）
```powershell
# 預設將專案父目錄設為 PathJail 工作區，也可透過 $env:GOOGLE_AI_ROUTER_WORKSPACE_ROOT 指定
powershell -ExecutionPolicy Bypass -File .\scripts\install_plugin.ps1
```
完成後，重新載入 Antigravity Plugins / MCP（或重開 Antigravity App），左側 **Sidebar** 與右側 **Aux Pane「+」** 就會出現 **「Google AI 資源中心」** 原生互動面板！

### 步驟 4（選配）：一鍵啟用官方 Gemini Notebook Remote MCP（免費 500 本配額）
```powershell
# 啟用（自動備份 mcp_config.json 為 .bak）
powershell -ExecutionPolicy Bypass -File .\scripts\enable_gemini_notebook_mcp.ps1

# 停用
powershell -ExecutionPolicy Bypass -File .\scripts\enable_gemini_notebook_mcp.ps1 -Disable
```
於 Antigravity 彈出官方 Google OAuth 視窗時登入自己的帳號即可啟用（不扣 Antigravity 額度、也不扣 API 抵免額）。

### 步驟 5（選配）：獨立瀏覽器儀表板、唯讀稽核與 Claude Code 共用
```powershell
# 唯讀資安與合規稽核（零機密印出）
powershell -ExecutionPolicy Bypass -File .\scripts\audit_router.ps1

# 啟動 127.0.0.1:8788 本機獨立儀表板
powershell -ExecutionPolicy Bypass -File .\scripts\start_dashboard.ps1 -OpenBrowser
```
- 若同時使用 **Claude Code**，可參考 [`plugin_bundle/examples/claude_code_mcp.json`](./plugin_bundle/examples/claude_code_mcp.json) 接入同一本機 MCP 共用 SQLite 帳本。

### 保持 Up-to-Date（定期更新檢查）
建議每隔一段時間檢查官方套件與模型版本是否需要更新，並重新跑一次離線測試確認環境健康：
```powershell
# 檢查相依套件與設定更新狀態
uv run python .\scripts\check_updates.py

# 升級相依鎖定檔、同步虛擬環境並執行完整離線測試
uv lock --upgrade && uv sync && uv run pytest -v
```

---

## 5. 家庭群組（Google AI Pro Family Sharing）額度說明

- **家人各自可用**：Gemini App、Gemini Notebook（高配額）、Antigravity 與各自帳號下的 AI Studio Free Tier，皆依各自登入的 `@gmail.com` 帳號計算（切勿跨人輪換帳號刷單一任務）。
- **全家共用池**：雲端空間、Google Flow、AI Credits 採全家共用同一份總池。
- **主管理員專屬**：Google Developer Program 每月 US\$10 API 抵免額等開發者加值福利通常僅限方案管理員本人；家人可先使用各自免費的 `GEMINI_API_KEY_FREE` 搭配免費的 `gemini-decision-2`、Antigravity 與 Gemini Notebook 配額！

---

## 6. 合規與安全紅線

1. 僅使用官方 `google-genai>=3.8.0`、官方 `gemini` CLI、官方 `google-colab-cli`、官方 Gemini Notebook Remote MCP（`https://notebook.googleapis.com/mcp` OAuth）。
2. 嚴禁使用 UI 自動點擊外掛、瀏覽器 Cookie 抽取工具、多帳號拼池、或透過 Colab 架設 LLM Proxy。
3. 遭遇 HTTP `402`/`429` 立即紀錄告警並停手，絕不重試迴圈或輪換專案繞過限額。
4. 本機儀表板嚴格綁定 `127.0.0.1`，攜帶代理轉發標頭（`X-Forwarded-*`/`CF-*`/`Tailscale-*`/`Forwarded`/`Via`/`X-Real-IP`）之請求一律回傳 `404`。
5. 僅允許現行官方模型（`gemini-4-carbon`、`gemini-4-neon`、`gemini-4-hydrogen`、`gemini-helium` / `gemini-4-helium`（與 Hydrogen 同價 `$1.50/$7.50` 但輸出少 >40%、快最高 2x）、`gemini-3.5-flash-lite`、`gemini-nano-banana-3`/`2.1`、`deep-research-preview-04-2026`/`max`、`gemini-3.5-transcribe`、`gemini-decision-2`/`1`、`models/gemini-embedding-2`）。

---

## 7. 授權

[MIT License](./LICENSE)
