"""
Windows console window show / hide / toggle.

RULES:
  - Default: CMD always VISIBLE. Never auto-hide.
  - Hide ONLY when dashboard RED button is clicked.
  - Hide = fully gone (window + taskbar icon).
  - Show = restore window + taskbar icon.
"""

from __future__ import annotations

import os
import sys
import threading
from typing import Any

_lock = threading.RLock()
_hwnd: int = 0
_hidden: bool = False
# Set True ONLY inside hide_console() (dashboard button).
_user_wants_hidden: bool = False
_keeper_started: bool = False
_keeper_stop = threading.Event()

SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOW = 5
SW_MINIMIZE = 6
SW_RESTORE = 9
SW_SHOWNA = 8

GWL_EXSTYLE = -20
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080

# SetWindowPos flags
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020
SWP_HIDEWINDOW = 0x0080
SWP_SHOWWINDOW = 0x0040
SWP_NOACTIVATE = 0x0010


def _user32() -> Any:
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        return ctypes.windll.user32
    except Exception:
        return None


def _kernel32() -> Any:
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        return ctypes.windll.kernel32
    except Exception:
        return None


def _find_console_hwnd() -> int:
    """Prefer GetConsoleWindow(); fallback EnumWindows for this PID."""
    k32 = _kernel32()
    u32 = _user32()
    if not k32 or not u32:
        return 0

    try:
        h = int(k32.GetConsoleWindow() or 0)
        if h and u32.IsWindow(h):
            return h
    except Exception:
        pass

    try:
        import ctypes
        from ctypes import wintypes

        pid = os.getpid()
        found = ctypes.c_void_p(0)

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def _enum(hwnd, _lparam):  # type: ignore
            if not u32.IsWindow(hwnd):
                return True
            wpid = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
            if int(wpid.value) != pid:
                return True
            # Prefer actual console class
            cls = ctypes.create_unicode_buffer(256)
            try:
                u32.GetClassNameW(hwnd, cls, 256)
                cname = (cls.value or "").lower()
            except Exception:
                cname = ""
            if cname in ("consolewindowclass", "cascadia_hosting_window_class"):
                found.value = hwnd
                return False
            length = u32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(max(length, 1) + 1)
            u32.GetWindowTextW(hwnd, buf, len(buf))
            title = (buf.value or "").lower()
            if "chrome" in title or "edge" in title or "firefox" in title:
                return True
            if (
                "pc assistant" in title
                or "jarvis" in title
                or "cmd.exe" in title
                or "python" in title
            ):
                found.value = hwnd
                return False
            return True

        u32.EnumWindows(_enum, 0)
        if found.value:
            return int(found.value)
    except Exception:
        pass

    return 0



def _root_window(hwnd: int) -> int:
    """Walk up to the top-level owner/root (Windows Terminal tab host)."""
    u32 = _user32()
    if not u32 or not hwnd:
        return hwnd
    try:
        GA_ROOT = 2
        root = int(u32.GetAncestor(hwnd, GA_ROOT) or 0)
        if root and u32.IsWindow(root):
            return root
    except Exception:
        pass
    try:
        parent = int(u32.GetParent(hwnd) or 0)
        while parent:
            hwnd = parent
            parent = int(u32.GetParent(hwnd) or 0)
        return hwnd
    except Exception:
        return hwnd


def get_console_hwnd() -> int:
    global _hwnd
    with _lock:
        u32 = _user32()
        if _hwnd and u32:
            try:
                if u32.IsWindow(_hwnd):
                    return int(_hwnd)
            except Exception:
                pass
            _hwnd = 0

        h = _find_console_hwnd()
        if h:
            _hwnd = h
        return int(_hwnd or 0)


def is_console_visible() -> bool:
    hwnd = get_console_hwnd()
    if not hwnd:
        return False
    u32 = _user32()
    if not u32:
        return False
    try:
        return bool(u32.IsWindowVisible(hwnd))
    except Exception:
        return not _hidden


