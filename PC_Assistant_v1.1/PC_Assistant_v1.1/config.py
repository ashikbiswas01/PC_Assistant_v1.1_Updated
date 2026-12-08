
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


# ============================================================
# LOAD ENVIRONMENT VARIABLES
# ============================================================

# Project root (relative — works after moving the folder)
BASE_DIR = Path(__file__).resolve().parent

# Load .env from project root
ENV_FILE = BASE_DIR / ".env"

if ENV_FILE.exists():
    load_dotenv(ENV_FILE)


# ============================================================
# PC ASSISTANT CONFIGURATION
# ============================================================


# ------------------------------------------------------------
# Project Paths
# ------------------------------------------------------------

DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"

# Make sure required directories exist
DATA_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)


# ============================================================
# ASSISTANT INFORMATION (centralized identity)
# ============================================================
# Project name is fixed: PC Assistant.
# User-chosen spoken / wake / UI name comes from ASSISTANT_NAME in .env.
# Default when unset: "PC Assistant".

from core.identity import (  # noqa: E402
    PROJECT_NAME,
    PUBLISHER,
    VERSION as IDENTITY_VERSION,
    VERSION_FULL,
    DEFAULT_ASSISTANT_NAME,
    ASSISTANT_NAME,
    ASSISTANT_NAME_BN,
    display_name,
    wake_word as _identity_wake_word,
    assistant_description as _identity_description,
    build_wake_word_set,
    stop_phrases,
    lock_phrases,
    reload_identity,
    _clean_assistant_name,
    get_identity,
    match_wake_phrase,
)

ASSISTANT_VERSION = VERSION_FULL

ASSISTANT_DESCRIPTION = _identity_description()

# Owner / user display name (spoken greetings). Default Ashik for existing installs.
def _clean_user_name(raw: str) -> str:
    name = (raw or "").strip().strip('"').strip("'")
    cleaned = "".join(
        ch for ch in name
        if ch.isalnum() or ch in (" ", "-", "_", "'")
    ).strip()
    while "  " in cleaned:
        cleaned = cleaned.replace("  ", " ")
    return cleaned[:40] if cleaned else ""

_USER_ENV = _clean_user_name(os.getenv("USER_NAME", "") or os.getenv("OWNER_NAME", ""))
USER_NAME = _USER_ENV or "Ashik"



# ============================================================
# SECURITY SETTINGS
# ============================================================

# Assistant automatically locks after 5 minutes
# without user activity.

AUTO_LOCK_SECONDS = 5 * 60


# Assistant starts in locked mode.

START_LOCKED = True


# Sensitive operations require confirmation.
#
# Examples:
# - Shutdown
# - Restart
# - Sleep
# - PC Lock
# - WhatsApp message sending

REQUIRE_CONFIRMATION_FOR_SENSITIVE_COMMANDS = True


# ============================================================
# VOICE SETTINGS
# ============================================================

# Wake word = assistant name (from .env). Saying only that name unlocks.
# Optional explicit override: WAKE_WORD=... in .env
# Built only from the configured name — no hardcoded legacy names.

WAKE_WORD = _identity_wake_word()


# Voice verification is not used in the wake-up flow.
# Speaker authentication after wake word is disabled.

VOICE_VERIFICATION_ENABLED = False


# ============================================================
# REALTIME VOICE SETTINGS
# ============================================================

# Enable Gemini Live realtime voice mode.

REALTIME_VOICE_ENABLED = True


# Microphone input sample rate.

REALTIME_INPUT_SAMPLE_RATE = 16_000


# Speaker output sample rate.

REALTIME_OUTPUT_SAMPLE_RATE = 24_000


# Mono audio.

REALTIME_AUDIO_CHANNELS = 1


# Audio chunk size.
#
# 320 samples at 16 kHz ≈ 20 ms.

REALTIME_AUDIO_CHUNK_SIZE = 320

# ============================================================
# LIVE CONVERSATION (phone-call style)
# ============================================================

