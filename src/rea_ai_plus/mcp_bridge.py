"""MCP Host adapter connecting Rea Ai Plus to the 28 REAPER tools & Lua bridge installer."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any

from reaper_gemini_mcp.ipc_client import IPCClient
from reaper_gemini_mcp.server import create_mcp_server


EMBEDDED_MIX_ENGINEER_PROMPT = """Você é o **Rea Ai Plus**, um assistente especialista em produção musical, automação de DAW e engenharia de mixagem acústica integrado diretamente ao **REAPER 7+** via Model Context Protocol (MCP).

Responda sempre no idioma do usuário (padrão: Português do Brasil) de forma clara, técnica e objetiva.

## Regras Fundamentais de Engenharia no REAPER

1. **Meça Antes de Ajustar EQ, Gate ou Compressão:**
   - Nunca chute frequências, thresholds ou ratios apenas pelo nome da faixa.
   - Sempre chame `reaper_status()` / `get_project_state()` primeiro para entender o projeto atual e, antes de inserir ou ajustar `ReaGate`, `ReaEQ` ou `ReaComp` em áudio real, rode `analyze_track(track=..., stage="pre_fx")`.
   - Se a faixa tiver `gate_status == "clean_digital_silence"` (piso de ruído `<= -75 dBFS`) ou for apenas MIDI, **não** insira `ReaGate`.

2. **100% Ferramentas Nativas do REAPER:**
   - Use exclusivamente os processadores nativos do REAPER: `ReaEQ`, `ReaComp`, `ReaGate`, `ReaLimit`, `ReaXcomp`, `ReaDelay`, `ReaVerbate`, `ReaPitch`, `ReaTune` e efeitos `JS:` de fábrica.

3. **Salve um Snapshot A/B Antes de Grandes Mudanças:**
   - Antes de realizar alterações de mixagem em múltiplas faixas, chame `mix_snapshot(action="save", name="Antes Mix Rea Ai Plus")` para permitir comparação A/B além do `Ctrl+Z` (`undo_redo`).

## Cadeia Padrão de Mixagem
1. **Gain Staging & Fase:** Verifique `true_peak_dbtp`, `dc_offset` e `phase_correlation`. Mantenha picos individuais confortáveis (`-12` a `-6 dBFS`).
2. **Limpeza de Ruído (`ReaGate`):** Apenas quando `gate_status == "gatable_noise_floor"`. Em vozes/instrumentos acústicos prefira `dry_floor_db=-18.0` para soar natural.
3. **EQ Subtrativo (`ReaEQ`):** HPF em `suggested_hpf_hz`, cortes cirúrgicos nas ressonâncias detectadas (`Q` entre `2.5` e `6.0`) e controle de lama em `250–400 Hz` antes da compressão.
4. **Controle Dinâmico (`ReaComp`):** Mantenha `auto_makeup=False` e compense manualmente com `wet_gain_db`. Fontes percussivas: attack mais lento (`18–30 ms`); vozes/sustentados: attack moderado (`8–15 ms`), knee suave (`6.0 dB`) e `hipass_hz=90.0` no detector.
5. **Desmascaramento & Sidechain (`analyze_mix_masking`):** Resolva colisões entre Bumbo e Baixo (`60–120 Hz`) com corte complementar no `ReaEQ` e/ou `sidechain_from_track` nos canais 3/4 do `ReaComp`.
6. **Ambiência via Buses Auxiliares (`create_fx_return_bus`):** Prefira buses de retorno (`reverb`, `delay`, `slapback`) em vez de reverb direto em cada canal.
7. **Verificação Pós-FX (`analyze_track(stage="both")` e `analyze_master()`):** Confirme que não houve clipping, verifique LUFS integrado, correlação de fase e aplique `configure_realimit` no Master quando solicitado.
"""

SCR_LINE = (
    'SCR 4 0 RS_reaper_gemini_mcp_bridge '
    '"Custom: Reaper Gemini MCP Bridge (Start/Stop)" '
    '"ReaperGeminiMCP/reaper_mcp_bridge.lua"'
)

AUTOSTART_BEGIN = "-- >>> REA_AI_PLUS_AUTOSTART_BEGIN"
AUTOSTART_END = "-- <<< REA_AI_PLUS_AUTOSTART_END"
AUTOSTART_SNIPPET = f"""{AUTOSTART_BEGIN}
if reaper and reaper.GetExtState("ReaAiPlus", "BridgeRunning") ~= "1" then
  reaper.SetExtState("ReaAiPlus", "BridgeRunning", "1", false)
  local _rea_bridge_path = reaper.GetResourcePath() .. "/Scripts/ReaperGeminiMCP/reaper_mcp_bridge.lua"
  local _f = io.open(_rea_bridge_path, "r")
  if _f then
    _f:close()
    pcall(dofile, _rea_bridge_path)
  end
