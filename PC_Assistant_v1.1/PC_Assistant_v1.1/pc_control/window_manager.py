"""Windows window helpers for JARVIS.

Uses pygetwindow when available, with a safe fallback so the rest of
JARVIS still boots without the optional dependency.
"""

from __future__ import annotations

from typing import Any, Optional


class WindowManager:
    """List / focus / minimize / maximize top-level windows."""

    def __init__(self) -> None:
        self._gw = None
        self._import_error = ""
        try:
            import pygetwindow as gw  # type: ignore

            self._gw = gw
        except Exception as exc:  # pragma: no cover - env dependent
            self._import_error = str(exc)

    @property
    def available(self) -> bool:
        return self._gw is not None

    def _need(self) -> Any:
        if self._gw is None:
            raise RuntimeError(
                "pygetwindow is not installed "
                f"({self._import_error or 'import failed'}). "
                "pip install pygetwindow"
            )
        return self._gw

    def list_windows(self, limit: int = 20) -> dict[str, Any]:
        gw = self._need()
        titles: list[str] = []
        for win in gw.getAllWindows():
            title = (win.title or "").strip()
            if not title:
                continue
            titles.append(title)
            if len(titles) >= max(1, int(limit)):
                break
        return {
            "success": True,
            "action": "list_windows",
            "windows": titles,
            "count": len(titles),
        }

    def find_window(self, query: str) -> Optional[Any]:
        gw = self._need()
        needle = str(query or "").strip().lower()
        if not needle:
            return None
        # Prefer exact / startswith, then substring.
        candidates = []
        for win in gw.getAllWindows():
            title = (win.title or "").strip()
            if not title:
                continue
            low = title.lower()
            if low == needle:
                return win
            if low.startswith(needle) or needle in low:
                candidates.append(win)
        return candidates[0] if candidates else None

    def focus(self, query: str) -> dict[str, Any]:
        win = self.find_window(query)
        if win is None:
            return {
                "success": False,
                "action": "focus_window",
                "error": f"window not found: {query}",
            }
        try:
            if win.isMinimized:
                win.restore()
            win.activate()
        except Exception as exc:
            # Some Windows versions raise on activate even when it worked.
            if "Error code from Windows" not in str(exc):
                return {
                    "success": False,
                    "action": "focus_window",
                    "error": str(exc),
                    "title": win.title,
                }
        return {
            "success": True,
            "action": "focus_window",
            "title": win.title,
        }

    def minimize(self, query: str) -> dict[str, Any]:
        win = self.find_window(query)
        if win is None:
            return {
                "success": False,
                "action": "minimize_window",
                "error": f"window not found: {query}",
            }
        try:
            win.minimize()
        except Exception as exc:
            return {
                "success": False,
                "action": "minimize_window",
                "error": str(exc),
                "title": win.title,
            }
        return {
            "success": True,
            "action": "minimize_window",
            "title": win.title,
        }

    def maximize(self, query: str) -> dict[str, Any]:
        win = self.find_window(query)
        if win is None:
            return {
                "success": False,
                "action": "maximize_window",
                "error": f"window not found: {query}",
            }
        try:
            if win.isMinimized:
                win.restore()
            win.maximize()
        except Exception as exc:
            return {
                "success": False,
                "action": "maximize_window",
                "error": str(exc),
                "title": win.title,
            }
        return {
            "success": True,
            "action": "maximize_window",
            "title": win.title,
        }

    def close(self, query: str) -> dict[str, Any]:
        win = self.find_window(query)
        if win is None:
            return {
                "success": False,
                "action": "close_window",
                "error": f"window not found: {query}",
            }
        try:
            win.close()
        except Exception as exc:
            return {
                "success": False,
                "action": "close_window",
                "error": str(exc),
                "title": win.title,
            }
        return {
            "success": True,
            "action": "close_window",
            "title": win.title,
        }
