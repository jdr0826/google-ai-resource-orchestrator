"""SQLite WAL cross-tool budget ledger and 3-layer hard circuit-breaker engine."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from router_mcp.config_store import (
    DEFAULT_DECISION_MODEL,
    DEFAULT_SMART_CONFIDENCE_THRESHOLD,
    ROUTING_OFF,
    ROUTING_RULES,
    ROUTING_SMART,
    STAGE_1,
    STAGE_2,
    detect_cli_availability,
    get_gateway_dir,
    get_key_status,
    load_budget_config,
    load_rag_stores,
    redact_secrets,
    scan_local_inventory,
    utc_now_iso,
)

SCHEMA_VERSION = "1.0.0"


class BudgetExceededError(RuntimeError):
    """Raised when a call would exceed per-call cap, total/monthly hard cap, or active 402/429 latch."""


class BudgetLedger:
    """SQLite WAL ledger tracking API spend across Antigravity, Claude Code, and Swarm roles."""

    def __init__(self, gateway_dir: str | Path | None = None) -> None:
        self.gateway_dir = get_gateway_dir(gateway_dir)
        self.gateway_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.gateway_dir / "google_router_ledger.db"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ledger_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    client TEXT NOT NULL,
                    role TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    branch TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    est_twd REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL,
                    output_file TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT ''
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS http_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    code INTEGER NOT NULL,
                    model TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    message TEXT NOT NULL,
                    cleared INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_ledger_ts ON ledger_events(ts);"
            )

    def record_event(
        self,
        *,
        client: str,
        role: str,
        tool: str,
        branch: str,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        est_twd: float = 0.0,
        status: str = "ok",
        output_file: str = "",
        note: str = "",
        ts: str | None = None,
    ) -> int:
        event_ts = ts or utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO ledger_events (
                    ts, client, role, tool, branch, model,
                    input_tokens, output_tokens, est_twd, status, output_file, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_ts,
                    redact_secrets(client or "antigravity")[:64],
                    redact_secrets(role or "assistant")[:64],
                    redact_secrets(tool or "unknown")[:64],
                    redact_secrets(branch or "api_agents")[:64],
                    redact_secrets(model or "")[:96],
                    max(0, int(input_tokens)),
                    max(0, int(output_tokens)),
                    round(max(0.0, float(est_twd)), 4),
                    redact_secrets(status or "ok")[:64],
                    redact_secrets(str(output_file or ""))[:260],
                    redact_secrets(str(note or ""))[:400],
                ),
            )
            return int(cur.lastrowid or 0)

    def record_http_limit_alert(
        self,
        *,
        code: int,
        model: str,
        tool: str,
        message: str,
        client: str = "antigravity",
        role: str = "assistant",
        branch: str = "api_agents",
    ) -> dict[str, Any]:
        """Record an HTTP 402 or 429 limit alert immediately without retrying or rotating keys."""
        ts = utc_now_iso()
        safe_msg = redact_secrets(message)[:400]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO http_alerts (ts, code, model, tool, message, cleared)
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (ts, int(code), redact_secrets(model)[:96], redact_secrets(tool)[:64], safe_msg),
            )
        self.record_event(
            client=client,
            role=role,
            tool=tool,
            branch=branch,
            model=model,
            est_twd=0.0,
            status=f"http_{int(code)}_halted",
            note=f"Immediate halt on HTTP {int(code)} (no retry / no key rotation): {safe_msg}",
            ts=ts,
        )
        return {
            "code": int(code),
            "ts": ts,
            "model": redact_secrets(model),
            "tool": redact_secrets(tool),
            "message": safe_msg,
        }

    def get_active_http_alert(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, ts, code, model, tool, message
                FROM http_alerts
                WHERE cleared = 0 AND code IN (402, 429)
                ORDER BY id DESC
                LIMIT 1
                """
            ).fetchone()
        if not row:
            return None
        return {
            "id": int(row["id"]),
            "ts": str(row["ts"]),
            "code": int(row["code"]),
            "model": str(row["model"]),
            "tool": str(row["tool"]),
            "message": str(row["message"]),
        }

    def clear_http_alerts(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("UPDATE http_alerts SET cleared = 1 WHERE cleared = 0")
            return int(cur.rowcount or 0)

    def _stage_spend_twd(self, active_stage: str) -> float:
        with self._connect() as conn:
            if active_stage == STAGE_2:
                month_prefix = datetime.now(timezone.utc).strftime("%Y-%m") + "%"
                row = conn.execute(
                    "SELECT COALESCE(SUM(est_twd), 0.0) AS total FROM ledger_events WHERE ts LIKE ?",
                    (month_prefix,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COALESCE(SUM(est_twd), 0.0) AS total FROM ledger_events"
                ).fetchone()
        return round(float(row["total"] if row else 0.0), 4)

    def compute_budget_snapshot(self) -> dict[str, Any]:
        cfg = load_budget_config(self.gateway_dir)
        active_stage = cfg["active_stage"]
        stage_cfg = cfg["stages"][active_stage]

        if active_stage == STAGE_2:
            active_cap = float(stage_cfg.get("monthly_cap_twd", 300.0))
        else:
            active_cap = float(stage_cfg.get("total_cap_twd", 2400.0))

        per_call_cap = float(stage_cfg.get("per_call_cap_twd", 50.0))
        ledger_spend = self._stage_spend_twd(active_stage)
        external_offset = round(float(cfg.get("external_spend_offset_twd", 0.0)), 2)
        effective_spend = round(ledger_spend + external_offset, 2)
        remaining = round(max(0.0, active_cap - effective_spend), 2)
        ratio = (effective_spend / active_cap) if active_cap > 0 else 1.0
        percent = round(ratio * 100.0, 1)

        http_alert = self.get_active_http_alert()
        if ratio >= 1.0:
            level = "BLOCKED_100"
            blocked = True
            title = "已達 100% 預算硬熔斷 — 已停止所有付費 API 派發"
            message = (
                f"累計有效花費 NT${effective_spend:.2f}（帳本 NT${ledger_spend:.2f} + "
                f"外部校正 NT${external_offset:.2f}）已達上限 NT${active_cap:.2f} ({percent}%)。"
                "已拒絕新付費 API 請求，請轉用免費資源或調整階段。"
            )
        elif ratio >= 0.95:
            level = "CRIT_95"
            blocked = False
            title = "危險水位 (>=95%) — 即將觸發硬熔斷"
            message = (
                f"累計有效花費 NT${effective_spend:.2f} / NT${active_cap:.2f} ({percent}%)，"
                f"僅餘 NT${remaining:.2f}，建議改用免費 Gemini CLI / Antigravity Pro。"
            )
        elif ratio >= 0.80:
            level = "WARN_80"
            blocked = False
            title = "警戒水位 (>=80%) — 請留意抵免額消耗"
            message = (
                f"累計有效花費 NT${effective_spend:.2f} / NT${active_cap:.2f} ({percent}%)，"
                f"剩餘 NT${remaining:.2f}。"
            )
        else:
            level = "OK"
            blocked = False
            title = "預算狀態正常"
            message = (
                f"目前累計有效花費 NT${effective_spend:.2f} / NT${active_cap:.2f} ({percent}%)，"
                f"剩餘 NT${remaining:.2f}。"
            )

        if http_alert is not None and not blocked:
            # HTTP 402/429 warning surfaced prominently without hiding budget ratio
            code = http_alert["code"]
            if code == 402:
                title = f"偵測到 HTTP 402 額度不足告警（{title}）"
            else:
                title = f"偵測到 HTTP 429 速率限制告警（{title}）"
            message = (
                f"最近一次 API 回報 HTTP {code} ({http_alert['model']})，系統已立即煞停不重試／不輪換金鑰。"
                f" {message}"
            )

        stage1_cfg = cfg["stages"][STAGE_1]
        routing_mode = str(cfg.get("routing_mode", ROUTING_RULES))
        routing_labels = {
            ROUTING_OFF: "關閉自動分流（僅於明確指定時派工）",
            ROUTING_RULES: "規則式分流（零 API 成本，關鍵字/型態決策）",
            ROUTING_SMART: "智慧式分流（規則優先，模糊時才呼叫 Gemini Decisions API）",
        }
        return {
            "routing": {
                "mode": routing_mode,
                "mode_label": routing_labels.get(routing_mode, routing_mode),
                "confidence_threshold": float(
                    cfg.get("smart_confidence_threshold", DEFAULT_SMART_CONFIDENCE_THRESHOLD)
                ),
                "decision_model": str(cfg.get("decision_model", DEFAULT_DECISION_MODEL)),
            },
            "alert": {
                "level": level,
                "blocked": blocked,
                "ratio": round(ratio, 4),
                "percent": percent,
                "title": title,
                "message": message,
                "last_http_error": http_alert,
            },
            "budget": {
                "active_stage": active_stage,
                "stage_label": stage_cfg.get("label", active_stage),
                "active_cap_twd": round(active_cap, 2),
                "per_call_cap_twd": round(per_call_cap, 2),
                "ledger_spend_twd": round(ledger_spend, 2),
                "external_spend_offset_twd": external_offset,
                "external_calibrated_at": cfg.get("external_calibrated_at"),
                "external_calibration_note": cfg.get("external_calibration_note", ""),
                "effective_spend_twd": effective_spend,
                "remaining_twd": remaining,
                "usd_to_twd": float(cfg.get("usd_to_twd", 33.0)),
                "credit_pool_twd": float(stage1_cfg.get("credit_pool_twd", 2700.0)),
                "credit_expiry_note": str(
                    stage1_cfg.get("credit_expiry_note", "請於 AI Studio 確認 NT$2.7K 到期日")
                ),
                "stages": cfg["stages"],
            },
        }

    def check_pre_call_budget(
        self,
        *,
        estimated_twd: float,
        client: str,
        role: str,
        tool: str,
        branch: str,
        model: str,
    ) -> dict[str, Any]:
        """Hard circuit-breaker executed BEFORE any paid Google API request is sent."""
        snap = self.compute_budget_snapshot()
        alert = snap["alert"]
        budget = snap["budget"]

        if alert["blocked"] or alert["level"] == "BLOCKED_100":
            self.record_event(
                client=client,
                role=role,
                tool=tool,
                branch=branch,
                model=model,
                est_twd=0.0,
                status="blocked_budget_100",
                note=f"Blocked pre-call: effective NT${budget['effective_spend_twd']:.2f} >= cap NT${budget['active_cap_twd']:.2f}",
            )
            raise BudgetExceededError(
                f"BLOCKED_100: Effective spend NT${budget['effective_spend_twd']:.2f} has reached/exceeded "
                f"active stage '{budget['active_stage']}' cap NT${budget['active_cap_twd']:.2f}. "
                "Paid API call refused. Switch to free resources or adjust stage/calibration."
            )

        if estimated_twd > budget["per_call_cap_twd"]:
            self.record_event(
                client=client,
                role=role,
                tool=tool,
                branch=branch,
                model=model,
                est_twd=0.0,
                status="blocked_per_call_cap",
                note=f"Blocked pre-call: est NT${estimated_twd:.2f} > per-call cap NT${budget['per_call_cap_twd']:.2f}",
            )
            raise BudgetExceededError(
                f"PER_CALL_CAP_EXCEEDED: Estimated cost NT${estimated_twd:.2f} exceeds per-call cap "
                f"NT${budget['per_call_cap_twd']:.2f} for stage '{budget['active_stage']}'."
            )

        projected = budget["effective_spend_twd"] + estimated_twd
        if projected > budget["active_cap_twd"]:
            self.record_event(
                client=client,
                role=role,
                tool=tool,
                branch=branch,
                model=model,
                est_twd=0.0,
                status="blocked_projected_100",
                note=f"Blocked pre-call: projected NT${projected:.2f} > cap NT${budget['active_cap_twd']:.2f}",
            )
            raise BudgetExceededError(
                f"BLOCKED_100: Projected spend NT${projected:.2f} (current NT${budget['effective_spend_twd']:.2f} + "
                f"est NT${estimated_twd:.2f}) exceeds active cap NT${budget['active_cap_twd']:.2f}."
            )

        return snap

    def _query_breakdown(self) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]], list[dict[str, Any]]]:
        with self._connect() as conn:
            by_client = [
                {
                    "client": str(r["client"]),
                    "calls": int(r["calls"]),
                    "spend_twd": round(float(r["spend_twd"]), 2),
                    "input_tokens": int(r["input_tokens"]),
                    "output_tokens": int(r["output_tokens"]),
                }
                for r in conn.execute(
                    """
                    SELECT client, COUNT(*) AS calls,
                           COALESCE(SUM(est_twd), 0.0) AS spend_twd,
                           COALESCE(SUM(input_tokens), 0) AS input_tokens,
                           COALESCE(SUM(output_tokens), 0) AS output_tokens
                    FROM ledger_events
                    GROUP BY client
                    ORDER BY spend_twd DESC, calls DESC
                    """
                ).fetchall()
            ]
            by_role = [
                {
                    "role": str(r["role"]),
                    "calls": int(r["calls"]),
                    "spend_twd": round(float(r["spend_twd"]), 2),
                }
                for r in conn.execute(
                    """
                    SELECT role, COUNT(*) AS calls,
                           COALESCE(SUM(est_twd), 0.0) AS spend_twd
                    FROM ledger_events
                    GROUP BY role
                    ORDER BY spend_twd DESC, calls DESC
                    """
                ).fetchall()
            ]
            by_model = [
                {
                    "model": str(r["model"]),
                    "calls": int(r["calls"]),
                    "spend_twd": round(float(r["spend_twd"]), 2),
                }
                for r in conn.execute(
                    """
                    SELECT model, COUNT(*) AS calls,
                           COALESCE(SUM(est_twd), 0.0) AS spend_twd
                    FROM ledger_events
                    WHERE model != ''
                    GROUP BY model
                    ORDER BY spend_twd DESC, calls DESC
                    """
                ).fetchall()
            ]
            branch_stats = {
                str(r["branch"]): {
                    "call_count": int(r["calls"]),
                    "spend_twd": round(float(r["spend_twd"]), 2),
                }
                for r in conn.execute(
                    """
                    SELECT branch, COUNT(*) AS calls,
                           COALESCE(SUM(est_twd), 0.0) AS spend_twd
                    FROM ledger_events
                    GROUP BY branch
                    """
                ).fetchall()
            }
            recent = [
                {
                    "id": int(r["id"]),
                    "ts": str(r["ts"]),
                    "client": str(r["client"]),
                    "role": str(r["role"]),
                    "tool": str(r["tool"]),
                    "branch": str(r["branch"]),
                    "model": str(r["model"]),
                    "input_tokens": int(r["input_tokens"]),
                    "output_tokens": int(r["output_tokens"]),
                    "est_twd": round(float(r["est_twd"]), 4),
                    "status": str(r["status"]),
                    "output_file": str(r["output_file"]),
                    "note": str(r["note"]),
                }
                for r in conn.execute(
                    """
                    SELECT id, ts, client, role, tool, branch, model,
                           input_tokens, output_tokens, est_twd, status, output_file, note
                    FROM ledger_events
                    ORDER BY id DESC
                    LIMIT 25
                    """
                ).fetchall()
            ]
        return (
            {"by_client": by_client, "by_role": by_role, "by_model": by_model},
            branch_stats,
            recent,
        )

    def build_dashboard_state(
        self,
        *,
        workspace_root: str | Path | None = None,
        gemini_config_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        """Build the canonical Dashboard JSON state shared by MCP App and Standalone Web Dashboard."""
        snap = self.compute_budget_snapshot()
        keys = get_key_status(self.gateway_dir)
        breakdown, branch_stats, recent_calls = self._query_breakdown()
        cli_status = detect_cli_availability()
        inventory = scan_local_inventory(
            workspace_root=workspace_root,
            gemini_config_dir=gemini_config_dir,
        )
        rag_stores_map = load_rag_stores(self.gateway_dir)
        rag_stores_list = [
            {
                "store_name": name,
                "remote_name": str(meta.get("remote_name", "")),
                "display_name": str(meta.get("display_name", name)),
                "file_count": len(meta.get("files", [])),
                "embedding_model": str(meta.get("embedding_model", "models/gemini-embedding-2")),
                "updated_at": str(meta.get("updated_at", "")),
            }
            for name, meta in sorted(rag_stores_map.items())
        ]

        api_ready = "ready" if keys["paid_configured"] else "needs_api_key"
        notebook_status = "enabled" if inventory["gemini_notebook_mcp_enabled"] else "optional_mcp"
        gemini_cli_status = "available" if cli_status["gemini_cli"]["available"] else "not_installed"
        colab_cli_status = "available" if cli_status["colab_cli"]["available"] else "not_installed"

        def _bs(branch_id: str) -> tuple[int, float]:
            st = branch_stats.get(branch_id, {})
            return int(st.get("call_count", 0)), float(st.get("spend_twd", 0.0))

        c_api, s_api = _bs("api_agents")
        c_rag, s_rag = _bs("rag_evidence")
        c_cmp, s_cmp = _bs("local_cloud_compute")
        c_gov, s_gov = _bs("governance_panel")

        branches = [
            {
                "id": "api_agents",
                "name": "API 代理分枝（獨立審查 / 繪圖 / 調研 / 多模態）",
                "billing_pool": "NT$2.7K GCP 抵免額 → 每月 US$10 免費贈額",
                "call_count": c_api,
                "spend_twd": s_api,
                "resources": [
                    {
                        "id": "api_review",
                        "name": "Gemini 4 獨立審查與編程 (Carbon/Neon/Hydrogen)",
                        "tool": "google_api_delegate",
                        "status": api_ready,
                    },
                    {
                        "id": "nano_banana_3",
                        "name": "Nano Banana 3 高精度繪圖 (gemini-nano-banana-3)",
                        "tool": "google_api_image_gen",
                        "status": api_ready,
                    },
                    {
                        "id": "deep_research",
                        "name": "Deep Research 深度調研 (04-2026)",
                        "tool": "google_api_deep_research",
                        "status": api_ready,
                    },
                    {
                        "id": "multimodal",
                        "name": "多模態理解與語音轉錄 (Hydrogen / 3.5-transcribe)",
                        "tool": "google_api_multimodal",
                        "status": api_ready,
                    },
                ],
            },
            {
                "id": "rag_evidence",
                "name": "法規／論文實證查核分枝（File Search RAG + Gemini Notebook）",
                "billing_pool": "File Search 建庫 $0.15/1M + Gemini Notebook 免費 500 本",
                "call_count": c_rag,
                "spend_twd": s_rag,
                "rag_store_count": len(rag_stores_list),
                "resources": [
                    {
                        "id": "file_search_rag",
                        "name": "Gemini File Search 向量知識庫 (gemini-embedding-2)",
                        "tool": "google_rag_store_manage",
                        "status": api_ready,
                    },
                    {
                        "id": "rag_audit",
                        "name": "逐條適法性／論文實證查核（含頁碼引註）",
                        "tool": "google_rag_audit",
                        "status": api_ready,
                    },
                    {
                        "id": "gemini_notebook",
                        "name": "官方 Gemini Notebook Remote MCP（原 NotebookLM）",
                        "tool": "notebooklm_handoff_pack",
                        "status": notebook_status,
                    },
                ],
            },
            {
                "id": "local_cloud_compute",
                "name": "本機與雲端算力分枝（CLI / Colab GPU / Jules / Pro）",
                "billing_pool": "Gemini CLI 獨立免費 / Colab Pro 200 CU / Jules 非同步 PR",
                "call_count": c_cmp,
                "spend_twd": s_cmp,
                "resources": [
                    {
                        "id": "gemini_cli",
                        "name": "官方 Gemini CLI（本機無償獨立額度）",
                        "tool": "gemini_cli_delegate",
                        "status": gemini_cli_status,
                    },
                    {
                        "id": "colab_gpu",
                        "name": "Colab Pro GPU 算力（T4/L4/A100, 200 CU）",
                        "tool": "colab_gpu_dispatch",
                        "status": colab_cli_status,
                    },
                    {
                        "id": "jules_pr",
                        "name": "Jules 非同步 GitHub PR 代理任務單",
                        "tool": "jules_task_brief",
                        "status": "ready",
                    },
                    {
                        "id": "antigravity_pro",
                        "name": "Antigravity Pro 原生額度（主代理 / Swarm）",
                        "tool": "google_route_task",
                        "status": "host_managed",
                    },
                ],
            },
            {
                "id": "governance_panel",
                "name": "帳本、控費與資源盤點分枝",
                "billing_pool": "本機免費（SQLite WAL + Antigravity Sidebar MCP App）",
                "call_count": c_gov,
                "spend_twd": s_gov,
                "resources": [
                    {
                        "id": "tree_router",
                        "name": "14 項 Google AI 資源樹狀決策路由",
                        "tool": "google_route_task",
                        "status": "ready",
                    },
                    {
                        "id": "budget_guard",
                        "name": "三層控費聯防與 80/95/100% 硬熔斷",
                        "tool": "google_dashboard_status",
                        "status": "ready",
                    },
                    {
                        "id": "sidebar_app",
                        "name": "Antigravity Sidebar & 本機儀表板",
                        "tool": "open_resource_dashboard",
                        "status": "ready",
                    },
                ],
            },
        ]

        return {
            "schema_version": SCHEMA_VERSION,
            "generated_at": utc_now_iso(),
            "gateway_dir": str(self.gateway_dir),
            "routing": snap["routing"],
            "alert": snap["alert"],
            "budget": snap["budget"],
            "keys": keys,
            "cli": cli_status,
            "branches": branches,
            "breakdown": breakdown,
            "rag_stores": rag_stores_list,
            "recent_calls": recent_calls,
            "inventory": inventory,
            "links": {
                "ai_studio_usage": "https://aistudio.google.com/usage",
                "ai_studio_apikey": "https://aistudio.google.com/apikey",
                "gcp_billing_budgets": "https://console.cloud.google.com/billing/budgets",
                "gemini_notebook": "https://notebooklm.google.com/",
                "local_dashboard": "http://127.0.0.1:8788/dashboard",
            },
        }
