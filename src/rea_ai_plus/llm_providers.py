"""Multi-provider LLM client & MCP tool-calling agent loop for Rea Ai Plus.

Features:
- True token-by-token SSE streaming (OpenAI/3rd-party, Google Gemini v1beta, Anthropic Messages)
  with seamless fallback to unary JSON responses
- Automatic model discovery (`GET /models`) for 3rd-party & official APIs
- Compact cross-turn acoustic measurement memory so the AI retains exact Hz/LUFS/dB data
- Safe Mode interactive user confirmation gate before destructive/heavy REAPER operations
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
import time
from typing import Any
import uuid

import httpx

from .mcp_bridge import ReaMCPHost, load_system_prompt


MAX_TOOL_ROUNDS = 12

DESTRUCTIVE_TOOLS = {"delete_track", "render_mix", "render_stems"}
DESTRUCTIVE_PROJECT_ACTIONS = {"new", "load"}


def requires_safe_mode_confirmation(tool_name: str, arguments: dict[str, Any]) -> bool:
    """Return True if a tool call modifies/deletes session data destructively or renders disk files."""
    if tool_name in DESTRUCTIVE_TOOLS:
        return True
    if tool_name == "manage_project":
        action = str(arguments.get("action") or "").strip().lower()
        return action in DESTRUCTIVE_PROJECT_ACTIONS
    return False


class ApprovalRegistry:
    """Coordinates live user confirmation prompts for Safe Mode destructive tool calls."""

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}
        self._decisions: dict[str, bool] = {}

    def create_pending(self) -> str:
        approval_id = f"appr_{uuid.uuid4().hex[:10]}"
        self._events[approval_id] = asyncio.Event()
        return approval_id

    def resolve(self, approval_id: str, approved: bool) -> bool:
        ev = self._events.get(approval_id)
        if ev is None:
            return False
        self._decisions[approval_id] = bool(approved)
        ev.set()
        return True

    async def wait_for_decision(self, approval_id: str, timeout_sec: float = 120.0) -> bool:
        ev = self._events.get(approval_id)
        if ev is None:
            return False
        try:
            await asyncio.wait_for(ev.wait(), timeout=timeout_sec)
            return self._decisions.get(approval_id, False)
        except asyncio.TimeoutError:
            return False
        finally:
            self._events.pop(approval_id, None)
            self._decisions.pop(approval_id, None)


def _compact_measurement_extract(tool_name: str, args: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    """Extract concise acoustic & DAW metrics for cross-turn memory without bloating tokens."""
    summary: dict[str, Any] = {"tool": tool_name, "args": args}
    if not isinstance(res, dict) or res.get("ok") is False:
        summary["error"] = res.get("error") if isinstance(res, dict) else str(res)
        return summary

    if tool_name == "analyze_track":
        target = res.get("post_fx") or res.get("pre_fx") or res.get("analysis") or {}
        levels = target.get("levels") or {}
        spec = target.get("spectrum_and_eq") or {}
        gate = target.get("noise_and_gate") or {}
        comp = target.get("dynamics_and_comp") or {}
        resonances = (spec.get("resonances") or [])[:4]
        summary["metrics"] = {
            "track": res.get("track") or args.get("track"),
            "stage": res.get("stage"),
            "integrated_lufs": levels.get("integrated_lufs"),
            "true_peak_dbtp": levels.get("true_peak_dbtp"),
            "rms_dbfs": levels.get("rms_dbfs"),
            "suggested_hpf_hz": spec.get("suggested_hpf_hz"),
            "low_mid_tilt_db": spec.get("low_mid_tilt_db"),
            "resonances": resonances,
            "gate_status": gate.get("gate_status"),
            "transient_to_body_db": comp.get("transient_to_body_db"),
        }
    elif tool_name == "analyze_master":
        ma = res.get("master_analysis") or {}
        summary["metrics"] = {
            "levels": ma.get("levels"),
            "stereo": ma.get("stereo"),
        }
    elif tool_name == "get_project_state":
        data = res.get("data") or {}
        tracks = data.get("tracks") or []
        summary["project"] = {
            "name": data.get("project_name"),
            "tempo_bpm": data.get("tempo_bpm"),
            "tracks": [
                {"index": t.get("index"), "name": t.get("name"), "volume_db": t.get("volume_db")}
                for t in tracks[:16]
                if isinstance(t, dict)
            ],
        }
    else:
        summary["ok"] = True
    return summary


def _build_history_content_with_tool_memory(msg: dict[str, Any]) -> str:
    """Combine assistant text with a compact digest of REAPER measurements from that turn."""
    base_text = (msg.get("content") or "").strip()
    tool_events = msg.get("tool_events") or []
    if msg.get("role") != "assistant" or not tool_events:
        return base_text

    digests = []
    for te in tool_events[:6]:
        if isinstance(te, dict) and te.get("name"):
            compact = _compact_measurement_extract(
                te["name"],
                te.get("arguments") or {},
                te.get("result") or {},
            )
            digests.append(compact)

    if not digests:
        return base_text
    raw_digest = json.dumps(digests, ensure_ascii=False)
    if len(raw_digest) > 1100:
        raw_digest = raw_digest[:1100] + "…"
    memory_note = f"\n\n[Memória Técnica MCP registrada neste turno: {raw_digest}]"
    return (base_text + memory_note).strip()


def _summarize_tool_result(tool_name: str, result: dict[str, Any]) -> str:
    """Create a concise human-readable preview line for the chat tool execution card."""
    if not isinstance(result, dict):
        return str(result)[:140]
    if result.get("cancelled_by_user"):
        return "Cancelado pelo usuário (Modo Seguro)"
    if result.get("ok") is False:
        return f"Erro: {result.get('error', 'Falha ao executar ferramenta')}"

    if tool_name == "reaper_status":
        if result.get("connected"):
            hb = result.get("heartbeat") or {}
            return f"REAPER conectado • {hb.get('project_name', 'Projeto')} ({hb.get('track_count', 0)} faixas)"
        return "REAPER / Bridge desconectado"

    if tool_name == "get_project_state":
        data = result.get("data") or {}
        tracks = data.get("tracks") or []
        return f"Projeto '{data.get('project_name', '')}' • {len(tracks)} faixa(s) • {data.get('tempo_bpm', '?')} BPM"

    if tool_name == "analyze_track":
        stage = result.get("stage", "")
        target = result.get("post_fx") or result.get("pre_fx") or result.get("analysis") or {}
        levels = target.get("levels") or {}
        lufs = levels.get("integrated_lufs")
        tp = levels.get("true_peak_dbtp")
        if lufs is not None and tp is not None:
            return f"Análise ({stage}) • {lufs:.1f} LUFS • True Peak {tp:.1f} dBTP"
        return f"Análise acústica concluída ({stage})"

    if tool_name == "analyze_master":
        analysis = result.get("master_analysis") or {}
        levels = analysis.get("levels") or {}
        lufs = levels.get("integrated_lufs")
        tp = levels.get("true_peak_dbtp")
        if lufs is not None and tp is not None:
            return f"Master • {lufs:.1f} LUFS • True Peak {tp:.1f} dBTP"
        return "Análise do Master concluída"

    return "Executado com sucesso no REAPER"


def _extract_http_error_from_bytes(status_code: int, reason: str, raw_bytes: bytes) -> str:
    text = raw_bytes.decode("utf-8", errors="ignore")
    try:
        body = json.loads(text)
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                msg = err.get("message") or json.dumps(err, ensure_ascii=False)
                return f"HTTP {status_code}: {msg}"
            if isinstance(err, str):
                return f"HTTP {status_code}: {err}"
            if "message" in body:
                return f"HTTP {status_code}: {body['message']}"
    except Exception:
        pass
    snippet = text[:300].strip()
    return f"HTTP {status_code}: {snippet or reason}"


def _extract_http_error(resp: httpx.Response) -> str:
    return _extract_http_error_from_bytes(resp.status_code, resp.reason_phrase, resp.content)


def _chunk_text_for_smooth_ui(text: str, chunk_size: int = 36) -> list[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


async def discover_provider_models(
    runtime_cfg: dict[str, Any],
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Fetch available model IDs directly from a provider's /models endpoint."""
    protocol = runtime_cfg["protocol"]
    base_url = runtime_cfg["base_url"].rstrip("/")
    api_key = (runtime_cfg.get("api_key") or "").strip()
    requires_key = bool(runtime_cfg.get("requires_api_key", True))
    extra_headers = dict(runtime_cfg.get("extra_headers") or {})

    if requires_key and not api_key:
        return {"ok": False, "error": "Informe a API Key antes de buscar a lista de modelos."}

    owns_client = http_client is None
    client = http_client if http_client is not None else httpx.AsyncClient(timeout=20.0)
    try:
        url = f"{base_url}/models"
        if protocol == "gemini":
            headers = {"x-goog-api-key": api_key, **extra_headers}
            resp = await client.get(url, headers=headers)
            if resp.status_code >= 400:
                return {"ok": False, "error": _extract_http_error(resp)}
            data = resp.json()
            models: list[str] = []
            for item in data.get("models") or []:
                if not isinstance(item, dict):
                    continue
                methods = item.get("supportedGenerationMethods") or ["generateContent"]
                if "generateContent" not in methods:
                    continue
                name = str(item.get("name") or "").removeprefix("models/").strip()
                if name:
                    models.append(name)
        elif protocol == "anthropic":
            headers = {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                **extra_headers,
            }
            resp = await client.get(url, headers=headers)
            if resp.status_code >= 400:
                return {"ok": False, "error": _extract_http_error(resp)}
            data = resp.json()
            models = [
                str(item["id"]).strip()
                for item in (data.get("data") or [])
                if isinstance(item, dict) and item.get("id")
            ]
        else:
            headers = {**extra_headers}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            resp = await client.get(url, headers=headers)
            if resp.status_code >= 400:
                return {"ok": False, "error": _extract_http_error(resp)}
            data = resp.json()
            items = data.get("data") if isinstance(data, dict) else None
            if items is None and isinstance(data, dict):
                items = data.get("models")
            models = []
            for item in items or []:
                if isinstance(item, dict):
                    mid = item.get("id") or item.get("name")
                    if mid:
                        models.append(str(mid).strip())
                elif isinstance(item, str) and item.strip():
                    models.append(item.strip())

        if not models:
            return {"ok": False, "error": "Nenhum modelo retornado pelo endpoint /models."}
        return {"ok": True, "models": models[:120], "count": len(models)}
    except httpx.RequestError as exc:
        return {"ok": False, "error": f"Falha ao conectar em {base_url}/models: {exc}"}
    finally:
        if owns_client:
            await client.aclose()


