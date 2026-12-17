---
name: google-ai-resource-orchestrator
description: >-
  Orchestrates all 14 Google AI Pro and GCP/AI Studio resources through the unified
  local `google-ai-router` MCP server, Antigravity `/swarm` delegation patterns,
  three-layer cross-tool budget protection (Stage 1 NT$2,400 credits burn-down to
  Stage 2 NT$300/mo free grant), dual-track legal/paper RAG auditing, and strict
  zero-ban compliance guardrails. Use when deciding which Google AI tool/model to
  dispatch, spawning independent reviewers or Nano Banana 3 image generators,
  running Deep Research or File Search RAG audits, checking API budget/spend
  calibration, or invoking official Gemini CLI / Colab GPU / Gemini Notebook MCP.
---

# Google AI 全資源統一指揮總控 Skill (`google-ai-resource-orchestrator`)

透過單一本機樹狀 MCP Server（`google-ai-router`），在 **100% 官方合規、零封號風險、零公網隧道** 前提下，統籌運用個人 14 項 Google AI 資源，並保護 **Antigravity Pro 額度** 與 **AI Studio `NT$2.7K` 抵免額 / 每月 `US$10` 贈額**。

---

## 1. 快速決策樹（14 項資源 → `google-ai-router` 四大分枝）

遇到任務時，優先呼叫 `google_route_task(task_description=...)` 取得結構化派工建議，或依下表直接路由：

| 任務類型 | 優先資源／工具 | 額度池與成本 | 備註 |
| :--- | :--- | :--- | :--- |
| **日常編碼、多檔編輯、架構規劃** | **Antigravity 主代理 / `/swarm`**（Neon / Carbon / Hydrogen / Orchestrator / Claude 池） | Pro 訂閱內含（\$0） | **絕不在桌面版填 BYOK** |
| **獨立第二意見審查（防盲點）** | `google_api_delegate(model="gemini-4-carbon"\|"gemini-4-neon", role="reviewer")` | `NT$2.7K` 抵免額（Stage 1） | 獨立上下文，審查結果寫回 `d:\AgyPlace` |
| **高質感插圖／圖解／簡報配圖** | `google_api_image_gen(model="gemini-nano-banana-3", ...)` | `NT$2.7K` 抵免額 | 預設 `gemini-nano-banana-3`，可選 `2.1` |
| **長文深度調研（附來源報告）** | `google_api_deep_research(prompt=..., output_file=...)` | `NT$2.7K` 抵免額 | `deep-research-preview-04-2026`（`background=True`） |
| **音訊轉錄／長影片／多模態解析** | `google_api_multimodal(model="gemini-4-hydrogen"\|"gemini-3.5-transcribe")` | `NT$2.7K` 抵免額 | 支援本機媒體或官方支援 URL |
| **法規／合約／論文逐條實證稽核** | `google_rag_store_manage` + `google_rag_audit`（File Search RAG）<br>搭配官方 **Gemini Notebook Remote MCP** | 建庫 `$0.15/1M`（儲存免費）；Notebook 免費 500 本 | 詳見 [legal_paper_rag_sop.md](./references/legal_paper_rag_sop.md) |
| **本機終端快速單次查詢／獨立上下文** | `gemini_cli_delegate(prompt=..., cwd="d:\\AgyPlace")` | 官方 `gemini` CLI 獨立免費／Pro 額度 | 嚴禁修改二進位或繞過認證 |
| **Python 科學運算／GPU 訓練** | `colab_gpu_dispatch(action=..., runtime_type="T4")` | Colab Pro 200 CU / 月 | **嚴禁跑 LLM Proxy／轉發腳本** |
| **非同步 GitHub PR 任務單** | `jules_task_brief(repo_path=..., task_title=...)` | Jules Pro 獨立額度 | 產出標準任務簡報供官方 Jules 執行 |
| **儀表板／預算校正／模式切換** | `open_resource_dashboard` / `google_dashboard_status` | 本機免費 | 左側 Sidebar「Google AI 資源中心」或 `127.0.0.1:8788/dashboard` |

完整 14 項資源盤點、計費機制與 GCP 設定細節，請按需閱讀 [references/resource_matrix_14.md](./references/resource_matrix_14.md)。

---

## 2. Antigravity `/swarm` 標準派工模式

1. **獨立審查員（Independent Reviewer）**：主代理完成程式碼或文件後，呼叫 `google_api_delegate(model="gemini-4-carbon", role="reviewer", input_files=[...], output_file=".../review.md")`，以隔離視角抓漏，不污染主代理上下文。
2. **視覺繪圖員（Nano Banana 3 Artist）**：呼叫 `google_api_image_gen(prompt=..., output_file=".../fig.png", model="gemini-nano-banana-3", aspect_ratio="16:9", image_size="1K", thinking_level="medium")`。注意官方 API 呼叫不得傳入 `max_output_tokens`。
3. **深度調研員（Deep Research）**：先以 `google_api_deep_research(prompt=..., wait_seconds=0)` 建立背景任務取得 `interaction_id`，後續以同 `interaction_id` 輪詢並將最終報告存回 `d:\AgyPlace`。
4. **法規／論文實證稽核員（Dual-Track RAG Auditor）**：
   - 嚴格逐條稽核：先 `google_rag_store_manage(action="upload", ...)` 建庫一次，再呼叫 `google_rag_audit` 輸出逐條對照表＋`grounding_metadata` 原文引述與頁碼。
   - 學術論文真偽複檢：同步觸發本機已安裝之 `pubmed-database`、`literature-search-openalex`、`literature-search-arxiv`、`citation-checker` 核實 DOI 與作者。
   - 常設閱讀室：搭配 `notebooklm_handoff_pack` 與官方 Gemini Notebook Remote MCP（`https://notebook.googleapis.com/mcp`）。
