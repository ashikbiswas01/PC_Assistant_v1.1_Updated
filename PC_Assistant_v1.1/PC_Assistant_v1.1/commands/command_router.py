from __future__ import annotations

import os
import re
import subprocess
from typing import Any, Optional


from core.logger import get_logger


try:
    from pc.pc_controller import PCController
except ImportError:
    PCController = None

try:
    from core.camera import CameraController
except ImportError:
    CameraController = None   


try:
    from browser.browser_controller import BrowserController
except ImportError:
    BrowserController = None


try:
    from youtube.youtube_controller import YouTubeController
except ImportError:
    YouTubeController = None


try:
    from instagram.instagram_controller import InstagramController
except ImportError:
    InstagramController = None


try:
    from spotify.spotify_controller import SpotifyController
except ImportError:
    SpotifyController = None


try:
    from pc_control.desktop_agent import DesktopAgent
    from pc_control.desktop_commands import execute_desktop_command
    from pc_control.vision_agent import VisionAgent
except ImportError:
    DesktopAgent = None
    execute_desktop_command = None
    VisionAgent = None

try:
    from phone.android_controller import AndroidPhoneController
except ImportError:
    AndroidPhoneController = None


class CommandRouter:
    """
    Smart deterministic JARVIS command router.

    Routing priority:

        1. Security
        2. Help / Status / Greeting
        3. System commands
        4. Dashboard
        5. Explicit YouTube commands
        6. Explicit open commands
        7. Close
        8. Minimize
        9. YouTube context commands
        10. Standalone applications
        11. Direct domains
        12. Generic web search
        13. Conversation / AI

    IMPORTANT
    ---------
    This router decides WHERE a command goes.

    It does NOT generate natural-language responses.

    YouTube:
        - Explicit YouTube commands always go to YouTubeController.
        - Once YouTube is opened/searched, YouTube context becomes active.
        - Ambiguous media commands such as "play", "pause",
          "next", "previous" can use the active YouTube context.
        - Normal PC/system/AI commands are NOT hijacked by YouTube context.
    """

    # ==========================================================
    # WEBSITE ALIASES
    # ==========================================================

    WEBSITE_ALIASES = {
        "youtube": "https://www.youtube.com",
        "google": "https://www.google.com",
        "gmail": "https://mail.google.com",
        "facebook": "https://www.facebook.com",
        "instagram": "https://www.instagram.com",
        "github": "https://github.com",
        "canva": "https://www.canva.com",
        "pinterest": "https://www.pinterest.com",
        "netflix": "https://www.netflix.com",

        "ইউটিউব": "https://www.youtube.com",
        "ইউটিউব এ": "https://www.youtube.com",
        "ইউটিউবে": "https://www.youtube.com",

        "গুগল": "https://www.google.com",
        "জিমেইল": "https://mail.google.com",
        "জিমেল": "https://mail.google.com",

        "ফেসবুক": "https://www.facebook.com",

        "ইন্সটাগ্রাম": "https://www.instagram.com",
        "ইনস্টাগ্রাম": "https://www.instagram.com",
        "ইন্সটা": "https://www.instagram.com",

        "গিটহাব": "https://github.com",
        "গিট হাব": "https://github.com",

        "ক্যানভা": "https://www.canva.com",

        "পিন্টারেস্ট": "https://www.pinterest.com",
        "প্রিন্টারেস্ট": "https://www.pinterest.com",

        "নেটফ্লিক্স": "https://www.netflix.com",
    }

    # ==========================================================
    # DIRECT EXECUTABLES
    # ==========================================================

    DIRECT_EXECUTABLES = {
        "notepad": "notepad.exe",
        "calculator": "calc.exe",
        "calc": "calc.exe",
        "paint": "mspaint.exe",
        "cmd": "cmd.exe",
        "powershell": "powershell.exe",
        "task manager": "taskmgr.exe",
        "explorer": "explorer.exe",
        "file explorer": "explorer.exe",
    }

    # ==========================================================
    # PROCESS ALIASES
    # ==========================================================

    PROCESS_ALIASES = {
        "chrome": "chrome.exe",
        "google chrome": "chrome.exe",

        "edge": "msedge.exe",
        "microsoft edge": "msedge.exe",

        "notepad": "notepad.exe",

        "calculator": "CalculatorApp.exe",
        "calc": "CalculatorApp.exe",

        "paint": "mspaint.exe",

        "vscode": "Code.exe",
        "vs code": "Code.exe",
        "visual studio code": "Code.exe",

        "file explorer": "explorer.exe",
        "explorer": "explorer.exe",

        "cmd": "cmd.exe",
        "powershell": "powershell.exe",

        "task manager": "Taskmgr.exe",

        "word": "WINWORD.EXE",
        "microsoft word": "WINWORD.EXE",

        "excel": "EXCEL.EXE",
        "microsoft excel": "EXCEL.EXE",

        "powerpoint": "POWERPNT.EXE",
        "microsoft powerpoint": "POWERPNT.EXE",

        "vlc": "vlc.exe",
        "discord": "Discord.exe",
        "spotify": "Spotify.exe",
        "steam": "steam.exe",
        "telegram": "Telegram.exe",
    }

    # ==========================================================
    # TARGET ALIASES
    # ==========================================================

    TARGET_ALIASES = {
        "ক্রোম": "Google Chrome",
        "গুগল ক্রোম": "Google Chrome",
        "chrome": "Google Chrome",

        "এজ": "Microsoft Edge",
        "মাইক্রোসফট এজ": "Microsoft Edge",

        "ভিএস কোড": "Visual Studio Code",
        "ভিএসকোড": "Visual Studio Code",
        "ভিজুয়াল স্টুডিও কোড": "Visual Studio Code",
        "ভিজুয়াল স্টুডিও কোড": "Visual Studio Code",
        "vs code": "Visual Studio Code",
        "vscode": "Visual Studio Code",

        "ভিজুয়াল স্টুডিও": "Visual Studio",
        "ভিজুয়াল স্টুডিও": "Visual Studio",

        "নোটপ্যাড": "Notepad",
        "নোট প্যাড": "Notepad",

        "ক্যালকুলেটর": "Calculator",
        "ক্যালকুলেটর অ্যাপ": "Calculator",

        "পেইন্ট": "Paint",
        "এমএস পেইন্ট": "Paint",

        "ওয়ার্ড": "Microsoft Word",
        "ওয়ার্ড": "Microsoft Word",
        "মাইক্রোসফট ওয়ার্ড": "Microsoft Word",
        "মাইক্রোসফট ওয়ার্ড": "Microsoft Word",

        "এক্সেল": "Microsoft Excel",
        "মাইক্রোসফট এক্সেল": "Microsoft Excel",

        "পাওয়ারপয়েন্ট": "Microsoft PowerPoint",
        "পাওয়ারপয়েন্ট": "Microsoft PowerPoint",
        "মাইক্রোসফট পাওয়ারপয়েন্ট": "Microsoft PowerPoint",
        "মাইক্রোসফট পাওয়ারপয়েন্ট": "Microsoft PowerPoint",

        "ফাইল এক্সপ্লোর": "File Explorer",
        "ফাইল এক্সপ্লোরার": "File Explorer",
        "এক্সপ্লোরার": "File Explorer",

        "টাস্ক ম্যানেজার": "Task Manager",

        "ভিএলসি": "VLC",
        "ভিএলসি প্লেয়ার": "VLC",
        "ভিএলসি প্লেয়ার": "VLC",

        "ডিসকর্ড": "Discord",
        "স্পটিফাই": "Spotify",
        "টেলিগ্রাম": "Telegram",
        "স্টিম": "Steam",

        "ইউটিউব": "YouTube",
        "ইউটিউব এ": "YouTube",
        "ইউটিউবে": "YouTube",

        "গুগল": "Google",
        "জিমেইল": "Gmail",
        "জিমেল": "Gmail",

        "ফেসবুক": "Facebook",

        "ইন্সটাগ্রাম": "Instagram",
        "ইনস্টাগ্রাম": "Instagram",
        "ইন্সটা": "Instagram",

        "গিটহাব": "GitHub",
        "গিট হাব": "GitHub",

        "ক্যানভা": "Canva",

        "পিন্টারেস্ট": "Pinterest",
        "প্রিন্টারেস্ট": "Pinterest",
    }

    # ==========================================================
    # ENGLISH ALIASES
    # ==========================================================

    ENGLISH_ALIASES = {
        "google chrome": "Google Chrome",
        "chrome": "Google Chrome",

        "ms edge": "Microsoft Edge",
        "edge": "Microsoft Edge",
        "microsoft edge": "Microsoft Edge",

        "notepad": "Notepad",

        "calculator": "Calculator",
        "calc": "Calculator",

        "paint": "Paint",

        "vs code": "Visual Studio Code",
        "vscode": "Visual Studio Code",
        "visual studio code": "Visual Studio Code",
        "visual studio": "Visual Studio",

        "file explorer": "File Explorer",
        "explorer": "File Explorer",

        "task manager": "Task Manager",

        "microsoft word": "Microsoft Word",
        "word": "Microsoft Word",

        "microsoft excel": "Microsoft Excel",
        "excel": "Microsoft Excel",

        "microsoft powerpoint": "Microsoft PowerPoint",
        "powerpoint": "Microsoft PowerPoint",

        "youtube": "YouTube",
        "google": "Google",
        "gmail": "Gmail",
        "facebook": "Facebook",
        "instagram": "Instagram",
        "github": "GitHub",
        "canva": "Canva",
        "pinterest": "Pinterest",

        "spotify": "Spotify",
        "discord": "Discord",
        "telegram": "Telegram",
        "steam": "Steam",
        "vlc": "VLC",
    }

    # ==========================================================
    # OPEN
    # ==========================================================

    OPEN_PREFIXES = (
        "open website ",
        "open the website ",
        "open web ",
        "open the web ",
        "open ",
        "go to ",
        "goto ",
        "visit ",
        "launch ",

        "ওয়েবসাইট ওপেন ",
        "ওয়েবসাইট ওপেন ",
        "ওয়েব ওপেন ",
        "ওয়েব ওপেন ",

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

    OPEN_SUFFIXES = (
        " open",
        " open koro",
        " open kore dao",
        " kholo",
        " khulo",
        " khul",

        " খুলে দাও",
        " খুলে দিন",
        " খুলো",
        " খোলো",
        " খুল",

        " চালু করো",
        " চালু কর",
        " চালু করে দাও",
    )

    # ==========================================================
    # SEARCH
    # ==========================================================

    SEARCH_PREFIXES = (
        "search google for ",
        "google search for ",
        "google search ",
        "search for ",
        "search ",
        "look up ",
        "lookup ",
        "find ",

        "google এ search কর ",
        "google e search koro ",

        "গুগলে সার্চ কর ",
        "গুগলে সার্চ করো ",
        "গুগলে সার্চ ",
        "গুগল সার্চ ",
        "গুগল এ সার্চ কর ",
        "গুগল এ সার্চ করো ",
        "গুগলে খুঁজো ",
        "গুগলে খোঁজো ",

        "সার্চ কর ",
        "সার্চ করো ",
        "খুঁজো ",
        "খুঁজে দাও ",
        "খোঁজ কর ",

        # Bare "সার্চ <query>" with no verb after it. This must stay
        # LAST / shortest so the more specific prefixes above are
        # tried first (extract_search_query sorts by length anyway,
        # but keeping it last here avoids masking the intent in
        # anything that iterates this tuple in order).
        "সার্চ ",
    )

    # Word-order variant where the query sits BEFORE the verb
    # ("আশিককে সার্চ করো") - a simple prefix strip can't handle the
    # query-first case since "সার্চ"/"কর" isn't at the start. Kept
    # narrow (requires the "-কে সার্চ করো" construction specifically)
    # rather than a bare "X খুঁজো" pattern, which would be too broad
    # and could misfire on unrelated PC/utility "find X" commands.
    SEARCH_QUERY_FIRST_PATTERNS = (
        r"^(.+?)\s*[-–]?কে\s+সার্চ\s+কর[োw]?$",
    )

    # ==========================================================
    # CLOSE
    # ==========================================================

    CLOSE_PREFIXES = (
        "close ",
        "বন্ধ কর ",
        "বন্ধ করো ",
        "বন্ধ করে দাও ",
        "ক্লোজ ",
        "ক্লোস ",
        "bondho koro ",
        "bondho kor ",
    )

    CLOSE_SUFFIXES = (
        " close",
        " close koro",
        " close kore dao",
        " বন্ধ করো",
        " বন্ধ কর",
        " বন্ধ করে দাও",
        " ক্লোজ",
        " ক্লোস",
        " bondho koro",
        " bondho kor",
    )

    # ==========================================================
    # MINIMIZE
    # ==========================================================

    MINIMIZE_PREFIXES = (
        "minimize ",
        "মিনিমাইজ ",
        "মিনিমাইজ করো ",
        "মিনিমাইজ কর ",
    )

    MINIMIZE_SUFFIXES = (
        " minimize",
        " minimize koro",
        " minimize kore dao",
        " মিনিমাইজ",
        " মিনিমাইজ করো",
        " মিনিমাইজ কর",
    )

    # ==========================================================
    # LOCK JARVIS
    # ==========================================================

    LOCK_COMMANDS = {
        "lock",
        "lock jarvis",
        "jarvis lock",
        "লক",
        "জার্ভিস লক",

        # NOTE: "লক জার্ভিস" (word order: "lock jarvis") was
        # previously MISSING from this set, even though "জার্ভিস
        # লক" (word order: "jarvis lock") was present. Because
        # nothing else in the router recognized this exact phrase
        # either, it fell all the way through route() to the AI/
        # conversation layer instead of being handled here
        # deterministically - which is what let it get
        # misinterpreted downstream as a PC-lock request. This
        # set (and only this set) is what decides JARVIS-internal
        # locking, and it is checked before any system/PC command
        # detection in route(), so adding the phrase here is
        # sufficient to fix the misrouting.
        "লক জার্ভিস",

        "lock koro",
        "jarvis lock koro",
        "লক করো",
        "জার্ভিস লক করো",
        "লক জার্ভিস করো",
    }

    # ==========================================================
    # SYSTEM COMMANDS
    # ==========================================================

    SHUTDOWN_COMMANDS = {
        "shutdown",
        "shutdown pc",
        "pc shutdown",
        "shutdown computer",
        "shut down pc",
        "shut down computer",
        "shut down",
        "shutdown the pc",
        "shutdown the computer",
        "shutdown my pc",
        "shutdown my computer",

        "শাটডাউন",
        "শাটডাউন পিসি",
        "পিসি শাটডাউন",
        "কম্পিউটার বন্ধ কর",
        "কম্পিউটার বন্ধ করো",
        "পিসি বন্ধ কর",
        "পিসি বন্ধ করো",
        "কম্পিউটার শাটডাউন কর",
        "কম্পিউটার শাটডাউন করো",
    }

    RESTART_COMMANDS = {
        "restart",
        "restart pc",
        "pc restart",
        "restart computer",
        "restart the pc",
        "restart the computer",
        "restart my pc",
        "restart my computer",

        "রিস্টার্ট",
        "পিসি রিস্টার্ট",
        "রিস্টার্ট পিসি",
        "কম্পিউটার রিস্টার্ট কর",
        "কম্পিউটার রিস্টার্ট করো",
        "কম্পিউটার রিস্টার্ট",
    }

    SLEEP_COMMANDS = {
        "sleep",
        "sleep pc",
        "pc sleep",
        "sleep computer",
        "computer sleep",

        "ঘুম",
        "পিসি sleep",
        "পিসি ঘুম",
        "পিসি ঘুম পাড়াও",
    }

    LOCK_PC_COMMANDS = {
        "lock pc",
        "pc lock",
        "lock computer",
        "computer lock",
        "পিসি লক",
        "কম্পিউটার লক",
    }

    SIGN_OUT_COMMANDS = {
        "sign out",
        "sign out pc",
        "log out",
        "log out pc",
        "sign out computer",
        "log out computer",
        "সাইন আউট",
        "লগ আউট",
        "পিসি সাইন আউট",
        "পিসি লগ আউট",
    }

    SYSTEM_ACTION_TO_METHOD = {
        "shutdown": "shutdown",
        "restart": "restart",
        "sleep": "sleep",
        "lock_pc": "lock_pc",
        "sign_out": "sign_out",
    }

    # ==========================================================
    # HELP / STATUS / GREETING
    # ==========================================================

    HELP_COMMANDS = {
        "help",
        "jarvis help",
        "what can you do",
        "জার্ভিস হেল্প",
        "হেল্প",
    }

    STATUS_COMMANDS = {
        "status",
        "jarvis status",
        "system status",
        "স্ট্যাটাস",
        "জার্ভিস স্ট্যাটাস",
    }

    # Pure hello only. Wellbeing / "কী করছো" etc. must reach the AI companion
    # engine (personality + memory) — not static greeting handlers.
    GREETING_COMMANDS = {
        "hello",
        "hi",
        "hey",
        "হ্যালো",
        "হাই",
        "হেই",
        "সালাম",
        "আসসালামু আলাইকুম",
    }

    # ==========================================================
    # DASHBOARD
    # ==========================================================

    DASHBOARD_COMMANDS = {
        "open dashboard",
        "dashboard open",
        "show dashboard",
        "launch dashboard",
        "go to dashboard",
        "goto dashboard",
        "visit dashboard",
        "jarvis dashboard",
        "jarvis open dashboard",

        "ওপেন ড্যাশবোর্ড",
        "ড্যাশবোর্ড ওপেন",
        "ড্যাশবোর্ড খোলো",
        "ড্যাশবোর্ড খুলো",
        "ড্যাশবোর্ড খুলে দাও",
        "ড্যাশবোর্ড খুলে দিন",
        "ড্যাশবোর্ড চালু করো",
        "ড্যাশবোর্ড চালু কর",

        "জার্ভিস ড্যাশবোর্ড",
        "জার্ভিস ড্যাশবোর্ড খোলো",
        "জার্ভিস ড্যাশবোর্ড খুলে দাও",

        "open jarvis dashboard",
        "show jarvis dashboard",
        "launch jarvis dashboard",
    }

    DASHBOARD_TARGETS = {
        "dashboard",
        "jarvis dashboard",
        "jarvis dashboard app",
        "jarvis system dashboard",
        "system dashboard",
        "aura dashboard",
        "aura ai dashboard",
    }

    # ==========================================================
    # YOUTUBE NAMES
    # ==========================================================

    YOUTUBE_NAMES = (
        "youtube",
        "ইউটিউব",
        "ইউটিউবে",
        "ইউটিউব এ",
        "ইউটিউব-এ",
    )

    # ==========================================================
    # YOUTUBE OPEN
    # ==========================================================

    YOUTUBE_OPEN_COMMANDS = {
        "open youtube",
        "youtube open",
        "go to youtube",
        "goto youtube",
        "visit youtube",
        "launch youtube",

        "ইউটিউব খোলো",
        "ইউটিউব খুলো",
        "ইউটিউব খুলে দাও",
        "ইউটিউব ওপেন",
        "ইউটিউব চালু করো",
        "ইউটিউব চালু কর",

        # Mixed English+Bangla (STT often keeps Latin "YouTube")
        "youtube খোলো",
        "youtube খুলো",
        "youtube খুলে দাও",
        "youtube ওপেন",
        "youtube চালু করো",
        "youtube চালু কর",
        "ইউটিউব open",
        "open ইউটিউব",

        # Reversed word order ("open youtube" instead of "youtube
        # open") — this is the phrasing the STT most commonly
        # produces, so it needs its own exact entries rather than
        # relying only on the generic OPEN_PREFIXES fallback.
        "ওপেন ইউটিউব",
        "ইউটিউব খুলুন",
        "জার্ভিস ওপেন ইউটিউব",
    }

    # ==========================================================
    # YOUTUBE PLAY
    # ==========================================================

    YOUTUBE_PLAY_COMMANDS = {
        "play",
        "play video",
        "youtube play",
        "youtube play video",

        "প্লে",
        "ভিডিও চালাও",
        "ভিডিও চালু করো",
        "ইউটিউব প্লে",
        "ইউটিউবে প্লে করো",

        "play koro",
        "play kor",
        "চালাও",
        "চালু করো",
    }

    YOUTUBE_PLAY_FIRST_COMMANDS = {
        "play first",
        "play first video",
        "first video",
        "first video play",
        "first video play koro",
        "play the first video",
        "play first result",

        "প্রথম ভিডিও",
        "প্রথম ভিডিও চালাও",
        "প্রথম ভিডিও চালু করো",
        "প্রথম ভিডিও প্লে করো",
        "ফার্স্ট ভিডিও",
        "ফার্স্ট ভিডিও চালাও",
    }

    # ==========================================================
    # YOUTUBE PAUSE / RESUME
    # ==========================================================

    YOUTUBE_PAUSE_COMMANDS = {
        "pause",
        "youtube pause",
        "পজ",
        "পজ করো",
        "ইউটিউব পজ",
        "ভিডিও পজ করো",
        "pause koro",
        "pause kor",
    }

    YOUTUBE_RESUME_COMMANDS = {
        "resume",
        "youtube resume",
        "resume video",
        "রিজিউম",
        "রিজিউম করো",
        "ভিডিও চালু করো আবার",
        "resume koro",
        "resume kor",
    }

    # ==========================================================
    # NEXT / PREVIOUS
    # ==========================================================

    YOUTUBE_NEXT_COMMANDS = {
        "next",
        "next video",
        "youtube next",
        "youtube next video",
        "next one",
        "play next",
        "play the next one",
        "play next video",
        "নেক্সট",
        "নেক্সট ভিডিও",
        "পরের ভিডিও",
        "পরের ভিডিও চালাও",
        "পরেরটা",
        "পরেরটা চালাও",
        "পরেরটি",
        "পরেরটি চালাও",
        "next video koro",
        "next koro",
        "porerta",
        "porer ta",
        "porerta chalao",
        "porer video",
        "porer video chalao",
    }

    YOUTUBE_PREVIOUS_COMMANDS = {
        "previous",
        "previous video",
        "youtube previous",
        "youtube previous video",
        "previous one",
        "play previous",
        "play the previous one",
        "play previous video",
        "প্রিভিয়াস",
        "আগের ভিডিও",
        "আগের ভিডিও চালাও",
        "আগেরটা",
        "আগেরটা চালাও",
        "আগেরটি",
        "আগেরটি চালাও",
        "previous video koro",
        "previous koro",
        "agerta",
        "ager ta",
        "agerta chalao",
        "ager video",
        "ager video chalao",
    }

    # ==========================================================
    # VOLUME
    # ==========================================================

    YOUTUBE_VOLUME_UP_COMMANDS = {
        "volume up",
        "youtube volume up",
        "increase volume",
        "increase youtube volume",
        "ভলিউম বাড়াও",
        "ভলিউম বাড়াও",
        "ভলিউম আপ",
        "সাউন্ড বাড়াও",
        "সাউন্ড বাড়াও",
        "volume up koro",
        "volume barাও",
    }

    YOUTUBE_VOLUME_DOWN_COMMANDS = {
        "volume down",
        "youtube volume down",
        "decrease volume",
        "decrease youtube volume",
        "ভলিউম কমাও",
        "ভলিউম ডাউন",
        "সাউন্ড কমাও",
        "volume down koro",
        "volume komao",
    }

    # ==========================================================
    # MUTE
    # ==========================================================

    YOUTUBE_MUTE_COMMANDS = {
        "mute",
        "youtube mute",
        "মিউট",
        "মিউট করো",
        "ইউটিউব মিউট",
        "mute koro",
        "mute kor",
    }

    YOUTUBE_UNMUTE_COMMANDS = {
        "unmute",
        "youtube unmute",
        "আনমিউট",
        "আনমিউট করো",
        "ইউটিউব আনমিউট",
        "unmute koro",
        "unmute kor",
    }

    # ==========================================================
    # FULLSCREEN
    # ==========================================================

    YOUTUBE_FULLSCREEN_COMMANDS = {
        "fullscreen",
        "youtube fullscreen",
        "full screen",
        "make fullscreen",
        "ফুলস্ক্রিন",
        "ফুল স্ক্রিন",
        "ফুলস্ক্রিন করো",
        "ফুল স্ক্রিন করো",
        "fullscreen koro",
        "full screen koro",
    }

    YOUTUBE_EXIT_FULLSCREEN_COMMANDS = {
        "exit fullscreen",
        "exit full screen",
        "youtube exit fullscreen",
        "ফুলস্ক্রিন বন্ধ",
        "ফুলস্ক্রিন থেকে বের হও",
        "ফুল স্ক্রিন বন্ধ",
        "ফুল স্ক্রিন থেকে বের হও",
        "exit fullscreen koro",
    }

    # ==========================================================
    # STOP
    # ==========================================================

    YOUTUBE_STOP_COMMANDS = {
        "stop youtube",
        "youtube stop",
        "stop video",
        "stop youtube video",
        "ভিডিও বন্ধ করো",
        "ভিডিও থামাও",
        "ইউটিউব বন্ধ করো",
        "stop video koro",
        "youtube stop koro",
    }

    # ==========================================================
    # SKIP AD (spec requirements #31-#42 - voice ad-skip)
    #
    # Exact-phrase set, matched the same way as pause/mute/etc above.
    # Deliberately does NOT include a bare "ad"/"এড" token check in the
    # keyword fallback (_youtube_media_keyword_action) - "ad" is too
    # common a fragment of unrelated Bangla/English words to safely
    # substring-match, so only these explicit phrases resolve to
    # skip_ad, never a loose token overlap.
    # ==========================================================

    YOUTUBE_SKIP_AD_COMMANDS = {
        "skip ad",
        "skip the ad",
        "skip this ad",
        "skip advertisement",
        "skip this advertisement",
        "skip ads",
        "youtube skip ad",
        "skip ad koro",
        "ad skip koro",
        "অ্যাড স্কিপ করো",
        "অ্যাডটা স্কিপ করো",
        "এড স্কিপ করো",
        "এডটা স্কিপ করো",
        "বিজ্ঞাপন স্কিপ করো",
        "বিজ্ঞাপনটা স্কিপ করো",
        "বিজ্ঞাপন এড়িয়ে যাও",
    }

    # ==========================================================
    # SCROLL (requirement #11 - previously unimplemented)
    # ==========================================================

    YOUTUBE_SCROLL_DOWN_COMMANDS = {
        "scroll down",
        "scroll down koro",
        "page down",
        "নিচে স্ক্রল করো",
        "নিচে যাও",
        "স্ক্রল ডাউন",
        "স্ক্রল ডাউন করো",
    }

    YOUTUBE_SCROLL_UP_COMMANDS = {
        "scroll up",
        "scroll up koro",
        "page up",
        "উপরে স্ক্রল করো",
        "উপরে যাও",
        "স্ক্রল আপ",
        "স্ক্রল আপ করো",
    }

    # ==========================================================
    # YOUTUBE MEDIA ACTION KEYWORDS
    # ==========================================================
    #
    # Real speech-to-text output has far more word-order variety
    # than any fixed phrase list can cover (observed in practice:
    # "প্লে নেক্সট ভিডিও" - "play next video" - was said, but only
    # "নেক্সট ভিডিও" was in YOUTUBE_NEXT_COMMANDS, so the exact-match
    # check missed it and the command fell all the way through to
    # the AI layer instead of being handled deterministically).
    #
    # This is a token-based fallback: if any of a command's words
    # matches a known action keyword, that action is used - word
    # order and extra filler words ("play", "প্লে", "করো") no
    # longer matter. Only a small, unambiguous set of actions use
    # this (next/previous/pause/resume/stop) - "থামাও"/"থাম" ("stop")
    # are included but the more overloaded "বন্ধ" ("close", used
    # broadly for apps/browser too) deliberately is NOT, to avoid
    # hijacking unrelated close commands.

    YOUTUBE_MEDIA_KEYWORDS: dict[str, tuple[str, ...]] = {
        "next": (
            "next",
            "নেক্সট",
            "পরের",
            "পরেরটা",
            "পরেরটি",
            "porer",
            "porerta",
        ),
        "previous": (
            "previous",
            "প্রিভিয়াস",
            "আগের",
            "আগেরটা",
            "আগেরটি",
            "ager",
            "agerta",
        ),
        "pause": (
            "pause",
            "পজ",
        ),
        "resume": (
            "resume",
            "রিজিউম",
        ),
        "stop": (
            "stop",
            "স্টপ",
            "থামাও",
            "থাম",
        ),
    }

    # ------------------------------------------------------------
    # Scroll is a two-word concept ("scroll" + "down"/"up"), so it
    # doesn't fit the single-token YOUTUBE_MEDIA_KEYWORDS model above
    # (a plain token intersection can't tell "scroll down" from
    # "scroll up"). This is its own small keyword-pair table instead,
    # checked by _youtube_scroll_action_from_tokens() below.
    # ------------------------------------------------------------

    YOUTUBE_SCROLL_DIRECTION_WORDS: dict[str, tuple[str, ...]] = {
        "down": (
            "down",
            "নিচে",
            "নীচে",
        ),
        "up": (
            "up",
            "উপরে",
        ),
    }

    YOUTUBE_SCROLL_VERB_WORDS = (
        "scroll",
        "স্ক্রল",
    )

    def _youtube_scroll_action_from_tokens(
        self,
        command: str,
    ) -> Optional[str]:
        """
        Token-based fallback for "scroll down"/"scroll up" so word
        order and filler words ("please scroll down a bit") don't
        need an exact-phrase match. Requires both a scroll verb AND
        a direction word to be present - "down"/"up" alone are far
        too common in unrelated sentences to trigger on their own.
        """

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return None

        tokens = set(
            cleaned.split()
        )

        if not (tokens & set(self.YOUTUBE_SCROLL_VERB_WORDS)):
            return None

        if tokens & set(self.YOUTUBE_SCROLL_DIRECTION_WORDS["down"]):
            return "scroll_down"

        if tokens & set(self.YOUTUBE_SCROLL_DIRECTION_WORDS["up"]):
            return "scroll_up"

        return None

    def _youtube_media_keyword_action(
        self,
        command: str,
        require_video_word: bool = True,
    ) -> Optional[str]:
        """
        Token-based fallback for next/previous/pause/resume/stop.

        Complements (never replaces) the exact-phrase sets above:
        those are tried first and stay authoritative for the exact
        phrasings they cover (including short bare-context forms
        like "পরেরটা"/"porerta"). This only fires when none of them
        matched, catching word-order variations real speech
        recognition produces, e.g. "প্লে নেক্সট ভিডিও".

        A video/YouTube word is ALWAYS required here, regardless of
        the require_video_word flag or whether a YouTube session is
        currently active - "next", "previous", "pause", "resume",
        and "stop" are all common English/Bangla words that show up
        in completely unrelated sentences ("stop the car", "next
        week I'm busy"), and an active YouTube session must never
        let those get misread as YouTube commands. Short bare-word
        context follow-ups are already covered by the exact-phrase
        sets above, so nothing legitimate is lost by keeping this
        fallback strict.
        """

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return None

        tokens = set(
            cleaned.split()
        )

        has_video_word = any(
            marker in cleaned
            for marker in self.YOUTUBE_VIDEO_WORD_MARKERS
        )

        if not has_video_word:
            return None

        for action, keywords in self.YOUTUBE_MEDIA_KEYWORDS.items():

            if tokens & set(keywords):
                return action

        return None

    # ==========================================================
    # YOUTUBE SEARCH
    # ==========================================================

    YOUTUBE_SEARCH_PREFIXES = (
        "search youtube for ",
        "search youtube ",
        "youtube search for ",
        "youtube search ",
        "search on youtube for ",
        "search on youtube ",
        "find on youtube for ",
        "find on youtube ",
        "find youtube ",

        "ইউটিউবে সার্চ কর ",
        "ইউটিউবে সার্চ করো ",
        "ইউটিউবে খুঁজো ",
        "ইউটিউবে খোঁজো ",
        "ইউটিউবে সার্চ ",
        "ইউটিউব এ সার্চ কর ",
        "ইউটিউব এ সার্চ করো ",
        "ইউটিউব এ সার্চ ",
        "ইউটিউব সার্চ কর ",
        "ইউটিউব সার্চ করো ",
        "ইউটিউব সার্চ ",

        "youtube e search koro ",
        "youtube e search kor ",
        "youtube te search koro ",
        "youtube te search kor ",
        "youtube search koro ",
        "youtube search kor ",
    )

    # Word-order variant where the query sits BEFORE the verb
    # ("ইউটিউবে আশিক সার্চ করো") - a simple prefix strip (above) can't
    # handle these since "ইউটিউবে" isn't immediately followed by the
    # query. Mirrors INSTAGRAM_SEARCH_QUERY_FIRST_PATTERNS.
    YOUTUBE_SEARCH_QUERY_FIRST_PATTERNS = (
        r"^ইউটিউবে\s+(.+?)\s+সার্চ\s+কর[োw]?$",
        r"^ইউটিউব\s*[-–]?এ\s+(.+?)\s+সার্চ\s+কর[োw]?$",
        r"^ইউটিউবে\s+(.+?)\s+খুঁজো$",
        r"^ইউটিউবে\s+(.+?)\s+খোঁজো$",
    )

    # ==========================================================
    # YOUTUBE PLAY QUERY
    # ==========================================================

    YOUTUBE_PLAY_QUERY_PATTERNS = (
        r"^play\s+(.+?)\s+on\s+youtube$",
        r"^play\s+(.+?)\s+in\s+youtube$",
        r"^youtube\s+play\s+(.+)$",
        r"^youtube\s+e\s+(.+?)\s+play\s+koro$",
        r"^youtube\s+te\s+(.+?)\s+play\s+koro$",

        r"^ইউটিউবে\s+(.+?)\s+চালাও$",
        r"^ইউটিউবে\s+(.+?)\s+চালু\s+করো$",
        r"^ইউটিউব\s+এ\s+(.+?)\s+চালাও$",
        r"^ইউটিউব\s+এ\s+(.+?)\s+চালু\s+করো$",
    )

    # ==========================================================
    # YOUTUBE RESULT INDEX (ordinal / numeric "Nth video")
    # ==========================================================
    #
    # This is the piece that makes conversational follow-ups like
    # "প্রথম ভিডিও চালু", "দ্বিতীয় ভিডিও চালু", "third video",
    # "video number 2", "1st video" resolve to a concrete 1-based
    # index that YouTubeController.play_result() can act on.

    YOUTUBE_ORDINAL_WORDS: dict[str, int] = {
        # Bangla
        "প্রথম": 1,
        "দ্বিতীয়": 2,
        "তৃতীয়": 3,
        "চতুর্থ": 4,
        "পঞ্চম": 5,
        "ফার্স্ট": 1,
        "সেকেন্ড": 2,
        "থার্ড": 3,

        # English
        "first": 1,
        "second": 2,
        "third": 3,
        "fourth": 4,
        "fifth": 5,

        # Banglish
        "prothom": 1,
        "protom": 1,
        "ditiyo": 2,
        "dwitiyo": 2,
        "ditio": 2,
        "dwitio": 2,
        "tritiyo": 3,
        "tritio": 3,
        "choturtho": 4,
        "chaturtho": 4,
        "ponchom": 5,
        "panchom": 5,
    }

    # Words whose presence confirms the sentence is about a video/
    # search result at all, not some unrelated "first"/"second".
    YOUTUBE_VIDEO_WORD_MARKERS = (
        "video",
        "ভিডিও",
        "result",
        "রেজাল্ট",
        "youtube",
        "ইউটিউব",
    )

    # Lead-in phrases that voice transcription commonly prepends
    # ("ইউটিউব এর প্রথম ভিডিওটি চালু" == "the first YouTube video").
    # Stripped before ordinal/index parsing so they don't block it.
    YOUTUBE_INDEX_LEAD_IN_PATTERNS = (
        r"^ইউটিউবের\s+",
        r"^ইউটিউব\s+এর\s+",
        r"^ইউটিউব\s+থেকে\s+",
        r"^ইউটিউবে\s+",
        r"^youtube'?s\s+",
        r"^youtube\s+er\s+",
        r"^youtube\s+te\s+",
        r"^youtube\s+theke\s+",
    )

    _BANGLA_DIGIT_TRANSLATION = str.maketrans(
        "০১২৩৪৫৬৭৮৯",
        "0123456789",
    )

    # ==========================================================
    # INSTAGRAM NAMES
    # ==========================================================
    #
    # Mirrors YOUTUBE_NAMES. Used for explicit "open Instagram" /
    # "close Instagram" style commands.

    INSTAGRAM_NAMES = (
        "instagram",
        "ইনস্টাগ্রাম",
        "ইন্সটাগ্রাম",
        "ইন্সটা",
        "ইনস্টা",
        "insta",
        "instagram e",
        "instagram-e",
        "ইনস্টাগ্রামে",
        "ইন্সটাগ্রামে",
    )

    # ==========================================================
    # INSTAGRAM OPEN / NAVIGATION (spec section A)
    # ==========================================================

    INSTAGRAM_OPEN_COMMANDS = {
        "open instagram",
        "instagram open",
        "go to instagram",
        "goto instagram",
        "visit instagram",
        "launch instagram",
        "start instagram",
        "ওপেন ইনস্টাগ্রাম",
        "ওপেন ইন্সটাগ্রাম",

        "ইনস্টাগ্রাম খোলো",
        "ইনস্টাগ্রাম খুলো",
        "ইনস্টাগ্রাম খুলে দাও",
        "ইনস্টাগ্রাম ওপেন",
        "ইনস্টাগ্রাম চালু করো",
        "ইনস্টাগ্রাম চালু কর",
        "ইনস্টাগ্রামে যাও",
        "ইনস্টাগ্রাম-এ যাও",
        "ইন্সটা খোলো",
        "ইন্সটাগ্রাম খোলো",
        "ইন্সটাগ্রাম খুলো",
        "ইন্সটাগ্রাম খুলে দাও",
        "ইন্সটাগ্রাম ওপেন",
        "ইন্সটাগ্রাম চালু করো",
        "ইন্সটাগ্রামে যাও",
        "ইন্সটাগ্রাম-এ যাও",
        "ইনস্টা খোলো",
        "ইনস্টা খুলো",
        "ইনস্টা চালু করো",
        "ইনস্টায় যাও",
        "ইন্সটায় যাও",
        "ইনস্টা ওপেন করো",
        "ইন্সটা ওপেন করো",
    }

    INSTAGRAM_OPEN_HOME_COMMANDS = {
        "open instagram home",
        "instagram home",
        "go to instagram home",
        "instagram homepage",

        "ইনস্টাগ্রাম হোম খোলো",
        "ইনস্টাগ্রাম-এর হোমে যাও",
        "ইনস্টাগ্রাম এর হোমে যাও",
        "ইনস্টাগ্রাম হোমে যাও",
        "ইন্সটাগ্রাম হোম খোলো",
        "ইন্সটাগ্রাম হোমে যাও",
        "ইনস্টা হোমে যাও",
        "হোম ফিডে যাও",
        "হোমপেজে যাও",
        "ইনস্টাগ্রাম হোমপেজ",
        "ইন্সটাগ্রাম হোমপেজ",
    }

    INSTAGRAM_OPEN_REELS_COMMANDS = {
        "open instagram reels",
        "instagram reels",
        "open reels",
        "go to reels",
        "play reels",
        "show reels",

        "ইনস্টাগ্রাম রিলস খোলো",
        "ইনস্টাগ্রাম রিল খোলো",
        "ইন্সটাগ্রাম রিলস খোলো",
        "ইন্সটাগ্রাম রিল খোলো",
        "রিলস খোলো",
        "রিল খোলো",
        "রিলস-এ যাও",
        "রিলসে যাও",
        "রিল-এ যাও",
        "রিলে যাও",
        "রিল দেখাও",
        "রিলস দেখাও",
        "রিলস চালাও",
        "রিল চালাও",
        "রিলস দেখি",
        "রিল দেখি",
        "রিলস চালু করো",
        "রিল চালু করো",
        "ইনস্টা রিলস",
        "ইন্সটা রিলস",
        "রিলস খুলে দাও",
        "রিল খুলে দাও",
    }

    INSTAGRAM_OPEN_MESSAGES_COMMANDS = {
        "open instagram messages",
        "instagram messages",
        "open instagram inbox",
        "instagram inbox",
        "open messages",
        "go to messages",
        "open dm",
        "open dms",
        "go to dm",
        "go to dms",
        "go to inbox",
        "instagram dm",
        "open chat",
        "go to chat",
        "dm",
        "dms",
        "inbox",

        "ইনস্টাগ্রাম মেসেজে যাও",
        "ইনস্টাগ্রাম-এর মেসেজে যাও",
        "ইনস্টাগ্রাম ইনবক্স খোলো",
        "ইন্সটাগ্রাম মেসেজে যাও",
        "ইন্সটাগ্রাম ইনবক্স খোলো",
        "মেসেজে যাও",
        "মেসেজ দেখাও",
        "ইনবক্স খোলো",
        "মেসেজ ফিডে যাও",
        "ডিএম খোলো",
        "ডিএম দেখাও",
        "ডিএম এ যাও",
        "ডিএমে যাও",
        "ইনবক্সে যাও",
        "মেসেজ বক্স খোলো",
        "ইনস্টা মেসেজ",
        "ইন্সটা মেসেজ",
        "চ্যাটে যাও",
        "চ্যাট খোলো",
        "মেসেজ বক্সে যাও",
    }

    INSTAGRAM_OPEN_EXPLORE_COMMANDS = {
        "open instagram explore",
        "instagram explore",
        "open explore",
        "go to explore",

        "ইনস্টাগ্রাম এক্সপ্লোর খোলো",
        "ইন্সটাগ্রাম এক্সপ্লোর খোলো",
        "এক্সপ্লোর খোলো",
        "এক্সপ্লোরে যাও",
        "এক্সপ্লোর দেখাও",
        "সার্চ পেজ খোলো",
    }

    INSTAGRAM_OPEN_PROFILE_COMMANDS = {
        "open instagram profile",
        "instagram profile",
        "open my profile",
        "open profile",
        "my instagram profile",

        "ইনস্টাগ্রাম প্রোফাইল খোলো",
        "ইন্সটাগ্রাম প্রোফাইল খোলো",
        "আমার ইনস্টাগ্রাম প্রোফাইল খোলো",
        "আমার প্রোফাইল খোলো",
        "প্রোফাইল খোলো",
        "প্রোফাইলে যাও",
        "আমার ইনস্টা প্রোফাইল",
        "মাই প্রোফাইল",
    }

    # ==========================================================
    # INSTAGRAM NAVIGATION FALLBACK MARKERS
    # ==========================================================
    #
    # The exact-match command sets above only cover the specific
    # phrasings anticipated up front. Bengali voice input produces
    # many more variations than any literal set can enumerate (e.g.
    # "ইন্সটাগ্রাম হোমপেজ", "ইন্সটাগ্রাম ইনবক্স" - noun phrases with no
    # "খোলো"/"যাও" suffix at all). Without a fallback, an unanticipated
    # phrasing silently falls out of _route_instagram entirely and
    # continues down the generic pipeline (standalone alias ->
    # WebsiteFinder -> generic web open), which is exactly the bug
    # this fixes (see _instagram_named_section_action below).
    #
    # These are matched as SUBSTRINGS, and only ever consulted after
    # the command has already been confirmed to mention Instagram by
    # name (_instagram_mentioned) - so a bare "home"/"profile"/
    # "message" elsewhere in the app can never be misrouted here.

    INSTAGRAM_REELS_MARKERS = (
        "reels",
        "reel",
        "রিলস",
        "রিল",
    )

    INSTAGRAM_INBOX_MARKERS = (
        "inbox",
        "messages",
        "message",
        "dm",
        "ইনবক্স",
        "মেসেজ",
        "ডিএম",
    )

    INSTAGRAM_EXPLORE_MARKERS = (
        "explore",
        "এক্সপ্লোর",
    )

    INSTAGRAM_PROFILE_MARKERS = (
        "profile",
        "প্রোফাইল",
    )

    INSTAGRAM_HOME_MARKERS = (
        "homepage",
        "home page",
        "home",
        "হোমপেজ",
        "হোম পেজ",
        "হোম",
    )

    # ==========================================================
    # INSTAGRAM REELS CONTROL (spec section B)
    # ==========================================================

    INSTAGRAM_REEL_NEXT_COMMANDS = {
        "next",
        "নেক্সট",
        "পরবর্তী",
        # Bare next is safe here because this set is only consumed when
        # Instagram context is active. This makes voice commands like
        # “next” work naturally while inside Reels.
        "next reel",
        "next reels",
        "play next reel",
        "skip",
        "skip reel",

        "পরের রিল",
        "পরের রিল দেখাও",
        "পরের reel",
        "নেক্সট রিল",
        "নেক্সট রিলস",
        "পরের রিলস চালু করো",
        "পরের রিলসে যাও",
        "পরেরটা",
        "পরেরটা দেখাও",
        "আরেকটা",
        "আরেকটা দেখাও",
        "পরের ভিডিও",
        "নেক্সটটা",
        "স্কিপ করো",
        "এগিয়ে যাও",
        "পরের রিল চালাও",
    }

    INSTAGRAM_REEL_PREVIOUS_COMMANDS = {
        "previous",
        "prev",
        "আগের",
        "পূর্বের",
        # Bare previous is safe for the same context-only reason.
        "previous reel",
        "previous reels",
        "play previous reel",
        "last reel",
        "go back",

        "আগের রিল",
        "আগের রিলস",
        "আগের reel",
        "প্রিভিয়াস রিল",
        "প্রিভিয়াস রিলস",
        "আগের রিলে যাও",
        "আগেরটা",
        "আগেরটা দেখাও",
        "পিছনে যাও",
        "ব্যাক করো",
        "আগের ভিডিও",
        "আগের রিল চালাও",
    }

    INSTAGRAM_REEL_PLAY_COMMANDS = {
        "play reel",
        "resume reel",

        "রিল চালাও",
        "রিল চালু করো",
        "রিল প্লে করো",
        "রিল আবার চালাও",
    }

    # Context-only bare play/pause (only while Instagram is active).
    INSTAGRAM_PLAY_CONTEXT_COMMANDS = {
        "play",
        "resume",
        "চালু করো",
        "প্লে করো",
        "চালাও",
        "আবার চালাও",
    }

    INSTAGRAM_REEL_PAUSE_COMMANDS = {
        "pause reel",
        "stop reel",

        "রিল পজ করো",
        "রিল থামাও",
        "রিল pause করো",
        "রিল থামাও",
    }

    INSTAGRAM_PAUSE_CONTEXT_COMMANDS = {
        "pause",
        "পজ করো",
        "থামাও",
        "স্টপ করো",
    }

    # Explicit (mention "reel"/"instagram") - safe to match regardless
    # of context, since these can't be confused with YouTube's own
    # mute/unmute commands (which require no such qualifier). Bare
    # "মিউট"/"mute" is deliberately kept OUT of this set - see
    # INSTAGRAM_MUTE_CONTEXT_COMMANDS below - because YOUTUBE_MUTE_
    # COMMANDS already treats bare "mute" as an unconditional explicit
    # YouTube command; an unqualified Instagram entry here would
    # silently steal that during an active YouTube session.
    INSTAGRAM_REEL_MUTE_COMMANDS = {
        "mute reel",
        "mute this reel",
        "silence reel",

        "রিল মিউট করো",
        "ইন্সটাগ্রাম মিউট করো",
        "ইনস্টাগ্রাম মিউট করো",
        "রিল সাউন্ড বন্ধ করো",
        "সাউন্ড বন্ধ করো রিল",
        "অডিও বন্ধ করো",
    }

    INSTAGRAM_REEL_UNMUTE_COMMANDS = {
        "unmute reel",
        "unmute this reel",
        "sound on reel",

        "রিল আনমিউট করো",
        "ইন্সটাগ্রাম আনমিউট করো",
        "ইনস্টাগ্রাম আনমিউট করো",
        "রিল সাউন্ড চালু করো",
        "সাউন্ড চালু করো",
        "অডিও চালু করো",
        "সাউন্ড অন করো",
    }

    # Bare mute/unmute - ONLY honoured while self.instagram_context is
    # True (same safety rule as bare "লাইক"/"সেভ"/"শেয়ার" below), so
    # they never compete with YouTube's own bare "mute"/"unmute".
    INSTAGRAM_MUTE_CONTEXT_COMMANDS = {
        "mute",
        "মিউট",
        "মিউট করো",
        "সাউন্ড বন্ধ",
        "সাউন্ড বন্ধ করো",
        "অডিও বন্ধ",
        "শব্দ বন্ধ করো",
        "সাউন্ড অফ",
    }

    INSTAGRAM_UNMUTE_CONTEXT_COMMANDS = {
        "unmute",
        "আনমিউট",
        "আনমিউট করো",
        "সাউন্ড চালু",
        "সাউন্ড চালু করো",
        "অডিও চালু",
        "শব্দ চালু করো",
        "সাউন্ড অন",
    }

    # ==========================================================
    # INSTAGRAM LIKE / UNLIKE (spec section C)
    # ==========================================================
    #
    # Explicit (mention post/reel) — safe to match regardless of
    # context. Bare "লাইক"/"like" is intentionally NOT here; it is
    # only honoured while self.instagram_context is True (spec
    # section P: never like random content outside Instagram context).

    INSTAGRAM_LIKE_EXPLICIT_COMMANDS = {
        "like this post",
        "like this reel",
        "like the post",
        "like the reel",
        "like this",
        "double tap",

        "এই পোস্টে লাইক দাও",
        "এই রিলে লাইক দাও",
        "এই reel এ লাইক দাও",
        "পোস্টে লাইক দাও",
        "ইন্সটাগ্রাম রিলে লাইক করো",
        "ইনস্টাগ্রাম রিলে লাইক করো",
        "ইন্সটাগ্রাম ভিডিওতে লাইক করো",
        "ইনস্টাগ্রাম ভিডিওতে লাইক করো",
        "এই রিল লাইক করো",
        "এইটা লাইক দাও",
        "এইটা লাইক করো",
        "লাইক দিয়ে দাও",
        "হার্ট দাও",
        "এই ভিডিওতে লাইক দাও",
    }

    INSTAGRAM_UNLIKE_EXPLICIT_COMMANDS = {
        "unlike this post",
        "unlike this reel",
        "remove like",
        "remove the like",

        "লাইক সরিয়ে দাও",
        "আনলাইক করো",
        "এই পোস্ট থেকে লাইক সরাও",
        "এই রিল আনলাইক করো",
        "লাইক তুলে দাও",
        "লাইক বাদ দাও",
        "এইটা আনলাইক করো",
    }

    INSTAGRAM_LIKE_CONTEXT_COMMANDS = {
        "like",
        "লাইক",
        "লাইক দাও",
        "লাইক করো",
        "লাইক দিয়ে দাও",
        "এইটা লাইক",
        "হার্ট",
        "হার্ট দাও",
        "ডাবল ট্যাপ",
    }

    INSTAGRAM_UNLIKE_CONTEXT_COMMANDS = {
        "unlike",
        "আনলাইক",
        "আনলাইক করো",
        "লাইক সরাও",
        "লাইক তোলো",
    }

    # ==========================================================
    # INSTAGRAM SAVE / UNSAVE (spec section J)
    # ==========================================================

    INSTAGRAM_SAVE_EXPLICIT_COMMANDS = {
        "save this post",
        "save this reel",
        "save this",
        "bookmark this",

        "এই পোস্ট সেভ করো",
        "এই রিল সেভ করো",
        "এই reel save করো",
        "এইটা সেভ করো",
        "সেভ করে রাখো",
        "বুকমার্ক করো",
    }

    INSTAGRAM_UNSAVE_EXPLICIT_COMMANDS = {
        "unsave this post",
        "unsave this reel",
        "remove save",

        "এই পোস্ট আনসেভ করো",
        "এই রিল আনসেভ করো",
        "সেভ সরাও",
        "সেভ তুলে দাও",
    }

    INSTAGRAM_SAVE_CONTEXT_COMMANDS = {
        "save",
        "সেভ করো",
        "সেভ",
        "সেভ করে রাখো",
        "বুকমার্ক",
        "বুকমার্ক করো",
    }

    INSTAGRAM_UNSAVE_CONTEXT_COMMANDS = {
        "unsave",
        "আনসেভ করো",
        "আনসেভ",
        "সেভ সরাও",
    }

    # ==========================================================
    # INSTAGRAM SHARE (spec section K)
    # ==========================================================

    INSTAGRAM_SHARE_EXPLICIT_COMMANDS = {
        "share this post",
        "share this reel",
        "share this",
        "send this reel",
        "send this post",

        "এই পোস্ট শেয়ার করো",
        "এই রিল শেয়ার করো",
        "এই reel শেয়ার করো",
        "এইটা শেয়ার করো",
        "শেয়ার করে দাও",
        "পাঠিয়ে দাও",
        "এই রিল পাঠাও",
        "এই পোস্ট পাঠাও",
    }

    INSTAGRAM_SHARE_CONTEXT_COMMANDS = {
        "share",
        "শেয়ার করো",
        "শেয়ার",
        "শেয়ার করে দাও",
        "পাঠাও",
        "পাঠিয়ে দাও",
    }

    # ==========================================================
    # INSTAGRAM FOLLOW / UNFOLLOW (spec sections G, L)
    # ==========================================================

    INSTAGRAM_FOLLOW_EXPLICIT_COMMANDS = {
        "follow this profile",
        "follow this account",
        "follow them",

        "এই প্রোফাইল ফলো করো",
        "প্রোফাইল ফলো করো",
        "এই অ্যাকাউন্ট ফলো করো",
        "ফলো করে দাও",
        "ফলো করে নাও",
    }

    INSTAGRAM_UNFOLLOW_EXPLICIT_COMMANDS = {
        "unfollow this profile",
        "unfollow this account",
        "unfollow them",

        "এই প্রোফাইল আনফলো করো",
        "প্রোফাইল আনফলো করো",
        "এই অ্যাকাউন্ট আনফলো করো",
        "আনফলো করে দাও",
        "ফলো বাদ দাও",
    }

    INSTAGRAM_FOLLOW_CONTEXT_COMMANDS = {
        "follow",
        "ফলো করো",
        "ফলো",
        "ফলো করে দাও",
        "ফলো করে নাও",
    }

    INSTAGRAM_UNFOLLOW_CONTEXT_COMMANDS = {
        "unfollow",
        "আনফলো করো",
        "আনফলো",
        "ফলো বাদ দাও",
    }

    # ==========================================================
    # INSTAGRAM COMMENT (spec section I)
    # ==========================================================

    INSTAGRAM_COMMENT_CONTEXT_COMMANDS = {
        "comment",
        "কমেন্ট করো",
        "কমেন্ট",
        "এই পোস্টে কমেন্ট করো",
        "এই রিলে কমেন্ট করো",
        "কমেন্ট দাও",
        "কমেন্ট লিখো",
        "মতামত দাও",
        "কমেন্ট করে দাও",
    }

    # "এই Reel-এ [text] comment করো" / "এই পোস্টে [text] কমেন্ট করো"
    # — text supplied in the same utterance.
    INSTAGRAM_COMMENT_WITH_TEXT_PATTERNS = (
        r"^এই\s+reel\s*-?এ\s+(.+?)\s+comment\s+কর[োw]?$",
        r"^এই\s+রিলে\s+(.+?)\s+কমেন্ট\s+কর[োw]?$",
        r"^এই\s+পোস্টে\s+(.+?)\s+কমেন্ট\s+কর[োw]?$",
        r"^এই\s+রিলে\s+(.+?)\s+কমেন্ট\s+দাও$",
        r"^এই\s+পোস্টে\s+(.+?)\s+কমেন্ট\s+দাও$",
        r"^কমেন্ট\s+কর[োw]?\s+(.+)$",
        r"^কমেন্ট\s+দাও\s+(.+)$",
        r"^comment\s+(.+?)\s+on\s+this\s+reel$",
        r"^comment\s+(.+?)\s+on\s+this\s+post$",
        r"^comment\s+(.+)$",
    )

    # ==========================================================
    # INSTAGRAM SCROLL (spec section M) — context-only; generic
    # "উপরে/নিচে যাও" wording could otherwise collide with other
    # scroll-capable features, so these are only honoured while
    # self.instagram_context is True.
    # ==========================================================

    INSTAGRAM_SCROLL_DOWN_CONTEXT_COMMANDS = {
        "scroll down",
        "নিচে যাও",
        "নিচে স্ক্রল করো",
        "আরও দেখাও",
        "পরেরটা দেখাও",
        "নিচে নামাও",
        "স্ক্রল ডাউন",
        "আরও লোড করো",
    }

    INSTAGRAM_SCROLL_UP_CONTEXT_COMMANDS = {
        "scroll up",
        "উপরে যাও",
        "উপরে স্ক্রল করো",
        "উপরে ওঠো",
        "স্ক্রল আপ",
    }

    # ==========================================================
    # INSTAGRAM SEARCH (spec section F)
    # ==========================================================

    INSTAGRAM_SEARCH_PREFIXES = (
        "search instagram for ",
        "search instagram ",
        "instagram search ",
        "search on instagram for ",
        "search on instagram ",
        "insta search ",

        "ইনস্টাগ্রামে সার্চ করো ",
        "ইনস্টাগ্রামে খুঁজো ",
        "ইনস্টাগ্রামে খোঁজো ",
        "ইনস্টাগ্রাম-এ খুঁজো ",
        "ইন্সটাগ্রামে সার্চ করো ",
        "ইন্সটাগ্রামে খুঁজো ",
        "ইন্সটাগ্রামে খোঁজো ",
        "ইন্সটাগ্রাম-এ খুঁজো ",
        "ইন্সটাগ্রাম সার্চ ",
        "ইনস্টাগ্রাম সার্চ ",
        "ইনস্টায় সার্চ করো ",
        "ইন্সটায় সার্চ করো ",
        "ইনস্টা সার্চ ",
        "ইন্সটা সার্চ ",
    )

    # Word-order variants where the query sits BEFORE the verb
    # ("ইনস্টাগ্রামে আশিক খুঁজো" / "ইন্সটাগ্রামে আশিক সার্চ করো") - a
    # simple prefix strip can't handle these since "ইনস্টাগ্রামে" isn't
    # immediately followed by the query.
    INSTAGRAM_SEARCH_QUERY_FIRST_PATTERNS = (
        r"^ইনস্টাগ্রামে\s+(.+?)\s+খুঁজো$",
        r"^ইন্সটাগ্রামে\s+(.+?)\s+খুঁজো$",
        r"^ইনস্টাগ্রামে\s+(.+?)\s+খোঁজো$",
        r"^ইন্সটাগ্রামে\s+(.+?)\s+খোঁজো$",
        r"^ইনস্টাগ্রামে\s+(.+?)\s+সার্চ\s+কর[োw]?$",
        r"^ইন্সটাগ্রামে\s+(.+?)\s+সার্চ\s+কর[োw]?$",
        r"^ইন্সটাগ্রাম\s*[-–]?এ\s+(.+?)\s+খুঁজো$",
        r"^ইনস্টাগ্রাম\s*[-–]?এ\s+(.+?)\s+খুঁজো$",
        r"^ইন্সটাগ্রাম\s*[-–]?এ\s+(.+?)\s+সার্চ\s+কর[োw]?$",
        r"^ইনস্টাগ্রাম\s*[-–]?এ\s+(.+?)\s+সার্চ\s+কর[োw]?$",
        r"^ইনস্টায়\s+(.+?)\s+খুঁজো$",
        r"^ইন্সটায়\s+(.+?)\s+খুঁজো$",
        r"^ইনস্টায়\s+(.+?)\s+সার্চ\s+কর[োw]?$",
        r"^ইন্সটায়\s+(.+?)\s+সার্চ\s+কর[োw]?$",
        r"^ইনস্টা\s+(.+?)\s+খুঁজো$",
        r"^ইন্সটা\s+(.+?)\s+খুঁজো$",
    )

    INSTAGRAM_OPEN_PROFILE_PATTERNS = (
        r"^(.+?)\s*[-–]?এর\s+ইনস্টাগ্রাম\s+প্রোফাইল\s+খোলো$",
        r"^(.+?)\s*[-–]?এর\s+ইন্সটাগ্রাম\s+প্রোফাইল\s+খোলো$",
        r"^(.+?)\s+profile\s+open\s+koro$",
        r"^open\s+(.+?)'s\s+instagram\s+profile$",
        r"^open\s+(.+?)\s+instagram\s+profile$",
        r"^open\s+(.+?)\s+profile$",
        r"^(.+?)\s*[-–]?এর\s+প্রোফাইল\s+খোলো$",
        r"^(.+?)\s*[-–]?এর\s+প্রোফাইল\s+দেখাও$",
        r"^(.+?)\s*[-–]?এর\s+ইনস্টা\s+প্রোফাইল\s+খোলো$",
        r"^(.+?)\s*[-–]?এর\s+ইন্সটা\s+প্রোফাইল\s+খোলো$",
        r"^(.+?)\s+প্রোফাইল\s+খোলো$",
        r"^(.+?)\s+প্রোফাইল\s+দেখাও$",
        r"^go\s+to\s+(.+?)\s+profile$",
        r"^open\s+instagram\s+profile\s+(?:of\s+)?@?(.+)$",
    )

    # ==========================================================
    # INSTAGRAM MESSAGES / DM (spec sections D, E)
    # ==========================================================

    # "<name>-কে মেসেজ দাও" / "<name>-কে একটা মেসেজ পাঠাও" /
    # "message <name>" — target only, dictated text comes next turn.
    INSTAGRAM_SEND_MESSAGE_PATTERNS = (
        r"^(.+?)\s*[-–]?কে\s+(?:instagram-?এ\s+)?মেসেজ\s+দাও$",
        r"^(.+?)\s*[-–]?কে\s+একটা\s+মেসেজ\s+পাঠাও$",
        r"^(.+?)\s*[-–]?কে\s+মেসেজ\s+পাঠাও$",
        r"^(.+?)\s*[-–]?কে\s+মেসেজ\s+কর[োw]?$",
        r"^(.+?)\s*[-–]?কে\s+ডিএম\s+দাও$",
        r"^(.+?)\s*[-–]?কে\s+ডিএম\s+পাঠাও$",
        r"^(.+?)\s*[-–]?কে\s+মেসেজ\s+করে\s+দাও$",
        r"^(.+?)\s*[-–]?কে\s+একটা\s+মেসেজ\s+দাও$",
        r"^send\s+(?:a\s+)?message\s+to\s+(.+)$",
        r"^message\s+(.+)$",
        r"^dm\s+(.+)$",
        r"^text\s+(.+)$",
        r"^(.+?)\s+কে\s+মেসেজ$",
        r"^open\s+(.+?)\s+chat$",
        r"^open\s+(.+?)\s+dm$",
        r"^open\s+(.+?)\s+message$",
        r"^(.+?)\s+chat\s+খোলো$",
        r"^(.+?)\s+চ্যাট\s+খোলো$",
        r"^(.+?)\s+এর\s+চ্যাট\s+খোলো$",
        r"^(.+?)\s+এর\s+মেসেজ\s+খোলো$",
        r"^(.+?)\s+চ্যাট\s+ওপেন\s+কর[োw]?$",
    )

    # "<name>-কে বলো <text>" — target + full text in one utterance.
    # Group 1 = username, Group 2 = message text.
    INSTAGRAM_SEND_MESSAGE_WITH_TEXT_PATTERNS = (
        r"^(.+?)\s*[-–]?কে\s+বলো\s+(.+)$",
        r"^(.+?)\s*[-–]?কে\s+বলুন\s+(.+)$",
        r"^(.+?)\s*[-–]?কে\s+মেসেজ\s+দাও\s+(.+)$",
        r"^(.+?)\s*[-–]?কে\s+মেসেজ\s+পাঠাও\s+(.+)$",
        r"^(.+?)\s*[-–]?কে\s+ডিএম\s+করে\s+বলো\s+(.+)$",
        r"^(.+?)\s*[-–]?কে\s+লিখে\s+দাও\s+(.+)$",
        r"^tell\s+(.+?)\s+(.+)$",
        r"^message\s+(.+?)\s+saying\s+(.+)$",
        r"^dm\s+(.+?)\s+(.+)$",
        r"^send\s+(?:a\s+)?message\s+to\s+(.+?)\s+saying\s+(.+)$",
        r"^send\s+to\s+(.+?)\s+(.+)$",
    )

    INSTAGRAM_OPEN_FIRST_MESSAGE_COMMANDS = {
        "open first message",
        "first message",
        "open first chat",

        "প্রথম মেসেজ খোলো",
        "প্রথম চ্যাট খোলো",
        "প্রথমটা খোলো",
    }

    INSTAGRAM_OPEN_NEXT_MESSAGE_COMMANDS = {
        "open next message",
        "next message",
        "next chat",

        "পরের মেসেজ খোলো",
        "পরের চ্যাট খোলো",
        "নেক্সট মেসেজ",
    }

    INSTAGRAM_OPEN_PREVIOUS_MESSAGE_COMMANDS = {
        "open previous message",
        "previous message",
        "previous chat",

        "আগের মেসেজ খোলো",
        "আগের চ্যাট খোলো",
        "প্রিভিয়াস মেসেজ",
    }

    INSTAGRAM_CONFIRM_YES_COMMANDS = {
        "হ্যাঁ",
        "হ্যাঁ পাঠাও",
        "পাঠাও",
        "send",
        "send it",
        "yes",
        "confirm",
        "share",
        "ok",
        "okay",
        "হুম",
        "ঠিক আছে",
        "পাঠিয়ে দাও",
        "করে দাও",
    }

    INSTAGRAM_CONFIRM_NO_COMMANDS = {
        "না",
        "cancel",
        "বাদ দাও",
        "না পাঠিও না",
        "don't send",
        "dont send",
        "নাহ",
        "ক্যান্সেল",
        "থামো",
        "স্টপ",
    }

    # ==========================================================
    # INIT
    # ==========================================================

    def __init__(
        self,
        state_manager: Optional[Any] = None,
        ai_engine: Optional[Any] = None,
    ) -> None:

        self.logger = get_logger(
            "CommandRouter"
        )

        self.state_manager = state_manager
        self.ai_engine = ai_engine
        self.camera = CameraController() if CameraController else None 

        # ------------------------------------------------------
        # PC
        # ------------------------------------------------------

        self.pc = None

        if PCController is not None:

            try:

                self.pc = PCController()

                self.logger.info(
                    "PC controller connected."
                )

            except Exception as exc:

                self.logger.exception(
                    "PCController initialization failed: %s",
                    exc,
                )

        # ------------------------------------------------------
        # Browser
        # ------------------------------------------------------

        self.browser = None

        if BrowserController is not None:

            try:

                self.browser = BrowserController()

                self.logger.info(
                    "Browser controller connected."
                )

            except Exception as exc:

                self.logger.exception(
                    "BrowserController initialization failed: %s",
                    exc,
                )

        # ------------------------------------------------------
        # YouTube
        # ------------------------------------------------------

        self.youtube = None

        if YouTubeController is not None:

            try:

                self.youtube = YouTubeController()

                self.logger.info(
                    "YouTube controller connected."
                )

            except Exception as exc:

                self.logger.exception(
                    "YouTubeController initialization failed: %s",
                    exc,
                )

        # ------------------------------------------------------
        # YouTube context
        # ------------------------------------------------------

        self.youtube_context: bool = False

        # ------------------------------------------------------
        # Android phone (ADB)
        # ------------------------------------------------------

        self.phone = None
        try:
            from config import PHONE_CONTROL_ENABLED
            phone_enabled = bool(PHONE_CONTROL_ENABLED)
        except Exception:
            phone_enabled = (
                os.getenv("PHONE_CONTROL_ENABLED", "true").strip().lower()
                in {"1", "true", "yes", "on"}
            )

        if phone_enabled and AndroidPhoneController is not None:
            try:
                self.phone = AndroidPhoneController(logger=self.logger)
                self.logger.info(
                    "Phone controller connected (adb available=%s).",
                    self.phone.available(),
                )
            except Exception as exc:
                self.logger.exception(
                    "AndroidPhoneController init failed: %s",
                    exc,
                )
                self.phone = None

        # ------------------------------------------------------
        # Instagram
        # ------------------------------------------------------

        self.instagram = None

        if InstagramController is not None:

            try:

                self.instagram = InstagramController()

                self.logger.info(
                    "Instagram controller connected."
                )

            except Exception as exc:

                self.logger.exception(
                    "InstagramController initialization failed: %s",
                    exc,
                )

        # ------------------------------------------------------
        # Instagram context
        # ------------------------------------------------------

        self.instagram_context: bool = False

        # ------------------------------------------------------
        # Spotify
        # ------------------------------------------------------

        self.spotify = None

        if SpotifyController is not None:

            try:

                self.spotify = SpotifyController()

                self.logger.info(
                    "Spotify controller connected."
                )

            except Exception as exc:

                self.logger.exception(
                    "SpotifyController initialization failed: %s",
                    exc,
                )

        self.spotify_context: bool = False

        # ------------------------------------------------------
        # Desktop mouse / keyboard
        # ------------------------------------------------------

        self.desktop = None

        if DesktopAgent is not None:

            try:

                self.desktop = DesktopAgent()

                self.logger.info(
                    "Desktop agent connected (available=%s).",
                    self.desktop.available,
                )

            except Exception as exc:

                self.logger.exception(
                    "DesktopAgent initialization failed: %s",
                    exc,
                )

        self.vision = None

        if VisionAgent is not None and self.desktop is not None:

            try:

                self.vision = VisionAgent(self.desktop)

                self.logger.info(
                    "Vision desktop agent connected."
                )

            except Exception as exc:

                self.logger.exception(
                    "VisionAgent initialization failed: %s",
                    exc,
                )

        self.logger.info(
            "Command router initialized."
        )

    # ==========================================================
    # CLEAN TEXT
    # ==========================================================

    @staticmethod
    def _clean_text(
        text: str,
    ) -> str:

        text = str(
            text or ""
        ).strip().lower()

        if not text:
            return ""

        text = re.sub(
            r"[?!.,;:।|]+",
            " ",
            text,
        )

        text = re.sub(
            r"\s+",
            " ",
            text,
        )

        return text.strip()

    @classmethod
    def _detect_local_clock_query(
        cls,
        text: str,
    ) -> str | None:
        """
        Detect pure local clock questions (time / date / weekday).

        Returns action name: "time", "date", or "day".
        These must never hit Tavily or Google.
        """
        cleaned = cls._clean_text(text)
        if not cleaned or len(cleaned) > 60:
            return None

        # ---- TIME ----
        # Note: avoid \b around Bangla — Python \b is unreliable on Unicode.
        time_patterns = [
            r"\bwhat(?:'s|s|\s+is)?\s+the\s+time\b",
            r"\bwhat\s+time\s+is\s+it\b",
            r"\bcurrent\s+time\b",
            r"\btime\s+now\b",
            r"কয়টা\s*বাজে",
            r"কয়টা\s*বাজছে",
            r"এখন\s*কয়টা",
            r"এখন\s*সময়",
            r"এখন\s*কত\s*টা",
            r"সময়\s*কত",
            r"কত\s*টা\s*বাজে",
        ]
        for pat in time_patterns:
            if re.search(pat, cleaned, re.IGNORECASE):
                # Avoid matching longer news-like phrases.
                if re.search(r"খবর|news|weather|আবহাওয়া|আবহাওয়া|দাম|মূল্য", cleaned):
                    continue
                return "time"

        # ---- DAY OF WEEK ----
        day_patterns = [
            r"\bwhat\s+day\s+is\s+it\b",
            r"\bwhat(?:'s|s|\s+is)?\s+today\b",
            r"\bwhich\s+day\b",
            r"আজকে?\s*ক[িী]\s*বার",
            r"আজ\s*ক[িী]\s*বার",
            r"ক[িী]\s*বার\s*(?:আজ|আজকে)?",
            r"আজকের?\s*বার",
            r"বার\s*ক[িী]",
        ]
        for pat in day_patterns:
            if re.search(pat, cleaned, re.IGNORECASE):
                return "day"

        # ---- DATE ----
        date_patterns = [
            r"\bwhat(?:'s|s|\s+is)?\s+the\s+date\b",
            r"\bwhat(?:'s|s|\s+is)?\s+today(?:'s)?\s+date\b",
            r"\btoday(?:'s)?\s+date\b",
            r"\bcurrent\s+date\b",
            r"আজকে?\s*কয়\s*তারিখ",
            r"আজ\s*কয়\s*তারিখ",
            r"কয়\s*তারিখ",
            r"আজকের?\s*তারিখ",
            r"তারিখ\s*কত",
            r"তারিখ\s*ক[িী]",
            r"আজকে?\s*তারিখ",
        ]
        for pat in date_patterns:
            if re.search(pat, cleaned, re.IGNORECASE):
                return "date"

        return None

    # ==========================================================
    # AUTH
    # ==========================================================

    def _is_authenticated(
        self,
    ) -> bool:

        manager = self.state_manager

        if manager is None:
            return False

        try:

            value = getattr(
                manager,
                "authenticated",
                None,
            )

            if value is not None:
                return bool(value)

        except Exception:
            pass

        try:

            method = getattr(
                manager,
                "is_authenticated",
                None,
            )

            if callable(method):

                return bool(
                    method()
                )

        except Exception:
            pass

        try:

            method = getattr(
                manager,
                "is_locked",
                None,
            )

            if callable(method):

                return not bool(
                    method()
                )

        except Exception:
            pass

        return False

    # ==========================================================
    # LOCKED
    # ==========================================================

    @staticmethod
    def _locked_result(
        command: str = "",
    ) -> dict[str, Any]:

        return {
            "success": False,
            "locked": True,
            "action": "locked_command_blocked",
            "source": "security",
            "command": command,
            "error_type": "jarvis_locked",
            "handled": True,
        }

    # ==========================================================
    # AUTH REQUIRED
    # ==========================================================

    def _require_authentication(
        self,
        command: str,
    ) -> Optional[dict[str, Any]]:

        if self._is_authenticated():
            return None

        self.logger.warning(
            "Protected command blocked: %s",
            command,
        )

        return self._locked_result(
            command
        )

    # ==========================================================
    # QUESTION
    # ==========================================================

    @classmethod
    def _looks_like_question(
        cls,
        text: str,
    ) -> bool:

        raw = str(
            text or ""
        )

        if "?" in raw:
            return True

        cleaned = cls._clean_text(
            raw
        )

        if not cleaned:
            return False

        words = cleaned.split()

        question_words = {
            "কি",
            "কী",
            "কেন",
            "কিভাবে",
            "কীভাবে",
            "কখন",
            "কোথায়",
            "কোথায়",
            "কে",
            "কত",
            "কোন",
            "কোনটা",
            "কেমন",

            "what",
            "why",
            "how",
            "when",
            "where",
            "who",
            "which",
            "can",
            "could",
            "would",
            "should",
            "is",
            "are",
            "do",
            "does",
        }

        if words and words[0] in question_words:
            return True

        question_phrases = (
            "নাম কি",
            "নাম কী",
            "কি খবর",
            "কী খবর",
            "কীভাবে",
            "কিভাবে",
            "কেন",
            "কখন",
            "কোথায়",
            "কোথায়",
        )

        return any(
            phrase in cleaned
            for phrase in question_phrases
        )

    # ==========================================================
    # URL / DOMAIN
    # ==========================================================

    @classmethod
    def _is_url_or_domain(
        cls,
        value: str,
    ) -> bool:

        text = str(
            value or ""
        ).strip()

        if not text:
            return False

        if re.match(
            r"^https?://",
            text,
            flags=re.IGNORECASE,
        ):
            return True

        if re.match(
            r"^www\.[a-z0-9-]+\.[a-z]{2,}(?:[/:?#].*)?$",
            text,
            flags=re.IGNORECASE,
        ):
            return True

        if re.match(
            r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:[/:?#].*)?$",
            text,
            flags=re.IGNORECASE,
        ):
            return True

        if re.match(
            r"^localhost(?::\d+)?(?:[/:?#].*)?$",
            text,
            flags=re.IGNORECASE,
        ):
            return True

        return False

    # ==========================================================
    # NORMALIZE URL
    # ==========================================================

    @staticmethod
    def _normalize_url(
        value: str,
    ) -> str:

        text = str(
            value or ""
        ).strip()

        if not text:
            return ""

        if re.match(
            r"^https?://",
            text,
            flags=re.IGNORECASE,
        ):
            return text

        return f"https://{text}"

    # ==========================================================
    # WEBSITE ALIAS
    # ==========================================================

    @classmethod
    def _website_alias(
        cls,
        target: str,
    ) -> str:

        cleaned = cls._clean_text(
            target
        )

        if not cleaned:
            return ""

        return cls.WEBSITE_ALIASES.get(
            cleaned,
            "",
        )

    # ==========================================================
    # OPEN DETECTION
    # ==========================================================

    def _has_open_command(
        self,
        command: str,
    ) -> bool:

        text = str(
            command or ""
        ).strip().lower()

        if not text:
            return False

        for prefix in self.OPEN_PREFIXES:

            if text.startswith(prefix):
                return True

        for suffix in self.OPEN_SUFFIXES:

            if text.endswith(suffix):
                return True

        return False

    # ==========================================================
    # OPEN TARGET
    # ==========================================================

    def extract_open_target(
        self,
        command: str,
    ) -> str:

        text = str(
            command or ""
        ).strip()

        if not text:
            return ""

        text = re.sub(
            r"\s+",
            " ",
            text,
        ).strip()

        changed = True

        while changed:

            changed = False
            lower = text.lower()

            for prefix in sorted(
                self.OPEN_PREFIXES,
                key=len,
                reverse=True,
            ):

                if lower.startswith(prefix):

                    text = text[
                        len(prefix):
                    ].strip()

                    changed = True
                    break

        changed = True

        while changed:

            changed = False
            lower = text.lower()

            for suffix in sorted(
                self.OPEN_SUFFIXES,
                key=len,
                reverse=True,
            ):

                if lower.endswith(suffix):

                    text = text[
                        :-len(suffix)
                    ].strip()

                    changed = True
                    break

        return text.strip()

    # ==========================================================
    # CLOSE TARGET
    # ==========================================================

    def extract_close_target(
        self,
        command: str,
    ) -> str:

        text = str(
            command or ""
        ).strip()

        if not text:
            return ""

        text = re.sub(
            r"\s+",
            " ",
            text,
        ).strip()

        lower = text.lower()

        for prefix in sorted(
            self.CLOSE_PREFIXES,
            key=len,
            reverse=True,
        ):

            if lower.startswith(prefix):

                return text[
                    len(prefix):
                ].strip()

        for suffix in sorted(
            self.CLOSE_SUFFIXES,
            key=len,
            reverse=True,
        ):

            if lower.endswith(suffix):

                return text[
                    :-len(suffix)
                ].strip()

        return ""

    # ==========================================================
    # MINIMIZE TARGET
    # ==========================================================

    def extract_minimize_target(
        self,
        command: str,
    ) -> str:

        text = str(
            command or ""
        ).strip()

        if not text:
            return ""

        text = re.sub(
            r"\s+",
            " ",
            text,
        ).strip()

        lower = text.lower()

        for prefix in sorted(
            self.MINIMIZE_PREFIXES,
            key=len,
            reverse=True,
        ):

            if lower.startswith(prefix):

                return text[
                    len(prefix):
                ].strip()

        for suffix in sorted(
            self.MINIMIZE_SUFFIXES,
            key=len,
            reverse=True,
        ):

            if lower.endswith(suffix):

                return text[
                    :-len(suffix)
                ].strip()

        return ""

    # ==========================================================
    # TARGET ALIAS
    # ==========================================================

    def _deterministic_target_alias(
        self,
        target: str,
    ) -> str:

        raw = str(
            target or ""
        ).strip()

        if not raw:
            return ""

        cleaned = self._clean_text(
            raw
        )

        alias = self.TARGET_ALIASES.get(
            cleaned
        )

        if alias:
            return alias

        return self.ENGLISH_ALIASES.get(
            cleaned,
            "",
        )

    # ==========================================================
    # CANONICAL TARGET
    # ==========================================================

    def _canonical_target(
        self,
        target: str,
    ) -> str:

        target = str(
            target or ""
        ).strip()

        if not target:
            return ""

        if self._is_url_or_domain(
            target
        ):
            return self._normalize_url(
                target
            )

        website = self._website_alias(
            target
        )

        if website:
            return website

        deterministic = (
            self._deterministic_target_alias(
                target
            )
        )

        if deterministic:
            return deterministic

        ai = self.ai_engine

        if ai is not None:

            method = getattr(
                ai,
                "normalize_target",
                None,
            )

            if callable(method):

                try:

                    normalized = method(
                        target
                    )

                    normalized = str(
                        normalized or ""
                    ).strip()

                    if normalized:

                        if self._is_url_or_domain(
                            normalized
                        ):
                            return self._normalize_url(
                                normalized
                            )

                        website = self._website_alias(
                            normalized
                        )

                        if website:
                            return website

                        return normalized

                except Exception as exc:

                    self.logger.debug(
                        "AI target normalization failed: %s",
                        exc,
                    )

        return target

    # ==========================================================
    # NORMALIZE RESULT
    # ==========================================================

    @staticmethod
    def _normalize_controller_result(
        result: Any,
        action: str,
        target: str,
        source: str,
    ) -> dict[str, Any]:

        if isinstance(result, dict):

            normalized = dict(
                result
            )

        else:

            normalized = {
                "success": bool(result)
            }

        normalized["success"] = bool(
            normalized.get(
                "success",
                False,
            )
        )

        normalized["action"] = normalized.get(
            "action",
            action,
        )

        normalized["target"] = normalized.get(
            "target",
            target,
        )

        normalized["source"] = source
        normalized["handled"] = True

        return normalized

    # ==========================================================
    # YOUTUBE SET HELPER
    # ==========================================================

    @classmethod
    def _youtube_clean_set(
        cls,
        commands: set[str] | tuple[str, ...],
    ) -> set[str]:

        return {
            cls._clean_text(item)
            for item in commands
            if cls._clean_text(item)
        }

    # ==========================================================
    # YOUTUBE NAME
    # ==========================================================

    @classmethod
    def _is_youtube_name(
        cls,
        text: str,
    ) -> bool:

        cleaned = cls._clean_text(
            text
        )

        return cleaned in {
            cls._clean_text(item)
            for item in cls.YOUTUBE_NAMES
        }

    # ==========================================================
    # YOUTUBE SEARCH
    # ==========================================================

    # Markers that make a "search"-shaped command explicitly about
    # Google rather than YouTube. Shared by _route_youtube() (bare
    # "search X" defaults to YouTube) and _is_youtube_context_command()
    # (same exclusion, for when a YouTube session is already active)
    # so the two never disagree about what counts as "explicitly
    # Google".
    _GOOGLE_SEARCH_MARKERS = (
        "search google",
        "google search",
        "গুগলে সার্চ",
        "গুগল এ সার্চ",
    )

    def _is_explicit_google_search(
        self,
        command: str,
    ) -> bool:

        cleaned = self._clean_text(
            command
        )

        return any(
            marker in cleaned
            for marker in self._GOOGLE_SEARCH_MARKERS
        )

    def _has_youtube_search(
        self,
        command: str,
    ) -> bool:

        text = str(
            command or ""
        ).strip().lower()

        if not text:
            return False

        for prefix in self.YOUTUBE_SEARCH_PREFIXES:

            if text.startswith(prefix):
                return True

            # Bare trigger with no query after it (e.g. just
            # "ইউটিউব সার্চ" / "youtube search"). Still routed as an
            # explicit YouTube search — _route_youtube already
            # returns a deterministic "missing_query" result when
            # the extracted query is empty, so this never falls
            # through to conversation/AI.
            if text == prefix.strip():
                return True

        stripped = str(command or "").strip()

        for pattern in self.YOUTUBE_SEARCH_QUERY_FIRST_PATTERNS:

            if re.match(pattern, stripped, flags=re.IGNORECASE):
                return True

        return False

    def _extract_youtube_search_query(
        self,
        command: str,
    ) -> str:

        text = str(
            command or ""
        ).strip()

        if not text:
            return ""

        text = re.sub(
            r"\s+",
            " ",
            text,
        ).strip()

        lower = text.lower()

        for prefix in sorted(
            self.YOUTUBE_SEARCH_PREFIXES,
            key=len,
            reverse=True,
        ):

            if lower.startswith(prefix):

                return text[
                    len(prefix):
                ].strip()

        for pattern in self.YOUTUBE_SEARCH_QUERY_FIRST_PATTERNS:

            match = re.match(
                pattern,
                text,
                flags=re.IGNORECASE,
            )

            if match:

                query = match.group(1).strip()

                if query:
                    return query

        return ""

    # ==========================================================
    # PLAY QUERY
    # ==========================================================

    def _extract_youtube_play_query(
        self,
        command: str,
    ) -> str:

        text = self._clean_text(
            command
        )

        if not text:
            return ""

        for pattern in self.YOUTUBE_PLAY_QUERY_PATTERNS:

            match = re.match(
                pattern,
                text,
                flags=re.IGNORECASE,
            )

            if match:

                query = match.group(
                    1
                ).strip()

                if query:
                    return query

        return ""

    # ==========================================================
    # YOUTUBE RESULT INDEX
    # ==========================================================

    def _extract_youtube_result_index(
        self,
        command: str,
        require_video_word: bool = True,
    ) -> Optional[int]:
        """
        Parse a 1-based result index out of a command such as:

            "প্রথম ভিডিও চালু"        -> 1
            "দ্বিতীয় ভিডিওটা চালাও"    -> 2
            "third video"             -> 3
            "video number 2"          -> 2
            "১ নম্বর ভিডিও"           -> 1
            "1st video"               -> 1

        When ``require_video_word`` is True (the default - used for
        commands that must be unambiguous on their own), a match is
        only accepted if the command also mentions "video"/"ভিডিও"/
        "result"/"youtube" etc, so an unrelated sentence containing
        the word "first" is never misread as a YouTube command.

        When False (used for follow-ups inside an already-active
        YouTube session, e.g. "প্রথমটা চালাও" / "the first one"),
        a bare ordinal + anaphoric suffix is enough, since the
        active YouTube context already establishes what "it" means.

        Returns None if nothing usable was found - callers must
        never fabricate an index.
        """

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return None

        for pattern in self.YOUTUBE_INDEX_LEAD_IN_PATTERNS:

            cleaned = re.sub(
                pattern,
                "",
                cleaned,
            ).strip()

        normalized = cleaned.translate(
            self._BANGLA_DIGIT_TRANSLATION
        )

        has_video_word = any(
            marker in normalized
            for marker in self.YOUTUBE_VIDEO_WORD_MARKERS
        )

        # ------------------------------------------------------
        # "video number 2" / "video 2"
        # ------------------------------------------------------

        match = re.search(
            r"video\s*(?:number|no\.?)?\s*(\d{1,2})\b",
            normalized,
        )

        if match:
            return int(match.group(1))

        # ------------------------------------------------------
        # "ভিডিও নম্বর ২" / "ভিডিও নাম্বার ২" / "ভিডিও ২"
        # ------------------------------------------------------

        match = re.search(
            r"ভিডিও\s*(?:নাম্বার|নম্বর)?\s*(\d{1,2})\b",
            normalized,
        )

        if match:
            return int(match.group(1))

        # ------------------------------------------------------
        # "২ নম্বর (ভিডিও)"
        # ------------------------------------------------------

        match = re.search(
            r"(\d{1,2})\s*নম্বর",
            normalized,
        )

        if match:
            return int(match.group(1))

        # ------------------------------------------------------
        # "1st" / "2nd" / "3rd" / "4th" video
        # ------------------------------------------------------

        match = re.search(
            r"\b(\d{1,2})(?:st|nd|rd|th)\b",
            normalized,
        )

        if match:

            if (not require_video_word) or has_video_word:
                return int(match.group(1))

        # ------------------------------------------------------
        # Ordinal words.
        #
        # "Strong" forms - an anaphoric suffix ("প্রথমটা" ==
        # "the first one") or the English "first one" pattern -
        # are unambiguous enough to trust on their own, in or out
        # of an active YouTube session.
        #
        # A BARE ordinal word with neither suffix nor "one"
        # ("প্রথম", "first") is common in totally unrelated speech
        # ("প্রথমে চা খাবো" = "I'll have tea first", "who came
        # first") - so it is only trusted when the command also
        # clearly references a video/YouTube, regardless of
        # require_video_word. This is what keeps an active YouTube
        # session from hijacking unrelated sentences.
        # ------------------------------------------------------

        for word, value in self.YOUTUBE_ORDINAL_WORDS.items():

            strong_form = (
                f"{word}টা" in normalized
                or f"{word}টি" in normalized
                or f"{word} one" in normalized
            )

            if strong_form:
                return value

            if word in normalized and has_video_word:
                return value

        return None

    # ==========================================================
    # PURE ORDINAL PHRASE
    # ==========================================================
    #
    # A handful of YOUTUBE_PLAY_QUERY_PATTERNS entries (e.g.
    # r"^youtube\s+play\s+(.+)$" or r"^ইউটিউবে\s+(.+?)\s+চালাও$")
    # are written to catch "play <song> on youtube" style search
    # requests. But their capture group is greedy about WHAT it
    # accepts, so a genuinely ordinal follow-up phrased the same
    # way - "youtube play first video", "ইউটিউবে প্রথম ভিডিও চালাও"
    # ("play the first video on YouTube") - also matches, and would
    # get treated as a brand new search for the literal text "first
    # video" / "প্রথম ভিডিও" instead of routing to the stored-result
    # player. That is exactly the "ordinal playback must never
    # trigger a new search" failure mode this project must avoid.
    #
    # _is_pure_ordinal_phrase() closes that gap: it checks whether
    # an extracted play-query phrase is made up ENTIRELY of ordinal/
    # index vocabulary plus generic filler words ("video", "the",
    # "one", "নম্বর", ...), with nothing else left over. A real
    # search term like "second chance" or "believer" always has
    # left-over words ("chance", "believer") that aren't in this
    # vocabulary, so those are correctly left alone and still
    # searched for as before.
    # ==========================================================

    _YOUTUBE_ORDINAL_PHRASE_FILLER_WORDS = frozenset(
        {
            "video",
            "videos",
            "result",
            "results",
            "one",
            "the",
            "a",
            "an",
            "number",
            "no",
            "নম্বর",
            "নাম্বার",
            "ভিডিও",
            "ভিডিওটা",
            "ভিডিওটি",
            "রেজাল্ট",
        }
    )

    def _is_pure_ordinal_phrase(
        self,
        phrase: str,
    ) -> bool:

        cleaned = self._clean_text(
            phrase
        )

        if not cleaned:
            return False

        normalized = cleaned.translate(
            self._BANGLA_DIGIT_TRANSLATION
        )

        tokens = normalized.split()

        if not tokens:
            return False

        ordinal_words = set(
            self.YOUTUBE_ORDINAL_WORDS.keys()
        )

        for token in tokens:

            if token.isdigit():
                continue

            if re.fullmatch(
                r"\d{1,2}(?:st|nd|rd|th)",
                token,
            ):
                continue

            if token in ordinal_words:
                continue

            if token in self._YOUTUBE_ORDINAL_PHRASE_FILLER_WORDS:
                continue

            # Anaphoric suffix forms, e.g. "প্রথমটা" / "প্রথমটি".
            stripped = token

            for suffix in ("টা", "টি"):

                if stripped.endswith(suffix):
                    stripped = stripped[: -len(suffix)]
                    break

            if stripped in ordinal_words:
                continue

            return False

        return True

    # ==========================================================
    # HOME / DASHBOARD VIDEO PLAYBACK
    # ==========================================================
    #
    # A completely separate command family from both "play the Nth
    # video" (search-result playback) and suggestion-list playback:
    # "play the first video from the YouTube dashboard/home" must
    # resolve against the home feed (YouTubeController.
    # last_home_results), never against search results or the
    # currently-playing video's related-video sidebar.
    #
    # NOTE: bare "home" is deliberately NOT a marker on its own -
    # every spec example pairs it with "dashboard"/"youtube"/"page"
    # ("YouTube dashboard", "YouTube home", "home page"), so a bare
    # "home" never collides with unrelated smart-home/system "go
    # home" style commands elsewhere in this router.
    # ==========================================================

    YOUTUBE_HOME_MARKERS = (
        "dashboard",
        "youtube dashboard",
        "youtube home",
        "home page",
        "homepage",
        "from home",
        "from the home",
        "home video",
        "ড্যাশবোর্ড",
        "ড্যাশবোর্ডের",
        "ড্যাশবোর্ড থেকে",
        "হোম পেজ",
        "হোমপেজ",
        "ইউটিউব হোম",
        "হোম থেকে",
    )

    def _has_home_marker(
        self,
        command: str,
    ) -> bool:
        """
        True if *command* explicitly references the YouTube home/
        dashboard feed (as opposed to a plain search-result or
        suggestion-list "play the Nth video" command).
        """

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return False

        return any(
            marker in cleaned
            for marker in self.YOUTUBE_HOME_MARKERS
        )

    def _extract_youtube_home_index(
        self,
        command: str,
    ) -> Optional[int]:
        """
        Parse a 1-based index out of a home/dashboard playback
        command such as:

            "Open the first video from YouTube dashboard" -> 1
            "YouTube dashboard er prothom video ta chalu koro" -> 1
            "ড্যাশবোর্ডের প্রথম ভিডিওটা চালু করো" -> 1
            "YouTube dashboard থেকে 2 নম্বর ভিডিও চালু করো" -> 2

        Returns None unless the command clearly references the
        home/dashboard feed at all (see _has_home_marker) - a bare
        "play the first video" must NEVER be treated as a dashboard
        command, or it would silently take over the search-result
        playback path.
        """

        if not self._has_home_marker(
            command
        ):
            return None

        return self._extract_youtube_result_index(
            command,
            require_video_word=False,
        )

    # ==========================================================
    # SUGGESTION / RELATED-VIDEO PLAYBACK
    # ==========================================================
    #
    # A completely separate command family from "play the Nth
    # video" (search-result playback, above). "Play second video
    # from suggestion list" / "play 2nd suggested video" must
    # resolve against the CURRENTLY PLAYING video's related-video
    # list (YouTubeController.last_suggestion_results), never
    # against last_search_results - see requirement: search
    # results and suggestion results must never mix.
    # ==========================================================

    YOUTUBE_SUGGESTION_MARKERS = (
        "suggestion list",
        "suggestion",
        "suggestions",
        "suggested video",
        "suggested",
        "related video",
        "related videos",
        "related",
        "recommended video",
        "recommended videos",
        "recommendation",
        "সাজেশন লিস্ট",
        "সাজেশন",
        "সাজেস্টেড",
        "সাজেস্ট করা",
        "রিলেটেড ভিডিও",
        "রিলেটেড",
        "সম্পর্কিত ভিডিও",
        "সম্পর্কিত",
        "suggestion list theke",
        "suggestion theke",
    )

    def _has_suggestion_marker(
        self,
        command: str,
    ) -> bool:
        """
        True if *command* explicitly references the suggestion/
        related-video list (as opposed to a plain search-result
        "play the Nth video" command).
        """

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return False

        return any(
            marker in cleaned
            for marker in self.YOUTUBE_SUGGESTION_MARKERS
        )

    def _extract_youtube_suggestion_index(
        self,
        command: str,
    ) -> Optional[int]:
        """
        Parse a 1-based index out of a suggestion-list playback
        command such as:

            "play second video from suggestion list" -> 2
            "play 2nd suggested video"                -> 2
            "play third suggested video"               -> 3
            "সাজেশন লিস্ট থেকে দ্বিতীয় ভিডিও চালাও"        -> 2

        Returns None unless the command clearly references the
        suggestion/related-video list at all (see
        _has_suggestion_marker) - a bare "play second video" must
        NEVER be treated as a suggestion command, or it would
        silently take over the search-result playback path this
        project's earlier fixes already rely on.

        The actual ordinal/number parsing is delegated to
        _extract_youtube_result_index() with
        require_video_word=False, since the suggestion marker
        itself already makes the command unambiguous - this keeps
        the number-parsing logic (digits, "2nd", ordinal words,
        Bangla digits, etc) in one place rather than duplicated.
        """

        if not self._has_suggestion_marker(
            command
        ):
            return None

        return self._extract_youtube_result_index(
            command,
            require_video_word=False,
        )

    # ==========================================================
    # EXACT YOUTUBE VOLUME PERCENTAGE
    # ==========================================================

    YOUTUBE_VOLUME_WORD_MARKERS = (
        "sound",
        "volume",
        "শব্দ",
        "সাউন্ড",
        "ভলিউম",
    )

    def _extract_youtube_volume_percent(
        self,
        command: str,
    ) -> Optional[int]:
        """
        Parse an exact target volume percentage out of a command
        such as:

            "Sound 60%"                    -> 60
            "set sound to 60 percent"      -> 60
            "volume 60%"                   -> 60
            "volume to 60"                 -> 60
            "sound 60"                     -> 60
            "শব্দ ৬০ শতাংশ করো"              -> 60
            "সাউন্ড ৬০% করো"                -> 60

        Requires the command to mention "sound"/"volume" (English
        or Bangla) - a bare number elsewhere ("video number 2",
        "play the 60th video") must never be misread as a volume
        command. The "%"/"percent"/"শতাংশ" suffix itself is
        OPTIONAL ("sound 60" must work, per spec), so once the
        volume-word requirement is satisfied, the first 1-3 digit
        number in the command is taken as the target percentage.

        This never returns a value outside 0-100 - out-of-range
        input is clamped, never rejected (per spec: "clamp invalid
        values safely to the valid range 0-100").

        Returns None if no volume-word + number combination is
        found at all, so "volume up" / "volume down" / "mute" -
        none of which contain a digit - are correctly left alone
        for their own exact-match handling further down the route.
        """

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return None

        has_volume_word = any(
            marker in cleaned
            for marker in self.YOUTUBE_VOLUME_WORD_MARKERS
        )

        if not has_volume_word:
            return None

        normalized = cleaned.translate(
            self._BANGLA_DIGIT_TRANSLATION
        )

        match = re.search(
            r"(\d{1,3})",
            normalized,
        )

        if not match:
            return None

        try:
            percent = int(
                match.group(1)
            )
        except (TypeError, ValueError):
            return None

        # Clamp rather than reject - an out-of-range spoken number
        # ("sound 150%") must still resolve to a safe, deterministic
        # volume instead of silently doing nothing.
        percent = max(
            0,
            min(
                100,
                percent,
            ),
        )

        return percent

    # ==========================================================
    # YOUTUBE ACTION
    # ==========================================================

    def _youtube_action_from_command(
        self,
        command: str,
    ) -> Optional[str]:

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return None

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_OPEN_COMMANDS
        ):
            return "open"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_PLAY_FIRST_COMMANDS
        ):
            return "play_first"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_PLAY_COMMANDS
        ):
            return "play"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_PAUSE_COMMANDS
        ):
            return "pause"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_RESUME_COMMANDS
        ):
            return "resume"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_NEXT_COMMANDS
        ):
            return "next"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_PREVIOUS_COMMANDS
        ):
            return "previous"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_VOLUME_UP_COMMANDS
        ):
            return "volume_up"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_VOLUME_DOWN_COMMANDS
        ):
            return "volume_down"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_MUTE_COMMANDS
        ):
            return "mute"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_UNMUTE_COMMANDS
        ):
            return "unmute"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_FULLSCREEN_COMMANDS
        ):
            return "fullscreen"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_EXIT_FULLSCREEN_COMMANDS
        ):
            return "exit_fullscreen"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_STOP_COMMANDS
        ):
            return "stop"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_SKIP_AD_COMMANDS
        ):
            return "skip_ad"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_SCROLL_DOWN_COMMANDS
        ):
            return "scroll_down"

        if cleaned in self._youtube_clean_set(
            self.YOUTUBE_SCROLL_UP_COMMANDS
        ):
            return "scroll_up"

        return None

    # ==========================================================
    # YOUTUBE EXPLICIT DETECTION
    # ==========================================================

    def _is_explicit_youtube_command(
        self,
        command: str,
    ) -> bool:

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return False

        if self._youtube_action_from_command(
            cleaned
        ):
            return True

        if self._has_youtube_search(
            command
        ):
            return True

        if self._extract_youtube_play_query(
            command
        ):
            return True

        if self._extract_youtube_result_index(
            command,
            require_video_word=True,
        ) is not None:
            return True

        if self._youtube_media_keyword_action(
            command,
            require_video_word=True,
        ) is not None:
            return True

        if self._youtube_scroll_action_from_tokens(
            command
        ) is not None:
            return True

        return False

    # ==========================================================
    # YOUTUBE CONTEXT ACTION
    # ==========================================================

    def _is_youtube_context_command(
        self,
        command: str,
    ) -> bool:

        # Also treat user-opened YouTube (normal Chrome/Edge) as active
        # context so pause/next/volume work without JARVIS having opened YT.
        if not self.youtube_context:
            try:
                from youtube.native_control import youtube_window_open

                if youtube_window_open():
                    self.youtube_context = True
                    if self.youtube is not None:
                        try:
                            self.youtube._native_mode = True
                            self.youtube.active = True
                        except Exception:
                            pass
                else:
                    return False
            except Exception:
                return False

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return False

        # Explicit YouTube command already handled separately.
        if self._is_explicit_youtube_command(
            command
        ):
            return True

        # ------------------------------------------------------
        # Generic media commands while YouTube context is active
        # ------------------------------------------------------

        context_commands = (
            self.YOUTUBE_PLAY_COMMANDS
            | self.YOUTUBE_PLAY_FIRST_COMMANDS
            | self.YOUTUBE_PAUSE_COMMANDS
            | self.YOUTUBE_RESUME_COMMANDS
            | self.YOUTUBE_NEXT_COMMANDS
            | self.YOUTUBE_PREVIOUS_COMMANDS
            | self.YOUTUBE_VOLUME_UP_COMMANDS
            | self.YOUTUBE_VOLUME_DOWN_COMMANDS
            | self.YOUTUBE_MUTE_COMMANDS
            | self.YOUTUBE_UNMUTE_COMMANDS
            | self.YOUTUBE_FULLSCREEN_COMMANDS
            | self.YOUTUBE_EXIT_FULLSCREEN_COMMANDS
            | self.YOUTUBE_STOP_COMMANDS
            | self.YOUTUBE_SKIP_AD_COMMANDS
            | self.YOUTUBE_SCROLL_DOWN_COMMANDS
            | self.YOUTUBE_SCROLL_UP_COMMANDS
        )

        if cleaned in self._youtube_clean_set(
            context_commands
        ):
            return True

        # ------------------------------------------------------
        # Result-index follow-ups while YouTube context is active
        # ("প্রথমটা চালাও", "second one", "3rd one" - no explicit
        # "video" word needed since the active context already
        # establishes we're talking about search results).
        # ------------------------------------------------------

        if self._extract_youtube_result_index(
            command,
            require_video_word=False,
        ) is not None:
            return True

        if self._youtube_media_keyword_action(
            command,
            require_video_word=False,
        ) is not None:
            return True

        # ------------------------------------------------------
        # Bare "search ..." is intentionally NOT treated as an
        # implicit YouTube search anymore, even while a YouTube
        # session is active - see the search-routing fix in
        # _route_youtube (step 1b was removed). Per the new
        # deterministic routing rule, only an EXPLICIT "ইউটিউব
        # সার্চ ..." (handled above via _is_explicit_youtube_command)
        # searches YouTube; bare "সার্চ X" always falls through to
        # the generic Google-search step regardless of context.
        # ------------------------------------------------------

        return False

    # ==========================================================
    # YOUTUBE EXECUTE
    # ==========================================================

    def _youtube_execute(
        self,
        action: str,
        query: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:

        if self.youtube is None:

            return {
                "success": False,
                "action": action,
                "target": query,
                "source": "youtube",
                "error_type": "youtube_controller_unavailable",
                "handled": True,
            }

        try:

            result = self.youtube.execute(
                action,
                query=query,
                target=query,
                **kwargs,
            )

            normalized = (
                self._normalize_controller_result(
                    result,
                    action=action,
                    target=query,
                    source="youtube",
                )
            )

            # --------------------------------------------------
            # Update context.
            # --------------------------------------------------

            if normalized.get(
                "success",
                False,
            ):

                self.youtube_context = True

            return normalized

        except Exception as exc:

            self.logger.exception(
                "YouTube execution failed: %s",
                exc,
            )

            return {
                "success": False,
                "action": action,
                "target": query,
                "source": "youtube",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # ROUTE YOUTUBE
    # ==========================================================

    def _route_youtube(
        self,
        command: str,
    ) -> Optional[dict[str, Any]]:

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return None

        # ------------------------------------------------------
        # 1. Explicit YouTube search
        # ------------------------------------------------------

        if self._has_youtube_search(
            command
        ):

            query = (
                self._extract_youtube_search_query(
                    command
                )
            )

            if not query:

                return {
                    "success": False,
                    "action": "youtube_search",
                    "target": "",
                    "source": "youtube",
                    "error_type": "missing_query",
                    "handled": True,
                }

            return self._youtube_execute(
                "search",
                query=query,
            )

        # ------------------------------------------------------
        # 2. Explicit play query
        # ------------------------------------------------------

        play_query = (
            self._extract_youtube_play_query(
                command
            )
        )

        if play_query:

            # "youtube play first video" / "ইউটিউবে প্রথম ভিডিও
            # চালাও" etc. also match this pattern, but they are
            # ordinal follow-ups, not a new search term - see
            # _is_pure_ordinal_phrase(). Ordinal playback must
            # NEVER go through the generic search function.
            if self._is_pure_ordinal_phrase(
                play_query
            ):

                ordinal_index = (
                    self._extract_youtube_result_index(
                        command,
                        require_video_word=False,
                    )
                )

                if ordinal_index is not None:

                    return self._youtube_execute(
                        "play_result",
                        index=ordinal_index,
                    )

                # Defensive fallback - shouldn't happen since
                # _is_pure_ordinal_phrase() already found ordinal
                # vocabulary, but never leave the command stranded.

            return self._youtube_execute(
                "search",
                query=play_query,
                play_after_search=True,
            )

        # ------------------------------------------------------
        # 2b. Home/dashboard playback ("play the first video from
        #     YouTube dashboard", "ড্যাশবোর্ডের প্রথম ভিডিওটা চালু
        #     করো").
        #
        #     MUST be checked before step 3 below for the same
        #     reason as suggestion-list playback just below it: a
        #     dashboard command also contains an ordinal + "video"
        #     and would otherwise match step 3's generic Nth-video
        #     (search-context) check, incorrectly playing from
        #     last_search_results instead of the separate home feed.
        #     See _has_home_marker() / requirement: dashboard, search
        #     results, and suggestions must never mix.
        # ------------------------------------------------------

        home_index = (
            self._extract_youtube_home_index(
                command
            )
        )

        if home_index is not None:

            return self._youtube_execute(
                "play_home_result",
                index=home_index,
            )

        # ------------------------------------------------------
        # 2c. Suggestion-list playback ("play second video from
        #     suggestion list", "play 2nd suggested video").
        #
        #     MUST be checked before step 3 below: a command like
        #     "play second video from suggestion list" also
        #     contains an ordinal + "video" and would otherwise
        #     match step 3's generic Nth-video (search-context)
        #     check, incorrectly playing from last_search_results
        #     instead of the separate, currently-active suggestion
        #     list. See _has_suggestion_marker() / requirement:
        #     search results and suggestion results must never mix.
        # ------------------------------------------------------

        suggestion_index = (
            self._extract_youtube_suggestion_index(
                command
            )
        )

        if suggestion_index is not None:

            return self._youtube_execute(
                "play_suggestion",
                index=suggestion_index,
            )

        # ------------------------------------------------------
        # 3. Explicit "Nth video" (play the first/second/third
        #    video, video number 2, 1st video, etc).
        #
        #    Checked before the exact-match action set below so
        #    that natural phrasing variations - not just the exact
        #    strings in YOUTUBE_PLAY_FIRST_COMMANDS - are handled,
        #    and so index 2/3/4/5 are supported at all, which the
        #    exact-match set never covered.
        # ------------------------------------------------------

        result_index = (
            self._extract_youtube_result_index(
                command,
                require_video_word=True,
            )
        )

        if result_index is not None:

            return self._youtube_execute(
                "play_result",
                index=result_index,
            )

        # ------------------------------------------------------
        # 3b. Exact YouTube volume percentage ("sound 60%",
        #     "volume to 63", "শব্দ ৬০ শতাংশ করো").
        #
        #     Checked before the exact-match volume up/down/mute
        #     set in step 4 below: "sound 60%" must never fall
        #     into the fixed +/-5% step commands. There is no
        #     ambiguity between the two - the exact-match sets
        #     below (YOUTUBE_VOLUME_UP_COMMANDS etc.) contain no
        #     digits at all, so a percent command can never match
        #     them and vice versa.
        # ------------------------------------------------------

        volume_percent = (
            self._extract_youtube_volume_percent(
                command
            )
        )

        if volume_percent is not None:

            return self._youtube_execute(
                "set_volume",
                percent=volume_percent,
            )

        # ------------------------------------------------------
        # 4. Explicit action
        # ------------------------------------------------------

        action = (
            self._youtube_action_from_command(
                command
            )
        )

        if action is None:

            # Fallback: keyword-based match for next/previous/
            # pause/resume/stop, so word-order variations like
            # "প্লে নেক্সট ভিডিও" (not in the exact-phrase set)
            # still resolve deterministically instead of falling
            # through to the AI layer.

            action = self._youtube_media_keyword_action(
                command,
                require_video_word=True,
            )

        if action is None:

            action = self._youtube_scroll_action_from_tokens(
                command
            )

        if action is not None:

            return self._youtube_execute(
                action
            )

        # ------------------------------------------------------
        # 5. YouTube context
        # ------------------------------------------------------

        if self._is_youtube_context_command(
            command
        ):

            # Generic search while YouTube is active.
            if self._has_search_command(
                command
            ):

                query = self.extract_search_query(
                    command
                )

                if query:

                    return self._youtube_execute(
                        "search",
                        query=query,
                    )

            # Result-index follow-up ("প্রথমটা চালাও", "second one")
            # - looser match is fine here since context is active.

            result_index = (
                self._extract_youtube_result_index(
                    command,
                    require_video_word=False,
                )
            )

            if result_index is not None:

                return self._youtube_execute(
                    "play_result",
                    index=result_index,
                )

            action = (
                self._youtube_action_from_command(
                    command
                )
            )

            if action is None:

                action = self._youtube_media_keyword_action(
                    command,
                    require_video_word=False,
                )

            if action is None:

                action = self._youtube_scroll_action_from_tokens(
                    command
                )

            if action:

                return self._youtube_execute(
                    action
                )

        return None

    # ==========================================================
    # INSTAGRAM NAME MATCH
    # ==========================================================

    @classmethod
    def _is_instagram_name(
        cls,
        text: str,
    ) -> bool:

        cleaned = cls._clean_text(
            text
        )

        return cleaned in {
            cls._clean_text(item)
            for item in cls.INSTAGRAM_NAMES
        }

    @classmethod
    def _instagram_clean_set(
        cls,
        items: set[str],
    ) -> set[str]:

        return {
            cls._clean_text(item)
            for item in items
        }

    # ==========================================================
    # INSTAGRAM MENTIONED / NAMED-SECTION FALLBACK
    # ==========================================================

    def _instagram_mentioned(
        self,
        command: str,
    ) -> bool:
        """
        True if *command* literally names Instagram anywhere in the
        text (substring, not exact match) - e.g. "ইন্সটাগ্রাম হোমপেজ"
        mentions Instagram even though it isn't in any exact command
        set. Used to gate the navigation fallback below so it can
        never fire on an unrelated command that happens to contain a
        generic word like "home"/"profile"/"message".
        """

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return False

        return any(
            self._clean_text(name) in cleaned
            for name in self.INSTAGRAM_NAMES
        )

    def _instagram_named_section_action(
        self,
        command: str,
    ) -> Optional[str]:
        """
        Fallback, marker-based Instagram navigation detector.

        The exact-match command sets (INSTAGRAM_OPEN_HOME_COMMANDS,
        INSTAGRAM_OPEN_MESSAGES_COMMANDS, ...) only cover phrasings
        anticipated up front, and Bengali voice input produces many
        more variants than any literal set can enumerate. This catches
        anything that (a) names Instagram and (b) names a known
        section (reels/inbox/explore/profile/home) - e.g. "ইন্সটাগ্রাম
        হোমপেজ", "ইন্সটাগ্রাম ইনবক্স" - even with no "খোলো"/"যাও" verb,
        so it can never silently fall through to PCController/
        BrowserController/WebsiteFinder/AI (the bug this fixes).

        Returns an InstagramController action name, or None if this
        command doesn't clearly reference Instagram + a section at
        all (in which case the caller should keep trying other
        routes rather than assume Instagram).
        """

        if not self._instagram_mentioned(
            command
        ):
            return None

        # A question ABOUT Instagram ("ইন্সটাগ্রাম হোমপেজে কী আছে?")
        # is not a command to open it - same guard already used for
        # generic "open <target>" elsewhere in this router.
        if self._looks_like_question(
            command
        ):
            return None

        cleaned = self._clean_text(
            command
        )

        # Never downgrade a Reel action into generic "open_reels".
        # The dedicated action resolver in _route_instagram normally
        # handles these first, but this guard keeps this fallback safe
        # if called independently in the future.
        if self._instagram_reel_marker_action(cleaned):
            return None

        # Most specific first: "reels"/"inbox" must win over the very
        # generic "profile"/"home" markers if a command somehow names
        # more than one section.
        marker_priority = (
            (self.INSTAGRAM_REELS_MARKERS, "open_reels"),
            (self.INSTAGRAM_INBOX_MARKERS, "open_messages"),
            (self.INSTAGRAM_EXPLORE_MARKERS, "open_explore"),
            (self.INSTAGRAM_PROFILE_MARKERS, "open_profile"),
            (self.INSTAGRAM_HOME_MARKERS, "open_home"),
        )

        for markers, action in marker_priority:

            if not any(
                marker in cleaned
                for marker in markers
            ):
                continue

            if action == "open_profile":

                # "<name>-এর প্রোফাইল খোলো" (someone else's profile)
                # should already have matched the dedicated regex
                # extractor (_extract_instagram_profile_target) before
                # this fallback ever runs. If it still contains a
                # possessive "এর" here, that extraction didn't fire
                # for some reason - guessing "own profile" would be
                # wrong, so bail out instead of guessing.
                if "এর" in cleaned:
                    return None

            return action

        # Names Instagram, mentions no specific section, and isn't a
        # question -> treat as a plain "open Instagram".
        return "open_instagram"

    # ==========================================================
    # INSTAGRAM EXECUTE
    # ==========================================================

    def _instagram_execute(
        self,
        action: str,
        **kwargs: Any,
    ) -> dict[str, Any]:

        if self.instagram is None:

            return {
                "success": False,
                "action": action,
                "source": "instagram",
                "error_type": "instagram_controller_unavailable",
                "handled": True,
            }

        try:

            result = self.instagram.execute(
                action,
                **kwargs,
            )

            normalized = (
                self._normalize_controller_result(
                    result,
                    action=action,
                    target=kwargs.get(
                        "username",
                        kwargs.get("query", ""),
                    ),
                    source="instagram",
                )
            )

            if normalized.get(
                "success",
                False,
            ):

                self.instagram_context = True

            return normalized

        except Exception as exc:

            self.logger.exception(
                "Instagram execution failed: %s",
                exc,
            )

            return {
                "success": False,
                "action": action,
                "source": "instagram",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # INSTAGRAM CONTEXT COMMAND
    # ==========================================================

    def _is_instagram_context_command(
        self,
        command: str,
    ) -> bool:

        if not self.instagram_context:
            return False

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return False

        context_commands = (
            self.INSTAGRAM_LIKE_CONTEXT_COMMANDS
            | self.INSTAGRAM_UNLIKE_CONTEXT_COMMANDS
            | self.INSTAGRAM_SAVE_CONTEXT_COMMANDS
            | self.INSTAGRAM_UNSAVE_CONTEXT_COMMANDS
            | self.INSTAGRAM_SHARE_CONTEXT_COMMANDS
            | self.INSTAGRAM_FOLLOW_CONTEXT_COMMANDS
            | self.INSTAGRAM_UNFOLLOW_CONTEXT_COMMANDS
            | self.INSTAGRAM_COMMENT_CONTEXT_COMMANDS
            | self.INSTAGRAM_SCROLL_DOWN_CONTEXT_COMMANDS
            | self.INSTAGRAM_SCROLL_UP_CONTEXT_COMMANDS
            | self.INSTAGRAM_REEL_NEXT_COMMANDS
            | self.INSTAGRAM_REEL_PREVIOUS_COMMANDS
            | self.INSTAGRAM_REEL_PLAY_COMMANDS
            | self.INSTAGRAM_REEL_PAUSE_COMMANDS
            | self.INSTAGRAM_PLAY_CONTEXT_COMMANDS
            | self.INSTAGRAM_PAUSE_CONTEXT_COMMANDS
            | self.INSTAGRAM_REEL_MUTE_COMMANDS
            | self.INSTAGRAM_REEL_UNMUTE_COMMANDS
            | self.INSTAGRAM_MUTE_CONTEXT_COMMANDS
            | self.INSTAGRAM_UNMUTE_CONTEXT_COMMANDS
        )

        return cleaned in self._instagram_clean_set(
            context_commands
        )

    # ==========================================================
    # INSTAGRAM TEXT EXTRACTION HELPERS
    # ==========================================================

    def _extract_instagram_comment_with_text(
        self,
        command: str,
    ) -> Optional[str]:

        text = str(command or "").strip()

        for pattern in self.INSTAGRAM_COMMENT_WITH_TEXT_PATTERNS:

            match = re.match(
                pattern,
                text,
                flags=re.IGNORECASE,
            )

            if match:
                return match.group(1).strip()

        return None

    # Leading "ইন্সটাগ্রামে "/"Instagram-এ " mentions in a DM command
    # ("ইন্সটাগ্রামে বিজয়কে মেসেজ দাও") aren't part of the target name -
    # strip them before applying the target-extraction patterns below,
    # otherwise the non-greedy ".+?" would swallow "ইন্সটাগ্রামে" into
    # the captured username.
    _INSTAGRAM_MENTION_PREFIX_PATTERN = re.compile(
        r"^(?:ইন্সটাগ্রামে|ইনস্টাগ্রামে|ইন্সটাগ্রাম\s*[-–]?এ|"
        r"ইনস্টাগ্রাম\s*[-–]?এ|instagram\s*[-–]?e|instagram\s+on)\s+",
        flags=re.IGNORECASE,
    )

    @classmethod
    def _strip_instagram_mention_prefix(
        cls,
        command: str,
    ) -> str:

        text = str(command or "").strip()

        return cls._INSTAGRAM_MENTION_PREFIX_PATTERN.sub(
            "",
            text,
            count=1,
        ).strip()

    def _extract_instagram_message_target(
        self,
        command: str,
    ) -> Optional[str]:

        text = self._strip_instagram_mention_prefix(
            command
        )

        for pattern in self.INSTAGRAM_SEND_MESSAGE_PATTERNS:

            match = re.match(
                pattern,
                text,
                flags=re.IGNORECASE,
            )

            if match:
                return match.group(1).strip()

        return None

    def _extract_instagram_message_target_and_text(
        self,
        command: str,
    ) -> Optional[tuple[str, str]]:

        text = self._strip_instagram_mention_prefix(
            command
        )

        for pattern in self.INSTAGRAM_SEND_MESSAGE_WITH_TEXT_PATTERNS:

            match = re.match(
                pattern,
                text,
                flags=re.IGNORECASE,
            )

            if match:
                return (
                    match.group(1).strip(),
                    match.group(2).strip(),
                )

        return None

    def _extract_instagram_profile_target(
        self,
        command: str,
    ) -> Optional[str]:

        text = str(command or "").strip()

        for pattern in self.INSTAGRAM_OPEN_PROFILE_PATTERNS:

            match = re.match(
                pattern,
                text,
                flags=re.IGNORECASE,
            )

            if match:
                return match.group(1).strip()

        return None

    def _extract_instagram_search_query(
        self,
        command: str,
    ) -> Optional[str]:

        text = str(command or "").strip().lower()

        for prefix in self.INSTAGRAM_SEARCH_PREFIXES:

            if text.startswith(prefix.lower()):
                return str(command).strip()[len(prefix):].strip()

        # Word-order variant: query BEFORE the verb ("ইনস্টাগ্রামে আশিক
        # খুঁজো") - see INSTAGRAM_SEARCH_QUERY_FIRST_PATTERNS.
        stripped = str(command or "").strip()

        for pattern in self.INSTAGRAM_SEARCH_QUERY_FIRST_PATTERNS:

            match = re.match(
                pattern,
                stripped,
                flags=re.IGNORECASE,
            )

            if match:

                query = match.group(1).strip()

                if query:
                    return query

        return None

    def _instagram_confirmation_word(
        self,
        command: str,
    ) -> Optional[bool]:
        """
        True for an affirmative confirmation, False for a negative
        one, None if the text isn't a recognized confirmation word at
        all. Only ever consulted by the caller while a pending
        Instagram confirmation state is active.
        """

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return None

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_CONFIRM_YES_COMMANDS
        ):
            return True

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_CONFIRM_NO_COMMANDS
        ):
            return False

        return None

    def _looks_like_share_selection(
        self,
        command: str,
    ) -> bool:
        """Return True only for an explicit numbered share choice.

        This helper is used only while InstagramController is waiting for
        a Share-list number, so numeric speech cannot affect normal routing.
        """
        text = str(command or "").strip().lower()
        if not text:
            return False
        if re.search(r"[0-9]+", text) or re.search(r"[০-৯]+", text):
            return True
        return any(
            word in text
            for word in (
                "one", "two", "three", "four", "five", "six",
                "seven", "eight", "nine", "ten",
                "এক", "দুই", "তিন", "চার", "পাঁচ", "ছয়", "ছয়",
                "সাত", "আট", "নয়", "নয়", "দশ",
            )
        )

    def _instagram_reel_marker_action(
        self,
        cleaned: str,
    ) -> Optional[str]:
        """
        Resolve natural Instagram+Reel phrasing without allowing the
        generic Reels section fallback to steal an action command.

        This is intentionally conservative: it requires an explicit Reel
        marker and then looks for an action intent. It is used only after
        the exact command sets and other specific Instagram extractors have
        already had first refusal.
        """
        text = self._clean_text(cleaned)
        if not text or not any(
            marker in text for marker in self.INSTAGRAM_REELS_MARKERS
        ):
            return None

        # Navigation intents.
        if any(token in text for token in (
            "next", "পরের", "নেক্সট", "পরবর্তী",
        )) and any(token in text for token in (
            "reel", "reels", "রিল", "রিলস",
        )):
            return "reel_next"

        if any(token in text for token in (
            "previous", "prev", "আগের", "পূর্বের", "প্রিভিয়াস",
        )) and any(token in text for token in (
            "reel", "reels", "রিল", "রিলস",
        )):
            return "reel_previous"

        # Play / pause intents.
        if any(token in text for token in (
            "play", "resume", "চালাও", "চালু করো", "প্লে",
        )):
            return "reel_play"

        if any(token in text for token in (
            "pause", "পজ", "থামাও",
        )):
            return "reel_pause"

        # Audio intents. Check unmute first because it contains "mute".
        if any(token in text for token in (
            "unmute", "আনমিউট",
        )):
            return "reel_unmute"

        if any(token in text for token in (
            "mute", "মিউট",
        )):
            return "reel_mute"

        return None

    # ==========================================================
    # ROUTE INSTAGRAM
    # ==========================================================

    def _route_instagram(
        self,
        command: str,
    ) -> Optional[dict[str, Any]]:

        cleaned = self._clean_text(
            command
        )

        if not cleaned:
            return None

        # ------------------------------------------------------
        # 1. Explicit navigation (checked most-specific first, so
        #    "open instagram reels" never matches the plain "open
        #    instagram" set).
        # ------------------------------------------------------

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_OPEN_REELS_COMMANDS
        ):
            return self._instagram_execute("open_reels")

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_OPEN_MESSAGES_COMMANDS
        ):
            return self._instagram_execute("open_messages")

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_OPEN_EXPLORE_COMMANDS
        ):
            return self._instagram_execute("open_explore")

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_OPEN_HOME_COMMANDS
        ):
            return self._instagram_execute("open_home")

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_OPEN_PROFILE_COMMANDS
        ):
            return self._instagram_execute("open_profile")

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_OPEN_COMMANDS
        ):
            return self._instagram_execute("open_instagram")

        # ------------------------------------------------------
        # ------------------------------------------------------
        # 1b. Pending "awaiting text" follow-ups (comment / message)
        #     take priority over the regex-based extractors below -
        #     the previous turn explicitly asked "কী comment করব?" /
        #     "কি মেসেজ পাঠাব?", so THIS turn's free text is the
        #     dictated content, not a new command to reparse. Checked
        #     after exact navigation matches (step 1) so the user can
        #     still explicitly navigate away instead of dictating.
        # ------------------------------------------------------

        if (
            self.instagram is not None
            and self.instagram.pending_action == "comment"
        ):
            return self._instagram_execute(
                "comment",
                text=command,
            )

        if (
            self.instagram is not None
            and self.instagram.pending_action == "message"
        ):
            return self._instagram_execute(
                "send_message",
                text=command,
            )

        # ------------------------------------------------------
        # 1c. DM send confirmation (spec sections 10, 12) - the
        #     message has already been TYPED (not sent); this turn
        #     must be an explicit yes/no before anything is sent.
        # ------------------------------------------------------

        if (
            self.instagram is not None
            and self.instagram.pending_action == "message_confirm"
        ):

            confirmation = self._instagram_confirmation_word(
                command
            )

            if confirmation is True:
                return self._instagram_execute(
                    "confirm_send_message"
                )

            if confirmation is False:
                return self._instagram_execute(
                    "cancel_send_message"
                )

            # Neither yes nor no - don't guess. Fall through so the
            # AI/conversation layer can ask the user to clarify,
            # rather than silently sending or silently cancelling.
            return None

        # ------------------------------------------------------
        # 1d. Reel-share recipient selection / confirmation (spec
        #     sections 13-15) - same "never guess" discipline: a
        #     number list is only consumed while share_select is
        #     the active pending state, and only a real yes/no is
        #     consumed while share_confirm is active.
        # ------------------------------------------------------

        if (
            self.instagram is not None
            and self.instagram.pending_action == "share_select"
        ):

            cancel_word = self._instagram_confirmation_word(
                command
            )

            if cancel_word is False:
                return self._instagram_execute(
                    "cancel_share"
                )

            if self._looks_like_share_selection(
                command
            ):
                return self._instagram_execute(
                    "select_share_recipients",
                    selection=command,
                )

            return None

        if (
            self.instagram is not None
            and self.instagram.pending_action == "share_confirm"
        ):

            confirmation = self._instagram_confirmation_word(
                command
            )

            if confirmation is True:
                return self._instagram_execute(
                    "confirm_share"
                )

            if confirmation is False:
                return self._instagram_execute(
                    "cancel_share"
                )

            return None

        # ------------------------------------------------------
        # 2. Named-profile open ("Rahim-এর প্রোফাইল খোলো").
        # ------------------------------------------------------

        profile_target = self._extract_instagram_profile_target(
            command
        )

        if profile_target:
            return self._instagram_execute(
                "open_profile_from_search",
                username=profile_target,
            )

        # ------------------------------------------------------
        # 3. Instagram search ("Instagram-এ Ashik খুঁজো").
        # ------------------------------------------------------

        search_query = self._extract_instagram_search_query(
            command
        )

        if search_query:
            return self._instagram_execute(
                "search",
                query=search_query,
            )

        # ------------------------------------------------------
        # 4. Direct message with target + text in one utterance
        #    ("Rahim-কে বলো আমি পরে কথা বলব").
        # ------------------------------------------------------

        target_and_text = (
            self._extract_instagram_message_target_and_text(
                command
            )
        )

        if target_and_text:
            username, text = target_and_text
            return self._instagram_execute(
                "send_message",
                username=username,
                text=text,
            )

        # ------------------------------------------------------
        # 5. Direct message target only ("Rahim-কে মেসেজ দাও") -
        #    controller replies asking for the text; the NEXT turn
        #    (handled by _is_instagram_context_command /
        #    "awaiting text" state) supplies it.
        # ------------------------------------------------------

        message_target = self._extract_instagram_message_target(
            command
        )

        if message_target:
            return self._instagram_execute(
                "send_message",
                username=message_target,
            )

        # ------------------------------------------------------
        # 7. Comment with inline text
        #    ("এই Reel-এ দারুণ ভিডিও comment করো").
        # ------------------------------------------------------

        comment_text = self._extract_instagram_comment_with_text(
            command
        )

        if comment_text:
            return self._instagram_execute(
                "comment",
                text=comment_text,
            )

        # ------------------------------------------------------
        # 8. Explicit (keyword-qualified) content actions - safe
        #    to match regardless of active context.
        # ------------------------------------------------------

        explicit_action_map = (
            (self.INSTAGRAM_LIKE_EXPLICIT_COMMANDS, "like"),
            (self.INSTAGRAM_UNLIKE_EXPLICIT_COMMANDS, "unlike"),
            (self.INSTAGRAM_SAVE_EXPLICIT_COMMANDS, "save"),
            (self.INSTAGRAM_UNSAVE_EXPLICIT_COMMANDS, "unsave"),
            (self.INSTAGRAM_SHARE_EXPLICIT_COMMANDS, "share"),
            (self.INSTAGRAM_FOLLOW_EXPLICIT_COMMANDS, "follow"),
            (self.INSTAGRAM_UNFOLLOW_EXPLICIT_COMMANDS, "unfollow"),
        )

        for command_set, action in explicit_action_map:

            if cleaned in self._instagram_clean_set(command_set):
                return self._instagram_execute(action)

        # ------------------------------------------------------
        # 9. Explicit reel controls (require the word "reel"/"রিল",
        #    so they never collide with YouTube's bare play/pause).
        # ------------------------------------------------------

        reel_action_map = (
            (self.INSTAGRAM_REEL_NEXT_COMMANDS, "reel_next"),
            (self.INSTAGRAM_REEL_PREVIOUS_COMMANDS, "reel_previous"),
            (self.INSTAGRAM_REEL_PLAY_COMMANDS, "reel_play"),
            (self.INSTAGRAM_REEL_PAUSE_COMMANDS, "reel_pause"),
            (self.INSTAGRAM_REEL_MUTE_COMMANDS, "reel_mute"),
            (self.INSTAGRAM_REEL_UNMUTE_COMMANDS, "reel_unmute"),
        )

        for command_set, action in reel_action_map:

            if cleaned in self._instagram_clean_set(command_set):
                return self._instagram_execute(action)

        # ------------------------------------------------------
        # 10. Message navigation.
        # ------------------------------------------------------

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_OPEN_FIRST_MESSAGE_COMMANDS
        ):
            return self._instagram_execute("open_first_message")

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_OPEN_NEXT_MESSAGE_COMMANDS
        ):
            return self._instagram_execute("open_next_message")

        if cleaned in self._instagram_clean_set(
            self.INSTAGRAM_OPEN_PREVIOUS_MESSAGE_COMMANDS
        ):
            return self._instagram_execute("open_previous_message")

        # ------------------------------------------------------
        # 11. Context-only bare commands ("লাইক", "সেভ করো", "ফলো
        #     করো", "উপরে/নিচে যাও"...) - ONLY while an Instagram
        #     session is the active context (spec section P: never
        #     act on random content when Instagram isn't active).
        # ------------------------------------------------------

        if self._is_instagram_context_command(command):

            context_action_map = (
                (self.INSTAGRAM_LIKE_CONTEXT_COMMANDS, "like"),
                (self.INSTAGRAM_UNLIKE_CONTEXT_COMMANDS, "unlike"),
                (self.INSTAGRAM_SAVE_CONTEXT_COMMANDS, "save"),
                (self.INSTAGRAM_UNSAVE_CONTEXT_COMMANDS, "unsave"),
                (self.INSTAGRAM_SHARE_CONTEXT_COMMANDS, "share"),
                (self.INSTAGRAM_FOLLOW_CONTEXT_COMMANDS, "follow"),
                (self.INSTAGRAM_UNFOLLOW_CONTEXT_COMMANDS, "unfollow"),
                (self.INSTAGRAM_COMMENT_CONTEXT_COMMANDS, "comment"),
                (self.INSTAGRAM_REEL_NEXT_COMMANDS, "reel_next"),
                (self.INSTAGRAM_REEL_PREVIOUS_COMMANDS, "reel_previous"),
                (self.INSTAGRAM_REEL_PLAY_COMMANDS, "reel_play"),
                (self.INSTAGRAM_REEL_PAUSE_COMMANDS, "reel_pause"),
                (self.INSTAGRAM_PLAY_CONTEXT_COMMANDS, "reel_play"),
                (self.INSTAGRAM_PAUSE_CONTEXT_COMMANDS, "reel_pause"),
                (self.INSTAGRAM_REEL_MUTE_COMMANDS, "reel_mute"),
                (self.INSTAGRAM_REEL_UNMUTE_COMMANDS, "reel_unmute"),
                (self.INSTAGRAM_MUTE_CONTEXT_COMMANDS, "reel_mute"),
                (self.INSTAGRAM_UNMUTE_CONTEXT_COMMANDS, "reel_unmute"),
                (
                    self.INSTAGRAM_SCROLL_DOWN_CONTEXT_COMMANDS,
                    "scroll_down",
                ),
                (
                    self.INSTAGRAM_SCROLL_UP_CONTEXT_COMMANDS,
                    "scroll_up",
                ),
            )

            for command_set, action in context_action_map:

                if cleaned in self._instagram_clean_set(command_set):
                    return self._instagram_execute(action)

        # ------------------------------------------------------
        # 12. Marker-based Instagram navigation fallback.
        #
        # This MUST run only after all specific actions above.
        # Otherwise a command such as "ইন্সটাগ্রাম পরের রিল দেখাও"
        # contains the generic "রিল" marker and would incorrectly
        # become open_reels instead of reel_next.
        # ------------------------------------------------------

        reel_fallback_action = self._instagram_reel_marker_action(
            cleaned
        )

        if reel_fallback_action:
            return self._instagram_execute(
                reel_fallback_action
            )

        named_section_action = (
            self._instagram_named_section_action(
                command
            )
        )

        if named_section_action:
            return self._instagram_execute(
                named_section_action
            )

        return None

    # ==========================================================
    # OPEN PC
    # ==========================================================

    def _try_open_pc(
        self,
        target: str,
    ) -> dict[str, Any]:

        target = str(
            target or ""
        ).strip()

        if not target:

            return {
                "success": False,
                "action": "open",
                "target": "",
                "source": "pc",
                "error_type": "missing_target",
                "handled": True,
            }

        if self._is_url_or_domain(
            target
        ):

            return {
                "success": False,
                "action": "open",
                "target": target,
                "source": "pc",
                "error_type": "target_is_website",
                "handled": True,
            }

        if self.pc is not None:

            try:

                result = self.pc.open_app(
                    target
                )

                normalized = (
                    self._normalize_controller_result(
                        result,
                        action="open",
                        target=target,
                        source="pc",
                    )
                )

                if normalized.get(
                    "success",
                    False,
                ):
                    return normalized

            except Exception as exc:

                self.logger.warning(
                    "PCController open failed: %s",
                    exc,
                )

        executable = self.DIRECT_EXECUTABLES.get(
            self._clean_text(target)
        )

        if executable:

            try:

                process = subprocess.Popen(
                    [executable],
                    shell=False,
                )

                return {
                    "success": True,
                    "action": "open",
                    "target": target,
                    "executable": executable,
                    "pid": process.pid,
                    "source": "pc",
                    "handled": True,
                }

            except Exception as exc:

                self.logger.debug(
                    "Direct executable fallback failed: %s",
                    exc,
                )

        return {
            "success": False,
            "action": "open",
            "target": target,
            "source": "pc",
            "error_type": "pc_application_not_found",
            "handled": True,
        }

    # ==========================================================
    # OPEN WEBSITE
    # ==========================================================

    def _try_open_website(
        self,
        target: str,
    ) -> dict[str, Any]:

        target = str(
            target or ""
        ).strip()

        if not target:

            return {
                "success": False,
                "action": "open_website",
                "target": "",
                "source": "browser",
                "error_type": "missing_target",
                "handled": True,
            }

        if self.browser is None:

            return {
                "success": False,
                "action": "open_website",
                "target": target,
                "source": "browser",
                "error_type": "browser_controller_unavailable",
                "handled": True,
            }

        try:

            if self._is_url_or_domain(
                target
            ):

                url = self._normalize_url(
                    target
                )

                method = getattr(
                    self.browser,
                    "open_url",
                    None,
                )

                if not callable(method):

                    method = getattr(
                        self.browser,
                        "open_website",
                        None,
                    )

                if callable(method):

                    result = method(
                        url
                    )

                else:

                    result = (
                        self.browser.open_website_by_name(
                            url
                        )
                    )

            else:

                result = (
                    self.browser.open_website_by_name(
                        target
                    )
                )

            if not isinstance(
                result,
                dict,
            ):

                result = {
                    "success": bool(result)
                }

            result = dict(
                result
            )

            result["success"] = bool(
                result.get(
                    "success",
                    False,
                )
            )

            result["action"] = "open_website"

            result["target"] = result.get(
                "url",
                result.get(
                    "website",
                    target,
                ),
            )

            result["source"] = "browser"
            result["handled"] = True

            result.pop(
                "message",
                None,
            )

            if result["success"]:
                return result

        except Exception as exc:

            self.logger.warning(
                "Website opening failed: %s",
                exc,
            )

        return {
            "success": False,
            "action": "open_website",
            "target": target,
            "source": "browser",
            "error_type": "website_not_found",
            "handled": True,
        }

    # ==========================================================
    # OPEN TARGET
    # ==========================================================
    def _open_target(
        self,
        target: str,
    ) -> dict[str, Any]:

        original = str(
            target or ""
        ).strip()

        if not original:

            return {
                "success": False,
                "action": "open",
                "target": "",
                "source": "system",
                "error_type": "missing_target",
                "handled": True,
            }

        if self._is_url_or_domain(
            original
        ):

            canonical = self._normalize_url(
                original
            )

            result = self._try_open_website(
                canonical
            )

            result["original_target"] = original
            result["canonical_target"] = canonical

            return result

        website_alias = self._website_alias(
            original
        )

        if website_alias:

            result = self._try_open_website(
                website_alias
            )

            result["original_target"] = original
            result["canonical_target"] = website_alias

            return result

        canonical = self._canonical_target(
            original
        )

        canonical = str(
            canonical or original
        ).strip()

        if self._is_url_or_domain(
            canonical
        ):

            url = self._normalize_url(
                canonical
            )

            result = self._try_open_website(
                url
            )

            result["original_target"] = original
            result["canonical_target"] = url

            return result

        website_alias = self._website_alias(
            canonical
        )

        if website_alias:

            result = self._try_open_website(
                website_alias
            )

            result["original_target"] = original
            result["canonical_target"] = website_alias

            return result

        pc_result = self._try_open_pc(
            canonical
        )

        if pc_result.get(
            "success",
            False,
        ):

            pc_result["original_target"] = original
            pc_result["canonical_target"] = canonical

            return pc_result

        # ------------------------------------------------------
        # Unknown name: try real website finder (BrowserController
        # -> WebsiteFinder / Tavily, then Google search fallback).
        # Do NOT invent domains here. PC already failed above.
        # ------------------------------------------------------

        website_result = self._try_open_website(
            original
        )

        if website_result.get(
            "success",
            False,
        ):
            website_result["original_target"] = original
            website_result["canonical_target"] = canonical
            return website_result

        # Prefer the more specific website failure when available.
        if isinstance(website_result, dict) and website_result.get("error_type"):
            website_result["original_target"] = original
            website_result["canonical_target"] = canonical
            website_result["handled"] = True
            return website_result

        return {
            "success": False,
            "action": "open",
            "target": original,
            "canonical_target": canonical,
            "source": "pc+website",
            "error_type": "target_not_found",
            "handled": True,
        }
    # ==========================================================
    # CLOSE
    # ==========================================================

    def _close_target(
        self,
        target: str,
    ) -> dict[str, Any]:

        original = str(
            target or ""
        ).strip()

        if not original:

            return {
                "success": False,
                "action": "close",
                "target": "",
                "source": "pc",
                "error_type": "missing_target",
                "handled": True,
            }

        canonical = self._canonical_target(
            original
        )

        process_key = self._clean_text(
            original
        )

        process = self.PROCESS_ALIASES.get(
            process_key
        )

        if not process:

            canonical_key = self._clean_text(
                canonical
            )

            process = self.PROCESS_ALIASES.get(
                canonical_key,
                canonical,
            )

        if self.pc is None:

            return {
                "success": False,
                "action": "close",
                "target": canonical,
                "source": "pc",
                "error_type": "pc_controller_unavailable",
                "handled": True,
            }

        try:

            result = self.pc.close_app(
                process
            )

            normalized = self._normalize_controller_result(
                result,
                action="close",
                target=canonical,
                source="pc",
            )

            # --------------------------------------------------
            # requirement #15: if JARVIS itself just closed Chrome
            # (or the target was explicitly "youtube"), invalidate
            # the YouTubeController's session immediately rather
            # than waiting for the next YouTube command's liveness
            # poll to discover it. Never blocks/fails the close
            # action itself if this raises for any reason.
            # --------------------------------------------------

            if normalized.get("success", False) and self.youtube is not None:

                is_chrome = str(process or "").strip().lower() == "chrome.exe"

                if is_chrome or self._is_youtube_name(original):

                    try:
                        self.youtube.invalidate_session()
                    except Exception:
                        pass

            return normalized

        except Exception as exc:

            return {
                "success": False,
                "action": "close",
                "target": canonical,
                "source": "pc",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # MINIMIZE
    # ==========================================================

    def _minimize_target(
        self,
        target: str,
    ) -> dict[str, Any]:

        original = str(
            target or ""
        ).strip()

        if not original:

            return {
                "success": False,
                "action": "minimize",
                "target": "",
                "source": "pc",
                "error_type": "missing_target",
                "handled": True,
            }

        canonical = self._canonical_target(
            original
        )

        process_key = self._clean_text(
            original
        )

        process = self.PROCESS_ALIASES.get(
            process_key
        )

        if not process:

            canonical_key = self._clean_text(
                canonical
            )

            process = self.PROCESS_ALIASES.get(
                canonical_key,
                canonical,
            )

        if self.pc is None:

            return {
                "success": False,
                "action": "minimize",
                "target": canonical,
                "source": "pc",
                "error_type": "pc_controller_unavailable",
                "handled": True,
            }

        try:

            result = self.pc.minimize_app(
                process
            )

            return self._normalize_controller_result(
                result,
                action="minimize",
                target=canonical,
                source="pc",
            )

        except Exception as exc:

            return {
                "success": False,
                "action": "minimize",
                "target": canonical,
                "source": "pc",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # SYSTEM DETECTION
    # ==========================================================

    def _detect_system_command(
        self,
        cleaned: str,
    ) -> Optional[str]:

        shutdown = {
            self._clean_text(item)
            for item in self.SHUTDOWN_COMMANDS
        }

        restart = {
            self._clean_text(item)
            for item in self.RESTART_COMMANDS
        }

        sleep = {
            self._clean_text(item)
            for item in self.SLEEP_COMMANDS
        }

        lock_pc = {
            self._clean_text(item)
            for item in self.LOCK_PC_COMMANDS
        }

        sign_out = {
            self._clean_text(item)
            for item in self.SIGN_OUT_COMMANDS
        }

        if cleaned in shutdown:
            return "shutdown"

        if cleaned in restart:
            return "restart"

        if cleaned in sleep:
            return "sleep"

        if cleaned in lock_pc:
            return "lock_pc"

        if cleaned in sign_out:
            return "sign_out"

        return None

    # ==========================================================
    # WINDOWS LOCK FALLBACK
    # ==========================================================
    #
    # Used ONLY for the "lock_pc" system action (the WINDOWS PC
    # lock triggered by "lock pc" / "pc lock" / "lock computer" /
    # "computer lock" / "পিসি লক" / "কম্পিউটার লক"), and ONLY when
    # PCController either has no usable lock_pc() implementation
    # or that implementation fails/raises.
    #
    # This is NEVER used for the JARVIS-internal lock ("lock" /
    # "lock jarvis" / "jarvis lock" / "লক" / "জার্ভিস লক" / "লক
    # জার্ভিস") - that always goes through _lock() /
    # state_manager.lock() and never calls this method or touches
    # PCController at all.
    #
    # This calls the same OS-level workstation-lock mechanism
    # Windows itself uses for Win+L (rundll32.exe user32.dll,
    # LockWorkStation) - a standard, safe, non-destructive system
    # command, not a custom/invented one. It only ever reports
    # success if the call itself actually succeeded.
    # ==========================================================

    def _windows_lock_workstation_fallback(
        self,
    ) -> dict[str, Any]:

        try:

            subprocess.run(
                [
                    "rundll32.exe",
                    "user32.dll,LockWorkStation",
                ],
                check=True,
                shell=False,
            )

            return {
                "success": True,
                "action": "lock_pc",
                "target": "pc",
                "source": "pc",
                "method": "rundll32_fallback",
                "handled": True,
            }

        except Exception as exc:

            self.logger.exception(
                "Windows lock-workstation fallback failed: %s",
                exc,
            )

            return {
                "success": False,
                "action": "lock_pc",
                "target": "pc",
                "source": "pc",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # SYSTEM CONTROL
    # ==========================================================

    def _system_control(
        self,
        action: str,
    ) -> dict[str, Any]:

        method_name = (
            self.SYSTEM_ACTION_TO_METHOD.get(
                action
            )
        )

        if not method_name:

            return {
                "success": False,
                "action": action,
                "source": "pc",
                "error_type": "unknown_system_action",
                "handled": True,
            }

        # ------------------------------------------------------
        # Windows PC lock ("lock_pc") gets its own path.
        #
        # Try PCController.lock_pc() first (if present, and only
        # if it actually reports success). Fall back to the direct
        # Windows lock-workstation call if PCController is
        # unavailable, has no usable method, raises, or itself
        # reports failure.
        #
        # This never claims success unless one of the two
        # mechanisms actually reported success - previously,
        # "lock pc" could silently do nothing while JARVIS still
        # said the computer was locked. That can't happen now: if
        # both paths fail, a proper failure result is returned.
        # ------------------------------------------------------

        if action == "lock_pc":

            if self.pc is not None:

                method = getattr(
                    self.pc,
                    method_name,
                    None,
                )

                if callable(method):

                    try:

                        result = method()

                        normalized = (
                            self._normalize_controller_result(
                                result,
                                action=action,
                                target="pc",
                                source="pc",
                            )
                        )

                        if normalized.get(
                            "success",
                            False,
                        ):
                            return normalized

                        self.logger.warning(
                            "PCController.lock_pc() reported "
                            "failure, falling back to the "
                            "Windows lock-workstation call."
                        )

                    except Exception as exc:

                        self.logger.warning(
                            "PCController.lock_pc() raised, "
                            "falling back to the Windows "
                            "lock-workstation call: %s",
                            exc,
                        )

            return self._windows_lock_workstation_fallback()

        if self.pc is None:

            return {
                "success": False,
                "action": action,
                "source": "pc",
                "error_type": "pc_controller_unavailable",
                "handled": True,
            }

        method = getattr(
            self.pc,
            method_name,
            None,
        )

        if not callable(method):

            return {
                "success": False,
                "action": action,
                "source": "pc",
                "error_type": "pc_method_unavailable",
                "handled": True,
            }

        try:

            result = method()

            return self._normalize_controller_result(
                result,
                action=action,
                target="pc",
                source="pc",
            )

        except Exception as exc:

            return {
                "success": False,
                "action": action,
                "target": "pc",
                "source": "pc",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # SEARCH DETECTION
    # ==========================================================

    def _has_search_command(
        self,
        command: str,
    ) -> bool:

        text = str(
            command or ""
        ).strip().lower()

        if not text:
            return False

        for prefix in self.SEARCH_PREFIXES:

            if text.startswith(prefix):
                return True

            # Bare trigger with no query after it (e.g. just
            # "সার্চ" / "search"). Still deterministic — treated as
            # a search command with a missing query below, never
            # sent to the AI layer.
            if text == prefix.strip():
                return True

        for pattern in self.SEARCH_QUERY_FIRST_PATTERNS:

            if re.match(pattern, text, flags=re.IGNORECASE):
                return True

        return False

    # ==========================================================
    # SEARCH QUERY
    # ==========================================================

    def extract_search_query(
        self,
        command: str,
    ) -> str:

        text = str(
            command or ""
        ).strip()

        text = re.sub(
            r"\s+",
            " ",
            text,
        ).strip()

        lower = text.lower()

        for prefix in sorted(
            self.SEARCH_PREFIXES,
            key=len,
            reverse=True,
        ):

            if lower.startswith(prefix):

                return text[
                    len(prefix):
                ].strip()

        for pattern in self.SEARCH_QUERY_FIRST_PATTERNS:

            match = re.match(
                pattern,
                text,
                flags=re.IGNORECASE,
            )

            if match:

                query = match.group(1).strip()

                if query:
                    return query

        return ""

    # ==========================================================
    # WEB SEARCH
    # ==========================================================

    def _search_web(
        self,
        query: str,
    ) -> dict[str, Any]:

        query = str(
            query or ""
        ).strip()

        if not query:

            return {
                "success": False,
                "action": "search",
                "target": "",
                "source": "browser",
                "error_type": "missing_query",
                "handled": True,
            }

        if self.browser is None:

            return {
                "success": False,
                "action": "search",
                "target": query,
                "source": "browser",
                "error_type": "browser_controller_unavailable",
                "handled": True,
            }

        method = None

        for name in (
            "search_google",
            "google_search",
            "web_search",
            "search",
        ):

            candidate = getattr(
                self.browser,
                name,
                None,
            )

            if callable(candidate):

                method = candidate
                break

        if method is None:

            return {
                "success": False,
                "action": "search",
                "target": query,
                "source": "browser",
                "error_type": "browser_search_unavailable",
                "handled": True,
            }

        try:

            result = method(
                query
            )

            return self._normalize_controller_result(
                result,
                action="search",
                target=query,
                source="browser",
            )

        except Exception as exc:

            return {
                "success": False,
                "action": "search",
                "target": query,
                "source": "browser",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # DASHBOARD
    # ==========================================================

    @classmethod
    def _is_dashboard_command(
        cls,
        command: str,
    ) -> bool:

        cleaned = cls._clean_text(
            command
        )

        if not cleaned:
            return False

        commands = {
            cls._clean_text(item)
            for item in cls.DASHBOARD_COMMANDS
        }

        targets = {
            cls._clean_text(item)
            for item in cls.DASHBOARD_TARGETS
        }

        return (
            cleaned in commands
            or cleaned in targets
        )

    def _open_dashboard(
        self,
    ) -> dict[str, Any]:

        dashboard = getattr(
            self.state_manager,
            "dashboard_controller",
            None,
        )

        if dashboard is None:

            return {
                "success": False,
                "action": "open_dashboard",
                "source": "dashboard",
                "error_type": "dashboard_unavailable",
                "handled": True,
            }

        try:

            result = dashboard.open_dashboard()

            if not isinstance(
                result,
                dict,
            ):

                result = {
                    "success": bool(result)
                }

            result = dict(
                result
            )

            result["success"] = bool(
                result.get(
                    "success",
                    False,
                )
            )

            result["action"] = "open_dashboard"
            result["source"] = "dashboard"
            result["handled"] = True

            result.pop(
                "message",
                None,
            )

            return result

        except Exception as exc:

            return {
                "success": False,
                "action": "open_dashboard",
                "source": "dashboard",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # STATUS
    # ==========================================================

    def _status(
        self,
    ) -> dict[str, Any]:

        if self.state_manager is None:

            return {
                "success": True,
                "action": "status",
                "source": "system",
                "youtube_context": self.youtube_context,
                "handled": True,
            }

        try:

            status = (
                self.state_manager.get_status()
            )

            return {
                "success": True,
                "action": "status",
                "status": status,
                "youtube_context": self.youtube_context,
                "source": "system",
                "handled": True,
            }

        except Exception as exc:

            return {
                "success": False,
                "action": "status",
                "source": "system",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # HELP
    # ==========================================================

    def _help(
        self,
    ) -> dict[str, Any]:

        return {
            "success": True,
            "action": "help",
            "commands": [
                "open application",
                "open website",
                "open domain",
                "close application",
                "minimize application",
                "shutdown pc",
                "restart pc",
                "sleep pc",
                "lock pc",
                "sign out",
                "search google",
                "open dashboard",

                "open youtube",
                "search youtube",
                "search while youtube is active",
                "play first video",
                "play",
                "pause",
                "resume",
                "next",
                "previous",
                "youtube volume up",
                "youtube volume down",
                "youtube mute",
                "youtube fullscreen",
                "youtube exit fullscreen",

                "status",
                "help",
                "lock jarvis",
                "natural conversation",
            ],
            "source": "system",
            "handled": True,
        }

    # ==========================================================
    # LOCK JARVIS
    # ==========================================================

    def _lock(
        self,
    ) -> dict[str, Any]:

        if not self._is_authenticated():

            return self._locked_result(
                "lock"
            )

        manager = self.state_manager

        if manager is not None:

            try:

                method = getattr(
                    manager,
                    "lock",
                    None,
                )

                if not callable(method):

                    return {
                        "success": False,
                        "action": "lock",
                        "source": "security",
                        "error_type": "lock_method_unavailable",
                        "handled": True,
                    }

                method()

            except Exception as exc:

                return {
                    "success": False,
                    "action": "lock",
                    "source": "security",
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                    "handled": True,
                }

        # Leaving YouTube context is not required,
        # but clearing it makes security state clean.
        self.youtube_context = False
        self.instagram_context = False

        return {
            "success": True,
            "action": "lock",
            "locked": True,
            "source": "security",
            "handled": True,
        }

    # ==========================================================
    # CONVERSATION
    # ==========================================================

    def _conversation(
        self,
        command: str,
    ) -> dict[str, Any]:

        return {
            "success": True,
            "action": "conversation",
            "query": command,
            "source": "ai",
            "handled": False,
        }

    @staticmethod
    def _looks_like_question(command: str) -> bool:
        """
        True when the utterance is clearly informational chat, not a
        PC/browser action. Prevents AI semantic rewrite from turning
        questions into invented open/lock/search commands.
        """
        text = str(command or "").strip()
        if not text:
            return False

        lower = text.lower()

        # Explicit action verbs → never treat as pure question
        action_hints = (
            "open ", "close ", "lock ", "unlock ", "play ", "pause ",
            "search ", "google ", "shutdown", "restart", "sleep ",
            "minimize", "volume", "mute", "unmute", "scroll ",
            "click ", "type ", "খোলো", "খুলো", "বন্ধ", "চালু",
            "বাজাও", "পজ", "সার্চ", "গুগল", "লক", "আনলক",
            "বন্ধ করো", "বন্ধ কর", "খুলে দাও", "খুলে দাও",
        )
        if any(h in lower for h in action_hints):
            return False

        question_marks = ("?", "؟", "？")
        if any(m in text for m in question_marks):
            return True

        bn_q = (
            "কী", "কি", "কেন", "কখন", "কোথায়", "কোথায়", "কীভাবে",
            "কিভাবে", "কত", "কার", "কাদের", "কোন", "রাজধানী",
            "মানে কী", "মানে কি", "বলো তো", "জানতে চাই",
        )
        en_q = (
            "what ", "what's ", "whats ", "why ", "when ", "where ",
            "who ", "whom ", "how ", "which ", "is there ",
            "are there ", "can you tell", "do you know",
            "explain ", "define ", "meaning of",
        )
        if any(t in text for t in bn_q):
            return True
        if any(t in lower for t in en_q):
            return True

        return False

    def _ai_normalize_command(
        self,
        command: str,
    ) -> Optional[str]:
        """
        Use AIEngine.normalize_user_command to map free-form
        speech to a canonical router command. Safe: returns
        None on any failure so routing falls through to chat.
        """

        ai = self.ai_engine

        if ai is None:
            return None

        method = getattr(
            ai,
            "normalize_user_command",
            None,
        )

        if not callable(method):
            return None

        try:

            result = method(command)

        except Exception as exc:

            self.logger.warning(
                "AI command normalize failed: %s",
                exc,
            )

            return None

        if not result:
            return None

        text = str(result).strip()

        if not text:
            return None

        return text

    # ==========================================================

    # ==========================================================
    # SPOTIFY
    # ==========================================================

    SPOTIFY_NAME_TOKENS = {
        "spotify",
        "spotfy",
        "spotify",
        "স্পটিফাই",
        "স্পটি ফাই",
        "স্পটিফাইতে",
        "স্পটিফাই এ",
        "স্পটিফাইয়ে",
    }

    SPOTIFY_PLAY_PATTERNS = (
        # English
        r"^open\s+spotify\s+(?:and\s+)?play\s+(.+)$",
        r"^spotify\s+(?:and\s+)?play\s+(.+)$",
        r"^play\s+(.+?)\s+on\s+spotify$",
        r"^play\s+(.+?)\s+in\s+spotify$",
        r"^play\s+(.+?)\s+from\s+spotify$",
        r"^spotify\s+play\s+(.+)$",
        r"^search\s+(.+?)\s+on\s+spotify$",
        r"^spotify\s+search\s+(.+)$",
        # Bangla / Banglish
        r"^স্পটিফাই(?:তে|য়ে| এ)?\s+(.+?)\s+(?:বাজাও|প্লে|চালু|খেলো)$",
        r"^স্পটিফাই(?:তে|য়ে| এ)?\s+(?:বাজাও|প্লে|চালু)\s+(.+)$",
        r"^(.+?)\s+স্পটিফাই(?:তে|য়ে| এ)?\s+(?:বাজাও|প্লে|চালু)$",
        r"^open\s+spotify\s+(.+?)\s+(?:বাজাও|প্লে|play)$",
        r"^spotify\s+(?:এ|তে|য়ে)?\s*(.+?)\s+(?:বাজাও|প্লে|play)$",
        r"^spotify\s+e\s+(.+?)\s+(?:bajao|play)$",
        r"^spotify\s+te\s+(.+?)\s+(?:bajao|play)$",
        r"^(.+?)\s+(?:bajao|play)\s+(?:on\s+)?spotify$",
    )

    SPOTIFY_OPEN_ONLY = {
        "spotify",
        "open spotify",
        "spotify open",
        "স্পটিফাই",
        "স্পটিফাই খোলো",
        "স্পটিফাই ওপেন",
        "ওপেন স্পটিফাই",
        "open স্পটিফাই",
    }

    def _is_spotify_name(self, text: str) -> bool:
        cleaned = self._clean_text(text)
        if not cleaned:
            return False
        if cleaned in self.SPOTIFY_OPEN_ONLY:
            return True
        tokens = set(cleaned.split())
        return bool(tokens & self.SPOTIFY_NAME_TOKENS)

    def _extract_spotify_play_query(self, command: str) -> str:
        text = self._clean_text(command)
        if not text:
            return ""
        for pattern in self.SPOTIFY_PLAY_PATTERNS:
            match = re.match(pattern, text, flags=re.IGNORECASE)
            if match:
                query = match.group(1).strip()
                # strip trailing noise words
                query = re.sub(
                    r"\b(song|songs|track|music|গান|মিউজিক|ট্র্যাক)\b$",
                    "",
                    query,
                    flags=re.IGNORECASE,
                ).strip()
                if query:
                    return query
        return ""

    def _spotify_execute(self, action: str, query: str = "") -> dict[str, Any]:
        if self.spotify is None:
            return {
                "success": False,
                "action": action,
                "source": "spotify",
                "handled": True,
                "error": "Spotify controller available নয়।",
            }

        try:
            if action == "open":
                return self.spotify.open()
            if action == "search":
                return self.spotify.search(query)
            if action == "play_query":
                return self.spotify.play_query(query)
            if action == "play":
                return self.spotify.play()
            if action == "pause":
                return self.spotify.pause()
            if action == "next":
                return self.spotify.next_track()
            if action == "previous":
                return self.spotify.previous_track()
            if action == "stop":
                return self.spotify.stop()
            if action == "status":
                return self.spotify.get_status()
        except Exception as exc:
            self.logger.exception("Spotify execute failed: %s", exc)
            return {
                "success": False,
                "action": action,
                "source": "spotify",
                "handled": True,
                "error": str(exc),
            }

        return {
            "success": False,
            "action": action,
            "source": "spotify",
            "handled": True,
            "error": f"Unknown Spotify action: {action}",
        }

    def _route_spotify(self, command: str) -> Optional[dict[str, Any]]:
        """
        Handle explicit Spotify commands and active Spotify context.
        Returns None if this is not a Spotify command.
        """
        cleaned = self._clean_text(command)
        if not cleaned:
            return None

        # Explicit play / search query
        play_query = self._extract_spotify_play_query(command)
        if play_query:
            result = self._spotify_execute("play_query", play_query)
            if result.get("success"):
                self.spotify_context = True
                self.youtube_context = False
            return result

        # Open only
        if cleaned in self.SPOTIFY_OPEN_ONLY or (
            self._is_spotify_name(cleaned)
            and cleaned.startswith("open ")
        ):
            result = self._spotify_execute("open")
            if result.get("success"):
                self.spotify_context = True
                self.youtube_context = False
            return result

        # Context-only controls when Spotify is active
        if self.spotify_context:
            if cleaned in {
                "play", "resume", "continue", "প্লে", "চালু", "বাজাও",
            }:
                return self._spotify_execute("play")
            if cleaned in {
                "pause", "stop", "পজ", "থামো", "বন্ধ", "স্টপ",
            }:
                return self._spotify_execute("pause")
            if cleaned in {
                "next", "next song", "next track", "নেক্সট", "পরেরটা", "পরের গান",
            }:
                return self._spotify_execute("next")
            if cleaned in {
                "previous", "prev", "previous song", "প্রিভিয়াস", "আগেরটা", "আগের গান",
            }:
                return self._spotify_execute("previous")

        return None

    # ==========================================================
    # MAIN ROUTER
    # ==========================================================


    def route(
        self,
        command: str,
    ) -> dict[str, Any]:

        original = str(
            command or ""
        ).strip()

        if not original:

            return {
                "success": False,
                "action": "empty_command",
                "source": "system",
                "handled": True,
            }

        self.logger.info(
            "Routing command: %s",
            original,
        )

        cleaned = self._clean_text(
            original
        )

        # ======================================================
        # 1. LOCK JARVIS
        # ======================================================

        lock_commands = {
            self._clean_text(item)
            for item in self.LOCK_COMMANDS
        }

        if cleaned in lock_commands:

            return self._lock()

        # ======================================================
        # 1a0. ANDROID PHONE (ADB)
        # ======================================================
        # Voice: "ফোন ব্যাটারি", "ফোনে ইউটিউব খোল", "phone screenshot"

        if self.phone is not None:
            try:
                phone_result = self.phone.handle_command(original)
            except Exception as phone_exc:
                self.logger.warning(
                    "Phone command failed: %s",
                    type(phone_exc).__name__,
                )
                phone_result = None
            if isinstance(phone_result, dict) and phone_result.get("handled"):
                return phone_result

        # ======================================================
        # 1a. EXPLICIT DESKTOP MOUSE / KEYBOARD
        # ======================================================
        # Only phrases like "click 100 200", "type hello", "press enter".
        # Does not intercept free chat.

        if execute_desktop_command is not None and self.desktop is not None:

            desktop_result = execute_desktop_command(
                self.desktop,
                cleaned,
            )

            if desktop_result is not None:

                return desktop_result

        # ======================================================
        # 1b. PENDING INSTAGRAM STATE (priority override)
        # ======================================================
        #
        # While InstagramController is mid-flow waiting for dictated
        # text or a yes/no confirmation (comment / DM message / DM
        # send-confirmation / share-recipient-selection / share-send-
        # confirmation), that free text must never be intercepted by
        # an earlier generic step - most importantly GREETING (step
        # 4 below), which would otherwise swallow a dictated message
        # like "HELLO" as a hello-greeting instead of DM content, or
        # a bare "yes"/"না" as smalltalk instead of a confirmation.
        # Only LOCK (above) is allowed to pre-empt this.

        if (
            self.instagram is not None
            and getattr(self.instagram, "pending_action", None)
        ):

            pending_result = self._route_instagram(
                original
            )

            if pending_result is not None:

                return pending_result

        # ======================================================
        # 2. HELP
        # ======================================================

        help_commands = {
            self._clean_text(item)
            for item in self.HELP_COMMANDS
        }

        if cleaned in help_commands:

            return self._help()

        # ======================================================
        # 3. STATUS
        # ======================================================

        status_commands = {
            self._clean_text(item)
            for item in self.STATUS_COMMANDS
        }

        if cleaned in status_commands:

            return self._status()

        # ======================================================
        # 4. GREETING
        # ======================================================

        greeting_commands = {
            self._clean_text(item)
            for item in self.GREETING_COMMANDS
        }

        if cleaned in greeting_commands:

            return {
                "success": True,
                "action": "greeting",
                "source": "system",
                "handled": True,
            }

        # Fuzzy small-talk (STT variants like "কি করছো")
        _st_fuzzy = (
            "কেমন আছ",
            "কেমন আছো",
            "কেমন আছেন",
            "কি অবস্থা",
            "কী অবস্থা",
            "কি করো",
            "কী করো",
            "কি করছ",
            "কী করছ",
            "কি করছো",
            "কী করছো",
            "how are you",
            "what are you doing",
            "what's up",
            "whats up",
        )
        if any(p in cleaned for p in _st_fuzzy) and len(cleaned) <= 40:
            return {
                "success": True,
                "action": "greeting",
                "source": "system",
                "handled": True,
            }

        # ======================================================
        # 4b. LOCAL TIME / DATE / DAY (never web-search)
        # ======================================================
        # "এখন কয়টা বাজে", "আজকে কয় তারিখ", "আজকে কি বার"
        # must be answered from the system clock — not Tavily/Google.
        local_clock = self._detect_local_clock_query(cleaned) or self._detect_local_clock_query(original)
        if local_clock:
            return {
                "success": True,
                "action": local_clock,
                "source": "system",
                "handled": True,
            }

        # ======================================================
        # 5. SECURITY
        # ======================================================

        security_result = (
            self._require_authentication(
                original
            )
        )

        if security_result is not None:

            return security_result

        # ======================================================
        # 5b. VISION SCREEN ACTIONS
        # ======================================================
        # "click on search", "screen do open the first video".
        # Coordinate clicks already returned above.
        #
        # NEVER run vision for plain open/go-to website/app commands —
        # those belong to the deterministic open path below. Vision was
        # previously matching "open facebook" as a complex desktop task,
        # causing long lag and failed opens for text/dashboard commands.

        _skip_vision_for_open = self._has_open_command(original)

        if self.vision is not None and not _skip_vision_for_open:

            try:

                vision_result = self.vision.act(cleaned)

            except Exception as exc:

                self.logger.exception(
                    "Vision agent failed: %s",
                    exc,
                )

                vision_result = None

            if vision_result is not None:

                return vision_result

        # ======================================================
        # 6. SYSTEM POWER
        # ======================================================

        system_action = (
            self._detect_system_command(
                cleaned
            )
        )

        if system_action:

            return self._system_control(
                system_action
            )

        # ======================================================
        # 6b. SPOTIFY (explicit play / open / search)
        # ======================================================
        #
        # Compound commands such as:
        #   "open Spotify play lofi song"
        #   "play lofi on Spotify"
        #   "স্পটিফাইতে লোফাই বাজাও"
        # must run before generic open/YouTube so Spotify wins.

        spotify_result = self._route_spotify(original)

        if spotify_result is not None:

            return spotify_result

        # ======================================================
        # 7. DASHBOARD
        # ======================================================

        if self._is_dashboard_command(
            original
        ):

            return self._open_dashboard()

        # ======================================================
        # 8. EXPLICIT INSTAGRAM
        # ======================================================
        #
        # Checked BEFORE explicit YouTube (routing precedence, per
        # the Instagram/search-routing fix): Instagram and YouTube
        # keyword sets are disjoint ("ইন্সটাগ্রাম..." vs "ইউটিউব..."),
        # so this ordering cannot steal a real YouTube command - it
        # only guarantees an Instagram-named command (e.g. explicit
        # Instagram search) is never accidentally absorbed by a
        # looser YouTube pattern first. Runs before "EXPLICIT OPEN"
        # so multi-word Instagram commands ("Instagram Reels খোলো",
        # "Rahim-কে মেসেজ দাও") are matched by the deterministic
        # Instagram router rather than falling into generic open/
        # search handling.

        instagram_result = self._route_instagram(
            original
        )

        if instagram_result is not None:

            return instagram_result

        # ======================================================
        # 8b. EXPLICIT YOUTUBE
        # ======================================================

        youtube_result = self._route_youtube(
            original
        )

        if youtube_result is not None:

            return youtube_result

        # ======================================================
        # 9. EXPLICIT OPEN
        # ======================================================

        if self._has_open_command(
            original
        ):

            target = self.extract_open_target(
                original
            )

            if not target:

                return {
                    "success": False,
                    "action": "open",
                    "target": "",
                    "source": "system",
                    "error_type": "missing_target",
                    "handled": True,
                }

            # --------------------------------------------------
            # YouTube explicit open
            # --------------------------------------------------

            if self._is_youtube_name(
                target
            ):

                result = self._youtube_execute(
                    "open"
                )

                if result.get(
                    "success",
                    False,
                ):

                    self.youtube_context = True

                return result

            # --------------------------------------------------
            # Instagram explicit open
            # --------------------------------------------------

            if self._is_instagram_name(
                target
            ):

                result = self._instagram_execute(
                    "open_instagram"
                )

                if result.get(
                    "success",
                    False,
                ):

                    self.instagram_context = True

                return result

            # --------------------------------------------------
            # Spotify explicit open
            # --------------------------------------------------

            if self._is_spotify_name(
                target
            ):

                result = self._spotify_execute(
                    "open"
                )

                if result.get(
                    "success",
                    False,
                ):

                    self.spotify_context = True
                    self.youtube_context = False

                return result

            # --------------------------------------------------
            # Question
            # --------------------------------------------------

            if self._looks_like_question(
                target
            ):

                return self._conversation(
                    original
                )

            # --------------------------------------------------
            # Other PC / websites
            # --------------------------------------------------

            return self._open_target(
                target
            )

        # ======================================================
        # 10. CLOSE
        # ======================================================

        close_target = self.extract_close_target(
            original
        )

        if close_target:

            # If explicitly closing YouTube,
            # clear YouTube context.
            if self._is_youtube_name(
                close_target
            ):

                self.youtube_context = False

            # If explicitly closing Instagram,
            # clear Instagram context.
            if self._is_instagram_name(
                close_target
            ):

                self.instagram_context = False

            if self._is_spotify_name(
                close_target
            ):

                self.spotify_context = False

            return self._close_target(
                close_target
            )

        # ======================================================
        # 11. MINIMIZE
        # ======================================================

        minimize_target = (
            self.extract_minimize_target(
                original
            )
        )

        if minimize_target:

            return self._minimize_target(
                minimize_target
            )

        # ======================================================
        # 12. ACTIVE YOUTUBE CONTEXT
        # ======================================================
        #
        # This block is deliberately AFTER explicit PC/system
        # commands.
        #
        # Therefore:
        #
        #   YouTube active
        #   -> "open notepad"
        #   -> Notepad
        #
        # NOT:
        #
        #   -> YouTube
        #
        # ------------------------------------------------------

        if self.youtube_context:

            context_result = (
                self._route_youtube(
                    original
                )
            )

            if context_result is not None:

                return context_result

        # ======================================================
        # 12b. ACTIVE INSTAGRAM CONTEXT
        # ======================================================
        #
        # Mirrors step 12. Same "explicit PC/system commands win
        # first" ordering, and same context-only bare-command safety
        # rule (spec section P): bare "লাইক"/"save"/"follow" only
        # resolve here, never outside an active Instagram context.
        # ------------------------------------------------------

        if self.instagram_context:

            instagram_context_result = (
                self._route_instagram(
                    original
                )
            )

            if instagram_context_result is not None:

                return instagram_context_result

        # ======================================================
        # 12c. ACTIVE SPOTIFY CONTEXT
        # ======================================================

        if self.spotify_context:

            spotify_context_result = (
                self._route_spotify(
                    original
                )
            )

            if spotify_context_result is not None:

                return spotify_context_result

        # ======================================================
        # 13. STANDALONE LOCAL APPLICATION
        # ======================================================

        standalone_alias = (
            self._deterministic_target_alias(
                original
            )
        )

        if standalone_alias:

            website = self._website_alias(
                original
            )

            if website:

                if self._is_youtube_name(
                    original
                ):

                    result = self._youtube_execute(
                        "open"
                    )

                    if result.get(
                        "success",
                        False,
                    ):

                        self.youtube_context = True

                    return result

                if self._is_instagram_name(
                    original
                ):

                    result = self._instagram_execute(
                        "open_instagram"
                    )

                    if result.get(
                        "success",
                        False,
                    ):

                        self.instagram_context = True

                    return result

                return self._try_open_website(
                    website
                )

            return self._try_open_pc(
                standalone_alias
            )

        # ======================================================
        # 14. DIRECT EXECUTABLE
        # ======================================================

        executable = self.DIRECT_EXECUTABLES.get(
            cleaned
        )

        if executable:

            return self._try_open_pc(
                cleaned
            )

        # ======================================================
        # 15. DIRECT DOMAIN
        # ======================================================

        if self._is_url_or_domain(
            original
        ):

            return self._try_open_website(
                self._normalize_url(
                    original
                )
            )

        # ======================================================
        # 16. GENERIC WEB SEARCH
        # ======================================================

        if self._has_search_command(
            original
        ):

            query = self.extract_search_query(
                original
            )

            if query:

                return self._search_web(
                    query
                )

        # ======================================================
        # 16b. AI SEMANTIC UNDERSTANDING
        # ======================================================
        #
        # Hard-coded phrases did not match. Ask AI to rewrite the
        # free-form utterance into a canonical command the router
        # already knows (e.g. "dashboard er prothom video chalao"
        # -> "play first video"), then route once more.
        # Guarded by _semantic_pass so we never recurse forever.
        # Skip pure questions so ordinary chat never becomes a
        # fabricated PC/browser action.

        if not getattr(
            self,
            "_semantic_pass",
            False,
        ) and not self._looks_like_question(original):

            canonical = (
                self._ai_normalize_command(
                    original
                )
            )

            if (
                canonical
                and self._clean_text(canonical)
                != cleaned
            ):

                self.logger.info(
                    "AI semantic rewrite: %r -> %r",
                    original,
                    canonical,
                )

                self._semantic_pass = True

                try:

                    return self.route(
                        canonical
                    )

                finally:

                    self._semantic_pass = False

        # ======================================================
        # 17. CONVERSATION / AI
        # ======================================================

        return self._conversation(
            original
        )