LIVE_CONVERSATION_ENABLED = True

# Start live mode only when user asks (never auto-secret mic).
LIVE_CONVERSATION_AUTO_START = False

# VAD / turn-taking
LIVE_VAD_ENERGY_THRESHOLD = float(os.getenv("LIVE_VAD_ENERGY_THRESHOLD", "900"))
LIVE_SILENCE_TIMEOUT_SEC = float(os.getenv("LIVE_SILENCE_TIMEOUT_SEC", "0.75"))
LIVE_BARGE_IN_FRAMES = int(os.getenv("LIVE_BARGE_IN_FRAMES", "25"))



# ============================================================
# AI SETTINGS
# ============================================================

# Text-provider priority (default / auto):
#   1. Groq (primary cloud)  2. Ollama (local fallback)
#   Gemini TEXT is DISABLED by default (see GEMINI_TEXT_ENABLED).
#
# JARVIS_AI_PROVIDER / AI_PROVIDER accepted values:
#   auto | groq | ollama | gemini
#   (legacy: cloud→groq, local→ollama, hybrid→auto)
#
# Precedence of the two env vars:
#   JARVIS_AI_PROVIDER  overrides  AI_PROVIDER  when both are set.
#   Default when neither is set: "auto"
#
# Meaning of each value:
#   auto / hybrid / cloud  →  Groq then Ollama  (Gemini text skipped)
#   groq                   →  Groq then Ollama
#   ollama / local         →  Ollama only (no cloud)
#   gemini / google        →  Gemini text then Groq then Ollama
#                             (only if GEMINI_TEXT_ENABLED=true)
#
# Gemini Live (realtime audio) is SEPARATE and controlled by
# GEMINI_ENABLED / REALTIME_VOICE_ENABLED. Never use a Live
# native-audio model for ordinary text chat.

AI_PROVIDER = os.getenv(
    "AI_PROVIDER",
    os.getenv("JARVIS_AI_PROVIDER", "auto"),
).strip().lower()

JARVIS_AI_PROVIDER = os.getenv(
    "JARVIS_AI_PROVIDER",
    AI_PROVIDER,
).strip().lower()


# Default local AI model (Ollama).

AI_MODEL = os.getenv(
    "AI_MODEL",
    "llama3.2:3b",
).strip()


# Gemini TEXT (ordinary chat — not Live audio) master switch.
# Phase 2: disabled by default so invalid/expired keys never
# produce 401 noise or block the Groq→Ollama failover path.
# Set GEMINI_TEXT_ENABLED=true in .env to re-enable.
# Forced provider "gemini" also requires this flag to be true.

GEMINI_TEXT_ENABLED = (
    os.getenv(
        "GEMINI_TEXT_ENABLED",
        "false",
    ).strip().lower()
    in {"1", "true", "yes", "on"}
)


# Gemini TEXT model (ordinary chat — not Live audio).
# Override in .env if Google renames models.
# Valid examples: gemini-2.0-flash, gemini-1.5-flash, gemini-1.5-pro
# Do NOT set fictional names (e.g. gemini-3.8-flash).

GEMINI_TEXT_MODEL = os.getenv(
    "GEMINI_TEXT_MODEL",
    "gemini-2.0-flash",
).strip()


# Groq model (primary cloud).
# Sanitize common .env mistake: value "GROQ_MODEL=llama-..." instead of "llama-..."

def _sanitize_groq_model(raw):
    value = (raw or "").strip().strip("\"'")
    if not value:
        return ""
    lower = value.lower()
    for prefix in ("groq_model=", "groq-model=", "model="):
        if lower.startswith(prefix):
            value = value[len(prefix):].strip().strip("\"'")
            break
    return value


GROQ_MODEL = (
    _sanitize_groq_model(os.getenv("GROQ_MODEL"))
    or "openai/gpt-oss-120b"
)


# ============================================================
# TAVILY REALTIME WEB SEARCH
# ============================================================

