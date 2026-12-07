---
name: reaper-mix-engineer
description: Acoustic mixing and REAPER 7+ automation workflow using the reaper-gemini MCP connector. Use whenever controlling REAPER, creating/organizing tracks, analyzing track audio, or dialing in EQ (ReaEQ), compression (ReaComp/ReaXcomp), gating (ReaGate), limiting (ReaLimit), reverb (ReaVerbate), or delay (ReaDelay).
---

# REAPER Acoustic Mix Engineer Workflow

Follow this disciplined, measurement-first engineering workflow whenever operating REAPER through the `reaper-gemini` MCP tools.

## Core Rules

1. **Measure Before Touching EQ, Gate, or Compression:**
   - Never guess frequencies, thresholds, or ratios blindly from track names alone.
   - Always call `reaper_status()` / `get_project_state()` first, then run `analyze_track(track=..., stage="pre_fx")` on any audio track before inserting or adjusting `ReaGate`, `ReaEQ`, or `ReaComp`.
   - If a track has `gate_status == "clean_digital_silence"` (noise floor `<= -75 dBFS`) or is MIDI-only, **do not** insert `ReaGate`.

2. **100% Native REAPER Tools Only:**
   - Use exclusively REAPER's native processors: `ReaEQ`, `ReaComp`, `ReaGate`, `ReaLimit`, `ReaXcomp`, `ReaDelay`, `ReaVerbate`, `ReaPitch`, `ReaTune`, and stock `JS:` effects.

3. **Save an A/B Snapshot Before Major Mix Passes:**
   - Before performing multi-track mixing changes, call `mix_snapshot(action="save", name="Before Gemini Mix")` so the user can compare A/B at any moment in addition to `Ctrl+Z` (`undo_redo`).

---

## Standard Mixing Signal Chain & Order of Operations

### Step 1: Gain Staging & Phase Check
- Inspect `levels.true_peak_dbtp`, `levels.dc_offset`, and `stereo.phase_correlation` from `analyze_track(stage="pre_fx")`.
- If `phase_correlation < 0.0` on multi-mic pairs (e.g., snare top/bottom, stereo overheads, DI + amp), test/fix polarity with `set_track_mixer(track=..., phase_invert=True)`.
- Keep individual tracks peaking comfortably around `-12` to `-6 dBFS` on the mixer (`set_track_mixer(volume_db=...)`) to leave Master headroom.

### Step 2: Noise Cleanup (`ReaGate`) — Only When Warranted
- Apply `configure_reagate` **only** when `noise_and_gate.gate_status == "gatable_noise_floor"` (bleed, amp hiss, room noise between phrases).
- Start from `noise_and_gate.recommended_reagate` (`threshold_db`, `hysteresis_db=-3.0`, `attack_ms`, `hold_ms`, `release_ms`).
- For vocals or acoustic instruments where total silence between words sounds unnatural, pass `dry_floor_db=-18.0` (range/expander behavior instead of a hard mute).

### Step 3: Subtractive EQ (`ReaEQ`)
- Use `configure_reaeq` to clean problem energy before compression (so resonant peaks do not falsely trigger the compressor):
  - **High-Pass Filter (`band_type="hpf"`):** Set near `spectrum_and_eq.suggested_hpf_hz` (e.g., `75–100 Hz` on vocals/guitars, `25–35 Hz` on kick/bass).
  - **Surgical Resonance Cuts (`band_type="bell"`):** Target narrowband ringing peaks reported in `spectrum_and_eq.resonances` (`freq_hz`, `q=estimated_q`, `gain_db=suggested_cut_db`, typically `-2.0` to `-5.0 dB` with `Q` between `2.5` and `6.0`).
  - **Boxiness / Mud Control:** If `low_mid_tilt_db > 9.0`, apply a gentle `-2.0` to `-3.5 dB` cut around `250–400 Hz` (`q=1.4`).

### Step 4: Dynamic Control (`ReaComp`)
- Configure `ReaComp` from `dynamics_and_comp`:
  - Keep `auto_makeup=False` so gain reduction does not deceive level comparison; compensate manually with `wet_gain_db` (`+1.5` to `+4.0 dB`) to match pre-FX loudness.
  - **Percussive sources** (`transient_to_body_db >= 7.5`): use slower attack (`18–30 ms`) so transients punch through, and faster release (`50–100 ms`).
  - **Sustained / vocal sources**: use moderate attack (`8–15 ms`), smooth release (`100–180 ms`), soft knee (`6.0 dB`), and `hipass_hz=90.0` on the detector so low plosives don't pump the vocal.

### Step 5: Cross-Track Unmasking & Sidechain (`analyze_mix_masking`)
- Once individual tracks are clean, run `analyze_mix_masking()` across active tracks.
- For low-end collisions (`60–120 Hz`, e.g., Kick vs. Bass):
  - Carve a small `-2.5 dB` pocket at the Kick's fundamental on the Bass `ReaEQ`, **and/or** wire automatic 3/4 ducking via `configure_reacomp(track="Bass", ..., sidechain_from_track="Kick")`.
- For midrange collisions (`1.5–4 kHz`, e.g., Lead Vocal vs. Guitars/Keys):
  - Dip `2–3 dB` (`q=1.5`) on the backing track where the vocal presence sits, or widen stereo placement (`set_track_mixer(pan=...)`).

### Step 6: Spatial Depth via Dedicated Return Buses (`create_fx_return_bus`)
- Prefer `create_fx_return_bus(name="Room Reverb", effect_type="reverb", source_tracks=[...], send_db=-14.0)` and `effect_type="delay"` / `"slapback"` over placing wet reverbs directly on every track insert. Return buses automatically set `Dry = -inf`, `Wet = 0 dB`, and filter muddy lows (`<180 Hz`) and harsh highs (`>7.5 kHz`) out of the tail.

### Step 7: Closed-Loop Post-FX Verification & Master Bus Check
- Run `analyze_track(track=..., stage="both")` on key tracks to verify:
  - `delta.clipping_introduced == False`
  - `delta.low_mid_mud_delta_db` / `delta.resonance_count_delta` moved in the intended direction
  - `delta.level_matched_within_1db` is reasonable (or intentional fader balance is applied).
- Run `analyze_master()` to inspect overall mix balance, stereo phase correlation (`> 0.5`), integrated LUFS, and True Peak. If True Peak approaches `0 dBTP` or gentle bus glue/protection is needed, place `configure_realimit(track="master", threshold_db=-2.5, ceiling_db=-1.0)`.
