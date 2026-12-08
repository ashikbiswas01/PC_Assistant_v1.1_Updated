"""Control YouTube in the user's normal browser window.

JARVIS Selenium uses a separate Chrome profile. When Boss opens YouTube
himself (Chrome / Edge / Firefox), this module focuses that window and
sends YouTube keyboard shortcuts so play/pause/next/search still work.
"""

from __future__ import annotations

import time
import urllib.parse
from typing import Any, Optional


# YouTube player shortcuts (work when the watch page is focused).
_HOTKEYS = {
    "play_pause": "k",          # toggle; also Space
    "mute": "m",
    "fullscreen": "f",
    "next": ("shift", "n"),
    "previous": ("shift", "p"),
    "seek_forward": "l",        # +10s
    "seek_backward": "j",       # -10s
    "volume_up": "up",
    "volume_down": "down",
}


def _get_pyautogui():
    try:
        import pyautogui

        pyautogui.FAILSAFE = True
        return pyautogui
    except Exception:
        return None


def _get_windows():
    try:
        import pygetwindow as gw  # type: ignore

        return gw
    except Exception:
        return None


def find_youtube_window() -> Optional[Any]:
    """Return the best matching top-level window that looks like YouTube."""
    gw = _get_windows()
    if gw is None:
        return None

    candidates: list[Any] = []
    try:
        windows = gw.getAllWindows()
    except Exception:
        return None

    for win in windows:
        title = (getattr(win, "title", None) or "").strip()
        if not title:
            continue
        low = title.lower()
        # Typical titles: "Video Name - YouTube - Google Chrome"
        if "youtube" not in low:
            continue
        # Prefer watch pages over generic home.
        score = 0
        if " - youtube" in low or low.endswith("youtube"):
            score += 2
        if any(
            browser in low
            for browser in (
                "chrome",
                "edge",
                "firefox",
                "brave",
                "opera",
                "chromium",
            )
        ):
            score += 1
        candidates.append((score, win))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def youtube_window_open() -> bool:
    return find_youtube_window() is not None


def focus_youtube_window() -> dict[str, Any]:
    """Bring the user's YouTube browser window to the foreground."""
    win = find_youtube_window()
    if win is None:
        return {
            "success": False,
            "error": "no_youtube_window",
            "message": "YouTube window পাওয়া যায়নি। আগে YouTube খুলুন।",
        }

    title = (win.title or "").strip()
    try:
        if getattr(win, "isMinimized", False):
            win.restore()
        win.activate()
        time.sleep(0.25)
        # Some Windows builds raise even when activate worked.
    except Exception as exc:
        if "Error code from Windows" not in str(exc):
            return {
                "success": False,
                "error": "focus_failed",
                "message": str(exc),
                "title": title,
            }

    return {
        "success": True,
        "title": title,
        "method": "native_window",
    }


def _press(keys: Any) -> bool:
    gui = _get_pyautogui()
    if gui is None:
        return False
    try:
        if isinstance(keys, (tuple, list)):
            gui.hotkey(*[str(k) for k in keys])
        else:
            gui.press(str(keys))
        return True
    except Exception:
        return False


def send_youtube_hotkey(action: str) -> dict[str, Any]:
    """Focus YouTube window and send a player hotkey."""
    focus = focus_youtube_window()
    if not focus.get("success"):
        return {
            "success": False,
            "action": f"native_{action}",
            "error_type": focus.get("error") or "focus_failed",
            "message": focus.get("message"),
            "method": "native",
        }

    mapping = _HOTKEYS.get(action)
    if mapping is None:
        return {
            "success": False,
            "action": f"native_{action}",
            "error_type": "unknown_action",
            "method": "native",
        }

    # Click center of window so player receives keys (not address bar).
    try:
        win = find_youtube_window()
        if win is not None:
            left = int(getattr(win, "left", 0) or 0)
            top = int(getattr(win, "top", 0) or 0)
            width = int(getattr(win, "width", 0) or 0)
            height = int(getattr(win, "height", 0) or 0)
            if width > 100 and height > 100:
                gui = _get_pyautogui()
                if gui is not None:
                    gui.click(left + width // 2, top + height // 2)
                    time.sleep(0.12)
    except Exception:
        pass

    ok = _press(mapping)
    return {
        "success": ok,
        "action": f"native_{action}",
        "method": "native",
        "title": focus.get("title"),
        "youtube_active": ok,
        "error_type": None if ok else "hotkey_failed",
    }


def native_search(query: str) -> dict[str, Any]:
    """Open a YouTube search in the user's existing browser window."""
    text = str(query or "").strip()
    if not text:
        return {
            "success": False,
            "action": "native_search",
            "error_type": "empty_query",
            "method": "native",
        }

    focus = focus_youtube_window()
    # If no YouTube window, still try to use any browser via OS open URL.
    gui = _get_pyautogui()
    encoded = urllib.parse.quote_plus(text)
    url = f"https://www.youtube.com/results?search_query={encoded}"

    if focus.get("success") and gui is not None:
        try:
            # Focus address bar and navigate.
            gui.hotkey("ctrl", "l")
            time.sleep(0.15)
            # Select all then type URL (ASCII-safe).
            gui.hotkey("ctrl", "a")
            time.sleep(0.05)
            gui.write(url, interval=0.01)
            time.sleep(0.05)
            gui.press("enter")
            return {
                "success": True,
                "action": "native_search",
                "method": "native",
                "query": text,
                "title": focus.get("title"),
                "youtube_active": True,
            }
        except Exception as exc:
            return {
                "success": False,
                "action": "native_search",
                "error_type": "navigate_failed",
                "error": str(exc),
                "method": "native",
            }

    # Fallback: open system default browser to the search URL.
    try:
        import webbrowser

        webbrowser.open(url)
        return {
            "success": True,
            "action": "native_search",
            "method": "webbrowser",
            "query": text,
            "youtube_active": True,
        }
    except Exception as exc:
        return {
            "success": False,
            "action": "native_search",
            "error_type": "open_failed",
            "error": str(exc),
            "method": "native",
        }


def native_open_home() -> dict[str, Any]:
    """Focus existing YouTube or open youtube.com in the default browser."""
    focus = focus_youtube_window()
    if focus.get("success"):
        return {
            "success": True,
            "action": "native_open",
            "method": "native_focus",
            "title": focus.get("title"),
            "youtube_active": True,
            "already_open": True,
        }

    try:
        import webbrowser

        webbrowser.open("https://www.youtube.com/")
        time.sleep(1.0)
        focus2 = focus_youtube_window()
        return {
            "success": True,
            "action": "native_open",
            "method": "webbrowser",
            "title": focus2.get("title") if focus2.get("success") else None,
            "youtube_active": True,
            "already_open": False,
        }
    except Exception as exc:
        return {
            "success": False,
            "action": "native_open",
            "error_type": "open_failed",
            "error": str(exc),
            "method": "native",
        }
