import json
from scripts.setup_reaper import configure_antigravity_mcp, install_lua_bridge


def test_configure_antigravity_mcp_preserves_existing_servers(tmp_path):
    cfg_path = tmp_path / "mcp_config.json"
    cfg_path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "godot-ai": {"command": "godot-mcp", "args": []},
                    "nvidia-nemotron": {"command": "nemotron", "args": ["--fast"]},
                }
            }
        ),
        encoding="utf-8",
    )
    configure_antigravity_mcp(cfg_path, project_dir=tmp_path / "proj", uv_exe=tmp_path / "uv.exe")
    configure_antigravity_mcp(cfg_path, project_dir=tmp_path / "proj", uv_exe=tmp_path / "uv.exe")

    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "godot-ai" in data["mcpServers"]
    assert "nvidia-nemotron" in data["mcpServers"]
    assert "reaper-gemini" in data["mcpServers"]
    assert data["mcpServers"]["reaper-gemini"]["args"] == [
        "--directory",
        str(tmp_path / "proj"),
        "run",
        "reaper-gemini-mcp",
    ]


def test_install_lua_bridge_is_idempotent_on_reaper_kb_ini(tmp_path):
    reaper_dir = tmp_path / "REAPER"
    reaper_dir.mkdir()
    kb = reaper_dir / "reaper-kb.ini"
    kb.write_text('ACT 1 0 "existing" 40001\n', encoding="utf-8")

    install_lua_bridge(reaper_dir)
    install_lua_bridge(reaper_dir)

    assert (reaper_dir / "Scripts" / "ReaperGeminiMCP" / "reaper_mcp_bridge.lua").exists()
    lines = [ln for ln in kb.read_text(encoding="utf-8").splitlines() if "reaper_mcp_bridge.lua" in ln]
    assert len(lines) == 1
