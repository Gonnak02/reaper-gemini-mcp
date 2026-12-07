"""End-to-end tests for Rea Ai Plus UI, security, streaming SSE, Safe Mode, A/B snapshots, i18n, and 3P APIs."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
from typing import Any

import httpx
import pytest

from rea_ai_plus import APP_NAME
from rea_ai_plus.mcp_bridge import ReaMCPHost, load_system_prompt
from rea_ai_plus.storage import AppStorage
from rea_ai_plus.web_app import create_web_app
from reaper_gemini_mcp.ipc_client import IPCClient
from tests.fake_reaper_bridge import FakeReaperBridge


def _parse_sse_events(raw_body: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for frame in raw_body.split("\n\n"):
        for line in frame.splitlines():
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: ") :]))
    return events


def _authed_client(app: Any) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(
        transport=transport,
        base_url="http://rea.local",
        headers={"X-Rea-Token": app.state.session_token},
    )


@pytest.fixture
def rea_env(tmp_path: Path):
    ipc_dir = tmp_path / "ipc"
    data_dir = tmp_path / "app_data"
    bridge = FakeReaperBridge(ipc_dir)
    bridge.start()
    ipc_client = IPCClient(ipc_dir=ipc_dir)
    mcp_host = ReaMCPHost(ipc_client=ipc_client)
    storage = AppStorage(data_dir=data_dir)
    try:
        yield storage, mcp_host, bridge, tmp_path
    finally:
        bridge.stop()


def test_ui_branding_security_token_and_csrf_protection(rea_env):
    storage, mcp_host, _bridge, _tmp = rea_env
    app = create_web_app(storage=storage, mcp_host=mcp_host)

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://rea.local") as raw_client:
            # 1. Index HTML injects per-instance session token & top-left Rea Ai Plus branding
            html_resp = await raw_client.get("/")
            assert html_resp.status_code == 200
            html = html_resp.text
            assert '<span class="brand-name">Rea Ai Plus</span>' in html
            assert "+ Adicionar API de Terceiros" in html
            assert 'id="voiceInputBtn"' in html
            assert 'id="pinWindowBtn"' in html
            assert 'id="safeModeBtn"' in html
            token_match = re.search(r'<meta name="rea-session-token" content="([^"]+)"', html)
            assert token_match is not None
            extracted_token = token_match.group(1)
            assert extracted_token == app.state.session_token

            # 2. Without X-Rea-Token -> 403 Forbidden
            unauth = await raw_client.get("/api/bootstrap")
            assert unauth.status_code == 403

            # 3. External Origin -> 403 Forbidden even WITH valid X-Rea-Token
            cross_origin = await raw_client.get(
                "/api/bootstrap",
                headers={
                    "X-Rea-Token": extracted_token,
                    "Origin": "https://malicious-site.example.com",
                },
            )
            assert cross_origin.status_code == 403

            # 4. Valid local request with X-Rea-Token succeeds
            ok_resp = await raw_client.get(
                "/api/bootstrap",
                headers={"X-Rea-Token": extracted_token, "Origin": "http://127.0.0.1:18900"},
            )
            assert ok_resp.status_code == 200
            boot = ok_resp.json()
            assert boot["app_name"] == APP_NAME == "Rea Ai Plus"
            assert boot["tools_count"] == 28
            assert boot["reaper"]["connected"] is True

    asyncio.run(_run())


def test_add_test_discover_models_and_delete_third_party_api(rea_env):
    storage, mcp_host, _bridge, _tmp = rea_env

    def mock_llm_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models") and request.method == "GET":
            if request.url.host == "generativelanguage.googleapis.com":
                return httpx.Response(
                    200,
                    json={
                        "models": [
                            {
                                "name": "models/gemini-2.5-pro",
                                "supportedGenerationMethods": ["generateContent"],
                            },
                            {
                                "name": "models/text-embedding-004",
                                "supportedGenerationMethods": ["embedContent"],
                            },
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={"data": [{"id": "qwen-2.5-coder-32b"}, {"id": "llama-3.3-70b"}]},
            )

        assert request.url == httpx.URL("https://api.custom-thirdparty.example/v1/chat/completions")
        assert request.headers.get("Authorization") == "Bearer sk-thirdparty-987654321"
        assert request.headers.get("X-Studio-Gateway") == "rea-test"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "OK"}}]},
        )

    mock_llm_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_llm_handler))
    app = create_web_app(storage=storage, mcp_host=mcp_host, http_client=mock_llm_client)

    async def _run():
        try:
            async with _authed_client(app) as client:
                # 1. Auto-discover models from 3rd-party /models endpoint
                disc_resp = await client.post(
                    "/api/providers/models",
                    json={
                        "protocol": "openai",
                        "base_url": "https://api.custom-thirdparty.example/v1",
                        "api_key": "sk-thirdparty-987654321",
                    },
                )
                assert disc_resp.status_code == 200
                disc = disc_resp.json()
                assert disc["ok"] is True
                assert disc["models"] == ["qwen-2.5-coder-32b", "llama-3.3-70b"]

                # Also verify Gemini model discovery filters out embedding-only models
                gem_disc = (
                    await client.post(
                        "/api/providers/models",
                        json={
                            "protocol": "gemini",
                            "base_url": "https://generativelanguage.googleapis.com/v1beta",
                            "api_key": "AIzaFake123",
                        },
                    )
                ).json()
                assert gem_disc["ok"] is True
                assert gem_disc["models"] == ["gemini-2.5-pro"]

                # 2. Test connection BEFORE saving draft third-party API
                test_resp = await client.post(
                    "/api/providers/test",
                    json={
                        "name": "Together Custom 3P",
                        "protocol": "openai",
                        "base_url": "https://api.custom-thirdparty.example/v1",
                        "model": "qwen-2.5-coder-32b",
                        "api_key": "sk-thirdparty-987654321",
                        "extra_headers": {"X-Studio-Gateway": "rea-test"},
                    },
                )
                assert test_resp.status_code == 200
                assert test_resp.json()["ok"] is True

                # 3. Save custom 3rd-party API and verify key masking
                save_resp = await client.post(
                    "/api/providers",
                    json={
                        "name": "Together Custom 3P",
                        "protocol": "openai",
                        "base_url": "https://api.custom-thirdparty.example/v1",
                        "api_key": "sk-thirdparty-987654321",
                        "default_model": "qwen-2.5-coder-32b",
                        "models": disc["models"],
                        "extra_headers": {"X-Studio-Gateway": "rea-test"},
                        "set_active": True,
                    },
                )
                saved = save_resp.json()
                assert saved["ok"] is True
                assert "sk-thirdparty-987654321" not in json.dumps(saved)
                assert saved["provider"]["masked_api_key"] == "sk-t••••••••4321"

                # 4. Delete custom third-party provider
                del_resp = await client.delete(f"/api/providers/{saved['provider']['id']}")
                assert del_resp.status_code == 200
        finally:
            await mock_llm_client.aclose()

    asyncio.run(_run())


def test_true_token_sse_streaming_and_cross_turn_measurement_memory(rea_env):
    storage, mcp_host, _bridge, _tmp = rea_env
    storage.upsert_provider(
        {
            "name": "Streaming Cloud",
            "protocol": "openai",
            "base_url": "https://stream.mix.test/v1",
            "api_key": "sk-stream-123456",
            "default_model": "stream-mix-1",
            "set_active": True,
        }
    )

    turn_requests: list[dict[str, Any]] = []
    call_idx = {"n": 0}

    def sse_router(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        turn_requests.append(body)
        assert body.get("stream") is True
        call_idx["n"] += 1

        # Turn 1, Round 1: stream incremental tool_calls SSE chunks for analyze_track
        if call_idx["n"] == 1:
            sse_lines = [
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_an_1","type":"function","function":{"name":"analyze_","arguments":""}}]}}]}\n\n',
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"track","arguments":"{\\"track\\": \\"Vocal\\","}}]}}]}\n\n',
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":" \\"stage\\": \\"pre_fx\\"}"}}]}}]}\n\n',
                "data: [DONE]\n\n",
            ]
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content="".join(sse_lines).encode("utf-8"),
            )

        # Turn 1, Round 2: stream real token-by-token text deltas
        if call_idx["n"] == 2:
            sse_lines = [
                'data: {"choices":[{"delta":{"content":"Medição "}}]}\n\n',
                'data: {"choices":[{"delta":{"content":"concluída "}}]}\n\n',
                'data: {"choices":[{"delta":{"content":"na faixa Vocal!"}}]}\n\n',
                "data: [DONE]\n\n",
            ]
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content="".join(sse_lines).encode("utf-8"),
            )

        # Turn 2: verify cross-turn acoustic measurement digest is present in history!
        history_concat = json.dumps(body["messages"], ensure_ascii=False)
        assert "Memória Técnica MCP registrada neste turno" in history_concat
        assert "integrated_lufs" in history_concat
        sse_lines = [
            'data: {"choices":[{"delta":{"content":"Consultei a memória acústica!"}}]}\n\n',
            "data: [DONE]\n\n",
        ]
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content="".join(sse_lines).encode("utf-8"),
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(sse_router))
    app = create_web_app(storage=storage, mcp_host=mcp_host, http_client=mock_client)

    async def _run():
        try:
            async with _authed_client(app) as client:
                conv = (await client.post("/api/conversations", json={"title": "SSE Mix"})).json()["conversation"]
                cid = conv["id"]

                r1 = await client.post(
                    "/api/chat/stream",
                    json={"conversation_id": cid, "provider_id": "streaming-cloud", "message": "Analise a faixa Vocal"},
                )
                assert r1.status_code == 200
                ev1 = _parse_sse_events(r1.text)
                deltas = [e["delta"] for e in ev1 if e["type"] == "text_delta"]
                assert deltas == ["Medição ", "concluída ", "na faixa Vocal!"]

                # Turn 2 uses stored measurement memory without re-calling analyze_track
                r2 = await client.post(
                    "/api/chat/stream",
                    json={"conversation_id": cid, "provider_id": "streaming-cloud", "message": "Qual foi o LUFS medido?"},
                )
                ev2 = _parse_sse_events(r2.text)
                complete2 = next(e for e in ev2 if e["type"] == "turn_complete")
                assert "memória acústica" in complete2["content"]

                # Export Markdown technical mix report
                exp_resp = await client.get(f"/api/conversations/{cid}/export")
                assert exp_resp.status_code == 200
                assert "Relatório Técnico de Sessão & Mixagem" in exp_resp.text
                assert "`analyze_track`" in exp_resp.text
        finally:
            await mock_client.aclose()

    asyncio.run(_run())


def test_safe_mode_interactive_confirmation_blocks_and_approves_delete_track(rea_env):
    storage, mcp_host, bridge, _tmp = rea_env
    storage.upsert_provider(
        {
            "id": "openai",
            "api_key": "sk-safe-1234",
            "set_active": True,
        }
    )

    round_counter = {"step": 0}

    def destructive_llm_router(request: httpx.Request) -> httpx.Response:
        round_counter["step"] += 1
        # Odd steps request deleting 'Vocal', even steps acknowledge tool outcome
        if round_counter["step"] % 2 == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": f"del_{round_counter['step']}",
                                        "type": "function",
                                        "function": {
                                            "name": "delete_track",
                                            "arguments": json.dumps({"track": "Vocal"}),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "Operação processada."}}]},
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(destructive_llm_router))
    app = create_web_app(storage=storage, mcp_host=mcp_host, http_client=mock_client)

    async def _run_with_decision(approve_decision: bool) -> list[dict[str, Any]]:
        collected_events: list[dict[str, Any]] = []
        req_bytes = json.dumps(
            {"provider_id": "openai", "safe_mode": True, "message": "Exclua a faixa Vocal"}
        ).encode("utf-8")
        body_sent = False

        async def asgi_receive() -> dict[str, Any]:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": req_bytes, "more_body": False}
            await asyncio.sleep(3600)
            return {"type": "http.disconnect"}

        async with _authed_client(app) as client:
            async def asgi_send(message: dict[str, Any]) -> None:
                if message.get("type") == "http.response.body":
                    chunk_txt = (message.get("body") or b"").decode("utf-8")
                    for ev in _parse_sse_events(chunk_txt):
                        collected_events.append(ev)
                        if ev["type"] == "tool_confirm_required":
                            appr_res = await client.post(
                                "/api/chat/approve",
                                json={"approval_id": ev["approval_id"], "approved": approve_decision},
                            )
                            assert appr_res.status_code == 200

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/api/chat/stream",
                "raw_path": b"/api/chat/stream",
                "query_string": b"",
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"x-rea-token", app.state.session_token.encode("utf-8")),
                ],
            }
            await app(scope, asgi_receive, asgi_send)
        return collected_events

    async def _main():
        try:
            # 1. User clicks CANCEL (approved=False) -> delete_track MUST NOT reach REAPER IPC!
            evs_cancel = await _run_with_decision(False)
            assert any(e["type"] == "tool_confirm_required" for e in evs_cancel)
            assert ("delete_track", {"track": "Vocal"}) not in bridge.recorded_ops

            # 2. User clicks APPROVE (approved=True) -> delete_track IS dispatched to REAPER IPC!
            evs_approve = await _run_with_decision(True)
            assert any(e["type"] == "tool_confirm_required" for e in evs_approve)
            assert ("delete_track", {"track": "Vocal"}) in bridge.recorded_ops
        finally:
            await mock_client.aclose()

    asyncio.run(_main())


def test_ab_snapshots_window_pin_and_gemini_anthropic_loops(rea_env):
    storage, mcp_host, _bridge, _tmp = rea_env
    storage.upsert_provider({"id": "gemini", "api_key": "AIzaSyFakeGeminiKey1234"})
    storage.upsert_provider({"id": "anthropic", "api_key": "sk-ant-fake-key-1234"})

    counters = {"gemini": 0, "anthropic": 0}

    def router(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if request.url.host == "generativelanguage.googleapis.com":
            counters["gemini"] += 1
            if counters["gemini"] == 1:
                return httpx.Response(
                    200,
                    json={
                        "candidates": [
                            {
                                "content": {
                                    "role": "model",
                                    "parts": [
                                        {
                                            "functionCall": {"name": "reaper_status", "args": {}},
                                            "thoughtSignature": "opaque_sig_xyz",
                                        }
                                    ],
                                }
                            }
                        ]
                    },
                )
            model_turns = [c for c in body["contents"] if c.get("role") == "model"]
            assert model_turns[-1]["parts"][0]["thoughtSignature"] == "opaque_sig_xyz"
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"role": "model", "parts": [{"text": "Gemini OK"}]}}]},
            )

        counters["anthropic"] += 1
        if counters["anthropic"] == 1:
            return httpx.Response(
                200,
                json={
                    "content": [
                        {"type": "tool_use", "id": "toolu_01", "name": "undo_redo", "input": {"action": "undo"}}
                    ]
                },
            )
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Anthropic OK"}]})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(router))
    app = create_web_app(storage=storage, mcp_host=mcp_host, http_client=mock_client)

    async def _run():
        try:
            async with _authed_client(app) as client:
                # 1. Test A/B Snapshot endpoints
                s_save = await client.post("/api/reaper/snapshots", json={"action": "save", "name": "Snapshot A"})
                assert s_save.status_code == 200 and s_save.json()["ok"] is True
                s_list = await client.get("/api/reaper/snapshots")
                assert s_list.status_code == 200
                s_recall = await client.post("/api/reaper/snapshots", json={"action": "recall", "name": "Snapshot A"})
                assert s_recall.status_code == 200 and s_recall.json()["ok"] is True

                # 2. Test Always-on-Top window pin endpoint
                pin_res = await client.post("/api/window/pin", json={"pinned": True})
                assert pin_res.status_code == 200 and pin_res.json()["pinned"] is True
                unpin_res = await client.post("/api/window/pin", json={"pinned": False})
                assert unpin_res.status_code == 200 and unpin_res.json()["pinned"] is False

                # 3. Test Gemini & Anthropic loops
                rg = await client.post("/api/chat/stream", json={"provider_id": "gemini", "message": "Status?"})
                assert "Gemini OK" in rg.text
                ra = await client.post("/api/chat/stream", json={"provider_id": "anthropic", "message": "Undo"})
                assert "Anthropic OK" in ra.text
        finally:
            await mock_client.aclose()

    asyncio.run(_run())


def test_autostart_lua_bridge_installer_preserves_existing_startup_lua(rea_env):
    _storage, mcp_host, _bridge, tmp_path = rea_env
    fake_reaper_dir = tmp_path / "FakeREAPER"
    scripts_dir = fake_reaper_dir / "Scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    startup_file = scripts_dir / "__startup.lua"
    startup_file.write_text("-- User custom REAPER startup hook\nlocal my_var = 42\n", encoding="utf-8")

    # Enable autostart
    res_on = mcp_host.install_lua_bridge_to_reaper(reaper_dir=fake_reaper_dir, enable_autostart=True)
    assert res_on["ok"] is True
    assert res_on["autostart_enabled"] is True
    assert mcp_host.is_autostart_enabled(reaper_dir=fake_reaper_dir) is True
    content_on = startup_file.read_text(encoding="utf-8")
    assert "local my_var = 42" in content_on
    assert "REA_AI_PLUS_AUTOSTART_BEGIN" in content_on

    # Disable autostart preserves user startup script
    res_off = mcp_host.install_lua_bridge_to_reaper(reaper_dir=fake_reaper_dir, enable_autostart=False)
    assert res_off["autostart_enabled"] is False
    assert mcp_host.is_autostart_enabled(reaper_dir=fake_reaper_dir) is False
    content_off = startup_file.read_text(encoding="utf-8")
    assert "local my_var = 42" in content_off
    assert "REA_AI_PLUS_AUTOSTART_BEGIN" not in content_off


def test_windowless_pythonw_and_pyinstaller_noconsole_std_streams_guard(monkeypatch):
    import sys
    from rea_ai_plus.main import _ensure_std_streams

    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    _ensure_std_streams()
    assert sys.stdout is not None
    assert sys.stderr is not None


def test_multilanguage_top_right_selector_persistence_and_8_lang_parity(rea_env):
    storage, mcp_host, _bridge, _tmp = rea_env
    expected_codes = ["pt-BR", "en-US", "es", "ru", "ja", "ko", "zh-CN", "de"]
    app = create_web_app(storage=storage, mcp_host=mcp_host)

    async def _run():
        async with _authed_client(app) as client:
            html = (await client.get("/")).text
            assert 'id="langMenuBtn"' in html
            assert 'id="langDropdownMenu"' in html

            i18n_js = (await client.get("/static/i18n.js")).text
            pt_keys = set(re.findall(r"^\s{6}([a-zA-Z0-9_]+):", i18n_js, flags=re.MULTILINE))
            assert len(pt_keys) >= 75
            for code in expected_codes:
                section = i18n_js.split(f'"{code}": {{', 1)[1].split("\n    },", 1)[0]
                lang_keys = set(re.findall(r"^\s{6}([a-zA-Z0-9_]+):", section, flags=re.MULTILINE))
                assert lang_keys == pt_keys, f"Key mismatch in {code}: {pt_keys ^ lang_keys}"

            for code in expected_codes:
                res = await client.post("/api/settings/language", json={"language": code})
                assert res.status_code == 200
                assert res.json()["language"] == code
                assert f"Output Language Preference ({code})" in load_system_prompt(language=code)

    asyncio.run(_run())
