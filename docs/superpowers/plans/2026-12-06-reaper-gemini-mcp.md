# REAPER Gemini MCP Connector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a bidirectional MCP server (`reaper-gemini-mcp`) and native REAPER 7.86 Lua 5.4 bridge that lets Gemini automate tracks/routing, perform per-track pre/post-FX acoustic + cross-track masking DSP analysis, and calibrate REAPER's native plugins (`ReaEQ`, `ReaComp`, `ReaGate`, `ReaLimit`, `ReaDelay`, `ReaVerbate`, `ReaXcomp`, and stock JSFX) in real musical units.

**Architecture:** A `uv`-managed Python `FastMCP` (`stdio`) server exposes 28 high-leverage tools to Gemini, runs a `numpy`/`scipy`/`pyloudnorm` DSP analysis engine on 32-bit float WAV stems, and communicates over an atomic file-queue IPC directory (`%LOCALAPPDATA%\reaper-gemini-mcp\ipc`) with a single-file pure Lua 5.4 `reaper.defer()` daemon running inside REAPER 7.86. All DAW mutations execute inside balanced `Undo_BeginBlock2` / `Undo_EndBlock2` blocks with formatted parameter readback verification.

**Tech Stack:** Python `>=3.11` (`uv`), `mcp>=1.6.0,<2` (`FastMCP`), `numpy>=1.26.0`, `scipy>=1.11.0`, `soundfile>=0.12.1`, `pyloudnorm>=0.1.1`, `pytest>=8.0.0`, REAPER `7.86` embedded Lua `5.4`.

**Spec:** `docs/superpowers/specs/2026-12-06-reaper-gemini-mcp-design.md`

## Global Constraints

- **OS & Paths:** Windows; workspace at `C:\ANTIGRAVITY PROJS\PLUGIN REAPER`; handle spaces and UTF-8 accented characters in all paths.
- **Python Execution:** Never invoke bare `python` (maps to `WindowsApps\python.exe` stub). Always run Python and tests via `C:\Users\jeff_\.local\bin\uv.exe` (`uv sync`, `uv run pytest`, `uv run reaper-gemini-mcp`).
- **REAPER Runtime:** REAPER `7.86` x64 (`C:\Program Files\REAPER (x64)\reaper.exe`, config `%APPDATA%\REAPER`). Zero reliance on `python-reapy`, `reaper_python`, `LuaSocket`, or compiled C++ DLLs.
- **Plugins Allowed:** 100% native Cockos plugins (`ReaEQ`, `ReaComp`, `ReaGate`, `ReaLimit`, `ReaXcomp`, `ReaDelay`, `ReaVerbate`, `ReaPitch`, `ReaTune`) and stock REAPER JSFX only.
- **JSON Safety:** Sanitize all `NaN` / `Infinity` floats before serializing JSON on both Python and Lua sides; silence floors clamp to `-120.0` dB.
- **Git Hygiene:** Ignore `refs/` (cloned reference repos), `.venv/`, `__pycache__/`, `.pytest_cache/`, and temporary IPC folders in `.gitignore`.

## Review Focus

1. **Digital silence, `< 400 ms` clips, or empty/MIDI tracks in `analyze_track`:** `pyloudnorm` raises `ValueError` below 400 ms and `log10(0)` yields `-inf`/`NaN`; analyzer must return `lufs_integrated: None`, clamp silence to `-120.0` dB, emit strictly valid JSON, and flag `gate_status: "clean_digital_silence"` instead of recommending a broken gate threshold (pinned in Task 2).
2. **Stale `heartbeat.json` after REAPER closes or crashes:** Leftover `heartbeat.json` with `now - timestamp > 4.0` seconds must fail fast (`< 50 ms`) with `BridgeNotRunningError` instead of hanging until command timeout (pinned in Task 1).
3. **Descending parameter tapers in display bisection (e.g., `ReaLimit` Release goes from `32.0 dB/sec` at `0.0` down to `6.0 dB/sec` at `1.0`):** Monotonic bisection must inspect endpoint slope (`f(0.0)` vs `f(1.0)`) and converge accurately for both ascending and descending curves (pinned in Task 3 and Task 5).
4. **Guaranteed temporary render WAV cleanup and UTF-8/space path preservation:** Stem WAVs in `ipc/renders/` must be deleted inside `finally` even when DSP raises an exception, and paths with spaces/accents must round-trip cleanly (pinned in Task 4).
5. **Idempotent, non-destructive `mcp_config.json` and `reaper-kb.ini` updates:** Running `scripts/setup_reaper.py` repeatedly must preserve existing MCP servers (`gemini-api`, `godot-ai`, `nvidia-nemotron`, etc.) and never duplicate `SCR` entries in `reaper-kb.ini` (pinned in Task 6).

