# `google-ai-router` MCP 長期維護與 Up-to-Date 標準作業程序（SOP）

> **維護原則**：**「偵測自動化、變更人工化、成本零消耗、發布必脫敏」**。  
> 所有監控僅執行唯讀查詢，**絕不自動改寫** `router_mcp/config_store.py` 的模型白名單或定價表，避免誤接高價／實驗性模型或破壞預算紅線。

---

## 1. 模型與定價自動偵測（零 Token 成本方案）

### 1.1 建議新增唯讀偵測腳本：`scripts/check_updates.py`
透過既有 `google-genai` SDK 呼叫零費用的 `client.models.list()`，搭配抓取官方兩大公開端點，與 `~/.local-agent-gateway/update_watch_state.json`（上次已核准快照）比對差異：

1. **Gemini API 模型盤點（零費用）**：使用 `config_store.get_api_key("paid")`（備援 `"free"`）呼叫 `models.list()`，比對 `config_store.ALL_ALLOWED_MODELS`：
   - **新上線候選**：API 有、白名單沒有，且不符 `_DEPRECATED_MODEL_RE`。
   - **疑似下架／失聯**：白名單有（排除非 `models.list()` 管轄之特定 agent 命名規則前綴，或單獨標記），但 API 未回傳。
2. **Antigravity 版本與模型清單**：抓取 `https://antigravity.google/api/releases.json`，比對最新 App/CLI 版本號與清單雜湊。
3. **官方定價頁面異動**：抓取 `https://ai.google.dev/gemini-api/docs/pricing.md`，計算正規化後的 SHA-256 雜湊並擷取含白名單模型名稱的價格行，與上次快照做 `difflib` 比對。

**可直接落地的核心腳本架構（`scripts/check_updates.py`）**：