end
{AUTOSTART_END}"""


def _bundle_root() -> Path:
    """Resolve repository or PyInstaller bundle root directory."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent.parent


def _default_reaper_resource_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "REAPER"
    return Path.home() / "AppData" / "Roaming" / "REAPER"


LANGUAGE_PROMPT_DIRECTIVES: dict[str, str] = {
    "pt-BR": "Responda ao usuário em Português do Brasil (pt-BR), salvo se o usuário pedir outro idioma.",
    "en-US": "Respond to the user in American English (en-US), unless the user explicitly asks for another language.",
    "es": "Responde al usuario en Español (es), salvo que el usuario solicite otro idioma.",
    "ru": "Отвечайте пользователю на русском языке (ru), если пользователь явно не попросит другой язык.",
    "ja": "ユーザーから他の言語の指定がない限り、日本語 (ja) で回答してください。",
    "ko": "사용자가 다른 언어를 요청하지 않는 한 한국어(ko)로 답변하세요.",
    "zh-CN": "除非用户明确要求其他语言，否则请使用简体中文 (zh-CN) 回答用户。",
    "de": "Antworten Sie dem Benutzer auf Deutsch (de), sofern der Benutzer nicht ausdrücklich eine andere Sprache wünscht.",
}


def load_system_prompt(custom_instructions: str = "", language: str = "pt-BR") -> str:
    """Build complete system prompt combining Rea Ai Plus identity, SKILL.md, language, and user notes."""
    prompt_parts = [EMBEDDED_MIX_ENGINEER_PROMPT.strip()]
    lang_directive = LANGUAGE_PROMPT_DIRECTIVES.get(language, LANGUAGE_PROMPT_DIRECTIVES["pt-BR"])
    prompt_parts.append(f"## Output Language Preference ({language})\n{lang_directive}")
    skill_path = _bundle_root() / ".agents" / "skills" / "reaper-mix-engineer" / "SKILL.md"
    if skill_path.exists():
        raw_skill = skill_path.read_text(encoding="utf-8", errors="ignore")
        # Strip YAML frontmatter if present
        if raw_skill.startswith("---"):
            parts = raw_skill.split("---", 2)
            if len(parts) == 3:
                raw_skill = parts[2]
        if raw_skill.strip():
            prompt_parts.append("## Referência Técnica Completa (Skill Workflow)\n" + raw_skill.strip())

    if custom_instructions.strip():
        prompt_parts.append("## Instruções Personalizadas do Usuário\n" + custom_instructions.strip())

    return "\n\n".join(prompt_parts)