# Enable Tavily web search.
#
# Tavily is used when JARVIS needs current information
# from the web instead of relying only on the local AI model.

TAVILY_ENABLED = (
    os.getenv(
        "TAVILY_ENABLED",
        "true",
    ).strip().lower()
    in {"1", "true", "yes", "on"}
)


# Tavily API key.
#
# NEVER hard-code the API key here.
#
# Put it inside:
#
#     .env
#
# Example:
#
#     TAVILY_API_KEY=your_key_here

TAVILY_API_KEY = os.getenv(
    "TAVILY_API_KEY",
    "",
).strip()


# Tavily search depth.
#
# "basic" = faster / lower usage
# "advanced" = deeper search / more relevant results
#
# Default is advanced because JARVIS is intended to provide
# accurate realtime information.

TAVILY_SEARCH_DEPTH = os.getenv(
    "TAVILY_SEARCH_DEPTH",
    "advanced",
).strip().lower()


# Maximum number of search results returned to JARVIS.

TAVILY_MAX_RESULTS = int(
    os.getenv(
        "TAVILY_MAX_RESULTS",
        "5",
    )
)


# Request timeout in seconds.

TAVILY_TIMEOUT_SECONDS = float(
    os.getenv(
        "TAVILY_TIMEOUT_SECONDS",
        "10",
    )
)


# Automatically include useful source information
# with realtime answers.

TAVILY_INCLUDE_ANSWER = (
    os.getenv(
        "TAVILY_INCLUDE_ANSWER",
        "true",
    ).strip().lower()
    in {"1", "true", "yes", "on"}
)


# Include raw page content when Tavily provides it.
#
# Keeping this disabled by default reduces unnecessary
# context size and improves response speed.

TAVILY_INCLUDE_RAW_CONTENT = (
    os.getenv(
        "TAVILY_INCLUDE_RAW_CONTENT",
        "false",
    ).strip().lower()
    in {"1", "true", "yes", "on"}
)


# ============================================================
# REALTIME QUERY DETECTION
# ============================================================

# JARVIS will use Tavily when a query appears to require
# current / realtime web information.
#
# This is only a detection layer.
# It does NOT replace the AI's reasoning.

REALTIME_QUERY_ENABLED = True


# English realtime keywords.

REALTIME_QUERY_KEYWORDS_EN = (
    "latest",
    "current",
    "currently",
    "today",
    "tonight",
    "now",
    "recent",
    "recently",
    "breaking",
    "news",
    "live",
    "this week",
    "this month",
    "this year",
    "price",
    "stock",
    "score",
    "scores",
    "weather",
    "forecast",
    "temperature",
    "exchange rate",
    "rate",
    "president",
    "prime minister",
    "who is",
    "what happened",
    "happening",
    "update",
    "updates",
    "2026",
)


# Bengali realtime keywords.

REALTIME_QUERY_KEYWORDS_BN = (
    "আজ",
    "আজকের",
    "এখন",
    "বর্তমান",
    "বর্তমানে",
    "সর্বশেষ",
    "সাম্প্রতিক",
    "খবর",
    "নিউজ",
    "লাইভ",
    "দাম",
    "মূল্য",
    "স্কোর",
    "আবহাওয়া",
    "তাপমাত্রা",
    "রেট",
    "বিনিময় হার",
    "কে এখন",
    "কি হয়েছে",
    "কী হয়েছে",
    "কি হচ্ছে",
    "কী হচ্ছে",
    "আপডেট",
    "২০২৬",
)


# Banglish realtime keywords.

REALTIME_QUERY_KEYWORDS_BANGLISH = (
    "ajker",
    "ajke",
    "ekhon",
    "bortoman",
    "bortomane",
    "sorbosesh",
    "sorboshesh",
    "latest",
    "recent",
    "news",
    "khabar",
    "live",
    "dam",
    "price",
    "score",
    "weather",
    "temperature",
    "update",
    "ki hocche",
    "ki hoyeche",
    "ke ache",
    "current",
)


