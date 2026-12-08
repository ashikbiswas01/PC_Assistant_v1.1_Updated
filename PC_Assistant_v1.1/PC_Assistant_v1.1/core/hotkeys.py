"""
Global hotkeys for PC Assistant (Windows).
Ctrl+A → open dashboard in browser.
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Any, Callable, Optional

from core.logger import get_logger

logger = get_logger("Hotkeys")

# Virtual-key codes
VK_A = 0x41
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012


class GlobalHotkeys:
    """Register process-global hotkeys on a dedicated thread."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._on_open_dashboard: Optional[Callable[[], None]] = None
        self._tid = 0

    def set_open_dashboard(self, callback: Callable[[], None]) -> None:
        self._on_open_dashboard = callback

    def start(self) -> bool:
        if sys.platform != "win32":
            logger.info("Global hotkeys skipped (not Windows).")
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="PC-Assistant-Hotkeys",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if sys.platform == "win32" and self._tid:
            try:
                import ctypes

                ctypes.windll.user32.PostThreadMessageW(
                    self._tid, WM_QUIT, 0, 0
                )
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def _run(self) -> None:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32

            self._tid = int(kernel32.GetCurrentThreadId())

            # Hotkey id 1 = Ctrl+A
            if not user32.RegisterHotKey(
                None, 1, MOD_CONTROL | MOD_NOREPEAT, VK_A
            ):
                logger.warning(
                    "RegisterHotKey Ctrl+A failed "
                    "(maybe already taken)."
                )
                return

            logger.info("Global hotkey active: Ctrl+A → open dashboard")

            msg = wintypes.MSG()
            while not self._stop.is_set():
                # Peek so we can exit on stop
                has = user32.PeekMessageW(
                    ctypes.byref(msg), None, 0, 0, 1
                )
                if has:
                    if msg.message == WM_HOTKEY:
                        if msg.wParam == 1:
                            self._fire_dashboard()
                    elif msg.message == WM_QUIT:
                        break
                    else:
                        user32.TranslateMessage(ctypes.byref(msg))
                        user32.DispatchMessageW(ctypes.byref(msg))
                else:
                    time.sleep(0.05)

            user32.UnregisterHotKey(None, 1)
        except Exception as exc:
            logger.warning("Hotkey thread error: %s", exc)

    def _fire_dashboard(self) -> None:
        cb = self._on_open_dashboard
        if not cb:
            return
        try:
            cb()
        except Exception as exc:
            logger.warning("Open dashboard hotkey failed: %s", exc)


_hotkeys: Optional[GlobalHotkeys] = None


def start_hotkeys(open_dashboard: Callable[[], None]) -> Optional[GlobalHotkeys]:
    global _hotkeys
    hk = GlobalHotkeys()
    hk.set_open_dashboard(open_dashboard)
    if hk.start():
        _hotkeys = hk
        return hk
    return None


def stop_hotkeys() -> None:
    global _hotkeys
    if _hotkeys is not None:
        try:
            _hotkeys.stop()
        except Exception:
            pass
        _hotkeys = None
