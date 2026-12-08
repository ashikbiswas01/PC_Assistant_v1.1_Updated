from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Optional


class OllamaClient:
    """
    Local Ollama client for JARVIS.

    Ollama runs locally on the user's computer, so normal
    requests do not consume Groq API tokens.

    Responsibilities:
        - Connect to local Ollama
        - Generate AI responses
        - Health checking
        - Model configuration
        - Timeout handling

    Does NOT:
        - Execute PC commands
        - Execute shell commands
        - Open applications
        - Make security decisions
    """

    DEFAULT_URL = "http://localhost:11434/api/generate"
    DEFAULT_MODEL = "llama3.2:3b"
    DEFAULT_TIMEOUT = 60.0

    def __init__(
        self,
        url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        logger: Any = None,
    ) -> None:

        self.logger = logger

        self.url = (
            url
            or os.getenv("OLLAMA_URL")
            or self.DEFAULT_URL
        ).strip()

        self.model = (
            model
            or os.getenv("OLLAMA_MODEL")
            or self.DEFAULT_MODEL
        ).strip()

        try:
            self.timeout = float(
                timeout
                if timeout is not None
                else os.getenv(
                    "OLLAMA_TIMEOUT",
                    str(self.DEFAULT_TIMEOUT),
                )
            )
        except (TypeError, ValueError):
            self.timeout = self.DEFAULT_TIMEOUT

        if self.timeout <= 0:
            self.timeout = self.DEFAULT_TIMEOUT

        self._available: Optional[bool] = None

        self._log_info(
            "OllamaClient initialized | "
            f"model={self.model} | "
            f"url={self.url}"
        )

    # =========================================================
    # LOGGING
    # =========================================================

    def _log_info(self, message: str) -> None:
        if self.logger is None:
            return

        try:
            self.logger.info(message)
        except Exception:
            pass

    def _log_warning(self, message: str) -> None:
        if self.logger is None:
            return

        try:
            self.logger.warning(message)
        except Exception:
            pass

    # =========================================================
    # STATUS
    # =========================================================

    def available(self) -> bool:
        """
        Check whether Ollama is reachable.

        This performs a lightweight HTTP request.
        """

        try:
            base_url = self.url

            if "/api/" in base_url:
                base_url = base_url.split("/api/", 1)[0]

            request = urllib.request.Request(
                base_url,
                method="GET",
            )

            with urllib.request.urlopen(
                request,
                timeout=3,
            ) as response:

                status = response.status

            self._available = (
                200 <= status < 500
            )

            return self._available

        except Exception:
            self._available = False
            return False

    # =========================================================
    # GENERATE
    # =========================================================

    def generate(
        self,
        prompt: str,
        system: str = "",
        context: str = "",
        temperature: float = 0.25,
        max_tokens: Optional[int] = None,
    ) -> str:

        prompt = str(prompt or "").strip()
        system = str(system or "").strip()
        context = str(context or "").strip()

        if not prompt:
            return ""

        final_prompt = prompt

        if context:
            final_prompt = (
                f"{context}\n\n"
                f"USER MESSAGE:\n"
                f"{prompt}"
            )

        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": final_prompt,
            "stream": False,
            "system": system,
            "options": {
                "temperature": temperature,
            },
        }

        if max_tokens is not None:
            payload["options"]["num_predict"] = max_tokens

        data = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode("utf-8")

        request = urllib.request.Request(
            self.url,
            data=data,
            headers={
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:

            self._log_info(
                f"Ollama request started | model={self.model}"
            )

            with urllib.request.urlopen(
                request,
                timeout=self.timeout,
            ) as response:

                raw = response.read()

            decoded = raw.decode(
                "utf-8",
                errors="replace",
            )

            result = json.loads(decoded)

            text = str(
                result.get(
                    "response",
                    "",
                )
                or ""
            ).strip()

            if text:

                self._available = True

                self._log_info(
                    "Ollama response received."
                )

                return text

            self._log_warning(
                "Ollama returned an empty response."
            )

            return ""

        except urllib.error.HTTPError as exc:

            self._available = False

            self._log_warning(
                f"Ollama HTTP error: {exc.code}"
            )

        except urllib.error.URLError as exc:

            self._available = False

            reason = getattr(
                exc,
                "reason",
                None,
            )

            self._log_warning(
                "Ollama connection failed: "
                f"{reason}"
            )

        except TimeoutError:

            self._available = False

            self._log_warning(
                "Ollama request timed out."
            )

        except json.JSONDecodeError:

            self._log_warning(
                "Ollama returned invalid JSON."
            )

        except Exception as exc:

            self._available = False

            self._log_warning(
                "Ollama request failed: "
                f"{type(exc).__name__}"
            )

        return ""

    # =========================================================
    # ASK
    # =========================================================

    def ask(
        self,
        message: str,
        *,
        system: str = "",
        context: str = "",
    ) -> str:

        return self.generate(
            prompt=message,
            system=system,
            context=context,
            temperature=0.25,
            max_tokens=400,
        )

    # =========================================================
    # MODEL
    # =========================================================

    def get_model(self) -> str:
        return self.model

    # =========================================================
    # URL
    # =========================================================

    def get_url(self) -> str:
        return self.url

    # =========================================================
    # STATUS
    # =========================================================

    def get_status(self) -> dict[str, Any]:
        return {
            "available": self.available(),
            "model": self.model,
            "url": self.url,
            "local": True,
        }