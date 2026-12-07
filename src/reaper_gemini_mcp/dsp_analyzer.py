"""Acoustic DSP analysis, surgical resonance detection, and cross-track masking engine."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy import ndimage, signal

from .ipc_client import sanitize_json_numbers

FLOOR_DB = -120.0
EPS = 1e-12

MIX_BANDS: tuple[tuple[str, float, float], ...] = (
    ("sub_bass", 20.0, 60.0),
    ("bass", 60.0, 200.0),
    ("low_mids_mud", 200.0, 500.0),
    ("midrange", 500.0, 2000.0),
    ("upper_mids_presence", 2000.0, 5000.0),
    ("sibilance_harshness", 5000.0, 9000.0),
    ("air", 9000.0, 20000.0),
)

ISO_THIRD_OCTAVE_CENTERS: tuple[float, ...] = (
    31.5, 40.0, 50.0, 63.0, 80.0, 100.0, 125.0, 160.0, 200.0, 250.0,
    315.0, 400.0, 500.0, 630.0, 800.0, 1000.0, 1250.0, 1600.0, 2000.0,
    2500.0, 3150.0, 4000.0, 5000.0, 6300.0, 8000.0, 10000.0, 12500.0,
)


def _amp_to_db(amp: float) -> float:
    if not math.isfinite(amp) or amp <= 1e-6:
        return FLOOR_DB
    return round(max(FLOOR_DB, 20.0 * math.log10(amp)), 2)


def _power_to_db(power: float) -> float:
    if not math.isfinite(power) or power <= 1e-12:
        return FLOOR_DB
    return round(max(FLOOR_DB, 10.0 * math.log10(power)), 2)


def _compute_true_peak_dbtp(data: np.ndarray) -> float:
    """Compute 4x oversampled True Peak in dBTP efficiently."""
    n_samples = data.shape[0]
    if n_samples == 0:
        return FLOOR_DB
    if n_samples <= 524288:
        oversampled = signal.resample_poly(data, 4, 1, axis=0)
        return _amp_to_db(float(np.max(np.abs(oversampled))))

    # For multi-minute files, inspect the 24 loudest 8192-sample blocks with 256-sample pad
    block = 8192
    n_blocks = n_samples // block
    trimmed = np.max(np.abs(data[: n_blocks * block]), axis=1).reshape(n_blocks, block)
    block_peaks = np.max(trimmed, axis=1)
    top_indices = np.argsort(block_peaks)[-24:]
    max_tp = float(np.max(np.abs(data)))
    for b_idx in top_indices:
        start = max(0, int(b_idx) * block - 256)
        end = min(n_samples, (int(b_idx) + 1) * block + 256)
        chunk_os = signal.resample_poly(data[start:end], 4, 1, axis=0)
        max_tp = max(max_tp, float(np.max(np.abs(chunk_os))))
    return _amp_to_db(max_tp)


def _compute_lufs(data: np.ndarray, sr: int) -> tuple[float | None, float | None]:
    duration = data.shape[0] / float(sr)
    if duration < 0.4 or float(np.max(np.abs(data))) <= 1e-5:
        return None, None
    meter = pyln.Meter(sr)
    try:
        integrated = float(meter.integrated_loudness(data))
        if not math.isfinite(integrated) or integrated < -100.0:
            integrated_out = None
        else:
            integrated_out = round(integrated, 2)
    except ValueError:
        integrated_out = None

    short_term_max: float | None = None
    win = int(3.0 * sr)
    hop = int(1.0 * sr)
    if data.shape[0] >= win:
        vals: list[float] = []
        for pos in range(0, data.shape[0] - win + 1, hop):
            chunk = data[pos : pos + win]
            if float(np.max(np.abs(chunk))) <= 1e-5:
                continue
            try:
                st = float(meter.integrated_loudness(chunk))
                if math.isfinite(st) and st > -100.0:
                    vals.append(st)
            except ValueError:
                continue
        if vals:
            short_term_max = round(max(vals), 2)
    else:
        short_term_max = integrated_out

    return integrated_out, short_term_max


def _framed_rms(arr: np.ndarray, win_len: int) -> np.ndarray:
    """Compute per-frame RMS safely even when 0 <= len(arr) < win_len."""
    if arr.size == 0:
        return np.array([0.0], dtype=np.float64)
    if len(arr) < win_len:
        return np.array([math.sqrt(float(np.mean(arr ** 2)) + EPS)], dtype=np.float64)
    n_frames = len(arr) // win_len
    reshaped = arr[: n_frames * win_len].reshape(n_frames, win_len)
    return np.sqrt(np.mean(reshaped ** 2, axis=1) + EPS)


def _extract_active_signal_and_gate(
    mono: np.ndarray, sr: int, peak_dbfs: float
) -> tuple[np.ndarray, dict[str, Any], dict[str, Any]]:
    if mono.size == 0 or sr <= 0:
        return (
            mono,
            {
                "noise_floor_dbfs": FLOOR_DB,
                "signal_floor_dbfs": FLOOR_DB,
                "snr_db": 0.0,
                "gate_status": "clean_digital_silence",
                "recommended_reagate": None,
            },
            {
                "active_rms_dbfs": FLOOR_DB,
                "active_crest_db": 0.0,
                "transient_to_body_db": 0.0,
                "dynamic_spread_db": 0.0,
                "median_inter_onset_ms": 350.0,
                "recommended_reacomp": {
                    "threshold_db": -18.0,
                    "ratio": 2.0,
                    "attack_ms": 15.0,
                    "release_ms": 120.0,
                    "knee_db": 6.0,
                },
            },
        )

    frame_len = max(64, int(sr * 0.05))  # 50 ms frames
    if len(mono) < frame_len:
        padded = mono.reshape(1, -1)
    else:
        n_frames = len(mono) // frame_len
        padded = mono[: n_frames * frame_len].reshape(n_frames, frame_len)
    frame_rms = np.sqrt(np.mean(padded ** 2, axis=1) + EPS)
    frame_db = np.maximum(FLOOR_DB, 20.0 * np.log10(np.maximum(frame_rms, 1e-6)))

    noise_floor_db = float(np.percentile(frame_db, 15))
    signal_floor_db = float(np.percentile(frame_db, 85))
    p95_db = float(np.percentile(frame_db, 95))
    snr_db = round(max(0.0, signal_floor_db - noise_floor_db), 2)

    active_mask = (frame_db >= max(noise_floor_db + 6.0, p95_db - 30.0)) & (frame_db > -75.0)
    if not np.any(active_mask):
        active_mask = frame_db >= np.max(frame_db) - 12.0

    active_frames = padded[active_mask]
    active_mono = active_frames.reshape(-1) if active_frames.size > 0 else mono
    active_rms_lin = float(np.sqrt(np.mean(active_mono ** 2))) if active_mono.size > 0 else 0.0
    active_rms_db = _amp_to_db(active_rms_lin)

    active_frame_dbs = frame_db[active_mask]
    dynamic_spread_db = (
        round(float(np.percentile(active_frame_dbs, 95) - np.percentile(active_frame_dbs, 50)), 2)
        if active_frame_dbs.size >= 2
        else 0.0
    )

    # Fast 5 ms envelope vs slow 50 ms RMS for transient detection
    fast_len = max(16, int(sr * 0.005))
    fast_rms = _framed_rms(active_mono, fast_len)
    fast_p98_db = _amp_to_db(float(np.percentile(fast_rms, 98)))
    transient_to_body_db = round(max(0.0, fast_p98_db - active_rms_db), 2)
    is_percussive = transient_to_body_db >= 7.5

    # Inter-onset timing from positive energy flux on 10 ms hop
    hop_len = max(32, int(sr * 0.01))
    env_10ms = _framed_rms(mono, hop_len)
    flux = np.maximum(0.0, np.diff(env_10ms, prepend=env_10ms[0]))
    flux_max = float(np.max(flux))
    median_inter_onset_ms = 350.0
    if flux_max > 1e-5 and len(flux) > 5:
        onset_peaks, _ = signal.find_peaks(flux, height=flux_max * 0.25, distance=max(1, int(0.04 * sr / hop_len)))
        if len(onset_peaks) >= 2:
            diffs_ms = np.diff(onset_peaks) * (hop_len * 1000.0 / sr)
            median_inter_onset_ms = round(float(np.median(diffs_ms)), 1)

    # Gate recommendation
    if peak_dbfs <= -75.0 or noise_floor_db <= -75.0:
        gate_status = "clean_digital_silence"
        rec_gate = None
    elif snr_db < 8.0:
        gate_status = "continuous_bed_or_low_snr"
        rec_gate = None
    else:
        gate_status = "gatable_noise_floor"
        raw_thresh = noise_floor_db + min(8.0, max(4.0, snr_db * 0.25))
        safe_thresh = min(signal_floor_db - 6.0, raw_thresh)
        rec_gate = {
            "threshold_db": round(float(np.clip(safe_thresh, -60.0, -14.0)), 1),
            "hysteresis_db": -3.0,
            "attack_ms": 1.0 if is_percussive else 3.0,
            "hold_ms": 35.0 if is_percussive else 80.0,
            "release_ms": 80.0 if is_percussive else 220.0,
        }

    # Compressor recommendation
    active_crest_db = round(max(0.0, peak_dbfs - active_rms_db), 2) if peak_dbfs > -100.0 else 0.0
    if active_crest_db > 14.0 or dynamic_spread_db > 9.0:
        comp_ratio = 4.0
    elif active_crest_db > 9.5 or dynamic_spread_db > 5.0:
        comp_ratio = 3.0
    else:
        comp_ratio = 2.0

    comp_thresh = round(
        float(np.clip(active_rms_db + min(5.0, active_crest_db * 0.2), -36.0, -3.0)), 1
    )
    comp_attack = 22.0 if is_percussive else 12.0
    comp_release = round(float(np.clip(median_inter_onset_ms * 0.25, 55.0, 220.0)), 1)
    comp_knee = 3.0 if is_percussive else 6.0

    gate_info = {
        "noise_floor_dbfs": round(noise_floor_db, 2),
        "signal_floor_dbfs": round(signal_floor_db, 2),
        "snr_db": snr_db,
        "gate_status": gate_status,
        "recommended_reagate": rec_gate,
    }
    comp_info = {
        "active_rms_dbfs": active_rms_db,
        "active_crest_db": active_crest_db,
        "transient_to_body_db": transient_to_body_db,
        "dynamic_spread_db": dynamic_spread_db,
        "median_inter_onset_ms": median_inter_onset_ms,
        "recommended_reacomp": {
            "threshold_db": comp_thresh,
            "ratio": comp_ratio,
            "attack_ms": comp_attack,
            "release_ms": comp_release,
            "knee_db": comp_knee,
        },
    }
    return active_mono, gate_info, comp_info


def _analyze_spectrum_and_resonances(active_mono: np.ndarray, sr: int) -> dict[str, Any]:
    nyq = sr / 2.0
    if active_mono.size < 128 or float(np.max(np.abs(active_mono))) <= 1e-6:
        return {
            "spectral_centroid_hz": 0.0,
            "low_mid_tilt_db": 0.0,
            "sibilance_ratio_db": 0.0,
            "suggested_hpf_hz": None,
            "bands_db": {name: FLOOR_DB for name, _, _ in MIX_BANDS},
            "resonances": [],
        }

    nperseg = min(8192, len(active_mono))
    freqs, psd = signal.welch(active_mono, fs=sr, window="hann", nperseg=nperseg)
    valid = (freqs >= 20.0) & (freqs <= min(20000.0, nyq))
    f_val = freqs[valid]
    p_val = psd[valid]
    total_power = float(np.sum(p_val)) + EPS

    centroid_hz = round(float(np.sum(f_val * p_val) / total_power), 1)

    bands_db: dict[str, float] = {}
    for name, lo, hi in MIX_BANDS:
        hi_clamped = min(hi, nyq)
        if lo >= hi_clamped:
            bands_db[name] = FLOOR_DB
            continue
        mask = (freqs >= lo) & (freqs < hi_clamped)
        share = float(np.sum(psd[mask])) / total_power if np.any(mask) else 0.0
        bands_db[name] = _power_to_db(share)

    def _band_pwr(lo: float, hi: float) -> float:
        m = (freqs >= lo) & (freqs < min(hi, nyq))
        return float(np.sum(psd[m])) + EPS

    low_mid_tilt_db = round(10.0 * math.log10(_band_pwr(200.0, 500.0) / _band_pwr(500.0, 2000.0)), 2)
    sibilance_ratio_db = round(
        10.0 * math.log10(_band_pwr(5000.0, 9000.0) / _band_pwr(1000.0, 4000.0)), 2
    )

    # Estimate low-end fundamental floor for safe HPF suggestion
    low_sub_share = _band_pwr(20.0, 90.0) / total_power
    if low_sub_share > 0.35:
        suggested_hpf_hz: float | None = 30.0
    else:
        cum_pwr = np.cumsum(p_val) / total_power
        idx_03 = int(np.searchsorted(cum_pwr, 0.03))
        f_floor = float(f_val[min(idx_03, len(f_val) - 1)])
        suggested_hpf_hz = round(float(np.clip(f_floor * 0.8, 35.0, 130.0)), 1)

    # Narrowband resonance detection on a 48-bins/octave log-frequency grid
    resonances: list[dict[str, Any]] = []
    hi_res_hz = min(12000.0, nyq * 0.95)
    if hi_res_hz > 120.0 and len(f_val) >= 32:
        bins_per_oct = 48
        n_oct = math.log2(hi_res_hz / 60.0)
        n_grid = max(64, int(bins_per_oct * n_oct))
        log_grid = np.geomspace(60.0, hi_res_hz, num=n_grid)
        psd_db_lin = 10.0 * np.log10(np.maximum(psd, 1e-20))
        grid_db = np.interp(log_grid, freqs, psd_db_lin)

        # Median filter over ~0.6 octave (29 bins) ignores narrow ringing peaks while tracking body
        baseline_db = ndimage.median_filter(grid_db, size=29, mode="nearest")
        residual_db = grid_db - baseline_db

        peaks, props = signal.find_peaks(
            residual_db,
            height=5.5,
            prominence=5.5,
            distance=8,
            width=1,
        )
        peak_order = np.argsort(props["prominences"])[::-1][:5]
        for idx_p in peak_order:
            pk = int(peaks[idx_p])
            prom = float(props["prominences"][idx_p])
            width_bins = max(1.0, float(props["widths"][idx_p]))
            bw_oct = width_bins / float(bins_per_oct)
            # Standard BW(oct) -> Q conversion
            denom = 2.0 * math.sinh(math.log(2.0) / 2.0 * bw_oct)
            est_q = float(np.clip(1.0 / max(denom, 0.05), 1.5, 10.0))
            cut_db = -round(min(6.0, prom * 0.45), 1)
            resonances.append(
                {
                    "freq_hz": round(float(log_grid[pk]), 1),
                    "prominence_db": round(prom, 2),
                    "estimated_q": round(est_q, 2),
                    "suggested_cut_db": cut_db,
                }
            )

    return {
        "spectral_centroid_hz": centroid_hz,
        "low_mid_tilt_db": low_mid_tilt_db,
        "sibilance_ratio_db": sibilance_ratio_db,
        "suggested_hpf_hz": suggested_hpf_hz,
        "bands_db": bands_db,
        "resonances": resonances,
    }


def _analyze_stereo(data: np.ndarray) -> dict[str, Any]:
    if data.shape[1] < 2:
        return {
            "is_stereo": False,
            "phase_correlation": 1.0,
            "stereo_width": 0.0,
            "mono_loss_db": 0.0,
        }
    left = data[:, 0]
    right = data[:, 1]
    l_energy = float(np.sum(left ** 2))
    r_energy = float(np.sum(right ** 2))
    if l_energy <= 1e-12 and r_energy <= 1e-12:
        return {
            "is_stereo": True,
            "phase_correlation": 1.0,
            "stereo_width": 0.0,
            "mono_loss_db": 0.0,
        }
    denom = math.sqrt(l_energy * r_energy) + EPS
    corr = float(np.clip(np.sum(left * right) / denom, -1.0, 1.0))

    mid = 0.5 * (left + right)
    side = 0.5 * (left - right)
    m_rms = math.sqrt(float(np.mean(mid ** 2)) + EPS)
    s_rms = math.sqrt(float(np.mean(side ** 2)) + EPS)
    width = float(np.clip(s_rms / (m_rms + s_rms), 0.0, 1.0))

    stereo_rms = math.sqrt(0.5 * float(np.mean(left ** 2) + np.mean(right ** 2)) + EPS)
    mono_loss_db = round(20.0 * math.log10(m_rms / stereo_rms), 2)

    return {
        "is_stereo": True,
        "phase_correlation": round(corr, 3),
        "stereo_width": round(width, 3),
        "mono_loss_db": mono_loss_db,
    }


def analyze_audio_file(wav_path: str | Path) -> dict[str, Any]:
    """Perform comprehensive per-track acoustic analysis on a WAV file."""
    path = Path(wav_path)
    data, sr = sf.read(str(path), always_2d=True, dtype="float64")
    n_samples, channels = data.shape
    duration_sec = round(n_samples / float(sr), 3) if sr > 0 else 0.0

    mono = np.mean(data, axis=1) if n_samples > 0 else np.zeros(0, dtype=np.float64)
    peak_lin = float(np.max(np.abs(data))) if n_samples > 0 else 0.0
    peak_dbfs = _amp_to_db(peak_lin)
    true_peak_dbtp = _compute_true_peak_dbtp(data) if peak_lin > 1e-6 else FLOOR_DB
    rms_lin = float(np.sqrt(np.mean(data ** 2))) if n_samples > 0 else 0.0
    rms_dbfs = _amp_to_db(rms_lin)
    dc_offset = round(float(np.mean(mono)), 6) if n_samples > 0 else 0.0
    clipped_samples = int(np.sum(np.max(np.abs(data), axis=1) >= 0.9999)) if n_samples > 0 else 0

    lufs_int, lufs_st = _compute_lufs(data, sr)
    active_mono, gate_info, comp_row = _extract_active_signal_and_gate(mono, sr, peak_dbfs)
    active_rms_dbfs = comp_row.pop("active_rms_dbfs")
    crest_factor_db = round(max(0.0, peak_dbfs - active_rms_dbfs), 2) if peak_lin > 1e-6 else 0.0

    spec_info = _analyze_spectrum_and_resonances(active_mono, sr)
    stereo_info = _analyze_stereo(data)

    warnings: list[str] = []
    if clipped_samples > 0 or true_peak_dbtp >= 0.0:
        warnings.append(
            f"Clipping/intersample peak detected (True Peak {true_peak_dbtp} dBTP, {clipped_samples} clipped samples)."
        )
    elif true_peak_dbtp > -1.0:
        warnings.append(f"Low peak headroom ({true_peak_dbtp} dBTP > -1.0 dBTP).")
    if abs(dc_offset) > 0.001:
        warnings.append(f"DC offset detected ({dc_offset}); apply high-pass filter.")
    if spec_info["low_mid_tilt_db"] > 9.0:
        warnings.append(
            f"Boxy/muddy low-mid buildup (200-500 Hz is {spec_info['low_mid_tilt_db']} dB above 500-2000 Hz)."
        )
    if spec_info["sibilance_ratio_db"] > 2.0:
        warnings.append(
            f"Elevated sibilance/harshness in 5-9 kHz ({spec_info['sibilance_ratio_db']} dB vs 1-4 kHz)."
        )
    if stereo_info["is_stereo"] and stereo_info["phase_correlation"] < 0.3:
        warnings.append(
            f"Phase cancellation warning (correlation {stereo_info['phase_correlation']})."
        )
    if spec_info["resonances"]:
        top_r = spec_info["resonances"][0]
        warnings.append(
            f"Narrowband resonance peak around {top_r['freq_hz']} Hz (+{top_r['prominence_db']} dB prominence)."
        )

    result = {
        "file_path": str(path),
        "sample_rate": int(sr),
        "channels": int(channels),
        "duration_sec": duration_sec,
        "levels": {
            "peak_dbfs": peak_dbfs,
            "true_peak_dbtp": true_peak_dbtp,
            "rms_dbfs": rms_dbfs,
            "active_rms_dbfs": active_rms_dbfs,
            "lufs_integrated": lufs_int,
            "lufs_short_term_max": lufs_st,
            "crest_factor_db": crest_factor_db,
            "dc_offset": dc_offset,
            "clipped_samples": clipped_samples,
        },
        "noise_and_gate": gate_info,
        "dynamics_and_comp": comp_row,
        "spectrum_and_eq": spec_info,
        "stereo": stereo_info,
        "warnings": warnings,
    }
    return sanitize_json_numbers(result)


def compare_pre_post_analysis(pre: dict[str, Any], post: dict[str, Any]) -> dict[str, Any]:
    """Compute objective acoustic delta between pre-FX and post-FX measurements."""
    pre_lvl = pre.get("levels", {})
    post_lvl = post.get("levels", {})
    pre_spec = pre.get("spectrum_and_eq", {})
    post_spec = post.get("spectrum_and_eq", {})

    def _diff(a: Any, b: Any) -> float | None:
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if a <= -115.0 or b <= -115.0:
                return None
            return round(float(b) - float(a), 2)
        return None

    lufs_delta = _diff(pre_lvl.get("lufs_integrated"), post_lvl.get("lufs_integrated"))
    rms_delta = _diff(pre_lvl.get("active_rms_dbfs"), post_lvl.get("active_rms_dbfs"))
    ref_delta = lufs_delta if lufs_delta is not None else rms_delta

    pre_clips = int(pre_lvl.get("clipped_samples") or 0)
    post_clips = int(post_lvl.get("clipped_samples") or 0)
    raw_pre_tp = pre_lvl.get("true_peak_dbtp")
    raw_post_tp = post_lvl.get("true_peak_dbtp")
    pre_tp = float(raw_pre_tp) if raw_pre_tp is not None else FLOOR_DB
    post_tp = float(raw_post_tp) if raw_post_tp is not None else FLOOR_DB

    pre_mud = pre_spec.get("bands_db", {}).get("low_mids_mud")
    post_mud = post_spec.get("bands_db", {}).get("low_mids_mud")

    return sanitize_json_numbers(
        {
            "lufs_delta_db": lufs_delta,
            "true_peak_delta_db": _diff(pre_tp, post_tp),
            "active_rms_delta_db": rms_delta,
            "crest_factor_delta_db": _diff(
                pre_lvl.get("crest_factor_db"), post_lvl.get("crest_factor_db")
            ),
            "low_mid_mud_delta_db": _diff(pre_mud, post_mud),
            "resonance_count_delta": len(post_spec.get("resonances", []))
            - len(pre_spec.get("resonances", [])),
            "clipping_resolved": (pre_clips > 0 or pre_tp >= 0.0)
            and (post_clips == 0 and post_tp < 0.0),
            "clipping_introduced": (pre_clips == 0 and pre_tp < 0.0)
            and (post_clips > 0 or post_tp >= 0.0),
            "level_matched_within_1db": (abs(ref_delta) <= 1.0) if ref_delta is not None else True,
        }
    )


def compute_cross_track_masking(track_wavs: dict[str, str | Path]) -> dict[str, Any]:
    """Detect 1/3-octave frequency masking collisions across multiple tracks."""
    profiles: dict[str, np.ndarray] = {}
    abs_band_dbs: dict[str, np.ndarray] = {}
    factor = 2.0 ** (1.0 / 6.0)

    for track_name, wav_path in track_wavs.items():
        data, sr = sf.read(str(wav_path), always_2d=True, dtype="float64")
        if data.size < 128:
            continue
        mono = np.mean(data, axis=1)
        if float(np.max(np.abs(mono))) <= 1e-5:
            continue
        nperseg = min(8192, len(mono))
        freqs, psd = signal.welch(mono, fs=sr, window="hann", nperseg=nperseg)
        total_p = float(np.sum(psd)) + EPS

        shares = np.zeros(len(ISO_THIRD_OCTAVE_CENTERS), dtype=np.float64)
        abs_dbs = np.full(len(ISO_THIRD_OCTAVE_CENTERS), FLOOR_DB, dtype=np.float64)
        for i, fc in enumerate(ISO_THIRD_OCTAVE_CENTERS):
            lo, hi = fc / factor, fc * factor
            if lo >= sr / 2.0:
                continue
            m = (freqs >= lo) & (freqs < min(hi, sr / 2.0))
            if np.any(m):
                band_p = float(np.sum(psd[m]))
                shares[i] = band_p / total_p
                abs_dbs[i] = max(FLOOR_DB, 10.0 * math.log10(band_p + EPS))
        profiles[track_name] = shares
        abs_band_dbs[track_name] = abs_dbs

    names = list(profiles.keys())
    collisions: list[dict[str, Any]] = []
    for idx_a in range(len(names)):
        for idx_b in range(idx_a + 1, len(names)):
            ta, tb = names[idx_a], names[idx_b]
            sa, sb = profiles[ta], profiles[tb]
            da, db = abs_band_dbs[ta], abs_band_dbs[tb]
            # Geometric overlap of relative spectral concentration, gated by mutual audibility
            overlap = np.sqrt(sa * sb)
            best_i = int(np.argmax(overlap))
            peak_overlap = float(overlap[best_i])
            level_diff = abs(float(da[best_i] - db[best_i]))

            if peak_overlap >= 0.14 and level_diff <= 15.0:
                fc = ISO_THIRD_OCTAVE_CENTERS[best_i]
                lo = round(fc / factor, 1)
                hi = round(fc * factor, 1)
                severity_db = round(peak_overlap * 20.0 - level_diff * 0.25, 2)
                if fc <= 140.0:
                    rec = (
                        f"Low-end collision around {fc} Hz: carve a complementary pocket with ReaEQ "
                        f"(cut 2-4 dB on one track) or route sidechain ducking into ReaComp (channels 3/4)."
                    )
                elif fc <= 600.0:
                    rec = (
                        f"Low-mid mud overlap around {fc} Hz: apply a -2.5 to -4 dB bell cut (Q ~2.0) "
                        f"in ReaEQ on the supporting instrument."
                    )
                else:
                    rec = (
                        f"Mid/presence masking around {fc} Hz: attenuate {lo}-{hi} Hz by 2-3 dB in ReaEQ "
                        f"on the backing track or pan tracks apart to open space."
                    )
                collisions.append(
                    {
                        "track_a": ta,
                        "track_b": tb,
                        "center_hz": fc,
                        "band_hz_range": f"{lo}-{hi} Hz",
                        "severity_db": severity_db,
                        "recommendation": rec,
                    }
                )

    collisions.sort(key=lambda item: item["severity_db"], reverse=True)
    return sanitize_json_numbers(
        {
            "analyzed_tracks": names,
            "collisions": collisions[:10],
        }
    )
