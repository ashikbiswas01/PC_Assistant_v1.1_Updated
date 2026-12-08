from __future__ import annotations

import re
import urllib.parse
import webbrowser
from typing import Any, Optional

from core.logger import get_logger

try:
    from browser.website_finder import WebsiteFinder
except ImportError:
    try:
        from website_finder import WebsiteFinder
    except ImportError:
        WebsiteFinder = None  # type: ignore


class BrowserController:
    """
    Production-ready JARVIS Browser Controller.

    Responsibilities
    ----------------
    - Open known websites directly
    - Open explicit URLs directly
    - Open domains directly
    - Google search for normal queries
    - Support Bangla / Banglish website commands
    - Detect realtime-style queries
    - Provide compatibility APIs for JARVIS core

    This controller does NOT:
    - Scrape search engines
    - Perform DNS probing
    - Perform HTTP validation
    - Execute arbitrary JavaScript
    - Decide security permissions
    """

    USER_AGENT = (
        "Mozilla/5.0 "
        "(Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/131.0 Safari/537.36 "
        "JARVIS/1.0"
    )

    GOOGLE_SEARCH_URL = "https://www.google.com/search?q="

    COMMON_TLDS = (
        "com",
        "org",
        "net",
        "io",
        "ai",
        "co",
        "app",
        "dev",
        "me",
        "tv",
        "bd",
        "uk",
        "in",
        "us",
        "ca",
        "au",
    )

    # ==========================================================
    # DIRECT WEBSITE MAP
    # ==========================================================

    DIRECT_WEBSITES = {
        "facebook": "https://www.facebook.com",
        "fb": "https://www.facebook.com",

        "youtube": "https://www.youtube.com",
        "yt": "https://www.youtube.com",

        "google": "https://www.google.com",
        "gmail": "https://mail.google.com",

        "github": "https://github.com",
        "git hub": "https://github.com",

        "instagram": "https://www.instagram.com",
        "insta": "https://www.instagram.com",

        "whatsapp": "https://web.whatsapp.com",
        "discord": "https://discord.com/app",
        "reddit": "https://www.reddit.com",

        "linkedin": "https://www.linkedin.com",
        "twitter": "https://twitter.com",
        "x": "https://x.com",

        "tiktok": "https://www.tiktok.com",
        "telegram": "https://web.telegram.org",

        "spotify": "https://open.spotify.com",
        "netflix": "https://www.netflix.com",
        "amazon": "https://www.amazon.com",

        "chatgpt": "https://chatgpt.com",
        "openai": "https://openai.com",
        "gemini": "https://gemini.google.com",
        "claude": "https://claude.ai",
        "ollama": "https://ollama.com",

        "stackoverflow": "https://stackoverflow.com",
        "stack overflow": "https://stackoverflow.com",

        "wikipedia": "https://www.wikipedia.org",

        "google drive": "https://drive.google.com",
        "drive": "https://drive.google.com",

        "google docs": "https://docs.google.com",
        "google maps": "https://maps.google.com",
        "google translate": "https://translate.google.com",
        "google news": "https://news.google.com",

        "canva": "https://www.canva.com",
        "zoom": "https://zoom.us",

        "coursera": "https://www.coursera.org",
        "udemy": "https://www.udemy.com",

        "npm": "https://www.npmjs.com",
        "pypi": "https://pypi.org",
        "python": "https://www.python.org",

        # Frequently requested — open directly (no Google fallback)
        "hostinger": "https://www.hostinger.com",
        "moviebox": "https://www.moviebox.ph",
        "movie box": "https://www.moviebox.ph",
        "grok": "https://grok.x.ai",
        "grok ai": "https://grok.x.ai",
        "xai": "https://x.ai",
        "xhamster": "https://xhamster.com",
        "x hamster": "https://xhamster.com",
        "pinterest": "https://www.pinterest.com",
        "bing": "https://www.bing.com",
        "yahoo": "https://www.yahoo.com",
        "twitch": "https://www.twitch.tv",
        "notion": "https://www.notion.so",
        "figma": "https://www.figma.com",
        "dropbox": "https://www.dropbox.com",
        "paypal": "https://www.paypal.com",
        "ebay": "https://www.ebay.com",
        "daraz": "https://www.daraz.com.bd",
        "bkash": "https://www.bkash.com",
        "pathao": "https://pathao.com",
        "foodpanda": "https://www.foodpanda.com.bd",
    }

    # ==========================================================
    # INIT
    # ==========================================================

    def __init__(
        self,
        logger: Optional[Any] = None,
    ) -> None:

        self.logger = (
            logger
            if logger is not None
            else get_logger("BrowserController")
        )

        self.website_finder = None
        if WebsiteFinder is not None:
            try:
                self.website_finder = WebsiteFinder(logger=self.logger)
            except Exception as exc:
                self.logger.warning(
                    "WebsiteFinder initialization failed: %s",
                    exc,
                )
                self.website_finder = None

        self.logger.info(
            "Production browser controller initialized."
        )

    # ==========================================================
    # CLEAN QUERY
    # ==========================================================

    @staticmethod
    def _clean_query(query: str) -> str:
        query = str(query or "").strip()

        query = re.sub(
            r"\s+",
            " ",
            query,
        )

        return query.strip()

    # ==========================================================
    # COMPACT TEXT
    # ==========================================================

    @staticmethod
    def _compact(text: str) -> str:
        return re.sub(
            r"[^a-z0-9\u0980-\u09ff]",
            "",
            str(text or "").lower(),
        )

    # ==========================================================
    # URL DETECTION
    # ==========================================================

    @classmethod
    def _looks_like_url(
        cls,
        value: str,
    ) -> bool:

        value = str(value or "").strip()

        if not value:
            return False

        # ------------------------------------------------------
        # Explicit HTTP / HTTPS
        # ------------------------------------------------------

        if re.match(
            r"^https?://",
            value,
            flags=re.IGNORECASE,
        ):
            return True

        # ------------------------------------------------------
        # WWW URL
        # ------------------------------------------------------

        if re.match(
            r"^www\.",
            value,
            flags=re.IGNORECASE,
        ):
            return True

        # ------------------------------------------------------
        # Domain
        #
        # example.com
        # github.com
        # google.co.uk
        # ------------------------------------------------------

        domain_pattern = (
            r"^[a-zA-Z0-9-]+"
            r"(?:\.[a-zA-Z0-9-]+)+"
            r"(?::\d+)?"
            r"(?:/.*)?$"
        )

        return bool(
            re.match(
                domain_pattern,
                value,
            )
        )

    # ==========================================================
    # NORMALIZE WEBSITE NAME
    # ==========================================================

    @classmethod
    def normalize_website_name(
        cls,
        name: str,
    ) -> str:
        """
        Convert natural-language website command
        into a clean website name.

        Examples
        --------
        open facebook
            -> facebook

        open facebook.com
            -> facebook

        go to youtube
            -> youtube

        visit github
            -> github

        youtube open koro
            -> youtube

        youtube kholo
            -> youtube

        ওয়েবসাইট youtube খুলো
            -> youtube
        """

        text = str(name or "").strip().lower()

        if not text:
            return ""

        text = re.sub(
            r"\s+",
            " ",
            text,
        ).strip()

        # ------------------------------------------------------
        # PREFIXES
        # ------------------------------------------------------

        prefixes = (
            "open the website ",
            "open website ",
            "open the site ",
            "open site ",
            "go to ",
            "goto ",
            "visit ",
            "launch ",
            "show ",
            "website ",
            "site ",
            "open ",

            "ওয়েবসাইট ওপেন ",
            "ওয়েবসাইট ওপেন ",
            "ওয়েবসাইট খুলো ",
            "ওয়েবসাইট খুলো ",

            "ওপেন ",
            "খুলো ",
            "খোলো ",
            "খুলে দাও ",

            "ওয়েবসাইট ",
            "ওয়েবসাইট ",
        )

        changed = True

        while changed:
            changed = False

            for prefix in prefixes:
                if text.startswith(prefix):
                    text = text[len(prefix):].strip()
                    changed = True
                    break

        # ------------------------------------------------------
        # SUFFIXES
        # ------------------------------------------------------

        suffixes = (
            "open koro",
            "open kore dao",
            "open kor",
            "kore dao",

            "kholo",
            "khulo",
            "khul",

            "চালু করো",
            "চালু কর",
            "চালু করে দাও",

            "খুলো",
            "খোলো",
            "খুলে দাও",
            "খুলে দিন",
            "খুল",
        )

        changed = True

        while changed:
            changed = False

            for suffix in suffixes:

                if text.endswith(
                    " " + suffix
                ):
                    text = text[
                        :-(len(suffix) + 1)
                    ].strip()

                    changed = True
                    break

        # ------------------------------------------------------
        # REMOVE PROTOCOL
        # ------------------------------------------------------

        text = re.sub(
            r"^https?://",
            "",
            text,
            flags=re.IGNORECASE,
        )

        # ------------------------------------------------------
        # REMOVE WWW
        # ------------------------------------------------------

        text = re.sub(
            r"^www\.",
            "",
            text,
            flags=re.IGNORECASE,
        )

        # ------------------------------------------------------
        # REMOVE TRAILING SLASH
        # ------------------------------------------------------

        text = text.rstrip("/").strip()

        # ------------------------------------------------------
        # REMOVE COMMON TLD
        # ------------------------------------------------------

        tld_pattern = (
            r"\.(?:"
            + "|".join(
                re.escape(tld)
                for tld in cls.COMMON_TLDS
            )
            + r")$"
        )

        text = re.sub(
            tld_pattern,
            "",
            text,
            flags=re.IGNORECASE,
        )

        return text.strip()

    # ==========================================================
    # DIRECT WEBSITE RESOLUTION
    # ==========================================================

    @classmethod
    def _resolve_known_website(
        cls,
        target: str,
    ) -> str:

        clean = str(
            target or ""
        ).strip().lower()

        if not clean:
            return ""

        # ------------------------------------------------------
        # Exact match
        # ------------------------------------------------------

        direct_url = cls.DIRECT_WEBSITES.get(
            clean
        )

        if direct_url:
            return direct_url

        # ------------------------------------------------------
        # Compact match
        #
        # git hub -> github
        # stack overflow -> stackoverflow
        # ------------------------------------------------------

        compact_target = cls._compact(
            clean
        )

        for name, url in cls.DIRECT_WEBSITES.items():

            if cls._compact(name) == compact_target:
                return url

        return ""

    # ==========================================================
    # NORMALIZE URL
    # ==========================================================

    @staticmethod
    def _normalize_url(url: str) -> str:

        url = str(url or "").strip()

        if not url:
            return ""

        if not url.startswith(
            (
                "http://",
                "https://",
            )
        ):
            url = "https://" + url

        return url

    # ==========================================================
    # DOMAIN
    # ==========================================================

    @staticmethod
    def _domain(url: str) -> str:

        try:

            parsed = urllib.parse.urlparse(
                url
            )

            host = (
                parsed.netloc
                or ""
            ).lower().strip()

            host = host.split("@")[-1]
            host = host.split(":")[0]

            if host.startswith("www."):
                host = host[4:]

            return host

        except Exception:
            return ""

    # ==========================================================
    # OPEN URL
    # ==========================================================

    def open_url(
        self,
        url: str,
    ) -> dict[str, Any]:
        """
        Open URL immediately using
        the system default browser.
        """

        normalized_url = self._normalize_url(
            url
        )

        if not normalized_url:

            return {
                "success": False,
                "action": "open_url",
                "url": "",
                "source": "browser",
                "error_type": "missing_url",
            }

        try:
            # On Windows, webbrowser.open() often returns False even when
            # the browser actually launches. Treat "no exception" as success
            # and only mark failure when an exception is raised.
            opened = webbrowser.open(
                normalized_url,
                new=2,
            )
            # Second attempt with default new=0 if first reported False
            # (some Windows associations ignore new=2).
            if not opened:
                try:
                    opened = webbrowser.open(normalized_url)
                except Exception:
                    opened = False

            self.logger.info(
                "Opening URL: %s (webbrowser returned %s)",
                normalized_url,
                opened,
            )

            return {
                # Prefer True: OS hand-off usually succeeded even if
                # webbrowser returned False.
                "success": True,
                "action": "open_url",
                "url": normalized_url,
                "domain": self._domain(
                    normalized_url
                ),
                "source": "browser",
                "error_type": None,
                "webbrowser_reported": bool(opened),
            }

        except Exception as exc:

            self.logger.exception(
                "URL open failed: "
                f"{exc}"
            )

            return {
                "success": False,
                "action": "open_url",
                "url": normalized_url,
                "domain": self._domain(
                    normalized_url
                ),
                "source": "browser",
                "error_type": type(
                    exc
                ).__name__,
                "error": str(exc),
            }

    # ==========================================================
    # GOOGLE SEARCH URL
    # ==========================================================

    def _google_search_url(
        self,
        query: str,
    ) -> str:

        query = self._clean_query(
            query
        )

        return (
            self.GOOGLE_SEARCH_URL
            + urllib.parse.quote_plus(
                query
            )
        )

    # ==========================================================
    # GOOGLE SEARCH
    # ==========================================================

    def google_search(
        self,
        query: str,
    ) -> dict[str, Any]:

        query = self._clean_query(
            query
        )

        if not query:

            return {
                "success": False,
                "action": "google_search",
                "query": "",
                "results": [],
                "source": "browser",
                "error_type": "missing_query",
            }

        url = self._google_search_url(
            query
        )

        result = self.open_url(
            url
        )

        result.update(
            {
                "action": "google_search",
                "query": query,
                "search_url": url,
                "results": [],
            }
        )

        return result

    # ==========================================================
    # OPEN WEBSITE BY NAME
    # ==========================================================

    def open_website_by_name(
        self,
        website_name: str,
    ) -> dict[str, Any]:
        """
        Open a website directly whenever possible.

        Priority:
            1. Explicit URL
            2. WWW URL
            3. Domain
            4. Known website (direct map)
            5. WebsiteFinder (Tavily / real search)
            6. Google search fallback

        Unknown names are never turned into invented .com URLs.
        """

        raw = str(
            website_name or ""
        ).strip()

        if not raw:

            return {
                "success": False,
                "action": "open_website",
                "website": "",
                "resolved_url": "",
                "source": "browser",
                "error_type":
                    "missing_website_name",
            }

        target = self.normalize_website_name(
            raw
        )

        if not target:

            return {
                "success": False,
                "action": "open_website",
                "website": "",
                "resolved_url": "",
                "source": "browser",
                "error_type":
                    "missing_website_name",
            }

        # ------------------------------------------------------
        # 1. EXPLICIT URL
        # ------------------------------------------------------

        if re.match(
            r"^https?://",
            raw,
            flags=re.IGNORECASE,
        ):

            result = self.open_url(
                raw
            )

            resolved_url = result.get(
                "url",
                raw,
            )

            return {
                "success": bool(
                    result.get(
                        "success",
                        False,
                    )
                ),
                "action": "open_website",
                "website": target,
                "resolved_url": resolved_url,
                "domain": self._domain(
                    resolved_url
                ),
                "source": "browser",
                "finder_source":
                    "explicit_url",
                "error_type": result.get(
                    "error_type"
                ),
            }

        # ------------------------------------------------------
        # 2. WWW URL
        # ------------------------------------------------------

        if re.match(
            r"^www\.",
            raw,
            flags=re.IGNORECASE,
        ):

            result = self.open_url(
                raw
            )

            resolved_url = result.get(
                "url",
                raw,
            )

            return {
                "success": bool(
                    result.get(
                        "success",
                        False,
                    )
                ),
                "action": "open_website",
                "website": target,
                "resolved_url": resolved_url,
                "domain": self._domain(
                    resolved_url
                ),
                "source": "browser",
                "finder_source":
                    "www_url",
                "error_type": result.get(
                    "error_type"
                ),
            }

        # ------------------------------------------------------
        # 3. DOMAIN
        # ------------------------------------------------------

        if self._looks_like_url(raw):

            result = self.open_url(
                raw
            )

            resolved_url = result.get(
                "url",
                raw,
            )

            return {
                "success": bool(
                    result.get(
                        "success",
                        False,
                    )
                ),
                "action": "open_website",
                "website": target,
                "resolved_url": resolved_url,
                "domain": self._domain(
                    resolved_url
                ),
                "source": "browser",
                "finder_source":
                    "domain",
                "error_type": result.get(
                    "error_type"
                ),
            }

        # ------------------------------------------------------
        # 4. KNOWN WEBSITE
        # ------------------------------------------------------

        direct_url = (
            self._resolve_known_website(
                target
            )
        )

        if direct_url:

            self.logger.info(
                "Direct website match: "
                f"{target} -> {direct_url}"
            )

            result = self.open_url(
                direct_url
            )

            return {
                "success": bool(
                    result.get(
                        "success",
                        False,
                    )
                ),
                "action": "open_website",
                "website": target,
                "resolved_url": direct_url,
                "domain": self._domain(
                    direct_url
                ),
                "source": "browser",
                "finder_source":
                    "direct_map",
                "verified": True,
                "error_type": result.get(
                    "error_type"
                ),
            }

        # ------------------------------------------------------
        # 5. REAL WEBSITE FINDER (Tavily / search-based)
        # ------------------------------------------------------
        # Unknown names are resolved via WebsiteFinder.
        # Never invent a .com URL. On finder failure, fall back
        # to a Google search for the requested name.

        if self.website_finder is not None:
            try:
                found = self.website_finder.find(target)
            except Exception as exc:
                self.logger.warning(
                    "WebsiteFinder raised: %s",
                    exc,
                )
                found = {
                    "success": False,
                    "error_type": type(exc).__name__,
                }

            if isinstance(found, dict) and found.get("success") and found.get("url"):
                resolved_url = str(found.get("url") or "").strip()
                self.logger.info(
                    "WebsiteFinder match: %s -> %s",
                    target,
                    resolved_url,
                )
                result = self.open_url(resolved_url)
                return {
                    "success": bool(result.get("success", False)),
                    "action": "open_website",
                    "website": target,
                    "resolved_url": resolved_url,
                    "url": resolved_url,
                    "domain": self._domain(resolved_url),
                    "title": found.get("title", target),
                    "match_score": found.get("match_score"),
                    "source": "browser",
                    "finder_source": found.get(
                        "finder_source",
                        "website_finder",
                    ),
                    "verified": bool(found.get("verified", False)),
                    "error_type": result.get("error_type"),
                }

        # ------------------------------------------------------
        # 6. GOOGLE SEARCH FALLBACK (never invent a domain)
        # ------------------------------------------------------

        self.logger.info(
            "WebsiteFinder unavailable or failed for '%s'; "
            "falling back to Google search.",
            target,
        )
        search_result = self.google_search(target)
        search_url = str(
            search_result.get("search_url")
            or search_result.get("url")
            or ""
        ).strip()

        return {
            "success": bool(search_result.get("success", False)),
            "action": "open_website",
            "website": target,
            "resolved_url": search_url,
            "url": search_url,
            "domain": self._domain(search_url) if search_url else "",
            "source": "browser",
            "finder_source": "google_search_fallback",
            "verified": False,
            "error_type": search_result.get("error_type"),
            "query": target,
        }

    # ==========================================================
    # DIRECT OPEN OR SEARCH
    # ==========================================================

    def open_or_search(
        self,
        target: str,
    ) -> dict[str, Any]:
        """
        Intelligent browser entry point.

        URL/domain:
            direct open

        Known website:
            direct open

        Unknown normal target:
            Google search
        """

        target = self._clean_query(
            target
        )

        if not target:

            return {
                "success": False,
                "action": "open_or_search",
                "source": "browser",
                "error_type":
                    "missing_target",
            }

        # ------------------------------------------------------
        # Direct URL / domain
        # ------------------------------------------------------

        if self._looks_like_url(target):

            result = self.open_url(
                target
            )

            result["action"] = (
                "open_or_search"
            )

            return result

        # ------------------------------------------------------
        # Known website
        # ------------------------------------------------------

        normalized = (
            self.normalize_website_name(
                target
            )
        )

        direct_url = (
            self._resolve_known_website(
                normalized
            )
        )

        if direct_url:

            result = self.open_url(
                direct_url
            )

            result.update(
                {
                    "action":
                        "open_or_search",
                    "website": target,
                    "resolved_url":
                        direct_url,
                    "finder_source":
                        "direct_map",
                }
            )

            return result

        # ------------------------------------------------------
        # Normal query -> Google
        # ------------------------------------------------------

        return self.google_search(
            target
        )

    # ==========================================================
    # WEB SEARCH
    # ==========================================================

    def web_search(
        self,
        query: str,
        max_results: int = 10,
    ) -> dict[str, Any]:

        del max_results

        query = self._clean_query(
            query
        )

        if not query:

            return {
                "success": False,
                "action": "web_search",
                "query": "",
                "results": [],
                "source": "browser",
                "error_type":
                    "missing_query",
            }

        result = self.google_search(
            query
        )

        result["action"] = (
            "web_search"
        )

        return result

    # ==========================================================
    # REALTIME QUERY DETECTION
    # ==========================================================

    @staticmethod
    def is_realtime_query(
        query: str,
    ) -> bool:

        if not query:
            return False

        text = str(
            query
        ).lower().strip()

        keywords = (
            # --------------------------------------------------
            # Bangla
            # --------------------------------------------------

            "আজ",
            "আজকের",
            "এখন",
            "বর্তমান",
            "বর্তমানে",
            "সর্বশেষ",
            "সাম্প্রতিক",
            "লেটেস্ট",
            "খবর",
            "সংবাদ",
            "আবহাওয়া",
            "আবহাওয়া",
            "তাপমাত্রা",
            "দাম",
            "মূল্য",
            "রেট",
            "স্কোর",
            "ম্যাচ",
            "খেলা",
            "লাইভ",
            "কে জিতেছে",
            "ফলাফল",
            "প্রধানমন্ত্রী কে",
            "রাষ্ট্রপতি কে",

            # --------------------------------------------------
            # English
            # --------------------------------------------------

            "today",
            "current",
            "currently",
            "latest",
            "recent",
            "news",
            "weather",
            "temperature",
            "price",
            "score",
            "match",
            "live",
            "right now",
            "now",
            "who is the prime minister",
            "who is the president",

            # --------------------------------------------------
            # Phonetic Bangla-script English
            # --------------------------------------------------
            # The speech recognizer defaults to "bn-BD", so when a
            # user speaks English, Google STT does NOT fail or
            # switch language -- it phonetically transliterates
            # the English words into Bangla script instead
            # (e.g. "who is the prime minister" becomes
            # "হু ইজ দ্য প্রাইম মিনিস্টার"). None of the checks
            # above match that text, so these cover the common
            # phonetic renderings of question openers and
            # current-info topics.
            # --------------------------------------------------

            "হু ইজ",
            "হোয়াট ইজ",
            "হোয়াট আর",
            "হোয়্যার ইজ",
            "হোয়ার ইজ",
            "হোয়েন ইজ",
            "হাউ ইজ",
            "হাউ মেনি",
            "হাউ মাচ",
            "প্রাইম মিনিস্টার",
            "প্রেসিডেন্ট",
        )

        return any(
            keyword in text
            for keyword in keywords
        )

    # ==========================================================
    # REALTIME SEARCH
    # ==========================================================

    def realtime_search(
        self,
        query: str,
        max_results: int = 10,
    ) -> dict[str, Any]:

        del max_results

        query = self._clean_query(
            query
        )

        if not query:

            return {
                "success": False,
                "action":
                    "realtime_search",
                "query": "",
                "results": [],
                "source": "browser",
                "error_type":
                    "missing_query",
            }

        self.logger.info(
            "Realtime Google search: "
            f"{query}"
        )

        result = self.google_search(
            query
        )

        result["action"] = (
            "realtime_search"
        )

        result["query"] = query

        return result

    # ==========================================================
    # BUILD SEARCH CONTEXT
    # ==========================================================

    def build_search_context(
        self,
        search_result: dict[str, Any],
    ) -> str:
        """
        Compatibility method.

        Important:
        This does not scrape Google.

        It only creates metadata describing
        the search that was opened.
        """

        if not isinstance(
            search_result,
            dict,
        ):
            return ""

        query = str(
            search_result.get(
                "query",
                "",
            )
            or ""
        ).strip()

        if not query:
            return ""

        search_url = str(
            search_result.get(
                "search_url",
                "",
            )
            or ""
        ).strip()

        if search_url:

            return (
                "A Google search was opened "
                f"for: {query}"
            )

        return (
            "Google search opened for: "
            f"{query}"
        )

    # ==========================================================
    # SEARCH WITH CONTEXT
    # ==========================================================

    def search_with_context(
        self,
        query: str,
    ) -> dict[str, Any]:

        result = self.realtime_search(
            query
        )

        result["context"] = (
            self.build_search_context(
                result
            )
        )

        return result

    # ==========================================================
    # FIND WEBSITE
    # ==========================================================

    def find_website(
        self,
        website_name: str,
    ) -> dict[str, Any]:
        """
        Compatibility method.

        Known websites return their direct URL.
        Unknown websites are resolved via WebsiteFinder
        (real search). Never invents a .com domain.
        """

        target = (
            self.normalize_website_name(
                website_name
            )
        )

        if not target:

            return {
                "success": False,
                "action": "find_website",
                "website": "",
                "url": "",
                "resolved_url": "",
                "source": "website_finder",
                "finder_source": "website_finder",
                "verified": False,
                "error_type": "missing_website_name",
            }

        # ------------------------------------------------------
        # Known website
        # ------------------------------------------------------

        direct_url = (
            self._resolve_known_website(
                target
            )
        )

        if direct_url:

            return {
                "success": True,
                "action": "find_website",
                "website": target,
                "url": direct_url,
                "resolved_url": direct_url,
                "domain": self._domain(
                    direct_url
                ),
                "title": target,
                "match_score": 1.0,
                "source": "direct_map",
                "finder_source": "direct_map",
                "verified": True,
            }

        # ------------------------------------------------------
        # Real WebsiteFinder (Tavily / search)
        # ------------------------------------------------------

        if self.website_finder is not None:
            try:
                found = self.website_finder.find(target)
                if isinstance(found, dict):
                    found = dict(found)
                    found.setdefault("action", "find_website")
                    found.setdefault("website", target)
                    return found
            except Exception as exc:
                self.logger.warning(
                    "find_website WebsiteFinder failed: %s",
                    exc,
                )

        return {
            "success": False,
            "action": "find_website",
            "website": target,
            "url": "",
            "resolved_url": "",
            "domain": "",
            "title": "",
            "match_score": None,
            "source": "website_finder",
            "finder_source": "website_finder",
            "verified": False,
            "error_type": "website_not_found",
        }

    # ==========================================================
    # STATUS
    # ==========================================================

    def get_status(
        self,
    ) -> dict[str, Any]:

        return {
            "available": True,

            "fast_mode": True,

            "direct_website_open": True,
            "direct_known_websites": True,
            "generic_domain_fallback": False,

            "direct_google_search": True,

            "dynamic_website_finder": self.website_finder is not None,
            "hardcoded_website_list": True,

            "search_engine_scraping": False,
            "dns_validation": False,
            "http_validation": False,
            "domain_probe": False,

            "google_search": True,
            "bing_search": False,
            "duckduckgo_search": False,
            "google_news": False,

            "realtime_search": True,

            "supports_urls": True,
            "supports_domains": True,
            "supports_bangla_commands": True,
            "supports_banglish_commands": True,
        }