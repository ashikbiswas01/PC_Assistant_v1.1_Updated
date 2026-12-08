from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import threading
import time
import winreg
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, Optional

from core.logger import get_logger


class PCController:
    """
    Production-ready Windows PC Controller for JARVIS.

    Responsibilities
    ----------------
    - Discover installed Windows applications
    - Open applications
    - Close applications
    - Minimize applications
    - Shutdown / restart / sleep
    - Lock Windows
    - Sign out Windows
    - Handle Bengali / Banglish application names
    - Handle speech-recognition variations
    - Cache application discovery
    - Resolve process names reliably
    - Provide JARVIS idle/activity monitoring support
    """

    # ==========================================================
    # CONFIG
    # ==========================================================

    CACHE_TTL = 300.0
    DISCOVERY_LIMIT = 3000
    APP_FUZZY_THRESHOLD = 0.72
    PROCESS_FUZZY_THRESHOLD = 0.70

    DEFAULT_IDLE_TIMEOUT = 300.0

    # ==========================================================
    # DIRECT WINDOWS EXECUTABLES
    # ==========================================================

    DIRECT_EXECUTABLES: dict[str, str] = {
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
    # APPLICATION ALIASES
    # ==========================================================

    APP_ALIASES: dict[str, str] = {
        "chrome": "Google Chrome",
        "google chrome": "Google Chrome",
        "ক্রোম": "Google Chrome",
        "গুগল ক্রোম": "Google Chrome",
        "গুগল ক্রোম ব্রাউজার": "Google Chrome",

        "edge": "Microsoft Edge",
        "microsoft edge": "Microsoft Edge",
        "ms edge": "Microsoft Edge",
        "এজ": "Microsoft Edge",
        "মাইক্রোসফট এজ": "Microsoft Edge",

        "vscode": "Visual Studio Code",
        "vs code": "Visual Studio Code",
        "visual studio code": "Visual Studio Code",
        "ভিএস কোড": "Visual Studio Code",
        "ভিএসকোড": "Visual Studio Code",
        "ভিজুয়াল স্টুডিও কোড": "Visual Studio Code",
        "ভিজুয়াল স্টুডিও কোড": "Visual Studio Code",

        "visual studio": "Visual Studio",
        "ভিজুয়াল স্টুডিও": "Visual Studio",
        "ভিজুয়াল স্টুডিও": "Visual Studio",

        "notepad": "Notepad",
        "notepad exe": "Notepad",
        "নোটপ্যাড": "Notepad",
        "নোট প্যাড": "Notepad",
        "নটপ্যাড": "Notepad",
        "নট প্যাড": "Notepad",

        "calculator": "Calculator",
        "calc": "Calculator",
        "calculator app": "Calculator",
        "ক্যালকুলেটর": "Calculator",
        "ক্যালকুলেটর অ্যাপ": "Calculator",

        "paint": "Paint",
        "mspaint": "Paint",
        "ms paint": "Paint",
        "পেইন্ট": "Paint",
        "এমএস পেইন্ট": "Paint",

        "file explorer": "File Explorer",
        "explorer": "File Explorer",
        "windows explorer": "File Explorer",
        "ফাইল এক্সপ্লোর": "File Explorer",
        "ফাইল এক্সপ্লোরার": "File Explorer",
        "এক্সপ্লোরার": "File Explorer",

        "task manager": "Task Manager",
        "taskmgr": "Task Manager",
        "টাস্ক ম্যানেজার": "Task Manager",

        "word": "Microsoft Word",
        "microsoft word": "Microsoft Word",
        "ওয়ার্ড": "Microsoft Word",
        "ওয়ার্ড": "Microsoft Word",
        "মাইক্রোসফট ওয়ার্ড": "Microsoft Word",
        "মাইক্রোসফট ওয়ার্ড": "Microsoft Word",

        "excel": "Microsoft Excel",
        "microsoft excel": "Microsoft Excel",
        "এক্সেল": "Microsoft Excel",
        "মাইক্রোসফট এক্সেল": "Microsoft Excel",

        "powerpoint": "Microsoft PowerPoint",
        "microsoft powerpoint": "Microsoft PowerPoint",
        "পাওয়ারপয়েন্ট": "Microsoft PowerPoint",
        "পাওয়ারপয়েন্ট": "Microsoft PowerPoint",
        "মাইক্রোসফট পাওয়ারপয়েন্ট": "Microsoft PowerPoint",
        "মাইক্রোসফট পাওয়ারপয়েন্ট": "Microsoft PowerPoint",

        "vlc": "VLC",
        "vlc player": "VLC",
        "ভিএলসি": "VLC",
        "ভিএলসি player": "VLC",
        "ভিএলসি প্লেয়ার": "VLC",
        "ভিএলসি প্লেয়ার": "VLC",

        "discord": "Discord",
        "ডিসকর্ড": "Discord",

        "spotify": "Spotify",
        "স্পটিফাই": "Spotify",

        "telegram": "Telegram",
        "telegram desktop": "Telegram",
        "টেলিগ্রাম": "Telegram",

        "steam": "Steam",
        "স্টিম": "Steam",

        "lively wallpaper": "Lively Wallpaper",
        "লিভলি ওয়ালপেপার": "Lively Wallpaper",
        "লিভলি ওয়ালপেপার": "Lively Wallpaper",
    }

    # ==========================================================
    # PROCESS ALIASES
    # ==========================================================

    PROCESS_ALIASES: dict[str, str] = {
        "google chrome": "chrome.exe",
        "chrome": "chrome.exe",
        "ক্রোম": "chrome.exe",
        "গুগল ক্রোম": "chrome.exe",

        "microsoft edge": "msedge.exe",
        "edge": "msedge.exe",
        "ms edge": "msedge.exe",
        "এজ": "msedge.exe",

        "notepad": "notepad.exe",
        "notepad exe": "notepad.exe",
        "নোটপ্যাড": "notepad.exe",
        "নোট প্যাড": "notepad.exe",
        "নটপ্যাড": "notepad.exe",
        "নট প্যাড": "notepad.exe",

        "calculator": "CalculatorApp.exe",
        "calculator app": "CalculatorApp.exe",
        "calc": "CalculatorApp.exe",
        "ক্যালকুলেটর": "CalculatorApp.exe",

        "paint": "mspaint.exe",
        "mspaint": "mspaint.exe",
        "ms paint": "mspaint.exe",
        "পেইন্ট": "mspaint.exe",

        "visual studio code": "Code.exe",
        "vscode": "Code.exe",
        "vs code": "Code.exe",
        "ভিএস কোড": "Code.exe",
        "ভিএসকোড": "Code.exe",

        "file explorer": "explorer.exe",
        "explorer": "explorer.exe",
        "windows explorer": "explorer.exe",
        "ফাইল এক্সপ্লোর": "explorer.exe",
        "ফাইল এক্সপ্লোরার": "explorer.exe",
        "এক্সপ্লোরার": "explorer.exe",

        "cmd": "cmd.exe",
        "command prompt": "cmd.exe",

        "powershell": "powershell.exe",

        "task manager": "Taskmgr.exe",
        "taskmgr": "Taskmgr.exe",
        "টাস্ক ম্যানেজার": "Taskmgr.exe",

        "microsoft word": "WINWORD.EXE",
        "word": "WINWORD.EXE",
        "ওয়ার্ড": "WINWORD.EXE",
        "ওয়ার্ড": "WINWORD.EXE",

        "microsoft excel": "EXCEL.EXE",
        "excel": "EXCEL.EXE",
        "এক্সেল": "EXCEL.EXE",

        "microsoft powerpoint": "POWERPNT.EXE",
        "powerpoint": "POWERPNT.EXE",
        "পাওয়ারপয়েন্ট": "POWERPNT.EXE",
        "পাওয়ারপয়েন্ট": "POWERPNT.EXE",

        "vlc": "vlc.exe",
        "ভিএলসি": "vlc.exe",

        "discord": "Discord.exe",
        "ডিসকর্ড": "Discord.exe",

        "spotify": "Spotify.exe",
        "স্পটিফাই": "Spotify.exe",

        "steam": "steam.exe",
        "স্টিম": "steam.exe",

        "telegram": "Telegram.exe",
        "টেলিগ্রাম": "Telegram.exe",
    }

    # ==========================================================
    # INIT
    # ==========================================================

    def __init__(self) -> None:
        self.logger = get_logger("PCController")

        self._app_cache: dict[str, str] = {}
        self._cache_time = 0.0
        self._cache_lock = threading.Lock()

        self._activity_lock = threading.Lock()
        self._last_activity = time.monotonic()
        self._idle_timeout = self.DEFAULT_IDLE_TIMEOUT
        self._idle_monitor_running = False
        self._idle_monitor_thread: Optional[threading.Thread] = None
        self._idle_lock_callback: Optional[Callable[[], Any]] = None

        self.logger.info("PCController initialized.")

    # ==========================================================
    # WINDOWS API HELPERS
    # ==========================================================

    def _enable_shutdown_privilege(self) -> bool:
        """
        Enable SeShutdownPrivilege for the current process.

        Required by SetSuspendState().
        """

        try:
            SE_SHUTDOWN_NAME = "SeShutdownPrivilege"

            TOKEN_ADJUST_PRIVILEGES = 0x0020
            TOKEN_QUERY = 0x0008
            SE_PRIVILEGE_ENABLED = 0x00000002
            ERROR_SUCCESS = 0
            ERROR_NOT_ALL_ASSIGNED = 1300

            advapi32 = ctypes.WinDLL(
                "advapi32",
                use_last_error=True,
            )

            kernel32 = ctypes.WinDLL(
                "kernel32",
                use_last_error=True,
            )

            class LUID(ctypes.Structure):
                _fields_ = [
                    ("LowPart", ctypes.c_ulong),
                    ("HighPart", ctypes.c_long),
                ]

            class LUID_AND_ATTRIBUTES(ctypes.Structure):
                _fields_ = [
                    ("Luid", LUID),
                    ("Attributes", ctypes.c_ulong),
                ]

            class TOKEN_PRIVILEGES(ctypes.Structure):
                _fields_ = [
                    ("PrivilegeCount", ctypes.c_ulong),
                    (
                        "Privileges",
                        LUID_AND_ATTRIBUTES * 1,
                    ),
                ]

            h_token = ctypes.c_void_p()

            open_token = advapi32.OpenProcessToken
            open_token.argtypes = [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            open_token.restype = ctypes.c_bool

            current_process = kernel32.GetCurrentProcess
            current_process.argtypes = []
            current_process.restype = ctypes.c_void_p

            if not open_token(
                current_process(),
                TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
                ctypes.byref(h_token),
            ):
                error_code = ctypes.get_last_error()

                self.logger.warning(
                    "OpenProcessToken failed. Win32 error: %s",
                    error_code,
                )
                return False

            try:
                luid = LUID()

                lookup_privilege = (
                    advapi32.LookupPrivilegeValueW
                )

                lookup_privilege.argtypes = [
                    ctypes.c_wchar_p,
                    ctypes.c_wchar_p,
                    ctypes.POINTER(LUID),
                ]
                lookup_privilege.restype = ctypes.c_bool

                if not lookup_privilege(
                    None,
                    SE_SHUTDOWN_NAME,
                    ctypes.byref(luid),
                ):
                    error_code = ctypes.get_last_error()

                    self.logger.warning(
                        "LookupPrivilegeValueW failed. "
                        "Win32 error: %s",
                        error_code,
                    )
                    return False

                token_privileges = TOKEN_PRIVILEGES()
                token_privileges.PrivilegeCount = 1
                token_privileges.Privileges[
                    0
                ].Luid = luid
                token_privileges.Privileges[
                    0
                ].Attributes = SE_PRIVILEGE_ENABLED

                adjust_privileges = (
                    advapi32.AdjustTokenPrivileges
                )

                adjust_privileges.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_bool,
                    ctypes.POINTER(TOKEN_PRIVILEGES),
                    ctypes.c_ulong,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                ]
                adjust_privileges.restype = ctypes.c_bool

                ctypes.set_last_error(ERROR_SUCCESS)

                if not adjust_privileges(
                    h_token,
                    False,
                    ctypes.byref(token_privileges),
                    0,
                    None,
                    None,
                ):
                    error_code = ctypes.get_last_error()

                    self.logger.warning(
                        "AdjustTokenPrivileges failed. "
                        "Win32 error: %s",
                        error_code,
                    )
                    return False

                error_code = ctypes.get_last_error()

                if error_code == ERROR_NOT_ALL_ASSIGNED:
                    self.logger.warning(
                        "SeShutdownPrivilege was not assigned "
                        "to the current process. Win32 error: %s",
                        error_code,
                    )
                    return False

                if error_code != ERROR_SUCCESS:
                    self.logger.warning(
                        "AdjustTokenPrivileges returned an "
                        "unexpected Win32 error: %s",
                        error_code,
                    )
                    return False

                self.logger.info(
                    "SeShutdownPrivilege successfully enabled."
                )

                return True

            finally:
                close_handle = kernel32.CloseHandle
                close_handle.argtypes = [ctypes.c_void_p]
                close_handle.restype = ctypes.c_bool

                if h_token:
                    close_handle(h_token)

        except Exception as exc:
            self.logger.exception(
                "Failed to enable SeShutdownPrivilege: %s",
                exc,
            )
            return False

    # ==========================================================
    # TEXT HELPERS
    # ==========================================================

    @staticmethod
    def _clean_text(value: Any) -> str:
        text = str(value or "").strip().lower()

        if not text:
            return ""

        text = re.sub(
            r"[?!,;:।|]+",
            " ",
            text,
        )

        text = re.sub(
            r"\s+",
            " ",
            text,
        )

        return text.strip()

    @staticmethod
    def _clean_process_name(value: Any) -> str:
        text = str(value or "").strip().lower()

        if not text:
            return ""

        text = text.strip('"')
        text = os.path.basename(text)
        text = re.sub(r"\s+", "", text)

        if text.endswith(".exe.exe"):
            text = text[:-4]

        return text

    @staticmethod
    def _remove_exe(value: str) -> str:
        text = str(value or "").strip().lower()

        if text.endswith(".exe"):
            return text[:-4]

        return text

    # ==========================================================
    # JARVIS ACTIVITY / AUTO LOCK SUPPORT
    # ==========================================================

    def touch_activity(self) -> None:
        with self._activity_lock:
            self._last_activity = time.monotonic()

    def get_idle_seconds(self) -> float:
        with self._activity_lock:
            return max(
                0.0,
                time.monotonic() - self._last_activity,
            )

    def is_idle(self) -> bool:
        return (
            self.get_idle_seconds()
            >= self._idle_timeout
        )

    def start_idle_monitor(
        self,
        on_lock: Callable[[], Any],
        timeout_seconds: float = DEFAULT_IDLE_TIMEOUT,
    ) -> bool:

        if not callable(on_lock):
            self.logger.error(
                "Idle monitor requires a callable lock callback."
            )
            return False

        try:
            timeout = float(timeout_seconds)
        except (TypeError, ValueError):
            timeout = self.DEFAULT_IDLE_TIMEOUT

        if timeout <= 0:
            timeout = self.DEFAULT_IDLE_TIMEOUT

        with self._activity_lock:
            self._idle_timeout = timeout
            self._idle_lock_callback = on_lock
            self._last_activity = time.monotonic()

        if self._idle_monitor_running:
            return True

        self._idle_monitor_running = True

        self._idle_monitor_thread = threading.Thread(
            target=self._idle_monitor_loop,
            name="JARVIS-IdleMonitor",
            daemon=True,
        )

        self._idle_monitor_thread.start()

        self.logger.info(
            "JARVIS idle monitor started. "
            "Timeout: %.0f seconds.",
            timeout,
        )

        return True

    def _idle_monitor_loop(self) -> None:
        lock_triggered = False

        while self._idle_monitor_running:
            try:
                time.sleep(1.0)

                if not self._idle_monitor_running:
                    break

                with self._activity_lock:
                    callback = self._idle_lock_callback
                    timeout = self._idle_timeout

                idle_seconds = self.get_idle_seconds()

                if (
                    not lock_triggered
                    and callback is not None
                    and idle_seconds >= timeout
                ):
                    lock_triggered = True

                    self.logger.info(
                        "JARVIS inactivity timeout reached: "
                        "%.1f seconds.",
                        idle_seconds,
                    )

                    try:
                        callback()
                    except Exception as exc:
                        self.logger.exception(
                            "JARVIS auto-lock callback failed: %s",
                            exc,
                        )

                if idle_seconds < timeout:
                    lock_triggered = False

            except Exception as exc:
                self.logger.exception(
                    "JARVIS idle monitor error: %s",
                    exc,
                )

    def stop_idle_monitor(self) -> None:
        self._idle_monitor_running = False

        self.logger.info(
            "JARVIS idle monitor stopped."
        )

    # ==========================================================
    # NORMALIZE APPLICATION NAME
    # ==========================================================

    def normalize_app_name(self, name: str) -> str:
        original = str(name or "").strip()

        if not original:
            return ""

        cleaned = self._clean_text(original)

        alias = self.APP_ALIASES.get(cleaned)

        if alias:
            return alias

        return original

    # ==========================================================
    # REGISTRY APPLICATION DISCOVERY
    # ==========================================================

    def _read_registry_apps(
        self,
        hive: Any,
        path: str,
    ) -> dict[str, str]:

        found: dict[str, str] = {}

        try:
            with winreg.OpenKey(
                hive,
                path,
                0,
                winreg.KEY_READ,
            ) as root:

                count = winreg.QueryInfoKey(root)[0]

                for index in range(count):
                    try:
                        sub_name = winreg.EnumKey(
                            root,
                            index,
                        )

                        with winreg.OpenKey(
                            root,
                            sub_name,
                            0,
                            winreg.KEY_READ,
                        ) as sub:

                            values: dict[str, str] = {}

                            value_count = (
                                winreg.QueryInfoKey(sub)[1]
                            )

                            for value_index in range(
                                value_count
                            ):
                                try:
                                    (
                                        value_name,
                                        value_data,
                                        _value_type,
                                    ) = winreg.EnumValue(
                                        sub,
                                        value_index,
                                    )

                                    values[
                                        str(value_name).lower()
                                    ] = str(value_data)

                                except OSError:
                                    continue

                            display_name = values.get(
                                "displayname",
                                "",
                            ).strip()

                            if not display_name:
                                continue

                            install_location = values.get(
                                "installlocation",
                                "",
                            ).strip()

                            display_icon = values.get(
                                "displayicon",
                                "",
                            ).strip()

                            executable = ""

                            if display_icon:
                                display_icon = (
                                    display_icon
                                    .split(",")[0]
                                    .strip('" ')
                                )

                                if (
                                    display_icon.lower().endswith(".exe")
                                    and os.path.isfile(display_icon)
                                ):
                                    executable = display_icon

                            if (
                                not executable
                                and install_location
                            ):
                                executable = (
                                    self._find_executable_in_directory(
                                        install_location
                                    )
                                )

                            if (
                                executable
                                and os.path.isfile(executable)
                            ):
                                found[
                                    self._clean_text(
                                        display_name
                                    )
                                ] = executable

                    except (
                        OSError,
                        PermissionError,
                    ):
                        continue

        except (
            OSError,
            PermissionError,
        ):
            pass

        return found

    # ==========================================================
    # START MENU DISCOVERY
    # ==========================================================

    def _read_start_menu_apps(self) -> dict[str, str]:
        found: dict[str, str] = {}

        program_data = os.environ.get(
            "PROGRAMDATA",
            r"C:\ProgramData",
        )

        app_data = os.environ.get(
            "APPDATA",
            "",
        )

        start_menu_paths = [
            Path(program_data)
            / "Microsoft"
            / "Windows"
            / "Start Menu"
            / "Programs",

            Path(app_data)
            / "Microsoft"
            / "Windows"
            / "Start Menu"
            / "Programs",
        ]

        for root in start_menu_paths:
            if not root.exists():
                continue

            try:
                shortcuts = root.rglob("*.lnk")
            except OSError:
                continue

            for shortcut in shortcuts:
                try:
                    name = shortcut.stem.strip()

                    if not name:
                        continue

                    target = self._resolve_shortcut(
                        shortcut
                    )

                    if target:
                        found[
                            self._clean_text(name)
                        ] = target

                except Exception:
                    continue

        return found

    # ==========================================================
    # SHORTCUT RESOLUTION
    # ==========================================================

    @staticmethod
    def _resolve_shortcut(
        shortcut: Path,
    ) -> str:

        try:
            import win32com.client  # type: ignore

            shell = win32com.client.Dispatch(
                "WScript.Shell"
            )

            link = shell.CreateShortcut(
                str(shortcut)
            )

            target = str(
                link.Targetpath or ""
            ).strip()

            if (
                target
                and os.path.isfile(target)
            ):
                return target

        except Exception:
            pass

        return ""

    # ==========================================================
    # DIRECTORY EXECUTABLE SEARCH
    # ==========================================================

    @staticmethod
    def _find_executable_in_directory(
        directory: str,
    ) -> str:

        try:
            root = Path(directory)

            if not root.exists():
                return ""

            candidates = list(
                root.glob("*.exe")
            )

            if not candidates:
                return ""

            preferred_names = (
                "launcher.exe",
                "start.exe",
                "app.exe",
            )

            for preferred in preferred_names:
                for candidate in candidates:
                    if candidate.name.lower() == preferred:
                        return str(candidate)

            return str(candidates[0])

        except Exception:
            return ""

    # ==========================================================
    # BUILD APPLICATION INDEX
    # ==========================================================

    def _build_application_index(
        self,
    ) -> dict[str, str]:

        applications: dict[str, str] = {}

        registry_locations = [
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            ),
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
            ),
            (
                winreg.HKEY_CURRENT_USER,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            ),
        ]

        for hive, path in registry_locations:
            try:
                applications.update(
                    self._read_registry_apps(
                        hive,
                        path,
                    )
                )
            except Exception:
                continue

        try:
            applications.update(
                self._read_start_menu_apps()
            )
        except Exception:
            pass

        return applications

    # ==========================================================
    # APPLICATION CACHE
    # ==========================================================

    def refresh_application_cache(
        self,
        force: bool = False,
    ) -> dict[str, str]:

        now = time.monotonic()

        with self._cache_lock:
            if (
                not force
                and self._app_cache
                and (
                    now - self._cache_time
                    < self.CACHE_TTL
                )
            ):
                return dict(self._app_cache)

            self.logger.info(
                "Building Windows application index..."
            )

            try:
                discovered = (
                    self._build_application_index()
                )

                if (
                    len(discovered)
                    > self.DISCOVERY_LIMIT
                ):
                    discovered = dict(
                        list(
                            discovered.items()
                        )[
                            : self.DISCOVERY_LIMIT
                        ]
                    )

                self._app_cache = discovered
                self._cache_time = now

                self.logger.info(
                    "Application index ready: %d applications.",
                    len(discovered),
                )

            except Exception as exc:
                self.logger.warning(
                    "Application index build failed: %s",
                    exc,
                )

            return dict(self._app_cache)

    # ==========================================================
    # FIND APPLICATION
    # ==========================================================

    def find_application(
        self,
        target: str,
    ) -> Optional[str]:

        target = str(target or "").strip()

        if not target:
            return None

        normalized = self.normalize_app_name(
            target
        )

        cleaned = self._clean_text(
            normalized
        )

        direct = self.DIRECT_EXECUTABLES.get(
            cleaned
        )

        if direct:
            resolved = shutil.which(direct)

            if resolved:
                return resolved

        possible_path = Path(
            target.strip('"')
        )

        try:
            if possible_path.is_file():
                return str(
                    possible_path.resolve()
                )
        except OSError:
            pass

        applications = (
            self.refresh_application_cache()
        )

        if cleaned in applications:
            return applications[cleaned]

        normalized_clean = self._clean_text(
            normalized
        )

        if normalized_clean in applications:
            return applications[
                normalized_clean
            ]

        best_path: Optional[str] = None
        best_score = 0.0

        for name, path in applications.items():
            if not name:
                continue

            score = SequenceMatcher(
                None,
                cleaned,
                name,
            ).ratio()

            if cleaned in name:
                score = max(score, 0.88)

            if name in cleaned:
                score = max(score, 0.86)

            if score > best_score:
                best_score = score
                best_path = path

        if (
            best_path
            and best_score >= self.APP_FUZZY_THRESHOLD
        ):
            self.logger.info(
                "Fuzzy application match: %s -> %s (%.2f)",
                target,
                best_path,
                best_score,
            )

            return best_path

        return None

    # ==========================================================
    # OPEN APPLICATION
    # ==========================================================

    def open_app(
        self,
        target: str,
    ) -> dict[str, Any]:

        original = str(target or "").strip()

        if not original:
            return {
                "success": False,
                "action": "open",
                "target": "",
                "error_type": "missing_target",
            }

        normalized = self.normalize_app_name(
            original
        )

        self.logger.info(
            "Opening Windows application: %s",
            original,
        )

        direct_name = self._clean_text(
            normalized
        )

        executable = (
            self.DIRECT_EXECUTABLES.get(
                direct_name
            )
        )

        if executable:
            resolved = shutil.which(executable)

            if resolved:
                try:
                    process = subprocess.Popen(
                        [resolved],
                        shell=False,
                        creationflags=(
                            subprocess.CREATE_NO_WINDOW
                        ),
                    )

                    self.touch_activity()

                    return {
                        "success": True,
                        "action": "open",
                        "target": normalized,
                        "executable": resolved,
                        "pid": process.pid,
                    }

                except Exception as exc:
                    self.logger.warning(
                        "Direct executable launch failed: %s",
                        exc,
                    )

        try:
            possible_path = Path(
                original.strip('"')
            )

            if possible_path.is_file():
                process = subprocess.Popen(
                    [str(possible_path)],
                    shell=False,
                    creationflags=(
                        subprocess.CREATE_NO_WINDOW
                    ),
                )

                self.touch_activity()

                return {
                    "success": True,
                    "action": "open",
                    "target": original,
                    "executable": str(
                        possible_path.resolve()
                    ),
                    "pid": process.pid,
                }

        except Exception as exc:
            self.logger.warning(
                "Direct path launch failed: %s",
                exc,
            )

        executable_path = (
            self.find_application(
                normalized
            )
        )

        if executable_path:
            try:
                process = subprocess.Popen(
                    [executable_path],
                    shell=False,
                    creationflags=(
                        subprocess.CREATE_NO_WINDOW
                    ),
                )

                self.touch_activity()

                return {
                    "success": True,
                    "action": "open",
                    "target": normalized,
                    "executable": executable_path,
                    "pid": process.pid,
                }

            except Exception as exc:
                self.logger.warning(
                    "Application launch failed: %s",
                    exc,
                )

        shell_targets = {
            "settings": "ms-settings:",
            "windows settings": "ms-settings:",
            "microsoft store": "ms-windows-store:",
            "store": "ms-windows-store:",
        }

        shell_target = shell_targets.get(
            self._clean_text(original)
        )

        if shell_target:
            try:
                os.startfile(shell_target)

                self.touch_activity()

                return {
                    "success": True,
                    "action": "open",
                    "target": original,
                    "method": "windows_uri",
                }

            except Exception as exc:
                self.logger.warning(
                    "Windows URI launch failed: %s",
                    exc,
                )

        return {
            "success": False,
            "action": "open",
            "target": original,
            "error_type": "application_not_found",
        }

    # ==========================================================
    # PROCESS LIST
    # ==========================================================

    @staticmethod
    def _get_process_list() -> list[dict[str, Any]]:

        processes: list[dict[str, Any]] = []

        try:
            output = subprocess.check_output(
                [
                    "tasklist",
                    "/FO",
                    "CSV",
                    "/NH",
                ],
                text=True,
                encoding="utf-8",
                errors="ignore",
                creationflags=(
                    subprocess.CREATE_NO_WINDOW
                ),
            )

            for line in output.splitlines():
                parts = re.findall(
                    r'"([^"]*)"',
                    line,
                )

                if len(parts) >= 2:
                    processes.append(
                        {
                            "name": parts[0],
                            "pid": parts[1],
                        }
                    )

        except Exception:
            pass

        return processes

    # ==========================================================
    # ACTIVE PROCESS NAMES
    # ==========================================================

    def _get_running_process_names(self) -> set[str]:

        names: set[str] = set()

        for process in self._get_process_list():
            name = self._clean_process_name(
                process.get("name", "")
            )

            if name:
                names.add(name)

        return names

    # ==========================================================
    # PROCESS NAME RESOLUTION
    # ==========================================================

    def _resolve_process_name(
        self,
        target: str,
    ) -> str:

        original = str(target or "").strip()

        if not original:
            return ""

        direct_process = self._clean_process_name(
            original
        )

        if direct_process.endswith(".exe"):
            return direct_process

        cleaned = self._clean_text(
            original
        )

        normalized = self.normalize_app_name(
            original
        )

        normalized_clean = self._clean_text(
            normalized
        )

        process = self.PROCESS_ALIASES.get(
            normalized_clean
        )

        if process:
            return process

        process = self.PROCESS_ALIASES.get(
            cleaned
        )

        if process:
            return process

        best_process = ""
        best_score = 0.0

        for alias, executable in self.PROCESS_ALIASES.items():
            if not alias:
                continue

            score = SequenceMatcher(
                None,
                cleaned,
                alias,
            ).ratio()

            if cleaned in alias:
                score = max(score, 0.86)

            if alias in cleaned:
                score = max(score, 0.84)

            if score > best_score:
                best_score = score
                best_process = executable

        if (
            best_process
            and best_score >= self.PROCESS_FUZZY_THRESHOLD
        ):
            self.logger.info(
                "Fuzzy process match: %s -> %s (%.2f)",
                original,
                best_process,
                best_score,
            )

            return best_process

        compact = re.sub(
            r"\s+",
            "",
            cleaned,
        )

        if compact.endswith(".exe"):
            return compact

        return f"{compact}.exe"

    # ==========================================================
    # CHECK PROCESS RUNNING
    # ==========================================================

    def _is_process_running(
        self,
        process_name: str,
    ) -> bool:

        target = self._clean_process_name(
            process_name
        )

        if not target:
            return False

        running = self._get_running_process_names()

        return target in running

    # ==========================================================
    # CLOSE APPLICATION
    # ==========================================================

    def close_app(
        self,
        target: str,
    ) -> dict[str, Any]:

        original = str(target or "").strip()

        if not original:
            return {
                "success": False,
                "action": "close",
                "target": "",
                "error_type": "missing_target",
            }

        process_name = (
            self._resolve_process_name(
                original
            )
        )

        self.logger.info(
            "Closing application: %s -> %s",
            original,
            process_name,
        )

        if not process_name:
            return {
                "success": False,
                "action": "close",
                "target": original,
                "error_type": "process_not_resolved",
            }

        try:
            result = subprocess.run(
                [
                    "taskkill",
                    "/IM",
                    process_name,
                    "/F",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                creationflags=(
                    subprocess.CREATE_NO_WINDOW
                ),
            )

            if result.returncode == 0:
                self.touch_activity()

                return {
                    "success": True,
                    "action": "close",
                    "target": original,
                    "process": process_name,
                }

            return {
                "success": False,
                "action": "close",
                "target": original,
                "process": process_name,
                "error_type": "process_not_running",
                "stderr": result.stderr.strip(),
            }

        except Exception as exc:
            return {
                "success": False,
                "action": "close",
                "target": original,
                "process": process_name,
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    # ==========================================================
    # MINIMIZE APPLICATION
    # ==========================================================

    def minimize_app(
        self,
        target: str,
    ) -> dict[str, Any]:

        original = str(target or "").strip()

        if not original:
            return {
                "success": False,
                "action": "minimize",
                "target": "",
                "error_type": "missing_target",
            }

        process_name = (
            self._resolve_process_name(
                original
            )
        )

        process_name = self._clean_process_name(
            process_name
        )

        self.logger.info(
            "Minimizing application: %s -> %s",
            original,
            process_name,
        )

        if not process_name:
            return {
                "success": False,
                "action": "minimize",
                "target": original,
                "error_type": "process_not_resolved",
            }

        if not self._is_process_running(
            process_name
        ):
            return {
                "success": False,
                "action": "minimize",
                "target": original,
                "process": process_name,
                "error_type": "process_not_running",
            }

        try:
            user32 = ctypes.WinDLL(
                "user32",
                use_last_error=True,
            )

            SW_MINIMIZE = 6
            minimized = 0

            pid_to_process: dict[int, str] = {}

            for process in self._get_process_list():
                try:
                    pid = int(
                        str(
                            process.get(
                                "pid",
                                "0",
                            )
                        ).strip()
                    )
                except (
                    ValueError,
                    TypeError,
                ):
                    continue

                name = self._clean_process_name(
                    process.get(
                        "name",
                        "",
                    )
                )

                if pid > 0 and name:
                    pid_to_process[pid] = name

            target_process = process_name

            EnumWindowsProc = ctypes.WINFUNCTYPE(
                ctypes.c_bool,
                ctypes.c_void_p,
                ctypes.c_void_p,
            )

            def enum_callback(
                hwnd: int,
                _lparam: int,
            ) -> bool:

                nonlocal minimized

                try:
                    if not user32.IsWindowVisible(hwnd):
                        return True

                    pid = ctypes.c_ulong()

                    user32.GetWindowThreadProcessId(
                        hwnd,
                        ctypes.byref(pid),
                    )

                    current_pid = int(
                        pid.value
                    )

                    if current_pid <= 0:
                        return True

                    current_process = (
                        pid_to_process.get(
                            current_pid,
                            "",
                        )
                    )

                    if current_process != target_process:
                        return True

                    user32.ShowWindow(
                        hwnd,
                        SW_MINIMIZE,
                    )

                    minimized += 1

                except Exception:
                    pass

                return True

            callback = EnumWindowsProc(
                enum_callback
            )

            user32.EnumWindows(
                callback,
                0,
            )

            if minimized > 0:
                self.touch_activity()

                return {
                    "success": True,
                    "action": "minimize",
                    "target": original,
                    "process": process_name,
                    "windows": minimized,
                }

            return {
                "success": False,
                "action": "minimize",
                "target": original,
                "process": process_name,
                "error_type": "window_not_found",
            }

        except Exception as exc:
            return {
                "success": False,
                "action": "minimize",
                "target": original,
                "process": process_name,
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    # ==========================================================
    # SHUTDOWN
    # ==========================================================

    def shutdown(self) -> dict[str, Any]:

        self.logger.warning(
            "Shutdown requested."
        )

        # Telegram offline FIRST — Windows may kill the process
        # before main()'s finally block can run.
        self._notify_telegram_offline("PC shutdown")

        try:
            subprocess.Popen(
                [
                    "shutdown",
                    "/s",
                    "/t",
                    "8",
                    "/f",
                ],
                shell=False,
                creationflags=(
                    subprocess.CREATE_NO_WINDOW
                ),
            )

            return {
                "success": True,
                "action": "shutdown",
                "delay": 8,
            }

        except Exception as exc:
            return {
                "success": False,
                "action": "shutdown",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    # ==========================================================
    # RESTART
    # ==========================================================

    def restart(self) -> dict[str, Any]:

        self.logger.warning(
            "Restart requested."
        )

        self._notify_telegram_offline("PC restart")

        try:
            subprocess.Popen(
                [
                    "shutdown",
                    "/r",
                    "/t",
                    "8",
                    "/f",
                ],
                shell=False,
                creationflags=(
                    subprocess.CREATE_NO_WINDOW
                ),
            )

            return {
                "success": True,
                "action": "restart",
                "delay": 8,
            }

        except Exception as exc:
            return {
                "success": False,
                "action": "restart",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    # ==========================================================
    # SLEEP
    # ==========================================================

    def sleep(self) -> dict[str, Any]:
        """
        Put Windows into sleep mode.

        SetSuspendState requires SeShutdownPrivilege.
        """

        self.logger.info(
            "Sleep requested."
        )

        self._notify_telegram_offline("PC sleep")

        try:
            privilege_enabled = (
                self._enable_shutdown_privilege()
            )

            if not privilege_enabled:
                return {
                    "success": False,
                    "action": "sleep",
                    "error_type": "shutdown_privilege_failed",
                    "error": (
                        "Unable to enable "
                        "SeShutdownPrivilege."
                    ),
                }

            powrprof = ctypes.WinDLL(
                "powrprof",
                use_last_error=True,
            )

            set_suspend_state = (
                powrprof.SetSuspendState
            )

            set_suspend_state.argtypes = [
                ctypes.c_bool,
                ctypes.c_bool,
                ctypes.c_bool,
            ]

            set_suspend_state.restype = ctypes.c_bool

            ctypes.set_last_error(0)

            result = set_suspend_state(
                False,  # Hibernate = False
                True,   # ForceCritical = True
                False,  # DisableWakeEvent = False
            )

            if result:
                self.logger.info(
                    "Windows sleep command succeeded."
                )

                return {
                    "success": True,
                    "action": "sleep",
                }

            error_code = ctypes.get_last_error()

            self.logger.warning(
                "SetSuspendState failed. "
                "Win32 error: %s",
                error_code,
            )

            return {
                "success": False,
                "action": "sleep",
                "error_type": "sleep_failed",
                "win_error": error_code,
            }

        except Exception as exc:
            self.logger.exception(
                "Sleep operation failed: %s",
                exc,
            )

            return {
                "success": False,
                "action": "sleep",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    # ==========================================================
    # LOCK WINDOWS
    # ==========================================================

    def lock_pc(self) -> dict[str, Any]:
        """
        Lock the currently logged-in Windows workstation.

        Returns the actual Win32 error code when Windows
        rejects the request.
        """

        self.logger.info(
            "Windows lock requested."
        )

        try:
            user32 = ctypes.WinDLL(
                "user32",
                use_last_error=True,
            )

            lock_workstation = (
                user32.LockWorkStation
            )

            lock_workstation.argtypes = []
            lock_workstation.restype = ctypes.c_bool

            ctypes.set_last_error(0)

            result = lock_workstation()

            if result:
                self.logger.info(
                    "Windows LockWorkStation call succeeded."
                )

                return {
                    "success": True,
                    "action": "lock_pc",
                }

            error_code = ctypes.get_last_error()

            self.logger.warning(
                "LockWorkStation failed. "
                "Win32 error: %s",
                error_code,
            )

            return {
                "success": False,
                "action": "lock_pc",
                "error_type": "lock_failed",
                "win_error": error_code,
            }

        except Exception as exc:
            self.logger.exception(
                "Windows lock operation failed: %s",
                exc,
            )

            return {
                "success": False,
                "action": "lock_pc",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    # ==========================================================
    # SIGN OUT
    # ==========================================================

    def sign_out(self) -> dict[str, Any]:

        self.logger.warning(
            "Windows sign-out requested."
        )

        try:
            subprocess.Popen(
                [
                    "shutdown",
                    "/l",
                ],
                shell=False,
                creationflags=(
                    subprocess.CREATE_NO_WINDOW
                ),
            )

            return {
                "success": True,
                "action": "sign_out",
            }

        except Exception as exc:
            return {
                "success": False,
                "action": "sign_out",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    # ==========================================================
    # SYSTEM STATUS
    # ==========================================================

    def get_status(self) -> dict[str, Any]:

        try:
            import psutil

            system_drive = os.environ.get(
                "SystemDrive",
                "C:",
            )

            disk_path = f"{system_drive}\\"

            return {
                "cpu_percent": psutil.cpu_percent(
                    interval=0.1
                ),
                "memory_percent": (
                    psutil.virtual_memory().percent
                ),
                "disk_percent": (
                    psutil.disk_usage(
                        disk_path
                    ).percent
                ),
                "jarvis_idle_seconds": (
                    round(
                        self.get_idle_seconds(),
                        1,
                    )
                ),
                "jarvis_idle_timeout": (
                    self._idle_timeout
                ),
            }

        except Exception as exc:
            return {
                "error": str(exc),
            }

    # ==========================================================
    # CLEANUP
    # ==========================================================

    def _notify_telegram_offline(self, reason: str) -> None:
        """Best-effort offline Telegram message before power actions.

        Uses TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID from env so this
        works even when TelegramBridge is already stopping.
        """
        try:
            token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
            chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
            if not token or not chat_id:
                return

            from datetime import datetime

            import requests

            now = datetime.now().strftime("%d %b %Y, %I:%M %p")
            text = (
                "🔴 <b>JARVIS Offline</b>\n\n"
                "বস, আমি অফলাইন হয়ে গেছি।\n"
                f"<b>Time:</b> {now}\n"
                f"<b>PC:</b> Offline\n"
                f"<b>Reason:</b> {reason}\n\n"
                "এখন Telegram কমান্ড PC তে পৌঁছাবে না।\n"
                "JARVIS আবার চালু হলে 🟢 Online মেসেজ পাবেন।"
            )
            requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "parse_mode": "HTML",
                },
                timeout=8,
            )
            self.logger.info(
                "Telegram offline notify sent (%s).", reason
            )
        except Exception as exc:
            self.logger.warning(
                "Telegram offline notify failed: %s", exc
            )

    def shutdown_controller(self) -> None:
        """
        Stop controller background workers.
        """

        self.stop_idle_monitor()

        self.logger.info(
            "PCController shutdown complete."
        )

    def __del__(self) -> None:
        try:
            self._idle_monitor_running = False
        except Exception:
            pass