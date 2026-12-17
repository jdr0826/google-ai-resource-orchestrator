"""Official Gemini File Search (Managed RAG) & legal/academic citation audit engine."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from router_mcp.config_store import (
    OFFICIAL_EMBEDDING_MODEL,
    OFFICIAL_TEXT_MODELS,
    estimate_cost_twd,
    get_api_key,
    get_default_client,
    get_gateway_dir,
    load_budget_config,
    load_rag_stores,
    redact_obj,
    redact_secrets,
    resolve_jailed_path,
    save_rag_stores,
    utc_now_iso,
    validate_model_id,
)
from router_mcp.ledger import BudgetLedger


def extract_http_limit_code(exc: BaseException) -> int | None:
    """Detect HTTP 402 or 429 from google-genai APIError or generic exception."""
    for attr in ("code", "status_code", "http_status"):
        val = getattr(exc, attr, None)
        if isinstance(val, int) and val in (402, 429):
            return val
    resp = getattr(exc, "response", None)
    if resp is not None:
        sc = getattr(resp, "status_code", None)
        if isinstance(sc, int) and sc in (402, 429):
            return sc
    msg = str(exc)
    if "402" in msg or "PAYMENT_REQUIRED" in msg.upper():
        return 402
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg.upper() or "RATE_LIMIT" in msg.upper():
        return 429
    return None


def _default_genai_client(api_key: str, *, api_version: str | None = None) -> Any:
    from google import genai

    if api_version:
        return genai.Client(api_key=api_key, http_options={"api_version": api_version})
    return genai.Client(api_key=api_key)


def _get_attr_or_key(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def extract_usage_tokens(response: Any) -> tuple[int, int]:
    """Extract (input_tokens, output_tokens) across Interactions API & generate_content responses."""
    usage = _get_attr_or_key(response, "usage") or _get_attr_or_key(response, "usage_metadata")
    if usage is None:
        return 0, 0
    in_tok = (
        _get_attr_or_key(usage, "total_input_tokens")
        or _get_attr_or_key(usage, "input_tokens")
        or _get_attr_or_key(usage, "prompt_token_count")
        or 0
    )
    out_tok = (
        _get_attr_or_key(usage, "total_output_tokens")
        or _get_attr_or_key(usage, "output_tokens")
        or _get_attr_or_key(usage, "candidates_token_count")
        or 0
    )
    return max(0, int(in_tok)), max(0, int(out_tok))


def extract_grounding_citations(response: Any) -> list[dict[str, Any]]:
    """Extract verbatim quotes, source titles, and page/section references from grounding_metadata or steps."""
    citations: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def _add(source: str, title: str, page: str, quote: str) -> None:
        s_source = redact_secrets(str(source or "")).strip()
        s_title = redact_secrets(str(title or "")).strip()
        s_page = redact_secrets(str(page or "")).strip()
        s_quote = redact_secrets(str(quote or "")).strip()
        if not any((s_source, s_title, s_quote)):
            return
        sig = (s_source, s_title, s_quote[:160])
        if sig in seen:
            return
        seen.add(sig)
        citations.append(
            {
                "index": len(citations) + 1,
                "source": s_source or s_title,
                "title": s_title or s_source,
                "page": s_page,
                "verbatim_quote": s_quote,
            }
        )

    def _parse_grounding_meta(gm: Any) -> None:
        if not gm:
            return
        chunks = _get_attr_or_key(gm, "grounding_chunks") or []
        for ch in chunks:
            rc = _get_attr_or_key(ch, "retrieved_context") or ch
            title = _get_attr_or_key(rc, "title") or _get_attr_or_key(rc, "document_name") or ""
            uri = _get_attr_or_key(rc, "uri") or _get_attr_or_key(rc, "file_search_store") or ""
            text = _get_attr_or_key(rc, "text") or _get_attr_or_key(rc, "snippet") or ""
            page = (
                _get_attr_or_key(rc, "page")
                or _get_attr_or_key(rc, "page_number")
                or _get_attr_or_key(rc, "page_span")
                or ""
            )
            _add(uri or title, title, page, text)

        supports = _get_attr_or_key(gm, "grounding_supports") or []
        for sup in supports:
            seg = _get_attr_or_key(sup, "segment")
            seg_text = _get_attr_or_key(seg, "text") or ""
            indices = _get_attr_or_key(sup, "grounding_chunk_indices") or []
            if seg_text and not citations:
                _add(f"chunk:{indices}", "", "", seg_text)

    # 1. Direct grounding_metadata on response
    _parse_grounding_meta(_get_attr_or_key(response, "grounding_metadata"))

    # 2. generate_content candidates[i].grounding_metadata
    candidates = _get_attr_or_key(response, "candidates") or []
    for cand in candidates:
        _parse_grounding_meta(_get_attr_or_key(cand, "grounding_metadata"))

    # 3. Interactions API steps (file_search_result / model_output annotations)
    steps = _get_attr_or_key(response, "steps") or []
    for step in steps:
        _parse_grounding_meta(_get_attr_or_key(step, "grounding_metadata"))
        stype = str(_get_attr_or_key(step, "type") or "")
        if stype == "file_search_result":
            results = (
                _get_attr_or_key(step, "result")
                or _get_attr_or_key(step, "results")
                or _get_attr_or_key(step, "chunks")
                or []
            )
            if isinstance(results, dict):
                results = [results]
            for item in results:
                title = _get_attr_or_key(item, "title") or _get_attr_or_key(item, "file_name") or ""
                src = _get_attr_or_key(item, "uri") or _get_attr_or_key(item, "source") or title
                page = _get_attr_or_key(item, "page") or _get_attr_or_key(item, "page_number") or ""
                quote = _get_attr_or_key(item, "text") or _get_attr_or_key(item, "content") or ""
                _add(src, title, page, quote)
        content_items = _get_attr_or_key(step, "content") or []
        for citem in content_items:
            anns = _get_attr_or_key(citem, "annotations") or []
            for ann in anns:
                title = _get_attr_or_key(ann, "title") or _get_attr_or_key(ann, "source") or ""
                page = _get_attr_or_key(ann, "page") or _get_attr_or_key(ann, "page_number") or ""
                quote = _get_attr_or_key(ann, "quote") or _get_attr_or_key(ann, "text") or ""
                _add(_get_attr_or_key(ann, "uri") or title, title, page, quote)

    return citations


def _extract_response_text(response: Any) -> str:
    text = _get_attr_or_key(response, "output_text")
    if isinstance(text, str) and text.strip():
        return text
    text = _get_attr_or_key(response, "text")
    if isinstance(text, str) and text.strip():
        return text
    steps = _get_attr_or_key(response, "steps") or []
    parts: list[str] = []
    for st in steps:
        if _get_attr_or_key(st, "type") == "model_output":
            for item in _get_attr_or_key(st, "content") or []:
                t = _get_attr_or_key(item, "text")
                if isinstance(t, str):
                    parts.append(t)
    return "\n".join(parts).strip()


def _wait_operation(client: Any, op: Any, max_polls: int = 30) -> Any:
    """Poll long-running file search upload operation cleanly if .done is False."""
    if op is None:
        return op
    polls = 0
    while getattr(op, "done", True) is False and polls < max_polls:
        polls += 1
        ops_svc = getattr(client, "operations", None)
        if ops_svc is None or not hasattr(ops_svc, "get"):
            break
        time.sleep(1.0)
        op = ops_svc.get(op)
    return op


def manage_rag_store(
    action: str,
    store_name: str = "",
    files: list[str] | None = None,
    display_name: str | None = None,
    *,
    client_name: str | None = None,
    role: str = "rag_librarian",
    gateway_dir: str | Path | None = None,
    workspace_root: str | Path | None = None,
    client_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Manage official Gemini File Search Stores with models/gemini-embedding-2 and local registry."""
    gw = get_gateway_dir(gateway_dir)
    ledger = BudgetLedger(gateway_dir=gw)
    stores = load_rag_stores(gw)
    act = (action or "").strip().lower()
    caller = client_name or get_default_client()

    if act in ("list", "status"):
        if store_name:
            entry = stores.get(store_name)
            return redact_obj(
                {
                    "ok": True,
                    "action": act,
                    "store_name": store_name,
                    "exists": entry is not None,
                    "store": entry,
                    "embedding_model": OFFICIAL_EMBEDDING_MODEL,
                }
            )
        return redact_obj(
            {
                "ok": True,
                "action": act,
                "count": len(stores),
                "stores": stores,
                "embedding_model": OFFICIAL_EMBEDDING_MODEL,
            }
        )

    if not store_name or not store_name.strip():
        raise ValueError("store_name is required for create/upload/delete actions.")
    clean_store = store_name.strip()

    if act not in ("create", "upload", "delete"):
        raise ValueError(f"Unsupported action '{act}'. Expected: list, status, create, upload, delete.")

    # Validate files via PathJail BEFORE touching API or keys
    jailed_files: list[Path] = []
    if act == "upload":
        if not files:
            raise ValueError("files list is required for action='upload'.")
        for raw_f in files:
            jailed_files.append(
                resolve_jailed_path(raw_f, workspace_root=workspace_root, must_exist=True)
            )

    api_key, _src = get_api_key("paid", gw)
    if not api_key and client_factory is None:
        return {
            "ok": False,
            "error": "GEMINI_API_KEY_PAID is not configured. Run scripts/setup_api_keys.ps1 first.",
            "action": act,
            "store_name": clean_store,
        }

    factory = client_factory or _default_genai_client
    genai_client = factory(api_key or "injected-mock-key")
    cfg = load_budget_config(gw)
    usd_to_twd = float(cfg.get("usd_to_twd", 33.0))

    if act == "create":
        if clean_store in stores and stores[clean_store].get("remote_name"):
            return redact_obj(
                {
                    "ok": True,
                    "action": "create",
                    "already_exists": True,
                    "store_name": clean_store,
                    "store": stores[clean_store],
                }
            )
        try:
            created = genai_client.file_search_stores.create(
                config={
                    "display_name": display_name or clean_store,
                    "embedding_model": OFFICIAL_EMBEDDING_MODEL,
                }
            )
        except Exception as exc:
            code = extract_http_limit_code(exc)
            if code in (402, 429):
                alert = ledger.record_http_limit_alert(
                    code=code,
                    model=OFFICIAL_EMBEDDING_MODEL,
                    tool="google_rag_store_manage",
                    message=str(exc),
                    client=caller,
                    role=role,
                    branch="rag_evidence",
                )
                return redact_obj({"ok": False, "error": f"HTTP {code} immediate halt (no retry).", "http_alert": alert})
            raise

        remote_name = str(_get_attr_or_key(created, "name") or f"fileSearchStores/{clean_store}")
        now = utc_now_iso()
        stores[clean_store] = {
            "store_name": clean_store,
            "remote_name": remote_name,
            "display_name": display_name or clean_store,
            "embedding_model": OFFICIAL_EMBEDDING_MODEL,
            "files": [],
            "created_at": now,
            "updated_at": now,
        }
        save_rag_stores(stores, gw)
        ledger.record_event(
            client=caller,
            role=role,
            tool="google_rag_store_manage",
            branch="rag_evidence",
            model=OFFICIAL_EMBEDDING_MODEL,
            est_twd=0.0,
            status="ok",
            note=f"Created File Search store {clean_store} -> {remote_name}",
        )
        return redact_obj({"ok": True, "action": "create", "store": stores[clean_store]})

    if act == "upload":
        total_bytes = sum(p.stat().st_size for p in jailed_files)
        est_tokens = max(1000, int(total_bytes / 3))
        est_twd = estimate_cost_twd(OFFICIAL_EMBEDDING_MODEL, est_tokens, 0, usd_to_twd)
        ledger.check_pre_call_budget(
            estimated_twd=est_twd,
            client=caller,
            role=role,
            tool="google_rag_store_manage",
            branch="rag_evidence",
            model=OFFICIAL_EMBEDDING_MODEL,
        )

        # Ensure store exists
        if clean_store not in stores or not stores[clean_store].get("remote_name"):
            created_res = manage_rag_store(
                "create",
                clean_store,
                display_name=display_name or clean_store,
                client_name=caller,
                role=role,
                gateway_dir=gw,
                workspace_root=workspace_root,
                client_factory=lambda _k, **_kw: genai_client,
            )
            if not created_res.get("ok"):
                return created_res
            stores = load_rag_stores(gw)

        remote_name = stores[clean_store]["remote_name"]
        uploaded_names: list[str] = []
        for fpath in jailed_files:
            try:
                op = genai_client.file_search_stores.upload_to_file_search_store(
                    file_search_store_name=remote_name,
                    file=str(fpath),
                    config={"display_name": fpath.name},
                )
                _wait_operation(genai_client, op)
            except Exception as exc:
                code = extract_http_limit_code(exc)
                if code in (402, 429):
                    alert = ledger.record_http_limit_alert(
                        code=code,
                        model=OFFICIAL_EMBEDDING_MODEL,
                        tool="google_rag_store_manage",
                        message=str(exc),
                        client=caller,
                        role=role,
                        branch="rag_evidence",
                    )
                    return redact_obj(
                        {"ok": False, "error": f"HTTP {code} immediate halt (no retry).", "http_alert": alert}
                    )
                raise
            uploaded_names.append(fpath.name)
            existing_files = stores[clean_store].setdefault("files", [])
            if fpath.name not in existing_files:
                existing_files.append(fpath.name)

        stores[clean_store]["updated_at"] = utc_now_iso()
        save_rag_stores(stores, gw)
        ledger.record_event(
            client=caller,
            role=role,
            tool="google_rag_store_manage",
            branch="rag_evidence",
            model=OFFICIAL_EMBEDDING_MODEL,
            input_tokens=est_tokens,
            output_tokens=0,
            est_twd=est_twd,
            status="ok",
            note=f"Uploaded {len(uploaded_names)} file(s) to {clean_store}",
        )
        return redact_obj(
            {
                "ok": True,
                "action": "upload",
                "store_name": clean_store,
                "remote_name": remote_name,
                "uploaded_files": uploaded_names,
                "estimated_index_tokens": est_tokens,
                "est_twd": est_twd,
                "store": stores[clean_store],
            }
        )

    # act == "delete"
    entry = stores.get(clean_store)
    remote_name = entry["remote_name"] if entry else clean_store
    try:
        genai_client.file_search_stores.delete(name=remote_name)
    except Exception as exc:
        code = extract_http_limit_code(exc)
        if code in (402, 429):
            alert = ledger.record_http_limit_alert(
                code=code,
                model=OFFICIAL_EMBEDDING_MODEL,
                tool="google_rag_store_manage",
                message=str(exc),
                client=caller,
                role=role,
                branch="rag_evidence",
            )
            return redact_obj({"ok": False, "error": f"HTTP {code} immediate halt (no retry).", "http_alert": alert})
        raise

    stores.pop(clean_store, None)
    save_rag_stores(stores, gw)
    ledger.record_event(
        client=caller,
        role=role,
        tool="google_rag_store_manage",
        branch="rag_evidence",
        model=OFFICIAL_EMBEDDING_MODEL,
        est_twd=0.0,
        status="ok",
        note=f"Deleted File Search store {clean_store} ({remote_name})",
    )
    return redact_obj({"ok": True, "action": "delete", "store_name": clean_store, "remote_name": remote_name})


