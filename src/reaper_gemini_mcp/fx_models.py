"""Verified REAPER 7.86 native plugin parameter conversions and payload builders."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

REAEQ_BAND_TYPES: dict[str, int] = {
    "master_gain": -1,
    "highpass": 0,
    "hipass": 0,
    "hpf": 0,
    "lowcut": 0,
    "lowshelf": 1,
    "loshelf": 1,
    "ls": 1,
    "band": 2,
    "bell": 2,
    "peak": 2,
    "peaking": 2,
    "notch": 3,
    "highshelf": 4,
    "hishelf": 4,
    "hs": 4,
    "lowpass": 5,
    "lopass": 5,
    "lpf": 5,
    "highcut": 5,
    "bandpass": 6,
    "bpf": 6,
    "parallel_bandpass": 7,
}

NATIVE_FX_CATALOG: list[dict[str, str]] = [
    {
        "name": "ReaEQ",
        "add_by_name": "ReaEQ",
        "category": "eq",
        "description": "Cockos multi-band parametric EQ (HPF, Low Shelf, Bell, Notch, High Shelf, LPF).",
    },
    {
        "name": "ReaComp",
        "add_by_name": "ReaComp",
        "category": "compressor",
        "description": "Cockos ultra-configurable compressor with RMS/peak detector, filters, and 3/4 sidechain.",
    },
    {
        "name": "ReaGate",
        "add_by_name": "ReaGate",
        "category": "gate",
        "description": "Cockos noise gate/expander with hysteresis, hold, pre-open, and detector filters.",
    },
    {
        "name": "ReaLimit",
        "add_by_name": "ReaLimit",
        "category": "limiter",
        "description": "Cockos brickwall true-peak mastering and bus limiter.",
    },
    {
        "name": "ReaXcomp",
        "add_by_name": "ReaXcomp",
        "category": "multiband_compressor",
        "description": "Cockos multi-band compressor for dynamic tonal control and de-essing.",
    },
    {
        "name": "ReaDelay",
        "add_by_name": "ReaDelay",
        "category": "delay",
        "description": "Cockos multi-tap delay supporting tempo-synced eighth-notes and free-time ms.",
    },
    {
        "name": "ReaVerbate",
        "add_by_name": "ReaVerbate",
        "category": "reverb",
        "description": "Cockos lightweight algorithmic room/plate-style reverb.",
    },
    {
        "name": "ReaPitch",
        "add_by_name": "ReaPitch",
        "category": "pitch",
        "description": "Cockos multi-shifter pitch/formant processor.",
    },
    {
        "name": "ReaTune",
        "add_by_name": "ReaTune",
        "category": "tuner_pitch",
        "description": "Cockos chromatic tuner and pitch correction utility.",
    },
    {
        "name": "JS: De-esser",
        "add_by_name": "JS: De-esser",
        "category": "jsfx_dynamics",
        "description": "Stock REAPER JSFX high-frequency sibilance attenuator.",
    },
    {
        "name": "JS: Saturation",
        "add_by_name": "JS: Saturation",
        "category": "jsfx_saturation",
        "description": "Stock REAPER JSFX soft-clipping harmonic saturator.",
    },
    {
        "name": "JS: Transient Controller",
        "add_by_name": "JS: Transient Controller",
        "category": "jsfx_transients",
        "description": "Stock REAPER JSFX attack/sustain transient shaper.",
    },
    {
        "name": "JS: Chorus",
        "add_by_name": "JS: Chorus",
        "category": "jsfx_modulation",
        "description": "Stock REAPER JSFX stereo chorus.",
    },
]


def db_to_reaper_linear_amp(db: float, max_amp: float = 2.0) -> float:
    """Convert dB to REAPER's raw linear amplitude parameter (0.0=-inf, 1.0=0 dB, 2.0=+6.02 dB)."""
    if not math.isfinite(db):
        return float(max_amp) if db > 0 else 0.0
    if db <= -120.0:
        return 0.0
    val = 10.0 ** (float(db) / 20.0)
    return max(0.0, min(float(max_amp), val))


def reacomp_ratio_to_norm(ratio: float) -> float:
    """Convert compression ratio R:1 into ReaComp's exact normalized 0..1 parameter."""
    if math.isinf(ratio) or ratio >= 100.0:
        return 1.0
    r = max(1.0, float(ratio))
    return max(0.0, min(1.0, (r - 1.0) / 99.0))


def reacomp_knee_to_norm(knee_db: float) -> float:
    """Convert knee width (0..24 dB) into ReaComp's exact normalized 0..1 parameter."""
    return max(0.0, min(1.0, float(knee_db) / 24.0))


