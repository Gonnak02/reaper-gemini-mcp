"""Desktop launcher for Rea Ai Plus.

Opens Rea Ai Plus in a dedicated desktop app window (via pywebview if available,
or native Windows Chromium WebView/Edge --app mode without browser chrome), backed by
a local high-speed ASGI server connected to REAPER.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from . import APP_NAME
from .storage import default_app_data_dir
from .web_app import create_web_app


def _ensure_std_streams() -> None:
    """Prevent Uvicorn/logging crashes under pythonw.exe or PyInstaller --noconsole where stdio is None."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


def _find_free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _wait_for_server(url: str, timeout_sec: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as resp:
                if resp.status < 500:
                    return True
        except Exception:
            time.sleep(0.08)
    return False


def _find_chromium_app_binary() -> Path | None:
    """Locate Microsoft Edge (built into Windows 10/11) or Chrome for native --app window mode."""
    candidates: list[Path] = []
    pf86 = os.environ.get("ProgramFiles(x86)")
    pf = os.environ.get("ProgramFiles")
    local_app = os.environ.get("LOCALAPPDATA")

    if pf86:
        candidates.append(Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
        candidates.append(Path(pf86) / "Google" / "Chrome" / "Application" / "chrome.exe")
    if pf:
        candidates.append(Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
        candidates.append(Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe")
    if local_app:
        candidates.append(Path(local_app) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
        candidates.append(Path(local_app) / "Google" / "Chrome" / "Application" / "chrome.exe")

    for path in candidates:
        if path.exists():
            return path

    for exe_name in ("msedge", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(exe_name)
        if found:
            return Path(found)
    return None


def _launch_desktop_window(url: str, shell_mode: str = "auto") -> None:
    """Open Rea Ai Plus in a dedicated desktop window and block until closed."""
    if shell_mode in ("auto", "webview"):
        try:
            import webview  # type: ignore[import-not-found]

            webview.create_window(
                APP_NAME,
                url,
                width=1360,
                height=860,
                min_size=(960, 620),
                background_color="#0b0d12",
            )
            webview.start()
            return
        except ImportError:
            if shell_mode == "webview":
                print("pywebview não instalado; usando janela nativa Chromium App Mode.", file=sys.stderr)

    if shell_mode in ("auto", "app"):
        chromium_bin = _find_chromium_app_binary()
        if chromium_bin is not None:
            profile_dir = default_app_data_dir() / "WindowProfile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            cmd = [
                str(chromium_bin),
                f"--app={url}",
                f"--user-data-dir={profile_dir}",
                "--window-size=1360,860",
                "--new-window",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=Translate",
            ]
            proc = subprocess.Popen(cmd)
            try:
                proc.wait()
            except KeyboardInterrupt:
                proc.terminate()
            return

    webbrowser.open(url)
    print(f"{APP_NAME} aberto no navegador em {url}. Pressione Ctrl+C para encerrar.")
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass


def main(argv: list[str] | None = None) -> None:
    _ensure_std_streams()
    parser = argparse.ArgumentParser(description=f"{APP_NAME} — Chat Cliente Dedicado para REAPER")
    parser.add_argument("--host", default="127.0.0.1", help="Host local (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="Porta TCP (0 escolhe automaticamente)")
    parser.add_argument(
        "--shell",
        choices=["auto", "webview", "app", "browser", "server-only"],
        default="auto",
        help="Modo de janela: auto (padrão), webview, app (janela nativa sem barra), browser ou server-only",
    )
    args = parser.parse_args(argv)

    port = args.port if args.port > 0 else _find_free_port(args.host)
    url = f"http://{args.host}:{port}"
    app = create_web_app()

    if args.shell == "server-only":
        print(f"{APP_NAME} servidor ativo em {url}")
        uvicorn.run(app, host=args.host, port=port, log_level="warning")
        return

    config = uvicorn.Config(app, host=args.host, port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    if not _wait_for_server(f"{url}/api/reaper/status", timeout_sec=10.0):
        print(f"Falha ao iniciar servidor local do {APP_NAME} em {url}", file=sys.stderr)
        sys.exit(1)

    try:
        _launch_desktop_window(url, shell_mode=args.shell)
    finally:
        server.should_exit = True
        server_thread.join(timeout=2.0)


if __name__ == "__main__":
    main()
