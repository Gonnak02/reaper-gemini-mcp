"""Persistent local storage for Rea Ai Plus providers, encrypted API keys, and chat sessions."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import uuid
from typing import Any


VALID_PROTOCOLS = {"openai", "gemini", "anthropic"}

SUPPORTED_LANGUAGES: dict[str, str] = {
    "pt-BR": "Português (Brasil)",
    "en-US": "English (US)",
    "es": "Español",
    "ru": "Русский",
    "ja": "日本語",
    "ko": "한국어",
    "zh-CN": "简体中文",
    "de": "Deutsch",
}
DEFAULT_LANGUAGE = "pt-BR"


def default_app_data_dir() -> Path:
    """Return user-local data directory for Rea Ai Plus."""
    override = os.environ.get("REA_AI_PLUS_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "ReaAiPlus"
    return Path.home() / ".config" / "rea-ai-plus"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _protect_secret(plain: str) -> str:
    """Encrypt secret locally using Windows DPAPI when available, with base64 fallback."""
    if not plain:
        return ""
    try:
        import win32crypt  # type: ignore[import-untyped]

        blob = win32crypt.CryptProtectData(plain.encode("utf-8"), "ReaAiPlus", None, None, None, 0)
        return "dpapi:" + base64.b64encode(blob).decode("ascii")
    except Exception:
        return "b64:" + base64.b64encode(plain.encode("utf-8")).decode("ascii")


def _unprotect_secret(stored: str) -> str:
    """Decrypt locally protected secret."""
    if not stored:
        return ""
    if stored.startswith("dpapi:"):
        try:
            import win32crypt  # type: ignore[import-untyped]

            raw = base64.b64decode(stored[len("dpapi:") :])
            _, decrypted = win32crypt.CryptUnprotectData(raw, None, None, None, 0)
            return decrypted.decode("utf-8")
        except Exception:
            return ""
    if stored.startswith("b64:"):
        try:
            return base64.b64decode(stored[len("b64:") :]).decode("utf-8")
        except Exception:
            return ""
    return stored


def mask_api_key(key: str) -> str:
    """Return safe masked representation of an API key for UI display."""
    clean = (key or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "••••••••"
    return f"{clean[:4]}••••••••{clean[-4:]}"


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


BUILTIN_PROVIDERS: list[dict[str, Any]] = [
    {
        "id": "gemini",
        "name": "Google Gemini",
        "protocol": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "default_model": "gemini-2.5-flash",
        "models": [
            "gemini-2.5-flash",
            "gemini-2.5-pro",
            "gemini-3-flash-preview",
            "gemini-3.1-pro-preview",
        ],
        "env_var": "GEMINI_API_KEY",
        "requires_api_key": True,
        "builtin": True,
        "badge": "Google",
        "docs_hint": "Chave gratuita ou paga do Google AI Studio (aistudio.google.com)",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "protocol": "openai",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4.1",
        "models": ["gpt-4.1", "gpt-4.1-mini", "gpt-4o", "gpt-4o-mini", "o4-mini"],
        "env_var": "OPENAI_API_KEY",
        "requires_api_key": True,
        "builtin": True,
        "badge": "OpenAI",
        "docs_hint": "API oficial da OpenAI (platform.openai.com)",
    },
    {
        "id": "anthropic",
        "name": "Anthropic Claude",
        "protocol": "anthropic",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-20250514",
        "models": [
            "claude-sonnet-4-20250514",
            "claude-3-7-sonnet-latest",
            "claude-3-5-haiku-latest",
        ],
        "env_var": "ANTHROPIC_API_KEY",
        "requires_api_key": True,
        "builtin": True,
        "badge": "Anthropic",
        "docs_hint": "API oficial Anthropic Messages (console.anthropic.com)",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter (Terceiros / +300 Modelos)",
        "protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "anthropic/claude-sonnet-4",
        "models": [
            "anthropic/claude-sonnet-4",
            "google/gemini-2.5-pro",
            "google/gemini-2.5-flash",
            "deepseek/deepseek-chat-v3-0324",
            "openai/gpt-4.1",
            "meta-llama/llama-3.3-70b-instruct",
        ],
        "env_var": "OPENROUTER_API_KEY",
        "requires_api_key": True,
        "builtin": True,
        "badge": "Gateway",
        "docs_hint": "Acesse centenas de modelos de terceiros com uma única chave (openrouter.ai)",
    },
    {
        "id": "groq",
        "name": "Groq Cloud (Ultra-Rápido)",
        "protocol": "openai",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "models": [
            "llama-3.3-70b-versatile",
            "qwen/qwen3-32b",
            "llama-3.1-8b-instant",
        ],
        "env_var": "GROQ_API_KEY",
        "requires_api_key": True,
        "builtin": True,
        "badge": "Terceiros",
        "docs_hint": "Inferência rápida compatível com OpenAI (console.groq.com)",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "protocol": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "env_var": "DEEPSEEK_API_KEY",
        "requires_api_key": True,
        "builtin": True,
        "badge": "Terceiros",
        "docs_hint": "API oficial DeepSeek V3 / R1 (platform.deepseek.com)",
    },
    {
        "id": "xai",
        "name": "xAI (Grok)",
        "protocol": "openai",
        "base_url": "https://api.x.ai/v1",
        "default_model": "grok-3-mini",
        "models": ["grok-3", "grok-3-mini"],
        "env_var": "XAI_API_KEY",
        "requires_api_key": True,
        "builtin": True,
        "badge": "Terceiros",
        "docs_hint": "API compatível com OpenAI da xAI (console.x.ai)",
    },
    {
        "id": "ollama",
        "name": "Ollama / LM Studio (IA Local)",
        "protocol": "openai",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5:14b",
        "models": ["qwen2.5:14b", "qwen2.5:7b", "llama3.1:8b", "mistral-nemo"],
        "env_var": "",
        "requires_api_key": False,
        "builtin": True,
        "badge": "Local",
        "docs_hint": "Modelos locais sem custo de API (Ollama :11434 ou LM Studio :1234/v1)",
    },
]


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or f"custom-{uuid.uuid4().hex[:6]}"


class AppStorage:
    """Manages provider configurations, encrypted keys, and chat conversations."""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else default_app_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings_file = self.data_dir / "settings.json"
        self.conversations_file = self.data_dir / "conversations.json"
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        if not self.settings_file.exists():
            providers = {}
            for preset in BUILTIN_PROVIDERS:
                p_copy = dict(preset)
                p_copy["encrypted_api_key"] = ""
                p_copy["extra_headers"] = {}
                providers[preset["id"]] = p_copy

            initial = {
                "active_provider_id": "gemini",
                "active_model": "gemini-2.5-flash",
                "language": DEFAULT_LANGUAGE,
                "safe_mode": True,
                "custom_system_instructions": "",
                "providers": providers,
            }
            _atomic_write_json(self.settings_file, initial)

        if not self.conversations_file.exists():
            _atomic_write_json(self.conversations_file, {"conversations": []})

    def _load_settings(self) -> dict[str, Any]:
        self._ensure_initialized()
        raw = json.loads(self.settings_file.read_text(encoding="utf-8"))
        providers = raw.setdefault("providers", {})
        changed = False
        for preset in BUILTIN_PROVIDERS:
            if preset["id"] not in providers:
                p_copy = dict(preset)
                p_copy["encrypted_api_key"] = ""
                p_copy["extra_headers"] = {}
                providers[preset["id"]] = p_copy
                changed = True
        if changed:
            _atomic_write_json(self.settings_file, raw)
        return raw

    def _save_settings(self, data: dict[str, Any]) -> None:
        _atomic_write_json(self.settings_file, data)

    def resolve_api_key(self, provider_record: dict[str, Any]) -> str:
        """Resolve stored API key first, falling back to configured environment variable."""
        stored = _unprotect_secret(provider_record.get("encrypted_api_key", ""))
        if stored.strip():
            return stored.strip()
        env_var = provider_record.get("env_var") or ""
        if env_var:
            return os.environ.get(env_var, "").strip()
        return ""

    def _serialize_provider_public(self, record: dict[str, Any]) -> dict[str, Any]:
        resolved_key = self.resolve_api_key(record)
        stored_direct = bool(_unprotect_secret(record.get("encrypted_api_key", "")).strip())
        from_env = bool(resolved_key and not stored_direct)
        requires_key = bool(record.get("requires_api_key", True))
        return {
            "id": record["id"],
            "name": record["name"],
            "protocol": record["protocol"],
            "base_url": record["base_url"],
            "default_model": record["default_model"],
            "models": list(record.get("models") or [record["default_model"]]),
            "requires_api_key": requires_key,
            "builtin": bool(record.get("builtin", False)),
            "badge": record.get("badge") or ("Nativo" if record.get("builtin") else "Terceiros"),
            "docs_hint": record.get("docs_hint") or "API compatível configurada pelo usuário",
            "has_api_key": bool(resolved_key),
            "key_source": "saved" if stored_direct else ("env" if from_env else "none"),
            "masked_api_key": mask_api_key(resolved_key),
            "configured": (not requires_key) or bool(resolved_key),
            "extra_headers": dict(record.get("extra_headers") or {}),
        }

    def list_providers(self) -> list[dict[str, Any]]:
        data = self._load_settings()
        providers = data.get("providers", {})
        builtin_ids = [p["id"] for p in BUILTIN_PROVIDERS if p["id"] in providers]
        custom_ids = [pid for pid in providers if pid not in builtin_ids]
        ordered = builtin_ids + custom_ids
        return [self._serialize_provider_public(providers[pid]) for pid in ordered]

    def get_active_selection(self) -> dict[str, Any]:
        data = self._load_settings()
        providers = data.get("providers", {})
        pid = data.get("active_provider_id", "gemini")
        if pid not in providers:
            pid = next(iter(providers.keys()), "gemini")
        provider = providers[pid]
        model = data.get("active_model") or provider.get("default_model") or ""
        lang = data.get("language") or DEFAULT_LANGUAGE
        if lang not in SUPPORTED_LANGUAGES:
            lang = DEFAULT_LANGUAGE
        return {
            "active_provider_id": pid,
            "active_model": model,
            "language": lang,
            "safe_mode": bool(data.get("safe_mode", True)),
            "custom_system_instructions": data.get("custom_system_instructions", ""),
        }

    def set_safe_mode(self, enabled: bool) -> bool:
        data = self._load_settings()
        data["safe_mode"] = bool(enabled)
        self._save_settings(data)
        return bool(data["safe_mode"])

    def set_language(self, language: str) -> str:
        code = (language or "").strip()
        if code not in SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Idioma inválido '{code}'. Suportados: {', '.join(SUPPORTED_LANGUAGES.keys())}"
            )
        data = self._load_settings()
        data["language"] = code
        self._save_settings(data)
        return code

    def set_active_selection(
        self,
        provider_id: str,
        model: str | None = None,
        custom_system_instructions: str | None = None,
    ) -> dict[str, Any]:
        data = self._load_settings()
        providers = data.get("providers", {})
        if provider_id not in providers:
            raise KeyError(f"Provedor '{provider_id}' não encontrado.")
        provider = providers[provider_id]
        chosen_model = (model or "").strip() or provider["default_model"]
        if chosen_model not in provider.get("models", []):
            provider.setdefault("models", []).insert(0, chosen_model)
        data["active_provider_id"] = provider_id
        data["active_model"] = chosen_model
        if custom_system_instructions is not None:
            data["custom_system_instructions"] = custom_system_instructions.strip()
        self._save_settings(data)
        return self.get_active_selection()

    def get_provider_runtime_config(
        self,
        provider_id: str | None = None,
        model_override: str | None = None,
    ) -> dict[str, Any]:
        """Return full decrypted runtime credentials for LLM execution."""
        data = self._load_settings()
        providers = data.get("providers", {})
        pid = provider_id or data.get("active_provider_id", "gemini")
        if pid not in providers:
            raise KeyError(f"Provedor '{pid}' não encontrado.")
        rec = providers[pid]
        model = (model_override or "").strip()
        if not model:
            if pid == data.get("active_provider_id"):
                model = data.get("active_model") or rec["default_model"]
            else:
                model = rec["default_model"]
        lang = data.get("language") or DEFAULT_LANGUAGE
        if lang not in SUPPORTED_LANGUAGES:
            lang = DEFAULT_LANGUAGE
        return {
            "id": rec["id"],
            "name": rec["name"],
            "protocol": rec["protocol"],
            "base_url": rec["base_url"].rstrip("/"),
            "model": model,
            "api_key": self.resolve_api_key(rec),
            "requires_api_key": bool(rec.get("requires_api_key", True)),
            "extra_headers": dict(rec.get("extra_headers") or {}),
            "language": lang,
            "safe_mode": bool(data.get("safe_mode", True)),
            "custom_system_instructions": data.get("custom_system_instructions", ""),
        }

    def upsert_provider(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create a new third-party API provider or update an existing provider."""
        data = self._load_settings()
        providers = data.setdefault("providers", {})

        raw_id = (payload.get("id") or "").strip()
        is_update = bool(raw_id and raw_id in providers)
        existing = providers.get(raw_id, {}) if is_update else {}

        name = (payload.get("name") or existing.get("name") or "").strip()
        if not name:
            raise ValueError("O nome da API/Provedor é obrigatório.")

        protocol = (payload.get("protocol") or existing.get("protocol") or "openai").strip().lower()
        if protocol not in VALID_PROTOCOLS:
            raise ValueError(f"Protocolo inválido '{protocol}'. Use: openai, gemini ou anthropic.")

        base_url = (payload.get("base_url") or existing.get("base_url") or "").strip().rstrip("/")
        if not base_url or not (base_url.startswith("http://") or base_url.startswith("https://")):
            raise ValueError("A Base URL deve começar com http:// ou https://.")

        models_raw = payload.get("models")
        if isinstance(models_raw, str):
            models = [m.strip() for m in re.split(r"[,;\n]+", models_raw) if m.strip()]
        elif isinstance(models_raw, list):
            models = [str(m).strip() for m in models_raw if str(m).strip()]
        else:
            models = list(existing.get("models") or [])

        default_model = (payload.get("default_model") or "").strip()
        if not default_model:
            default_model = models[0] if models else (existing.get("default_model") or "")
        if not default_model:
            raise ValueError("Informe pelo menos um modelo (ex: gpt-4.1, gemini-2.5-flash, deepseek-chat).")
        if default_model not in models:
            models.insert(0, default_model)

        if not is_update:
            base_slug = _slugify(raw_id or name)
            pid = base_slug
            idx = 2
            while pid in providers:
                pid = f"{base_slug}-{idx}"
                idx += 1
        else:
            pid = raw_id

        encrypted_key = existing.get("encrypted_api_key", "")
        if "api_key" in payload and payload["api_key"] is not None:
            new_key = str(payload["api_key"]).strip()
            if payload.get("clear_api_key") is True:
                encrypted_key = ""
            elif new_key:
                encrypted_key = _protect_secret(new_key)

        requires_api_key = payload.get("requires_api_key")
        if requires_api_key is None:
            requires_api_key = existing.get("requires_api_key", True)

        extra_headers = payload.get("extra_headers")
        if not isinstance(extra_headers, dict):
            extra_headers = dict(existing.get("extra_headers") or {})
        else:
            extra_headers = {
                str(k).strip(): str(v).strip()
                for k, v in extra_headers.items()
                if str(k).strip()
            }

        record = {
            "id": pid,
            "name": name,
            "protocol": protocol,
            "base_url": base_url,
            "default_model": default_model,
            "models": models,
            "env_var": existing.get("env_var", ""),
            "requires_api_key": bool(requires_api_key),
            "builtin": bool(existing.get("builtin", False)),
            "badge": existing.get("badge") or ("Terceiros" if not existing.get("builtin") else "Nativo"),
            "docs_hint": (payload.get("docs_hint") or existing.get("docs_hint") or "API de terceiros adicionada no Rea Ai Plus").strip(),
            "encrypted_api_key": encrypted_key,
            "extra_headers": extra_headers,
        }
        providers[pid] = record

        if payload.get("set_active"):
            data["active_provider_id"] = pid
            data["active_model"] = default_model

        self._save_settings(data)
        return self._serialize_provider_public(record)

    def delete_provider(self, provider_id: str) -> bool:
        """Delete a custom third-party provider (or clear saved key if builtin)."""
        data = self._load_settings()
        providers = data.get("providers", {})
        if provider_id not in providers:
            raise KeyError(f"Provedor '{provider_id}' não encontrado.")
        rec = providers[provider_id]
        if rec.get("builtin"):
            rec["encrypted_api_key"] = ""
            self._save_settings(data)
            return True

        del providers[provider_id]
        if data.get("active_provider_id") == provider_id:
            data["active_provider_id"] = "gemini"
            data["active_model"] = providers["gemini"]["default_model"]
        self._save_settings(data)
        return True

    # =========================================================================
    # Conversations Storage
    # =========================================================================

    def _load_conversations_raw(self) -> list[dict[str, Any]]:
        self._ensure_initialized()
        raw = json.loads(self.conversations_file.read_text(encoding="utf-8"))
        convs = raw.get("conversations", [])
        return convs if isinstance(convs, list) else []

    def _save_conversations_raw(self, conversations: list[dict[str, Any]]) -> None:
        _atomic_write_json(self.conversations_file, {"conversations": conversations})

    def list_conversations(self) -> list[dict[str, Any]]:
        convs = self._load_conversations_raw()
        convs.sort(key=lambda c: c.get("updated_at", ""), reverse=True)
        return [
            {
                "id": c["id"],
                "title": c.get("title") or "Nova Sessão REAPER",
                "created_at": c.get("created_at", ""),
                "updated_at": c.get("updated_at", ""),
                "message_count": len(c.get("messages", [])),
                "provider_id": c.get("provider_id", ""),
                "model": c.get("model", ""),
            }
            for c in convs
        ]

    def create_conversation(self, title: str = "Nova Sessão REAPER") -> dict[str, Any]:
        convs = self._load_conversations_raw()
        now = _now_iso()
        sel = self.get_active_selection()
        conv = {
            "id": uuid.uuid4().hex[:12],
            "title": (title or "Nova Sessão REAPER").strip(),
            "created_at": now,
            "updated_at": now,
            "provider_id": sel["active_provider_id"],
            "model": sel["active_model"],
            "messages": [],
        }
        convs.insert(0, conv)
        self._save_conversations_raw(convs)
        return conv

    def get_conversation(self, conversation_id: str) -> dict[str, Any]:
        convs = self._load_conversations_raw()
        for conv in convs:
            if conv["id"] == conversation_id:
                return conv
        raise KeyError(f"Conversa '{conversation_id}' não encontrada.")

    def rename_conversation(self, conversation_id: str, title: str) -> dict[str, Any]:
        convs = self._load_conversations_raw()
        for conv in convs:
            if conv["id"] == conversation_id:
                conv["title"] = (title or "Sessão REAPER").strip()[:80]
                conv["updated_at"] = _now_iso()
                self._save_conversations_raw(convs)
                return conv
        raise KeyError(f"Conversa '{conversation_id}' não encontrada.")

    def append_conversation_turn(
        self,
        conversation_id: str,
        user_message: str,
        assistant_message: str,
        tool_events: list[dict[str, Any]],
        provider_id: str,
        model: str,
    ) -> dict[str, Any]:
        convs = self._load_conversations_raw()
        now = _now_iso()
        for conv in convs:
            if conv["id"] == conversation_id:
                msgs = conv.setdefault("messages", [])
                if not msgs and conv.get("title") in ("Nova Sessão REAPER", "", None):
                    clean_title = re.sub(r"\s+", " ", user_message).strip()
                    conv["title"] = (clean_title[:48] + "…") if len(clean_title) > 48 else clean_title
                msgs.append(
                    {
                        "id": uuid.uuid4().hex[:10],
                        "role": "user",
                        "content": user_message,
                        "timestamp": now,
                    }
                )
                msgs.append(
                    {
                        "id": uuid.uuid4().hex[:10],
                        "role": "assistant",
                        "content": assistant_message,
                        "tool_events": tool_events,
                        "provider_id": provider_id,
                        "model": model,
                        "timestamp": now,
                    }
                )
                conv["provider_id"] = provider_id
                conv["model"] = model
                conv["updated_at"] = now
                self._save_conversations_raw(convs)
                return conv
        raise KeyError(f"Conversa '{conversation_id}' não encontrada.")

    def delete_conversation(self, conversation_id: str) -> bool:
        convs = self._load_conversations_raw()
        filtered = [c for c in convs if c["id"] != conversation_id]
        if len(filtered) == len(convs):
            raise KeyError(f"Conversa '{conversation_id}' não encontrada.")
        self._save_conversations_raw(filtered)
        return True

    def export_conversation_markdown(self, conversation_id: str) -> tuple[str, str]:
        """Generate a studio technical mix report (.md) for a conversation."""
        conv = self.get_conversation(conversation_id)
        title = conv.get("title") or "Sessão REAPER"
        slug = _slugify(title)[:40] or "mix-report"
        filename = f"rea-ai-plus-{slug}.md"

        lines: list[str] = [
            f"# Rea Ai Plus — Relatório Técnico de Sessão & Mixagem",
            "",
            f"- **Sessão:** {title}",
            f"- **ID:** `{conv['id']}`",
            f"- **Atualizado em:** {conv.get('updated_at', '')}",
            f"- **Provedor / Modelo:** `{conv.get('provider_id', '')}` / `{conv.get('model', '')}`",
            "",
            "---",
            "",
        ]

        messages = conv.get("messages") or []
        if not messages:
            lines.append("_Nenhuma mensagem registrada nesta sessão._")
        for idx, msg in enumerate(messages, start=1):
            role_label = "Produtor / Usuário" if msg.get("role") == "user" else f"Rea Ai Plus ({msg.get('model') or 'IA'})"
            lines.append(f"## {idx}. {role_label}")
            lines.append("")
            tool_events = msg.get("tool_events") or []
            if tool_events:
                lines.append("### Operações MCP Executadas no REAPER")
                for te in tool_events:
                    status_icon = "✅" if te.get("ok", True) else "❌"
                    lines.append(f"- {status_icon} **`{te.get('name')}`** — {te.get('preview', '')}")
                    args_json = json.dumps(te.get("arguments") or {}, ensure_ascii=False)
                    lines.append(f"  - Argumentos: `{args_json}`")
                lines.append("")
            content = (msg.get("content") or "").strip()
            if content:
                lines.append(content)
                lines.append("")
            lines.append("---")
            lines.append("")

        return filename, "\n".join(lines)
