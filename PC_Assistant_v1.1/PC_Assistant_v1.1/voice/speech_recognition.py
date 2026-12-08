"""
JARVIS Speech Recognition
PART 2 - File 9

Responsibilities:
- Microphone access
- Speech-to-text
- English/Bangla speech support
- Safe fallback when microphone dependencies
  are not available
"""

from __future__ import annotations

import time
from typing import Optional

from core.logger import get_logger


class SpeechRecognizer:
    """
    JARVIS speech recognition interface.

    The rest of JARVIS talks to this class instead of
    directly accessing the microphone.

    This makes it possible to change the speech engine
    later without rewriting the whole project.
    """

    def __init__(
        self,
        language: str = "en-US",
        timeout: float = 5.0,
        phrase_time_limit: float = 10.0,
    ) -> None:

        self.logger = get_logger("SpeechRecognition")

        self.language = language
        self.timeout = timeout
        self.phrase_time_limit = phrase_time_limit

        self.recognizer = None
        self.microphone = None

        self.available = False

        self._initialize()

    # ==========================================================
    # INITIALIZE
    # ==========================================================

    def _initialize(self) -> None:
        """
        Initialize the speech recognition engine.

        The project remains usable even if the optional
        speech-recognition package is not installed.
        """

        try:
            import speech_recognition as sr

            self.recognizer = sr.Recognizer()
            self.microphone = sr.Microphone()

            self.available = True

            self.logger.info(
                "Speech recognition engine initialized."
            )

        except ImportError:
            self.available = False

            self.logger.warning(
                "SpeechRecognition package is not installed."
            )

        except Exception as exc:
            self.available = False

            self.logger.warning(
                f"Microphone initialization failed: {exc}"
            )

    # ==========================================================
    # LISTEN
    # ==========================================================

    def listen(
        self,
        language: Optional[str] = None,
    ) -> Optional[str]:
        """
        Listen to the microphone and convert speech to text.

        Returns:
            Recognized text or None.
        """

        if not self.available:
            self.logger.warning(
                "Speech recognition is unavailable."
            )

            return None

        current_language = language or self.language

        try:
            import speech_recognition as sr

            self.logger.info("Listening for speech...")

            with self.microphone as source:

                # Adjust for normal background noise.
                self.recognizer.adjust_for_ambient_noise(
                    source,
                    duration=0.5,
                )

                audio = self.recognizer.listen(
                    source,
                    timeout=self.timeout,
                    phrase_time_limit=self.phrase_time_limit,
                )

            self.logger.info(
                "Audio captured. Converting speech to text..."
            )

            text = self.recognizer.recognize_google(
                audio,
                language=current_language,
            )

            text = text.strip()

            if text:
                self.logger.info(
                    f"Speech recognized: {text}"
                )

                return text

            return None

        except sr.WaitTimeoutError:
            self.logger.debug(
                "No speech detected before timeout."
            )

            return None

        except sr.UnknownValueError:
            self.logger.info(
                "Speech could not be understood."
            )

            return None

        except sr.RequestError as exc:
            self.logger.error(
                f"Speech recognition service error: {exc}"
            )

            return None

        except Exception as exc:
            self.logger.error(
                f"Speech recognition error: {exc}"
            )

            return None

    # ==========================================================
    # LANGUAGE
    # ==========================================================

    def set_language(self, language: str) -> None:
        """
        Change recognition language.

        Examples:
            en-US
            bn-BD
        """

        if not language:
            return

        self.language = language

        self.logger.info(
            f"Speech language changed to: {language}"
        )

    # ==========================================================
    # STATUS
    # ==========================================================

    def is_available(self) -> bool:
        """Return microphone/recognition availability."""

        return self.available

    def get_status(self) -> dict:
        """Return speech recognition status."""

        return {
            "available": self.available,
            "language": self.language,
            "timeout": self.timeout,
            "phrase_time_limit": self.phrase_time_limit,
        }

    # ==========================================================
    # TEST
    # ==========================================================

    def test_microphone(self) -> bool:
        """
        Test whether the microphone can be accessed.
        """

        if not self.available:
            return False

        try:
            with self.microphone:
                pass

            self.logger.info(
                "Microphone test successful."
            )

            return True

        except Exception as exc:
            self.logger.error(
                f"Microphone test failed: {exc}"
            )

            return False


# ==============================================================
# COMPATIBILITY ALIAS
# ==============================================================

SpeechRecognition = SpeechRecognizer