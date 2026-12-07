# REAPER Gemini MCP Connector (`reaper-gemini-mcp`)

Conector **Model Context Protocol (MCP)** bidirecional e motor de **Engenharia Acústica DSP** para operar, automatizar e mixar projetos no **REAPER 7.86+** usando **100% ferramentas e plugins nativos do REAPER** (`ReaEQ`, `ReaComp`, `ReaGate`, `ReaLimit`, `ReaXcomp`, `ReaDelay`, `ReaVerbate` e JSFX de fábrica).

---

## Arquitetura

1. **Bridge Nativo no REAPER (`reaper_bridge/reaper_mcp_bridge.lua`):**
   - Roda dentro do próprio REAPER em **Lua 5.4 puro** (`reaper.defer()`), sem precisar de `python-reapy`, sem DLL Python no REAPER, sem LuaSocket e sem compilador C++.
   - Comunica-se com o servidor MCP via fila atômica de arquivos JSON em `%LOCALAPPDATA%\reaper-gemini-mcp\ipc` (~20–35 ms de latência, zero conflitos de porta/Firewall).
   - Todas as edições são encapsuladas em blocos únicos de **Undo** (`Ctrl+Z`), com leitura formatada de retorno (`TrackFX_GetFormattedParamValue`) e calibração exata em `Hz`, `dB`, `ms`, `ratio` e `Q`.

2. **Servidor MCP + Motor DSP (`src/reaper_gemini_mcp/`):**
   - Gerenciado via `uv` (`FastMCP`, transporte `stdio`).
   - Analisa cada faixa individualmente em **WAV 32-bit float** (pré-FX, pós-FX ou ambos simultaneamente):
     - **Nível e Loudness:** Peak dBFS, True Peak dBTP (4x oversampling), RMS ativo, LUFS Integrado e Short-Term, Fator de Crista e DC Offset.
     - **Piso de Ruído (`ReaGate`):** Separação silêncio/sinal em janelas de 50 ms com recomendação automática de Threshold, Hysteresis, Attack, Hold e Release.
     - **Dinâmica e Transientes (`ReaComp`):** Relação transiente/corpo (5 ms vs 50 ms), intervalo entre ataques e recomendação calibrada de compressão.
     - **Espectro e Ressonâncias Cirúrgicas (`ReaEQ`):** Balanço em 7 bandas, *low-mid tilt*, sibilância, corte sugerido de subgraves (HPF) e detector estreito de ressonâncias em malha logarítmica (`freq_hz`, proeminência em `dB` e `Q` estimado).
     - **Desmascaramento entre Faixas (`analyze_mix_masking`):** Matriz de colisão espectral em terços de oitava + suporte a *sidechain* automático nos canais `3/4` do `ReaComp`.

3. **Skill de Engenharia de Mixagem (`.agents/skills/reaper-mix-engineer/SKILL.md`):**
   - Orienta o Gemini a seguir a ordem correta de mixagem (Gain Staging → Fase → Gate → EQ Subtrativo → Compressão → Desmascaramento/Sidechain → Buses Auxiliares de Reverb/Delay → Verificação Pós-FX e Snapshots A/B).

---

## Como Instalar e Usar

### 1. Instalar o Bridge no REAPER e Registrar no Antigravity
Execute:
```powershell
git clone https://github.com/Gonnak02/reaper-gemini-mcp.git
cd reaper-gemini-mcp
uv sync
uv run python scripts/setup_reaper.py
```
O instalador automaticamente:
- Copia `reaper_mcp_bridge.lua` para `%APPDATA%\REAPER\Scripts\ReaperGeminiMCP\reaper_mcp_bridge.lua`
- Registra a ação **`Custom: Reaper Gemini MCP Bridge (Start/Stop)`** no `reaper-kb.ini` do REAPER
- Registra o servidor **`reaper-gemini`** em `~/.gemini/config/mcp_config.json` (preservando seus outros servidores MCP)
- Sincroniza a skill `reaper-mix-engineer` globalmente em `~/.gemini/config/skills/`

### 2. Ativar no REAPER 7.86
1. Abra o **REAPER**.
2. Pressione **`?`** para abrir a **Action List**.
3. Pesquise por **`Reaper Gemini MCP Bridge`** e clique em **Run** (o estado mudará para *ON*).
   *(Se o REAPER já estava aberto durante a instalação pela primeira vez, clique em `New Action > Load ReaScript...` e selecione `%APPDATA%\REAPER\Scripts\ReaperGeminiMCP\reaper_mcp_bridge.lua`).*
4. No **Antigravity**, recarregue os servidores MCP (**Additional Options `...` > MCP Servers**) e peça ao Gemini para criar faixas, analisar seu projeto ou mixar!

---

## As 28 Ferramentas MCP Disponíveis

- **Sessão e Snapshots (6):** `reaper_status`, `get_project_state`, `manage_project`, `transport_control`, `undo_redo`, `mix_snapshot`
- **Faixas, Buses e Roteamento (7):** `create_track`, `create_tracks_batch`, `set_track_mixer`, `delete_track`, `create_fx_return_bus`, `manage_track_send`, `import_audio_to_track`
- **Análise Acústica e Verificação (3):** `analyze_track`, `analyze_mix_masking`, `analyze_master`
- **Plugins Nativos Calibrados (10):** `list_native_fx_catalog`, `get_track_fx_chain`, `configure_reaeq`, `configure_reacomp`, `configure_reagate`, `configure_realimit`, `configure_readelay`, `configure_reaverbate`, `manage_fx`, `set_fx_params`
- **Renderização e Exportação (2):** `render_mix`, `render_stems`

---

## Executar os Testes Automatizados

```powershell
.\.venv\Scripts\pytest.exe -v
```
