from __future__ import annotations

from typing import Any


class ContextManager:
    """
    Lightweight conversation context manager for JARVIS.

    Keeps recent conversation only.

    This prevents unlimited conversation history from being
    sent to Ollama/Groq and keeps prompts smaller.
    """

    DEFAULT_MAX_MESSAGES = 12
    DEFAULT_MAX_CONTENT_LENGTH = 4000

    def __init__(
        self,
        max_messages: int = DEFAULT_MAX_MESSAGES,
        max_content_length: int = DEFAULT_MAX_CONTENT_LENGTH,
        logger: Any = None,
    ) -> None:

        self.logger = logger

        try:
            self.max_messages = int(max_messages)
        except (TypeError, ValueError):
            self.max_messages = self.DEFAULT_MAX_MESSAGES

        if self.max_messages <= 0:
            self.max_messages = self.DEFAULT_MAX_MESSAGES

        try:
            self.max_content_length = int(
                max_content_length
            )
        except (TypeError, ValueError):
            self.max_content_length = (
                self.DEFAULT_MAX_CONTENT_LENGTH
            )

        if self.max_content_length <= 0:
            self.max_content_length = (
                self.DEFAULT_MAX_CONTENT_LENGTH
            )

        self._messages: list[dict[str, str]] = []

    # =========================================================
    # ADD MESSAGE
    # =========================================================

    def add(
        self,
        role: str,
        content: str,
    ) -> None:

        role = str(role or "").strip()
        content = str(content or "").strip()

        if not role or not content:
            return

        if len(content) > self.max_content_length:
            content = (
                content[
                    :self.max_content_length
                ]
                .rstrip()
            )

        self._messages.append(
            {
                "role": role,
                "content": content,
            }
        )

        self._trim()

    # =========================================================
    # USER
    # =========================================================

    def add_user(
        self,
        content: str,
    ) -> None:

        self.add(
            "user",
            content,
        )

    # =========================================================
    # ASSISTANT
    # =========================================================

    def add_assistant(
        self,
        content: str,
    ) -> None:

        self.add(
            "assistant",
            content,
        )

    # =========================================================
    # SYSTEM
    # =========================================================

    def add_system(
        self,
        content: str,
    ) -> None:

        self.add(
            "system",
            content,
        )

    # =========================================================
    # TRIM
    # =========================================================

    def _trim(self) -> None:

        if len(self._messages) <= self.max_messages:
            return

        self._messages = (
            self._messages[
                -self.max_messages:
            ]
        )

    # =========================================================
    # GET MESSAGES
    # =========================================================

    def get_messages(
        self,
    ) -> list[dict[str, str]]:

        return [
            dict(message)
            for message in self._messages
        ]

    # =========================================================
    # GET RECENT
    # =========================================================

    def get_recent(
        self,
        count: int = 6,
    ) -> list[dict[str, str]]:

        try:
            count = int(count)
        except (TypeError, ValueError):
            count = 6

        if count <= 0:
            return []

        return [
            dict(message)
            for message in self._messages[-count:]
        ]

    # =========================================================
    # FORMAT
    # =========================================================

    def format_for_prompt(
        self,
        count: int | None = None,
    ) -> str:

        messages = (
            self.get_messages()
            if count is None
            else self.get_recent(count)
        )

        if not messages:
            return ""

        lines = [
            "RECENT CONVERSATION:",
            "====================",
        ]

        for message in messages:

            role = message.get(
                "role",
                "user",
            )

            content = message.get(
                "content",
                "",
            )

            if role == "assistant":
                label = "JARVIS"
            elif role == "system":
                label = "SYSTEM"
            else:
                label = "USER"

            lines.append(
                f"{label}: {content}"
            )

        return "\n".join(lines)

    # =========================================================
    # CLEAR
    # =========================================================

    def clear(self) -> None:
        self._messages.clear()

    # =========================================================
    # COUNT
    # =========================================================

    def count(self) -> int:
        return len(self._messages)

    # =========================================================
    # LAST MESSAGE
    # =========================================================

    def last_message(
        self,
    ) -> dict[str, str] | None:

        if not self._messages:
            return None

        return dict(
            self._messages[-1]
        )

    # =========================================================
    # STATUS
    # =========================================================

    def get_status(self) -> dict[str, Any]:

        return {
            "messages": len(self._messages),
            "max_messages": self.max_messages,
            "max_content_length": (
                self.max_content_length
            ),
        }