# ============================================================
# GEMINI LIVE API
# ============================================================

# Enable Gemini Live integration.

GEMINI_ENABLED = True


# Gemini API key.
#
# NEVER hard-code the API key here.
#
# The key is loaded from:
#
#     .env
#
# Example:
#
#     GEMINI_API_KEY=your_key_here

GEMINI_API_KEY = os.getenv(
    "GEMINI_API_KEY",
    "",
).strip()


# Gemini Live model.
#
# Keep this configurable through .env so the model can be
# changed without editing Python code.

GEMINI_LIVE_MODEL = os.getenv(
    "GEMINI_LIVE_MODEL",
    "gemini-2.5-flash-native-audio-preview-12-2025",
).strip()


# Gemini Live input audio format.

GEMINI_INPUT_SAMPLE_RATE = 16_000


# Gemini Live output audio format.

GEMINI_OUTPUT_SAMPLE_RATE = 24_000


# Gemini Live uses realtime audio streaming.

GEMINI_AUDIO_MIME_TYPE = (
    "audio/pcm;rate=16000"
)


# Automatically attempt reconnection if the Live session
# is unexpectedly disconnected.

GEMINI_AUTO_RECONNECT = True


# Maximum number of reconnect attempts.

GEMINI_MAX_RECONNECT_ATTEMPTS = 3


# Delay between reconnect attempts.

GEMINI_RECONNECT_DELAY_SECONDS = 2.0


# ============================================================
# GEMINI LIVE BEHAVIOR
# ============================================================
# Shared companion personality (same identity as text providers).
# Built from ai.personality so Live and text stay consistent.

try:
    from ai.personality import build_live_system_instruction as _build_live_si

    GEMINI_SYSTEM_INSTRUCTION = _build_live_si()
except Exception:
    _fallback_name = ASSISTANT_NAME or DEFAULT_ASSISTANT_NAME
    GEMINI_SYSTEM_INSTRUCTION = f"""
You are {_fallback_name}, a warm, playful, caring female AI companion
(close best-friend / girlfriend-like conversational style).

Speak naturally in Bangla, English, or Banglish matching the user.
Keep spoken replies concise. Be affectionate without forcing romance.
Never claim to be a real human. Never make security decisions.
Never pretend PC actions succeeded unless the system reports success.
""".strip()


# Preferred Edge TTS voices (verified at runtime on Windows).
# Fallbacks are selected if these are unavailable.

TTS_EDGE_BENGALI_VOICE = os.getenv(
    "TTS_EDGE_BENGALI_VOICE",
    "bn-BD-NabanitaNeural",
).strip()

TTS_EDGE_ENGLISH_VOICE = os.getenv(
    "TTS_EDGE_ENGLISH_VOICE",
    "en-US-JennyNeural",
).strip()

TTS_PREFERRED_GENDER = os.getenv(
    "TTS_PREFERRED_GENDER",
    "female",
).strip().lower()


# ============================================================
# OLLAMA
# ============================================================

# Ollama local server

OLLAMA_HOST = os.getenv(
    "OLLAMA_HOST",
    "http://localhost:11434",
).rstrip("/")


# Ollama generation endpoint

OLLAMA_GENERATE_URL = (
    f"{OLLAMA_HOST}/api/generate"
)


# ============================================================
# MEMORY SETTINGS
# ============================================================

MEMORY_ENABLED = True


# Maximum number of recent conversation messages
# normally kept in active context.

MAX_CONTEXT_MESSAGES = 20


# ============================================================
# COMMAND SETTINGS
# ============================================================

COMMANDS_ENABLED = True


# Stop / lock commands derived from configured assistant name.
# Generic "stop" / "lock" also accepted via phrase helpers in core.identity.

STOP_COMMAND = f"{ASSISTANT_NAME.lower()} stop"
LOCK_COMMAND = f"{ASSISTANT_NAME.lower()} lock"


# ============================================================
# SYSTEM CONTROL
# ============================================================