---

### Task 1: Project Bootstrap & Atomic File-Queue IPC Client

**Files:**
- Create: `.gitignore`
- Create: `pyproject.toml`
- Create: `src/reaper_gemini_mcp/__init__.py`
- Create: `src/reaper_gemini_mcp/ipc_client.py`
- Test: `tests/test_ipc_client.py`

**Interfaces:**
- Consumes: Environment variable `REAPER_MCP_IPC_DIR` (defaults to `Path(os.environ.get("LOCALAPPDATA", Path.home())) / "reaper-gemini-mcp" / "ipc"`).
- Produces:
  - `BridgeNotRunningError(RuntimeError)`
  - `BridgeCommandError(RuntimeError)`
  - `IPCClient(ipc_dir: Path | None = None, heartbeat_max_age_sec: float = 4.0)` with methods:
    - `ensure_dirs() -> None` (creates `requests/`, `responses/`, `renders/`)
    - `get_heartbeat() -> dict | None` (returns parsed `heartbeat.json` if fresh within `heartbeat_max_age_sec`, else `None`)
    - `require_live_bridge() -> dict` (returns fresh heartbeat or raises `BridgeNotRunningError` immediately)
    - `call(op: str, params: dict | None = None, timeout_sec: float = 10.0) -> dict` (writes `requests/req_<uuid>.tmp` -> renames to `.json`, polls `responses/res_<uuid>.json` every `10 ms`, deletes response file, raises `BridgeCommandError` if `res["ok"] is False`, returns `res["data"]`)
    - `new_render_path(prefix: str = "stem") -> Path` (returns unique `.wav` path inside `ipc/renders/`)

- [ ] **Step 1: Initialize Git, `.gitignore`, `pyproject.toml`, and sync `uv` environment**

Initialize `git init` at `C:\ANTIGRAVITY PROJS\PLUGIN REAPER`. Create `.gitignore` excluding `refs/`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `*.pyc`. Create `pyproject.toml` with `hatchling` build backend, `name = "reaper-gemini-mcp"`, `requires-python = ">=3.11"`, dependencies `mcp>=1.6.0,<2`, `numpy>=1.26.0`, `scipy>=1.11.0`, `soundfile>=0.12.1`, `pyloudnorm>=0.1.1`, dev dependency `pytest>=8.0.0`, `[tool.pytest.ini_options]` with `pythonpath = [".", "src"]`, and `[project.scripts] reaper-gemini-mcp = "reaper_gemini_mcp.server:main"`. Create empty `src/reaper_gemini_mcp/__init__.py` and run `uv sync`.

- [ ] **Step 2: Write failing tests for `IPCClient` in `tests/test_ipc_client.py`**

```python
import json
import threading
import time
import pytest
from reaper_gemini_mcp.ipc_client import IPCClient, BridgeNotRunningError, BridgeCommandError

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
```

- [ ] **Step 3: Run `pytest` to verify failure**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_ipc_client.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'reaper_gemini_mcp.ipc_client'`

- [ ] **Step 4: Implement `src/reaper_gemini_mcp/ipc_client.py`**

Implement `IPCClient`, `BridgeNotRunningError`, `BridgeCommandError`, atomic `.tmp` -> `.replace()` writes, UTF-8 encoding, stale request cleanup on timeout, and `sanitize_json_numbers(obj)` converting `NaN`/`Inf` to `None`.

- [ ] **Step 5: Run `pytest` to verify pass**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_ipc_client.py -v`
Expected: PASS (3 passed)

- [ ] **Step 6: Commit**

```powershell
git add .gitignore pyproject.toml uv.lock src/reaper_gemini_mcp/__init__.py src/reaper_gemini_mcp/ipc_client.py tests/test_ipc_client.py docs/ ANALISE_PROJETOS_REAPER_MCP.md DOCUMENTACAO_REAPER_SDK_E_REASCRIPT.md
git commit -m "feat(ipc): bootstrap project and implement atomic file-queue IPC client"
```

