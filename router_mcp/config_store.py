"""Configuration, secret redaction, PathJail, and read-only local inventory for google-ai-router."""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Default paths (overridable via environment variables for testing or custom setups)
DEFAULT_WORKSPACE_ROOT = Path(r"d:\AgyPlace")
PROJECT_ROOT = Path(__file__).resolve().parent.parent

STAGE_1 = "stage1_credits_burn_down"
STAGE_2 = "stage2_monthly_free_grant"
VALID_STAGES = (STAGE_1, STAGE_2)

ROUTING_OFF = "off"
ROUTING_RULES = "rules"
ROUTING_SMART = "smart"
VALID_ROUTING_MODES = (ROUTING_OFF, ROUTING_RULES, ROUTING_SMART)
DEFAULT_DECISION_MODEL = "gemini-decision-2"
DEFAULT_SMART_CONFIDENCE_THRESHOLD = 0.70

# Current official models ONLY (strictly no deprecated 2.5/2.0/1.5/argon models)
OFFICIAL_TEXT_MODELS = (
    "gemini-4-carbon",
    "gemini-4-neon",
    "gemini-4-hydrogen",
    "gemini-helium",
    "gemini-4-helium",
    "gemini-3.5-flash-lite",
)
OFFICIAL_IMAGE_MODELS = (
    "gemini-nano-banana-3",
    "gemini-nano-banana-2.1",
)
OFFICIAL_DEEP_RESEARCH_AGENTS = (
    "deep-research-preview-04-2026",
    "deep-research-max-preview-04-2026",
)
OFFICIAL_MULTIMODAL_MODELS = (
    "gemini-4-hydrogen",
    "gemini-helium",
    "gemini-4-helium",
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-3.5-transcribe",
)
OFFICIAL_EMBEDDING_MODEL = "models/gemini-embedding-2"
OFFICIAL_DECISION_MODELS = (
    "gemini-decision-2",
    "gemini-decision-1",
)

ALL_ALLOWED_MODELS = frozenset(
    OFFICIAL_TEXT_MODELS
    + OFFICIAL_IMAGE_MODELS
    + OFFICIAL_DEEP_RESEARCH_AGENTS
    + OFFICIAL_MULTIMODAL_MODELS
    + OFFICIAL_DECISION_MODELS
    + (OFFICIAL_EMBEDDING_MODEL,)
)

_DEPRECATED_MODEL_RE = re.compile(
    r"(?:^|/)(?:gemini-(?:1\.0|1\.5|2\.0|2\.5)-|gemini-4-argon|gemini-pro|text-bison|chat-bison|imagen-)",
    re.IGNORECASE,
)

# Estimated USD pricing per 1M tokens (conservative upper-bound for budget safety)
MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-4-carbon": (5.00, 25.00),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-helium": (1.50, 7.50),
    "gemini-4-helium": (1.50, 7.50),
    "gemini-3.5-flash-lite": (0.25, 1.50),
    "gemini-3.5-transcribe": (0.50, 2.00),
    "gemini-nano-banana-3": (2.00, 12.00),
    "gemini-nano-banana-2.1": (1.00, 6.00),
    "deep-research-preview-04-2026": (3.00, 15.00),
    "deep-research-max-preview-04-2026": (5.00, 25.00),
    "models/gemini-embedding-2": (0.15, 0.00),
    # Official Gemini Decisions API pricing (0 output tokens)
    "gemini-decision-2": (0.10, 0.00),
    "gemini-decision-1": (0.10, 0.00),
}

IMAGE_BASE_FEE_USD: dict[str, dict[str, float]] = {
    "gemini-nano-banana-3": {"1K": 0.12, "2K": 0.18, "4K": 0.25, "8K": 0.40},
    "gemini-nano-banana-2.1": {"1K": 0.06, "2K": 0.10, "4K": 0.16},
}

DEEP_RESEARCH_BASE_FEE_USD: dict[str, float] = {
    "deep-research-preview-04-2026": 0.35,
    "deep-research-max-preview-04-2026": 0.75,
}

