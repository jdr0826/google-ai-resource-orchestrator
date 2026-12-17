"""Standalone local-only Web Dashboard (Starlette + Uvicorn) strictly bound to 127.0.0.1:8788."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from router_mcp.config_store import (
    PROJECT_ROOT,
    redact_obj,
    switch_budget_stage,
    switch_routing_mode,
    update_external_spend_calibration,
)
from router_mcp.ledger import BudgetLedger

_BLOCKED_PROXY_EXACT = frozenset({"forwarded", "via", "x-real-ip"})
_BLOCKED_PROXY_PREFIXES = ("x-forwarded-", "cf-", "tailscale-")

FALLBACK_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Google AI 資源中心 (Bootstrap Fallback)</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; margin: 24px; background: #0f172a; color: #e2e8f0; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px; max-width: 780px; }
  pre { overflow-x: auto; background: #020617; padding: 12px; border-radius: 8px; }
</style>
</head>
<body>
  <div class="card">
    <h1>Google AI 資源中心</h1>
    <p>ui/dashboard.html 尚未產生，目前顯示最小啟動檢視（可直接讀取 <code>/api/status</code>）。</p>
    <pre id="out">載入中...</pre>
  </div>
  <script>
    fetch('/api/status').then(r => r.json()).then(d => {
      document.getElementById('out').textContent = JSON.stringify(d, null, 2);
    }).catch(err => {
      document.getElementById('out').textContent = String(err);
    });
  </script>
</body>
</html>
"""


def resolve_ui_html_path(override: str | Path | None = None) -> Path:
    if override:
        return Path(override)
    env_path = os.environ.get("GOOGLE_AI_ROUTER_UI_HTML", "").strip()
    if env_path:
        return Path(env_path)
    return PROJECT_ROOT / "ui" / "dashboard.html"


def read_dashboard_html(override: str | Path | None = None) -> str:
    html_path = resolve_ui_html_path(override)
    if html_path.is_file():
        content = html_path.read_text(encoding="utf-8")
        if content.strip():
            return content
    return FALLBACK_DASHBOARD_HTML


def _has_proxy_header(headers: Any) -> bool:
    for raw_key in headers.keys():
        key = str(raw_key).strip().lower()
        if key in _BLOCKED_PROXY_EXACT:
            return True
        if any(key.startswith(prefix) for prefix in _BLOCKED_PROXY_PREFIXES):
            return True
    return False


class LocalOnlyNoProxyMiddleware(BaseHTTPMiddleware):
    """Reject any request carrying reverse-proxy / tunnel headers with HTTP 404."""

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        if _has_proxy_header(request.headers):
            return PlainTextResponse("Not Found", status_code=404)
        return await call_next(request)


def create_dashboard_app(
    *,
    gateway_dir: str | Path | None = None,
    workspace_root: str | Path | None = None,
    gemini_config_dir: str | Path | None = None,
    ui_html_path: str | Path | None = None,
) -> Starlette:
    ledger = BudgetLedger(gateway_dir=gateway_dir)

    async def health(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": "google-ai-router-dashboard"})

    async def dashboard(_request: Request) -> HTMLResponse:
        return HTMLResponse(
            content=read_dashboard_html(ui_html_path),
            status_code=200,
            headers={"Cache-Control": "no-store"},
        )

    async def api_status(_request: Request) -> JSONResponse:
        state = ledger.build_dashboard_state(
            workspace_root=workspace_root,
            gemini_config_dir=gemini_config_dir,
        )
        return JSONResponse(redact_obj(state))

    async def api_calibrate(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "Invalid JSON body."}, status_code=400)
        if not isinstance(body, dict) or "external_spend_twd" not in body:
            return JSONResponse({"error": "Field 'external_spend_twd' is required."}, status_code=400)
        try:
            update_external_spend_calibration(
                external_spend_twd=float(body["external_spend_twd"]),
                note=str(body.get("note", "")),
                gateway_dir=ledger.gateway_dir,
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        state = ledger.build_dashboard_state(
            workspace_root=workspace_root,
            gemini_config_dir=gemini_config_dir,
        )
        return JSONResponse(redact_obj(state))

    async def api_stage(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "Invalid JSON body."}, status_code=400)
        if not isinstance(body, dict) or "stage" not in body:
            return JSONResponse({"error": "Field 'stage' is required."}, status_code=400)
        try:
            switch_budget_stage(str(body["stage"]), gateway_dir=ledger.gateway_dir)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        state = ledger.build_dashboard_state(
            workspace_root=workspace_root,
            gemini_config_dir=gemini_config_dir,
        )
        return JSONResponse(redact_obj(state))

    async def api_routing_mode(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "Invalid JSON body."}, status_code=400)
        if not isinstance(body, dict) or "mode" not in body:
            return JSONResponse({"error": "Field 'mode' is required."}, status_code=400)
        try:
            switch_routing_mode(str(body["mode"]), gateway_dir=ledger.gateway_dir)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        state = ledger.build_dashboard_state(
            workspace_root=workspace_root,
            gemini_config_dir=gemini_config_dir,
        )
        return JSONResponse(redact_obj(state))

    app = Starlette(
        routes=[
            Route("/health", health, methods=["GET"]),
            Route("/dashboard", dashboard, methods=["GET"]),
            Route("/", dashboard, methods=["GET"]),
            Route("/api/status", api_status, methods=["GET"]),
            Route("/api/calibrate", api_calibrate, methods=["POST"]),
            Route("/api/stage", api_stage, methods=["POST"]),
            Route("/api/routing-mode", api_routing_mode, methods=["POST"]),
        ]
    )
    app.add_middleware(LocalOnlyNoProxyMiddleware)
    return app


app = create_dashboard_app()


def main() -> None:
    import uvicorn

    port = int(os.environ.get("GOOGLE_AI_ROUTER_DASHBOARD_PORT", "8788"))
    # Strictly loopback only (127.0.0.1) — never bind 0.0.0.0
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
