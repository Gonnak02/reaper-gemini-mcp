/* ==========================================================================
   Rea Ai Plus — Studio Chat, i18n, Visual DSP Graphs, Voice, Safe Mode & 3P APIs
   ========================================================================== */

(() => {
  "use strict";

  const I18N = window.REA_I18N || { languages: [], strings: {} };
  const SESSION_TOKEN = document.querySelector('meta[name="rea-session-token"]')?.content || "";

  const SPEECH_LANG_MAP = {
    "pt-BR": "pt-BR",
    "en-US": "en-US",
    "es": "es-ES",
    "ru": "ru-RU",
    "ja": "ja-JP",
    "ko": "ko-KR",
    "zh-CN": "zh-CN",
    "de": "de-DE",
  };

  const state = {
    language: "pt-BR",
    safeMode: true,
    pinned: false,
    providers: [],
    activeProviderId: "gemini",
    activeModel: "",
    customSystemInstructions: "",
    conversations: [],
    currentConversationId: null,
    currentMessages: [],
    tools: [],
    lastReaperSummary: null,
    selectedModalProviderId: null,
    isNewCustomDraft: false,
    streamAbortController: null,
    isStreaming: false,
    speechRecognizer: null,
    isListeningVoice: false,
  };

  const el = {
    sidebar: document.getElementById("sidebar"),
    sidebarToggleBtn: document.getElementById("sidebarToggleBtn"),
    reaperStatusPill: document.getElementById("reaperStatusPill"),
    reaperStatusText: document.getElementById("reaperStatusText"),
    quickProviderSelect: document.getElementById("quickProviderSelect"),
    quickModelSelect: document.getElementById("quickModelSelect"),
    safeModeBtn: document.getElementById("safeModeBtn"),
    pinWindowBtn: document.getElementById("pinWindowBtn"),
    openApiModalBtn: document.getElementById("openApiModalBtn"),
    langSwitcher: document.getElementById("langSwitcher"),
    langMenuBtn: document.getElementById("langMenuBtn"),
    currentLangLabel: document.getElementById("currentLangLabel"),
    langDropdownMenu: document.getElementById("langDropdownMenu"),
    bannerConfigBtn: document.getElementById("bannerConfigBtn"),
    apiWarningBanner: document.getElementById("apiWarningBanner"),
    newChatBtn: document.getElementById("newChatBtn"),
    conversationList: document.getElementById("conversationList"),
    toolsCountBadge: document.getElementById("toolsCountBadge"),
    autostartBridgeCheck: document.getElementById("autostartBridgeCheck"),
    installBridgeBtn: document.getElementById("installBridgeBtn"),
    exportReportBtn: document.getElementById("exportReportBtn"),
    openToolsModalBtn: document.getElementById("openToolsModalBtn"),
    chatScroll: document.getElementById("chatScroll"),
    welcomeHero: document.getElementById("welcomeHero"),
    messagesContainer: document.getElementById("messagesContainer"),
    chatForm: document.getElementById("chatForm"),
    chatInput: document.getElementById("chatInput"),
    activeModelHint: document.getElementById("activeModelHint"),
    voiceInputBtn: document.getElementById("voiceInputBtn"),
    stopStreamBtn: document.getElementById("stopStreamBtn"),
    sendBtn: document.getElementById("sendBtn"),
    // API Modal
    apiModal: document.getElementById("apiModal"),
    closeApiModalBtn: document.getElementById("closeApiModalBtn"),
    addCustomApiBtn: document.getElementById("addCustomApiBtn"),
    providerListContainer: document.getElementById("providerListContainer"),
    providerForm: document.getElementById("providerForm"),
    provIdInput: document.getElementById("provIdInput"),
    provNameInput: document.getElementById("provNameInput"),
    provProtocolSelect: document.getElementById("provProtocolSelect"),
    provBaseUrlInput: document.getElementById("provBaseUrlInput"),
    provDocsHint: document.getElementById("provDocsHint"),
    provApiKeyInput: document.getElementById("provApiKeyInput"),
    savedKeyBadge: document.getElementById("savedKeyBadge"),
    toggleKeyVisBtn: document.getElementById("toggleKeyVisBtn"),
    provRequiresKeyCheck: document.getElementById("provRequiresKeyCheck"),
    provDefaultModelInput: document.getElementById("provDefaultModelInput"),
    provModelsListInput: document.getElementById("provModelsListInput"),
    fetchModelsBtn: document.getElementById("fetchModelsBtn"),
    provExtraHeadersInput: document.getElementById("provExtraHeadersInput"),
    customSystemPromptInput: document.getElementById("customSystemPromptInput"),
    providerTestResult: document.getElementById("providerTestResult"),
    deleteProviderBtn: document.getElementById("deleteProviderBtn"),
    testProviderBtn: document.getElementById("testProviderBtn"),
    // Tools Modal
    toolsModal: document.getElementById("toolsModal"),
    closeToolsModalBtn: document.getElementById("closeToolsModalBtn"),
    toolsCatalogList: document.getElementById("toolsCatalogList"),
    toastContainer: document.getElementById("toastContainer"),
  };

  // =========================================================================
  // i18n Translation Helpers & Language Menu
  // =========================================================================

  function t(key, vars = null) {
    const dict = I18N.strings[state.language] || I18N.strings["pt-BR"] || {};
    const fallback = I18N.strings["pt-BR"] || {};
    let str = dict[key] ?? fallback[key] ?? key;
    if (vars && typeof str === "string") {
      for (const [k, v] of Object.entries(vars)) {
        str = str.replaceAll(`{${k}}`, String(v));
      }
    }
    return str;
  }

  function applyTranslationsToDom() {
    document.documentElement.lang = state.language;

    const langMeta = I18N.languages.find((l) => l.code === state.language) || {
      code: state.language,
      short: state.language.toUpperCase(),
    };
    el.currentLangLabel.textContent = langMeta.short;

    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const key = node.dataset.i18n;
      if (key) node.textContent = t(key);
    });

    document.querySelectorAll("[data-i18n-html]").forEach((node) => {
      const key = node.dataset.i18nHtml;
      if (key) node.innerHTML = t(key);
    });

    document.querySelectorAll("[data-i18n-placeholder]").forEach((node) => {
      const key = node.dataset.i18nPlaceholder;
      if (key) node.placeholder = t(key);
    });

    document.querySelectorAll("[data-i18n-title]").forEach((node) => {
      const key = node.dataset.i18nTitle;
      if (key) {
        const val = t(key);
        node.title = val;
        node.setAttribute("aria-label", val);
      }
    });

    document.querySelectorAll("[data-prompt-key]").forEach((node) => {
      const pKey = node.dataset.promptKey;
      if (pKey) node.dataset.prompt = t(pKey);
    });

    const isPwd = el.provApiKeyInput.type === "password";
    el.toggleKeyVisBtn.textContent = isPwd ? t("btnShow") : t("btnHide");

    if (state.lastReaperSummary) {
      updateReaperPill(state.lastReaperSummary);
    } else {
      el.reaperStatusText.textContent = t("reaperChecking");
    }

    renderLanguageDropdownItems();
    renderConversationsSidebar();
    renderCurrentMessages();
    if (el.apiModal.open) {
      if (state.isNewCustomDraft) {
        prepareNewCustomApiDraft();
      } else if (state.selectedModalProviderId) {
        loadProviderIntoForm(state.selectedModalProviderId);
      }
    }
  }

  function renderLanguageDropdownItems() {
    el.langDropdownMenu.innerHTML = "";
    for (const lang of I18N.languages) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.role = "option";
      const isActive = lang.code === state.language;
      btn.ariaSelected = String(isActive);
      btn.className = `lang-option ${isActive ? "active" : ""}`;

      const namesDiv = document.createElement("div");
      namesDiv.className = "lang-opt-names";

      const nativeSpan = document.createElement("span");
      nativeSpan.className = "lang-opt-native";
      nativeSpan.textContent = lang.nativeName;

      const subSpan = document.createElement("span");
      subSpan.className = "lang-opt-sub";
      subSpan.textContent = `${lang.short} • ${lang.regionHint}`;

      namesDiv.appendChild(nativeSpan);
      namesDiv.appendChild(subSpan);
      btn.appendChild(namesDiv);

      if (isActive) {
        const check = document.createElement("span");
        check.className = "lang-opt-check";
        check.textContent = "✓";
        btn.appendChild(check);
      }

      btn.addEventListener("click", () => selectLanguage(lang.code));
      el.langDropdownMenu.appendChild(btn);
    }
  }

  function closeLanguageMenu() {
    el.langDropdownMenu.hidden = true;
    el.langSwitcher.classList.remove("open");
    el.langMenuBtn.setAttribute("aria-expanded", "false");
  }

  function toggleLanguageMenu() {
    const willOpen = el.langDropdownMenu.hidden;
    if (willOpen) {
      renderLanguageDropdownItems();
      el.langDropdownMenu.hidden = false;
      el.langSwitcher.classList.add("open");
      el.langMenuBtn.setAttribute("aria-expanded", "true");
    } else {
      closeLanguageMenu();
    }
  }

  async function selectLanguage(langCode) {
    closeLanguageMenu();
    if (!langCode || langCode === state.language) return;
    state.language = langCode;
    applyTranslationsToDom();

    try {
      await apiJson("/api/settings/language", {
        method: "POST",
        body: JSON.stringify({ language: langCode }),
      });
      const langObj = I18N.languages.find((l) => l.code === langCode);
      showToast(t("toastLangChangedFmt", { lang: langObj ? langObj.nativeName : langCode }));
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  // =========================================================================
  // Safe Escaping & Markdown Renderer
  // =========================================================================

  function escapeHtml(raw) {
    return String(raw ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function renderInlineMarkdown(escapedLine) {
    return escapedLine
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>");
  }

  function renderMarkdown(rawText) {
    if (!rawText) return "";
    const codeBlocks = [];
    const placeholderText = String(rawText).replace(/```([\w-]*)\n([\s\S]*?)```/g, (_m, _lang, code) => {
      const idx = codeBlocks.length;
      codeBlocks.push(`<pre><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
      return `@@CODEBLOCK_${idx}@@`;
    });

    const lines = placeholderText.split(/\r?\n/);
    const htmlParts = [];
    let inUl = false;
    let inOl = false;
    let tableRows = [];

    const flushLists = () => {
      if (inUl) {
        htmlParts.push("</ul>");
        inUl = false;
      }
      if (inOl) {
        htmlParts.push("</ol>");
        inOl = false;
      }
    };

    const flushTable = () => {
      if (!tableRows.length) return;
      let tbl = "<table>";
      tableRows.forEach((rowCells, rIdx) => {
        const tag = rIdx === 0 ? "th" : "td";
        tbl += "<tr>" + rowCells.map((c) => `<${tag}>${renderInlineMarkdown(escapeHtml(c.trim()))}</${tag}>`).join("") + "</tr>";
      });
      tbl += "</table>";
      htmlParts.push(tbl);
      tableRows = [];
    };

    for (const line of lines) {
      const trimmed = line.trim();

      if (/^@@CODEBLOCK_\d+@@$/.test(trimmed)) {
        flushLists();
        flushTable();
        const blockIdx = Number(trimmed.replace(/\D+/g, ""));
        htmlParts.push(codeBlocks[blockIdx] || "");
        continue;
      }

      if (trimmed.startsWith("|") && trimmed.endsWith("|") && trimmed.length > 2) {
        flushLists();
        const inner = trimmed.slice(1, -1).split("|");
        if (inner.every((cell) => /^[\s:-]+$/.test(cell))) {
          continue;
        }
        tableRows.push(inner);
        continue;
      } else {
        flushTable();
      }

      if (!trimmed) {
        flushLists();
        continue;
      }

      const headingMatch = trimmed.match(/^(#{1,4})\s+(.*)$/);
      if (headingMatch) {
        flushLists();
        const level = headingMatch[1].length;
        htmlParts.push(`<h${level}>${renderInlineMarkdown(escapeHtml(headingMatch[2]))}</h${level}>`);
        continue;
      }

      const ulMatch = trimmed.match(/^[-*]\s+(.*)$/);
      if (ulMatch) {
        if (inOl) {
          htmlParts.push("</ol>");
          inOl = false;
        }
        if (!inUl) {
          htmlParts.push("<ul>");
          inUl = true;
        }
        htmlParts.push(`<li>${renderInlineMarkdown(escapeHtml(ulMatch[1]))}</li>`);
        continue;
      }

      const olMatch = trimmed.match(/^\d+\.\s+(.*)$/);
      if (olMatch) {
        if (inUl) {
          htmlParts.push("</ul>");
          inUl = false;
        }
        if (!inOl) {
          htmlParts.push("<ol>");
          inOl = true;
        }
        htmlParts.push(`<li>${renderInlineMarkdown(escapeHtml(olMatch[1]))}</li>`);
        continue;
      }

      flushLists();
      htmlParts.push(`<p>${renderInlineMarkdown(escapeHtml(trimmed))}</p>`);
    }

    flushLists();
    flushTable();
    return htmlParts.join("");
  }

  // =========================================================================
  // Visual DSP Renderers: Acoustic Meters & Logarithmic SVG ReaEQ Curve
  // =========================================================================

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function buildAcousticMetersElement(toolName, result) {
    if (!result || result.ok === false) return null;
    let target = null;
    if (toolName === "analyze_track") {
      target = result.post_fx || result.pre_fx || result.analysis;
    } else if (toolName === "analyze_master") {
      target = result.master_analysis;
    }
    if (!target || !target.levels) return null;

    const lv = target.levels;
    const st = target.stereo || {};
    const spec = target.spectrum_and_eq || {};

    const lufs = typeof lv.integrated_lufs === "number" ? lv.integrated_lufs : null;
    const tp = typeof lv.true_peak_dbtp === "number" ? lv.true_peak_dbtp : null;
    const phase = typeof st.phase_correlation === "number" ? st.phase_correlation : null;

    const box = document.createElement("div");
    box.className = "dsp-visual-box";

    const grid = document.createElement("div");
    grid.className = "meter-grid";

    // 1. LUFS Meter (-36 .. 0 LUFS)
    if (lufs !== null) {
      const pct = clamp(((lufs + 36) / 36) * 100, 3, 100);
      const cls = lufs > -8 ? "warn" : "";
      grid.innerHTML += `
        <div class="meter-item">
          <div class="meter-head"><span>LUFS Int.</span><span class="meter-val">${lufs.toFixed(1)} LUFS</span></div>
          <div class="meter-track"><div class="meter-fill ${cls}" style="width:${pct.toFixed(1)}%"></div></div>
        </div>`;
    }

    // 2. True Peak Meter (-24 .. +2 dBTP)
    if (tp !== null) {
      const pct = clamp(((tp + 24) / 26) * 100, 3, 100);
      const cls = tp >= 0 ? "clip" : (tp > -1.0 ? "warn" : "");
      grid.innerHTML += `
        <div class="meter-item">
          <div class="meter-head"><span>True Peak</span><span class="meter-val">${tp.toFixed(1)} dBTP</span></div>
          <div class="meter-track"><div class="meter-fill ${cls}" style="width:${pct.toFixed(1)}%"></div></div>
        </div>`;
    }

    // 3. Stereo Phase / RMS
    if (phase !== null) {
      const pct = clamp(((phase + 1) / 2) * 100, 3, 100);
      const cls = phase < 0 ? "clip" : (phase < 0.3 ? "warn" : "");
      grid.innerHTML += `
        <div class="meter-item">
          <div class="meter-head"><span>Phase Corr.</span><span class="meter-val">${phase.toFixed(2)}</span></div>
          <div class="meter-track"><div class="meter-fill ${cls}" style="width:${pct.toFixed(1)}%"></div></div>
        </div>`;
    } else if (typeof lv.rms_dbfs === "number") {
      const pct = clamp(((lv.rms_dbfs + 42) / 42) * 100, 3, 100);
      grid.innerHTML += `
        <div class="meter-item">
          <div class="meter-head"><span>RMS</span><span class="meter-val">${lv.rms_dbfs.toFixed(1)} dB</span></div>
          <div class="meter-track"><div class="meter-fill" style="width:${pct.toFixed(1)}%"></div></div>
        </div>`;
    }

    box.appendChild(grid);

    const resonances = Array.isArray(spec.resonances) ? spec.resonances.slice(0, 5) : [];
    if (resonances.length) {
      const tags = document.createElement("div");
      tags.className = "res-tags";
      for (const r of resonances) {
        const span = document.createElement("span");
        span.className = "res-tag";
        const f = Math.round(r.freq_hz || 0);
        const cut = typeof r.suggested_cut_db === "number" ? r.suggested_cut_db.toFixed(1) : "-3.0";
        const q = typeof r.estimated_q === "number" ? r.estimated_q.toFixed(1) : "4.0";
        span.textContent = `${f} Hz (${cut} dB, Q ${q})`;
        tags.appendChild(span);
      }
      box.appendChild(tags);
    }

    return box;
  }

  function evalBandDbAtFreq(band, f) {
    if (!band || band.enabled === false) return 0;
    const type = String(band.band_type || "bell").toLowerCase();
    const fc = clamp(Number(band.freq_hz || 1000), 20, 20000);
    const gain = Number(band.gain_db || 0);
    const q = clamp(Number(band.q || 1.2), 0.2, 18.0);
    const octDist = Math.log2(f / fc);

    if (type === "hpf" || type === "highpass") {
      if (f >= fc * 1.6) return 0;
      const ratio = fc / Math.max(f, 10);
      return -clamp(12 * Math.log2(Math.max(ratio, 1)), 0, 18);
    }
    if (type === "lpf" || type === "lowpass") {
      if (f <= fc * 0.65) return 0;
      const ratio = f / fc;
      return -clamp(12 * Math.log2(Math.max(ratio, 1)), 0, 18);
    }
    if (type === "lowshelf" || type === "low_shelf") {
      const s = 1 / (1 + Math.exp(3.2 * octDist));
      return gain * s;
    }
    if (type === "highshelf" || type === "high_shelf") {
      const s = 1 / (1 + Math.exp(-3.2 * octDist));
      return gain * s;
    }
    // Parametric Bell approximation
    const bwOct = 1.0 / q;
    return gain * Math.exp(-0.5 * Math.pow(octDist / (bwOct * 0.55), 2));
  }

  function buildReaEqSvgElement(args) {
    const bands = Array.isArray(args?.bands) ? args.bands : [];
    if (!bands.length) return null;

    const W = 520;
    const H = 112;
    const padL = 28;
    const padR = 10;
    const padY = 12;
    const plotW = W - padL - padR;
    const plotH = H - padY * 2;

    const freqToX = (f) => {
      const norm = (Math.log10(f) - Math.log10(20)) / (Math.log10(20000) - Math.log10(20));
      return padL + norm * plotW;
    };
    const dbToY = (db) => {
      const clamped = clamp(db, -15, 15);
      return padY + ((15 - clamped) / 30) * plotH;
    };

    const pts = [];
    const steps = 96;
    for (let i = 0; i <= steps; i++) {
      const norm = i / steps;
      const f = 20 * Math.pow(1000, norm);
      let sumDb = 0;
      for (const b of bands) sumDb += evalBandDbAtFreq(b, f);
      pts.push(`${freqToX(f).toFixed(1)},${dbToY(sumDb).toFixed(1)}`);
    }

    const zeroY = dbToY(0).toFixed(1);
    const gridFreqs = [
      { f: 100, lbl: "100" },
      { f: 1000, lbl: "1k" },
      { f: 10000, lbl: "10k" },
    ];

    const gridLines = gridFreqs
      .map(({ f, lbl }) => {
        const x = freqToX(f).toFixed(1);
        return `<line x1="${x}" y1="${padY}" x2="${x}" y2="${H - padY}" stroke="rgba(255,255,255,0.07)" stroke-width="1"/>
                <text x="${x}" y="${H - 2}" fill="#64748b" font-size="9" text-anchor="middle">${lbl}</text>`;
      })
      .join("");

    const nodesSvg = bands
      .filter((b) => b && b.enabled !== false)
      .map((b) => {
        const fc = clamp(Number(b.freq_hz || 1000), 20, 20000);
        const cx = freqToX(fc).toFixed(1);
        let totalAtNode = 0;
        for (const other of bands) totalAtNode += evalBandDbAtFreq(other, fc);
        const cy = dbToY(totalAtNode).toFixed(1);
        return `<circle cx="${cx}" cy="${cy}" r="3.6" fill="#f59e0b" stroke="#0b1018" stroke-width="1.2"/>`;
      })
      .join("");

    const box = document.createElement("div");
    box.className = "dsp-visual-box";
    box.innerHTML = `
      <div class="eq-svg-wrap">
        <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-label="ReaEQ Curve">
          ${gridLines}
          <line x1="${padL}" y1="${zeroY}" x2="${W - padR}" y2="${zeroY}" stroke="rgba(255,255,255,0.16)" stroke-dasharray="3,3" stroke-width="1"/>
          <text x="4" y="${Number(zeroY) + 3}" fill="#64748b" font-size="9">0dB</text>
          <text x="4" y="${padY + 6}" fill="#64748b" font-size="8">+15</text>
          <text x="4" y="${H - padY}" fill="#64748b" font-size="8">-15</text>
          <polyline fill="none" stroke="#06b6d4" stroke-width="2.2" points="${pts.join(" ")}"/>
          ${nodesSvg}
        </svg>
      </div>`;
    return box;
  }

  // =========================================================================
  // Toast & Secured API Helpers (X-Rea-Token)
  // =========================================================================

  function showToast(message, type = "ok") {
    const node = document.createElement("div");
    node.className = `toast ${type}`;
    node.textContent = message;
    el.toastContainer.appendChild(node);
    setTimeout(() => node.remove(), 3800);
  }

  function authHeaders(extra = {}) {
    const h = { "Content-Type": "application/json", ...extra };
    if (SESSION_TOKEN) h["X-Rea-Token"] = SESSION_TOKEN;
    return h;
  }

  async function apiJson(url, options = {}) {
    const resp = await fetch(url, {
      ...options,
      headers: authHeaders(options.headers || {}),
    });
    const data = await resp.json();
    if (!resp.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  // =========================================================================
  // Topbar Controls: REAPER Pill, Safe Mode, Pin Window, Quick Selectors
  // =========================================================================

  function getActiveProvider() {
    return state.providers.find((p) => p.id === state.activeProviderId) || state.providers[0] || null;
  }

  function syncToggleButtonsUi() {
    el.safeModeBtn.classList.toggle("active-toggle", Boolean(state.safeMode));
    el.pinWindowBtn.classList.toggle("active-toggle", Boolean(state.pinned));
  }

  function updateReaperPill(reaper) {
    state.lastReaperSummary = reaper;
    if (reaper && reaper.connected) {
      el.reaperStatusPill.classList.remove("disconnected");
      el.reaperStatusPill.classList.add("connected");
      const proj = reaper.project_name || "REAPER";
      const tracks = reaper.track_count ?? 0;
      el.reaperStatusText.textContent = t("reaperConnectedFmt", { project: proj, tracks });
    } else {
      el.reaperStatusPill.classList.remove("connected");
      el.reaperStatusPill.classList.add("disconnected");
      el.reaperStatusText.textContent = reaper && reaper.bridge_installed
        ? t("reaperOfflineActivate")
        : t("reaperOfflineInstall");
    }
  }

  async function refreshReaperStatus(notify = false) {
    try {
      const data = await apiJson("/api/reaper/status");
      updateReaperPill(data.reaper);
      if (notify) {
        showToast(
          data.reaper.connected
            ? t("toastReaperConnectedFmt", { project: data.reaper.project_name || "REAPER" })
            : t("toastReaperOffline")
        );
      }
    } catch (_err) {
      updateReaperPill({ connected: false });
    }
  }

  function renderQuickSelectors() {
    el.quickProviderSelect.innerHTML = "";
    for (const p of state.providers) {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = `${p.configured ? "●" : "○"} ${p.name}`;
      if (p.id === state.activeProviderId) opt.selected = true;
      el.quickProviderSelect.appendChild(opt);
    }

    const activeProv = getActiveProvider();
    el.quickModelSelect.innerHTML = "";
    if (activeProv) {
      const models = activeProv.models && activeProv.models.length ? activeProv.models : [activeProv.default_model];
      for (const m of models) {
        const opt = document.createElement("option");
        opt.value = m;
        opt.textContent = m;
        if (m === state.activeModel) opt.selected = true;
        el.quickModelSelect.appendChild(opt);
      }
      el.activeModelHint.textContent = `${activeProv.name} • ${state.activeModel || activeProv.default_model}`;
      el.apiWarningBanner.hidden = Boolean(activeProv.configured);
    }
  }

  // =========================================================================
  // Conversations Sidebar & Chat Rendering
  // =========================================================================

  function renderConversationsSidebar() {
    el.conversationList.innerHTML = "";
    for (const conv of state.conversations) {
      const item = document.createElement("div");
      item.className = `conv-item ${conv.id === state.currentConversationId ? "active" : ""}`;

      const titleSpan = document.createElement("span");
      titleSpan.className = "conv-title";
      const rawTitle = conv.title || "";
      titleSpan.textContent = (!rawTitle || rawTitle === "Nova Sessão REAPER")
        ? t("defaultSessionTitle")
        : rawTitle;

      const delBtn = document.createElement("button");
      delBtn.className = "conv-del-btn";
      delBtn.type = "button";
      delBtn.title = t("deleteChatTitle");
      delBtn.textContent = "✕";
      delBtn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        await deleteConversation(conv.id);
      });

      item.appendChild(titleSpan);
      item.appendChild(delBtn);
      item.addEventListener("click", () => selectConversation(conv.id));
      el.conversationList.appendChild(item);
    }
  }

  function createToolCardElement(toolEvent, isRunning = false) {
    const wrapper = document.createElement("div");
    const statusClass = isRunning ? "running" : (toolEvent.ok === false ? "failed" : "ok");
    wrapper.className = `tool-card ${statusClass}`;
    wrapper.dataset.toolCallId = toolEvent.id || "";

    const details = document.createElement("details");
    const summary = document.createElement("summary");
    const left = document.createElement("div");
    left.className = "tool-summary-left";

    const fnSpan = document.createElement("span");
    fnSpan.className = "tool-fn-name";
    fnSpan.textContent = `🎛️ ${toolEvent.name}`;

    const previewSpan = document.createElement("span");
    previewSpan.className = "tool-preview";
    previewSpan.textContent = isRunning
      ? t("runningInReaper")
      : (toolEvent.preview || t("statusDone"));

    left.appendChild(fnSpan);
    left.appendChild(previewSpan);

    const badge = document.createElement("span");
    badge.className = "tool-badge";
    badge.textContent = isRunning
      ? t("statusRunning")
      : (toolEvent.ok === false ? t("statusError") : "OK");

    summary.appendChild(left);
    summary.appendChild(badge);

    const pre = document.createElement("pre");
    pre.className = "tool-details-pre";
    pre.textContent = JSON.stringify(
      {
        args: toolEvent.arguments || {},
        result: isRunning ? "…" : (toolEvent.result || {}),
      },
      null,
      2
    );

    details.appendChild(summary);
    details.appendChild(pre);
    wrapper.appendChild(details);

    // Attach Visual SVG EQ Curve or Acoustic Meters when completed
    if (!isRunning && toolEvent.ok !== false) {
      if (toolEvent.name === "configure_reaeq") {
        const svgBox = buildReaEqSvgElement(toolEvent.arguments);
        if (svgBox) wrapper.appendChild(svgBox);
      } else if (toolEvent.name === "analyze_track" || toolEvent.name === "analyze_master") {
        const meterBox = buildAcousticMetersElement(toolEvent.name, toolEvent.result);
        if (meterBox) wrapper.appendChild(meterBox);
      }
    }

    return wrapper;
  }

  function attachSafeModeConfirmationBar(cardNode, confirmEvent) {
    const bar = document.createElement("div");
    bar.className = "tool-confirm-bar";

    const label = document.createElement("span");
    label.textContent = `⚠️ ${t("confirmTitleFmt", { tool: confirmEvent.name })}`;

    const actions = document.createElement("div");
    actions.className = "tool-confirm-actions";

    const approveBtn = document.createElement("button");
    approveBtn.type = "button";
    approveBtn.className = "btn btn-sm btn-primary";
    approveBtn.textContent = t("approveBtn");

    const rejectBtn = document.createElement("button");
    rejectBtn.type = "button";
    rejectBtn.className = "btn btn-sm btn-danger";
    rejectBtn.textContent = t("rejectBtn");

    const sendDecision = async (approved) => {
      approveBtn.disabled = true;
      rejectBtn.disabled = true;
      try {
        await apiJson("/api/chat/approve", {
          method: "POST",
          body: JSON.stringify({
            approval_id: confirmEvent.approval_id,
            approved,
          }),
        });
        bar.remove();
      } catch (err) {
        showToast(err.message, "err");
      }
    };

    approveBtn.addEventListener("click", () => sendDecision(true));
    rejectBtn.addEventListener("click", () => sendDecision(false));

    actions.appendChild(approveBtn);
    actions.appendChild(rejectBtn);
    bar.appendChild(label);
    bar.appendChild(actions);
    cardNode.appendChild(bar);
  }

  function appendMessageToDom(msg) {
    const row = document.createElement("div");
    row.className = `msg-row ${msg.role}`;

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const author = document.createElement("span");
    author.className = "msg-author";
    author.textContent = msg.role === "user" ? t("youAuthor") : "Rea Ai Plus";
    meta.appendChild(author);

    if (msg.role === "assistant" && msg.model) {
      const pill = document.createElement("span");
      pill.className = "msg-model-pill";
      pill.textContent = msg.model;
      meta.appendChild(pill);
    }

    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";

    if (msg.role === "user") {
      bubble.textContent = msg.content || "";
    } else {
      const toolsStack = document.createElement("div");
      toolsStack.className = "tools-stack";
      if (Array.isArray(msg.tool_events)) {
        for (const te of msg.tool_events) {
          toolsStack.appendChild(createToolCardElement(te, false));
        }
      }
      const mdDiv = document.createElement("div");
      mdDiv.className = "md-content";
      mdDiv.innerHTML = renderMarkdown(msg.content || "");

      bubble.appendChild(toolsStack);
      bubble.appendChild(mdDiv);
    }

    row.appendChild(meta);
    row.appendChild(bubble);
    el.messagesContainer.appendChild(row);
    return { row, bubble };
  }

  function renderCurrentMessages() {
    el.messagesContainer.innerHTML = "";
    if (!state.currentMessages.length) {
      el.welcomeHero.hidden = false;
      return;
    }
    el.welcomeHero.hidden = true;
    for (const msg of state.currentMessages) {
      appendMessageToDom(msg);
    }
    scrollToBottom();
  }

  function scrollToBottom() {
    el.chatScroll.scrollTop = el.chatScroll.scrollHeight;
  }

  async function selectConversation(conversationId) {
    if (state.isStreaming) return;
    try {
      const data = await apiJson(`/api/conversations/${encodeURIComponent(conversationId)}`);
      state.currentConversationId = data.conversation.id;
      state.currentMessages = data.conversation.messages || [];
      renderConversationsSidebar();
      renderCurrentMessages();
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  async function createNewConversation() {
    if (state.isStreaming) return;
    try {
      const data = await apiJson("/api/conversations", {
        method: "POST",
        body: JSON.stringify({ title: "Nova Sessão REAPER" }),
      });
      state.conversations = data.conversations;
      state.currentConversationId = data.conversation.id;
      state.currentMessages = [];
      renderConversationsSidebar();
      renderCurrentMessages();
      el.chatInput.focus();
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  async function deleteConversation(conversationId) {
    if (state.isStreaming) return;
    try {
      const data = await apiJson(`/api/conversations/${encodeURIComponent(conversationId)}`, {
        method: "DELETE",
      });
      state.conversations = data.conversations;
      const nextId = state.conversations[0]?.id;
      if (nextId) {
        await selectConversation(nextId);
      }
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  // =========================================================================
  // Streaming Chat Execution (SSE)
  // =========================================================================

  function setStreamingUi(active) {
    state.isStreaming = active;
    el.sendBtn.disabled = active;
    el.stopStreamBtn.hidden = !active;
  }

  async function sendChatMessage(rawText) {
    const message = String(rawText || "").trim();
    if (!message || state.isStreaming) return;

    el.chatInput.value = "";
    el.chatInput.style.height = "auto";
    el.welcomeHero.hidden = true;

    const userMsg = { role: "user", content: message };
    state.currentMessages.push(userMsg);
    appendMessageToDom(userMsg);

    const assistantDom = appendMessageToDom({
      role: "assistant",
      content: "",
      model: state.activeModel,
      tool_events: [],
    });
    const toolsStack = assistantDom.bubble.querySelector(".tools-stack");
    const mdDiv = assistantDom.bubble.querySelector(".md-content");
    mdDiv.innerHTML = `<p style="color: var(--text-muted)">${escapeHtml(t("connectingModel"))}</p>`;
    scrollToBottom();

    const abortCtrl = new AbortController();
    state.streamAbortController = abortCtrl;
    setStreamingUi(true);

    let accumulatedText = "";
    const toolCardsById = new Map();
    const completedToolEvents = [];

    try {
      const resp = await fetch("/api/chat/stream", {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({
          conversation_id: state.currentConversationId,
          provider_id: state.activeProviderId,
          model: state.activeModel,
          language: state.language,
          safe_mode: state.safeMode,
          message,
        }),
        signal: abortCtrl.signal,
      });

      if (!resp.ok || !resp.body) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.error || `HTTP ${resp.status}`);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const frames = buffer.split("\n\n");
        buffer = frames.pop() || "";

        for (const frame of frames) {
          const dataLine = frame
            .split("\n")
            .find((ln) => ln.startsWith("data: "));
          if (!dataLine) continue;

          let ev;
          try {
            ev = JSON.parse(dataLine.slice(6));
          } catch {
            continue;
          }

          if (ev.type === "session_meta") {
            state.currentConversationId = ev.conversation_id;
          } else if (ev.type === "tool_start") {
            if (!accumulatedText) mdDiv.innerHTML = "";
            const card = createToolCardElement(ev, true);
            toolsStack.appendChild(card);
            toolCardsById.set(ev.id, card);
            scrollToBottom();
          } else if (ev.type === "tool_confirm_required") {
            const card = toolCardsById.get(ev.id);
            if (card) {
              attachSafeModeConfirmationBar(card, ev);
              scrollToBottom();
            }
          } else if (ev.type === "tool_end") {
            completedToolEvents.push(ev);
            const existing = toolCardsById.get(ev.id);
            const updatedCard = createToolCardElement(ev, false);
            if (existing && existing.parentNode) {
              existing.parentNode.replaceChild(updatedCard, existing);
            } else {
              toolsStack.appendChild(updatedCard);
            }
            toolCardsById.set(ev.id, updatedCard);
            scrollToBottom();
          } else if (ev.type === "text_delta") {
            accumulatedText += ev.delta || "";
            mdDiv.innerHTML = renderMarkdown(accumulatedText);
            scrollToBottom();
          } else if (ev.type === "turn_complete") {
            accumulatedText = ev.content || accumulatedText;
            mdDiv.innerHTML = renderMarkdown(accumulatedText);
            state.currentMessages.push({
              role: "assistant",
              content: accumulatedText,
              model: state.activeModel,
              tool_events: completedToolEvents,
            });
            refreshReaperStatus(false);
          } else if (ev.type === "conversation_saved") {
            const listData = await apiJson("/api/conversations");
            state.conversations = listData.conversations;
            renderConversationsSidebar();
          } else if (ev.type === "error") {
            mdDiv.innerHTML = `<div class="error-callout">${renderMarkdown(ev.error || t("statusError"))}</div>`;
          }
        }
      }
    } catch (err) {
      if (err.name === "AbortError") {
        mdDiv.innerHTML = renderMarkdown(accumulatedText + "\n\n" + t("abortedMsg"));
      } else {
        mdDiv.innerHTML = `<div class="error-callout">${escapeHtml(err.message)}</div>`;
      }
    } finally {
      state.streamAbortController = null;
      setStreamingUi(false);
      scrollToBottom();
    }
  }

  // =========================================================================
  // Voice Push-to-Talk (Web Speech API)
  // =========================================================================

  function toggleVoiceRecognition() {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      showToast(t("voiceUnsupported"), "err");
      return;
    }

    if (state.isListeningVoice && state.speechRecognizer) {
      state.speechRecognizer.stop();
      return;
    }

    const rec = new SpeechRec();
    rec.lang = SPEECH_LANG_MAP[state.language] || state.language || "pt-BR";
    rec.interimResults = true;
    rec.continuous = false;

    const baseText = el.chatInput.value ? el.chatInput.value.trim() + " " : "";

    rec.onstart = () => {
      state.isListeningVoice = true;
      el.voiceInputBtn.classList.add("listening");
      showToast(t("voiceListening"));
    };

    rec.onresult = (event) => {
      let transcript = "";
      for (let i = 0; i < event.results.length; i++) {
        transcript += event.results[i][0].transcript;
      }
      el.chatInput.value = baseText + transcript;
      el.chatInput.style.height = "auto";
      el.chatInput.style.height = `${Math.min(el.chatInput.scrollHeight, 180)}px`;
    };

    rec.onerror = (event) => {
      showToast(`🎙️ ${event.error}`, "err");
    };

    rec.onend = () => {
      state.isListeningVoice = false;
      el.voiceInputBtn.classList.remove("listening");
      state.speechRecognizer = null;
      el.chatInput.focus();
    };

    state.speechRecognizer = rec;
    rec.start();
  }

  // =========================================================================
  // Third-Party API Manager Modal & Auto Model Discovery
  // =========================================================================

  function renderModalProviderList() {
    el.providerListContainer.innerHTML = "";
    for (const p of state.providers) {
      const btn = document.createElement("button");
      btn.type = "button";
      const isSelected = !state.isNewCustomDraft && p.id === state.selectedModalProviderId;
      btn.className = `provider-item ${isSelected ? "selected" : ""}`;

      const left = document.createElement("div");
      left.className = "provider-item-left";

      const dot = document.createElement("span");
      dot.className = `prov-dot ${p.configured ? "ready" : ""}`;

      const nameSpan = document.createElement("span");
      nameSpan.className = "prov-item-name";
      nameSpan.textContent = p.name;

      left.appendChild(dot);
      left.appendChild(nameSpan);

      const badge = document.createElement("span");
      badge.className = "prov-badge";
      badge.textContent = p.badge || (p.builtin ? "Native" : "3P");

      btn.appendChild(left);
      btn.appendChild(badge);
      btn.addEventListener("click", () => loadProviderIntoForm(p.id));
      el.providerListContainer.appendChild(btn);
    }
  }

  function loadProviderIntoForm(providerId) {
    const prov = state.providers.find((p) => p.id === providerId);
    if (!prov) return;

    state.isNewCustomDraft = false;
    state.selectedModalProviderId = prov.id;
    el.providerTestResult.hidden = true;

    el.provIdInput.value = prov.id;
    el.provNameInput.value = prov.name;
    el.provNameInput.readOnly = Boolean(prov.builtin);
    el.provProtocolSelect.value = prov.protocol;
    el.provBaseUrlInput.value = prov.base_url;
    el.provDocsHint.textContent = prov.docs_hint || "";
    el.provApiKeyInput.value = "";
    el.provApiKeyInput.type = "password";
    el.toggleKeyVisBtn.textContent = t("btnShow");

    if (prov.has_api_key) {
      const originLabel = prov.key_source === "env" ? t("keyEnvOrigin") : t("keySavedOrigin");
      el.savedKeyBadge.textContent = `✓ ${originLabel}: ${prov.masked_api_key}`;
    } else {
      el.savedKeyBadge.textContent = prov.requires_api_key ? t("keyNoneSaved") : t("keyLocalNoKey");
    }

    el.provRequiresKeyCheck.checked = Boolean(prov.requires_api_key);
    el.provDefaultModelInput.value = prov.default_model || "";
    el.provModelsListInput.value = (prov.models || []).join(", ");
    const hasHeaders = prov.extra_headers && Object.keys(prov.extra_headers).length > 0;
    el.provExtraHeadersInput.value = hasHeaders ? JSON.stringify(prov.extra_headers) : "";
    el.customSystemPromptInput.value = state.customSystemInstructions || "";

    el.deleteProviderBtn.textContent = prov.builtin ? t("btnClearKey") : t("btnDeleteApi");
    el.deleteProviderBtn.hidden = Boolean(prov.builtin && !prov.has_api_key);

    renderModalProviderList();
  }

  function prepareNewCustomApiDraft() {
    state.isNewCustomDraft = true;
    state.selectedModalProviderId = null;
    el.providerTestResult.hidden = true;

    el.provIdInput.value = "";
    el.provNameInput.value = "";
    el.provNameInput.readOnly = false;
    el.provProtocolSelect.value = "openai";
    el.provBaseUrlInput.value = "https://";
    el.provDocsHint.textContent = "";
    el.provApiKeyInput.value = "";
    el.savedKeyBadge.textContent = t("keyNewThirdParty");
    el.provRequiresKeyCheck.checked = true;
    el.provDefaultModelInput.value = "";
    el.provModelsListInput.value = "";
    el.provExtraHeadersInput.value = "";
    el.deleteProviderBtn.hidden = true;

    renderModalProviderList();
    el.provNameInput.focus();
  }

  function parseExtraHeadersField() {
    const raw = el.provExtraHeadersInput.value.trim();
    if (!raw) return {};
    try {
      const parsed = JSON.parse(raw);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        throw new Error("Invalid JSON object");
      }
      return parsed;
    } catch {
      throw new Error('JSON inválido em Headers HTTP Extras. Ex: {"X-Header": "value"}');
    }
  }

  function openApiModal(targetProviderId = null) {
    const pid = targetProviderId || state.activeProviderId || state.providers[0]?.id;
    if (pid) {
      loadProviderIntoForm(pid);
    } else {
      prepareNewCustomApiDraft();
    }
    el.apiModal.showModal();
  }

  // =========================================================================
  // Event Listeners
  // =========================================================================

  function bindEvents() {
    el.sidebarToggleBtn.addEventListener("click", () => {
      el.sidebar.classList.toggle("collapsed");
    });

    // Safe Mode toggle
    el.safeModeBtn.addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/settings/safe-mode", {
          method: "POST",
          body: JSON.stringify({ safe_mode: !state.safeMode }),
        });
        state.safeMode = Boolean(res.safe_mode);
        syncToggleButtonsUi();
        showToast(state.safeMode ? t("safeModeOnToast") : t("safeModeOffToast"));
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    // Pin Window Always-on-Top toggle
    el.pinWindowBtn.addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/window/pin", {
          method: "POST",
          body: JSON.stringify({ pinned: !state.pinned }),
        });
        state.pinned = Boolean(res.pinned);
        syncToggleButtonsUi();
        showToast(state.pinned ? t("pinOnToast") : t("pinOffToast"));
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    // Top-right language switcher
    el.langMenuBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      toggleLanguageMenu();
    });

    document.addEventListener("click", (ev) => {
      if (!el.langSwitcher.contains(ev.target)) {
        closeLanguageMenu();
      }
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && !el.langDropdownMenu.hidden) {
        closeLanguageMenu();
      }
    });

    el.reaperStatusPill.addEventListener("click", () => refreshReaperStatus(true));
    el.newChatBtn.addEventListener("click", createNewConversation);

    el.openApiModalBtn.addEventListener("click", () => openApiModal());
    el.bannerConfigBtn.addEventListener("click", () => openApiModal());
    el.closeApiModalBtn.addEventListener("click", () => el.apiModal.close());
    el.addCustomApiBtn.addEventListener("click", prepareNewCustomApiDraft);

    [el.apiModal, el.toolsModal].forEach((dlg) => {
      dlg.addEventListener("click", (ev) => {
        if (ev.target === dlg) dlg.close();
      });
    });

    el.toggleKeyVisBtn.addEventListener("click", () => {
      const isPwd = el.provApiKeyInput.type === "password";
      el.provApiKeyInput.type = isPwd ? "text" : "password";
      el.toggleKeyVisBtn.textContent = isPwd ? t("btnHide") : t("btnShow");
    });

    el.quickProviderSelect.addEventListener("change", async () => {
      const pid = el.quickProviderSelect.value;
      const prov = state.providers.find((p) => p.id === pid);
      if (!prov) return;
      try {
        const res = await apiJson("/api/providers/active", {
          method: "POST",
          body: JSON.stringify({ provider_id: pid, model: prov.default_model }),
        });
        state.activeProviderId = res.active.active_provider_id;
        state.activeModel = res.active.active_model;
        renderQuickSelectors();
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    el.quickModelSelect.addEventListener("change", async () => {
      const model = el.quickModelSelect.value;
      try {
        const res = await apiJson("/api/providers/active", {
          method: "POST",
          body: JSON.stringify({ provider_id: state.activeProviderId, model }),
        });
        state.activeModel = res.active.active_model;
        renderQuickSelectors();
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    // Auto-Discover Models button in API Modal
    el.fetchModelsBtn.addEventListener("click", async () => {
      el.providerTestResult.hidden = false;
      el.providerTestResult.className = "test-result-box";
      el.providerTestResult.textContent = t("fetchingModels");
      el.fetchModelsBtn.disabled = true;

      try {
        const extraHeaders = parseExtraHeadersField();
        const resp = await fetch("/api/providers/models", {
          method: "POST",
          headers: authHeaders(),
          body: JSON.stringify({
            provider_id: el.provIdInput.value.trim(),
            name: el.provNameInput.value.trim(),
            protocol: el.provProtocolSelect.value,
            base_url: el.provBaseUrlInput.value.trim(),
            api_key: el.provApiKeyInput.value.trim(),
            requires_api_key: el.provRequiresKeyCheck.checked,
            extra_headers: extraHeaders,
          }),
        });
        const data = await resp.json();
        if (data.ok && Array.isArray(data.models)) {
          el.provModelsListInput.value = data.models.join(", ");
          if (!el.provDefaultModelInput.value.trim() && data.models[0]) {
            el.provDefaultModelInput.value = data.models[0];
          }
          el.providerTestResult.className = "test-result-box success";
          el.providerTestResult.textContent = t("modelsLoadedFmt", { count: data.count });
        } else {
          el.providerTestResult.className = "test-result-box error";
          el.providerTestResult.textContent = `❌ ${data.error || "Falha ao listar modelos"}`;
        }
      } catch (err) {
        el.providerTestResult.className = "test-result-box error";
        el.providerTestResult.textContent = `❌ ${err.message}`;
      } finally {
        el.fetchModelsBtn.disabled = false;
      }
    });

    // Test Connection button
    el.testProviderBtn.addEventListener("click", async () => {
      el.providerTestResult.hidden = false;
      el.providerTestResult.className = "test-result-box";
      el.providerTestResult.textContent = t("testingConn");
      el.testProviderBtn.disabled = true;

      try {
        const extraHeaders = parseExtraHeadersField();
        const resp = await fetch("/api/providers/test", {
          method: "POST",
          headers: authHeaders(),
          body: JSON.stringify({
            provider_id: el.provIdInput.value.trim(),
            name: el.provNameInput.value.trim(),
            protocol: el.provProtocolSelect.value,
            base_url: el.provBaseUrlInput.value.trim(),
            model: el.provDefaultModelInput.value.trim(),
            api_key: el.provApiKeyInput.value.trim(),
            requires_api_key: el.provRequiresKeyCheck.checked,
            extra_headers: extraHeaders,
          }),
        });
        const data = await resp.json();
        if (data.ok) {
          el.providerTestResult.className = "test-result-box success";
          el.providerTestResult.textContent = t("testSuccessFmt", {
            model: data.model,
            ms: data.latency_ms,
            reply: data.reply,
          });
        } else {
          el.providerTestResult.className = "test-result-box error";
          el.providerTestResult.textContent = t("testFailFmt", { error: data.error });
        }
      } catch (err) {
        el.providerTestResult.className = "test-result-box error";
        el.providerTestResult.textContent = `❌ ${err.message}`;
      } finally {
        el.testProviderBtn.disabled = false;
      }
    });

    el.providerForm.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        const extraHeaders = parseExtraHeadersField();
        const payload = {
          id: el.provIdInput.value.trim() || undefined,
          name: el.provNameInput.value.trim(),
          protocol: el.provProtocolSelect.value,
          base_url: el.provBaseUrlInput.value.trim(),
          api_key: el.provApiKeyInput.value.trim(),
          requires_api_key: el.provRequiresKeyCheck.checked,
          default_model: el.provDefaultModelInput.value.trim(),
          models: el.provModelsListInput.value.trim(),
          extra_headers: extraHeaders,
          set_active: true,
        };
        const res = await apiJson("/api/providers", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        state.providers = res.providers;
        state.activeProviderId = res.active.active_provider_id;
        state.activeModel = res.active.active_model;

        const sysNotes = el.customSystemPromptInput.value;
        const activeRes = await apiJson("/api/providers/active", {
          method: "POST",
          body: JSON.stringify({
            provider_id: state.activeProviderId,
            model: state.activeModel,
            custom_system_instructions: sysNotes,
          }),
        });
        state.customSystemInstructions = activeRes.active.custom_system_instructions || "";

        renderQuickSelectors();
        loadProviderIntoForm(res.provider.id);
        showToast(t("toastApiSavedFmt", { name: res.provider.name }));
        el.apiModal.close();
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    el.deleteProviderBtn.addEventListener("click", async () => {
      const pid = el.provIdInput.value.trim();
      if (!pid) return;
      try {
        const res = await apiJson(`/api/providers/${encodeURIComponent(pid)}`, {
          method: "DELETE",
        });
        state.providers = res.providers;
        state.activeProviderId = res.active.active_provider_id;
        state.activeModel = res.active.active_model;
        renderQuickSelectors();
        loadProviderIntoForm(state.activeProviderId);
        showToast(t("toastConfigRemoved"));
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    // Quick transport / undo buttons
    document.querySelectorAll("[data-quick-action]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const action = btn.dataset.quickAction;
        try {
          await apiJson("/api/reaper/quick-action", {
            method: "POST",
            body: JSON.stringify({ action }),
          });
          showToast(t("toastQuickCmdFmt", { action }));
          refreshReaperStatus(false);
        } catch (err) {
          showToast(`REAPER: ${err.message}`, "err");
        }
      });
    });

    // A/B Mix Snapshot Comparator buttons
    document.querySelectorAll("[data-snap-op]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const action = btn.dataset.snapOp;
        const name = btn.dataset.snapName;
        try {
          await apiJson("/api/reaper/snapshots", {
            method: "POST",
            body: JSON.stringify({ action, name }),
          });
          showToast(
            action === "save"
              ? t("snapSavedFmt", { name })
              : t("snapLoadedFmt", { name })
          );
        } catch (err) {
          showToast(`REAPER: ${err.message}`, "err");
        }
      });
    });

    // Install Bridge + Optional Autostart (__startup.lua)
    el.installBridgeBtn.addEventListener("click", async () => {
      try {
        const enableAutostart = Boolean(el.autostartBridgeCheck?.checked);
        const res = await apiJson("/api/reaper/install-bridge", {
          method: "POST",
          body: JSON.stringify({ enable_autostart: enableAutostart }),
        });
        showToast(t("toastBridgeInstalled"));
        alert(`${t("toastBridgeInstalled")}\n\n${res.installed_script}\n\n${res.instructions}`);
        refreshReaperStatus(false);
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    // Export Technical Mix Report (.md)
    el.exportReportBtn.addEventListener("click", () => {
      if (!state.currentConversationId) return;
      const url = `/api/conversations/${encodeURIComponent(state.currentConversationId)}/export?token=${encodeURIComponent(SESSION_TOKEN)}`;
      const a = document.createElement("a");
      a.href = url;
      a.download = "";
      document.body.appendChild(a);
      a.click();
      a.remove();
    });

    el.openToolsModalBtn.addEventListener("click", () => {
      el.toolsCatalogList.innerHTML = "";
      for (const tItem of state.tools) {
        const card = document.createElement("div");
        card.className = "catalog-tool-item";
        const nameDiv = document.createElement("div");
        nameDiv.className = "catalog-tool-name";
        nameDiv.textContent = tItem.name;
        const descDiv = document.createElement("div");
        descDiv.className = "catalog-tool-desc";
        descDiv.textContent = tItem.description;
        card.appendChild(nameDiv);
        card.appendChild(descDiv);
        el.toolsCatalogList.appendChild(card);
      }
      el.toolsModal.showModal();
    });
    el.closeToolsModalBtn.addEventListener("click", () => el.toolsModal.close());

    document.querySelectorAll(".starter-card").forEach((card) => {
      card.addEventListener("click", () => {
        const prompt = card.dataset.prompt;
        if (prompt) sendChatMessage(prompt);
      });
    });

    el.voiceInputBtn.addEventListener("click", toggleVoiceRecognition);

    el.chatInput.addEventListener("input", () => {
      el.chatInput.style.height = "auto";
      el.chatInput.style.height = `${Math.min(el.chatInput.scrollHeight, 180)}px`;
    });

    el.chatInput.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) {
        ev.preventDefault();
        sendChatMessage(el.chatInput.value);
      }
    });

    el.chatForm.addEventListener("submit", (ev) => {
      ev.preventDefault();
      sendChatMessage(el.chatInput.value);
    });

    el.stopStreamBtn.addEventListener("click", () => {
      if (state.streamAbortController) {
        state.streamAbortController.abort();
      }
    });
  }

  // =========================================================================
  // Bootstrap Application
  // =========================================================================

  async function init() {
    bindEvents();
    try {
      const data = await apiJson("/api/bootstrap");
      state.providers = data.providers || [];
      state.activeProviderId = data.active.active_provider_id;
      state.activeModel = data.active.active_model;
      state.language = data.language || data.active.language || "pt-BR";
      state.safeMode = Boolean(data.safe_mode ?? true);
      state.pinned = Boolean(data.pinned ?? false);
      state.customSystemInstructions = data.active.custom_system_instructions || "";
      state.conversations = data.conversations || [];
      state.tools = data.tools || [];
      state.lastReaperSummary = data.reaper;

      el.toolsCountBadge.textContent = `${data.tools_count || 28} MCP`;
      if (el.autostartBridgeCheck && data.reaper?.autostart_enabled !== undefined) {
        el.autostartBridgeCheck.checked = Boolean(data.reaper.autostart_enabled || !data.reaper.bridge_installed);
      }

      syncToggleButtonsUi();
      applyTranslationsToDom();
      renderQuickSelectors();

      if (state.conversations.length > 0) {
        await selectConversation(state.conversations[0].id);
      } else {
        renderConversationsSidebar();
        renderCurrentMessages();
      }
    } catch (err) {
      showToast(`Rea Ai Plus: ${err.message}`, "err");
    }

    setInterval(() => refreshReaperStatus(false), 6000);
  }

  init();
})();