---

### Task 2: Acoustic DSP Analysis & Cross-Track Masking Engine

**Files:**
- Create: `src/reaper_gemini_mcp/dsp_analyzer.py`
- Test: `tests/test_dsp_analyzer.py`

**Interfaces:**
- Consumes: 32-bit float or PCM `.wav` files via `soundfile`.
- Produces:
  - `analyze_audio_file(wav_path: str | Path) -> dict` returning JSON-safe dict with keys:
    - `sample_rate`, `channels`, `duration_sec`
    - `levels`: `{ peak_dbfs, true_peak_dbtp, rms_dbfs, active_rms_dbfs, lufs_integrated, lufs_short_term_max, crest_factor_db, dc_offset, clipped_samples }`
    - `noise_and_gate`: `{ noise_floor_dbfs, signal_floor_dbfs, snr_db, gate_status, recommended_reagate: { threshold_db, hysteresis_db, attack_ms, hold_ms, release_ms } | None }`
    - `dynamics_and_comp`: `{ active_crest_db, transient_to_body_db, dynamic_spread_db, median_inter_onset_ms, recommended_reacomp: { threshold_db, ratio, attack_ms, release_ms, knee_db } }`
    - `spectrum_and_eq`: `{ spectral_centroid_hz, low_mid_tilt_db, sibilance_ratio_db, suggested_hpf_hz, bands_db: { sub_bass, bass, low_mids_mud, midrange, upper_mids_presence, sibilance_harshness, air }, resonances: list[{ freq_hz, prominence_db, estimated_q, suggested_cut_db }] }`
    - `stereo`: `{ is_stereo, phase_correlation, stereo_width, mono_loss_db }`
    - `warnings`: `list[str]`
  - `compare_pre_post_analysis(pre: dict, post: dict) -> dict` returning `{ lufs_delta_db, true_peak_delta_db, active_rms_delta_db, crest_factor_delta_db, low_mid_mud_delta_db, resonance_count_delta, clipping_resolved, clipping_introduced, level_matched_within_1db }`
  - `compute_cross_track_masking(track_wavs: dict[str, str | Path]) -> dict` returning `{ collisions: list[{ track_a, track_b, center_hz, band_hz_range, severity_db, recommendation }], analyzed_tracks: list[str] }`

- [ ] **Step 1: Write failing DSP tests in `tests/test_dsp_analyzer.py` using synthetic audio fixtures**

```python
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
    # Broadband pink-ish bed + strong narrowband resonance at 420 Hz
    bed = rng.normal(0, 0.03, size=t.shape)
    ringing = 0.25 * np.sin(2 * np.pi * 420.0 * t)
    stereo = np.column_stack([bed + ringing, bed + ringing]).astype(np.float32)
    wav = tmp_path / "boxy.wav"
    sf.write(wav, stereo, sr, subtype="FLOAT")

    res = analyze_audio_file(wav)
    assert res["levels"]["lufs_integrated"] is not None
    freqs = [r["freq_hz"] for r in res["spectrum_and_eq"]["resonances"]]
    assert any(400.0 <= f <= 440.0 for f in freqs)
    # Must serialize cleanly with allow_nan=False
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
    # 3s track: -48 dBFS room hiss with loud -6 dBFS bursts every 0.5s
    sig = rng.normal(0, 10 ** (-48 / 20), size=sr * 3)
    t_burst = np.linspace(0, 0.12, int(sr * 0.12), endpoint=False)
    for start_s in (0.4, 1.0, 1.6, 2.2):
        idx = int(start_s * sr)
        sig[idx : idx + len(t_burst)] += 0.5 * np.sin(2 * np.pi * 220.0 * t_burst) * np.exp(-15 * t_burst)
    wav = tmp_path / "vocal_room.wav"
    sf.write(wav, sig.astype(np.float32), sr, subtype="FLOAT")

    res = analyze_audio_file(wav)
    gate = res["noise_and_gate"]["recommended_reagate"]
    assert gate is not None
    assert -45.0 < gate["threshold_db"] < -20.0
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

    masking = compute_cross_track_masking({
        "Kick": tmp_path / "kick.wav",
        "Bass": tmp_path / "bass.wav",
        "HiHat": tmp_path / "hat.wav",
    })
    assert len(masking["collisions"]) >= 1
    top = masking["collisions"][0]
    assert {top["track_a"], top["track_b"]} == {"Kick", "Bass"}
    assert 60.0 <= top["center_hz"] <= 110.0

def test_compare_pre_post_analysis_delta():
    pre = {"levels": {"lufs_integrated": -18.0, "true_peak_dbtp": 0.8, "active_rms_dbfs": -16.0, "crest_factor_db": 16.8, "clipped_samples": 12}, "spectrum_and_eq": {"bands_db": {"low_mids_mud": -4.0}, "resonances": [{}, {}]}}
    post = {"levels": {"lufs_integrated": -17.6, "true_peak_dbtp": -1.2, "active_rms_dbfs": -15.7, "crest_factor_db": 14.5, "clipped_samples": 0}, "spectrum_and_eq": {"bands_db": {"low_mids_mud": -7.5}, "resonances": []}}
    delta = compare_pre_post_analysis(pre, post)
    assert delta["clipping_resolved"] is True
    assert delta["clipping_introduced"] is False
    assert delta["level_matched_within_1db"] is True
    assert delta["low_mid_mud_delta_db"] == -3.5
```

