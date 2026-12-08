"""
JARVIS Conversation Manager
PART 2 - File 14

Responsibilities:
- Manage conversation history
- Save user/JARVIS messages
- Build conversation context for AI
- Keep conversation logic separate from database logic
"""

from __future__ import annotations

from typing import Any, Optional

from core.logger import get_logger
from memory.database import MemoryDatabase


class ConversationManager:
    """
    Manages JARVIS conversation history.

    Database operations are handled by MemoryDatabase.
    This class focuses on conversation-level logic.
    """

    def __init__(
        self,
        database: Optional[MemoryDatabase] = None,
        context_limit: int = 20,
    ) -> None:

        self.logger = get_logger("ConversationManager")

        self.database = (
            database
            if database is not None
            else MemoryDatabase()
        )

        self.context_limit = max(
            1,
            min(int(context_limit), 100),
        )

        self.logger.info(
            "Conversation manager initialized."
        )

    # ==========================================================
    # ADD MESSAGE
    # ==========================================================

    def add_user_message(
        self,
        content: str,
    ) -> bool:
        """Store a user message."""

        if not content or not content.strip():
            return False

        return self.database.add_conversation(
            role="user",
            content=content.strip(),
        )

    def add_assistant_message(
        self,
        content: str,
    ) -> bool:
        """Store a JARVIS/assistant response."""

        if not content or not content.strip():
            return False

        return self.database.add_conversation(
            role="assistant",
            content=content.strip(),
        )

    # ==========================================================
    # GENERIC MESSAGE
    # ==========================================================

    def add_message(
        self,
        role: str,
        content: str,
    ) -> bool:
        """
        Store a generic conversation message.

        Supported roles:
            user
            assistant
            system
        """

        allowed_roles = {
            "user",
            "assistant",
            "system",
        }

        role = role.strip().lower()

        if role not in allowed_roles:
            self.logger.warning(
                f"Unsupported conversation role: {role}"
            )

            return False

        if not content or not content.strip():
            return False

        return self.database.add_conversation(
            role=role,
            content=content.strip(),
        )

    # ==========================================================
    # HISTORY
    # ==========================================================

    def get_history(
        self,
        limit: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """
        Return recent conversation history.
        """

        if limit is None:
            limit = self.context_limit

        limit = max(
            1,
            min(int(limit), 100),
        )

        return self.database.get_recent_conversations(
            limit=limit
        )

    # ==========================================================
    # AI CONTEXT
    # ==========================================================

    def build_context(
        self,
        limit: Optional[int] = None,
    ) -> list[dict[str, str]]:
        """
        Build conversation context suitable for an AI model.

        Example output:

        [
            {
                "role": "user",
                "content": "Hello"
            },
            {
                "role": "assistant",
                "content": "Hello! How can I help?"
            }
        ]
        """

        history = self.get_history(
            limit=limit
        )

        context: list[dict[str, str]] = []

        for message in history:

            role = str(
                message.get("role", "")
            ).strip()

            content = str(
                message.get("content", "")
            ).strip()

            if not role or not content:
                continue

            context.append(
                {
                    "role": role,
                    "content": content,
                }
            )

        return context

    # ==========================================================
    # LAST MESSAGE
    # ==========================================================

    def get_last_message(
        self,
        role: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """
        Return the latest conversation message.

        If role is supplied, return the latest message
        belonging to that role.
        """

        history = self.database.get_recent_conversations(
            limit=100
        )

        if not history:
            return None

        if role:
            role = role.strip().lower()

            for message in reversed(history):
                if message.get("role") == role:
                    return message

            return None

        return history[-1]

    # ==========================================================
    # CLEAR
    # ==========================================================

    def clear_history(self) -> bool:
        """Clear all stored conversation history."""

        result = self.database.clear_conversations()

        if result:
            self.logger.info(
                "Conversation history cleared."
            )

        return result

    # ==========================================================
    # CONTEXT LIMIT
    # ==========================================================

    def set_context_limit(
        self,
        limit: int,
    ) -> None:
        """
        Change how many recent messages are supplied
        to the AI context.
        """

        self.context_limit = max(
            1,
            min(int(limit), 100),
        )

        self.logger.info(
            f"Conversation context limit: "
            f"{self.context_limit}"
        )

    def get_context_limit(self) -> int:
        """Return current context limit."""

        return self.context_limit

    # ==========================================================
    # STATISTICS
    # ==========================================================

    def get_stats(self) -> dict[str, int]:
        """Return conversation statistics."""

        stats = self.database.get_stats()

        return {
            "messages": stats.get(
                "conversations",
                0,
            ),
            "memories": stats.get(
                "memories",
                0,
            ),
        }


# ==============================================================
# COMPATIBILITY ALIAS
# ==============================================================

Conversation = ConversationManager