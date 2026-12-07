"""Simulated REAPER Lua bridge worker over real Atomic File-Queue IPC for integration tests."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf


class FakeReaperBridge:
    """In-memory REAPER simulator speaking the exact JSON file-queue IPC protocol."""

    def __init__(self, ipc_dir: Path) -> None:
        self.ipc_dir = Path(ipc_dir)
        self.requests_dir = self.ipc_dir / "requests"
        self.responses_dir = self.ipc_dir / "responses"
        self.renders_dir = self.ipc_dir / "renders"
        self.requests_dir.mkdir(parents=True, exist_ok=True)
        self.responses_dir.mkdir(parents=True, exist_ok=True)
        self.renders_dir.mkdir(parents=True, exist_ok=True)

        self.corrupt_next_render = False
        self.tracks: list[dict[str, Any]] = [
            {"index": 1, "name": "Kick", "volume_db": -3.0, "pan": 0.0, "mute": False, "solo": False, "fx": []},
            {"index": 2, "name": "Bass", "volume_db": -4.0, "pan": 0.0, "mute": False, "solo": False, "fx": []},
            {"index": 3, "name": "Vocal", "volume_db": 0.0, "pan": 0.0, "mute": False, "solo": False, "fx": []},
        ]
        self.snapshots: dict[str, Any] = {}
        self.recorded_ops: list[tuple[str, dict[str, Any]]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._write_heartbeat()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _write_heartbeat(self) -> None:
        hb_tmp = self.ipc_dir / "heartbeat.tmp"
        hb_json = self.ipc_dir / "heartbeat.json"
        hb_tmp.write_text(
            json.dumps(
                {
                    "timestamp": time.time(),
                    "reaper_version": "7.86/win64",
                    "project_name": "TestSession.RPP",
                    "project_path": str(self.ipc_dir / "TestSession.RPP"),
                    "tempo_bpm": 120.0,
                    "sample_rate": 48000,
                    "track_count": len(self.tracks),
                    "is_playing": False,
                }
            ),
            encoding="utf-8",
        )
        hb_tmp.replace(hb_json)

    def _loop(self) -> None:
        last_hb = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now - last_hb >= 0.4:
                self._write_heartbeat()
                last_hb = now

            for req_file in sorted(self.requests_dir.glob("req_*.json")):
                try:
                    req = json.loads(req_file.read_text(encoding="utf-8"))
                    req_file.unlink(missing_ok=True)
                except OSError:
                    continue
                res = self._handle(req["id"], req["op"], req.get("params", {}))
                res_tmp = self.responses_dir / f"res_{req['id']}.tmp"
                res_json = self.responses_dir / f"res_{req['id']}.json"
                res_tmp.write_text(json.dumps(res), encoding="utf-8")
                res_tmp.replace(res_json)
            time.sleep(0.005)

    def _write_synthetic_wav(self, out_path: Path, track_ref: Any, stage: str) -> None:
        if self.corrupt_next_render:
            self.corrupt_next_render = False
            out_path.write_bytes(b"NOT_A_VALID_WAV_FILE")
            return
        sr = 48000
        t = np.linspace(0, 1.2, int(sr * 1.2), endpoint=False)
        name = str(track_ref).lower()
        if "kick" in name or track_ref == 1:
            sig = 0.4 * np.sin(2 * np.pi * 80.0 * t)
        elif "bass" in name or track_ref == 2:
            sig = 0.35 * np.sin(2 * np.pi * 82.0 * t)
        elif stage == "pre_fx":
            # Clipped + strong 420 Hz resonance
            sig = 0.9 * np.sin(2 * np.pi * 420.0 * t) + 0.35 * np.sin(2 * np.pi * 220.0 * t)
            sig = np.clip(sig, -1.0, 1.0)
        else:
            # Post-FX cleaned & controlled
            sig = 0.12 * np.sin(2 * np.pi * 420.0 * t) + 0.30 * np.sin(2 * np.pi * 220.0 * t)
        stereo = np.column_stack([sig, sig]).astype(np.float32)
        sf.write(str(out_path), stereo, sr, subtype="FLOAT")

    def _handle(self, req_id: str, op: str, params: dict[str, Any]) -> dict[str, Any]:
        self.recorded_ops.append((op, params))
        if op == "get_project_state":
            return {"id": req_id, "ok": True, "data": {"tempo_bpm": 120.0, "tracks": self.tracks}}
        if op == "render_stem_temp":
            out = Path(params["output_path"])
            tr_ref = params.get("track", "master")
            resolved_name = str(tr_ref)
            if isinstance(tr_ref, int) and 1 <= tr_ref <= len(self.tracks):
                resolved_name = self.tracks[tr_ref - 1]["name"]
            self._write_synthetic_wav(out, tr_ref, params.get("stage", "post_fx"))
            return {
                "id": req_id,
                "ok": True,
                "data": {"output_path": str(out), "track_index": tr_ref, "track_name": resolved_name},
            }
        if op == "create_track":
            idx = len(self.tracks) + 1
            tr = {"index": idx, "name": params["name"], "volume_db": 0.0, "pan": 0.0, "mute": False, "solo": False, "fx": []}
            self.tracks.append(tr)
            return {"id": req_id, "ok": True, "data": tr}
        if op == "mix_snapshot":
            act = params["action"]
            nm = params.get("name", "Snapshot A")
            if act == "save":
                self.snapshots[nm] = len(self.tracks)
            return {"id": req_id, "ok": True, "data": {"action": act, "snapshots": list(self.snapshots.keys())}}
        if op == "list_jsfx":
            return {"id": req_id, "ok": True, "data": {"jsfx": ["JS: De-esser", "JS: Saturation"]}}
        return {"id": req_id, "ok": True, "data": {"op": op, "applied": params}}
