import math
import pytest
from reaper_gemini_mcp.fx_models import (
    NATIVE_FX_CATALOG,
    REAEQ_BAND_TYPES,
    bisect_monotonic_param,
    build_reacomp_payload,
    build_readelay_payload,
    build_reaeq_payload,
    build_reagate_payload,
    build_realimit_payload,
    build_reaverbate_payload,
    db_to_reaper_linear_amp,
    reacomp_knee_to_norm,
    reacomp_ratio_to_norm,
)


def test_reacomp_and_reagate_exact_scales():
    assert math.isclose(db_to_reaper_linear_amp(0.0), 1.0, rel_tol=1e-6)
    assert math.isclose(db_to_reaper_linear_amp(-6.0205999), 0.5, rel_tol=1e-4)
    assert math.isclose(db_to_reaper_linear_amp(-18.0), 10 ** (-18 / 20), rel_tol=1e-6)
    assert db_to_reaper_linear_amp(-150.0) == 0.0
    assert math.isclose(reacomp_ratio_to_norm(4.0), 3.0 / 99.0, rel_tol=1e-6)
    assert reacomp_ratio_to_norm(float("inf")) == 1.0
    assert math.isclose(reacomp_knee_to_norm(6.0), 0.25, rel_tol=1e-6)


def test_bisect_handles_ascending_and_descending_curves():
    # Ascending curve: Attack 0..500 ms quadratic
    asc = lambda x: 500.0 * (x ** 2)
    x_asc = bisect_monotonic_param(asc, 25.0)
    assert math.isclose(asc(x_asc), 25.0, abs_tol=0.01)

    # Descending curve: ReaLimit Release 32.0 dB/s at 0.0 down to 6.0 dB/s at 1.0
    desc = lambda x: 32.0 - 26.0 * x
    x_desc = bisect_monotonic_param(desc, 12.0)
    assert math.isclose(desc(x_desc), 12.0, abs_tol=0.01)


def test_reaeq_and_readelay_and_other_payload_validation():
    eq = build_reaeq_payload(
        track="Lead Vocal",
        bands=[
            {"band_type": "hpf", "freq_hz": 90.0, "gain_db": 0.0, "q": 0.707, "enabled": True},
            {"band_type": "bell", "freq_hz": 380.0, "gain_db": -3.5, "q": 2.5, "enabled": True},
        ],
    )
    assert eq["bands"][0]["band_type_id"] == REAEQ_BAND_TYPES["highpass"]
    assert eq["bands"][1]["band_type_id"] == REAEQ_BAND_TYPES["band"]

    comp = build_reacomp_payload(
        track="Bass",
        threshold_db=-14.0,
        ratio=4.0,
        attack_ms=20.0,
        release_ms=100.0,
        sidechain_from_track="Kick",
    )
    assert comp["sidechain_from_track"] == "Kick"
    assert math.isclose(comp["threshold_linear"], 10 ** (-14.0 / 20.0), rel_tol=1e-6)
    assert math.isclose(comp["ratio_norm"], 3.0 / 99.0, rel_tol=1e-6)

    gate = build_reagate_payload(track="Snare", threshold_db=-18.0, hold_ms=40.0)
    assert math.isclose(gate["threshold_linear"], 10 ** (-18.0 / 20.0), rel_tol=1e-6)

    lim = build_realimit_payload(track="master", threshold_db=-3.0, ceiling_db=-1.0)
    assert lim["track"] == "master"
    assert lim["ceiling_db"] == -1.0

    dly = build_readelay_payload(
        track="Delay Return", eighth_notes=2.0, feedback_db=-12.0, wet_db=0.0, dry_db=-120.0
    )
    assert math.isclose(dly["musical_raw"], 2.0 / 256.0, rel_tol=1e-6)
    assert dly["dry_linear"] == 0.0
    assert dly["wet_linear"] == 1.0

    verb = build_reaverbate_payload(track="Verb Return", room_size=65.0, wet_db=0.0, dry_db=-120.0)
    assert verb["dry_linear"] == 0.0
    assert verb["wet_linear"] == 1.0
    assert len(NATIVE_FX_CATALOG) >= 8

    with pytest.raises(ValueError, match="band_type"):
        build_reaeq_payload(track=1, bands=[{"band_type": "invalid_filter", "freq_hz": 100.0}])


def test_reacomp_passes_rms_ms_and_readelay_preserves_zero_time_ms():
    comp = build_reacomp_payload(track="Vocal", threshold_db=-12.0, ratio=3.0, rms_ms=5.0)
    assert comp["rms_ms"] == 5.0

    dly_zero = build_readelay_payload(track="Haas", time_ms=0.0)
    assert dly_zero["use_musical"] is False
    assert dly_zero["free_time_ms"] == 0.0

    with pytest.raises(ValueError, match="time_ms.*eighth_notes"):
        build_readelay_payload(track="Delay", time_ms=120.0, eighth_notes=2.0)
