# 法規／合約適法性與學術論文「零幻覺」雙軌實證稽核 SOP

本作業程序針對 **絕不能產生幻覺、必須句句有條文／頁碼／DOI 根據** 的專業審查任務（政府採購法、環評法、工程規範、合約條款審查、學術期刊論文同儕審查），整合 Google 官方雙軌 RAG 架構與本機學術資料庫技能，建立可重現、可稽核的標準工作流。

---

## 1. 雙軌黃金架構總覽（100% 官方合規）

| 軌道 | 技術管道 | 額度與精確計費 | 核心優勢與適用場景 |
| :--- | :--- | :--- | :--- |
| **軌道 A：官方 Gemini Notebook Remote MCP** *(原 NotebookLM)* | Google 官方遠端 MCP：<br>`https://notebook.googleapis.com/mcp`<br>標準 Google OAuth 授權（**嚴禁**任何抽取瀏覽器 Cookie 的非官方套件！） | **個人帳號 Public Preview 期間免費（\$0）**<br>走 Gemini Notebook Pro 獨立配額池（最高 **500 本筆記本**）——**不扣 Antigravity 額度，也不扣 `NT$2.7K` API 抵免額**！ | **常設法規／文獻閱讀室**：建立《政府採購法》《環評法》《各專題論文》長期知識室，適合人機互動研讀、跨檔案主題統整與語音導讀（Podcast） |
| **軌道 B：Gemini API `File Search` (Managed RAG) ＋ `Context Caching`** *(內建於 `google-ai-router`)* | 官方 `google-genai` SDK `client.file_search_stores` ＋ `models/gemini-embedding-2` 多模態向量索引（**連 PDF 掃描表格與工程圖表皆可檢索**） | **優先從 `NT$2.7K` 抵免額扣抵（實付 \$0），受本機硬熔斷保護**：<br>1. 首次建庫索引：**`$0.15 / 1M tokens`**（約 NT\$5／百萬字，建完永久複用）<br>2. 雲端儲存與每次提問向量化：**免費（\$0）**<br>3. 生成計費：僅針對召回片段＋報告輸出計費（`gemini-4-neon` \$3/\$15、`gemini-4-hydrogen` \$1.5/\$7.5）<br>4. 高頻反覆深審大法典：啟用 **Context Caching 享 95% 讀取折扣（`0.05x`）** | **Swarm 全自動嚴格逐條稽核**：針對待審論文／合約／計畫書執行批量逐條檢核，強制擷取 `grounding_metadata` / `grounding_chunks`（精準檔名、原文片段、頁碼／條號），結果直接存檔回 `d:\AgyPlace` |
| **驗證層 C：學術引用真偽交叉查核** *(本機既有科學技能)* | `pubmed-database`、`literature-search-openalex`、`literature-search-arxiv`、`citation-checker` | 免費公開學術 API | **防捏造文獻最終閘門**：逐筆核實論文參考文獻之 DOI、作者、期刊年份、撤稿狀態與主張一致性 |

---

## 2. 軌道 A 啟用與操作 SOP（官方 Gemini Notebook Remote MCP）

### 2.1 一鍵啟用／停用（本機自動備份 `mcp_config.json`）
```powershell
# 啟用官方 Gemini Notebook Remote MCP（自動建立 .bak 備份）
& "d:\AgyPlace\115-12-17 Google-AI-Resource-Orchestrator\scripts\enable_gemini_notebook_mcp.ps1"

# 若需停用
& "d:\AgyPlace\115-12-17 Google-AI-Resource-Orchestrator\scripts\enable_gemini_notebook_mcp.ps1" -Disable
```
啟用後，於 Antigravity 重新整理 MCP 並依官方彈窗完成 Google OAuth 授權即可使用。

