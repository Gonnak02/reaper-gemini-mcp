# Análise Técnica dos Projetos REAPER MCP

Documento de referência consolidado a partir da inspeção direta dos repositórios clonados em `refs/` e da página do diretório MCP.so.

---

## 1. Visão Geral e Relação entre os 3 Links

| Link analisado | Identificação | Relação |
|---|---|---|
| `https://github.com/dschuler36/reaper-mcp-server.git` | **dschuler36 / reaper-mcp-server** (`v0.1.0`) | Projeto independente, **somente leitura (offline)**, focado em parsing de `.RPP`, descoberta de plugins instalados e análise de áudio pré-FX. |
| `https://github.com/bonfire-systems/reaper-mcp.git` | **bonfire-systems / reaper-mcp** (`v0.4.0`, pacote `reaper-mcp-server`) | Projeto independente, **leitura e escrita (live)**, que controla o REAPER em execução via `python-reapy`. |
| `https://mcp.so/servers/reaper-mcp` | Listagem no diretório **MCP.so** ("REAPER MCP Server", autor `itsuzef`) | Página de catálogo referente ao mesmo projeto de `bonfire-systems/reaper-mcp` (antigo `itsuzef/reaper-mcp.git`, mesmo commit `e3dff9fd8e215d86462e6dd1599055a0dcd7921a`, tag `v0.4.0`). |

> **Conclusão inicial:** Os 3 links representam **2 arquiteturas distintas e complementares** de integração entre agentes de IA (via MCP) e o REAPER DAW.

---

## 2. Projeto 1 — `dschuler36/reaper-mcp-server` (Abordagem Offline / Somente Leitura)

- **Repositório local:** `refs/dschuler36-reaper-mcp-server`
- **Commit analisado:** `9f24f10` (`fix: match .rpp project extension case-insensitively (#14)`)
- **Autor:** `dschuler36`
- **Versão:** `0.1.0`
- **Licença:** Ver arquivo `LICENSE` no repositório
- **Linguagem / Runtime:** Python `>=3.10`, build via `hatchling`, gerenciado com `uv` / `uvx`

### 2.1. Stack e Dependências (`pyproject.toml`)
- `mcp>=1.2.0,<2` (`mcp.server.fastmcp.FastMCP`)
- `soundfile>=0.12.1`
- `numpy>=1.24.0`
- `scipy>=1.10.0`
- `pyloudnorm>=0.1.1`
- Dev: `pytest>=8.3.4`
- Script CLI: `reaper-mcp-server = "reaper_mcp_server.server:main"` (transporte `stdio`, flag `--reaper-projects-dir`).

### 2.2. Arquitetura e Módulos (`src/reaper_mcp_server/`)
- `server.py`: Registra as 4 ferramentas MCP no `FastMCP` e aplica pipeline de saída `_serialize()` (`truncate_encoded_params` → `remove_empty_strings` → `sanitize_floats` → `json.dumps`).
- `rpp_finder.py`: Busca arquivos `.rpp` (case-insensitive) dentro de `--reaper-projects-dir`.
- `rpp_chunks.py` + `rpp_parser.py`: Tokeniza a estrutura hierárquica de chunks do arquivo `.RPP` (`REAPER_PROJECT` → `TEMPO`, `TEMPOENVEX`, `TRACK`, `FXCHAIN`, `ITEM`, `TAKE`, `AUXRECV`, etc.), evitando que campos de `ITEM` (como `NAME` e `VOLPAN`) sobrescrevam campos da `TRACK`.
- `reaper_dataclasses.py`: Define os dataclasses tipados: `Project`, `Track`, `TrackReceive`, `AudioItem`, `Take`, `FX`, `AudioAnalysisResult`, `LevelAnalysis`, `FrequencyAnalysis`, `StereoAnalysis`, `DynamicsAnalysis`.
- `fx_finder.py`: Lê os arquivos de cache de plugins do REAPER no sistema (`~/Library/Application Support/REAPER` no macOS, `~/.config/REAPER` no Linux, `%APPDATA%/REAPER` no Windows), parseando:
  - `reaper-vstplugins_arm64.ini`, `reaper-vstplugins64.ini`, `reaper-vstplugins.ini` (VST2 e VST3)
  - AU (macOS), JS (JSFX) e CLAP.