5. **GPU 算力員（Colab Pro）**：僅用於純資料處理、數值模擬或 ML 訓練，透過 `colab_gpu_dispatch` 呼叫官方 `google-colab-cli`。

---

## 3. 三層跨工具控費紀律（Antigravity ＋ Claude Code 共享聯防）

所有 API 呼叫皆受三層防線保護，確保 **零意外自費**：

1. **第一層（Google 伺服器端硬鎖）**：AI Studio `your-gemini-paid` 專案設定 **Project Spend Cap**，並於 GCP Billing 建立 Email 預算告警（50%/80%/95%/100%）。
2. **第二層（本機 SQLite 統一帳本與硬熔斷）**：`C:\Users\USER\.local-agent-gateway\budget_config.json` + `google_router_ledger.db`：
   - **Stage 1 (`stage1_credits_burn_down`)**：單次上限 `NT$50`、累積硬熔斷 **`NT$2,400`**（安全消耗 `NT$2.7K` 抵免額，同時保留 `NT$150` Prepay 押金 > \$0 以維持 Tier 1 活躍）。
   - **Stage 2 (`stage2_monthly_free_grant`)**：抵免額用盡或到期後一鍵切換；單次上限 `NT$30`、每月硬熔斷 **`NT$300`**（對齊每月可領取之 `US$10` Developer Credits，終身零自費）。
   - **告警分級**：以 `(本機帳本累積 + external_spend_offset_twd) / 上限` 計算：`<80%` `OK`、`>=80%` `WARN_80`、`>=95%` `CRIT_95`、`>=100%` `BLOCKED_100`（發送前即拒絕呼叫）。
3. **第三層（跨工具官方校正）**：若同時使用 **Claude Code** 共用同一筆 `NT$2.7K` 抵免額，定期於 AI Studio Usage 查看官方總花費，並在 Sidebar 儀表板透過「校正外部花費（`external_spend_offset_twd`）」同步疊加。

> [!WARNING]
> **Antigravity Desktop App BYOK 覆蓋警告**：
> **絕對不要**在 Antigravity Desktop App 的 Settings 填入個人 API Key（BYOK）！只要桌面版填入 BYOK，就會立即覆蓋並浪費原本免費包含的 **Google AI Pro 訂閱額度（Neon/Carbon/Orchestrator/Claude 池）**。僅在 Pro 5h/週額度真正歸零且急需 CLI 救火時，才使用隔離腳本 [`scripts/start_agy_byok.ps1`](../../../115-12-17%20Google-AI-Resource-Orchestrator/scripts/start_agy_byok.ps1) 以單次工作階段環境變數啟動 `agy` CLI。

---

## 4. 零封號合規紅線（不可違反）

- **100% 官方通道**：僅使用 `google-genai>=3.8.0` 官方 SDK、官方 `gemini` CLI、官方 `google-colab-cli`、官方 Gemini Notebook Remote MCP（`https://notebook.googleapis.com/mcp` OAuth）。
- **嚴禁清單**：嚴禁 `GeminiDock`、`GemLatch`、任何瀏覽器 Cookie/Token 抽取工具、UI 自動點擊外掛、多帳號輪換拼池、或透過 Colab 架設 LLM Proxy。
- **尊重限流與欠費（`402` / `429`）**：遭遇 HTTP `402` 或 `429` 必須立即紀錄告警並停手，**嚴禁**自動迴圈重試或切換 Key/專案繞過限額。
- **現行官方模型白名單**：僅使用 `gemini-4-carbon`、`gemini-4-neon`、`gemini-4-hydrogen`、`gemini-3.5-flash-lite`、`gemini-nano-banana-3`、`gemini-nano-banana-2.1`、`deep-research-preview-04-2026`、`deep-research-max-preview-04-2026`、`gemini-3.5-transcribe`、`models/gemini-embedding-2`；**禁用**已淘汰之 `gemini-2.5-*`、`2.0-*`、`1.5-*` 與舊套件 `google-generativeai`。
- **金鑰與邊界安全**：API Key 僅存於 owner-only ACL 保護之 `C:\Users\USER\.local-agent-gateway\api_keys.env`，絕不印出、絕不寫入對話或 Git；所有本地讀寫鎖定於 `d:\AgyPlace` PathJail 內。

---

## 5. 維運與驗證捷徑

專案根目錄：`d:\AgyPlace\115-12-17 Google-AI-Resource-Orchestrator\`

- 設定受 ACL 保護之 API Key：`scripts\setup_api_keys.ps1`
- 執行唯讀合規與資安稽核：`scripts\audit_router.ps1`
- 啟動獨立本機 Web 儀表板（`127.0.0.1:8788/dashboard`）：`scripts\start_dashboard.ps1`
- 一鍵啟用／停用官方 Gemini Notebook Remote MCP：`scripts\enable_gemini_notebook_mcp.ps1`（加 `-Disable` 停用）
- 單次隔離 `agy` CLI BYOK 備援：`scripts\start_agy_byok.ps1`

進階手冊：
- 14 項資源完整矩陣、AI Studio 計費拆解與 GCP 設定 SOP：[references/resource_matrix_14.md](./references/resource_matrix_14.md)
- 法規／合約／論文雙軌實證稽核 SOP：[references/legal_paper_rag_sop.md](./references/legal_paper_rag_sop.md)
