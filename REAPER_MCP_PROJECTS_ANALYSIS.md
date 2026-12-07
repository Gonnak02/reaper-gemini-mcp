# Technical Analysis of REAPER MCP & In-DAW AI Projects

Consolidated technical reference compiled from direct source inspection of the repositories cloned under `refs/` and the MCP.so directory listing.

---

## 1. Overview and Relationship Across the Analyzed Projects

| Analyzed Link | Identification | Relationship |
|---|---|---|
| `https://github.com/dschuler36/reaper-mcp-server.git` | **dschuler36 / reaper-mcp-server** (`v0.1.0`) | Independent **read-only (offline)** project focused on `.RPP` parsing, installed plugin discovery, and pre-FX disk audio analysis. |
| `https://github.com/bonfire-systems/reaper-mcp.git` | **bonfire-systems / reaper-mcp** (`v0.4.0`, package `reaper-mcp-server`) | Independent **read/write (live)** project controlling a running REAPER instance via `python-reapy`. |
| `https://mcp.so/servers/reaper-mcp` | **MCP.so** directory listing ("REAPER MCP Server", author `itsuzef`) | Catalog entry referring to `bonfire-systems/reaper-mcp` (formerly `itsuzef/reaper-mcp.git`, matching commit `e3dff9fd8e215d86462e6dd1599055a0dcd7921a`, tag `v0.4.0`). |

> **Key Takeaway:** The three MCP links represent **two distinct and complementary architectures** for connecting AI agents (over MCP) to the REAPER DAW, alongside a third native in-DAW assistant approach (`ReaAssist`) analyzed in Section 4.

---

## 2. Project 1 — `dschuler36/reaper-mcp-server` (Offline / Read-Only Approach)

- **Local reference copy:** `refs/dschuler36-reaper-mcp-server`
- **Analyzed commit:** `9f24f10` (`fix: match .rpp project extension case-insensitively (#14)`)
- **Author:** `dschuler36`
- **Version:** `0.1.0`
- **License:** See `LICENSE` in repository
- **Language / Runtime:** Python `>=3.10`, built via `hatchling`, managed with `uv` / `uvx`

### 2.1. Tech Stack & Dependencies (`pyproject.toml`)
- `mcp>=1.2.0,<2` (`mcp.server.fastmcp.FastMCP`)
- `soundfile>=0.12.1`
- `numpy>=1.24.0`
- `scipy>=1.10.0`
- `pyloudnorm>=0.1.1`
- Dev: `pytest>=8.3.4`
- CLI entrypoint: `reaper-mcp-server = "reaper_mcp_server.server:main"` (`stdio` transport, `--reaper-projects-dir` flag).

### 2.2. Architecture & Modules (`src/reaper_mcp_server/`)
- `server.py`: Registers 4 MCP tools on `FastMCP` and applies an output pipeline `_serialize()` (`truncate_encoded_params` → `remove_empty_strings` → `sanitize_floats` → `json.dumps`).
- `rpp_finder.py`: Recursively locates `.rpp` files (case-insensitive) inside `--reaper-projects-dir`.
- `rpp_chunks.py` + `rpp_parser.py`: Tokenizes the hierarchical `.RPP` chunk tree (`REAPER_PROJECT` → `TEMPO`, `TEMPOENVEX`, `TRACK`, `FXCHAIN`, `ITEM`, `TAKE`, `AUXRECV`, etc.), preventing child `ITEM` fields (such as `NAME` and `VOLPAN`) from overwriting parent `TRACK` fields.
- `reaper_dataclasses.py`: Typed dataclasses: `Project`, `Track`, `TrackReceive`, `AudioItem`, `Take`, `FX`, `AudioAnalysisResult`, `LevelAnalysis`, `FrequencyAnalysis`, `StereoAnalysis`, `DynamicsAnalysis`.
- `fx_finder.py`: Reads REAPER's local plugin cache files (`~/Library/Application Support/REAPER` on macOS, `~/.config/REAPER` on Linux, `%APPDATA%/REAPER` on Windows), parsing:
  - `reaper-vstplugins_arm64.ini`, `reaper-vstplugins64.ini`, `reaper-vstplugins.ini` (VST2 and VST3)
  - AU (macOS), JS (JSFX), and CLAP.
