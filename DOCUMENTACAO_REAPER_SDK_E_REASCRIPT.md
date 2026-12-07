# Documentação Oficial REAPER — ReaScript, Lua 5.4, EEL2 e REAPER C/C++ SDK

Guia de referência consolidado a partir dos links oficiais baixados para `refs/docs/` e do repositório clonado em `refs/reaper-sdk/`.

---

## 1. Índice das Fontes Salvas Localmente

| Fonte Original | Arquivo / Diretório Local | Conteúdo |
|---|---|---|
| `https://www.reaper.fm/sdk/reascript/reascript.php` | `refs/docs/reascript.html` | Guia oficial ReaScript (EEL2, Lua 5.4, Python, ciclo de execução, `defer`, `atexit`, Undo, ExtState, action binding). |
| `https://www.reaper.fm/sdk/reascript/reascripthelp.html` (+ `#lua_list`) | `refs/docs/reascripthelp.html` (~965 KB, 7.530 linhas) | Referência completa da API ReaScript: convenções EEL2/Lua/Python, built-ins (`#eel_list`, `#lua_list`, `#python_list`) e lista integral de funções da API (`#function_list`). |
| `https://www.lua.org/manual/5.4/` | `refs/docs/lua_5_4_manual.html` | Índice e estrutura do Manual de Referência oficial do **Lua 5.4** (linguagem embutida no REAPER 7+). |
| `https://www.cockos.com/EEL2/` | `refs/docs/eel2.html` | Referência oficial da linguagem **EEL2** (usada em JSFX, Video Processor, ReaScript e OSCII-bot). |
| `https://github.com/justinfrankel/reaper-sdk.git` | `refs/reaper-sdk/` | Mini-SDK oficial C/C++ do REAPER (headers `sdk/`, exemplos e plugins de referência `reaper_csurf` / `reaper_mp3`). |

---

## 2. ReaScript (`reascript.php` e `reascripthelp.html`)

### 2.1. Linguagens Suportadas no REAPER
1. **Lua (v5.4 no REAPER 7+; v5.3 no REAPER 6.x):**
   - Embutida nativamente no REAPER (sem dependências externas).
   - Suporta gerenciamento de UI (`gfx.*`), mouse, docking, menus de contexto e gráficos.
   - Chamadas à API via `reaper.functionname()`.
   - Funções que preenchem parâmetros por referência em C retornam **múltiplos valores** em Lua (ex.: `ok, vol, pan = reaper.GetTrackUIVolPan(tr, 0, 0)`). Parâmetros ignorados/dummy recebem valores padrão (`""`, `0`).
   - Módulos podem ser importados com `require`.
2. **EEL2:**
   - Linguagem in-house (open source no WDL), sintaxe próxima de C/JS, altíssima performance em runtime.
   - Embutida nativamente; também alimenta **JSFX** e **Video Processors**.
   - No ReaScript, estende o núcleo EEL2 com I/O de arquivos (`fopen`, `fgetc`, `fgets`) e rede (`tcp_connect`, `tcp_set_block`).
3. **Python (2.7–3.x):**
   - Requer Python instalado externamente (mesma arquitetura 32/64-bit do REAPER) e habilitado em `Preferences > Plug-Ins > ReaScript`.
   - Chamadas via `RPR_functionname()` (módulo `reaper_python`); funções com saída retornam listas/tuplas.
   - Menor performance e **sem suporte nativo a `gfx.*` / UI** nem `get_action_context()`.

