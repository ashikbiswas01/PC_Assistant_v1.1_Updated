"""Explicit desktop command routing for JARVIS.

Kept separate from command_router.py so the 7k-line router only needs a
thin call. Matches click/type/press/hotkey/scroll/drag phrases only.
"""

from __future__ import annotations

import re
from typing import Any, Optional


_CLICK = re.compile(
    r"^(?:click|ক্লিক|double[\s-]?click|ডাবল\s*ক্লিক|right[\s-]?click|রাইট\s*ক্লিক)"
    r"(?:\s+(\d+)\s+(\d+))?$",
    re.IGNORECASE,
)
_TYPE = re.compile(
    r"^(?:type|টাইপ|লিখো|লেখ|লিখে\s*দাও)\s+(.+)$",
    re.IGNORECASE,
)
_PRESS = re.compile(
    r"^(?:press|key|কী|কি|চাপো|চাপ)\s+([a-z0-9]+)$",
    re.IGNORECASE,
)
_HOTKEY = re.compile(
    r"^(?:hotkey|shortcut|শর্টকাট)\s+(.+)$",
    re.IGNORECASE,
)
_SCROLL = re.compile(
    r"^(?:scroll|স্ক্রল)\s+(up|down|উপরে|নিচে|উপর|নিচ)(?:\s+(\d+))?$",
    re.IGNORECASE,
)
_MOVE = re.compile(
    r"^(?:move mouse|mouse|মাউস|move)\s+(\d+)\s+(\d+)$",
    re.IGNORECASE,
)
_DRAG = re.compile(
    r"^(?:drag|ড্র্যাগ)\s+(\d+)\s+(\d+)\s+(?:to|থেকে|এ)\s+(\d+)\s+(\d+)$",
    re.IGNORECASE,
)
_SCREEN = re.compile(
    r"^(?:screen size|screen resolution|স্ক্রিন সাইজ|স্ক্রিন রেজোলিউশন|"
    r"desktop status|ডেস্কটপ স্ট্যাটাস)$",
    re.IGNORECASE,
)

_KEY_ALIASES = {
    "control": "ctrl",
    "ctl": "ctrl",
    "windows": "win",
    "win": "win",
    "escape": "esc",
    "return": "enter",
    "del": "delete",
    "spacebar": "space",
    "space": "space",
    "tab": "tab",
    "enter": "enter",
    "backspace": "backspace",
}


def parse_desktop_command(command: str) -> Optional[dict[str, Any]]:
    text = " ".join(str(command or "").strip().split())
    if not text:
        return None

    match = _SCREEN.match(text)
    if match:
        return {"action": "screen_size"}

    match = _CLICK.match(text)
    if match:
        low = text.lower()
        clicks = 2 if low.startswith("double") or text.startswith("ডাবল") else 1
        button = (
            "right"
            if low.startswith("right") or text.startswith("রাইট")
            else "left"
        )
        step: dict[str, Any] = {
            "action": "click",
            "button": button,
            "clicks": clicks,
        }
        if match.group(1) and match.group(2):
            step["x"] = int(match.group(1))
            step["y"] = int(match.group(2))
        return step

    match = _TYPE.match(text)
    if match:
        return {
            "action": "type",
            "text": match.group(1).strip().strip('"').strip("'"),
        }

    match = _PRESS.match(text)
    if match:
        key = _KEY_ALIASES.get(match.group(1).lower(), match.group(1).lower())
        return {"action": "press", "key": key}

    match = _HOTKEY.match(text)
    if match:
        raw = match.group(1).replace("+", " ").replace(",", " ")
        keys = [
            _KEY_ALIASES.get(part.lower(), part.lower())
            for part in raw.split()
            if part.strip()
        ]
        return {"action": "hotkey", "keys": keys}

    match = _SCROLL.match(text)
    if match:
        direction = match.group(1).lower()
        amount = int(match.group(2) or 3)
        if direction in {"down", "নিচে", "নিচ"}:
            amount = -abs(amount)
        else:
            amount = abs(amount)
        return {"action": "scroll", "amount": amount}

    match = _MOVE.match(text)
    if match:
        return {
            "action": "move",
            "x": int(match.group(1)),
            "y": int(match.group(2)),
        }

    match = _DRAG.match(text)
    if match:
        return {
            "action": "drag",
            "x1": int(match.group(1)),
            "y1": int(match.group(2)),
            "x2": int(match.group(3)),
            "y2": int(match.group(4)),
        }

    return None


def execute_desktop_command(agent: Any, command: str) -> Optional[dict[str, Any]]:
    step = parse_desktop_command(command)
    if step is None or agent is None:
        return None

    # Friendly message for status / screen size.
    if step.get("action") == "screen_size":
        try:
            result = agent.get_status() if hasattr(agent, "get_status") else agent.screen_size()
        except Exception as exc:
            result = {"success": False, "action": "screen_size", "error": str(exc)}
        result["source"] = "desktop"
        result["handled"] = True
        if result.get("success"):
            w = result.get("screen_width") or result.get("width")
            h = result.get("screen_height") or result.get("height")
            result["message"] = f"Screen {w}x{h}" if w and h else "Desktop ready."
        return result

    try:
        result = agent.run_steps([step])
    except Exception as exc:
        result = {"success": False, "action": "desktop", "error": str(exc)}
    result["source"] = "desktop"
    result["handled"] = True
    return result
