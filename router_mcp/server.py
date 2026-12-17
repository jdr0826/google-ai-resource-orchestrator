"""Unified local Tree-Router MCP Server (google-ai-router) with SEP-1865 Antigravity Sidebar MCP App."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

import mcp.types as types
from mcp.server.mcpserver import MCPServer

from router_mcp.config_store import (
    DEFAULT_DECISION_MODEL,
    DEFAULT_SMART_CONFIDENCE_THRESHOLD,
    OFFICIAL_DEEP_RESEARCH_AGENTS,
    OFFICIAL_IMAGE_MODELS,
    OFFICIAL_MULTIMODAL_MODELS,
    OFFICIAL_TEXT_MODELS,
    ROUTING_OFF,
    ROUTING_RULES,
    ROUTING_SMART,
    STAGE_1,
    STAGE_2,
    detect_cli_availability,
    estimate_cost_twd,
    get_api_key,
    get_default_client,
    get_gateway_dir,
    get_workspace_root,
    load_budget_config,
    redact_obj,
    redact_secrets,
    resolve_jailed_path,
    switch_budget_stage,
    switch_routing_mode,
    update_external_spend_calibration,
    utc_now_iso,
    validate_model_id,
)
from router_mcp.dashboard_app import read_dashboard_html
from router_mcp.ledger import BudgetLedger
from router_mcp.rag_engine import (
    extract_http_limit_code,
    extract_usage_tokens,
    manage_rag_store,
    run_rag_audit,
)

APP_RESOURCE_URI = "ui://google-ai-router/dashboard.html"
APP_MIME_TYPE = "text/html;profile=mcp-app"

DASHBOARD_ENTRYPOINT_META: dict[str, Any] = {
    "ui": {"resourceUri": APP_RESOURCE_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Google AI 儀表板"},
            {"type": "global", "title": "Google AI 資源中心"},
        ]
    },
}

APP_ONLY_META: dict[str, Any] = {
    "ui": {"visibility": ["app"]},
}

VALID_THINKING_LEVELS = ("minimal", "medium", "high")
VALID_IMAGE_SIZES = ("1K", "2K", "4K", "8K")
VALID_COLAB_RUNTIMES = ("T4", "L4", "A100", "V2-8", "CPU")

_SLUG_RE = re.compile(r"[^A-Za-z0-9._\-]+")

# Strict compliance guard: forbid using Colab GPU to host LLM proxy/relay/tunnel scripts
_FORBIDDEN_COLAB_PROXY_PATTERNS = (
    re.compile(r"/v1/chat/completions", re.IGNORECASE),
    re.compile(r"\bcloudflared\b|\bngrok\b|\blocaltunnel\b|\bgembridge\b", re.IGNORECASE),
    re.compile(r"\bopenai_proxy\b|\bllm_proxy\b|\bapi_relay\b|\breverse_proxy\b", re.IGNORECASE),
    re.compile(r"uvicorn\.run\s*\(.*0\.0\.0\.0", re.IGNORECASE),
    re.compile(r"vllm\.entrypoints\.openai\.api_server", re.IGNORECASE),
    re.compile(r"ollama\s+serve", re.IGNORECASE),
)

ALL_14_RESOURCES_CATALOG: list[dict[str, str]] = [
    {"id": "1", "name": "Antigravity Pro 主代理與 /swarm", "branch": "local_cloud_compute", "pool": "Google AI Pro 訂閱池 (勿填 BYOK)"},
    {"id": "2", "name": "Gemini 4 Carbon (高難度審查/安全/證明)", "branch": "api_agents", "pool": "NT$2.7K GCP Credits → 每月 US$10"},
    {"id": "3", "name": "Gemini 4 Neon (獨立審查/編程預設)", "branch": "api_agents", "pool": "NT$2.7K GCP Credits → 每月 US$10"},
    {"id": "4", "name": "Gemini 4 Hydrogen (均衡代理/多模態)", "branch": "api_agents", "pool": "NT$2.7K GCP Credits → 每月 US$10"},
    {"id": "5", "name": "Gemini 3.5 Flash-Lite (極速低價批量)", "branch": "api_agents", "pool": "NT$2.7K GCP Credits → 每月 US$10"},
    {"id": "6", "name": "Nano Banana 3 / 2.1 (高精度繪圖與圖層)", "branch": "api_agents", "pool": "Paid Tier (NT$2.7K Credits)"},
    {"id": "7", "name": "Deep Research / Max (04-2026 背景調研)", "branch": "api_agents", "pool": "Paid Tier (NT$2.7K Credits)"},
    {"id": "8", "name": "Gemini 3.5 Transcribe (高速語音轉錄)", "branch": "api_agents", "pool": "NT$2.7K GCP Credits → 每月 US$10"},
    {"id": "9", "name": "File Search Managed RAG (gemini-embedding-2)", "branch": "rag_evidence", "pool": "建庫 $0.15/1M + 儲存免費"},
    {"id": "10", "name": "官方 Gemini Notebook Remote MCP (原 NotebookLM)", "branch": "rag_evidence", "pool": "個人 Preview 免費 500 本配額"},
    {"id": "11", "name": "官方 Gemini CLI (本機無償獨立額度)", "branch": "local_cloud_compute", "pool": "Gemini CLI 獨立免費額度"},
    {"id": "12", "name": "Google Colab Pro GPU (T4/L4/A100)", "branch": "local_cloud_compute", "pool": "Colab Pro 200 CU (限正規計算)"},
    {"id": "13", "name": "Google Jules (非同步 GitHub PR 代理)", "branch": "local_cloud_compute", "pool": "Jules 獨立免費額度"},
    {"id": "14", "name": "三層跨工具控費帳本與 Sidebar MCP App", "branch": "governance_panel", "pool": "本機 SQLite WAL ($0)"},
]


def _default_genai_client(
    api_key: str,
    *,
    api_version: str | None = None,
    timeout_ms: int | None = None,
) -> Any:
    from google import genai

    http_options: dict[str, Any] = {}
    if api_version:
        http_options["api_version"] = api_version
    if timeout_ms:
        http_options["timeout"] = timeout_ms
    if http_options:
        return genai.Client(api_key=api_key, http_options=http_options)
    return genai.Client(api_key=api_key)


def _extract_interaction_text(interaction: Any) -> str:
    txt = getattr(interaction, "output_text", None)
    if isinstance(txt, str) and txt.strip():
        return txt
    if isinstance(interaction, dict):
        if isinstance(interaction.get("output_text"), str):
            return interaction["output_text"]
    steps = getattr(interaction, "steps", None) or (
        interaction.get("steps") if isinstance(interaction, dict) else []
    ) or []
    parts: list[str] = []
    for st in steps:
        stype = st.get("type") if isinstance(st, dict) else getattr(st, "type", "")
        if stype == "model_output":
            content = st.get("content") if isinstance(st, dict) else getattr(st, "content", [])
            for item in content or []:
                t = item.get("text") if isinstance(item, dict) else getattr(item, "text", None)
                if isinstance(t, str):
                    parts.append(t)
    return "\n".join(parts).strip()


def _extract_interaction_image_bytes(interaction: Any) -> tuple[bytes | None, str]:
    out_img = getattr(interaction, "output_image", None)
    if out_img is None and isinstance(interaction, dict):
        out_img = interaction.get("output_image")
    if out_img is not None:
        data = out_img.get("data") if isinstance(out_img, dict) else getattr(out_img, "data", None)
        mime = out_img.get("mime_type") if isinstance(out_img, dict) else getattr(out_img, "mime_type", "image/png")
        if isinstance(data, (bytes, bytearray)):
            return bytes(data), str(mime or "image/png")
        if isinstance(data, str) and data:
            return base64.b64decode(data), str(mime or "image/png")

    steps = getattr(interaction, "steps", None) or (
        interaction.get("steps") if isinstance(interaction, dict) else []
    ) or []
    for st in steps:
        content = st.get("content") if isinstance(st, dict) else getattr(st, "content", [])
        for item in content or []:
            itype = item.get("type") if isinstance(item, dict) else getattr(item, "type", "")
            if itype == "image":
                data = item.get("data") if isinstance(item, dict) else getattr(item, "data", None)
                mime = item.get("mime_type") if isinstance(item, dict) else getattr(item, "mime_type", "image/png")
                if isinstance(data, (bytes, bytearray)):
                    return bytes(data), str(mime or "image/png")
                if isinstance(data, str) and data:
                    return base64.b64decode(data), str(mime or "image/png")
    return None, "image/png"


def _format_dashboard_summary(state: dict[str, Any]) -> str:
    alert = state["alert"]
    budget = state["budget"]
    inv = state["inventory"]
    keys = state["keys"]
    return (
        f"Google AI 資源中心狀態 [{alert['level']}]\n"
        f"- 預算階段：{budget['stage_label']}\n"
        f"- 有效花費：NT${budget['effective_spend_twd']:.2f} / NT${budget['active_cap_twd']:.2f} "
        f"({alert['percent']}%)，剩餘 NT${budget['remaining_twd']:.2f}\n"
        f"  (本機帳本 NT${budget['ledger_spend_twd']:.2f} + AI Studio 外部校正 NT${budget['external_spend_offset_twd']:.2f})\n"
        f"- API 金鑰：Paid={'已設定 (' + keys['paid_source'] + ')' if keys['paid_configured'] else '尚未設定'}\n"
        f"- 本機盤點：Skills {inv['total_skills_count']} | Plugins {inv['plugins_count']} | MCP {inv['mcp_servers_count']}\n"
        f"- 獨立 Web 儀表板：{state['links']['local_dashboard']}"
    )


class RouterService:
    """Testable service core backing all MCP tools and App-only dashboard endpoints."""

    def __init__(
        self,
        *,
        gateway_dir: str | Path | None = None,
        workspace_root: str | Path | None = None,
        gemini_config_dir: str | Path | None = None,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.gateway_dir = get_gateway_dir(gateway_dir)
        self.workspace_root = get_workspace_root(workspace_root)
        self.gemini_config_dir = gemini_config_dir
        self.client_factory = client_factory
        self.ledger = BudgetLedger(gateway_dir=self.gateway_dir)

    def _make_client(
        self,
        *,
        api_version: str | None = None,
        timeout_ms: int | None = None,
    ) -> tuple[Any | None, str | None]:
        api_key, _src = get_api_key("paid", self.gateway_dir)
        if not api_key and self.client_factory is None:
            return None, (
                "GEMINI_API_KEY_PAID is not configured. "
                "Run scripts/setup_api_keys.ps1 to save your Paid API key into "
                "C:\\Users\\USER\\.local-agent-gateway\\api_keys.env (never paste into chat or Antigravity BYOK)."
            )
        factory = self.client_factory or _default_genai_client
        return factory(api_key or "injected-mock-key", api_version=api_version, timeout_ms=timeout_ms), None

    def get_dashboard_state(self) -> dict[str, Any]:
        return redact_obj(
            self.ledger.build_dashboard_state(
                workspace_root=self.workspace_root,
                gemini_config_dir=self.gemini_config_dir,
            )
        )

    def calibrate_spend(self, external_spend_twd: float, note: str = "") -> dict[str, Any]:
        update_external_spend_calibration(
            external_spend_twd=external_spend_twd,
            note=note,
            gateway_dir=self.gateway_dir,
        )
        return self.get_dashboard_state()

    def switch_stage(self, stage: str) -> dict[str, Any]:
        switch_budget_stage(stage, gateway_dir=self.gateway_dir)
        return self.get_dashboard_state()

    def set_routing_mode(self, mode: str) -> dict[str, Any]:
        switch_routing_mode(mode, gateway_dir=self.gateway_dir)
        return self.get_dashboard_state()

    def _build_route_recommendation(
        self,
        category: str,
        *,
        lower: str,
        api_blocked: bool,
        budget_sensitive: bool,
        alert: dict[str, Any],
        cli_status: dict[str, Any],
    ) -> dict[str, Any]:
        if category == "gpu":
            return {
                "recommended_branch": "local_cloud_compute",
                "recommended_tool": "colab_gpu_dispatch",
                "recommended_model": "Colab Pro GPU (T4/L4/A100)",
                "billing_pool": "Colab Pro 200 CU（不扣 API 抵免額）",
                "estimated_cost_tier": "zero_api_cost",
                "rationale": "需要 GPU/CUDA 計算，導向官方 Colab Pro GPU 算力（嚴禁部署 LLM 代理轉發腳本）。",
                "fallback_options": ["本地 CPU/GPU 執行", "Antigravity Pro 撰寫計算腳本"],
            }
        if category == "jules":
            return {
                "recommended_branch": "local_cloud_compute",
                "recommended_tool": "jules_task_brief",
                "recommended_model": "Google Jules",
                "billing_pool": "Jules 獨立免費額度（不扣 API 抵免額）",
                "estimated_cost_tier": "zero_api_cost",
                "rationale": "適合交給 Google Jules 在背景非同步執行 GitHub PR 任務。",
                "fallback_options": ["Antigravity /swarm 主代理直接實作"],
            }
        if category == "image":
            if api_blocked:
                return {
                    "recommended_branch": "governance_panel",
                    "recommended_tool": "open_resource_dashboard",
                    "recommended_model": "BLOCKED_100",
                    "billing_pool": "已觸發 100% 預算硬熔斷",
                    "estimated_cost_tier": "blocked",
                    "rationale": "Nano Banana 3 需使用 Paid API，但目前預算已達 100% 硬熔斷；請先開啟儀表板檢視階段設定。",
                    "fallback_options": ["改用手寫 SVG/Mermaid 圖表（Antigravity Pro 免費）"],
                }
            model = "gemini-nano-banana-2.1" if (budget_sensitive and alert["level"] in ("WARN_80", "CRIT_95")) else "gemini-nano-banana-3"
            return {
                "recommended_branch": "api_agents",
                "recommended_tool": "google_api_image_gen",
                "recommended_model": model,
                "billing_pool": "NT$2.7K GCP Credits → 每月 US$10 免費贈額",
                "estimated_cost_tier": "paid_api_low_medium",
                "rationale": "圖像/海報/透明圖層生成導向官方 Nano Banana 3（省略 max_output_tokens，thinking_level 限 minimal/medium/high）。",
                "fallback_options": ["gemini-nano-banana-2.1（更省額度）", "SVG 程式碼繪製"],
            }
        if category == "rag":
            if api_blocked:
                return {
                    "recommended_branch": "rag_evidence",
                    "recommended_tool": "notebooklm_handoff_pack",
                    "recommended_model": "Gemini Notebook Remote MCP (https://notebook.googleapis.com/mcp)",
                    "billing_pool": "個人 Preview 免費 500 本配額（零 API 花費）",
                    "estimated_cost_tier": "zero_api_cost",
                    "rationale": "目前 Paid API 已達 100% 熔斷，改用免費軌道 A（官方 Gemini Notebook Remote MCP + 打包交接包）進行零花費實證閱讀。",
                    "fallback_options": ["本機 pubmed-database / literature-search-openalex / citation-checker"],
                }
            model = "gemini-4-carbon" if not budget_sensitive else "gemini-4-neon"
            return {
                "recommended_branch": "rag_evidence",
                "recommended_tool": "google_rag_audit",
                "recommended_model": model,
                "billing_pool": "雙軌：File Search ($0.15/1M 首次建庫+儲存免費) ＋ 官方 Gemini Notebook MCP (免費 500 本)",
                "estimated_cost_tier": "paid_api_low",
                "rationale": "法規／論文審查須句句有原文與頁碼依據，導向 File Search RAG 逐條稽核（可同步用 notebooklm_handoff_pack 匯入常設閱讀室，論文另配 pubmed/openalex/citation-checker）。",
                "fallback_options": ["google_rag_store_manage 先建庫", "notebooklm_handoff_pack 軌道 A"],
            }
        if category == "deep_research":
            if api_blocked:
                return {
                    "recommended_branch": "local_cloud_compute",
                    "recommended_tool": "gemini_cli_delegate",
                    "recommended_model": "Official Gemini CLI",
                    "billing_pool": "Gemini CLI 獨立免費池",
                    "estimated_cost_tier": "zero_api_cost",
                    "rationale": "Paid API 已達 100% 硬熔斷，改以 Antigravity Pro + 官方 Gemini CLI 搭配搜尋工具完成調研。",
                    "fallback_options": ["Antigravity Pro search_web + scientific-literature"],
                }
            agent = "deep-research-preview-04-2026" if budget_sensitive else "deep-research-max-preview-04-2026"
            return {
                "recommended_branch": "api_agents",
                "recommended_tool": "google_api_deep_research",
                "recommended_model": agent,
                "billing_pool": "NT$2.7K GCP Credits → 每月 US$10 免費贈額",
                "estimated_cost_tier": "paid_api_medium",
                "rationale": "深度多來源調研導向官方 Deep Research 背景代理（v1beta, background=True）。",
                "fallback_options": ["Antigravity Pro 搭配 search_web"],
            }
        if category == "multimodal":
            if api_blocked:
                return {
                    "recommended_branch": "rag_evidence",
                    "recommended_tool": "notebooklm_handoff_pack",
                    "recommended_model": "Gemini Notebook Remote MCP",
                    "billing_pool": "免費 500 本配額",
                    "estimated_cost_tier": "zero_api_cost",
                    "rationale": "Paid API 已達 100% 熔斷，改打包交付官方 Gemini Notebook 研讀。",
                    "fallback_options": ["本機工具前處理文字後交 Antigravity Pro"],
                }
            is_audio = any(k in lower for k in ("語音", "逐字稿", "音檔", "mp3", "wav", "transcribe"))
            model = "gemini-3.5-transcribe" if is_audio else "gemini-4-hydrogen"
            return {
                "recommended_branch": "api_agents",
                "recommended_tool": "google_api_multimodal",
                "recommended_model": model,
                "billing_pool": "NT$2.7K GCP Credits → 每月 US$10 免費贈額",
                "estimated_cost_tier": "paid_api_low",
                "rationale": "音訊轉錄／影音／PDF 掃描理解導向多模態 API。",
                "fallback_options": ["google_rag_store_manage + google_rag_audit"],
            }
        if category == "cli":
            return {
                "recommended_branch": "local_cloud_compute",
                "recommended_tool": "gemini_cli_delegate",
                "recommended_model": "Official Gemini CLI",
                "billing_pool": "Gemini CLI 獨立免費額度（零 API 扣款）",
                "estimated_cost_tier": "zero_api_cost",
                "rationale": "優先消耗本機官方 Gemini CLI 獨立免費池，完整保留 Antigravity Pro 與 NT$2.7K 抵免額。",
                "fallback_options": ["Antigravity Pro 原生主代理"],
            }
        if category == "review":
            if api_blocked:
                return {
                    "recommended_branch": "local_cloud_compute",
                    "recommended_tool": "gemini_cli_delegate",
                    "recommended_model": "Official Gemini CLI",
                    "billing_pool": "Gemini CLI 獨立免費池",
                    "estimated_cost_tier": "zero_api_cost",
                    "rationale": "Paid API 已達 100% 熔斷，改派官方 Gemini CLI 執行獨立第二意見審查。",
                    "fallback_options": ["Antigravity /swarm 獨立 verifier worker"],
                }
            hard = any(k in lower for k in ("安全", "資安", "證明", "architecture", "security", "carbon", "最嚴格"))
            model = "gemini-4-carbon" if (hard and not budget_sensitive) else "gemini-4-neon"
            return {
                "recommended_branch": "api_agents",
                "recommended_tool": "google_api_delegate",
                "recommended_model": model,
                "billing_pool": "NT$2.7K GCP Credits → 每月 US$10 免費贈額",
                "estimated_cost_tier": "paid_api_low",
                "rationale": "跨模型獨立審查由 google_api_delegate 執行並直接寫回本機工作區。",
                "fallback_options": ["gemini-4-hydrogen（更省額度）", "gemini_cli_delegate（免費）"],
            }
        return {
            "recommended_branch": "local_cloud_compute",
            "recommended_tool": "antigravity_native_pro",
            "recommended_model": "Antigravity Pro 原生模型池（主代理 / /swarm）",
            "billing_pool": "Google AI Pro 訂閱池（零 API 扣款；切勿於 App 填入 BYOK）",
            "estimated_cost_tier": "zero_api_cost",
            "rationale": "一般開發、檔案讀寫與互動編程優先使用 Antigravity Pro 原生額度；需要獨立二審、繪圖、深研或 File Search RAG 再呼叫對應付費工具。",
            "fallback_options": [
                "gemini_cli_delegate（免費 CLI 獨立池）",
                "google_api_delegate(model='gemini-4-hydrogen' 或 'gemini-3.5-flash-lite')",
            ],
        }

    def _smart_classify_route(
        self,
        desc: str,
        *,
        decision_model: str,
        threshold: float,
        usd_to_twd: float,
    ) -> dict[str, Any]:
        """Classify an ambiguous task using Gemini Decisions API (v1beta, 0 output tokens)."""
        validated_model = validate_model_id(decision_model)
        est_input_tokens = max(120, len(desc) // 3 + 180)
        pre_est_twd = estimate_cost_twd(validated_model, est_input_tokens, 0, usd_to_twd)
        self.ledger.check_pre_call_budget(
            estimated_twd=pre_est_twd,
            client=get_default_client(),
            role="router_smart",
            tool="google_route_task",
            branch="governance_panel",
            model=validated_model,
        )
        client, err = self._make_client(api_version="v1beta")
        if err or client is None:
            raise RuntimeError(err or "API client unavailable")
        try:
            result = client.decisions.create(
                model=validated_model,
                input=desc,
                questions={
                    "route": {
                        "type": "choice",
                        "instructions": "Select the best Google AI resource route for this developer task.",
                        "criteria": {
                            "antigravity_native": "Ordinary coding, file edits, quick Q&A, or local project tasks.",
                            "review": "Independent second-opinion code review, security audit, or architecture critique.",
                            "image": "Image, diagram, poster, icon, or SVG asset generation/editing.",
                            "rag": "Legal/regulatory compliance audit, academic paper citation verification, or document grounding.",
                            "deep_research": "Comprehensive multi-source market, literature, or industry research report.",
                            "multimodal": "Audio transcription, video analysis, or scanned PDF understanding.",
                            "gpu": "Heavy Python ML training, CUDA/PyTorch/TensorFlow GPU computation.",
                            "jules": "Asynchronous GitHub PR creation, test backfilling, or issue fixing.",
                            "cli": "Lightweight local shell/code query best offloaded to free Gemini CLI.",
                        },
                    }
                },
            )
        except Exception as exc:
            http_code = extract_http_limit_code(exc)
            if http_code in (402, 429):
                self.ledger.record_http_limit_alert(
                    code=http_code,
                    model=validated_model,
                    tool="google_route_task",
                    message=str(exc),
                )
            self.ledger.record_event(
                client=get_default_client(),
                role="router_smart",
                tool="google_route_task",
                branch="governance_panel",
                model=validated_model,
                est_twd=0.0,
                status="error",
                note=f"Smart classifier error: {redact_secrets(str(exc))[:140]}",
            )
            raise

        usage = getattr(result, "usage", None)
        in_tok = int(getattr(usage, "total_input_tokens", 0) or est_input_tokens)
        est_twd = estimate_cost_twd(validated_model, in_tok, 0, usd_to_twd)
        answers = getattr(result, "answers", {}) or {}
        ans = answers.get("route")
        choice = str(getattr(ans, "choice", "antigravity_native") or "antigravity_native")
        confidence = float(getattr(ans, "confidence", 0.0) or 0.0)
        self.ledger.record_event(
            client=get_default_client(),
            role="router_smart",
            tool="google_route_task",
            branch="governance_panel",
            model=validated_model,
            input_tokens=in_tok,
            output_tokens=0,
            est_twd=est_twd,
            status="ok",
            note=f"Decisions API -> {choice} (conf={confidence:.2f})",
        )
        return {
            "choice": choice,
            "confidence": round(confidence, 4),
            "threshold": threshold,
            "model": validated_model,
            "input_tokens": in_tok,
            "est_twd": est_twd,
        }

    def route_task(
        self,
        task_description: str,
        task_type: str = "auto",
        budget_sensitive: bool = True,
        needs_citations: bool = False,
        needs_image: bool = False,
        needs_gpu: bool = False,
    ) -> dict[str, Any]:
        """Three-stage decision router (off / rules / smart) across all 14 Google AI resources."""
        desc = (task_description or "").strip()
        lower = desc.lower()
        ttype = (task_type or "auto").strip().lower()
        snap = self.ledger.compute_budget_snapshot()
        alert = snap["alert"]
        budget = snap["budget"]
        routing_cfg = snap["routing"]
        routing_mode = routing_cfg["mode"]
        cli_status = detect_cli_availability()
        api_blocked = bool(alert["blocked"])

        if routing_mode == ROUTING_OFF:
            self.ledger.record_event(
                client=get_default_client(),
                role="router",
                tool="google_route_task",
                branch="governance_panel",
                model="manual_only",
                est_twd=0.0,
                status="ok",
                note="Routing mode is OFF; manual selection only.",
            )
            return redact_obj(
                {
                    "ok": True,
                    "routing_mode": ROUTING_OFF,
                    "routing_method": "off",
                    "ask_user": False,
                    "task_type": ttype,
                    "budget_sensitive": budget_sensitive,
                    "recommended_branch": "manual_only",
                    "recommended_tool": "manual_only",
                    "recommended_model": "由使用者手動指定",
                    "billing_pool": "未自動分流（$0）",
                    "estimated_cost_tier": "zero_api_cost",
                    "rationale": "智慧分流目前為「關閉（off）」模式，僅於您明確指定工具或模型時才派工。",
                    "fallback_options": ["於儀表板切換為「規則（rules）」或「智慧（smart）」"],
                    "budget_alert": alert,
                    "active_stage": budget["active_stage"],
                    "remaining_twd": budget["remaining_twd"],
                    "resources_catalog_count": len(ALL_14_RESOURCES_CATALOG),
                    "all_14_resources_catalog": ALL_14_RESOURCES_CATALOG,
                }
            )

        # Stage 2: Fast $0 rule-based classification
        is_image = needs_image or ttype in ("image", "diagram", "design") or any(
            k in lower for k in ("繪圖", "生成圖", "海報", "icon", "logo", "diagram", "render", "nano banana", "svg")
        )
        is_gpu = needs_gpu or ttype in ("gpu", "ml", "train", "colab") or any(
            k in lower for k in ("gpu", "cuda", "pytorch", "tensorflow", "colab", "微調", "訓練模型")
        )
        is_legal_rag = needs_citations or ttype in ("rag", "legal", "audit", "citation", "paper_review") or any(
            k in lower
            for k in (
                "法規",
                "適法性",
                "條文",
                "逐條",
                "合約審查",
                "論文審查",
                "citation",
                "頁碼",
                "notebooklm",
                "file search",
                "rag",
            )
        )
        is_research = ttype in ("deep_research", "research") or any(
            k in lower for k in ("deep research", "深度調研", "文獻綜述", "產業研究", "市場調研")
        )
        is_multimodal = ttype in ("multimodal", "audio", "video", "transcribe") or any(
            k in lower for k in ("語音轉錄", "逐字稿", "音檔", "影片", "mp3", "wav", "mp4", "transcribe", "pdf 掃描")
        )
        is_jules = ttype in ("jules", "async_pr", "github_pr") or any(
            k in lower for k in ("jules", "github pr", "非同步 pr", "背景修 issue")
        )
        is_review = ttype in ("review", "code_review", "security_audit") or any(
            k in lower for k in ("獨立審查", "code review", "紅隊", "安全稽核", "第二意見", "review")
        )
        is_cli_draft = ttype in ("cli", "local_free") or any(
            k in lower for k in ("gemini cli", "免費額度", "零花費")
        )

        matched_category: str | None = None
        if is_gpu:
            matched_category = "gpu"
        elif is_jules:
            matched_category = "jules"
        elif is_image:
            matched_category = "image"
        elif is_legal_rag:
            matched_category = "rag"
        elif is_research:
            matched_category = "deep_research"
        elif is_multimodal:
            matched_category = "multimodal"
        elif is_cli_draft or (api_blocked and cli_status["gemini_cli"]["available"]):
            matched_category = "cli"
        elif is_review:
            matched_category = "review"

        routing_method = "rules"
        ask_user = False
        smart_meta: dict[str, Any] | None = None

        if matched_category is None and routing_mode == ROUTING_SMART and ttype == "auto" and desc:
            threshold = float(routing_cfg.get("confidence_threshold", DEFAULT_SMART_CONFIDENCE_THRESHOLD))
            decision_model = str(routing_cfg.get("decision_model", DEFAULT_DECISION_MODEL))
            try:
                smart_meta = self._smart_classify_route(
                    desc,
                    decision_model=decision_model,
                    threshold=threshold,
                    usd_to_twd=float(budget.get("usd_to_twd", 33.0)),
                )
                routing_method = "smart_decisions_api"
                if smart_meta["confidence"] < threshold:
                    ask_user = True
                    rec = {
                        "recommended_branch": "governance_panel",
                        "recommended_tool": "ask_user",
                        "recommended_model": "需人工確認",
                        "billing_pool": "未自動派工",
                        "estimated_cost_tier": "zero_api_cost",
                        "rationale": (
                            f"智慧分流（{decision_model}）信心度 {smart_meta['confidence']:.0%} 低於門檻 {threshold:.0%}，"
                            "為避免誤派付費工具，請直接向使用者確認欲採用的執行路徑。"
                        ),
                        "fallback_options": [
                            "antigravity_native_pro（留在本機主對話）",
                            "google_api_delegate（獨立審查）",
                            "google_rag_audit（法規/論文實證）",
                        ],
                    }
                else:
                    matched_category = smart_meta["choice"]
                    rec = self._build_route_recommendation(
                        matched_category,
                        lower=lower,
                        api_blocked=api_blocked,
                        budget_sensitive=budget_sensitive,
                        alert=alert,
                        cli_status=cli_status,
                    )
            except Exception as exc:
                routing_method = "smart_fallback_ask_user"
                ask_user = True
                rec = {
                    "recommended_branch": "governance_panel",
                    "recommended_tool": "ask_user",
                    "recommended_model": "需人工確認",
                    "billing_pool": "智慧分流未執行（$0）",
                    "estimated_cost_tier": "zero_api_cost",
                    "rationale": f"智慧分流無法自動判定（{redact_secrets(str(exc))[:100]}），請向使用者確認執行方式或切回規則式。",
                    "fallback_options": ["antigravity_native_pro", "切換為 rules 模式"],
                }
        else:
            rec = self._build_route_recommendation(
                matched_category or "antigravity_native",
                lower=lower,
                api_blocked=api_blocked,
                budget_sensitive=budget_sensitive,
                alert=alert,
                cli_status=cli_status,
            )

        if routing_method == "rules":
            self.ledger.record_event(
                client=get_default_client(),
                role="router",
                tool="google_route_task",
                branch="governance_panel",
                model=rec["recommended_model"],
                est_twd=0.0,
                status="ok",
                note=f"Routed ({routing_method}:{ttype}) -> {rec['recommended_tool']}",
            )

        return redact_obj(
            {
                "ok": True,
                "routing_mode": routing_mode,
                "routing_method": routing_method,
                "ask_user": ask_user,
                "smart_decision": smart_meta,
                "task_type": ttype,
                "budget_sensitive": budget_sensitive,
                **rec,
                "budget_alert": alert,
                "active_stage": budget["active_stage"],
                "remaining_twd": budget["remaining_twd"],
                "compliance_reminder": (
                    "切勿將 API Key 填入 Antigravity Desktop App BYOK（會覆蓋 Pro 免費額度）；"
                    "嚴禁繞過 402/429 或用 Colab 架設轉發代理。"
                ),
                "resources_catalog_count": len(ALL_14_RESOURCES_CATALOG),
                "all_14_resources_catalog": ALL_14_RESOURCES_CATALOG,
            }
        )

    def api_delegate(
        self,
        prompt: str,
        model: str = "gemini-4-neon",
        input_files: list[str] | None = None,
        output_file: str | None = None,
        previous_interaction_id: str | None = None,
        client: str | None = None,
        role: str = "assistant",
        system_instruction: str | None = None,
    ) -> dict[str, Any]:
        validated_model = validate_model_id(model, allowed=OFFICIAL_TEXT_MODELS)
        caller = client or get_default_client()

        file_blocks: list[str] = []
        for raw_f in input_files or []:
            jp = resolve_jailed_path(raw_f, workspace_root=self.workspace_root, must_exist=True)
            content = jp.read_text(encoding="utf-8", errors="replace")[:60_000]
            file_blocks.append(f"### File: {jp}\n```\n{content}\n```")

        jailed_out: Path | None = None
        if output_file:
            jailed_out = resolve_jailed_path(output_file, workspace_root=self.workspace_root, for_write=True)

        full_input = prompt.strip()
        if file_blocks:
            full_input = full_input + "\n\n" + "\n\n".join(file_blocks)

        cfg = load_budget_config(self.gateway_dir)
        usd_to_twd = float(cfg.get("usd_to_twd", 33.0))
        est_in = max(500, int(len(full_input) / 3))
        est_out = 2000
        pre_est = estimate_cost_twd(validated_model, est_in, est_out, usd_to_twd)
        self.ledger.check_pre_call_budget(
            estimated_twd=pre_est,
            client=caller,
            role=role,
            tool="google_api_delegate",
            branch="api_agents",
            model=validated_model,
        )

        genai_client, err = self._make_client()
        if err:
            return {"ok": False, "error": err}

        kwargs: dict[str, Any] = {"model": validated_model, "input": full_input}
        if previous_interaction_id:
            kwargs["previous_interaction_id"] = previous_interaction_id
        if system_instruction:
            kwargs["system_instruction"] = system_instruction

        try:
            interaction = genai_client.interactions.create(**kwargs)
        except Exception as exc:
            code = extract_http_limit_code(exc)
            if code in (402, 429):
                alert = self.ledger.record_http_limit_alert(
                    code=code,
                    model=validated_model,
                    tool="google_api_delegate",
                    message=str(exc),
                    client=caller,
                    role=role,
                    branch="api_agents",
                )
                return redact_obj(
                    {"ok": False, "error": f"HTTP {code} immediate halt (no retry / no key rotation).", "http_alert": alert}
                )
            raise

        text = redact_secrets(_extract_interaction_text(interaction))
        in_tok, out_tok = extract_usage_tokens(interaction)
        if in_tok == 0 and out_tok == 0:
            in_tok = est_in
            out_tok = max(100, int(len(text) / 3))
        actual_twd = estimate_cost_twd(validated_model, in_tok, out_tok, usd_to_twd)

        written_path = ""
        if jailed_out is not None:
            jailed_out.write_text(text + "\n", encoding="utf-8")
            written_path = str(jailed_out)

        interaction_id = str(getattr(interaction, "id", "") or (interaction.get("id", "") if isinstance(interaction, dict) else ""))
        self.ledger.record_event(
            client=caller,
            role=role,
            tool="google_api_delegate",
            branch="api_agents",
            model=validated_model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            est_twd=actual_twd,
            status="ok",
            output_file=written_path,
            note=f"interaction_id={interaction_id}" if interaction_id else "",
        )
        return redact_obj(
            {
                "ok": True,
                "model": validated_model,
                "interaction_id": interaction_id,
                "output_text": text,
                "output_file": written_path,
                "usage": {"input_tokens": in_tok, "output_tokens": out_tok, "est_twd": actual_twd},
            }
        )

    def api_image_gen(
        self,
        prompt: str,
        output_file: str,
        model: str = "gemini-nano-banana-3",
        aspect_ratio: str = "16:9",
        image_size: str = "1K",
        thinking_level: str = "medium",
        reference_images: list[str] | None = None,
        client: str | None = None,
        role: str = "designer",
    ) -> dict[str, Any]:
        validated_model = validate_model_id(model, allowed=OFFICIAL_IMAGE_MODELS)
        tlevel = (thinking_level or "medium").strip().lower()
        if tlevel not in VALID_THINKING_LEVELS:
            raise ValueError(
                f"Invalid thinking_level '{tlevel}' for Nano Banana. Allowed: {', '.join(VALID_THINKING_LEVELS)}."
            )
        img_size = (image_size or "1K").strip().upper()
        if img_size not in VALID_IMAGE_SIZES:
            raise ValueError(f"Invalid image_size '{img_size}'. Allowed: {', '.join(VALID_IMAGE_SIZES)}.")
        if validated_model == "gemini-nano-banana-2.1" and img_size == "8K":
            raise ValueError("8K image_size is only supported on gemini-nano-banana-3.")

        jailed_out = resolve_jailed_path(output_file, workspace_root=self.workspace_root, for_write=True)
        ref_blocks: list[dict[str, Any]] = []
        for raw_ref in reference_images or []:
            jp = resolve_jailed_path(raw_ref, workspace_root=self.workspace_root, must_exist=True)
            mime, _ = mimetypes.guess_type(str(jp))
            ref_blocks.append(
                {
                    "type": "image",
                    "mime_type": mime or "image/png",
                    "data": base64.b64encode(jp.read_bytes()).decode("ascii"),
                }
            )

        caller = client or get_default_client()
        cfg = load_budget_config(self.gateway_dir)
        usd_to_twd = float(cfg.get("usd_to_twd", 33.0))
        est_in = max(400, int(len(prompt) / 3) + len(ref_blocks) * 1000)
        pre_est = estimate_cost_twd(validated_model, est_in, 1200, usd_to_twd, image_size=img_size)
        self.ledger.check_pre_call_budget(
            estimated_twd=pre_est,
            client=caller,
            role=role,
            tool="google_api_image_gen",
            branch="api_agents",
            model=validated_model,
        )

        is_png = jailed_out.suffix.lower() == ".png"
        needs_v1beta = validated_model == "gemini-nano-banana-3" and (img_size == "8K" or is_png)
        timeout_ms = 300_000 if img_size in ("4K", "8K") else 120_000

        genai_client, err = self._make_client(
            api_version="v1beta" if needs_v1beta else None,
            timeout_ms=timeout_ms,
        )
        if err:
            return {"ok": False, "error": err}

        input_payload: Any = (
            [*ref_blocks, {"type": "text", "text": prompt.strip()}] if ref_blocks else prompt.strip()
        )
        response_format: dict[str, Any] = {
            "type": "image",
            "aspect_ratio": aspect_ratio,
            "image_size": img_size,
        }
        if needs_v1beta and is_png:
            response_format["mime_type"] = "image/png"

        # Strictly OMIT max_output_tokens (unsupported on Nano Banana models)
        gen_cfg: dict[str, Any] = {"thinking_level": tlevel}

        try:
            interaction = genai_client.interactions.create(
                model=validated_model,
                input=input_payload,
                response_modalities=["text", "image"],
                generation_config=gen_cfg,
                response_format=response_format,
            )
        except Exception as exc:
            code = extract_http_limit_code(exc)
            if code in (402, 429):
                alert = self.ledger.record_http_limit_alert(
                    code=code,
                    model=validated_model,
                    tool="google_api_image_gen",
                    message=str(exc),
                    client=caller,
                    role=role,
                    branch="api_agents",
                )
                return redact_obj(
                    {"ok": False, "error": f"HTTP {code} immediate halt (no retry / no key rotation).", "http_alert": alert}
                )
            raise

        img_bytes, mime_type = _extract_interaction_image_bytes(interaction)
        if not img_bytes:
            return {"ok": False, "error": "Model response did not contain image bytes."}

        jailed_out.write_bytes(img_bytes)
        in_tok, out_tok = extract_usage_tokens(interaction)
        if in_tok == 0:
            in_tok = est_in
        actual_twd = estimate_cost_twd(validated_model, in_tok, out_tok, usd_to_twd, image_size=img_size)
        self.ledger.record_event(
            client=caller,
            role=role,
            tool="google_api_image_gen",
            branch="api_agents",
            model=validated_model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            est_twd=actual_twd,
            status="ok",
            output_file=str(jailed_out),
            note=f"size={img_size}, aspect={aspect_ratio}, thinking={tlevel}",
        )
        return redact_obj(
            {
                "ok": True,
                "model": validated_model,
                "output_file": str(jailed_out),
                "bytes_written": len(img_bytes),
                "mime_type": mime_type,
                "caption": redact_secrets(_extract_interaction_text(interaction)),
                "usage": {"input_tokens": in_tok, "output_tokens": out_tok, "est_twd": actual_twd},
            }
        )

    def api_deep_research(
        self,
        prompt: str = "",
        output_file: str | None = None,
        exhaustive: bool = False,
        interaction_id: str | None = None,
        wait_seconds: int = 0,
        client: str | None = None,
        role: str = "researcher",
    ) -> dict[str, Any]:
        agent = (
            "deep-research-max-preview-04-2026"
            if exhaustive
            else "deep-research-preview-04-2026"
        )
        validate_model_id(agent, allowed=OFFICIAL_DEEP_RESEARCH_AGENTS)
        caller = client or get_default_client()

        jailed_out: Path | None = None
        if output_file:
            jailed_out = resolve_jailed_path(output_file, workspace_root=self.workspace_root, for_write=True)

        cfg = load_budget_config(self.gateway_dir)
        usd_to_twd = float(cfg.get("usd_to_twd", 33.0))

        # Budget guard when launching a new research job
        if not interaction_id:
            if not prompt or not prompt.strip():
                raise ValueError("prompt is required when starting a new Deep Research job.")
            pre_est = estimate_cost_twd(agent, 4000, 8000, usd_to_twd, is_deep_research=True)
            self.ledger.check_pre_call_budget(
                estimated_twd=pre_est,
                client=caller,
                role=role,
                tool="google_api_deep_research",
                branch="api_agents",
                model=agent,
            )

        genai_client, err = self._make_client(api_version="v1beta")
        if err:
            return {"ok": False, "error": err}

        try:
            if interaction_id:
                interaction = genai_client.interactions.get(interaction_id)
            else:
                interaction = genai_client.interactions.create(
                    agent=agent,
                    input=prompt.strip(),
                    background=True,
                )

            iid = str(getattr(interaction, "id", "") or (interaction.get("id", "") if isinstance(interaction, dict) else ""))
            status = str(getattr(interaction, "status", "in_progress") or (interaction.get("status", "in_progress") if isinstance(interaction, dict) else "in_progress"))

            deadline = time.monotonic() + max(0, min(int(wait_seconds or 0), 60))
            while status not in ("completed", "failed", "cancelled") and time.monotonic() < deadline and iid:
                time.sleep(min(2.0, max(0.2, deadline - time.monotonic())))
                interaction = genai_client.interactions.get(iid)
                status = str(getattr(interaction, "status", status) or (interaction.get("status", status) if isinstance(interaction, dict) else status))
        except Exception as exc:
            code = extract_http_limit_code(exc)
            if code in (402, 429):
                alert = self.ledger.record_http_limit_alert(
                    code=code,
                    model=agent,
                    tool="google_api_deep_research",
                    message=str(exc),
                    client=caller,
                    role=role,
                    branch="api_agents",
                )
                return redact_obj(
                    {"ok": False, "error": f"HTTP {code} immediate halt (no retry / no key rotation).", "http_alert": alert}
                )
            raise

        report_text = redact_secrets(_extract_interaction_text(interaction))
        written_path = ""
        if status == "completed" and jailed_out is not None and report_text:
            jailed_out.write_text(report_text + "\n", encoding="utf-8")
            written_path = str(jailed_out)

        in_tok, out_tok = extract_usage_tokens(interaction)
        est_twd = (
            estimate_cost_twd(agent, in_tok, out_tok, usd_to_twd, is_deep_research=(not interaction_id))
            if (not interaction_id or status == "completed")
            else 0.0
        )
        self.ledger.record_event(
            client=caller,
            role=role,
            tool="google_api_deep_research",
            branch="api_agents",
            model=agent,
            input_tokens=in_tok,
            output_tokens=out_tok,
            est_twd=est_twd,
            status=status,
            output_file=written_path,
            note=f"interaction_id={iid}",
        )
        return redact_obj(
            {
                "ok": status != "failed",
                "agent": agent,
                "interaction_id": iid,
                "status": status,
                "output_text": report_text,
                "output_file": written_path,
                "usage": {"input_tokens": in_tok, "output_tokens": out_tok, "est_twd": est_twd},
            }
        )

    def api_multimodal(
        self,
        prompt: str,
        media_path_or_url: str,
        model: str = "gemini-4-hydrogen",
        output_file: str | None = None,
        client: str | None = None,
        role: str = "analyst",
    ) -> dict[str, Any]:
        validated_model = validate_model_id(model, allowed=OFFICIAL_MULTIMODAL_MODELS)
        caller = client or get_default_client()

        jailed_out: Path | None = None
        if output_file:
            jailed_out = resolve_jailed_path(output_file, workspace_root=self.workspace_root, for_write=True)

        target = (media_path_or_url or "").strip()
        if not target:
            raise ValueError("media_path_or_url is required.")
        is_url = target.lower().startswith(("http://", "https://"))

        media_block: dict[str, Any]
        est_in = max(1000, int(len(prompt) / 3) + 2000)
        if is_url:
            media_block = {"type": "document", "uri": target}
        else:
            jp = resolve_jailed_path(target, workspace_root=self.workspace_root, must_exist=True)
            mime, _ = mimetypes.guess_type(str(jp))
            mime = mime or "application/octet-stream"
            btype = "document"
            if mime.startswith("image/"):
                btype = "image"
            elif mime.startswith("audio/"):
                btype = "audio"
            elif mime.startswith("video/"):
                btype = "video"
            raw_bytes = jp.read_bytes()
            est_in = max(1000, int(len(raw_bytes) / 500) + int(len(prompt) / 3))
            media_block = {
                "type": btype,
                "mime_type": mime,
                "data": base64.b64encode(raw_bytes).decode("ascii"),
            }

        cfg = load_budget_config(self.gateway_dir)
        usd_to_twd = float(cfg.get("usd_to_twd", 33.0))
        pre_est = estimate_cost_twd(validated_model, est_in, 2000, usd_to_twd)
        self.ledger.check_pre_call_budget(
            estimated_twd=pre_est,
            client=caller,
            role=role,
            tool="google_api_multimodal",
            branch="api_agents",
            model=validated_model,
        )

        genai_client, err = self._make_client()
        if err:
            return {"ok": False, "error": err}

        try:
            interaction = genai_client.interactions.create(
                model=validated_model,
                input=[media_block, {"type": "text", "text": prompt.strip()}],
            )
        except Exception as exc:
            code = extract_http_limit_code(exc)
            if code in (402, 429):
                alert = self.ledger.record_http_limit_alert(
                    code=code,
                    model=validated_model,
                    tool="google_api_multimodal",
                    message=str(exc),
                    client=caller,
                    role=role,
                    branch="api_agents",
                )
                return redact_obj(
                    {"ok": False, "error": f"HTTP {code} immediate halt (no retry / no key rotation).", "http_alert": alert}
                )
            raise

        text = redact_secrets(_extract_interaction_text(interaction))
        in_tok, out_tok = extract_usage_tokens(interaction)
        if in_tok == 0 and out_tok == 0:
            in_tok, out_tok = est_in, max(200, int(len(text) / 3))
        actual_twd = estimate_cost_twd(validated_model, in_tok, out_tok, usd_to_twd)

        written_path = ""
        if jailed_out is not None:
            jailed_out.write_text(text + "\n", encoding="utf-8")
            written_path = str(jailed_out)

        self.ledger.record_event(
            client=caller,
            role=role,
            tool="google_api_multimodal",
            branch="api_agents",
            model=validated_model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            est_twd=actual_twd,
            status="ok",
            output_file=written_path,
            note=f"media={redact_secrets(target)[:120]}",
        )
        return redact_obj(
            {
                "ok": True,
                "model": validated_model,
                "output_text": text,
                "output_file": written_path,
                "usage": {"input_tokens": in_tok, "output_tokens": out_tok, "est_twd": actual_twd},
            }
        )

    def gemini_cli_delegate(self, prompt: str, cwd: str | None = None) -> dict[str, Any]:
        jailed_cwd = resolve_jailed_path(
            cwd or str(self.workspace_root),
            workspace_root=self.workspace_root,
            must_exist=True,
        )
        if not jailed_cwd.is_dir():
            raise ValueError(f"cwd must be a directory inside workspace: '{jailed_cwd}'.")

        cli_info = detect_cli_availability()["gemini_cli"]
        if not cli_info["available"]:
            return {
                "ok": False,
                "error": "Official `gemini` CLI not found on PATH. Install via `npm install -g @google/gemini-cli`.",
            }

        cmd_path = cli_info["path"]
        if cmd_path.lower().endswith(".ps1"):
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", cmd_path, "-p", prompt]
        else:
            cmd = [cmd_path, "-p", prompt]

        proc = subprocess.run(
            cmd,
            cwd=str(jailed_cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            shell=False,
        )
        out = redact_secrets((proc.stdout or "").strip())
        err = redact_secrets((proc.stderr or "").strip())
        self.ledger.record_event(
            client=get_default_client(),
            role="cli_worker",
            tool="gemini_cli_delegate",
            branch="local_cloud_compute",
            model="official-gemini-cli",
            est_twd=0.0,
            status="ok" if proc.returncode == 0 else f"exit_{proc.returncode}",
            note=f"cwd={jailed_cwd}",
        )
        return redact_obj(
            {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": out,
                "stderr": err,
                "cwd": str(jailed_cwd),
            }
        )

    def colab_gpu_dispatch(
        self,
        action: str = "status",
        script_path: str | None = None,
        runtime_type: str = "T4",
    ) -> dict[str, Any]:
        act = (action or "status").strip().lower()
        rt = (runtime_type or "T4").strip().upper()
        if rt not in VALID_COLAB_RUNTIMES:
            raise ValueError(f"Invalid runtime_type '{rt}'. Allowed: {', '.join(VALID_COLAB_RUNTIMES)}.")

        # Compliance inspection for ANY script_path BEFORE checking CLI availability
        jailed_script: Path | None = None
        if script_path:
            jailed_script = resolve_jailed_path(
                script_path, workspace_root=self.workspace_root, must_exist=True
            )
            script_text = jailed_script.read_text(encoding="utf-8", errors="replace")
            for pat in _FORBIDDEN_COLAB_PROXY_PATTERNS:
                if pat.search(script_text):
                    self.ledger.record_event(
                        client=get_default_client(),
                        role="compliance_guard",
                        tool="colab_gpu_dispatch",
                        branch="local_cloud_compute",
                        model=f"colab-{rt}",
                        est_twd=0.0,
                        status="blocked_compliance_proxy",
                        note=f"Refused forbidden proxy/tunnel script: {jailed_script.name}",
                    )
                    raise ValueError(
                        "COMPLIANCE_REFUSED: Colab Pro GPU cannot be used to host LLM API proxies, "
                        "reverse tunnels (cloudflared/ngrok/gembridge), or OpenAI-compatible relay servers. "
                        "Only genuine ML/GPU compute workloads are permitted."
                    )

        cli_info = detect_cli_availability()["colab_cli"]
        if act == "status" or not cli_info["available"]:
            return redact_obj(
                {
                    "ok": True if act == "status" else False,
                    "action": act,
                    "colab_cli_available": cli_info["available"],
                    "colab_cli_path": cli_info["path"],
                    "runtime_type": rt,
                    "script_verified_compliant": jailed_script is not None,
                    "guidance": (
                        "Official `google-colab-cli` / `colab` is not installed on PATH. "
                        "Install the official Google Colab CLI or launch a notebook on https://colab.research.google.com "
                        "using your Colab Pro (200 CU) quota for genuine GPU/ML compute."
                        if not cli_info["available"]
                        else f"Official Colab CLI ready at {cli_info['path']} (runtime={rt})."
                    ),
                }
            )

        if act == "run" and jailed_script is None:
            raise ValueError("script_path is required for action='run'.")

        self.ledger.record_event(
            client=get_default_client(),
            role="gpu_worker",
            tool="colab_gpu_dispatch",
            branch="local_cloud_compute",
            model=f"colab-{rt}",
            est_twd=0.0,
            status="ready_dispatch",
            note=f"action={act}, script={jailed_script.name if jailed_script else ''}",
        )
        return redact_obj(
            {
                "ok": True,
                "action": act,
                "colab_cli_available": True,
                "colab_cli_path": cli_info["path"],
                "runtime_type": rt,
                "script_path": str(jailed_script) if jailed_script else "",
                "command_preview": [cli_info["path"], "run", "--runtime", rt, str(jailed_script)]
                if jailed_script
                else [cli_info["path"], "status"],
            }
        )

    def notebooklm_handoff_pack(
        self,
        source_paths: list[str],
        bundle_name: str,
        focus_goal: str = "",
    ) -> dict[str, Any]:
        if not source_paths:
            raise ValueError("source_paths must contain at least one workspace file.")
        slug = _SLUG_RE.sub("-", (bundle_name or "").strip()).strip("-.")
        if not slug:
            raise ValueError("bundle_name must contain alphanumeric characters.")

        bundle_dir = resolve_jailed_path(
            Path("_handoff_packs") / slug,
            workspace_root=self.workspace_root,
            for_write=True,
        )
        bundle_dir.mkdir(parents=True, exist_ok=True)

        copied: list[str] = []
        for raw_src in source_paths:
            jp = resolve_jailed_path(raw_src, workspace_root=self.workspace_root, must_exist=True)
            if jp.is_dir():
                raise ValueError(f"Expected file path, got directory: '{jp}'.")
            dest = bundle_dir / jp.name
            shutil.copy2(jp, dest)
            copied.append(str(dest))

        manifest_path = bundle_dir / "HANDOFF_MANIFEST.md"
        manifest = (
            f"# Gemini Notebook (NotebookLM) 官方交接包：{slug}\n\n"
            f"- 建立時間 (UTC)：`{utc_now_iso()}`\n"
            f"- 目標聚焦：{redact_secrets(focus_goal) or '（未指定）'}\n"
            f"- 收錄檔案（{len(copied)} 件）：\n"
            + "\n".join(f"  - `{Path(p).name}`" for p in copied)
            + "\n\n## 官方合規接入方式（軌道 A — 零封號風險、個人 Preview 免費 500 本配額）\n\n"
            "1. **官方遠端 MCP 端點**：`https://notebook.googleapis.com/mcp`（標準 Google OAuth 授權；"
            "**嚴禁**任何抽取瀏覽器 Cookie 的非官方套件）。\n"
            "2. 可執行專案腳本 `scripts/enable_gemini_notebook_mcp.ps1` 一鍵啟用，或將下列設定加入 "
            "`C:\\Users\\USER\\.gemini\\config\\mcp_config.json`：\n"
            "```json\n"
            '{\n  "mcpServers": {\n    "gemini-notebook": {\n      "url": "https://notebook.googleapis.com/mcp"\n    }\n  }\n}\n'
            "```\n"
            "3. 若需由 Swarm 全自動逐條產出含頁碼引註之 Markdown 審查報告，請同步搭配本機工具 "
            "`google_rag_store_manage` + `google_rag_audit`（軌道 B：Gemini API File Search）。\n"
        )
        manifest_path.write_text(manifest, encoding="utf-8")

        self.ledger.record_event(
            client=get_default_client(),
            role="librarian",
            tool="notebooklm_handoff_pack",
            branch="rag_evidence",
            model="gemini-notebook-mcp",
            est_twd=0.0,
            status="ok",
            output_file=str(manifest_path),
            note=f"Packed {len(copied)} file(s) into {slug}",
        )
        return redact_obj(
            {
                "ok": True,
                "bundle_name": slug,
                "bundle_dir": str(bundle_dir),
                "manifest_file": str(manifest_path),
                "copied_files": copied,
                "official_remote_mcp_url": "https://notebook.googleapis.com/mcp",
            }
        )

    def jules_task_brief(
        self,
        repo_path: str,
        task_title: str,
        acceptance_criteria: list[str] | str,
        output_file: str | None = None,
    ) -> dict[str, Any]:
        jailed_repo = resolve_jailed_path(repo_path, workspace_root=self.workspace_root, must_exist=True)
        title = redact_secrets((task_title or "").strip())
        if not title:
            raise ValueError("task_title cannot be empty.")

        criteria_list = (
            [redact_secrets(c.strip()) for c in acceptance_criteria if str(c).strip()]
            if isinstance(acceptance_criteria, list)
            else [redact_secrets(str(acceptance_criteria).strip())]
        )

        slug = _SLUG_RE.sub("-", title.lower()).strip("-.")[:48] or "task"
        target_out = output_file or str(Path("_handoff_packs") / f"jules_{slug}.md")
        jailed_out = resolve_jailed_path(target_out, workspace_root=self.workspace_root, for_write=True)

        brief_md = (
            f"# Jules Asynchronous GitHub PR Brief: {title}\n\n"
            f"- **Generated (UTC)**: `{utc_now_iso()}`\n"
            f"- **Local Repository**: `{jailed_repo}`\n"
            f"- **Execution Channel**: Google Jules (Async GitHub PR Agent — 獨立免費配額)\n\n"
            "## Acceptance Criteria\n"
            + "\n".join(f"- [ ] {item}" for item in criteria_list)
            + "\n\n## Guardrails\n"
            "- Keep changes strictly scoped to the acceptance criteria above.\n"
            "- Never commit secrets (`*.env`, `api_keys.env`, `AIza...`, private keys) or generated `.venv`/`node_modules`.\n"
            "- Run unit tests and attach pass output in the PR summary.\n"
        )
        jailed_out.write_text(brief_md, encoding="utf-8")

        self.ledger.record_event(
            client=get_default_client(),
            role="planner",
            tool="jules_task_brief",
            branch="local_cloud_compute",
            model="google-jules",
            est_twd=0.0,
            status="ok",
            output_file=str(jailed_out),
            note=f"Jules brief: {title[:80]}",
        )
        return redact_obj(
            {
                "ok": True,
                "task_title": title,
                "repo_path": str(jailed_repo),
                "output_file": str(jailed_out),
                "brief_markdown": brief_md,
            }
        )


def create_mcp_server(
    service: RouterService | None = None,
    *,
    ui_html_path: str | Path | None = None,
) -> MCPServer:
    """Create and wire the unified google-ai-router MCPServer (SEP-1865 + Antigravity UI)."""
    svc = service or RouterService()
    mcp = MCPServer("google-ai-router")

    @mcp.resource(
        APP_RESOURCE_URI,
        name="Google AI Resource Center Dashboard",
        title="Google AI 資源中心儀表板",
        description="Interactive Antigravity MCP App dashboard for Google AI budget, 14 resources, and local Skills/MCP inventory.",
        mime_type=APP_MIME_TYPE,
        meta={"ui": {"prefersBorder": False}},
    )
    def dashboard_html_resource() -> str:
        return read_dashboard_html(ui_html_path)

    def _dashboard_call_result(state: dict[str, Any]) -> types.CallToolResult:
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=_format_dashboard_summary(state))],
            structured_content=state,
        )

    @mcp.tool(
        name="open_resource_dashboard",
        title="Google AI 資源中心",
        description="Open the interactive Google AI Resource Center dashboard in Antigravity Sidebar or Aux Pane.",
        meta=DASHBOARD_ENTRYPOINT_META,
        structured_output=False,
    )
    def open_resource_dashboard(section: str | None = None) -> types.CallToolResult:
        state = svc.get_dashboard_state()
        if section:
            state["requested_section"] = redact_secrets(section)
        return _dashboard_call_result(state)

    @mcp.tool(
        name="app_get_dashboard_state",
        title="Get Dashboard State (App-only)",
        description="App-only tool returning the latest Google AI Resource Center dashboard JSON state.",
        meta=APP_ONLY_META,
        structured_output=False,
    )
    def app_get_dashboard_state() -> types.CallToolResult:
        return _dashboard_call_result(svc.get_dashboard_state())

    @mcp.tool(
        name="app_calibrate_spend",
        title="Calibrate External Spend (App-only)",
        description="App-only tool updating external_spend_offset_twd from AI Studio official billing total.",
        meta=APP_ONLY_META,
        structured_output=False,
    )
    def app_calibrate_spend(external_spend_twd: float, note: str = "") -> types.CallToolResult:
        return _dashboard_call_result(svc.calibrate_spend(external_spend_twd, note))

    @mcp.tool(
        name="app_switch_budget_stage",
        title="Switch Budget Stage (App-only)",
        description="App-only tool switching between stage1_credits_burn_down (NT$2,400) and stage2_monthly_free_grant (NT$300/mo).",
        meta=APP_ONLY_META,
        structured_output=False,
    )
    def app_switch_budget_stage(stage: str) -> types.CallToolResult:
        return _dashboard_call_result(svc.switch_stage(stage))

    @mcp.tool(
        name="app_set_routing_mode",
        title="Set Routing Mode (App-only)",
        description="App-only tool switching google_route_task mode between off, rules (default $0), and smart (Gemini Decisions API).",
        meta=APP_ONLY_META,
        structured_output=False,
    )
    def app_set_routing_mode(mode: str) -> types.CallToolResult:
        return _dashboard_call_result(svc.set_routing_mode(mode))

    @mcp.tool(
        name="google_route_task",
        title="Tree-Route Google AI Task",
        description="Decision tree router selecting the optimal resource/model across all 14 Google AI resources with live budget awareness.",
    )
    def google_route_task(
        task_description: str,
        task_type: str = "auto",
        budget_sensitive: bool = True,
        needs_citations: bool = False,
        needs_image: bool = False,
        needs_gpu: bool = False,
    ) -> dict[str, Any]:
        return svc.route_task(
            task_description=task_description,
            task_type=task_type,
            budget_sensitive=budget_sensitive,
            needs_citations=needs_citations,
            needs_image=needs_image,
            needs_gpu=needs_gpu,
        )

    @mcp.tool(
        name="google_dashboard_status",
        title="Google AI Dashboard Status",
        description="Return current 3-layer budget status, 80%/95%/100% alert state, spend breakdown, and local Skills/MCP inventory.",
    )
    def google_dashboard_status() -> dict[str, Any]:
        return svc.get_dashboard_state()

    @mcp.tool(
        name="google_api_delegate",
        title="Delegate to Official Gemini 4 API",
        description="Delegate independent review, coding, or reasoning to official Gemini 4 / 3.5-flash-lite Interactions API under hard budget guard.",
    )
    def google_api_delegate(
        prompt: str,
        model: str = "gemini-4-neon",
        input_files: list[str] | None = None,
        output_file: str | None = None,
        previous_interaction_id: str | None = None,
        client: str = "antigravity",
        role: str = "assistant",
        system_instruction: str | None = None,
    ) -> dict[str, Any]:
        return svc.api_delegate(
            prompt=prompt,
            model=model,
            input_files=input_files,
            output_file=output_file,
            previous_interaction_id=previous_interaction_id,
            client=client,
            role=role,
            system_instruction=system_instruction,
        )

    @mcp.tool(
        name="google_api_image_gen",
        title="Generate Image with Nano Banana 3",
        description="Generate or edit high-precision images using official gemini-nano-banana-3 or gemini-nano-banana-2.1 and save inside workspace.",
    )
    def google_api_image_gen(
        prompt: str,
        output_file: str,
        model: str = "gemini-nano-banana-3",
        aspect_ratio: str = "16:9",
        image_size: str = "1K",
        thinking_level: str = "medium",
        reference_images: list[str] | None = None,
        client: str = "antigravity",
        role: str = "designer",
    ) -> dict[str, Any]:
        return svc.api_image_gen(
            prompt=prompt,
            output_file=output_file,
            model=model,
            aspect_ratio=aspect_ratio,
            image_size=image_size,
            thinking_level=thinking_level,
            reference_images=reference_images,
            client=client,
            role=role,
        )

    @mcp.tool(
        name="google_api_deep_research",
        title="Run Official Deep Research Agent",
        description="Launch or poll official deep-research-preview-04-2026 / deep-research-max-preview-04-2026 background research (v1beta).",
    )
    def google_api_deep_research(
        prompt: str = "",
        output_file: str | None = None,
        exhaustive: bool = False,
        interaction_id: str | None = None,
        wait_seconds: int = 0,
        client: str = "antigravity",
        role: str = "researcher",
    ) -> dict[str, Any]:
        return svc.api_deep_research(
            prompt=prompt,
            output_file=output_file,
            exhaustive=exhaustive,
            interaction_id=interaction_id,
            wait_seconds=wait_seconds,
            client=client,
            role=role,
        )

    @mcp.tool(
        name="google_api_multimodal",
        title="Multimodal Understanding & Transcription",
        description="Analyze images/audio/video/PDF or transcribe speech using official gemini-4-hydrogen or gemini-3.5-transcribe.",
    )
    def google_api_multimodal(
        prompt: str,
        media_path_or_url: str,
        model: str = "gemini-4-hydrogen",
        output_file: str | None = None,
        client: str = "antigravity",
        role: str = "analyst",
    ) -> dict[str, Any]:
        return svc.api_multimodal(
            prompt=prompt,
            media_path_or_url=media_path_or_url,
            model=model,
            output_file=output_file,
            client=client,
            role=role,
        )

    @mcp.tool(
        name="google_rag_store_manage",
        title="Manage Gemini File Search RAG Store",
        description="Create, list, upload workspace documents to, or delete official Gemini File Search stores (models/gemini-embedding-2).",
    )
    def google_rag_store_manage(
        action: str,
        store_name: str = "",
        files: list[str] | None = None,
        display_name: str | None = None,
    ) -> dict[str, Any]:
        return manage_rag_store(
            action=action,
            store_name=store_name,
            files=files,
            display_name=display_name,
            gateway_dir=svc.gateway_dir,
            workspace_root=svc.workspace_root,
            client_factory=svc.client_factory,
        )

    @mcp.tool(
        name="google_rag_audit",
        title="Legal & Academic RAG Citation Audit",
        description="Run strict evidence-backed legal/regulatory/paper audit against a File Search store, extracting verbatim quotes & grounding citations.",
    )
    def google_rag_audit(
        store_name: str,
        query: str,
        target_file: str | None = None,
        rubric: str | None = None,
        model: str = "gemini-4-neon",
        output_file: str | None = None,
        client: str = "antigravity",
        role: str = "legal_auditor",
    ) -> dict[str, Any]:
        return run_rag_audit(
            store_name=store_name,
            query=query,
            target_file=target_file,
            rubric=rubric,
            model=model,
            output_file=output_file,
            client=client,
            role=role,
            gateway_dir=svc.gateway_dir,
            workspace_root=svc.workspace_root,
            client_factory=svc.client_factory,
        )

    @mcp.tool(
        name="gemini_cli_delegate",
        title="Delegate to Official Gemini CLI",
        description="Run an unmodified official local `gemini` CLI prompt inside the workspace PathJail using Gemini CLI's free quota.",
    )
    def gemini_cli_delegate(prompt: str, cwd: str = r"d:\AgyPlace") -> dict[str, Any]:
        return svc.gemini_cli_delegate(prompt=prompt, cwd=cwd)

    @mcp.tool(
        name="colab_gpu_dispatch",
        title="Dispatch Colab Pro GPU Compute",
        description="Check or dispatch genuine ML/GPU compute workloads via official google-colab-cli (strictly refuses LLM proxy/tunnel scripts).",
    )
    def colab_gpu_dispatch(
        action: str = "status",
        script_path: str | None = None,
        runtime_type: str = "T4",
    ) -> dict[str, Any]:
        return svc.colab_gpu_dispatch(action=action, script_path=script_path, runtime_type=runtime_type)

    @mcp.tool(
        name="notebooklm_handoff_pack",
        title="Create Gemini Notebook Handoff Pack",
        description="Package workspace files into d:\\AgyPlace\\_handoff_packs\\<bundle_name>\\ with official Gemini Notebook Remote MCP (https://notebook.googleapis.com/mcp) instructions.",
    )
    def notebooklm_handoff_pack(
        source_paths: list[str],
        bundle_name: str,
        focus_goal: str = "",
    ) -> dict[str, Any]:
        return svc.notebooklm_handoff_pack(
            source_paths=source_paths,
            bundle_name=bundle_name,
            focus_goal=focus_goal,
        )

    @mcp.tool(
        name="jules_task_brief",
        title="Generate Google Jules PR Brief",
        description="Generate a structured asynchronous GitHub PR task brief for Google Jules inside the workspace.",
    )
    def jules_task_brief(
        repo_path: str,
        task_title: str,
        acceptance_criteria: list[str] | str,
        output_file: str | None = None,
    ) -> dict[str, Any]:
        return svc.jules_task_brief(
            repo_path=repo_path,
            task_title=task_title,
            acceptance_criteria=acceptance_criteria,
            output_file=output_file,
        )

    return mcp


mcp_server = create_mcp_server()


def main() -> None:
    mcp_server.run(transport="stdio")


if __name__ == "__main__":
    main()