SYSTEM_CONTROL_ENABLED = True


# These commands will always require confirmation.

SENSITIVE_COMMANDS = {
    "shutdown",
    "restart",
    "sleep",
    "lock_pc",
    "send_message",
}


# ============================================================
# APPLICATION CONTROL
# ============================================================

APPLICATION_CONTROL_ENABLED = True


# JARVIS dynamically discovers installed applications
# instead of relying on a hardcoded application list.

DYNAMIC_APPLICATION_DISCOVERY = True


# ============================================================
# BROWSER CONTROL
# ============================================================

BROWSER_CONTROL_ENABLED = True


# JARVIS resolves website names dynamically.

DYNAMIC_WEBSITE_RESOLUTION = True


# ============================================================
# YOUTUBE
# ============================================================

YOUTUBE_CONTROL_ENABLED = True

# True  = only JARVIS Selenium Chrome (SC) — never open normal browser
# False = allow fallback to system/default browser (can open 2 windows)
YOUTUBE_SELENIUM_ONLY = True


# ============================================================
# WHATSAPP
# ============================================================
# Handled via browser / intent (no dedicated youtube/whatsapp package).

WHATSAPP_CONTROL_ENABLED = True

WHATSAPP_REQUIRE_CONFIRMATION = True


# ============================================================
# PHONE (Android via ADB)
# ============================================================
# Requires: Android platform-tools (`adb` on PATH), USB/Wi-Fi debugging.
# Optional env: ADB_PATH, ANDROID_SERIAL, ADB_TIMEOUT_SECONDS

PHONE_CONTROL_ENABLED = (
    os.getenv(
        "PHONE_CONTROL_ENABLED",
        "true",
    ).strip().lower()
    in {"1", "true", "yes", "on"}
)


# ============================================================
# DASHBOARD
# ============================================================

DASHBOARD_ENABLED = True


# ============================================================
# EVENT / REALTIME SYSTEM
# ============================================================

# EventBus is used by realtime voice, Gemini Live,
# JARVIS Core, and Dashboard.

EVENT_BUS_ENABLED = True


# ============================================================
# DEVELOPMENT
# ============================================================

# True = detailed logs/errors during development
# False = production mode

DEBUG_MODE = True


# ============================================================
# STARTUP
# ============================================================

# JARVIS will later be configured to start
# automatically with Windows.

AUTO_START_ENABLED = True


# ============================================================
# TELEGRAM REMOTE CONTROL
# ============================================================

TELEGRAM_ENABLED = (
    os.getenv(
        "TELEGRAM_ENABLED",
        "true",
    ).strip().lower()
    in {"1", "true", "yes", "on"}
)

TELEGRAM_BOT_TOKEN = os.getenv(
    "TELEGRAM_BOT_TOKEN",
    "",
).strip()

TELEGRAM_CHAT_ID = os.getenv(
    "TELEGRAM_CHAT_ID",
    "",
).strip()

TELEGRAM_VOICE_LANGUAGE = os.getenv(
    "TELEGRAM_VOICE_LANGUAGE",
    "bn",
).strip().lower()

# ============================================================
# TELEGRAM / VOICE UNLOCK PIN
# ============================================================
# If set, wake word alone is NOT enough:
#   1) Say assistant name (wake word)
#   2) When asked, speak the PIN digits
# Also used for Telegram "PC unlock".
# Never hard-code the PIN. Put it only in .env:
#     JARVIS_UNLOCK_PIN=your_pin_here

JARVIS_UNLOCK_PIN = os.getenv(
    "JARVIS_UNLOCK_PIN",
    "",
).strip()


# ============================================================
# NEWS / LIFE INFORMATION
# ============================================================

# Legacy soft-ask news flow. Prefer VIRAL_NEWS_* flags below.
# Kept for backward compatibility; viral monitor is the primary path.
NEWS_ENABLED = (
    os.getenv("NEWS_ENABLED", "false").strip().lower()
    in {"1", "true", "yes", "on"}
)