### 2.2. Built-ins Exclusivos do ReaScript/Lua (`#lua_list`)
- **Ciclo de vida & ações:** `defer(func)`, `runloop(func)`, `atexit(func)`, `get_action_context()`, `set_action_options(flag)` (REAPER 7.0+, controla estado toggle on/off).
- **Memória compartilhada & DSP:** `gmem_attach(name)`, `gmem_read(index)`, `gmem_write(index, value)`, `new_array(size)` e métodos `{reaper.array}.convolve`, `copy`, `fft`, `fft_real`, `ifft`, `ifft_real`, `multiply`, `resize`, `clear`, `get_alloc`, `table`.
- **Gráficos & Janela (`gfx.*`):** `gfx.init`, `gfx.quit`, `gfx.dock`, `gfx.update`, `gfx.set`, `gfx.getchar`, `gfx.getdropfile`, `gfx.showmenu`, `gfx.setcursor`, `gfx.setfont`, `gfx.getfont`, `gfx.measurestr`, `gfx.measurechar`, `gfx.drawstr`, `gfx.drawchar`, `gfx.drawnumber`, `gfx.printf`, `gfx.line`, `gfx.lineto`, `gfx.rect`, `gfx.rectto`, `gfx.roundrect`, `gfx.gradrect`, `gfx.muladdrect`, `gfx.circle`, `gfx.arc`, `gfx.triangle`, `gfx.setpixel`, `gfx.getpixel`, `gfx.loadimg`, `gfx.setimgdim`, `gfx.getimgdim`, `gfx.blit`, `gfx.blitext`, `gfx.deltablit`, `gfx.transformblit`, `gfx.blurto`, `gfx.clienttoscreen`, `gfx.screentoclient`, além das `gfx VARIABLES` (`gfx.w`, `gfx.h`, `gfx.mouse_x`, `gfx.mouse_y`, `gfx.mouse_cap`, etc.).

### 2.3. Padrões Avançados Essenciais
- **Scripts em background (`defer` / `atexit`):** Rodam continuamente sem bloquear o REAPER (janelas modeless e dockáveis); não criam ponto de Undo automático.
- **Persistência:**
  - Global/entre sessões: `SetExtState(section, key, val, persist)` / `GetExtState(section, key)`.
  - Por projeto (salvo no `.RPP`): `SetProjExtState` / `GetProjExtState`.
- **Blocos de Undo:** Sempre parear `Undo_BeginBlock()` e `Undo_EndBlock(desc, flags)` no projeto ativo (nunca trocar de aba de projeto dentro do bloco). Flags: `1` (track configs), `2` (track FX), `4` (track items), `8` (project states), `16` (freeze states), `-1` (tudo), `0` (quando apenas chama ações via `Main_OnCommand`).
- **Ações nativas:** `Main_OnCommand(actionID, 0)` executa qualquer ação da Action List do REAPER.

---

## 3. Lua 5.4 (`lua.org/manual/5.4/`)

Principais tópicos do manual de referência relevantes para ReaScript:
- **Tipos & Valores (2.1):** `nil`, `boolean`, `number` (inteiros 64-bit e floats), `string`, `function`, `userdata` (objetos do REAPER como `MediaTrack*`, `MediaItem*`, `ReaProject*` — sempre validar contra `nil` antes de passar à API), `thread` (coroutines), `table`.
- **Conceitos-chave (2.2–2.6):** Ambientes (`_ENV`), tratamento de erros (`pcall`, `xpcall`, `error`), metatables/metamétodos, Garbage Collector (incremental e geracional no 5.4), coroutines.
- **Linguagem (3.x):** Variáveis locais (`local`), atributos (`<const>`, `<close>` to-be-closed introduzido no 5.4), operadores bit-a-bit nativos (`&`, `|`, `~`, `<<`, `>>`), divisão inteira (`//`), múltiplas atribuições e retornos.
- **Bibliotecas padrão (6.x):** `basic`, `coroutine`, `package` (`require`), `string`, `utf8`, `table`, `math`, `io`, `os`, `debug`. *(Nota: em ambientes sandboxed como o ReaAssist, `os`, `io`, `debug`, `package`, `load*` são restringidos).*

---

## 4. EEL2 (`cockos.com/EEL2/`)

Características fundamentais da linguagem **EEL2**:
- **Variáveis:** Não precisam de declaração; são globais por padrão; **todas são ponto flutuante de dupla precisão (64-bit double)**; nomes **case-insensitive** (`a` e `A` são a mesma variável, máx. 127 chars). Constantes predefinidas: `$pi`, `$phi`, `$e`.
- **Memória:**
  - Buffer local virtual de ~8 milhões de palavras via `x[y]` (limite consultável por `__memtop()`).
  - Buffer global compartilhado entre instâncias via `gmem[y]` (mín. 1 milhão de palavras) e variáveis nomeadas compartilhadas com prefixo `_global.`.
