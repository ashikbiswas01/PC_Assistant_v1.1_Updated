from __future__ import annotations

import concurrent.futures
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Optional

from core.logger import get_logger

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options as ChromeOptions
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.common.exceptions import (
        WebDriverException,
        TimeoutException,
        NoSuchElementException,
        StaleElementReferenceException,
        ElementClickInterceptedException,
    )

    _SELENIUM_IMPORT_ERROR: Optional[Exception] = None
except Exception as _exc:  # pragma: no cover
    _SELENIUM_IMPORT_ERROR = _exc


class YouTubeController:
    """
    Persistent, real-browser YouTube controller for JARVIS.

    Session architecture
    --------------------
    JARVIS owns one persistent Chrome profile and one fixed Chrome DevTools
    Protocol (CDP) port. The default profile is:

        <JARVIS1>\\data\\youtube_chrome_profile

    This is intentionally NOT the user's ordinary Chrome "User Data" folder.
    A normal Chrome window and the JARVIS Chrome window can therefore run at
    the same time without fighting over the same profile lock.

    The profile is persistent, not temporary. The first time JARVIS starts
    this browser, sign into YouTube once. Cookies/session state remain in the
    JARVIS profile for later launches.

    Lifecycle
    ---------
    1. "open YouTube" starts Chrome directly with the JARVIS profile and CDP.
    2. JARVIS verifies that the CDP endpoint is actually reachable before
       claiming success.
    3. Search/play/etc. attach to that same browser through CDP.
    4. Subsequent commands reuse the same Selenium driver and browser window.
    5. A manually closed JARVIS Chrome is automatically detected and relaunched.
    6. No --disable-blink-features=AutomationControlled flag is used.
    """

    YOUTUBE_HOME = "https://www.youtube.com/"

    MAX_SEARCH_RESULTS = 8
    MAX_SUGGESTION_RESULTS = 8

    _AD_SKIP_BUTTON_SELECTORS = (
        "button.ytp-skip-ad-button",
        "button.ytp-ad-skip-button",
        "button.ytp-ad-skip-button-modern",
        ".ytp-ad-skip-button-container button",
        ".ytp-ad-skip-button-slot button",
    )

    STATE_IDLE = "IDLE"
    STATE_YOUTUBE_HOME = "YOUTUBE_HOME"
    STATE_SEARCH_RESULTS = "SEARCH_RESULTS"
    STATE_WATCH_PAGE = "WATCH_PAGE"
    STATE_ERROR = "ERROR"

    _WAIT_SHORT = 4
    _WAIT_MEDIUM = 10
    _WAIT_LONG = 15
    _WAIT_CONSENT = 2

    def __init__(
        self,
        chrome_binary_path: Optional[str] = None,
        profile_dir: Optional[str] = None,
    ) -> None:
        self.logger = get_logger("YouTubeController")

        if _SELENIUM_IMPORT_ERROR is not None:
            raise RuntimeError(
                "YouTubeController requires the 'selenium' package. "
                "Run: pip install selenium "
                f"(original import error: {_SELENIUM_IMPORT_ERROR})"
            )

        self._chrome_binary_path = (
            chrome_binary_path
            or os.environ.get("JARVIS_CHROME_PATH")
            or None
        )

        # ---------------------------------------------------------------
        # PERSISTENT JARVIS-OWNED PROFILE
        # ---------------------------------------------------------------
        # Default:
        #   E:\JARVIS1\data\youtube_chrome_profile
        #
        # This solves the old architecture problem where JARVIS tried to
        # drive the user's normal Chrome "User Data" directory while a
        # separate normal Chrome process was also using that same profile.
        #
        # An explicit profile_dir or JARVIS_CHROME_PROFILE_DIR override is
        # still supported. The default remains isolated and persistent.
        project_root = os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))
        )
        default_profile_dir = os.path.join(
            project_root,
            "data",
            "youtube_chrome_profile",
        )

        self._profile_dir = (
            profile_dir
            or os.environ.get("JARVIS_CHROME_PROFILE_DIR")
            or default_profile_dir
        )
        self._profile_name = (
            os.environ.get("JARVIS_CHROME_PROFILE_NAME")
            or "Default"
        )

        # Fixed CDP endpoint used by the JARVIS-owned browser.
        self._debug_port = int(
            os.environ.get("JARVIS_CHROME_DEBUG_PORT", "9223")
        )

        # 8 seconds is normally enough to make the browser debugger
        # reachable; keep commands responsive when Chrome is broken.
        self._cdp_start_timeout = float(
            os.environ.get("JARVIS_CHROME_CDP_TIMEOUT", "8")
        )

        self._launch_timeout_seconds = float(
            os.environ.get("JARVIS_CHROME_LAUNCH_TIMEOUT", "15")
        )

        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="jarvis-yt-chrome",
        )
        self._session_lock = threading.RLock()

        self._driver: Optional["webdriver.Chrome"] = None
        self._driver_attached = False

        self.last_query: str = ""
        self.last_url: str = ""

        self.active: bool = False
        self.last_search_url: str = ""

        self.last_search_results: list[dict[str, Any]] = []
        self.current_index: Optional[int] = None
        self.last_action: str = ""
        self.last_results_source: str = "search"

        self.last_suggestion_results: list[dict[str, Any]] = []
        self.last_suggestion_source_video_id: str = ""

        self._is_playing: Optional[bool] = None
        self._is_muted: bool = False

        # True when controlling Boss's own browser window (not Selenium).
        self._native_mode: bool = False

        self.page_state: str = self.STATE_IDLE

        os.makedirs(self._profile_dir, exist_ok=True)

        self.logger.info(
            "YouTube controller initialized (persistent Selenium engine)."
        )
        self.logger.info(
            "[YouTube] Persistent JARVIS Chrome profile: %s (profile=%s, CDP=%s)",
            self._profile_dir,
            self._profile_name,
            self._debug_port,
        )
        self.logger.info(
            "[YouTube] Native window control enabled "
            "(user-opened YouTube in Chrome/Edge can be controlled)."
        )

    # ==========================================================
    # RESULT
    # ==========================================================

    @staticmethod
    def _result(success: bool, action: str, **kwargs: Any) -> dict[str, Any]:
        result: dict[str, Any] = {
            "success": bool(success),
            "action": action,
            "source": "youtube",
            "handled": True,
        }
        result.update(kwargs)
        return result

    def _remember_action(self, action: str) -> None:
        self.last_action = str(action or "")

    # ==========================================================
    # CHROME / PROFILE HELPERS
    # ==========================================================

    def _resolve_chrome_executable(self) -> Optional[str]:
        """Return a usable Chrome executable path."""
        if self._chrome_binary_path and os.path.isfile(
            self._chrome_binary_path
        ):
            return self._chrome_binary_path

        candidates: list[str] = []
        system = platform.system()

        if system == "Windows":
            local = os.environ.get("LOCALAPPDATA", "")
            program = os.environ.get("PROGRAMFILES", "")
            program_x86 = os.environ.get("PROGRAMFILES(X86)", "")
            candidates = [
                os.path.join(
                    local,
                    "Google",
                    "Chrome",
                    "Application",
                    "chrome.exe",
                ),
                os.path.join(
                    program,
                    "Google",
                    "Chrome",
                    "Application",
                    "chrome.exe",
                ),
                os.path.join(
                    program_x86,
                    "Google",
                    "Chrome",
                    "Application",
                    "chrome.exe",
                ),
            ]
        elif system == "Darwin":
            candidates = [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                os.path.expanduser(
                    "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
                ),
            ]
        else:
            candidates = [
                "/usr/bin/google-chrome",
                "/usr/bin/google-chrome-stable",
                "/usr/bin/chromium",
                "/usr/bin/chromium-browser",
            ]

        for candidate in candidates:
            if candidate and os.path.isfile(candidate):
                return candidate

        for command in (
            ("chrome.exe",) if system == "Windows"
            else ("google-chrome", "google-chrome-stable", "chromium")
        ):
            resolved = shutil.which(command)
            if resolved:
                return resolved

        return None

    def _is_chrome_process_running(self) -> Optional[bool]:
        """
        Best-effort machine-wide Chrome check.

        This is only used for stale lock cleanup. It is NOT used to block
        JARVIS from starting its own profile. Normal Chrome can safely run
        alongside the isolated JARVIS profile.
        """
        system = platform.system()

        try:
            if system == "Windows":
                out = subprocess.run(
                    ["tasklist", "/FI", "IMAGENAME eq chrome.exe", "/NH"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                if out.returncode != 0:
                    return None
                return "chrome.exe" in out.stdout.lower()

            out = subprocess.run(
                ["pgrep", "-f", "chrome"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if out.returncode == 0:
                return True
            if out.returncode == 1:
                return False
            return None
        except Exception:
            return None

    def _clear_profile_locks(self) -> None:
        """
        Remove stale Singleton* files only when Chrome is confidently
        confirmed closed. This never touches a live profile.
        """
        chrome_running = self._is_chrome_process_running()

        if chrome_running is not False:
            self.logger.debug(
                "[YouTube] Skipping profile-lock cleanup because Chrome "
                "is running or its status is unknown."
            )
            return

        for name in (
            "SingletonLock",
            "SingletonCookie",
            "SingletonSocket",
        ):
            try:
                path = os.path.join(self._profile_dir, name)
                if os.path.exists(path):
                    os.remove(path)
                    self.logger.debug(
                        "[YouTube] Removed stale Chrome lock: %s",
                        path,
                    )
            except Exception:
                pass

    # ==========================================================
    # CDP
    # ==========================================================

    def _cdp_url(self, path: str = "/json/version") -> str:
        return f"http://127.0.0.1:{self._debug_port}{path}"

    def _remote_debugging_reachable(self) -> bool:
        """Return True when the JARVIS CDP endpoint is reachable."""
        try:
            with urllib.request.urlopen(
                self._cdp_url("/json/version"),
                timeout=1.0,
            ) as response:
                status = getattr(response, "status", 200)
                return int(status) == 200
        except (urllib.error.URLError, OSError, ValueError):
            return False
        except Exception:
            return False

    def _wait_for_cdp(self, timeout: Optional[float] = None) -> bool:
        timeout_value = (
            self._cdp_start_timeout
            if timeout is None
            else float(timeout)
        )
        deadline = time.monotonic() + max(0.5, timeout_value)

        while time.monotonic() < deadline:
            if self._remote_debugging_reachable():
                return True
            time.sleep(0.2)

        return False

    # ==========================================================
    # DRIVER LIFECYCLE
    # ==========================================================

    def _create_chrome_blocking(
        self,
        options: "ChromeOptions",
        timeout_seconds: Optional[float] = None,
    ) -> "webdriver.Chrome":
        """
        webdriver.Chrome() can block while ChromeDriver waits for Chrome.
        Run it in a worker and enforce our own upper bound.
        """
        timeout = (
            self._launch_timeout_seconds
            if timeout_seconds is None
            else float(timeout_seconds)
        )

        future = self._executor.submit(
            webdriver.Chrome,
            options=options,
        )

        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            def _discard_late_result(
                completed: "concurrent.futures.Future",
            ) -> None:
                try:
                    late_driver = completed.result()
                except Exception:
                    return
                try:
                    late_driver.quit()
                except Exception:
                    pass

            future.add_done_callback(_discard_late_result)
            raise

    def _build_chrome_options(self) -> "ChromeOptions":
        options = ChromeOptions()

        os.makedirs(self._profile_dir, exist_ok=True)

        options.add_argument(
            f"--user-data-dir={self._profile_dir}"
        )
        options.add_argument(
            f"--profile-directory={self._profile_name}"
        )
        options.add_argument(
            f"--remote-debugging-port={self._debug_port}"
        )

        options.add_argument("--start-maximized")
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")
        options.add_argument("--disable-notifications")

        # IMPORTANT:
        # Do NOT use --disable-blink-features=AutomationControlled.
        # It was the source of Chrome's unsupported command-line warning
        # seen in the previous build.
        #
        # Also do not spoof a fixed old Chrome user-agent; letting Chrome
        # advertise its real UA is safer across browser updates.

        if self._chrome_binary_path:
            options.binary_location = self._chrome_binary_path

        return options

    def _build_attach_options(self) -> "ChromeOptions":
        options = ChromeOptions()
        options.debugger_address = (
            f"127.0.0.1:{self._debug_port}"
        )
        return options

    def _attach_driver(self, timeout_seconds: float = 5.0) -> bool:
        """Attach Selenium to the already-running JARVIS Chrome."""
        if not self._remote_debugging_reachable():
            return False

        try:
            driver = self._create_chrome_blocking(
                self._build_attach_options(),
                timeout_seconds=timeout_seconds,
            )
            _ = driver.window_handles
            try:
                driver.set_page_load_timeout(25)
            except Exception:
                pass

            self._driver = driver
            self._driver_attached = True

            self.logger.info(
                "[YouTube] Reusing existing JARVIS Chrome via CDP port %s.",
                self._debug_port,
            )
            return True

        except Exception as exc:
            self._driver = None
            self._driver_attached = False
            self.logger.warning(
                "[YouTube] CDP attach failed on port %s: %s",
                self._debug_port,
                exc,
            )
            return False

    def _launch_managed_chrome_fast(self) -> bool:
        """
        Launch JARVIS-owned Chrome directly, then verify its CDP endpoint.

        Unlike the old implementation, Popen success alone is NOT treated as
        success. We wait for the actual debugger endpoint to become reachable.
        """
        executable = self._resolve_chrome_executable()

        if not executable:
            self.logger.error(
                "[YouTube] Chrome executable could not be resolved."
            )
            return False

        self._clear_profile_locks()

        args = [
            executable,
            f"--user-data-dir={self._profile_dir}",
            f"--profile-directory={self._profile_name}",
            f"--remote-debugging-port={self._debug_port}",
            "--start-maximized",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-notifications",
            self.YOUTUBE_HOME,
        ]

        creationflags = 0
        if platform.system() == "Windows":
            creationflags = getattr(
                subprocess,
                "CREATE_NEW_PROCESS_GROUP",
                0,
            )

        try:
            process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                close_fds=(platform.system() != "Windows"),
            )
        except Exception as exc:
            self.logger.error(
                "[YouTube] Managed Chrome launch failed: %s",
                exc,
            )
            return False

        self.logger.info(
            "[YouTube] Started JARVIS Chrome process (pid=%s) with "
            "persistent profile and CDP port %s.",
            getattr(process, "pid", "?"),
            self._debug_port,
        )

        if not self._wait_for_cdp():
            self.logger.error(
                "[YouTube] Chrome process started, but CDP port %s "
                "did not become reachable within %.1fs.",
                self._debug_port,
                self._cdp_start_timeout,
            )
            return False

        self.logger.info(
            "[YouTube] Verified JARVIS Chrome CDP endpoint on port %s.",
            self._debug_port,
        )
        return True

    def _launch_driver(self) -> bool:
        with self._session_lock:
            return self._launch_driver_locked()

    def _launch_driver_locked(self) -> bool:
        """
        Get a live Selenium session for JARVIS Chrome.

        Priority:
          1. Reuse the existing driver if alive.
          2. Attach to an existing JARVIS CDP browser.
          3. Launch the persistent JARVIS browser and attach.
        """
        if self._driver_alive():
            return True

        # A dead Selenium object must be discarded, but this is not a request
        # to close a live Chrome window.
        self._driver = None
        self._driver_attached = False

        # 1) Existing JARVIS CDP browser.
        if self._remote_debugging_reachable():
            if self._attach_driver():
                return True

            self.logger.warning(
                "[YouTube] CDP endpoint was reachable but Selenium could "
                "not attach; attempting a fresh JARVIS browser launch."
            )

        # 2) No JARVIS browser. Start one with its own persistent profile.
        if not self._launch_managed_chrome_fast():
            self.logger.error(
                "[YouTube] Could not start a controllable Chrome session."
            )
            return False

        # 3) CDP has been verified, so attach.
        if self._attach_driver(timeout_seconds=6.0):
            self.logger.info(
                "[YouTube] JARVIS Selenium session attached successfully."
            )
            return True

        self.logger.error(
            "[YouTube] Chrome is running on CDP port %s, but Selenium "
            "could not attach to it.",
            self._debug_port,
        )
        return False

    def _driver_alive(self) -> bool:
        if self._driver is None:
            return False

        try:
            _ = self._driver.window_handles
            return True
        except Exception:
            return False

    def _ensure_driver(self) -> bool:
        """
        Single choke point for automation.

        If JARVIS Chrome was manually closed, the stale Selenium object is
        discarded and a fresh persistent JARVIS Chrome is started.
        """
        with self._session_lock:
            if self._driver_alive():
                return True

            was_active = self.active

            self._driver = None
            self._driver_attached = False
            self.active = False
            self.page_state = self.STATE_IDLE
            self._is_playing = None

            if was_active:
                self.logger.info(
                    "[YouTube] Previous JARVIS Chrome session is no longer "
                    "alive; relaunching the persistent session."
                )

            return self._launch_driver_locked()

    def _quit_driver_quietly(self) -> None:
        """
        Quit the Selenium session object.

        NOTE:
        This is primarily a driver cleanup operation. JARVIS commands do
        not call it between YouTube actions, so the Chrome browser itself
        stays alive and reusable throughout the session.
        """
        if self._driver is not None:
            try:
                self._driver.quit()
            except Exception:
                pass

        self._driver = None
        self._driver_attached = False

    def is_active(self) -> bool:
        """Selenium session active OR native user-browser YouTube in use."""
        if self._native_mode:
            try:
                from youtube.native_control import youtube_window_open

                if youtube_window_open():
                    return True
                self._native_mode = False
            except Exception:
                self._native_mode = False

        if not self.active:
            return False

        if not self._driver_alive():
            self.active = False
            self.page_state = self.STATE_IDLE
            self._is_playing = None
            return False

        return True

    def _native_fallback(self, action: str) -> dict[str, Any]:
        """Control Boss's own YouTube window via focus + hotkeys."""
        try:
            from youtube import native_control as native
        except Exception as exc:
            return self._result(
                False,
                f"youtube_{action}",
                error_type="native_import_failed",
                error=str(exc),
            )

        key_map = {
            "play": "play_pause",
            "pause": "play_pause",
            "resume": "play_pause",
            "mute": "mute",
            "unmute": "mute",
            "fullscreen": "fullscreen",
            "next": "next",
            "previous": "previous",
            "volume_up": "volume_up",
            "volume_down": "volume_down",
            "seek_forward": "seek_forward",
            "seek_backward": "seek_backward",
        }
        hotkey = key_map.get(action)
        if not hotkey:
            return self._result(
                False,
                f"youtube_{action}",
                error_type="no_active_session",
            )

        result = native.send_youtube_hotkey(hotkey)
        if result.get("success"):
            self._native_mode = True
            self.active = True
            self.page_state = self.STATE_WATCH_PAGE
            if action in {"play", "resume"}:
                self._is_playing = True
            elif action == "pause":
                self._is_playing = False
            self._remember_action(action)
            self.logger.info(
                "[YouTube] Native control OK (%s) on: %s",
                action,
                result.get("title"),
            )
            return self._result(
                True,
                f"youtube_{action}",
                youtube_active=True,
                method="native",
                title=result.get("title"),
                message=(
                    "আপনার YouTube উইন্ডোতে কাজ করা হয়েছে।"
                ),
            )

        return self._result(
            False,
            f"youtube_{action}",
            error_type=result.get("error_type") or "native_failed",
            message=result.get("message"),
            method="native",
        )

    def invalidate_session(self) -> None:
        """
        Mark the Selenium/browser session unusable.

        This is called when JARVIS explicitly knows that its Chrome browser
        has been closed. Selenium cleanup is attempted; the persistent profile
        remains on disk.
        """
        self._quit_driver_quietly()
        self.active = False
        self.page_state = self.STATE_IDLE
        self._is_playing = None
        self.logger.info(
            "[YouTube] Session invalidated; persistent profile remains intact."
        )

    # ==========================================================
    # TAB / NAVIGATION HELPERS
    # ==========================================================

    def _switch_to_best_youtube_tab(self) -> bool:
        """
        Reuse an existing YouTube tab when possible.

        This avoids opening a new tab for each command. If there is no
        YouTube tab, the current tab is reused.
        """
        if not self._driver_alive():
            return False

        try:
            handles = self._driver.window_handles
            if not handles:
                return False

            current_handle = self._driver.current_window_handle

            # Prefer an already-open YouTube tab.
            for handle in handles:
                try:
                    self._driver.switch_to.window(handle)
                    url = self._driver.current_url or ""
                    if "youtube.com" in url.lower():
                        return True
                except Exception:
                    continue

            # Otherwise restore the previous/current tab.
            try:
                self._driver.switch_to.window(current_handle)
                return True
            except Exception:
                self._driver.switch_to.window(handles[0])
                return True

        except Exception:
            return False

    def _wait_for_youtube_page(self, timeout: float = 10) -> bool:
        try:
            self._wait(timeout).until(
                lambda d: "youtube.com" in (
                    d.current_url or ""
                ).lower()
            )
            return True
        except Exception:
            return False

    # ==========================================================
    # SMALL DOM HELPERS
    # ==========================================================

    def _wait(self, timeout: float) -> "WebDriverWait":
        return WebDriverWait(self._driver, timeout)

    def _on_youtube_domain(self) -> bool:
        try:
            return "youtube.com" in (
                self._driver.current_url or ""
            ).lower()
        except Exception:
            return False

    def _current_video_id(self) -> str:
        try:
            url = self._driver.current_url or ""
        except Exception:
            return ""

        match = re.search(
            r"[?&]v=([A-Za-z0-9_-]{11})",
            url,
        )
        return match.group(1) if match else ""

    def _dismiss_consent_if_present(self) -> None:
        button_xpaths = (
            "//button[.//span[contains(., 'Accept all')]]",
            "//button[contains(., 'Accept all')]",
            "//button[contains(., 'I agree')]",
            "//button[contains(., 'Reject all')]",
        )

        try:
            short_wait = self._wait(self._WAIT_CONSENT)
            for xpath in button_xpaths:
                try:
                    button = short_wait.until(
                        EC.element_to_be_clickable(
                            (By.XPATH, xpath)
                        )
                    )
                    button.click()
                    time.sleep(0.3)
                    return
                except TimeoutException:
                    continue
        except Exception:
            pass

        try:
            frames = self._driver.find_elements(
                By.CSS_SELECTOR,
                "iframe[src*='consent']",
            )
            if not frames:
                return

            self._driver.switch_to.frame(frames[0])
            try:
                for xpath in button_xpaths:
                    try:
                        button = self._wait(
                            self._WAIT_CONSENT
                        ).until(
                            EC.element_to_be_clickable(
                                (By.XPATH, xpath)
                            )
                        )
                        button.click()
                        time.sleep(0.3)
                        break
                    except TimeoutException:
                        continue
            finally:
                self._driver.switch_to.default_content()
        except Exception:
            pass

    def _click_robust(self, element: Any) -> bool:
        try:
            self._driver.execute_script(
                "arguments[0].scrollIntoView({block:'center'});",
                element,
            )
            time.sleep(0.15)
        except Exception:
            pass

        try:
            element.click()
            return True
        except (
            ElementClickInterceptedException,
            StaleElementReferenceException,
        ):
            pass
        except Exception:
            pass

        # JS click is a fallback for normal DOM controls/links. Fullscreen
        # intentionally uses its own real click/key path below.
        try:
            self._driver.execute_script(
                "arguments[0].click();",
                element,
            )
            return True
        except Exception:
            return False

    def _find_first_visible(
        self,
        selectors: tuple[str, ...],
    ) -> Optional[Any]:
        for selector in selectors:
            try:
                elements = self._driver.find_elements(
                    By.CSS_SELECTOR,
                    selector,
                )
            except Exception:
                continue

            for element in elements:
                try:
                    if element.is_displayed() and element.is_enabled():
                        return element
                except Exception:
                    continue

        return None

    def _wait_for_video_ready(self, timeout: float = 12) -> bool:
        try:
            return bool(
                self._wait(timeout).until(
                    lambda d: bool(
                        d.execute_script(
                            """
                            var v = document.querySelector('video');
                            return !!(v && v.readyState >= 2);
                            """
                        )
                    )
                )
            )
        except Exception:
            return False

    def _verify_volume(self, target: float) -> bool:
        # Root-cause fix: read the volume back from the SAME active player
        # element that _set_video_property() writes to (see
        # _get_active_video_element_js()), instead of an arbitrary
        # document-wide <video> match. Verifying against the wrong element
        # was the reason "success" could be reported while the real,
        # on-screen player's volume never actually changed.
        script = (
            "var v = " + self._get_active_video_element_js() + "; "
            "return v ? v.volume : null;"
        )

        try:
            value = self._driver.execute_script(script)
            return (
                value is not None
                and abs(float(value) - float(target)) <= 0.02
            )
        except Exception:
            return False

    # ==========================================================
    # OPEN YOUTUBE
    # ==========================================================

    def open(self, query: str = "") -> dict[str, Any]:
        query = str(query or "").strip()

        if query:
            return self.search(query)

        # If Boss already has YouTube open in normal Chrome/Edge, just
        # focus that window instead of forcing the JARVIS Selenium profile.
        try:
            from youtube.native_control import (
                focus_youtube_window,
                youtube_window_open,
            )

            if youtube_window_open():
                focus = focus_youtube_window()
                if focus.get("success"):
                    self._native_mode = True
                    self.active = True
                    self.page_state = self.STATE_YOUTUBE_HOME
                    self._remember_action("open")
                    return self._result(
                        True,
                        "youtube_open",
                        target="YouTube",
                        youtube_active=True,
                        method="native",
                        title=focus.get("title"),
                        already_open=True,
                        message="আপনার YouTube উইন্ডো ফোকাস করা হয়েছে।",
                    )
        except Exception as exc:
            self.logger.warning(
                "[YouTube] Native open check failed: %s", exc
            )

        with self._session_lock:
            # If our managed Chrome CDP is already reachable, never open a
            # second browser — even when Selenium attach fails. That was the
            # root cause of duplicate YouTube windows.
            cdp_already_up = False
            try:
                cdp_already_up = bool(self._remote_debugging_reachable())
            except Exception:
                cdp_already_up = False

            if not self._ensure_driver():
                if cdp_already_up or self._remote_debugging_reachable():
                    self.logger.error(
                        "[YouTube] Managed Chrome is running on CDP port %s "
                        "but Selenium could not attach. Not opening a second "
                        "system browser (prevents duplicate YouTube windows). "
                        "Check Chrome/Selenium version compatibility.",
                        self._debug_port,
                    )
                    # Best-effort: focus any existing YouTube window we own.
                    try:
                        from youtube.native_control import (
                            focus_youtube_window,
                            youtube_window_open,
                        )
                        if youtube_window_open():
                            focus = focus_youtube_window()
                            if focus.get("success"):
                                self._native_mode = True
                                self.active = True
                                self.page_state = self.STATE_YOUTUBE_HOME
                                self._remember_action("open")
                                return self._result(
                                    True,
                                    "youtube_open",
                                    target="YouTube",
                                    youtube_active=True,
                                    method="native_after_cdp_attach_fail",
                                    title=focus.get("title"),
                                    automation_available=False,
                                    message=(
                                        "YouTube উইন্ডো আছে, কিন্তু Selenium "
                                        "attach ব্যর্থ। হটকি দিয়ে নিয়ন্ত্রণ "
                                        "চেষ্টা করা হবে।"
                                    ),
                                )
                    except Exception:
                        pass
                    return self._result(
                        False,
                        "youtube_open",
                        target="YouTube",
                        error_type="cdp_attach_failed",
                        error=(
                            f"Chrome CDP port {self._debug_port} is up but "
                            "Selenium could not attach. No second browser opened."
                        ),
                        automation_available=False,
                    )

                self.logger.warning(
                    "[YouTube] Controllable Chrome session unavailable; "
                    "using single system-browser open (no Selenium)."
                )
                return self._open_via_system_browser()

            try:
                self._switch_to_best_youtube_tab()

                current = self._driver.current_url or ""
                if not current.startswith(self.YOUTUBE_HOME):
                    self._driver.get(self.YOUTUBE_HOME)

                self._dismiss_consent_if_present()
                self._wait_for_youtube_page(self._WAIT_MEDIUM)

                self.last_url = self._driver.current_url or self.YOUTUBE_HOME
                self.active = True
                self._native_mode = False
                self.page_state = self.STATE_YOUTUBE_HOME
                self.last_results_source = "home"
                self.current_index = None
                self._remember_action("open")

                return self._result(
                    True,
                    "youtube_open",
                    target="YouTube",
                    youtube_active=True,
                    verified=self._on_youtube_domain(),
                    automation_available=True,
                    browser_profile=self._profile_dir,
                    page_state=self.page_state,
                    persistent_session=True,
                    method="selenium",
                )

            except Exception as exc:
                self.page_state = self.STATE_ERROR
                self.logger.exception(
                    "[YouTube] Open failed: %s",
                    exc,
                )
                # Only fall back to system browser if we do NOT already have
                # a managed Chrome process on our CDP port.
                if self._remote_debugging_reachable():
                    self.logger.error(
                        "[YouTube] Selenium error after managed Chrome launch; "
                        "refusing system-browser fallback to avoid duplicates."
                    )
                    return self._result(
                        False,
                        "youtube_open",
                        target="YouTube",
                        error_type=type(exc).__name__,
                        error=str(exc),
                        automation_available=False,
                    )
                fallback = self._open_via_system_browser()
                if fallback.get("success"):
                    fallback["selenium_error"] = str(exc)
                    return fallback
                return self._result(
                    False,
                    "youtube_open",
                    target="YouTube",
                    error_type=type(exc).__name__,
                    error=str(exc),
                )

    def _open_via_system_browser(self) -> dict[str, Any]:
        """Open youtube.com in the user's default browser (no Selenium)."""
        try:
            from youtube.native_control import native_open_home

            result = native_open_home()
            if result.get("success"):
                self._native_mode = True
                self.active = True
                self.page_state = self.STATE_YOUTUBE_HOME
                self._remember_action("open")
                return self._result(
                    True,
                    "youtube_open",
                    target="YouTube",
                    youtube_active=True,
                    method=result.get("method") or "system_browser",
                    title=result.get("title"),
                    already_open=bool(result.get("already_open")),
                    message="YouTube খোলা হয়েছে (system browser)।",
                )
            return self._result(
                False,
                "youtube_open",
                target="YouTube",
                error_type=result.get("error_type") or "browser_launch_failed",
                error=result.get("error"),
                message=(
                    "YouTube খোলা যায়নি। Chrome ইনস্টল আছে কিনা দেখুন, "
                    "অথবা নিজে YouTube খুলে আবার বলুন।"
                ),
            )
        except Exception as exc:
            self.logger.exception(
                "[YouTube] System browser open failed: %s", exc
            )
            try:
                import webbrowser

                webbrowser.open(self.YOUTUBE_HOME)
                self._native_mode = True
                self.active = True
                self.page_state = self.STATE_YOUTUBE_HOME
                self._remember_action("open")
                return self._result(
                    True,
                    "youtube_open",
                    target="YouTube",
                    youtube_active=True,
                    method="webbrowser",
                    message="YouTube খোলা হয়েছে।",
                )
            except Exception as exc2:
                return self._result(
                    False,
                    "youtube_open",
                    target="YouTube",
                    error_type="browser_launch_failed",
                    error=str(exc2) or str(exc),
                    message="YouTube খোলা যায়নি।",
                )

    # ==========================================================
    # SEARCH
    # ==========================================================

    def search(
        self,
        query: str,
        play_after_search: bool = False,
    ) -> dict[str, Any]:
        query = str(query or "").strip()

        if not query:
            return self._result(
                False,
                "youtube_search",
                target="",
                query="",
                error_type="missing_query",
            )

        # Prefer user's already-open YouTube window when we are in native
        # mode, or when Selenium Chrome cannot be launched.
        use_native_search = self._native_mode
        if not use_native_search:
            try:
                from youtube.native_control import youtube_window_open

                # If user already has YouTube open and no Selenium session,
                # search there instead of launching a second Chrome profile.
                if youtube_window_open() and not self._driver_alive():
                    use_native_search = True
            except Exception:
                use_native_search = False

        if use_native_search or not self._ensure_driver():
            try:
                from youtube.native_control import native_search

                native = native_search(query)
                if native.get("success"):
                    self._native_mode = True
                    self.active = True
                    self.last_query = query
                    self.page_state = self.STATE_SEARCH_RESULTS
                    self._remember_action("search")
                    return self._result(
                        True,
                        "youtube_search",
                        query=query,
                        youtube_active=True,
                        method=native.get("method") or "native",
                        message=f"YouTube-এ সার্চ করা হয়েছে: {query}",
                    )
            except Exception as exc:
                self.logger.warning(
                    "[YouTube] Native search failed: %s", exc
                )

            if not self._driver_alive() and not self._ensure_driver():
                self.page_state = self.STATE_ERROR
                return self._result(
                    False,
                    "youtube_search",
                    query=query,
                    error_type="browser_launch_failed",
                )

        self.last_query = query
        self.logger.info("[YouTube] Search query: %s", query)

        try:
            self._switch_to_best_youtube_tab()

            if not self._on_youtube_domain():
                self._driver.get(self.YOUTUBE_HOME)
                self._dismiss_consent_if_present()

            search_box = self._wait(self._WAIT_MEDIUM).until(
                EC.element_to_be_clickable(
                    (By.NAME, "search_query")
                )
            )

            previous_url = self._driver.current_url

            search_box.click()
            search_box.send_keys(Keys.CONTROL, "a")
            search_box.send_keys(Keys.DELETE)
            search_box.send_keys(query)
            search_box.send_keys(Keys.RETURN)

            try:
                self._wait(self._WAIT_SHORT).until(
                    lambda d: d.current_url != previous_url
                )
            except TimeoutException:
                search_btn = self._find_first_visible(
                    (
                        "#search-icon-legacy",
                        "button[aria-label*='Search']",
                    )
                )
                if search_btn is not None:
                    self._click_robust(search_btn)

            self._wait(self._WAIT_MEDIUM).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "ytd-video-renderer")
                )
            )

        except TimeoutException:
            self.logger.warning(
                "[YouTube] Search timed out for %r.",
                query,
            )
            return self._result(
                False,
                "youtube_search",
                target=query,
                query=query,
                error_type="search_timeout",
                results_count=len(self.last_search_results),
            )
        except Exception as exc:
            self.logger.exception(
                "[YouTube] Search failed: %s",
                exc,
            )
            self.page_state = self.STATE_ERROR
            return self._result(
                False,
                "youtube_search",
                target=query,
                query=query,
                error_type=type(exc).__name__,
                error=str(exc),
            )

        results = self._collect_search_results()

        self.last_search_results = results
        self.current_index = None
        self.last_search_url = self._driver.current_url
        self.last_results_source = "search"

        self.last_suggestion_results = []
        self.last_suggestion_source_video_id = ""

        self.active = True
        self.page_state = self.STATE_SEARCH_RESULTS
        self.last_url = self._driver.current_url
        self._remember_action("search")

        self.logger.info(
            "[YouTube] Stored %s search result(s) for %r.",
            len(results),
            query,
        )

        if play_after_search:
            if not results:
                return self._result(
                    False,
                    "youtube_search",
                    target=query,
                    query=query,
                    error_type="no_results",
                    results_count=0,
                )
            return self.play_result(1, query=query)

        return self._result(
            True,
            "youtube_search",
            target=query,
            query=query,
            url=self.last_search_url,
            results_count=len(results),
            youtube_active=True,
            verified=True,
            page_state=self.page_state,
        )

    def _collect_search_results(
        self,
        max_results: int = MAX_SEARCH_RESULTS,
    ) -> list[dict[str, Any]]:
        try:
            anchors = self._driver.find_elements(
                By.CSS_SELECTOR,
                "ytd-video-renderer a#video-title",
            )
        except Exception:
            anchors = []

        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        for anchor in anchors:
            try:
                href = anchor.get_attribute("href") or ""
            except StaleElementReferenceException:
                continue

            match = re.search(
                r"[?&]v=([A-Za-z0-9_-]{11})",
                href,
            )
            if not match:
                continue

            video_id = match.group(1)
            if video_id in seen:
                continue
            seen.add(video_id)

            try:
                title = (
                    anchor.get_attribute("title")
                    or anchor.text
                    or ""
                ).strip()
            except StaleElementReferenceException:
                title = ""

            position = len(results) + 1
            results.append(
                {
                    "index": position,
                    "video_id": video_id,
                    "url": f"{self.YOUTUBE_HOME}watch?v={video_id}",
                    "title": title or f"Video {position}",
                }
            )

            if len(results) >= max_results:
                break

        return results

    # ==========================================================
    # HOME / DASHBOARD
    # ==========================================================

    def _collect_home_results(
        self,
        max_results: int = MAX_SEARCH_RESULTS,
    ) -> list[dict[str, Any]]:
        """
        Collect actual video links from the visible YouTube Home feed.

        YouTube changes its renderer tags frequently. Instead of depending
        only on one custom-element/version, inspect several known containers
        and finally use generic /watch?v= anchors on the home page. The
        generic fallback is restricted to the main page and filters out
        obvious Shorts/playlist/channel links where possible.
        """
        selectors = (
            "ytd-rich-item-renderer a[href*='/watch?v=']",
            "ytd-rich-grid-media a[href*='/watch?v=']",
            "ytd-grid-video-renderer a[href*='/watch?v=']",
            "ytd-rich-item-renderer a#video-title-link",
            "ytd-rich-item-renderer #video-title-link",
            "yt-lockup-view-model a[href*='/watch?v=']",
            "ytm-rich-item-renderer a[href*='/watch?v=']",
            "#contents ytd-rich-item-renderer a[href*='/watch?v=']",
            "#contents ytd-rich-grid-media a[href*='/watch?v=']",
            "#contents a[href*='/watch?v=']",
        )

        anchors: list[Any] = []

        for selector in selectors:
            try:
                found = self._driver.find_elements(
                    By.CSS_SELECTOR,
                    selector,
                )
            except Exception:
                found = []

            if found:
                anchors = found
                # Prefer the first selector that actually exposes real video
                # links. Do not stop on a renderer container whose links are
                # lazy/not yet populated.
                valid_probe = 0
                for probe in found[: min(20, len(found))]:
                    try:
                        href = probe.get_attribute("href") or ""
                        if re.search(
                            r"[?&]v=([A-Za-z0-9_-]{11})",
                            href,
                        ):
                            valid_probe += 1
                    except Exception:
                        continue
                if valid_probe:
                    break
                anchors = []

        # Last-resort DOM query: collect watch links currently rendered on
        # the Home document. This keeps the controller resilient when YouTube
        # ships a new renderer name.
        if not anchors:
            try:
                anchors = self._driver.find_elements(
                    By.CSS_SELECTOR,
                    "a[href*='/watch?v=']",
                )
            except Exception:
                anchors = []

        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        for anchor in anchors:
            try:
                if not anchor.is_displayed():
                    continue
            except Exception:
                pass

            try:
                href = anchor.get_attribute("href") or ""
            except StaleElementReferenceException:
                continue

            match = re.search(
                r"[?&]v=([A-Za-z0-9_-]{11})",
                href,
            )
            if not match:
                continue

            video_id = match.group(1)
            if video_id in seen:
                continue

            # Avoid obvious Shorts/channel/playlist links when the anchor
            # exposes those labels/URLs.
            href_lower = href.lower()
            if "/shorts/" in href_lower:
                continue

            try:
                title = (
                    anchor.get_attribute("title")
                    or anchor.get_attribute("aria-label")
                    or anchor.get_attribute("textContent")
                    or anchor.text
                    or ""
                ).strip()
            except StaleElementReferenceException:
                title = ""

            if not title:
                # Walk up a few levels and look for an accessible title.
                try:
                    title = self._driver.execute_script(
                        """
                        const a = arguments[0];
                        let n = a;
                        for (let i = 0; i < 5 && n; i++, n = n.parentElement) {
                            const candidates = [
                                n.getAttribute && n.getAttribute('aria-label'),
                                n.getAttribute && n.getAttribute('title')
                            ];
                            for (const c of candidates) {
                                if (c && String(c).trim()) return String(c).trim();
                            }
                        }
                        return '';
                        """,
                        anchor,
                    ) or ""
                except Exception:
                    title = ""

            seen.add(video_id)
            position = len(results) + 1
            results.append(
                {
                    "index": position,
                    "video_id": video_id,
                    "url": f"{self.YOUTUBE_HOME}watch?v={video_id}",
                    "title": title or f"Home video {position}",
                }
            )

            if len(results) >= max_results:
                break

        return results

    def _ensure_on_home_page(self) -> bool:
        """
        Ensure the current tab is YouTube Home.

        Do not require one specific renderer tag. The Home feed can be
        represented by different renderer families depending on rollout,
        account, viewport, and YouTube's current UI version. We therefore
        wait for any of several home signals, including actual /watch?v=
        links.
        """
        try:
            if not self._on_youtube_domain():
                self._driver.get(self.YOUTUBE_HOME)
                self._dismiss_consent_if_present()
        except Exception:
            return False

        try:
            current = (self._driver.current_url or "").lower()

            # A watch/search page is not Home even though it is youtube.com.
            if "/watch" in current or "/results" in current:
                self._driver.get(self.YOUTUBE_HOME)
                self._dismiss_consent_if_present()

            def _home_ready(d: Any) -> bool:
                try:
                    if d.find_elements(
                        By.CSS_SELECTOR,
                        (
                            "ytd-rich-item-renderer, "
                            "ytd-rich-grid-media, "
                            "ytd-grid-video-renderer, "
                            "yt-lockup-view-model, "
                            "yt-lockup-metadata-view-model"
                        ),
                    ):
                        return True

                    # New/unknown renderer fallback: an actual visible
                    # YouTube video link on the Home document.
                    links = d.find_elements(
                        By.CSS_SELECTOR,
                        "a[href*='/watch?v=']",
                    )
                    visible = 0
                    for link in links[:80]:
                        try:
                            if link.is_displayed():
                                visible += 1
                                if visible >= 2:
                                    return True
                        except Exception:
                            continue
                    return False
                except Exception:
                    return False

            self._wait(self._WAIT_MEDIUM).until(_home_ready)
            self.page_state = self.STATE_YOUTUBE_HOME
            self.last_url = self._driver.current_url
            return True

        except Exception as exc:
            self.logger.warning(
                "[YouTube] Home page readiness check failed: %s",
                exc,
            )
            return False

    def play_home_result(
        self,
        index: int,
        query: str = "",
    ) -> dict[str, Any]:
        try:
            index = int(index)
        except (TypeError, ValueError):
            return self._result(
                False,
                "youtube_play_home_result",
                index=index,
                error_type="invalid_index",
            )

        self.logger.info(
            "[YouTube] Play home-feed request: index=%s",
            index,
        )

        if not self._ensure_driver():
            return self._result(
                False,
                "youtube_play_home_result",
                index=index,
                error_type="browser_launch_failed",
            )

        try:
            self._switch_to_best_youtube_tab()

            if not self._ensure_on_home_page():
                return self._result(
                    False,
                    "youtube_play_home_result",
                    index=index,
                    error_type="home_page_unavailable",
                )

            home_results = self._collect_home_results()

            if not home_results:
                return self._result(
                    False,
                    "youtube_play_home_result",
                    index=index,
                    error_type="no_results",
                )

            if index < 1 or index > len(home_results):
                return self._result(
                    False,
                    "youtube_play_home_result",
                    index=index,
                    results_count=len(home_results),
                    error_type="invalid_index",
                )

            result_item = home_results[index - 1]
            video_id = result_item.get("video_id", "")

            target_anchor = None

            # First try the exact video id anywhere in the currently rendered
            # Home page. This is much more robust than tying playback to one
            # renderer tag.
            exact_selectors = (
                f'a[href*="v={video_id}"]',
                f'a[href*="/watch?v={video_id}"]',
            )

            for selector in exact_selectors:
                try:
                    candidates = self._driver.find_elements(
                        By.CSS_SELECTOR,
                        selector,
                    )
                except Exception:
                    candidates = []

                for candidate in candidates:
                    try:
                        if candidate.is_displayed() and candidate.is_enabled():
                            target_anchor = candidate
                            break
                    except Exception:
                        continue

                if target_anchor is not None:
                    break

            # Fallback: map the fresh collector's position back to the same
            # ordered set of visible watch links.
            if target_anchor is None:
                try:
                    anchors = self._driver.find_elements(
                        By.CSS_SELECTOR,
                        "a[href*='/watch?v=']",
                    )
                except Exception:
                    anchors = []

                visible_video_anchors: list[Any] = []
                seen_ids: set[str] = set()

                for anchor in anchors:
                    try:
                        if not anchor.is_displayed():
                            continue
                        href = anchor.get_attribute("href") or ""
                    except Exception:
                        continue

                    match = re.search(
                        r"[?&]v=([A-Za-z0-9_-]{11})",
                        href,
                    )
                    if not match:
                        continue

                    vid = match.group(1)
                    if vid in seen_ids:
                        continue
                    seen_ids.add(vid)
                    visible_video_anchors.append(anchor)

                if 0 <= index - 1 < len(visible_video_anchors):
                    target_anchor = visible_video_anchors[index - 1]

            if target_anchor is None:
                return self._result(
                    False,
                    "youtube_play_home_result",
                    index=index,
                    title=result_item.get("title"),
                    error_type="result_not_on_screen",
                )

            if not self._click_robust(target_anchor):
                return self._result(
                    False,
                    "youtube_play_home_result",
                    index=index,
                    title=result_item.get("title"),
                    error_type="click_failed",
                )

            if not self._wait_for_video_ready(self._WAIT_LONG):
                return self._result(
                    False,
                    "youtube_play_home_result",
                    index=index,
                    title=result_item.get("title"),
                    error_type="video_not_ready",
                )

        except TimeoutException:
            return self._result(
                False,
                "youtube_play_home_result",
                index=index,
                error_type="video_load_timeout",
            )
        except Exception as exc:
            self.logger.exception(
                "[YouTube] play_home_result failed: %s",
                exc,
            )
            return self._result(
                False,
                "youtube_play_home_result",
                index=index,
                error_type=type(exc).__name__,
                error=str(exc),
            )

        self.last_search_results = home_results
        self.current_index = index - 1
        self.last_search_url = ""
        self.last_results_source = "home"
        self.last_query = query or self.last_query
        self.last_url = self._driver.current_url

        self.last_suggestion_results = []
        self.last_suggestion_source_video_id = ""

        self.active = True
        self.page_state = self.STATE_WATCH_PAGE
        self._remember_action("play_home_result")

        time.sleep(0.5)

        state = self._get_player_state()
        self._is_playing = (
            not state["paused"]
            if state is not None
            else None
        )

        return self._result(
            True,
            "youtube_play_home_result",
            index=index,
            title=result_item.get("title"),
            url=result_item.get("url"),
            youtube_active=True,
            verified=True,
            page_state=self.page_state,
        )

    # ==========================================================
    # SEARCH RESULT PLAYBACK
    # ==========================================================

    def play_first_result(self, query: str = "") -> dict[str, Any]:
        query = str(
            query or self.last_query or ""
        ).strip()

        if not self.last_search_results and query:
            result = self.search(query)
            if not result.get("success"):
                return result

        return self.play_result(1, query=query)

    def _ensure_on_search_results(self) -> bool:
        if (
            self.page_state == self.STATE_SEARCH_RESULTS
            and self._on_youtube_domain()
        ):
            try:
                if self._driver.find_elements(
                    By.CSS_SELECTOR,
                    "ytd-video-renderer",
                ):
                    return True
            except Exception:
                pass

        if not self.last_search_url:
            return False

        try:
            self._driver.get(self.last_search_url)
            self._wait(self._WAIT_MEDIUM).until(
                EC.presence_of_element_located(
                    (
                        By.CSS_SELECTOR,
                        "ytd-video-renderer",
                    )
                )
            )
            self.page_state = self.STATE_SEARCH_RESULTS
            self.last_url = self._driver.current_url
            return True
        except Exception:
            return False

    def play_result(
        self,
        index: int,
        query: str = "",
    ) -> dict[str, Any]:
        if (
            self.last_results_source == "home"
            and self.last_search_results
        ):
            return self.play_home_result(
                index,
                query=query,
            )

        if (
            self.last_results_source == "suggestion"
            and self.last_suggestion_results
        ):
            return self.play_suggestion(
                index,
                query=query,
            )

        try:
            index = int(index)
        except (TypeError, ValueError):
            return self._result(
                False,
                "youtube_play_result",
                index=index,
                error_type="invalid_index",
            )

        self.logger.info(
            "[YouTube] Play request: index=%s",
            index,
        )

        if not self.last_search_results:
            return self._result(
                False,
                "youtube_play_result",
                target=query or self.last_query,
                query=query or self.last_query,
                index=index,
                error_type="no_search_context",
            )

        results_count = len(self.last_search_results)

        if index < 1 or index > results_count:
            return self._result(
                False,
                "youtube_play_result",
                query=self.last_query,
                index=index,
                results_count=results_count,
                error_type="invalid_index",
            )

        if not self._ensure_driver():
            return self._result(
                False,
                "youtube_play_result",
                index=index,
                error_type="browser_launch_failed",
            )

        result_item = self.last_search_results[index - 1]
        video_id = result_item.get("video_id", "")

        try:
            if not self._ensure_on_search_results():
                return self._result(
                    False,
                    "youtube_play_result",
                    query=self.last_query,
                    index=index,
                    error_type="search_results_unavailable",
                )

            target_anchor = None

            try:
                target_anchor = self._driver.find_element(
                    By.CSS_SELECTOR,
                    (
                        "ytd-video-renderer "
                        f'a#video-title[href*="v={video_id}"]'
                    ),
                )
            except NoSuchElementException:
                pass

            if target_anchor is None:
                anchors = self._driver.find_elements(
                    By.CSS_SELECTOR,
                    "ytd-video-renderer a#video-title",
                )
                if 0 <= index - 1 < len(anchors):
                    target_anchor = anchors[index - 1]

            if target_anchor is None:
                return self._result(
                    False,
                    "youtube_play_result",
                    query=self.last_query,
                    index=index,
                    title=result_item.get("title"),
                    error_type="result_not_on_screen",
                )

            if not self._click_robust(target_anchor):
                return self._result(
                    False,
                    "youtube_play_result",
                    query=self.last_query,
                    index=index,
                    title=result_item.get("title"),
                    error_type="click_failed",
                )

            if not self._wait_for_video_ready(self._WAIT_LONG):
                return self._result(
                    False,
                    "youtube_play_result",
                    query=self.last_query,
                    index=index,
                    title=result_item.get("title"),
                    error_type="video_not_ready",
                )

        except TimeoutException:
            return self._result(
                False,
                "youtube_play_result",
                query=self.last_query,
                index=index,
                title=result_item.get("title"),
                error_type="video_load_timeout",
            )
        except Exception as exc:
            self.logger.exception(
                "[YouTube] play_result failed: %s",
                exc,
            )
            return self._result(
                False,
                "youtube_play_result",
                query=self.last_query,
                index=index,
                error_type=type(exc).__name__,
                error=str(exc),
            )

        self.active = True
        self.current_index = index - 1
        self.last_results_source = "search"
        self.page_state = self.STATE_WATCH_PAGE
        self.last_url = self._driver.current_url
        self._remember_action("play_result")

        time.sleep(0.6)

        state = self._get_player_state()
        self._is_playing = (
            not state["paused"]
            if state is not None
            else None
        )
        self._is_muted = (
            bool(state["muted"])
            if state is not None
            else False
        )

        self._refresh_suggestions()

        return self._result(
            True,
            "youtube_play_result",
            target=result_item.get("title"),
            query=self.last_query,
            index=index,
            title=result_item.get("title"),
            url=result_item.get("url"),
            results_count=results_count,
            youtube_active=True,
            verified=True,
            suggestions_count=len(
                self.last_suggestion_results
            ),
        )

    # ==========================================================
    # SUGGESTIONS / RELATED VIDEOS
    # ==========================================================

    def _collect_suggestions(
        self,
        max_results: int = MAX_SUGGESTION_RESULTS,
    ) -> list[dict[str, Any]]:
        """
        Collect the live right-side related/suggested video list.

        YouTube has multiple related-video renderer generations. The old
        implementation depended primarily on a single thumbnail selector,
        which can return zero items on newer layouts. We now look for actual
        watch links inside #related and the secondary-results container,
        while deduplicating by video id.
        """
        current_id = self._current_video_id()

        selectors = (
            "#related a[href*='/watch?v=']",
            "ytd-watch-next-secondary-results-renderer a[href*='/watch?v=']",
            "ytd-watch-next-secondary-results-renderer "
            "ytd-compact-video-renderer a[href*='/watch?v=']",
            "ytd-watch-next-secondary-results-renderer "
            "yt-lockup-view-model a[href*='/watch?v=']",
            "ytd-compact-video-renderer a[href*='/watch?v=']",
            "ytd-compact-video-renderer a#thumbnail",
            "ytd-compact-video-renderer a#video-title",
        )

        anchors: list[Any] = []

        for selector in selectors:
            try:
                found = self._driver.find_elements(
                    By.CSS_SELECTOR,
                    selector,
                )
            except Exception:
                found = []

            if found:
                valid = 0
                for probe in found[: min(25, len(found))]:
                    try:
                        href = probe.get_attribute("href") or ""
                        if re.search(
                            r"[?&]v=([A-Za-z0-9_-]{11})",
                            href,
                        ):
                            valid += 1
                    except Exception:
                        continue
                if valid:
                    anchors = found
                    break

        # Broad fallback limited to the known related container.
        if not anchors:
            try:
                anchors = self._driver.find_elements(
                    By.CSS_SELECTOR,
                    (
                        "#related a[href*='/watch?v='], "
                        "#related a#thumbnail, "
                        "#related a#video-title"
                    ),
                )
            except Exception:
                anchors = []

        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        for anchor in anchors:
            try:
                if not anchor.is_displayed():
                    continue
            except Exception:
                pass

            try:
                href = anchor.get_attribute("href") or ""
            except StaleElementReferenceException:
                continue

            match = re.search(
                r"[?&]v=([A-Za-z0-9_-]{11})",
                href,
            )
            if not match:
                continue

            video_id = match.group(1)

            if (
                not video_id
                or video_id == current_id
                or video_id in seen
            ):
                continue

            seen.add(video_id)

            try:
                title = (
                    anchor.get_attribute("title")
                    or anchor.get_attribute("aria-label")
                    or anchor.get_attribute("textContent")
                    or anchor.text
                    or ""
                ).strip()
            except StaleElementReferenceException:
                title = ""

            if not title:
                try:
                    title = self._driver.execute_script(
                        """
                        const a = arguments[0];
                        let n = a;
                        for (let i = 0; i < 6 && n; i++, n = n.parentElement) {
                            const attrs = [
                                n.getAttribute && n.getAttribute('aria-label'),
                                n.getAttribute && n.getAttribute('title')
                            ];
                            for (const v of attrs) {
                                if (v && String(v).trim()) return String(v).trim();
                            }
                        }
                        return '';
                        """,
                        anchor,
                    ) or ""
                except Exception:
                    title = ""

            position = len(results) + 1
            results.append(
                {
                    "index": position,
                    "video_id": video_id,
                    "url": f"{self.YOUTUBE_HOME}watch?v={video_id}",
                    "title": title or f"Suggested video {position}",
                }
            )

            if len(results) >= max_results:
                break

        return results

    def _refresh_suggestions(self) -> None:
        try:
            suggestions = self._collect_suggestions()
            self.last_suggestion_results = suggestions
            self.last_suggestion_source_video_id = (
                self._current_video_id()
            )

            self.logger.info(
                "[YouTube] Stored %s suggestion result(s) (source=%s).",
                len(suggestions),
                self.last_suggestion_source_video_id,
            )
        except Exception as exc:
            self.logger.warning(
                "[YouTube] Could not refresh suggestions: %s",
                exc,
            )
            self.last_suggestion_results = []
            self.last_suggestion_source_video_id = ""

    def play_suggestion(
        self,
        index: int,
        query: str = "",
    ) -> dict[str, Any]:
        try:
            index = int(index)
        except (TypeError, ValueError):
            return self._result(
                False,
                "youtube_play_suggestion",
                index=index,
                error_type="invalid_index",
            )

        if (
            not self.is_active()
            or self.page_state != self.STATE_WATCH_PAGE
        ):
            return self._result(
                False,
                "youtube_play_suggestion",
                index=index,
                error_type="no_suggestion_context",
            )

        if (
            self.last_results_source != "suggestion"
            or not self.last_suggestion_results
            or (
                self._current_video_id()
                != self.last_suggestion_source_video_id
            )
        ):
            self._refresh_suggestions()

        if not self.last_suggestion_results:
            return self._result(
                False,
                "youtube_play_suggestion",
                index=index,
                error_type="no_suggestion_context",
            )

        results_count = len(self.last_suggestion_results)

        if index < 1 or index > results_count:
            return self._result(
                False,
                "youtube_play_suggestion",
                index=index,
                results_count=results_count,
                error_type="invalid_index",
            )

        item = self.last_suggestion_results[index - 1]
        video_id = item.get("video_id", "")

        try:
            target_anchor = None

            # Exact id lookup inside the live related section first.
            exact_selectors = (
                f"#related a[href*=\"v={video_id}\"]",
                (
                    "ytd-watch-next-secondary-results-renderer "
                    f'a[href*="v={video_id}"]'
                ),
                (
                    "ytd-compact-video-renderer "
                    f'a[href*="v={video_id}"]'
                ),
            )

            for selector in exact_selectors:
                try:
                    candidates = self._driver.find_elements(
                        By.CSS_SELECTOR,
                        selector,
                    )
                except Exception:
                    candidates = []

                for candidate in candidates:
                    try:
                        if candidate.is_displayed() and candidate.is_enabled():
                            target_anchor = candidate
                            break
                    except Exception:
                        continue

                if target_anchor is not None:
                    break

            if target_anchor is None:
                fresh = self._collect_suggestions()

                if (
                    0 <= index - 1 < len(fresh)
                    and fresh[index - 1]["video_id"] == video_id
                ):
                    try:
                        anchors = self._driver.find_elements(
                            By.CSS_SELECTOR,
                            "#related a[href*='/watch?v=']",
                        )
                    except Exception:
                        anchors = []

                    visible_video_anchors: list[Any] = []
                    seen_ids: set[str] = set()

                    for anchor in anchors:
                        try:
                            if not anchor.is_displayed():
                                continue
                            href = anchor.get_attribute("href") or ""
                        except Exception:
                            continue

                        match = re.search(
                            r"[?&]v=([A-Za-z0-9_-]{11})",
                            href,
                        )
                        if not match:
                            continue

                        vid = match.group(1)
                        if vid in seen_ids:
                            continue
                        seen_ids.add(vid)
                        visible_video_anchors.append(anchor)

                    if 0 <= index - 1 < len(visible_video_anchors):
                        target_anchor = visible_video_anchors[index - 1]

            if target_anchor is None:
                return self._result(
                    False,
                    "youtube_play_suggestion",
                    index=index,
                    title=item.get("title"),
                    error_type="suggestion_not_on_screen",
                )

            previous_id = self._current_video_id()

            if not self._click_robust(target_anchor):
                return self._result(
                    False,
                    "youtube_play_suggestion",
                    index=index,
                    title=item.get("title"),
                    error_type="click_failed",
                )

            self._wait(self._WAIT_LONG).until(
                lambda d: (
                    self._current_video_id() != previous_id
                    and self._current_video_id() != ""
                )
            )

            if not self._wait_for_video_ready(self._WAIT_LONG):
                return self._result(
                    False,
                    "youtube_play_suggestion",
                    index=index,
                    title=item.get("title"),
                    error_type="video_not_ready",
                )

        except TimeoutException:
            return self._result(
                False,
                "youtube_play_suggestion",
                index=index,
                title=item.get("title"),
                error_type="video_load_timeout",
            )
        except Exception as exc:
            self.logger.exception(
                "[YouTube] play_suggestion failed: %s",
                exc,
            )
            return self._result(
                False,
                "youtube_play_suggestion",
                index=index,
                error_type=type(exc).__name__,
                error=str(exc),
            )

        self.current_index = index - 1
        self.last_results_source = "suggestion"
        self.page_state = self.STATE_WATCH_PAGE
        self.last_url = self._driver.current_url
        self.last_query = item.get("title", self.last_query)

        time.sleep(0.6)

        state = self._get_player_state()

        self._is_playing = (
            not state["paused"]
            if state is not None
            else None
        )
        self._is_muted = (
            bool(state["muted"])
            if state is not None
            else False
        )

        self._remember_action("play_suggestion")

        return self._result(
            True,
            "youtube_play_suggestion",
            target=item.get("title"),
            index=index,
            title=item.get("title"),
            url=item.get("url"),
            results_count=results_count,
            youtube_active=True,
            verified=True,
            suggestions_count=len(
                self.last_suggestion_results
            ),
        )

    # ==========================================================
    # PLAYER STATE
    # ==========================================================

    @staticmethod
    def _get_active_video_element_js() -> str:
        """
        JS expression resolving the ACTIVE YouTube <video> element.

        ROOT CAUSE of the percentage-volume bug: every player helper below
        used to call `document.querySelector('video')`, which returns the
        FIRST <video> tag anywhere in the document. On the modern YouTube
        DOM that is not guaranteed to be the on-screen player -- e.g. a
        hover-preview thumbnail on Home/search, a Shorts shelf item, or a
        queued/ad <video> can sit earlier in the DOM than the real player.
        When that happened, set_volume()/_verify_volume() would read/write
        the wrong element: the call could still report success (no
        exception, and verification checked the same wrong element), while
        the actual visible player's volume never changed.

        Fix: prefer the <video> that lives inside the currently active
        `.html5-video-player` container (the element YouTube's own player
        controls target), and only fall back to the stable, unique
        `#movie_player` container if that is not present yet. This never
        falls back to a blind, page-wide `document.querySelector('video')`.
        """
        return (
            "(function () {"
            "  var player = document.querySelector('.html5-video-player');"
            "  var v = player ? player.querySelector('video') : null;"
            "  if (v) { return v; }"
            "  var movie = document.getElementById('movie_player');"
            "  if (movie) {"
            "    v = movie.querySelector('video');"
            "    if (v) { return v; }"
            "  }"
            "  return null;"
            "})()"
        )

    def _get_player_state(
        self,
    ) -> Optional[dict[str, Any]]:
        script = (
            "var v = " + self._get_active_video_element_js() + "; "
            "if (!v) { return null; } "
            "return {"
            "  paused: v.paused,"
            "  muted: v.muted,"
            "  volume: v.volume,"
            "  currentTime: v.currentTime,"
            "  duration: v.duration"
            "};"
        )

        try:
            return self._driver.execute_script(script)
        except Exception:
            return None

    def _set_video_property(
        self,
        js_statement: str,
    ) -> bool:
        script = (
            "var v = " + self._get_active_video_element_js() + "; "
            "if (!v) { return false; } "
            + js_statement
            + " return true;"
        )

        try:
            return bool(
                self._driver.execute_script(script)
            )
        except Exception:
            return False

    def _ad_is_showing(self) -> bool:
        script = """
        var p = document.querySelector('.html5-video-player');
        return !!(
            p &&
            (
                p.classList.contains('ad-showing') ||
                p.classList.contains('ad-interrupting')
            )
        );
        """

        try:
            return bool(
                self._driver.execute_script(script)
            )
        except Exception:
            return False

    # ==========================================================
    # PLAY / PAUSE / RESUME
    # ==========================================================

    def play(self) -> dict[str, Any]:
        if not self.is_active() or self._native_mode:
            # Prefer native when Selenium session is missing, or already
            # controlling the user's browser.
            if not (self.active and self._driver_alive() and not self._native_mode):
                native = self._native_fallback("play")
                if native.get("success") or native.get("error_type") != "no_youtube_window":
                    return native
                return self._result(
                    False,
                    "youtube_play",
                    error_type="no_active_session",
                    message=(
                        "JARVIS Chrome session নেই এবং YouTube window-ও পাওয়া যায়নি।"
                    ),
                )

        state = self._get_player_state()

        if state is None:
            return self._result(
                False,
                "youtube_play",
                error_type="no_active_video",
            )

        if state["paused"] is False:
            self._is_playing = True
            return self._result(
                True,
                "youtube_play",
                youtube_active=True,
                already_playing=True,
            )

        self._set_video_property("v.play();")
        time.sleep(0.25)

        new_state = self._get_player_state()

        if (
            new_state is not None
            and new_state["paused"] is False
        ):
            self._is_playing = True
            return self._result(
                True,
                "youtube_play",
                youtube_active=True,
            )

        try:
            button = self._driver.find_element(
                By.CSS_SELECTOR,
                ".ytp-play-button",
            )
            self._click_robust(button)
            time.sleep(0.25)
        except Exception:
            pass

        final_state = self._get_player_state()

        success = (
            final_state is not None
            and final_state["paused"] is False
        )

        self._is_playing = (
            not final_state["paused"]
            if final_state is not None
            else None
        )

        return self._result(
            success,
            "youtube_play",
            youtube_active=self.active,
        )

    def pause(self) -> dict[str, Any]:
        if not self.is_active() or self._native_mode:
            if not (self.active and self._driver_alive() and not self._native_mode):
                native = self._native_fallback("pause")
                if native.get("success") or native.get("error_type") != "no_youtube_window":
                    return native
                return self._result(
                    False,
                    "youtube_pause",
                    error_type="no_active_session",
                    message=(
                        "JARVIS Chrome session নেই এবং YouTube window-ও পাওয়া যায়নি।"
                    ),
                )

        state = self._get_player_state()

        if state is None:
            return self._result(
                False,
                "youtube_pause",
                error_type="no_active_video",
            )

        if state["paused"] is True:
            self._is_playing = False
            return self._result(
                True,
                "youtube_pause",
                youtube_active=True,
                already_paused=True,
            )

        self._set_video_property("v.pause();")
        time.sleep(0.2)

        new_state = self._get_player_state()

        success = (
            new_state is not None
            and new_state["paused"] is True
        )

        self._is_playing = (
            not new_state["paused"]
            if new_state is not None
            else None
        )

        return self._result(
            success,
            "youtube_pause",
            youtube_active=True,
        )

    def resume(self) -> dict[str, Any]:
        result = self.play()
        result["action"] = "youtube_resume"
        return result

    # ==========================================================
    # SKIP AD
    # ==========================================================

    def skip_ad(self) -> dict[str, Any]:
        if not self.is_active():
            return self._result(
                False,
                "youtube_skip_ad",
                error_type="no_active_session",
            )

        if not self._ad_is_showing():
            return self._result(
                False,
                "youtube_skip_ad",
                error_type="no_ad_playing",
                ad_playing=False,
            )

        skip_button = None

        try:
            skip_button = self._wait(
                self._WAIT_SHORT
            ).until(
                EC.element_to_be_clickable(
                    (
                        By.CSS_SELECTOR,
                        ", ".join(
                            self._AD_SKIP_BUTTON_SELECTORS
                        ),
                    )
                )
            )
        except Exception:
            skip_button = None

        if skip_button is None:
            return self._result(
                False,
                "youtube_skip_ad",
                error_type="ad_not_skippable_yet",
                ad_playing=True,
                skippable=False,
            )

        if not self._click_robust(skip_button):
            return self._result(
                False,
                "youtube_skip_ad",
                error_type="skip_click_failed",
                ad_playing=True,
                skippable=True,
            )

        time.sleep(0.3)

        ad_still_showing = self._ad_is_showing()
        success = not ad_still_showing

        self._remember_action("skip_ad")

        return self._result(
            success,
            "youtube_skip_ad",
            youtube_active=self.active,
            ad_playing=ad_still_showing,
            skippable=True,
        )

    # ==========================================================
    # NEXT / PREVIOUS
    # ==========================================================

    def next(self) -> dict[str, Any]:
        # User-opened YouTube: Shift+N works without JARVIS search context.
        if self._native_mode or (
            not self.is_active() or self.current_index is None
        ):
            if not (self.active and self._driver_alive() and self.current_index is not None and not self._native_mode):
                native = self._native_fallback("next")
                if native.get("success"):
                    return native
                if self.current_index is None and not self._driver_alive():
                    return native if native.get("error_type") else self._result(
                        False,
                        "youtube_next",
                        error_type="no_playback_context",
                    )

        if self.current_index is None:
            return self._result(
                False,
                "youtube_next",
                error_type="no_playback_context",
            )

        target_index = self.current_index + 2

        if self.last_results_source == "suggestion":
            if not self.last_suggestion_results:
                return self._result(
                    False,
                    "youtube_next",
                    error_type="no_playback_context",
                )
            return self.play_suggestion(target_index)

        if self.last_results_source == "home":
            if not self.last_search_results:
                return self._result(
                    False,
                    "youtube_next",
                    error_type="no_playback_context",
                )
            return self.play_home_result(target_index)

        if not self.last_search_results:
            return self._result(
                False,
                "youtube_next",
                error_type="no_playback_context",
            )

        return self.play_result(target_index)

    def previous(self) -> dict[str, Any]:
        if self._native_mode or (
            not self.is_active() or self.current_index is None
        ):
            if not (self.active and self._driver_alive() and self.current_index is not None and not self._native_mode):
                native = self._native_fallback("previous")
                if native.get("success"):
                    return native
                if self.current_index is None and not self._driver_alive():
                    return native if native.get("error_type") else self._result(
                        False,
                        "youtube_previous",
                        error_type="no_playback_context",
                    )

        if self.current_index is None:
            return self._result(
                False,
                "youtube_previous",
                error_type="no_playback_context",
            )

        target_index = self.current_index

        if self.last_results_source == "suggestion":
            if not self.last_suggestion_results:
                return self._result(
                    False,
                    "youtube_previous",
                    error_type="no_playback_context",
                )
            return self.play_suggestion(target_index)

        if self.last_results_source == "home":
            if not self.last_search_results:
                return self._result(
                    False,
                    "youtube_previous",
                    error_type="no_playback_context",
                )
            return self.play_home_result(target_index)

        if not self.last_search_results:
            return self._result(
                False,
                "youtube_previous",
                error_type="no_playback_context",
            )

        return self.play_result(target_index)

    # ==========================================================
    # VOLUME
    # ==========================================================

    def volume_up(self) -> dict[str, Any]:
        if not self.is_active() or self._native_mode:
            if not (self.active and self._driver_alive() and not self._native_mode):
                native = self._native_fallback("volume_up")
                if native.get("success") or native.get("error_type") != "no_youtube_window":
                    return native
                return self._result(
                    False,
                    "youtube_volume_up",
                    error_type="no_active_session",
                )

        state = self._get_player_state()

        if state is None:
            return self._result(
                False,
                "youtube_volume_up",
                error_type="no_active_video",
            )

        target = min(
            1.0,
            round(float(state["volume"]) + 0.05, 2),
        )

        ok = self._set_video_property(
            f"v.volume = {target}; v.muted = false;"
        )
        ok = bool(
            ok and self._verify_volume(target)
        )

        if ok:
            self._is_muted = False

        self._remember_action("volume_up")

        return self._result(
            ok,
            "youtube_volume_up",
            volume_percent=int(round(target * 100)),
            youtube_active=self.active,
        )

    def volume_down(self) -> dict[str, Any]:
        if not self.is_active() or self._native_mode:
            if not (self.active and self._driver_alive() and not self._native_mode):
                native = self._native_fallback("volume_down")
                if native.get("success") or native.get("error_type") != "no_youtube_window":
                    return native
                return self._result(
                    False,
                    "youtube_volume_down",
                    error_type="no_active_session",
                )

        state = self._get_player_state()

        if state is None:
            return self._result(
                False,
                "youtube_volume_down",
                error_type="no_active_video",
            )

        target = max(
            0.0,
            round(float(state["volume"]) - 0.05, 2),
        )

        # FIXED: the old implementation used `ok` before defining it.
        ok = self._set_video_property(
            f"v.volume = {target}; v.muted = false;"
        )
        ok = bool(
            ok and self._verify_volume(target)
        )

        if ok:
            self._is_muted = False

        self._remember_action("volume_down")

        return self._result(
            ok,
            "youtube_volume_down",
            volume_percent=int(round(target * 100)),
            youtube_active=self.active,
        )

    def set_volume(
        self,
        percent: Any = 0,
        **_ignored: Any,
    ) -> dict[str, Any]:
        try:
            requested = int(round(float(percent)))
        except (TypeError, ValueError):
            return self._result(
                False,
                "youtube_set_volume",
                error_type="invalid_percent",
            )

        if not self.is_active():
            return self._result(
                False,
                "youtube_set_volume",
                error_type="no_active_session",
            )

        if self._get_player_state() is None:
            return self._result(
                False,
                "youtube_set_volume",
                error_type="no_active_video",
            )

        requested_clamped = max(
            0,
            min(100, requested),
        )
        target = requested_clamped / 100.0

        ok = self._set_video_property(
            f"v.volume = {target}; v.muted = false;"
        )
        ok = bool(
            ok and self._verify_volume(target)
        )

        if ok:
            self._is_muted = False

        self._remember_action("set_volume")

        return self._result(
            ok,
            "youtube_set_volume",
            requested_percent=requested_clamped,
            achieved_percent=(
                requested_clamped if ok else None
            ),
            exact=True,
            youtube_active=self.active,
        )

    # ==========================================================
    # MUTE / UNMUTE
    # ==========================================================

    def mute(self) -> dict[str, Any]:
        if not self.is_active() or self._native_mode:
            if not (self.active and self._driver_alive() and not self._native_mode):
                native = self._native_fallback("mute")
                if native.get("success") or native.get("error_type") != "no_youtube_window":
                    return native
                return self._result(
                    False,
                    "youtube_mute",
                    error_type="no_active_session",
                )

        state = self._get_player_state()

        if state is None:
            return self._result(
                False,
                "youtube_mute",
                error_type="no_active_video",
            )

        if state["muted"]:
            self._is_muted = True
            return self._result(
                True,
                "youtube_mute",
                youtube_active=self.active,
                already_muted=True,
            )

        ok = self._set_video_property(
            "v.muted = true;"
        )

        if ok:
            self._is_muted = True

        return self._result(
            ok,
            "youtube_mute",
            youtube_active=self.active,
        )

    def unmute(self) -> dict[str, Any]:
        if not self.is_active() or self._native_mode:
            if not (self.active and self._driver_alive() and not self._native_mode):
                native = self._native_fallback("unmute")
                if native.get("success") or native.get("error_type") != "no_youtube_window":
                    return native
                return self._result(
                    False,
                    "youtube_unmute",
                    error_type="no_active_session",
                )

        if not self.is_active():
            return self._result(
                False,
                "youtube_unmute",
                error_type="no_active_session",
            )

        state = self._get_player_state()

        if state is None:
            return self._result(
                False,
                "youtube_unmute",
                error_type="no_active_video",
            )

        if not state["muted"]:
            self._is_muted = False
            return self._result(
                True,
                "youtube_unmute",
                youtube_active=self.active,
                already_unmuted=True,
            )

        ok = self._set_video_property(
            "v.muted = false;"
        )

        if ok:
            self._is_muted = False

        return self._result(
            ok,
            "youtube_unmute",
            youtube_active=self.active,
        )

    # ==========================================================
    # SEEK
    # ==========================================================

    def seek_forward(
        self,
        seconds: int = 10,
    ) -> dict[str, Any]:
        if not self.is_active():
            return self._result(
                False,
                "youtube_seek_forward",
                error_type="no_active_session",
            )

        try:
            seconds = int(seconds)
        except (TypeError, ValueError):
            seconds = 10

        if seconds <= 0:
            seconds = 10

        ok = self._set_video_property(
            f"""
            v.currentTime = Math.min(
                v.duration || Infinity,
                v.currentTime + {seconds}
            );
            """
        )

        return self._result(
            ok,
            "youtube_seek_forward",
            seconds=seconds,
            requested_seconds=seconds,
            youtube_active=self.active,
        )

    def seek_backward(
        self,
        seconds: int = 10,
    ) -> dict[str, Any]:
        if not self.is_active():
            return self._result(
                False,
                "youtube_seek_backward",
                error_type="no_active_session",
            )

        try:
            seconds = int(seconds)
        except (TypeError, ValueError):
            seconds = 10

        if seconds <= 0:
            seconds = 10

        ok = self._set_video_property(
            f"""
            v.currentTime = Math.max(
                0,
                v.currentTime - {seconds}
            );
            """
        )

        return self._result(
            ok,
            "youtube_seek_backward",
            seconds=seconds,
            requested_seconds=seconds,
            youtube_active=self.active,
        )

    # ==========================================================
    # SCROLL
    # ==========================================================

    def scroll_down(self) -> dict[str, Any]:
        if not self.is_active():
            return self._result(
                False,
                "youtube_scroll_down",
                error_type="no_active_session",
            )

        try:
            ActionChains(
                self._driver
            ).send_keys(
                Keys.PAGE_DOWN
            ).perform()
            ok = True
        except Exception:
            ok = False

        return self._result(
            ok,
            "youtube_scroll_down",
            youtube_active=self.active,
            page_state=self.page_state,
        )

    def scroll_up(self) -> dict[str, Any]:
        if not self.is_active():
            return self._result(
                False,
                "youtube_scroll_up",
                error_type="no_active_session",
            )

        try:
            ActionChains(
                self._driver
            ).send_keys(
                Keys.PAGE_UP
            ).perform()
            ok = True
        except Exception:
            ok = False

        return self._result(
            ok,
            "youtube_scroll_up",
            youtube_active=self.active,
            page_state=self.page_state,
        )

    # ==========================================================
    # FULLSCREEN
    # ==========================================================

    def fullscreen(self) -> dict[str, Any]:
        if (
            not self.is_active()
            or self.page_state != self.STATE_WATCH_PAGE
        ):
            return self._result(
                False,
                "youtube_fullscreen",
                error_type="no_active_video",
            )

        try:
            button = self._driver.find_element(
                By.CSS_SELECTOR,
                ".ytp-fullscreen-button",
            )
            self._driver.execute_script(
                "arguments[0].scrollIntoView({block:'center'});",
                button,
            )
            time.sleep(0.1)

            # Real WebDriver click; intentionally no JS click fallback here.
            button.click()
            ok = True

        except NoSuchElementException:
            try:
                video = self._driver.find_element(
                    By.TAG_NAME,
                    "video",
                )
                ActionChains(
                    self._driver
                ).move_to_element(
                    video
                ).click().send_keys("f").perform()
                ok = True
            except Exception:
                ok = False

        except Exception:
            try:
                video = self._driver.find_element(
                    By.TAG_NAME,
                    "video",
                )
                ActionChains(
                    self._driver
                ).move_to_element(
                    video
                ).click().send_keys("f").perform()
                ok = True
            except Exception:
                ok = False

        return self._result(
            ok,
            "youtube_fullscreen",
            youtube_active=self.active,
        )

    def exit_fullscreen(self) -> dict[str, Any]:
        if not self.is_active():
            return self._result(
                False,
                "youtube_exit_fullscreen",
                error_type="no_active_session",
            )

        try:
            ActionChains(
                self._driver
            ).send_keys(
                Keys.ESCAPE
            ).perform()
            ok = True
        except Exception:
            ok = False

        return self._result(
            ok,
            "youtube_exit_fullscreen",
            youtube_active=self.active,
        )

    # ==========================================================
    # STOP
    # ==========================================================

    def stop(self) -> dict[str, Any]:
        result = self.pause()
        result["action"] = "youtube_stop"
        return result

    # ==========================================================
    # EXECUTE
    # ==========================================================

    def execute(
        self,
        action: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        action = str(action or "").strip().lower()

        aliases = {
            "open": "open",
            "youtube_open": "open",
            "search": "search",
            "youtube_search": "search",

            "play": "play",
            "youtube_play": "play",
            "play_first": "play_first",
            "play_first_video": "play_first",
            "youtube_play_first": "play_first",
            "play_result": "play_result",
            "play_video_result": "play_result",
            "youtube_play_result": "play_result",

            "play_home_result": "play_home_result",
            "play_home_video": "play_home_result",
            "play_dashboard_result": "play_home_result",
            "youtube_play_home_result": "play_home_result",

            "play_suggestion": "play_suggestion",
            "play_suggested_video": "play_suggestion",
            "youtube_play_suggestion": "play_suggestion",

            "pause": "pause",
            "youtube_pause": "pause",
            "resume": "resume",
            "youtube_resume": "resume",

            "skip": "skip_ad",
            "skip_ad": "skip_ad",
            "youtube_skip_ad": "skip_ad",
            "skip_ads": "skip_ad",
            "skip_advertisement": "skip_ad",

            "next": "next",
            "next_video": "next",
            "youtube_next": "next",
            "previous": "previous",
            "previous_video": "previous",
            "youtube_previous": "previous",

            "volume_up": "volume_up",
            "youtube_volume_up": "volume_up",
            "volume_down": "volume_down",
            "youtube_volume_down": "volume_down",
            "set_volume": "set_volume",
            "youtube_set_volume": "set_volume",
            "volume_percent": "set_volume",

            "mute": "mute",
            "youtube_mute": "mute",
            "unmute": "unmute",
            "youtube_unmute": "unmute",

            "seek_forward": "seek_forward",
            "youtube_seek_forward": "seek_forward",
            "seek_backward": "seek_backward",
            "youtube_seek_backward": "seek_backward",

            "fullscreen": "fullscreen",
            "youtube_fullscreen": "fullscreen",
            "exit_fullscreen": "exit_fullscreen",
            "youtube_exit_fullscreen": "exit_fullscreen",

            "stop": "stop",
            "youtube_stop": "stop",

            "scroll_down": "scroll_down",
            "youtube_scroll_down": "scroll_down",
            "scroll_up": "scroll_up",
            "youtube_scroll_up": "scroll_up",
        }

        method_name = aliases.get(action)

        if method_name is None:
            return self._result(
                False,
                action or "unknown",
                error_type="unknown_youtube_action",
            )

        try:
            if method_name == "open":
                query = (
                    kwargs.get("query")
                    or kwargs.get("target")
                    or ""
                )
                return self.open(
                    str(query).strip()
                )

            if method_name == "search":
                query = (
                    kwargs.get("query")
                    or kwargs.get("target")
                    or ""
                )
                play_after_search = bool(
                    kwargs.get(
                        "play_after_search",
                        False,
                    )
                )
                return self.search(
                    str(query).strip(),
                    play_after_search=play_after_search,
                )

            if method_name == "play_first":
                query = (
                    kwargs.get("query")
                    or kwargs.get("target")
                    or self.last_query
                    or ""
                )
                return self.play_first_result(
                    query=str(query).strip()
                )

            if method_name == "play_result":
                index = kwargs.get("index", 1)
                query = (
                    kwargs.get("query")
                    or kwargs.get("target")
                    or ""
                )
                return self.play_result(
                    index,
                    query=str(query).strip(),
                )

            if method_name == "play_home_result":
                index = kwargs.get("index", 1)
                query = (
                    kwargs.get("query")
                    or kwargs.get("target")
                    or ""
                )
                return self.play_home_result(
                    index,
                    query=str(query).strip(),
                )

            if method_name == "play_suggestion":
                index = kwargs.get("index", 1)
                query = (
                    kwargs.get("query")
                    or kwargs.get("target")
                    or ""
                )
                return self.play_suggestion(
                    index,
                    query=str(query).strip(),
                )

            if method_name == "set_volume":
                percent = kwargs.get(
                    "percent",
                    kwargs.get("query", 0),
                )
                return self.set_volume(percent)

            if method_name in {
                "seek_forward",
                "seek_backward",
            }:
                seconds = kwargs.get(
                    "seconds",
                    10,
                )
                return getattr(
                    self,
                    method_name,
                )(seconds=seconds)

            return getattr(
                self,
                method_name,
            )()

        except Exception as exc:
            self.logger.exception(
                "[YouTube] Action failed: %s",
                exc,
            )
            return self._result(
                False,
                action,
                error_type=type(exc).__name__,
                error=str(exc),
            )

    # ==========================================================
    # STATUS
    # ==========================================================

    def get_status(self) -> dict[str, Any]:
        active_list = (
            self.last_suggestion_results
            if self.last_results_source == "suggestion"
            else self.last_search_results
        )

        current_video: Optional[dict[str, Any]] = None

        if (
            self.current_index is not None
            and 0 <= self.current_index < len(active_list)
        ):
            item = active_list[self.current_index]
            current_video = {
                "title": item.get("title"),
                "url": item.get("url"),
            }

        return {
            "available": True,
            "controller": "YouTubeController",
            "method": "selenium (real DOM interaction)",
            "active": self.active,
            "browser_alive": self._driver_alive(),
            "browser_profile": self._profile_dir,
            "profile_name": self._profile_name,
            "debug_port": self._debug_port,
            "persistent_session": True,
            "cdp_reachable": self._remote_debugging_reachable(),
            "page_state": self.page_state,
            "is_playing": self._is_playing,
            "is_muted": self._is_muted,
            "last_query": self.last_query,
            "last_url": self.last_url,
            "last_search_url": self.last_search_url,
            "results_source": self.last_results_source,
            "results_count": len(active_list),
            "current_index": (
                self.current_index + 1
                if self.current_index is not None
                else None
            ),
            "current_video": current_video,
            "last_action": self.last_action,
            "suggestions_count": len(
                self.last_suggestion_results
            ),
            "supports": [
                "open",
                "search",
                "play",
                "play_first",
                "play_result",
                "play_home_result",
                "play_suggestion",
                "pause",
                "resume",
                "skip_ad",
                "next",
                "previous",
                "volume_up",
                "volume_down",
                "set_volume",
                "mute",
                "unmute",
                "seek_forward",
                "seek_backward",
                "fullscreen",
                "exit_fullscreen",
                "stop",
                "scroll_down",
                "scroll_up",
            ],
        }

    # ==========================================================
    # CLEANUP
    # ==========================================================

    def shutdown(self) -> None:
        """
        Clean Selenium/driver shutdown.

        The persistent profile remains on disk, so cookies and YouTube login
        survive future JARVIS runs.

        Note: this does not intentionally delete the profile.
        """
        with self._session_lock:
            self._quit_driver_quietly()

            self.active = False
            self.page_state = self.STATE_IDLE
            self._is_playing = None

            try:
                self._executor.shutdown(
                    wait=False,
                    cancel_futures=True,
                )
            except TypeError:
                self._executor.shutdown(wait=False)
            except Exception:
                pass

            self.logger.info(
                "[YouTube] Controller shutdown complete. Persistent Chrome "
                "profile preserved at %s.",
                self._profile_dir
            )