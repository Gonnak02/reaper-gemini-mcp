# Install Tutorial

Welcome to **REAPER Gemini MCP Connector (`reaper-gemini-mcp`)** and **Rea Ai Plus**!  
This step-by-step guide walks a brand-new user from zero to controlling, analyzing, and mixing live **REAPER 7+** sessions with AI using 100% native REAPER plugins.

---

## Choose Your Installation Path

- **[Path A — MCP Connector Setup (Antigravity, Claude Desktop, Cursor, etc.)](#path-a--mcp-connector-setup-antigravity-claude-desktop-cursor)**  
  Best if you want your AI IDE or MCP client (such as **Google Antigravity**, **Claude Desktop**, or **Cursor**) to control REAPER directly via the 28 MCP tools.
- **[Path B — Rea Ai Plus Standalone Desktop App](#path-b--rea-ai-plus-dedicated-desktop-chat-app)**  
  Best if you want a dedicated floating studio chat window built specifically for REAPER (with visual `ReaEQ` curves, LUFS/True Peak meters, A/B mix snapshot buttons, and support for Gemini, OpenAI, Claude, OpenRouter, DeepSeek, Groq, xAI, or local Ollama/LM Studio).

*(You can use both at the same time—they share the exact same lightweight Lua bridge inside REAPER!)*

---

## 1. Prerequisites

1. **REAPER 7.0 or newer** (**REAPER 7.86+** recommended)
   - Download from [reaper.fm](https://www.reaper.fm/download.php).
   - **No third-party VSTs, no `python-reapy`, no Python DLL inside REAPER, and no C++ compiler are required.** REAPER 7 comes with Lua 5.4 built in.
2. **Git** (if cloning from source) — [git-scm.com](https://git-scm.com/)
3. **`uv` (Python package & environment manager)** *(only needed when installing from source; not needed if someone shared the pre-built `ReaAiPlus-Windows-x64.zip` with you)*:
   - Install `uv` on **Windows (PowerShell)** with one command:
     ```powershell
     powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
     ```
   - After installing `uv`, close and reopen your PowerShell / Terminal window so `uv` is available in your `PATH`.

---

## Path A — MCP Connector Setup (Antigravity, Claude Desktop, Cursor)

### Step 1: Clone the Repository and Install Dependencies

Open **PowerShell** (or Terminal) in the folder where you want to keep the project and run:

```powershell
git clone https://github.com/Gonnak02/reaper-gemini-mcp.git
cd reaper-gemini-mcp
uv sync
```

`uv sync` automatically downloads a compatible Python 3.11+ runtime (if needed) and installs all DSP and MCP dependencies (`mcp`, `numpy`, `scipy`, `soundfile`, `pyloudnorm`, etc.) into an isolated `.venv` folder.

---

### Step 2: Run the Automated REAPER & Antigravity Installer

Still inside the `reaper-gemini-mcp` directory, run:

```powershell
uv run python scripts/setup_reaper.py
```

#### What this script does automatically:
1. Copies `reaper_mcp_bridge.lua` into your REAPER Scripts folder:  
   `%APPDATA%\REAPER\Scripts\ReaperGeminiMCP\reaper_mcp_bridge.lua`
2. Registers the **`Custom: Reaper Gemini MCP Bridge (Start/Stop)`** command in `%APPDATA%\REAPER\reaper-kb.ini` so it appears directly in REAPER's Action List.
3. Registers the **`reaper-gemini`** MCP server inside `~/.gemini/config/mcp_config.json` for **Google Antigravity** (safely preserving any other MCP servers you already have configured).
4. Installs the **`reaper-mix-engineer`** workflow skill into `~/.gemini/config/skills/` so Gemini follows professional acoustic gain-staging and mixing order automatically.

> **Using a Portable REAPER Installation?**  
> Pass your portable REAPER folder explicitly:
> ```powershell
> uv run python scripts/setup_reaper.py --reaper-dir "D:\REAPER-Portable"
> ```

#### Connecting Other MCP Clients (Claude Desktop, Cursor, Windsurf)

If you also use **Claude Desktop**, **Cursor**, or another MCP client, add the `reaper-gemini` entry to that client's `mcpServers` JSON configuration (replace `C:\\path\\to\\reaper-gemini-mcp` with the folder where you cloned the repository):

```json
{
  "mcpServers": {
    "reaper-gemini": {
      "command": "uv",
      "args": [
        "--directory",
        "C:\\path\\to\\reaper-gemini-mcp",
        "run",
        "reaper-gemini-mcp"
      ]
    }
  }
}
```

---

### Step 3: Start the Bridge Inside REAPER

1. Launch **REAPER**.
2. Press **`?`** on your keyboard (or go to the top menu **Actions > Show action list...**).
3. In the **Filter** search box at the top, type:
   ```text
   Reaper Gemini MCP Bridge
   ```
4. Select **`Custom: Reaper Gemini MCP Bridge (Start/Stop)`** and click **Run** (or double-click it).
5. Verify that the **State** column in the Action List changes to **`on`**.

> **Note if REAPER was already open during Step 2:**  
> REAPER reads `reaper-kb.ini` only when it starts. Either **restart REAPER**, or in the Action List click **`New action...` > `Load ReaScript...`**, select `%APPDATA%\REAPER\Scripts\ReaperGeminiMCP\reaper_mcp_bridge.lua`, and click **Run**.

---

### Step 4: Reload Your MCP Client and Run Your First Command

1. In **Google Antigravity**, open the chat pane menu (**Additional Options `...` > MCP Servers**) and click **Refresh / Reload** (or restart your MCP client).
2. Confirm that **`reaper-gemini`** shows as connected with **28 tools**.
3. Send a quick test prompt:
   - *"Check `reaper_status` and show me the current project state in REAPER."*
   - *"Create a drum bus folder with Kick, Snare, and Overheads tracks, plus a Room Reverb return bus."*
   - *"Analyze my Lead Vocal track pre-FX and dial in surgical ReaEQ, ReaGate (only if needed), and ReaComp."*

---

## Path B — Rea Ai Plus (Dedicated Desktop Chat App)

**Rea Ai Plus** gives you a standalone studio chat window on Windows with inline DSP charts, A/B mix comparison buttons, Always-on-Top mode over REAPER, and multi-provider AI support.

### Option B1: Launching from the Cloned Repository

1. Complete **Step 1** above (`git clone` + `uv sync`).
2. Double-click **[`Rea Ai Plus.bat`](Rea%20Ai%20Plus.bat)** in the project root folder  
   *(or run `.\.venv\Scripts\python.exe -m rea_ai_plus.main` in PowerShell).*
3. *(Optional)* Create a shortcut on your Windows Desktop:
   ```powershell
   uv run python scripts/build_rea_ai_plus.py --shortcut
   ```

### Option B2: Using or Building the Standalone `.zip` (No Python Required)

If you received **`ReaAiPlus-Windows-x64.zip`** (or built it yourself via `uv run --with pyinstaller python scripts/build_rea_ai_plus.py --exe`):
1. Extract `ReaAiPlus-Windows-x64.zip` to any folder on your Windows PC.
2. Double-click **`ReaAiPlus.exe`**.

### First-Time Setup Inside Rea Ai Plus (3 Clicks)

1. **Install & Auto-Start the REAPER Bridge:**
   - In the left sidebar of **Rea Ai Plus**, click **`🔌 Install Bridge in REAPER`**.
   - *(Optional)* Click **`⚡ Auto-Start with REAPER`** so REAPER automatically launches the bridge every time REAPER opens (`__startup.lua`).
   - Open REAPER, press **`?`**, and run **`Reaper Gemini MCP Bridge`** once if REAPER was already open. Look for the green **`REAPER Online`** status badge in the sidebar!
2. **Choose Your UI Language:**
   - Use the language selector in the top-right corner (`English (US)`, `Português`, `Español`, `Русский`, `日本語`, `한국어`, `简体中文`, `Deutsch`).
3. **Connect Your AI Model:**
   - Click **`APIs & Third-Party`** in the top header.
   - Pick any built-in provider (**Google Gemini**, **OpenAI**, **Anthropic Claude**, **OpenRouter**, **Groq**, **DeepSeek**, **xAI**, or keyless local **Ollama / LM Studio**) or click **`+ Add Third-Party API`** for any custom OpenAI-compatible endpoint.
   - Paste your API key (encrypted locally on your PC using Windows DPAPI), click **`🔄 Load Models`** if desired, and click **`⚡ Test Connection`**.
   - Close the modal and start chatting with your REAPER session!

---

## Troubleshooting & FAQ

### 1. `"REAPER MCP Bridge is not running"` or stale heartbeat error
- Make sure **REAPER is open** and **`Custom: Reaper Gemini MCP Bridge (Start/Stop)`** shows state **`on`** in REAPER's Action List (`?`).
- If you enabled **Auto-Start (`__startup.lua`)**, the bridge starts automatically every time you launch REAPER.

### 2. Action `Reaper Gemini MCP Bridge` does not appear in REAPER's Action List (`?`)
- REAPER was likely open when you ran `setup_reaper.py`, so REAPER hasn't reloaded `reaper-kb.ini` yet.
- Fix: **Close REAPER**, run `uv run python scripts/setup_reaper.py` again, and reopen REAPER—or load `%APPDATA%\REAPER\Scripts\ReaperGeminiMCP\reaper_mcp_bridge.lua` once via **`New action... > Load ReaScript...`**.

### 3. Typing `python` on Windows opens the Microsoft Store instead of running scripts
- Always invoke commands through **`uv run ...`** (for example, `uv run python scripts/setup_reaper.py`) or through the virtual environment binary `.\.venv\Scripts\python.exe`. You never need a global system Python installation.

### 4. Where are temporary audio renders and settings stored?
- **IPC queue & temporary 32-bit float analysis stems:** `%LOCALAPPDATA%\reaper-gemini-mcp\ipc` (temporary analysis WAVs are automatically deleted immediately after DSP measurement).
- **Rea Ai Plus encrypted API keys & chat history:** `%LOCALAPPDATA%\ReaAiPlus`.

### 5. How do I verify everything is working via automated tests?
Run the test suite from the project root:
```powershell
uv run pytest -v
```
All 36 unit and integration tests run offline without modifying your REAPER projects.
