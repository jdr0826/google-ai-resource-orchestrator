#!/usr/bin/env python3
"""Read-only, zero-cost update and model-drift checker for google-ai-router."""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from router_mcp.config_store import ALL_ALLOWED_MODELS, get_api_key, redact_secrets

RELEASES_URL = "https://antigravity.google/api/releases.json"
REQUEST_TIMEOUT_SECONDS = 10
REMINDER_MESSAGE = "本腳本僅做差異偵測，絕不自動改寫白名單或價格表。"

_CANDIDATE_MODEL_RE = re.compile(
    r"^(?:gemini-4|gemini-helium|gemini-decision|(?:gemini-)?nano-banana|deep-research)",
    re.IGNORECASE,
)


def _normalize_model_id(raw_name: str) -> str:
    cleaned = (raw_name or "").strip()
    if cleaned.startswith("models/"):
        return cleaned[len("models/") :]
    return cleaned


def fetch_releases_info(url: str = RELEASES_URL, timeout: int = REQUEST_TIMEOUT_SECONDS) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "google-ai-router-check-updates/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_bytes = resp.read()
        payload = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        if not isinstance(payload, dict):
            return {
                "ok": False,
                "url": url,
                "error": "Unexpected JSON root type (expected object).",
                "models_version": None,
                "models_date": None,
                "hub_version": None,
            }
        models_obj = payload.get("models") if isinstance(payload.get("models"), dict) else {}
        hub_obj = payload.get("hub") if isinstance(payload.get("hub"), dict) else {}
        return {
            "ok": True,
            "url": url,
            "error": None,
            "models_version": models_obj.get("version"),
            "models_date": models_obj.get("date"),
            "hub_version": hub_obj.get("version"),
        }
    except urllib.error.HTTPError as exc:
        return {
            "ok": False,
            "url": url,
            "error": redact_secrets(f"HTTP {exc.code}: {exc.reason}"),
            "models_version": None,
            "models_date": None,
            "hub_version": None,
        }
    except urllib.error.URLError as exc:
        return {
            "ok": False,
            "url": url,
            "error": redact_secrets(f"Network error: {exc.reason}"),
            "models_version": None,
            "models_date": None,
            "hub_version": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "url": url,
            "error": redact_secrets(f"{type(exc).__name__}: {exc}"),
            "models_version": None,
            "models_date": None,
            "hub_version": None,
        }


def inspect_api_models() -> dict[str, Any]:
    paid_key, paid_source = get_api_key("paid")
    free_key, free_source = get_api_key("free")

    configured_tiers: list[tuple[str, str, str]] = []
    if paid_key:
        configured_tiers.append(("paid", paid_key, paid_source))
    if free_key:
        configured_tiers.append(("free", free_key, free_source))

    if not configured_tiers:
        return {
            "checked": False,
            "reason": "No GEMINI_API_KEY_PAID or GEMINI_API_KEY_FREE configured.",
            "tiers_checked": [],
            "errors": [],
            "api_models_count": 0,
            "new_candidates": [],
            "missing_from_api": [],
        }

    try:
        from google import genai
    except ImportError as exc:
        return {
            "checked": False,
            "reason": redact_secrets(f"google-genai SDK not installed: {exc}"),
            "tiers_checked": [],
            "errors": [],
            "api_models_count": 0,
            "new_candidates": [],
            "missing_from_api": [],
        }

    allowed_raw = set(ALL_ALLOWED_MODELS)
    allowed_normalized = {_normalize_model_id(m) for m in ALL_ALLOWED_MODELS}

    discovered_raw: set[str] = set()
    discovered_normalized: set[str] = set()
    tiers_checked: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen_keys: set[str] = set()

    for tier_name, secret_key, source_label in configured_tiers:
        if secret_key in seen_keys:
            tiers_checked.append(
                {
                    "tier": tier_name,
                    "source": source_label,
                    "status": "deduplicated_same_key",
                }
            )
            continue
        seen_keys.add(secret_key)
        try:
            client = genai.Client(api_key=secret_key)
            tier_count = 0
            for model in client.models.list():
                raw_name = str(getattr(model, "name", "") or "").strip()
                if not raw_name:
                    continue
                discovered_raw.add(raw_name)
                discovered_normalized.add(_normalize_model_id(raw_name))
                tier_count += 1
            tiers_checked.append(
                {
                    "tier": tier_name,
                    "source": source_label,
                    "status": "ok",
                    "models_returned": tier_count,
                }
            )
        except Exception as exc:
            errors.append(
                {
                    "tier": tier_name,
                    "source": source_label,
                    "error": redact_secrets(f"{type(exc).__name__}: {exc}"),
                }
            )

    if not any(t.get("status") == "ok" for t in tiers_checked):
        return {
            "checked": False,
            "reason": "API models.list() failed for all configured keys.",
            "tiers_checked": tiers_checked,
            "errors": errors,
            "api_models_count": 0,
            "new_candidates": [],
            "missing_from_api": [],
        }

    new_candidates_set: set[str] = set()
    for raw_name in discovered_raw:
        norm_name = _normalize_model_id(raw_name)
        if raw_name in allowed_raw or norm_name in allowed_normalized:
            continue
        if _CANDIDATE_MODEL_RE.search(norm_name):
            new_candidates_set.add(norm_name)

    missing_from_api = sorted(
        allowed_model
        for allowed_model in ALL_ALLOWED_MODELS
        if allowed_model not in discovered_raw
        and _normalize_model_id(allowed_model) not in discovered_normalized
    )

    return {
        "checked": True,
        "reason": None,
        "tiers_checked": tiers_checked,
        "errors": errors,
        "api_models_count": len(discovered_normalized),
        "new_candidates": sorted(new_candidates_set),
        "missing_from_api": missing_from_api,
    }


