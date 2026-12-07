# Official REAPER Documentation Summary — ReaScript, Lua 5.4, EEL2 & REAPER C/C++ SDK

Consolidated engineering reference compiled from the official REAPER and Lua documentation downloaded under `refs/docs/` and the `justinfrankel/reaper-sdk` repository cloned under `refs/reaper-sdk/`.

---

## 1. Index of Reference Sources

| Upstream Source | Local Reference Path | Contents |
|---|---|---|
| `https://www.reaper.fm/sdk/reascript/reascript.php` | `refs/docs/reascript.html` | Official ReaScript guide (EEL2, Lua 5.4, Python, execution lifecycle, `defer`, `atexit`, Undo, ExtState, action bindings). |
| `https://www.reaper.fm/sdk/reascript/reascripthelp.html` (+ `#lua_list`) | `refs/docs/reascripthelp.html` (~965 KB, 7,530 lines) | Complete ReaScript API reference: EEL2/Lua/Python calling conventions, built-ins (`#eel_list`, `#lua_list`, `#python_list`), and full function reference (`#function_list`). |
| `https://www.lua.org/manual/5.4/` | `refs/docs/lua_5_4_manual.html` | Official **Lua 5.4** Reference Manual index and language specification (embedded natively in REAPER 7+). |
| `https://www.cockos.com/EEL2/` | `refs/docs/eel2.html` | Official **EEL2** language specification (used in JSFX, Video Processor, ReaScript, and OSCII-bot). |
| `https://github.com/justinfrankel/reaper-sdk.git` | `refs/reaper-sdk/` | Official REAPER C/C++ Extension Mini-SDK (`sdk/` headers, examples, and reference plugins `reaper_csurf` / `reaper_mp3`). |

---

## 2. ReaScript (`reascript.php` & `reascripthelp.html`)

### 2.1. Languages Supported Inside REAPER
1. **Lua (v5.4 in REAPER 7+; v5.3 in REAPER 6.x):**
   - Embedded natively inside REAPER with zero external runtime dependencies.
   - Supports UI/graphics (`gfx.*`), mouse input, docking, context menus, and background loops.
   - Invokes REAPER APIs via `reaper.functionname()`.
   - Functions that populate C pointer out-parameters return **multiple values** in Lua (e.g., `ok, vol, pan = reaper.GetTrackUIVolPan(tr, 0, 0)`). Ignored/dummy arguments accept default placeholders (`""`, `0`).
   - Supports standard Lua modules via `require`.
2. **EEL2:**
   - Cockos in-house language (open-source inside WDL) with C/JS-like syntax and very high runtime execution speed.
   - Embedded natively; also powers **JSFX** audio processors and **Video Processors**.
   - Within ReaScript, extends core EEL2 with file I/O (`fopen`, `fgetc`, `fgets`) and TCP networking (`tcp_connect`, `tcp_set_block`).
3. **Python (2.7–3.x):**
   - Requires an externally installed Python dynamic library matching REAPER's 32/64-bit architecture, enabled manually in `Preferences > Plug-Ins > ReaScript`.
   - Invokes APIs via `RPR_functionname()` (`reaper_python` module); functions with output parameters return lists/tuples.
   - Higher call overhead and **no native `gfx.*` UI support** or `get_action_context()`.

