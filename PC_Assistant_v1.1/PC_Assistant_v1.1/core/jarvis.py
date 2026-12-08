from __future__ import annotations

import os
import random
import re
import time

import requests
from datetime import datetime
from typing import Any, Optional

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from config import (
    ASSISTANT_NAME,
    AUTO_LOCK_SECONDS,
)

try:
    from config import ASSISTANT_VERSION
except ImportError:
    try:
        from config import VERSION as ASSISTANT_VERSION
    except ImportError:
        ASSISTANT_VERSION = "1.0.0"

# Bounds how many recent conversation turns are kept as "current
# conversation context" and sent to the AI for continuity. This
# is the same setting already defined in config.py; the fallback
# only protects against an older config.py that predates it.
try:
    from config import MAX_CONTEXT_MESSAGES
except ImportError:
    MAX_CONTEXT_MESSAGES = 20

# Telegram remote control (optional)
try:
    from config import (
        TELEGRAM_ENABLED,
        TELEGRAM_BOT_TOKEN,
        TELEGRAM_CHAT_ID,
    )
except ImportError:
    TELEGRAM_ENABLED = False
    TELEGRAM_BOT_TOKEN = ""
    TELEGRAM_CHAT_ID = ""

from core.logger import get_logger
from core.state import JarvisState, StateManager

# NOTE: SecurityManager (security/security_manager.py) provided a generic
# "verified" gate intended for a future real voice-identity verification
# system. JARVIS no longer performs any voice-identity verification —
# activation is wake-word only ("Hello") — so SecurityManager is
# intentionally no longer imported or instantiated here. The file is left
# on disk for reference; see self.security below.
from commands.command_router import CommandRouter

# Telegram Bridge (remote control from phone)
try:
    from telegram_bridge import TelegramBridge
except ImportError:
    TelegramBridge = None


# ============================================================
# OPTIONAL MEMORY
# ============================================================

try:
    from memory.memory_manager import MemoryManager
except ImportError:
    MemoryManager = None


try:
    from memory.conversation import ConversationManager
except ImportError:
    ConversationManager = None


# ============================================================
# OPTIONAL BROWSER
# ============================================================

try:
    from browser.browser_controller import BrowserController
except ImportError:
    BrowserController = None

try:
    from core.news_service import NewsService
except ImportError:
    NewsService = None


# ============================================================
# GROQ
# ============================================================

try:
    from ai.groq_engine import GroqEngine
except ImportError:
    GroqEngine = None


# ============================================================
# OLLAMA (local, no API key)
# ============================================================

try:
    from ai.ollama_client import OllamaClient
except ImportError:
    OllamaClient = None


# ============================================================
# GEMINI LIVE
# ============================================================

try:
    from ai.gemini_live import GeminiLiveEngine
except ImportError:
    GeminiLiveEngine = None


# Shared companion personality for local Ollama (same as AIEngine / Gemini / Groq).
try:
    from ai.personality import build_companion_system_prompt as _build_companion_prompt

    _OLLAMA_SYSTEM_PROMPT = _build_companion_prompt(
        "",
        social_mode="primary",
        mood_hint="neutral",
    )
except Exception:
    _OLLAMA_SYSTEM_PROMPT = """
You are JARVIS, a warm, playful, caring female AI companion
(close best-friend / girlfriend-like conversational style).
Match Bangla, English, or Banglish. Keep replies short and natural.
Never claim to be human. Never invent PC actions.
""".strip()


