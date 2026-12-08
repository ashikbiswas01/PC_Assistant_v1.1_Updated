"""
Person-specific + episodic memory helpers for JARVIS.

Extracts people mentions from Ashik's messages, stores user-reported
facts as opinions/statements (not objective truth), and builds compact
retrieval context for the companion prompt.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from core.logger import get_logger
from memory.database import MemoryDatabase


# Common Bengali / English name-ish tokens after relationship cues
_PERSON_PATTERNS = [
    # "রিয়ার সঙ্গে", "রিয়ার সাথে"
    re.compile(
        r"([A-Za-z\u0980-\u09FF]{2,24})(?:ের|র)?\s*"
        r"(?:সঙ্গে|সাথে|সঙ্গে| সাথে|কে|কেও)",
        re.UNICODE,
    ),
    # "রিয়া আমাকে", "Riya messaged"
    re.compile(
        r"\b([A-Z][a-z]{2,20})\b",
    ),
    re.compile(
        r"([কখগঘঙচছজঝঞটঠডঢণতথদধনপফবভমযরলশষসহড়ঢ়য়]{2,16})"
        r"(?:\s+(?:আমাকে|আজ|নাকি|কিন্তু))",
        re.UNICODE,
    ),
]

_STOP_NAMES = {
    "আমি", "তুমি", "আজ", "কাল", "একটা", "কথা", "সঙ্গে", "সাথে",
    "মেয়ে", "মেয়েটা", "ছেলে", "বন্ধু", "আচ্ছা", "না", "হ্যাঁ",
    "the", "and", "with", "today", "girl", "boy", "friend",
    "jarvis", "জার্ভিস", "boss",
}


class PersonMemoryManager:
    """High-level person + episode operations over MemoryDatabase."""

    def __init__(self, database: Optional[MemoryDatabase] = None) -> None:
        self.logger = get_logger("PersonMemory")
        self.database = database or MemoryDatabase()

    def extract_person_names(self, text: str) -> list[str]:
        text = str(text or "").strip()
        if not text:
            return []
        found: list[str] = []
        for pat in _PERSON_PATTERNS:
            for m in pat.finditer(text):
                name = (m.group(1) or "").strip(" ।,.!?")
                if not name or name.lower() in _STOP_NAMES or name in _STOP_NAMES:
                    continue
                if len(name) < 2:
                    continue
                # Prefer title-case / Bengali names
                if name not in found:
                    found.append(name)
        return found[:5]

    def observe_user_message(self, message: str) -> list[str]:
        """
        Heuristic: if Ashik talks about someone, upsert person + fact/episode.
        Returns list of canonical names touched.
        """
        message = str(message or "").strip()
        if not message:
            return []

        names = self.extract_person_names(message)
        touched: list[str] = []

        # Descriptive adjectives often used about people
        descriptors: list[str] = []
        low = message.lower()
        desc_map = [
            ("মিষ্টি", "Ashik described them as sweet (মিষ্টি)."),
            ("রাগী", "Ashik described them as somewhat short-tempered (রাগী)."),
            ("ভালো", "Ashik spoke positively about them."),
            ("খারাপ", "Ashik spoke negatively about them."),
            ("ক্লাসমেট", "Ashik mentioned them as a classmate."),
            ("বন্ধু", "Ashik mentioned friendship context."),
            ("girlfriend", "Ashik used the word girlfriend in context."),
            ("boyfriend", "Ashik used the word boyfriend in context."),
        ]
        for key, label in desc_map:
            if key in message or key in low:
                descriptors.append(label)

        for name in names:
            pid = self.database.upsert_person(canonical_name=name)
            if not pid:
                continue
            touched.append(name)
            # Store the utterance as a user-sourced episode fact
            self.database.add_person_fact(
                person_id=pid,
                content=f"Ashik said: {message[:240]}",
                fact_type="utterance",
                source="user",
                confidence=0.7,
            )
            for d in descriptors:
                self.database.add_person_fact(
                    person_id=pid,
                    content=d,
                    fact_type="opinion",
                    source="user",
                    confidence=0.75,
                )

        if names:
            self.database.add_episode(
                summary=message[:280],
                people=",".join(names),
                emotion="",
                source_excerpt=message[:200],
            )

        return touched

    def retrieve_context_for_message(
        self,
        message: str,
        max_people: int = 3,
        max_facts: int = 6,
    ) -> str:
        """Compact person + episode context string for the AI prompt."""
        names = self.extract_person_names(message)
        lines: list[str] = []

        # Always include recently discussed people if message is short follow-up
        candidates = list(names)
        if not candidates:
            recent = self.database.list_persons(limit=2)
            for p in recent:
                candidates.append(str(p.get("canonical_name") or ""))

        seen: set[str] = set()
        for name in candidates[:max_people]:
            if not name or name in seen:
                continue
            seen.add(name)
            person = self.database.find_person_by_name(name)
            if not person:
                continue
            pid = int(person["id"])
            rel = (person.get("relationship") or "").strip()
            header = f"Person: {person.get('canonical_name')}"
            if rel:
                header += f" (relationship: {rel})"
            lines.append(header)
            facts = self.database.get_person_facts(pid, limit=max_facts)
            for f in facts:
                content = str(f.get("content") or "").strip()
                ftype = str(f.get("fact_type") or "note")
                if content:
                    lines.append(f"  - [{ftype}] {content}")

        episodes = self.database.search_episodes(message, limit=3)
        if not episodes and names:
            episodes = self.database.search_episodes(names[0], limit=3)
        if episodes:
            lines.append("Recent related events:")
            for ep in episodes:
                summary = str(ep.get("summary") or "").strip()
                if summary:
                    lines.append(f"  - {summary}")

        return "\n".join(lines).strip()

    def set_relationship(self, name: str, relationship: str) -> bool:
        name = str(name or "").strip()
        relationship = str(relationship or "").strip()
        if not name:
            return False
        pid = self.database.upsert_person(
            canonical_name=name,
            relationship=relationship,
        )
        return bool(pid)

    def correct_fact(
        self,
        name: str,
        new_content: str,
        fact_type: str = "correction",
    ) -> bool:
        person = self.database.find_person_by_name(name)
        if not person:
            return False
        return self.database.add_person_fact(
            person_id=int(person["id"]),
            content=new_content,
            fact_type=fact_type,
            source="user_correction",
            confidence=0.95,
        )
