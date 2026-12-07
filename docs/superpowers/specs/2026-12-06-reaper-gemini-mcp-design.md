# Design Specification: REAPER Gemini MCP Connector (`reaper-gemini-mcp`)

**Date:** 2026-12-06  
**Sizing:** Full Project  
**Status:** Approved

---

## 1. Intent and the Why

The user wants **Gemini** (running inside Antigravity via Model Context Protocol) to actively operate, automate, and mix audio sessions inside **REAPER 7.86** on Windows using **exclusively REAPER's native tools and plugins** (no third-party VST dependencies).

Beyond basic DAW transport or track creation, the core purpose is **closed-loop, acoustically informed mixing assistance**:
1. Create, route, and organize tracks, folders/buses, and auxiliary FX sends in REAPER.
2. Measure the actual audio of **each individual track** (both pre-FX and post-FX) as well as spectral collisions across tracks.
3. Translate those objective acoustic measurements (noise floor, narrowband resonances, spectral tilt, transient sharpness, crest factor, LUFS, true peak, stereo phase) into precise musical parameter values (`Hz`, `dB`, `ms`, `ratio`, `Q`) on REAPER's native processors (`ReaEQ`, `ReaComp`, `ReaGate`, `ReaXcomp`, `ReaLimit`, `ReaDelay`, `ReaVerbate`, and stock JSFX).
4. Re-measure post-FX output to verify that changes actually improved the signal without introducing clipping, pumping, or loudness-bias illusions, while keeping every action non-destructive and reversible via `Ctrl+Z` and A/B mix snapshots.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Seamless Live REAPER Control on Windows:** Control an active REAPER 7.86 session from Gemini via MCP (`stdio`) without requiring `python-reapy`, an embedded Python DLL inside REAPER, or a C++ compiler.
- **Per-Track Pre-FX & Post-FX Acoustic Analysis:** Measure individual tracks (and time selections) both before FX and after FX chain processing, plus cross-track frequency masking between pairs/groups of tracks.
- **Exact Native Plugin Calibration:** Set and read back parameters of `ReaEQ`, `ReaComp`, `ReaGate`, `ReaLimit`, `ReaDelay`, `ReaVerbate`, `ReaXcomp`, and stock JSFX in real engineering units (`Hz`, `dB`, `ms`, `ratio`, `Q`), never guessing raw `0.0–1.0` normalized floats blindly.
- **Closed-Loop Mixing Enhancements (Proposed Calls by Builder):**
  1. **Cross-Track Masking & Native Sidechain Automation:** Detect frequency collisions (e.g., kick vs. bass, vocal vs. guitar) and support one-call native 4-channel sidechain compression wiring into `ReaComp` (`channels 3/4` + `SignIn`).
  2. **Post-FX Delta Verification & Honest Gain Staging:** Compare pre-FX vs. post-FX loudness/peaks/spectrum so Gemini can level-match processed tracks and confirm objective improvements.
  3. **Non-Destructive Mix Snapshots (A/B):** Store and recall full mixer + FX parameter snapshots inside the project (`ProjExtState`) in addition to standard REAPER Undo blocks.
  4. **Dedicated Native FX Return Buses:** Create proper parallel Reverb (`ReaVerbate`) and Delay (`ReaDelay`) return tracks (`Dry = -inf`, `Wet = 0 dB`, filtered tails) with sends instead of cluttering insert chains.
  5. **Bundled Antigravity Mixing Skill:** Ship `.agents/skills/reaper-mix-engineer/SKILL.md` so Gemini follows professional audio engineering order of operations automatically.

### Non-Goals
- Third-party VST2/VST3/CLAP/AU plugin parameter mapping or licensing management (user explicitly chose 100% native REAPER tools only).
- Generative AI audio synthesis (creating vocals/instruments from text prompts).
- Offline `.RPP` text-file rewriting while the project is closed (all mutations go through live REAPER APIs to guarantee valid state and Undo history).