- `audio_analyzer.py`: Analyzes referenced audio files on disk (read-only, **`pre-fx`** stage).
- `utils.py`: Float sanitization, encoded blob truncation (`encoded_param`), empty-string pruning, and path traversal protection (`resolve_project_path` ensures `.RPP` files live inside `--reaper-projects-dir`).

### 2.3. Exposed MCP Tools (4 Tools)
1. **`find_reaper_projects()`**
   - Lists all `.rpp` projects discovered under `--reaper-projects-dir`.
2. **`parse_reaper_project(project_path)`**
   - Returns structured project JSON: `tempo`, `time_signature`, `has_tempo_changes`, `total_length`, `tracks` (`track_number`, `guid`, `is_folder`, `folder_depth`, `main_send`, `receives` with source track index/name, `num_channels`, `midi_hardware_out`, `volume`, `pan`, `mute`, `solo`, `fx_chain`, `items`, and `takes`).
3. **`list_installed_fx(plugin_type=None, search_query=None)`**
   - Lists installed plugins (VST2, VST3, AU, JS, CLAP) from REAPER's `.ini` cache files, including name, type, path, and vendor.
4. **`analyze_audio_files(project_path, track_filter=None, whole_file=False)`**
   - Analyzes audio files referenced by project items (cached by `(audio_filepath, start, length)` to avoid recomputing repeated slices; MIDI items are listed under `skipped`).
   - By default measures the exact item playback slice (`start_offset` and `length * playrate`).
   - **Computed metrics:**
     - **Level:** `peak_db`, `rms_db`, `clipping_detected`, `clipped_samples_count`, `dc_offset`.
     - **Frequency:** `spectral_centroid_hz`, relative band energy (`low` 20–200 Hz, `mid` 200–2000 Hz, `high` 2000–20000 Hz), `mud_ratio` (200–500 Hz), and `low_mid_tilt_db` (200–500 Hz vs. 500–2000 Hz).
     - **Stereo:** `is_stereo`, `stereo_width`, `phase_coherence`, `mono_compatible`.
     - **Dynamics / Loudness:** `lufs_integrated` (via `pyloudnorm`; returns `null` if region `< 400 ms`), `true_peak_db`, `crest_factor_db`.
   - **Automated diagnostic warnings:** Peak `> -0.3 dBFS`, digital clipping, `low_mid_tilt_db > 10 dB` ("boxy" low-mids), `dc_offset > 0.001`, `phase_coherence < 0.5`, `LUFS > -8`, `crest_factor < 6 dB`. Regions shorter than `50 ms` (`MIN_RELIABLE_SECONDS`) suppress warnings.
   - **Security:** Validates file extensions against `AUDIO_EXTENSIONS` supported by `libsndfile` to prevent arbitrary non-audio file reads.

### 2.4. Strengths & Limitations
- **Strengths:** Does not require REAPER to be running; zero risk of mutating or corrupting projects; rich `.RPP` routing/hierarchy extraction; well-calibrated pre-FX audio analysis with slice caching and path/extension validation; thorough unit and regression test suite (`tests/`).
- **Limitations:** Cannot create tracks, edit MIDI, move faders, configure FX, render audio, or measure post-FX output.

---

## 3. Project 2 — `bonfire-systems/reaper-mcp` & `mcp.so/servers/reaper-mcp` (Live / Bidirectional Approach)

- **Local reference copy:** `refs/bonfire-systems-reaper-mcp`
- **Analyzed commit:** `e3dff9f` (`Bump version to 0.4.0`)
- **Author:** Youssef Hemimy (`itsuzef`)
- **Version:** `0.4.0` (PyPI package: `reaper-mcp-server`)
- **License:** MIT
- **MCP.so Listing (`https://mcp.so/servers/reaper-mcp`):**
  - Published `2025-05-01`, updated `2026-10-16`
  - Name: `REAPER MCP Server` | Author: `itsuzef` | Transport: `stdio` | Auth: none | Documented install: `pip install reaper-mcp-server` or clone + `pip install -e .`
  - Documented prerequisite: REAPER 7+ running with Distant API enabled via `scripts/enable_reapy.py` (`reapy.config.enable_dist_api()`).

