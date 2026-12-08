from __future__ import annotations

import json
import os
import re
from datetime import datetime
from typing import Any, Optional

from ai.tavily_client import TavilyClient
from ai.ollama_client import OllamaClient
from ai.context_manager import ContextManager
from ai.personality import (
    build_companion_system_prompt,
    infer_mood_hint,
)
from ai.gemini_client import GeminiClient
from ai.response_guard import guard_response


class AIEngine:
    """
    Production-ready JARVIS AI Engine.

    Responsibilities
    ----------------
    - Natural conversation
    - Natural action-result responses
    - Bangla / English / Banglish
    - Conversation history
    - Current date/time context
    - Ollama local AI
    - Groq cloud AI
    - Tavily realtime web search
    - Provider fallback
    - Safe response sanitization

    AIEngine NEVER:
    - Executes PC commands
    - Opens/closes applications
    - Opens URLs
    - Deletes files
    - Performs authentication
    - Makes security decisions
    - Executes AI-generated code

    Deterministic controllers perform actual actions.
    """

    # ==========================================================
    # DEFAULTS
    # ==========================================================

    DEFAULT_OLLAMA_URL = (
        "http://localhost:11434/api/generate"
    )

    DEFAULT_OLLAMA_MODEL = (
        "llama3.2:3b"
    )

    DEFAULT_GROQ_MODEL = (
        "llama-3.1-8b-instant"
    )

    DEFAULT_TAVILY_TIMEOUT = 10.0

    MAX_MESSAGE_LENGTH = 4000
    MAX_CONTEXT_LENGTH = 8000
    MAX_ACTION_RESULT_LENGTH = 8000
    MAX_RESPONSE_LENGTH = 3000
    MAX_WEB_CONTEXT_LENGTH = 12000

    # ==========================================================
    # INITIALIZATION
    # ==========================================================

    def __init__(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        ollama_url: Optional[str] = None,
        groq_api_key: Optional[str] = None,
        groq_model: Optional[str] = None,
        timeout: Optional[float] = None,
        logger: Any = None,
    ) -> None:

        self.logger = logger

        # ------------------------------------------------------
        # PROVIDER
        # ------------------------------------------------------

        self.provider = (
            provider
            or os.getenv("JARVIS_AI_PROVIDER")
            or os.getenv("AI_PROVIDER")
            or "auto"
        ).strip().lower()

        # ------------------------------------------------------
        # OLLAMA
        # ------------------------------------------------------

        self.ollama_url = (
            ollama_url
            or os.getenv("OLLAMA_URL")
            or self.DEFAULT_OLLAMA_URL
        ).strip()

        self.ollama_model = (
            model
            or os.getenv("OLLAMA_MODEL")
            or self.DEFAULT_OLLAMA_MODEL
        ).strip()

        # ------------------------------------------------------
        # GROQ
        # ------------------------------------------------------

        _raw_groq = (
            groq_model
            or os.getenv("GROQ_MODEL")
            or self.DEFAULT_GROQ_MODEL
        )
        _gm = str(_raw_groq or "").strip().strip("\"'")
        _gml = _gm.lower()
        for _pfx in ("groq_model=", "groq-model=", "model="):
            if _gml.startswith(_pfx):
                _gm = _gm[len(_pfx):].strip().strip("\"'")
                break
        self.groq_model = _gm or self.DEFAULT_GROQ_MODEL

        self.groq_api_key = (
            groq_api_key
            or os.getenv("GROQ_API_KEY")
            or ""
        ).strip()

        # ------------------------------------------------------
        # AI TIMEOUT
        # ------------------------------------------------------

        try:
            self.timeout = float(
                timeout
                if timeout is not None
                else os.getenv(
                    "AI_TIMEOUT",
                    "30",
                )
            )
        except (TypeError, ValueError):
            self.timeout = 30.0

        if self.timeout <= 0:
            self.timeout = 30.0

        # ------------------------------------------------------
        # HISTORY SETTINGS
        # ------------------------------------------------------

        self.max_history = self._read_positive_int(
            "AI_MAX_HISTORY",
            12,
        )

        self._conversation: list[dict[str, str]] = []

        # ------------------------------------------------------
        # CONTEXT MANAGER
        # ------------------------------------------------------

        try:
            self._context_manager = ContextManager(
                max_messages=self.max_history * 2,
                logger=self.logger,
            )
        except Exception as exc:
            self._context_manager = None
            self._log_warning(
                "ContextManager initialization failed: "
                f"{type(exc).__name__}"
            )

        # ------------------------------------------------------
        # OLLAMA CLIENT
        # ------------------------------------------------------

        try:
            self._ollama_client = OllamaClient(
                url=self.ollama_url,
                model=self.ollama_model,
                timeout=self.timeout,
                logger=self.logger,
            )
        except Exception as exc:
            self._ollama_client = None
            self._log_warning(
                "Ollama client initialization failed: "
                f"{type(exc).__name__}"
            )

        # ------------------------------------------------------
        # GROQ CLIENT
        # ------------------------------------------------------

        self._groq_client = None
        self._initialize_groq()

        # ------------------------------------------------------
        # GEMINI TEXT (opt-in via GEMINI_TEXT_ENABLED)
        # ------------------------------------------------------

        self._gemini_client = None
        self._initialize_gemini()

        # ------------------------------------------------------
        # TAVILY
        # ------------------------------------------------------

        self.web_search_enabled = (
            os.getenv(
                "TAVILY_ENABLED",
                "true",
            )
            .strip()
            .lower()
            not in {
                "0",
                "false",
                "no",
                "off",
            }
        )

        try:
            self.tavily_timeout = float(
                os.getenv(
                    "TAVILY_TIMEOUT_SECONDS",
                    str(self.DEFAULT_TAVILY_TIMEOUT),
                )
            )
        except (TypeError, ValueError):
            self.tavily_timeout = (
                self.DEFAULT_TAVILY_TIMEOUT
            )

        if self.tavily_timeout <= 0:
            self.tavily_timeout = (
                self.DEFAULT_TAVILY_TIMEOUT
            )

        self._tavily_client = None
        self._initialize_tavily()

        # ------------------------------------------------------
        # STARTUP LOG
        # ------------------------------------------------------

        gemini_ok = (
            self._gemini_client is not None
            and self._gemini_client.available()
        )
        self._log_info(
            "AIEngine initialized | "
            f"provider={self.provider} | "
            f"ollama={self.ollama_model} | "
            f"groq={self.groq_model} | "
            f"tavily={self.web_search_enabled} | "
            f"gemini_available={gemini_ok} | "
            f"groq_available="
            f"{self._groq_client is not None} | "
            f"ollama_available="
            f"{self._ollama_client is not None} | "
            f"tavily_available="
            f"{self._tavily_client is not None}"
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
    def _read_positive_int(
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

    # ==========================================================
    # GROQ INITIALIZATION
    # ==========================================================

    def _initialize_groq(
        self,
    ) -> None:

        if not self.groq_api_key:
            self._log_warning(
                "GROQ_API_KEY is not configured."
            )
            return

        try:
            from groq import Groq

            self._groq_client = Groq(
                api_key=self.groq_api_key
            )

            self._log_info(
                "Groq provider initialized."
            )

        except ImportError:
            self._log_warning(
                "Groq package is not installed."
            )

        except Exception as exc:
            self._log_warning(
                "Groq initialization failed: "
                f"{type(exc).__name__}"
            )

    def _initialize_gemini(self) -> None:
        """Initialize Gemini TEXT client (not Live audio)."""
        try:
            self._gemini_client = GeminiClient(
                timeout=self.timeout,
                logger=self.logger,
            )
            if self._gemini_client.available():
                self._log_info(
                    "Gemini text provider initialized "
                    f"(model={self._gemini_client.model})."
                )
            else:
                status = self._gemini_client.get_status()
                self._log_warning(
                    "Gemini text not available: "
                    f"{status.get('init_error') or 'no key'}"
                )
        except Exception as exc:
            self._gemini_client = None
            self._log_warning(
                "Gemini text init failed: "
                f"{type(exc).__name__}"
            )

    # ==========================================================
    # TAVILY INITIALIZATION
    # ==========================================================

    def _initialize_tavily(
        self,
    ) -> None:

        if not self.web_search_enabled:
            self._log_info(
                "Tavily web search disabled."
            )
            return

        api_key = (
            os.getenv(
                "TAVILY_API_KEY",
                "",
            )
            .strip()
        )

        if not api_key:
            self._log_warning(
                "TAVILY_API_KEY is not configured."
            )
            return

        try:
            self._tavily_client = TavilyClient(
                api_key=api_key,
                timeout=self.tavily_timeout,
                logger=self.logger,
            )

            if self._tavily_client.available():
                self._log_info(
                    "Tavily realtime search initialized."
                )
            else:
                self._log_warning(
                    "Tavily client is unavailable."
                )
                self._tavily_client = None

        except Exception as exc:
            self._log_warning(
                "Tavily initialization failed: "
                f"{type(exc).__name__}"
            )

            self._tavily_client = None

    # ==========================================================
    # AVAILABILITY
    # ==========================================================

    def available(
        self,
    ) -> bool:

        if self.provider in {
            "groq",
            "cloud",
        }:
            return (
                self._groq_client is not None
                or self._ollama_client is not None
            )

        if self.provider in {
            "ollama",
            "local",
        }:
            return (
                self._ollama_client is not None
                or self._groq_client is not None
            )

        return (
            self._ollama_client is not None
            or self._groq_client is not None
        )

    # ==========================================================
    # PROVIDER
    # ==========================================================

    def get_provider(
        self,
    ) -> str:

        return self.provider

    # ==========================================================
    # MODEL
    # ==========================================================

    def get_model(
        self,
    ) -> str:

        if self.provider in {
            "groq",
            "cloud",
        }:
            return self.groq_model

        return self.ollama_model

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
    # BANGLA
    # ==========================================================

    @staticmethod
    def contains_bengali(
        text: str,
    ) -> bool:

        if not text:
            return False

        return bool(
            re.search(
                r"[\u0980-\u09FF]",
                str(text),
            )
        )

    # ==========================================================
    # LANGUAGE DETECTION
    # ==========================================================

    @classmethod
    def detect_language(
        cls,
        text: str,
    ) -> str:

        text = str(
            text or ""
        ).strip()

        if not text:
            return "english"

        has_bengali = cls.contains_bengali(text)

        latin_words = re.findall(
            r"[A-Za-z]+",
            text,
        )

        bengali_chars = re.findall(
            r"[\u0980-\u09FF]",
            text,
        )

        if has_bengali and latin_words:
            return "banglish"

        if bengali_chars:
            return "bangla"

        return "english"

    # ==========================================================
    # TIME
    # ==========================================================

    @staticmethod
    def _current_time_context() -> str:

        now = datetime.now()

        return (
            f"Current local date: "
            f"{now.strftime('%Y-%m-%d')}\n"
            f"Current local time: "
            f"{now.strftime('%I:%M:%S %p')}\n"
            f"Day of week: "
            f"{now.strftime('%A')}\n"
            f"Month: "
            f"{now.strftime('%B')}\n"
            f"Year: "
            f"{now.strftime('%Y')}"
        )

    # ==========================================================
    # INFORMATIVE QUESTION DETECTION
    # ==========================================================

    @classmethod
    def is_informative_question(
        cls,
        text: str,
    ) -> bool:

        text = str(
            text or ""
        ).strip().lower()

        if not text:
            return False

        # ------------------------------------------------------
        # Remove wake word
        # ------------------------------------------------------

        normalized = re.sub(
            r"^\s*(jarvis|জারভিস)\s*[,;:]?\s*",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()

        if not normalized:
            return False

        # ------------------------------------------------------
        # Greeting protection
        # ------------------------------------------------------

        greeting_only = {
            "hi",
            "hello",
            "hey",
            "হাই",
            "হ্যালো",
            "good morning",
            "good afternoon",
            "good evening",
            "good night",
        }

        if normalized in greeting_only:
            return False

        # ------------------------------------------------------
        # Explicit question markers
        # ------------------------------------------------------

        if "?" in normalized:
            return True

        bangla_question_markers = (
            "কেন",
            "কি",
            "কী",
            "কে",
            "কোন",
            "কোথায়",
            "কোথায়",
            "কত",
            "কখন",
            "কেমন",
            "বল",
            "জানাও",
            "তথ্য",
            "মানে কি",
            "মানে কী",
        )

        for marker in bangla_question_markers:
            if marker in normalized:
                return True

        # ------------------------------------------------------
        # English question patterns
        # ------------------------------------------------------

        english_question_patterns = (
            r"^\s*who\b",
            r"^\s*what\b",
            r"^\s*when\b",
            r"^\s*where\b",
            r"^\s*why\b",
            r"^\s*which\b",
            r"^\s*how\b",
            r"^\s*is\b",
            r"^\s*are\b",
            r"^\s*was\b",
            r"^\s*were\b",
            r"^\s*do\b",
            r"^\s*does\b",
            r"^\s*did\b",
            r"^\s*can\b",
            r"^\s*could\b",
            r"^\s*will\b",
            r"^\s*would\b",
        )

        for pattern in english_question_patterns:
            if re.search(
                pattern,
                normalized,
                flags=re.IGNORECASE,
            ):
                return True

        # ------------------------------------------------------
        # Current / realtime keywords
        # ------------------------------------------------------

        current_keywords = (
            "current",
            "currently",
            "latest",
            "today",
            "tonight",
            "tomorrow",
            "yesterday",
            "now",
            "recent",
            "recently",
            "live",
            "news",
            "price",
            "stock",
            "weather",
            "temperature",
            "forecast",
            "president",
            "prime minister",
            "minister",
            "election",
            "result",
            "results",
            "score",
            "match",
            "update",
            "ranking",
            "population",
            "ceo",
            "who is",
            "what is",
            "market",
            "exchange",
            "rate",
            "usd",
            "dollar",
            "bitcoin",
            "crypto",
            "release",
            "version",
            "schedule",
            "event",
            "traffic",
        )

        if any(
            keyword in normalized
            for keyword in current_keywords
        ):
            return True

        # ------------------------------------------------------
        # Bangla realtime keywords
        # ------------------------------------------------------

        bangla_current_keywords = (
            "আজ",
            "এখন",
            "বর্তমান",
            "সর্বশেষ",
            "সাম্প্রতিক",
            "খবর",
            "নিউজ",
            "আবহাওয়া",
            "আবহাওয়া",
            "তাপমাত্রা",
            "দাম",
            "মূল্য",
            "রেট",
            "ফলাফল",
            "ফল",
            "স্কোর",
            "নির্বাচন",
            "প্রধানমন্ত্রী",
            "রাষ্ট্রপতি",
            "জনসংখ্যা",
            "আপডেট",
            "র‌্যাংকিং",
            "র‍্যাঙ্কিং",
        )

        if any(
            keyword in normalized
            for keyword in bangla_current_keywords
        ):
            return True

        return False

    # ==========================================================
    # SEARCH QUERY BUILDER
    # ==========================================================

    @classmethod
    def _build_search_query(
        cls,
        message: str,
    ) -> str:

        query = cls._clean_text(
            message,
            1000,
        )

        if not query:
            return ""

        query = re.sub(
            r"^\s*(jarvis|জারভিস)\s*[,;:]?\s*",
            "",
            query,
            flags=re.IGNORECASE,
        ).strip()

        filler_patterns = (
            r"^\s*please\s+",
            r"^\s*can you\s+",
            r"^\s*could you\s+",
            r"^\s*would you\s+",
            r"^\s*দয়া করে\s+",
            r"^\s*দয়া করে\s+",
        )

        for pattern in filler_patterns:
            query = re.sub(
                pattern,
                "",
                query,
                flags=re.IGNORECASE,
            )

        query = re.sub(
            r"[?؟]+",
            " ",
            query,
        )

        query = re.sub(
            r"\s+",
            " ",
            query,
        ).strip()

        return query

    # ==========================================================
    # TAVILY SEARCH
    # ==========================================================

    def _tavily_search(
        self,
        query: str,
    ) -> dict[str, Any]:

        if not self.web_search_enabled:
            return {
                "success": False,
                "query": query,
                "answer": "",
                "results": [],
                "error": "web_search_disabled",
            }

        if self._tavily_client is None:
            return {
                "success": False,
                "query": query,
                "answer": "",
                "results": [],
                "error": "tavily_unavailable",
            }

        query = self._build_search_query(query)

        if not query:
            return {
                "success": False,
                "query": "",
                "answer": "",
                "results": [],
                "error": "empty_query",
            }

        try:
            self._log_info(
                "Tavily search: "
                f"{query}"
            )

            result = self._tavily_client.search(
                query
            )

            if not isinstance(result, dict):
                return {
                    "success": False,
                    "query": query,
                    "answer": "",
                    "results": [],
                    "error": (
                        "invalid_tavily_response"
                    ),
                }

            if result.get("success", False):
                self._log_info(
                    "Tavily returned "
                    f"{len(result.get('results', []))} "
                    "result(s)."
                )
            else:
                self._log_warning(
                    "Tavily search failed: "
                    f"{result.get('error', 'unknown')}"
                )

            return result

        except Exception as exc:
            self._log_warning(
                "Tavily search exception: "
                f"{type(exc).__name__}"
            )

            return {
                "success": False,
                "query": query,
                "answer": "",
                "results": [],
                "error": "tavily_exception",
            }

    # ==========================================================
    # FORMAT TAVILY CONTEXT
    # ==========================================================

    @classmethod
    def _format_tavily_context(
        cls,
        search_data: dict[str, Any],
    ) -> str:

        if not isinstance(search_data, dict):
            return ""

        if not search_data.get("success", False):
            return ""

        answer = cls._clean_text(
            search_data.get("answer", ""),
            3000,
        )

        results = search_data.get(
            "results",
            [],
        )

        if not isinstance(results, list):
            results = []

        lines = [
            "LIVE TAVILY WEB SEARCH RESULTS",
            "================================",
            "These are realtime external web results.",
            "Use them for current factual information.",
            "Do not invent unsupported facts.",
            "",
        ]

        if answer:
            lines.extend(
                [
                    "TAVILY DIRECT ANSWER:",
                    answer,
                    "",
                ]
            )

        for index, result in enumerate(
            results,
            start=1,
        ):

            if not isinstance(result, dict):
                continue

            title = cls._clean_text(
                result.get("title", ""),
                500,
            )

            content = cls._clean_text(
                result.get("content", ""),
                2500,
            )

            url = cls._clean_text(
                result.get("url", ""),
                1000,
            )

            lines.append(
                f"SOURCE {index}"
            )

            if title:
                lines.append(
                    f"Title: {title}"
                )

            if content:
                lines.append(
                    f"Content: {content}"
                )

            if url:
                lines.append(
                    f"URL: {url}"
                )

            lines.append("")

        context = "\n".join(lines).strip()

        return cls._clean_text(
            context,
            cls.MAX_WEB_CONTEXT_LENGTH,
        )

    # ==========================================================
    # SYSTEM PROMPT
    # ==========================================================

    def _system_prompt(
        self,
        user_message: str,
        action_result: Optional[
            dict[str, Any]
        ] = None,
        context: str = "",
        web_context: str = "",
    ) -> str:
        """
        Shared companion personality for all text providers.
        Built from ai.personality so Gemini/Groq/Ollama stay consistent.
        """
        action_block = ""
        if action_result:
            try:
                serialized = json.dumps(
                    action_result,
                    ensure_ascii=False,
                    default=str,
                )
            except Exception:
                serialized = str(action_result)
            action_block = self._clean_text(
                serialized,
                self.MAX_ACTION_RESULT_LENGTH,
            )

        return build_companion_system_prompt(
            user_message or "",
            social_mode="primary",
            mood_hint=infer_mood_hint(user_message or ""),
            extra_context=self._clean_text(
                context or "",
                self.MAX_CONTEXT_LENGTH,
            ),
            web_context=self._clean_text(
                web_context or "",
                self.MAX_WEB_CONTEXT_LENGTH,
            ),
            action_result_block=action_block,
            time_context=self._current_time_context(),
            memory_context="",
        )

    # ==========================================================
    # HISTORY
    # ==========================================================

    def _history_for_prompt(
        self,
    ) -> list[dict[str, str]]:

        return list(
            self._conversation[
                -self.max_history:
            ]
        )

    def clear_history(
        self,
    ) -> None:

        self._conversation.clear()

        if self._context_manager is not None:
            try:
                if hasattr(
                    self._context_manager,
                    "clear",
                ):
                    self._context_manager.clear()
            except Exception:
                pass

    def get_history(
        self,
    ) -> list[dict[str, str]]:

        return list(
            self._conversation
        )

    # ==========================================================
    # REMEMBER
    # ==========================================================

    def _remember(
        self,
        role: str,
        content: str,
    ) -> None:

        content = str(
            content or ""
        ).strip()

        if not content:
            return

        item = {
            "role": role,
            "content": content,
        }

        self._conversation.append(item)

        maximum = (
            self.max_history * 2
        )

        if len(self._conversation) > maximum:

            self._conversation = (
                self._conversation[-maximum:]
            )

        # ------------------------------------------------------
        # Optional ContextManager integration
        # ------------------------------------------------------

        if self._context_manager is not None:

            try:

                if hasattr(
                    self._context_manager,
                    "add_message",
                ):
                    self._context_manager.add_message(
                        role,
                        content,
                    )

                elif hasattr(
                    self._context_manager,
                    "remember",
                ):
                    self._context_manager.remember(
                        role,
                        content,
                    )

            except Exception:
                pass

    # ==========================================================
    # GEMINI TEXT REQUEST
    # ==========================================================

    def _ask_gemini(
        self,
        user_message: str,
        system_prompt: str,
    ) -> str:
        client = getattr(self, "_gemini_client", None)
        if client is None or not client.available():
            self._log_warning(
                "Gemini text client unavailable."
            )
            return ""

        try:
            history = self._history_for_prompt()
            text = client.generate(
                user_message,
                system_prompt=system_prompt,
                history=history,
            )
            return str(text or "").strip()
        except Exception as exc:
            self._log_warning(
                "Gemini text request failed: "
                f"{type(exc).__name__}"
            )
            return ""

    # ==========================================================
    # OLLAMA REQUEST
    # ==========================================================

    def _ask_ollama(
        self,
        user_message: str,
        system_prompt: str,
    ) -> str:

        if self._ollama_client is None:
            self._log_warning(
                "Ollama client unavailable."
            )
            return ""

        try:

            # Preferred project client
            response = self._ollama_client.ask(
                user_message,
                system=system_prompt,
            )

            text = str(
                response or ""
            ).strip()

            if text:
                return text

        except TypeError:

            # Compatibility with clients that
            # require context parameter
            try:

                history_context = ""

                if self._context_manager is not None:

                    try:
                        history_context = (
                            self._context_manager
                            .format_for_prompt()
                        )
                    except Exception:
                        history_context = ""

                response = self._ollama_client.ask(
                    user_message,
                    system=system_prompt,
                    context=history_context,
                )

                text = str(
                    response or ""
                ).strip()

                if text:
                    return text

            except Exception as exc:
                self._log_warning(
                    "Ollama request failed: "
                    f"{type(exc).__name__}"
                )

        except Exception as exc:

            self._log_warning(
                "Ollama request failed: "
                f"{type(exc).__name__}"
            )

        return ""

    # ==========================================================
    # GROQ REQUEST
    # ==========================================================

    def _ask_groq(
        self,
        user_message: str,
        system_prompt: str,
    ) -> str:

        if self._groq_client is None:
            self._log_warning(
                "Groq client unavailable."
            )
            return ""

        messages: list[
            dict[str, str]
        ] = [
            {
                "role": "system",
                "content": system_prompt,
            }
        ]

        messages.extend(
            self._history_for_prompt()
        )

        messages.append(
            {
                "role": "user",
                "content": user_message,
            }
        )

        try:

            response = (
                self._groq_client
                .chat
                .completions
                .create(
                    model=self.groq_model,
                    messages=messages,
                    temperature=0.25,
                    max_tokens=300,
                )
            )

            choices = getattr(
                response,
                "choices",
                None,
            )

            if not choices:
                return ""

            message = getattr(
                choices[0],
                "message",
                None,
            )

            if message is None:
                return ""

            content = getattr(
                message,
                "content",
                "",
            )

            text = str(
                content or ""
            ).strip()

            return text

        except Exception as exc:

            # IMPORTANT:
            # Any Groq error, including:
            # 401, 403, 429 rate limit,
            # timeout, connection failure,
            # model unavailable, etc.
            # returns empty string so generate()
            # automatically tries Ollama.

            self._log_warning(
                "Groq request failed; "
                "trying fallback provider. "
                f"error={type(exc).__name__}"
            )

            return ""

    # ==========================================================
    # PROVIDER ORDER
    # ==========================================================

    def _provider_order(
        self,
    ) -> list[str]:
        """
        Phase 2 default / auto: Groq → Ollama.
        Gemini text is included only when GEMINI_TEXT_ENABLED
        is true and the provider is forced to gemini/google.
        """
        gemini_on = False
        try:
            from config import GEMINI_TEXT_ENABLED
            gemini_on = bool(GEMINI_TEXT_ENABLED)
        except Exception:
            gemini_on = (
                os.getenv("GEMINI_TEXT_ENABLED", "false")
                .strip()
                .lower()
                in {"1", "true", "yes", "on"}
            )

        if self.provider in {"gemini", "google"} and gemini_on:
            return ["gemini", "groq", "ollama"]

        if self.provider in {"ollama", "local"}:
            return ["ollama"]

        if self.provider in {"groq", "cloud"}:
            return ["groq", "ollama"]

        # auto | hybrid | default → Groq primary, Ollama fallback
        return ["groq", "ollama"]

    # ==========================================================
    # GENERATE
    # ==========================================================

    def generate(
        self,
        message: str,
        context: str = "",
        action_result: Optional[
            dict[str, Any]
        ] = None,
    ) -> str:

        message = self._clean_text(
            message,
            self.MAX_MESSAGE_LENGTH,
        )

        if not message:
            return ""

        context = self._clean_text(
            context,
            self.MAX_CONTEXT_LENGTH,
        )

        # ======================================================
        # LIVE WEB SEARCH
        # ======================================================

        web_context = ""

        should_search = (
            action_result is None
            and self.web_search_enabled
            and self.is_informative_question(
                message
            )
        )

        if should_search:

            self._log_info(
                "Realtime information question "
                "detected. Using Tavily."
            )

            tavily_data = self._tavily_search(
                message
            )

            web_context = (
                self._format_tavily_context(
                    tavily_data
                )
            )

            if web_context:

                self._log_info(
                    "Tavily live context attached "
                    "to AI request."
                )

            else:

                self._log_warning(
                    "No usable Tavily context available."
                )

        # ======================================================
        # SYSTEM PROMPT
        # ======================================================

        system_prompt = self._system_prompt(
            message,
            action_result=action_result,
            context=context,
            web_context=web_context,
        )

        # ======================================================
        # PROVIDER FALLBACK
        # ======================================================

        providers = self._provider_order()

        for provider in providers:

            response = ""

            # --------------------------------------------------
            # GEMINI TEXT
            # --------------------------------------------------

            if provider == "gemini":

                self._log_info(
                    "Trying Gemini text provider..."
                )

                response = self._ask_gemini(
                    message,
                    system_prompt,
                )

            # --------------------------------------------------
            # GROQ
            # --------------------------------------------------

            elif provider == "groq":

                self._log_info(
                    "Trying Groq provider..."
                )

                response = self._ask_groq(
                    message,
                    system_prompt,
                )

            # --------------------------------------------------
            # OLLAMA
            # --------------------------------------------------

            elif provider == "ollama":

                self._log_info(
                    "Trying Ollama provider..."
                )

                response = self._ask_ollama(
                    message,
                    system_prompt,
                )

            # --------------------------------------------------
            # SANITIZE
            # --------------------------------------------------

            response = self._sanitize_response(
                response
            )

            # --------------------------------------------------
            # SUCCESS
            # --------------------------------------------------

            if response:

                self._remember(
                    "user",
                    message,
                )

                self._remember(
                    "assistant",
                    response,
                )

                self._log_info(
                    "AI response generated via "
                    f"{provider}."
                )

                return response

            # --------------------------------------------------
            # FALLBACK
            # --------------------------------------------------

            self._log_warning(
                f"{provider} returned no response. "
                "Trying next provider."
            )

        # ======================================================
        # ALL PROVIDERS FAILED
        # ======================================================

        self._log_warning(
            "All AI providers failed."
        )

        # ------------------------------------------------------
        # IMPORTANT:
        # Never fabricate realtime information.
        # ------------------------------------------------------

        if should_search:

            return (
                self._web_search_failure_response(
                    message
                )
            )

        return ""

    # ==========================================================
    # WEB FAILURE RESPONSE
    # ==========================================================

    def _web_search_failure_response(
        self,
        command: str,
    ) -> str:

        language = self.detect_language(
            command
        )

        if language == "bangla":

            return (
                "দুঃখিত, এই তথ্যটি যাচাই করার জন্য "
                "এই মুহূর্তে লাইভ ওয়েব সার্চ থেকে "
                "নির্ভরযোগ্য তথ্য পাচ্ছি না।"
            )

        if language == "banglish":

            return (
                "Sorry, ei information-ta verify "
                "korar jonno ekhon live web search "
                "theke reliable information pachchhi na."
            )

        return (
            "Sorry, I couldn't get reliable "
            "realtime information from the web right now."
        )

    # ==========================================================
    # ASK
    # ==========================================================

    def ask(
        self,
        message: str,
        context: str = "",
        action_result: Optional[
            dict[str, Any]
        ] = None,
    ) -> str:

        return self.generate(
            message,
            context=context,
            action_result=action_result,
        )

    # ==========================================================
    # RESPONSE SANITIZATION
    # ==========================================================

    def _sanitize_response(
        self,
        response: str,
    ) -> str:

        response = str(
            response or ""
        ).strip()

        if not response:
            return ""

        # ------------------------------------------------------
        # Remove surrounding quotes
        # ------------------------------------------------------

        if (
            len(response) >= 2
            and response[0] == '"'
            and response[-1] == '"'
        ):

            response = (
                response[1:-1]
                .strip()
            )

        # ------------------------------------------------------
        # Remove model prefixes
        # ------------------------------------------------------

        response = re.sub(
            r"^(assistant|jarvis)\s*:\s*",
            "",
            response,
            flags=re.IGNORECASE,
        ).strip()

        # ------------------------------------------------------
        # Remove code fences
        # ------------------------------------------------------

        response = re.sub(
            r"^```(?:text|json)?\s*",
            "",
            response,
            flags=re.IGNORECASE,
        )

        response = re.sub(
            r"\s*```$",
            "",
            response,
        ).strip()

        # ------------------------------------------------------
        # Remove obvious internal reasoning markers
        # ------------------------------------------------------

        response = re.sub(
            r"<think>.*?</think>",
            "",
            response,
            flags=re.IGNORECASE | re.DOTALL,
        ).strip()

        # ------------------------------------------------------
        # Maximum spoken output
        # ------------------------------------------------------

        if len(response) > self.MAX_RESPONSE_LENGTH:

            response = (
                response[
                    :self.MAX_RESPONSE_LENGTH
                ]
                .rstrip()
            )

        # Absolute তুমি addressing + ban Boss/আপনি/তুই forms
        response = guard_response(response)

        return response

    # ==========================================================
    # NATURAL ACTION RESPONSE
    # ==========================================================

    def generate_action_response(
        self,
        command: str,
        action_result: dict[str, Any],
        context: str = "",
    ) -> str:

        if not isinstance(
            action_result,
            dict,
        ):

            action_result = {
                "success": False,
                "action": "invalid_result",
                "error_type": (
                    "invalid_action_result"
                ),
            }

        return self.generate(
            command,
            context=context,
            action_result=action_result,
        )

    # ==========================================================
    # SEMANTIC COMMAND NORMALIZATION
    # ==========================================================

    def normalize_user_command(
        self,
        text: str,
    ) -> Optional[str]:
        """
        Map free-form Bangla / English / Banglish speech to a
        short canonical English command the deterministic
        CommandRouter already understands.

        Returns None when the utterance is pure conversation
        (chat / question) and should not be treated as an action.

        Examples:
            "dashboard er prothom video ta chalao"
                -> "play first video"
            "ইউটিউব খুলে দাও"
                -> "open youtube"
            "পিসি বন্ধ করো"
                -> "shutdown pc"
            "আজকের আবহাওয়া কেমন?"
                -> None
        """

        text = self._clean_text(
            text,
            self.MAX_MESSAGE_LENGTH,
        )

        if not text:
            return None

        prompt = f"""You convert user voice commands into a single short canonical English command for JARVIS PC control.

Return ONLY one of:
1) A short imperative English command the system can execute, OR
2) the single word NONE if this is chat, a question, or not a computer action.

Rules:
- Output one line only. No quotes. No explanation.
- Prefer these canonical forms when they match intent:
  open youtube | youtube search <query> | play first video | play second video | play third video | next video | previous video | pause | resume | mute | unmute | volume up | volume down | skip ad | scroll down | scroll up | fullscreen
  open instagram | open instagram reels | open instagram messages | next reel | previous reel | like | save
  open dashboard | open chrome | open notepad | open calculator | open <app or website>
  close <app> | minimize <app>
  search <query> | google <query>
  shutdown pc | restart pc | sleep pc | lock pc | lock jarvis
  click on <target> | double click <target> | right click <target>
  type <text> in the <field> | type into <field> : <text>
  screen do <action>
  open facebook and post a status | open <site> and <action>
- Desktop vision examples:
  "নীল বাটনে ক্লিক করো" / "click the blue button" -> click on blue button
  "সার্চ বক্সে hello লিখো" -> type hello in the search box
  "Facebook খুলে status দাও" -> open facebook and post a status
- Bangla / Banglish must be interpreted by meaning, not exact words.
- "প্রথম/ফার্স্ট/1st video চালাও/প্লে" -> play first video
- "ইউটিউব খোলো/ওপেন" -> open youtube
- If unsure whether it is an action, return NONE.

User said:
{text}
"""

        try:
            raw = self.generate(
                prompt,
                context="",
            )
        except Exception:
            return None

        raw = self._sanitize_response(
            str(raw or "")
        ).strip()

        if not raw:
            return None

        # Take first line only.
        raw = raw.splitlines()[0].strip()
        raw = raw.strip("\"'` ")

        lowered = raw.lower().strip()

        if not lowered or lowered in {
            "none",
            "null",
            "n/a",
            "na",
            "chat",
            "conversation",
            "unknown",
        }:
            return None

        # Reject long essay-like answers.
        if len(lowered) > 120:
            return None

        if lowered.count(" ") > 12:
            return None

        return lowered

    # ==========================================================
    # SIMPLE FALLBACK
    # ==========================================================

    def fallback_response(
        self,
        command: str,
        action_result: Optional[
            dict[str, Any]
        ] = None,
    ) -> str:

        bengali = self.contains_bengali(
            command
        )

        # ------------------------------------------------------
        # ACTION RESULT
        # ------------------------------------------------------

        if isinstance(
            action_result,
            dict,
        ):

            success = bool(
                action_result.get(
                    "success",
                    False,
                )
            )

            if success:

                return (
                    "কাজটি সম্পন্ন হয়েছে।"
                    if bengali
                    else
                    "The action was completed."
                )

            return (
                "দুঃখিত, কাজটি সম্পন্ন করা যায়নি।"
                if bengali
                else
                "Sorry, I couldn't complete the action."
            )

        # ------------------------------------------------------
        # LIVE INFORMATION
        # ------------------------------------------------------

        if self.is_informative_question(
            command
        ):

            return (
                self._web_search_failure_response(
                    command
                )
            )

        # ------------------------------------------------------
        # NORMAL CONVERSATION
        # ------------------------------------------------------

        if bengali:

            return (
                "দুঃখিত, এই মুহূর্তে উত্তর দিতে পারছি না।"
            )

        return (
            "Sorry, I couldn't generate "
            "a response right now."
        )