### Anti-Goals (Failure Conditions Even If Technically Working)
- **Blind/Hallucinated Mixing:** Applying generic "preset" EQ/compressor numbers without first measuring the track's actual audio (or falsely claiming audio was heard when a track is empty/MIDI-only).
- **Normalized Value Errors:** Passing `-18` or `0.5` to `ReaComp` Threshold thinking `0.5` is `-18 dB` (in `ReaComp`, `0.5` linear amplitude is `-6 dBFS`), or writing to a disabled `ReaEQ` band that produces zero audible change.
- **Destructive / Un-undoable State:** Leaving partial changes on error, breaking the user's project render settings after temporary stem analysis, or failing to wrap mutations in a single `Undo_BeginBlock2` / `Undo_EndBlock2` pair.

---

## 3. Environment & Constraints

- **OS:** Windows (user workspace: `C:\ANTIGRAVITY PROJS\PLUGIN REAPER`).
- **DAW:** REAPER `7.86` x64 installed at `C:\Program Files\REAPER (x64)\reaper.exe`; user config at `%APPDATA%\REAPER`.
- **Python Runtime:** Global `python.exe` in `PATH` is the Microsoft Store alias (`WindowsApps\python.exe`), while **`uv` / `uvx`** is installed at `C:\Users\jeff_\.local\bin\uv.exe`. Therefore:
  - REAPER **must not** rely on `reaper_python` / `python-reapy`.
  - The external MCP server **must** run in a `uv`-managed Python `>=3.11` environment (`uv run`).
- **Plugins:** Strictly REAPER built-in Cockos plugins (`ReaEQ`, `ReaComp`, `ReaGate`, `ReaLimit`, `ReaXcomp`, `ReaDelay`, `ReaVerbate`, `ReaPitch`, `ReaTune`) and stock REAPER JSFX.
- **MCP Host:** Antigravity IDE/CLI configured via `C:\Users\jeff_\.gemini\config\mcp_config.json` (`stdio` transport).

---

## 4. Approaches Considered

