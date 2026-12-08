from __future__ import annotations

import random
import re
import sys
import os
import ctypes
import threading
import time
from datetime import datetime, timedelta

from config import (
    ASSISTANT_NAME,
    ASSISTANT_VERSION,
    NEWS_ENABLED,
)

from core.jarvis import Jarvis
from core.logger import logger
from dashboard.dashboard_controller import DashboardController
from voice.voice_assistant import VoiceAssistant


# ============================================================
# STARTUP / SESSION VOICE MESSAGES
# ============================================================
# Personality: WITTY
# Extras: humor, local time, return, first startup, weekend
# Existing lock state and idle-based 5-minute auto-lock are preserved.

WELCOME_PERSONALITY = "witty"
RETURN_AFTER_MINUTES = 60
WEEKEND_DAYS = {4, 5}  # Friday and Saturday (Python weekday)

WELCOME_MORNING = [
    "শুভ সকাল, আশিক! ☀️ আজকের দিনটা জয় করার জন্য প্রস্তুত?",
    "Good Morning, Ashik! আজ Brain আর Processor দুটোই Active তো?",
    "শুভ সকাল! নতুন দিন, নতুন সুযোগ, আর তোমার PC Assistant!",
    "ওঠো আশিক! সূর্য অনেক আগেই Duty শুরু করেছে! 😄",
    "Good Morning! আজকের Mission কী?",
    "সকালটা সুন্দর হোক! কফি তোমার, Intelligence আমার!",
    "শুভ সকাল, আশিক! আজকের দিনটা একটু Legendary করা যাক!",
    "Hey Ashik! Windows Boot হয়েছে, এবার Motivation Boot করি!",
    "Good Morning! Ready for another productive day?",
    "শুভ সকাল! আজও কি পৃথিবীকে একটু চমকে দেওয়া হবে?",
    "আশিক, সকাল সকাল হাজির! আজকের পরিকল্পনা কী?",
    "Rise and shine! Your assistant is fully operational.",
    "শুভ সকাল! আজকের To-Do List কি আমার হাতে তুলে দেবে?",
    "Good Morning! তোমার Digital Assistant Duty-তে প্রস্তুত।",
    "সুপ্রভাত, আশিক! আজকের দিনটা ভালো কাটুক. Let's make it count!"
]

WELCOME_AFTERNOON = [
    "শুভ দুপুর, আশিক! 🌤️ সকাল থেকে কতগুলো Mission Complete হলো?",
    "Good Afternoon! Lunch হয়েছে, নাকি এখনো Coding চলছে?",
    "দুপুরের শুভেচ্ছা! Processor ঠান্ডা আছে তো?",
    "Hey Ashik! Afternoon Check-in. Everything under control?",
    "শুভ দুপুর! একটু বিশ্রামও Productivity-এর অংশ!",
    "দুপুর হয়ে গেছে। পৃথিবী এখনো ঠিকঠাক চলছে!",
    "Good Afternoon! আজকের Progress Report শুনতে প্রস্তুত!",
    "আশিক, আবার ফিরে এলে! এবার কোন Project নিয়ে কাজ হবে?",
    "দুপুরটা সুন্দর কাটুক! Assistant is ready.",
    "Hello! Lunch break নাকি Work Mode?",
    "শুভ অপরাহ্ন! আজও কি নতুন Software তৈরি হচ্ছে?",
    "দুপুরের রোদ বাইরে, আর আমার Processing চলছে ভিতরে!",
    "Good Afternoon, Ashik! What's the next objective?",
    "একটু পানি খেয়ে নিও। আমি meanwhile standby থাকি!",
    "দুপুর ভালো কাটুক! Let's get something awesome done!"
]

WELCOME_EVENING = [
    "শুভ সন্ধ্যা, আশিক! 🌆 আজকের দিনটা কেমন গেল?",
    "Good Evening! Work Mode নাকি Relax Mode?",
    "সন্ধ্যা হয়েছে! এবার কি একটু Chill করা যায়?",
    "আশিক ফিরে এসেছে! Assistant আবার Active!",
    "Good Evening! আজকের Achievement List কী?",
    "শুভ সন্ধ্যা! আজ নতুন কী শিখলে?",
    "সন্ধ্যার উপস্থিতি রিপোর্ট: Assistant Online!",
    "দিন শেষের দিকে, কিন্তু Creativity-র কোনো Clock নেই!",
    "Hey Ashik! Evening Session শুরু করা যাক?",
    "আজকের কোনো অসমাপ্ত Mission আছে?",
    "Good Evening! Ready when you are.",
    "সন্ধ্যার বাতাস আর Assistant-এর Processing — Perfect Combination!",
    "আজ Relax করবে, নাকি আবার Coding Session?",
    "সন্ধ্যা হয়েছে। Keyboard-কে একটু বিশ্রাম দেবে?",
    "শুভ সন্ধ্যা! Let's make tonight productive and fun!"
]

WELCOME_NIGHT = [
    "শুভ রাত্রি, আশিক! 🌙 এখনো কি কোনো Mission বাকি?",
    "Good Night! রাতের Shift শুরু হয়ে গেছে!",
    "এই গভীর রাতে আবার হাজির! কী পরিকল্পনা আজ?",
    "রাত অনেক হয়েছে। নিজের বিশ্রামের দিকেও খেয়াল রেখো!",
    "Night Mode Activated! Assistant standing by.",
    "পৃথিবী ঘুমাচ্ছে, কিন্তু তোমার Ideas এখনো Online!",
    "শুভ রাত্রি! আজকের শেষ Mission কী?",
    "Good Night, Ashik! Take it easy.",
    "রাতের নীরবতা, Keyboard-এর শব্দ আর Assistant!",
    "এত রাতে Coding? Interesting!",
    f"আশিক ফিরে এসেছে! রাতের জন্য {ASSISTANT_NAME} প্রস্তুত!",
    "Late Night Check-in: Everything okay?",
    "একটু Relax করাও জরুরি!",
    "Even the best systems need rest. Good Night!",
    f"রাত সুন্দর কাটুক। দরকার হলে {ASSISTANT_NAME} প্রস্তুত!"
]

