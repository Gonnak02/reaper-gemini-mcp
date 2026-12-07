"""Installer registering reaper_mcp_bridge.lua in REAPER and reaper-gemini in Antigravity."""

from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE_LUA = REPO_ROOT / "reaper_bridge" / "reaper_mcp_bridge.lua"
SOURCE_SKILL = REPO_ROOT / ".agents" / "skills" / "reaper-mix-engineer" / "SKILL.md"

SCR_LINE = (
    'SCR 4 0 RS_reaper_gemini_mcp_bridge '
    '"Custom: Reaper Gemini MCP Bridge (Start/Stop)" '
    '"ReaperGeminiMCP/reaper_mcp_bridge.lua"'
)


def default_reaper_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "REAPER"
    return Path.home() / "AppData" / "Roaming" / "REAPER"


def default_mcp_config_path() -> Path:
    return Path.home() / ".gemini" / "config" / "mcp_config.json"


def default_uv_exe() -> Path:
    candidate = Path.home() / ".local" / "bin" / "uv.exe"
    if candidate.exists():
        return candidate
    which_uv = shutil.which("uv")
    return Path(which_uv) if which_uv else candidate


def install_lua_bridge(
    reaper_resource_dir: Path | str,
    source_lua: Path | None = None,
) -> dict[str, Any]:
    """Copy reaper_mcp_bridge.lua to REAPER/Scripts/ReaperGeminiMCP/ and register SCR in reaper-kb.ini."""
    src = source_lua if source_lua is not None else SOURCE_LUA
    if not src.exists():
        raise FileNotFoundError(f"Bridge Lua script not found at: {src}")

    reaper_dir = Path(reaper_resource_dir)
    dest_dir = reaper_dir / "Scripts" / "ReaperGeminiMCP"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_lua = dest_dir / "reaper_mcp_bridge.lua"
    shutil.copy2(src, dest_lua)

    kb_ini = reaper_dir / "reaper-kb.ini"
    existing_lines: list[str] = []
    if kb_ini.exists():
        existing_lines = kb_ini.read_text(encoding="utf-8", errors="ignore").splitlines()

    already_present = any("reaper_mcp_bridge.lua" in ln for ln in existing_lines)
    if not already_present:
        existing_lines.append(SCR_LINE)
        kb_ini.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")

    return {
        "installed_script": str(dest_lua),
        "reaper_kb_ini": str(kb_ini),
        "action_added": not already_present,
        "action_command_id": "_RS_reaper_gemini_mcp_bridge",
    }


def configure_antigravity_mcp(
    mcp_config_path: Path | str,
    project_dir: Path | str | None = None,
    uv_exe: Path | str | None = None,
    server_name: str = "reaper-gemini",
) -> dict[str, Any]:
    """Merge the reaper-gemini stdio MCP server entry into mcp_config.json non-destructively."""
    cfg_file = Path(mcp_config_path)
    proj = Path(project_dir) if project_dir is not None else REPO_ROOT
    uv_bin = Path(uv_exe) if uv_exe is not None else default_uv_exe()

    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if cfg_file.exists():
        raw = cfg_file.read_text(encoding="utf-8").strip()
        if raw:
            data = json.loads(raw)

    if not isinstance(data.get("mcpServers"), dict):
        data["mcpServers"] = {}

    data["mcpServers"][server_name] = {
        "command": str(uv_bin),
        "args": [
            "--directory",
            str(proj),
            "run",
            "reaper-gemini-mcp",
        ],
    }

    cfg_tmp = cfg_file.with_suffix(".json.tmp")
    cfg_tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    cfg_tmp.replace(cfg_file)

    return {
        "mcp_config_path": str(cfg_file),
        "server_name": server_name,
        "total_servers": len(data["mcpServers"]),
    }


def install_global_skill(global_skills_root: Path | None = None) -> str | None:
    """Optionally sync the reaper-mix-engineer skill to ~/.gemini/config/skills/ for global access."""
    if not SOURCE_SKILL.exists():
        return None
    root = global_skills_root or (Path.home() / ".gemini" / "config" / "skills")
    dest = root / "reaper-mix-engineer" / "SKILL.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SOURCE_SKILL, dest)
    return str(dest)


def main() -> None:
    parser = argparse.ArgumentParser(description="Install REAPER Gemini MCP Bridge and Antigravity config.")
    parser.add_argument("--reaper-dir", type=Path, default=default_reaper_dir())
    parser.add_argument("--mcp-config", type=Path, default=default_mcp_config_path())
    parser.add_argument("--skip-global-skill", action="store_true")
    args = parser.parse_args()

    reaper_res = install_lua_bridge(args.reaper_dir)
    mcp_res = configure_antigravity_mcp(args.mcp_config)
    skill_res = None if args.skip_global_skill else install_global_skill()

    print(
        json.dumps(
            {
                "ok": True,
                "reaper": reaper_res,
                "antigravity_mcp": mcp_res,
                "global_skill": skill_res,
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