- **Sintaxe & Operadores:**
  - Ramificação condicional estilo ternário C: `cond ? expr_true : expr_false` (blocos entre parênteses separados por `;`).
  - Igualdade com tolerância: `==` / `!=` comparam com epsilon `0.00001`; `===` / `!==` fazem comparação exata.
  - Precedência particular: `|`, `&`, `~` têm mesma precedência (avaliados da esquerda para a direita); `||` e `&&` também têm mesma precedência entre si.
  - Literais: hex `$x90` / `0x90`, ASCII `'c'` / `$'c'`, máscaras de bits `$~8` (= 255).
- **Funções de usuário:** Suportam variáveis privadas e pseudo-objetos com namespace via ponto (`.`), **sem suporte a recursão**.

---

## 5. REAPER C/C++ Extension SDK (`justinfrankel/reaper-sdk`)

### 5.1. Estrutura do Repositório (`refs/reaper-sdk/`)
- **`sdk/` (Headers oficiais):**
  - `reaper_plugin.h` (1.574 linhas): Define `REAPER_PLUGIN_ENTRYPOINT` (`ReaperPluginEntry`), struct `reaper_plugin_info_t` (`GetFunc`, `Register`, `caller_version`, `hwnd_main`), interfaces C++ puras (`PCM_source`, `PCM_sink`, `IReaperControlSurface`, `project_config_extension_t`, etc.) e tipos (`ReaSample` = `double` por padrão).
  - `reaper_plugin_functions.h` (10.696 linhas, gerado pela versão **REAPER v7.86**): Declara todas as funções da API C/C++ do REAPER carregadas dinamicamente via `REAPERAPI_LoadAPI(rec->GetFunc)`. Suporta `#define REAPERAPI_MINIMAL` + `#define REAPERAPI_WANT_<func>` para carregar apenas as funções necessárias.
  - `reaper_plugin_fx_embed.h`: Protocolo `REAPER_FXEMBED_*` para desenhar UIs embutidas no TCP/MCP (VST2 `hasCockosEmbeddedUI`, VST3 `IReaperUIEmbedInterface`, CLAP `cockos.reaper_embedui`).
  - `reaper_vst3_interfaces.h`, `video_frame.h`, `video_processor.h`, `localize-import.h`.
  - `example_m3u/` e `example_raw/`: Exemplos de importador e `PCM_source`/`PCM_sink`.
- **`reaper-plugins/`:** Código-fonte de referência de extensões nativas incluídas no REAPER:
  - `reaper_csurf/`: Superfícies de controle (MCU, HUI, OSC, Web/WWW `csurf_www.cpp`, FaderPort, Console 1, etc.).
  - `reaper_mp3/`: Decodificador/encoder MP3.
- **Dependência de build:** Requer **WDL** (`github.com/justinfrankel/WDL.git`) para compilar a maioria dos exemplos (no Windows requer ABI C++ compatível com **MSVC**; macOS/Linux usam `WDL/swell` para compatibilidade Win32).

---

## 6. Resumo Estratégico: Como Tudo se Conecta

Para construir uma extensão/plugin/integração de IA para o REAPER, há **3 camadas possíveis** combinando o que analisamos:
1. **Camada ReaScript (Lua 5.4 / EEL2):** Roda dentro do REAPER com acesso imediato à API `reaper.*`, `gfx.*` / `ReaImGui` e `gmem_*`, sem precisar compilar C++ (como faz o `ReaAssist` para a UI e execução).
2. **Camada C/C++ Extension Plugin (`reaper_plugin.h`):** DLL/dylib/so carregada na inicialização do REAPER (`ReaperPluginEntry`), com acesso a threads nativas, sockets/HTTP/MCP server embutido, superfícies de controle (`IReaperControlSurface`) e todas as funções de `reaper_plugin_functions.h` (como o `Helper-Engine` do `ReaAssist`, mas podendo inclusive expor um servidor MCP ou bridge IPC direto sem depender do `python-reapy`).
3. **Camada Externa Python / MCP (`reaper-mcp` / `reaper-mcp-server`):** Servidor MCP `stdio` para clientes como Claude, Cursor e Antigravity, podendo falar com o REAPER via `python-reapy`, via extensão C++ própria, ou lendo `.RPP`/áudio em disco.
