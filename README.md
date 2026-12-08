# REAPER Gemini MCP Connector (`reaper-gemini-mcp`)

Bidirectional **Model Context Protocol (MCP)** connector and **Acoustic DSP Mixing Engine** designed to operate, automate, and mix sessions in **REAPER 7.86+** using **100% native REAPER tools and plugins** (`ReaEQ`, `ReaComp`, `ReaGate`, `ReaLimit`, `ReaXcomp`, `ReaDelay`, `ReaVerbate`, and stock JSFX).

---

## Architecture

1. **Native In-DAW REAPER Bridge (`reaper_bridge/reaper_mcp_bridge.lua`):**
   - Runs directly inside REAPER using **pure embedded Lua 5.4** (`reaper.defer()`), requiring no `python-reapy`, no embedded Python DLL inside REAPER, no `LuaSocket`, and no C++ compiler.
   - Communicates with the MCP server through an atomic JSON file queue in `%LOCALAPPDATA%\reaper-gemini-mcp\ipc` (~20–35 ms round-trip latency, zero port or firewall conflicts).
   - Wraps every mutation in a single REAPER **Undo** block (`Ctrl+Z`), with formatted parameter readback (`TrackFX_GetFormattedParamValue`) and exact musical calibration in `Hz`, `dB`, `ms`, `ratio`, and `Q`.

2. **MCP Server + Acoustic DSP Engine (`src/reaper_gemini_mcp/`):**
   - Managed via `uv` (`FastMCP`, `stdio` transport).
   - Analyzes individual tracks rendered offline in **32-bit float WAV** (pre-FX, post-FX, or both simultaneously):
     - **Level & Loudness:** Sample Peak dBFS, True Peak dBTP (4x oversampling), active RMS, Integrated and Short-Term LUFS, Crest Factor, and DC Offset.
     - **Noise Floor Advisor (`ReaGate`):** Bimodal silence/signal separation across 50 ms frames with automatic Threshold, Hysteresis, Attack, Hold, and Release recommendations.
     - **Dynamics & Transients (`ReaComp`):** Transient-to-body ratio (5 ms fast envelope vs. 50 ms slow RMS), inter-onset timing, and data-backed compression recommendations.
     - **Spectrum & Surgical Resonance Detector (`ReaEQ`):** 7-band tonal balance, *low-mid tilt*, sibilance ratio, suggested sub-bass high-pass cutoff (HPF), and narrowband log-grid resonance detection (`freq_hz`, prominence in `dB`, and estimated `Q`).
     - **Cross-Track Unmasking (`analyze_mix_masking`):** 1/3-octave spectral collision matrix across active tracks + one-call automatic 4-channel *sidechain* routing into `ReaComp` channels `3/4`.

3. **Acoustic Mix Engineering Skill (`.agents/skills/reaper-mix-engineer/SKILL.md`):**
   - Guides Gemini (and other MCP agents) through a disciplined studio signal-flow order of operations: Gain Staging → Polarity/Phase → Noise Gate → Subtractive EQ → Dynamic Compression → Cross-Track Unmasking/Sidechain → Dedicated Reverb/Delay Return Buses → Post-FX Closed-Loop Verification & A/B Snapshots.

---

## Install Tutorial & Quick Start

> 📖 **New user? Follow the complete step-by-step [Install Tutorial](Install%20Tutorial.md)** (covers prerequisites, first-time REAPER setup, Antigravity / Claude Desktop / Cursor configuration, and troubleshooting).

### 1. Install the REAPER Bridge and Register with Antigravity / MCP Client
Run:
```powershell
git clone https://github.com/Gonnak02/reaper-gemini-mcp.git
cd reaper-gemini-mcp
uv sync
uv run python scripts/setup_reaper.py
```
The installer automatically:
- Copies `reaper_mcp_bridge.lua` to `%APPDATA%\REAPER\Scripts\ReaperGeminiMCP\reaper_mcp_bridge.lua`
- Registers the **`Custom: Reaper Gemini MCP Bridge (Start/Stop)`** action in REAPER's `reaper-kb.ini`
- Registers the **`reaper-gemini`** server in `~/.gemini/config/mcp_config.json` (preserving all existing MCP servers)
- Syncs the `reaper-mix-engineer` skill globally into `~/.gemini/config/skills/`

### 2. Activate Inside REAPER 7.86+
1. Open **REAPER**.
2. Press **`?`** to open the **Action List**.
3. Search for **`Reaper Gemini MCP Bridge`** and click **Run** (its toggle state will switch to *ON*).
   *(If REAPER was already open during first-time installation, click `New Action > Load ReaScript...` and select `%APPDATA%\REAPER\Scripts\ReaperGeminiMCP\reaper_mcp_bridge.lua`).*
4. In **Antigravity** (or your MCP client), reload MCP servers (**Additional Options `...` > MCP Servers**) and ask Gemini to create tracks, analyze your session, or mix your project!

---

## Available MCP Tools (28 Tools)

- **Session & Snapshots (6):** `reaper_status`, `get_project_state`, `manage_project`, `transport_control`, `undo_redo`, `mix_snapshot`
- **Tracks, Buses & Routing (7):** `create_track`, `create_tracks_batch`, `set_track_mixer`, `delete_track`, `create_fx_return_bus`, `manage_track_send`, `import_audio_to_track`
- **Acoustic Analysis & Verification (3):** `analyze_track`, `analyze_mix_masking`, `analyze_master`
- **Calibrated Native FX Processors (10):** `list_native_fx_catalog`, `get_track_fx_chain`, `configure_reaeq`, `configure_reacomp`, `configure_reagate`, `configure_realimit`, `configure_readelay`, `configure_reaverbate`, `manage_fx`, `set_fx_params`
- **Rendering & Export (2):** `render_mix`, `render_stems`

---

## Running Automated Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

---

## Additional Technical Documentation

- **[`Install Tutorial.md`](Install%20Tutorial.md)** — Complete step-by-step installation guide for brand-new users (MCP clients + troubleshooting).
- [`docs/superpowers/specs/2026-12-06-reaper-gemini-mcp-design.md`](docs/superpowers/specs/2026-12-06-reaper-gemini-mcp-design.md) — Full system architecture, IPC specification, native FX calibration formulas, and DSP design.
- [`docs/superpowers/plans/2026-12-06-reaper-gemini-mcp.md`](docs/superpowers/plans/2026-12-06-reaper-gemini-mcp.md) — Task-by-task engineering implementation plan.
- [`.agents/skills/reaper-mix-engineer/SKILL.md`](.agents/skills/reaper-mix-engineer/SKILL.md) — Measurement-first acoustic mixing workflow skill.
- [`REAPER_MCP_PROJECTS_ANALYSIS.md`](REAPER_MCP_PROJECTS_ANALYSIS.md) — Comparative technical analysis of existing REAPER MCP & in-DAW AI architectures.
- [`REAPER_SDK_AND_REASCRIPT_DOCS.md`](REAPER_SDK_AND_REASCRIPT_DOCS.md) — Consolidated reference guide for ReaScript, embedded Lua 5.4, EEL2, and the REAPER C/C++ Extension SDK.

---

## License

Released under the [MIT License](LICENSE).
