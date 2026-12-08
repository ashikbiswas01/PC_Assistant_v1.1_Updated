"""
JARVIS Memory Database
Production-ready local SQLite memory layer.

Responsibilities:
- Local SQLite database
- Conversation history
- Long-term memory
- Memory search
- Memory update / upsert
- Settings
- Statistics
- Thread-safe connection handling

All memory data remains local.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional

from core.logger import get_logger


class MemoryDatabase:
    """
    Low-level SQLite database for JARVIS memory.

    This class does NOT decide what JARVIS should remember.
    It only safely stores, retrieves, updates and deletes data.
    """

    def __init__(
        self,
        database_path: str = "data/jarvis_memory.db",
    ) -> None:

        self.logger = get_logger("MemoryDatabase")

        self._lock = threading.RLock()

        # ------------------------------------------------------
        # PROJECT ROOT
        # ------------------------------------------------------

        project_root = Path(__file__).resolve().parent.parent

        self.database_path = (
            project_root / database_path
        ).resolve()

        self.database_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self._initialize_database()

        self.logger.info(
            "Memory database initialized."
        )

    # ==========================================================
    # CONNECTION
    # ==========================================================

    def _connect(self) -> sqlite3.Connection:
        """
        Create a fresh SQLite connection.

        A new connection per operation keeps the database
        safe when JARVIS uses multiple threads.
        """

        connection = sqlite3.connect(
            str(self.database_path),
            timeout=10,
            check_same_thread=False,
        )

        connection.row_factory = sqlite3.Row

        # Better SQLite behavior for desktop applications.
        connection.execute(
            "PRAGMA busy_timeout = 10000"
        )

        connection.execute(
            "PRAGMA foreign_keys = ON"
        )

        return connection

    # ==========================================================
    # INITIALIZE
    # ==========================================================

    def _initialize_database(self) -> None:
        """Create or upgrade the required tables."""

        with self._lock:

            connection = self._connect()

            try:

                cursor = connection.cursor()

                # ------------------------------------------------
                # CONVERSATIONS
                # ------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS conversations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        role TEXT NOT NULL,
                        content TEXT NOT NULL,
                        timestamp DATETIME
                            DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )

                # ------------------------------------------------
                # LONG-TERM MEMORY
                # ------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memories (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        key TEXT NOT NULL,
                        value TEXT NOT NULL,
                        category TEXT NOT NULL
                            DEFAULT 'general',
                        timestamp DATETIME
                            DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )

                # ------------------------------------------------
                # SETTINGS
                # ------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL,
                        timestamp DATETIME
                            DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )

                # ------------------------------------------------
                # INDEXES
                # ------------------------------------------------

                cursor.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_memories_key
                    ON memories(key)
                    """
                )

                cursor.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_memories_category
                    ON memories(category)
                    """
                )

                cursor.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_conversations_timestamp
                    ON conversations(timestamp)
                    """
                )

                # ------------------------------------------------
                # PERSON PROFILES (long-term people memory)
                # ------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS persons (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        canonical_name TEXT NOT NULL,
                        nicknames TEXT NOT NULL DEFAULT '',
                        relationship TEXT NOT NULL DEFAULT '',
                        notes TEXT NOT NULL DEFAULT '',
                        last_discussed DATETIME
                            DEFAULT CURRENT_TIMESTAMP,
                        created_at DATETIME
                            DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME
                            DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS person_facts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        person_id INTEGER NOT NULL,
                        fact_type TEXT NOT NULL DEFAULT 'note',
                        content TEXT NOT NULL,
                        source TEXT NOT NULL DEFAULT 'user',
                        confidence REAL NOT NULL DEFAULT 0.8,
                        is_current INTEGER NOT NULL DEFAULT 1,
                        created_at DATETIME
                            DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY(person_id)
                            REFERENCES persons(id)
                            ON DELETE CASCADE
                    )
                    """
                )

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS episodes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        summary TEXT NOT NULL,
                        people TEXT NOT NULL DEFAULT '',
                        emotion TEXT NOT NULL DEFAULT '',
                        source_excerpt TEXT NOT NULL DEFAULT '',
                        created_at DATETIME
                            DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )

                cursor.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_persons_name
                    ON persons(canonical_name)
                    """
                )

                cursor.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_person_facts_person
                    ON person_facts(person_id)
                    """
                )

                cursor.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_episodes_created
                    ON episodes(created_at)
                    """
                )

                connection.commit()

            except sqlite3.Error as exc:

                self.logger.error(
                    f"Database initialization failed: {exc}"
                )

                raise

            finally:

                connection.close()

    # ==========================================================
    # CONVERSATIONS
    # ==========================================================

    def add_conversation(
        self,
        role: str,
        content: str,
    ) -> bool:
        """Store one conversation message."""

        role = str(role or "").strip()
        content = str(content or "").strip()

        if not role or not content:
            return False

        with self._lock:

            connection = self._connect()

            try:

                connection.execute(
                    """
                    INSERT INTO conversations
                    (role, content)
                    VALUES (?, ?)
                    """,
                    (
                        role,
                        content,
                    ),
                )

                connection.commit()

                return True

            except sqlite3.Error as exc:

                self.logger.error(
                    f"Unable to save conversation: {exc}"
                )

                return False

            finally:

                connection.close()

    # ----------------------------------------------------------

    def get_recent_conversations(
        self,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Return recent conversations chronologically."""

        limit = max(
            1,
            min(int(limit), 500),
        )

        connection = self._connect()

        try:

            rows = connection.execute(
                """
                SELECT
                    id,
                    role,
                    content,
                    timestamp
                FROM conversations
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            rows = list(reversed(rows))

            return [
                dict(row)
                for row in rows
            ]

        except sqlite3.Error as exc:

            self.logger.error(
                f"Unable to read conversations: {exc}"
            )

            return []

        finally:

            connection.close()

    # ----------------------------------------------------------

    def clear_conversations(self) -> bool:
        """Delete all conversation history."""

        with self._lock:

            connection = self._connect()

            try:

                connection.execute(
                    "DELETE FROM conversations"
                )

                connection.commit()

                self.logger.info(
                    "Conversation history cleared."
                )

                return True

            except sqlite3.Error as exc:

                self.logger.error(
                    f"Unable to clear conversations: {exc}"
                )

                return False

            finally:

                connection.close()

    # ==========================================================
    # LONG-TERM MEMORY
    # ==========================================================

    def save_memory(
        self,
        key: str,
        value: str,
        category: str = "general",
    ) -> bool:
        """
        Save a new long-term memory.

        This method intentionally allows duplicate keys because
        some memory categories may legitimately contain multiple
        values.
        """

        key = str(key or "").strip()
        value = str(value or "").strip()
        category = str(
            category or "general"
        ).strip() or "general"

        if not key or not value:
            return False

        with self._lock:

            connection = self._connect()

            try:

                connection.execute(
                    """
                    INSERT INTO memories
                    (key, value, category)
                    VALUES (?, ?, ?)
                    """,
                    (
                        key,
                        value,
                        category,
                    ),
                )

                connection.commit()

                self.logger.info(
                    f"Memory saved: {key}"
                )

                return True

            except sqlite3.Error as exc:

                self.logger.error(
                    f"Unable to save memory: {exc}"
                )

                return False

            finally:

                connection.close()

    # ----------------------------------------------------------

    def upsert_memory(
        self,
        key: str,
        value: str,
        category: str = "general",
    ) -> bool:
        """
        Update the newest matching memory if it exists.

        Otherwise create a new memory.

        This is useful for facts such as:

            name = Ashik
            favorite_color = blue
            preferred_language = Bangla
        """

        key = str(key or "").strip()
        value = str(value or "").strip()
        category = str(
            category or "general"
        ).strip() or "general"

        if not key or not value:
            return False

        with self._lock:

            connection = self._connect()

            try:

                row = connection.execute(
                    """
                    SELECT id
                    FROM memories
                    WHERE LOWER(key) = LOWER(?)
                    AND LOWER(category) = LOWER(?)
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (
                        key,
                        category,
                    ),
                ).fetchone()

                if row is not None:

                    connection.execute(
                        """
                        UPDATE memories
                        SET
                            value = ?,
                            timestamp = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (
                            value,
                            row["id"],
                        ),
                    )

                    self.logger.info(
                        f"Memory updated: {key}"
                    )

                else:

                    connection.execute(
                        """
                        INSERT INTO memories
                        (key, value, category)
                        VALUES (?, ?, ?)
                        """,
                        (
                            key,
                            value,
                            category,
                        ),
                    )

                    self.logger.info(
                        f"Memory created: {key}"
                    )

                connection.commit()

                return True

            except sqlite3.Error as exc:

                self.logger.error(
                    f"Unable to upsert memory: {exc}"
                )

                return False

            finally:

                connection.close()

    # ----------------------------------------------------------

    def find_memories(
        self,
        key: Optional[str] = None,
        category: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """
        Search long-term memories.

        Key search uses case-insensitive LIKE.
        """

        limit = max(
            1,
            min(int(limit), 500),
        )

        connection = self._connect()

        try:

            query = """
                SELECT
                    id,
                    key,
                    value,
                    category,
                    timestamp
                FROM memories
                WHERE 1 = 1
            """

            parameters: list[Any] = []

            if key:

                query += """
                    AND LOWER(key) LIKE LOWER(?)
                """

                parameters.append(
                    f"%{str(key).strip()}%"
                )

            if category:

                query += """
                    AND LOWER(category) = LOWER(?)
                """

                parameters.append(
                    str(category).strip()
                )

            query += """
                ORDER BY id DESC
                LIMIT ?
            """

            parameters.append(limit)

            rows = connection.execute(
                query,
                parameters,
            ).fetchall()

            return [
                dict(row)
                for row in rows
            ]

        except sqlite3.Error as exc:

            self.logger.error(
                f"Unable to search memories: {exc}"
            )

            return []

        finally:

            connection.close()

    # ----------------------------------------------------------

    def find_memory_by_key(
        self,
        key: str,
        category: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """
        Return the newest exact memory for a key.
        """

        key = str(key or "").strip()

        if not key:
            return None

        connection = self._connect()

        try:

            if category:

                row = connection.execute(
                    """
                    SELECT
                        id,
                        key,
                        value,
                        category,
                        timestamp
                    FROM memories
                    WHERE LOWER(key) = LOWER(?)
                    AND LOWER(category) = LOWER(?)
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (
                        key,
                        category.strip(),
                    ),
                ).fetchone()

            else:

                row = connection.execute(
                    """
                    SELECT
                        id,
                        key,
                        value,
                        category,
                        timestamp
                    FROM memories
                    WHERE LOWER(key) = LOWER(?)
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (key,),
                ).fetchone()

            if row is None:
                return None

            return dict(row)

        except sqlite3.Error as exc:

            self.logger.error(
                f"Unable to get memory by key: {exc}"
            )

            return None

        finally:

            connection.close()

    # ----------------------------------------------------------

    def search_memory_text(
        self,
        query: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """
        Search across key, value and category.

        Useful for natural-language memory retrieval.
        """

        query = str(query or "").strip()

        if not query:
            return []

        limit = max(
            1,
            min(int(limit), 500),
        )

        connection = self._connect()

        try:

            pattern = f"%{query}%"

            rows = connection.execute(
                """
                SELECT
                    id,
                    key,
                    value,
                    category,
                    timestamp
                FROM memories
                WHERE
                    LOWER(key) LIKE LOWER(?)
                    OR LOWER(value) LIKE LOWER(?)
                    OR LOWER(category) LIKE LOWER(?)
                ORDER BY id DESC
                LIMIT ?
                """,
                (
                    pattern,
                    pattern,
                    pattern,
                    limit,
                ),
            ).fetchall()

            return [
                dict(row)
                for row in rows
            ]

        except sqlite3.Error as exc:

            self.logger.error(
                f"Unable to search memory text: {exc}"
            )

            return []

        finally:

            connection.close()

    # ----------------------------------------------------------

    def delete_memory(
        self,
        memory_id: int,
    ) -> bool:
        """Delete one memory by ID."""

        try:
            memory_id = int(memory_id)
        except (TypeError, ValueError):
            return False

        with self._lock:

            connection = self._connect()

            try:

                cursor = connection.execute(
                    """
                    DELETE FROM memories
                    WHERE id = ?
                    """,
                    (memory_id,),
                )

                connection.commit()

                if cursor.rowcount > 0:

                    self.logger.info(
                        f"Memory deleted: {memory_id}"
                    )

                    return True

                return False

            except sqlite3.Error as exc:

                self.logger.error(
                    f"Unable to delete memory: {exc}"
                )

                return False

            finally:

                connection.close()

    # ==========================================================
    # SETTINGS
    # ==========================================================

    def set_setting(
        self,
        key: str,
        value: str,
    ) -> bool:
        """Create or update an application setting."""

        key = str(key or "").strip()

        if not key:
            return False

        with self._lock:

            connection = self._connect()

            try:

                connection.execute(
                    """
                    INSERT INTO settings
                    (key, value)
                    VALUES (?, ?)

                    ON CONFLICT(key)
                    DO UPDATE SET
                        value = excluded.value,
                        timestamp = CURRENT_TIMESTAMP
                    """,
                    (
                        key,
                        str(value),
                    ),
                )

                connection.commit()

                return True

            except sqlite3.Error as exc:

                self.logger.error(
                    f"Unable to save setting: {exc}"
                )

                return False

            finally:

                connection.close()

    # ----------------------------------------------------------

    def get_setting(
        self,
        key: str,
        default: Optional[str] = None,
    ) -> Optional[str]:
        """Read one setting."""

        key = str(key or "").strip()

        if not key:
            return default

        connection = self._connect()

        try:

            row = connection.execute(
                """
                SELECT value
                FROM settings
                WHERE key = ?
                """,
                (key,),
            ).fetchone()

            if row is None:
                return default

            return str(row["value"])

        except sqlite3.Error as exc:

            self.logger.error(
                f"Unable to read setting: {exc}"
            )

            return default

        finally:

            connection.close()

    # ==========================================================
    # DATABASE INFO
    # ==========================================================

    def get_database_path(self) -> str:
        """Return absolute database path."""

        return str(self.database_path)

    # ----------------------------------------------------------

    def get_stats(self) -> dict[str, int]:
        """Return database statistics."""

        connection = self._connect()

        try:

            conversations = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM conversations
                """
            ).fetchone()["count"]

            memories = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM memories
                """
            ).fetchone()["count"]

            settings = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM settings
                """
            ).fetchone()["count"]

            return {
                "conversations": int(
                    conversations
                ),
                "memories": int(
                    memories
                ),
                "settings": int(
                    settings
                ),
            }

        except sqlite3.Error as exc:

            self.logger.error(
                f"Unable to get database stats: {exc}"
            )

            return {
                "conversations": 0,
                "memories": 0,
                "settings": 0,
            }

        finally:

            connection.close()


# ==============================================================
# COMPATIBILITY ALIAS

    # ==========================================================
    # PERSONS / EPISODES
    # ==========================================================

    def upsert_person(
        self,
        canonical_name: str,
        nicknames: str = "",
        relationship: str = "",
        notes: str = "",
    ):
        from typing import Optional
        name = str(canonical_name or "").strip()
        if not name:
            return None

        with self._lock:
            connection = self._connect()
            try:
                row = connection.execute(
                    """
                    SELECT id, nicknames, relationship, notes
                    FROM persons
                    WHERE lower(canonical_name) = lower(?)
                    LIMIT 1
                    """,
                    (name,),
                ).fetchone()

                if row:
                    pid = int(row["id"])
                    merged_nick = row["nicknames"] or ""
                    if nicknames and nicknames not in merged_nick:
                        merged_nick = (
                            (merged_nick + "," + nicknames).strip(",")
                            if merged_nick
                            else nicknames
                        )
                    rel = relationship or row["relationship"] or ""
                    note = notes or row["notes"] or ""
                    connection.execute(
                        """
                        UPDATE persons
                        SET nicknames = ?,
                            relationship = ?,
                            notes = ?,
                            last_discussed = CURRENT_TIMESTAMP,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (merged_nick, rel, note, pid),
                    )
                    connection.commit()
                    return pid

                cur = connection.execute(
                    """
                    INSERT INTO persons
                    (canonical_name, nicknames, relationship, notes)
                    VALUES (?, ?, ?, ?)
                    """,
                    (name, nicknames or "", relationship or "", notes or ""),
                )
                connection.commit()
                return int(cur.lastrowid)
            except sqlite3.Error as exc:
                self.logger.error(f"upsert_person failed: {exc}")
                return None
            finally:
                connection.close()

    def find_person_by_name(self, name: str):
        name = str(name or "").strip()
        if not name:
            return None
        with self._lock:
            connection = self._connect()
            try:
                row = connection.execute(
                    """
                    SELECT * FROM persons
                    WHERE lower(canonical_name) = lower(?)
                       OR lower(nicknames) LIKE lower(?)
                    ORDER BY last_discussed DESC
                    LIMIT 1
                    """,
                    (name, f"%{name}%"),
                ).fetchone()
                return dict(row) if row else None
            except sqlite3.Error as exc:
                self.logger.error(f"find_person_by_name failed: {exc}")
                return None
            finally:
                connection.close()

    def list_persons(self, limit: int = 50):
        limit = max(1, min(int(limit), 200))
        with self._lock:
            connection = self._connect()
            try:
                rows = connection.execute(
                    """
                    SELECT * FROM persons
                    ORDER BY last_discussed DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.Error as exc:
                self.logger.error(f"list_persons failed: {exc}")
                return []
            finally:
                connection.close()

    def add_person_fact(
        self,
        person_id: int,
        content: str,
        fact_type: str = "note",
        source: str = "user",
        confidence: float = 0.8,
    ) -> bool:
        content = str(content or "").strip()
        if not content or not person_id:
            return False
        with self._lock:
            connection = self._connect()
            try:
                exists = connection.execute(
                    """
                    SELECT id FROM person_facts
                    WHERE person_id = ?
                      AND is_current = 1
                      AND content = ?
                    LIMIT 1
                    """,
                    (int(person_id), content),
                ).fetchone()
                if exists:
                    return True
                connection.execute(
                    """
                    INSERT INTO person_facts
                    (person_id, fact_type, content, source, confidence)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        int(person_id),
                        fact_type or "note",
                        content,
                        source or "user",
                        float(confidence),
                    ),
                )
                connection.execute(
                    """
                    UPDATE persons
                    SET last_discussed = CURRENT_TIMESTAMP,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (int(person_id),),
                )
                connection.commit()
                return True
            except sqlite3.Error as exc:
                self.logger.error(f"add_person_fact failed: {exc}")
                return False
            finally:
                connection.close()

    def get_person_facts(self, person_id: int, limit: int = 20):
        limit = max(1, min(int(limit), 100))
        with self._lock:
            connection = self._connect()
            try:
                rows = connection.execute(
                    """
                    SELECT * FROM person_facts
                    WHERE person_id = ? AND is_current = 1
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (int(person_id), limit),
                ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.Error as exc:
                self.logger.error(f"get_person_facts failed: {exc}")
                return []
            finally:
                connection.close()

    def add_episode(
        self,
        summary: str,
        people: str = "",
        emotion: str = "",
        source_excerpt: str = "",
    ) -> bool:
        summary = str(summary or "").strip()
        if not summary:
            return False
        with self._lock:
            connection = self._connect()
            try:
                connection.execute(
                    """
                    INSERT INTO episodes
                    (summary, people, emotion, source_excerpt)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        summary,
                        people or "",
                        emotion or "",
                        source_excerpt or "",
                    ),
                )
                connection.commit()
                return True
            except sqlite3.Error as exc:
                self.logger.error(f"add_episode failed: {exc}")
                return False
            finally:
                connection.close()

    def search_episodes(self, query: str, limit: int = 5):
        query = str(query or "").strip()
        limit = max(1, min(int(limit), 50))
        with self._lock:
            connection = self._connect()
            try:
                if not query:
                    rows = connection.execute(
                        """
                        SELECT * FROM episodes
                        ORDER BY created_at DESC
                        LIMIT ?
                        """,
                        (limit,),
                    ).fetchall()
                else:
                    like = f"%{query}%"
                    rows = connection.execute(
                        """
                        SELECT * FROM episodes
                        WHERE summary LIKE ?
                           OR people LIKE ?
                           OR source_excerpt LIKE ?
                        ORDER BY created_at DESC
                        LIMIT ?
                        """,
                        (like, like, like, limit),
                    ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.Error as exc:
                self.logger.error(f"search_episodes failed: {exc}")
                return []
            finally:
                connection.close()



# ==============================================================

Database = MemoryDatabase