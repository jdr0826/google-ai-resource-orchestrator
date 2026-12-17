# Google AI 14 項資源完整矩陣與 AI Studio / GCP 控費手冊

本參考文件提供 `google-ai-resource-orchestrator` 之完整資源分流表、現行模型白名單、AI Studio 帳務拆解、Project Spend Cap + GCP Budget 設定步驟、每月 US$10 開發者抵免額領取提醒，以及 Paid API Key（K1 vs K2）建議。

---

## 1. 14 項 Google AI 資源總覽矩陣

| # | 資源名稱 | 額度／配額來源 | 在本系統中的定位與分工 | 呼叫方式 / MCP 工具 | 計費與扣抵歸屬 |
| :-: | :--- | :--- | :--- | :--- | :--- |
| 1 | **Antigravity App / IDE（Pro 主力池）** | Google AI Pro 訂閱（5h / 週原生配額） | 主代理、多檔重構、`/swarm` 協作、Orchestrator / Neon / Carbon / Hydrogen / Claude 池 | 原生桌面版／IDE（**不填 BYOK**） | 訂閱內含（\$0） |
| 2 | **Antigravity CLI (`agy`)** | 預設走 Pro；緊急可單次 BYOK 隔離 | 終端批次指令、Pro 歸零時之隔離 API 救火 | `scripts\start_agy_byok.ps1` | Pro 免費／BYOK 走抵免額 |
| 3 | **Google AI Studio Paid API（文字／審查）** | `your-gemini-paid` Tier 1（`NT$2.7K` 抵免額 → 每月 `US$10` 贈額） | `/swarm` 獨立第二意見審查員、隔離長文分析、結構化評審 | `google_api_delegate` | 優先扣 `NT$2.7K`（Stage 1 限 `NT$2,400`） |
| 4 | **Nano Banana 3 / 2.1（高質感生圖）** | 同 Paid API 抵免額池 | 簡報架構圖、技術插畫、封面視覺（免截圖拼貼） | `google_api_image_gen` | 扣 `NT$2.7K`（不設 `max_output_tokens`） |
| 5 | **Gemini Deep Research Agent** | 同 Paid API（Interactions API `v1beta`） | 跨網站深度產業／技術調研，自動背景跑完存 Markdown | `google_api_deep_research` | 扣 `NT$2.7K`（受單次上限保護） |
| 6 | **Gemini 多模態與語音轉錄** | 同 Paid API | 會議錄音轉逐字稿、教學影片重點萃取、圖表解析 | `google_api_multimodal` | 扣 `NT$2.7K`（`gemini-4-hydrogen` / `gemini-3.5-transcribe`） |
| 7 | **Gemini API `File Search` (Managed RAG)** | 同 Paid API | 法規／合約／論文向量建庫與逐條適法性查核（附頁碼引註） | `google_rag_store_manage` + `google_rag_audit` | 建庫 `$0.15/1M` 一次；儲存與查詢向量 **\$0** |
| 8 | **Gemini API `Context Caching`** | 同 Paid API | 大型法典／長篇計畫書短期高頻反覆深審 | 搭配 `google_rag_audit` / `google_api_delegate` | 快取讀取享 **95% 折扣（`0.05x`）** |
| 9 | **Gemini Notebook Remote MCP（原 NotebookLM）** | Gemini Notebook Pro 獨立配額（個人 Preview 免費，最高 500 本） | 常設法規／文獻閱讀室、語音導讀（Podcast）、跨文件研讀 | 官方 `https://notebook.googleapis.com/mcp` + `notebooklm_handoff_pack` | **\$0**（不扣 Antigravity 也不扣 API 抵免額） |
| 10 | **官方 `gemini` CLI** | 個人帳號免費／Pro 獨立配額 | 本機終端快速單次查詢、獨立上下文摘要 | `gemini_cli_delegate` | 官方獨立額度（\$0） |
| 11 | **Google Colab Pro（200 CU / 月）** | Google AI Pro 附贈 Colab Pro 算力 | GPU 科學計算、資料前處理、模型微調／推論驗證 | `colab_gpu_dispatch`（官方 `google-colab-cli`） | 獨立 200 CU（嚴禁跑 LLM Proxy） |
| 12 | **Google Jules（非同步 Coding Agent）** | Google AI Pro 附贈 Jules 獨立配額 | GitHub Repo 非同步修 Bug、補測試、開 PR | `jules_task_brief`（產任務單後交官方 Jules） | 獨立額度（\$0） |
| 13 | **Gemini Web（gemini.google.com）** | Google AI Pro 網頁版配額 | 日常對話、Canvas 草稿、行動端快速問答、官方 Custom Apps | 官方網頁／App（人類主動互動） | 訂閱內含（\$0） |
| 14 | **Google Cloud / Developer Program 每月 US$10 抵免額** | Google AI Pro 會員專屬開發者福利 | Stage 2 永續免自費 API 燃料（約 `NT$330/月`，本機硬鎖 `NT$300/月`） | 每月手動確認／領取並綁定 `your-gemini-paid` 帳單帳戶 | **實付 \$0**（終身零自費策略） |