async def test_provider_connection(
    runtime_cfg: dict[str, Any],
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Validate API credentials, Base URL, protocol, and model with a lightweight request."""
    protocol = runtime_cfg["protocol"]
    base_url = runtime_cfg["base_url"].rstrip("/")
    api_key = (runtime_cfg.get("api_key") or "").strip()
    model = (runtime_cfg.get("model") or "").strip()
    requires_key = bool(runtime_cfg.get("requires_api_key", True))
    extra_headers = dict(runtime_cfg.get("extra_headers") or {})

    if requires_key and not api_key:
        return {
            "ok": False,
            "error": f"Informe a API Key para '{runtime_cfg.get('name', protocol)}'.",
        }
    if not model:
        return {"ok": False, "error": "Informe o nome do modelo para testar."}

    owns_client = http_client is None
    client = http_client if http_client is not None else httpx.AsyncClient(timeout=25.0)
    t0 = time.perf_counter()
    try:
        if protocol == "gemini":
            url = f"{base_url}/models/{model}:generateContent"
            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
                **extra_headers,
            }
            payload = {
                "contents": [{"role": "user", "parts": [{"text": "Responda apenas: OK"}]}],
                "generationConfig": {"maxOutputTokens": 16, "temperature": 0.0},
            }
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                return {"ok": False, "error": _extract_http_error(resp)}
            data = resp.json()
            parts = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
            reply = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip() or "OK"

        elif protocol == "anthropic":
            url = f"{base_url}/messages"
            headers = {
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                **extra_headers,
            }
            payload = {
                "model": model,
                "max_tokens": 24,
                "messages": [{"role": "user", "content": "Responda apenas: OK"}],
            }
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                return {"ok": False, "error": _extract_http_error(resp)}
            data = resp.json()
            blocks = data.get("content") or []
            reply = "".join(b.get("text", "") for b in blocks if isinstance(b, dict)).strip() or "OK"

        else:
            url = f"{base_url}/chat/completions"
            headers = {"Content-Type": "application/json", **extra_headers}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            if "openrouter.ai" in base_url:
                headers.setdefault("X-Title", "Rea Ai Plus")
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": "Responda apenas: OK"}],
                "max_tokens": 24,
            }
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                return {"ok": False, "error": _extract_http_error(resp)}
            data = resp.json()
            choice = (data.get("choices") or [{}])[0]
            reply = ((choice.get("message") or {}).get("content") or "OK").strip()

        elapsed_ms = round((time.perf_counter() - t0) * 1000)
        return {
            "ok": True,
            "latency_ms": elapsed_ms,
            "model": model,
            "reply": reply[:80],
        }
    except httpx.RequestError as exc:
        return {"ok": False, "error": f"Falha de conexão com {base_url}: {exc}"}
    finally:
        if owns_client:
            await client.aclose()


async def _execute_tool_with_safe_mode(
    *,
    tc_id: str,
    fn_name: str,
    parsed_args: dict[str, Any],
    mcp_host: ReaMCPHost,
    safe_mode: bool,
    approval_registry: ApprovalRegistry | None,
) -> AsyncIterator[dict[str, Any]]:
    """Yield tool_start (and optional tool_confirm_required), execute or cancel, and yield tool_end."""
    yield {
        "type": "tool_start",
        "id": tc_id,
        "name": fn_name,
        "arguments": parsed_args,
    }

    if safe_mode and approval_registry is not None and requires_safe_mode_confirmation(fn_name, parsed_args):
        approval_id = approval_registry.create_pending()
        yield {
            "type": "tool_confirm_required",
            "id": tc_id,
            "approval_id": approval_id,
            "name": fn_name,
            "arguments": parsed_args,
        }
        approved = await approval_registry.wait_for_decision(approval_id)
        if not approved:
            cancelled_res = {
                "ok": False,
                "cancelled_by_user": True,
                "error": f"O usuário recusou ou cancelou a ação '{fn_name}' no Modo Seguro.",
            }
            ev_record = {
                "id": tc_id,
                "name": fn_name,
                "arguments": parsed_args,
                "ok": False,
                "preview": _summarize_tool_result(fn_name, cancelled_res),
                "result": cancelled_res,
            }
            yield {"type": "tool_end", **ev_record}
            return

    result = await mcp_host.call_tool(fn_name, parsed_args)
    preview = _summarize_tool_result(fn_name, result)
    ok = result.get("ok", True) is not False
    ev_record = {
        "id": tc_id,
        "name": fn_name,
        "arguments": parsed_args,
        "ok": ok,
        "preview": preview,
        "result": result,
    }
    yield {"type": "tool_end", **ev_record}


async def run_agent_turn(
    *,
    runtime_cfg: dict[str, Any],
    history_messages: list[dict[str, Any]],
    user_message: str,
    mcp_host: ReaMCPHost,
    http_client: httpx.AsyncClient | None = None,
    approval_registry: ApprovalRegistry | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run an agentic chat turn with real SSE streaming, tool memory, and Safe Mode confirmation."""
    protocol = runtime_cfg["protocol"]
    requires_key = bool(runtime_cfg.get("requires_api_key", True))
    api_key = (runtime_cfg.get("api_key") or "").strip()
    safe_mode = bool(runtime_cfg.get("safe_mode", False))

    if requires_key and not api_key:
        yield {
            "type": "error",
            "error": (
                f"Nenhuma API Key configurada para **{runtime_cfg['name']}**. "
                "Clique em **APIs & Terceiros** no topo da tela para adicionar sua chave."
            ),
        }
        return

    system_prompt = load_system_prompt(
        runtime_cfg.get("custom_system_instructions", ""),
        language=runtime_cfg.get("language", "pt-BR"),
    )
    mcp_tools = await mcp_host.list_tools()

    owns_client = http_client is None
    client = http_client if http_client is not None else httpx.AsyncClient(timeout=180.0)

    try:
        if protocol == "gemini":
            async for ev in _run_gemini_loop(
                client=client,
                runtime_cfg=runtime_cfg,
                system_prompt=system_prompt,
                history_messages=history_messages,
                user_message=user_message,
                mcp_tools=mcp_tools,
                mcp_host=mcp_host,
                safe_mode=safe_mode,
                approval_registry=approval_registry,
            ):
                yield ev
        elif protocol == "anthropic":
            async for ev in _run_anthropic_loop(
                client=client,
                runtime_cfg=runtime_cfg,
                system_prompt=system_prompt,
                history_messages=history_messages,
                user_message=user_message,
                mcp_tools=mcp_tools,
                mcp_host=mcp_host,
                safe_mode=safe_mode,
                approval_registry=approval_registry,
            ):
                yield ev
        else:
            async for ev in _run_openai_compatible_loop(
                client=client,
                runtime_cfg=runtime_cfg,
                system_prompt=system_prompt,
                history_messages=history_messages,
                user_message=user_message,
                mcp_tools=mcp_tools,
                mcp_host=mcp_host,
                safe_mode=safe_mode,
                approval_registry=approval_registry,
            ):
                yield ev
    except httpx.RequestError as exc:
        yield {
            "type": "error",
            "error": f"Erro de rede ao conectar em `{runtime_cfg['base_url']}`: {exc}",
        }
    except Exception as exc:
        yield {
            "type": "error",
            "error": f"Erro inesperado durante a execução: {exc}",
        }
    finally:
        if owns_client:
            await client.aclose()


# =============================================================================
# 1. OpenAI & Third-Party OpenAI-Compatible Loop (True SSE + Unary Fallback)
# =============================================================================


async def _run_openai_compatible_loop(
    *,
    client: httpx.AsyncClient,
    runtime_cfg: dict[str, Any],
    system_prompt: str,
    history_messages: list[dict[str, Any]],
    user_message: str,
    mcp_tools: list[dict[str, Any]],
    mcp_host: ReaMCPHost,
    safe_mode: bool,
    approval_registry: ApprovalRegistry | None,
) -> AsyncIterator[dict[str, Any]]:
    base_url = runtime_cfg["base_url"].rstrip("/")
    url = f"{base_url}/chat/completions"
    api_key = (runtime_cfg.get("api_key") or "").strip()
    model = runtime_cfg["model"]
    extra_headers = dict(runtime_cfg.get("extra_headers") or {})

    headers = {"Content-Type": "application/json", **extra_headers}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if "openrouter.ai" in base_url:
        headers.setdefault("X-Title", "Rea Ai Plus")

    openai_tools = [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            },
        }
        for t in mcp_tools
    ]

    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for msg in history_messages[-24:]:
        role = msg.get("role")
        enriched = _build_history_content_with_tool_memory(msg)
        if role in ("user", "assistant") and enriched:
            messages.append({"role": role, "content": enriched})
    messages.append({"role": "user", "content": user_message})

    tools_enabled = True
    tool_events_recorded: list[dict[str, Any]] = []

    for _round in range(MAX_TOOL_ROUNDS):
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
        }
        if tools_enabled and openai_tools:
            payload["tools"] = openai_tools
            payload["tool_choice"] = "auto"

        content_text = ""
        tool_calls: list[dict[str, Any]] = []
        streamed_live_deltas = False
        retry_without_tools = False

        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code == 400 and tools_enabled:
                err_bytes = await resp.aread()
                if "tool" in err_bytes.decode("utf-8", errors="ignore").lower():
                    retry_without_tools = True
                else:
                    yield {
                        "type": "error",
                        "error": _extract_http_error_from_bytes(resp.status_code, resp.reason_phrase, err_bytes),
                    }
                    return
            elif resp.status_code >= 400:
                err_bytes = await resp.aread()
                yield {
                    "type": "error",
                    "error": _extract_http_error_from_bytes(resp.status_code, resp.reason_phrase, err_bytes),
                }
                return
            else:
                ctype = (resp.headers.get("content-type") or "").lower()
                if "text/event-stream" in ctype:
                    streamed_live_deltas = True
                    tc_accum: dict[int, dict[str, Any]] = {}
                    text_parts: list[str] = []

                    async for raw_line in resp.aiter_lines():
                        line = raw_line.strip()
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if not data_str or data_str == "[DONE]":
                            continue
                        try:
                            chunk_obj = json.loads(data_str)
                        except Exception:
                            continue
                        choice = (chunk_obj.get("choices") or [{}])[0]
                        delta = choice.get("delta") or {}

                        delta_txt = delta.get("content")
                        if delta_txt:
                            text_parts.append(delta_txt)
                            yield {"type": "text_delta", "delta": delta_txt}

                        for tc_delta in delta.get("tool_calls") or []:
                            idx = int(tc_delta.get("index", 0))
                            entry = tc_accum.setdefault(
                                idx,
                                {
                                    "id": "",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                },
                            )
                            if tc_delta.get("id"):
                                entry["id"] = tc_delta["id"]
                            fn_d = tc_delta.get("function") or {}
                            if fn_d.get("name"):
                                entry["function"]["name"] += fn_d["name"]
                            if fn_d.get("arguments"):
                                entry["function"]["arguments"] += fn_d["arguments"]

                    content_text = "".join(text_parts)
                    tool_calls = [tc_accum[k] for k in sorted(tc_accum.keys())]
                else:
                    raw_bytes = await resp.aread()
                    data = json.loads(raw_bytes.decode("utf-8"))
                    choice = (data.get("choices") or [{}])[0]
                    assistant_msg = choice.get("message") or {}
                    tool_calls = assistant_msg.get("tool_calls") or []
                    content_text = assistant_msg.get("content") or ""

        if retry_without_tools:
            tools_enabled = False
            continue

        if not tool_calls:
            if not streamed_live_deltas:
                for chunk in _chunk_text_for_smooth_ui(content_text):
                    yield {"type": "text_delta", "delta": chunk}
            yield {
                "type": "turn_complete",
                "content": content_text,
                "tool_events": tool_events_recorded,
            }
            return

        for tc in tool_calls:
            if not tc.get("id"):
                tc["id"] = f"call_{uuid.uuid4().hex[:8]}"

        messages.append(
            {
                "role": "assistant",
                "content": content_text if content_text else None,
                "tool_calls": tool_calls,
            }
        )

        for tc in tool_calls:
            tc_id = tc["id"]
            fn = tc.get("function") or {}
            fn_name = fn.get("name", "")
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                parsed_args = {}

            final_tool_res: dict[str, Any] = {}
            async for tev in _execute_tool_with_safe_mode(
                tc_id=tc_id,
                fn_name=fn_name,
                parsed_args=parsed_args,
                mcp_host=mcp_host,
                safe_mode=safe_mode,
                approval_registry=approval_registry,
            ):
                if tev["type"] == "tool_end":
                    final_tool_res = tev["result"]
                    rec = {k: v for k, v in tev.items() if k != "type"}
                    tool_events_recorded.append(rec)
                yield tev

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": json.dumps(final_tool_res, ensure_ascii=False),
                }
            )

    yield {
        "type": "turn_complete",
        "content": "Limite de etapas de ferramentas atingido nesta rodada.",
        "tool_events": tool_events_recorded,
    }