```python
"""Read-only update watcher for google-ai-router (0 token cost, never edits code)."""
from __future__ import annotations

import difflib
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

from google import genai
from router_mcp.config_store import (
    ALL_ALLOWED_MODELS,
    OFFICIAL_DEEP_RESEARCH_AGENTS,
    _DEPRECATED_MODEL_RE,
    get_api_key,
    get_gateway_dir,
    redact_secrets,
    utc_now_iso,
)

RELEASES_URL = "https://antigravity.google/api/releases.json"
PRICING_URL = "https://ai.google.dev/gemini-api/docs/pricing.md"
STATE_FILE = get_gateway_dir() / "update_watch_state.json"


def _fetch_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "google-ai-router-watcher/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _normalize_id(name: str) -> str:
    return name[7:] if name.startswith("models/") else name


def _list_api_models() -> set[str]:
    key, _ = get_api_key("paid")
    if not key:
        key, _ = get_api_key("free")
    if not key:
        raise RuntimeError("No Gemini API key configured in api_keys.env or env.")
    client = genai.Client(api_key=[REDACTED]
    found: set[str] = set()
    for m in client.models.list():
        raw = getattr(m, "name", "") or ""
        if raw:
            found.add(raw)
            found.add(_normalize_id(raw))
    return found


def main() -> int:
    ack = "--ack" in sys.argv  # 人工審閱完畢後執行 --ack 更新基準快照
    prev = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    changes: list[str] = []

    # 1. Gemini API models.list() vs ALL_ALLOWED_MODELS
    api_models = _list_api_models()
    allowed_norm = {_normalize_id(m) for m in ALL_ALLOWED_MODELS}
    deep_research_norm = {_normalize_id(m) for m in OFFICIAL_DEEP_RESEARCH_AGENTS}

    api_clean = sorted(
        m for m in api_models
        if not m.startswith("models/") and not _DEPRECATED_MODEL_RE.search(m)
    )
    new_candidates = sorted(set(api_clean) - allowed_norm - set(prev.get("ignored_models", [])))
    missing_allowed = sorted((allowed_norm - deep_research_norm) - api_models)

    if new_candidates:
        changes.append(f"### 新上線／未收錄模型 ({len(new_candidates)})\n- " + "\n- ".join(new_candidates))
    if missing_allowed:
        changes.append(f"### 白名單內但 API 未回傳（疑似下架）\n- " + "\n- ".join(missing_allowed))

    # 2. Antigravity releases.json
    releases_raw = _fetch_text(RELEASES_URL)
    releases_hash = hashlib.sha256(releases_raw.encode("utf-8")).hexdigest()[:16]
    if prev.get("releases_hash") != releases_hash:
        rel_obj = json.loads(releases_raw)
        latest = rel_obj[0] if isinstance(rel_obj, list) and rel_obj else rel_obj
        summary = json.dumps(latest, ensure_ascii=False)[:400]
        changes.append(f"### Antigravity Releases 異動 (`{prev.get('releases_hash')}` → `{releases_hash}`)\n```json\n{summary}\n```")

    # 3. Official Pricing Markdown
    pricing_raw = _fetch_text(PRICING_URL)
    pricing_hash = hashlib.sha256(pricing_raw.encode("utf-8")).hexdigest()[:16]
    if prev.get("pricing_hash") != pricing_hash:
        old_lines = prev.get("pricing_snapshot", "").splitlines()
        new_lines = pricing_raw.splitlines()
        diff_lines = list(difflib.unified_diff(old_lines, new_lines, lineterm="", n=1))[:40]
        diff_txt = "\n".join(diff_lines) if old_lines else "(首次建立定價基準快照)"
        changes.append(f"### 官方定價頁異動 (`{prev.get('pricing_hash')}` → `{pricing_hash}`)\n```diff\n{diff_txt}\n```")

    if ack:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(
            json.dumps(
                {
                    "checked_at": utc_now_iso(),
                    "releases_hash": releases_hash,
                    "pricing_hash": pricing_hash,
                    "pricing_snapshot": pricing_raw,
                    "ignored_models": prev.get("ignored_models", []),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print("[OK] 已更新人工核准快照基準線。")
        return 0

    if not changes:
        print(f"[UP-TO-DATE] {utc_now_iso()} 無模型、版本或定價異動。")
        return 0

    print("# google-ai-router 待審閱更新報告\n")
    print(f"- 檢查時間：{utc_now_iso()}")
    print("- 規則提醒：**本報告為唯讀輸出，請人工評估後手動更新 `router_mcp/config_store.py`，完成後執行 `uv run python scripts/check_updates.py --ack`。**\n")
    print(redact_secrets("\n\n".join(changes)))
    return 2  # Exit Code 2 = 偵測到待審閱差異（供排程判斷是否告警）


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"[ERROR] {redact_secrets(str(exc))}", file=sys.stderr)
        raise SystemExit(1)
```

### 1.2 擴充 `scripts/audit_router.ps1`（選配旗標）
在 `audit_router.ps1` 加入 `[switch]$CheckUpdates`，預設不聯網以保持秒速離線稽核；需要時執行：
```powershell
.\scripts\audit_router.ps1 -CheckUpdates
```
> **順手強化資安規則**：目前 `audit_router.ps1` 第 151、199 行僅掃描 `AIza...`，建議同步加上 `config_store.py` 既有的 2026 新式金鑰樣式 `AQ\.[0-9A-Za-z_-]{20,}`。

---

## 2. SDK 與相依套件更新 SOP（每月一次或有安全公告時）

核心關注四大套件：`google-genai`、`mcp`、`starlette`、`uvicorn`。

```powershell
cd "d:\AgyPlace\115-12-17 Google-AI-Resource-Orchestrator"

# 1. 檢視目前過期套件（不修改任何檔）
uv tree --outdated

# 2. 升級鎖檔（建議先只升核心套件，或全量升級）
uv lock --upgrade-package google-genai --upgrade-package mcp --upgrade-package starlette --upgrade-package uvicorn
# 若每月例行全量更新：
# uv lock --upgrade

# 3. 同步虛擬環境
uv sync --all-extras

# 4. 執行完整單元與合規測試
uv run pytest -v

# 5. 檢查 uv.lock 差異，確認無意外引入舊版 google-generativeai
git diff uv.lock | Select-String "google-generativeai"
```