- `audio_analyzer.py`: Analisa os arquivos de áudio em disco (somente leitura, estágio **`pre-fx`**).
- `utils.py`: Sanitização de floats, truncamento de blobs codificados (`encoded_param`), remoção de strings vazias e validação de segurança de caminho (`resolve_project_path` garante que o `.RPP` esteja dentro de `--reaper-projects-dir`).

### 2.3. Ferramentas MCP Expostas (4 tools)
1. **`find_reaper_projects()`**
   - Lista todos os projetos `.rpp` encontrados no diretório configurado em `--reaper-projects-dir`.
2. **`parse_reaper_project(project_path)`**
   - Retorna o projeto estruturado em JSON: `tempo`, `time_signature`, `has_tempo_changes`, `total_length`, `tracks` (`track_number`, `guid`, `is_folder`, `folder_depth`, `main_send`, `receives` com índice e nome da track de origem, `num_channels`, `midi_hardware_out`, `volume`, `pan`, `mute`, `solo`, `fx_chain`, `items` e `takes`).
3. **`list_installed_fx(plugin_type=None, search_query=None)`**
   - Lista plugins instalados (VST2, VST3, AU, JS, CLAP) a partir do cache do REAPER, com nome, tipo, caminho e fabricante.
4. **`analyze_audio_files(project_path, track_filter=None, whole_file=False)`**
   - Analisa os arquivos de áudio referenciados pelos itens do projeto (com cache por `(audio_filepath, start, length)` para não recalcular itens repetidos; itens MIDI são listados em `skipped`).
   - Por padrão mede exatamente o trecho tocado pelo item (`start_offset` e `length * playrate`).
   - **Métricas calculadas:**
     - **Nível:** `peak_db`, `rms_db`, `clipping_detected`, `clipped_samples_count`, `dc_offset`.
     - **Frequência:** `spectral_centroid_hz`, energia relativa por banda (`low` 20–200 Hz, `mid` 200–2000 Hz, `high` 2000–20000 Hz), `mud_ratio` (200–500 Hz) e `low_mid_tilt_db` (200–500 Hz vs 500–2000 Hz).
     - **Estéreo:** `is_stereo`, `stereo_width`, `phase_coherence`, `mono_compatible`.
     - **Dinâmica / Loudness:** `lufs_integrated` (via `pyloudnorm`; retorna `null` se região `< 400 ms`), `true_peak_db`, `crest_factor_db`.
   - **Alertas automáticos configurados:** Peak `> -0.3 dBFS`, clipping digital, `low_mid_tilt_db > 10 dB` (médios-graves "boxy"), `dc_offset > 0.001`, `phase_coherence < 0.5`, `LUFS > -8`, `crest_factor < 6 dB`. Regiões `< 50 ms` (`MIN_RELIABLE_SECONDS`) suprimem alertas.
   - **Segurança:** Valida extensão contra `AUDIO_EXTENSIONS` suportadas pelo `libsndfile` para evitar leitura arbitrária de arquivos não-áudio.

### 2.4. Pontos Fortes e Limitações
- **Pontos fortes:** Não precisa do REAPER aberto; zero risco de alterar ou corromper o projeto; leitura muito detalhada de roteamento/estrutura `.RPP`; análise de áudio pré-FX bem calibrada com cache e proteção de path/extensão; excelente suíte de testes unitários e de regressão (`tests/`).
- **Limitações:** Não cria tracks, não edita MIDI, não ajusta faders/FX, não renderiza e não analisa o áudio pós-FX.

---

## 3. Projeto 2 — `bonfire-systems/reaper-mcp` e Listagem `mcp.so/servers/reaper-mcp` (Abordagem Live / Bidirecional)

- **Repositório local:** `refs/bonfire-systems-reaper-mcp`
- **Commit analisado:** `e3dff9f` (`Bump version to 0.4.0`)
- **Autor:** Youssef Hemimy (`itsuzef`)
- **Versão:** `0.4.0` (pacote PyPI: `reaper-mcp-server`)
- **Licença:** MIT
- **Listagem MCP.so (`https://mcp.so/servers/reaper-mcp`):**
  - Publicada em `2025-05-01`, atualizada em `2026-10-16`
  - Nome: `REAPER MCP Server` | Autor: `itsuzef` | Transporte: `stdio` | Autenticação: nenhuma | Instalação documentada: `pip install reaper-mcp-server` ou clone + `pip install -e .`
  - Pré-requisito documentado na página: REAPER 7+ aberto com Distant API habilitada via `scripts/enable_reapy.py` (`reapy.config.enable_dist_api()`).