### 2.2. ReaScript/Lua Exclusive Built-Ins (`#lua_list`)
- **Lifecycle & Actions:** `defer(func)`, `runloop(func)`, `atexit(func)`, `get_action_context()`, `set_action_options(flag)` (REAPER 7.0+, controls script re-launch behavior and Action List toggle ON/OFF state).
- **Shared Memory & DSP Arrays:** `gmem_attach(name)`, `gmem_read(index)`, `gmem_write(index, value)`, `new_array(size)` and `{reaper.array}` methods: `convolve`, `copy`, `fft`, `fft_real`, `ifft`, `ifft_real`, `multiply`, `resize`, `clear`, `get_alloc`, `table`.
- **Graphics & Windowing (`gfx.*`):** `gfx.init`, `gfx.quit`, `gfx.dock`, `gfx.update`, `gfx.set`, `gfx.getchar`, `gfx.getdropfile`, `gfx.showmenu`, `gfx.setcursor`, `gfx.setfont`, `gfx.getfont`, `gfx.measurestr`, `gfx.measurechar`, `gfx.drawstr`, `gfx.drawchar`, `gfx.drawnumber`, `gfx.printf`, `gfx.line`, `gfx.lineto`, `gfx.rect`, `gfx.rectto`, `gfx.roundrect`, `gfx.gradrect`, `gfx.muladdrect`, `gfx.circle`, `gfx.arc`, `gfx.triangle`, `gfx.setpixel`, `gfx.getpixel`, `gfx.loadimg`, `gfx.setimgdim`, `gfx.getimgdim`, `gfx.blit`, `gfx.blitext`, `gfx.deltablit`, `gfx.transformblit`, `gfx.blurto`, `gfx.clienttoscreen`, `gfx.screentoclient`, plus `gfx` state variables (`gfx.w`, `gfx.h`, `gfx.mouse_x`, `gfx.mouse_y`, `gfx.mouse_cap`, etc.).

### 2.3. Essential Production Patterns
- **Background Daemons (`defer` / `atexit`):** Execute ~30 times per second on REAPER's main UI timer without blocking audio or UI responsiveness, and do not create spurious Undo points on idle ticks.
- **State Persistence:**
  - Global / cross-session: `SetExtState(section, key, val, persist)` / `GetExtState(section, key)`.
  - Per-project (saved inside `.RPP`): `SetProjExtState` / `GetProjExtState`.
- **Balanced Undo Blocks:** Always pair `Undo_BeginBlock2(0)` and `Undo_EndBlock2(0, desc, flags)` on the active project (never switch project tabs mid-block). Common flags: `1` (track configs), `2` (track FX), `4` (track items), `8` (project states), `16` (freeze states), `-1` (all), `0` (when only invoking actions via `Main_OnCommand`).
- **Native Action Dispatch:** `Main_OnCommand(actionID, 0)` triggers any built-in or custom command from REAPER's Action List.

---

## 3. Embedded Lua 5.4 (`lua.org/manual/5.4/`)

Key Lua 5.4 features relevant to REAPER scripting:
- **Types & Values (§2.1):** `nil`, `boolean`, `number` (64-bit signed integers and 64-bit IEEE-754 floats), `string`, `function`, `userdata` (opaque REAPER pointers such as `MediaTrack*`, `MediaItem*`, `ReaProject*` — always validate against `nil` and `ValidatePtr2` before dereferencing), `thread` (coroutines), and `table`.
- **Core Mechanisms (§2.2–2.6):** Lexical environments (`_ENV`), protected error handling (`pcall`, `xpcall`, `error`), metatables/metamethods, incremental and generational Garbage Collection (new in 5.4), and coroutines.
- **Language Features (§3.x):** Lexical `local` scoping, variable attributes (`<const>`, `<close>` to-be-closed deterministic cleanup introduced in 5.4), native bitwise operators (`&`, `|`, `~`, `<<`, `>>`), floor integer division (`//`), and multiple assignment/return values.
- **Standard Libraries (§6.x):** `basic`, `coroutine`, `package` (`require`), `string`, `utf8`, `table`, `math`, `io`, `os`, `debug`. *(Note: Standard REAPER Lua exposes `io` and `os` natively—including atomic `os.rename`—whereas third-party LLM code sandboxes like ReaAssist intentionally restrict them).*

---

## 4. EEL2 (`cockos.com/EEL2/`)

Core characteristics of Cockos **EEL2**:
- **Variables:** Implicitly declared; global by default; **every variable is a 64-bit double-precision float**; identifiers are **case-insensitive** (`a` and `A` refer to the same variable, up to 127 characters). Built-in constants: `$pi`, `$phi`, `$e`.
- **Memory Model:**
  - Per-instance virtual local array of ~8 million words indexed via `x[y]` (upper bound queryable via `__memtop()`).
  - Cross-instance shared global memory `gmem[y]` (at least 1 million words) and shared global variables prefixed with `_global.`.
