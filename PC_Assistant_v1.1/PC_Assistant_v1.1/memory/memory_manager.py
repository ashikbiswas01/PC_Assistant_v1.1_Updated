
"""
JARVIS Long-Term Memory Manager
Production-ready high-level memory system.

Responsibilities:
- Save important user-defined facts
- Update existing memories
- Recall exact memories
- Search relevant memories
- Understand English / Bangla / Banglish memory phrases
- Store conversation context
- Manage settings
- Provide compatibility methods for older JARVIS code

Architecture:

    Voice / Text
         |
         v
    MemoryManager
         |
         v
    MemoryDatabase
         |
         v
       SQLite

IMPORTANT:
Memory is contextual information only.

Memory NEVER:
- authenticates the user
- unlocks JARVIS
- authorizes commands
- executes PC actions
- overrides SecurityManager
"""

from __future__ import annotations

import re
from typing import Any, Optional

from core.logger import get_logger
from memory.database import MemoryDatabase


class MemoryManager:
    """
    High-level JARVIS memory manager.

    Supports:

        English
        Bangla
        Banglish

    Examples:

        My name is Ashik
        আমার নাম আশিক
        amar nam Ashik

        I live in Jessore
        আমি যশোরে থাকি
        ami jashore thaki

        I am learning Python
        আমি Python শিখছি
        ami python shikchi

        remember my favorite language is Python
        মনে রাখো আমি Python শিখছি

    The database remains responsible for persistence.
    """

    # ==========================================================
    # STOP WORDS
    # ==========================================================

    _GENERIC_WORDS = {
        # English
        "a",
        "an",
        "the",
        "my",
        "me",
        "i",
        "am",
        "is",
        "are",
        "was",
        "were",
        "this",
        "that",
        "it",
        "to",
        "for",
        "of",
        "in",
        "on",
        "and",
        "or",
        "please",
        "remember",
        "remembered",

        # Banglish
        "amar",
        "ami",
        "amr",
        "amar",
        "nam",
        "naam",
        "ami",
        "tumi",
        "eta",
        "seta",
        "holo",
        "hocche",
        "achi",
        "thaki",
        "shikchi",
        "shikhtesi",
        "mone",
        "rakho",
        "rakhbe",
        "rakhben",

        # Bangla
        "আমার",
        "আমি",
        "আমাকে",
        "নাম",
        "নামটা",
        "নামটি",
        "হলো",
        "হচ্ছে",
        "আছি",
        "থাকি",
        "শিখছি",
        "মনে",
        "রাখো",
        "রাখবেন",
        "রাখবে",
        "এটা",
        "সেটা",
        "আমারটা",
    }

    # ==========================================================
    # INIT
    # ==========================================================

    def __init__(
        self,
        database: Optional[MemoryDatabase] = None,
    ) -> None:

        self.logger = get_logger(
            "MemoryManager"
        )

        self.database = (
            database
            if database is not None
            else MemoryDatabase()
        )

        self.logger.info(
            "Memory manager initialized."
        )

    # ==========================================================
    # NORMALIZATION
    # ==========================================================

    @staticmethod
    def _clean_text(
        value: Any,
    ) -> str:

        if value is None:
            return ""

        text = str(value).strip()

        text = re.sub(
            r"\s+",
            " ",
            text,
        )

        return text.strip()

    # ==========================================================
    # LANGUAGE
    # ==========================================================

    @staticmethod
    def contains_bengali(
        text: str,
    ) -> bool:

        return bool(
            re.search(
                r"[\u0980-\u09FF]",
                str(text or ""),
            )
        )

    # ==========================================================
    # SAVE MEMORY
    # ==========================================================

    _SECRET_KEY_MARKERS = (
        "password", "passwd", "api_key", "apikey", "secret",
        "token", "private_key", "access_key", "auth_code",
        "pin", "otp", "credential", "ssn", "credit_card",
    )

    _SECRET_VALUE_PATTERNS = (
        r"(?i)(api[_-]?key|secret|token)\s*[:=]\s*\S+",
        r"(?i)sk-[a-zA-Z0-9]{16,}",
        r"(?i)Bearer\s+[A-Za-z0-9\-._~+/]+=*",
    )

    def _looks_like_secret(self, key: str, value: str) -> bool:
        """Reject API keys, passwords, tokens — never store them."""
        k = (key or "").strip().lower()
        v = (value or "").strip()
        if any(m in k for m in self._SECRET_KEY_MARKERS):
            return True
        for pat in self._SECRET_VALUE_PATTERNS:
            if re.search(pat, v):
                return True
        return False

    def remember(
        self,
        key: str,
        value: str,
        category: str = "general",
    ) -> bool:

        key = self._clean_text(key)
        value = self._clean_text(value)
        category = (
            self._clean_text(category)
            or "general"
        )

        if not key:
            self.logger.warning(
                "Memory save rejected: empty key."
            )
            return False

        if not value:
            self.logger.warning(
                f"Memory save rejected: empty value for {key}."
            )
            return False

        if key.casefold() == "name":
            try:
                existing_name = self.get_value("name")
                if existing_name:
                    old_parts = existing_name.split()
                    new_parts = value.split()
                    if (
                        len(old_parts) > len(new_parts)
                        and value.casefold() in existing_name.casefold()
                    ):
                        self.logger.info(
                            "Name protection: keeping existing full name %r",
                            existing_name,
                        )
                        return True
            except Exception:
                pass

        if self._looks_like_secret(key, value):
            self.logger.warning(
                "Memory save rejected: looks like a secret/credential."
            )
            return False

        # Skip no-op duplicate (same key + same value already stored)
        try:
            existing = self.get(key)
            if (
                existing
                and str(existing.get("value") or "").strip() == value
            ):
                self.logger.info(
                    f"Memory unchanged (duplicate skipped): {key}"
                )
                return True
        except Exception:
            pass

        try:

            result = self.database.upsert_memory(
                key=key,
                value=value,
                category=category,
            )

            if result:
                self.logger.info(
                    f"Memory saved/updated: "
                    f"{key}"
                )

            return bool(result)

        except Exception as exc:

            self.logger.exception(
                "Memory database save failed: "
                f"{exc}"
            )

            return False

    # ==========================================================
    # CLEAN MEMORY VALUE
    # ==========================================================

    @staticmethod
    def _clean_memory_value(
        value: str,
    ) -> str:

        value = str(
            value or ""
        ).strip()

        endings = [
            " মনে রাখো",
            " মনে রাখবা",
            " মনে রাখবেন",
            " মনে রেখো",
            " মনে রাখবে",
            " মনে রাখ",
            " remember",
            " please remember",
        ]

        lowered = value.lower()

        for ending in endings:

            if lowered.endswith(
                ending.lower()
            ):

                value = value[
                    : -len(ending)
                ].strip()

                break

        value = value.strip(
            " \t\r\n.,!?।"
        )

        return value

    # ==========================================================
    # QUESTION DETECTION
    # ==========================================================

    @staticmethod
    def _looks_like_question(
        text: str,
    ) -> bool:

        text = str(
            text or ""
        ).strip()

        if not text:
            return False

        lowered = text.lower()

        if lowered.endswith(
            ("?", "？")
        ):
            return True

        question_phrases = {
            "কি",
            "কী",
            "কে",
            "কেন",
            "কোথায়",
            "কোথায়",
            "কখন",
            "কেমন",
            "what",
            "who",
            "why",
            "where",
            "when",
            "how",
            "which",
            "what is",
            "who am i",
            "amar nam ki",
            "amar naam ki",
            "আমি কে",
            "আমার নাম কি",
            "আমার নাম কী",
        }

        if lowered in question_phrases:
            return True

        return False

    # ==========================================================
    # MEMORY COMMAND PREFIX
    # ==========================================================

    @classmethod
    def _remove_memory_prefix(
        cls,
        text: str,
    ) -> str:

        text = cls._clean_text(
            text
        )

        prefixes = [
            "remember that ",
            "remember ",
            "please remember that ",
            "please remember ",

            "মনে রাখো ",
            "মনে রাখবেন ",
            "মনে রাখবা ",
            "মনে রেখো ",
            "মনে রাখবে ",
            "মনে রাখ ",
        ]

        lowered = text.lower()

        for prefix in prefixes:

            if lowered.startswith(
                prefix.lower()
            ):

                return text[
                    len(prefix):
                ].strip()

        return text

    # ==========================================================
    # NATURAL MEMORY EXTRACTION
    # ==========================================================

    def remember_from_text(
        self,
        text: str,
    ) -> Optional[dict[str, Any]]:
        """
        Detect and save natural user facts.

        Supported examples:

            My name is Ashik
            আমার নাম Ashik
            amar nam Ashik

            I live in Jessore
            আমি যশোরে থাকি
            ami jashore thaki

            I am learning Python
            আমি Python শিখছি
            ami python shikchi

            remember my favorite language is Python
            মনে রাখো আমি Python শিখছি

            remember favorite_language = Python
        """

        original = self._clean_text(
            text
        )

        if not original:
            return None

        cleaned = self._remove_memory_prefix(
            original
        )

        if not cleaned:
            return None

        # ======================================================
        # NAME
        # ======================================================

        name_patterns = [

            r"^my\s+name\s+is\s+(.+)$",
            r"^my\s+name'?s\s+(.+)$",

            r"^আমার\s+নাম\s+হলো\s+(.+)$",
            r"^আমার\s+নাম\s+হচ্ছে\s+(.+)$",
            r"^আমার\s+নামটা\s+(.+)$",
            r"^আমার\s+নামটি\s+(.+)$",
            r"^আমার\s+নাম\s+(.+)$",

            r"^amar\s+nam\s+holo\s+(.+)$",
            r"^amar\s+naam\s+holo\s+(.+)$",
            r"^amar\s+nam\s+(.+)$",
            r"^amar\s+naam\s+(.+)$",
        ]

        for pattern in name_patterns:

            match = re.match(
                pattern,
                cleaned,
                flags=re.IGNORECASE,
            )

            if not match:
                continue

            value = self._clean_memory_value(
                match.group(1)
            )

            if not value:
                return None

            if self._looks_like_question(
                value
            ):
                return None

            # Do not replace an already-known full name with a shorter
            # fragment (for example, "Ashik" after "Ashik Biswas").
            existing_name = self.get_value("name")
            existing_parts = (existing_name or "").split()
            new_parts = value.split()
            if (
                existing_name
                and len(existing_parts) > len(new_parts)
                and value.casefold() in existing_name.casefold()
            ):
                self.logger.info(
                    "Name protection: keeping existing full name %r",
                    existing_name,
                )
                return {
                    "saved": True,
                    "key": "name",
                    "value": existing_name,
                    "category": "personal",
                }

            saved = self.remember(
                key="name",
                value=value,
                category="personal",
            )

            # Store a separate full_name alias only for multi-part names.
            # The save result remains truthful: both writes must succeed.
            if saved and len(new_parts) >= 2:
                full_name_saved = self.remember(
                    key="full_name",
                    value=value,
                    category="personal",
                )
                saved = bool(saved and full_name_saved)

            return {
                "saved": bool(saved),
                "key": "name",
                "value": value,
                "category": "personal",
            }

        # ======================================================
        # LOCATION
        # ======================================================

        location_patterns = [

            r"^i\s+live\s+in\s+(.+)$",
            r"^i\s+am\s+from\s+(.+)$",
            r"^i'?m\s+from\s+(.+)$",

            r"^আমি\s+(.+?)তে\s+থাকি$",
            r"^আমি\s+(.+?)এ\s+থাকি$",
            r"^আমি\s+(.+?)তে\s+বসবাস\s+করি$",

            r"^ami\s+(.+?)te\s+thaki$",
            r"^ami\s+(.+?)e\s+thaki$",
            r"^ami\s+(.+?)theke$",
        ]

        for pattern in location_patterns:

            match = re.match(
                pattern,
                cleaned,
                flags=re.IGNORECASE,
            )

            if not match:
                continue

            value = self._clean_memory_value(
                match.group(1)
            )

            if not value:
                return None

            saved = self.remember(
                key="location",
                value=value,
                category="personal",
            )

            return {
                "saved": saved,
                "key": "location",
                "value": value,
                "category": "personal",
            }

        # ======================================================
        # LEARNING / INTEREST
        # ======================================================

        learning_patterns = [

            r"^i\s+am\s+learning\s+(.+)$",
            r"^i'?m\s+learning\s+(.+)$",
            r"^i\s+learn\s+(.+)$",

            r"^আমি\s+(.+?)\s+শিখছি$",
            r"^আমি\s+(.+?)\s+শিখতেছি$",
            r"^আমি\s+(.+?)\s+শিখতেছি$",

            r"^ami\s+(.+?)\s+shikchi$",
            r"^ami\s+(.+?)\s+shiktese$",
            r"^ami\s+(.+?)\s+shikhtesi$",
        ]

        for pattern in learning_patterns:

            match = re.match(
                pattern,
                cleaned,
                flags=re.IGNORECASE,
            )

            if not match:
                continue

            value = self._clean_memory_value(
                match.group(1)
            )

            if not value:
                return None

            saved = self.remember(
                key="learning",
                value=value,
                category="interest",
            )

            return {
                "saved": saved,
                "key": "learning",
                "value": value,
                "category": "interest",
            }

        # ======================================================
        # GENERIC "KEY = VALUE"
        # ======================================================

        generic_patterns = [

            r"^remember\s+(.+?)\s*=\s*(.+)$",
            r"^মনে\s+রাখো\s+(.+?)\s*=\s*(.+)$",
            r"^মনে\s+রাখবেন\s+(.+?)\s*=\s*(.+)$",
            r"^(.+?)\s*=\s*(.+)$",
        ]

        for pattern in generic_patterns:

            match = re.match(
                pattern,
                original,
                flags=re.IGNORECASE,
            )

            if not match:
                continue

            key = self._clean_text(
                match.group(1)
            )

            value = self._clean_memory_value(
                match.group(2)
            )

            if not key or not value:
                continue

            # Do not treat random expressions as memory.
            if len(key) > 100:
                continue

            saved = self.remember(
                key=key,
                value=value,
                category="general",
            )

            return {
                "saved": saved,
                "key": key,
                "value": value,
                "category": "general",
            }

        # ======================================================
        # GENERIC "REMEMBER THAT X"
        # ======================================================

        if (
            original.lower().startswith(
                "remember "
            )
            or original.lower().startswith(
                "please remember "
            )
            or original.startswith(
                "মনে রাখ"
            )
        ):

            statement = cleaned

            # English "X is Y"
            match = re.match(
                r"^(.+?)\s+is\s+(.+)$",
                statement,
                flags=re.IGNORECASE,
            )

            if match:

                key = self._clean_text(
                    match.group(1)
                )

                value = self._clean_memory_value(
                    match.group(2)
                )

                if (
                    key
                    and value
                    and not self._looks_like_question(
                        value
                    )
                ):

                    saved = self.remember(
                        key=key,
                        value=value,
                        category="general",
                    )

                    return {
                        "saved": saved,
                        "key": key,
                        "value": value,
                        "category": "general",
                    }

        return None

    # ==========================================================
    # SEARCH
    # ==========================================================

    def search(
        self,
        key: Optional[str] = None,
        category: Optional[str] = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:

        key = (
            self._clean_text(key)
            if key is not None
            else None
        )

        category = (
            self._clean_text(category)
            if category is not None
            else None
        )

        limit = max(
            1,
            min(int(limit), 100),
        )

        try:

            return self.database.find_memories(
                key=key,
                category=category,
                limit=limit,
            )

        except Exception as exc:

            self.logger.exception(
                "Memory search failed: "
                f"{exc}"
            )

            return []

    # ==========================================================
    # GET
    # ==========================================================

    def get(
        self,
        key: str,
    ) -> Optional[dict[str, Any]]:

        key = self._clean_text(
            key
        )

        if not key:
            return None

        try:

            return self.database.find_memory_by_key(
                key
            )

        except Exception as exc:

            self.logger.exception(
                "Memory get failed: "
                f"{exc}"
            )

            return None

    # ==========================================================
    # GET VALUE
    # ==========================================================

    def get_value(
        self,
        key: str,
        default: Optional[str] = None,
    ) -> Optional[str]:

        memory = self.get(
            key
        )

        if not memory:
            return default

        value = memory.get(
            "value"
        )

        if value is None:
            return default

        return self._clean_text(
            value
        )

    # ==========================================================
    # RECALL COMPATIBILITY
    # ==========================================================

    def recall(
        self,
        key: str,
        default: Optional[str] = None,
    ) -> Optional[str]:

        return self.get_value(
            key=key,
            default=default,
        )

    # ==========================================================
    # NATURAL RECALL
    # ==========================================================

    def recall_from_text(
        self,
        text: str,
    ) -> Optional[dict[str, Any]]:

        text = self._clean_text(
            text
        )

        if not text:
            return None

        normalized = text.lower()

        # ======================================================
        # NAME
        # ======================================================

        full_name_queries = {
            "what is my full name",
            "what's my full name",
            "whats my full name",
            "amar puro nam ki",
            "amar puro naam ki",
            "আমার পুরো নাম কি",
            "আমার পুরো নাম কী",
            "আমার সম্পূর্ণ নাম কি",
            "আমার সম্পূর্ণ নাম কী",
        }

        if normalized in full_name_queries:
            value = self.get_value("full_name") or self.get_value("name")
            return {
                "found": value is not None,
                "key": "name",
                "value": value,
                "category": "personal",
            }

        name_queries = {
            "what is my name",
            "what's my name",
            "whats my name",
            "who am i",

            "amar nam ki",
            "amar naam ki",
            "amar nam ta ki",
            "amar naam ta ki",

            "আমার নাম কি",
            "আমার নাম কী",
            "আমার নামটা কি",
            "আমার নামটা কী",
            "আমার নামটি কি",
            "আমার নামটি কী",
            "আমি কে",
        }

        if normalized in name_queries:

            value = self.get_value(
                "name"
            )

            return {
                "found": value is not None,
                "key": "name",
                "value": value,
                "category": "personal",
            }

        # ======================================================
        # LOCATION
        # ======================================================

        location_queries = {
            "where do i live",
            "where am i from",

            "ami kothay thaki",
            "ami kothai thaki",

            "আমি কোথায় থাকি",
            "আমি কোথায় থাকি",
            "আমি কোথায় থাকি?",
            "আমি কোথায় থাকি?",
        }

        if normalized in location_queries:

            value = self.get_value(
                "location"
            )

            return {
                "found": value is not None,
                "key": "location",
                "value": value,
                "category": "personal",
            }

        # ======================================================
        # SHOW ALL MEMORY
        # ======================================================

        all_memory_queries = {
            "what do you remember about me",
            "what do you know about me",
            "show my memories",
            "show my memory",

            "tumi amar somporke ki jano",
            "tumi amar somporke ki mone rekhecho",

            "তুমি আমার সম্পর্কে কী জানো",
            "তুমি আমার সম্পর্কে কি জানো",
            "তুমি আমার সম্পর্কে কী মনে রেখেছ",
            "তুমি আমার সম্পর্কে কি মনে রেখেছ",
            "আমার সম্পর্কে কী কী মনে আছে",
            "আমার সম্পর্কে কি কি মনে আছে",
            "আমার কি কি মনে আছে",
        }

        if normalized in all_memory_queries:

            memories = self.search(
                limit=50
            )

            return {
                "found": bool(memories),
                "key": None,
                "value": None,
                "category": None,
                "memories": memories,
            }

        # ======================================================
        # GENERAL SEARCH
        # ======================================================

        memories = self.get_relevant_memories(
            query=text,
            limit=5,
        )

        if memories:

            first = memories[0]

            return {
                "found": True,
                "key": first.get("key"),
                "value": first.get("value"),
                "category": first.get("category"),
                "memory": first,
                "memories": memories,
            }

        return {
            "found": False,
            "key": None,
            "value": None,
            "category": None,
            "memories": [],
        }

    # ==========================================================
    # RELEVANT MEMORY SEARCH
    # ==========================================================

    def get_relevant_memories(
        self,
        query: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:

        query = self._clean_text(
            query
        )

        if not query:
            return []

        limit = max(
            1,
            min(int(limit), 100),
        )

        found: list[
            dict[str, Any]
        ] = []

        seen_ids: set[Any] = set()

        # ======================================================
        # EXACT KEY
        # ======================================================

        lowered = query.lower()

        exact_candidates: list[str] = []

        if (
            "name" in lowered
            or "nam" in lowered
            or "naam" in lowered
            or "নাম" in query
        ):
            exact_candidates.append(
                "name"
            )

        if (
            "live" in lowered
            or "from" in lowered
            or "thaki" in lowered
            or "থাকি" in query
        ):
            exact_candidates.append(
                "location"
            )

        if (
            "learn" in lowered
            or "learning" in lowered
            or "shik" in lowered
            or "শিখ" in query
        ):
            exact_candidates.append(
                "learning"
            )

        for key in exact_candidates:

            memory = self.get(
                key
            )

            if memory is None:
                continue

            memory_id = memory.get(
                "id"
            )

            if memory_id not in seen_ids:

                seen_ids.add(
                    memory_id
                )

                found.append(
                    memory
                )

        if len(found) >= limit:
            return found[:limit]

        # ======================================================
        # FULL TEXT SEARCH
        # ======================================================

        try:

            text_results = (
                self.database.search_memory_text(
                    query=query,
                    limit=limit,
                )
            )

        except Exception as exc:

            self.logger.warning(
                "Full memory text search failed: "
                f"{exc}"
            )

            text_results = []

        for memory in text_results:

            memory_id = memory.get(
                "id"
            )

            if memory_id in seen_ids:
                continue

            seen_ids.add(
                memory_id
            )

            found.append(
                memory
            )

            if len(found) >= limit:
                return found[:limit]

        # ======================================================
        # TOKEN SEARCH
        # ======================================================

        words = re.findall(
            r"[A-Za-z0-9\u0980-\u09FF]+",
            query,
        )

        meaningful_words: list[str] = []

        for word in words:

            word = word.strip().lower()

            if len(word) < 2:
                continue

            if word in self._GENERIC_WORDS:
                continue

            if word not in meaningful_words:

                meaningful_words.append(
                    word
                )

        for word in meaningful_words:

            try:

                memories = (
                    self.database.search_memory_text(
                        query=word,
                        limit=limit,
                    )
                )

            except Exception:
                continue

            for memory in memories:

                memory_id = memory.get(
                    "id"
                )

                if memory_id in seen_ids:
                    continue

                seen_ids.add(
                    memory_id
                )

                found.append(
                    memory
                )

                if len(found) >= limit:
                    return found[:limit]

        return found[:limit]

    # ==========================================================
    # FORGET
    # ==========================================================

    def forget(
        self,
        memory_id: int,
    ) -> bool:

        try:

            result = self.database.delete_memory(
                memory_id
            )

            if result:

                self.logger.info(
                    f"Memory deleted: {memory_id}"
                )

            return bool(result)

        except Exception as exc:

            self.logger.exception(
                "Memory deletion failed: "
                f"{exc}"
            )

            return False

    # ==========================================================
    # FORGET KEY
    # ==========================================================

    def forget_key(
        self,
        key: str,
    ) -> bool:

        key = self._clean_text(
            key
        )

        if not key:
            return False

        memories = self.search(
            key=key,
            limit=500,
        )

        if not memories:
            return False

        success = True

        for memory in memories:

            memory_id = memory.get(
                "id"
            )

            if memory_id is None:
                continue

            if not self.forget(
                int(memory_id)
            ):
                success = False

        return success

    # ==========================================================
    # CATEGORY
    # ==========================================================

    def get_category(
        self,
        category: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:

        category = self._clean_text(
            category
        )

        if not category:
            return []

        try:

            return self.database.find_memories(
                category=category,
                limit=max(
                    1,
                    min(int(limit), 100),
                ),
            )

        except Exception as exc:

            self.logger.exception(
                "Category memory search failed: "
                f"{exc}"
            )

            return []

    # ==========================================================
    # CONVERSATION
    # ==========================================================

    def save_conversation(
        self,
        role: str,
        content: str,
    ) -> bool:

        role = self._clean_text(
            role
        )

        content = self._clean_text(
            content
        )

        if not role or not content:
            return False

        try:

            return bool(
                self.database.add_conversation(
                    role=role,
                    content=content,
                )
            )

        except Exception as exc:

            self.logger.exception(
                "Conversation save failed: "
                f"{exc}"
            )

            return False

    # ==========================================================

    def save_chat(
        self,
        user_text: str,
        assistant_text: str,
    ) -> bool:

        success_user = self.save_conversation(
            role="user",
            content=user_text,
        )

        success_assistant = self.save_conversation(
            role="assistant",
            content=assistant_text,
        )

        return (
            success_user
            and success_assistant
        )

    # ==========================================================

    def get_recent_conversations(
        self,
        limit: int = 20,
    ) -> list[dict[str, Any]]:

        try:

            return self.database.get_recent_conversations(
                limit=max(
                    1,
                    min(int(limit), 100),
                )
            )

        except Exception as exc:

            self.logger.exception(
                "Conversation retrieval failed: "
                f"{exc}"
            )

            return []

    # ==========================================================

    def clear_conversations(self) -> bool:

        try:
            return bool(
                self.database.clear_conversations()
            )

        except Exception as exc:

            self.logger.exception(
                "Conversation clear failed: "
                f"{exc}"
            )

            return False

    # ==========================================================
    # BUILD AI CONTEXT
    # ==========================================================

    def build_context(
        self,
        query: str,
        memory_limit: int = 8,
        conversation_limit: int = 10,
    ) -> dict[str, Any]:

        relevant = self.get_relevant_memories(
            query=query,
            limit=memory_limit,
        )

        conversations = (
            self.get_recent_conversations(
                limit=conversation_limit,
            )
        )

        return {
            "memories": relevant,
            "recent_conversations": conversations,
        }

    def format_context_for_prompt(
        self,
        query: str,
        memory_limit: int = 6,
        conversation_limit: int = 8,
        max_chars: int = 2500,
    ) -> str:
        """
        Compact relevant memory + recent turns for AI system context.
        Does not dump the entire database.
        """
        data = self.build_context(
            query=query,
            memory_limit=memory_limit,
            conversation_limit=conversation_limit,
        )
        lines: list[str] = []

        for mem in data.get("memories") or []:
            key = str(mem.get("key") or "").strip()
            val = str(mem.get("value") or "").strip()
            if key and val:
                lines.append(f"- {key}: {val}")

        conv_lines: list[str] = []
        for turn in data.get("recent_conversations") or []:
            role = str(turn.get("role") or "").strip()
            content = str(turn.get("content") or "").strip()
            if role and content:
                # Keep each turn short
                if len(content) > 220:
                    content = content[:217] + "..."
                conv_lines.append(f"{role}: {content}")

        blocks: list[str] = []
        if lines:
            blocks.append("Known facts:\n" + "\n".join(lines[:memory_limit]))
        if conv_lines:
            blocks.append(
                "Recent conversation:\n" + "\n".join(conv_lines[-conversation_limit:])
            )

        text = "\n\n".join(blocks).strip()
        if len(text) > max_chars:
            text = text[: max_chars - 3] + "..."
        return text

    # ==========================================================
    # SUMMARY
    # ==========================================================

    def get_summary(
        self,
    ) -> dict[str, Any]:

        try:

            stats = self.database.get_stats()

            return {
                "database": (
                    self.database
                    .get_database_path()
                ),
                "conversation_count": stats.get(
                    "conversations",
                    0,
                ),
                "memory_count": stats.get(
                    "memories",
                    0,
                ),
                "settings_count": stats.get(
                    "settings",
                    0,
                ),
            }

        except Exception as exc:

            self.logger.exception(
                "Memory statistics failed: "
                f"{exc}"
            )

            return {
                "database": "",
                "conversation_count": 0,
                "memory_count": 0,
                "settings_count": 0,
            }

    # ==========================================================
    # SETTINGS
    # ==========================================================

    def set_setting(
        self,
        key: str,
        value: str,
    ) -> bool:

        key = self._clean_text(
            key
        )

        value = self._clean_text(
            value
        )

        if not key:
            return False

        try:

            return bool(
                self.database.set_setting(
                    key,
                    value,
                )
            )

        except Exception as exc:

            self.logger.exception(
                "Setting save failed: "
                f"{exc}"
            )

            return False

    # ==========================================================

    def get_setting(
        self,
        key: str,
        default: Optional[str] = None,
    ) -> Optional[str]:

        key = self._clean_text(
            key
        )

        if not key:
            return default

        try:

            return self.database.get_setting(
                key,
                default,
            )

        except Exception as exc:

            self.logger.exception(
                "Setting retrieval failed: "
                f"{exc}"
            )

            return default


# ==============================================================
# COMPATIBILITY ALIAS
# ==============================================================

Memory = MemoryManager