### 3.1. Stack e Dependências (`pyproject.toml`)
- `mcp>=2.0.0,<3` (`mcp.server.MCPServer`)
- `python-reapy>=0.10.0` (comunicação socket com o REAPER via Distant API)
- `numpy>=1.24.0`
- `librosa>=0.10.0`
- `pyloudnorm>=0.1.1`
- `soundfile>=0.12.0`
- Dev: `pytest>=7.0`, `ruff>=0.1.0`
- Script CLI: `reaper-mcp-server = "reaper_mcp.__main__:main"` (suporta `--debug`).
- Também inclui `smithery.yaml` para execução via Smithery.

### 3.2. Arquitetura e Módulos (`src/reaper_mcp/`)
- `server.py`: Instancia `MCPServer("reaper-mcp")` (MCP v2) e registra automaticamente a lista `TOOLS` de 11 módulos.
  - **Concorrência / Thread-safety:** Como o `python-reapy` usa uma única conexão socket global (`reapy.tools.network.Client`) sem lock interno e o MCP v2 executa tools síncronas em worker threads (`anyio.to_thread.run_sync`), `server.py` envolve todas as tools no decorator `_serialized`, usando `_reaper_lock = threading.Lock()` e convertendo exceções em `{"success": False, "error": str(e)}`.
- `reaper.py`: Único módulo que importa `reapy` e expõe `RPR` (tipado via `ReaScriptAPI(Protocol)`) e `get_project()`, facilitando mocks e testes isolados.
- `units.py`: Conversões de unidades (dB, pan, tempo, etc.).
- Módulos de ferramentas (11 módulos):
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

### 3.3. Ferramentas MCP Expostas (~61 tools)
- **Project Management (9):** `create_project`, `load_project`, `save_project`, `get_project_info`, `set_tempo`, `set_time_signature`, `set_cursor_position`, `play_project`, `stop_transport` (e helpers internos como `markers_and_regions`).
- **Tracks (10):** `create_track`, `delete_track`, `rename_track`, `list_tracks`, `get_track_info`, `set_track_color`, `create_bus`, `create_send`, `remove_send`, `list_sends`.
- **Track Templates (2):** `list_track_templates`, `insert_track_template` (insere `.RTrackTemplate` da pasta `TrackTemplates` do REAPER preservando FX, roteamento, pastas e itens).
- **MIDI (4):** `create_midi_item`, `add_midi_note`, `create_chord_progression`, `create_drum_pattern`.
- **FX & Instruments (10):** `add_fx`, `remove_fx`, `bypass_fx`, `list_track_fx`, `get_fx_parameters`, `set_fx_parameter`, `load_fx_preset`, `add_master_fx`, `list_master_fx`, `set_master_fx_parameter`.
- **Audio (5):** `import_audio_file`, `edit_audio_item`, `start_recording`, `adjust_pitch`, `adjust_playback_rate`.
- **Mixing (8):** `set_track_volume`, `set_track_pan`, `set_track_mute`, `set_track_solo`, `set_send_volume`, `set_master_volume`, `add_volume_automation`, `add_pan_automation`.
- **Rendering (4):** `render_project`, `render_stems`, `render_time_selection`, `render_regions` (`region_render.py` usa `RENDER_BOUNDSFLAG` 3/5 e verifica conflitos/duplicatas antes de renderizar).
- **Mastering (3):** `apply_mastering_chain`, `apply_limiter`, `normalize_project`.
- **Analysis (6):** `analyze_loudness`, `analyze_dynamics`, `analyze_frequency_spectrum`, `analyze_stereo_field`, `analyze_transients`, `detect_clipping`.
  - Diferença crucial: aqui a análise **renderiza o projeto para um arquivo temporário (`render_to_temp_file`)** e mede o áudio **pós-FX / pós-mix** (7 bandas de frequência via `librosa.stft`, clipping, LUFS, dinâmica, estéreo, transientes).

