"""ASGI backend serving the Rea Ai Plus desktop UI, secured REST endpoints, and live SSE chat."""

from __future__ import annotations

from collections.abc import AsyncIterator
import hmac
import json
from pathlib import Path
import secrets
from typing import Any

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from . import APP_NAME, APP_VERSION
from .llm_providers import (
    ApprovalRegistry,
    discover_provider_models,
    run_agent_turn,
    test_provider_connection,
)
from .mcp_bridge import ReaMCPHost
from .storage import SUPPORTED_LANGUAGES, AppStorage
from .window_control import WindowPinController


ALLOWED_LOCAL_ORIGIN_PREFIXES = (
    "http://127.0.0.1",
    "http://localhost",
    "http://[::1]",
    "http://rea.local",
)


def _static_dir() -> Path:
    return Path(__file__).resolve().parent / "static"


def _sse_pack(payload: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


class LocalSessionSecurityMiddleware:
    """Zero-buffering pure ASGI middleware protecting /api/* against Cross-Origin Localhost CSRF."""

    def __init__(self, app: ASGIApp, session_token: str) -> None:
        self.app = app
        self.session_token = session_token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path", "").startswith("/api/"):
            req = Request(scope)
            origin = (req.headers.get("origin") or "").strip().lower()
            if origin and not origin.startswith(ALLOWED_LOCAL_ORIGIN_PREFIXES):
                resp = JSONResponse(
                    {"ok": False, "error": "Origem externa bloqueada por segurança local (CORS/CSRF)."},
                    status_code=403,
                )
                await resp(scope, receive, send)
                return

            provided = (
                req.headers.get("x-rea-token")
                or req.query_params.get("token")
                or ""
            ).strip()
            if not provided or not hmac.compare_digest(provided, self.session_token):
                resp = JSONResponse(
                    {"ok": False, "error": "Sessão local não autorizada (X-Rea-Token inválido ou ausente)."},
                    status_code=403,
                )
                await resp(scope, receive, send)
                return

        await self.app(scope, receive, send)


def create_web_app(
    storage: AppStorage | None = None,
    mcp_host: ReaMCPHost | None = None,
    http_client: httpx.AsyncClient | None = None,
    window_pin: WindowPinController | None = None,
    session_token: str | None = None,
) -> Starlette:
    """Create the Rea Ai Plus Starlette ASGI application."""
    store = storage if storage is not None else AppStorage()
    host = mcp_host if mcp_host is not None else ReaMCPHost()
    pin_ctrl = window_pin if window_pin is not None else WindowPinController()
    approvals = ApprovalRegistry()
    token = session_token if session_token else secrets.token_urlsafe(32)

    static_root = _static_dir()
    static_root.mkdir(parents=True, exist_ok=True)

    async def index_page(_request: Request) -> Response:
        raw_html = (static_root / "index.html").read_text(encoding="utf-8")
        meta_tag = f'<meta name="rea-session-token" content="{token}" />'
        injected = raw_html.replace("</head>", f"  {meta_tag}\n</head>", 1)
        return HTMLResponse(
            injected,
            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"},
        )

    async def api_bootstrap(_request: Request) -> JSONResponse:
        tools = await host.list_tools()
        reaper_info = await host.get_reaper_live_summary()
        convs = store.list_conversations()
        if not convs:
            store.create_conversation("Nova Sessão REAPER")
            convs = store.list_conversations()
        active_sel = store.get_active_selection()
        return JSONResponse(
            {
                "ok": True,
                "app_name": APP_NAME,
                "version": APP_VERSION,
                "language": active_sel["language"],
                "safe_mode": active_sel["safe_mode"],
                "pinned": pin_ctrl.pinned,
                "supported_languages": [
                    {"code": code, "label": label}
                    for code, label in SUPPORTED_LANGUAGES.items()
                ],
                "providers": store.list_providers(),
                "active": active_sel,
                "conversations": convs,
                "reaper": reaper_info,
                "tools_count": len(tools),
                "tools": [{"name": t["name"], "description": t["description"]} for t in tools],
            }
        )

    async def api_set_language(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            code = store.set_language(body.get("language") or "")
            return JSONResponse(
                {
                    "ok": True,
                    "language": code,
                    "active": store.get_active_selection(),
                }
            )
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    async def api_set_safe_mode(request: Request) -> JSONResponse:
        body = await request.json()
        enabled = store.set_safe_mode(bool(body.get("safe_mode", True)))
        return JSONResponse({"ok": True, "safe_mode": enabled})

    async def api_window_pin(request: Request) -> JSONResponse:
        if request.method == "GET":
            return JSONResponse({"ok": True, "pinned": pin_ctrl.pinned})
        body = await request.json()
        target_state = bool(body.get("pinned", not pin_ctrl.pinned))
        res = pin_ctrl.set_pinned(target_state)
        return JSONResponse(res)

    async def api_reaper_status(_request: Request) -> JSONResponse:
        summary = await host.get_reaper_live_summary()
        return JSONResponse({"ok": True, "reaper": summary})

    async def api_reaper_install_bridge(request: Request) -> JSONResponse:
        try:
            try:
                body = await request.json()
            except Exception:
                body = {}
            enable_autostart = bool(body.get("enable_autostart", True))
            res = host.install_lua_bridge_to_reaper(enable_autostart=enable_autostart)
            return JSONResponse(res)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)

    async def api_reaper_quick_action(request: Request) -> JSONResponse:
        body = await request.json()
        action = (body.get("action") or "").strip()
        if action == "undo":
            res = await host.call_tool("undo_redo", {"action": "undo"})
        elif action == "redo":
            res = await host.call_tool("undo_redo", {"action": "redo"})
        elif action in ("play", "stop", "pause"):
            res = await host.call_tool("transport_control", {"action": action})
        elif action == "save_snapshot":
            snap_name = (body.get("name") or "Snapshot Rea Ai Plus").strip()
            res = await host.call_tool("mix_snapshot", {"action": "save", "name": snap_name})
        else:
            return JSONResponse({"ok": False, "error": f"Ação rápida desconhecida: {action}"}, status_code=400)
        return JSONResponse(res)

    async def api_reaper_snapshots(request: Request) -> JSONResponse:
        if request.method == "GET":
            res = await host.call_tool("mix_snapshot", {"action": "list"})
            return JSONResponse(res)
        body = await request.json()
        action = (body.get("action") or "list").strip().lower()
        if action == "recall":
            action = "load"
        name = (body.get("name") or "").strip()
        args: dict[str, Any] = {"action": action}
        if name:
            args["name"] = name
        res = await host.call_tool("mix_snapshot", args)
        return JSONResponse(res)

    async def api_list_providers(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "ok": True,
                "providers": store.list_providers(),
                "active": store.get_active_selection(),
            }
        )

    async def api_upsert_provider(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
            provider = store.upsert_provider(payload)
            return JSONResponse(
                {
                    "ok": True,
                    "provider": provider,
                    "providers": store.list_providers(),
                    "active": store.get_active_selection(),
                }
            )
        except (ValueError, KeyError) as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    async def api_delete_provider(request: Request) -> JSONResponse:
        pid = request.path_params["provider_id"]
        try:
            store.delete_provider(pid)
            return JSONResponse(
                {
                    "ok": True,
                    "providers": store.list_providers(),
                    "active": store.get_active_selection(),
                }
            )
        except KeyError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)

    async def api_set_active_provider(request: Request) -> JSONResponse:
        try:
            body = await request.json()
            active = store.set_active_selection(
                provider_id=body["provider_id"],
                model=body.get("model"),
                custom_system_instructions=body.get("custom_system_instructions"),
            )
            return JSONResponse(
                {
                    "ok": True,
                    "active": active,
                    "providers": store.list_providers(),
                }
            )
        except KeyError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)

    def _build_draft_or_saved_runtime_cfg(body: dict[str, Any]) -> dict[str, Any]:
        pid = (body.get("provider_id") or "").strip()
        draft_key = (body.get("api_key") or "").strip()
        cfg: dict[str, Any] = {}
        if pid:
            try:
                cfg = store.get_provider_runtime_config(pid, model_override=body.get("model"))
            except KeyError:
                cfg = {}
        return {
            "id": pid or "draft",
            "name": (body.get("name") or cfg.get("name") or "API de Terceiros").strip(),
            "protocol": (body.get("protocol") or cfg.get("protocol") or "openai").strip().lower(),
            "base_url": (body.get("base_url") or cfg.get("base_url") or "").strip().rstrip("/"),
            "model": (body.get("model") or body.get("default_model") or cfg.get("model") or "").strip(),
            "api_key": draft_key if draft_key else (cfg.get("api_key") or ""),
            "requires_api_key": bool(
                body["requires_api_key"]
                if "requires_api_key" in body and body["requires_api_key"] is not None
                else cfg.get("requires_api_key", True)
            ),
            "extra_headers": body.get("extra_headers")
            if isinstance(body.get("extra_headers"), dict)
            else (cfg.get("extra_headers") or {}),
        }

    async def api_test_provider(request: Request) -> JSONResponse:
        body = await request.json()
        runtime_cfg = _build_draft_or_saved_runtime_cfg(body)
        if not runtime_cfg["base_url"]:
            return JSONResponse({"ok": False, "error": "Informe a Base URL da API."}, status_code=400)
        result = await test_provider_connection(runtime_cfg, http_client=http_client)
        return JSONResponse(result)

    async def api_discover_models(request: Request) -> JSONResponse:
        body = await request.json()
        runtime_cfg = _build_draft_or_saved_runtime_cfg(body)
        if not runtime_cfg["base_url"]:
            return JSONResponse({"ok": False, "error": "Informe a Base URL da API."}, status_code=400)
        result = await discover_provider_models(runtime_cfg, http_client=http_client)
        return JSONResponse(result)

    async def api_list_conversations(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "conversations": store.list_conversations()})

    async def api_create_conversation(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            body = {}
        conv = store.create_conversation(body.get("title") or "Nova Sessão REAPER")
        return JSONResponse({"ok": True, "conversation": conv, "conversations": store.list_conversations()})

    async def api_get_conversation(request: Request) -> JSONResponse:
        cid = request.path_params["conversation_id"]
        try:
            conv = store.get_conversation(cid)
            return JSONResponse({"ok": True, "conversation": conv})
        except KeyError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)

    async def api_export_conversation(request: Request) -> Response:
        cid = request.path_params["conversation_id"]
        try:
            filename, md_content = store.export_conversation_markdown(cid)
            return Response(
                content=md_content.encode("utf-8"),
                media_type="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                    "Cache-Control": "no-store",
                },
            )
        except KeyError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)

    async def api_rename_conversation(request: Request) -> JSONResponse:
        cid = request.path_params["conversation_id"]
        body = await request.json()
        try:
            conv = store.rename_conversation(cid, body.get("title") or "Sessão REAPER")
            return JSONResponse({"ok": True, "conversation": conv, "conversations": store.list_conversations()})
        except KeyError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)

    async def api_delete_conversation(request: Request) -> JSONResponse:
        cid = request.path_params["conversation_id"]
        try:
            store.delete_conversation(cid)
            remaining = store.list_conversations()
            if not remaining:
                store.create_conversation("Nova Sessão REAPER")
                remaining = store.list_conversations()
            return JSONResponse({"ok": True, "conversations": remaining})
        except KeyError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)

    async def api_chat_approve(request: Request) -> JSONResponse:
        body = await request.json()
        approval_id = (body.get("approval_id") or "").strip()
        approved = bool(body.get("approved", False))
        resolved = approvals.resolve(approval_id, approved)
        if not resolved:
            return JSONResponse(
                {"ok": False, "error": "Solicitação de aprovação expirada ou não encontrada."},
                status_code=404,
            )
        return JSONResponse({"ok": True, "approval_id": approval_id, "approved": approved})

    async def api_chat_stream(request: Request) -> Response:
        body = await request.json()
        user_message = (body.get("message") or "").strip()
        if not user_message:
            return JSONResponse({"ok": False, "error": "Mensagem vazia."}, status_code=400)

        conversation_id = (body.get("conversation_id") or "").strip()
        provider_id = (body.get("provider_id") or "").strip() or None
        model_override = (body.get("model") or "").strip() or None

        try:
            conv = store.get_conversation(conversation_id) if conversation_id else store.create_conversation()
        except KeyError:
            conv = store.create_conversation()

        try:
            runtime_cfg = store.get_provider_runtime_config(provider_id, model_override=model_override)
        except KeyError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)

        lang_override = (body.get("language") or "").strip()
        if lang_override in SUPPORTED_LANGUAGES:
            runtime_cfg["language"] = lang_override
        if "safe_mode" in body and body["safe_mode"] is not None:
            runtime_cfg["safe_mode"] = bool(body["safe_mode"])

        history = list(conv.get("messages") or [])

        async def event_generator() -> AsyncIterator[bytes]:
            yield _sse_pack(
                {
                    "type": "session_meta",
                    "conversation_id": conv["id"],
                    "provider_id": runtime_cfg["id"],
                    "provider_name": runtime_cfg["name"],
                    "model": runtime_cfg["model"],
                }
            )
            final_text = ""
            recorded_tools: list[dict[str, Any]] = []
            had_error = False

            async for ev in run_agent_turn(
                runtime_cfg=runtime_cfg,
                history_messages=history,
                user_message=user_message,
                mcp_host=host,
                http_client=http_client,
                approval_registry=approvals,
            ):
                if ev.get("type") == "turn_complete":
                    final_text = ev.get("content") or ""
                    recorded_tools = ev.get("tool_events") or []
                elif ev.get("type") == "error":
                    had_error = True
                yield _sse_pack(ev)

            if not had_error:
                updated = store.append_conversation_turn(
                    conversation_id=conv["id"],
                    user_message=user_message,
                    assistant_message=final_text,
                    tool_events=recorded_tools,
                    provider_id=runtime_cfg["id"],
                    model=runtime_cfg["model"],
                )
                yield _sse_pack(
                    {
                        "type": "conversation_saved",
                        "conversation_id": updated["id"],
                        "title": updated["title"],
                    }
                )

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    routes = [
        Route("/", index_page, methods=["GET"]),
        Route("/api/bootstrap", api_bootstrap, methods=["GET"]),
        Route("/api/settings/language", api_set_language, methods=["POST"]),
        Route("/api/settings/safe-mode", api_set_safe_mode, methods=["POST"]),
        Route("/api/window/pin", api_window_pin, methods=["GET", "POST"]),
        Route("/api/reaper/status", api_reaper_status, methods=["GET"]),
        Route("/api/reaper/install-bridge", api_reaper_install_bridge, methods=["POST"]),
        Route("/api/reaper/quick-action", api_reaper_quick_action, methods=["POST"]),
        Route("/api/reaper/snapshots", api_reaper_snapshots, methods=["GET", "POST"]),
        Route("/api/providers", api_list_providers, methods=["GET"]),
        Route("/api/providers", api_upsert_provider, methods=["POST"]),
        Route("/api/providers/active", api_set_active_provider, methods=["POST"]),
        Route("/api/providers/test", api_test_provider, methods=["POST"]),
        Route("/api/providers/models", api_discover_models, methods=["POST"]),
        Route("/api/providers/{provider_id}", api_delete_provider, methods=["DELETE"]),
        Route("/api/conversations", api_list_conversations, methods=["GET"]),
        Route("/api/conversations", api_create_conversation, methods=["POST"]),
        Route("/api/conversations/{conversation_id}", api_get_conversation, methods=["GET"]),
        Route("/api/conversations/{conversation_id}/export", api_export_conversation, methods=["GET"]),
        Route("/api/conversations/{conversation_id}", api_rename_conversation, methods=["PATCH"]),
        Route("/api/conversations/{conversation_id}", api_delete_conversation, methods=["DELETE"]),
        Route("/api/chat/approve", api_chat_approve, methods=["POST"]),
        Route("/api/chat/stream", api_chat_stream, methods=["POST"]),
        Mount("/static", StaticFiles(directory=str(static_root)), name="static"),
    ]

    app = Starlette(debug=False, routes=routes)
    app.state.session_token = token
    app.add_middleware(LocalSessionSecurityMiddleware, session_token=token)
    return app