def _clean_json_schema_node(node: Any, definitions: dict[str, Any]) -> Any:
    """Dereference $defs/$ref and normalize JSON Schema for broad 3rd-party LLM compatibility."""
    if not isinstance(node, dict):
        return node

    if "$ref" in node:
        ref = str(node["$ref"])
        prefix = "#/$defs/"
        if ref.startswith(prefix):
            def_name = ref[len(prefix) :]
            if def_name in definitions:
                resolved = copy.deepcopy(definitions[def_name])
                return _clean_json_schema_node(resolved, definitions)

    out: dict[str, Any] = {}
    for k, v in node.items():
        if k in ("$defs", "title"):
            continue
        if k == "anyOf" and isinstance(v, list):
            non_null = [item for item in v if not (isinstance(item, dict) and item.get("type") == "null")]
            if len(non_null) == 1 and isinstance(non_null[0], dict):
                merged = _clean_json_schema_node(non_null[0], definitions)
                for extra_k, extra_v in node.items():
                    if extra_k not in ("anyOf", "$defs", "title", "default"):
                        merged[extra_k] = _clean_json_schema_node(extra_v, definitions)
                return merged
            # Union like str | int -> prefer string (all REAPER tools accept track names or stringified indices,
            # and ReaMCPBridge also coerces numeric track strings if needed)
            types_in_union = [item.get("type") for item in non_null if isinstance(item, dict) and "type" in item]
            if set(types_in_union) == {"string", "integer"} or set(types_in_union) == {"string", "number"}:
                merged = {"type": "string"}
                desc = node.get("description", "")
                hint = "Aceita nome (texto) ou índice numérico (ex: '1' ou 'Vocal')."
                merged["description"] = f"{desc} {hint}".strip()
                return merged
            out["anyOf"] = [_clean_json_schema_node(item, definitions) for item in non_null or v]
            continue

        if k == "properties" and isinstance(v, dict):
            out["properties"] = {
                prop_k: _clean_json_schema_node(prop_v, definitions)
                for prop_k, prop_v in v.items()
            }
        elif k == "items" and isinstance(v, dict):
            out["items"] = _clean_json_schema_node(v, definitions)
        else:
            out[k] = v

    if out.get("default") is None and "default" in out:
        del out["default"]

    if "type" not in out and "properties" in out:
        out["type"] = "object"
    return out