class Jarvis:
    """
    Main JARVIS Core Controller.

    Architecture
    ------------

        Voice / Dashboard / Text
                    |
                    v
                JARVIS CORE
                    |
          +---------+----------+
          |                    |
          v                    v
       Security           CommandRouter
          |                    |
          |              +-----+------+
          |              |            |
          v              v            v
       Lock/Auth       PC/App      Browser
                              
                    |
                    v
              Action Result
                    |
                    v
             AI Response Layer
              /           \
             v             v
        Gemini Live       Groq
                    |
                    v
                  TTS


    SECURITY RULE
    -------------

    AI never decides:

        - authentication
        - authorization
        - unlock
        - lock
        - protected command permission


    AUTO-LOCK
    ---------

    If JARVIS is authenticated and inactive for
    AUTO_LOCK_SECONDS:

        READY -> LOCKED

    After auto-lock:

        - authentication becomes False
        - command execution is blocked
        - JARVIS waits for wake word again
        - no automatic voice verification is performed
          by this core


    SYSTEM EVENTS
    -------------

    JARVIS generates system events for the voice layer.

    Examples:

        jarvis_started
        jarvis_auto_locked
        jarvis_locked
        jarvis_unlocked
        authentication_failed

    The VoiceAssistant/TTS layer can consume these events
    and speak the corresponding message.
    """

    # =========================================================
    # INIT
    # =========================================================

    def __init__(self) -> None:

        self.logger = get_logger("JARVIS")

        # Load environment variables when python-dotenv is available.
        if load_dotenv is not None:
            try:
                load_dotenv()
            except Exception:
                pass

        self.name = ASSISTANT_NAME
        self.version = ASSISTANT_VERSION

        # -----------------------------------------------------
        # TAVILY WEB SEARCH
        # -----------------------------------------------------
        # Tavily is the primary realtime-search provider.
        # The API key is read only from the environment.
        self.tavily_api_key = os.getenv("TAVILY_API_KEY", "").strip()
        self.tavily_endpoint = os.getenv(
            "TAVILY_API_URL",
            "https://api.tavily.com/search",
        ).strip() or "https://api.tavily.com/search"
        self.tavily_timeout = self._safe_env_int(
            "TAVILY_TIMEOUT",
            12,
            minimum=3,
            maximum=60,
        )
        self.tavily_max_results = self._safe_env_int(
            "TAVILY_MAX_RESULTS",
            5,
            minimum=1,
            maximum=10,
        )
        self.tavily_search_depth = os.getenv(
            "TAVILY_SEARCH_DEPTH",
            "advanced",
        ).strip().lower()
        if self.tavily_search_depth not in {"basic", "advanced"}:
            self.tavily_search_depth = "advanced"

        self.running = False
        self.authenticated = False

        # -----------------------------------------------------
        # STATE
        # -----------------------------------------------------

        self.state_manager = StateManager()

        self.last_activity = time.monotonic()

        # -----------------------------------------------------
        # SYSTEM EVENT
        # -----------------------------------------------------

        self._system_events: list[dict[str, Any]] = []

        self._startup_event_sent = False
        self._auto_lock_event_sent = False

        # -----------------------------------------------------
        # DASHBOARD
        # -----------------------------------------------------

        self.dashboard_controller = None

        # -----------------------------------------------------
        # MEMORY
        # -----------------------------------------------------

        self.memory = None

        if MemoryManager is not None:

            try:

                self.memory = MemoryManager()

                self.logger.info(
                    "Memory manager initialized."
                )

            except Exception as exc:

                self.logger.warning(
                    "MemoryManager initialization failed: "
                    f"{exc}"
                )

                self.memory = None

        # -----------------------------------------------------
        # CONVERSATION
        # -----------------------------------------------------

        self.conversation = None

        if ConversationManager is not None:

            try:

                self.conversation = ConversationManager()

                self.logger.info(
                    "Conversation manager initialized."
                )

            except Exception as exc:

                self.logger.warning(
                    "ConversationManager initialization failed: "
                    f"{exc}"
                )

                self.conversation = None

        # -----------------------------------------------------
        # SECURITY
        # -----------------------------------------------------
        #
        # Voice-identity verification has been removed from JARVIS.
        # JARVIS recognizes the "Jarvis" wake word and does not
        # verify who is speaking. self.security is kept (always None) so
        # get_status() and any external caller checking this attribute
        # keep working without needing changes.

        self.security = None

        # -----------------------------------------------------
        # AI PROVIDER PREFERENCE
        # -----------------------------------------------------
        # JARVIS_AI_PROVIDER / AI_PROVIDER:
        #   auto / groq / hybrid / cloud → Groq then Ollama
        #   ollama / local               → Ollama only
        #   gemini / google              → Gemini text (if enabled)
        #                                  then Groq then Ollama
        # Gemini text is controlled by GEMINI_TEXT_ENABLED
        # (default false). Gemini Live is separate.

        import os as _os

        self._ai_provider = (
            _os.getenv("JARVIS_AI_PROVIDER")
            or _os.getenv("AI_PROVIDER")
            or "auto"
        ).strip().lower()

        self.logger.info(
            f"AI provider preference: {self._ai_provider} "
            f"(GroqEngine={'yes' if GroqEngine else 'no'}, "
            f"OllamaClient={'yes' if OllamaClient else 'no'})"
        )

        # -----------------------------------------------------
        # GROQ
        # -----------------------------------------------------

        self.ai = None

        if GroqEngine is not None and self._ai_provider != "ollama":

            try:

                self.ai = GroqEngine()

                try:
                    available = bool(
                        self.ai.available()
                    )
                except Exception:
                    available = True

                if available:

                    self.logger.info(
                        "Groq AI engine connected successfully."
                    )

                else:

                    self.logger.warning(
                        "Groq AI engine is not available."
                    )

            except Exception as exc:

                self.logger.error(
                    "Groq AI initialization failed: "
                    f"{exc}"
                )

                self.ai = None

        elif self._ai_provider == "ollama":

            self.logger.info(
                "JARVIS_AI_PROVIDER=ollama — skipping Groq init."
            )

        # -----------------------------------------------------
        # OLLAMA (local fallback / primary)
        # -----------------------------------------------------

        self.ollama = None

        if OllamaClient is not None:

            try:

                self.ollama = OllamaClient(
                    logger=self.logger,
                )

                self.logger.info(
                    "Ollama client initialized | "
                    f"model={self.ollama.get_model()} | "
                    f"url={self.ollama.get_url()}"
                )

            except Exception as exc:

                self.logger.error(
                    "Ollama initialization failed: "
                    f"{exc}"
                )

                self.ollama = None

        # -----------------------------------------------------
        # GEMINI LIVE
        # -----------------------------------------------------

        self.gemini = None

        if GeminiLiveEngine is not None:

            try:

                self.gemini = GeminiLiveEngine()

                try:
                    available = bool(
                        self.gemini.available()
                    )
                except Exception:
                    available = True

                if available:

                    self.logger.info(
                        "Gemini Live engine connected successfully."
                    )

                else:

                    self.logger.warning(
                        "Gemini Live engine is not available."
                    )

            except Exception as exc:

                self.logger.warning(
                    "Gemini Live initialization failed: "
                    f"{exc}"
                )

                self.gemini = None

        # -----------------------------------------------------
        # BROWSER
        # -----------------------------------------------------

        self.browser = None

        if BrowserController is not None:

            try:

                self.browser = BrowserController()

                self.logger.info(
                    "Browser controller connected."
                )

            except Exception as exc:

                self.logger.warning(
                    "Browser controller initialization failed: "
                    f"{exc}"
                )

        # -----------------------------------------------------
        # COMMAND ROUTER
        # -----------------------------------------------------

        self.command_router = None

        try:

            self.command_router = CommandRouter(
                state_manager=self,
                ai_engine=self.ai,
            )

            self.logger.info(
                "Command router connected."
            )

        except TypeError:

            try:

                self.command_router = CommandRouter(
                    self,
                    self.ai,
                )

                self.logger.info(
                    "Command router connected "
                    "using compatibility mode."
                )

            except Exception as exc:

                self.logger.error(
                    "CommandRouter initialization failed: "
                    f"{exc}"
                )

        except Exception as exc:

            self.logger.error(
                "CommandRouter initialization failed: "
                f"{exc}"
            )

        # -----------------------------------------------------
        # TELEGRAM REMOTE CONTROL
        # -----------------------------------------------------

        self.telegram = None

        if (
            TELEGRAM_ENABLED
            and TelegramBridge is not None
            and TELEGRAM_BOT_TOKEN
            and TELEGRAM_CHAT_ID
        ):

            try:

                # Try to get PCController from CommandRouter
                pc_controller = None

                if self.command_router is not None:

                    pc_controller = getattr(
                        self.command_router,
                        "pc",
                        None,
                    )

                    if pc_controller is None:

                        pc_controller = getattr(
                            self.command_router,
                            "pc_controller",
                            None,
                        )

                self.telegram = TelegramBridge(
                    pc_controller=pc_controller,
                    jarvis=self,  # Full JARVIS control from Telegram
                )

                self.logger.info(
                    "Telegram Bridge initialized (full control)."
                )

            except Exception as exc:

                self.logger.warning(
                    "Telegram Bridge initialization failed: "
                    f"{exc}"
                )

                self.telegram = None

        else:

            if TELEGRAM_ENABLED:

                self.logger.warning(
                    "Telegram enabled but token/chat_id "
                    "missing or TelegramBridge not found."
                )

        # -----------------------------------------------------
        # NEWS / LIFE INFORMATION (+ optional viral monitor)
        # -----------------------------------------------------

        self.news = None

        try:
            from config import (
                NEWS_ENABLED,
                NEWS_POLL_INTERVAL_SECONDS,
                NEWS_MAX_STORED,
                NEWS_REMINDER_SECONDS,
                VIRAL_NEWS_ENABLED,
                VIRAL_NEWS_INTERVAL_MINUTES,
                VIRAL_NEWS_NOTIFY_VOICE,
                VIRAL_NEWS_NOTIFY_DASHBOARD,
                VIRAL_NEWS_NOTIFY_TELEGRAM,
                VIRAL_NEWS_MAX_STARTUP_ALERTS,
            )
        except Exception:
            NEWS_ENABLED = False
            NEWS_POLL_INTERVAL_SECONDS = 600
            NEWS_MAX_STORED = 40
            NEWS_REMINDER_SECONDS = 1800
            VIRAL_NEWS_ENABLED = False
            VIRAL_NEWS_INTERVAL_MINUTES = 15
            VIRAL_NEWS_NOTIFY_VOICE = True
            VIRAL_NEWS_NOTIFY_DASHBOARD = True
            VIRAL_NEWS_NOTIFY_TELEGRAM = False
            VIRAL_NEWS_MAX_STARTUP_ALERTS = 5

        # Viral monitor uses NewsService background poll with BD focus.
        # Enabled only via explicit VIRAL_NEWS_ENABLED (or legacy NEWS_ENABLED).
        _news_on = bool(NEWS_ENABLED or VIRAL_NEWS_ENABLED)
        if VIRAL_NEWS_ENABLED:
            NEWS_POLL_INTERVAL_SECONDS = max(
                120, int(VIRAL_NEWS_INTERVAL_MINUTES) * 60
            )

        if _news_on and NewsService is not None:
            try:
                tavily_client = None
                try:
                    from ai.tavily_client import TavilyClient
                    tavily_client = TavilyClient(logger=self.logger)
                except Exception:
                    tavily_client = None

                def _on_headline(item):
                    # Concise Bangla voice + dashboard; Telegram only if configured.
                    try:
                        self.news.mark_offered(item)
                        label = getattr(item, "label", "") or ""
                        title = (
                            getattr(item, "bangla_headline", "")
                            or item.title
                            or ""
                        ).strip()
                        if VIRAL_NEWS_ENABLED and title:
                            ask = (
                                f"গুরুত্বপূর্ণ খবর: {title[:160]}"
                                if label != "viral"
                                else f"ভাইরাল খবর: {title[:160]}"
                            )
                        else:
                            ask = self.news.offer_message(item)
                    except Exception:
                        ask = (
                            f"বস, একটা "
                            f"{'জাতীয়' if item.category == 'national' else 'আন্তর্জাতিক'} "
                            f"খবর এসেছে।"
                        )
                    if (
                        VIRAL_NEWS_NOTIFY_TELEGRAM
                        and self.telegram is not None
                        and hasattr(self.telegram, "notify_new_headline")
                    ):
                        try:
                            self.telegram.notify_new_headline(item)
                        except Exception as exc:
                            self.logger.warning(
                                "Telegram news notify failed: %s", exc
                            )
                    spoken = bool(VIRAL_NEWS_NOTIFY_VOICE) if VIRAL_NEWS_ENABLED else True
                    try:
                        self._emit_system_event(
                            "news_offer",
                            ask,
                            spoken=spoken,
                            data={
                                "news_id": item.id,
                                "category": item.category,
                                "url": getattr(item, "url", "") or "",
                                "source": getattr(item, "source", "") or "",
                                "title": getattr(item, "title", "") or "",
                                "label": getattr(item, "label", "") or "",
                                "dashboard": bool(
                                    VIRAL_NEWS_NOTIFY_DASHBOARD
                                    if VIRAL_NEWS_ENABLED
                                    else True
                                ),
                            },
                        )
                    except Exception:
                        pass

                def _on_reminder(item):
                    try:
                        self.news.mark_offered(item)
                        ask = self.news.reminder_message(item)
                    except Exception:
                        ask = "আগের খবরটা মনে আছে? বলব?"
                    if (
                        VIRAL_NEWS_NOTIFY_TELEGRAM
                        and self.telegram is not None
                        and hasattr(self.telegram, "notify_news_reminder")
                    ):
                        try:
                            self.telegram.notify_news_reminder(item)
                        except Exception:
                            pass
                    try:
                        self._emit_system_event(
                            "news_reminder",
                            ask,
                            spoken=bool(
                                VIRAL_NEWS_NOTIFY_VOICE if VIRAL_NEWS_ENABLED else True
                            ),
                            data={
                                "news_id": item.id,
                                "category": item.category,
                            },
                        )
                    except Exception:
                        pass

                self.news = NewsService(
                    tavily_client=tavily_client,
                    poll_interval_seconds=NEWS_POLL_INTERVAL_SECONDS,
                    max_stored=NEWS_MAX_STORED,
                    on_new_headline=_on_headline,
                    on_reminder=_on_reminder,
                )
                self.news._reminder_gap = float(NEWS_REMINDER_SECONDS)
                try:
                    self.news._viral_mode = bool(VIRAL_NEWS_ENABLED)
                    self.news._max_startup_alerts = int(
                        VIRAL_NEWS_MAX_STARTUP_ALERTS
                    )
                except Exception:
                    pass

                # Bangla explain: English headlines → natural Bangla (not copy-paste)
                if self.ai is not None and hasattr(self.ai, "ask"):
                    def _news_ai_ask(prompt: str) -> str:
                        try:
                            return str(self.ai.ask(prompt) or "").strip()
                        except Exception:
                            return ""

                    self.news.set_ai_ask(_news_ai_ask)
                    self.logger.info("NewsService Bangla AI translator wired.")
                else:
                    self.logger.warning(
                        "NewsService: AI not available — Bangla explain fallback only."
                    )

                self.logger.info(
                    "NewsService initialized (viral=%s, interval=%ss).",
                    VIRAL_NEWS_ENABLED,
                    NEWS_POLL_INTERVAL_SECONDS,
                )

            except Exception as exc:
                self.logger.warning("NewsService init failed: %s", exc)
                self.news = None


        self._last_companion_checkin = 0.0
        self._last_companion_concern = 0.0

        self.logger.info(
            "JARVIS core initialized successfully."
        )

    # =========================================================
    # ENVIRONMENT HELPERS
    # =========================================================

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

    # =========================================================
    # SYSTEM EVENTS
    # =========================================================

    def _emit_system_event(
        self,
        event: str,
        message: str = "",
        *,
        spoken: bool = True,
        data: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """
        Create a system event.

        VoiceAssistant can call get_pending_events()
        and speak events marked as spoken=True.
        """

        event = str(
            event or ""
        ).strip()

        message = str(
            message or ""
        ).strip()

        payload = {
            "event": event,
            "message": message,
            "spoken": bool(spoken),
            "timestamp": time.time(),
        }

        if isinstance(data, dict):
            payload.update(data)

        self._system_events.append(payload)

        # Keep the queue bounded.
        if len(self._system_events) > 50:
            del self._system_events[:-50]

        self.logger.info(
            f"System event: {event}"
            + (
                f" | {message}"
                if message
                else ""
            )
        )

        return payload

    def get_pending_events(
        self,
        clear: bool = True,
    ) -> list[dict[str, Any]]:
        """
        Return system events waiting for the voice/dashboard layer.
        """

        events = list(
            self._system_events
        )

        if clear:
            self._system_events.clear()

        return events

    def peek_pending_events(
        self,
    ) -> list[dict[str, Any]]:
        """
        Return events without clearing them.
        """

        return list(
            self._system_events
        )

    def pop_system_event(
        self,
    ) -> Optional[dict[str, Any]]:
        """
        Pop the oldest system event.
        """

        if not self._system_events:
            return None

        return self._system_events.pop(0)

    # =========================================================
    # STARTUP MESSAGE
    # =========================================================

    def get_startup_message(self) -> str:
        """
        Message intended for startup TTS.
        """

        return (
            f"Welcome back. {self.name} is online and ready. "
            "I am currently locked and waiting for the wake word."
        )

    # =========================================================
    # LOCK MESSAGE
    # =========================================================

    def get_auto_lock_message(self) -> str:
        """
        Message spoken immediately before/when auto-lock occurs.
        """

        return (
            f"{self.name} is now locked due to inactivity. "
            "I will wait for the wake word."
        )

    # =========================================================
    # STATE
    # =========================================================

    @property
    def state(self) -> JarvisState:

        return self.state_manager.state

    @state.setter
    def state(
        self,
        new_state: JarvisState,
    ) -> None:

        self.state_manager.set_state(
            new_state
        )

    # =========================================================
    # START
    # =========================================================

    def start(self) -> bool:

        if self.running:
            return True

        try:

            self.running = True
            self.authenticated = False

            self.state_manager.lock()

            self.touch_activity()

            self._startup_event_sent = False
            self._auto_lock_event_sent = False

            self.logger.info(
                "JARVIS started successfully."
            )

            self.logger.info(
                "JARVIS is LOCKED and waiting for wake word."
            )

            # -------------------------------------------------
            # STARTUP EVENT
            # -------------------------------------------------

            startup_message = (
                self.get_startup_message()
            )

            self._emit_system_event(
                "jarvis_started",
                startup_message,
                spoken=True,
                data={
                    "locked": True,
                    "authenticated": False,
                    "requires_wake_word": True,
                    "requires_voice_verification": False,
                },
            )

            self._startup_event_sent = True

            # Dashboard
            self._record_dashboard_jarvis(
                startup_message
            )

            # -------------------------------------------------
            # TELEGRAM BRIDGE
            # -------------------------------------------------

            if self.telegram is not None:

                try:

                    started = self.telegram.start()

                    if started:

                        self.logger.info(
                            "Telegram Bridge started. "
                            "Remote control is active."
                        )

                    else:

                        self.logger.warning(
                            "Telegram Bridge failed to start."
                        )

                except Exception as exc:

                    self.logger.warning(
                        "Telegram Bridge start failed: "
                        f"{exc}"
                    )

            if self.news is not None:
                try:
                    self.news.start()
                except Exception as exc:
                    self.logger.warning(
                        "NewsService start failed: %s", exc
                    )

            return True

        except Exception as exc:

            self.running = False
            self.authenticated = False

            try:
                self.state_manager.lock()
            except Exception:
                pass

            self.logger.exception(
                "JARVIS startup failed: "
                f"{exc}"
            )

            return False

    # =========================================================
    # STOP
    # =========================================================

    def stop(self) -> None:

        if not self.running:
            return

        self.logger.info(
            "Stopping JARVIS..."
        )

        # Stop NewsService
        if getattr(self, "news", None) is not None:
            try:
                self.news.stop()
            except Exception as exc:
                self.logger.warning(
                    "NewsService stop failed: %s", exc
                )

        # Stop Telegram Bridge first
        if self.telegram is not None:

            try:

                self.telegram.stop()

                self.logger.info(
                    "Telegram Bridge stopped."
                )

            except Exception as exc:

                self.logger.warning(
                    "Telegram Bridge stop failed: "
                    f"{exc}"
                )

        try:

            self.state_manager.shutdown()

        except Exception:
            pass

        # Clean shutdown of the JARVIS-owned Chrome/Selenium session, so
        # no orphaned chromedriver/Chrome process lingers after JARVIS
        # exits (spec requirement: session lifecycle must be managed,
        # not leaked).
        try:
            youtube_controller = getattr(
                getattr(self, "command_router", None), "youtube", None
            )
            if youtube_controller is not None:
                youtube_controller.shutdown()
        except Exception:
            pass

        # Same lifecycle management for the Instagram-owned Chrome/
        # Selenium session, so it never lingers as an orphaned process
        # after JARVIS exits either.
        try:
            instagram_controller = getattr(
                getattr(self, "command_router", None), "instagram", None
            )
            if instagram_controller is not None:
                instagram_controller.shutdown()
        except Exception:
            pass

        self.running = False
        self.authenticated = False

        try:

            self.state_manager.lock()

        except Exception:
            pass

        # Stop Gemini Live if supported.
        if self.gemini is not None:

            try:

                stop_method = getattr(
                    self.gemini,
                    "stop",
                    None,
                )

                if callable(stop_method):
                    stop_method()

            except Exception as exc:

                self.logger.warning(
                    "Gemini Live shutdown failed: "
                    f"{exc}"
                )

        self.logger.info(
            "JARVIS stopped."
        )

    # =========================================================
    # DASHBOARD
    # =========================================================

    def set_dashboard_controller(
        self,
        dashboard_controller: Any,
    ) -> None:

        self.dashboard_controller = (
            dashboard_controller
        )

        self.logger.info(
            "Dashboard controller attached to JARVIS."
        )

    def _record_dashboard_user(
        self,
        text: str,
    ) -> None:

        controller = self.dashboard_controller

        if controller is None:
            return

        text = str(
            text or ""
        ).strip()

        if not text:
            return

        try:

            controller.record_message(
                "user",
                text,
            )

        except Exception as exc:

            self.logger.warning(
                "Dashboard user history update failed: "
                f"{exc}"
            )

    def _record_dashboard_jarvis(
        self,
        text: str,
    ) -> None:

        controller = self.dashboard_controller

        if controller is None:
            return

        text = str(
            text or ""
        ).strip()

        if not text:
            return

        try:

            controller.record_message(
                "jarvis",
                text,
            )

        except Exception as exc:

            self.logger.warning(
                "Dashboard JARVIS history update failed: "
                f"{exc}"
            )

    # =========================================================
    # MEMORY
    # =========================================================

    def remember(
        self,
        key: str,
        value: str,
        category: str = "general",
    ) -> bool:

        if self.memory is None:
            return False

        key = str(
            key or ""
        ).strip()

        value = str(
            value or ""
        ).strip()

        category = str(
            category or "general"
        ).strip()

        if not key or not value:
            return False

        try:

            return bool(
                self.memory.remember(
                    key=key,
                    value=value,
                    category=category,
                )
            )

        except Exception as exc:

            self.logger.exception(
                "Failed to save memory: "
                f"{exc}"
            )

            return False

    def get_memory(
        self,
        key: str,
        default: Optional[str] = None,
    ) -> Optional[str]:

        if self.memory is None:
            return default

        try:

            return self.memory.get_value(
                key,
                default,
            )

        except Exception as exc:

            self.logger.exception(
                "Failed to retrieve memory: "
                f"{exc}"
            )

            return default

    def search_memory(
        self,
        query: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:

        if self.memory is None:
            return []

        query = str(
            query or ""
        ).strip()

        if not query:
            return []

        try:

            result = self.memory.get_relevant_memories(
                query=query,
                limit=limit,
            )

            return (
                result
                if isinstance(result, list)
                else []
            )

        except Exception as exc:

            self.logger.exception(
                "Memory search failed: "
                f"{exc}"
            )

            return []

    def _build_memory_context(
        self,
        query: str,
        limit: int = 8,
    ) -> str:

        if self.memory is None:
            return ""

        memories = self.search_memory(
            query,
            limit=limit,
        )

        if not memories:
            return ""

        lines: list[str] = []

        for memory in memories:

            if not isinstance(
                memory,
                dict,
            ):
                continue

            key = str(
                memory.get(
                    "key",
                    "",
                )
                or ""
            ).strip()

            value = str(
                memory.get(
                    "value",
                    "",
                )
                or ""
            ).strip()

            category = str(
                memory.get(
                    "category",
                    "general",
                )
                or "general"
            ).strip()

            if not key or not value:
                continue

            lines.append(
                f"[{category}] {key}: {value}"
            )

        if not lines:
            return ""

        return (
            "Relevant long-term memory:\n"
            + "\n".join(lines)
        )

    # =========================================================
    # CONVERSATION CONTINUITY
    # =========================================================
    #
    # These two helpers add continuous-conversation support on
    # top of the EXISTING MemoryManager (save_conversation /
    # get_recent_conversations). They do not introduce a second
    # memory system, do not change long-term memory behavior,
    # and never make security/authentication/execution
    # decisions - they only shape what gets sent to the AI.

    def _remember_turn(
        self,
        user_text: str,
        assistant_text: str = "",
    ) -> None:
        """
        Persist one conversational turn using the existing
        MemoryManager, so later turns (including ones that
        followed a deterministic command like "open YouTube")
        remain part of the conversation JARVIS can refer back
        to.

        Safe to call for any handled command, not just AI
        conversation replies. Never raises and never corrupts
        history on failure.
        """

        if self.memory is None:
            return

        user_text = str(
            user_text or ""
        ).strip()

        assistant_text = str(
            assistant_text or ""
        ).strip()

        if not user_text and not assistant_text:
            return

        try:

            if user_text:

                self.memory.save_conversation(
                    role="user",
                    content=user_text,
                )

            if assistant_text:

                self.memory.save_conversation(
                    role="assistant",
                    content=assistant_text,
                )

        except Exception as exc:

            self.logger.warning(
                "Conversation memory save failed: "
                f"{exc}"
            )

    def _recent_conversation_messages(
        self,
        limit: Optional[int] = None,
    ) -> list[dict[str, str]]:
        """
        Retrieve recent conversation turns from the existing
        MemoryManager, formatted as
        [{"role": "user"/"assistant", "content": "..."}],
        oldest first - ready to hand to an AI engine's chat
        history.

        This is the "current conversation context" window
        described for natural continuous conversation. Long-term
        memory (facts/preferences) is handled separately by
        _build_memory_context() and is unaffected by this.
        """

        if self.memory is None:
            return []

        if limit is None:
            limit = MAX_CONTEXT_MESSAGES

        try:
            limit = int(limit)
        except (TypeError, ValueError):
            limit = MAX_CONTEXT_MESSAGES

        if limit <= 0:
            return []

        try:

            raw = self.memory.get_recent_conversations(
                limit=limit
            )

        except Exception as exc:

            self.logger.warning(
                "Recent conversation retrieval failed: "
                f"{exc}"
            )

            return []

        if not isinstance(raw, list):
            return []

        entries = [
            item
            for item in raw
            if isinstance(item, dict)
        ]

        if not entries:
            return []

        # get_recent_conversations() is typically a "most recent
        # N" query, which commonly comes back newest-first. If
        # rows carry an explicit ordering field, trust it instead
        # of guessing; otherwise assume newest-first and reverse
        # so the AI sees the conversation in chronological order.

        order_key = None

        for key in (
            "id",
            "conversation_id",
            "timestamp",
            "created_at",
        ):

            if all(
                key in item
                for item in entries
            ):
                order_key = key
                break

        if order_key is not None:

            try:

                entries = sorted(
                    entries,
                    key=lambda item: item.get(
                        order_key
                    ),
                )

            except Exception:

                entries = list(
                    reversed(entries)
                )

        else:

            entries = list(
                reversed(entries)
            )

        messages: list[dict[str, str]] = []

        for item in entries:

            role = str(
                item.get(
                    "role",
                    "",
                )
                or ""
            ).strip().lower()

            content = str(
                item.get(
                    "content",
                    "",
                )
                or ""
            ).strip()

            if role not in (
                "user",
                "assistant",
            ):
                continue

            if not content:
                continue

            messages.append(
                {
                    "role": role,
                    "content": content,
                }
            )

        return messages

    def forget_memory(
        self,
        memory_id: int,
    ) -> bool:

        if self.memory is None:
            return False

        try:

            return bool(
                self.memory.forget(
                    memory_id
                )
            )

        except Exception as exc:

            self.logger.exception(
                "Failed to delete memory: "
                f"{exc}"
            )

            return False

    def get_memory_summary(
        self,
    ) -> dict[str, Any]:

        if self.memory is None:

            return {
                "available": False,
                "database": "",
                "conversation_count": 0,
                "memory_count": 0,
                "settings_count": 0,
            }

        try:

            summary = self.memory.get_summary()

            if not isinstance(
                summary,
                dict,
            ):
                summary = {}

            return {
                "available": True,
                "database": summary.get(
                    "database",
                    "",
                ),
                "conversation_count": summary.get(
                    "conversation_count",
                    0,
                ),
                "memory_count": summary.get(
                    "memory_count",
                    0,
                ),
                "settings_count": summary.get(
                    "settings_count",
                    0,
                ),
            }

        except Exception as exc:

            self.logger.exception(
                "Memory summary failed: "
                f"{exc}"
            )

            return {
                "available": False,
                "database": "",
                "conversation_count": 0,
                "memory_count": 0,
                "settings_count": 0,
            }

    # =========================================================
    # AUTHENTICATION
    # =========================================================

    def authenticate(
        self,
        verified: Optional[bool] = None,
    ) -> bool:
        """
        Compatibility authentication method.

        Voice-identity verification has been removed from JARVIS.
        The only supported activation path is unlock(verified=True),
        called by the voice layer after it hears the "Hello" wake
        word. This method is kept only so older/external callers
        that still call jarvis.authenticate(...) do not break; it
        performs no voice verification of its own and simply trusts
        an explicitly supplied ``verified`` result. Calling it with
        no arguments always leaves JARVIS locked.
        """

        if not self.running:
            return False

        try:

            authenticated = bool(verified) if verified is not None else False

            self.set_authenticated(
                authenticated
            )

            return authenticated

        except Exception as exc:

            self.logger.exception(
                "Authentication error: "
                f"{exc}"
            )

            self.set_authenticated(
                False
            )

            return False

    def set_authenticated(
        self,
        authenticated: bool,
    ) -> None:

        previous = self.authenticated

        self.authenticated = bool(
            authenticated
        )

        if self.authenticated:

            self.state_manager.unlock()

            self.touch_activity()

            self._auto_lock_event_sent = False

            self.logger.info(
                "JARVIS activated. "
                "State = READY."
            )

            # Emit only when transitioning from locked
            # to ready/active.
            if not previous:

                message = (
                    "JARVIS is now ready."
                )

                self._emit_system_event(
                    "jarvis_unlocked",
                    message,
                    spoken=True,
                    data={
                        "locked": False,
                        "authenticated": True,
                        "requires_wake_word": False,
                        "requires_voice_verification": False,
                    },
                )

                self._record_dashboard_jarvis(
                    message
                )

        else:

            self.state_manager.lock()

            self.logger.info(
                "JARVIS authentication failed/cleared. "
                "State = LOCKED."
            )

    # =========================================================
    # LOCK
    # =========================================================

    def lock(
        self,
        *,
        reason: str = "manual",
        announce: bool = True,
    ) -> None:
        """
        Lock JARVIS.

        Important:

        Locking clears authentication.

        After locking, the voice layer should return to:

            WAITING_FOR_WAKE_WORD

        No voice verification is performed by this method.
        """

        was_authenticated = self.authenticated

        self.authenticated = False

        try:

            self.state_manager.lock()

        except Exception as exc:

            self.logger.warning(
                "State lock failed: "
                f"{exc}"
            )

        self.touch_activity()

        self.logger.info(
            f"JARVIS command system locked. "
            f"Reason = {reason}"
        )

        if announce and (
            was_authenticated
            or reason == "auto"
        ):

            if reason == "auto":

                message = (
                    self.get_auto_lock_message()
                )

                event = "jarvis_auto_locked"

            else:

                message = (
                    f"{self.name} is now locked. "
                    "Just say Jarvis to unlock."
                )

                event = "jarvis_locked"

            self._emit_system_event(
                event,
                message,
                spoken=True,
                data={
                    "locked": True,
                    "authenticated": False,
                    "reason": reason,
                    "requires_wake_word": True,
                    "requires_voice_verification": False,
                },
            )

            self._record_dashboard_jarvis(
                message
            )

    # =========================================================
    # UNLOCK
    # =========================================================

    def unlock(
        self,
        verified: bool,
    ) -> bool:
        """
        Unlock JARVIS after the Jarvis wake word.

        ``verified`` has no default so callers must pass it
        explicitly. Voice verification is no longer used in
        the wake-up flow; the voice layer passes True after
        detecting Jarvis.
        """

        if not self.running:
            return False

        if not verified:

            self.lock(
                reason="verification_failed"
            )

            return False

        self.set_authenticated(
            True
        )

        return True

    # =========================================================
    # ACTIVITY
    # =========================================================

    def touch_activity(self) -> None:
        """
        Update activity timer.

        Uses monotonic time so system clock changes
        cannot break auto-lock timing.
        """

        self.last_activity = time.monotonic()

    def get_inactive_seconds(self) -> float:

        return max(
            0.0,
            time.monotonic()
            - self.last_activity,
        )

    def check_auto_lock(self) -> bool:
        """
        Check inactivity and auto-lock when required.
        """

        if not self.running:
            return False

        if not self.authenticated:
            return False

        if AUTO_LOCK_SECONDS <= 0:
            return False

        elapsed = self.get_inactive_seconds()

        if elapsed >= AUTO_LOCK_SECONDS:

            self.logger.info(
                "JARVIS auto-lock triggered after "
                f"{elapsed:.1f} seconds."
            )

            self.lock(
                reason="auto",
                announce=True,
            )

            self._auto_lock_event_sent = True

            return True

        return False

    def background_check(self) -> None:

        if not self.running:
            return

        try:

            self.check_auto_lock()

        except Exception as exc:

            self.logger.exception(
                "Background check failed: "
                f"{exc}"
            )

        # Friendly companion check-ins (Telegram + local events)
        try:
            self._companion_background_tick()
        except Exception as exc:
            self.logger.warning(
                "Companion tick failed: %s", exc
            )

        # Telegram companion tick
        try:
            if self.telegram is not None and hasattr(
                self.telegram, "companion_tick"
            ):
                self.telegram.companion_tick()
        except Exception as exc:
            self.logger.warning(
                "Telegram companion tick failed: %s", exc
            )

    def _companion_background_tick(self) -> None:
        """Local friendly silence check-ins via system events."""
        try:
            from config import (
                COMPANION_MODE_ENABLED,
                COMPANION_CHECKIN_SECONDS,
                COMPANION_CONCERN_SECONDS,
            )
        except Exception:
            return

        if not COMPANION_MODE_ENABLED:
            return

        if not self.authenticated:
            return

        silent = self.get_inactive_seconds()
        now = time.monotonic()

        if silent >= COMPANION_CONCERN_SECONDS:
            if now - self._last_companion_concern > COMPANION_CONCERN_SECONDS:
                self._last_companion_concern = now
                self._emit_system_event(
                    "companion_concern",
                    "অনেকক্ষণ কথা হয়নি... মন খারাপ নাকি? আমি এখানেই আছি। ❤️",
                    spoken=True,
                )
            return

        if silent >= COMPANION_CHECKIN_SECONDS:
            if now - self._last_companion_checkin > COMPANION_CHECKIN_SECONDS:
                self._last_companion_checkin = now
                self._emit_system_event(
                    "companion_checkin",
                    "কী করছো? কিছু লাগলে বলো। 😄",
                    spoken=True,
                )

    # =========================================================
    # TTS URL SANITIZER
    # =========================================================

    @staticmethod
    def _sanitize_for_tts(text: Any) -> str:
        """Remove raw URLs from spoken responses while keeping normal text."""
        try:
            value = str(text or "").strip()
        except Exception:
            return ""
        if not value:
            return ""

        value = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", value, flags=re.IGNORECASE)
        value = re.sub(r"(?i)\bhttps?://[^\s<>()\"']+", "", value)
        value = re.sub(r"(?i)\bwww\.[^\s<>()\"']+", "", value)
        value = re.sub(r"(?i)\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|ai|app|dev|co|tv|me)(?:/[^\s<>()\"']*)?", "", value)
        value = re.sub(r"[ \t]+", " ", value)
        value = re.sub(r"\s+([,.;:!?।])", r"\1", value)
        value = re.sub(r"([,.;:!?।]){2,}", r"\1", value)
        return value.strip(" \t-–—,;:")

    # =========================================================
    # LANGUAGE
    # =========================================================

    @staticmethod
    def _contains_bengali(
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

    # =========================================================
    # GEMINI LIVE
    # =========================================================

    def _ask_gemini_live(
        self,
        message: str,
        context: str = "",
    ) -> str:

        if self.gemini is None:
            return ""

        message = str(
            message or ""
        ).strip()

        if not message:
            return ""

        try:

            method = getattr(
                self.gemini,
                "ask",
                None,
            )

            if callable(method):

                try:

                    response = method(
                        message,
                        context=context,
                    )

                except TypeError:

                    response = method(
                        message
                    )

                return str(
                    response or ""
                ).strip()

            method = getattr(
                self.gemini,
                "generate",
                None,
            )

            if callable(method):

                try:

                    response = method(
                        message,
                        context=context,
                    )

                except TypeError:

                    response = method(
                        message
                    )

                return str(
                    response or ""
                ).strip()

            method = getattr(
                self.gemini,
                "send_text",
                None,
            )

            if callable(method):

                response = method(
                    message
                )

                return str(
                    response or ""
                ).strip()

        except Exception as exc:

            self.logger.warning(
                "Gemini Live request failed: "
                f"{exc}"
            )

        return ""

    # =========================================================
    # GROQ
    # =========================================================

    def _ask_groq(
        self,
        message: str,
        context: str = "",
        action_result: Optional[
            dict[str, Any]
        ] = None,
    ) -> str:

        if self.ai is None:
            return ""

        message = str(
            message or ""
        ).strip()

        if not message:
            return ""

        memory_context = ""

        if self.authenticated:

            try:

                memory_context = (
                    self._build_memory_context(
                        message
                    )
                )

            except Exception as exc:

                self.logger.warning(
                    "Memory context creation failed: "
                    f"{exc}"
                )

        if memory_context:

            if context:

                context = (
                    f"{context}\n\n"
                    f"{memory_context}"
                )

            else:

                context = memory_context

        # -----------------------------------------------------
        # CONVERSATION CONTINUITY
        # -----------------------------------------------------
        #
        # Recent conversation turns (current-session context),
        # separate from long-term memory above, so follow-up
        # references ("ওখানে", "আরেকটা", "হ্যাঁ", "there",
        # "another one") can be understood naturally.

        conversation_history: list[dict[str, str]] = []

        if self.authenticated:

            try:

                conversation_history = (
                    self._recent_conversation_messages()
                )

            except Exception as exc:

                self.logger.warning(
                    "Recent conversation context failed: "
                    f"{exc}"
                )

        try:

            response = self.ai.ask(
                message,
                context=context,
                action_result=action_result,
                conversation_history=conversation_history,
            )

            return str(
                response or ""
            ).strip()

        except TypeError:

            # Compatibility with an ai_engine that does not yet
            # support conversation_history.

            try:

                response = self.ai.ask(
                    message,
                    context=context,
                    action_result=action_result,
                )

                return str(
                    response or ""
                ).strip()

            except TypeError:

                try:

                    response = self.ai.ask(
                        message
                    )

                    return str(
                        response or ""
                    ).strip()

                except Exception as exc:

                    self.logger.warning(
                        "Groq request failed: "
                        f"{exc}"
                    )

                    return ""

            except Exception as exc:

                self.logger.warning(
                    "Groq request failed: "
                    f"{exc}"
                )

                return ""

        except Exception as exc:

            self.logger.warning(
                "Groq request failed: "
                f"{exc}"
            )

            return ""

    # =========================================================
    # UNIFIED AI BRAIN
    # =========================================================

    def _ask_ollama(
        self,
        message: str,
        context: str = "",
    ) -> str:
        """Local Ollama reply. No API key required.
        Includes recent conversation turns in context so
        history is preserved across provider switches.
        """

        if self.ollama is None:
            return ""

        message = str(message or "").strip()
        if not message:
            return ""

        # Fold recent conversation into context for continuity.
        # OllamaClient does not accept a structured history list,
        # so we serialize turns into the context string.
        ctx_parts: list[str] = []
        base_ctx = str(context or "").strip()
        if base_ctx:
            ctx_parts.append(base_ctx)

        if self.authenticated:
            try:
                history = self._recent_conversation_messages()
                if history:
                    lines: list[str] = []
                    for turn in history:
                        role = (turn.get("role") or "").strip().lower()
                        content = (turn.get("content") or "").strip()
                        if not content:
                            continue
                        label = "User" if role in {"user", "human"} else "JARVIS"
                        lines.append(f"{label}: {content}")
                    if lines:
                        ctx_parts.append(
                            "RECENT CONVERSATION:\n" + "\n".join(lines)
                        )
            except Exception as exc:
                self.logger.warning(
                    f"Ollama conversation context failed: {exc}"
                )

        merged_ctx = "\n\n".join(ctx_parts)

        try:
            response = self.ollama.ask(
                message,
                system=_OLLAMA_SYSTEM_PROMPT,
                context=merged_ctx,
            )
            return str(response or "").strip()
        except Exception as exc:
            self.logger.warning(
                f"Ollama request failed: {type(exc).__name__}: {exc}"
            )
            return ""

    def _ask_gemini_text(
        self,
        message: str,
        context: str = "",
    ) -> str:
        """Ordinary Gemini TEXT chat (not Live audio).
        Respects GEMINI_TEXT_ENABLED. Passes conversation history
        when available so context is preserved if Gemini is re-enabled.
        """
        # Hard gate: never touch the network when text Gemini is off.
        try:
            from config import GEMINI_TEXT_ENABLED
            if not GEMINI_TEXT_ENABLED:
                return ""
        except Exception:
            import os as _os
            if _os.getenv("GEMINI_TEXT_ENABLED", "false").strip().lower() not in {
                "1", "true", "yes", "on"
            }:
                return ""

        try:
            from ai.gemini_client import GeminiClient
            from ai.personality import (
                build_companion_system_prompt,
                infer_mood_hint,
            )
        except Exception:
            return ""

        client = getattr(self, "_gemini_text", None)
        if client is None:
            try:
                client = GeminiClient(logger=self.logger)
                self._gemini_text = client
            except Exception:
                return ""

        if not client.available():
            return ""

        person_ctx = ""
        try:
            from memory.person_memory import PersonMemoryManager
            pm = getattr(self, "_person_memory", None)
            if pm is None:
                pm = PersonMemoryManager()
                self._person_memory = pm
            pm.observe_user_message(message)
            person_ctx = pm.retrieve_context_for_message(message) or ""
        except Exception as _pm_exc:
            self.logger.debug("person memory skip: %s", _pm_exc)

        mem_bits = []
        if context:
            mem_bits.append(context)
        if person_ctx:
            mem_bits.append(person_ctx)
        merged_ctx = "\n\n".join(mem_bits)

        system = build_companion_system_prompt(
            message,
            social_mode="primary",
            mood_hint=infer_mood_hint(message),
            extra_context=merged_ctx,
            memory_context=person_ctx,
        )

        history: list[dict[str, str]] = []
        if self.authenticated:
            try:
                history = self._recent_conversation_messages()
            except Exception:
                history = []

        try:
            return str(
                client.generate(
                    message,
                    system_prompt=system,
                    history=history,
                )
                or ""
            ).strip()
        except Exception as exc:
            self.logger.warning(
                "Gemini text failed: %s",
                type(exc).__name__,
            )
            return ""

    def _ask_brain(
        self,
        message: str,
        context: str = "",
        action_result: Optional[
            dict[str, Any]
        ] = None,
        prefer_live: bool = True,
    ) -> tuple[str, str]:
        """
        Text priority (Phase 2):
          auto / groq  →  Groq then Ollama
          ollama       →  Ollama only
          gemini       →  Gemini text then Groq then Ollama
                          (only when GEMINI_TEXT_ENABLED=true)

        Gemini Live remains optional realtime audio only when
        prefer_live and provider is explicitly live/gemini_live.
        """
        message = str(message or "").strip()
        if not message:
            return "", "none"

        provider = (self._ai_provider or "auto").strip().lower()
        force_ollama = provider in {"ollama", "local"}
        force_groq = provider in {"groq", "cloud", "auto", "hybrid"}
        force_gemini = provider in {"gemini", "google"}

        # Gemini text is opt-in via config / env.
        gemini_text_enabled = False
        try:
            from config import GEMINI_TEXT_ENABLED
            gemini_text_enabled = bool(GEMINI_TEXT_ENABLED)
        except Exception:
            import os as _os
            gemini_text_enabled = (
                _os.getenv("GEMINI_TEXT_ENABLED", "false")
                .strip()
                .lower()
                in {"1", "true", "yes", "on"}
            )

        # Optional Live audio path (not part of text priority chain)
        if (
            prefer_live
            and not force_ollama
            and self.gemini is not None
            and provider in {"live", "gemini_live"}
        ):
            response = self._ask_gemini_live(
                message,
                context=context,
            )
            if response:
                return response, "gemini_live"

        def _try_gemini() -> tuple[str, str]:
            if not gemini_text_enabled:
                return "", ""
            r = self._ask_gemini_text(message, context=context)
            return (r, "gemini") if r else ("", "")

        def _try_groq() -> tuple[str, str]:
            r = self._ask_groq(
                message,
                context=context,
                action_result=action_result,
            )
            return (r, "groq") if r else ("", "")

        def _try_ollama() -> tuple[str, str]:
            r = self._ask_ollama(message, context=context)
            return (r, "ollama") if r else ("", "")

        if force_ollama:
            # Local only — do not touch cloud providers.
            order = (_try_ollama,)
        elif force_gemini and gemini_text_enabled:
            order = (_try_gemini, _try_groq, _try_ollama)
        else:
            # auto / groq / hybrid / cloud / anything else
            # Gemini text is intentionally omitted unless forced+enabled.
            order = (_try_groq, _try_ollama)

        last_error_source = "none"
        for fn in order:
            response, source = fn()
            if source:
                last_error_source = source
            if response:
                try:
                    from ai.response_guard import guard_response
                    response = guard_response(response)
                except Exception:
                    pass
                if response:
                    return response, source

        return "", last_error_source or "none"

    # =========================================================
    # AUTHENTICATED AI
    # =========================================================

    def ask_ai(
        self,
        message: str,
    ) -> str:

        if not self.running:
            return ""

        if not self.authenticated:
            return ""

        message = str(
            message or ""
        ).strip()

        if not message:
            return ""

        self.touch_activity()

        response, source = self._ask_brain(
            message,
            prefer_live=True,
        )

        if source:

            self.logger.info(
                f"AI response source: {source}"
            )

        return response

    def generate_ai_response(
        self,
        message: str,
    ) -> str:

        return self.ask_ai(
            message
        )

    # =========================================================
    # REALTIME QUERY DETECTION
    # =========================================================

    def _is_small_talk(
        self,
        command: str,
    ) -> bool:
        """True for greetings / wellbeing chat — never needs live web search."""

        text = str(command or "").strip()
        if not text:
            return False

        # Normalize whitespace; keep Bangla as-is (casefold only helps Latin).
        normalized = re.sub(r"\s+", " ", text).strip().casefold()
        compact = re.sub(r"[?!।.,…]+$", "", normalized).strip()

        small_talk_exact = {
            # English
            "hi", "hello", "hey", "yo",
            "how are you", "how are you doing", "how're you",
            "how r you", "how are u", "how r u",
            "how's it going", "hows it going", "how's everything",
            "what's up", "whats up", "sup",
            "what are you doing", "what r you doing", "what you doing",
            "good morning", "good afternoon", "good evening", "good night",
            "thank you", "thanks", "thx", "bye", "goodbye", "see you",
            # Bangla / mixed
            "হ্যালো", "হাই", "হেই", "সালাম", "আসসালামু আলাইকুম",
            "কেমন আছো", "কেমন আছ", "কেমন আছেন", "কেমন আছিস",
            "কেমন আছো তুমি", "তুমি কেমন আছো", "তুমি কেমন আছ",
            "আপনি কেমন আছেন", "কেমন চলছে", "কি অবস্থা", "কী অবস্থা",
            "কি করো", "কী করো", "কি করছ", "কী করছ", "কি করছো", "কী করছো",
            "কি করছেন", "কী করছেন", "কি করছিস", "কী করছিস",
            "তুমি কি করো", "তুমি কী করো", "তুমি কি করছো", "তুমি কী করছো",
            "সব ঠিক আছে", "ঠিক আছে", "ধন্যবাদ", "শুভ সকাল",
            "শুভ দুপুর", "শুভ সন্ধ্যা", "শুভ রাত্রি",
            "বাই", "বিদায়", "বিদায়",
        }

        if compact in small_talk_exact:
            return True

        # Short wellbeing patterns (2–5 tokens) that should stay conversational.
        small_talk_patterns = [
            r"^(?:তুমি|আপনি|boss)?\s*কেমন\s*(?:আছো|আছ|আছেন|আছিস)?\s*$",
            r"^(?:তুমি|আপনি)?\s*ক[িী]\s*কর(?:ো|ছো|ছ|ছেন|ছিস)?\s*$",
            r"^how\s+are\s+(?:you|u|ya)(?:\s+doing)?\s*$",
            r"^what(?:'s|s|\s+are|\s+r)?\s+(?:you|u)\s+doing\s*$",
            r"^what(?:'s|s|\s+is)\s+up\s*$",
            r"^(?:good\s+)?(?:morning|afternoon|evening|night)\s*(?:boss)?\s*$",
        ]
        for pat in small_talk_patterns:
            if re.search(pat, compact, re.IGNORECASE):
                return True

        return False

    def _is_local_clock_query(
        self,
        command: str,
    ) -> bool:
        """True for pure local time / date / weekday questions."""
        text = str(command or "").strip()
        if not text or len(text) > 60:
            return False
        # Prefer the router's detector when available.
        try:
            if self.command_router is not None:
                detector = getattr(
                    self.command_router,
                    "_detect_local_clock_query",
                    None,
                )
                if callable(detector) and detector(text):
                    return True
        except Exception:
            pass
        # Lightweight fallback patterns (Bangla + English).
        patterns = [
            r"কয়টা\s*বাজে", r"কয়টা\s*বাজছে", r"এখন\s*কয়টা",
            r"এখন\s*সময়", r"সময়\s*কত", r"কত\s*টা\s*বাজে",
            r"আজকে?\s*কয়\s*তারিখ", r"কয়\s*তারিখ", r"আজকের?\s*তারিখ",
            r"আজকে?\s*ক[িী]\s*বার", r"ক[িী]\s*বার",
            r"\bwhat\s+time\s+is\s+it\b", r"\bwhat(?:'s|s|\s+is)?\s+the\s+time\b",
            r"\bwhat(?:'s|s|\s+is)?\s+the\s+date\b", r"\btoday(?:'s)?\s+date\b",
            r"\bwhat\s+day\s+is\s+it\b",
        ]
        lowered = text.casefold()
        return any(re.search(p, lowered, re.IGNORECASE) for p in patterns)

    def _is_realtime_query(
        self,
        command: str,
    ) -> bool:
        """Return True when a command needs current web information."""

        text = str(command or "").strip()
        if not text:
            return False

        # Casual chat / greetings must never open Google or hit Tavily.
        if self._is_small_talk(text):
            return False

        # Local clock (time/date/day) is answered from system time — not web.
        if self._is_local_clock_query(text):
            return False

        # Let the browser controller contribute its own detector when available.
        if self.browser is not None:
            try:
                detector = getattr(self.browser, "is_realtime_query", None)
                if callable(detector) and detector(text):
                    return True
            except Exception:
                pass

        english_patterns = [
            r"\bcurrent\b", r"\bcurrently\b", r"\bright now\b",
            r"\btoday\b", r"\blatest\b",
            r"\brecent\b", r"\bnews\b", r"\bweather\b",
            r"\btemperature\b", r"\bprice\b", r"\brate\b",
            r"\bscore\b", r"\branking\b", r"\bversion\b",
            r"\bupdate\b", r"\bwho is\b", r"\bwhat is\b",
            r"\bwhat happened\b", r"\bhow much\b", r"\bhow many\b",
            r"\bwhen is\b", r"\bwhere is\b", r"\bwho won\b",
            r"\bprime minister\b", r"\bpresident\b",
            # Bare "\bnow\b" removed — too broad for chat like "now tell me".
        ]

        # Note: bare question words (কি/কেমন/কে/…) alone are NOT realtime.
        # Informational intent needs a current-info cue (আজ, খবর, দাম, …).
        # Pure clock phrases (এখন কয়টা, আজকে কয় তারিখ) are filtered above.
        bengali_patterns = [
            r"বর্তমান", r"এখন\b",
            r"আজ\b", r"আজকে", r"কাল\b", r"সর্বশেষ", r"সাম্প্রতিক",
            r"খবর", r"আবহাওয়া", r"আবহাওয়া", r"তাপমাত্রা",
            r"দাম", r"মূল্য", r"স্কোর", r"ফলাফল", r"রেট",
            r"র‍্যাঙ্কিং", r"সংস্করণ", r"আপডেট", r"কে জিতেছে",
            r"কি হয়েছে", r"কী হয়েছে", r"কী হয়েছে", r"কি হয়েছে",
            r"কে এখন", r"কত টাকা", r"কত দাম",
            r"প্রধানমন্ত্রী", r"রাষ্ট্রপতি",
        ]

        # Google STT may phonetic-spell English into Bangla script.
        phonetic_patterns = [
            r"হু ইজ", r"হোয়াট ইজ", r"হোয়াট আর", r"হোয়ার ইজ",
            r"হোয়েন ইজ", r"হাউ মেনি", r"হাউ মাচ",
            r"প্রাইম মিনিস্টার", r"প্রেসিডেন্ট", r"লেটেস্ট",
            r"কারেন্ট", r"নিউজ", r"ওয়েদার", r"টেম্পারেচার",
            r"প্রাইস", r"স্কোর", r"র‍্যাঙ্কিং", r"ভার্সন",
            # "হাউ ইজ" removed — matches "how is" small talk via STT.
        ]

        lowered = text.lower()
        if any(re.search(p, lowered, re.IGNORECASE) for p in english_patterns):
            return True
        if any(re.search(p, text, re.IGNORECASE) for p in bengali_patterns):
            return True
        if any(re.search(p, text, re.IGNORECASE) for p in phonetic_patterns):
            return True

        # A natural-language question with enough words is a useful fallback
        # only when it is not pure small talk (already filtered above).
        if ("?" in text or "？" in text) and len(text.split()) >= 4:
            return True

        return False

    # Backward-compatible name used by older callers.
    def _is_informative_query(
        self,
        command: str,
    ) -> bool:
        return self._is_realtime_query(command)

    # =========================================================
    # WEB SEARCH
    # =========================================================

    def _safe_text(
        self,
        value: Any,
        max_length: int = 2000,
    ) -> str:
        """Coerce a value to a trimmed, length-capped string."""

        try:
            text = str(value or "").strip()
        except Exception:
            return ""

        if max_length and len(text) > max_length:
            text = text[:max_length].rstrip()

        return text

    def _build_context_from_search_result(
        self,
        data: dict[str, Any],
    ) -> str:
        """Turn a Tavily/browser search payload into a compact text context."""

        if not isinstance(data, dict):
            return ""

        parts: list[str] = []

        answer = self._safe_text(data.get("answer", ""), 2500)
        if answer:
            parts.append("DIRECT WEB ANSWER:\n" + answer)

        results = data.get("results", [])
        if isinstance(results, list):
            for item in results:
                if not isinstance(item, dict):
                    continue

                title = self._safe_text(item.get("title", ""), 200)
                content = self._safe_text(item.get("content", ""), 1200)
                url = self._safe_text(item.get("url", ""), 300)

                if not (title or content or url):
                    continue

                snippet_lines = []
                if title:
                    snippet_lines.append(title)
                if content:
                    snippet_lines.append(content)
                if url:
                    snippet_lines.append(f"Source: {url}")

                parts.append("\n".join(snippet_lines))

        context_text = data.get("context", "")
        if isinstance(context_text, str) and context_text.strip():
            parts.append(context_text.strip())

        return "\n\n".join(parts).strip()

    def _perform_realtime_search(
        self,
        command: str,
    ) -> dict[str, Any]:
        """Search the live web using Tavily, then fall back to BrowserController."""

        query = str(command or "").strip()
        base = {
            "success": False,
            "action": "realtime_search",
            "query": query,
            "results": [],
            "context": "",
        }

        if not query:
            base["error_type"] = "empty_query"
            return base

        # -----------------------------------------------------
        # TAVILY PRIMARY
        # -----------------------------------------------------
        if self.tavily_api_key:
            try:
                payload = {
                    "api_key": self.tavily_api_key,
                    "query": query,
                    "search_depth": self.tavily_search_depth,
                    "topic": "general",
                    "max_results": self.tavily_max_results,
                    "include_answer": True,
                    "include_raw_content": False,
                    "include_images": False,
                }

                self.logger.info(
                    "Tavily realtime search: %s", query
                )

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

                if isinstance(data, dict):
                    context = self._build_context_from_search_result(data)
                    answer = self._safe_text(data.get("answer", ""), 2500)
                    results = data.get("results", [])

                    if context or answer or results:
                        if answer and "DIRECT WEB ANSWER:" not in context:
                            context = (
                                "DIRECT WEB ANSWER:\n" + answer
                                + (("\n\n" + context) if context else "")
                            )

                        return {
                            "success": True,
                            "action": "realtime_search",
                            "query": query,
                            "results": results if isinstance(results, list) else [],
                            "context": context[:10000],
                            "answer": answer,
                            "search_method": "tavily",
                            "provider": "tavily",
                        }

                self.logger.warning(
                    "Tavily returned no usable information for: %s", query
                )

            except requests.RequestException as exc:
                self.logger.warning(
                    "Tavily request failed: %s", exc
                )
                base["tavily_error"] = f"{type(exc).__name__}: {exc}"
            except (ValueError, TypeError) as exc:
                self.logger.warning(
                    "Tavily response parsing failed: %s", exc
                )
                base["tavily_error"] = f"{type(exc).__name__}: {exc}"
            except Exception as exc:
                self.logger.warning(
                    "Unexpected Tavily error: %s", exc
                )
                base["tavily_error"] = f"{type(exc).__name__}: {exc}"
        else:
            self.logger.warning(
                "TAVILY_API_KEY is not configured; using browser fallback."
            )
            base["error_type"] = "tavily_api_key_missing"

        # -----------------------------------------------------
        # BROWSER FALLBACK
        # -----------------------------------------------------
        if self.browser is not None:
            methods = (
                "search_with_context",
                "get_ai_context",
                "web_search",
                "search",
            )

            last_error = base.get("tavily_error", "")

            for method_name in methods:
                method = getattr(self.browser, method_name, None)
                if not callable(method):
                    continue

                try:
                    self.logger.info(
                        "Browser fallback search method: %s", method_name
                    )

                    if method_name == "search":
                        try:
                            result = method(query, open_browser=False)
                        except TypeError:
                            result = method(query)
                    elif method_name == "get_ai_context":
                        try:
                            result = method(query)
                        except TypeError:
                            result = method(query, 5)
                    else:
                        result = method(query)

                    if isinstance(result, str):
                        context = result.strip()
                        if context:
                            return {
                                "success": True,
                                "action": "realtime_search",
                                "query": query,
                                "results": [],
                                "context": context[:10000],
                                "search_method": method_name,
                                "provider": "browser_fallback",
                            }
                        continue

                    if isinstance(result, dict):
                        normalized = dict(result)
                        context = self._build_context_from_search_result(normalized)
                        status = str(normalized.get("status", "") or "").lower()
                        success = bool(normalized.get("success", False))
                        if status in {"success", "ok", "completed"}:
                            success = True

                        results = normalized.get("results", [])
                        if context or (success and results):
                            normalized.update({
                                "success": True,
                                "action": "realtime_search",
                                "query": query,
                                "context": context,
                                "search_method": method_name,
                                "provider": "browser_fallback",
                            })
                            return normalized

                        last_error = str(
                            normalized.get(
                                "message",
                                normalized.get("error", "empty_search_result"),
                            )
                        )

                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    self.logger.warning(
                        "%s fallback search failed: %s",
                        method_name,
                        last_error,
                    )

            base["error_type"] = "search_failed"
            base["error"] = last_error
            return base

        base["error_type"] = base.get("error_type", "search_failed")
        base["error"] = base.get(
            "tavily_error",
            "No Tavily API key and no browser search controller available.",
        )
        return base

    # =========================================================
    # REALTIME ANSWER
    # =========================================================

    def _answer_realtime(
        self,
        command: str,
    ) -> dict[str, Any]:

        if not self.authenticated:

            return {
                "success": False,
                "action": "realtime_answer",
                "query": command,
                "source": "security",
                "handled": True,
                "error_type":
                    "not_authenticated",
            }

        search_result = (
            self._perform_realtime_search(
                command
            )
        )

        if not search_result.get(
            "success",
            False,
        ):

            response, source = self._ask_brain(
                command,
                prefer_live=True,
            )

            if response:

                return {
                    "success": True,
                    "action": "realtime_answer",
                    "query": command,
                    "response": response,
                    "message": response,
                    "source": source,
                    "handled": True,
                    "spoken_by_ai": True,
                    "response_source": source,
                }

            return {
                "success": False,
                "action": "realtime_answer",
                "query": command,
                "source": "web",
                "handled": True,
                "error_type": search_result.get(
                    "error_type",
                    "search_failed",
                ),
            }

        context = str(
            search_result.get(
                "context",
                "",
            )
            or ""
        ).strip()

        if (
            not context
            and self.browser is not None
        ):

            try:

                builder = getattr(
                    self.browser,
                    "build_search_context",
                    None,
                )

                if callable(builder):

                    context = str(
                        builder(
                            search_result
                        )
                        or ""
                    ).strip()

            except Exception:
                context = ""

        if not context:

            response, source = self._ask_brain(
                command,
                prefer_live=True,
            )

            if response:

                return {
                    "success": True,
                    "action": "realtime_answer",
                    "query": command,
                    "response": response,
                    "message": response,
                    "source": source,
                    "handled": True,
                    "spoken_by_ai": True,
                    "response_source": source,
                }

            return {
                "success": False,
                "action": "realtime_answer",
                "query": command,
                "source": "web",
                "handled": True,
                "error_type":
                    "empty_web_context",
            }

        system_context = (
            "You are JARVIS, a helpful personal AI assistant.\n"
            "Answer the user's question using the supplied "
            "live web information.\n"
            "Prefer the newest information in the web context.\n"
            "Do not invent facts that are not supported by "
            "the provided context.\n"
            "Answer naturally and concisely.\n"
            "If the user speaks Bengali, answer in Bengali.\n"
            "If the user speaks English, answer in English.\n\n"
            "LIVE WEB INFORMATION:\n"
            f"{context}"
        )

        response = ""
        source = "none"

        if self.gemini is not None:

            response = self._ask_gemini_live(
                command,
                context=system_context,
            )

            if response:
                source = "web+gemini_live"

        if not response:

            response = self._ask_groq(
                command,
                context=system_context,
            )

            if response:
                source = "web+groq"

        if not response:

            return {
                "success": False,
                "action": "realtime_answer",
                "query": command,
                "source": "web+ai",
                "handled": True,
                "error_type":
                    "ai_unavailable",
            }

        return {
            "success": True,
            "action": "realtime_answer",
            "query": command,
            "response": response,
            "message": response,
            "source": source,
            "handled": True,
            "spoken_by_ai": True,
            "response_source": source,
            "web_context_available": True,
        }

    # =========================================================
    # NATURAL ACTION RESPONSE
    # =========================================================

    def _naturalize_result(
        self,
        command: str,
        result: Any,
    ) -> dict[str, Any]:

        if result is None:

            internal_result = {
                "success": False,
                "action": "no_result",
                "handled": True,
            }

        elif isinstance(
            result,
            dict,
        ):

            internal_result = dict(
                result
            )

        else:

            internal_result = {
                "success": bool(result),
                "action": "conversation",
                "internal_result": str(result),
                "handled": True,
            }

        action = str(
            internal_result.get(
                "action",
                "",
            )
            or ""
        ).lower()

        security_actions = {
            "locked_command_blocked",
            "authentication_failed",
            "voice_verification_failed",
            "not_authenticated",
        }

        if action in security_actions:

            fallback = (
                self._fallback_action_response(
                    command,
                    internal_result,
                )
            )

            internal_result["message"] = fallback
            internal_result["spoken_by_ai"] = False
            internal_result["response_source"] = "security"

            return internal_result

        existing_message = str(
            internal_result.get(
                "message",
                "",
            )
            or ""
        ).strip()

        if existing_message:

            internal_result["message"] = self._sanitize_for_tts(existing_message)

            internal_result[
                "spoken_by_ai"
            ] = bool(
                internal_result.get(
                    "spoken_by_ai",
                    False,
                )
            )

            return internal_result

        if action == "realtime_answer":

            response = str(
                internal_result.get(
                    "response",
                    "",
                )
                or ""
            ).strip()

            if response:

                internal_result[
                    "message"
                ] = self._sanitize_for_tts(response)

                internal_result[
                    "spoken_by_ai"
                ] = bool(internal_result["message"])

                if not internal_result.get(
                    "response_source"
                ):

                    internal_result[
                        "response_source"
                    ] = internal_result.get(
                        "source",
                        "realtime",
                    )

                return internal_result

        # -----------------------------------------------------
        # DETERMINISTIC RESPONSE (NO AI CALL)
        # -----------------------------------------------------
        #
        # Every result reaching this point is a deterministic
        # CommandRouter action (open/close/minimize/youtube/
        # dashboard/system/etc) - NOT a conversation query. Those
        # already returned earlier, above.
        #
        # Deterministic actions get a deterministic, template-based
        # spoken response. Do NOT call _ask_brain()/Groq here: that
        # was previously happening for every single handled command
        # (e.g. "open chrome", "close chrome") and is what was
        # burning through the daily Groq token budget on ordinary
        # PC/browser/YouTube commands that never needed AI at all.
        #
        # Whether the action succeeded or failed is already known
        # (internal_result["success"]) - the template response below
        # reflects that truthfully. It is never generated or
        # overridden by the AI layer.

        response = self._fallback_action_response(
            command,
            internal_result,
        )

        internal_result[
            "response_source"
        ] = "template"

        internal_result["message"] = response

        internal_result[
            "spoken_by_ai"
        ] = bool(response)

        return internal_result

    # =========================================================
    # URL / DOMAIN DETECTION
    # =========================================================
    #
    # ROOT CAUSE (see Instagram routing audit): _fallback_action_
    # response() below calls self._is_url_or_domain(...) so it never
    # speaks a raw URL to the user, but that method only ever existed
    # on CommandRouter (commands/command_router.py), not on Jarvis -
    # so any "open"/"open_website" result reaching this fallback
    # raised AttributeError: 'Jarvis' object has no attribute
    # '_is_url_or_domain'.
    #
    # Fix: delegate to CommandRouter's existing implementation (the
    # single source of truth for this check, already used throughout
    # command_router.py) instead of duplicating its regex logic here.
    # A minimal inline fallback covers the unlikely case where
    # command_router isn't available, so behavior is identical either
    # way and no raw URL is ever spoken by TTS.

    def _is_url_or_domain(
        self,
        value: str,
    ) -> bool:

        router = getattr(
            self,
            "command_router",
            None,
        )

        if router is not None:

            try:

                return bool(
                    router._is_url_or_domain(
                        value
                    )
                )

            except Exception as exc:

                self.logger.debug(
                    "CommandRouter._is_url_or_domain delegate "
                    "failed (%s); using inline fallback.",
                    exc,
                )

        text = str(
            value or ""
        ).strip()

        if not text:
            return False

        return bool(
            re.match(
                r"^https?://",
                text,
                flags=re.IGNORECASE,
            )
        ) or bool(
            re.match(
                r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:[/:?#].*)?$",
                text,
                flags=re.IGNORECASE,
            )
        )

    # =========================================================
    # FALLBACK RESPONSE
    # =========================================================

    def _fallback_action_response(
        self,
        command: str,
        result: dict[str, Any],
    ) -> str:

        success = bool(
            result.get(
                "success",
                False,
            )
        )

        action = str(
            result.get(
                "action",
                "",
            )
            or ""
        ).lower()

        target = str(
            result.get(
                "target",
                "",
            )
            or ""
        ).strip()

        if not target:

            target = str(
                result.get(
                    "name",
                    "",
                )
                or ""
            ).strip()

        bengali = self._contains_bengali(
            command
        )

        if action == "locked_command_blocked":

            return (
                "প্রথমে আমাকে আনলক করতে হবে।"
                if bengali
                else
                "I need to be unlocked first."
            )

        if action in {
            "authentication_failed",
            "voice_verification_failed",
            "not_authenticated",
        }:

            return (
                "ভয়েস যাচাই সফল হয়নি।"
                if bengali
                else
                "Voice verification was not successful."
            )

        # =====================================================
        # OPEN / OPEN WEBSITE
        # =====================================================
        #
        # IMPORTANT:
        # Never speak raw URLs.
        #
        # Browser/router may return a URL in result["target"],
        # but TTS should receive a human-friendly message instead.
        #
        # Examples:
        #   https://www.google.com/search?q=...
        #       -> "গুগলে সার্চ করে দিয়েছি।"
        #
        #   https://youtube.com/...
        #       -> "ইউটিউব খুলে দিয়েছি।"
        #
        #   https://github.com/...
        #       -> "গিটহাব খুলে দিয়েছি।"
        #
        #   any other URL
        #       -> "ওয়েবসাইটটি খুলে দিয়েছি।"

        if action in {
            "open",
            "open_website",
        }:

            if success:

                # Prefer explicit finder_source when Google was only a fallback
                finder_source = str(
                    result.get("finder_source") or ""
                ).lower()
                resolved_url = str(
                    result.get("resolved_url")
                    or result.get("url")
                    or target
                    or ""
                ).strip().lower()

                # -------------------------------------------------
                # Raw URL/domain detection
                # -------------------------------------------------

                if self._is_url_or_domain(
                    target
                ) or resolved_url:

                    normalized_target = (
                        (resolved_url or target)
                        .strip()
                        .lower()
                    )

                    # Google search URL (true search fallback only)
                    if (
                        finder_source == "google_search_fallback"
                        or "google.com/search" in normalized_target
                        or normalized_target.startswith(
                            "https://www.google.com/search"
                        )
                        or normalized_target.startswith(
                            "https://google.com/search"
                        )
                    ):

                        return (
                            "গুগলে সার্চ করে দিয়েছি।"
                            if bengali
                            else
                            "I searched Google for you."
                        )

                    # YouTube
                    if (
                        "youtube.com" in normalized_target
                        or
                        "youtu.be" in normalized_target
                    ):

                        return (
                            "ইউটিউব খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened YouTube."
                        )

                    # GitHub
                    if "github.com" in normalized_target:

                        return (
                            "গিটহাব খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened GitHub."
                        )

                    # Facebook
                    if "facebook.com" in normalized_target:

                        return (
                            "ফেসবুক খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened Facebook."
                        )

                    # Instagram
                    if "instagram.com" in normalized_target:

                        return (
                            "ইনস্টাগ্রাম খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened Instagram."
                        )

                    # Gmail
                    if (
                        "gmail.com" in normalized_target
                        or
                        "mail.google.com" in normalized_target
                    ):

                        return (
                            "জিমেইল খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened Gmail."
                        )

                    # Canva
                    if "canva.com" in normalized_target:

                        return (
                            "ক্যানভা খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened Canva."
                        )

                    # Pinterest
                    if "pinterest.com" in normalized_target:

                        return (
                            "পিন্টারেস্ট খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened Pinterest."
                        )

                    # Hostinger
                    if "hostinger.com" in normalized_target:

                        return (
                            "হোস্টিংগার খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened Hostinger."
                        )

                    # Grok / xAI
                    if (
                        "grok.x.ai" in normalized_target
                        or "x.ai" in normalized_target
                    ):

                        return (
                            "Grok খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened Grok."
                        )

                    # MovieBox
                    if "moviebox" in normalized_target:

                        return (
                            "MovieBox খুলে দিয়েছি।"
                            if bengali
                            else
                            "I opened MovieBox."
                        )

                    # -------------------------------------------------
                    # Any other URL
                    # -------------------------------------------------

                    return (
                        "ওয়েবসাইটটি খুলে দিয়েছি।"
                        if bengali
                        else
                        "I opened the website."
                    )

                # -------------------------------------------------
                # Non-URL target
                # -------------------------------------------------

                return (
                    f"{target} খুলে দিয়েছি।"
                    if bengali
                    else
                    f"I opened {target}."
                )

            # -----------------------------------------------------
            # OPEN FAILED
            # -----------------------------------------------------

            if self._is_url_or_domain(
                target
            ):

                return (
                    "দুঃখিত, ওয়েবসাইটটি খোলা যায়নি।"
                    if bengali
                    else
                    "Sorry, I couldn't open the website."
                )

            return (
                f"দুঃখিত, {target} খুঁজে পাইনি।"
                if bengali
                else
                f"Sorry, I couldn't find {target}."
            )

        if action == "close":

            if success:

                return (
                    f"{target} বন্ধ করে দিয়েছি।"
                    if bengali
                    else
                    f"I closed {target}."
                )

            return (
                f"{target} বন্ধ করা যায়নি।"
                if bengali
                else
                f"I couldn't close {target}."
            )

        if action == "minimize":

            if success:

                return (
                    f"{target} মিনিমাইজ করে দিয়েছি।"
                    if bengali
                    else
                    f"I minimized {target}."
                )

            return (
                f"{target} মিনিমাইজ করা যায়নি।"
                if bengali
                else
                f"I couldn't minimize {target}."
            )

        if action == "greeting":
            # Always speak a short reply. Previously this returned ""
            # and the router marked greeting as handled, so the user
            # heard nothing for "হ্যালো" / "কি করছো".
            cmd_l = re.sub(r"\s+", " ", str(command or "").strip()).casefold()
            wellbeing = any(
                phrase in cmd_l
                for phrase in (
                    "how are you",
                    "how's it going",
                    "what's up",
                    "whats up",
                    "কেমন আছো",
                    "কেমন আছ",
                    "কেমন আছেন",
                    "কেমন আছিস",
                    "কেমন চলছে",
                    "কি অবস্থা",
                    "কী অবস্থা",
                )
            )
            activity = any(
                phrase in cmd_l
                for phrase in (
                    "what are you doing",
                    "what r you doing",
                    "কি করো",
                    "কী করো",
                    "কি করছো",
                    "কী করছো",
                    "কি করছ",
                    "কী করছ",
                    "কি করছেন",
                    "কী করছেন",
                    "কি করছিস",
                    "কী করছিস",
                )
            )
            if activity:
                if bengali:
                    return random.choice([
                        "তোমার জন্যই এখানে আছি, কমান্ডের অপেক্ষায়।",
                        "শুধু তোমার কথা শুনছি। বলো কী করতে হবে।",
                        "এখনো অনলাইন আছি—কী করা দরকার?",
                        "কিছু করছি না, তোমার জন্য রেডি।",
                    ])
                return random.choice([
                    "Just here waiting for your next command.",
                    "Listening — what do you need?",
                    "Nothing much, standing by for you.",
                    "Online and ready. What should I do?",
                ])
            if wellbeing:
                if bengali:
                    return random.choice([
                        "ভালো আছি! তুমি কেমন আছো?",
                        "সব ঠিক আছে। তোমার কী খবর?",
                        "আমি ফাইন—তুমি কেমন?",
                        "দারুণ আছি। তোমার কেমন লাগছে?",
                    ])
                return random.choice([
                    "I'm doing well — how about you?",
                    "All good here. What's up with you?",
                    "Feeling fine. How are you?",
                    "Great, thanks for asking. You?",
                ])
            # Pure hello / hi
            if bengali:
                return random.choice([
                    "হ্যাঁ, বলো!",
                    "হ্যালো! কী করতে পারি?",
                    "হই, আমি শুনছি।",
                    "হ্যালো আশিক, বলো।",
                ])
            return random.choice([
                "Hey! What can I do for you?",
                "Hi — I'm listening.",
                "Hello! Go ahead.",
                "Hey there. What's up?",
            ])

        if action == "time":

            return datetime.now().strftime(
                "এখন সময় %I:%M %p।"
                if bengali
                else
                "The current time is %I:%M %p."
            )

        if action == "date":
            now = datetime.now()
            if bengali:
                bangla_weekdays = (
                    "সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার",
                    "শুক্রবার", "শনিবার", "রবিবার",
                )
                bangla_months = (
                    "জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল",
                    "মে", "জুন", "জুলাই", "আগস্ট",
                    "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর",
                )
                # Monday=0 … Sunday=6
                day_name = bangla_weekdays[now.weekday()]
                month_name = bangla_months[now.month - 1]
                return f"আজ {day_name}, {now.day} {month_name} {now.year}।"
            return now.strftime("Today is %A, %d %B %Y.")

        if action == "day":
            now = datetime.now()
            if bengali:
                bangla_weekdays = (
                    "সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার",
                    "শুক্রবার", "শনিবার", "রবিবার",
                )
                return f"আজ {bangla_weekdays[now.weekday()]}।"
            return now.strftime("Today is %A.")

        if action == "open_dashboard":

            if success:

                return (
                    "ড্যাশবোর্ড খুলে দিয়েছি।"
                    if bengali
                    else
                    "I opened the dashboard."
                )

            return (
                "ড্যাশবোর্ড খোলা যায়নি।"
                if bengali
                else
                "I couldn't open the dashboard."
            )

        # =====================================================
        # YOUTUBE
        # =====================================================
        #
        # Every YouTube action used to fall straight through to
        # the generic "কাজটি সম্পন্ন হয়েছে।" / "Sorry, I couldn't
        # complete that." below, regardless of what actually
        # happened. That is exactly what made the assistant sound
        # like it was lying: a successful search and a failed
        # "play the fifth video" (index out of range) produced the
        # exact same spoken response.
        #
        # This block reports the real, specific outcome for every
        # YouTube action instead, using the structured result the
        # deterministic YouTubeController/CommandRouter layer
        # already computed - it never guesses or fabricates.

        if result.get("source") == "youtube":

            return self._youtube_action_response(
                result,
                bengali=bengali,
            )

        # =====================================================
        # INSTAGRAM
        # =====================================================
        #
        # Per the Instagram integration spec, the controller itself
        # returns a structured, specific "message" describing exactly
        # what happened (e.g. "Instagram Reel liked.", "Already liked;
        # no action taken.", "কী comment করব?"). JARVIS speaks that
        # message directly instead of a separate hard-coded per-action
        # script like the YouTube block above - this keeps behavior in
        # one place (InstagramController) and avoids two systems ever
        # disagreeing about what actually happened. A handful of
        # well-known error types still get a clearer, friendlier line
        # than the raw error_type would read as.

        if result.get("source") == "instagram":

            return self._instagram_action_response(
                result,
                bengali=bengali,
            )

        if not success:

            return (
                "দুঃখিত, কাজটি সম্পন্ন করা যায়নি।"
                if bengali
                else
                "Sorry, I couldn't complete that."
            )

        return (
            "কাজটি সম্পন্ন হয়েছে।"
            if bengali
            else
            "Done."
        )

    # =========================================================
    # INSTAGRAM RESPONSE
    # =========================================================

    def _instagram_action_response(
        self,
        result: dict[str, Any],
        bengali: bool,
    ) -> str:
        """
        Build a truthful, specific spoken response for an Instagram
        CommandRouter/InstagramController result.

        Per the integration spec, InstagramController itself decides
        WHAT happened (success=True/False, action, message) - JARVIS
        never re-derives or second-guesses that from the AI layer. This
        method only turns the structured result into natural speech:

          1. If the controller already supplied a specific "message"
             (e.g. "Instagram Reel liked.", "কী comment করব?"), speak
             that directly - it is already the truthful, specific
             description of what happened.
          2. Otherwise, fall back to a small set of well-known
             error_type -> friendly-sentence mappings.
          3. Otherwise, a generic success/failure line, same as any
             other unrecognized controller result.
        """

        success = bool(
            result.get("success", False)
        )

        message = result.get("message")

        if isinstance(message, str) and message.strip():

            # Bangla prompts (e.g. "কী comment করব?") are already in
            # the right language regardless of `bengali`; English
            # messages are already plain English. Either way, the
            # controller's own message is authoritative - speak it.
            return message.strip()

        error_type = result.get("error_type")

        if not success and error_type:

            friendly_bn = {
                "login_required": (
                    "Instagram-এ লগইন করা নেই। ব্রাউজারে Instagram-এ "
                    "লগইন করুন।"
                ),
                "no_active_session": (
                    "Instagram এখন চালু নেই। আগে Instagram খুলুন।"
                ),
                "instagram_controller_unavailable": (
                    "Instagram controller এখন পাওয়া যাচ্ছে না।"
                ),
                "browser_launch_failed": (
                    "ব্রাউজার চালু করা যায়নি।"
                ),
                "user_not_found": (
                    "এই নামের কোনো Instagram প্রোফাইল খুঁজে পাওয়া যায়নি।"
                ),
                "ambiguous_username": (
                    "একাধিক মিলে যাওয়া username পাওয়া গেছে, নিশ্চিত "
                    "করে বলুন কাকে বোঝাচ্ছেন।"
                ),
                "conversation_not_found": (
                    "এই ব্যক্তির সাথে কোনো কথোপকথন খুঁজে পাওয়া যায়নি।"
                ),
                "missing_username": (
                    "কাকে মেসেজ পাঠাব, নামটা বলুন।"
                ),
                "missing_query": (
                    "কী সার্চ করব, বলুন।"
                ),
                "icon_not_found": (
                    "এই মুহূর্তে বাটনটি খুঁজে পাওয়া যায়নি। Instagram-এর "
                    "UI পরিবর্তন হয়ে থাকতে পারে।"
                ),
                "no_active_video": (
                    "এখন কোনো Reel চালু নেই।"
                ),
                "no_playback_context": (
                    "এখন কোনো সক্রিয় Reel/মেসেজ প্রসঙ্গ নেই।"
                ),
                "comment_box_not_found": (
                    "Comment বক্স খুঁজে পাওয়া যায়নি।"
                ),
                "message_input_not_found": (
                    "মেসেজ লেখার বক্স খুঁজে পাওয়া যায়নি।"
                ),
                "unknown_instagram_action": (
                    "এই Instagram action-টি এখনো সাপোর্ট করা হয় না।"
                ),
            }

            friendly_en = {
                "login_required": (
                    "You're not logged into Instagram. Please log in "
                    "in the browser."
                ),
                "no_active_session": (
                    "Instagram isn't open right now. Open Instagram "
                    "first."
                ),
                "instagram_controller_unavailable": (
                    "The Instagram controller isn't available right "
                    "now."
                ),
                "browser_launch_failed": (
                    "I couldn't start the browser."
                ),
                "user_not_found": (
                    "I couldn't find an Instagram profile with that "
                    "name."
                ),
                "ambiguous_username": (
                    "I found more than one matching username - "
                    "please confirm which one you mean."
                ),
                "conversation_not_found": (
                    "I couldn't find a conversation with that person."
                ),
                "missing_username": (
                    "Who should I message?"
                ),
                "missing_query": (
                    "What should I search for?"
                ),
                "icon_not_found": (
                    "I couldn't find that button right now - "
                    "Instagram's interface may have changed."
                ),
                "no_active_video": (
                    "There's no Reel playing right now."
                ),
                "no_playback_context": (
                    "There's no active Reel/message context right "
                    "now."
                ),
                "comment_box_not_found": (
                    "I couldn't find the comment box."
                ),
                "message_input_not_found": (
                    "I couldn't find the message box."
                ),
                "unknown_instagram_action": (
                    "That Instagram action isn't supported yet."
                ),
            }

            mapping = friendly_bn if bengali else friendly_en

            if error_type in mapping:
                return mapping[error_type]

        if not success:

            return (
                "দুঃখিত, Instagram-এ কাজটি করা যায়নি।"
                if bengali
                else
                "Sorry, I couldn't complete that on Instagram."
            )

        return (
            "Instagram-এ কাজটি সম্পন্ন হয়েছে।"
            if bengali
            else
            "Done on Instagram."
        )

    # =========================================================
    # YOUTUBE RESPONSE
    # =========================================================

    def _youtube_action_response(
        self,
        result: dict[str, Any],
        bengali: bool,
    ) -> str:
        """
        Build a truthful, specific spoken response for a YouTube
        CommandRouter/YouTubeController result.

        Never returns a generic "done"/"failed" message - every
        branch reflects the actual action and its actual outcome
        (which video, which index, how many results, why it
        failed), taken directly from the structured result dict.
        """

        action = str(
            result.get("action", "")
            or ""
        ).lower()

        error_type = str(
            result.get("error_type", "")
            or ""
        )

        success = bool(
            result.get("success", False)
        )

        query = str(
            result.get("query", "")
            or result.get("target", "")
            or ""
        ).strip()

        title = str(
            result.get("title", "")
            or ""
        ).strip()

        index = result.get("index")
        results_count = result.get("results_count")

        # ------------------------------------------------------
        # Controller unavailable / unexpected exception - never
        # claim success here.
        # ------------------------------------------------------

        if error_type == "youtube_controller_unavailable":

            return (
                "ইউটিউব কন্ট্রোলার এই মুহূর্তে উপলব্ধ নেই।"
                if bengali
                else
                "The YouTube controller isn't available right now."
            )

        # ------------------------------------------------------
        # OPEN
        # ------------------------------------------------------

        if action == "youtube_open":

            if success:

                return (
                    "ইউটিউব খুলে দিয়েছি।"
                    if bengali
                    else
                    "I opened YouTube."
                )

            return (
                "দুঃখিত, ইউটিউব খোলা যায়নি।"
                if bengali
                else
                "Sorry, I couldn't open YouTube."
            )

        # ------------------------------------------------------
        # SEARCH
        # ------------------------------------------------------

        if action == "youtube_search":

            if error_type == "missing_query":

                return (
                    "কী সার্চ করতে চান, সেটা বলুন।"
                    if bengali
                    else
                    "Tell me what you'd like to search for."
                )

            if success:

                count = (
                    results_count
                    if isinstance(results_count, int)
                    else None
                )

                if count:

                    return (
                        (
                            f"ইউটিউবে '{query}' সার্চ করেছি, "
                            f"{count}টি ফলাফল পেয়েছি।"
                        )
                        if bengali
                        else
                        (
                            f"I searched YouTube for '{query}' "
                            f"and found {count} results."
                        )
                    )

                # Search page opened, but no individual video
                # results could be resolved (e.g. YouTube blocked
                # the lookup). Still true, still specific.
                return (
                    (
                        f"ইউটিউবে '{query}' সার্চ করেছি, তবে আলাদা "
                        "ভিডিও ফলাফল খুঁজে পাইনি - সার্চ পেজ থেকে "
                        "দেখে নিতে পারেন।"
                    )
                    if bengali
                    else
                    (
                        f"I searched YouTube for '{query}', but "
                        "couldn't resolve individual results - "
                        "you can pick one from the search page."
                    )
                )

            return (
                (
                    f"দুঃখিত, ইউটিউবে '{query}' সার্চ করা যায়নি।"
                    if query
                    else "দুঃখিত, ইউটিউবে সার্চ করা যায়নি।"
                )
                if bengali
                else
                (
                    f"Sorry, I couldn't search YouTube for '{query}'."
                    if query
                    else "Sorry, I couldn't search YouTube."
                )
            )

        # ------------------------------------------------------
        # PLAY RESULT (BY INDEX) - first/second/third/... video
        # ------------------------------------------------------

        if action in {
            "youtube_play_result",
            "youtube_play_first",
        }:

            if success:

                label = title or (
                    f"#{index}" if index else ""
                )

                return (
                    (
                        f"ইউটিউবের {index} নম্বর ভিডিওটি চালু "
                        f"করেছি: {label}"
                        if label
                        else f"ইউটিউবের {index} নম্বর ভিডিওটি চালু করেছি।"
                    )
                    if bengali
                    else
                    (
                        f"Playing video #{index}: {label}"
                        if label
                        else f"Playing video #{index}."
                    )
                )

            if error_type == "no_search_context":

                return (
                    "আগে ইউটিউবে কী সার্চ করতে চান সেটা বলুন।"
                    if bengali
                    else
                    "Please tell me what to search for on "
                    "YouTube first."
                )

            if error_type == "invalid_index":

                count = (
                    results_count
                    if isinstance(results_count, int)
                    else 0
                )

                if count:

                    return (
                        (
                            f"দুঃখিত, {index} নম্বর ভিডিও নেই। "
                            f"সার্চ ফলাফলে মোট {count}টি ভিডিও "
                            "আছে।"
                        )
                        if bengali
                        else
                        (
                            f"Sorry, there's no video #{index}. "
                            f"The search only has {count} "
                            "results."
                        )
                    )

                return (
                    f"দুঃখিত, {index} নম্বর ভিডিওটি খুঁজে পাইনি।"
                    if bengali
                    else
                    f"Sorry, I couldn't find video #{index}."
                )

            if error_type == "open_failed":

                return (
                    "ভিডিওটি খুঁজে পেয়েছি, কিন্তু চালু করতে "
                    "ব্যর্থ হয়েছি।"
                    if bengali
                    else
                    "I found the video but couldn't open it."
                )

            return (
                "দুঃখিত, ভিডিওটি চালু করা যায়নি।"
                if bengali
                else
                "Sorry, I couldn't play that video."
            )

        # ------------------------------------------------------
        # PLAY / PAUSE / RESUME
        # ------------------------------------------------------

        if action == "youtube_play":

            return (
                (
                    "ভিডিও চালু করেছি।"
                    if bengali
                    else "Playing the video."
                )
                if success
                else
                (
                    "ভিডিও চালু করা যায়নি।"
                    if bengali
                    else "I couldn't play the video."
                )
            )

        if action == "youtube_pause":

            return (
                (
                    "ভিডিও পজ করেছি।"
                    if bengali
                    else "Paused the video."
                )
                if success
                else
                (
                    "ভিডিও পজ করা যায়নি।"
                    if bengali
                    else "I couldn't pause the video."
                )
            )

        if action == "youtube_resume":

            return (
                (
                    "ভিডিও আবার চালু করেছি।"
                    if bengali
                    else "Resumed the video."
                )
                if success
                else
                (
                    "ভিডিও আবার চালু করা যায়নি।"
                    if bengali
                    else "I couldn't resume the video."
                )
            )

        # ------------------------------------------------------
        # NEXT / PREVIOUS
        #
        # (Only reached when there was no tracked search context,
        # so the controller fell back to YouTube's own playlist
        # keyboard shortcut. When context IS tracked, next()/
        # previous() delegate to play_result() and the branch
        # above already handled it with the specific video.)
        # ------------------------------------------------------

        if action == "youtube_next":

            return (
                (
                    "পরের ভিডিওতে গিয়েছি।"
                    if bengali
                    else "Moved to the next video."
                )
                if success
                else
                (
                    "পরের ভিডিওতে যাওয়া যায়নি।"
                    if bengali
                    else "I couldn't move to the next video."
                )
            )

        if action == "youtube_previous":

            return (
                (
                    "আগের ভিডিওতে গিয়েছি।"
                    if bengali
                    else "Moved to the previous video."
                )
                if success
                else
                (
                    "আগের ভিডিওতে যাওয়া যায়নি।"
                    if bengali
                    else "I couldn't move to the previous video."
                )
            )

        # ------------------------------------------------------
        # VOLUME / MUTE
        # ------------------------------------------------------

        if action == "youtube_volume_up":

            return (
                (
                    "ভলিউম বাড়িয়েছি।"
                    if bengali
                    else "Turned the volume up."
                )
                if success
                else
                (
                    "ভলিউম বাড়ানো যায়নি।"
                    if bengali
                    else "I couldn't turn the volume up."
                )
            )

        if action == "youtube_volume_down":

            return (
                (
                    "ভলিউম কমিয়েছি।"
                    if bengali
                    else "Turned the volume down."
                )
                if success
                else
                (
                    "ভলিউম কমানো যায়নি।"
                    if bengali
                    else "I couldn't turn the volume down."
                )
            )

        if action == "youtube_mute":

            return (
                (
                    "মিউট করেছি।"
                    if bengali
                    else "Muted."
                )
                if success
                else
                (
                    "মিউট করা যায়নি।"
                    if bengali
                    else "I couldn't mute it."
                )
            )

        if action == "youtube_unmute":

            return (
                (
                    "আনমিউট করেছি।"
                    if bengali
                    else "Unmuted."
                )
                if success
                else
                (
                    "আনমিউট করা যায়নি।"
                    if bengali
                    else "I couldn't unmute it."
                )
            )

        # ------------------------------------------------------
        # SEEK
        # ------------------------------------------------------

        if action == "youtube_seek_forward":

            return (
                (
                    "ভিডিওতে ১০ সেকেন্ড এগিয়ে দিয়েছি।"
                    if bengali
                    else "Skipped forward 10 seconds."
                )
                if success
                else
                (
                    "ভিডিওতে এগিয়ে যাওয়া যায়নি।"
                    if bengali
                    else "I couldn't skip forward."
                )
            )

        if action == "youtube_seek_backward":

            return (
                (
                    "ভিডিওতে ১০ সেকেন্ড পিছিয়ে দিয়েছি।"
                    if bengali
                    else "Skipped back 10 seconds."
                )
                if success
                else
                (
                    "ভিডিওতে পিছিয়ে যাওয়া যায়নি।"
                    if bengali
                    else "I couldn't skip backward."
                )
            )

        # ------------------------------------------------------
        # FULLSCREEN
        # ------------------------------------------------------

        if action == "youtube_fullscreen":

            return (
                (
                    "ফুলস্ক্রিন করেছি।"
                    if bengali
                    else "Switched to fullscreen."
                )
                if success
                else
                (
                    "ফুলস্ক্রিন করা যায়নি।"
                    if bengali
                    else "I couldn't switch to fullscreen."
                )
            )

        if action == "youtube_exit_fullscreen":

            return (
                (
                    "ফুলস্ক্রিন থেকে বের হয়েছি।"
                    if bengali
                    else "Exited fullscreen."
                )
                if success
                else
                (
                    "ফুলস্ক্রিন থেকে বের হওয়া যায়নি।"
                    if bengali
                    else "I couldn't exit fullscreen."
                )
            )

        # ------------------------------------------------------
        # STOP
        # ------------------------------------------------------

        if action == "youtube_stop":

            return (
                (
                    "ভিডিও থামিয়ে দিয়েছি।"
                    if bengali
                    else "Stopped the video."
                )
                if success
                else
                (
                    "ভিডিও থামানো যায়নি।"
                    if bengali
                    else "I couldn't stop the video."
                )
            )

        # ------------------------------------------------------
        # SCROLL (requirement #11 - previously unimplemented)
        # ------------------------------------------------------

        if action == "youtube_scroll_down":

            return (
                (
                    "স্ক্রল ডাউন করেছি।"
                    if bengali
                    else "Scrolled down."
                )
                if success
                else
                (
                    "স্ক্রল ডাউন করা যায়নি।"
                    if bengali
                    else "I couldn't scroll down."
                )
            )

        if action == "youtube_scroll_up":

            return (
                (
                    "স্ক্রল আপ করেছি।"
                    if bengali
                    else "Scrolled up."
                )
                if success
                else
                (
                    "স্ক্রল আপ করা যায়নি।"
                    if bengali
                    else "I couldn't scroll up."
                )
            )

        # ------------------------------------------------------
        # PLAY HOME / DASHBOARD RESULT (BY INDEX)
        # ------------------------------------------------------

        if action == "youtube_play_home_result":

            if success:

                label = title or (
                    f"#{index}" if index else ""
                )

                return (
                    (
                        f"ইউটিউব হোম থেকে {index} নম্বর ভিডিওটি "
                        f"চালু করেছি: {label}"
                        if label
                        else
                        f"ইউটিউব হোম থেকে {index} নম্বর ভিডিওটি "
                        "চালু করেছি।"
                    )
                    if bengali
                    else
                    (
                        f"Playing video #{index} from your YouTube "
                        f"home feed: {label}"
                        if label
                        else
                        f"Playing video #{index} from your YouTube "
                        "home feed."
                    )
                )

            if error_type == "invalid_index":

                count = (
                    results_count
                    if isinstance(results_count, int)
                    else 0
                )

                if count:

                    return (
                        (
                            f"দুঃখিত, হোম ফিডে {index} নম্বর ভিডিও "
                            f"নেই। মোট {count}টি ভিডিও আছে।"
                        )
                        if bengali
                        else
                        (
                            f"Sorry, there's no video #{index} on "
                            f"your home feed. It only has {count} "
                            "videos."
                        )
                    )

                return (
                    f"দুঃখিত, হোম ফিডে {index} নম্বর ভিডিওটি খুঁজে "
                    "পাইনি।"
                    if bengali
                    else
                    f"Sorry, I couldn't find video #{index} on "
                    "your home feed."
                )

            if error_type == "home_feed_unavailable":

                return (
                    "দুঃখিত, ইউটিউব হোম ফিড এখন দেখা যাচ্ছে না।"
                    if bengali
                    else
                    "Sorry, I can't see your YouTube home feed "
                    "right now."
                )

            return (
                "দুঃখিত, হোম ফিড থেকে ভিডিওটি চালু করা যায়নি।"
                if bengali
                else
                "Sorry, I couldn't play that video from your "
                "home feed."
            )

        # ------------------------------------------------------
        # PLAY SUGGESTED / RELATED VIDEO (BY INDEX)
        # ------------------------------------------------------

        if action == "youtube_play_suggestion":

            if success:

                label = title or (
                    f"#{index}" if index else ""
                )

                return (
                    (
                        f"সাজেস্টেড {index} নম্বর ভিডিওটি চালু "
                        f"করেছি: {label}"
                        if label
                        else
                        f"সাজেস্টেড {index} নম্বর ভিডিওটি চালু "
                        "করেছি।"
                    )
                    if bengali
                    else
                    (
                        f"Playing suggested video #{index}: {label}"
                        if label
                        else f"Playing suggested video #{index}."
                    )
                )

            if error_type == "no_suggestion_context":

                return (
                    "এখন কোনো সাজেশন তালিকা নেই। আগে একটি ভিডিও "
                    "চালু করুন।"
                    if bengali
                    else
                    "There's no suggestion list right now - play "
                    "a video first."
                )

            if error_type == "invalid_index":

                count = (
                    results_count
                    if isinstance(results_count, int)
                    else 0
                )

                if count:

                    return (
                        (
                            f"দুঃখিত, সাজেশনে {index} নম্বর ভিডিও "
                            f"নেই। মোট {count}টি আছে।"
                        )
                        if bengali
                        else
                        (
                            f"Sorry, there's no suggestion #{index}. "
                            f"There are only {count}."
                        )
                    )

                return (
                    f"দুঃখিত, সাজেস্টেড {index} নম্বর ভিডিওটি "
                    "খুঁজে পাইনি।"
                    if bengali
                    else
                    f"Sorry, I couldn't find suggested video "
                    f"#{index}."
                )

            return (
                "দুঃখিত, সাজেস্টেড ভিডিওটি চালু করা যায়নি।"
                if bengali
                else
                "Sorry, I couldn't play that suggested video."
            )

        # ------------------------------------------------------
        # SKIP AD - always truthful about ad/skip state, never a
        # false "skipped" claim (spec requirements #33/#38).
        # ------------------------------------------------------

        if action == "youtube_skip_ad":

            if success:

                return (
                    "বিজ্ঞাপনটি স্কিপ করেছি।"
                    if bengali
                    else "Skipped the ad."
                )

            if error_type == "no_ad_playing":

                return (
                    "এই মুহূর্তে কোনো বিজ্ঞাপন চলছে না।"
                    if bengali
                    else "There's no ad playing right now."
                )

            if error_type == "ad_not_skippable_yet":

                return (
                    "বিজ্ঞাপন চলছে, কিন্তু এখনো স্কিপ করা যাচ্ছে "
                    "না।"
                    if bengali
                    else
                    "An ad is playing, but it can't be skipped "
                    "yet."
                )

            if error_type == "no_active_session":

                return (
                    "এখন কোনো ইউটিউব ভিডিও চলছে না।"
                    if bengali
                    else "There's no YouTube video playing right now."
                )

            if error_type == "skip_not_verified":

                return (
                    "স্কিপ বাটনে চাপ দিয়েছি, কিন্তু বিজ্ঞাপনটি "
                    "শেষ হয়েছে কিনা নিশ্চিত করতে পারিনি।"
                    if bengali
                    else
                    "I clicked skip, but couldn't confirm the ad "
                    "actually ended."
                )

            return (
                "দুঃখিত, বিজ্ঞাপনটি স্কিপ করা যায়নি।"
                if bengali
                else "Sorry, I couldn't skip the ad."
            )

        # ------------------------------------------------------
        # UNKNOWN YOUTUBE ACTION - still YouTube-specific and
        # still honest about success/failure, never the generic
        # system-wide fallback text.
        # ------------------------------------------------------

        if success:

            return (
                "ইউটিউবে কাজটি সম্পন্ন হয়েছে।"
                if bengali
                else "Done on YouTube."
            )

        return (
            "দুঃখিত, ইউটিউবে কাজটি সম্পন্ন করা যায়নি।"
            if bengali
            else "Sorry, that didn't work on YouTube."
        )

    # =========================================================
    # NATURAL COMPANION + MEMORY COMMANDS
    # =========================================================

    @staticmethod
    def _companion_language_is_bengali(text: str) -> bool:
        # Must use a real Unicode range. r"[\\u0980-...]" is wrong —
        # that matches literal backslash-u characters, never Bengali.
        return bool(re.search(r"[\u0980-\u09FF]", str(text or "")))

    def _handle_companion_memory_command(
        self,
        command: str,
    ) -> Optional[dict[str, Any]]:
        """Handle explicit affection/preferences and clear memory intents.

        This runs only after JARVIS's existing authentication gate. It does
        not change security, command authorization, or PC execution.
        """
        text = re.sub(r"\s+", " ", str(command or "")).strip()
        if not text:
            return None

        lower = text.casefold()
        bn = self._companion_language_is_bengali(text)

        def result(message: str, action: str, success: bool = True,
                   memory_data: Optional[dict[str, Any]] = None):
            message = self._sanitize_for_tts(message)
            payload = {
                "success": bool(success),
                "action": action,
                "handled": True,
                "message": message,
                "spoken_by_ai": False,
                "response_source": "companion" if action == "affection" else "memory",
            }
            if memory_data is not None:
                payload["memory"] = memory_data
            self._record_dashboard_jarvis(message)
            self._remember_turn(text, message)
            return payload

        # Natural address preference.
        tumi_pref = re.search(
            r"(তুমি\s*করে\s*কথা|তুমি\s*বলে\s*কথা|"
            r"tumi\s*kore\s*kotha|address\s*me\s*(as\s*)?tumi|"
            r"call\s*me\s*tumi)",
            lower,
            re.IGNORECASE,
        )
        if tumi_pref:
            return result(
                random.choice([
                    "আচ্ছা, তোমার সঙ্গে তুমি করেই কথা বলব।",
                    "ঠিক আছে, তুমি করেই বলব। এটাই তাহলে আমাদের নিয়ম!",
                    "বুঝেছি! তোমাকে আর আপনি বলব না।",
                ]),
                "preference",
            )

        # Harmless, clearly virtual affection. Keep replies warm, not robotic.
        kiss = re.search(r"(চুম্মা|চুমু|কিস|kiss|chumma|chumu)", lower, re.I)
        hug = re.search(r"(হাগ|hug|জড়িয়ে|জড়িয়ে|আলিঙ্গন)", lower, re.I)
        love = re.search(r"(লাভ\s*ইউ|love\s*you|ভালোবাসি|i\s*love\s*you)", lower, re.I)

        if kiss and re.search(r"(দাও|দে|do|give|করো|করিস|please|একটা|চাই)", lower, re.I):
            return result(random.choice([
                "এই যে, তোমার জন্য একটা মিষ্টি ভার্চুয়াল কিস! 😘",
                "মুয়াহ! হাহা, খুশি তো? ❤️",
                "আচ্ছা, নাও একটা ভার্চুয়াল কিস। 😘",
                "তোমার আবদারও না! এই নাও। 💋",
            ]), "affection")

        if hug and re.search(r"(দাও|দে|do|give|করো|please|একটা|চাই)", lower, re.I):
            return result(random.choice([
                "এই যে, শক্ত করে একটা ভার্চুয়াল হাগ! 🤗",
                "আয়, জড়িয়ে ধরলাম। এবার একটু হাসো দেখি। ❤️",
                "নাও, তোমার জন্য একগাদা ভার্চুয়াল হাগ! 🤗",
            ]), "affection")

        if love:
            return result(random.choice([
                "তোমার কথাটা শুনে ভালো লাগল। আমিও তোমার জন্য অনেক আদর রাখি। ❤️",
                "উফ, কী মিষ্টি কথা! Love you too. 🥰",
                "আমিও তোমাকে ভালোবাসি—আমার AI-সুলভ যত্নটুকু সবসময় থাকবে। ❤️",
            ]), "affection")

        if self.memory is None:
            return None

        # Only intercept clearly phrased recall questions; general semantic
        # search can otherwise mistake an ordinary sentence for a memory query.
        recall_markers = (
            "আমার নাম", "আমার পুরো নাম", "আমি কে", "আমার সম্পর্কে",
            "আমার কোথায়", "আমার কোথায়", "আমার সম্পর্কে কী",
            "what is my name", "what's my name", "whats my name",
            "what is my full name", "what's my full name", "whats my full name",
            "who am i", "what do you remember about me",
            "show my memories", "where do i live",
            "amar nam ki", "amar naam ki", "amar puro nam",
            "tumi amar somporke",
        )
        if any(marker in lower for marker in recall_markers):
            try:
                recalled = self.memory.recall_from_text(text)
            except Exception as exc:
                self.logger.warning("Natural memory recall failed: %s", exc)
                recalled = None

            if isinstance(recalled, dict) and recalled.get("key") in {"name", "location"}:
                value = recalled.get("value")
                if recalled.get("found") and value:
                    if recalled.get("key") == "location":
                        message = (
                            f"তুমি {value}-তে থাকো—এটাই আমার মনে আছে।"
                            if bn else f"You live in {value}, from what I remember."
                        )
                    else:
                        message = (
                            f"তোমার নাম {value}।"
                            if bn else f"Your name is {value}."
                        )
                else:
                    message = (
                        "এটা এখনো আমার মনে নেই। তুমি বললে মনে রাখার চেষ্টা করব।"
                        if bn else "I don't have that saved yet. Tell me and I'll remember it."
                    )
                return result(message, "memory_recall", bool(recalled.get("found")), recalled)

        # Explicit natural fact statements supported by MemoryManager.
        try:
            saved_info = self.memory.remember_from_text(text)
        except Exception as exc:
            self.logger.warning("Natural memory save failed: %s", exc)
            saved_info = None

        if isinstance(saved_info, dict) and saved_info.get("key"):
            saved = bool(saved_info.get("saved"))
            key = str(saved_info.get("key") or "")
            value = str(saved_info.get("value") or "")
            if saved:
                if key == "name":
                    message = (
                        f"আচ্ছা, {value}—তোমার নামটা মনে রাখলাম।"
                        if bn else f"Got it, I'll remember your name is {value}."
                    )
                elif key == "location":
                    message = (
                        f"বুঝেছি, তুমি {value}-তে থাকো। মনে রাখলাম।"
                        if bn else f"Got it, I'll remember that you live in {value}."
                    )
                elif key == "learning":
                    message = (
                        f"বাহ, তুমি {value} শিখছ! মনে রাখলাম।"
                        if bn else f"Nice, you're learning {value}. I'll keep that in mind."
                    )
                else:
                    message = (
                        "আচ্ছা, কথাটা মনে রাখলাম।"
                        if bn else "Got it. I'll keep that in mind."
                    )
            else:
                message = (
                    "ইস, এই মুহূর্তে তথ্যটা সেভ করতে পারলাম না।"
                    if bn else "I couldn't save that just now."
                )
            return result(message, "memory_save", saved, saved_info)

        return None

    # =========================================================
    # PROCESS COMMAND
    # =========================================================

    def process_command(
        self,
        command: str,
    ) -> dict[str, Any]:

        if not self.running:

            return {
                "success": False,
                "action": "jarvis_not_running",
                "message": "JARVIS is not running.",
                "handled": True,
                "response_source": "system",
            }

        command = str(
            command or ""
        ).strip()

        if not command:

            return {
                "success": False,
                "action": "empty_command",
                "message": "",
                "handled": True,
                "response_source": "system",
            }

        # -----------------------------------------------------
        # Auto-lock BEFORE processing a new command.
        # -----------------------------------------------------

        if self.authenticated:

            if self.check_auto_lock():

                result = {
                    "success": False,
                    "locked": True,
                    "action": "locked_command_blocked",
                    "source": "security",
                    "handled": True,
                    "auto_locked": True,
                }

                final_result = (
                    self._naturalize_result(
                        command,
                        result,
                    )
                )

                self._record_dashboard_user(
                    command
                )

                self._record_dashboard_jarvis(
                    final_result.get(
                        "message",
                        "",
                    )
                )

                return final_result

        # -----------------------------------------------------
        # Activity
        # -----------------------------------------------------

        self.touch_activity()

        # -----------------------------------------------------
        # Dashboard
        # -----------------------------------------------------

        self._record_dashboard_user(
            command
        )

        # =====================================================
        # SECURITY GATE
        # =====================================================

        if not self.authenticated:

            result = {
                "success": False,
                "locked": True,
                "action": "locked_command_blocked",
                "source": "security",
                "handled": True,
                "requires_wake_word": True,
                "requires_voice_verification": False,
            }

            final_result = (
                self._naturalize_result(
                    command,
                    result,
                )
            )

            self._record_dashboard_jarvis(
                final_result.get(
                    "message",
                    "",
                )
            )

            return final_result

        # =====================================================
        # COMPANION / NATURAL MEMORY
        # =====================================================

        companion_result = self._handle_companion_memory_command(command)
        if companion_result is not None:
            self.touch_activity()
            return companion_result

        # =====================================================
        # WEATHER (Open-Meteo — no API key)
        # =====================================================
        # Dedicated path so "আবহাওয়া কেমন" / "weather" get a
        # reliable spoken answer without depending on Tavily.

        try:
            from core.weather_service import (
                WeatherService,
                is_weather_query,
            )

            if is_weather_query(command):
                weather = getattr(self, "_weather_service", None)
                if weather is None:
                    weather = WeatherService(logger=self.logger)
                    self._weather_service = weather
                weather_result = weather.answer(command)
                if isinstance(weather_result, dict) and weather_result.get("handled"):
                    self.touch_activity()
                    self._record_dashboard_jarvis(
                        weather_result.get("message", "")
                    )
                    self._remember_turn(
                        command,
                        weather_result.get("message", ""),
                    )
                    self.logger.info(
                        "Weather answer | success=%s | city=%s",
                        weather_result.get("success"),
                        (weather_result.get("data") or {}).get("city"),
                    )
                    return weather_result
        except Exception as weather_exc:
            self.logger.warning(
                "Weather service failed: %s",
                type(weather_exc).__name__,
            )

        # =====================================================
        # COMMAND ROUTER
        # =====================================================

        internal_result = None

        if self.command_router is not None:

            try:

                internal_result = (
                    self.command_router.route(
                        command
                    )
                )

            except Exception as exc:

                self.logger.exception(
                    "Command router failed: "
                    f"{exc}"
                )

                internal_result = None

        # =====================================================
        # ROUTER RESULT
        # =====================================================

        if isinstance(
            internal_result,
            dict,
        ):

            handled = bool(
                internal_result.get(
                    "handled",
                    False,
                )
            )

            action = str(
                internal_result.get(
                    "action",
                    "",
                )
                or ""
            ).lower()

            if (
                handled
                and action != "conversation"
            ):

                final_result = (
                    self._naturalize_result(
                        command,
                        internal_result,
                    )
                )

                self.touch_activity()

                self._record_dashboard_jarvis(
                    final_result.get(
                        "message",
                        "",
                    )
                )

                self._remember_turn(
                    command,
                    final_result.get(
                        "message",
                        "",
                    ),
                )

                return final_result

        # =====================================================
        # REALTIME
        # =====================================================

        if self._is_realtime_query(
            command
        ):

            self.logger.info(
                "Realtime query detected. "
                "Using live web context + AI synthesis."
            )

            realtime_result = (
                self._answer_realtime(
                    command
                )
            )

            if realtime_result.get(
                "success",
                False,
            ):

                self.touch_activity()

                self._record_dashboard_jarvis(
                    realtime_result.get(
                        "message",
                        "",
                    )
                )

                self._remember_turn(
                    command,
                    realtime_result.get(
                        "message",
                        "",
                    ),
                )

                return realtime_result

            if self._contains_bengali(
                command
            ):

                response = (
                    "দুঃখিত, এই মুহূর্তে "
                    "সাম্প্রতিক তথ্য নির্ভরযোগ্যভাবে "
                    "আনতে পারছি না।"
                )

            else:

                response = (
                    "Sorry, I couldn't reliably retrieve "
                    "current information right now."
                )

            realtime_result["message"] = response

            realtime_result[
                "response_source"
            ] = "fallback"

            realtime_result[
                "spoken_by_ai"
            ] = False

            self._record_dashboard_jarvis(
                response
            )

            self._remember_turn(
                command,
                response,
            )

            return realtime_result

        # =====================================================
        # NORMAL CONVERSATION
        # =====================================================

        ai_response, source = self._ask_brain(
            command,
            prefer_live=True,
        )

        # -------------------------------------------------------
        # HONEST FAILURE (NO INVENTED / FALSE-SUCCESS RESPONSE)
        # -------------------------------------------------------
        #
        # If both Gemini Live and Groq failed (empty response -
        # e.g. a Groq 429 rate-limit error), do not leave the
        # spoken message blank and do not claim success. Speak a
        # truthful, deterministic failure message instead. This
        # message is never treated as success and is never
        # generated by the AI layer.

        if not ai_response:

            self.logger.warning(
                "AI returned empty response "
                f"(source={source}, provider={getattr(self, '_ai_provider', '?')}, "
                f"groq={'yes' if self.ai else 'no'}, "
                f"ollama={'yes' if getattr(self, 'ollama', None) else 'no'}). "
                "If using Ollama: ensure `ollama serve` is running and "
                "OLLAMA_MODEL is pulled. If using Groq: check GROQ_API_KEY."
            )

            ai_response = (
                "দুঃখিত, এই মুহূর্তে AI থেকে উত্তর পাওয়া যাচ্ছে না।"
                if self._contains_bengali(command)
                else
                "Sorry, I can't reach the AI right now."
            )

            spoken_by_ai = False
            response_source = "fallback"

        else:

            spoken_by_ai = True
            response_source = source

        spoken_message = self._sanitize_for_tts(ai_response)

        result = {
            "success": bool(
                spoken_by_ai and spoken_message
            ),
            "action": "conversation",
            "source": source,
            "handled": True,
            "message": spoken_message,
            "spoken_by_ai": bool(spoken_by_ai and spoken_message),
            "response_source": response_source,
        }

        # -----------------------------------------------------
        # MEMORY
        # -----------------------------------------------------

        self._remember_turn(
            command,
            ai_response if spoken_by_ai else "",
        )

        # -----------------------------------------------------
        # DASHBOARD
        # -----------------------------------------------------

        self._record_dashboard_jarvis(
            ai_response
        )

        return result

    # =========================================================
    # STATUS
    # =========================================================

    def get_status(
        self,
    ) -> dict[str, Any]:

        inactive = (
            self.get_inactive_seconds()
        )

        # -----------------------------------------------------
        # GROQ
        # -----------------------------------------------------

        groq_available = False

        if self.ai is not None:

            try:

                groq_available = bool(
                    self.ai.available()
                )

            except Exception:
                groq_available = False

        # -----------------------------------------------------
        # GEMINI
        # -----------------------------------------------------

        gemini_available = False

        if self.gemini is not None:

            try:

                gemini_available = bool(
                    self.gemini.available()
                )

            except Exception:

                gemini_available = True

        # -----------------------------------------------------
        # BROWSER
        # -----------------------------------------------------

        browser_available = (
            self.browser is not None
        )

        # -----------------------------------------------------
        # DASHBOARD
        # -----------------------------------------------------

        dashboard = (
            self.dashboard_controller
        )

        dashboard_running = False
        dashboard_url = ""

        if dashboard is not None:

            dashboard_running = bool(
                getattr(
                    dashboard,
                    "running",
                    False,
                )
            )

            dashboard_url = str(
                getattr(
                    dashboard,
                    "dashboard_url",
                    "",
                )
                or ""
            )

        # -----------------------------------------------------
        # MEMORY
        # -----------------------------------------------------

        memory_summary = (
            self.get_memory_summary()
        )

        return {

            "name": self.name,

            "version": self.version,

            "running": self.running,

            "state": self._state_name(),

            "authenticated":
                self.authenticated,

            "locked":
                not self.authenticated,

            "ready":
                self.is_ready,

            "wake_word_required":
                not self.authenticated,

            "voice_verification_required":
                False,

            "activity": {

                "inactive_seconds":
                    round(
                        inactive,
                        1,
                    ),

                "auto_lock_seconds":
                    AUTO_LOCK_SECONDS,

                "auto_lock_enabled":
                    AUTO_LOCK_SECONDS > 0,
            },

            "ai": {

                "gemini_live":
                    gemini_available,

                "groq":
                    groq_available,

                "primary":
                    (
                        "gemini_live"
                        if gemini_available
                        else
                        "groq"
                        if groq_available
                        else
                        "none"
                    ),
            },

            "ai_available":
                gemini_available
                or groq_available,

            "browser_available":
                browser_available,

            "realtime": {

                "web_search":
                    browser_available,

                "gemini_live":
                    gemini_available,

                "enabled":
                    browser_available
                    or gemini_available,
            },

            "dashboard": {

                "connected":
                    dashboard is not None,

                "running":
                    dashboard_running,

                "url":
                    dashboard_url,
            },

            "security": {

                "available":
                    self.security is not None,
            },

            "memory":
                memory_summary,

            "conversation": {

                "available":
                    self.conversation is not None,
            },

            "pending_system_events":
                len(self._system_events),

            "current_time":
                datetime.now().strftime(
                    "%H:%M:%S"
                ),

            "current_date":
                datetime.now().strftime(
                    "%Y-%m-%d"
                ),
        }

    # =========================================================
    # STATE NAME
    # =========================================================

    def _state_name(
        self,
    ) -> str:

        try:

            return str(
                self.state_manager.state.value
            )

        except AttributeError:

            return str(
                self.state_manager.state
            )

    # =========================================================
    # STATE HELPERS
    # =========================================================

    def set_listening(self) -> bool:

        if not self.authenticated:
            return False

        result = (
            self.state_manager.start_listening()
        )

        if result:
            self.touch_activity()

        return bool(result)

    def set_processing(self) -> bool:

        if not self.authenticated:
            return False

        result = (
            self.state_manager.start_processing()
        )

        if result:
            self.touch_activity()

        return bool(result)

    def set_speaking(self) -> bool:

        if not self.authenticated:
            return False

        result = (
            self.state_manager.start_speaking()
        )

        if result:
            self.touch_activity()

        return bool(result)

    def set_ready(self) -> bool:

        if not self.authenticated:
            return False

        result = (
            self.state_manager.set_ready()
        )

        if result:
            self.touch_activity()

        return bool(result)

    def set_stopping(self) -> None:

        self.state_manager.start_stopping()

    # =========================================================
    # PROPERTIES
    # =========================================================

    @property
    def is_locked(self) -> bool:

        return (
            self.state_manager.state
            == JarvisState.LOCKED
        )

    @property
    def is_ready(self) -> bool:

        return (
            self.state_manager.state
            == JarvisState.READY
        )

    @property
    def is_listening(self) -> bool:

        return (
            self.state_manager.state
            == JarvisState.LISTENING
        )

    @property
    def is_processing(self) -> bool:

        return (
            self.state_manager.state
            == JarvisState.PROCESSING
        )

    @property
    def is_speaking(self) -> bool:

        return (
            self.state_manager.state
            == JarvisState.SPEAKING
        )

    @property
    def is_stopping(self) -> bool:

        return (
            self.state_manager.state
            == JarvisState.STOPPING
        )

    @property
    def is_shutdown(self) -> bool:

        return (
            self.state_manager.state
            == JarvisState.SHUTDOWN
        )

    @property
    def is_authenticated(self) -> bool:

        return bool(
            self.authenticated
        )

    @property
    def ai_ready(self) -> bool:

        if self.gemini is not None:

            try:

                if self.gemini.available():
                    return True

            except Exception:
                pass

        if self.ai is not None:

            try:

                return bool(
                    self.ai.available()
                )

            except Exception:
                return False

        return False

    # =========================================================
    # UPDATE
    # =========================================================

    def update(self) -> None:

        if not self.running:
            return

        try:

            self.check_auto_lock()

        except Exception as exc:

            self.logger.exception(
                "JARVIS update failed: "
                f"{exc}"
            )