**升級後必驗項目（針對 Breaking Changes）**：
- `google-genai`：確認 `models.list()`、`generate_content`、Deep Research / Embedding / Decisions 參數結構未異動。
- `mcp` / `starlette` / `uvicorn`：確認 MCP Server 啟動（stdio / Streamable HTTP）及 Tool Schema 序列化無 deprecation 報錯。
- 若 `pytest` 失敗，立即 `git checkout -- uv.lock && uv sync` 回滾，並於 `pyproject.toml` 加上版本上限（例如 `mcp>=1.x,<2.0`）。

---

## 3. Antigravity 雙軌自動化配置

### 軌道 A：本機 Antigravity 內建 `/schedule`（零成本、靜默值守）
利用 Antigravity 原生排程每週一 09:00（或每月 1 號）執行唯讀檢查，**沒變動就靜默，有差異才提醒**。

在 Antigravity 輸入 `/schedule` 建立排程：
- **排程頻率**：`0 9 * * 1`（每週一 09:00）或 `0 9 1 * *`（每月 1 號 09:00）
- **排程 Prompt（直接貼上）**：
  ```text
  在 d:\AgyPlace\115-12-17 Google-AI-Resource-Orchestrator 執行唯讀命令：
  uv run python scripts/check_updates.py
  規則：
  1. 嚴禁修改任何程式碼、config_store.py 或執行 --ack。
  2. 若 exit code 為 0（無異動），僅回覆單行「[靜默檢查通過] 無更新」且不主動展開報告。
  3. 若 exit code 為 2（偵測到新模型／下架／價格或 Antigravity 版本異動），整理「待審閱更新報告」並列出對 MODEL_PRICING_USD_PER_1M / ALL_ALLOWED_MODELS 的影響評估，等待我人工核准。
  4. 若 exit code 為 1，回報錯誤原因（確保不含任何 API Key）。
  ```

### 軌道 B：公開 Repo GitHub Actions CI + Dependabot（`jdr0826/google-ai-resource-orchestrator`）
在公開 repo 建立兩個設定檔，實現每次 PR/Push 自動驗證與相依套件安全提醒（**不需在 GitHub 存任何 Gemini API Key**）。

1. **`.github/workflows/ci.yml`**（自動跑 `pytest` + 零機密／零舊模型檢查）：
   ```yaml
   name: CI
   on:
     push:
       branches: [main]
     pull_request:
       branches: [main]

   jobs:
     test-and-hygiene:
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@v4
         - uses: astral-sh/setup-uv@v5
           with:
             enable-cache: true
         - name: Sync & Run pytest
           run: |
             uv sync --frozen --all-extras
             uv run pytest -v
         - name: Secret & Deprecated Model Guard
           run: |
             ! grep -rnE "(AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,})" .
             ! grep -rnE "gemini-(1\.0|1\.5|2\.0|2\.5)-|google\.generativeai" router_mcp/
   ```

2. **`.github/dependabot.yml`**（每週自動開 PR 檢查 Python 套件與 Actions 更新）：
   ```yaml
   version: 2
   updates:
     - package-ecosystem: "uv"
       directory: "/"
       schedule:
         interval: "weekly"
         day: "monday"
       open-pull-requests-limit: 5
       groups:
         core-runtime:
           patterns: ["google-genai", "mcp", "starlette", "uvicorn"]
     - package-ecosystem: "github-actions"
       directory: "/"
       schedule:
         interval: "monthly"
   ```

---

## 4. 安全發布流程（本機 `master` → 公開 GitHub `main`）

當人工決定更新模型白名單、價格表、SDK 或邏輯時，嚴格依序執行以下 6 步：