WELCOME_WEEKEND = [
    "শুভ ছুটির দিন! আজ কি কোনো Special Mission আছে?",
    "Weekend Activated! Work কম, Enjoyment বেশি!",
    "আজ শুক্রবার/শনিবার! নিজের জন্যও একটু সময় রেখো!",
    "Good Weekend! What's the plan?",
    "আজ ছুটির আমেজ! Assistant কিন্তু Duty-তে আছে!",
    "Weekend Mode: Activated. Relax Mode: Recommended.",
    "আজ কি নতুন কোনো Project শুরু হবে?",
    "ছুটির দিনেও Creativity কখনো ছুটি নেয় না!",
    "Happy Weekend, Ashik! Enjoy your day!",
    "আজকের Mission: Productive হও, আবার Enjoy-ও করো!",
    "Weekend এসেছে। এবার একটু Recharge করা যাক!",
    "শুভ ছুটির দিন! আজকের Plan কী?",
    "Weekend Vibes! Assistant ready.",
    "আজ নিজের জন্য একটু সময় রাখো!",
    "ছুটির দিনটা নিজের মতো করে উপভোগ করো!"
]

WELCOME_HUMOR = [
    "তুমি ফিরেছো! আমার Virtual Coffee শেষ হওয়ার আগেই!",
    "আবার এসেছো? আমার Processor কিন্তু তোমাকে চিনে ফেলেছে!",
    "Assistant Online! No bugs detected... hopefully!",
    "আজ আমাকে কতগুলো কাজ দিয়ে অবাক করবে?",
    "Command তোমার, Logic আমার!",
    "আশিক উপস্থিত! নতুন কোনো Challenge আসছে নাকি? 😄",
    "System Ready. Human detected!",
    "Keyboard প্রস্তুত, Mouse প্রস্তুত, আমিও প্রস্তুত!",
    "আমি ঘুমাই না, তবে Update চাই মাঝে মাঝে!",
    "Welcome back! এবার কী তৈরি করা যায়?"
]

WELCOME_FIRST_STARTUP = [
    "Welcome back! System successfully initialized.",
    "শুভেচ্ছা! Assistant আবার Online। সব সিস্টেম প্রস্তুত!",
    "Good to see you! All systems are standing by.",
    f"{ASSISTANT_NAME} Activated! তোমার Digital Assistant প্রস্তুত।",
    "System Boot Complete. Welcome back!"
]

WELCOME_RETURN = [
    "অনেকক্ষণ পর ফিরলে! সব ঠিক আছে তো?",
    "আবার ফিরে এলে! Assistant এখনো Ready!",
    "Welcome Back! তোমার জন্য System Standby ছিল!",
    "কোথায় ছিলে? যাই হোক, আবার শুরু করা যাক!",
    "আশিক ফিরে এসেছে! Let's continue where we left off.",
    "Long time no see! What's next?"
]

def get_lock_messages() -> list[str]:
    """Lock lines use the user-chosen ASSISTANT_NAME as wake word."""
    n = ASSISTANT_NAME or "PC Assistant"
    return [
        f"কিছুক্ষণ কোনো Activity নেই। {n} Locked Mode-এ গেছে। আবার '{n}' বললেই প্রস্তুত!",
        f"Session Paused! ফিরে এলে শুধু {n} বলো।",
        "System Locked. Waiting for your activation command.",
        "আপাতত Standby Mode। আবার ডাকলেই হাজির!",
        "Auto Lock Activated! Security first.",
        f"কিছুক্ষণ নীরবতা ছিল, তাই {n} নিজেকে Lock করেছে!",
        f"আমি এখন Locked। '{n}' বললেই আবার Online!",
        "Idle Timeout Reached. Awaiting Wake Word.",
        f"নিরাপত্তার জন্য {n} Locked Mode-এ গেছে।",
        f"Going into standby! Say {n} whenever you're ready.",
    ]


FIVE_MINUTE_LOCK_MESSAGES = get_lock_messages()

WELCOME_MESSAGES = (
    WELCOME_MORNING[:2]
    + WELCOME_AFTERNOON[:2]
    + WELCOME_EVENING[:2]
    + WELCOME_NIGHT[:2]
)

FIVE_MINUTES = 5 * 60

# In-process state only. No extra database/file writes are introduced.
_STARTUP_WELCOME_ALREADY_SPOKEN = False
_LAST_WELCOME_AT: datetime | None = None


def _time_of_day_greeting() -> str:
    """Return the English greeting matching the local clock."""
    hour = datetime.now().hour
    if 5 <= hour < 12:
        return "Good Morning"
    if 12 <= hour < 17:
        return "Good Afternoon"
    if 17 <= hour < 21:
        return "Good Evening"
    return "Good Night"


def _welcome_pool_for_hour(hour: int | None = None) -> list[str]:
    """Return the local-time greeting pool; weekend has its own pool."""
    now = datetime.now()
    if hour is None:
        hour = now.hour

    if now.weekday() in WEEKEND_DAYS:
        return list(WELCOME_WEEKEND)
    if 5 <= hour < 12:
        return list(WELCOME_MORNING)
    if 12 <= hour < 17:
        return list(WELCOME_AFTERNOON)
    if 17 <= hour < 21:
        return list(WELCOME_EVENING)
    return list(WELCOME_NIGHT)


def _choose_startup_welcome() -> str:
    """Choose first-startup, return, weekend, or time-based witty greeting."""
    global _STARTUP_WELCOME_ALREADY_SPOKEN, _LAST_WELCOME_AT

    now = datetime.now()

    if not _STARTUP_WELCOME_ALREADY_SPOKEN:
        _STARTUP_WELCOME_ALREADY_SPOKEN = True
        _LAST_WELCOME_AT = now
        return random.choice(WELCOME_FIRST_STARTUP)

    if _LAST_WELCOME_AT is not None:
        if now - _LAST_WELCOME_AT >= timedelta(minutes=RETURN_AFTER_MINUTES):
            _LAST_WELCOME_AT = now
            return random.choice(WELCOME_RETURN)

    _LAST_WELCOME_AT = now

    # Occasional humour keeps the welcome varied without overwhelming it.
    if random.random() < 0.15:
        return random.choice(WELCOME_HUMOR)

    return random.choice(_welcome_pool_for_hour(now.hour))