# =============================================================================
# 2. Google Gemini API (v1beta) Loop (True SSE + thoughtSignature + Fallback)
# =============================================================================


async def _run_gemini_loop(
    *,
    client: httpx.AsyncClient,
    runtime_cfg: dict[str, Any],
    system_prompt: str,
    history_messages: list[dict[str, Any]],
    user_message: str,
    mcp_tools: list[dict[str, Any]],
    mcp_host: ReaMCPHost,
    safe_mode: bool,
    approval_registry: ApprovalRegistry | None,
) -> AsyncIterator[dict[str, Any]]:
    base_url = runtime_cfg["base_url"].rstrip("/")
    model = runtime_cfg["model"]
    api_key = (runtime_cfg.get("api_key") or "").strip()
    extra_headers = dict(runtime_cfg.get("extra_headers") or {})

    url = f"{base_url}/models/{model}:streamGenerateContent?alt=sse"
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
        **extra_headers,
    }

    function_declarations = [
        {
            "name": t["name"],
            "description": t["description"],
            "parametersJsonSchema": t["parameters"],
        }
        for t in mcp_tools
    ]

    contents: list[dict[str, Any]] = []
    for msg in history_messages[-24:]:
        role = msg.get("role")
        enriched = _build_history_content_with_tool_memory(msg)
        if role in ("user", "assistant") and enriched:
            gemini_role = "user" if role == "user" else "model"
            contents.append({"role": gemini_role, "parts": [{"text": enriched}]})
    contents.append({"role": "user", "parts": [{"text": user_message}]})

    tool_events_recorded: list[dict[str, Any]] = []

    for _round in range(MAX_TOOL_ROUNDS):
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "tools": [{"functionDeclarations": function_declarations}],
        }

        collected_parts: list[dict[str, Any]] = []
        visible_texts: list[str] = []
        streamed_live = False

        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code >= 400:
                err_bytes = await resp.aread()
                yield {
                    "type": "error",
                    "error": _extract_http_error_from_bytes(resp.status_code, resp.reason_phrase, err_bytes),
                }
                return

            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/event-stream" in ctype:
                streamed_live = True
                async for raw_line in resp.aiter_lines():
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        frame_obj = json.loads(data_str)
                    except Exception:
                        continue
                    cands = frame_obj.get("candidates") or []
                    if not cands:
                        continue
                    parts = (cands[0].get("content") or {}).get("parts") or []
                    for p in parts:
                        if not isinstance(p, dict):
                            continue
                        collected_parts.append(p)
                        if "text" in p and not p.get("thought") and p["text"]:
                            visible_texts.append(p["text"])
                            yield {"type": "text_delta", "delta": p["text"]}
            else:
                raw_bytes = await resp.aread()
                data = json.loads(raw_bytes.decode("utf-8"))
                candidates = data.get("candidates") or []
                if not candidates:
                    yield {"type": "error", "error": "O modelo Gemini não retornou candidatos de resposta."}
                    return
                collected_parts = (candidates[0].get("content") or {}).get("parts") or []
                visible_texts = [
                    p.get("text", "")
                    for p in collected_parts
                    if isinstance(p, dict) and "text" in p and not p.get("thought")
                ]

        fn_calls = [p["functionCall"] for p in collected_parts if isinstance(p, dict) and "functionCall" in p]
        combined_text = "".join(visible_texts).strip()

        if not fn_calls:
            if not streamed_live:
                for chunk in _chunk_text_for_smooth_ui(combined_text):
                    yield {"type": "text_delta", "delta": chunk}
            yield {
                "type": "turn_complete",
                "content": combined_text,
                "tool_events": tool_events_recorded,
            }
            return

        contents.append({"role": "model", "parts": collected_parts})

        response_parts: list[dict[str, Any]] = []
        for fc in fn_calls:
            tc_id = f"gem_{uuid.uuid4().hex[:8]}"
            fn_name = fc.get("name", "")
            parsed_args = fc.get("args") or {}
            if not isinstance(parsed_args, dict):
                parsed_args = {}

            final_tool_res: dict[str, Any] = {}
            async for tev in _execute_tool_with_safe_mode(
                tc_id=tc_id,
                fn_name=fn_name,
                parsed_args=parsed_args,
                mcp_host=mcp_host,
                safe_mode=safe_mode,
                approval_registry=approval_registry,
            ):
                if tev["type"] == "tool_end":
                    final_tool_res = tev["result"]
                    rec = {k: v for k, v in tev.items() if k != "type"}
                    tool_events_recorded.append(rec)
                yield tev

            response_parts.append(
                {
                    "functionResponse": {
                        "name": fn_name,
                        "response": final_tool_res if isinstance(final_tool_res, dict) else {"result": final_tool_res},
                    }
                }
            )

        contents.append({"role": "user", "parts": response_parts})

    yield {
        "type": "turn_complete",
        "content": "Limite de etapas de ferramentas atingido nesta rodada.",
        "tool_events": tool_events_recorded,
    }