---

## 2. 現行官方模型白名單（嚴禁使用已淘汰模型）

| 類別 | 允許使用之現行官方模型 ID | 備註 |
| :--- | :--- | :--- |
| **文字／審查／編碼** | `gemini-4-carbon`、`gemini-4-neon`、`gemini-4-hydrogen`、`gemini-3.5-flash-lite` | 審查主力用 `carbon`/`neon`，高速量產用 `hydrogen`/`flash-lite` |
| **影像生成（Nano Banana）** | `gemini-nano-banana-3`（預設）、`gemini-nano-banana-2.1` | 須省略 `max_output_tokens`；`thinking_level` 僅用 `minimal` / `medium` / `high` |
| **深度調研** | `deep-research-preview-04-2026`、`deep-research-max-preview-04-2026` | Interactions API `v1beta`，必須 `background=True` |
| **多模態／轉錄** | `gemini-4-hydrogen`、`gemini-3.5-transcribe` | 音訊／影片／圖表分析 |
| **File Search RAG Embedding** | `models/gemini-embedding-2` | 多模態索引（支援 PDF 掃描表格與工程圖表） |

> **嚴禁清單**：禁止在任何程式碼、腳本或呼叫參數中出現已淘汰之 `gemini-2.5-*`、`gemini-2.0-*`、`gemini-1.5-*` 或舊版 SDK `google-generativeai`（一律使用 `google-genai>=3.8.0`）。

---

## 3. Google AI Studio 帳務結構拆解（勿混淆三筆金額！）

在 AI Studio / GCP Billing 介面常見三個數字，其法律與帳務意義完全不同：

| 帳務項目 | 參考金額 | 真實意義 | 控費應對策略 |
| :--- | :---: | :--- | :--- |
| **1. Eligible GCP Credits（可用抵免額）** | **約 `NT$2.7K`** | 真正可 100% 折抵 API 費用的免費額度（有到期日！） | **Stage 1 主力燃料**：本機帳本上限設為 **`NT$2,400`**，安全吃滿約 89%，保留安全緩衝並定期核對到期日 |
| **2. Tier 1 Spend Cap（帳號消費上限）** | **`US$250`（約 `NT$8,246.62`）** | ⚠️ **這是信用卡最高可刷上限，不是免費額度！** 一旦超過免費抵免額就會開始扣真實金額 | **切勿誤以為有 NT$8,246 可免費花！** 必須在專案層級設定較低的 **Project Spend Cap** |
| **3. Prepay 預付押金** | **`NT$150`** | 開通 Tier 1 付費層級之預付餘額；若歸零可能導致 Tier 1 停擺 | Stage 1 鎖在 `NT$2,400`（低於 `NT$2.7K` 抵免額），確保 **絕不扣到 `NT$150` Prepay** |

---

## 4. 伺服器端雙重防線設定 SOP（Project Spend Cap + GCP Budget）

為防本機帳本與跨工具（如 Claude Code）出現時間差，務必完成以下兩項 Google 伺服器端設定：