def _taskbar_tab(hwnd: int, remove: bool) -> None:
    """Remove or restore taskbar button via ITaskbarList."""
    if not hwnd:
        return
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_ulong),
                ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        def _guid(s: str) -> GUID:
            u = uuid.UUID(s)
            g = GUID()
            g.Data1 = u.time_low
            g.Data2 = u.time_mid
            g.Data3 = u.time_hi_version
            for i, b in enumerate(u.bytes[8:]):
                g.Data4[i] = b
            return g

        ole32 = ctypes.windll.ole32
        try:
            ole32.CoInitialize(None)
        except Exception:
            pass

        clsid = _guid("{56FDF344-FD6D-11d0-958A-006097C9A090}")
        iid = _guid("{56FDF342-FD6D-11d0-958A-006097C9A090}")
        punk = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(clsid),
            None,
            1,
            ctypes.byref(iid),
            ctypes.byref(punk),
        )
        if hr != 0 or not punk.value:
            return

        vtable = ctypes.cast(punk, ctypes.POINTER(ctypes.c_void_p))[0]
        vtbl = ctypes.cast(vtable, ctypes.POINTER(ctypes.c_void_p))
        HRESULT = ctypes.c_long

        HrInit = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p)(vtbl[3])
        HrInit(punk)

        if remove:
            DeleteTab = ctypes.WINFUNCTYPE(
                HRESULT, ctypes.c_void_p, wintypes.HWND
            )(vtbl[5])
            DeleteTab(punk, hwnd)
        else:
            AddTab = ctypes.WINFUNCTYPE(
                HRESULT, ctypes.c_void_p, wintypes.HWND
            )(vtbl[4])
            AddTab(punk, hwnd)

        Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        Release(punk)
    except Exception:
        pass