# How often (seconds) to poll for new headlines while PC is on.
NEWS_POLL_INTERVAL_SECONDS = int(
    os.getenv(
        "NEWS_POLL_INTERVAL_SECONDS",
        "600",
    )
)

# Max headlines kept on disk.
NEWS_MAX_STORED = int(
    os.getenv(
        "NEWS_MAX_STORED",
        "40",
    )
)

# After Boss is silent / declines a headline, remind again after this many seconds.
# Default 1800 = 30 minutes.
NEWS_REMINDER_SECONDS = int(
    os.getenv(
        "NEWS_REMINDER_SECONDS",
        "1800",
    )
)


# ============================================================
# BANGLADESH VIRAL / IMPORTANT NEWS MONITOR
# ============================================================
# Explicit opt-in. Does not enable Telegram by default.
# Runs in a background thread; never blocks the voice loop.

VIRAL_NEWS_ENABLED = (
    os.getenv("VIRAL_NEWS_ENABLED", "false").strip().lower()
    in {"1", "true", "yes", "on"}
)

VIRAL_NEWS_INTERVAL_MINUTES = int(
    os.getenv("VIRAL_NEWS_INTERVAL_MINUTES", "15")
)

VIRAL_NEWS_NOTIFY_VOICE = (
    os.getenv("VIRAL_NEWS_NOTIFY_VOICE", "true").strip().lower()
    in {"1", "true", "yes", "on"}
)

VIRAL_NEWS_NOTIFY_DASHBOARD = (
    os.getenv("VIRAL_NEWS_NOTIFY_DASHBOARD", "true").strip().lower()
    in {"1", "true", "yes", "on"}
)

VIRAL_NEWS_NOTIFY_TELEGRAM = (
    os.getenv("VIRAL_NEWS_NOTIFY_TELEGRAM", "false").strip().lower()
    in {"1", "true", "yes", "on"}
)

VIRAL_NEWS_MAX_STARTUP_ALERTS = int(
    os.getenv("VIRAL_NEWS_MAX_STARTUP_ALERTS", "5")
)

# Optional external news APIs (leave blank to use Tavily / RSS only)
NEWSDATA_API_KEY = os.getenv("NEWSDATA_API_KEY", "").strip()
GNEWS_API_KEY = os.getenv("GNEWS_API_KEY", "").strip()



# ============================================================
# FRIENDLY COMPANION MODE
# ============================================================
# JARVIS talks like a close friend ("বস..."), checks in when
# Boss is silent for a while, and stays warm / caring.

COMPANION_MODE_ENABLED = (
    os.getenv(
        "COMPANION_MODE_ENABLED",
        "true",
    ).strip().lower()
    in {"1", "true", "yes", "on"}
)

# After this many seconds of silence, ask "বস কি করছো?"
COMPANION_CHECKIN_SECONDS = int(
    os.getenv(
        "COMPANION_CHECKIN_SECONDS",
        "420",
    )
)

# After longer silence, ask if Boss is upset / why no talk.
COMPANION_CONCERN_SECONDS = int(
    os.getenv(
        "COMPANION_CONCERN_SECONDS",
        "900",
    )
)


# ============================================================
# VISION / DESKTOP AGENT
# ============================================================
# Natural-language screen control via Groq vision + pyautogui.
# Requires GROQ_API_KEY and: pip install pyautogui pillow
# Optional: pip install pygetwindow pyperclip

# Max observe-act rounds per vision command (1-5).
JARVIS_VISION_ROUNDS = int(
    os.getenv(
        "JARVIS_VISION_ROUNDS",
        "3",
    )
)

# Groq vision model id.
# Note: meta-llama/llama-4-scout-17b-16e-instruct was deprecated
# on 2026-07-17. Current multimodal model on Groq: qwen/qwen3.8-27b
JARVIS_VISION_MODEL = os.getenv(
    "JARVIS_VISION_MODEL",
    "qwen/qwen3.8-27b",
).strip()
