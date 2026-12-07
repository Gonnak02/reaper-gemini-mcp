import json
import numpy as np
import soundfile as sf
from reaper_gemini_mcp.dsp_analyzer import (
    analyze_audio_file,
    compare_pre_post_analysis,
    compute_cross_track_masking,
)


def test_resonance_and_levels_detected_accurately(tmp_path):
    sr = 48000
    t = np.linspace(0, 2.0, int(sr * 2.0), endpoint=False)
    rng = np.random.default_rng(42)
    # Broadband noise bed + strong narrowband resonance at 420 Hz
    bed = rng.normal(0, 0.03, size=t.shape)
    ringing = 0.25 * np.sin(2 * np.pi * 420.0 * t)
    stereo = np.column_stack([bed + ringing, bed + ringing]).astype(np.float32)
    wav = tmp_path / "boxy.wav"
    sf.write(wav, stereo, sr, subtype="FLOAT")

    res = analyze_audio_file(wav)
    assert res["levels"]["lufs_integrated"] is not None
    assert res["levels"]["true_peak_dbtp"] >= res["levels"]["peak_dbfs"] - 0.1
    freqs = [r["freq_hz"] for r in res["spectrum_and_eq"]["resonances"]]
    assert any(400.0 <= f <= 440.0 for f in freqs)
    assert res["stereo"]["is_stereo"] is True
    assert res["stereo"]["phase_correlation"] > 0.99
    json.dumps(res, allow_nan=False)


def test_digital_silence_and_short_clip_json_safe(tmp_path):
    sr = 48000
    silent = np.zeros((int(sr * 0.15), 2), dtype=np.float32)  # 150 ms (< 400 ms LUFS block)
    wav = tmp_path / "short_silent.wav"
    sf.write(wav, silent, sr, subtype="FLOAT")

    res = analyze_audio_file(wav)
    assert res["levels"]["lufs_integrated"] is None
    assert res["levels"]["peak_dbfs"] == -120.0
    assert res["noise_and_gate"]["gate_status"] == "clean_digital_silence"
    assert res["noise_and_gate"]["recommended_reagate"] is None
    json.dumps(res, allow_nan=False)


def test_noisy_burst_recommends_valid_gate_and_comp(tmp_path):
    sr = 48000
    rng = np.random.default_rng(7)
    # 3s track: -48 dBFS room hiss with loud -6 dBFS decaying bursts every 0.6s
    sig = rng.normal(0, 10 ** (-48 / 20), size=sr * 3)
    t_burst = np.linspace(0, 0.15, int(sr * 0.15), endpoint=False)
    for start_s in (0.4, 1.0, 1.6, 2.2):
        idx = int(start_s * sr)
        sig[idx : idx + len(t_burst)] += (
            0.5 * np.sin(2 * np.pi * 220.0 * t_burst) * np.exp(-12 * t_burst)
        )
    wav = tmp_path / "vocal_room.wav"
    sf.write(wav, sig.astype(np.float32), sr, subtype="FLOAT")

    res = analyze_audio_file(wav)
    gate = res["noise_and_gate"]["recommended_reagate"]
    assert gate is not None
    assert -46.0 < gate["threshold_db"] < -20.0
    comp = res["dynamics_and_comp"]["recommended_reacomp"]
    assert comp["ratio"] >= 2.0


def test_cross_track_masking_detects_kick_bass_collision(tmp_path):
    sr = 48000
    t = np.linspace(0, 1.5, int(sr * 1.5), endpoint=False)
    kick = (0.4 * np.sin(2 * np.pi * 80.0 * t)).astype(np.float32)
    bass = (0.35 * np.sin(2 * np.pi * 82.0 * t)).astype(np.float32)
    hat = (0.1 * np.sin(2 * np.pi * 9000.0 * t)).astype(np.float32)
    sf.write(tmp_path / "kick.wav", kick, sr, subtype="FLOAT")
    sf.write(tmp_path / "bass.wav", bass, sr, subtype="FLOAT")
    sf.write(tmp_path / "hat.wav", hat, sr, subtype="FLOAT")

    masking = compute_cross_track_masking(
        {
            "Kick": tmp_path / "kick.wav",
            "Bass": tmp_path / "bass.wav",
            "HiHat": tmp_path / "hat.wav",
        }
    )
    assert len(masking["collisions"]) >= 1
    top = masking["collisions"][0]
    assert {top["track_a"], top["track_b"]} == {"Kick", "Bass"}
    assert 60.0 <= top["center_hz"] <= 110.0
    json.dumps(masking, allow_nan=False)


def test_compare_pre_post_analysis_delta():
    pre = {
        "levels": {
            "lufs_integrated": -18.0,
            "true_peak_dbtp": 0.8,
            "active_rms_dbfs": -16.0,
            "crest_factor_db": 16.8,
            "clipped_samples": 12,
        },
        "spectrum_and_eq": {
            "bands_db": {"low_mids_mud": -4.0},
            "resonances": [{}, {}],
        },
    }
    post = {
        "levels": {
            "lufs_integrated": -17.6,
            "true_peak_dbtp": -1.2,
            "active_rms_dbfs": -15.7,
            "crest_factor_db": 14.5,
            "clipped_samples": 0,
        },
        "spectrum_and_eq": {
            "bands_db": {"low_mids_mud": -7.5},
            "resonances": [],
        },
    }
    delta = compare_pre_post_analysis(pre, post)
    assert delta["clipping_resolved"] is True
    assert delta["clipping_introduced"] is False
    assert delta["level_matched_within_1db"] is True
    assert delta["low_mid_mud_delta_db"] == -3.5


def test_ultra_short_under_50ms_and_zero_sample_clips_do_not_crash(tmp_path):
    sr = 48000
    # 20 ms drum transient (< 50 ms frame window)
    t = np.linspace(0, 0.02, int(sr * 0.02), endpoint=False)
    one_shot = (0.6 * np.sin(2 * np.pi * 180.0 * t)).astype(np.float32)
    wav_20ms = tmp_path / "hit_20ms.wav"
    sf.write(wav_20ms, one_shot, sr, subtype="FLOAT")

    res_short = analyze_audio_file(wav_20ms)
    assert res_short["levels"]["peak_dbfs"] > -10.0
    assert res_short["levels"]["lufs_integrated"] is None
    json.dumps(res_short, allow_nan=False)

    # 1-sample near-empty WAV
    wav_1 = tmp_path / "tiny_1sample.wav"
    sf.write(wav_1, np.zeros((1, 1), dtype=np.float32), sr, subtype="FLOAT")
    res_tiny = analyze_audio_file(wav_1)
    assert res_tiny["levels"]["peak_dbfs"] == -120.0
    json.dumps(res_tiny, allow_nan=False)


def test_compare_pre_post_handles_exact_zero_dbtp():
    pre = {
        "levels": {
            "lufs_integrated": -14.0,
            "true_peak_dbtp": 0.0,
            "active_rms_dbfs": -14.0,
            "crest_factor_db": 14.0,
            "clipped_samples": 0,
        },
        "spectrum_and_eq": {"bands_db": {"low_mids_mud": -6.0}, "resonances": []},
    }
    post = {
        "levels": {
            "lufs_integrated": -14.0,
            "true_peak_dbtp": -1.0,
            "active_rms_dbfs": -14.0,
            "crest_factor_db": 13.0,
            "clipped_samples": 0,
        },
        "spectrum_and_eq": {"bands_db": {"low_mids_mud": -6.0}, "resonances": []},
    }
    delta = compare_pre_post_analysis(pre, post)
    assert delta["true_peak_delta_db"] == -1.0
    assert delta["clipping_resolved"] is True
