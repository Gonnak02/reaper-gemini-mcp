import json
import math
import threading
import time
import pytest
from reaper_gemini_mcp.ipc_client import (
    IPCClient,
    BridgeNotRunningError,
    BridgeCommandError,
    sanitize_json_numbers,
)


def test_stale_heartbeat_fails_fast(tmp_path):
    client = IPCClient(ipc_dir=tmp_path, heartbeat_max_age_sec=4.0)
    client.ensure_dirs()
    (tmp_path / "heartbeat.json").write_text(
        json.dumps({"timestamp": time.time() - 30.0, "reaper_version": "7.86"}),
        encoding="utf-8",
    )
    t0 = time.perf_counter()
    with pytest.raises(BridgeNotRunningError, match="reaper_mcp_bridge.lua"):
        client.call("get_project_state", {}, timeout_sec=5.0)
    assert (time.perf_counter() - t0) < 0.2


def test_atomic_request_response_roundtrip(tmp_path):
    client = IPCClient(ipc_dir=tmp_path)
    client.ensure_dirs()
    (tmp_path / "heartbeat.json").write_text(
        json.dumps({"timestamp": time.time(), "reaper_version": "7.86"}),
        encoding="utf-8",
    )

    def responder():
        req_dir = tmp_path / "requests"
        for _ in range(100):
            files = list(req_dir.glob("req_*.json"))
            if files:
                req = json.loads(files[0].read_text(encoding="utf-8"))
                files[0].unlink()
                res_tmp = tmp_path / "responses" / f"res_{req['id']}.tmp"
                res_json = tmp_path / "responses" / f"res_{req['id']}.json"
                res_tmp.write_text(
                    json.dumps({"id": req["id"], "ok": True, "data": {"echo": req["params"]["name"]}}),
                    encoding="utf-8",
                )
                res_tmp.replace(res_json)
                return
            time.sleep(0.005)

    t = threading.Thread(target=responder, daemon=True)
    t.start()
    result = client.call("create_track", {"name": "Voz Principal ção"}, timeout_sec=2.0)
    assert result == {"echo": "Voz Principal ção"}
    assert list((tmp_path / "responses").glob("*.json")) == []


def test_bridge_error_raises_command_error(tmp_path):
    client = IPCClient(ipc_dir=tmp_path)
    client.ensure_dirs()
    (tmp_path / "heartbeat.json").write_text(json.dumps({"timestamp": time.time()}), encoding="utf-8")

    def responder():
        for _ in range(100):
            files = list((tmp_path / "requests").glob("req_*.json"))
            if files:
                req = json.loads(files[0].read_text(encoding="utf-8"))
                files[0].unlink()
                (tmp_path / "responses" / f"res_{req['id']}.json").write_text(
                    json.dumps({"id": req["id"], "ok": False, "error": "Track 'Drums' not found"}),
                    encoding="utf-8",
                )
                return
            time.sleep(0.005)

    threading.Thread(target=responder, daemon=True).start()
    with pytest.raises(BridgeCommandError, match="Track 'Drums' not found"):
        client.call("delete_track", {"track": "Drums"}, timeout_sec=2.0)


def test_sanitize_json_numbers_replaces_nan_and_inf():
    payload = {"a": float("nan"), "b": float("inf"), "c": [1.5, float("-inf")]}
    cleaned = sanitize_json_numbers(payload)
    assert cleaned == {"a": None, "b": None, "c": [1.5, None]}
    json.dumps(cleaned, allow_nan=False)


def test_heartbeat_rename_race_retries_when_tmp_present(tmp_path):
    client = IPCClient(ipc_dir=tmp_path)
    client.ensure_dirs()
    hb_tmp = tmp_path / "heartbeat.json.tmp"
    hb_json = tmp_path / "heartbeat.json"
    payload = json.dumps({"timestamp": time.time(), "reaper_version": "7.86"})
    hb_tmp.write_text(payload, encoding="utf-8")

    def complete_rename():
        time.sleep(0.01)
        hb_tmp.replace(hb_json)

    t = threading.Thread(target=complete_rename, daemon=True)
    t.start()
    hb = client.get_heartbeat()
    assert hb is not None
    assert hb["reaper_version"] == "7.86"