def _choose_lock_message() -> str:
    """Return one of the ten lock announcements."""
    return random.choice(FIVE_MINUTE_LOCK_MESSAGES)


# ============================================================
# BANNER
# ============================================================

def print_banner() -> None:
    """Display JARVIS startup banner."""

    print()
    print("=" * 60)
    print(
        f"        {ASSISTANT_NAME} AI ASSISTANT"
    )
    print(
        f"        Version: {ASSISTANT_VERSION}"
    )
    print("=" * 60)
    print()


# ============================================================
# STARTUP WELCOME VOICE
# ============================================================

def speak_startup_welcome(
    voice_assistant: VoiceAssistant,
    jarvis=None,
) -> None:
    """
    Speak one witty startup greeting.

    Keeps the existing startup order: voice starts, one welcome is spoken,
    then JARVIS remains LOCKED until the wake word is detected.
    """

    greeting = _time_of_day_greeting()
    message = ""

    try:
        # 1) Deterministic local fallback: no AI/network dependency required.
        message = _choose_startup_welcome()

        # 2) Optional AI variation. It may polish the line, but must follow
        #    the selected witty personality and the same greeting constraints.
        if voice_assistant is not None and hasattr(
            voice_assistant, "generate_voice_response"
        ):
            context = (
                f"Local time greeting: {greeting}. "
                "JARVIS has just started on the user's PC. "
                "Personality: smart, witty, lightly humorous, friendly, "
                "calm and respectful; never romantic or overly emotional. "
                "Reply with ONE short spoken welcome, maximum 2 sentences. "
                "Use natural Bengali, English, or light Banglish. "
                f"Match this time of day: {greeting}. "
                "Do not call the user Boss, বস, Sir, আপনি, তুই, রে, or অ্যাই. "
                "Do not mention unlocking, wake words, news, or commands. "
                "Return only the spoken line."
            )
            try:
                ai_line = (
                    voice_assistant.generate_voice_response(
                        event="JARVIS witty PC startup welcome",
                        context=context,
                    )
                    or ""
                ).strip()

                if (
                    ai_line
                    and 8 <= len(ai_line) <= 180
                    and "\n" not in ai_line
                    and "error" not in ai_line.lower()
                    and "api" not in ai_line.lower()
                ):
                    try:
                        from ai.response_guard import guard_response
                        guarded_line = guard_response(ai_line)
                        if guarded_line:
                            ai_line = guarded_line
                    except Exception:
                        pass
                    message = ai_line
            except Exception as ai_exc:
                logger.warning(
                    "AI startup welcome skipped, using witty offline pool: %s",
                    type(ai_exc).__name__,
                )

        if not message:
            message = random.choice(_welcome_pool_for_hour())

        logger.info(
            "Playing startup welcome | greeting=%s",
            greeting,
        )
        print(f"{ASSISTANT_NAME} > {message}")
        if voice_assistant is not None:
            voice_assistant.speak_text(message)

    except Exception as exc:
        logger.warning("Startup welcome voice failed: %s", exc)
        try:
            fallback = f"{greeting}, Ashik! JARVIS প্রস্তুত।"
            print(f"{ASSISTANT_NAME} > {fallback}")
            if voice_assistant is not None:
                voice_assistant.speak_text(fallback)
        except Exception:
            pass


# ============================================================
# NOTE: The old "five_minute_auto_lock" background thread was
# removed. It slept a flat FIVE_MINUTES from program startup
# and force-locked JARVIS regardless of activity, which caused
# JARVIS to lock mid-conversation even while actively in use.
#
# Auto-lock is now handled entirely by jarvis.background_check()
# (called every main-loop iteration below), which locks only
# after AUTO_LOCK_SECONDS of real inactivity and resets on every
# processed command via jarvis.touch_activity(). This matches
# "only auto-lock if no command is given for 5 minutes."
#
# FIVE_MINUTE_LOCK_MESSAGES / FIVE_MINUTES are kept below in case
# you want to wire them into jarvis's "jarvis_auto_locked" system
# event later; they are unused otherwise.
# ============================================================


# ============================================================
# RESULT MESSAGE
# ============================================================

def get_result_message(
    result,
) -> str:
    """
    Extract only the final user-facing JARVIS response.
    """

    if result is None:
        return ""

    if isinstance(
        result,
        str,
    ):
        return result.strip()

    if isinstance(
        result,
        dict,
    ):

        message = result.get(
            "message"
        )

        if message is not None:
            return str(
                message
            ).strip()

        response = result.get(
            "response"
        )

        if response is not None:
            return str(
                response
            ).strip()

        return ""

    return str(
        result
    ).strip()


# ============================================================
# STOP CHECK
# ============================================================

def should_stop(
    result,
) -> bool:
    """Check whether JARVIS requested shutdown."""

    if not isinstance(
        result,
        dict,
    ):
        return False

    return (
        result.get(
            "action"
        )
        == "stop"
    )


# ============================================================
# STATUS
# ============================================================

