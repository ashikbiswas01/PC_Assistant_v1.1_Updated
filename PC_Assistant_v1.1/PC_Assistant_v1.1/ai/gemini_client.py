"""
Gemini TEXT client for JARVIS ordinary chat.

Separate from Gemini Live (realtime audio).
Uses google-genai when installed and GEMINI_API_KEY is set.

Never pretends a request succeeded when it failed.
Never logs API keys.
Respects GEMINI_TEXT_ENABLED (config / env) — when false the
client is intentionally unavailable and never calls the API.
"""

from __future__ import annotations

import os
from typing import Any, Optional


def _env_flag(name: str, default: str = "false") -> bool:
    return (
        os.getenv(name, default).strip().lower()
        in {"1", "true", "yes", "on"}
    )


class GeminiClient:
    """Thin text-generation wrapper around Google Gemini."""

    DEFAULT_MODEL = "gemini-2.0-flash"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = 30.0,
        logger: Any = None,
    ) -> None:
        self.logger = logger
        self.api_key = (
            api_key
            or os.getenv("GEMINI_API_KEY", "")
        ).strip()
        self.model = (
            model
            or os.getenv("GEMINI_TEXT_MODEL", "")
            or self.DEFAULT_MODEL
        ).strip()
        self.timeout = float(timeout) if timeout else 30.0
        self._client = None
        self._init_error: Optional[str] = None

        # Master switch: Phase 2 keeps Gemini text disabled by default.
        # Prefer config value when importable; fall back to env.
        try:
            from config import GEMINI_TEXT_ENABLED as _cfg_enabled
            self._text_enabled = bool(_cfg_enabled)
        except Exception:
            self._text_enabled = _env_flag("GEMINI_TEXT_ENABLED", "false")

        if not self._text_enabled:
            self._init_error = "Gemini text disabled (GEMINI_TEXT_ENABLED=false)"
            return

        if not self.api_key:
            self._init_error = "GEMINI_API_KEY missing"
            return

        try:
            from google import genai  # type: ignore

            self._client = genai.Client(api_key=self.api_key)
        except ImportError:
            self._init_error = "google-genai package not installed"
            self._log_warning(self._init_error)
        except Exception as exc:
            self._init_error = f"Gemini client init failed: {type(exc).__name__}"
            self._log_warning(self._init_error)

    def _log_info(self, message: str) -> None:
        if self.logger and hasattr(self.logger, "info"):
            try:
                self.logger.info(message)
                return
            except Exception:
                pass
        # Silent if no logger

    def _log_warning(self, message: str) -> None:
        if self.logger and hasattr(self.logger, "warning"):
            try:
                self.logger.warning(message)
                return
            except Exception:
                pass

    def available(self) -> bool:
        return (
            bool(getattr(self, "_text_enabled", False))
            and self._client is not None
            and bool(self.api_key)
        )

    def generate(
        self,
        message: str,
        system_prompt: str = "",
        history: Optional[list[dict[str, str]]] = None,
    ) -> str:
        """
        Generate a text reply. Returns empty string on any failure.
        history items: {"role": "user"|"assistant", "content": "..."}
        Never calls the network when Gemini text is disabled.
        """
        if not self.available():
            return ""

        message = (message or "").strip()
        if not message:
            return ""

        try:
            from google.genai import types  # type: ignore

            contents: list[Any] = []

            # Fold prior turns into contents (user/model roles).
            for item in history or []:
                role = (item.get("role") or "").strip().lower()
                content = (item.get("content") or "").strip()
                if not content:
                    continue
                if role in {"user", "human"}:
                    contents.append(
                        types.Content(
                            role="user",
                            parts=[types.Part.from_text(text=content)],
                        )
                    )
                elif role in {"assistant", "model", "jarvis"}:
                    contents.append(
                        types.Content(
                            role="model",
                            parts=[types.Part.from_text(text=content)],
                        )
                    )

            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=message)],
                )
            )

            config_kwargs: dict[str, Any] = {
                "temperature": 0.85,
                "max_output_tokens": 1024,
            }
            if system_prompt:
                config_kwargs["system_instruction"] = system_prompt

            response = self._client.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(**config_kwargs),
            )

            text = getattr(response, "text", None)
            if text and str(text).strip():
                return str(text).strip()

            # Fallback: assemble from candidates
            candidates = getattr(response, "candidates", None) or []
            chunks: list[str] = []
            for cand in candidates:
                content = getattr(cand, "content", None)
                parts = getattr(content, "parts", None) or []
                for part in parts:
                    part_text = getattr(part, "text", None)
                    if part_text:
                        chunks.append(str(part_text))
            joined = "\n".join(chunks).strip()
            return joined

        except Exception as exc:
            self._log_warning(
                f"Gemini text request failed: {type(exc).__name__}"
            )
            return ""

    def get_status(self) -> dict[str, Any]:
        return {
            "available": self.available(),
            "enabled": bool(getattr(self, "_text_enabled", False)),
            "model": self.model,
            "has_key": bool(self.api_key),
            "init_error": self._init_error,
        }