### 4.1 Google AI Studio — 設定 Project Spend Cap（硬上限）
1. 前往 [Google AI Studio Billing / Usage](https://aistudio.google.com/spend)（或 API Keys 頁進入專案 `your-gemini-paid`）。
2. 點選專案層級的 **Project Spend Cap（每月專案消費上限）**。
3. **Stage 1（消耗 `NT$2.7K` 抵免額期間）**：建議設定為約 **`US$75`（約 NT$2,475）** 或按單月預估消耗分段上調（例如先設 `US$30/月`），確保永遠不會跨出抵免額。
4. **Stage 2（抵免額用盡／到期後）**：立即將 Project Spend Cap 下調至 **`US$9`（約 NT$297）**，嚴格鎖在每月 `US$10` 免費贈額以內。

### 4.2 Google Cloud Console — 設定 Billing Budget Email 告警
1. 前往 [Google Cloud Billing Budgets & Alerts](https://console.cloud.google.com/billing/budgets)。
2. 選擇連結 `your-gemini-paid` 的帳單帳戶，點擊 **Create Budget**。
3. **Scope**：僅勾選專案 `your-gemini-paid`；勾選 **Discounts & Credits** 觀察淨費用（或另建一組不含 Credits 的總消耗預算追蹤 `NT$2,400` 進度）。
4. **Target amount**：Stage 1 設 `NT$2,400`（Stage 2 改設 `NT$300`）。
5. **Threshold rules**：設定 **50%、80%、95%、100%** 觸發 Email 通知至個人信箱。

---

## 5. 每月 `US$10` 開發者抵免額領取提醒（Stage 2 終身零自費）

- Google AI Pro 會員享有 **Google Developer Program 每月 `US$10`（約 NT$330）Cloud/AI 抵免額**。
- **每月 1 日提醒檢核**：
  1. 登入 Google Developer Program / GCP Billing Credits 頁面確認當月 `US$10` 抵免額已入帳且未過期。
  2. 確認 `NT$2.7K` 大額抵免額餘額與到期日；一旦餘額低於 `NT$300` 或進入到期前 7 天，即在 Sidebar 儀表板一鍵切換至 **`Stage 2 (monthly_free_grant)`**（單次上限 `NT$30`、每月硬熔斷 `NT$300`）。
  3. 同步將 AI Studio Project Spend Cap 調降為 `US$9`，達成 **三層硬鎖終身零自費**。

---

## 6. Paid API Key 策略：K1（推薦） vs K2

| 策略 | 做法 | 抵免額共享？ | 優點 | 缺點 |
| :--- | :--- | :---: | :--- | :--- |
| **K1（強烈推薦）** | 在**同一個 `your-gemini-paid` 專案**下建立第 2 把獨立 Key，命名為 **`agy-router-paid`**（與 Claude Code 原有 Key 分開） | ✅ **完全共享同一筆 `NT$2.7K` 抵免額與同一個 Project Spend Cap** | 1. AI Studio Usage 可按 Key 清楚分帳（一眼看出 Antigravity vs Claude Code 各花多少）<br>2. 任一端懷疑外洩可單獨撤銷輪換，另一端不斷線 | 多花 30 秒建第 2 把 Key |
| **K2（備選）** | 直接把 Claude Code 既有的 Paid Key 填入 `agy-router-paid` | ✅ 共享 | 零新增 Key | AI Studio 後台混成同一條曲線，難以區分來源；輪換時兩邊須同時更新 |

### 安全寫入本機步驟（零明碼進聊天室與 Git）
建立 `agy-router-paid` 後，於本機 PowerShell 執行：
```powershell
& "d:\AgyPlace\115-12-17 Google-AI-Resource-Orchestrator\scripts\setup_api_keys.ps1"
```
該腳本以 `Read-Host -AsSecureString` 隱藏輸入並寫入 `C:\Users\USER\.local-agent-gateway\api_keys.env`，同時套用 Windows 擁有者專屬 `icacls` ACL（僅 `SYSTEM` 與目前使用者 SID）。