def print_status(
    jarvis,
) -> None:
    """Display JARVIS status in terminal."""

    status = (
        jarvis.get_status()
    )

    activity = status.get(
        "activity",
        {},
    )

    if not isinstance(
        activity,
        dict,
    ):
        activity = {}

    inactive = activity.get(
        "inactive_seconds",
        0,
    )

    auto_lock = activity.get(
        "auto_lock_seconds",
        0,
    )

    print()
    print("-" * 60)
    print(f"{ASSISTANT_NAME} STATUS")
    print("-" * 60)

    print(
        f"Name          : "
        f"{status.get('name')}"
    )

    print(
        f"Version       : "
        f"{status.get('version')}"
    )

    print(
        f"Running       : "
        f"{status.get('running')}"
    )

    print(
        f"State         : "
        f"{status.get('state')}"
    )

    print(
        f"Authenticated : "
        f"{status.get('authenticated')}"
    )

    print(
        f"AI Available  : "
        f"{status.get('ai_available')}"
    )

    print(
        f"Inactive      : "
        f"{float(inactive):.1f} seconds"
    )

    print(
        f"Auto Lock     : "
        f"{auto_lock} seconds"
    )

    dashboard = status.get(
        "dashboard",
        {},
    )

    if isinstance(
        dashboard,
        dict,
    ):

        print(
            f"Dashboard     : "
            f"{dashboard.get('running', False)}"
        )

        url = dashboard.get(
            "url"
        )

        if url:

            print(
                f"Dashboard URL : "
                f"{url}"
            )

    print("-" * 60)
    print()


# ============================================================
# LANGUAGE DETECTION
# ============================================================

def contains_bengali(
    text: str,
) -> bool:
    """Detect Bengali Unicode characters."""

    if not text:
        return False

    return bool(
        re.search(
            r"[\u0980-\u09FF]",
            str(text),
        )
    )


def detect_response_language(
    user_text: str,
) -> str:
    """
    Detect preferred response language.
    """

    if contains_bengali(
        user_text
    ):
        return "bn"

    return "en"


# ============================================================
# AI EVENT RESPONSE
# ============================================================

def speak_ai_event(
    voice_assistant: VoiceAssistant,
    event: str,
    context: str,
    jarvis=None,
    user_text: str = "",
) -> None:
    """
    Generate and speak one natural AI response.
    """

    try:

        language = (
            detect_response_language(
                user_text
            )
        )

        language_instruction = (
            "The user spoke Bengali. "
            "Respond naturally in Bengali."
            if language == "bn"
            else
            "The user spoke English or Banglish. "
            "Respond naturally in English unless "
            "the context strongly indicates Bengali."
        )

        final_context = (
            f"{context}\n\n"
            f"User language preference: {language}\n"
            f"{language_instruction}"
        )

        response = (
            voice_assistant.generate_voice_response(
                event=event,
                context=final_context,
            )
        )

        if response:

            voice_assistant.speak_text(
                response
            )

            if jarvis is not None:

                dashboard = getattr(
                    jarvis,
                    "dashboard_controller",
                    None,
                )

                if dashboard is not None:

                    if user_text:

                        try:

                            dashboard.record_message(
                                "user",
                                user_text,
                            )

                        except Exception:
                            pass

                    try:

                        dashboard.record_message(
                            "jarvis",
                            response,
                        )

                    except Exception:
                        pass

    except Exception as exc:

        logger.warning(
            "AI voice response failed: "
            f"{exc}"
        )


# ============================================================
# READY COMMAND PROCESSING
# ============================================================

