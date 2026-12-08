"""
JARVIS Command Confirmation
===========================

Handles confirmation for sensitive commands.

Examples:
    - Shutdown
    - Restart
    - Sleep
    - Sending WhatsApp messages

The actual execution of commands is NOT handled here.
This module only manages the confirmation workflow.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Optional


@dataclass
class ConfirmationRequest:
    """
    Represents a pending confirmation request.
    """

    request_id: str
    action: str
    description: str
    created_at: float
    expires_at: float
    confirmed: bool = False
    cancelled: bool = False


class ConfirmationManager:
    """
    Central manager for sensitive-command confirmations.
    """

    def __init__(
        self,
        timeout_seconds: int = 30,
    ):

        self.timeout_seconds = timeout_seconds

        self.pending: Optional[
            ConfirmationRequest
        ] = None

    # ========================================================
    # CREATE REQUEST
    # ========================================================

    def request(
        self,
        action: str,
        description: str = "",
    ) -> ConfirmationRequest:
        """
        Create a new confirmation request.

        Any previous pending request is replaced.
        """

        now = time.monotonic()

        request = ConfirmationRequest(
            request_id=str(uuid.uuid4()),
            action=action,
            description=description,
            created_at=now,
            expires_at=(
                now + self.timeout_seconds
            ),
        )

        self.pending = request

        return request

    # ========================================================
    # CHECK PENDING
    # ========================================================

    def has_pending(self) -> bool:

        if self.pending is None:

            return False

        if self.is_expired():

            self.cancel()

            return False

        return True

    # ========================================================
    # GET PENDING
    # ========================================================

    def get_pending(
        self,
    ) -> Optional[ConfirmationRequest]:

        if not self.has_pending():

            return None

        return self.pending

    # ========================================================
    # CONFIRM
    # ========================================================

    def confirm(
        self,
        request_id: Optional[str] = None,
    ) -> bool:
        """
        Confirm the current pending action.

        If request_id is provided, it must match.
        """

        if not self.has_pending():

            return False

        if request_id is not None:

            if self.pending.request_id != request_id:

                return False

        self.pending.confirmed = True

        return True

    # ========================================================
    # CANCEL
    # ========================================================

    def cancel(self) -> bool:

        if self.pending is None:

            return False

        self.pending.cancelled = True

        self.pending = None

        return True

    # ========================================================
    # CONSUME CONFIRMATION
    # ========================================================

    def consume(
        self,
        request_id: Optional[str] = None,
    ) -> bool:
        """
        Confirm and consume a pending request.

        Once consumed, the confirmation cannot be reused.
        """

        if not self.has_pending():

            return False

        if request_id is not None:

            if self.pending.request_id != request_id:

                return False

        if not self.pending.confirmed:

            return False

        self.pending = None

        return True

    # ========================================================
    # EXPIRATION
    # ========================================================

    def is_expired(self) -> bool:

        if self.pending is None:

            return False

        return (
            time.monotonic()
            >= self.pending.expires_at
        )

    # ========================================================
    # REMAINING TIME
    # ========================================================

    def remaining_seconds(self) -> int:

        if self.pending is None:

            return 0

        remaining = (
            self.pending.expires_at
            - time.monotonic()
        )

        if remaining <= 0:

            return 0

        return int(remaining)

    # ========================================================
    # STATUS
    # ========================================================

    def get_status(self) -> dict:

        pending = self.get_pending()

        if pending is None:

            return {
                "pending": False,
                "action": None,
                "description": None,
                "confirmed": False,
                "remaining_seconds": 0,
            }

        return {
            "pending": True,
            "request_id": pending.request_id,
            "action": pending.action,
            "description": pending.description,
            "confirmed": pending.confirmed,
            "cancelled": pending.cancelled,
            "remaining_seconds": (
                self.remaining_seconds()
            ),
        }

    # ========================================================
    # RESET
    # ========================================================

    def reset(self):

        self.pending = None


# ============================================================
# HELPER
# ============================================================

def is_confirmation_positive(
    text: str,
) -> bool:
    """
    Detect common positive confirmation phrases.

    This function does not execute anything.
    """

    if not text:

        return False

    normalized = (
        text.strip()
        .lower()
        .replace(".", "")
        .replace(",", "")
        .replace("!", "")
        .replace("?", "")
    )

    positive_phrases = {
        "yes",
        "yeah",
        "yep",
        "okay",
        "ok",
        "confirm",
        "confirmed",
        "send it",
        "do it",
        "go ahead",
        "proceed",
        "হ্যাঁ",
        "জি",
        "ঠিক আছে",
        "করো",
        "পাঠাও",
    }

    return normalized in positive_phrases


def is_confirmation_negative(
    text: str,
) -> bool:
    """
    Detect common negative confirmation phrases.
    """

    if not text:

        return False

    normalized = (
        text.strip()
        .lower()
        .replace(".", "")
        .replace(",", "")
        .replace("!", "")
        .replace("?", "")
    )

    negative_phrases = {
        "no",
        "nope",
        "cancel",
        "cancel it",
        "don't",
        "stop",
        "abort",
        "না",
        "নাহ",
        "বাতিল",
        "করো না",
    }

    return normalized in negative_phrases