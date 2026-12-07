"""Build & distribution helper for sharing Rea Ai Plus with other Windows users.

Usage:
  1) Create a standalone Windows .exe folder + distributable .zip (requires pyinstaller):
       uv run --with pyinstaller python scripts/build_rea_ai_plus.py --exe

  2) Create a Desktop shortcut on the current Windows PC:
       uv run python scripts/build_rea_ai_plus.py --shortcut
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent


def create_desktop_shortcut() -> Path:
    """Create a 'Rea Ai Plus.lnk' shortcut on the user's Windows Desktop."""
    desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    shortcut_path = desktop / "Rea Ai Plus.lnk"
    bat_path = REPO_ROOT / "Rea Ai Plus.bat"

    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{shortcut_path}'); "
        f"$s.TargetPath = '{bat_path}'; "
        f"$s.WorkingDirectory = '{REPO_ROOT}'; "
        "$s.Description = 'Rea Ai Plus - Dedicated AI Studio Chat Client for REAPER'; "
        "$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        check=True,
    )
    return shortcut_path


def build_standalone_exe() -> Path:
    """Package Rea Ai Plus + REAPER Lua bridge + static UI into dist/ReaAiPlus/ReaAiPlus.exe & .zip."""
    try:
        import PyInstaller.__main__  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "PyInstaller was not found in this environment. Run with:\n"
            "  uv run --with pyinstaller python scripts/build_rea_ai_plus.py --exe"
        ) from exc

    sep = ";" if os.name == "nt" else ":"
    static_src = REPO_ROOT / "src" / "rea_ai_plus" / "static"
    lua_src = REPO_ROOT / "reaper_bridge" / "reaper_mcp_bridge.lua"
    skill_src = REPO_ROOT / ".agents" / "skills" / "reaper-mix-engineer" / "SKILL.md"
    entry_src = REPO_ROOT / "src" / "rea_ai_plus" / "main.py"

    PyInstaller.__main__.run(
        [
            str(entry_src),
            "--name=ReaAiPlus",
            "--noconfirm",
            "--clean",
            "--onedir",
            "--noconsole",
            f"--paths={REPO_ROOT / 'src'}",
            f"--add-data={static_src}{sep}rea_ai_plus/static",
            f"--add-data={lua_src}{sep}reaper_bridge",
            f"--add-data={skill_src}{sep}.agents/skills/reaper-mix-engineer",
            "--collect-submodules=uvicorn",
            "--collect-submodules=starlette",
            "--collect-submodules=mcp",
        ]
    )

    dist_folder = REPO_ROOT / "dist" / "ReaAiPlus"
    zip_base = REPO_ROOT / "dist" / "ReaAiPlus-Windows-x64"
    archive = shutil.make_archive(str(zip_base), "zip", root_dir=REPO_ROOT / "dist", base_dir="ReaAiPlus")
    return Path(archive)


def main() -> None:
    parser = argparse.ArgumentParser(description="Standalone packager and Desktop shortcut creator for Rea Ai Plus")
    parser.add_argument("--exe", action="store_true", help="Build standalone Windows package (.exe + .zip) for distribution")
    parser.add_argument("--shortcut", action="store_true", help="Create a 'Rea Ai Plus' shortcut on the Windows Desktop")
    args = parser.parse_args()

    if not args.exe and not args.shortcut:
        parser.print_help()
        sys.exit(0)

    if args.shortcut:
        lnk = create_desktop_shortcut()
        print(f"Desktop shortcut created at: {lnk}")

    if args.exe:
        archive = build_standalone_exe()
        print(f"Distributable package built successfully at: {archive}")


if __name__ == "__main__":
    main()