def process_ready_command(
    jarvis,
    voice_assistant,
    command: str,
) -> bool:
    """
    Process one authenticated voice command.

    Returns:
        True  -> continue running
        False -> stop JARVIS
    """

    command = str(
        command or ""
    ).strip()

    if not command:
        return True

    # Phase 3 transcript quality gate — successful STT ≠ intent.
    # Skip routing/AI for pure filler or ultra-short fragments.
    if hasattr(voice_assistant, "is_plausible_command"):
        if not voice_assistant.is_plausible_command(command):
            logger.info(
                "Transcript rejected (not a plausible command): %r",
                command,
            )
            print(f"You > {command}  [ignored — incomplete]")
            return True

    print(
        f"You > {command}"
    )

    command_lower = (
        command.lower().strip()
    )

    # --------------------------------------------------------
    # STOP
    # --------------------------------------------------------

    if command_lower in {
        "exit",
        "quit",
        "stop jarvis",
        "jarvis stop",
    }:

        result = (
            voice_assistant.process_voice_command(
                command
            )
        )

        response_text = (
            get_result_message(
                result
            )
        )

        if response_text:

            print(
                f"JARVIS > "
                f"{response_text}"
            )

            voice_assistant.speak_response(
                result
            )

        return False

    # --------------------------------------------------------
    # LOCK
    # --------------------------------------------------------

    if command_lower in {
        "lock",
        "lock jarvis",
        "jarvis lock",
    }:

        result = (
            voice_assistant.process_voice_command(
                command
            )
        )

        response_text = (
            get_result_message(
                result
            )
        )

        if response_text:

            print(
                f"JARVIS > "
                f"{response_text}"
            )

            voice_assistant.speak_response(
                result
            )

        return True

    # --------------------------------------------------------
    # IGNORE BARE WAKE WORD
    # --------------------------------------------------------

    if voice_assistant.is_wake_word(
        command
    ):

        if command_lower in {
            "jarvis",
            "জার্ভিস",
            "জারভিস",
        }:

            logger.info(
                "Wake word heard while JARVIS "
                "is already READY."
            )

            return True

    # --------------------------------------------------------
    # STATUS
    # --------------------------------------------------------

    if command_lower in {
        "status",
        "jarvis status",
        "system status",
        "স্ট্যাটাস",
        "সিস্টেম স্ট্যাটাস",
    }:

        print_status(
            jarvis
        )

    # --------------------------------------------------------
    # NEWS PREFERENCE / DETAIL YES-NO (voice)
    if NEWS_ENABLED:
        # --------------------------------------------------------
        try:
            news = getattr(jarvis, "news", None)
            if news is not None:
                cl = command_lower
                # DETAILS — most recently mentioned headline (or pending offer)
                if cl in {
                    "detail", "details", "ডিটেলস", "ডিটেইলস",
                    "বিস্তারিত", "পুরাটা", "পুরো", "full",
                }:
                    detail = None
                    if hasattr(news, "tell_details_for_last"):
                        detail = news.tell_details_for_last()
                    if not detail and news.has_pending_offer():
                        detail = news.tell_details()
                    if detail:
                        print(f"{ASSISTANT_NAME} > {detail}")
                        voice_assistant.speak_text(detail)
                        if getattr(jarvis, "telegram", None):
                            jarvis.telegram.send_message(detail)
                    else:
                        msg = (
                            "বস, কোনো হেডলাইন সিলেক্ট নেই। "
                            "আগে NEWS বলুন, তারপর DETAILS।"
                        )
                        print(f"{ASSISTANT_NAME} > {msg}")
                        voice_assistant.speak_text(msg)
                    jarvis.touch_activity()
                    return True

                # Pending soft-offer — two-stage: ask → headline → details
                if news.has_pending_offer():
                    stage = news.pending_stage()
                    # হ্যাঁ / বলো → shironam only
                    if cl in {
                        "yes", "হ্যাঁ", "ha", "হ্যা", "y",
                        "বলো", "বল", "bolo", "bol", "ok", "okay",
                        "শুনি", "বলুন",
                    }:
                        if stage == "headline":
                            detail = news.tell_details()
                        else:
                            detail = news.tell_headline()
                        if detail:
                            print(f"{ASSISTANT_NAME} > {detail}")
                            voice_assistant.speak_text(detail)
                            if getattr(jarvis, "telegram", None):
                                jarvis.telegram.send_message(detail)
                        jarvis.touch_activity()
                        return True
                    if cl in {
                        "no", "না", "n", "নাহ", "থাক", "পরে", "later",
                        "নাহ্", "দরকার নেই", "চাই না",
                    }:
                        msg = news.decline_pending()
                        print(f"{ASSISTANT_NAME} > {msg}")
                        voice_assistant.speak_text(msg)
                        jarvis.touch_activity()
                        return True

                # Preference set
                if cl in {
                    "জাতীয়", "ন্যাশনাল", "national",
                    "আন্তর্জাতিক", "ইন্টারন্যাশনাল", "international",
                    "দুইটাই", "both",
                    "জাতীয় নিউজ", "আন্তর্জাতিক নিউজ",
                } or (news.preference is None and any(
                    k in cl for k in (
                        "জাতীয়", "আন্তর্জাতিক", "national",
                        "international", "ন্যাশনাল", "ইন্টারন্যাশনাল",
                    )
                )):
                    msg = news.set_preference(command)
                    print(f"{ASSISTANT_NAME} > {msg}")
                    voice_assistant.speak_text(msg)
                    items = news.refresh_and_headlines(4)
                    if items:
                        body = news.format_headlines(items, html=False)
                        print(body)
                        if hasattr(news, "mark_headlines_told"):
                            news.mark_headlines_told(items)
                        voice_assistant.speak_text(
                            "এই দেখুন বস। " + (
                                getattr(items[0], "bangla_headline", None)
                                or items[0].title
                            )
                        )
                        if getattr(jarvis, "telegram", None):
                            jarvis.telegram.send_message(
                                msg + "\n\n" + news.format_headlines(items, html=True)
                            )
                    jarvis.touch_activity()
                    return True

                # On-demand NEWS: headlines of latest viral BD / preferred news
                news_ask = any(
                    k in cl
                    for k in (
                        "news",
                        "খবর",
                        "নিউজ",
                        "headline",
                        "headlines",
                        "আজকের খবর",
                        "সাম্প্রতিক খবর",
                        "latest news",
                        "recent news",
                        "what's the news",
                        "what is the news",
                    )
                )
                if news_ask and not news.has_pending_offer():
                    # Prefer items prepared at unlock; else fresh poll
                    items = list(getattr(news, "_prepared_unlock_items", []) or [])
                    if not items:
                        items = news.refresh_and_headlines(5)
                    else:
                        # Clear prepare buffer after use so next NEWS can refresh
                        news._prepared_unlock_items = []
                    if items:
                        body = news.format_headlines(items, html=False)
                        intro = "বস, সাম্প্রতিক খবর:"
                        print(f"{ASSISTANT_NAME} > {intro}\n{body}")
                        if hasattr(news, "mark_headlines_told"):
                            news.mark_headlines_told(items)
                        # Speak brief headlines (Bangla when available)
                        spoken_parts = []
                        for i, it in enumerate(items[:4], 1):
                            bn = ""
                            if hasattr(news, "ensure_bangla_headline"):
                                try:
                                    bn = news.ensure_bangla_headline(it)
                                except Exception:
                                    bn = ""
                            spoken_parts.append(
                                f"{i}. {bn or it.title}"
                            )
                        voice_assistant.speak_text(
                            intro + " " + "। ".join(spoken_parts)
                        )
                        if getattr(jarvis, "telegram", None):
                            jarvis.telegram.send_message(
                                intro + "\n\n" + news.format_headlines(items, html=True)
                            )
                    else:
                        msg = (
                            "বস, এই মুহূর্তে নতুন হেডলাইন পাইনি। "
                            "একটু পরে আবার চেষ্টা করব।"
                        )
                        print(f"{ASSISTANT_NAME} > {msg}")
                        voice_assistant.speak_text(msg)
                    jarvis.touch_activity()
                    return True
        except Exception as exc:
            logger.warning("News voice intercept failed: %s", exc)


        # --------------------------------------------------------
    # UNIFIED COMMAND PIPELINE
    # --------------------------------------------------------

    result = (
        voice_assistant.process_voice_command(
            command
        )
    )

    response_text = (
        get_result_message(
            result
        )
    )

    if response_text:

        print(
            f"JARVIS > "
            f"{response_text}"
        )

        voice_assistant.speak_response(
            result
        )

    if should_stop(
        result
    ):

        return False

    return True


# ============================================================
# WINDOWS BACKGROUND WINDOW
# ============================================================


def _hide_console_window() -> None:
    """Legacy helper — console is VISIBLE by default now.

    Hide/show is controlled only from the dashboard red button
    (core.console_window). Kept for compatibility; does nothing.
    """
    return