def run_rag_audit(
    store_name: str,
    query: str,
    target_file: str | None = None,
    rubric: str | None = None,
    model: str = "gemini-4-neon",
    output_file: str | None = None,
    client: str | None = None,
    role: str = "legal_auditor",
    *,
    gateway_dir: str | Path | None = None,
    workspace_root: str | Path | None = None,
    client_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run evidence-backed legal/academic RAG audit with verbatim quotes & grounding citations."""
    validated_model = validate_model_id(model, allowed=OFFICIAL_TEXT_MODELS)
    gw = get_gateway_dir(gateway_dir)
    ledger = BudgetLedger(gateway_dir=gw)
    caller = client or get_default_client()

    target_excerpt = ""
    target_label = ""
    if target_file:
        jailed_target = resolve_jailed_path(target_file, workspace_root=workspace_root, must_exist=True)
        raw_text = jailed_target.read_text(encoding="utf-8", errors="replace")
        target_excerpt = raw_text[:80_000]
        target_label = str(jailed_target)

    jailed_output: Path | None = None
    if output_file:
        jailed_output = resolve_jailed_path(output_file, workspace_root=workspace_root, for_write=True)

    stores = load_rag_stores(gw)
    clean_store = (store_name or "").strip()
    if clean_store in stores and stores[clean_store].get("remote_name"):
        remote_store_name = stores[clean_store]["remote_name"]
    elif clean_store.startswith("fileSearchStores/"):
        remote_store_name = clean_store
    else:
        raise ValueError(
            f"RAG store '{clean_store}' not found in local registry ({gw / 'rag_stores.json'}). "
            "Create/upload it first with google_rag_store_manage."
        )

    rubric_block = f"\n\n### 審查標準 / Rubric\n{rubric.strip()}" if rubric else ""
    target_block = (
        f"\n\n### 待審文件內容 ({target_label})\n```text\n{target_excerpt}\n```" if target_excerpt else ""
    )
    audit_prompt = (
        "請擔任嚴謹的法規與學術論文實證查核員，必須完全根據 File Search 檢索到的原文進行審查：\n"
        "1. 每一項符合／不符合／待確認判定，皆須附上【原文逐字引述】、【來源檔名】與【條號／頁碼】。\n"
        "2. 嚴禁編造未檢索到的法條、文獻或頁碼；若知識庫查無依據請明確標註「知識庫未檢索到相關依據」。\n"
        "3. 請以結構化 Markdown 表格呈現逐條稽核結果與具體修訂建議。\n\n"
        f"### 查核指令\n{query.strip()}"
        f"{rubric_block}"
        f"{target_block}"
    )

    cfg = load_budget_config(gw)
    usd_to_twd = float(cfg.get("usd_to_twd", 33.0))
    est_in = max(1500, int(len(audit_prompt) / 3) + 2500)
    est_out = 2500
    pre_est_twd = estimate_cost_twd(validated_model, est_in, est_out, usd_to_twd)
    ledger.check_pre_call_budget(
        estimated_twd=pre_est_twd,
        client=caller,
        role=role,
        tool="google_rag_audit",
        branch="rag_evidence",
        model=validated_model,
    )

    api_key, _src = get_api_key("paid", gw)
    if not api_key and client_factory is None:
        return {
            "ok": False,
            "error": "GEMINI_API_KEY_PAID is not configured. Run scripts/setup_api_keys.ps1 first.",
        }

    factory = client_factory or _default_genai_client
    genai_client = factory(api_key or "injected-mock-key")

    try:
        if hasattr(genai_client, "interactions") and hasattr(genai_client.interactions, "create"):
            response = genai_client.interactions.create(
                model=validated_model,
                input=audit_prompt,
                tools=[
                    {
                        "type": "file_search",
                        "file_search_store_names": [remote_store_name],
                    }
                ],
            )
        else:
            from google.genai import types as gtypes

            response = genai_client.models.generate_content(
                model=validated_model,
                contents=audit_prompt,
                config=gtypes.GenerateContentConfig(
                    tools=[
                        gtypes.Tool(
                            file_search=gtypes.FileSearch(
                                file_search_store_names=[remote_store_name]
                            )
                        )
                    ]
                ),
            )
    except Exception as exc:
        code = extract_http_limit_code(exc)
        if code in (402, 429):
            alert = ledger.record_http_limit_alert(
                code=code,
                model=validated_model,
                tool="google_rag_audit",
                message=str(exc),
                client=caller,
                role=role,
                branch="rag_evidence",
            )
            return redact_obj(
                {"ok": False, "error": f"HTTP {code} immediate halt (no retry / no key rotation).", "http_alert": alert}
            )
        raise

    report_text = redact_secrets(_extract_response_text(response))
    citations = extract_grounding_citations(response)
    in_tok, out_tok = extract_usage_tokens(response)
    if in_tok == 0 and out_tok == 0:
        in_tok = est_in
        out_tok = max(300, int(len(report_text) / 3))
    actual_twd = estimate_cost_twd(validated_model, in_tok, out_tok, usd_to_twd)

    written_path = ""
    if jailed_output is not None:
        citation_lines = [
            f"- [{c['index']}] **{c['title'] or c['source']}**"
            + (f" (p.{c['page']})" if c["page"] else "")
            + (f": > {c['verbatim_quote']}" if c["verbatim_quote"] else "")
            for c in citations
        ]
        citations_section = (
            "\n\n---\n\n## Grounding Citations（原文檢索引註）\n" + "\n".join(citation_lines)
            if citation_lines
            else "\n\n---\n\n## Grounding Citations（原文檢索引註）\n（模型回應未附帶額外 grounding_chunks）"
        )
        jailed_output.write_text(report_text + citations_section + "\n", encoding="utf-8")
        written_path = str(jailed_output)

    ledger.record_event(
        client=caller,
        role=role,
        tool="google_rag_audit",
        branch="rag_evidence",
        model=validated_model,
        input_tokens=in_tok,
        output_tokens=out_tok,
        est_twd=actual_twd,
        status="ok",
        output_file=written_path,
        note=f"RAG audit store={clean_store}, citations={len(citations)}",
    )

    return redact_obj(
        {
            "ok": True,
            "store_name": clean_store,
            "remote_store_name": remote_store_name,
            "model": validated_model,
            "report": report_text,
            "citations": citations,
            "citation_count": len(citations),
            "usage": {"input_tokens": in_tok, "output_tokens": out_tok, "est_twd": actual_twd},
            "output_file": written_path,
        }
    )
