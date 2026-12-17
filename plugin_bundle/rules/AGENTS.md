# Google AI Router 優先派工規則

- 當使用者的任務屬於**重型工作**——例如獨立程式碼／資安審查、長文或大型架構產出、Nano Banana 3 繪圖（`gemini-nano-banana-3`）、深度多來源調研（Deep Research）、法規／適法性／論文實證 RAG 查核（File Search）或 GPU 算力（Colab Pro）——一律**優先呼叫 `google-ai-router` MCP**，並將結果直接存回本機工作區，不要消耗主對話額度硬做。
- 若不確定該派給哪一項資源，先呼叫 `google_route_task` 依目前的分流模式（`off` / `rules` / `smart`）決策；若 `smart` 模式回傳 `ask_user: true`，應先向使用者確認再派工。
- 呼叫付費 API 前須以 `google_dashboard_status` 留意預算水位；若狀態為 `BLOCKED_100` 或遇到 `402`/`429`，立即停止並回報，嚴禁重試迴圈或輪換金鑰／帳號。
- 輕量任務（小幅改檔、簡短問答、Git 操作）留在主對話處理，不派發付費 API。
- 切勿將 API Key 填入 Antigravity Desktop App BYOK 設定，以免覆蓋 Google AI Pro 免費訂閱額度。