### 3.1. Tech Stack & Dependencies (`pyproject.toml`)
- `mcp>=2.0.0,<3` (`mcp.server.MCPServer`)
- `python-reapy>=0.10.0` (socket communication with REAPER via Distant API)
- `numpy>=1.24.0`
- `librosa>=0.10.0`
- `pyloudnorm>=0.1.1`
- `soundfile>=0.12.0`
- Dev: `pytest>=7.0`, `ruff>=0.1.0`
- CLI entrypoint: `reaper-mcp-server = "reaper_mcp.__main__:main"` (supports `--debug`).
- Includes `smithery.yaml` for Smithery deployment.

### 3.2. Architecture & Modules (`src/reaper_mcp/`)
- `server.py`: Instantiates `MCPServer("reaper-mcp")` (MCP v2) and registers all `TOOLS` across 11 modules.
  - **Concurrency / Thread Safety:** Because `python-reapy` uses a single global socket client (`reapy.tools.network.Client`) with no internal lock while MCP v2 runs synchronous tools in worker threads (`anyio.to_thread.run_sync`), `server.py` wraps every tool in a `_serialized` decorator guarded by `_reaper_lock = threading.Lock()`, converting exceptions into `{"success": False, "error": str(e)}`.
- `reaper.py`: Single gateway importing `reapy` and exposing `RPR` (typed via `ReaScriptAPI(Protocol)`) and `get_project()`, simplifying mocking and isolated testing.
- `units.py`: Unit conversions (dB, pan, time/tempo, etc.).
- Tool modules (11 modules):
  1. `project_tools.py`
  2. `track_tools.py`
  3. `template_tools.py`
  4. `midi_tools.py`
  5. `fx_tools.py`
  6. `audio_tools.py`
  7. `mixing_tools.py`
  8. `render_tools.py`
  9. `region_render.py`
  10. `mastering_tools.py`
  11. `analysis_tools.py`

