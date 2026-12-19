"""Comprehensive offline test suite for google-ai-router MCP Server, budget guard, RAG engine, and local dashboard."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.testclient import TestClient

from router_mcp.config_store import (
    OFFICIAL_EMBEDDING_MODEL,
    STAGE_1,
    STAGE_2,
    DeprecatedModelError,
    PathJailError,
    get_key_status,
    load_budget_config,
    redact_secrets,
    resolve_jailed_path,
    scan_local_inventory,
    validate_model_id,
)
from router_mcp.dashboard_app import create_dashboard_app
from router_mcp.ledger import BudgetExceededError, BudgetLedger
from router_mcp.rag_engine import extract_grounding_citations, manage_rag_store, run_rag_audit
from router_mcp.server import (
    APP_MIME_TYPE,
    APP_RESOURCE_URI,
    RouterService,
    create_mcp_server,
)


class FakeAPIError(RuntimeError):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = status_code


class FakeGenAIClient:
    """Deterministic offline fake for google.genai.Client."""

    def __init__(self, *, fail_code: int | None = None, fail_secret_msg: str = "") -> None:
        self.fail_code = fail_code
        self.fail_secret_msg = fail_secret_msg
        self.calls: list[dict[str, Any]] = []
        self.file_search_stores = SimpleNamespace(
            create=self._fss_create,
            upload_to_file_search_store=self._fss_upload,
            delete=self._fss_delete,
        )
        self.interactions = SimpleNamespace(
            create=self._interactions_create,
            get=self._interactions_get,
        )
        self.operations = SimpleNamespace(get=lambda op: SimpleNamespace(done=True))

    def _maybe_fail(self, op_name: str) -> None:
        if self.fail_code is not None:
            msg = self.fail_secret_msg or f"Simulated HTTP {self.fail_code} during {op_name}"
            raise FakeAPIError(self.fail_code, msg)

    def _fss_create(self, *, config: dict[str, Any] | None = None) -> Any:
        self.calls.append({"op": "fss.create", "config": config})
        self._maybe_fail("fss.create")
        dn = (config or {}).get("display_name", "store")
        return SimpleNamespace(name=f"fileSearchStores/{dn}-remote-001")

    def _fss_upload(self, *, file_search_store_name: str, file: str, config: dict[str, Any] | None = None) -> Any:
        self.calls.append({"op": "fss.upload", "store": file_search_store_name, "file": file, "config": config})
        self._maybe_fail("fss.upload")
        return SimpleNamespace(done=True)

    def _fss_delete(self, *, name: str) -> Any:
        self.calls.append({"op": "fss.delete", "name": name})
        self._maybe_fail("fss.delete")
        return SimpleNamespace(deleted=True)

    def _interactions_create(self, **kwargs: Any) -> Any:
        self.calls.append({"op": "interactions.create", "kwargs": kwargs})
        self._maybe_fail("interactions.create")
        model = kwargs.get("model", "")
        agent = kwargs.get("agent", "")

        if agent.startswith("deep-research-"):
            return SimpleNamespace(
                id="dr-job-001",
                status="in_progress",
                output_text="",
                usage=SimpleNamespace(total_input_tokens=1000, total_output_tokens=200),
            )

        if model.startswith("gemini-nano-banana"):
            # 1x1 valid PNG bytes
            png_1x1 = base64.b64encode(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
            ).decode("ascii")
            return SimpleNamespace(
                id="img-001",
                output_text="Generated crisp diagram.",
                output_image=SimpleNamespace(data=png_1x1, mime_type="image/png"),
                usage=SimpleNamespace(total_input_tokens=500, total_output_tokens=100),
            )

        tools = kwargs.get("tools") or []
        if any(isinstance(t, dict) and t.get("type") == "file_search" for t in tools):
            return SimpleNamespace(
                id="rag-audit-001",
                output_text="## 適法性查核報告\n- 第 14 條：符合規定。",
                steps=[
                    {
                        "type": "file_search_result",
                        "results": [
                            {
                                "title": "Environmental_Impact_Act_2026.pdf",
                                "uri": "fileSearchStores/env_law_2026/docs/1",
                                "page": "12",
                                "text": "第十四條：開發行為未經環境影響評估審查通過前，目的事業主管機關不得為開發行為之許可。",
                            }
                        ],
                    }
                ],
                candidates=[
                    {
                        "grounding_metadata": {
                            "grounding_chunks": [
                                {
                                    "retrieved_context": {
                                        "title": "Environmental_Impact_Act_2026.pdf",
                                        "uri": "fileSearchStores/env_law_2026/docs/1",
                                        "page_number": "12",
                                        "text": "第十四條：開發行為未經環境影響評估審查通過前，目的事業主管機關不得為開發行為之許可。",
                                    }
                                }
                            ]
                        }
                    }
                ],
                usage=SimpleNamespace(total_input_tokens=1800, total_output_tokens=450),
            )

        return SimpleNamespace(
            id="inter-001",
            output_text="Independent review complete: no critical flaws found.",
            usage=SimpleNamespace(total_input_tokens=1200, total_output_tokens=300),
        )

    def _interactions_get(self, interaction_id: str) -> Any:
        self.calls.append({"op": "interactions.get", "id": interaction_id})
        self._maybe_fail("interactions.get")
        return SimpleNamespace(
            id=interaction_id,
            status="completed",
            output_text="# Deep Research Findings\nCompleted synthesis.",
            usage=SimpleNamespace(total_input_tokens=3000, total_output_tokens=2000),
        )


@pytest.fixture()
def sandbox_env(tmp_path: Path) -> dict[str, Path]:
    ws = tmp_path / "workspace"
    gw = tmp_path / "gateway"
    gcfg = tmp_path / "gemini_config"
    ws.mkdir()
    gw.mkdir()
    gcfg.mkdir()
    (ws / ".agents" / "skills" / "demo-skill").mkdir(parents=True)
    (gcfg / "plugins" / "gemini-api" / "skills" / "gemini-api-dev").mkdir(parents=True)
    (gcfg / "plugins" / "google-ai-router").mkdir(parents=True)
    (gcfg / "plugins" / "google-ai-router" / "mcp_config.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "google-ai-router": {
                        "command": "uv",
                        "env": {"SECRET": "AIza" + "SyFakeSecretKey123456789012345678"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (gcfg / "mcp_config.json").write_text(
        json.dumps({"mcpServers": {"gemini-notebook": {"url": "https://notebook.googleapis.com/mcp"}}}),
        encoding="utf-8",
    )
    return {"workspace": ws, "gateway": gw, "gcfg": gcfg}


# ---------------------------------------------------------------------------
# 1. Deprecated Model Guard & Secret Redaction
# ---------------------------------------------------------------------------


def test_deprecated_models_blocked() -> None:
    for bad in ("gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-pro", "gemini-4-argon"):
        with pytest.raises(DeprecatedModelError):
            validate_model_id(bad)

    for good in (
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-4-hydrogen",
        "gemini-3.5-flash-lite",
        "gemini-nano-banana-3",
        "gemini-nano-banana-2.1",
        "deep-research-preview-04-2026",
        "deep-research-max-preview-04-2026",
        "gemini-3.5-transcribe",
        "models/gemini-embedding-2",
    ):
        assert validate_model_id(good) == good


def test_secret_redaction_and_key_status(sandbox_env: dict[str, Path]) -> None:
    gw = sandbox_env["gateway"]
    fake_aiza = "AIza" + "SyAbCdEfGhIjKlMnOpQrStUvWxYz123456"
    fake_hex = "a" * 64
    (gw / "api_keys.env").write_text(f"GEMINI_API_KEY_PAID={fake_aiza}\n", encoding="utf-8")

    redacted = redact_secrets(f"key={fake_aiza} Bearer tok_1234567890abcdef token={fake_hex}")
    assert fake_aiza not in redacted
    assert fake_hex not in redacted
    assert "tok_1234567890abcdef" not in redacted
    assert "[REDACTED_GOOGLE_API_KEY]" in redacted
    assert "[REDACTED_HEX_SECRET]" in redacted

    status = get_key_status(gw)
    assert status["paid_configured"] is True
    assert status["paid_source"] == "api_keys.env"
    assert fake_aiza not in json.dumps(status)


# ---------------------------------------------------------------------------
# 2. PathJail Security Enforcement
# ---------------------------------------------------------------------------


def test_path_jail_blocks_escapes_and_sensitive_files(sandbox_env: dict[str, Path]) -> None:
    ws = sandbox_env["workspace"]
    valid_file = ws / "notes.md"
    valid_file.write_text("ok", encoding="utf-8")
    assert resolve_jailed_path("notes.md", workspace_root=ws, must_exist=True) == valid_file.resolve()

    blocked_cases = [
        "../outside.txt",
        r"..\..\Windows\win.ini",
        r"C:\Windows\System32\drivers\etc\hosts",
        r"\\server\share\secret.txt",
        ".env",
        "sub/.env.local",
        "api_keys.env",
        ".git/config",
        ".ssh/id_rsa",
        "keys/server.pem",
        "keys/private.key",
    ]
    for bad in blocked_cases:
        with pytest.raises(PathJailError):
            resolve_jailed_path(bad, workspace_root=ws)


# ---------------------------------------------------------------------------
# 3. 3-Layer Budget Engine, External Calibration Overlay & 80/95/100% Alerts
# ---------------------------------------------------------------------------


def test_budget_stages_alert_thresholds_and_calibration_block(sandbox_env: dict[str, Path]) -> None:
    gw = sandbox_env["gateway"]
    ws = sandbox_env["workspace"]
    fake = FakeGenAIClient()
    svc = RouterService(
        gateway_dir=gw,
        workspace_root=ws,
        gemini_config_dir=sandbox_env["gcfg"],
        client_factory=lambda _k, **_kw: fake,
    )

    cfg = load_budget_config(gw)
    assert cfg["active_stage"] == STAGE_1
    assert cfg["stages"][STAGE_1]["total_cap_twd"] == 2400.0
    assert cfg["stages"][STAGE_1]["per_call_cap_twd"] == 50.0
    assert cfg["stages"][STAGE_2]["monthly_cap_twd"] == 300.0
    assert cfg["stages"][STAGE_2]["per_call_cap_twd"] == 30.0

    # Initial OK (<80%)
    st = svc.get_dashboard_state()
    assert st["alert"]["level"] == "OK"
    assert st["alert"]["blocked"] is False

    # Add ledger spend of NT$500 + calibrate external Claude Code spend NT$1450 => NT$1950 / 2400 (81.25%) -> WARN_80
    svc.ledger.record_event(
        client="antigravity",
        role="reviewer",
        tool="google_api_delegate",
        branch="api_agents",
        model="gemini-4-neon",
        est_twd=500.0,
        status="ok",
    )
    st80 = svc.calibrate_spend(1450.0, note="AI Studio 對帳（含 Claude Code）")
    assert st80["alert"]["level"] == "WARN_80"
    assert st80["budget"]["effective_spend_twd"] == 1950.0

    # Calibrate external spend to NT$1800 => NT$2300 / 2400 (95.8%) -> CRIT_95
    st95 = svc.calibrate_spend(1800.0, note="接近上限")
    assert st95["alert"]["level"] == "CRIT_95"
    assert st95["alert"]["blocked"] is False

    # Calibrate external spend to NT$1950 => NT$2450 / 2400 (>=100%) -> BLOCKED_100
    st100 = svc.calibrate_spend(1950.0, note="達上限")
    assert st100["alert"]["level"] == "BLOCKED_100"
    assert st100["alert"]["blocked"] is True

    # Paid API call MUST be refused BEFORE touching FakeGenAIClient
    with pytest.raises(BudgetExceededError, match="BLOCKED_100"):
        svc.api_delegate(prompt="Should be blocked", model="gemini-4-neon")
    assert len(fake.calls) == 0

    # Switch to Stage 2 (NT$300/month cap) and verify
    st2 = svc.switch_stage(STAGE_2)
    assert st2["budget"]["active_stage"] == STAGE_2
    assert st2["budget"]["active_cap_twd"] == 300.0
    assert st2["budget"]["per_call_cap_twd"] == 30.0
    assert st2["alert"]["level"] == "BLOCKED_100"


# ---------------------------------------------------------------------------
# 4. HTTP 402 & 429 Immediate Halt (NO Retry, NO Key Rotation, Secret Redacted)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status_code", [402, 429])
def test_http_402_429_halts_without_retry_or_secret_leak(sandbox_env: dict[str, Path], status_code: int) -> None:
    secret_key = "AIza" + "SyLeakTestSecretKey9876543210abcdef"
    fake = FakeGenAIClient(
        fail_code=status_code,
        fail_secret_msg=f"HTTP {status_code} quota exceeded for key {secret_key}",
    )
    svc = RouterService(
        gateway_dir=sandbox_env["gateway"],
        workspace_root=sandbox_env["workspace"],
        gemini_config_dir=sandbox_env["gcfg"],
        client_factory=lambda _k, **_kw: fake,
    )

    res = svc.api_delegate(prompt="Hello", model="gemini-4-neon")
    assert res["ok"] is False
    assert f"HTTP {status_code}" in res["error"]
    # Strictly NO retry loop!
    assert len(fake.calls) == 1
    assert secret_key not in json.dumps(res)

    state = svc.get_dashboard_state()
    assert state["alert"]["last_http_error"]["code"] == status_code
    assert secret_key not in json.dumps(state)


# ---------------------------------------------------------------------------
# 5. Tree Router Across 14 Resources + Budget-Aware Fallback
# ---------------------------------------------------------------------------


def test_tree_router_decisions_and_blocked_fallback(sandbox_env: dict[str, Path]) -> None:
    svc = RouterService(
        gateway_dir=sandbox_env["gateway"],
        workspace_root=sandbox_env["workspace"],
        gemini_config_dir=sandbox_env["gcfg"],
    )

    r_img = svc.route_task("畫一張架構圖海報", needs_image=True)
    assert r_img["recommended_tool"] == "google_api_image_gen"
    assert r_img["recommended_model"] == "gemini-nano-banana-3"
    assert r_img["resources_catalog_count"] == 14

    r_gpu = svc.route_task("Run PyTorch CUDA benchmark", needs_gpu=True)
    assert r_gpu["recommended_tool"] == "colab_gpu_dispatch"

    r_rag = svc.route_task("逐條比對環評法條文並附頁碼", needs_citations=True)
    assert r_rag["recommended_tool"] == "google_rag_audit"

    r_dr = svc.route_task("做一份 2026 產業深度調研", task_type="deep_research")
    assert r_dr["recommended_tool"] == "google_api_deep_research"

    r_mm = svc.route_task("把訪談音檔轉成逐字稿", task_type="audio")
    assert r_mm["recommended_tool"] == "google_api_multimodal"
    assert r_mm["recommended_model"] == "gemini-3.5-transcribe"

    r_jules = svc.route_task("建立背景 GitHub PR", task_type="jules")
    assert r_jules["recommended_tool"] == "jules_task_brief"

    r_default = svc.route_task("重構這支本機 Python 函式")
    assert r_default["recommended_tool"] == "antigravity_native_pro"

    # Trigger 100% hard block and verify legal RAG falls back to free Gemini Notebook handoff
    svc.calibrate_spend(2500.0, note="full")
    r_rag_blocked = svc.route_task("逐條比對法規", needs_citations=True)
    assert r_rag_blocked["recommended_tool"] == "notebooklm_handoff_pack"


# ---------------------------------------------------------------------------
# 6. Official API Tools + Nano Banana + Deep Research + Multimodal + RAG Audit
# ---------------------------------------------------------------------------


def test_api_tools_and_rag_citations(sandbox_env: dict[str, Path]) -> None:
    ws = sandbox_env["workspace"]
    gw = sandbox_env["gateway"]
    fake = FakeGenAIClient()
    svc = RouterService(
        gateway_dir=gw,
        workspace_root=ws,
        gemini_config_dir=sandbox_env["gcfg"],
        client_factory=lambda _k, **_kw: fake,
    )

    # 1. api_delegate with input_file and output_file
    src = ws / "draft.py"
    src.write_text("print('hello')\n", encoding="utf-8")
    res_del = svc.api_delegate(
        prompt="Review draft.py",
        model="gemini-4-neon",
        input_files=["draft.py"],
        output_file="out/review.md",
        client="claude-code",
        role="reviewer",
    )
    assert res_del["ok"] is True
    assert (ws / "out" / "review.md").exists()

    # 2. Nano Banana 3 image gen: thinking_level='low' rejected, max_output_tokens omitted
    with pytest.raises(ValueError, match="thinking_level"):
        svc.api_image_gen(prompt="icon", output_file="out/icon.png", thinking_level="low")

    res_img = svc.api_image_gen(
        prompt="Crisp architecture diagram",
        output_file="out/diagram.png",
        model="gemini-nano-banana-3",
        aspect_ratio="16:9",
        image_size="1K",
        thinking_level="medium",
    )
    assert res_img["ok"] is True
    assert (ws / "out" / "diagram.png").read_bytes().startswith(b"\x89PNG")
    img_call = [c for c in fake.calls if c["op"] == "interactions.create" and c["kwargs"].get("model") == "gemini-nano-banana-3"][0]
    assert "max_output_tokens" not in img_call["kwargs"]
    assert "max_output_tokens" not in img_call["kwargs"].get("generation_config", {})

    # 3. Deep Research start + poll
    res_dr = svc.api_deep_research(prompt="Research TPUs", output_file="out/dr.md", wait_seconds=1)
    assert res_dr["ok"] is True
    assert res_dr["status"] == "completed"
    assert (ws / "out" / "dr.md").exists()

    # 4. Multimodal
    audio_file = ws / "clip.wav"
    audio_file.write_bytes(b"RIFF0000WAVE")
    res_mm = svc.api_multimodal(
        prompt="Transcribe",
        media_path_or_url="clip.wav",
        model="gemini-3.5-transcribe",
        output_file="out/transcript.md",
    )
    assert res_mm["ok"] is True
    assert (ws / "out" / "transcript.md").exists()

    # 5. File Search RAG Store Manage + Audit Citations
    law_pdf = ws / "env_law.txt"
    law_pdf.write_text("第十四條：開發行為應先審查。", encoding="utf-8")
    res_up = manage_rag_store(
        "upload",
        "env_law_2026",
        files=["env_law.txt"],
        gateway_dir=gw,
        workspace_root=ws,
        client_factory=lambda _k, **_kw: fake,
    )
    assert res_up["ok"] is True
    create_calls = [c for c in fake.calls if c["op"] == "fss.create"]
    assert create_calls[0]["config"]["embedding_model"] == OFFICIAL_EMBEDDING_MODEL

    res_audit = run_rag_audit(
        store_name="env_law_2026",
        query="請查核第十四條適法性",
        target_file="draft.py",
        rubric="逐條比對",
        model="gemini-4-neon",
        output_file="out/audit.md",
        gateway_dir=gw,
        workspace_root=ws,
        client_factory=lambda _k, **_kw: fake,
    )
    assert res_audit["ok"] is True
    assert res_audit["citation_count"] >= 1
    assert res_audit["citations"][0]["page"] == "12"
    assert "第十四條" in res_audit["citations"][0]["verbatim_quote"]
    assert "Grounding Citations" in (ws / "out" / "audit.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 7. Colab Compliance Guard, NotebookLM Handoff Pack, Jules Brief & Inventory
# ---------------------------------------------------------------------------


def test_colab_proxy_refusal_handoff_jules_and_inventory(sandbox_env: dict[str, Path]) -> None:
    ws = sandbox_env["workspace"]
    svc = RouterService(
        gateway_dir=sandbox_env["gateway"],
        workspace_root=ws,
        gemini_config_dir=sandbox_env["gcfg"],
    )

    # Colab MUST refuse proxy/tunnel scripts
    bad_script = ws / "bad_relay.py"
    bad_script.write_text("# launch cloudflared tunnel for /v1/chat/completions\n", encoding="utf-8")
    with pytest.raises(ValueError, match="COMPLIANCE_REFUSED"):
        svc.colab_gpu_dispatch(action="run", script_path="bad_relay.py", runtime_type="T4")

    # Genuine ML script passes compliance check cleanly (status works even without colab CLI)
    good_script = ws / "train_cnn.py"
    good_script.write_text("import torch\nprint(torch.cuda.is_available())\n", encoding="utf-8")
    st = svc.colab_gpu_dispatch(action="status", script_path="train_cnn.py", runtime_type="T4")
    assert st["ok"] is True
    assert st["script_verified_compliant"] is True

    # NotebookLM / Gemini Notebook handoff pack
    pack = svc.notebooklm_handoff_pack(
        source_paths=["train_cnn.py"],
        bundle_name="law-review-2026",
        focus_goal="比對環評條文",
    )
    assert pack["ok"] is True
    assert Path(pack["manifest_file"]).exists()
    assert "https://notebook.googleapis.com/mcp" in Path(pack["manifest_file"]).read_text(encoding="utf-8")

    # Jules PR brief
    jb = svc.jules_task_brief(
        repo_path=".",
        task_title="Add unit tests for parser",
        acceptance_criteria=["Cover edge cases", "Pass pytest"],
    )
    assert jb["ok"] is True
    assert Path(jb["output_file"]).exists()

    # Local inventory scan: zero secrets leaked!
    inv = scan_local_inventory(workspace_root=ws, gemini_config_dir=sandbox_env["gcfg"])
    assert inv["workspace_skills_count"] == 1
    assert inv["plugin_skills_count"] == 1
    assert inv["plugins_count"] == 2
    assert inv["gemini_notebook_mcp_enabled"] is True
    assert "AIza" not in json.dumps(inv)


# ---------------------------------------------------------------------------
# 8. Standalone Local Web Dashboard & Proxy Header 404 Guard
# ---------------------------------------------------------------------------


def test_dashboard_app_routes_and_proxy_404(sandbox_env: dict[str, Path]) -> None:
    app = create_dashboard_app(
        gateway_dir=sandbox_env["gateway"],
        workspace_root=sandbox_env["workspace"],
        gemini_config_dir=sandbox_env["gcfg"],
    )
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    r_dash = client.get("/dashboard")
    assert r_dash.status_code == 200
    assert "text/html" in r_dash.headers["content-type"]

    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    data = r_status.json()
    assert data["schema_version"] == "1.0.0"
    assert data["budget"]["active_stage"] == STAGE_1

    r_cal = client.post("/api/calibrate", json={"external_spend_twd": 321.5, "note": "sync"})
    assert r_cal.status_code == 200
    assert r_cal.json()["budget"]["external_spend_offset_twd"] == 321.5

    r_st = client.post("/api/stage", json={"stage": STAGE_2})
    assert r_st.status_code == 200
    assert r_st.json()["budget"]["active_stage"] == STAGE_2

    # ALL proxy/tunnel headers MUST be rejected with HTTP 404
    proxy_headers = [
        {"X-Forwarded-For": "1.2.3.4"},
        {"X-Forwarded-Host": "evil.example.com"},
        {"CF-Connecting-IP": "1.2.3.4"},
        {"CF-Ray": "abc123"},
        {"Tailscale-User-Login": "user@example.com"},
        {"Forwarded": "for=1.2.3.4"},
        {"Via": "1.1 proxy"},
        {"X-Real-IP": "1.2.3.4"},
    ]
    for hdrs in proxy_headers:
        assert client.get("/dashboard", headers=hdrs).status_code == 404
        assert client.get("/api/status", headers=hdrs).status_code == 404
        assert client.get("/health", headers=hdrs).status_code == 404


# ---------------------------------------------------------------------------
# 9. Live MCP Stdio Handshake, SEP-1865 UI Resource & Entrypoint Metadata
# ---------------------------------------------------------------------------


def test_live_mcp_stdio_handshake_and_app_metadata(sandbox_env: dict[str, Path]) -> None:
    env = os.environ.copy()
    env["GOOGLE_AI_ROUTER_GATEWAY_DIR"] = str(sandbox_env["gateway"])
    env["GOOGLE_AI_ROUTER_WORKSPACE_ROOT"] = str(sandbox_env["workspace"])

    proc = subprocess.Popen(
        [sys.executable, "-m", "router_mcp.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert proc.stdin is not None and proc.stdout is not None

    def send(msg: dict[str, Any]) -> None:
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

    def recv() -> dict[str, Any]:
        line = proc.stdout.readline()
        assert line, f"EOF from MCP server. stderr={proc.stderr.read() if proc.stderr else ''}"
        return json.loads(line)

    try:
        # 1. initialize
        send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest-client", "version": "1.0.0"},
                },
            }
        )
        init_resp = recv()
        assert "result" in init_resp
        assert "resources" in init_resp["result"]["capabilities"]
        assert "tools" in init_resp["result"]["capabilities"]

        send({"jsonrpc": "2.0", "method": "notifications/initialized"})

        # 2. tools/list
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools_resp = recv()
        tools_by_name = {t["name"]: t for t in tools_resp["result"]["tools"]}

        expected_tools = {
            "open_resource_dashboard",
            "app_get_dashboard_state",
            "app_calibrate_spend",
            "app_switch_budget_stage",
            "google_route_task",
            "google_dashboard_status",
            "google_api_delegate",
            "google_api_image_gen",
            "google_api_deep_research",
            "google_api_multimodal",
            "google_rag_store_manage",
            "google_rag_audit",
            "gemini_cli_delegate",
            "colab_gpu_dispatch",
            "notebooklm_handoff_pack",
            "jules_task_brief",
        }
        assert expected_tools.issubset(set(tools_by_name.keys()))

        # Check open_resource_dashboard _meta
        open_meta = tools_by_name["open_resource_dashboard"].get("_meta", {})
        assert open_meta["ui"]["resourceUri"] == APP_RESOURCE_URI
        eps = open_meta["com.google.antigravity/ui"]["entrypoints"]
        ep_types = {e["type"] for e in eps}
        assert ep_types == {"aux_pane", "global"}

        # Check App-only tools _meta.ui.visibility == ["app"]
        for app_tool in ("app_get_dashboard_state", "app_calibrate_spend", "app_switch_budget_stage"):
            assert tools_by_name[app_tool]["_meta"]["ui"]["visibility"] == ["app"]

        # 3. resources/list & resources/read
        send({"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}})
        res_list = recv()
        resources = {r["uri"]: r for r in res_list["result"]["resources"]}
        assert APP_RESOURCE_URI in resources
        assert resources[APP_RESOURCE_URI]["mimeType"] == APP_MIME_TYPE

        send({"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": APP_RESOURCE_URI}})
        res_read = recv()
        contents = res_read["result"]["contents"]
        assert len(contents) == 1
        assert contents[0]["mimeType"] == APP_MIME_TYPE
        html_text = contents[0]["text"]
        assert "<html" in html_text.lower()
        assert len(html_text.encode("utf-8")) < 10 * 1024 * 1024

        # 4. Call open_resource_dashboard with empty {} args (as Antigravity entrypoint launches do)
        send(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "open_resource_dashboard", "arguments": {}},
            }
        )
        call_resp = recv()
        result = call_resp["result"]
        assert result.get("isError") is False
        assert len(result["content"]) >= 1
        assert result["structuredContent"]["schema_version"] == "1.0.0"
        assert result["structuredContent"]["budget"]["active_stage"] == STAGE_1

        # 5. Call app_calibrate_spend and app_switch_budget_stage
        send(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "app_calibrate_spend", "arguments": {"external_spend_twd": 250.0, "note": "AI Studio"}},
            }
        )
        cal_resp = recv()
        assert cal_resp["result"]["structuredContent"]["budget"]["external_spend_offset_twd"] == 250.0

        send(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "app_switch_budget_stage", "arguments": {"stage": STAGE_2}},
            }
        )
        st_resp = recv()
        assert st_resp["result"]["structuredContent"]["budget"]["active_stage"] == STAGE_2
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


# ---------------------------------------------------------------------------
# 10. Three-Stage Smart Routing (off / rules / smart via Decisions API)
# ---------------------------------------------------------------------------


def test_three_stage_smart_routing_and_confidence_gate(sandbox_env: dict[str, Path]) -> None:
    from types import SimpleNamespace
    from starlette.testclient import TestClient
    from router_mcp.dashboard_app import create_dashboard_app

    decision_calls: list[dict] = []

    class FakeDecisions:
        def __init__(self, choice: str, confidence: float) -> None:
            self._choice = choice
            self._confidence = confidence

        def create(self, **kwargs):
            decision_calls.append(kwargs)
            return SimpleNamespace(
                answers={"route": SimpleNamespace(choice=self._choice, confidence=self._confidence)},
                usage=SimpleNamespace(total_input_tokens=200),
            )

    class FakeDecisionClient:
        def __init__(self, choice: str, confidence: float) -> None:
            self.decisions = FakeDecisions(choice, confidence)

    # 1. OFF mode
    svc = RouterService(
        gateway_dir=sandbox_env["gateway"],
        workspace_root=sandbox_env["workspace"],
        gemini_config_dir=sandbox_env["gcfg"],
        client_factory=lambda _k, **_kw: FakeDecisionClient("review", 0.92),
    )
    st_off = svc.set_routing_mode("off")
    assert st_off["routing"]["mode"] == "off"
    r_off = svc.route_task("幫我檢查這段程式碼安全性")
    assert r_off["routing_mode"] == "off"
    assert r_off["recommended_tool"] == "manual_only"
    assert len(decision_calls) == 0

    # 2. SMART mode with strong rule match -> skips Decisions API ($0)
    svc.set_routing_mode("smart")
    r_rule = svc.route_task("畫一張系統架構圖", needs_image=True)
    assert r_rule["routing_method"] == "rules"
    assert r_rule["recommended_tool"] == "google_api_image_gen"
    assert len(decision_calls) == 0

    # 3. SMART mode with ambiguous prompt & high confidence -> uses Decisions API
    r_smart_ok = svc.route_task("幫我看看這份草稿有沒有邏輯漏洞並給第二意見")
    # Note: "第二意見" triggers rules; use a genuinely ambiguous prompt!
    r_ambig = svc.route_task("這份資料有點怪，幫我處理一下")
    assert r_ambig["routing_method"] == "smart_decisions_api"
    assert r_ambig["ask_user"] is False
    assert r_ambig["recommended_tool"] == "google_api_delegate"
    assert r_ambig["smart_decision"]["confidence"] == 0.92
    assert len(decision_calls) == 1

    # 4. SMART mode with low confidence (< 0.70) -> ask_user=True instead of guessing
    svc_low = RouterService(
        gateway_dir=sandbox_env["gateway"],
        workspace_root=sandbox_env["workspace"],
        gemini_config_dir=sandbox_env["gcfg"],
        client_factory=lambda _k, **_kw: FakeDecisionClient("review", 0.45),
    )
    r_low = svc_low.route_task("幫忙看一下這個東西")
    assert r_low["routing_method"] == "smart_decisions_api"
    assert r_low["ask_user"] is True
    assert r_low["recommended_tool"] == "ask_user"

    # 5. Dashboard /api/routing-mode endpoint
    app = create_dashboard_app(
        gateway_dir=sandbox_env["gateway"],
        workspace_root=sandbox_env["workspace"],
        gemini_config_dir=sandbox_env["gcfg"],
    )
    client = TestClient(app)
    resp = client.post("/api/routing-mode", json={"mode": "rules"})
    assert resp.status_code == 200
    assert resp.json()["routing"]["mode"] == "rules"
    bad = client.post("/api/routing-mode", json={"mode": "invalid"})
    assert bad.status_code == 400


def test_gemini_helium_models_whitelisted() -> None:
    from router_mcp.config_store import (
        MODEL_PRICING_USD_PER_1M,
        OFFICIAL_MULTIMODAL_MODELS,
        OFFICIAL_TEXT_MODELS,
        validate_model_id,
    )

    for mid in ("gemini-helium", "gemini-4-helium"):
        assert validate_model_id(mid) == mid
        assert mid in OFFICIAL_TEXT_MODELS
        assert mid in OFFICIAL_MULTIMODAL_MODELS
        assert MODEL_PRICING_USD_PER_1M[mid] == (1.50, 7.50)