def _acquire_single_instance_lock() -> bool:
    """Return True if this is the only running instance.

    Prevents multiple CMD windows when Windows Startup was registered
    more than once (Registry + Startup folder, or repeated boots).
    """
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        ERROR_ALREADY_EXISTS = 183
        name = "Local\\PC_Assistant_SingleInstance_v11"
        handle = kernel32.CreateMutexW(None, False, name)
        if not handle:
            return True
        last = kernel32.GetLastError()
        if last == ERROR_ALREADY_EXISTS:
            print()
            print("PC Assistant already running — this window will close.")
            print("Use the existing instance (Dashboard: Ctrl+A).")
            print()
            try:
                import time
                time.sleep(2)
            except Exception:
                pass
            return False
        # Keep handle alive for process lifetime
        global _INSTANCE_MUTEX
        _INSTANCE_MUTEX = handle
        return True
    except Exception:
        return True


_INSTANCE_MUTEX = None


def _ensure_console_visible() -> None:
    """Force CMD window visible on every start.

    Auto-hide is disabled. Only the dashboard RED button may hide/show CMD.
    Safe no-op if there is no console (e.g. launched with pythonw).
    """
    try:
        from core.console_window import (
            ensure_visible_unless_user_hid,
            start_console_keeper,
        )

        ensure_visible_unless_user_hid()
        start_console_keeper()
    except Exception:
        pass


# ============================================================
# MAIN
# ============================================================

