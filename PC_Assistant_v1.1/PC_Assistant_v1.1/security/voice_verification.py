"""
JARVIS Voice Verification
PART 2 - File 8

Current stage:
- Microphone input
- Voice verification framework
- Development/test mode

IMPORTANT:
This version uses a simple spoken verification phrase.
A proper speaker-recognition model can be connected later.
"""

from __future__ import annotations

import time
from typing import Optional

from core.logger import get_logger


class VoiceVerification:
    """
    Handles the JARVIS voice verification process.

    Current development version:
    The user speaks a verification phrase.

    Later this module can be upgraded to real speaker
    recognition without changing SecurityManager.
    """

    def __init__(self) -> None:
        self.logger = get_logger("VoiceVerification")

        # Development verification phrase.
        # This is NOT a permanent security credential.
        self.verification_phrase = "jarvis authenticate"

        self.last_attempt: Optional[float] = None

    # ==========================================================
    # MAIN VERIFICATION
    # ==========================================================

    def verify(self) -> bool:
        """
        Start the voice verification process.

        Returns:
            True  -> verification successful
            False -> verification failed
        """

        self.last_attempt = time.monotonic()

        self.logger.info("Voice authentication started.")

        print()
        print("=" * 60)
        print("JARVIS VOICE AUTHENTICATION")
        print("=" * 60)
        print("Development authentication mode")
        print()
        print("Say/type the verification phrase:")
        print(f'  "{self.verification_phrase}"')
        print()

        try:
            # --------------------------------------------------
            # TEMPORARY DEVELOPMENT INPUT
            # --------------------------------------------------
            #
            # Real microphone speech recognition will be
            # connected through voice/speech_recognition.py.
            #
            # Keeping this fallback makes the project testable
            # before microphone dependencies are installed.
            # --------------------------------------------------

            phrase = input("Verification > ").strip().lower()

            if self._check_phrase(phrase):
                self.logger.info("Voice verification successful.")

                print()
                print("✓ Voice verification successful.")
                print("✓ Access granted.")
                print()

                return True

            self.logger.warning("Voice verification failed.")

            print()
            print("✗ Voice verification failed.")
            print("✗ Access denied.")
            print()

            return False

        except (KeyboardInterrupt, EOFError):
            self.logger.warning("Voice verification cancelled.")
            return False

        except Exception as exc:
            self.logger.error(
                f"Voice verification error: {exc}"
            )
            return False

    # ==========================================================
    # PHRASE CHECK
    # ==========================================================

    def _check_phrase(self, phrase: str) -> bool:
        """
        Check the development verification phrase.
        """

        normalized = " ".join(
            phrase.lower().strip().split()
        )

        expected = " ".join(
            self.verification_phrase.lower().strip().split()
        )

        return normalized == expected

    # ==========================================================
    # RESET
    # ==========================================================

    def reset(self) -> None:
        """Reset verification session."""

        self.last_attempt = None

        self.logger.info(
            "Voice verification session reset."
        )