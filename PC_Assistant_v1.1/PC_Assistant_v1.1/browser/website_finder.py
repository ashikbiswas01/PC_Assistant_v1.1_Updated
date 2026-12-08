from __future__ import annotations

import os
import re
from typing import Any, Optional
from urllib.parse import urlparse

import requests

try:
    from core.logger import get_logger
except ImportError:
    import logging

    def get_logger(name: str):
        return logging.getLogger(name)


class WebsiteFinder:
    """
    Resolve unknown website names to real official URLs using the
    existing Tavily search infrastructure (same env vars as JARVIS core).

    Never invents domains. Never appends .com automatically.
    On failure returns success=False so the caller can fall back to Google.
    """

    SOCIAL_HOST_MARKERS = (
        "facebook.com",
        "fb.com",
        "instagram.com",
        "twitter.com",
        "x.com",
        "linkedin.com",
        "tiktok.com",
        "youtube.com",
        "youtu.be",
        "reddit.com",
        "pinterest.com",
        "medium.com",
        "quora.com",
        "wikipedia.org",
        "en.wikipedia.org",
        "play.google.com",
        "apps.apple.com",
        "chrome.google.com",
        "microsoft.com/store",
        "amazon.com",
        "ebay.com",
        "crunchbase.com",
        "bloomberg.com",
        "techcrunch.com",
        "producthunt.com",
        "g2.com",
        "capterra.com",
        "trustpilot.com",
        "glassdoor.com",
        "indeed.com",
        "news.",
        "blog.",
        "support.",
        "help.",
        "docs.",
        "status.",
        "community.",
        "forum.",
        "forums.",
    )

    REVIEW_TITLE_MARKERS = (
        "review",
        "reviews",
        "best ",
        "alternatives",
        "vs ",
        "versus",
        "pricing comparison",
        "how to",
        "tutorial",
        "login",
        "sign in",
        "download",
        "app store",
        "play store",
        "wikipedia",
    )

    def __init__(self, logger: Optional[Any] = None) -> None:
        self.logger = logger if logger is not None else get_logger("WebsiteFinder")

        self.tavily_api_key = os.getenv("TAVILY_API_KEY", "").strip()
        self.tavily_endpoint = (
            os.getenv("TAVILY_API_URL", "https://api.tavily.com/search").strip()
            or "https://api.tavily.com/search"
        )
        # Keep open-website resolution snappy; 12s felt like lag on
        # every unknown site name. Override with TAVILY_TIMEOUT in .env.
        self.tavily_timeout = self._safe_env_int("TAVILY_TIMEOUT", 6, minimum=3, maximum=60)
        self.tavily_max_results = self._safe_env_int(
            "TAVILY_MAX_RESULTS", 5, minimum=1, maximum=10
        )
        depth = os.getenv("TAVILY_SEARCH_DEPTH", "advanced").strip().lower()
        self.tavily_search_depth = depth if depth in {"basic", "advanced"} else "advanced"

    @staticmethod
    def _safe_env_int(
        name: str,
        default: int,
        *,
        minimum: int = 1,
        maximum: int = 120,
    ) -> int:
        try:
            value = int(os.getenv(name, str(default)))
        except (TypeError, ValueError):
            value = default
        return max(minimum, min(value, maximum))

    @staticmethod
    def normalize_name(name: str) -> str:
        """Strip open/website phrases and normalize spacing."""
        text = str(name or "").strip().lower()
        if not text:
            return ""

        text = re.sub(r"\s+", " ", text).strip()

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
            "ওয়েবসাইট ",
            "ওয়েবসাইট ",
            "ওপেন ",
            "খুলো ",
            "খোলো ",
            "খুলে দাও ",
            "খুলে দিন ",
            "খুল ",
            "চালু করো ",
            "চালু কর ",
            "চালু করে দাও ",
            "open koro ",
            "open kore dao ",
            "kholo ",
            "khulo ",
            "khul ",
        )

        changed = True
        while changed:
            changed = False
            for prefix in prefixes:
                if text.startswith(prefix):
                    text = text[len(prefix) :].strip()
                    changed = True
                    break

        suffixes = (
            " open koro",
            " open kore dao",
            " open kor",
            " open",
            " kore dao",
            " kholo",
            " khulo",
            " khul",
            " চালু করো",
            " চালু কর",
            " চালু করে দাও",
            " খুলে দাও",
            " খুলে দিন",
            " খুলো",
            " খোলো",
            " খুল",
            " ওপেন",
        )

        changed = True
        while changed:
            changed = False
            for suffix in suffixes:
                if text.endswith(suffix):
                    text = text[: -len(suffix)].strip()
                    changed = True
                    break

        text = re.sub(r"^https?://", "", text, flags=re.IGNORECASE)
        text = re.sub(r"^www\.", "", text, flags=re.IGNORECASE)
        text = text.rstrip("/").strip()
        return text

    @staticmethod
    def _domain(url: str) -> str:
        try:
            parsed = urlparse(url)
            host = (parsed.netloc or "").lower().strip()
            host = host.split("@")[-1]
            host = host.split(":")[0]
            if host.startswith("www."):
                host = host[4:]
            return host
        except Exception:
            return ""

    @staticmethod
    def _is_https(url: str) -> bool:
        return str(url or "").lower().startswith("https://")

    def _is_social_or_noise(self, url: str, title: str = "") -> bool:
        host = self._domain(url)
        if not host:
            return True

        host_l = host.lower()
        path = ""
        try:
            path = (urlparse(url).path or "").lower()
        except Exception:
            path = ""

        for marker in self.SOCIAL_HOST_MARKERS:
            if marker in host_l or marker in (host_l + path):
                return True

        title_l = str(title or "").lower()
        for marker in self.REVIEW_TITLE_MARKERS:
            if marker in title_l:
                return True

        # Prefer clean homepage-ish paths; deep article paths are weaker.
        if path and path not in {"", "/"} and len(path) > 40:
            # Still allow short product paths, but flag long article URLs.
            if any(x in path for x in ("/blog/", "/news/", "/article/", "/post/")):
                return True

        return False

    def _score_candidate(
        self,
        *,
        name: str,
        url: str,
        title: str,
        content: str,
        rank: int,
        search_score: float,
    ) -> float:
        if not url or not self._domain(url):
            return -1.0

        if self._is_social_or_noise(url, title):
            return -1.0

        name_l = name.lower().strip()
        name_compact = re.sub(r"[^a-z0-9]", "", name_l)
        host = self._domain(url)
        host_base = host.split(".")[0] if host else ""
        host_compact = re.sub(r"[^a-z0-9]", "", host)
        title_l = str(title or "").lower()
        content_l = str(content or "").lower()

        score = 0.0

        # Search rank / provider score
        score += max(0.0, 12.0 - float(rank) * 1.5)
        score += min(float(search_score or 0.0) * 8.0, 8.0)

        # Exact / near domain match
        if name_compact and name_compact == re.sub(r"[^a-z0-9]", "", host_base):
            score += 25.0
        elif name_compact and name_compact in host_compact:
            score += 18.0
        elif name_l and name_l.replace(" ", "") in host_compact:
            score += 14.0

        # Title contains the brand
        if name_l and name_l in title_l:
            score += 10.0
        elif name_compact and name_compact in re.sub(r"[^a-z0-9]", "", title_l):
            score += 8.0

        # Official markers
        official_markers = (
            "official",
            "official site",
            "official website",
            "homepage",
            "home page",
            "the official",
        )
        blob = f"{title_l} {content_l}"
        if any(m in blob for m in official_markers):
            score += 6.0

        # Prefer HTTPS and root-ish URLs
        if self._is_https(url):
            score += 3.0

        try:
            path = (urlparse(url).path or "").strip("/")
            if not path:
                score += 8.0
            elif len(path) < 12:
                score += 3.0
        except Exception:
            pass

        # Prefer common product/company TLDs lightly
        if host.endswith((".com", ".ai", ".io", ".app", ".dev", ".co", ".org", ".net")):
            score += 2.0

        return score

    def _search_tavily(self, query: str) -> list[dict[str, Any]]:
        if not self.tavily_api_key:
            self.logger.warning("WebsiteFinder: TAVILY_API_KEY missing.")
            return []

        payload = {
            "api_key": self.tavily_api_key,
            "query": query,
            "search_depth": self.tavily_search_depth,
            "topic": "general",
            "max_results": self.tavily_max_results,
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
        }

        try:
            self.logger.info("WebsiteFinder Tavily search: %s", query)
            response = requests.post(
                self.tavily_endpoint,
                json=payload,
                timeout=self.tavily_timeout,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
            )
            response.raise_for_status()
            data = response.json()
            results = data.get("results", []) if isinstance(data, dict) else []
            return results if isinstance(results, list) else []
        except Exception as exc:
            self.logger.warning("WebsiteFinder Tavily failed: %s", exc)
            return []

    def find(self, website_name: str) -> dict[str, Any]:
        """
        Resolve a website name to the best official URL candidate.

        Returns a structured result. success=True only when a real URL
        was selected from search results (never invented).
        """
        raw = str(website_name or "").strip()
        name = self.normalize_name(raw)

        if not name:
            return {
                "success": False,
                "action": "find_website",
                "website": "",
                "url": "",
                "resolved_url": "",
                "domain": "",
                "title": "",
                "match_score": None,
                "source": "website_finder",
                "finder_source": "website_finder",
                "verified": False,
                "error_type": "missing_website_name",
            }

        # Build a query that biases toward the official homepage.
        query = f"{name} official website"

        results = self._search_tavily(query)
        if not results:
            # Retry with a slightly different phrasing.
            results = self._search_tavily(f"{name} official site")

        best: Optional[dict[str, Any]] = None
        best_score = -1.0

        for rank, item in enumerate(results):
            if not isinstance(item, dict):
                continue

            url = str(item.get("url", "") or "").strip()
            title = str(item.get("title", "") or "").strip()
            content = str(item.get("content", "") or "").strip()
            try:
                search_score = float(item.get("score", 0) or 0)
            except (TypeError, ValueError):
                search_score = 0.0

            if not url.startswith(("http://", "https://")):
                continue

            score = self._score_candidate(
                name=name,
                url=url,
                title=title,
                content=content,
                rank=rank,
                search_score=search_score,
            )

            if score > best_score:
                best_score = score
                best = {
                    "url": url,
                    "title": title,
                    "content": content,
                    "score": score,
                }

        # Require a minimum confidence so we do not open weak/irrelevant hits.
        # Lowered from 12 so more real sites resolve instead of Google search.
        MIN_SCORE = 8.0
        if best is None or best_score < MIN_SCORE:
            self.logger.info(
                "WebsiteFinder: no reliable candidate for '%s' (best_score=%s)",
                name,
                best_score,
            )
            return {
                "success": False,
                "action": "find_website",
                "website": name,
                "url": "",
                "resolved_url": "",
                "domain": "",
                "title": "",
                "match_score": best_score if best_score >= 0 else None,
                "source": "website_finder",
                "finder_source": "website_finder",
                "verified": False,
                "error_type": "website_not_found",
            }

        url = best["url"]
        domain = self._domain(url)
        title = best.get("title", "") or name

        self.logger.info(
            "WebsiteFinder resolved '%s' -> %s (score=%.1f)",
            name,
            url,
            best_score,
        )

        return {
            "success": True,
            "action": "find_website",
            "website": name,
            "url": url,
            "resolved_url": url,
            "domain": domain,
            "title": title,
            "match_score": round(float(best_score), 2),
            "source": "website_finder",
            "finder_source": "tavily_search",
            "verified": best_score >= 22.0,
            "error_type": None,
        }