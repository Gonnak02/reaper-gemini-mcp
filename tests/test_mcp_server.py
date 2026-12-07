import asyncio
import json
import pytest
from reaper_gemini_mcp.ipc_client import IPCClient
from reaper_gemini_mcp.server import create_mcp_server
from tests.fake_reaper_bridge import FakeReaperBridge

EXPECTED_28_TOOLS = {
    # Session (6)
    "reaper_status",
    "get_project_state",
    "manage_project",
    "transport_control",
    "undo_redo",
    "mix_snapshot",
    # Tracks & Routing (7)
    "create_track",
    "create_tracks_batch",
    "set_track_mixer",
    "delete_track",
    "create_fx_return_bus",
    "manage_track_send",
    "import_audio_to_track",
    # Acoustic Analysis (3)
    "analyze_track",
    "analyze_mix_masking",
    "analyze_master",
    # Native FX (10)
    "list_native_fx_catalog",
    "get_track_fx_chain",
    "configure_reaeq",
    "configure_reacomp",
    "configure_reagate",
    "configure_realimit",
    "configure_readelay",
    "configure_reaverbate",
    "manage_fx",
    "set_fx_params",
    # Rendering (2)
    "render_mix",
    "render_stems",
}


@pytest.fixture
def live_env(tmp_path):
    bridge = FakeReaperBridge(tmp_path)
    bridge.start()
    client = IPCClient(ipc_dir=tmp_path)
    mcp = create_mcp_server(client)
    try:
        yield mcp, bridge, client, tmp_path
    finally:
        bridge.stop()


def _call_tool(mcp, name: str, arguments: dict | None = None) -> dict:
    res = asyncio.run(mcp.call_tool(name, arguments or {}))
    # FastMCP call_tool returns (content_blocks, structured) or list[ContentBlock] depending on version
    blocks = res[0] if isinstance(res, tuple) else res
    text = blocks[0].text
    return json.loads(text)


def test_exact_28_tools_registered(live_env):
    mcp, _, _, _ = live_env
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    assert names == EXPECTED_28_TOOLS
    assert len(names) == 28


def test_analyze_track_both_stages_and_cleanup(live_env):
    mcp, _, client, _ = live_env
    out = _call_tool(mcp, "analyze_track", {"track": "Vocal", "stage": "both"})
    assert out["ok"] is True
    assert "pre_fx" in out
    assert "post_fx" in out
    assert out["delta"]["clipping_resolved"] is True
    assert list(client.renders_dir.glob("*.wav")) == []


def test_corrupted_render_still_cleans_up_temp_wav(live_env):
    mcp, bridge, client, _ = live_env
    bridge.corrupt_next_render = True
    out = _call_tool(mcp, "analyze_track", {"track": "Vocal", "stage": "pre_fx"})
    assert out["ok"] is False
    assert list(client.renders_dir.glob("*.wav")) == []


def test_analyze_mix_masking_and_fx_tools(live_env):
    mcp, bridge, client, _ = live_env
    masking = _call_tool(mcp, "analyze_mix_masking", {"tracks": ["Kick", "Bass"]})
    assert masking["ok"] is True
    assert len(masking["collisions"]) >= 1
    assert list(client.renders_dir.glob("*.wav")) == []

    eq_res = _call_tool(
        mcp,
        "configure_reaeq",
        {
            "track": "Vocal",
            "bands": [{"band_type": "hpf", "freq_hz": 85.0}, {"band_type": "bell", "freq_hz": 420.0, "gain_db": -3.5, "q": 3.0}],
        },
    )
    assert eq_res["ok"] is True

    comp_res = _call_tool(
        mcp,
        "configure_reacomp",
        {"track": "Bass", "threshold_db": -16.0, "ratio": 4.0, "sidechain_from_track": "Kick"},
    )
    assert comp_res["ok"] is True

    snap_res = _call_tool(mcp, "mix_snapshot", {"action": "save", "name": "Mix V1"})
    assert snap_res["ok"] is True
    assert "Mix V1" in snap_res["data"]["snapshots"]


def test_stdio_subprocess_handshake(tmp_path):
    """Spawn the real reaper-gemini-mcp console script over stdio and verify JSON-RPC handshake."""
    import sys
    from pathlib import Path
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    exe = Path(sys.executable).parent / "reaper-gemini-mcp.exe"
    assert exe.exists(), f"Expected console script at {exe}"

    async def _probe():
        params = StdioServerParameters(
            command=str(exe),
            args=[],
            env={"REAPER_MCP_IPC_DIR": str(tmp_path / "ipc_sub")},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools_resp = await session.list_tools()
                names = {t.name for t in tools_resp.tools}
                assert names == EXPECTED_28_TOOLS
                status_resp = await session.call_tool("reaper_status", {})
                payload = json.loads(status_resp.content[0].text)
                assert payload["ok"] is True
                assert payload["connected"] is False

    asyncio.run(_probe())


def test_duplicate_track_names_masking_cleanup_and_strict_validations(live_env, tmp_path):
    mcp, bridge, client, _ = live_env
    # Add two identically named tracks ("Guitar") to verify no WAV leak or dropped track
    bridge.tracks.append({"index": 4, "name": "Guitar", "volume_db": 0.0, "pan": -0.5, "mute": False, "solo": False, "fx": []})
    bridge.tracks.append({"index": 5, "name": "Guitar", "volume_db": 0.0, "pan": 0.5, "mute": False, "solo": False, "fx": []})

    masking = _call_tool(mcp, "analyze_mix_masking", {})
    assert masking["ok"] is True
    guitar_entries = [t for t in masking["analyzed_tracks"] if "Guitar" in t]
    assert len(guitar_entries) == 2
    assert list(client.renders_dir.glob("*.wav")) == []

    # render_mix supports normalize_lufs and auto-normalizes .wav suffix
    mix_out = _call_tool(
        mcp,
        "render_mix",
        {"output_path": str(tmp_path / "final_master"), "normalize_lufs": -14.0},
    )
    assert mix_out["ok"] is True
    last_op, last_params = bridge.recorded_ops[-1]
    assert last_op == "render_mix"
    assert last_params["output_path"].endswith(".wav")
    assert last_params["normalize_lufs"] == -14.0

    # manage_fx allows "VST: ReaEQ (Cockos)" and rejects non-Cockos "Reaktor"
    ok_fx = _call_tool(mcp, "manage_fx", {"track": "Vocal", "action": "add", "fx_name": "VST: ReaEQ (Cockos)"})
    assert ok_fx["ok"] is True
    bad_fx = _call_tool(mcp, "manage_fx", {"track": "Vocal", "action": "add", "fx_name": "Reaktor 6"})
    assert bad_fx["ok"] is False

    # manage_track_send validates mode
    bad_send = _call_tool(
        mcp,
        "manage_track_send",
        {"source_track": "Vocal", "dest_track": "Bass", "mode": "invalid_mode"},
    )
    assert bad_send["ok"] is False
