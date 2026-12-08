"""
JARVIS Text-to-Speech
PART 2 - File 10

Responsibilities:
- Convert JARVIS text into speech
- Speak asynchronously
- Stop current speech
- Basic voice configuration
"""

from __future__ import annotations

import threading
from typing import Optional

from core.logger import get_logger


class TextToSpeech:
    """
    JARVIS Text-to-Speech manager.

    The class keeps TTS isolated from the rest of the
    application so the speech engine can be replaced later.
    """

    def __init__(
        self,
        rate: int = 175,
        volume: float = 1.0,
        voice_name: Optional[str] = None,
    ) -> None:

        self.logger = get_logger("TextToSpeech")

        self.rate = rate
        self.volume = max(0.0, min(1.0, volume))
        self.voice_name = voice_name

        self._engine = None
        self._thread: Optional[threading.Thread] = None

        self._stop_requested = threading.Event()
        self._lock = threading.Lock()

        self.available = False

        self._initialize()

    # ==========================================================
    # INITIALIZE
    # ==========================================================

    def _initialize(self) -> None:
        """Initialize Windows/System TTS engine."""

        try:
            import pyttsx3

            self._engine = pyttsx3.init()

            self._engine.setProperty(
                "rate",
                self.rate,
            )

            self._engine.setProperty(
                "volume",
                self.volume,
            )

            if self.voice_name:
                self._select_voice(self.voice_name)

            self.available = True

            self.logger.info(
                "Text-to-speech engine initialized."
            )

        except ImportError:
            self.available = False

            self.logger.warning(
                "pyttsx3 is not installed."
            )

        except Exception as exc:
            self.available = False

            self.logger.warning(
                f"TTS initialization failed: {exc}"
            )

    # ==========================================================
    # VOICE SELECTION
    # ==========================================================

    def _select_voice(self, voice_name: str) -> bool:
        """Select a voice by name."""

        if not self._engine:
            return False

        try:
            voices = self._engine.getProperty("voices")

            for voice in voices:

                name = getattr(
                    voice,
                    "name",
                    "",
                )

                if voice_name.lower() in name.lower():
                    self._engine.setProperty(
                        "voice",
                        voice.id,
                    )

                    self.logger.info(
                        f"Voice selected: {name}"
                    )

                    return True

            self.logger.warning(
                f"Voice not found: {voice_name}"
            )

            return False

        except Exception as exc:
            self.logger.warning(
                f"Voice selection failed: {exc}"
            )

            return False

    # ==========================================================
    # SPEAK
    # ==========================================================

    def speak(
        self,
        text: str,
        blocking: bool = False,
    ) -> bool:
        """
        Speak text.

        Args:
            text:
                Text JARVIS should speak.

            blocking:
                True  -> wait until speech finishes.
                False -> speak in background.

        Returns:
            True if speech was started.
        """

        if not text or not text.strip():
            return False

        if not self.available or self._engine is None:
            self.logger.warning(
                "TTS is unavailable."
            )

            return False

        self.stop()

        self._stop_requested.clear()

        if blocking:
            return self._speak_worker(text)

        self._thread = threading.Thread(
            target=self._speak_worker,
            args=(text,),
            name="JARVIS-TTS",
            daemon=True,
        )

        self._thread.start()

        return True

    # ==========================================================
    # SPEAK WORKER
    # ==========================================================

    def _speak_worker(self, text: str) -> bool:
        """Internal speech worker."""

        try:
            with self._lock:

                if self._stop_requested.is_set():
                    return False

                self.logger.info(
                    f"JARVIS speaking: {text}"
                )

                self._engine.say(text)

                self._engine.runAndWait()

            return True

        except Exception as exc:
            self.logger.error(
                f"TTS speech error: {exc}"
            )

            return False

    # ==========================================================
    # STOP
    # ==========================================================

    def stop(self) -> None:
        """
        Stop current speech.

        This is used by:
            Jarvis, stop
        """

        self._stop_requested.set()

        if self._engine is None:
            return

        try:
            self._engine.stop()

            self.logger.info(
                "Current JARVIS speech stopped."
            )

        except Exception as exc:
            self.logger.warning(
                f"Unable to stop speech: {exc}"
            )

    # ==========================================================
    # SETTINGS
    # ==========================================================

    def set_rate(self, rate: int) -> None:
        """Change speech speed."""

        rate = max(80, min(300, int(rate)))

        self.rate = rate

        if self._engine:
            try:
                self._engine.setProperty(
                    "rate",
                    self.rate,
                )
            except Exception as exc:
                self.logger.warning(
                    f"Unable to change speech rate: {exc}"
                )

    def set_volume(self, volume: float) -> None:
        """Change speech volume."""

        self.volume = max(
            0.0,
            min(1.0, float(volume)),
        )

        if self._engine:
            try:
                self._engine.setProperty(
                    "volume",
                    self.volume,
                )
            except Exception as exc:
                self.logger.warning(
                    f"Unable to change speech volume: {exc}"
                )

    # ==========================================================
    # STATUS
    # ==========================================================

    def is_available(self) -> bool:
        """Return TTS availability."""

        return self.available

    def is_speaking(self) -> bool:
        """Return whether the TTS thread is active."""

        return (
            self._thread is not None
            and self._thread.is_alive()
        )

    def get_status(self) -> dict:
        """Return TTS status."""

        return {
            "available": self.available,
            "rate": self.rate,
            "volume": self.volume,
            "voice": self.voice_name,
            "speaking": self.is_speaking(),
        }


# ==============================================================
# COMPATIBILITY ALIAS
# ==============================================================

TTS = TextToSpeech