def _set_tool_window(hwnd: int, tool: bool) -> None:
    """TOOLWINDOW removes taskbar button; APPWINDOW keeps it."""
    u32 = _user32()
    if not u32 or not hwnd:
        return
    try:
        try:
            style = int(u32.GetWindowLongW(hwnd, GWL_EXSTYLE))
        except Exception:
            style = int(u32.GetWindowLongA(hwnd, GWL_EXSTYLE))

        if tool:
            style = (style & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW
        else:
            style = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW

        try:
            u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        except Exception:
            u32.SetWindowLongA(hwnd, GWL_EXSTYLE, style)

        u32.SetWindowPos(
            hwnd,
            0,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED | SWP_NOACTIVATE,
        )
    except Exception:
        pass


def hide_console() -> dict:
    """Dashboard button only: full hide (window + taskbar)."""
    global _hidden, _hwnd, _user_wants_hidden

    # Mark user intent FIRST so keeper never fights this hide.
    with _lock:
        _user_wants_hidden = True

    hwnd = get_console_hwnd()
    u32 = _user32()
    if not hwnd or not u32:
        with _lock:
            _hidden = True
        return {
            "success": False,
            "hidden": True,
            "error": "no_console_window",
        }

    try:
        root = _root_window(hwnd)
        targets = [hwnd]
        if root and root != hwnd:
            targets.append(root)

        for h in targets:
            # 1) Style: tool window (helps drop taskbar icon)
            _set_tool_window(h, True)
            # 2) Hide window completely (NOT minimize)
            u32.ShowWindow(h, SW_HIDE)
            u32.SetWindowPos(
                h,
                0,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_HIDEWINDOW | SWP_NOACTIVATE,
            )
            # 3) Explicitly delete taskbar tab
            _taskbar_tab(h, remove=True)

        with _lock:
            _hidden = True
            _hwnd = hwnd
            _user_wants_hidden = True

        return {"success": True, "hidden": True, "hwnd": int(hwnd), "root": int(root)}
    except Exception as exc:
        return {"success": False, "hidden": True, "error": str(exc)}


def show_console() -> dict:
    """Show CMD + restore taskbar. Clears user-hide flag."""
    global _hidden, _hwnd, _user_wants_hidden

    hwnd = get_console_hwnd()
    u32 = _user32()
    if not hwnd or not u32:
        with _lock:
            _hidden = False
            _user_wants_hidden = False
        return {
            "success": False,
            "hidden": False,
            "error": "no_console_window",
        }

    try:
        root = _root_window(hwnd)
        targets = [hwnd]
        if root and root != hwnd:
            targets.append(root)

        for h in targets:
            # 1) Restore appwindow style for taskbar
            _set_tool_window(h, False)
            # 2) Show / restore
            u32.ShowWindow(h, SW_RESTORE)
            u32.ShowWindow(h, SW_SHOW)
            u32.ShowWindow(h, SW_SHOWNORMAL)
            u32.SetWindowPos(
                h,
                0,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_SHOWWINDOW | SWP_FRAMECHANGED,
            )
            # 3) Re-add taskbar tab
            _taskbar_tab(h, remove=False)
        try:
            u32.SetForegroundWindow(hwnd)
        except Exception:
            pass

        with _lock:
            _hidden = False
            _user_wants_hidden = False
            _hwnd = hwnd

        return {"success": True, "hidden": False, "hwnd": int(hwnd)}
    except Exception as exc:
        return {"success": False, "hidden": _hidden, "error": str(exc)}


def toggle_console() -> dict:
    # Prefer explicit user flag + visibility
    with _lock:
        wants = _user_wants_hidden
    try:
        visible = is_console_visible()
    except Exception:
        visible = not wants

    if visible and not wants:
        return hide_console()
    if wants or not visible:
        return show_console()
    return hide_console()


def status() -> dict:
    hwnd = get_console_hwnd()
    with _lock:
        wants = _user_wants_hidden
    if not hwnd:
        return {
            "success": True,
            "hwnd": 0,
            "hidden": True,
            "visible": False,
            "available": False,
            "user_wants_hidden": wants,
        }
    visible = is_console_visible()
    # If user hid, report hidden even if OS glitches visibility
    hidden = wants or (not visible)
    return {
        "success": True,
        "hwnd": int(hwnd),
        "hidden": hidden,
        "visible": (not hidden),
        "available": True,
        "user_wants_hidden": wants,
    }


def ensure_visible_unless_user_hid() -> dict:
    """Startup / keeper: show CMD unless user explicitly hid via button."""
    with _lock:
        wants = _user_wants_hidden
    if wants:
        return {
            "success": True,
            "hidden": True,
            "skipped": True,
            "reason": "user_wants_hidden",
        }
    return show_console()


def _keeper_loop() -> None:
    """If CMD was auto-hidden by something else, bring it back.

    Never overrides an explicit dashboard hide.
    """
    while not _keeper_stop.wait(1.5):
        try:
            with _lock:
                wants = _user_wants_hidden
            if wants:
                # User hid on purpose — stay hidden, force hide if OS restored it
                if is_console_visible():
                    hwnd = get_console_hwnd()
                    u32 = _user32()
                    if hwnd and u32:
                        u32.ShowWindow(hwnd, SW_HIDE)
                        _taskbar_tab(hwnd, remove=True)
                continue
            # User did NOT hide — keep visible
            if not is_console_visible():
                show_console()
        except Exception:
            pass


def start_console_keeper() -> None:
    global _keeper_started
    if sys.platform != "win32":
        return
    with _lock:
        if _keeper_started:
            return
        _keeper_started = True
        _keeper_stop.clear()
        # Startup: never treat as user-hidden
        global _user_wants_hidden, _hidden
        _user_wants_hidden = False
        _hidden = False
    t = threading.Thread(
        target=_keeper_loop,
        name="console-visibility-keeper",
        daemon=True,
    )
    t.start()
    # Immediate force-show
    try:
        show_console()
    except Exception:
        pass


def stop_console_keeper() -> None:
    _keeper_stop.set()