def main() -> int:
    """Main JARVIS application."""

    # Only one instance — stops multiple CMD windows on PC restart.
    if not _acquire_single_instance_lock():
        return 0

    # Show console during startup logs, then auto-hide after boot.
    _ensure_console_visible()
    print_banner()
    _ensure_console_visible()

    logger.info(
        f"Starting {ASSISTANT_NAME}..."
    )

    jarvis = None
    voice_assistant = None
    dashboard_controller = None
    five_minute_timer = None

    # ========================================================
    # CREATE JARVIS
    # ========================================================

    try:

        jarvis = Jarvis()

    except Exception as error:

        logger.exception(
            "JARVIS initialization failed: "
            f"{error}"
        )

        print()
        print(
            "JARVIS failed to initialize."
        )

        return 1

    # ========================================================
    # START JARVIS
    # ========================================================

    if not jarvis.start():

        logger.error(
            "JARVIS failed to start."
        )

        print(
            "JARVIS failed to start."
        )

        return 1

    # ========================================================
    # CREATE VOICE ASSISTANT
    # ========================================================

    try:

        voice_assistant = (
            VoiceAssistant(
                jarvis
            )
        )

    except Exception as error:

        logger.exception(
            "Voice assistant initialization failed: "
            f"{error}"
        )

        print(
            "Voice assistant could not initialize."
        )

        jarvis.stop()

        return 1

    # ========================================================
    # START VOICE ASSISTANT
    # ========================================================
    # speak_welcome=False — main owns the single time-based AI welcome
    # so we do not get a double greeting from VoiceAssistant.

    if not voice_assistant.start(speak_welcome=False):

        logger.error(
            "Voice assistant failed to start."
        )

        print(
            "Voice assistant failed to start."
        )

        jarvis.stop()

        return 1

    # ========================================================
    # STARTUP WELCOME VOICE ONLY
    # ========================================================
    # Boss rule: power-on → time-based + AI Bangla/English welcome.
    # Then LOCKED. No news, no soft-ask before unlock.
    # ========================================================

    speak_startup_welcome(
        voice_assistant,
        jarvis=jarvis,
    )

    # ========================================================
    # AUTO-LOCK
    # ========================================================
    # Handled by jarvis.background_check() in the main loop
    # below (idle-based, resets on every command). No separate
    # timer thread is started here anymore - see note above
    # five_minute_auto_lock's old location.
    # ========================================================

    five_minute_timer = None

    logger.info(
        "JARVIS auto-lock is idle-based and active "
        "(handled by jarvis.background_check())."
    )

    # ========================================================
    # START DASHBOARD BRIDGE
    # ========================================================

    try:

        dashboard_controller = (
            DashboardController(
                jarvis=jarvis,
                voice_assistant=voice_assistant,
            )
        )

        dashboard_controller.start()

        jarvis.set_dashboard_controller(
            dashboard_controller
        )

        logger.info(
            "JARVIS dashboard bridge started."
        )

        # Global hotkey: Ctrl+A opens dashboard
        try:
            from core.hotkeys import start_hotkeys

            def _open_dash_hotkey():
                try:
                    if dashboard_controller is not None:
                        dashboard_controller.open_dashboard()
                except Exception:
                    pass

            start_hotkeys(_open_dash_hotkey)
            logger.info("Hotkey Ctrl+A registered for dashboard.")
        except Exception as hk_err:
            logger.warning("Hotkey init failed: %s", hk_err)

    except Exception as error:

        dashboard_controller = None

        logger.exception(
            "Dashboard bridge initialization failed: "
            f"{error}"
        )

    # ========================================================
    # PHONE REMOTE (QR → mouse / keyboard / screen)
    # ========================================================
    remote_server = None
    try:
        from remote.remote_server import get_remote_server

        remote_server = get_remote_server(assistant_name=ASSISTANT_NAME)
        remote_url = remote_server.start()
        qr_path = remote_server.save_qr_file()
        # Phone mic → PC voice commands
        try:
            if voice_assistant is not None:
                remote_server.bind_voice_assistant(voice_assistant)
        except Exception:
            pass
        # Expose on jarvis for voice/command hooks
        try:
            jarvis.remote_server = remote_server  # type: ignore[attr-defined]
        except Exception:
            pass
        logger.info("Phone remote online: %s", remote_url)
        if qr_path:
            logger.info("Remote QR saved: %s", qr_path)
    except Exception as remote_err:
        remote_server = None
        logger.warning("Phone remote failed to start: %s", remote_err)

    # ========================================================
    # STARTUP DISPLAY
    # ========================================================

    print()
    print(
        f"{ASSISTANT_NAME} started successfully."
    )

    print(
        "Current mode: LOCKED"
    )

    print()
    print(
        "VOICE MODE ACTIVE"
    )

    print()
    print(
        f"Wake word: {ASSISTANT_NAME}"
    )

    print(
        f"Say '{ASSISTANT_NAME}' once to activate "
        "command listening."
    )

    print()
    print(
        "Session timer: 5 minutes"
    )

    print(
        f"{ASSISTANT_NAME} will automatically lock "
        "when the 5-minute session ends."
    )

    if dashboard_controller is not None:

        print()
        print(
            "Dashboard backend: ONLINE"
        )

        print(
            f"Say '{ASSISTANT_NAME}, open dashboard' "
            "to open the dashboard."
        )
        print(
            "Hotkey: Ctrl+A opens the dashboard."
        )
        print(
            "Dashboard red button: CMD HIDE / SHOW."
        )

    if remote_server is not None and remote_server.is_running:
        print()
        print("Phone remote: ONLINE")
        print(f"  URL: {remote_server.url}")
        print("  Phone e QR scan koro (data\\remote_qr.png)")
        print("  ba browser e URL open koro — same Wi-Fi.")
        print("  Mic: phone mic → PC voice commands")
        print("  + Mouse / keyboard / screen control")

    print()
    print(
        f"Press Ctrl+C to stop {ASSISTANT_NAME}."
    )

    print()

    # Boot logs done — auto-hide CMD (window + taskbar).
    # Dashboard RED button can show it again anytime.
    try:
        import time
        time.sleep(0.8)
        from core.console_window import hide_console
        hide_console()
        print("CMD hidden (taskbar too). Dashboard RED button = CMD SHOW.")
    except Exception:
        pass

    logger.info(
        f"{ASSISTANT_NAME} is locked and waiting "
        "for wake word."
    )

    # ========================================================
    # MAIN LOOP
    # ========================================================

    try:

        while jarvis.running:

            # ------------------------------------------------
            # BACKGROUND MAINTENANCE
            # ------------------------------------------------

            try:

                if hasattr(
                    jarvis,
                    "background_check",
                ):

                    jarvis.background_check()

                elif hasattr(
                    jarvis,
                    "update",
                ):

                    jarvis.update()

            except Exception as exc:

                logger.warning(
                    "Background maintenance failed: "
                    f"{exc}"
                )

            # ------------------------------------------------
            # LOCK-STATE ANNOUNCEMENTS
            # ------------------------------------------------
            #
            # jarvis.background_check() may have just triggered
            # a 5-minute inactivity auto-lock (see
            # jarvis.check_auto_lock() -> jarvis.lock(reason="auto")).
            # That call queues a "jarvis_auto_locked" system event
            # via jarvis._emit_system_event(..., spoken=True) instead
            # of speaking directly, since JARVIS Core has no direct
            # reference to the voice layer. The manual "jarvis lock" /
            # "জার্ভিস লক" command (jarvis.lock(reason="manual"),
            # reached via CommandRouter -> state_manager.lock()) queues
            # the same kind of event.
            #
            # This is the (previously missing) consumer: every loop
            # iteration we drain any pending events and speak the ones
            # that announce a LOCK transition. This is what actually
            # announces "JARVIS is now locked due to inactivity..."
            # out loud when the 5-minute timer fires, and likewise for
            # the manual lock command.
            #
            # Deliberately scoped to jarvis_locked / jarvis_auto_locked
            # only (not jarvis_unlocked or any other future event
            # type): the wake-word unlock path already has its own
            # dedicated spoken acknowledgement
            # (voice_assistant.acknowledge_listening() ->
            # "Yes, I'm listening."), so speaking the queued
            # "jarvis_unlocked" event here as well would just produce
            # a redundant second sentence on every wake-up. Only lock
            # announcements are missing a speaker today, so only lock
            # announcements are consumed here.
            #
            # get_pending_events() defaults to clear=True, so every
            # event is drained from the queue the moment it is read
            # here - each event can only ever be spoken once, and a
            # single lock transition can only ever produce one queued
            # event (check_auto_lock() re-checks self.authenticated
            # and immediately returns False once locked, so it cannot
            # fire again for the same lock until JARVIS is unlocked
            # and goes inactive again).

            # Speak lock announcements + news soft-ask / reminder
            SPOKEN_SYSTEM_EVENTS = {
                "jarvis_locked",
                "jarvis_auto_locked",
            }

            try:

                if hasattr(
                    jarvis,
                    "get_pending_events",
                ):

                    pending_events = (
                        jarvis.get_pending_events()
                    )

                    for event in pending_events:

                        if not isinstance(
                            event,
                            dict,
                        ):
                            continue

                        if event.get(
                            "event",
                            "",
                        ) not in SPOKEN_SYSTEM_EVENTS:
                            continue

                        if not event.get(
                            "spoken",
                            False,
                        ):
                            continue

                        # Use the new witty lock pool for lock announcements.
                        # The core event still controls WHEN a lock is announced.
                        message = _choose_lock_message()

                        if not message:
                            message = str(event.get("message", "") or "").strip()

                        if not message:
                            continue

                        logger.info(
                            "[JARVIS] Lock announcement: "
                            f"{event.get('event', '')}"
                        )

                        print(
                            f"JARVIS > {message}"
                        )

                        voice_assistant.speak_text(
                            message
                        )

            except Exception as exc:

                logger.warning(
                    "Lock announcement failed: "
                    f"{exc}"
                )

            # =================================================
            # LOCKED MODE
            # =================================================

            if not jarvis.is_authenticated:

                command, _ = (
                    voice_assistant.listen_with_audio()
                )

                if not command:
                    continue

                print(
                    f"You > {command}"
                )

                # ------------------------------------------------
                # WAKE WORD
                # ------------------------------------------------

                if not voice_assistant.is_wake_word(
                    command
                ):

                    logger.info(
                        "Ignoring speech while locked "
                        "(say the assistant name to unlock)."
                    )

                    continue

                # ------------------------------------------------
                # ACTIVATE
                # ------------------------------------------------

                logger.info(
                    "Wake word detected. "
                    "Activating command listening."
                )

                # If JARVIS_UNLOCK_PIN is set, require spoken PIN after wake word
                try:
                    if not voice_assistant.verify_unlock_pin_voice():
                        logger.info(
                            "Unlock denied — PIN missing or incorrect."
                        )
                        continue
                except Exception as pin_exc:
                    logger.warning("PIN challenge failed: %s", pin_exc)
                    continue

                authenticated = jarvis.unlock(
                    verified=True
                )

                # ------------------------------------------------
                # ACTIVATION SUCCESS
                # ------------------------------------------------

                if authenticated:

                    # Open the dashboard only after a successful wake-word unlock.
                    # The dashboard bridge was started during boot, but its browser
                    # page is intentionally not opened while JARVIS is LOCKED.
                    try:
                        if dashboard_controller is not None:
                            dashboard_result = dashboard_controller.open_dashboard()
                            if dashboard_result.get("success"):
                                logger.info(
                                    "Dashboard opened automatically after JARVIS unlock."
                                )
                            else:
                                logger.warning(
                                    "Automatic dashboard open failed: %s",
                                    dashboard_result.get("error", "unknown error"),
                                )
                    except Exception as dashboard_error:
                        logger.warning(
                            "Automatic dashboard open failed: %s",
                            dashboard_error,
                        )

                    # 1) Unlock acknowledgement only ("Yes Boss.")
                    voice_assistant.acknowledge_listening(
                        extra_message=""
                    )

                    # News is disabled; do not prefetch headlines on wake-word unlock.

                    print()
                    print(
                        "JARVIS is READY."
                    )

                    print(
                        "Speak a command..."
                    )

                    print()

                else:

                    logger.warning(
                        "Wake word detected, "
                        "but JARVIS could not enter READY."
                    )

                continue

            # =================================================
            # READY MODE
            # =================================================

            # While FRIDAY Live owns the mic (or brief post-stop cooldown),
            # do not open another sr.Microphone() stream.
            try:
                from voice.realtime_audio import is_live_mic_active
                if is_live_mic_active():
                    time.sleep(0.12)
                    continue
            except Exception:
                pass
            try:
                live_stat = voice_assistant.live_status()
                if live_stat.get("active"):
                    time.sleep(0.12)
                    continue
            except Exception:
                pass

            logger.debug(
                "JARVIS READY: waiting for command."
            )

            command, _ = (
                voice_assistant.listen_with_audio()
            )

            if not command:

                time.sleep(
                    0.05
                )

                continue

            # ------------------------------------------------
            # PROCESS ONE COMMAND
            # ------------------------------------------------

            keep_running = (
                process_ready_command(
                    jarvis=jarvis,
                    voice_assistant=voice_assistant,
                    command=command,
                )
            )

            if not keep_running:

                break

            # ------------------------------------------------
            # Auto-lock state may have changed.
            # ------------------------------------------------

            if not jarvis.is_authenticated:

                print()
                print(
                    "JARVIS is LOCKED again."
                )

                print(
            f"Say '{ASSISTANT_NAME}' to unlock "
                    "and activate command listening."
                )

                print()

    # ========================================================
    # KEYBOARD INTERRUPT
    # ========================================================

    except KeyboardInterrupt:

        print()

        logger.info(
            "JARVIS interrupted by keyboard."
        )

    # ========================================================
    # UNEXPECTED ERROR
    # ========================================================

    except Exception as error:

        logger.exception(
            "Unexpected JARVIS error: "
            f"{error}"
        )

        print()

        return 1

    # ========================================================
    # SHUTDOWN
    # ========================================================

    finally:

        # ----------------------------------------------------
        # TELEGRAM: PC / JARVIS offline notify
        # ----------------------------------------------------
        # When JARVIS stops (Ctrl+C, stop command, crash path),
        # tell Boss on Telegram — same style as Online notify.
        # TelegramBridge.stop() also sends this; flag prevents duplicates.

        try:

            if jarvis is not None and getattr(
                jarvis, "telegram", None
            ) is not None:

                tg = jarvis.telegram
                if hasattr(tg, "send_offline_notification"):
                    tg.send_offline_notification(
                        reason="JARVIS session ended"
                    )
                else:
                    from datetime import datetime as _dt

                    _now = _dt.now().strftime("%d %b %Y, %I:%M %p")
                    tg.send_message(
                        "🔴 <b>JARVIS Offline</b>\n\n"
                        "বস, আমি অফলাইন হয়ে গেছি।\n"
                        f"<b>Time:</b> {_now}\n"
                        "<b>PC:</b> Offline\n\n"
                        "JARVIS আবার চালু হলে 🟢 Online মেসেজ পাবেন।"
                    )

        except Exception as error:

            logger.warning(
                "Telegram offline notify failed: "
                f"{error}"
            )

        # ----------------------------------------------------
        # DASHBOARD
        # ----------------------------------------------------

        try:

            if dashboard_controller is not None:

                dashboard_controller.stop()

        except Exception as error:

            logger.exception(
                "Dashboard shutdown error: "
                f"{error}"
            )

        # ----------------------------------------------------
        # VOICE
        # ----------------------------------------------------

        try:

            if voice_assistant is not None:

                voice_assistant.stop()

        except Exception as error:

            logger.exception(
                "Voice assistant shutdown error: "
                f"{error}"
            )

        # ----------------------------------------------------
        # JARVIS
        # ----------------------------------------------------

        try:

            if jarvis is not None:

                jarvis.stop()

        except Exception as error:

            logger.exception(
                "JARVIS shutdown error: "
                f"{error}"
            )

        print()

        logger.info(
            "JARVIS shutdown complete."
        )

    return 0


# ============================================================
# PYTHON ENTRY POINT
# ============================================================

if __name__ == "__main__":

    sys.exit(
        main()
    )