- **Syntax & Operator Quirks:**
  - C-style ternary branching: `cond ? expr_true : expr_false` (compound blocks grouped in parentheses and separated by `;`).
  - Approximate vs. exact equality: `==` / `!=` compare within epsilon `0.00001`; `===` / `!==` perform exact float comparison.
  - Precedence rules: bitwise `|`, `&`, `~` share equal precedence (evaluated left-to-right); logical `||` and `&&` likewise share equal precedence.
  - Literals: hex `$x90` / `0x90`, ASCII character `'c'` / `$'c'`, bitmasks `$~8` (`= 255`).
- **User Functions:** Support private local namespaces and dot-prefixed (`.`) pseudo-object fields, with **no recursion support**.

---

## 5. REAPER C/C++ Extension SDK (`justinfrankel/reaper-sdk`)

### 5.1. Repository Layout (`refs/reaper-sdk/`)
- **`sdk/` (Official C/C++ Headers):**
  - `reaper_plugin.h` (1,574 lines): Defines `REAPER_PLUGIN_ENTRYPOINT` (`ReaperPluginEntry`), `reaper_plugin_info_t` (`GetFunc`, `Register`, `caller_version`, `hwnd_main`), pure virtual C++ interfaces (`PCM_source`, `PCM_sink`, `IReaperControlSurface`, `project_config_extension_t`, etc.), and core sample types (`ReaSample` = `double` by default).
  - `reaper_plugin_functions.h` (10,696 lines, generated from **REAPER v7.86**): Declares the complete C/C++ REAPER API dynamically resolved via `REAPERAPI_LoadAPI(rec->GetFunc)`. Supports `#define REAPERAPI_MINIMAL` + `#define REAPERAPI_WANT_<func>` for selective symbol loading.
  - `reaper_plugin_fx_embed.h`: `REAPER_FXEMBED_*` protocol for embedding custom plugin UIs inside the TCP/MCP mixer panels (VST2 `hasCockosEmbeddedUI`, VST3 `IReaperUIEmbedInterface`, CLAP `cockos.reaper_embedui`).
  - `reaper_vst3_interfaces.h`, `video_frame.h`, `video_processor.h`, `localize-import.h`.
  - `example_m3u/` and `example_raw/`: Reference importer and `PCM_source`/`PCM_sink` implementations.
- **`reaper-plugins/`:** Reference source code for stock native REAPER extensions:
  - `reaper_csurf/`: Control surfaces (MCU, HUI, OSC, Web interface `csurf_www.cpp`, FaderPort, Console 1, etc.).
  - `reaper_mp3/`: MP3 decoder/encoder extension.
- **Build Dependency:** Requires Cockos **WDL** (`github.com/justinfrankel/WDL.git`) to compile most targets (Windows requires an **MSVC**-compatible C++ ABI; macOS and Linux use `WDL/swell` for Win32 API compatibility).

---

## 6. Architectural Synthesis: The 3 Integration Layers

When building AI and automation tooling for REAPER, three integration layers are available:
1. **ReaScript Layer (Lua 5.4 / EEL2):** Runs inside REAPER with zero compilation and immediate access to `reaper.*`, `gfx.*` / `ReaImGui`, and `gmem_*` (ideal for a zero-dependency in-DAW daemon such as `reaper_mcp_bridge.lua`).
2. **C/C++ Extension Plugin Layer (`reaper_plugin.h`):** Native `.dll` / `.dylib` / `.so` loaded at REAPER startup (`ReaperPluginEntry`), offering background OS threads, raw sockets, control surfaces (`IReaperControlSurface`), and direct C++ access to `reaper_plugin_functions.h`, at the cost of platform-specific C++ toolchains and binary distribution.
3. **External Python / MCP Server Layer (`FastMCP` over `stdio`):** Connects external AI agents (Antigravity, Claude Desktop, Cursor) and heavy scientific Python DSP libraries (`numpy`, `scipy`, `soundfile`, `pyloudnorm`) to REAPER via local IPC with the Lua bridge.