def bisect_monotonic_param(
    eval_fn: Callable[[float], float],
    target: float,
    iterations: int = 22,
) -> float:
    """Find normalized x in [0.0, 1.0] for any ascending or descending monotonic display curve."""
    v0 = float(eval_fn(0.0))
    v1 = float(eval_fn(1.0))
    ascending = v1 >= v0

    lo_v, hi_v = (v0, v1) if ascending else (v1, v0)
    if target <= lo_v:
        return 0.0 if ascending else 1.0
    if target >= hi_v:
        return 1.0 if ascending else 0.0

    lo, hi = 0.0, 1.0
    for _ in range(max(1, int(iterations))):
        mid = 0.5 * (lo + hi)
        vm = float(eval_fn(mid))
        if ascending:
            if vm < target:
                lo = mid
            else:
                hi = mid
        else:
            if vm > target:
                lo = mid
            else:
                hi = mid
    return 0.5 * (lo + hi)


def build_reaeq_payload(
    track: str | int,
    bands: list[dict[str, Any]],
    master_gain_db: float = 0.0,
    fx_index: int | None = None,
    replace_existing_bands: bool = False,
) -> dict[str, Any]:
    if not bands:
        raise ValueError("At least one band specification is required for ReaEQ.")
    normalized_bands: list[dict[str, Any]] = []
    type_counters: dict[int, int] = {}

    for raw_b in bands:
        raw_type = str(raw_b.get("band_type", "band")).strip().lower().replace("-", "").replace(" ", "_")
        if raw_type not in REAEQ_BAND_TYPES or REAEQ_BAND_TYPES[raw_type] < 0:
            raise ValueError(
                f"Unsupported ReaEQ band_type '{raw_b.get('band_type')}'. "
                "Use one of: highpass/hpf, lowshelf, band/bell, notch, highshelf, lowpass/lpf, bandpass."
            )
        btype_id = REAEQ_BAND_TYPES[raw_type]
        band_idx_within_type = raw_b.get("band_index")
        if band_idx_within_type is None:
            band_idx_within_type = type_counters.get(btype_id, 0)
            type_counters[btype_id] = band_idx_within_type + 1
        else:
            band_idx_within_type = int(band_idx_within_type)

        freq_hz = float(raw_b.get("freq_hz", 1000.0))
        if not (15.0 <= freq_hz <= 24000.0):
            raise ValueError(f"ReaEQ freq_hz {freq_hz} out of valid range [15, 24000] Hz.")

        gain_db = float(raw_b.get("gain_db", 0.0))
        gain_db = max(-24.0, min(18.0, gain_db))

        # REAPER TrackFX_SetEQParam paramtype=2 expects bandwidth in octaves (when isnorm=false)
        # Accept either 'bandwidth_oct' directly or 'q' (converted via BW = 2*asinh(1/(2*Q))/ln(2))
        if "bandwidth_oct" in raw_b and raw_b["bandwidth_oct"] is not None:
            bw_oct = float(raw_b["bandwidth_oct"])
        else:
            q_val = max(0.1, min(40.0, float(raw_b.get("q", 1.0))))
            bw_oct = 2.0 * math.asinh(1.0 / (2.0 * q_val)) / math.log(2.0)
        bw_oct = max(0.05, min(6.0, bw_oct))

        normalized_bands.append(
            {
                "band_type": raw_type,
                "band_type_id": btype_id,
                "band_index": band_idx_within_type,
                "freq_hz": round(freq_hz, 2),
                "gain_db": round(gain_db, 2),
                "bandwidth_oct": round(bw_oct, 4),
                "enabled": bool(raw_b.get("enabled", True)),
            }
        )

    return {
        "track": track,
        "fx_index": fx_index,
        "master_gain_db": round(float(master_gain_db), 2),
        "replace_existing_bands": bool(replace_existing_bands),
        "bands": normalized_bands,
    }