### 3.4. Estrutura de Testes
- `tests/fake_reaper/`: Simulador em memória da API do REAPER (`api.py`, `objects.py`, `project.py`, `render.py`, `signatures.py`) permitindo rodar testes unitários sem REAPER aberto.
- `tests/contract/test_reapy_contract.py`: Verifica compatibilidade de assinaturas com o `reapy`.
- `tests/snapshots/tool_schemas.json`: Snapshot dos schemas de todas as tools MCP.
- `tests/live/`: Testes de integração contra uma instância real do REAPER (`tests/live/watchdog.py`, etc.).

### 3.5. Pontos Fortes e Limitações
- **Pontos fortes:** Controle completo do REAPER ao vivo (tracks, sends, buses, MIDI, FX, automação, renderização, masterização); análise **pós-FX** via renderização temporária; arquitetura limpa com `ReaScriptAPI` Protocol, `_reaper_lock`, e `fake_reaper` para testes sem DAW.
- **Limitações:** Exige REAPER 7+ aberto e `python-reapy` com Distant API ativada (que depende da configuração do Python dentro do REAPER e pode ser sensível a versão do Python/OS); renderizar o projeto a cada chamada de análise adiciona latência em projetos grandes; ausência de descoberta de plugins instalados via `.ini` antes de tentar `add_fx` (recurso que o projeto 1 possui).

---

## 4. Projeto 3 — `michaelbriggsaudio/mbriggs-reaper` (**ReaAssist** — Assistente Nativo In-DAW)

- **Repositório local:** `refs/michaelbriggsaudio-mbriggs-reaper`
- **Commit analisado:** `fba4202` (`Stamp payload_ref 07453997942983951ef26270b3edd37cb001bd88 for v1.6.5`)
- **Autor:** Michael Briggs (`michaelbriggs.audio`)
- **Versão:** `ReaAssist v1.6.5` (com `Helper-Engine v1.0.4`)
- **Distribuição:** ReaPack (`index.xml`) ou instalação manual na pasta `Scripts/` do REAPER
- **Natureza:** **Não é um servidor MCP externo**; é um **plugin/script nativo que roda dentro do próprio REAPER** (Lua + ReaImGui + extensão binária C/C++), conectando-se diretamente às APIs de LLMs.

### 4.1. Stack e Requisitos
- **REAPER 7.0+** (referência de API atualizada até REAPER 7.86)
- **ReaImGui** (interface gráfica nativa dentro do REAPER; há também `ReaAssist_Screen_Reader_Mode.lua` com suporte a **OSARA** para leitores de tela)
- **Helper-Engine (`Helper-Engine/1.0.4/`):** Extensão nativa compilada multiplataforma (`reaper_mbriggs_helper-x64.dll`, `arm64.dll`, `.dylib`, `.so`) carregada via funções `MBH_*`, responsável por:
  - Protocolos de inferência: `openai_responses`, `openrouter_responses`, `deepseek_responses`, `openai_chat_completions`, `openrouter_chat_completions`, `deepseek_chat_completions`, `anthropic_messages`, `google_generate_content`, `google_interactions`.
  - Perfis locais/customizados compatíveis com OpenAI (`Ollama`, `LM Studio`, `llama.cpp`, `vLLM`).
  - Gerenciamento de chaves de API, mídia de entrada (`input_media`) e catálogo OpenRouter.

### 4.2. Arquitetura e Módulos (`ReaAssist/App/`)
- `ReaAssist.lua` / `ReaAssist_Screen_Reader_Mode.lua`: Launchers da interface principal (fontes `Inter`, `JetBrainsMono`, `lucide`, suporte I18N em `I18N.lua` e UI em `UI.lua`).
- `Resources/Engine.lua` (~12.013 linhas): Gerencia o ciclo de vida, instalação e contrato ABI (`core_abi: 2`) do `Helper-Engine`.
- `Resources/Context.lua` (~13.406 linhas): Provedores de contexto sob demanda da sessão REAPER e respostas locais rápidas (ex.: status de extensões SWS/ReaImGui/JS_ReaScriptAPI).
- `Resources/System_Prompt.md`: Prompt de sistema com regras rígidas de segurança, anti-alucinação de parâmetros/ações e protocolo de carregamento sob demanda via tags `<context_needed>bucket</context_needed>`:
  - `session`, `tracks`, `docs`, `docs:items`, `docs:envelopes`, `docs:take_fx`, `docs:routing`, `docs:tempo`, `docs_extended`, `recent_reaper_changes`, `midi`, `plugin_ref:Name`, `fx_params:Name@N`, `fx_list:Term`, `fx_inspect:Name`, `fx_chains`, `track_flags`, `theme`, `preferred_plugins:Type`, `resolve:Type`, `prompt_bundle:Name`.
