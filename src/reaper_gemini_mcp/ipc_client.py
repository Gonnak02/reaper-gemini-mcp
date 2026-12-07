"""Atomic File-Queue IPC client communicating with REAPER's Lua 5.4 bridge."""

from __future__ import annotations

import json
import math
import os
import time
import uuid
from pathlib import Path
from typing import Any


class BridgeNotRunningError(RuntimeError):
    """Raised when REAPER or reaper_mcp_bridge.lua is not actively heartbeating."""


class BridgeCommandError(RuntimeError):
    """Raised when reaper_mcp_bridge.lua reports an execution failure."""


def sanitize_json_numbers(value: Any) -> Any:
    """Recursively convert NaN/Infinity to None and NumPy scalars to Python types."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): sanitize_json_numbers(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_json_numbers(v) for v in value]
    # Handle numpy scalars without forcing a hard import if not loaded yet
    item_fn = getattr(value, "item", None)
    if callable(item_fn):
        return sanitize_json_numbers(item_fn())
    return value


def default_ipc_dir() -> Path:
    env_dir = os.environ.get("REAPER_MCP_IPC_DIR")
    if env_dir:
        return Path(env_dir)
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home()
    return base / "reaper-gemini-mcp" / "ipc"


class IPCClient:
    """Thread-safe atomic file-queue client for REAPER Lua bridge communication."""

    def __init__(
        self,
        ipc_dir: Path | str | None = None,
        heartbeat_max_age_sec: float = 4.0,
    ) -> None:
        self.ipc_dir = Path(ipc_dir) if ipc_dir is not None else default_ipc_dir()
        self.heartbeat_max_age_sec = float(heartbeat_max_age_sec)

    @property
    def requests_dir(self) -> Path:
        return self.ipc_dir / "requests"

    @property
    def responses_dir(self) -> Path:
        return self.ipc_dir / "responses"

    @property
    def renders_dir(self) -> Path:
        return self.ipc_dir / "renders"

    @property
    def heartbeat_path(self) -> Path:
        return self.ipc_dir / "heartbeat.json"

    def ensure_dirs(self) -> None:
        self.requests_dir.mkdir(parents=True, exist_ok=True)
        self.responses_dir.mkdir(parents=True, exist_ok=True)
        self.renders_dir.mkdir(parents=True, exist_ok=True)

    def _read_json_with_retry(self, path: Path, attempts: int = 4) -> dict[str, Any] | None:
        tmp_sibling = path.with_name(path.name + ".tmp")
        tmp_alt = path.with_suffix(".tmp")
        for idx in range(attempts):
            try:
                raw = path.read_text(encoding="utf-8")
                return json.loads(raw)
            except FileNotFoundError:
                if idx + 1 < attempts and (tmp_sibling.exists() or tmp_alt.exists()):
                    time.sleep(0.015)
                    continue
                return None
            except (PermissionError, OSError, json.JSONDecodeError):
                if idx + 1 < attempts:
                    time.sleep(0.015)
        return None

    def get_heartbeat(self) -> dict[str, Any] | None:
        hb = self._read_json_with_retry(self.heartbeat_path)
        if not isinstance(hb, dict):
            return None
        ts = hb.get("timestamp")
        if not isinstance(ts, (int, float)):
            return None
        age = time.time() - float(ts)
        if age > self.heartbeat_max_age_sec:
            return None
        hb["age_sec"] = round(max(0.0, age), 3)
        return hb

    def require_live_bridge(self) -> dict[str, Any]:
        hb = self.get_heartbeat()
        if hb is None:
            raise BridgeNotRunningError(
                f"REAPER bridge is not active in '{self.ipc_dir}'. "
                "Open REAPER 7.86, open Actions (?), and run 'reaper_mcp_bridge.lua' "
                "(Custom: Reaper Gemini MCP Bridge)."
            )
        return hb

    def new_render_path(self, prefix: str = "stem") -> Path:
        self.ensure_dirs()
        safe_prefix = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in prefix)
        return self.renders_dir / f"{safe_prefix}_{uuid.uuid4().hex}.wav"

    def call(
        self,
        op: str,
        params: dict[str, Any] | None = None,
        timeout_sec: float = 10.0,
    ) -> dict[str, Any]:
        self.ensure_dirs()
        self.require_live_bridge()

        req_id = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:10]}"
        req_tmp = self.requests_dir / f"req_{req_id}.tmp"
        req_json = self.requests_dir / f"req_{req_id}.json"
        res_json = self.responses_dir / f"res_{req_id}.json"

        payload = sanitize_json_numbers(
            {
                "id": req_id,
                "op": op,
                "params": params or {},
            }
        )
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        req_tmp.write_text(encoded, encoding="utf-8")
        req_tmp.replace(req_json)

        deadline = time.monotonic() + float(timeout_sec)
        try:
            while time.monotonic() < deadline:
                if res_json.exists():
                    res = self._read_json_with_retry(res_json, attempts=4)
                    try:
                        res_json.unlink(missing_ok=True)
                    except OSError:
                        pass
                    if not isinstance(res, dict):
                        raise BridgeCommandError(
                            f"Corrupted response from REAPER bridge for operation '{op}'."
                        )
                    if not res.get("ok", False):
                        err_msg = str(res.get("error") or f"REAPER operation '{op}' failed.")
                        raise BridgeCommandError(err_msg)
                    data = res.get("data")
                    return data if isinstance(data, dict) else {"value": data}
                time.sleep(0.01)

            raise TimeoutError(
                f"Timed out after {timeout_sec:.1f}s waiting for REAPER bridge operation '{op}'."
            )
        finally:
            try:
                req_tmp.unlink(missing_ok=True)
                req_json.unlink(missing_ok=True)
            except OSError:
                pass