### 3.3. Exposed MCP Tools (~61 Tools)
- **Project Management (9):** `create_project`, `load_project`, `save_project`, `get_project_info`, `set_tempo`, `set_time_signature`, `set_cursor_position`, `play_project`, `stop_transport` (plus internal marker/region helpers).
- **Tracks (10):** `create_track`, `delete_track`, `rename_track`, `list_tracks`, `get_track_info`, `set_track_color`, `create_bus`, `create_send`, `remove_send`, `list_sends`.
- **Track Templates (2):** `list_track_templates`, `insert_track_template` (inserts `.RTrackTemplate` files from REAPER's `TrackTemplates` folder preserving FX, routing, folders, and items).
- **MIDI (4):** `create_midi_item`, `add_midi_note`, `create_chord_progression`, `create_drum_pattern`.
- **FX & Instruments (10):** `add_fx`, `remove_fx`, `bypass_fx`, `list_track_fx`, `get_fx_parameters`, `set_fx_parameter`, `load_fx_preset`, `add_master_fx`, `list_master_fx`, `set_master_fx_parameter`.
- **Audio (5):** `import_audio_file`, `edit_audio_item`, `start_recording`, `adjust_pitch`, `adjust_playback_rate`.
- **Mixing (8):** `set_track_volume`, `set_track_pan`, `set_track_mute`, `set_track_solo`, `set_send_volume`, `set_master_volume`, `add_volume_automation`, `add_pan_automation`.
- **Rendering (4):** `render_project`, `render_stems`, `render_time_selection`, `render_regions` (`region_render.py` uses `RENDER_BOUNDSFLAG` 3/5 and checks for naming collisions/duplicates prior to rendering).
- **Mastering (3):** `apply_mastering_chain`, `apply_limiter`, `normalize_project`.
- **Analysis (6):** `analyze_loudness`, `analyze_dynamics`, `analyze_frequency_spectrum`, `analyze_stereo_field`, `analyze_transients`, `detect_clipping`.
  - Crucial distinction: analysis here **renders the project to a temporary file (`render_to_temp_file`)** and measures **post-FX / post-mix** audio (7 frequency bands via `librosa.stft`, clipping, LUFS, dynamics, stereo field, transients).

### 3.4. Test Architecture
- `tests/fake_reaper/`: In-memory REAPER API simulator (`api.py`, `objects.py`, `project.py`, `render.py`, `signatures.py`) allowing unit tests without a running DAW.
- `tests/contract/test_reapy_contract.py`: Verifies signature compatibility against `reapy`.
- `tests/snapshots/tool_schemas.json`: Schema snapshots for all MCP tools.
- `tests/live/`: Live integration tests against a running REAPER instance (`tests/live/watchdog.py`, etc.).

### 3.5. Strengths & Limitations
- **Strengths:** Full live control of REAPER (tracks, sends, buses, MIDI, FX, automation, rendering, mastering); **post-FX** analysis via temporary renders; clean architecture with `ReaScriptAPI` Protocol, `_reaper_lock`, and `fake_reaper`.
- **Limitations:** Requires REAPER 7+ running with `python-reapy` Distant API enabled (which depends on embedding a compatible Python DLL inside REAPER and breaks easily with Windows Store stubs or isolated `uv` environments); rendering the full project per analysis call adds latency on large sessions; lacks offline `.ini` plugin discovery prior to `add_fx`.

---

## 4. Project 3 — `michaelbriggsaudio/mbriggs-reaper` (**ReaAssist** — Native In-DAW Assistant)

- **Local reference copy:** `refs/michaelbriggsaudio-mbriggs-reaper`
- **Analyzed commit:** `fba4202` (`Stamp payload_ref 07453997942983951ef26270b3edd37cb001bd88 for v1.6.5`)
- **Author:** Michael Briggs (`michaelbriggs.audio`)
- **Version:** `ReaAssist v1.6.5` (with `Helper-Engine v1.0.4`)
- **Distribution:** ReaPack (`index.xml`) or manual copy into REAPER's `Scripts/` directory
- **Nature:** **Not an external MCP server**; it is a **native script/extension running inside REAPER itself** (Lua + ReaImGui + compiled C/C++ helper binary) calling LLM HTTP APIs directly.

### 4.1. Tech Stack & Requirements
- **REAPER 7.0+** (API reference updated through REAPER 7.86)
- **ReaImGui** (native in-DAW GUI; also ships `ReaAssist_Screen_Reader_Mode.lua` with **OSARA** accessibility support)
- **Helper-Engine (`Helper-Engine/1.0.4/`):** Cross-platform compiled native extension (`reaper_mbriggs_helper-x64.dll`, `arm64.dll`, `.dylib`, `.so`) exposed via `MBH_*` functions, handling:
  - Inference protocols: `openai_responses`, `openrouter_responses`, `deepseek_responses`, `openai_chat_completions`, `openrouter_chat_completions`, `deepseek_chat_completions`, `anthropic_messages`, `google_generate_content`, `google_interactions`.
  - Local/custom OpenAI-compatible profiles (`Ollama`, `LM Studio`, `llama.cpp`, `vLLM`).
  - API key storage, `input_media` attachments, and OpenRouter catalog fetching.

### 4.2. Architecture & Modules (`ReaAssist/App/`)
- `ReaAssist.lua` / `ReaAssist_Screen_Reader_Mode.lua`: Main UI launchers (`Inter`, `JetBrainsMono`, `lucide` fonts, I18N in `I18N.lua`, UI in `UI.lua`).
- `Resources/Engine.lua` (~12,013 lines): Manages lifecycle, installation, and ABI contract (`core_abi: 2`) for `Helper-Engine`.
- `Resources/Context.lua` (~13,406 lines): On-demand REAPER session context providers and fast local status checks (e.g., SWS/ReaImGui/JS_ReaScriptAPI availability).
- `Resources/System_Prompt.md`: System prompt enforcing strict safety rules, parameter/action anti-hallucination constraints, and on-demand context loading via `<context_needed>bucket</context_needed>` tags:
  - `session`, `tracks`, `docs`, `docs:items`, `docs:envelopes`, `docs:take_fx`, `docs:routing`, `docs:tempo`, `docs_extended`, `recent_reaper_changes`, `midi`, `plugin_ref:Name`, `fx_params:Name@N`, `fx_list:Term`, `fx_inspect:Name`, `fx_chains`, `track_flags`, `theme`, `preferred_plugins:Type`, `resolve:Type`, `prompt_bundle:Name`.
- `Resources/Plugin_Pack.md` (~10,508 lines, 66 sections): Curated knowledge base of parameters, enums, unit conversions (dB/Hz/ms/%), and fallback chains (`third-party || stock`) for native plugins (`ReaEQ`, `ReaComp`, `ReaXcomp`, `ReaGate`, etc.) and third-party plugins (FabFilter Pro-Q 4, Pro-C 3, Pro-L 2, Soundtoys Decapitator/EchoBoy, etc.). Also bundles the `ReEQ` JSFX under `Resources/ReEQ/`.
- `Resources/CodeRuntime.lua` (~28,123 lines): Parser for *typed action contracts*, safety validators, and sandboxed executor for LLM-generated Lua/JSFX scripts:
  - **Strict sandbox:** Blocks `os`, `io`, `ffi`, `debug`, `coroutine`, `package`, `require`, `dofile`, `loadfile`, `loadstring`, `load`, `_G`, `getfenv`, `setfenv`, `rawget`, `rawset`. Permits only `reaper.*`, `gfx.*`, and safe Lua builtins.
  - Manages REAPER Undo blocks and automatic rollback of newly created resources on error.

### 4.3. Strengths & Limitations
- **Strengths:** Zero external Python runtime or `python-reapy` dependency; runs 100% natively inside REAPER; direct, low-latency access to the full `reaper.*` Lua API; token-efficient on-demand context buckets; extensive plugin mapping database (`Plugin_Pack.md`) and runtime code sandbox (`CodeRuntime.lua`).
- **Limitations:** Does not expose an MCP server to external AI clients (Claude Desktop/Code, Cursor, Antigravity); requires user-managed API keys; performs no external Python DSP spectral/LUFS audio analysis on rendered stems (`scipy`/`pyloudnorm`/`librosa`), focusing instead on session metadata, FX parameters, and ReaScript/JSFX automation.

---

## 5. Side-by-Side Comparison of the 3 Architectures

| Criterion | `dschuler36/reaper-mcp-server` | `bonfire-systems/reaper-mcp` (`mcp.so`) | `michaelbriggsaudio/mbriggs-reaper` (ReaAssist) |
|---|---|---|---|
| **Architecture Model** | Offline MCP Server (`.RPP` + disk audio) | Live MCP Server (`python-reapy`) | Native In-DAW Assistant (Lua + ReaImGui + C++ DLL) |
| **AI Client** | External (Claude, Cursor, Antigravity via MCP) | External (Claude, Cursor, Antigravity via MCP) | Internal (docked REAPER window with user API keys) |
| **REAPER Execution** | Read-only (does not mutate sessions) | Controls REAPER via Distant API socket | Executes Lua/JSFX natively via `reaper.*` API |
| **Audio Analysis** | **Pre-FX** (per disk item/slice, cached) | **Post-FX** (bounces project to temp WAV) | No dedicated spectral/LUFS DSP stem analyzer |
| **FX Awareness** | Discovers installed FX from `.ini` cache | Lists/edits track FX via `reapy` | `Plugin_Pack.md` (66 curated profiles) + live inspection |
| **Dependencies** | Python 3.10+, `uvx`, `numpy`, `scipy`, `pyloudnorm` | REAPER 7+, Python 3.10+, `python-reapy`, `librosa` | REAPER 7+, ReaImGui, `reaper_mbriggs_helper` binary |

> **How `reaper-gemini-mcp` Combines the Best of All Three:**
> `reaper-gemini-mcp` bridges a **zero-dependency embedded Lua 5.4 in-DAW daemon** (like ReaAssist, avoiding `python-reapy` and C++ builds) with an **external `uv`-managed `FastMCP` server and `scipy`/`numpy`/`pyloudnorm` DSP engine** (capable of both **pre-FX and post-FX 32-bit float stem analysis**, cross-track spectral unmasking, and exact native plugin calibration) **plus** the optional standalone **Rea Ai Plus** desktop studio chat app.