### 2.2 打包本地資料送入 Notebook
若需將本機 `d:\AgyPlace` 多份 PDF／Markdown 整理成乾淨上傳包：
1. 呼叫 `notebooklm_handoff_pack(source_paths=[...], bundle_name="env_law_2026", focus_goal="環評法與施行細則逐條對照")`。
2. 系統將於 `d:\AgyPlace\_handoff_packs\env_law_2026\` 產生乾淨資料包與索引清單（`_handoff_packs/` 已納入 `.gitignore`，絕不污染 Git）。
3. 透過官方 Gemini Notebook 介面或官方 Remote MCP 建立常設筆記本供長期研讀。

---

## 3. 軌道 B 實戰 SOP（`File Search` Managed RAG ＋ `Context Caching`）

### 階段 1：一次建庫，永久免費儲存與複用
```text
google_rag_store_manage(
    action="upload",
    store_name="env_law_2026",
    display_name="2026 環境保護與採購法規庫",
    files=[
        "d:\\AgyPlace\\...\\法規原文.pdf",
        "d:\\AgyPlace\\...\\施行細則.pdf"
    ]
)
```
- `store_name` 與遠端 Store ID 映射表自動記錄於 `C:\Users\USER\.local-agent-gateway\rag_stores.json`（不進 Git）。
- 使用 `models/gemini-embedding-2` 多模態索引，PDF 內的掃描附表、排放標準數值表、工程示意圖均可檢索。
- 檢視既有知識庫：`google_rag_store_manage(action="list", store_name="")`；清理過期庫：`action="delete"`。

### 階段 2：逐條適法性／規範稽核（強制引註輸出）
```text
google_rag_audit(
    store_name="env_law_2026",
    target_file="d:\\AgyPlace\\...\\待審計畫書或合約.md",
    query="逐條核對待審文件之排放標準、監測頻率、罰則與時程是否符合最新法規",
    rubric="輸出結構化表格：待審條款 | 對應法規條號與頁碼 | 原文逐字引述 | 符合/不符合/缺漏 | 具體修訂建議",
    model="gemini-4-neon",
    output_file="d:\\AgyPlace\\...\\audit_report.md"
)
```
- 回傳結果必含 `grounding_metadata` / `grounding_chunks` 萃取出的**精準來源檔名、原文片段與頁碼**。
- 若某主張在檢索結果中找不到法條依據，必須明確標記為 **`[查無依據 / UNVERIFIED]`**，嚴禁腦補條號！

### 階段 3：大法典高頻反覆深審（Context Caching 95% 折扣原則）
- 當同一份大型法典或超長論文（例如 > 100K tokens）需在 1 小時內反覆進行 **5 次以上** 不同面向深審（如財務、工安、法務、品保分頭查核）時：
  - 優先使用 Gemini API **Context Caching** 將基準文件快取，後續每次讀取僅收 **`0.05x`（95% 折扣）**；
  - 若為長期分散查詢（每週／每月偶爾查一次），則一律使用 **File Search（軌道 B）**，免付快取保存費。

---

## 4. 學術論文審查「防幻覺」三段式 SOP

審查學術論文或撰寫文獻回顧時，採 **軌道 B（全文實證）＋ 驗證層 C（真偽複檢）** 雙閘門：

1. **步驟 1 — 論文與參考文獻全文建庫（軌道 B）**：
   - 使用 `google_rag_store_manage(action="upload", ...)` 將待審稿件 PDF 與關鍵引用原文 PDF 匯入專屬 Store。
   - 以 `google_rag_audit` 核對「摘要宣稱 vs 方法學數據 vs 結論表格」是否前後矛盾，並驗證所有圖表數據與內文一致。
2. **步驟 2 — 參考文獻真偽交叉核實（驗證層 C）**：
   - **生醫／公衛／毒理**：呼叫本機 `pubmed-database` 核查 PMID、作者、期刊與摘要。
   - **跨領域／工程／環工**：呼叫 `literature-search-openalex` 核查 DOI、被引用數、出版年與撤稿標記（`is_retracted`）。
   - **AI / 資工 / 物理預印本**：呼叫 `literature-search-arxiv` 核查 arXiv ID 與版本差異。
   - **全篇引用一致性**：呼叫 `citation-checker` 交叉比對內文引註與參考文獻清單，抓出「幽靈文獻（Ghost Citations）」或「張冠李戴」。
3. **步驟 3 — 產出獨立稽核報告**：
   - 將結果寫入 `d:\AgyPlace\<專案目錄>\paper_audit_report.md`，依下方標準格式呈現。

---

## 5. 標準稽核報告輸出格式（防幻覺檢核表）

每份法規／論文稽核報告皆須包含以下區塊：

1. **稽核範圍與版本基準**：待審檔案路徑、使用之 RAG Store / 法規生效版本、模型 ID、本次預估費用（NT$）。
2. **逐條對照矩陣**：
   | 項次 | 待審文件章節／頁碼 | 對應法規條號／文獻 DOI | 原文逐字引述（Grounding Chunk） | 判定（符合／不符合／待補件／查無依據） | 修訂建議 |
   | :-: | :--- | :--- | :--- | :---: | :--- |
3. **學術引用真偽複檢表**（論文適用）：列出每筆參考文獻之 OpenAlex / PubMed / arXiv 查核結果，標記任何找不到 DOI 或與內文主張不符之項目。
4. **未決風險與人工覆核清單**：凡標記為 `[查無依據]` 或涉及裁量權／法律責任者，強制交由人類專家最終簽核（Human-in-the-Loop）。