```powershell
cd "d:\AgyPlace\115-12-17 Google-AI-Resource-Orchestrator"

# Step 1：本機修改
# - 手動更新 router_mcp/config_store.py（ALL_ALLOWED_MODELS / MODEL_PRICING_USD_PER_1M / _DEPRECATED_MODEL_RE）
# - 同步更新對應單元測試與 README.md / references/resource_matrix_14.md

# Step 2：測試與唯讀資安稽核（雙重 Gate，任一 FAIL 立即中止）
uv run pytest -v
.\scripts\audit_router.ps1

# Step 3：重新部署本機 Antigravity Plugin 並重啟／重載驗證
.\scripts\install_plugin.ps1
# 確認外掛部署後再跑一次稽核
.\scripts\audit_router.ps1

# Step 4：本機 master 分支提交
git status
git diff --stat
git add -A
git commit -m "chore(models): update official whitelist, pricing, and SDK deps"

# Step 5：更新本機偵測基準線（避免下次排程重複告警）
uv run python scripts/check_updates.py --ack

# Step 6：脫敏同步推到公開 GitHub（jdr0826/google-ai-resource-orchestrator -> main）
# 推送前強制檢視即將出去的 diff（確認無個人路徑、內部代號、AIza/AQ. 金鑰、.env/.db）
git log public/main..master --stat
git diff public/main..master | Select-String -Pattern "(AIza|AQ\.|api_keys\.env|d:\\AgyPlace|C:\\Users\\)"
# 確認完全脫敏後推送（若使用獨立脫敏分支/腳本，請以該腳本同步後再 push）
git push public master:main
```

> **脫敏紅線檢查清單**：公開 `main` 不可出現本機真實使用者名稱（`C:\Users\<name>`）、任何 `AIza...` / `AQ....` 金鑰、`api_keys.env`、`budget_config.json`、`*.db` 或個人專案私密筆記。若本機 `master` 含個人客製路徑，務必透過獨立乾淨分支（如 `public-release`）cherry-pick／脫敏後再推 `public main`。

---

## 5. 權責邊界：自動化 vs. 人工核准矩陣

| 項目 | 可完全自動化 | 必須人工核准（Human-in-the-Loop） | 風險控管理由 |
| :--- | :---: | :---: | :--- |
| 定期呼叫 `models.list()` 盤點新／舊模型 | ✅ | — | 零費用唯讀 API，不改動本機檔案 |
| 抓取 `releases.json` 與 `pricing.md` 雜湊比對 | ✅ | — | 僅產出待審閱報告與 diff |
| GitHub Actions 跑 `pytest` 與資安正規掃描 | ✅ | — | 確保公開 repo 每次變動零迴歸、零洩漏 |
| Dependabot 建立相依套件更新 PR | ✅ | — | 僅建立 PR 並觸發 CI，不自動合併 |
| **修改 `ALL_ALLOWED_MODELS`（增減模型）** | ❌ | ✅ | 避免誤接昂貴旗艦模型、Preview 不穩版本或觸發淘汰規則 |
| **修改 `MODEL_PRICING_USD_PER_1M` / 媒體底費** | ❌ | ✅ | 價格表直接影響預算防線估算，須維持保守上界（upper-bound） |
| **調整 Stage 1 / Stage 2 預算硬上限與匯率** | ❌ | ✅ | 涉及實質帳單風險（NT$2,400 / NT$300 紅線） |
| **執行 `uv lock --upgrade` 與合併 Dependabot PR** | ❌ | ✅ | 須檢視 `google-genai` / `mcp` breaking changes 並通過本機實測 |
| **執行 `install_plugin.ps1` 更新本機外掛** | ❌ | ✅ | 影響運作中的 Antigravity MCP 服務 |
| **執行 `git push` 至公開 GitHub `main`** | ❌ | ✅ | 最後一道防洩密與脫敏審查關卡 |
| **執行 `check_updates.py --ack` 更新基準線** | ❌ | ✅ | 代表該次模型／定價異動已由人工審閱完畢或刻意略過 |

---

## 6. 建議維護節奏總覽

- **每週一（自動）**：Antigravity `/schedule` 執行 `check_updates.py`（無異動靜默；有異動才出報告）＋ GitHub Dependabot 檢查安全修補。
- **每月 1 號（10 分鐘人工）**：檢視過期套件 → `uv lock --upgrade` + `pytest` → 核對帳單外部偏移量（`external_spend_offset_twd`）與匯率 `usd_to_twd` → 有變更則走第 4 節安全發布流程。
- **臨時觸發**：Google 發布重大模型世代更替或 `audit_router.ps1` 出現 `FAIL` 時立即介入。
