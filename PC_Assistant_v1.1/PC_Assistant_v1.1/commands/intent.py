"""
JARVIS Intent System
====================

Converts natural-language commands into structured intents.

This module does NOT execute commands.

Examples:

    "open chrome"
        -> OPEN_APPLICATION

    "open canva"
        -> OPEN_WEBSITE

    "shutdown my pc"
        -> SHUTDOWN

    "lock jarvis"
        -> LOCK_JARVIS

    "jarvis stop"
        -> STOP

The actual execution is handled by command_router.py
and the corresponding controller modules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


# ============================================================
# INTENT TYPES
# ============================================================


class IntentType(str, Enum):
    """
    Supported JARVIS command intents.
    """

    UNKNOWN = "unknown"

    # General
    CHAT = "chat"
    HELP = "help"
    STATUS = "status"

    # JARVIS
    LOCK_JARVIS = "lock_jarvis"
    UNLOCK_JARVIS = "unlock_jarvis"
    STOP_JARVIS = "stop_jarvis"

    # Browser / Website
    OPEN_WEBSITE = "open_website"
    SEARCH_WEB = "search_web"

    # Applications
    OPEN_APPLICATION = "open_application"
    CLOSE_APPLICATION = "close_application"

    # Windows
    MINIMIZE_WINDOW = "minimize_window"
    MAXIMIZE_WINDOW = "maximize_window"

    # System
    LOCK_PC = "lock_pc"
    SHUTDOWN = "shutdown"
    RESTART = "restart"
    SLEEP = "sleep"

    # YouTube
    YOUTUBE_OPEN = "youtube_open"
    YOUTUBE_SEARCH = "youtube_search"
    YOUTUBE_PLAY = "youtube_play"
    YOUTUBE_PAUSE = "youtube_pause"
    YOUTUBE_NEXT = "youtube_next"
    YOUTUBE_PREVIOUS = "youtube_previous"
    YOUTUBE_VOLUME_UP = "youtube_volume_up"
    YOUTUBE_VOLUME_DOWN = "youtube_volume_down"

    # WhatsApp
    WHATSAPP_OPEN = "whatsapp_open"
    WHATSAPP_MESSAGE = "whatsapp_message"


# ============================================================
# INTENT RESULT
# ============================================================


@dataclass
class Intent:
    """
    Structured representation of a user's command.
    """

    type: IntentType

    original_text: str

    target: Optional[str] = None

    parameters: dict[str, Any] = field(
        default_factory=dict
    )

    requires_confirmation: bool = False

    confidence: float = 0.0

    source: str = "local"

    def is_known(self) -> bool:
        return self.type != IntentType.UNKNOWN


# ============================================================
# INTENT PARSER
# ============================================================


class IntentParser:
    """
    Lightweight local intent parser.

    This parser handles common deterministic commands.

    More complicated natural-language commands can later
    be passed to the AI engine for interpretation.
    """

    def __init__(self):

        self.confirmation_intents = {
            IntentType.SHUTDOWN,
            IntentType.RESTART,
            IntentType.SLEEP,
            IntentType.LOCK_PC,
            IntentType.WHATSAPP_MESSAGE,
        }

    # ========================================================
    # MAIN PARSER
    # ========================================================

    def parse(
        self,
        text: str,
    ) -> Intent:
        """
        Parse a user's command.
        """

        original = text or ""

        normalized = self._normalize(
            original
        )

        if not normalized:

            return Intent(
                type=IntentType.UNKNOWN,
                original_text=original,
            )

        # ----------------------------------------------------
        # Priority commands
        # ----------------------------------------------------

        if self._contains_stop_command(
            normalized
        ):

            return self._intent(
                IntentType.STOP_JARVIS,
                original,
                confidence=0.99,
            )

        if self._contains_lock_jarvis(
            normalized
        ):

            return self._intent(
                IntentType.LOCK_JARVIS,
                original,
                confidence=0.99,
            )

        # ----------------------------------------------------
        # Status / help
        # ----------------------------------------------------

        if normalized in {
            "status",
            "jarvis status",
            "system status",
            "show status",
        }:

            return self._intent(
                IntentType.STATUS,
                original,
                confidence=0.99,
            )

        if normalized in {
            "help",
            "what can you do",
            "commands",
            "show commands",
        }:

            return self._intent(
                IntentType.HELP,
                original,
                confidence=0.99,
            )

        # ----------------------------------------------------
        # PC system commands
        # ----------------------------------------------------

        system_intent = (
            self._parse_system_command(
                normalized,
                original,
            )
        )

        if system_intent:

            return system_intent

        # ----------------------------------------------------
        # YouTube
        # ----------------------------------------------------

        youtube_intent = (
            self._parse_youtube_command(
                normalized,
                original,
            )
        )

        if youtube_intent:

            return youtube_intent

        # ----------------------------------------------------
        # WhatsApp
        # ----------------------------------------------------

        whatsapp_intent = (
            self._parse_whatsapp_command(
                normalized,
                original,
            )
        )

        if whatsapp_intent:

            return whatsapp_intent

        # ----------------------------------------------------
        # Window commands
        # ----------------------------------------------------

        window_intent = (
            self._parse_window_command(
                normalized,
                original,
            )
        )

        if window_intent:

            return window_intent

        # ----------------------------------------------------
        # Website
        # ----------------------------------------------------

        website_intent = (
            self._parse_website_command(
                normalized,
                original,
            )
        )

        if website_intent:

            return website_intent

        # ----------------------------------------------------
        # Application
        # ----------------------------------------------------

        app_intent = (
            self._parse_application_command(
                normalized,
                original,
            )
        )

        if app_intent:

            return app_intent

        # ----------------------------------------------------
        # Web search
        # ----------------------------------------------------

        search_intent = (
            self._parse_search_command(
                normalized,
                original,
            )
        )

        if search_intent:

            return search_intent

        # ----------------------------------------------------
        # Default = conversation
        # ----------------------------------------------------

        return self._intent(
            IntentType.CHAT,
            original,
            confidence=0.40,
        )

    # ========================================================
    # SYSTEM COMMANDS
    # ========================================================

    def _parse_system_command(
        self,
        text: str,
        original: str,
    ) -> Optional[Intent]:

        if self._matches_any(
            text,
            [
                "shutdown",
                "shut down",
                "turn off pc",
                "turn off computer",
                "power off pc",
                "power off computer",
            ],
        ):

            return self._intent(
                IntentType.SHUTDOWN,
                original,
                requires_confirmation=True,
                confidence=0.98,
            )

        if self._matches_any(
            text,
            [
                "restart",
                "reboot",
                "restart pc",
                "restart computer",
            ],
        ):

            return self._intent(
                IntentType.RESTART,
                original,
                requires_confirmation=True,
                confidence=0.98,
            )

        if self._matches_any(
            text,
            [
                "sleep",
                "sleep pc",
                "sleep computer",
                "put pc to sleep",
            ],
        ):

            return self._intent(
                IntentType.SLEEP,
                original,
                requires_confirmation=True,
                confidence=0.98,
            )

        if self._matches_any(
            text,
            [
                "lock pc",
                "lock computer",
                "lock my computer",
            ],
        ):

            return self._intent(
                IntentType.LOCK_PC,
                original,
                requires_confirmation=True,
                confidence=0.98,
            )

        return None

    # ========================================================
    # YOUTUBE
    # ========================================================

    def _parse_youtube_command(
        self,
        text: str,
        original: str,
    ) -> Optional[Intent]:

        if "youtube" not in text:

            return None

        if self._matches_any(
            text,
            [
                "open youtube",
                "launch youtube",
                "start youtube",
            ],
        ):

            return self._intent(
                IntentType.YOUTUBE_OPEN,
                original,
                confidence=0.98,
            )

        if self._matches_any(
            text,
            [
                "pause youtube",
                "pause video",
                "youtube pause",
            ],
        ):

            return self._intent(
                IntentType.YOUTUBE_PAUSE,
                original,
                confidence=0.98,
            )

        if self._matches_any(
            text,
            [
                "play youtube",
                "play video",
                "youtube play",
            ],
        ):

            return self._intent(
                IntentType.YOUTUBE_PLAY,
                original,
                confidence=0.98,
            )

        if self._matches_any(
            text,
            [
                "next youtube",
                "next video",
                "youtube next",
            ],
        ):

            return self._intent(
                IntentType.YOUTUBE_NEXT,
                original,
                confidence=0.98,
            )

        if self._matches_any(
            text,
            [
                "previous youtube",
                "previous video",
                "youtube previous",
            ],
        ):

            return self._intent(
                IntentType.YOUTUBE_PREVIOUS,
                original,
                confidence=0.98,
            )

        if self._matches_any(
            text,
            [
                "youtube volume up",
                "increase youtube volume",
                "turn youtube volume up",
            ],
        ):

            return self._intent(
                IntentType.YOUTUBE_VOLUME_UP,
                original,
                confidence=0.98,
            )

        if self._matches_any(
            text,
            [
                "youtube volume down",
                "decrease youtube volume",
                "turn youtube volume down",
            ],
        ):

            return self._intent(
                IntentType.YOUTUBE_VOLUME_DOWN,
                original,
                confidence=0.98,
            )

        search_match = re.search(
            r"(?:youtube\s+)?search\s+(.+)",
            text,
        )

        if search_match:

            query = (
                search_match.group(1)
                .strip()
            )

            return self._intent(
                IntentType.YOUTUBE_SEARCH,
                original,
                target=query,
                parameters={
                    "query": query
                },
                confidence=0.95,
            )

        return None

    # ========================================================
    # WHATSAPP
    # ========================================================

    def _parse_whatsapp_command(
        self,
        text: str,
        original: str,
    ) -> Optional[Intent]:

        if "whatsapp" not in text:

            return None

        if self._matches_any(
            text,
            [
                "open whatsapp",
                "launch whatsapp",
                "start whatsapp",
            ],
        ):

            return self._intent(
                IntentType.WHATSAPP_OPEN,
                original,
                confidence=0.98,
            )

        patterns = [
            r"send whatsapp message to (.+)",
            r"message (.+)",
            r"send message to (.+)",
        ]

        for pattern in patterns:

            match = re.search(
                pattern,
                text,
            )

            if match:

                target = (
                    match.group(1)
                    .strip()
                )

                return self._intent(
                    IntentType.WHATSAPP_MESSAGE,
                    original,
                    target=target,
                    parameters={
                        "contact": target,
                    },
                    requires_confirmation=True,
                    confidence=0.90,
                )

        return None

    # ========================================================
    # WINDOW COMMANDS
    # ========================================================

    def _parse_window_command(
        self,
        text: str,
        original: str,
    ) -> Optional[Intent]:

        if self._matches_any(
            text,
            [
                "minimize window",
                "minimize this window",
                "minimize app",
            ],
        ):

            return self._intent(
                IntentType.MINIMIZE_WINDOW,
                original,
                confidence=0.97,
            )

        if self._matches_any(
            text,
            [
                "maximize window",
                "maximize this window",
                "maximize app",
            ],
        ):

            return self._intent(
                IntentType.MAXIMIZE_WINDOW,
                original,
                confidence=0.97,
            )

        return None

    # ========================================================
    # WEBSITE
    # ========================================================

    def _parse_website_command(
        self,
        text: str,
        original: str,
    ) -> Optional[Intent]:

        patterns = [
            r"open website (.+)",
            r"open site (.+)",
            r"open (.+) website",
        ]

        for pattern in patterns:

            match = re.search(
                pattern,
                text,
            )

            if match:

                target = (
                    match.group(1)
                    .strip()
                )

                return self._intent(
                    IntentType.OPEN_WEBSITE,
                    original,
                    target=target,
                    parameters={
                        "website_name": target
                    },
                    confidence=0.90,
                )

        return None

    # ========================================================
    # APPLICATION
    # ========================================================

    def _parse_application_command(
        self,
        text: str,
        original: str,
    ) -> Optional[Intent]:

        patterns = [
            r"open app (.+)",
            r"open application (.+)",
            r"launch app (.+)",
            r"launch application (.+)",
        ]

        for pattern in patterns:

            match = re.search(
                pattern,
                text,
            )

            if match:

                target = (
                    match.group(1)
                    .strip()
                )

                return self._intent(
                    IntentType.OPEN_APPLICATION,
                    original,
                    target=target,
                    parameters={
                        "application_name": target
                    },
                    confidence=0.90,
                )

        return None

    # ========================================================
    # WEB SEARCH
    # ========================================================

    def _parse_search_command(
        self,
        text: str,
        original: str,
    ) -> Optional[Intent]:

        patterns = [
            r"search (.+)",
            r"search for (.+)",
            r"google (.+)",
            r"look up (.+)",
        ]

        for pattern in patterns:

            match = re.search(
                pattern,
                text,
            )

            if match:

                query = (
                    match.group(1)
                    .strip()
                )

                return self._intent(
                    IntentType.SEARCH_WEB,
                    original,
                    target=query,
                    parameters={
                        "query": query
                    },
                    confidence=0.88,
                )

        return None

    # ========================================================
    # STOP
    # ========================================================

    @staticmethod
    def _contains_stop_command(
        text: str,
    ) -> bool:

        stop_phrases = {
            "jarvis stop",
            "stop jarvis",
            "jarvis please stop",
        }

        return text in stop_phrases

    # ========================================================
    # LOCK
    # ========================================================

    @staticmethod
    def _contains_lock_jarvis(
        text: str,
    ) -> bool:

        lock_phrases = {
            "jarvis lock",
            "lock jarvis",
            "lock yourself",
        }

        return text in lock_phrases

    # ========================================================
    # HELPERS
    # ========================================================

    @staticmethod
    def _normalize(
        text: str,
    ) -> str:

        text = text.strip().lower()

        text = re.sub(
            r"\s+",
            " ",
            text,
        )

        return text

    @staticmethod
    def _matches_any(
        text: str,
        phrases: list[str],
    ) -> bool:

        return any(
            phrase in text
            for phrase in phrases
        )

    @staticmethod
    def _intent(
        intent_type: IntentType,
        original: str,
        target: Optional[str] = None,
        parameters: Optional[dict[str, Any]] = None,
        requires_confirmation: bool = False,
        confidence: float = 0.0,
    ) -> Intent:

        return Intent(
            type=intent_type,
            original_text=original,
            target=target,
            parameters=parameters or {},
            requires_confirmation=(
                requires_confirmation
            ),
            confidence=confidence,
        )


# ============================================================
# FACTORY
# ============================================================


def create_intent_parser() -> IntentParser:

    return IntentParser()