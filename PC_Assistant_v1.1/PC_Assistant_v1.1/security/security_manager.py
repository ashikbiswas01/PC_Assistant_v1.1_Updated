
from __future__ import annotations

import time
from typing import Any, Optional

from core.logger import get_logger


class SecurityManager:
    """
    JARVIS Security Manager.

    Responsibilities:
        - Manage authentication state
        - Manage lock/unlock state
        - Track authentication attempts
        - Provide authentication result handling
        - Prepare the security layer for real voice verification

    IMPORTANT:
        This class does NOT treat a simple string such as "authenticate"
        as real voice verification.

        Real voice verification should call:

            verify_voice(...)

        with an actual verification result produced by the voice
        authentication system.
    """

    def __init__(
        self,
        max_attempts: int = 3,
        lockout_seconds: int = 10,
    ) -> None:

        self.logger = get_logger("SecurityManager")

        # ------------------------------------------------------
        # Configuration
        # ------------------------------------------------------

        self.max_attempts = max(
            1,
            int(max_attempts),
        )

        self.lockout_seconds = max(
            0,
            int(lockout_seconds),
        )

        # ------------------------------------------------------
        # Authentication state
        # ------------------------------------------------------

        self.authenticated = False

        self.failed_attempts = 0

        self.locked_out_until: Optional[float] = None

        self.last_authentication_time: Optional[float] = None

        # ------------------------------------------------------
        # Voice verification state
        # ------------------------------------------------------

        self.voice_verified = False

        self.last_voice_score: Optional[float] = None

        self.last_voice_verification_time: Optional[float] = None

        self.logger.info(
            "Security manager initialized."
        )

    # ==========================================================
    # STATUS
    # ==========================================================

    @property
    def is_authenticated(self) -> bool:
        """
        Return current authentication state.
        """

        return self.authenticated

    @property
    def is_locked_out(self) -> bool:
        """
        Return whether temporary authentication lockout is active.
        """

        if self.locked_out_until is None:
            return False

        if time.time() >= self.locked_out_until:

            self.locked_out_until = None
            self.failed_attempts = 0

            self.logger.info(
                "Security lockout expired."
            )

            return False

        return True

    # ==========================================================
    # LOCK
    # ==========================================================

    def lock(self) -> None:
        """
        Lock the security system.
        """

        self.authenticated = False
        self.voice_verified = False

        self.last_voice_score = None

        self.logger.info(
            "Security system locked."
        )

    # ==========================================================
    # UNLOCK
    # ==========================================================

    def unlock(self) -> bool:
        """
        Unlock after successful authentication.
        """

        if self.is_locked_out:

            self.logger.warning(
                "Unlock requested while security lockout is active."
            )

            return False

        self.authenticated = True
        self.voice_verified = True

        self.failed_attempts = 0

        self.last_authentication_time = time.time()

        self.logger.info(
            "Security system unlocked."
        )

        return True

    # ==========================================================
    # LOCKOUT
    # ==========================================================

    def _start_lockout(self) -> None:
        """
        Start temporary authentication lockout.
        """

        if self.lockout_seconds <= 0:
            return

        self.locked_out_until = (
            time.time()
            + self.lockout_seconds
        )

        self.logger.warning(
            "Authentication lockout started for "
            f"{self.lockout_seconds} seconds."
        )

    # ==========================================================
    # FAILED AUTHENTICATION
    # ==========================================================

    def _authentication_failed(self) -> bool:
        """
        Handle failed authentication.
        """

        self.authenticated = False
        self.voice_verified = False

        self.last_voice_score = None

        self.failed_attempts += 1

        self.logger.warning(
            "Authentication failed. "
            f"Attempt {self.failed_attempts}/{self.max_attempts}."
        )

        if self.failed_attempts >= self.max_attempts:

            self._start_lockout()

        return False

    # ==========================================================
    # VOICE VERIFICATION
    # ==========================================================

    def verify_voice(
        self,
        verified: bool,
        score: Optional[float] = None,
    ) -> bool:
        """
        Process a REAL voice verification result.

        Parameters
        ----------
        verified:
            True only when the external voice verification
            system has confirmed that the speaker matches
            the enrolled user.

        score:
            Optional similarity/confidence score returned by
            the voice verification engine.

        Returns
        -------
        bool
            True when authentication succeeds.
        """

        if self.is_locked_out:

            self.logger.warning(
                "Voice verification rejected because "
                "security lockout is active."
            )

            return False

        self.last_voice_score = score

        self.last_voice_verification_time = time.time()

        # ------------------------------------------------------
        # SUCCESS
        # ------------------------------------------------------

        if bool(verified):

            self.voice_verified = True

            return self.unlock()

        # ------------------------------------------------------
        # FAILURE
        # ------------------------------------------------------

        return self._authentication_failed()

    # ==========================================================
    # GENERIC AUTHENTICATION
    # ==========================================================

    def authenticate(
        self,
        verified: Optional[bool] = None,
        score: Optional[float] = None,
    ) -> bool:
        """
        Authenticate JARVIS.

        IMPORTANT:
            Calling authenticate() without a real verification
            result does NOT automatically unlock JARVIS.

        For real voice authentication use:

            security.verify_voice(
                verified=True,
                score=score,
            )

        The `verified` parameter exists for integration with the
        current JARVIS architecture, but None always means
        authentication has NOT been verified.
        """

        if self.is_locked_out:

            self.logger.warning(
                "Authentication rejected because "
                "security lockout is active."
            )

            return False

        # ------------------------------------------------------
        # No verification result
        # ------------------------------------------------------

        if verified is None:

            self.logger.warning(
                "Authentication requested without "
                "a verified authentication result."
            )

            return False

        # ------------------------------------------------------
        # Verification result supplied
        # ------------------------------------------------------

        return self.verify_voice(
            verified=bool(verified),
            score=score,
        )

    # ==========================================================
    # VERIFY
    # ==========================================================

    def verify(
        self,
        verified: Optional[bool] = None,
        score: Optional[float] = None,
    ) -> bool:
        """
        Compatibility method.

        Can be used by JARVIS if it expects a `verify()`
        method.
        """

        if verified is None:

            self.logger.warning(
                "verify() called without verification result."
            )

            return False

        return self.verify_voice(
            verified=bool(verified),
            score=score,
        )

    # ==========================================================
    # VERIFY USER
    # ==========================================================

    def verify_user(
        self,
        verified: Optional[bool] = None,
        score: Optional[float] = None,
    ) -> bool:
        """
        Compatibility method for JARVIS.

        This does NOT perform microphone recording itself.

        The voice engine should perform the actual voice
        verification and pass the result here.
        """

        if verified is None:

            self.logger.warning(
                "verify_user() called without a real "
                "verification result."
            )

            return False

        return self.verify_voice(
            verified=bool(verified),
            score=score,
        )

    # ==========================================================
    # LOGOUT
    # ==========================================================

    def logout(self) -> None:
        """
        Explicitly remove authentication.
        """

        self.lock()

        self.logger.info(
            "User authentication cleared."
        )

    # ==========================================================
    # RESET
    # ==========================================================

    def reset(self) -> None:
        """
        Reset security state.

        Useful during development/testing.
        """

        self.authenticated = False
        self.voice_verified = False

        self.failed_attempts = 0

        self.locked_out_until = None

        self.last_authentication_time = None

        self.last_voice_score = None

        self.last_voice_verification_time = None

        self.logger.info(
            "Security manager reset."
        )

    # ==========================================================
    # REMAINING LOCKOUT TIME
    # ==========================================================

    def get_lockout_remaining(self) -> float:
        """
        Return remaining lockout time in seconds.
        """

        if self.locked_out_until is None:
            return 0.0

        remaining = (
            self.locked_out_until
            - time.time()
        )

        if remaining <= 0:

            self.locked_out_until = None
            self.failed_attempts = 0

            return 0.0

        return round(
            remaining,
            1,
        )

    # ==========================================================
    # STATUS
    # ==========================================================

    def get_status(self) -> dict[str, Any]:
        """
        Return security status.
        """

        return {
            "authenticated": self.authenticated,
            "voice_verified": self.voice_verified,
            "failed_attempts": self.failed_attempts,
            "max_attempts": self.max_attempts,
            "locked_out": self.is_locked_out,
            "lockout_remaining": self.get_lockout_remaining(),
            "last_voice_score": self.last_voice_score,
            "last_authentication_time": (
                self.last_authentication_time
            ),
            "last_voice_verification_time": (
                self.last_voice_verification_time
            ),
        }

    # ==========================================================
    # SECURITY CHECK
    # ==========================================================

    def require_authentication(self) -> bool:
        """
        Return True only when the user is authenticated.
        """

        if self.is_locked_out:
            return False

        return self.authenticated

    # ==========================================================
    # AUTHENTICATION CHECK
    # ==========================================================

    def check_authentication(self) -> bool:
        """
        Compatibility alias.
        """

        return self.require_authentication()