def build_reacomp_payload(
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
    return {
        "track": track,
        "fx_index": fx_index,
        "threshold_db": float(threshold_db),
        "threshold_linear": db_to_reaper_linear_amp(threshold_db, max_amp=2.0),
        "ratio": float(ratio) if not math.isinf(ratio) else 1000.0,
        "ratio_norm": reacomp_ratio_to_norm(ratio),
        "attack_ms": max(0.0, min(500.0, float(attack_ms))),
        "release_ms": max(0.0, min(5000.0, float(release_ms))),
        "knee_db": max(0.0, min(24.0, float(knee_db))),
        "knee_norm": reacomp_knee_to_norm(knee_db),
        "rms_ms": max(0.0, min(1000.0, float(rms_ms))),
        "precomp_ms": max(0.0, min(250.0, float(precomp_ms))),
        "hipass_hz": max(0.0, min(20000.0, float(hipass_hz))),
        "lowpass_hz": max(20.0, min(20000.0, float(lowpass_hz))),
        "wet_linear": db_to_reaper_linear_amp(wet_gain_db, max_amp=2.0),
        "dry_linear": db_to_reaper_linear_amp(dry_gain_db, max_amp=2.0)
        if dry_gain_db is not None
        else None,
        "auto_makeup_norm": 1.0 if auto_makeup else 0.0,
        "sidechain_from_track": sidechain_from_track,
    }


def build_reagate_payload(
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
    return {
        "track": track,
        "fx_index": fx_index,
        "threshold_db": float(threshold_db),
        "threshold_linear": db_to_reaper_linear_amp(threshold_db, max_amp=2.0),
        "attack_ms": max(0.0, min(500.0, float(attack_ms))),
        "hold_ms": max(0.0, min(1000.0, float(hold_ms))),
        "release_ms": max(0.0, min(5000.0, float(release_ms))),
        "hysteresis_linear": db_to_reaper_linear_amp(hysteresis_db, max_amp=2.0),
        "pre_open_ms": max(0.0, min(250.0, float(pre_open_ms))),
        "hipass_hz": max(0.0, min(20000.0, float(hipass_hz))),
        "lowpass_hz": max(20.0, min(20000.0, float(lowpass_hz))),
        "dry_linear": db_to_reaper_linear_amp(dry_floor_db, max_amp=2.0)
        if dry_floor_db is not None
        else None,
    }


def build_realimit_payload(
    track: str | int,
    threshold_db: float,
    ceiling_db: float = -1.0,
    release_db_per_sec: float = 15.0,
    fx_index: int | None = None,
) -> dict[str, Any]:
    return {
        "track": track,
        "fx_index": fx_index,
        "threshold_db": max(-30.0, min(6.0, float(threshold_db))),
        "ceiling_db": max(-24.0, min(0.0, float(ceiling_db))),
        "release_db_per_sec": max(6.0, min(32.0, float(release_db_per_sec))),
    }


def build_readelay_payload(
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
    if time_ms is not None and eighth_notes is not None:
        raise ValueError("Specify either time_ms or eighth_notes for ReaDelay, not both.")
    if time_ms is None and eighth_notes is None:
        eighth_notes = 2.0  # Default quarter-note synced echo
    use_musical = eighth_notes is not None and float(eighth_notes) > 0.0
    musical_raw = max(0.0, min(1.0, float(eighth_notes or 0.0) / 256.0)) if use_musical else 0.0
    raw_time_ms = 100.0 if time_ms is None else float(time_ms)
    free_time_ms = 0.0 if use_musical else max(0.0, min(10000.0, raw_time_ms))

    return {
        "track": track,
        "fx_index": fx_index,
        "free_time_ms": free_time_ms,
        "musical_raw": musical_raw,
        "use_musical": use_musical,
        "feedback_linear": db_to_reaper_linear_amp(feedback_db, max_amp=1.0),
        "hipass_hz": max(0.0, min(20000.0, float(hipass_hz))),
        "lowpass_hz": max(20.0, min(20000.0, float(lowpass_hz))),
        "wet_linear": db_to_reaper_linear_amp(wet_db, max_amp=2.0),
        "dry_linear": db_to_reaper_linear_amp(dry_db, max_amp=2.0),
        "pan_norm": max(0.0, min(1.0, 0.5 + 0.5 * float(pan))),
        "stereo_width_norm": max(0.0, min(1.0, float(stereo_width))),
    }


def build_reaverbate_payload(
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
    return {
        "track": track,
        "fx_index": fx_index,
        "room_size": max(0.0, min(100.0, float(room_size))),
        "dampening": max(0.0, min(100.0, float(dampening))),
        "stereo_width": max(-1.0, min(1.0, float(stereo_width))),
        "initial_delay_ms": max(0.0, min(250.0, float(initial_delay_ms))),
        "hipass_hz": max(0.0, min(20000.0, float(hipass_hz))),
        "lowpass_hz": max(20.0, min(20000.0, float(lowpass_hz))),
        "wet_linear": db_to_reaper_linear_amp(wet_db, max_amp=2.0),
        "dry_linear": db_to_reaper_linear_amp(dry_db, max_amp=2.0),
    }