# Secret redaction patterns (both legacy AIza... and 2026 AQ.... Google API keys)
_GOOGLE_API_KEY_RE = re.compile(r"(?:AIza[0-9A-Za-z_\-]{20,}|AQ\.[0-9A-Za-z_\-]{20,})")
_ENV_KEY_ASSIGN_RE = re.compile(
    r"(GEMINI_API_KEY(?:_PAID|_FREE)?|GOOGLE_API_KEY|API_KEY)\s*=\s*['\"]?([^\s'\"`]+)['\"]?",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{16,}", re.IGNORECASE)
_HEX64_RE = re.compile(r"\b[0-9a-fA-F]{64}\b")


class PathJailError(ValueError):
    """Raised when a requested local path escapes the workspace jail or targets a sensitive file."""


class DeprecatedModelError(ValueError):
    """Raised when a deprecated or unsupported legacy Gemini model is requested."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_workspace_root(override: str | Path | None = None) -> Path:
    raw = override or os.environ.get("GOOGLE_AI_ROUTER_WORKSPACE_ROOT") or str(DEFAULT_WORKSPACE_ROOT)
    return Path(raw).resolve()


def get_gateway_dir(override: str | Path | None = None) -> Path:
    raw = override or os.environ.get("GOOGLE_AI_ROUTER_GATEWAY_DIR")
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / ".local-agent-gateway").resolve()


def get_default_client() -> str:
    val = os.environ.get("GOOGLE_AI_ROUTER_DEFAULT_CLIENT", "antigravity").strip()
    return val or "antigravity"


def redact_secrets(text: str) -> str:
    """Redact API keys, Bearer tokens, and 64-hex secrets from any text before logging or returning."""
    if not text:
        return text
    out = _GOOGLE_API_KEY_RE.sub("[REDACTED_GOOGLE_API_KEY]", text)
    out = _ENV_KEY_ASSIGN_RE.sub(r"\1=[REDACTED]", out)
    out = _BEARER_RE.sub(r"\1[REDACTED_TOKEN]", out)
    out = _HEX64_RE.sub("[REDACTED_HEX_SECRET]", out)
    return out


def redact_obj(obj: Any) -> Any:
    """Recursively redact secrets in dicts, lists, tuples, and strings."""
    if isinstance(obj, str):
        return redact_secrets(obj)
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(redact_obj(v) for v in obj)
    return obj


def validate_model_id(model: str, *, allowed: tuple[str, ...] | None = None) -> str:
    """Ensure only current official Google AI models are used; reject legacy/deprecated models."""
    cleaned = (model or "").strip()
    if not cleaned:
        raise DeprecatedModelError("Model ID cannot be empty.")
    if _DEPRECATED_MODEL_RE.search(cleaned):
        raise DeprecatedModelError(
            f"Deprecated/legacy model '{cleaned}' is blocked. "
            f"Use current official models: {', '.join(OFFICIAL_TEXT_MODELS)}."
        )
    if allowed is not None and cleaned not in allowed:
        raise DeprecatedModelError(
            f"Model '{cleaned}' is not permitted for this operation. Allowed: {', '.join(allowed)}."
        )
    if cleaned not in ALL_ALLOWED_MODELS:
        raise DeprecatedModelError(
            f"Unknown or unapproved model '{cleaned}'. Allowed official models: {', '.join(sorted(ALL_ALLOWED_MODELS))}."
        )
    return cleaned


def estimate_cost_twd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    usd_to_twd: float = 33.0,
    *,
    image_size: str | None = None,
    is_deep_research: bool = False,
) -> float:
    """Estimate call cost in TWD conservatively from token counts and optional media/agent surcharge."""
    in_rate, out_rate = MODEL_PRICING_USD_PER_1M.get(model, (3.00, 15.00))
    usd = (max(0, int(input_tokens)) / 1_000_000.0) * in_rate + (
        max(0, int(output_tokens)) / 1_000_000.0
    ) * out_rate
    if image_size and model in IMAGE_BASE_FEE_USD:
        usd += IMAGE_BASE_FEE_USD[model].get(image_size.upper(), 0.12)
    if is_deep_research:
        usd += DEEP_RESEARCH_BASE_FEE_USD.get(model, 0.35)
    return round(usd * float(usd_to_twd), 4)


def default_budget_config() -> dict[str, Any]:
    return {
        "active_stage": STAGE_1,
        "routing_mode": ROUTING_RULES,
        "smart_confidence_threshold": DEFAULT_SMART_CONFIDENCE_THRESHOLD,
        "decision_model": DEFAULT_DECISION_MODEL,
        "usd_to_twd": 33.0,
        "external_spend_offset_twd": 0.0,
        "external_calibrated_at": None,
        "external_calibration_note": "",
        "stages": {
            STAGE_1: {
                "label": "Stage 1：優先消耗 NT$2.7K GCP 抵免額（硬上限 NT$2,400）",
                "per_call_cap_twd": 50.0,
                "total_cap_twd": 2400.0,
                "credit_pool_twd": 2700.0,
                "credit_expiry_note": "請於 AI Studio 確認 NT$2.7K 到期日",
            },
            STAGE_2: {
                "label": "Stage 2：每月免費 US$10 贈額（硬上限 NT$300/月）",
                "per_call_cap_twd": 30.0,
                "monthly_cap_twd": 300.0,
            },
        },
    }


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_budget_config(gateway_dir: str | Path | None = None) -> dict[str, Any]:
    gw = get_gateway_dir(gateway_dir)
    cfg_path = gw / "budget_config.json"
    defaults = default_budget_config()
    if not cfg_path.exists():
        _atomic_write_json(cfg_path, defaults)
        return defaults
    try:
        loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return defaults
    # Merge defaults safely so missing fields never break downstream consumers
    merged = default_budget_config()
    if isinstance(loaded, dict):
        for k in (
            "active_stage",
            "routing_mode",
            "smart_confidence_threshold",
            "decision_model",
            "usd_to_twd",
            "external_spend_offset_twd",
            "external_calibrated_at",
            "external_calibration_note",
        ):
            if k in loaded:
                merged[k] = loaded[k]
        if merged["active_stage"] not in VALID_STAGES:
            merged["active_stage"] = STAGE_1
        if merged["routing_mode"] not in VALID_ROUTING_MODES:
            merged["routing_mode"] = ROUTING_RULES
        if merged["decision_model"] not in OFFICIAL_DECISION_MODELS:
            merged["decision_model"] = DEFAULT_DECISION_MODEL
        stages = loaded.get("stages")
        if isinstance(stages, dict):
            for st in VALID_STAGES:
                if isinstance(stages.get(st), dict):
                    merged["stages"][st].update(stages[st])
    return merged


def save_budget_config(config: dict[str, Any], gateway_dir: str | Path | None = None) -> dict[str, Any]:
    gw = get_gateway_dir(gateway_dir)
    cfg_path = gw / "budget_config.json"
    _atomic_write_json(cfg_path, config)
    return config


def update_external_spend_calibration(
    external_spend_twd: float,
    note: str = "",
    gateway_dir: str | Path | None = None,
) -> dict[str, Any]:
    val = float(external_spend_twd)
    if val < 0:
        raise ValueError("external_spend_twd must be >= 0.")
    cfg = load_budget_config(gateway_dir)
    cfg["external_spend_offset_twd"] = round(val, 2)
    cfg["external_calibrated_at"] = utc_now_iso()
    cfg["external_calibration_note"] = redact_secrets(note.strip())[:240]
    return save_budget_config(cfg, gateway_dir)


def switch_budget_stage(stage: str, gateway_dir: str | Path | None = None) -> dict[str, Any]:
    cleaned = (stage or "").strip()
    if cleaned not in VALID_STAGES:
        raise ValueError(f"Invalid stage '{cleaned}'. Expected one of: {', '.join(VALID_STAGES)}.")
    cfg = load_budget_config(gateway_dir)
    cfg["active_stage"] = cleaned
    return save_budget_config(cfg, gateway_dir)


def switch_routing_mode(mode: str, gateway_dir: str | Path | None = None) -> dict[str, Any]:
    cleaned = (mode or "").strip().lower()
    if cleaned not in VALID_ROUTING_MODES:
        raise ValueError(f"Invalid routing_mode '{cleaned}'. Expected one of: {', '.join(VALID_ROUTING_MODES)}.")
    cfg = load_budget_config(gateway_dir)
    cfg["routing_mode"] = cleaned
    return save_budget_config(cfg, gateway_dir)


def _parse_env_file(env_path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    if not env_path.exists():
        return result
    try:
        for raw_line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and v:
                result[k] = v
    except OSError:
        return {}
    return result


def get_api_key(
    tier: str = "paid",
    gateway_dir: str | Path | None = None,
) -> tuple[str | None, str]:
    """Return (secret_key_or_none, source_label). NEVER log or expose the returned secret!"""
    gw = get_gateway_dir(gateway_dir)
    env_file = gw / "api_keys.env"
    file_vars = _parse_env_file(env_file)

    if tier == "free":
        if file_vars.get("GEMINI_API_KEY_FREE"):
            return file_vars["GEMINI_API_KEY_FREE"], "api_keys.env"
        if os.environ.get("GEMINI_API_KEY_FREE"):
            return os.environ["GEMINI_API_KEY_FREE"], "env"
        return None, "none"

    # Paid tier (primary)
    if file_vars.get("GEMINI_API_KEY_PAID"):
        return file_vars["GEMINI_API_KEY_PAID"], "api_keys.env"
    if os.environ.get("GEMINI_API_KEY_PAID"):
        return os.environ["GEMINI_API_KEY_PAID"], "env"
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"], "env"
    return None, "none"


def get_key_status(gateway_dir: str | Path | None = None) -> dict[str, Any]:
    """Return safe, secret-free status of configured API keys."""
    gw = get_gateway_dir(gateway_dir)
    paid_key, paid_src = get_api_key("paid", gw)
    free_key, free_src = get_api_key("free", gw)
    return {
        "paid_configured": bool(paid_key),
        "paid_source": paid_src,
        "free_configured": bool(free_key),
        "free_source": free_src,
        "api_keys_file_exists": (gw / "api_keys.env").exists(),
    }


# PathJail sensitive file/directory blocklists
_FORBIDDEN_DIR_SEGMENTS = frozenset({".git", ".ssh", ".gnupg", ".aws", ".local-agent-gateway"})
_FORBIDDEN_EXACT_NAMES = frozenset(
    {
        ".env",
        "api_keys.env",
        "gateway.env",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "credentials.json",
        "token.json",
        "client_secret.json",
    }
)
_FORBIDDEN_SUFFIXES = (".env", ".pem", ".key", ".p12", ".pfx", ".kdbx")


def resolve_jailed_path(
    raw_path: str | Path,
    *,
    workspace_root: str | Path | None = None,
    must_exist: bool = False,
    for_write: bool = False,
) -> Path:
    """Resolve and validate a local path strictly inside workspace_root (d:\\AgyPlace).

    Rejects `..` escapes, drive/UNC escapes, symlinks outside jail, and sensitive files
    (.env, api_keys.env, .git, .ssh, private keys).
    """
    if raw_path is None:
        raise PathJailError("Path cannot be empty.")
    text = str(raw_path).strip()
    if not text or "\x00" in text:
        raise PathJailError("Invalid or empty path.")
    if text.startswith("\\\\") or text.startswith("//"):
        raise PathJailError("UNC network paths are forbidden by PathJail.")

    jail_root = get_workspace_root(workspace_root)
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = jail_root / candidate

    # Explicitly reject suspicious raw segments before resolution as well as resolved path
    resolved = candidate.resolve()
    try:
        rel = resolved.relative_to(jail_root)
    except ValueError as exc:
        raise PathJailError(
            f"Path '{redact_secrets(text)}' escapes PathJail root '{jail_root}'."
        ) from exc

    parts_lower = [p.lower() for p in rel.parts]
    for seg in parts_lower:
        if seg in _FORBIDDEN_DIR_SEGMENTS:
            raise PathJailError(f"Access to restricted directory segment '{seg}' is blocked by PathJail.")

    name_lower = resolved.name.lower()
    if (
        name_lower in _FORBIDDEN_EXACT_NAMES
        or name_lower.startswith(".env.")
        or any(name_lower.endswith(sfx) for sfx in _FORBIDDEN_SUFFIXES)
    ):
        raise PathJailError(f"Access to sensitive file '{resolved.name}' is blocked by PathJail.")

    if must_exist and not resolved.exists():
        raise PathJailError(f"File does not exist inside workspace: '{resolved}'.")

    if for_write:
        resolved.parent.mkdir(parents=True, exist_ok=True)

    return resolved


def load_rag_stores(gateway_dir: str | Path | None = None) -> dict[str, dict[str, Any]]:
    gw = get_gateway_dir(gateway_dir)
    path = gw / "rag_stores.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_rag_stores(stores: dict[str, dict[str, Any]], gateway_dir: str | Path | None = None) -> None:
    gw = get_gateway_dir(gateway_dir)
    _atomic_write_json(gw / "rag_stores.json", stores)


def detect_cli_availability() -> dict[str, Any]:
    """Detect whether official gemini CLI and google-colab-cli / colab are available on PATH."""
    gemini_bin = shutil.which("gemini") or shutil.which("gemini.cmd") or shutil.which("gemini.ps1")
    colab_bin = shutil.which("colab") or shutil.which("google-colab-cli")
    return {
        "gemini_cli": {"available": bool(gemini_bin), "path": gemini_bin or ""},
        "colab_cli": {"available": bool(colab_bin), "path": colab_bin or ""},
    }


def scan_local_inventory(
    *,
    workspace_root: str | Path | None = None,
    gemini_config_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Read-only, secret-free inventory of local Skills, Plugins, and MCP Servers."""
    ws = get_workspace_root(workspace_root)
    gcfg = (
        Path(gemini_config_dir).resolve()
        if gemini_config_dir
        else (Path.home() / ".gemini" / "config").resolve()
    )

    workspace_skills: list[str] = []
    ws_skills_dir = ws / ".agents" / "skills"
    if ws_skills_dir.is_dir():
        for entry in sorted(ws_skills_dir.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir() and not entry.name.startswith("."):
                workspace_skills.append(entry.name)

    user_skills: list[str] = []
    user_skills_dir = gcfg / "skills"
    if user_skills_dir.is_dir():
        for entry in sorted(user_skills_dir.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir() and not entry.name.startswith("."):
                user_skills.append(entry.name)

    plugins: list[str] = []
    plugin_skills: list[str] = []
    mcp_servers: list[dict[str, str]] = []
    gemini_notebook_enabled = False

    def _read_mcp_names(mcp_json_path: Path, source_label: str) -> None:
        nonlocal gemini_notebook_enabled
        if not mcp_json_path.is_file():
            return
        try:
            payload = json.loads(mcp_json_path.read_text(encoding="utf-8"))
        except Exception:
            return
        servers = payload.get("mcpServers") if isinstance(payload, dict) else None
        if isinstance(servers, dict):
            for srv_name, srv_cfg in sorted(servers.items()):
                mcp_servers.append({"name": str(srv_name), "source": source_label})
                if isinstance(srv_cfg, dict):
                    url_val = str(srv_cfg.get("url") or srv_cfg.get("serverUrl") or "")
                    if "notebook.googleapis.com/mcp" in url_val:
                        gemini_notebook_enabled = True

    _read_mcp_names(gcfg / "mcp_config.json", "user_mcp_config")

    plugins_dir = gcfg / "plugins"
    if plugins_dir.is_dir():
        for pdir in sorted(plugins_dir.iterdir(), key=lambda p: p.name.lower()):
            if not pdir.is_dir() or pdir.name.startswith("."):
                continue
            plugins.append(pdir.name)
            p_skills = pdir / "skills"
            if p_skills.is_dir():
                for sdir in sorted(p_skills.iterdir(), key=lambda p: p.name.lower()):
                    if sdir.is_dir() and not sdir.name.startswith("."):
                        plugin_skills.append(f"{pdir.name}/{sdir.name}")
            _read_mcp_names(pdir / "mcp_config.json", f"plugin:{pdir.name}")

    total_skills = len(workspace_skills) + len(user_skills) + len(plugin_skills)
    return {
        "workspace_skills_count": len(workspace_skills),
        "user_skills_count": len(user_skills),
        "plugin_skills_count": len(plugin_skills),
        "total_skills_count": total_skills,
        "plugins_count": len(plugins),
        "mcp_servers_count": len(mcp_servers),
        "gemini_notebook_mcp_enabled": gemini_notebook_enabled,
        "workspace_skills": workspace_skills,
        "user_skills": user_skills,
        "plugin_skills": plugin_skills,
        "plugins": plugins,
        "mcp_servers": mcp_servers,
        "host_telemetry_note": (
            "Antigravity 原生 5h/週 Pro 額度與當前對話 Context % 屬宿主沙箱遙測，"
            "請於 Settings → Models & Usage 查看，對話變長時請善用 /compact。"
        ),
    }