- `Resources/Plugin_Pack.md` (~10.508 linhas, 66 seções): Base curada de parâmetros, enums, conversões (dB/Hz/ms/%) e cadeias de fallback (`terceiros || stock`) para plugins nativos (ReaEQ, ReaComp, ReaXcomp, ReaGate, etc.) e de terceiros (FabFilter Pro-Q 4, Pro-C 3, Pro-L 2, Soundtoys Decapitator/EchoBoy, etc.). Inclui também o JSFX `ReEQ` em `Resources/ReEQ/`.
- `Resources/CodeRuntime.lua` (~28.123 linhas): Parser de ações tipadas (*typed action contracts*), validadores de segurança e executor sandboxed de scripts Lua/JSFX gerados pelo LLM:
  - **Sandbox estrito:** Proíbe `os`, `io`, `ffi`, `debug`, `coroutine`, `package`, `require`, `dofile`, `loadfile`, `loadstring`, `load`, `_G`, `getfenv`, `setfenv`, `rawget`, `rawset`. Permite apenas `reaper.*`, `gfx.*` e builtins seguros de Lua.
  - Gerencia blocos de Undo do REAPER e limpeza automática apenas dos recursos criados pela ação em caso de erro.

### 4.3. Pontos Fortes e Limitações
- **Pontos fortes:** Zero necessidade de servidor Python externo ou `python-reapy`; roda 100% nativo dentro do REAPER; acesso direto e instantâneo à API Lua completa (`reaper.*`); carregamento de contexto por demanda economiza tokens; base extensiva de mapeamento de plugins (`Plugin_Pack.md`) e sandbox de código (`CodeRuntime.lua`).
- **Limitações:** Não expõe servidor MCP para clientes externos (Claude Desktop/Code, Cursor, Antigravity); exige que o usuário configure uma API key própria (Claude, OpenAI, Gemini, DeepSeek ou LLM local); não faz análise DSP de áudio em disco (como `pyloudnorm`/`librosa` dos projetos Python), focando em estado da sessão, parâmetros de FX e automação via ReaScript/JSFX.

---

## 5. Comparativo Direto das 3 Abordagens

| Critério | `dschuler36/reaper-mcp-server` | `bonfire-systems/reaper-mcp` (`mcp.so`) | `michaelbriggsaudio/mbriggs-reaper` (ReaAssist) |
|---|---|---|---|
| **Modelo** | Servidor MCP Offline (`.RPP` + disco) | Servidor MCP Online (`python-reapy`) | Assistente Nativo In-DAW (Lua + ReaImGui + C++ DLL) |
| **Cliente de IA** | Externo (Claude, Cursor, etc. via MCP) | Externo (Claude, Cursor, etc. via MCP) | Interno (janela dentro do REAPER usando API keys) |
| **Execução no REAPER** | Não altera o projeto (somente leitura) | Controla o REAPER via Distant API socket | Executa Lua/JSFX nativamente na API `reaper.*` |
| **Análise de áudio** | **Pré-FX** (por item/região em disco, com cache) | **Pós-FX** (renderiza projeto em temp WAV) | Não faz análise DSP espectral/LUFS própria |
| **Conhecimento de FX** | Lista FX instalados via `.ini` | Lista/edita FX na track via `reapy` | `Plugin_Pack.md` (66 perfis curados) + inspeção live |
| **Dependências** | Python 3.10+, `uvx`, `numpy`, `scipy`, `pyloudnorm` | REAPER 7+, Python 3.10+, `python-reapy`, `librosa` | REAPER 7+, ReaImGui, extensão `reaper_mbriggs_helper` |

---

## 6. Arquivos Salvos no Workspace
- Este resumo técnico: `ANALISE_PROJETOS_REAPER_MCP.md`
- Código-fonte clonado para referência:
  - `refs/dschuler36-reaper-mcp-server/`
  - `refs/bonfire-systems-reaper-mcp/`
  - `refs/mcp_so_reaper_mcp.html`
  - `refs/michaelbriggsaudio-mbriggs-reaper/`