# =============================================================================
# 3. Anthropic Messages API Loop (True SSE + Unary Fallback)
# =============================================================================


async def _run_anthropic_loop(
    *,
    client: httpx.AsyncClient,
    runtime_cfg: dict[str, Any],
    system_prompt: str,
    history_messages: list[dict[str, Any]],
    user_message: str,
    mcp_tools: list[dict[str, Any]],
    mcp_host: ReaMCPHost,
    safe_mode: bool,
    approval_registry: ApprovalRegistry | None,
) -> AsyncIterator[dict[str, Any]]:
    base_url = runtime_cfg["base_url"].rstrip("/")
    url = f"{base_url}/messages"
    api_key = (runtime_cfg.get("api_key") or "").strip()
    model = runtime_cfg["model"]
    extra_headers = dict(runtime_cfg.get("extra_headers") or {})

    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        **extra_headers,
    }

    anthropic_tools = [
        {
            "name": t["name"],
            "description": t["description"],
            "input_schema": t["parameters"],
        }
        for t in mcp_tools
    ]

    messages: list[dict[str, Any]] = []
    for msg in history_messages[-24:]:
        role = msg.get("role")
        enriched = _build_history_content_with_tool_memory(msg)
        if role in ("user", "assistant") and enriched:
            messages.append({"role": role, "content": enriched})
    messages.append({"role": "user", "content": user_message})

    tool_events_recorded: list[dict[str, Any]] = []

    for _round in range(MAX_TOOL_ROUNDS):
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": 4096,
            "system": system_prompt,
            "messages": messages,
            "tools": anthropic_tools,
            "stream": True,
        }

        blocks: list[dict[str, Any]] = []
        streamed_live = False

        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code >= 400:
                err_bytes = await resp.aread()
                yield {
                    "type": "error",
                    "error": _extract_http_error_from_bytes(resp.status_code, resp.reason_phrase, err_bytes),
                }
                return

            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/event-stream" in ctype:
                streamed_live = True
                blocks_by_idx: dict[int, dict[str, Any]] = {}
                partial_json_by_idx: dict[int, str] = {}

                async for raw_line in resp.aiter_lines():
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        ev_obj = json.loads(data_str)
                    except Exception:
                        continue

                    ev_type = ev_obj.get("type")
                    if ev_type == "content_block_start":
                        idx = int(ev_obj.get("index", 0))
                        cb = dict(ev_obj.get("content_block") or {})
                        blocks_by_idx[idx] = cb
                        if cb.get("type") == "tool_use":
                            partial_json_by_idx[idx] = ""
                    elif ev_type == "content_block_delta":
                        idx = int(ev_obj.get("index", 0))
                        delta = ev_obj.get("delta") or {}
                        d_type = delta.get("type")
                        if d_type == "text_delta":
                            txt = delta.get("text") or ""
                            if txt:
                                entry = blocks_by_idx.setdefault(idx, {"type": "text", "text": ""})
                                entry["text"] = entry.get("text", "") + txt
                                yield {"type": "text_delta", "delta": txt}
                        elif d_type == "input_json_delta":
                            partial_json_by_idx[idx] = partial_json_by_idx.get(idx, "") + (delta.get("partial_json") or "")

                for idx in sorted(blocks_by_idx.keys()):
                    blk = blocks_by_idx[idx]
                    if blk.get("type") == "tool_use" and idx in partial_json_by_idx:
                        raw_j = partial_json_by_idx[idx].strip()
                        if raw_j:
                            try:
                                blk["input"] = json.loads(raw_j)
                            except Exception:
                                blk["input"] = {}
                    blocks.append(blk)
            else:
                raw_bytes = await resp.aread()
                data = json.loads(raw_bytes.decode("utf-8"))
                blocks = data.get("content") or []

        tool_uses = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"]
        text_blocks = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
        combined_text = "\n".join(t for t in text_blocks if t).strip()

        if not tool_uses:
            if not streamed_live:
                for chunk in _chunk_text_for_smooth_ui(combined_text):
                    yield {"type": "text_delta", "delta": chunk}
            yield {
                "type": "turn_complete",
                "content": combined_text,
                "tool_events": tool_events_recorded,
            }
            return

        messages.append({"role": "assistant", "content": blocks})

        tool_results_content: list[dict[str, Any]] = []
        for tu in tool_uses:
            tc_id = tu.get("id") or f"toolu_{uuid.uuid4().hex[:8]}"
            fn_name = tu.get("name", "")
            parsed_args = tu.get("input") or {}
            if not isinstance(parsed_args, dict):
                parsed_args = {}

            final_tool_res: dict[str, Any] = {}
            async for tev in _execute_tool_with_safe_mode(
                tc_id=tc_id,
                fn_name=fn_name,
                parsed_args=parsed_args,
                mcp_host=mcp_host,
                safe_mode=safe_mode,
                approval_registry=approval_registry,
            ):
                if tev["type"] == "tool_end":
                    final_tool_res = tev["result"]
                    rec = {k: v for k, v in tev.items() if k != "type"}
                    tool_events_recorded.append(rec)
                yield tev

            tool_results_content.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tc_id,
                    "content": json.dumps(final_tool_res, ensure_ascii=False),
                }
            )

        messages.append({"role": "user", "content": tool_results_content})

    yield {
        "type": "turn_complete",
        "content": "Limite de etapas de ferramentas atingido nesta rodada.",
        "tool_events": tool_events_recorded,
    }
