"""
JARVIS Wake Word Detector
PART 2 - File 11

Responsibilities:
- Detect the "Jarvis" wake word
- Work with text received from speech recognition
- Keep wake-word logic separate from command processing
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

from core.logger import get_logger


class WakeWordDetector:
    """
    Detects whether a recognized speech phrase contains
    the configured hello wake word.
    """

    def __init__(
        self,
        wake_word: str = "hello",
        aliases: Optional[Iterable[str]] = None,
    ) -> None:

        self.logger = get_logger("WakeWord")

        self.wake_word = wake_word.strip().lower()

        default_aliases = {
            "hello",
            "hello.",
            "hello!",
            "hello?",
        }

        if aliases:
            default_aliases.update(
                str(alias).strip().lower()
                for alias in aliases
                if str(alias).strip()
            )

        self.aliases = default_aliases

        self.logger.info(
            f"Wake word initialized: {self.wake_word}"
        )

    # ==========================================================
    # NORMALIZE
    # ==========================================================

    @staticmethod
    def normalize_text(text: str) -> str:
        """
        Normalize recognized speech for reliable matching.
        """

        if not text:
            return ""

        text = text.lower().strip()

        # Replace punctuation with spaces.
        text = re.sub(
            r"[^\w\s]",
            " ",
            text,
            flags=re.UNICODE,
        )

        # Remove duplicate spaces.
        text = re.sub(
            r"\s+",
            " ",
            text,
        )

        return text.strip()

    # ==========================================================
    # DETECT
    # ==========================================================

    def contains_wake_word(
        self,
        text: Optional[str],
    ) -> bool:
        """
        Return True when the wake word exists in the phrase.

        Examples:

            "Hello"
            "Hello open YouTube"
            "hey Hello"
            "Hello, what is the weather?"
        """

        if not text:
            return False

        normalized = self.normalize_text(text)

        if not normalized:
            return False

        words = normalized.split()

        wake = self.normalize_text(
            self.wake_word
        )

        if not wake:
            return False

        wake_words = wake.split()

        # Single-word wake word.
        if len(wake_words) == 1:
            found = wake_words[0] in words

        else:
            # Multi-word wake word support.
            found = False

            for index in range(
                len(words) - len(wake_words) + 1
            ):
                if words[
                    index:index + len(wake_words)
                ] == wake_words:
                    found = True
                    break

        if found:
            self.logger.info(
                f"Wake word detected in: {text}"
            )

        return found

    # ==========================================================
    # REMOVE WAKE WORD
    # ==========================================================

    def remove_wake_word(
        self,
        text: Optional[str],
    ) -> str:
        """
        Remove the wake word from a recognized phrase.

        Example:

            "Hello open YouTube"

        becomes:

            "open YouTube"
        """

        if not text:
            return ""

        normalized = self.normalize_text(text)

        if not normalized:
            return ""

        wake = self.normalize_text(
            self.wake_word
        )

        if not wake:
            return normalized

        pattern = (
            r"\b"
            + re.escape(wake)
            + r"\b"
        )

        result = re.sub(
            pattern,
            "",
            normalized,
            count=1,
            flags=re.IGNORECASE,
        )

        result = re.sub(
            r"\s+",
            " ",
            result,
        ).strip()

        return result

    # ==========================================================
    # EXTRACT COMMAND
    # ==========================================================

    def extract_command(
        self,
        text: Optional[str],
    ) -> Optional[str]:
        """
        If wake word exists, return the command after it.

        Example:

            Input:
                "Hello open YouTube"

            Output:
                "open youtube"

        If there is no command:

            "Hello"

        returns None.
        """

        if not self.contains_wake_word(text):
            return None

        command = self.remove_wake_word(text)

        if not command:
            return None

        self.logger.info(
            f"Command extracted after wake word: {command}"
        )

        return command

    # ==========================================================
    # CONFIGURATION
    # ==========================================================

    def set_wake_word(
        self,
        wake_word: str,
    ) -> bool:
        """
        Change the wake word.
        """

        if not wake_word or not wake_word.strip():
            return False

        self.wake_word = (
            wake_word.strip().lower()
        )

        self.aliases.add(
            self.wake_word
        )

        self.logger.info(
            f"Wake word changed to: {self.wake_word}"
        )

        return True

    def get_wake_word(self) -> str:
        """Return the current wake word."""

        return self.wake_word

    # ==========================================================
    # STATUS
    # ==========================================================

    def get_status(self) -> dict:
        """Return detector status."""

        return {
            "wake_word": self.wake_word,
            "aliases": sorted(self.aliases),
        }


# ==============================================================
# COMPATIBILITY ALIAS
# ==============================================================

WakeWord = WakeWordDetector