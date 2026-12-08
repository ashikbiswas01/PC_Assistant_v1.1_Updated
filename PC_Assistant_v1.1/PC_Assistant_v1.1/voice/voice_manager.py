"""
PC Assistant Voice Manager
==========================

Central manager for:

    Speech Recognition
    Text-to-Speech
    Wake Word Detection
    Interrupt Detection

This module connects the individual voice components
without putting application-control logic inside them.
"""

from __future__ import annotations

from typing import Optional

from core.logger import logger

from voice.speech_recognition import (
    SpeechRecognizer,
    SpeechResult,
)

from voice.text_to_speech import (
    TextToSpeech,
)

from voice.wake_word import (
    WakeWordDetector,
)

from voice.interrupt_listener import (
    InterruptListener,
    InterruptResult,
)

try:
    from core.identity import wake_word as _default_wake
except Exception:
    def _default_wake() -> str:
        return "pc assistant"


class VoiceManager:
    """
    Central voice subsystem for PC Assistant.
    """

    def __init__(
        self,
        language: str = "en-US",
        wake_word: str | None = None,
        stop_word: str = "stop",
    ):
        if wake_word is None:
            try:
                wake_word = _default_wake()
            except Exception:
                wake_word = "pc assistant"

        # ----------------------------------------------------
        # Components
        # ----------------------------------------------------

        self.speech = SpeechRecognizer(
            language=language
        )

        self.tts = TextToSpeech()

        self.wake_word = WakeWordDetector(
            wake_word=wake_word
        )

        self.interrupt = InterruptListener(
            wake_word=wake_word,
            stop_word=stop_word,
        )

        # ----------------------------------------------------
        # Runtime state
        # ----------------------------------------------------

        self.initialized = False

        self.listening = False

        self.processing = False

        logger.info(
            "Voice manager created."
        )

    # ========================================================
    # INITIALIZE
    # ========================================================

    def initialize(self) -> bool:
        """
        Initialize all voice components.
        """

        logger.info(
            "Initializing PC Assistant voice subsystem..."
        )

        speech_ready = (
            self.speech.initialize()
        )

        tts_ready = (
            self.tts.initialize()
        )

        if speech_ready and tts_ready:

            self.initialized = True

            logger.info(
                "Voice subsystem initialized successfully."
            )

            return True

        self.initialized = False

        logger.warning(
            "Voice subsystem initialization incomplete."
        )

        return False

    # ========================================================
    # LISTEN
    # ========================================================

    def listen(
        self,
        timeout: Optional[int] = None,
        phrase_time_limit: Optional[int] = None,
    ) -> SpeechResult:
        """
        Listen for one speech input.
        """

        if not self.initialized:

            if not self.initialize():

                return SpeechResult(
                    success=False,
                    error=(
                        "Voice subsystem is unavailable."
                    ),
                    language=self.speech.language,
                )

        self.listening = True

        try:

            result = self.speech.listen(
                timeout=timeout,
                phrase_time_limit=(
                    phrase_time_limit
                ),
            )

            return result

        finally:

            self.listening = False

    # ========================================================
    # LISTEN FOR WAKE WORD
    # ========================================================

    def listen_for_wake_word(
        self,
        timeout: Optional[int] = None,
        phrase_time_limit: Optional[int] = 5,
    ) -> Optional[SpeechResult]:
        """
        Listen for speech and return the result only when
        the wake word is detected.
        """

        result = self.listen(
            timeout=timeout,
            phrase_time_limit=phrase_time_limit,
        )

        if not result.success:

            return result

        wake_result = (
            self.wake_word.detect(
                result.text
            )
        )

        if wake_result.detected:

            logger.info(
                "Wake word accepted."
            )

            return result

        logger.info(
            "Speech received without wake word."
        )

        return None

    # ========================================================
    # EXTRACT COMMAND
    # ========================================================

    def extract_command(
        self,
        text: str,
    ) -> str:
        """
        Remove the wake word from a speech input.

        Example:

            Jarvis open Chrome

        becomes:

            open chrome
        """

        return self.wake_word.remove_wake_word(
            text
        )

    # ========================================================
    # CHECK INTERRUPT
    # ========================================================

    def check_interrupt(
        self,
        text: str,
    ) -> InterruptResult:
        """
        Check whether speech contains the priority
        stop command.
        """

        return self.interrupt.detect(
            text
        )

    # ========================================================
    # SPEAK
    # ========================================================

    def speak(
        self,
        text: str,
        blocking: bool = False,
    ) -> bool:
        """
        Make JARVIS speak.
        """

        if not text:

            return False

        self.processing = True

        try:

            return self.tts.speak(
                text,
                blocking=blocking,
            )

        finally:

            if blocking:

                self.processing = False

    # ========================================================
    # STOP
    # ========================================================

    def stop(self):
        """
        Stop JARVIS voice output and raise the interrupt
        signal for the command system.
        """

        logger.warning(
            "Voice manager STOP requested."
        )

        self.tts.stop()

        self.interrupt.request_interrupt(
            reason="Voice stop command."
        )

        self.processing = False

    # ========================================================
    # CLEAR INTERRUPT
    # ========================================================

    def clear_interrupt(self):

        self.interrupt.clear()

    # ========================================================
    # SET LANGUAGE
    # ========================================================

    def set_language(
        self,
        language: str,
    ) -> bool:

        return self.speech.set_language(
            language
        )

    # ========================================================
    # SET WAKE WORD
    # ========================================================

    def set_wake_word(
        self,
        wake_word: str,
    ) -> bool:

        speech_result = (
            self.wake_word.set_wake_word(
                wake_word
            )
        )

        interrupt_result = (
            self.interrupt.set_wake_word(
                wake_word
            )
        )

        return (
            speech_result
            and interrupt_result
        )

    # ========================================================
    # STATUS
    # ========================================================

    def get_status(self) -> dict:
        """
        Return complete voice subsystem status.
        """

        return {
            "initialized": self.initialized,
            "listening": self.listening,
            "processing": self.processing,
            "speech": (
                self.speech.get_status()
            ),
            "tts": (
                self.tts.get_status()
            ),
            "wake_word": (
                self.wake_word.get_status()
            ),
            "interrupt": (
                self.interrupt.get_status()
            ),
        }

    # ========================================================
    # RESET
    # ========================================================

    def reset(self):

        self.listening = False

        self.processing = False

        self.speech.reset()

        self.wake_word.reset()

        self.interrupt.reset()

        self.tts.stop()

        logger.info(
            "Voice manager reset."
        )


# ============================================================
# FACTORY
# ============================================================

def create_voice_manager(
    language: str = "en-US",
    wake_word: str = "jarvis",
    stop_word: str = "stop",
) -> VoiceManager:
    """
    Create a JARVIS VoiceManager.
    """

    return VoiceManager(
        language=language,
        wake_word=wake_word,
        stop_word=stop_word,
    )