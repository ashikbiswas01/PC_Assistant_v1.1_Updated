from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from core.logger import get_logger


@dataclass
class NewsItem:
    """Single news headline with optional details."""

    id: str
    title: str
    summary: str
    category: str  # "national" | "international"
    source: str = ""
    url: str = ""
    fetched_at: float = 0.0
    offered: bool = False  # soft-ask already spoken/sent
    user_declined: bool = False
    headline_told: bool = False  # Boss heard the title
    details_told: bool = False
    full_text: str = ""
    # Bangla explanations (AI — not English copy-paste)
    bangla_headline: str = ""
    bangla_details: str = ""
    # Viral monitor metadata
    label: str = ""  # "" | "important" | "viral" | "unverified"
    verification: str = "single_source"  # single_source | corroborated | unverified
    notified: bool = False
    first_seen_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def category_bn(self) -> str:
        return "জাতীয়" if self.category == "national" else "আন্তর্জাতিক"




class NewsService:
    """
    JARVIS News Service

    Flow (Boss rules):
    - API connected; while PC is ON, poll for recent news
    - New item → soft ask (no title yet):
        "বস, একটা জাতীয়/আন্তর্জাতিক খবর এসেছে, বলব?"
    - Boss says হ্যাঁ / বলো → only SHIRONAM (headline)
    - Boss says ডিটেলস → full details
    - Boss silent or না → do not force; remind again after 30 min
    - PC was OFF → on startup, if unheard news exists:
        "বস, খবর আছে..." then same হ্যাঁ/বলো flow
    - National and international kept separate in wording
    """


    # Prefer real Bangladeshi newspapers & news channels
    NATIONAL_DOMAINS = [
        "prothomalo.com",
        "bdnews24.com",
        "thedailystar.net",
        "dhakatribune.com",
        "jugantor.com",
        "ittefaq.com.bd",
        "banglatribune.com",
        "samakal.com",
        "kalerkantho.com",
        "bssnews.net",
        "jagonews24.com",
        "banglanews24.com",
        "ntvbd.com",
        "channelionline.com",
        "somoynews.tv",
        "independent24.com",
        "bbc.com",
        "dw.com",
    ]

    # Prefer major international news outlets / agencies
    INTERNATIONAL_DOMAINS = [
        "reuters.com",
        "apnews.com",
        "bbc.com",
        "aljazeera.com",
        "theguardian.com",
        "nytimes.com",
        "cnn.com",
        "dw.com",
        "france24.com",
        "scmp.com",
        "bloomberg.com",
        "ft.com",
        "wsj.com",
        "economist.com",
        "npr.org",
    ]

    NATIONAL_QUERIES = [
        "Bangladesh breaking news today",
        "Bangladesh politics economy latest headlines",
        "বাংলাদেশ আজকের প্রধান খবর",
        "Dhaka latest news today",
        "site:prothomalo.com OR site:bdnews24.com Bangladesh news",
    ]

    INTERNATIONAL_QUERIES = [
        "world breaking news today top headlines",
        "international news last 24 hours",
        "global top stories today politics economy technology",
    ]

    # Titles that look like portal homepages / aggregators, not real stories
    _GENERIC_TITLE_HINTS = (
        "latest news",
        "breaking news",
        "top stories",
        "today's news",
        "news updates",
        "get bangladesh news",
        "national and international",
        "world news |",
        "international headlines",
        "home -",
        "homepage",
        "finance news:",
        "school assembly",
        "news wrap:",
        "live coverage",
        "breaking updates",
        "top national, sports",
        "curated for",
        "@highlight",
        "#breakingnews",
        "facebook",
        " | today's latest",
        "news today in bangladesh",
    )



    def __init__(
        self,
        data_dir: Optional[Path] = None,
        tavily_client: Any = None,
        poll_interval_seconds: int = 600,
        max_stored: int = 40,
        on_new_headline: Optional[Callable[[NewsItem], None]] = None,
        on_reminder: Optional[Callable[[NewsItem], None]] = None,
    ) -> None:
        self.logger = get_logger("NewsService")

        from config import DATA_DIR, BASE_DIR

        self.data_dir = Path(data_dir or DATA_DIR)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.store_path = self.data_dir / "news_store.json"

        self.tavily = tavily_client
        self.poll_interval = max(120, int(poll_interval_seconds))
        self.max_stored = max(10, int(max_stored))

        self.on_new_headline = on_new_headline
        self.on_reminder = on_reminder
        # Optional: callable(prompt: str) -> str  (Groq/AI for Bangla explain)
        self._ai_ask: Optional[Callable[[str], str]] = None


        self.preference: Optional[str] = None  # "national" | "international" | "both"
        self.items: list[NewsItem] = []
        self._seen_ids: set[str] = set()
        self._pending_offer: Optional[NewsItem] = None
        # "ask" = waiting for হ্যাঁ/বলো | "headline" = title told, waiting for details/no
        self._pending_stage: str = "ask"
        self._offer_asked_at: float = 0.0
        self._reminder_queue: list[NewsItem] = []

        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_poll = 0.0
        self._last_reminder_at = 0.0
        self._reminder_gap = 1800.0  # 30 minutes — silent/declined re-ask

        # After unlock: prepared BD viral/national items (not spoken yet).
        # After "NEWS": last spoken headlines so "DETAILS" can expand the latest.
        self._prepared_unlock_items: list[NewsItem] = []
        self._last_told_items: list[NewsItem] = []
        self._last_told_index: int = 0  # default to first (most recent) headline

        # Viral / important monitor (opt-in via config)
        self._viral_mode: bool = False
        self._max_startup_alerts: int = 5
        self._pending_important: list[str] = []  # news ids surviving restart

        self._load_store()


    # =========================================================
    # PERSISTENCE
    # =========================================================

    def _load_store(self) -> None:
        try:
            if not self.store_path.exists():
                return
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            self.preference = raw.get("preference")
            for row in raw.get("items", []):
                item = NewsItem(
                    id=str(row.get("id", "")),
                    title=str(row.get("title", "")),
                    summary=str(row.get("summary", "")),
                    category=str(row.get("category", "national")),
                    source=str(row.get("source", "")),
                    url=str(row.get("url", "")),
                    fetched_at=float(row.get("fetched_at", 0) or 0),
                    offered=bool(row.get("offered", False)),
                    user_declined=bool(row.get("user_declined", False)),
                    headline_told=bool(row.get("headline_told", False)),
                    details_told=bool(row.get("details_told", False)),
                    full_text=str(row.get("full_text", "")),
                    bangla_headline=str(row.get("bangla_headline", "")),
                    bangla_details=str(row.get("bangla_details", "")),
                    label=str(row.get("label", "") or ""),
                    verification=str(
                        row.get("verification", "single_source") or "single_source"
                    ),
                    notified=bool(row.get("notified", False)),
                    first_seen_at=float(
                        row.get("first_seen_at", 0)
                        or row.get("fetched_at", 0)
                        or 0
                    ),
                )

                if item.id and item.id not in self._seen_ids:
                    self.items.append(item)
                    self._seen_ids.add(item.id)
            pending = raw.get("pending_important") or []
            if isinstance(pending, list):
                self._pending_important = [str(x) for x in pending if x]
            self.logger.info(
                "News store loaded: %s items, preference=%s, pending=%s",
                len(self.items),
                self.preference,
                len(self._pending_important),
            )
        except Exception as exc:
            self.logger.warning("News store load failed: %s", exc)

    def _save_store(self) -> None:
        try:
            payload = {
                "preference": self.preference,
                "updated_at": datetime.now().isoformat(),
                "pending_important": list(self._pending_important),
                "items": [i.to_dict() for i in self.items[-self.max_stored :]],
            }
            self.store_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            self.logger.warning("News store save failed: %s", exc)

    # =========================================================
    # PREFERENCE
    # =========================================================

    def set_preference(self, choice: str) -> str:
        """
        choice: national | international | both
        Returns Bangla confirmation message.
        """
        c = (choice or "").strip().lower()
        if c in {"national", "n", "bd", "bangladesh", "জাতীয়", "ন্যাশনাল", "দেশি"}:
            self.preference = "national"
            msg = "ঠিক আছে বস, জাতীয় নিউজ ফলো করব।"
        elif c in {
            "international",
            "i",
            "world",
            "global",
            "আন্তর্জাতিক",
            "ইন্টারন্যাশনাল",
            "বিদেশি",
        }:
            self.preference = "international"
            msg = "ঠিক আছে বস, আন্তর্জাতিক নিউজ ফলো করব।"
        else:
            self.preference = "both"
            msg = "ঠিক আছে বস, জাতীয় আর আন্তর্জাতিক দুইটাই ফলো করব।"

        self._save_store()
        return msg

    def preference_question(self) -> str:
        return (
            "বস, আপনি ইন্টারন্যাশনাল নিউজ শুনবেন নাকি ন্যাশনাল নিউজ শুনবেন? "
            "বলুন: জাতীয়, আন্তর্জাতিক, অথবা দুইটাই।"
        )

    def prepare_unlock_news(self, limit: int = 5) -> int:
        """
        On unlock: fetch & remember latest viral/important Bangladesh news.
        Does NOT speak anything — Boss asks "NEWS" later for headlines.

        Prefers Prothom Alo, then other BD national domains.
        Returns number of items prepared.
        """
        if self.preference is None:
            self.preference = "national"
            self._save_store()

        prothom_domains = ["prothomalo.com"]
        items: list[NewsItem] = []
        try:
            for q in (
                "site:prothomalo.com Bangladesh news today",
                "বাংলাদেশ আজকের প্রধান খবর site:prothomalo.com",
                "Bangladesh breaking news viral Prothom Alo",
            ):
                for row in self._search(q, domains=prothom_domains):
                    title = str(row.get("title") or "").strip()
                    content = str(
                        row.get("content") or row.get("snippet") or ""
                    ).strip()
                    url = str(row.get("url") or "").strip()
                    if not title or self._is_generic_title(title):
                        continue
                    nid = self._make_id(title, url)
                    if any(c.title.lower() == title.lower() for c in items):
                        continue
                    source = (
                        str(row.get("source") or "").strip()
                        or self._source_from_url(url)
                        or "Prothom Alo"
                    )
                    items.append(
                        NewsItem(
                            id=nid,
                            title=title,
                            summary=content[:400] if content else title,
                            category="national",
                            source=source,
                            url=url,
                            fetched_at=time.time(),
                            full_text=content[:1500] if content else title,
                        )
                    )
                    if len(items) >= limit:
                        break
                if len(items) >= limit:
                    break
        except Exception as exc:
            self.logger.warning("Prothom Alo unlock prepare failed: %s", exc)

        if len(items) < limit:
            try:
                extra = self.fetch_category("national")
                for it in extra:
                    if any(c.title.lower() == it.title.lower() for c in items):
                        continue
                    items.append(it)
                    if len(items) >= limit:
                        break
            except Exception as exc:
                self.logger.warning("National unlock prepare failed: %s", exc)

        if not items:
            with self._lock:
                pool = [
                    i
                    for i in self.items
                    if i.category == "national" and not i.details_told
                ]
            items = list(reversed(pool[-limit:]))

        if items:
            self.ingest(items)
            self._prepared_unlock_items = items[:limit]
            self._save_store()
            self.logger.info(
                "Unlock news prepared: %s national items ready for NEWS command.",
                len(self._prepared_unlock_items),
            )
        else:
            self._prepared_unlock_items = []
            self.logger.info("Unlock news prepare: no national items found.")

        return len(self._prepared_unlock_items)

    def get_unlock_national_brief(self) -> str:
        """
        Legacy helper: prepare + return one short national brief string.
        Prefer prepare_unlock_news() + explicit NEWS command for the new flow.
        """
        self.prepare_unlock_news(limit=3)
        if not self._prepared_unlock_items:
            return "বস, এখন নতুন জাতীয় খবর পাইনি।"
        item = self._prepared_unlock_items[0]
        item.headline_told = True
        bn = self.ensure_bangla_headline(item)
        src = item.source or "জাতীয়"
        self._last_told_items = [item]
        self._last_told_index = 0
        self._save_store()
        return f"বস, জাতীয় আপডেট ({src}): {bn}"

    def mark_headlines_told(self, items: list[NewsItem]) -> None:
        """Remember which headlines were just spoken so DETAILS works."""
        for it in items:
            it.headline_told = True
        self._last_told_items = list(items)
        self._last_told_index = 0
        if items:
            # Also set pending so existing DETAILS path works
            self._pending_offer = items[0]
            self._pending_stage = "headline"
        self._save_store()

    def tell_details_for_last(self) -> Optional[str]:
        """
        DETAILS after NEWS: expand the most recently mentioned headline.
        Falls back to pending-offer path if available.
        """
        item: Optional[NewsItem] = None
        if self._pending_offer is not None and self._pending_stage in {
            "headline",
            "ask",
        }:
            item = self._pending_offer
        elif self._last_told_items:
            idx = max(0, min(self._last_told_index, len(self._last_told_items) - 1))
            item = self._last_told_items[idx]

        if item is None:
            return None

        item.headline_told = True
        item.details_told = True
        item.user_declined = False
        bn_h = self.ensure_bangla_headline(item)
        bn_d = self.ensure_bangla_details(item)
        tag = item.category_bn
        # Keep pending cleared after details
        if self._pending_offer is not None and self._pending_offer.id == item.id:
            self._pending_offer = None
            self._pending_stage = "ask"
        self._save_store()
        return (
            f"বস, {tag} খবরের বিস্তারিত:\n"
            f"{bn_h}\n\n"
            f"{bn_d}"
        )

    # =========================================================
    # FETCH
    # =========================================================

    def _make_id(self, title: str, url: str) -> str:
        key = f"{title.strip().lower()}|{url.strip().lower()}"
        return str(abs(hash(key)))

    def _is_generic_title(self, title: str) -> bool:
        t = (title or "").strip().lower()
        if not t or len(t) < 18:
            return True
        for hint in self._GENERIC_TITLE_HINTS:
            if hint in t:
                return True
        # Section / portal style: ends with "news" only, or very short
        words = t.split()
        if len(words) <= 4 and ":" not in t:
            return True
        # Titles that are mostly the site name
        if t.endswith(" bangladesh") and len(words) <= 6:
            return True
        return False


    def _source_from_url(self, url: str) -> str:
        """Extract readable news-channel / newspaper name from URL."""
        try:
            from urllib.parse import urlparse

            host = (urlparse(url).netloc or "").lower()
            if host.startswith("www."):
                host = host[4:]
            # Map common domains → friendly names
            name_map = {
                "prothomalo.com": "Prothom Alo",
                "bdnews24.com": "bdnews24",
                "thedailystar.net": "The Daily Star",
                "dhakatribune.com": "Dhaka Tribune",
                "jugantor.com": "Jugantor",
                "ittefaq.com.bd": "Ittefaq",
                "banglatribune.com": "Bangla Tribune",
                "samakal.com": "Samakal",
                "kalerkantho.com": "Kaler Kantho",
                "bssnews.net": "BSS",
                "jagonews24.com": "Jago News",
                "banglanews24.com": "BanglaNews24",
                "ntvbd.com": "NTV",
                "channelionline.com": "Channel i",
                "somoynews.tv": "Somoy TV",
                "independent24.com": "Independent",
                "reuters.com": "Reuters",
                "apnews.com": "AP",
                "bbc.com": "BBC",
                "aljazeera.com": "Al Jazeera",
                "theguardian.com": "The Guardian",
                "nytimes.com": "NY Times",
                "cnn.com": "CNN",
                "dw.com": "DW",
                "france24.com": "France 24",
                "bloomberg.com": "Bloomberg",
            }
            for domain, label in name_map.items():
                if host == domain or host.endswith("." + domain):
                    return label
            # Fallback: first part of domain
            if host:
                return host.split(".")[0].title()
        except Exception:
            pass
        return ""

    def _search(
        self,
        query: str,
        domains: Optional[list[str]] = None,
    ) -> list[dict[str, Any]]:
        if self.tavily is None:
            return []
        try:
            if hasattr(self.tavily, "search"):
                # Prefer news topic + last 2 days + real newspaper/channel domains
                kwargs: dict[str, Any] = {
                    "query": query,
                    "topic": "news",
                    "days": 2,
                    "max_results": 6,
                }
                if domains:
                    kwargs["include_domains"] = domains
                result = self.tavily.search(**kwargs)
            elif hasattr(self.tavily, "search_results"):
                result = self.tavily.search_results(query)
            else:
                return []

            if not isinstance(result, dict):
                return []
            if not result.get("success", True) and not result.get("results"):
                return []
            return list(result.get("results") or [])
        except Exception as exc:
            self.logger.warning("News search failed (%s): %s", query, exc)
            return []

    def fetch_category(self, category: str) -> list[NewsItem]:
        queries = (
            self.NATIONAL_QUERIES
            if category == "national"
            else self.INTERNATIONAL_QUERIES
        )
        domains = (
            self.NATIONAL_DOMAINS
            if category == "national"
            else self.INTERNATIONAL_DOMAINS
        )
        collected: list[NewsItem] = []
        now = time.time()

        for q in queries:
            for row in self._search(q, domains=domains):
                title = str(row.get("title") or "").strip()
                content = str(row.get("content") or row.get("snippet") or "").strip()
                url = str(row.get("url") or "").strip()
                if not title:
                    continue
                if self._is_generic_title(title):
                    continue
                # Prefer items that have real body text
                if content and len(content) < 40:
                    continue
                nid = self._make_id(title, url)
                if nid in self._seen_ids:
                    continue
                # Also skip if we already collected same title this round
                if any(c.title.lower() == title.lower() for c in collected):
                    continue
                source = str(row.get("source") or "").strip()
                if not source and url:
                    source = self._source_from_url(url)
                item = NewsItem(
                    id=nid,
                    title=title,
                    summary=content[:400] if content else title,
                    category=category,
                    source=source,
                    url=url,
                    fetched_at=now,
                    full_text=content[:1500] if content else title,
                )
                collected.append(item)
            if len(collected) >= 6:
                break

        # Fallback: if domain filter returned nothing, try without domains
        if not collected:
            for q in queries[:2]:
                for row in self._search(q, domains=None):
                    title = str(row.get("title") or "").strip()
                    content = str(row.get("content") or row.get("snippet") or "").strip()
                    url = str(row.get("url") or "").strip()
                    if not title or self._is_generic_title(title):
                        continue
                    if content and len(content) < 40:
                        continue
                    nid = self._make_id(title, url)
                    if nid in self._seen_ids:
                        continue
                    if any(c.title.lower() == title.lower() for c in collected):
                        continue
                    source = str(row.get("source") or "").strip() or self._source_from_url(url)
                    item = NewsItem(
                        id=nid,
                        title=title,
                        summary=content[:400] if content else title,
                        category=category,
                        source=source,
                        url=url,
                        fetched_at=now,
                        full_text=content[:1500] if content else title,
                    )
                    collected.append(item)
                if len(collected) >= 4:
                    break

        return collected


    def fetch_all(self) -> dict[str, list[NewsItem]]:
        national = self.fetch_category("national")
        international = self.fetch_category("international")
        return {"national": national, "international": international}

    def ingest(self, items: list[NewsItem], mark_new: bool = True) -> list[NewsItem]:
        """Add items; return only truly new ones."""
        fresh: list[NewsItem] = []
        with self._lock:
            for item in items:
                if not item.id or item.id in self._seen_ids:
                    continue
                self._seen_ids.add(item.id)
                self.items.append(item)
                fresh.append(item)
            if len(self.items) > self.max_stored:
                self.items = self.items[-self.max_stored :]
            self._save_store()
        return fresh if mark_new else fresh

    # =========================================================
    # STARTUP BRIEFING
    # =========================================================

    def startup_briefing_text(self) -> str:
        """
        Short life information: national + international snapshot.
        """
        data = self.fetch_all()
        all_new = self.ingest(data["national"] + data["international"])

        nat = data["national"][:3]
        intl = data["international"][:3]

        lines = ["বস, JARVIS অনলাইন। একটু লাইফ ইনফরমেশন দিচ্ছি।", ""]

        lines.append("🇧🇩 <b>জাতীয় নিউজ</b>")
        if nat:
            for i, it in enumerate(nat, 1):
                bn = self.ensure_bangla_headline(it)
                lines.append(f"{i}. {bn}")
        else:
            lines.append("এখন নতুন জাতীয় হেডলাইন পাইনি।")

        lines.append("")
        lines.append("🌍 <b>আন্তর্জাতিক নিউজ</b>")
        if intl:
            for i, it in enumerate(intl, 1):
                bn = self.ensure_bangla_headline(it)
                lines.append(f"{i}. {bn}")
        else:
            lines.append("এখন নতুন আন্তর্জাতিক হেডলাইন পাইনি।")


        lines.append("")
        lines.append(self.preference_question())

        # Keep reference for voice (no HTML)
        self._last_briefing_plain = self._strip_html("\n".join(lines))
        self._last_briefing_html = "\n".join(lines)
        self.logger.info(
            "Startup briefing ready (%s national, %s international, %s new)",
            len(nat),
            len(intl),
            len(all_new),
        )
        return self._last_briefing_html

    def startup_briefing_plain(self) -> str:
        html = getattr(self, "_last_briefing_html", None)
        if not html:
            html = self.startup_briefing_text()
        return self._strip_html(html)

    @staticmethod
    def _strip_html(text: str) -> str:
        return (
            text.replace("<b>", "")
            .replace("</b>", "")
            .replace("<i>", "")
            .replace("</i>", "")
        )

    def headlines_for_preference(self, limit: int = 5) -> list[NewsItem]:
        pref = self.preference or "both"
        with self._lock:
            if pref == "national":
                pool = [i for i in self.items if i.category == "national"]
            elif pref == "international":
                pool = [i for i in self.items if i.category == "international"]
            else:
                pool = list(self.items)
            return list(reversed(pool[-limit:]))

    def refresh_and_headlines(self, limit: int = 5) -> list[NewsItem]:
        """
        Force a fresh poll (according to preference), then return latest headlines.
        Used when Boss explicitly asks for news.
        """
        try:
            self.poll_once()
        except Exception as exc:
            self.logger.warning("refresh_and_headlines poll failed: %s", exc)
        return self.headlines_for_preference(limit)


    def format_headlines(self, items: list[NewsItem], html: bool = True) -> str:
        if not items:
            return "বস, এই মুহূর্তে নতুন হেডলাইন নেই।"
        lines = []
        for i, it in enumerate(items, 1):
            tag = "🇧🇩" if it.category == "national" else "🌍"
            bn = self.ensure_bangla_headline(it)
            title = f"<b>{bn}</b>" if html else bn
            src = f" — {it.source}" if it.source else ""
            lines.append(f"{tag} {i}. {title}{src}")
        return "\n".join(lines)

    # =========================================================
    # BANGLA EXPLAIN (not English copy-paste)
    # =========================================================

    def set_ai_ask(self, fn: Optional[Callable[[str], str]]) -> None:
        """Wire Groq/AI: fn(prompt) -> reply text."""
        self._ai_ask = fn

    def _ai_complete(self, prompt: str) -> str:
        if self._ai_ask is None:
            return ""
        try:
            out = self._ai_ask(prompt)
            return (out or "").strip()
        except Exception as exc:
            self.logger.warning("News Bangla AI failed: %s", exc)
            return ""

    def ensure_bangla_headline(self, item: NewsItem) -> str:
        """
        Natural Bangla one-line explanation of the story.
        Never dump English title as-is when AI is available.
        """
        if item.bangla_headline:
            return item.bangla_headline

        prompt = (
            "তুমি JARVIS। নিচের ইংরেজি/মিশ্র নিউজ হেডলাইন ও সারাংশ পড়ে "
            "বাংলায় এক লাইনে সহজ করে বুঝিয়ে লেখো — বন্ধুর মতো, রোবটের মতো না।\n"
            "নিয়ম:\n"
            "- শুধু বাংলায় লেখো (ইংরেজি শব্দ দরকার হলে ন্যূনতম)\n"
            "- ইংরেজি হেডলাইন কপি-পেস্ট করো না\n"
            "- এক লাইন, সর্বোচ্চ ২৫ শব্দ\n"
            "- অতিরিক্ত ব্যাখ্যা, Markdown, URL দিও না\n"
            "- শুধু সেই এক লাইন রিটার্ন করো\n\n"
            f"Category: {item.category_bn}\n"
            f"Title: {item.title}\n"
            f"Summary: {(item.summary or '')[:500]}\n"
        )
        bn = self._ai_complete(prompt)
        if not bn:
            # Fallback: keep short Bangla wrapper if AI down
            bn = f"{item.category_bn} খবর — {item.title}"
        item.bangla_headline = bn
        self._save_store()
        return bn

    def ensure_bangla_details(self, item: NewsItem) -> str:
        """Natural Bangla explanation of the full story for voice."""
        if item.bangla_details:
            return item.bangla_details

        body = (item.full_text or item.summary or item.title)[:1800]
        prompt = (
            "তুমি JARVIS। নিচের নিউজ পড়ে বাংলায় সহজ ভাষায় বুঝিয়ে বলো।\n"
            "নিয়ম:\n"
            "- পুরোটা বাংলায় (ইংরেজি কপি-পেস্ট নয়)\n"
            "- ৩–৬ বাক্য, কথ্য স্টাইল — বসকে বন্ধুর মতো বলছো\n"
            "- গুরুত্বপূর্ণ তথ্য রাখো, অপ্রয়োজনীয় বাদ\n"
            "- Markdown, URL, ইংরেজি হেডলাইন পুনরাবৃত্তি করো না\n"
            "- শুধু বাংলা ব্যাখ্যা রিটার্ন করো\n\n"
            f"Category: {item.category_bn}\n"
            f"Title: {item.title}\n"
            f"Content:\n{body}\n"
        )
        bn = self._ai_complete(prompt)
        if not bn:
            bn = (
                f"{item.category_bn} খবরের সারাংশ: "
                f"{(item.summary or item.title)[:400]}"
            )
        item.bangla_details = bn
        self._save_store()
        return bn


    # =========================================================
    # LIVE UPDATE / OFFER (two-stage: ask → headline → details)
    # =========================================================

    def poll_once(self) -> list[NewsItem]:
        """Fetch according to preference; return brand-new items."""
        pref = self.preference or "both"
        fresh: list[NewsItem] = []
        if pref in {"national", "both"}:
            fresh.extend(self.fetch_category("national"))
        if pref in {"international", "both"}:
            fresh.extend(self.fetch_category("international"))
        new_items = self.ingest(fresh)
        self._last_poll = time.time()
        return new_items

    def offer_message(self, item: NewsItem) -> str:
        """Soft ask — NO title yet. National / international separate. Short form."""
        return f"বস, একটা {item.category_bn} খবর আছে। বলব?"

    def reminder_message(self, item: NewsItem) -> str:
        return f"বস, আগের {item.category_bn} খবরটা এখনো শোনেননি। বলব?"

    def startup_pending_message(self, item: NewsItem) -> str:
        """PC was off; on boot tell Boss news is waiting."""
        return f"বস, একটা {item.category_bn} খবর আছে। বলব?"

    def mark_offered(self, item: NewsItem) -> None:
        """Soft-ask sent; wait for হ্যাঁ/বলো (do not reveal title yet)."""
        item.offered = True
        item.user_declined = False
        self._pending_offer = item
        self._pending_stage = "ask"
        self._offer_asked_at = time.time()
        # Remove from reminder queue if re-offering
        self._reminder_queue = [x for x in self._reminder_queue if x.id != item.id]
        self._save_store()

    def has_pending_offer(self) -> bool:
        return self._pending_offer is not None

    def pending_stage(self) -> str:
        return self._pending_stage if self._pending_offer else ""

    def tell_headline(self) -> Optional[str]:
        """
        Boss said হ্যাঁ / বলো → Bangla shironam (explained, not English paste).
        Then wait for 'ডিটেলস' or না.
        """
        item = self._pending_offer
        if item is None:
            if self._reminder_queue:
                item = self._reminder_queue.pop(0)
                self._pending_offer = item
            else:
                return None
        item.headline_told = True
        item.user_declined = False
        self._pending_stage = "headline"
        self._offer_asked_at = time.time()
        bn = self.ensure_bangla_headline(item)
        self._save_store()
        src = f" ({item.source})" if item.source else ""
        return (
            f"বস, {item.category_bn} খবর{src}:\n"
            f"📰 {bn}\n\n"
            f"আরও বিস্তারিত চাইলে বলুন ডিটেলস। না চাইলে না বলুন।"
        )

    def tell_details(self) -> Optional[str]:
        """Boss asked for details — Bangla explanation, not English dump."""
        item = self._pending_offer
        if item is None:
            return None
        if self._pending_stage == "ask" and not item.headline_told:
            item.headline_told = True
        item.details_told = True
        item.user_declined = False
        bn_h = self.ensure_bangla_headline(item)
        bn_d = self.ensure_bangla_details(item)
        tag = item.category_bn
        self._pending_offer = None
        self._pending_stage = "ask"
        self._reminder_queue = [x for x in self._reminder_queue if x.id != item.id]
        self._save_store()
        return (
            f"বস, {tag} খবরের বিস্তারিত:\n"
            f"{bn_h}\n\n"
            f"{bn_d}"
        )


    def accept_pending(self) -> Optional[str]:
        """
        Compatibility: if stage is ask → headline;
        if stage is headline → details.
        Prefer explicit tell_headline / tell_details from voice layer.
        """
        if self._pending_offer is None and self._reminder_queue:
            self._pending_offer = self._reminder_queue.pop(0)
            self._pending_stage = "ask"
        if self._pending_offer is None:
            return None
        if self._pending_stage == "headline" or self._pending_offer.headline_told:
            return self.tell_details()
        return self.tell_headline()

    def decline_pending(self) -> str:
        """Boss said না / থাক / পরে — queue for 30-min reminder, do not force."""
        item = self._pending_offer
        if item is None:
            return "ঠিক আছে বস, কোনো পেন্ডিং খবর নেই।"
        item.user_declined = True
        item.offered = True
        if item not in self._reminder_queue and not item.details_told:
            self._reminder_queue.append(item)
        self._pending_offer = None
        self._pending_stage = "ask"
        self._save_store()
        return "ঠিক আছে বস, চুপ করে থাকছি। ৩০ মিনিট পর আবার মনে করাব।"

    def queue_for_reminder_if_silent(self) -> None:
        """
        If soft-ask was made and Boss stayed silent past reminder gap,
        move current pending into reminder queue (do not force now).
        """
        item = self._pending_offer
        if item is None:
            return
        if self._pending_stage not in {"ask", "headline"}:
            return
        if time.time() - self._offer_asked_at < self._reminder_gap:
            return
        item.user_declined = True
        if item not in self._reminder_queue and not item.details_told:
            self._reminder_queue.append(item)
        self._pending_offer = None
        self._pending_stage = "ask"
        self._save_store()

    def next_reminder(self) -> Optional[NewsItem]:
        """Return next item to soft-re-ask after 30 min gap."""
        now = time.time()
        # First: silent current pending → move to queue
        self.queue_for_reminder_if_silent()

        if now - self._last_reminder_at < self._reminder_gap:
            return None
        if self._pending_offer is not None:
            return None  # already waiting on Boss
        if not self._reminder_queue:
            return None
        item = self._reminder_queue[0]
        self._last_reminder_at = now
        return item

    def unheard_items(self, limit: int = 5) -> list[NewsItem]:
        """Items not yet fully delivered (for PC-on-after-off)."""
        with self._lock:
            pool = [
                i
                for i in self.items
                if not i.details_told and not (i.headline_told and i.user_declined)
            ]
            # Prefer never-offered / never-told
            pool.sort(
                key=lambda x: (
                    x.headline_told,
                    x.offered,
                    -x.fetched_at,
                )
            )
            return pool[:limit]

    def take_startup_pending(self) -> Optional[NewsItem]:
        """
        When PC turns on: pick one unheard news and soft-ask.
        """
        if self._pending_offer is not None:
            return self._pending_offer
        items = self.unheard_items(1)
        if not items:
            return None
        item = items[0]
        self.mark_offered(item)
        return item


    # =========================================================
    # BACKGROUND THREAD
    # =========================================================

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._loop,
            name="JARVIS-NewsService",
            daemon=True,
        )
        self._thread.start()
        self.logger.info("NewsService background poll started.")

    def stop(self) -> None:
        self._running = False
        self.logger.info("NewsService stopped.")

    def _loop(self) -> None:
        # First poll a bit after startup so briefing can finish
        time.sleep(45)
        while self._running:
            try:
                new_items = self.poll_once()
                # One soft-ask at a time. Extra new items wait in reminder queue.
                if new_items:
                    if self._pending_offer is None and self.on_new_headline:
                        first, *rest = new_items
                        for extra in rest:
                            if extra not in self._reminder_queue and not extra.details_told:
                                self._reminder_queue.append(extra)
                        try:
                            self.on_new_headline(first)
                        except Exception as exc:
                            self.logger.warning("on_new_headline error: %s", exc)
                    else:
                        for item in new_items:
                            if item not in self._reminder_queue and not item.details_told:
                                self._reminder_queue.append(item)

                reminder = self.next_reminder()
                if reminder and self.on_reminder:
                    try:
                        self.on_reminder(reminder)
                    except Exception as exc:
                        self.logger.warning("on_reminder error: %s", exc)

            except Exception as exc:
                self.logger.warning("News poll loop error: %s", exc)


            # sleep in small chunks so stop() is responsive
            for _ in range(max(1, self.poll_interval // 5)):
                if not self._running:
                    break
                time.sleep(5)
