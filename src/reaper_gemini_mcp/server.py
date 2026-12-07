"""FastMCP server exposing 28 REAPER control, native FX, and acoustic DSP tools to Gemini."""

from __future__ import annotations

import functools
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from .dsp_analyzer import (
    analyze_audio_file,
    compare_pre_post_analysis,
    compute_cross_track_masking,
)
from .fx_models import (
    NATIVE_FX_CATALOG,
    build_reacomp_payload,
    build_readelay_payload,
    build_reaeq_payload,
    build_reagate_payload,
    build_realimit_payload,
    build_reaverbate_payload,
)
from .ipc_client import (
    BridgeCommandError,
    BridgeNotRunningError,
    IPCClient,
    sanitize_json_numbers,
)


def _json_tool(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            res = fn(*args, **kwargs)
            if "ok" not in res:
                res = {"ok": True, **res}
            return sanitize_json_numbers(res)
        except (
            BridgeNotRunningError,
            BridgeCommandError,
            TimeoutError,
            ValueError,
            TypeError,
            OSError,
            RuntimeError,
        ) as exc:
            return sanitize_json_numbers(
                {
                    "ok": False,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }
            )

    return wrapper


def create_mcp_server(ipc_client: IPCClient | None = None) -> FastMCP:
    """Create and configure the REAPER Gemini FastMCP server."""
    client = ipc_client if ipc_client is not None else IPCClient()
    mcp = FastMCP("reaper-gemini-mcp")

    # =========================================================================
    # 1. Connection & Session Tools (6)
    # =========================================================================

    @mcp.tool()
    @_json_tool
    def reaper_status() -> dict[str, Any]:
        """Check whether REAPER and reaper_mcp_bridge.lua are running and return session summary."""
        client.ensure_dirs()
        hb = client.get_heartbeat()
        if hb is None:
            return {
                "ok": True,
                "connected": False,
                "ipc_dir": str(client.ipc_dir),
                "instructions": (
                    "Open REAPER 7.86 -> Actions (?) -> run 'Custom: Reaper Gemini MCP Bridge (Start/Stop)'."
                ),
            }
        return {
            "ok": True,
            "connected": True,
            "ipc_dir": str(client.ipc_dir),
            "heartbeat": hb,
        }

    @mcp.tool()
    @_json_tool
    def get_project_state(include_items: bool = True, include_fx: bool = True) -> dict[str, Any]:
        """Read complete REAPER project snapshot: tempo, tracks, folders, sends, items, and FX chains."""
        data = client.call(
            "get_project_state",
            {"include_items": bool(include_items), "include_fx": bool(include_fx)},
        )
        return {"ok": True, "project": data}

    @mcp.tool()
    @_json_tool
    def manage_project(
        action: str,
        path: str | None = None,
        tempo_bpm: float | None = None,
        time_sig_num: int | None = None,
        time_sig_den: int | None = None,
    ) -> dict[str, Any]:
        """Manage REAPER project: action in ('new', 'open', 'save', 'set_tempo_timesig')."""
        valid = {"new", "open", "save", "set_tempo_timesig"}
        if action not in valid:
            raise ValueError(f"action must be one of {sorted(valid)}.")
        data = client.call(
            "manage_project",
            {
                "action": action,
                "path": path,
                "tempo_bpm": tempo_bpm,
                "time_sig_num": time_sig_num,
                "time_sig_den": time_sig_den,
            },
        )
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def transport_control(
        action: str,
        position_sec: float | None = None,
        time_sel_start: float | None = None,
        time_sel_end: float | None = None,
    ) -> dict[str, Any]:
        """Control transport/cursor: action in ('play', 'stop', 'pause', 'set_cursor', 'set_time_selection')."""
        valid = {"play", "stop", "pause", "set_cursor", "set_time_selection"}
        if action not in valid:
            raise ValueError(f"action must be one of {sorted(valid)}.")
        data = client.call(
            "transport_control",
            {
                "action": action,
                "position_sec": position_sec,
                "time_sel_start": time_sel_start,
                "time_sel_end": time_sel_end,
            },
        )
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def undo_redo(action: str = "undo") -> dict[str, Any]:
        """Trigger REAPER Undo or Redo ('undo' or 'redo') and return the undo history label."""
        if action not in ("undo", "redo"):
            raise ValueError("action must be 'undo' or 'redo'.")
        data = client.call("undo_redo", {"action": action})
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def mix_snapshot(action: str = "list", name: str = "Snapshot A") -> dict[str, Any]:
        """Save, load, list, or delete non-destructive A/B mixer+FX snapshots inside the project."""
        valid = {"save", "load", "list", "delete"}
        if action not in valid:
            raise ValueError(f"action must be one of {sorted(valid)}.")
        data = client.call("mix_snapshot", {"action": action, "name": name})
        return {"ok": True, "data": data}

    # =========================================================================
    # 2. Tracks, Routing & Audio Items (7)
    # =========================================================================

    @mcp.tool()
    @_json_tool
    def create_track(
        name: str,
        index: int | None = None,
        color_hex: str | None = None,
        folder_parent_track: str | int | None = None,
    ) -> dict[str, Any]:
        """Create a new track in REAPER, optionally inside an existing folder/bus track."""
        data = client.call(
            "create_track",
            {
                "name": name,
                "index": index,
                "color_hex": color_hex,
                "folder_parent_track": folder_parent_track,
            },
        )
        return {"ok": True, "track": data}

    @mcp.tool()
    @_json_tool
    def create_tracks_batch(tracks: list[dict[str, Any]]) -> dict[str, Any]:
        """Create multiple tracks/folders in one Undo step. Each item: {name, color_hex?, is_folder?, children?: [...]}."""
        if not tracks:
            raise ValueError("tracks list must not be empty.")
        data = client.call("create_tracks_batch", {"tracks": tracks})
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def set_track_mixer(
        track: str | int,
        volume_db: float | None = None,
        pan: float | None = None,
        width: float | None = None,
        mute: bool | None = None,
        solo: bool | None = None,
        phase_invert: bool | None = None,
        name: str | None = None,
        color_hex: str | None = None,
    ) -> dict[str, Any]:
        """Update track mixer state: volume_db (-120..+12), pan (-1..+1), width (-1..+1), mute, solo, polarity."""
        data = client.call(
            "set_track_mixer",
            {
                "track": track,
                "volume_db": volume_db,
                "pan": pan,
                "width": width,
                "mute": mute,
                "solo": solo,
                "phase_invert": phase_invert,
                "name": name,
                "color_hex": color_hex,
            },
        )
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def delete_track(track: str | int) -> dict[str, Any]:
        """Delete a track by 1-based index, name, or GUID."""
        data = client.call("delete_track", {"track": track})
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def create_fx_return_bus(
        name: str,
        effect_type: str = "reverb",
        source_tracks: list[str | int] | None = None,
        send_db: float = -12.0,
        preset_style: str = "natural",
    ) -> dict[str, Any]:
        """Create a dedicated parallel Reverb (ReaVerbate) or Delay (ReaDelay) Aux Return (Dry=-inf, Wet=0dB) and wire sends."""
        eff = effect_type.strip().lower()
        if eff not in ("reverb", "delay", "slapback"):
            raise ValueError("effect_type must be 'reverb', 'delay', or 'slapback'.")
        data = client.call(
            "create_fx_return_bus",
            {
                "name": name,
                "effect_type": eff,
                "source_tracks": source_tracks or [],
                "send_db": float(send_db),
                "preset_style": preset_style,
            },
        )
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def manage_track_send(
        source_track: str | int,
        dest_track: str | int,
        action: str = "create_or_update",
        volume_db: float = 0.0,
        pan: float = 0.0,
        mode: str = "post_fader",
        sidechain: bool = False,
    ) -> dict[str, Any]:
        """Create, update, or remove a track send. Set sidechain=True to route into dest channels 3/4."""
        if action not in ("create_or_update", "remove"):
            raise ValueError("action must be 'create_or_update' or 'remove'.")
        valid_modes = {"post_fader", "pre_fx", "pre_fader"}
        if mode not in valid_modes:
            raise ValueError(f"mode must be one of {sorted(valid_modes)}.")
        data = client.call(
            "manage_track_send",
            {
                "source_track": source_track,
                "dest_track": dest_track,
                "action": action,
                "volume_db": float(volume_db),
                "pan": float(pan),
                "mode": mode,
                "sidechain": bool(sidechain),
            },
        )
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def import_audio_to_track(
        file_path: str,
        track: str | int,
        position_sec: float = 0.0,
    ) -> dict[str, Any]:
        """Import an audio file from disk onto a track at position_sec."""
        p = Path(file_path)
        if not p.exists():
            raise ValueError(f"Audio file not found: {file_path}")
        data = client.call(
            "import_audio_to_track",
            {"file_path": str(p.resolve()), "track": track, "position_sec": float(position_sec)},
        )
        return {"ok": True, "data": data}

    # =========================================================================
    # 3. Acoustic Analysis & Closed-Loop Verification (3)
    # =========================================================================

    def _render_and_analyze_single(
        track: str | int,
        stage: str,
        start_sec: float | None,
        end_sec: float | None,
    ) -> dict[str, Any]:
        wav_path = client.new_render_path(prefix=f"an_{stage}")
        try:
            render_info = client.call(
                "render_stem_temp",
                {
                    "track": track,
                    "stage": stage,
                    "output_path": str(wav_path),
                    "start_sec": start_sec,
                    "end_sec": end_sec,
                },
                timeout_sec=120.0,
            )
            metrics = analyze_audio_file(wav_path)
            metrics.pop("file_path", None)
            metrics["track_name"] = render_info.get("track_name", str(track))
            metrics["signal_stage"] = stage
            return metrics
        finally:
            wav_path.unlink(missing_ok=True)

    @mcp.tool()
    @_json_tool
    def analyze_track(
        track: str | int,
        stage: str = "pre_fx",
        start_sec: float | None = None,
        end_sec: float | None = None,
    ) -> dict[str, Any]:
        """Analyze a track's audio ('pre_fx', 'post_fx', or 'both' for closed-loop delta): LUFS, True Peak, noise floor/Gate, transients/Comp, 7-band spectrum, narrowband resonances, and phase."""
        if stage not in ("pre_fx", "post_fx", "both"):
            raise ValueError("stage must be 'pre_fx', 'post_fx', or 'both'.")
        if stage == "both":
            pre = _render_and_analyze_single(track, "pre_fx", start_sec, end_sec)
            post = _render_and_analyze_single(track, "post_fx", start_sec, end_sec)
            delta = compare_pre_post_analysis(pre, post)
            return {
                "ok": True,
                "track": track,
                "stage": "both",
                "pre_fx": pre,
                "post_fx": post,
                "delta": delta,
            }
        single = _render_and_analyze_single(track, stage, start_sec, end_sec)
        return {"ok": True, "track": track, "stage": stage, "analysis": single}

    @mcp.tool()
    @_json_tool
    def analyze_mix_masking(
        tracks: list[str | int] | None = None,
        start_sec: float | None = None,
        end_sec: float | None = None,
    ) -> dict[str, Any]:
        """Detect cross-track frequency collisions/masking across tracks (1/3-octave overlap) and suggest complementary EQ or sidechain ducking."""
        target_tracks: list[str | int]
        if tracks:
            target_tracks = list(tracks)
        else:
            proj = client.call("get_project_state", {"include_items": False, "include_fx": False})
            target_tracks = [
                t["index"]
                for t in proj.get("tracks", [])
                if not t.get("mute", False) and not t.get("is_folder", False)
            ][:12]

        if len(target_tracks) < 2:
            return {
                "ok": True,
                "analyzed_tracks": [str(t) for t in target_tracks],
                "collisions": [],
                "note": "Need at least 2 active tracks to compute cross-track masking.",
            }

        allocated_wavs: list[Path] = []
        temp_files: dict[str, Path] = {}
        try:
            for tr in target_tracks:
                wav = client.new_render_path(prefix="mask")
                allocated_wavs.append(wav)
                info = client.call(
                    "render_stem_temp",
                    {
                        "track": tr,
                        "stage": "post_fx",
                        "output_path": str(wav),
                        "start_sec": start_sec,
                        "end_sec": end_sec,
                    },
                    timeout_sec=120.0,
                )
                base_label = str(info.get("track_name") or tr)
                label = base_label
                if label in temp_files:
                    suffix_idx = info.get("track_index", tr)
                    label = f"{base_label} (#{suffix_idx})"
                    dup_n = 2
                    while label in temp_files:
                        label = f"{base_label} (#{suffix_idx}_{dup_n})"
                        dup_n += 1
                temp_files[label] = wav
            masking = compute_cross_track_masking(temp_files)
            return {"ok": True, **masking}
        finally:
            for f in allocated_wavs:
                f.unlink(missing_ok=True)

    @mcp.tool()
    @_json_tool
    def analyze_master(
        start_sec: float | None = None,
        end_sec: float | None = None,
    ) -> dict[str, Any]:
        """Render and analyze the Master Bus post-FX: integrated/short-term LUFS, True Peak dBTP, tonal balance, crest factor, clipping, and stereo phase."""
        master_metrics = _render_and_analyze_single("master", "post_fx", start_sec, end_sec)
        return {"ok": True, "master": master_metrics}

    # =========================================================================
    # 4. Native FX & Precision Processors (10)
    # =========================================================================

    @mcp.tool()
    @_json_tool
    def list_native_fx_catalog(discover_installed_jsfx: bool = False) -> dict[str, Any]:
        """List supported Cockos native plugins (ReaEQ, ReaComp, ReaGate, ReaLimit, etc.) and optional stock JSFX."""
        jsfx_list: list[str] = []
        if discover_installed_jsfx and client.get_heartbeat() is not None:
            res = client.call("list_jsfx", {})
            jsfx_list = res.get("jsfx", [])
        return {
            "ok": True,
            "cockos_and_curated_native_fx": NATIVE_FX_CATALOG,
            "discovered_jsfx": jsfx_list,
        }

    @mcp.tool()
    @_json_tool
    def get_track_fx_chain(
        track: str | int,
        include_all_params: bool = False,
    ) -> dict[str, Any]:
        """Inspect all FX instances on a track (or 'master') with formatted parameter displays."""
        data = client.call(
            "get_track_fx_chain",
            {"track": track, "include_all_params": bool(include_all_params)},
        )
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def configure_reaeq(
        track: str | int,
        bands: list[dict[str, Any]],
        master_gain_db: float = 0.0,
        fx_index: int | None = None,
        replace_existing_bands: bool = False,
    ) -> dict[str, Any]:
        """Add or update ReaEQ on a track in real units. Each band: {band_type: 'hpf'|'lowshelf'|'bell'|'notch'|'highshelf'|'lpf', freq_hz, gain_db?, q?, enabled?}."""
        payload = build_reaeq_payload(
            track=track,
            bands=bands,
            master_gain_db=master_gain_db,
            fx_index=fx_index,
            replace_existing_bands=replace_existing_bands,
        )
        data = client.call("configure_reaeq", payload)
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def configure_reacomp(
        track: str | int,
        threshold_db: float,
        ratio: float,
        attack_ms: float = 15.0,
        release_ms: float = 120.0,
        knee_db: float = 6.0,
        rms_ms: float = 5.0,
        precomp_ms: float = 0.0,
        hipass_hz: float = 0.0,
        lowpass_hz: float = 20000.0,
        wet_gain_db: float = 0.0,
        dry_gain_db: float | None = None,
        auto_makeup: bool = False,
        sidechain_from_track: str | int | None = None,
        fx_index: int | None = None,
    ) -> dict[str, Any]:
        """Add or update ReaComp with calibrated dB/ratio/ms/Hz controls and optional automatic 3/4 sidechain routing."""
        payload = build_reacomp_payload(
            track=track,
            threshold_db=threshold_db,
            ratio=ratio,
            attack_ms=attack_ms,
            release_ms=release_ms,
            knee_db=knee_db,
            rms_ms=rms_ms,
            precomp_ms=precomp_ms,
            hipass_hz=hipass_hz,
            lowpass_hz=lowpass_hz,
            wet_gain_db=wet_gain_db,
            dry_gain_db=dry_gain_db,
            auto_makeup=auto_makeup,
            sidechain_from_track=sidechain_from_track,
            fx_index=fx_index,
        )
        data = client.call("configure_reacomp", payload)
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def configure_reagate(
        track: str | int,
        threshold_db: float,
        attack_ms: float = 3.0,
        hold_ms: float = 50.0,
        release_ms: float = 150.0,
        hysteresis_db: float = 0.0,
        pre_open_ms: float = 1.0,
        hipass_hz: float = 0.0,
        lowpass_hz: float = 20000.0,
        dry_floor_db: float | None = None,
        fx_index: int | None = None,
    ) -> dict[str, Any]:
        """Add or update ReaGate with calibrated threshold_db, hysteresis_db, attack/hold/release ms, and detector filters."""
        payload = build_reagate_payload(
            track=track,
            threshold_db=threshold_db,
            attack_ms=attack_ms,
            hold_ms=hold_ms,
            release_ms=release_ms,
            hysteresis_db=hysteresis_db,
            pre_open_ms=pre_open_ms,
            hipass_hz=hipass_hz,
            lowpass_hz=lowpass_hz,
            dry_floor_db=dry_floor_db,
            fx_index=fx_index,
        )
        data = client.call("configure_reagate", payload)
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def configure_realimit(
        track: str | int = "master",
        threshold_db: float = -3.0,
        ceiling_db: float = -1.0,
        release_db_per_sec: float = 15.0,
        fx_index: int | None = None,
    ) -> dict[str, Any]:
        """Add or update ReaLimit brickwall limiter on 'master' or any bus/track."""
        payload = build_realimit_payload(
            track=track,
            threshold_db=threshold_db,
            ceiling_db=ceiling_db,
            release_db_per_sec=release_db_per_sec,
            fx_index=fx_index,
        )
        data = client.call("configure_realimit", payload)
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def configure_readelay(
        track: str | int,
        time_ms: float | None = None,
        eighth_notes: float | None = None,
        feedback_db: float = -12.0,
        hipass_hz: float = 120.0,
        lowpass_hz: float = 6000.0,
        wet_db: float = -12.0,
        dry_db: float = 0.0,
        pan: float = 0.0,
        stereo_width: float = 1.0,
        fx_index: int | None = None,
    ) -> dict[str, Any]:
        """Add or update ReaDelay using tempo-synced eighth_notes (e.g. 2.0 = quarter note) or free-time time_ms."""
        payload = build_readelay_payload(
            track=track,
            time_ms=time_ms,
            eighth_notes=eighth_notes,
            feedback_db=feedback_db,
            hipass_hz=hipass_hz,
            lowpass_hz=lowpass_hz,
            wet_db=wet_db,
            dry_db=dry_db,
            pan=pan,
            stereo_width=stereo_width,
            fx_index=fx_index,
        )
        data = client.call("configure_readelay", payload)
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def configure_reaverbate(
        track: str | int,
        room_size: float = 50.0,
        dampening: float = 50.0,
        stereo_width: float = 1.0,
        initial_delay_ms: float = 20.0,
        hipass_hz: float = 150.0,
        lowpass_hz: float = 8000.0,
        wet_db: float = -12.0,
        dry_db: float = 0.0,
        fx_index: int | None = None,
    ) -> dict[str, Any]:
        """Add or update ReaVerbate native algorithmic reverb with room size, dampening, pre-delay, and EQ filters."""
        payload = build_reaverbate_payload(
            track=track,
            room_size=room_size,
            dampening=dampening,
            stereo_width=stereo_width,
            initial_delay_ms=initial_delay_ms,
            hipass_hz=hipass_hz,
            lowpass_hz=lowpass_hz,
            wet_db=wet_db,
            dry_db=dry_db,
            fx_index=fx_index,
        )
        data = client.call("configure_reaverbate", payload)
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def manage_fx(
        track: str | int,
        action: str,
        fx_name: str | None = None,
        fx_index: int | None = None,
        dest_index: int | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Manage track/master FX chain: action in ('add', 'remove', 'set_enabled', 'move'). Native Cockos & JSFX only."""
        valid = {"add", "remove", "set_enabled", "move"}
        if action not in valid:
            raise ValueError(f"action must be one of {sorted(valid)}.")
        if action == "add":
            if not fx_name:
                raise ValueError("fx_name is required when action='add'.")
            cleaned = fx_name.strip()
            upper = cleaned.upper()
            for prefix in ("VST3:", "VST3I:", "VST:", "VSTI:"):
                if upper.startswith(prefix):
                    cleaned = cleaned[len(prefix) :].strip()
                    upper = cleaned.upper()
                    break
            if upper.endswith("(COCKOS)"):
                cleaned = cleaned[: -len("(COCKOS)")].strip()
                upper = cleaned.upper()
            cockos_whitelist = {
                "REAEQ",
                "REACOMP",
                "REAGATE",
                "REALIMIT",
                "REAXCOMP",
                "READELAY",
                "REAVERBATE",
                "REAVERB",
                "REAPITCH",
                "REATUNE",
                "REASYNTH",
                "REAFIR",
                "REACONTROLMIDI",
                "REASURROUNDPAN",
                "REASTREAM",
                "REACAST",
                "REAINSTALL",
                "REANINJAM",
                "REASAMPLOMATIC5000",
                "REASYNDROME",
                "REAVOICE",
                "REAVOCODE",
            }
            is_jsfx = fx_name.strip().upper().startswith("JS:")
            if not (is_jsfx or upper in cockos_whitelist):
                raise ValueError(
                    f"Only native REAPER Cockos plugins (ReaEQ, ReaComp, etc.) and stock JSFX ('JS:*') are allowed; got '{fx_name}'."
                )
        data = client.call(
            "manage_fx",
            {
                "track": track,
                "action": action,
                "fx_name": fx_name,
                "fx_index": fx_index,
                "dest_index": dest_index,
                "enabled": enabled,
            },
        )
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def set_fx_params(
        track: str | int,
        fx_index: int,
        params: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Set parameters on any native FX/JSFX. Each item: {param: index_or_name, target_display?: number, normalized?: float, raw?: float}."""
        if not params:
            raise ValueError("params list must not be empty.")
        data = client.call(
            "set_fx_params",
            {"track": track, "fx_index": int(fx_index), "params": params},
        )
        return {"ok": True, "data": data}

    # =========================================================================
    # 5. Rendering / Export (2)
    # =========================================================================

    @mcp.tool()
    @_json_tool
    def render_mix(
        output_path: str,
        bounds: str = "entire_project",
        start_sec: float | None = None,
        end_sec: float | None = None,
        sample_rate: int | None = None,
        normalize_lufs: float | None = None,
    ) -> dict[str, Any]:
        """Render the Master Mix to output_path (.wav). bounds in ('entire_project', 'time_selection', 'custom_range')."""
        valid_bounds = {"entire_project", "time_selection", "custom_range"}
        if bounds not in valid_bounds:
            raise ValueError(f"bounds must be one of {sorted(valid_bounds)}.")
        if bounds == "custom_range":
            if start_sec is None or end_sec is None or not (0.0 <= float(start_sec) < float(end_sec)):
                raise ValueError("bounds='custom_range' requires 0 <= start_sec < end_sec.")
        out = Path(output_path).expanduser().resolve()
        if out.suffix and out.suffix.lower() != ".wav":
            raise ValueError(f"render_mix outputs WAV files (.wav); got suffix '{out.suffix}'.")
        out = out.with_suffix(".wav")
        out.parent.mkdir(parents=True, exist_ok=True)
        data = client.call(
            "render_mix",
            {
                "output_path": str(out),
                "bounds": bounds,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "sample_rate": sample_rate,
                "normalize_lufs": normalize_lufs,
            },
            timeout_sec=180.0,
        )
        return {"ok": True, "data": data}

    @mcp.tool()
    @_json_tool
    def render_stems(
        output_dir: str,
        tracks: list[str | int] | None = None,
    ) -> dict[str, Any]:
        """Render processed post-FX stems (.wav) for specified tracks (or all unmuted tracks) into output_dir."""
        out_dir = Path(output_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        data = client.call(
            "render_stems",
            {"output_dir": str(out_dir), "tracks": tracks},
            timeout_sec=180.0,
        )
        return {"ok": True, "data": data}

    return mcp


def main() -> None:
    """Console entry point for stdio MCP server."""
    create_mcp_server().run(transport="stdio")


if __name__ == "__main__":
    main()
