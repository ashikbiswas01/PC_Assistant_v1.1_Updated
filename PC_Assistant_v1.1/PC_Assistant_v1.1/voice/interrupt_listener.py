"""
JARVIS Interrupt Listener
PART 2 - File 12

Responsibilities:
- Detect stop / interrupt commands
- Stop speech/work on interrupt
- Keep interrupt detection separate from normal commands
"""

from __future__ import annotations

import threading
from typing import Callable, Optional

from core.logger import get_logger


class InterruptListener:
    """
    Lightweight interrupt-command manager.

    The actual microphone loop will be connected later
    when the complete voice pipeline is assembled.
    """

    DEFAULT_COMMANDS = {
        "stop",
        "stop speaking",
        "please stop",
        "stop now",
        "থামো",
        "বন্ধ করো",
    }

    def __init__(
        self,
        callback: Optional[Callable[[], None]] = None,
    ) -> None:

        self.logger = get_logger("InterruptListener")

        self.callback = callback

        self.enabled = True
        self.interrupted = False

        self._lock = threading.Lock()
        self._stop_event = threading.Event()

        self.logger.info(
            "Interrupt listener initialized."
        )

    # ==========================================================
    # DETECT INTERRUPT
    # ==========================================================

    def is_interrupt_command(
        self,
        text: Optional[str],
    ) -> bool:
        """
        Check whether text is a JARVIS stop command.
        """

        if not text:
            return False

        if not self.enabled:
            return False

        normalized = self._normalize(text)

        if not normalized:
            return False

        # Exact commands.
        if normalized in self.DEFAULT_COMMANDS:
            return True

        # Flexible detection:
        # "jarvis stop"
        # "jarvis please stop"
        words = normalized.split()

        if (
            len(words) >= 2
            and words[0] == "jarvis"
            and words[1] == "stop"
        ):
            return True

        return False

    # ==========================================================
    # HANDLE INTERRUPT
    # ==========================================================

    def handle(
        self,
        text: Optional[str],
    ) -> bool:
        """
        Detect and process an interrupt command.

        Returns:
            True  -> interrupt detected
            False -> normal speech
        """

        if not self.is_interrupt_command(text):
            return False

        self.trigger()

        return True

    # ==========================================================
    # TRIGGER
    # ==========================================================

    def trigger(self) -> None:
        """
        Trigger the interrupt state and callback.
        """

        with self._lock:
            self.interrupted = True
            self._stop_event.set()

        self.logger.info(
            "JARVIS interrupt command detected."
        )

        if self.callback:
            try:
                self.callback()

            except Exception as exc:
                self.logger.error(
                    f"Interrupt callback failed: {exc}"
                )

    # ==========================================================
    # RESET
    # ==========================================================

    def reset(self) -> None:
        """
        Reset interrupt state before starting another task.
        """

        with self._lock:
            self.interrupted = False
            self._stop_event.clear()

        self.logger.debug(
            "Interrupt state reset."
        )

    # ==========================================================
    # WAIT
    # ==========================================================

    def wait_for_interrupt(
        self,
        timeout: Optional[float] = None,
    ) -> bool:
        """
        Wait until an interrupt is triggered.

        Returns:
            True if interrupted.
            False if timeout occurred.
        """

        return self._stop_event.wait(
            timeout=timeout
        )

    # ==========================================================
    # ENABLE / DISABLE
    # ==========================================================

    def enable(self) -> None:
        """Enable interrupt detection."""

        self.enabled = True

        self.logger.info(
            "Interrupt listener enabled."
        )

    def disable(self) -> None:
        """Disable interrupt detection."""

        self.enabled = False

        self.logger.info(
            "Interrupt listener disabled."
        )

    # ==========================================================
    # STATUS
    # ==========================================================

    def is_interrupted(self) -> bool:
        """Return current interrupt state."""

        with self._lock:
            return self.interrupted

    def is_enabled(self) -> bool:
        """Return whether listener is enabled."""

        return self.enabled

    def get_status(self) -> dict:
        """Return listener status."""

        return {
            "enabled": self.enabled,
            "interrupted": self.interrupted,
        }

    # ==========================================================
    # CALLBACK
    # ==========================================================

    def set_callback(
        self,
        callback: Optional[Callable[[], None]],
    ) -> None:
        """
        Set or replace the interrupt callback.
        """

        self.callback = callback

    # ==========================================================
    # NORMALIZATION
    # ==========================================================

    @staticmethod
    def _normalize(text: str) -> str:
        """
        Normalize recognized speech.
        """

        text = text.lower().strip()

        # Normalize punctuation.
        for character in ",.!?;:":
            text = text.replace(
                character,
                "",
            )

        # Remove duplicate spaces.
        text = " ".join(
            text.split()
        )

        return text


# ==============================================================
# COMPATIBILITY ALIAS
# ==============================================================

InterruptManager = InterruptListener