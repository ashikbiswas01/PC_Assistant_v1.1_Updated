from __future__ import annotations

import os
import threading
from typing import Any, Callable, Iterable, Optional

from core.logger import get_logger


logger = get_logger("GroqRealtime")


class GroqRealtime:
    """
    Low-latency Groq streaming AI layer.

    This class does NOT handle:
        - microphone
        - speaker
        - authentication
        - PC control

    It only handles Groq AI generation.

    Streaming flow:

        User text
            ↓
        Groq
            ↓
        partial chunks
            ↓
        callback
            ↓
        TTS / UI
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        system_prompt: Optional[str] = None,
    ) -> None:

        self.api_key = (
            api_key
            or os.getenv("GROQ_API_KEY", "")
        ).strip()

        _raw = (
            model
            or os.getenv("GROQ_MODEL")
            or "openai/gpt-oss-120b"
        )
        _m = str(_raw or "").strip().strip("\"'")
        _ml = _m.lower()
        for _pfx in ("groq_model=", "groq-model=", "model="):
            if _ml.startswith(_pfx):
                _m = _m[len(_pfx):].strip().strip("\"'")
                break
        self.model = _m or "openai/gpt-oss-120b"

        self.system_prompt = (
            system_prompt
            or """
You are JARVIS, a personal AI assistant.

Be concise, natural and helpful.

You may communicate in Bengali, English,
or Banglish depending on the user.

Do not claim an action was completed unless
JARVIS reports that the action actually succeeded.

Do not make authentication or security decisions.

Do not execute arbitrary operating-system
commands directly. Approved JARVIS tools must
handle computer actions.
""".strip()
        )

        self._client: Any = None

        self._lock = threading.RLock()

        self._initialized = False

        self._initialize()

    # ==========================================================
    # INITIALIZE
    # ==========================================================

    def _initialize(self) -> None:

        if not self.api_key:

            logger.warning(
                "GROQ_API_KEY is not configured."
            )

            return

        try:

            from groq import Groq

            self._client = Groq(
                api_key=self.api_key
            )

            self._initialized = True

            logger.info(
                "Groq realtime streaming client initialized."
            )

        except ImportError:

            logger.error(
                "groq package is not installed."
            )

        except Exception as exc:

            logger.error(
                "Groq initialization failed: %s",
                exc,
            )

    # ==========================================================
    # STREAM
    # ==========================================================

    def stream(
        self,
        user_text: str,
        on_chunk: Optional[
            Callable[[str], None]
        ] = None,
        on_complete: Optional[
            Callable[[str], None]
        ] = None,
        on_error: Optional[
            Callable[[Exception], None]
        ] = None,
        conversation: Optional[
            list[dict[str, str]]
        ] = None,
    ) -> str:

        if not user_text.strip():

            return ""

        if not self._initialized:

            error = RuntimeError(
                "Groq client is not initialized."
            )

            if on_error:
                on_error(error)

            return ""

        messages: list[
            dict[str, str]
        ] = []

        messages.append(
            {
                "role": "system",
                "content": self.system_prompt,
            }
        )

        if conversation:

            messages.extend(
                conversation
            )

        messages.append(
            {
                "role": "user",
                "content": user_text,
            }
        )

        full_response = []

        try:

            with self._lock:

                stream = (
                    self._client.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        temperature=0.4,
                        stream=True,
                    )
                )

                for chunk in stream:

                    delta = getattr(
                        chunk.choices[0],
                        "delta",
                        None,
                    )

                    if delta is None:
                        continue

                    content = getattr(
                        delta,
                        "content",
                        None,
                    )

                    if not content:
                        continue

                    full_response.append(
                        content
                    )

                    if on_chunk:

                        try:
                            on_chunk(content)
                        except Exception:
                            pass

            result = "".join(
                full_response
            ).strip()

            if on_complete:

                try:
                    on_complete(result)
                except Exception:
                    pass

            return result

        except Exception as exc:

            logger.error(
                "Groq streaming request failed: %s",
                exc,
            )

            if on_error:

                try:
                    on_error(exc)
                except Exception:
                    pass

            return ""

    # ==========================================================
    # ASYNC-LIKE BACKGROUND STREAM
    # ==========================================================

    def stream_background(
        self,
        user_text: str,
        on_chunk: Optional[
            Callable[[str], None]
        ] = None,
        on_complete: Optional[
            Callable[[str], None]
        ] = None,
        on_error: Optional[
            Callable[[Exception], None]
        ] = None,
        conversation: Optional[
            list[dict[str, str]]
        ] = None,
    ) -> threading.Thread:

        worker = threading.Thread(
            target=self.stream,
            kwargs={
                "user_text": user_text,
                "on_chunk": on_chunk,
                "on_complete": on_complete,
                "on_error": on_error,
                "conversation": conversation,
            },
            name="JARVIS-Groq-Stream",
            daemon=True,
        )

        worker.start()

        return worker

    # ==========================================================
    # SIMPLE GENERATE
    # ==========================================================

    def generate(
        self,
        user_text: str,
        conversation: Optional[
            list[dict[str, str]]
        ] = None,
    ) -> str:

        return self.stream(
            user_text=user_text,
            conversation=conversation,
        )

    # ==========================================================
    # STATUS
    # ==========================================================

    @property
    def ready(self) -> bool:
        return self._initialized