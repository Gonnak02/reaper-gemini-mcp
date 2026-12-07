import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER_PY = ROOT / "src" / "reaper_gemini_mcp" / "server.py"
BRIDGE_LUA = ROOT / "reaper_bridge" / "reaper_mcp_bridge.lua"


def _extract_server_ipc_ops() -> set[str]:
    tree = ast.parse(SERVER_PY.read_text(encoding="utf-8"))
    ops: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "call"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            ops.add(node.args[0].value)
    return ops


def _strip_lua_strings_and_comments(src: str) -> str:
    """Lexically strip Lua comments and strings while checking balanced delimiters."""
    out: list[str] = []
    i = 0
    n = len(src)
    while i < n:
        # Long comment --[[ ... ]]
        if src.startswith("--[[", i):
            end = src.find("]]", i + 4)
            assert end != -1, "Unclosed Lua block comment"
            i = end + 2
            out.append(" ")
            continue
        # Line comment --
        if src.startswith("--", i):
            end = src.find("\n", i + 2)
            i = n if end == -1 else end
            continue
        # Long string [[ ... ]]
        if src.startswith("[[", i):
            end = src.find("]]", i + 2)
            assert end != -1, "Unclosed Lua multiline string"
            i = end + 2
            out.append(" '' ")
            continue
        # Quoted string
        if src[i] in ('"', "'"):
            q = src[i]
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == q:
                    i += 1
                    break
                assert src[i] != "\n", f"Unclosed single-line Lua string near offset {i}"
                i += 1
            out.append(" '' ")
            continue
        out.append(src[i])
        i += 1
    return "".join(out)


def test_lua_bridge_implements_every_server_ipc_op():
    assert BRIDGE_LUA.exists(), "reaper_mcp_bridge.lua is missing"
    lua_src = BRIDGE_LUA.read_text(encoding="utf-8")
    server_ops = _extract_server_ipc_ops()
    assert len(server_ops) >= 22

    lua_handlers = set(re.findall(r"function\s+HANDLERS\.([a-zA-Z0-9_]+)\s*\(", lua_src))
    lua_handlers |= set(re.findall(r'HANDLERS\["([a-zA-Z0-9_]+)"\]\s*=', lua_src))

    missing = server_ops - lua_handlers
    assert not missing, f"Missing Lua IPC handlers for server ops: {sorted(missing)}"


def test_lua_bridge_uses_required_reaper_7_86_apis_and_safety_guards():
    lua_src = BRIDGE_LUA.read_text(encoding="utf-8")
    required_symbols = [
        "TrackFX_SetEQBandEnabled",
        "TrackFX_SetEQParam",
        "TrackFX_FormatParamValueNormalized",
        "TrackFX_GetFormattedParamValue",
        "Undo_BeginBlock2",
        "Undo_EndBlock2",
        "PreventUIRefresh",
        "SetProjExtState",
        "GetProjExtState",
        "set_action_options",
        "atexit",
        "defer",
        "RENDER_SETTINGS",
        "RENDER_BOUNDSFLAG",
        "RENDER_ADDTOPROJ",
        "os.rename",
    ]
    for sym in required_symbols:
        assert sym in lua_src, f"Expected REAPER API / guard '{sym}' in reaper_mcp_bridge.lua"

    # Ascending vs descending check in bisection
    assert "v1 >= v0" in lua_src or "v1 > v0" in lua_src


def test_lua_bridge_block_and_bracket_balance():
    lua_src = BRIDGE_LUA.read_text(encoding="utf-8")
    clean = _strip_lua_strings_and_comments(lua_src)

    # Check paren/brace/bracket balance
    pairs = {"(": ")", "{": "}", "[": "]"}
    closing = {v: k for k, v in pairs.items()}
    stack: list[str] = []
    for ch in clean:
        if ch in pairs:
            stack.append(ch)
        elif ch in closing:
            assert stack and stack[-1] == closing[ch], f"Unbalanced delimiter '{ch}'"
            stack.pop()
    assert not stack, f"Unclosed delimiters remaining: {stack}"

    # Check Lua keyword block balance:
    # Note: in Lua, `while cond do` and `for ... do` end with a single `end` (the `do` belongs to `while`/`for`).
    # Standalone `do ... end`, `function ... end`, `if ... then ... end` each open 1 `end`; `repeat ... until` pairs separately.
    tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", clean)
    open_ends = 0
    open_repeats = 0
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("function", "if"):
            open_ends += 1
        elif tok in ("while", "for"):
            open_ends += 1
            # Advance past the header's matching `do` so we don't double-count it
            i += 1
            while i < len(tokens) and tokens[i] != "do":
                if tokens[i] == "function":
                    open_ends += 1
                i += 1
        elif tok == "do":
            open_ends += 1
        elif tok == "end":
            open_ends -= 1
            assert open_ends >= 0, "Extra 'end' encountered in Lua source"
        elif tok == "repeat":
            open_repeats += 1
        elif tok == "until":
            open_repeats -= 1
            assert open_repeats >= 0, "Extra 'until' encountered in Lua source"
        i += 1

    assert open_ends == 0, f"Unbalanced Lua blocks: open_ends={open_ends}"
    assert open_repeats == 0, f"Unbalanced Lua repeat/until: open_repeats={open_repeats}"


def test_lua_bridge_critical_fixes_reaeq_render_settings_reaverbate_snapshots_and_jsfx():
    lua_src = BRIDGE_LUA.read_text(encoding="utf-8")

    # 1. ReaEQ dynamic slot reassignment via BANDTYPE / BANDENABLED
    assert "TrackFX_GetNamedConfigParm" in lua_src
    assert "TrackFX_SetNamedConfigParm" in lua_src
    assert "BANDTYPE" in lua_src
    assert "BANDENABLED" in lua_src

    # 2. Stem rendering uses RENDER_SETTINGS 2 (stems only) and 8192 (pre-fader), never 3 (master+stems)
    assert "render_settings = 3" not in lua_src
    assert "is_master and 0 or 3" not in lua_src
    assert "8192" in lua_src
    assert "RENDER_NORMALIZE" in lua_src
    assert "RENDER_DITHER" in lua_src

    # 3. ReaVerbate stereo_width is not multiplied by 100.0
    assert "stereo_width) * 100" not in lua_src

    # 4. ReaComp RMS size uses params.rms_ms via bisect_display
    assert "params.rms_ms" in lua_src

    # 5. list_jsfx recursively scans InstallData/Effects and subdirectories
    assert "EnumerateSubdirectories" in lua_src
    assert "GetExePath" in lua_src

    # 6. mix_snapshot captures Master track and FX GUIDs
    assert "TrackFX_GetFXGUID" in lua_src

    # 7. manage_project guards unsaved dirty project before Main_openProject and passes flag 8 on SaveProjectEx
    assert "IsProjectDirty" in lua_src
    assert "Main_SaveProjectEx(0, params.path, 8)" in lua_src