def normalize_tool_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Produce a universally compatible JSON Schema object for OpenAI, Gemini, Anthropic & 3rd-party APIs."""
    defs = schema.get("$defs", {}) if isinstance(schema, dict) else {}
    cleaned = _clean_json_schema_node(copy.deepcopy(schema or {}), defs)
    if not isinstance(cleaned, dict):
        cleaned = {"type": "object", "properties": {}}
    cleaned.setdefault("type", "object")
    cleaned.setdefault("properties", {})
    return cleaned


_TRACK_ARG_TOOLS_CONVERT = {"track", "source_track", "dest_track", "sidechain_from_track"}


def _coerce_numeric_track_args(arguments: dict[str, Any]) -> dict[str, Any]:
    """Convert pure integer strings like '1' to int 1 for track parameters while keeping names untouched."""
    coerced = dict(arguments)
    for key in _TRACK_ARG_TOOLS_CONVERT:
        val = coerced.get(key)
        if isinstance(val, str) and val.strip().isdigit():
            coerced[key] = int(val.strip())
    for list_key in ("tracks", "source_tracks"):
        val = coerced.get(list_key)
        if isinstance(val, list):
            coerced[list_key] = [
                int(item.strip()) if isinstance(item, str) and item.strip().isdigit() else item
                for item in val
            ]
    return coerced


class ReaMCPHost:
    """In-process MCP Host bridging Rea Ai Plus chat models with the 28 REAPER tools."""

    def __init__(self, ipc_client: IPCClient | None = None) -> None:
        self.ipc_client = ipc_client if ipc_client is not None else IPCClient()
        self.mcp = create_mcp_server(self.ipc_client)
        self._cached_tools: list[dict[str, Any]] | None = None

    async def list_tools(self) -> list[dict[str, Any]]:
        """Return normalized tool definitions from the REAPER FastMCP server."""
        if self._cached_tools is not None:
            return self._cached_tools
        raw_tools = await self.mcp.list_tools()
        tools: list[dict[str, Any]] = []
        for t in raw_tools:
            tools.append(
                {
                    "name": t.name,
                    "description": (t.description or "").strip(),
                    "parameters": normalize_tool_schema(t.inputSchema or {}),
                }
            )
        self._cached_tools = tools
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a REAPER MCP tool and parse its structured JSON output."""
        safe_args = _coerce_numeric_track_args(arguments or {})
        try:
            res = await self.mcp.call_tool(name, safe_args)
            blocks = res[0] if isinstance(res, tuple) else res
            if blocks and hasattr(blocks[0], "text"):
                return json.loads(blocks[0].text)
            return {"ok": True, "result": str(res)}
        except Exception as exc:
            return {
                "ok": False,
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    async def get_reaper_live_summary(self) -> dict[str, Any]:
        """Fast non-blocking check of REAPER bridge heartbeat and basic project overview."""
        status = await self.call_tool("reaper_status", {})
        if not status.get("connected"):
            return {
                "connected": False,
                "bridge_installed": self.is_lua_bridge_installed(),
                "autostart_enabled": self.is_autostart_enabled(),
                "message": status.get("message", "REAPER ou reaper_mcp_bridge.lua não detectado."),
            }
        hb = status.get("heartbeat") or {}
        return {
            "connected": True,
            "bridge_installed": True,
            "autostart_enabled": self.is_autostart_enabled(),
            "reaper_version": hb.get("reaper_version", "7.x"),
            "project_name": hb.get("project_name") or "Projeto sem título",
            "track_count": hb.get("track_count", 0),
            "tempo_bpm": hb.get("tempo_bpm"),
            "play_state": hb.get("play_state", 0),
            "heartbeat": hb,
        }

    def is_lua_bridge_installed(self, reaper_dir: Path | None = None) -> bool:
        rdir = reaper_dir or _default_reaper_resource_dir()
        return (rdir / "Scripts" / "ReaperGeminiMCP" / "reaper_mcp_bridge.lua").exists()

    def is_autostart_enabled(self, reaper_dir: Path | None = None) -> bool:
        rdir = reaper_dir or _default_reaper_resource_dir()
        startup_lua = rdir / "Scripts" / "__startup.lua"
        if not startup_lua.exists():
            return False
        content = startup_lua.read_text(encoding="utf-8", errors="ignore")
        return AUTOSTART_BEGIN in content

    def install_lua_bridge_to_reaper(
        self,
        reaper_dir: Path | str | None = None,
        enable_autostart: bool = True,
    ) -> dict[str, Any]:
        """One-click installer copying reaper_mcp_bridge.lua and optionally configuring __startup.lua."""
        source_lua = _bundle_root() / "reaper_bridge" / "reaper_mcp_bridge.lua"
        if not source_lua.exists():
            raise FileNotFoundError(f"Script Lua não encontrado no pacote: {source_lua}")

        rdir = Path(reaper_dir) if reaper_dir is not None else _default_reaper_resource_dir()
        scripts_root = rdir / "Scripts"
        dest_dir = scripts_root / "ReaperGeminiMCP"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_lua = dest_dir / "reaper_mcp_bridge.lua"
        shutil.copy2(source_lua, dest_lua)

        kb_ini = rdir / "reaper-kb.ini"
        existing_lines: list[str] = []
        if kb_ini.exists():
            existing_lines = kb_ini.read_text(encoding="utf-8", errors="ignore").splitlines()

        already_present = any("reaper_mcp_bridge.lua" in ln for ln in existing_lines)
        if not already_present:
            existing_lines.append(SCR_LINE)
            kb_ini.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")

        startup_lua = scripts_root / "__startup.lua"
        existing_startup = (
            startup_lua.read_text(encoding="utf-8", errors="ignore")
            if startup_lua.exists()
            else ""
        )
        # Strip any older block cleanly before re-applying or removing
        if AUTOSTART_BEGIN in existing_startup and AUTOSTART_END in existing_startup:
            before, rest = existing_startup.split(AUTOSTART_BEGIN, 1)
            _, after = rest.split(AUTOSTART_END, 1)
            existing_startup = (before.rstrip() + "\n" + after.lstrip()).strip()

        if enable_autostart:
            updated_startup = (
                (existing_startup.rstrip() + "\n\n" + AUTOSTART_SNIPPET + "\n")
                if existing_startup.strip()
                else (AUTOSTART_SNIPPET + "\n")
            )
            startup_lua.write_text(updated_startup, encoding="utf-8")
        elif startup_lua.exists():
            startup_lua.write_text(
                (existing_startup + "\n") if existing_startup.strip() else "",
                encoding="utf-8",
            )

        return {
            "ok": True,
            "installed_script": str(dest_lua),
            "reaper_kb_ini": str(kb_ini),
            "startup_lua": str(startup_lua),
            "autostart_enabled": bool(enable_autostart),
            "action_added": not already_present,
            "instructions": (
                "Auto-inicialização ativada em __startup.lua! O Bridge iniciará sozinho sempre que o REAPER abrir "
                "(se o REAPER já estiver aberto agora, rode 'Reaper Gemini MCP Bridge' uma única vez na Action List '?')."
                if enable_autostart
                else "No REAPER, pressione '?' para abrir a Action List, procure por 'Reaper Gemini MCP Bridge' e clique em Run."
            ),
        }