def build_report() -> dict[str, Any]:
    return {
        "notice": REMINDER_MESSAGE,
        "releases": fetch_releases_info(),
        "api_diff": inspect_api_models(),
    }


def render_human_report(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("=== Google AI Router 模型與版本差異檢查 (純唯讀 / 零成本) ===")
    lines.append(f"提醒：{report['notice']}")
    lines.append("")

    rel = report["releases"]
    lines.append("[1] Antigravity Releases (https://antigravity.google/api/releases.json)")
    if rel["ok"]:
        lines.append(f"  - models.version : {rel.get('models_version') or '(未提供)'}")
        lines.append(f"  - models.date    : {rel.get('models_date') or '(未提供)'}")
        lines.append(f"  - hub.version    : {rel.get('hub_version') or '(未提供)'}")
    else:
        lines.append(f"  - 抓取失敗（已優雅略過）：{rel.get('error')}")
    lines.append("")

    api = report["api_diff"]
    lines.append("[2] Gemini API models.list() 白名單比對 (零成本端點)")
    if not api["checked"]:
        lines.append(f"  - 未執行比對：{api.get('reason')}")
        for err in api.get("errors", []):
            lines.append(f"  - [{err['tier']} / {err['source']}] 錯誤：{err['error']}")
    else:
        tier_desc = ", ".join(
            f"{t['tier']}({t['source']}:{t['status']})" for t in api.get("tiers_checked", [])
        )
        lines.append(f"  - 已檢查金鑰層級：{tier_desc}")
        lines.append(f"  - API 回傳模型總數：{api['api_models_count']}")
        for err in api.get("errors", []):
            lines.append(f"  - [{err['tier']} / {err['source']}] 錯誤：{err['error']}")

        new_candidates = api.get("new_candidates", [])
        lines.append(
            "  - 新候選模型（API 有出現、不在 ALL_ALLOWED_MODELS，且符合 "
            "gemini-4* / gemini-helium* / gemini-decision* / nano-banana* / deep-research*）："
        )
        if new_candidates:
            for m in new_candidates:
                lines.append(f"      + {m}")
        else:
            lines.append("      (無新增候選模型)")

        missing = api.get("missing_from_api", [])
        lines.append(
            "  - 已在 ALL_ALLOWED_MODELS 中但 API 未回傳（請人工確認是否退役或僅限特定端點）："
        )
        if missing:
            for m in missing:
                lines.append(f"      ? {m}")
        else:
            lines.append("      (全部白名單模型皆有回傳)")

    lines.append("")
    lines.append(f"※ {report['notice']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="Read-only, zero-cost checker for Antigravity releases and Gemini model list drift."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output structured JSON instead of human-readable text.",
    )
    args = parser.parse_args(argv)

    report = build_report()
    if args.json:
        output = json.dumps(report, ensure_ascii=False, indent=2)
    else:
        output = render_human_report(report)

    print(redact_secrets(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
