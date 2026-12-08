from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional


class ApplicationManager:
    """
    Windows Application Manager for JARVIS.

    Responsibilities
    ----------------
    - Discover installed Windows applications
    - Resolve application names to executable paths
    - Resolve aliases such as:
        Chrome
        Google Chrome
        Notepad
        VS Code
        VLC
        Discord
        Spotify
        etc.
    - Detect running applications
    - Open applications
    - Close applications
    - Minimize applications
    - Work with executable names and friendly application names
    - Avoid the common:
        "notepad.exe" -> "notepad exe"
      process-resolution bug

    This class is deterministic.
    It does NOT use AI for application execution.
    """

    # ==========================================================
    # COMMON APPLICATION ALIASES
    # ==========================================================

    ALIASES: dict[str, str] = {
        # Browsers
        "chrome": "google chrome",
        "google chrome": "google chrome",

        "edge": "microsoft edge",
        "microsoft edge": "microsoft edge",
        "ms edge": "microsoft edge",

        "firefox": "mozilla firefox",
        "mozilla firefox": "mozilla firefox",

        # Windows
        "notepad": "notepad",
        "নোটপ্যাড": "notepad",
        "নোট প্যাড": "notepad",

        "calculator": "calculator",
        "calc": "calculator",
        "ক্যালকুলেটর": "calculator",

        "paint": "paint",
        "mspaint": "paint",
        "পেইন্ট": "paint",

        "file explorer": "file explorer",
        "explorer": "file explorer",
        "ফাইল এক্সপ্লোর": "file explorer",
        "ফাইল এক্সপ্লোরার": "file explorer",
        "এক্সপ্লোরার": "file explorer",

        "task manager": "task manager",
        "taskmgr": "task manager",
        "টাস্ক ম্যানেজার": "task manager",

        "cmd": "command prompt",
        "command prompt": "command prompt",

        "powershell": "powershell",

        # Development
        "vs code": "visual studio code",
        "vscode": "visual studio code",
        "visual studio code": "visual studio code",

        "ভিএস কোড": "visual studio code",
        "ভিএসকোড": "visual studio code",
        "ভিজুয়াল স্টুডিও কোড": "visual studio code",
        "ভিজুয়াল স্টুডিও কোড": "visual studio code",

        "visual studio": "visual studio",
        "ভিজুয়াল স্টুডিও": "visual studio",
        "ভিজুয়াল স্টুডিও": "visual studio",

        # Microsoft Office
        "word": "microsoft word",
        "microsoft word": "microsoft word",
        "ওয়ার্ড": "microsoft word",
        "ওয়ার্ড": "microsoft word",

        "excel": "microsoft excel",
        "microsoft excel": "microsoft excel",
        "এক্সেল": "microsoft excel",

        "powerpoint": "microsoft powerpoint",
        "microsoft powerpoint": "microsoft powerpoint",
        "পাওয়ারপয়েন্ট": "microsoft powerpoint",
        "পাওয়ারপয়েন্ট": "microsoft powerpoint",

        # Media
        "vlc": "vlc",
        "vlc player": "vlc",
        "ভিএলসি": "vlc",
        "ভিএলসি প্লেয়ার": "vlc",
        "ভিএলসি প্লেয়ার": "vlc",

        "spotify": "spotify",
        "স্পটিফাই": "spotify",

        "discord": "discord",
        "ডিসকর্ড": "discord",

        "telegram": "telegram",
        "টেলিগ্রাম": "telegram",

        "steam": "steam",
        "স্টিম": "steam",
    }

    # ==========================================================
    # KNOWN EXECUTABLES
    # ==========================================================

    EXECUTABLES: dict[str, str] = {
        "notepad": "notepad.exe",
        "calculator": "calc.exe",
        "calc": "calc.exe",
        "paint": "mspaint.exe",

        "command prompt": "cmd.exe",
        "cmd": "cmd.exe",

        "powershell": "powershell.exe",

        "task manager": "taskmgr.exe",

        "file explorer": "explorer.exe",
        "explorer": "explorer.exe",

        "google chrome": "chrome.exe",
        "chrome": "chrome.exe",

        "microsoft edge": "msedge.exe",
        "edge": "msedge.exe",

        "mozilla firefox": "firefox.exe",
        "firefox": "firefox.exe",

        "visual studio code": "Code.exe",
        "vscode": "Code.exe",
        "vs code": "Code.exe",

        "visual studio": "devenv.exe",

        "microsoft word": "WINWORD.EXE",
        "word": "WINWORD.EXE",

        "microsoft excel": "EXCEL.EXE",
        "excel": "EXCEL.EXE",

        "microsoft powerpoint": "POWERPNT.EXE",
        "powerpoint": "POWERPNT.EXE",

        "vlc": "vlc.exe",
        "discord": "Discord.exe",
        "spotify": "Spotify.exe",
        "telegram": "Telegram.exe",
        "steam": "steam.exe",
    }

    # ==========================================================
    # PROCESS NAMES
    # ==========================================================

    PROCESS_NAMES: dict[str, tuple[str, ...]] = {
        "google chrome": (
            "chrome.exe",
        ),

        "microsoft edge": (
            "msedge.exe",
        ),

        "mozilla firefox": (
            "firefox.exe",
        ),

        "notepad": (
            "notepad.exe",
        ),

        "calculator": (
            "calculatorapp.exe",
            "applicationframehost.exe",
            "calc.exe",
        ),

        "paint": (
            "mspaint.exe",
        ),

        "visual studio code": (
            "code.exe",
        ),

        "visual studio": (
            "devenv.exe",
        ),

        "file explorer": (
            "explorer.exe",
        ),

        "task manager": (
            "taskmgr.exe",
        ),

        "command prompt": (
            "cmd.exe",
        ),

        "powershell": (
            "powershell.exe",
            "pwsh.exe",
        ),

        "microsoft word": (
            "winword.exe",
        ),

        "microsoft excel": (
            "excel.exe",
        ),

        "microsoft powerpoint": (
            "powerpnt.exe",
        ),

        "vlc": (
            "vlc.exe",
        ),

        "discord": (
            "discord.exe",
        ),

        "spotify": (
            "spotify.exe",
        ),

        "telegram": (
            "telegram.exe",
        ),

        "steam": (
            "steam.exe",
        ),
    }

    # ==========================================================
    # INIT
    # ==========================================================

    def __init__(self) -> None:
        self._application_index: dict[str, str] = {}
        self._index_built = False

    # ==========================================================
    # TEXT NORMALIZATION
    # ==========================================================

    @staticmethod
    def _clean_text(value: Any) -> str:
        text = str(value or "").strip().lower()

        if not text:
            return ""

        # IMPORTANT:
        # Never convert "." inside executable names into spaces.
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

    # ==========================================================
    # EXECUTABLE NORMALIZATION
    # ==========================================================

    @staticmethod
    def _normalize_executable(value: Any) -> str:
        """
        Normalize executable names safely.

        Correct:
            notepad.exe -> notepad.exe
            chrome.exe -> chrome.exe
            Code.exe -> code.exe

        NEVER:
            notepad.exe -> notepad exe
        """

        text = str(value or "").strip()

        if not text:
            return ""

        text = text.strip('"').strip("'")

        # Remove accidental path quotes.
        text = text.replace("/", "\\")

        # If it is a full path, keep the filename when appropriate.
        if "\\" in text:
            text = Path(text).name

        text = text.strip()

        if not text:
            return ""

        if "." not in text:
            text = f"{text}.exe"

        return text.lower()

    # ==========================================================
    # CANONICAL NAME
    # ==========================================================

    def canonical_name(self, target: str) -> str:
        raw = self._clean_text(target)

        if not raw:
            return ""

        executable = self._normalize_executable(raw)

        # Reverse executable lookup.
        for name, exe in self.EXECUTABLES.items():
            if self._normalize_executable(exe) == executable:
                return name

        alias = self.ALIASES.get(raw)

        if alias:
            return alias

        return raw

    # ==========================================================
    # INDEX KEY
    # ==========================================================

    @staticmethod
    def _index_key(name: str) -> str:
        text = str(name or "").strip().lower()

        text = re.sub(
            r"\.exe$",
            "",
            text,
            flags=re.IGNORECASE,
        )

        text = re.sub(
            r"[^a-z0-9\u0980-\u09ff]+",
            " ",
            text,
        )

        text = re.sub(
            r"\s+",
            " ",
            text,
        )

        return text.strip()

    # ==========================================================
    # WINDOWS START MENU LOCATIONS
    # ==========================================================

    def _start_menu_locations(self) -> list[Path]:
        locations: list[Path] = []

        appdata = os.environ.get("APPDATA")
        programdata = os.environ.get("PROGRAMDATA")

        if appdata:
            locations.append(
                Path(appdata)
                / "Microsoft"
                / "Windows"
                / "Start Menu"
                / "Programs"
            )

        if programdata:
            locations.append(
                Path(programdata)
                / "Microsoft"
                / "Windows"
                / "Start Menu"
                / "Programs"
            )

        return [
            path
            for path in locations
            if path.exists()
        ]

    # ==========================================================
    # DISCOVER START MENU APPLICATIONS
    # ==========================================================

    def _discover_start_menu(self) -> None:
        """
        Discover .lnk and executable applications.

        .lnk files are resolved through PowerShell/WScript
        when possible.
        """

        for root in self._start_menu_locations():
            try:
                for item in root.rglob("*"):
                    try:
                        if item.is_dir():
                            continue

                        suffix = item.suffix.lower()

                        if suffix not in {
                            ".exe",
                            ".lnk",
                        }:
                            continue

                        name = item.stem.strip()

                        if not name:
                            continue

                        if suffix == ".exe":
                            executable = str(item)

                        else:
                            executable = self._resolve_shortcut(
                                item
                            )

                        if not executable:
                            continue

                        key = self._index_key(name)

                        if key and key not in self._application_index:
                            self._application_index[key] = executable

                    except Exception:
                        continue

            except Exception:
                continue

    # ==========================================================
    # RESOLVE SHORTCUT
    # ==========================================================

    def _resolve_shortcut(
        self,
        shortcut: Path,
    ) -> str:
        """
        Resolve Windows .lnk target.

        Uses PowerShell only for discovery.
        """

        try:
            escaped = str(shortcut).replace(
                "'",
                "''",
            )

            command = (
                "$s=(New-Object -ComObject WScript.Shell)"
                f".CreateShortcut('{escaped}');"
                "$s.TargetPath"
            )

            result = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    command,
                ],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=(
                    getattr(
                        subprocess,
                        "CREATE_NO_WINDOW",
                        0,
                    )
                ),
            )

            target = result.stdout.strip()

            if target:
                return target

        except Exception:
            pass

        return ""

    # ==========================================================
    # BUILD INDEX
    # ==========================================================

    def build_index(
        self,
        force: bool = False,
    ) -> dict[str, str]:
        if self._index_built and not force:
            return dict(self._application_index)

        self._application_index.clear()

        # ------------------------------------------------------
        # Known executables first
        # ------------------------------------------------------

        for name, executable in self.EXECUTABLES.items():
            resolved = shutil.which(
                executable
            )

            if resolved:
                self._application_index[
                    self._index_key(name)
                ] = resolved

        # ------------------------------------------------------
        # Start Menu discovery
        # ------------------------------------------------------

        self._discover_start_menu()

        self._index_built = True

        return dict(self._application_index)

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

        canonical = self.canonical_name(target)

        # ------------------------------------------------------
        # Direct executable
        # ------------------------------------------------------

        executable = self._normalize_executable(
            target
        )

        if executable:
            direct = shutil.which(
                executable
            )

            if direct:
                return direct

        # ------------------------------------------------------
        # Known executable
        # ------------------------------------------------------

        known_executable = self.EXECUTABLES.get(
            canonical
        )

        if known_executable:
            direct = shutil.which(
                known_executable
            )

            if direct:
                return direct

        # ------------------------------------------------------
        # Application index
        # ------------------------------------------------------

        self.build_index()

        key = self._index_key(canonical)

        if key in self._application_index:
            return self._application_index[key]

        # ------------------------------------------------------
        # Try target itself
        # ------------------------------------------------------

        direct = shutil.which(target)

        if direct:
            return direct

        return None

    # ==========================================================
    # GET EXECUTABLE NAME
    # ==========================================================

    def get_process_names(
        self,
        target: str,
    ) -> tuple[str, ...]:
        canonical = self.canonical_name(target)

        known = self.PROCESS_NAMES.get(
            canonical
        )

        if known:
            return tuple(
                self._normalize_executable(item)
                for item in known
            )

        executable = self._normalize_executable(
            target
        )

        if executable:
            return (
                executable,
            )

        return ()

    # ==========================================================
    # RUNNING PROCESSES
    # ==========================================================

    def _running_processes(self) -> list[dict[str, str]]:
        """
        Return currently running processes using tasklist.
        """

        try:
            result = subprocess.run(
                [
                    "tasklist",
                    "/FO",
                    "CSV",
                    "/NH",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=5,
                creationflags=(
                    getattr(
                        subprocess,
                        "CREATE_NO_WINDOW",
                        0,
                    )
                ),
            )

            processes: list[dict[str, str]] = []

            for line in result.stdout.splitlines():
                line = line.strip()

                if not line:
                    continue

                parts = [
                    part.strip('"')
                    for part in re.findall(
                        r'"([^"]*)"',
                        line,
                    )
                ]

                if len(parts) < 2:
                    continue

                processes.append(
                    {
                        "name": parts[0].lower(),
                        "pid": parts[1],
                    }
                )

            return processes

        except Exception:
            return []

    # ==========================================================
    # FIND RUNNING PROCESS
    # ==========================================================

    def find_running_processes(
        self,
        target: str,
    ) -> list[int]:
        expected = {
            self._normalize_executable(name)
            for name in self.get_process_names(target)
        }

        if not expected:
            return []

        found: list[int] = []

        for process in self._running_processes():
            name = self._normalize_executable(
                process.get("name", "")
            )

            if name in expected:
                try:
                    found.append(
                        int(process["pid"])
                    )
                except (TypeError, ValueError):
                    continue

        return found

    # ==========================================================
    # IS RUNNING
    # ==========================================================

    def is_running(
        self,
        target: str,
    ) -> bool:
        return bool(
            self.find_running_processes(target)
        )

    # ==========================================================
    # OPEN APPLICATION
    # ==========================================================

    def open_application(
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

        canonical = self.canonical_name(
            original
        )

        # ------------------------------------------------------
        # Direct known executable
        # ------------------------------------------------------

        executable = self.EXECUTABLES.get(
            canonical
        )

        if executable:
            path = shutil.which(
                executable
            )

            if path:
                try:
                    process = subprocess.Popen(
                        [path],
                        shell=False,
                    )

                    return {
                        "success": True,
                        "action": "open",
                        "target": canonical,
                        "executable": path,
                        "pid": process.pid,
                    }

                except Exception as exc:
                    return {
                        "success": False,
                        "action": "open",
                        "target": canonical,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    }

        # ------------------------------------------------------
        # Indexed application
        # ------------------------------------------------------

        path = self.find_application(
            original
        )

        if path:
            try:
                process = subprocess.Popen(
                    [path],
                    shell=False,
                )

                return {
                    "success": True,
                    "action": "open",
                    "target": canonical,
                    "executable": path,
                    "pid": process.pid,
                }

            except Exception as exc:
                return {
                    "success": False,
                    "action": "open",
                    "target": canonical,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }

        # ------------------------------------------------------
        # Windows shell fallback
        # ------------------------------------------------------

        try:
            process = subprocess.Popen(
                ["cmd", "/c", "start", "", original],
                shell=False,
            )

            return {
                "success": True,
                "action": "open",
                "target": original,
                "pid": process.pid,
                "fallback": True,
            }

        except Exception as exc:
            return {
                "success": False,
                "action": "open",
                "target": original,
                "error_type": "application_not_found",
                "error": str(exc),
            }

    # ==========================================================
    # CLOSE APPLICATION
    # ==========================================================

    def close_application(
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

        canonical = self.canonical_name(
            original
        )

        processes = self.find_running_processes(
            canonical
        )

        if not processes:
            return {
                "success": False,
                "action": "close",
                "target": canonical,
                "error_type": "application_not_running",
            }

        closed = 0

        for pid in processes:
            try:
                subprocess.run(
                    [
                        "taskkill",
                        "/PID",
                        str(pid),
                        "/T",
                        "/F",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    creationflags=(
                        getattr(
                            subprocess,
                            "CREATE_NO_WINDOW",
                            0,
                        )
                    ),
                )

                closed += 1

            except Exception:
                continue

        return {
            "success": closed > 0,
            "action": "close",
            "target": canonical,
            "pids": processes,
            "closed_count": closed,
            "error_type": (
                None
                if closed > 0
                else "close_failed"
            ),
        }

    # ==========================================================
    # WINDOW ENUMERATION
    # ==========================================================

    @staticmethod
    def _get_window_pids() -> list[tuple[int, int]]:
        """
        Return (hwnd, pid) for visible top-level windows.
        """

        results: list[tuple[int, int]] = []

        if os.name != "nt":
            return results

        user32 = ctypes.windll.user32

        EnumWindowsProc = ctypes.WINFUNCTYPE(
            ctypes.c_bool,
            ctypes.c_void_p,
            ctypes.c_void_p,
        )

        def callback(
            hwnd: int,
            _lparam: int,
        ) -> bool:
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True

                pid = ctypes.c_ulong()

                user32.GetWindowThreadProcessId(
                    hwnd,
                    ctypes.byref(pid),
                )

                if pid.value:
                    results.append(
                        (
                            int(hwnd),
                            int(pid.value),
                        )
                    )

            except Exception:
                pass

            return True

        callback_ref = EnumWindowsProc(
            callback
        )

        user32.EnumWindows(
            callback_ref,
            0,
        )

        return results

    # ==========================================================
    # MINIMIZE APPLICATION
    # ==========================================================

    def minimize_application(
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

        canonical = self.canonical_name(
            original
        )

        processes = self.find_running_processes(
            canonical
        )

        if not processes:
            return {
                "success": False,
                "action": "minimize",
                "target": canonical,
                "error_type": "application_not_running",
            }

        if os.name != "nt":
            return {
                "success": False,
                "action": "minimize",
                "target": canonical,
                "error_type": "windows_only",
            }

        user32 = ctypes.windll.user32

        SW_MINIMIZE = 6

        process_set = set(processes)

        minimized = 0

        for hwnd, pid in self._get_window_pids():
            if pid not in process_set:
                continue

            try:
                user32.ShowWindow(
                    hwnd,
                    SW_MINIMIZE,
                )
                minimized += 1

            except Exception:
                continue

        return {
            "success": minimized > 0,
            "action": "minimize",
            "target": canonical,
            "pids": processes,
            "minimized_windows": minimized,
            "error_type": (
                None
                if minimized > 0
                else "window_not_found"
            ),
        }

    # ==========================================================
    # PUBLIC COMPATIBILITY METHODS
    # ==========================================================

    def open_app(
        self,
        target: str,
    ) -> dict[str, Any]:
        return self.open_application(
            target
        )

    def close_app(
        self,
        target: str,
    ) -> dict[str, Any]:
        return self.close_application(
            target
        )

    def minimize_app(
        self,
        target: str,
    ) -> dict[str, Any]:
        return self.minimize_application(
            target
        )

    # ==========================================================
    # REFRESH
    # ==========================================================

    def refresh(self) -> dict[str, str]:
        self._index_built = False

        return self.build_index(
            force=True
        )

    # ==========================================================
    # DEBUG INFORMATION
    # ==========================================================

    def get_application_info(
        self,
        target: str,
    ) -> dict[str, Any]:
        canonical = self.canonical_name(
            target
        )

        executable = self.find_application(
            canonical
        )

        processes = self.find_running_processes(
            canonical
        )

        return {
            "target": target,
            "canonical": canonical,
            "executable": executable,
            "process_names": list(
                self.get_process_names(
                    canonical
                )
            ),
            "running": bool(processes),
            "pids": processes,
        }