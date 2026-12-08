
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Optional


class TavilyClient:
    """
    Production-ready Tavily Web Search Client for JARVIS.

    Responsibilities
    ----------------
    - Connect to Tavily Search API
    - Perform realtime web searches
    - Normalize search results
    - Handle API/network errors
    - Respect configurable timeout/settings
    - Never expose the API key in logs

    IMPORTANT
    ---------
    This class ONLY retrieves web information.

    It NEVER:
        - Executes commands
        - Opens applications
        - Controls the browser
        - Makes security decisions
        - Performs authentication
        - Generates the final user response

    AIEngine is responsible for turning the retrieved
    information into a natural JARVIS response.
    """

    # ==========================================================
    # DEFAULTS
    # ==========================================================

    DEFAULT_API_URL = (
        "https://api.tavily.com/search"
    )

    DEFAULT_TIMEOUT = 10.0
    DEFAULT_MAX_RESULTS = 5
    DEFAULT_SEARCH_DEPTH = "advanced"

    MAX_QUERY_LENGTH = 1000
    MAX_TITLE_LENGTH = 500
    MAX_CONTENT_LENGTH = 3000
    MAX_URL_LENGTH = 1000

    # ==========================================================
    # INITIALIZATION
    # ==========================================================

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_url: Optional[str] = None,
        search_depth: Optional[str] = None,
        max_results: Optional[int] = None,
        timeout: Optional[float] = None,
        include_answer: Optional[bool] = None,
        include_raw_content: Optional[bool] = None,
        logger: Any = None,
    ) -> None:

        self.logger = logger

        # ------------------------------------------------------
        # API KEY
        # ------------------------------------------------------

        self.api_key = (
            api_key
            or os.getenv(
                "TAVILY_API_KEY",
                "",
            )
        ).strip()

        # ------------------------------------------------------
        # API URL
        # ------------------------------------------------------

        self.api_url = (
            api_url
            or os.getenv(
                "TAVILY_API_URL",
                self.DEFAULT_API_URL,
            )
        ).strip()

        if not self.api_url:
            self.api_url = (
                self.DEFAULT_API_URL
            )

        # ------------------------------------------------------
        # SEARCH DEPTH
        # ------------------------------------------------------

        self.search_depth = (
            search_depth
            or os.getenv(
                "TAVILY_SEARCH_DEPTH",
                self.DEFAULT_SEARCH_DEPTH,
            )
        ).strip().lower()

        if self.search_depth not in {
            "basic",
            "advanced",
        }:

            self.search_depth = (
                self.DEFAULT_SEARCH_DEPTH
            )

        # ------------------------------------------------------
        # MAX RESULTS
        # ------------------------------------------------------

        if max_results is None:

            max_results = self._read_int(
                "TAVILY_MAX_RESULTS",
                self.DEFAULT_MAX_RESULTS,
            )

        try:
            self.max_results = int(
                max_results
            )
        except (TypeError, ValueError):

            self.max_results = (
                self.DEFAULT_MAX_RESULTS
            )

        if self.max_results <= 0:
            self.max_results = (
                self.DEFAULT_MAX_RESULTS
            )

        # Tavily search result count should
        # remain reasonable for a voice assistant.

        self.max_results = min(
            self.max_results,
            10,
        )

        # ------------------------------------------------------
        # TIMEOUT
        # ------------------------------------------------------

        if timeout is None:

            timeout = self._read_float(
                "TAVILY_TIMEOUT_SECONDS",
                self.DEFAULT_TIMEOUT,
            )

        try:
            self.timeout = float(
                timeout
            )
        except (TypeError, ValueError):

            self.timeout = (
                self.DEFAULT_TIMEOUT
            )

        if self.timeout <= 0:
            self.timeout = (
                self.DEFAULT_TIMEOUT
            )

        # ------------------------------------------------------
        # INCLUDE ANSWER
        # ------------------------------------------------------

        if include_answer is None:

            include_answer = self._read_bool(
                "TAVILY_INCLUDE_ANSWER",
                True,
            )

        self.include_answer = bool(
            include_answer
        )

        # ------------------------------------------------------
        # INCLUDE RAW CONTENT
        # ------------------------------------------------------

        if include_raw_content is None:

            include_raw_content = self._read_bool(
                "TAVILY_INCLUDE_RAW_CONTENT",
                False,
            )

        self.include_raw_content = bool(
            include_raw_content
        )

        # ------------------------------------------------------
        # STATUS
        # ------------------------------------------------------

        if self.api_key:

            self._log_info(
                "TavilyClient initialized."
            )

        else:

            self._log_warning(
                "TavilyClient initialized without "
                "TAVILY_API_KEY."
            )

    # ==========================================================
    # LOGGING
    # ==========================================================

    def _log_info(
        self,
        message: str,
    ) -> None:

        if self.logger is None:
            return

        try:
            self.logger.info(message)
        except Exception:
            pass

    def _log_warning(
        self,
        message: str,
    ) -> None:

        if self.logger is None:
            return

        try:
            self.logger.warning(message)
        except Exception:
            pass

    def _log_error(
        self,
        message: str,
    ) -> None:

        if self.logger is None:
            return

        try:
            self.logger.error(message)
        except Exception:
            pass

    # ==========================================================
    # ENVIRONMENT HELPERS
    # ==========================================================

    @staticmethod
    def _read_bool(
        name: str,
        default: bool,
    ) -> bool:

        value = os.getenv(
            name,
            "true" if default else "false",
        )

        return (
            str(value)
            .strip()
            .lower()
            in {
                "1",
                "true",
                "yes",
                "on",
            }
        )

    @staticmethod
    def _read_int(
        name: str,
        default: int,
    ) -> int:

        try:

            value = int(
                os.getenv(
                    name,
                    str(default),
                )
            )

            return (
                value
                if value > 0
                else default
            )

        except (TypeError, ValueError):

            return default

    @staticmethod
    def _read_float(
        name: str,
        default: float,
    ) -> float:

        try:

            value = float(
                os.getenv(
                    name,
                    str(default),
                )
            )

            return (
                value
                if value > 0
                else default
            )

        except (TypeError, ValueError):

            return default

    # ==========================================================
    # AVAILABILITY
    # ==========================================================

    def available(self) -> bool:
        """
        Return True when a Tavily API key is configured.

        No network request is performed.
        """

        return bool(
            self.api_key
            and self.api_url
        )

    # ==========================================================
    # QUERY CLEANING
    # ==========================================================

    @staticmethod
    def _clean_query(
        query: Any,
    ) -> str:

        query = str(
            query or ""
        ).strip()

        if len(query) > (
            TavilyClient.MAX_QUERY_LENGTH
        ):

            query = (
                query[
                    :TavilyClient.MAX_QUERY_LENGTH
                ]
                .rstrip()
            )

        return query

    # ==========================================================
    # SEARCH
    # ==========================================================

    def search(
        self,
        query: str,
        topic: Optional[str] = None,
        days: Optional[int] = None,
        max_results: Optional[int] = None,
        include_domains: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """
        Perform a Tavily web search.

        Optional:
            topic: "general" | "news" (default: general)
            days: limit to recent N days (useful for news)
            max_results: override default result count
            include_domains: list of domains to restrict results
                (e.g. news sites / newspapers)

        Returns:
            {
                "success": bool,
                "query": str,
                "answer": str,
                "results": [
                    {
                        "title": str,
                        "content": str,
                        "url": str
                    }
                ],
                "error": str | None
            }

        The API key is never included in the returned object.
        """

        query = self._clean_query(
            query
        )

        if not query:

            return {
                "success": False,
                "query": "",
                "answer": "",
                "results": [],
                "error": "empty_query",
            }

        if not self.available():

            self._log_warning(
                "Tavily search requested but "
                "API key is not configured."
            )

            return {
                "success": False,
                "query": query,
                "answer": "",
                "results": [],
                "error":
                    "missing_api_key",
            }

        # ------------------------------------------------------
        # Tavily request payload
        # ------------------------------------------------------

        use_topic = (topic or "general").strip().lower()
        if use_topic not in {"general", "news"}:
            use_topic = "general"

        use_max = int(max_results) if max_results is not None else self.max_results
        if use_max <= 0:
            use_max = self.max_results
        use_max = min(use_max, 10)

        payload = {
            "api_key": self.api_key,
            "query": query,
            "search_depth": self.search_depth,
            "topic": use_topic,
            "max_results": use_max,
            "include_answer": self.include_answer,
            "include_raw_content": self.include_raw_content,
        }

        if days is not None:
            try:
                d = int(days)
                if d > 0:
                    payload["days"] = min(d, 30)
            except (TypeError, ValueError):
                pass

        # Restrict to real news channels / newspapers when provided
        if include_domains:
            clean_domains = [
                str(d).strip().lower()
                for d in include_domains
                if d and str(d).strip()
            ]
            if clean_domains:
                payload["include_domains"] = clean_domains[:20]


        try:

            data = json.dumps(
                payload,
                ensure_ascii=False,
            ).encode("utf-8")

            request = urllib.request.Request(
                self.api_url,
                data=data,
                headers={
                    "Content-Type":
                        "application/json",
                    "Accept":
                        "application/json",
                    "User-Agent":
                        "JARVIS-AI-Assistant/1.0",
                },
                method="POST",
            )

            self._log_info(
                f"Tavily search started: {query}"
            )

            with urllib.request.urlopen(
                request,
                timeout=self.timeout,
            ) as response:

                raw = response.read()

            decoded = raw.decode(
                "utf-8",
                errors="replace",
            )

            data = json.loads(
                decoded
            )

            normalized_results = (
                self._normalize_results(
                    data.get(
                        "results",
                        [],
                    )
                )
            )

            answer = self._clean_text(
                data.get(
                    "answer",
                    "",
                ),
                3000,
            )

            self._log_info(
                "Tavily search completed | "
                f"results={len(normalized_results)}"
            )

            return {
                "success": True,
                "query": query,
                "answer": answer,
                "results": normalized_results,
                "error": None,
            }

        except urllib.error.HTTPError as exc:

            self._log_warning(
                "Tavily HTTP error: "
                f"{exc.code}"
            )

            return {
                "success": False,
                "query": query,
                "answer": "",
                "results": [],
                "error":
                    f"http_error_{exc.code}",
            }

        except urllib.error.URLError as exc:

            self._log_warning(
                "Tavily connection failed: "
                f"{type(exc.reason).__name__}"
            )

            return {
                "success": False,
                "query": query,
                "answer": "",
                "results": [],
                "error":
                    "connection_error",
            }

        except TimeoutError:

            self._log_warning(
                "Tavily search timed out."
            )

            return {
                "success": False,
                "query": query,
                "answer": "",
                "results": [],
                "error":
                    "timeout",
            }

        except json.JSONDecodeError:

            self._log_warning(
                "Tavily returned invalid JSON."
            )

            return {
                "success": False,
                "query": query,
                "answer": "",
                "results": [],
                "error":
                    "invalid_json",
            }

        except Exception as exc:

            self._log_warning(
                "Tavily search failed: "
                f"{type(exc).__name__}"
            )

            return {
                "success": False,
                "query": query,
                "answer": "",
                "results": [],
                "error":
                    "unexpected_error",
            }

    # ==========================================================
    # RESULT NORMALIZATION
    # ==========================================================

    def _normalize_results(
        self,
        results: Any,
    ) -> list[dict[str, str]]:
        """
        Normalize Tavily's result objects into a small,
        predictable structure for AIEngine.
        """

        if not isinstance(
            results,
            list,
        ):

            return []

        normalized: list[
            dict[str, str]
        ] = []

        for item in results:

            if not isinstance(
                item,
                dict,
            ):
                continue

            title = self._clean_text(
                item.get(
                    "title",
                    "",
                ),
                self.MAX_TITLE_LENGTH,
            )

            content = self._clean_text(
                item.get(
                    "content",
                    "",
                ),
                self.MAX_CONTENT_LENGTH,
            )

            url = self._clean_text(
                item.get(
                    "url",
                    "",
                ),
                self.MAX_URL_LENGTH,
            )

            if not (
                title
                or content
                or url
            ):
                continue

            normalized.append(
                {
                    "title": title,
                    "content": content,
                    "url": url,
                }
            )

            if len(normalized) >= (
                self.max_results
            ):
                break

        return normalized

    # ==========================================================
    # TEXT CLEANING
    # ==========================================================

    @staticmethod
    def _clean_text(
        value: Any,
        max_length: int,
    ) -> str:

        text = str(
            value or ""
        ).strip()

        if len(text) > max_length:

            text = (
                text[:max_length]
                .rstrip()
            )

        return text

    # ==========================================================
    # SIMPLE SEARCH
    # ==========================================================

    def search_results(
        self,
        query: str,
    ) -> list[dict[str, str]]:
        """
        Convenience method.

        Returns only normalized search results.
        """

        response = self.search(
            query
        )

        if not response.get(
            "success",
            False,
        ):
            return []

        results = response.get(
            "results",
            [],
        )

        if not isinstance(
            results,
            list,
        ):
            return []

        return results

    # ==========================================================
    # SEARCH ANSWER
    # ==========================================================

    def search_with_answer(
        self,
        query: str,
    ) -> tuple[
        str,
        list[dict[str, str]],
    ]:
        """
        Convenience method returning:

            (Tavily answer, search results)
        """

        response = self.search(
            query
        )

        if not response.get(
            "success",
            False,
        ):
            return (
                "",
                [],
            )

        answer = str(
            response.get(
                "answer",
                "",
            )
            or ""
        ).strip()

        results = response.get(
            "results",
            [],
        )

        if not isinstance(
            results,
            list,
        ):
            results = []

        return (
            answer,
            results,
        )