- [ ] **Step 2: Run `pytest` to verify failure**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_dsp_analyzer.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'reaper_gemini_mcp.dsp_analyzer'`

- [ ] **Step 3: Implement `src/reaper_gemini_mcp/dsp_analyzer.py`**

Use `scipy.signal.resample_poly(x, 4, 1)` for 4x True Peak, `pyloudnorm.Meter(sr)` guarded by `duration >= 0.4` and non-silent check, 50 ms frame RMS percentiles (`p10` noise floor vs `p85` active signal), `scipy.signal.welch(..., nperseg=min(8192, len(mono)))` for 7-band relative power + narrowband resonance peak detection (`scipy.signal.find_peaks` over `psd_db - gaussian_filter1d_or_moving_avg` prominence `>= 5.0 dB` between `60 Hz` and `12000 Hz`), and 1/3-octave band overlap product for `compute_cross_track_masking`.

- [ ] **Step 4: Run `pytest` to verify pass**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_dsp_analyzer.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```powershell
git add src/reaper_gemini_mcp/dsp_analyzer.py tests/test_dsp_analyzer.py
git commit -m "feat(dsp): add per-track acoustic analyzer, resonance finder, and cross-track masking"
```

---

### Task 3: Native REAPER FX Parameter Models & Calibration Math

**Files:**
- Create: `src/reaper_gemini_mcp/fx_models.py`
- Test: `tests/test_fx_models.py`

**Interfaces:**
- Produces:
  - `REAEQ_BAND_TYPES: dict[str, int]` (`{"master_gain": -1, "highpass": 0, "lowshelf": 1, "band": 2, "notch": 3, "highshelf": 4, "lowpass": 5, "bandpass": 6, "parallel_bandpass": 7}` plus aliases `"hpf"`, `"lpf"`, `"bell"`, `"peak"`)
  - `db_to_reaper_linear_amp(db: float, max_amp: float = 2.0) -> float` (`0.0` when `db <= -120.0`, else `min(max_amp, 10 ** (db / 20.0))`)
  - `reacomp_ratio_to_norm(ratio: float) -> float` (`1.0` when `ratio >= 100.0` or `math.isinf(ratio)`, else `max(0.0, min(1.0, (ratio - 1.0) / 99.0))`)
  - `reacomp_knee_to_norm(knee_db: float) -> float` (`max(0.0, min(1.0, knee_db / 24.0))`)
  - `bisect_monotonic_param(eval_fn: Callable[[float], float], target: float, iterations: int = 22) -> float` (inspects `eval_fn(0.0)` vs `eval_fn(1.0)` so both ascending and descending tapers converge cleanly!)
  - Payload builders validating inputs and emitting exact bridge command dicts:
    - `build_reaeq_payload(...) -> dict`
    - `build_reacomp_payload(...) -> dict`
    - `build_reagate_payload(...) -> dict`
    - `build_realimit_payload(...) -> dict`
    - `build_readelay_payload(...) -> dict`
    - `build_reaverbate_payload(...) -> dict`
    - `NATIVE_FX_CATALOG: list[dict]`

- [ ] **Step 1: Write failing tests in `tests/test_fx_models.py` pinning exact REAPER 7.86 parameter scales & descending bisection**

```python
import math
import pytest
from reaper_gemini_mcp.fx_models import (
    db_to_reaper_linear_amp,
    reacomp_ratio_to_norm,
    reacomp_knee_to_norm,
    bisect_monotonic_param,
    build_reaeq_payload,
    build_reacomp_payload,
    build_readelay_payload,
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

def test_reaeq_and_readelay_payload_validation():
    eq = build_reaeq_payload(
        track="Lead Vocal",
        bands=[
            {"band_type": "hpf", "freq_hz": 90.0, "gain_db": 0.0, "q": 0.707, "enabled": True},
            {"band_type": "bell", "freq_hz": 380.0, "gain_db": -3.5, "q": 2.5, "enabled": True},
        ],
    )
    assert eq["bands"][0]["band_type_id"] == 0
    assert eq["bands"][1]["band_type_id"] == 2

    dly = build_readelay_payload(track="Delay Return", eighth_notes=2.0, feedback_db=-12.0, wet_db=0.0, dry_db=-120.0)
    assert math.isclose(dly["musical_raw"], 2.0 / 256.0, rel_tol=1e-6)
    assert dly["dry_linear"] == 0.0
    assert dly["wet_linear"] == 1.0

    with pytest.raises(ValueError, match="band_type"):
        build_reaeq_payload(track=1, bands=[{"band_type": "invalid_filter", "freq_hz": 100.0}])
```

- [ ] **Step 2: Run `pytest` to verify failure**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_fx_models.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'reaper_gemini_mcp.fx_models'`

- [ ] **Step 3: Implement `src/reaper_gemini_mcp/fx_models.py`**

Implement the exact verified REAPER 7.86 unit conversions, `bisect_monotonic_param`, `NATIVE_FX_CATALOG` (listing `ReaEQ`, `ReaComp`, `ReaGate`, `ReaLimit`, `ReaXcomp`, `ReaDelay`, `ReaVerbate`, `ReaPitch`, `ReaTune`, and stock JSFX categories), and all 6 payload builders.

- [ ] **Step 4: Run `pytest` to verify pass**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_fx_models.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```powershell
git add src/reaper_gemini_mcp/fx_models.py tests/test_fx_models.py
git commit -m "feat(fx): implement verified REAPER native plugin models and calibration math"
```

---

### Task 4: FastMCP Server & All 28 Tools with Simulated Bridge Tests

**Files:**
- Create: `src/reaper_gemini_mcp/server.py`
- Create: `tests/fake_reaper_bridge.py`
- Test: `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: `IPCClient` (Task 1), `analyze_audio_file` / `compare_pre_post_analysis` / `compute_cross_track_masking` (Task 2), `fx_models` builders & `NATIVE_FX_CATALOG` (Task 3).
- Produces:
  - `create_mcp_server(ipc_client: IPCClient | None = None) -> FastMCP` registering the exact 28 tools from Spec §5.5:
    1. Session (6): `reaper_status`, `get_project_state`, `manage_project`, `transport_control`, `undo_redo`, `mix_snapshot`
    2. Tracks & Routing (7): `create_track`, `create_tracks_batch`, `set_track_mixer`, `delete_track`, `create_fx_return_bus`, `manage_track_send`, `import_audio_to_track`
    3. Acoustic Analysis (3): `analyze_track`, `analyze_mix_masking`, `analyze_master`
    4. Native FX (10): `list_native_fx_catalog`, `get_track_fx_chain`, `configure_reaeq`, `configure_reacomp`, `configure_reagate`, `configure_realimit`, `configure_readelay`, `configure_reaverbate`, `manage_fx`, `set_fx_params`
    5. Rendering (2): `render_mix`, `render_stems`
  - `main() -> None` console entrypoint (`mcp.run(transport="stdio")`).

- [ ] **Step 1: Write `tests/fake_reaper_bridge.py` and failing end-to-end tool tests in `tests/test_mcp_server.py`**

Create `FakeReaperBridge` running a background responder thread on `tmp_path` IPC directory (handling `render_stem_temp` by writing synthetic pre-FX muddy/clipped WAV vs post-FX cleaned WAV, plus tracking tracks, FX chains, sidechain sends, and snapshots). Write `tests/test_mcp_server.py` asserting:
1. All 28 spec tool names are registered on `create_mcp_server(client)`.
2. `analyze_track(track="Vocal", stage="both")` renders pre & post WAVs, returns `pre_fx`, `post_fx`, and `delta` (`clipping_resolved: True`), and leaves **zero** leftover `.wav` files in `ipc/renders/`.
3. Even when `render_stem_temp` produces a corrupted WAV file causing `soundfile` to fail, `ipc/renders/` is cleaned up in `finally`.
4. `configure_reaeq`, `configure_reacomp(sidechain_from_track="Kick")`, `configure_reagate`, `create_fx_return_bus`, and `mix_snapshot` send exact validated payloads and return structured JSON results.

- [ ] **Step 2: Run `pytest` to verify failure**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_mcp_server.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'reaper_gemini_mcp.server'`

- [ ] **Step 3: Implement `src/reaper_gemini_mcp/server.py`**

Implement `create_mcp_server` and all 28 `@mcp.tool()` functions with concise docstrings (documenting parameter units `dB`, `Hz`, `ms`, `Q`, `ratio`), structured `{ "ok": bool, ... }` JSON responses, `BridgeNotRunningError` / `BridgeCommandError` graceful error reporting, and `try ... finally` deletion of temporary stem WAVs in `analyze_track`, `analyze_mix_masking`, and `analyze_master`.

- [ ] **Step 4: Run `pytest` to verify pass**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_mcp_server.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add src/reaper_gemini_mcp/server.py tests/fake_reaper_bridge.py tests/test_mcp_server.py
git commit -m "feat(mcp): implement all 28 MCP tools and closed-loop stem analysis orchestration"
```

---

### Task 5: REAPER 7.86 Lua 5.4 In-DAW Bridge (`reaper_mcp_bridge.lua`)

**Files:**
- Create: `reaper_bridge/reaper_mcp_bridge.lua`
- Test: `tests/test_lua_bridge.py`

**Interfaces:**
- Consumes: Requests in `%LOCALAPPDATA%\reaper-gemini-mcp\ipc\requests\req_<id>.json` (`{ "id": str, "op": str, "params": dict }`).
- Produces:
  - `heartbeat.json` updated every `1.0s` (`{ timestamp, reaper_version, project_name, project_path, tempo_bpm, sample_rate, track_count, is_playing }`).
  - Responses in `responses/res_<id>.json` (`{ "id": str, "ok": bool, "data": dict } | { "id": str, "ok": false, "error": str }`).
  - Handles every IPC operation emitted by `server.py` (`get_project_state`, `manage_project`, `transport_control`, `undo_redo`, `mix_snapshot`, `create_track`, `create_tracks_batch`, `set_track_mixer`, `delete_track`, `create_fx_return_bus`, `manage_track_send`, `import_audio_to_track`, `get_track_fx_chain`, `list_jsfx`, `configure_reaeq`, `configure_reacomp`, `configure_reagate`, `configure_realimit`, `configure_readelay`, `configure_reaverbate`, `manage_fx`, `set_fx_params`, `render_stem_temp`, `render_mix`, `render_stems`).
  - Module-loadable mode: when loaded with `_G.REAPER_MCP_TEST_MODE = true` (outside REAPER or in test harness), returns the internal `Bridge` table (`Bridge.json_encode`, `Bridge.json_decode`, `Bridge.bisect_display`, `Bridge.dispatch`) without starting `reaper.defer()`.

- [ ] **Step 1: Write failing tests in `tests/test_lua_bridge.py` verifying bridge completeness & handler coverage**

Write tests verifying:
1. Every IPC `op` string called anywhere in `src/reaper_gemini_mcp/server.py` has a matching handler entry in `reaper_bridge/reaper_mcp_bridge.lua` (AST extraction of `client.call("<op>"...)` vs Lua `HANDLERS["<op>"]` / `function HANDLERS.<op>`).
2. Critical REAPER 7.86 API calls are used properly (`TrackFX_SetEQBandEnabled`, `TrackFX_SetEQParam`, `TrackFX_FormatParamValueNormalized`, `Undo_BeginBlock2`, `Undo_EndBlock2`, `PreventUIRefresh`, `SetProjExtState`, `GetProjExtState`, `set_action_options`, `atexit`, `RENDER_SETTINGS`).
3. Balanced Lua syntax check (matching `function`/`if`/`for`/`while`/`repeat` vs `end`/`until` and clean string/comment lexical scan, plus live Lua execution if a standalone Lua interpreter or REAPER `-nonewinst` check is available).

- [ ] **Step 2: Run `pytest` to verify failure**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_lua_bridge.py -v`
Expected: FAIL (`reaper_mcp_bridge.lua` does not exist yet)

- [ ] **Step 3: Implement `reaper_bridge/reaper_mcp_bridge.lua`**

Implement the complete single-file Lua 5.4 daemon:
- Pure Lua UTF-8 JSON encoder/decoder sanitizing `math.huge`/`NaN` -> `null` and distinguishing empty arrays from objects.
- `bisect_display(tr, fx, param_idx, target_num)` inspecting `parse_first_number(FormatParamValueNormalized(0.0))` vs `FormatParamValueNormalized(1.0)` over 22 iterations so both ascending (`ReaComp` Attack/Release) and descending (`ReaLimit` Release) parameters hit exact display targets, returning `TrackFX_GetFormattedParamValue` readback.
- `resolve_track(ref)` supporting `"master"`, 1-based integer index, GUID, or case-insensitive track name.
- Non-destructive `render_stem_temp` saving/restoring all `RENDER_*` attributes, track selection, solo/mute states, and `I_FXEN` bypass state inside `xpcall` cleanup, outputting 32-bit float WAV (`WAVE` sink cfg `"evaw"` with 32-bit float bitdepth) so peaks `> 0 dBFS` never clip during pre-FX/post-FX inspection.
- Balanced `Undo_BeginBlock2(0)` / `Undo_EndBlock2(0, label, -1)` around all state-mutating operations.

- [ ] **Step 4: Run `pytest` to verify pass**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_lua_bridge.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add reaper_bridge/reaper_mcp_bridge.lua tests/test_lua_bridge.py
git commit -m "feat(lua-bridge): implement native REAPER 7.86 Lua 5.4 IPC daemon and FX drivers"
```

---

### Task 6: REAPER & Antigravity Setup Script, Mixing Skill, and Live Verification

**Files:**
- Create: `scripts/setup_reaper.py`
- Create: `.agents/skills/reaper-mix-engineer/SKILL.md`
- Create: `README.md`
- Test: `tests/test_setup_reaper.py`

**Interfaces:**
- Consumes: `reaper_bridge/reaper_mcp_bridge.lua` (Task 5), workspace path, REAPER `%APPDATA%\REAPER` path, Antigravity `C:\Users\jeff_\.gemini\config\mcp_config.json` path.
- Produces:
  - `install_lua_bridge(reaper_resource_dir: Path, register_startup: bool = False) -> dict` (copies `reaper_mcp_bridge.lua` to `Scripts/ReaperGeminiMCP/reaper_mcp_bridge.lua` and idempotently adds `SCR 4 0 RS_reaper_gemini_mcp_bridge "Custom: Reaper Gemini MCP Bridge (Start/Stop)" "ReaperGeminiMCP/reaper_mcp_bridge.lua"` to `reaper-kb.ini`).
  - `configure_antigravity_mcp(mcp_config_path: Path, project_dir: Path, uv_exe: Path) -> dict` (merges `"reaper-gemini"` stdio server entry using `uv.exe --directory <project_dir> run reaper-gemini-mcp` while preserving all existing `mcpServers`).

- [ ] **Step 1: Write failing tests in `tests/test_setup_reaper.py` pinning idempotent non-destructive config merges**

```python
import json
from scripts.setup_reaper import install_lua_bridge, configure_antigravity_mcp

def test_configure_antigravity_mcp_preserves_existing_servers(tmp_path):
    cfg_path = tmp_path / "mcp_config.json"
    cfg_path.write_text(
        json.dumps({
            "mcpServers": {
                "godot-ai": {"command": "godot-mcp", "args": []},
                "nvidia-nemotron": {"command": "nemotron", "args": ["--fast"]},
            }
        }),
        encoding="utf-8",
    )
    configure_antigravity_mcp(cfg_path, project_dir=tmp_path / "proj", uv_exe=tmp_path / "uv.exe")
    configure_antigravity_mcp(cfg_path, project_dir=tmp_path / "proj", uv_exe=tmp_path / "uv.exe")

    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "godot-ai" in data["mcpServers"]
    assert "nvidia-nemotron" in data["mcpServers"]
    assert "reaper-gemini" in data["mcpServers"]
    assert data["mcpServers"]["reaper-gemini"]["args"] == [
        "--directory",
        str(tmp_path / "proj"),
        "run",
        "reaper-gemini-mcp",
    ]

def test_install_lua_bridge_is_idempotent_on_reaper_kb_ini(tmp_path):
    reaper_dir = tmp_path / "REAPER"
    reaper_dir.mkdir()
    kb = reaper_dir / "reaper-kb.ini"
    kb.write_text('ACT 1 0 "existing" 40001\n', encoding="utf-8")

    install_lua_bridge(reaper_dir)
    install_lua_bridge(reaper_dir)

    assert (reaper_dir / "Scripts" / "ReaperGeminiMCP" / "reaper_mcp_bridge.lua").exists()
    lines = [ln for ln in kb.read_text(encoding="utf-8").splitlines() if "reaper_mcp_bridge.lua" in ln]
    assert len(lines) == 1
```

- [ ] **Step 2: Run `pytest` to verify failure**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest tests/test_setup_reaper.py -v`
Expected: FAIL (`scripts/setup_reaper.py` not found)

- [ ] **Step 3: Implement `scripts/setup_reaper.py`, `.agents/skills/reaper-mix-engineer/SKILL.md`, and `README.md`**

1. Implement `scripts/setup_reaper.py` with `install_lua_bridge`, `configure_antigravity_mcp`, and a `__main__` CLI (`--reaper-dir`, `--mcp-config`, `--dry-run`).
2. Create `.agents/skills/reaper-mix-engineer/SKILL.md` instructing Gemini on the exact mixing workflow:
   - Never guess EQ/Comp/Gate settings without calling `analyze_track(stage="pre_fx")` first.
   - Signal chain order: Polarity/Gain Staging -> `ReaGate` (only when `gate_status != "clean_digital_silence"`) -> Subtractive `ReaEQ` (HPF + narrowband resonances) -> `ReaComp` (calibrated to crest factor & transients, `auto_makeup=False`, manual `wet_gain_db` compensation) -> Tonal `ReaEQ` -> Cross-track unmasking (`analyze_mix_masking` + complementary EQ or `ReaComp` 3/4 sidechain) -> Aux FX Return Buses (`create_fx_return_bus` with `ReaVerbate`/`ReaDelay`) -> Master `ReaLimit` -> Closed-loop verification (`analyze_track(stage="both")` / `analyze_master`) & `mix_snapshot` A/B save.
3. Create concise `README.md` in Portuguese documenting setup, usage in Antigravity + REAPER, and all 28 tools.

- [ ] **Step 4: Run full test suite and MCP protocol handshake smoke test**

Run: `C:\Users\jeff_\.local\bin\uv.exe run pytest -v`
Expected: PASS (all unit + integration tests green)

- [ ] **Step 5: Run `scripts/setup_reaper.py` to install the Lua bridge into `%APPDATA%\REAPER` and register `reaper-gemini` in `C:\Users\jeff_\.gemini\config\mcp_config.json`**

Run: `C:\Users\jeff_\.local\bin\uv.exe run python scripts/setup_reaper.py` (with `BypassSandbox: true` if writing outside workspace to `%APPDATA%\REAPER` and `~/.gemini/config/mcp_config.json`).
Expected: Bridge copied to `%APPDATA%\REAPER\Scripts\ReaperGeminiMCP\reaper_mcp_bridge.lua` and `reaper-gemini` registered in `mcp_config.json`.

- [ ] **Step 6: Commit**

```powershell
git add scripts/setup_reaper.py .agents/skills/reaper-mix-engineer/SKILL.md README.md tests/test_setup_reaper.py
git commit -m "feat(setup): add REAPER/Antigravity installer, mix engineer skill, and docs"
```