1. **Option 1 — Chosen: Python MCP Server (`uv`) + Native Lua 5.4 In-DAW Bridge (`defer()` IPC)**
   - *How it works:* A lightweight pure-Lua 5.4 script runs inside REAPER via `reaper.defer()`, executing live `reaper.*` API calls and stem renders. The `uv` Python MCP server communicates with the Lua bridge via local IPC, runs heavy DSP analysis (`numpy`, `scipy`, `soundfile`, `pyloudnorm`), and exposes structured MCP tools to Gemini.
   - *Trade-offs:* ~20–30 ms per-command latency (REAPER's `defer()` tick rate) and requires running the bridge action once in REAPER (can be registered as startup action), in exchange for zero C++ compilation, zero REAPER DLL dependencies, and full Python DSP power.
2. **Option 2 — Rejected: Native C++ REAPER Extension DLL (`reaper_plugin.h`) + Python MCP Server**
   - *Trade-offs:* Sub-millisecond socket response and auto-load on REAPER startup, but requires MSVC C++ build toolchain on Windows and binary recompilation for every bridge change.
3. **Option 3 — Rejected: REAPER Built-in Web Interface (`csurf_www`) + `.RPP` File Editing**
   - *Trade-offs:* Zero scripts inside REAPER, but `csurf_www` cannot address FX parameters directly, and editing `.RPP` files requires reloading the project to hear FX changes.
4. **Option 4 — Dropped Early: `python-reapy` Distant API (`bonfire-systems` style)**
   - *Reason dropped:* Requires a system Python DLL mapped inside REAPER, which breaks against Windows Store Python stubs and `uv` isolated environments.

---

## 5. Architecture & Detailed Technical Design

### 5.1. System Overview

```
┌───────────────────────────┐      stdio (MCP)      ┌────────────────────────────────────────┐
│  Gemini (Antigravity)     │ ◄───────────────────► │  Python MCP Server (uv)                │
│  + reaper-mix-engineer    │                       │  - FastMCP Tool Layer                  │
│    SKILL.md               │                       │  - DSP Engine (scipy/numpy/pyloudnorm) │
└───────────────────────────┘                       │  - IPC Client & Temp Render Manager    │
                                                    └──────────────────┬─────────────────────┘
                                                                       │ Atomic JSON IPC
                                                                       │ (%LOCALAPPDATA%\reaper-gemini-mcp\ipc)
                                                                       ▼
                                                    ┌────────────────────────────────────────┐
                                                    │  REAPER 7.86 (Lua 5.4 Embedded)        │
                                                    │  reaper_mcp_bridge.lua (defer loop)    │
                                                    │  - Track / Bus / Routing / Send ops    │
                                                    │  - Native FX Driver (ReaEQ/Comp/Gate…) │
                                                    │  - Stem & Master Offline Bounce        │
                                                    │  - Undo Blocks & ProjExtState A/B      │
                                                    └────────────────────────────────────────┘
```

### 5.2. Local IPC Protocol (Builder Call)
Because REAPER's embedded Lua 5.4 does not bundle `LuaSocket` (while `io.*` and `os.rename` are native and unrestricted in standard REAPER Lua), the bridge uses an **Atomic File-Queue IPC** directory at `%LOCALAPPDATA%\reaper-gemini-mcp\ipc` (overridable via `REAPER_MCP_IPC_DIR` env var / `ExtState`):
- **Why Atomic File IPC over EEL2 TCP relay:** Zero Windows Firewall prompts, zero port collisions, unlimited JSON payload size (EEL2 strings have tight buffer limits), and 100% single-file pure Lua 5.4 inside REAPER.
- **Directories:** `ipc/requests/`, `ipc/responses/`, `ipc/renders/`, and `ipc/heartbeat.json`.
- **Atomicity:** Writer writes to `<id>.tmp`, flushes/closes, then renames to `<id>.json`. Reader only processes `.json` files and deletes them after reading.
- **Heartbeat & Liveness:** `reaper_mcp_bridge.lua` updates `ipc/heartbeat.json` every `1.0s` with `{ timestamp, pid_hint, reaper_version, project_name, project_path, track_count, is_playing }`. If `heartbeat.json` is older than `4.0s`, the Python MCP server immediately returns a clear actionable message instructing the user (or launching REAPER if requested) how to start `reaper_mcp_bridge.lua` instead of hanging until timeout.
- **Latency:** Python polls `responses/res_<id>.json` every `10 ms` (with configurable timeout: `10s` for normal commands, `120s` for offline renders). Combined with REAPER's ~30 Hz `defer()` loop, round-trip latency is ~20–35 ms.
- **Toggle Status Indicator:** Uses REAPER 7's `reaper.set_action_options(1 | 4)` so the action shows "ON" in REAPER's Action List/toolbar while running and cleanly turns off via `reaper.atexit()`.

### 5.3. Native Plugin Calibration & Control Layer (Lua + Python)

Every native processor has verified parameter handling plus formatted readback (`TrackFX_GetFormattedParamValue`) returned to Gemini after every write:

1. **`ReaEQ` (Dedicated REAPER EQ API + Multi-Band Support):**
   - Instantiated/located via `reaper.TrackFX_AddByName(tr, "ReaEQ", false, -1)` or `TrackFX_GetEQ(tr, true)`.
   - Controlled via REAPER's native `ReaEQ` C/Lua API:
     - `reaper.TrackFX_SetEQBandEnabled(tr, fx, bandtype, bandidx, enable)`
     - `reaper.TrackFX_SetEQParam(tr, fx, bandtype, bandidx, paramtype, val, false)` where `bandtype` covers `-1` (master gain), `0` (high-pass), `1` (low-shelf), `2` (parametric band), `3` (notch), `4` (high-shelf), `5` (low-pass), `6` (bandpass); and `paramtype` covers `0` (`freq` in Hz), `1` (`gain` in dB), `2` (`Q`/bandwidth).
   - Also inspects/configures dynamic band counts and types via `TrackFX_GetNamedConfigParm` / `TrackFX_SetNamedConfigParm` (`BANDTYPE<n>`, `BANDENABLED<n>`) when sculpting multi-band surgical curves (e.g., HPF + 3 resonance cuts + Low Shelf + High Shelf), reading back exact formatted values for every active band.

2. **`ReaComp` (Compressor + Native Sidechain):**
   - Exact conversions verified against REAPER 7.86:
     - `Threshold` (idx `0`): `TrackFX_SetParam(tr, fx, 0, 10 ^ (db / 20))` (clamped `0.0..2.0`, i.e., `-inf..+6.02 dB`).
     - `Ratio` (idx `1`): `TrackFX_SetParamNormalized(tr, fx, 1, (ratio - 1) / 99)` (or `1.0` for `inf:1`).
     - `Attack` (idx `2`), `Release` (idx `3`), `Pre-comp` (idx `4`), `Hipass` (idx `7`), `Lowpass` (idx `6`): calibrated via exact curve + **monotonic bisection on `TrackFX_FormatParamValueNormalized`** (`20` iterations achieves `< 0.001` ms/Hz accuracy regardless of non-linear tapers!).
     - `RMS size` (idx `13`), `Knee` (idx `14`, `knee_db / 24`), `Auto Make Up Gain` (idx `15`, default `0.0` off so Gemini does honest manual wet makeup gain!), `Dry` (idx `10`, linear amp), `Wet` (idx `11`, linear amp `10 ^ (wet_db / 20)` — acts as clean output makeup gain!).
     - **Sidechain Ducking (`sidechain_from_track`):** Automatically ensures target track has `I_NCHAN >= 4`, creates a post-fader send from trigger track (e.g. Kick or Vocal) routed to target channels `3/4` (`I_DSTCHAN = 2`), and sets `ReaComp` `SignIn` (idx `8`) to auxiliary inputs (`TrackFX_SetParamNormalized` verified via formatted display `"Auxiliary Input L+R"`).

3. **`ReaGate` (Noise Gate / Expander):**
   - `Threshold` (idx `0`): `10 ^ (db / 20)` via `TrackFX_SetParam`.
   - `Attack` (idx `1`), `Release` (idx `2`), `Pre-open` (idx `3`), `Hold` (idx `4`), `Lowpass` (idx `5`), `Hipass` (idx `6`), `Hysteresis` (idx `12`, `10 ^ (hysteresis_db / 20)`), `Dry` (idx `9`, allows "floor/range" gating instead of total mute black-holes when desired!), `Wet` (idx `10`), `RMS size` (idx `14`). All time/freq params calibrated via `TrackFX_FormatParamValueNormalized` bisection + readback.

4. **`ReaLimit` (True-Peak / Brickwall Limiter):**
   - `Threshold` (idx `0`), `Ceiling` (idx `1`), `Release` (idx `2`, in `dB/sec`): calibrated via `TrackFX_FormatParamValueNormalized` bisection and readback-verified.

5. **`ReaXcomp` (Multiband Compressor), `ReaDelay`, `ReaVerbate`, and Stock JSFX:**
   - `ReaDelay`: supports both tempo-synced (`1: Length (musical)` = `eighth_notes / 256` with `Length (time) = 0`) and free-time ms (`Length (time)` calibrated via bisection with `Length (musical) = 0`), feedback dB, HPF/LPF, pan, stereo width, and proper index-0 `Wet` disambiguation from host `Wet`.
   - `ReaVerbate`: Room size, Dampening, Stereo width, Initial delay ms, Lowpass/Hipass Hz, Wet/Dry dB.
   - **Universal Native/JSFX Calibrator (`set_fx_param_calibrated`):** Discovers stock JSFX (e.g., De-esser, Saturation, Transient Controller, Chorus, Stereo Width) from REAPER's resource/install `Effects/` folder and sets any monotonic numeric parameter by target formatted value using `TrackFX_FormatParamValueNormalized` bisection, or raw/normalized setter for toggles/enums.

### 5.4. Per-Track Pre-FX / Post-FX Render & DSP Acoustic Engine

To let Gemini truly "hear" through data without corrupting the session:

1. **Controlled Offline Stem Extraction (Lua Bridge):**
   - Given `track` and `stage` (`"pre_fx"` or `"post_fx"`) and optional `[start_sec, end_sec]`:
   - Saves all current project render settings (`RENDER_FILE`, `RENDER_PATTERN`, `RENDER_SETTINGS`, `RENDER_BOUNDSFLAG`, `RENDER_STARTPOS`, `RENDER_ENDPOS`, `RENDER_SRATE`, `RENDER_CHANNELS`, `RENDER_ADDTOPROJ`, `RENDER_TAILFLAG`), track selection, and (for `"pre_fx"`) temporarily bypasses the track's FX chain (`I_FXEN = 0`) and resets fader/pan snapshot or renders pre-fader stem.
   - Selects only the target track, sets `RENDER_SETTINGS = 3` (Selected tracks via stems) + 32-bit float WAV output into `ipc/renders/` (so even tracks peaking above `0 dBFS` pre-limiter are captured without render-clipping distortion!), runs action `42230` (Render project, using the most recent render settings, auto-close render dialog), and **always restores** every project setting and FX bypass state inside `xpcall` cleanup (without polluting the user's Undo history).
   - For `"both"`, renders pre-FX and post-FX sequentially and deletes temporary WAVs immediately after Python finishes DSP extraction.

2. **Python Acoustic Analysis Suite (`dsp_analyzer.py`):**
   - Operates on 32-bit float WAVs using `soundfile`, `numpy`, `scipy.signal`, and `pyloudnorm`:
   - **Gain & Loudness:** Sample Peak dBFS, 4x-oversampled True Peak dBTP (`scipy.signal.resample_poly`), RMS dBFS (overall & active-only excluding silence), Integrated LUFS & Short-Term Max LUFS (`pyloudnorm`), Crest Factor dB, DC Offset, Clipped sample count (`>= 0 dBFS`).
   - **Noise Floor & Gate Advisor:** 50 ms frame RMS distribution (`p05`, `p15`, `p50`, `p85`, `p95`), automatic bimodal silence/signal separation estimating the **noise floor dBFS** vs. **signal floor dBFS**, recommending safe `ReaGate` Threshold, Hysteresis, Hold, and Release (or reporting `"clean_digital_silence"` when noise floor `< -75 dBFS` so Gemini doesn't add an unnecessary Gate!).
   - **Dynamics & Compressor Advisor:** Crest factor on active regions, transient-to-body ratio (comparing 5 ms fast envelope vs. 50 ms slow RMS envelope), median inter-onset time (ms), and dynamic spread (`p95 - p50` dB on active frames), outputting data-backed starting ranges for `ReaComp` Threshold, Ratio, Attack, and Release.
   - **Spectrum, Tilt & Surgical Resonance Detector:**
     - Welch PSD (`scipy.signal.welch`, high FFT resolution ~4096–8192 samples -> ~6–12 Hz bin resolution).
     - Relative energy share (%) and dB across 7 mixing bands: `sub_bass` (20–60 Hz), `bass` (60–200 Hz), `low_mids_mud` (200–500 Hz), `midrange` (500–2000 Hz), `upper_mids_presence` (2000–5000 Hz), `sibilance_harshness` (5000–9000 Hz), `air` (9000–20000 Hz).
     - `low_mid_tilt_db` (200–500 Hz vs. 500–2000 Hz) and `sibilance_ratio_db` (5–9 kHz vs. 1–4 kHz).
     - **Narrowband Resonance Peak Finder:** Compares fine Welch log-PSD against a 1/3-octave smoothed baseline (`scipy.ndimage` / Savitzky-Golay in log-freq) using `scipy.signal.find_peaks` to detect ringing/boxy/whistling resonances standing `>= 5.0 dB` above surrounding spectrum, reporting top resonances `{ freq_hz, prominence_db, estimated_q }` directly usable in `ReaEQ`!
     - **Low-End Rumble Cutoff:** Estimates the fundamental frequency floor (`f_05` of harmonic energy) to suggest a safe `ReaEQ` High-Pass frequency that cleans rumble without thinning the instrument's fundamental.
   - **Stereo & Phase:** Correlation coefficient (`-1.0..+1.0`), Mid/Side energy ratio (stereo width), and L+R mono-foldback loss in dB.
   - **Cross-Track Frequency Masking (`analyze_mix_masking`):** Computes normalized active-frame PSD overlap in 1/3-octave bands across selected tracks (or all active audio tracks), ranking the strongest masking collisions `{ track_a, track_b, band_hz_range, center_hz, collision_severity_db }` so Gemini can carve complementary EQ pockets or set up sidechain compression.

### 5.5. MCP Tool Surface (~28 Focused, High-Leverage Tools)

Grouped cleanly so Gemini's tool budget stays lean and unambiguous:

1. **Connection & Session (6 tools):**
   - `reaper_status()` — Checks bridge heartbeat, REAPER version, project path, tempo, time signature, sample rate, and track count.
   - `get_project_state(include_items=True, include_fx=True)` — Complete structured snapshot of tracks, folders, routing/sends, mixer state, FX chains, markers/regions, and time selection.
   - `manage_project(action, path=None, tempo_bpm=None, time_sig_num=None, time_sig_den=None)` — Create, open, save project, or set tempo/time signature.
   - `transport_control(action, position_sec=None, time_sel_start=None, time_sel_end=None)` — Play, stop, pause, set cursor, or set loop/time selection for focused listening.
   - `undo_redo(action="undo")` — Triggers REAPER Undo/Redo and returns the undo state label.
   - `mix_snapshot(action, name="Snapshot A")` — `save`, `load`, `list`, or `delete` full mixer + native FX parameter snapshots in `ProjExtState` for instant A/B comparison.

2. **Tracks, Routing & Audio Items (7 tools):**
   - `create_track(name, index=None, color_hex=None, folder_parent_track=None)`
   - `create_tracks_batch(tracks)` — Creates complete track/folder/bus layouts in a single Undo step.
   - `set_track_mixer(track, volume_db=None, pan=None, width=None, mute=None, solo=None, phase_invert=None, name=None, color_hex=None)`
   - `delete_track(track)`
   - `create_fx_return_bus(name, effect_type, source_tracks=None, send_db=-12.0, preset_style="natural")` — Creates a pre-configured `ReaVerbate` or `ReaDelay` aux return bus (`Dry = -inf`, `Wet = 0 dB`, HPF/LPF) and connects sends.
   - `manage_track_send(source_track, dest_track, action="create_or_update", volume_db=0.0, pan=0.0, mode="post_fader", sidechain=False)` — Creates/updates/removes audio or 3/4 sidechain sends.
   - `import_audio_to_track(file_path, track, position_sec=0.0)` — Imports WAV/FLAC/MP3/AIFF onto a new or existing track.

3. **Acoustic Analysis & Verification (3 tools):**
   - `analyze_track(track, stage="pre_fx", start_sec=None, end_sec=None)` — Runs full per-track acoustic analysis (`"pre_fx"`, `"post_fx"`, or `"both"` with automatic before/after delta report!).
   - `analyze_mix_masking(tracks=None, start_sec=None, end_sec=None)` — Cross-track spectral collision detector + Master Bus loudness/headroom check.
   - `analyze_master(start_sec=None, end_sec=None)` — Renders Master output post-FX and checks integrated LUFS, True Peak dBTP, 7-band tonal balance, crest factor, and mono compatibility.

4. **Native FX & Precision Processors (10 tools):**
   - `list_native_fx_catalog()` — Returns supported Cockos plugins and discovered stock JSFX utilities available in REAPER.
   - `get_track_fx_chain(track, include_all_params=False)` — Lists FX on a track (or `"master"`) with enabled state and formatted parameter readouts.
   - `configure_reaeq(track, bands, master_gain_db=0.0, fx_index=None, replace_existing_bands=False)` — Adds or updates `ReaEQ` with exact bands `[{ band_type, freq_hz, gain_db, q, enabled }]` and returns formatted readback.
   - `configure_reacomp(track, threshold_db, ratio, attack_ms=15.0, release_ms=120.0, knee_db=6.0, rms_ms=5.0, precomp_ms=0.0, hipass_hz=0.0, lowpass_hz=20000.0, wet_gain_db=0.0, dry_gain_db=None, auto_makeup=False, sidechain_from_track=None, fx_index=None)`
   - `configure_reagate(track, threshold_db, attack_ms=3.0, hold_ms=50.0, release_ms=150.0, hysteresis_db=0.0, pre_open_ms=1.0, hipass_hz=0.0, lowpass_hz=20000.0, dry_floor_db=None, fx_index=None)`
   - `configure_realimit(track, threshold_db, ceiling_db=-1.0, release_db_per_sec=15.0, fx_index=None)` — Works on any track or `"master"`.
   - `configure_readelay(track, time_ms=None, eighth_notes=None, feedback_db=-12.0, hipass_hz=120.0, lowpass_hz=6000.0, wet_db=-12.0, dry_db=0.0, pan=0.0, stereo_width=1.0, fx_index=None)`
   - `configure_reaverbate(track, room_size=50.0, dampening=50.0, stereo_width=1.0, initial_delay_ms=20.0, hipass_hz=150.0, lowpass_hz=8000.0, wet_db=-12.0, dry_db=0.0, fx_index=None)`
   - `manage_fx(track, action, fx_name=None, fx_index=None, dest_index=None, enabled=None)` — Add, remove, reorder, or bypass/enable any native VST (`ReaXcomp`, `ReaPitch`, `ReaTune`) or stock JSFX (`JS: De-esser`, `JS: Saturation`, etc.).
   - `set_fx_params(track, fx_index, params)` — Universal parameter setter supporting `{ name_or_index, target_display, normalized, raw }` with automatic monotonic bisection calibration and formatted readback.

5. **Rendering / Export (2 tools):**
   - `render_mix(output_path, bounds="entire_project", start_sec=None, end_sec=None, sample_rate=None, normalize_lufs=None)` — Exports final WAV mix.
   - `render_stems(output_dir, tracks=None)` — Exports processed stems for selected/all tracks.

### 5.6. Installation, Registration & Antigravity Skill

1. **Repository Layout (`C:\ANTIGRAVITY PROJS\PLUGIN REAPER`):**
   - `pyproject.toml` (`uv` project, Python `>=3.11`, dependencies: `mcp>=1.6.0,<2`, `numpy`, `scipy`, `soundfile`, `pyloudnorm`; dev: `pytest`).
   - `reaper_bridge/reaper_mcp_bridge.lua` — Pure Lua 5.4 in-DAW daemon.
   - `src/reaper_gemini_mcp/` — Modular Python MCP server (`server.py`, `ipc_client.py`, `dsp_analyzer.py`, `fx_models.py`, `tools_*.py`).
   - `scripts/setup_reaper.py` — Installs `reaper_mcp_bridge.lua` into `%APPDATA%\REAPER\Scripts\ReaperGeminiMCP\`, registers it in `reaper-kb.ini` so it appears directly in REAPER's Action List without manual browsing, and configures `C:\Users\jeff_\.gemini\config\mcp_config.json` safely (preserving existing MCP servers!).
   - `.agents/skills/reaper-mix-engineer/SKILL.md` — Workflow guide teaching Gemini how to diagnose tracks, apply conservative musical moves, level-match, unmask tracks, and verify post-FX deltas.
   - `tests/` — Unit tests for DSP accuracy (synthetic signals with known resonances, noise floor, LUFS, clipping, crest factor), IPC protocol + fake Lua bridge simulator, and live integration smoke test against REAPER 7.86.

---

## 6. What Is Left to the Builder

- Exact module decomposition inside `src/reaper_gemini_mcp/` and helper structure inside `reaper_mcp_bridge.lua`.
- Specific FFT window parameters, Savitzky-Golay smoothing bandwidths, and numerical tolerances in `dsp_analyzer.py` (verified via synthetic audio unit tests).
- Minimal JSON parser/serializer implementation embedded directly inside `reaper_mcp_bridge.lua` so the Lua script remains a single zero-dependency file.
- Merging the new `"reaper-gemini"` entry into `C:\Users\jeff_\.gemini\config\mcp_config.json` without overwriting any existing servers.
