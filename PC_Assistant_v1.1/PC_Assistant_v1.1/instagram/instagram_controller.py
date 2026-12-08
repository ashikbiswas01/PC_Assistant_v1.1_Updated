from __future__ import annotations

import concurrent.futures
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Optional

from core.logger import get_logger

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options as ChromeOptions
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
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

import urllib.error
import urllib.request


class InstagramController:
    """
    Persistent, real-browser Instagram controller for JARVIS.

    Architecture (mirrors YouTubeController)
    -----------------------------------------
    JARVIS owns a SEPARATE, dedicated Chrome profile + fixed CDP port for
    Instagram, independent from the YouTube controller's profile/port. Both
    can run at the same time without interfering with each other:

        <JARVIS1>\\data\\instagram_chrome_profile   (CDP port 9224 by default)
        <JARVIS1>\\data\\youtube_chrome_profile     (CDP port 9223)

    The profile is persistent, not temporary. Sign into Instagram once in
    the JARVIS-owned Chrome window; cookies/session survive future runs.
    JARVIS never automates login, never collects a password/OTP, and never
    attempts to bypass a checkpoint or CAPTCHA. If Instagram is not logged
    in, every action fails fast with a clear "login_required" error instead
    of guessing.

    Content-context model
    ----------------------
    Unlike YouTube search results (a stable, indexable list), the Instagram
    Reels/feed is an infinite, client-rendered stream with no stable per-item
    URL while scrolling. Instead of tracking a numeric index, this controller
    re-locates the CURRENTLY VISIBLE reel/post live, in the DOM, at the
    moment an action (like/save/comment/share) executes. This is what makes
    "next reel" -> "like" -> "next reel" -> "like" always act on the reel
    the user is actually looking at, without a fragile index that could get
    out of sync with real scrolling/autoplay.

    Selector strategy
    ------------------
    Instagram ships obfuscated, frequently-rotated CSS class names. This
    controller therefore prefers, in order:
      1. Accessible attributes (svg[aria-label=...], button text)
      2. Stable structural tags (article, video, textarea)
      3. Keyboard shortcuts (ArrowDown/ArrowUp for Reels navigation)
    All such selectors are centralized as class-level tuples below so a
    future Instagram UI change only requires editing one place.
    """

    IG_HOME = "https://www.instagram.com/"
    IG_REELS = "https://www.instagram.com/reels/"
    IG_DIRECT_INBOX = "https://www.instagram.com/direct/inbox/"
    IG_EXPLORE = "https://www.instagram.com/explore/"

    STATE_IDLE = "IDLE"
    STATE_HOME = "HOME"
    STATE_REELS = "REELS"
    STATE_MESSAGES = "MESSAGES"
    STATE_EXPLORE = "EXPLORE"
    STATE_PROFILE = "PROFILE"
    STATE_ERROR = "ERROR"

    _WAIT_SHORT = 4
    _WAIT_MEDIUM = 10
    _WAIT_LONG = 15

    # ==========================================================
    # CENTRALIZED SELECTORS
    # ==========================================================
    # aria-label text Instagram's web app currently uses for icon
    # buttons. Kept as tuples (not single strings) so alternate
    # labels/locales can be added later without touching call sites.

    ARIA_LIKE = ("Like",)
    ARIA_UNLIKE = ("Unlike",)
    ARIA_SAVE = ("Save",)
    ARIA_UNSAVE = ("Remove",)
    ARIA_COMMENT = ("Comment",)
    ARIA_SHARE = ("Share Post", "Share")
    ARIA_MUTE = ("Mute", "Audio")
    ARIA_UNMUTE = ("Unmute",)
    ARIA_NEW_MESSAGE = ("New message",)
    ARIA_MESSENGER = ("Messenger", "Direct")
    ARIA_REELS_NAV = ("Reels",)
    ARIA_HOME_NAV = ("Home",)
    ARIA_SEARCH_NAV = ("Search",)
    ARIA_EXPLORE_NAV = ("Explore",)

    _COOKIE_CONSENT_XPATHS = (
        "//button[contains(., 'Allow all cookies')]",
        "//button[contains(., 'Allow essential and optional cookies')]",
        "//button[contains(., 'Only allow essential cookies')]",
    )

    _DISMISS_POPUP_XPATHS = (
        "//button[contains(., 'Not Now')]",
        "//button[contains(., 'Not now')]",
        "//button[contains(., 'Cancel')]",
    )

    _LOGIN_FORM_SELECTORS = (
        "input[name='username']",
        "input[name='password']",
        "form[id='loginForm']",
    )

    def __init__(
        self,
        chrome_binary_path: Optional[str] = None,
        profile_dir: Optional[str] = None,
    ) -> None:
        self.logger = get_logger("InstagramController")

        if _SELENIUM_IMPORT_ERROR is not None:
            raise RuntimeError(
                "InstagramController requires the 'selenium' package. "
                "Run: pip install selenium "
                f"(original import error: {_SELENIUM_IMPORT_ERROR})"
            )

        self._chrome_binary_path = (
            chrome_binary_path
            or os.environ.get("JARVIS_CHROME_PATH")
            or None
        )

        # ---------------------------------------------------------------
        # PERSISTENT JARVIS-OWNED PROFILE (separate from YouTube's)
        # ---------------------------------------------------------------
        project_root = os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))
        )
        default_profile_dir = os.path.join(
            project_root,
            "data",
            "instagram_chrome_profile",
        )

        self._profile_dir = (
            profile_dir
            or os.environ.get("JARVIS_INSTAGRAM_CHROME_PROFILE_DIR")
            or default_profile_dir
        )
        self._profile_name = (
            os.environ.get("JARVIS_INSTAGRAM_CHROME_PROFILE_NAME")
            or "Default"
        )

        # Fixed CDP endpoint used by the JARVIS-owned Instagram browser.
        # Distinct port from YouTube's (9223) so both can run together.
        self._debug_port = int(
            os.environ.get("JARVIS_INSTAGRAM_CHROME_DEBUG_PORT", "9224")
        )

        self._cdp_start_timeout = float(
            os.environ.get("JARVIS_INSTAGRAM_CHROME_CDP_TIMEOUT", "8")
        )
        self._launch_timeout_seconds = float(
            os.environ.get("JARVIS_INSTAGRAM_CHROME_LAUNCH_TIMEOUT", "15")
        )

        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="jarvis-ig-chrome",
        )
        self._session_lock = threading.RLock()

        self._driver: Optional["webdriver.Chrome"] = None
        self._driver_attached = False

        self.active: bool = False
        self.page_state: str = self.STATE_IDLE
        self.last_action: str = ""

        # ------------------------------------------------------
        # LIGHTWEIGHT STATE MANAGEMENT (spec section N)
        # ------------------------------------------------------
        self.current_page: str = ""
        self.current_section: str = ""
        self.current_content_type: Optional[str] = None
        self.current_content_index: Optional[int] = None
        self.current_profile: str = ""
        self.current_conversation: str = ""
        self.logged_in_state: Optional[bool] = None

        # Multi-turn "awaiting text" state (comment / DM compose).
        self._pending_action: Optional[str] = None
        self._pending_target: str = ""
        # Numbered Instagram Share state. Populated only from the currently
        # open Share dialog; never guessed from friend names.
        self._share_candidates: list[dict[str, Any]] = []
        self._share_selected_index: Optional[int] = None

        os.makedirs(self._profile_dir, exist_ok=True)

        self.logger.info(
            "Instagram controller initialized (persistent Selenium engine)."
        )
        self.logger.info(
            "[Instagram] Persistent JARVIS Chrome profile: %s "
            "(profile=%s, CDP=%s)",
            self._profile_dir,
            self._profile_name,
            self._debug_port,
        )

    # ==========================================================
    # RESULT
    # ==========================================================

    @staticmethod
    def _result(success: bool, action: str, **kwargs: Any) -> dict[str, Any]:
        result: dict[str, Any] = {
            "success": bool(success),
            "action": action,
            "source": "instagram",
            "handled": True,
        }
        result.update(kwargs)
        return result

    def _remember_action(self, action: str) -> None:
        self.last_action = str(action or "")

    # ==========================================================
    # CHROME / PROFILE HELPERS (mirrors YouTubeController pattern)
    # ==========================================================

    def _resolve_chrome_executable(self) -> Optional[str]:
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
                    local, "Google", "Chrome", "Application", "chrome.exe"
                ),
                os.path.join(
                    program, "Google", "Chrome", "Application", "chrome.exe"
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
            ("chrome.exe",)
            if system == "Windows"
            else ("google-chrome", "google-chrome-stable", "chromium")
        ):
            resolved = shutil.which(command)
            if resolved:
                return resolved

        return None

    def _is_chrome_process_running(self) -> Optional[bool]:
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
        chrome_running = self._is_chrome_process_running()
        if chrome_running is not False:
            self.logger.debug(
                "[Instagram] Skipping profile-lock cleanup because Chrome "
                "is running or its status is unknown."
            )
            return

        for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            try:
                path = os.path.join(self._profile_dir, name)
                if os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass

    # ==========================================================
    # CDP
    # ==========================================================

    def _cdp_url(self, path: str = "/json/version") -> str:
        return f"http://127.0.0.1:{self._debug_port}{path}"

    def _remote_debugging_reachable(self) -> bool:
        try:
            with urllib.request.urlopen(
                self._cdp_url("/json/version"), timeout=1.0
            ) as response:
                status = getattr(response, "status", 200)
                return int(status) == 200
        except (urllib.error.URLError, OSError, ValueError):
            return False
        except Exception:
            return False

    def _wait_for_cdp(self, timeout: Optional[float] = None) -> bool:
        timeout_value = (
            self._cdp_start_timeout if timeout is None else float(timeout)
        )
        deadline = time.monotonic() + max(0.5, timeout_value)
        while time.monotonic() < deadline:
            if self._remote_debugging_reachable():
                return True
            time.sleep(0.2)
        return False

    # ==========================================================
    # DRIVER LIFECYCLE (mirrors YouTubeController pattern)
    # ==========================================================

    def _create_chrome_blocking(
        self,
        options: "ChromeOptions",
        timeout_seconds: Optional[float] = None,
    ) -> "webdriver.Chrome":
        timeout = (
            self._launch_timeout_seconds
            if timeout_seconds is None
            else float(timeout_seconds)
        )
        future = self._executor.submit(webdriver.Chrome, options=options)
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

    def _build_attach_options(self) -> "ChromeOptions":
        options = ChromeOptions()
        options.debugger_address = f"127.0.0.1:{self._debug_port}"
        return options

    def _attach_driver(self, timeout_seconds: float = 5.0) -> bool:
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
            return True
        except Exception as exc:
            self.logger.debug(
                "[Instagram] Attach failed: %s", exc
            )
            return False

    def _launch_managed_chrome_fast(self) -> bool:
        executable = self._resolve_chrome_executable()
        if not executable:
            self.logger.error(
                "[Instagram] Chrome executable could not be resolved."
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
            self.IG_HOME,
        ]

        creationflags = 0
        if platform.system() == "Windows":
            creationflags = getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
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
                "[Instagram] Managed Chrome launch failed: %s", exc
            )
            return False

        self.logger.info(
            "[Instagram] Started JARVIS Chrome process (pid=%s) with "
            "persistent profile and CDP port %s.",
            getattr(process, "pid", "?"),
            self._debug_port,
        )

        if not self._wait_for_cdp():
            self.logger.error(
                "[Instagram] Chrome started, but CDP port %s did not "
                "become reachable within %.1fs.",
                self._debug_port,
                self._cdp_start_timeout,
            )
            return False

        return True

    def _launch_driver(self) -> bool:
        with self._session_lock:
            return self._launch_driver_locked()

    def _launch_driver_locked(self) -> bool:
        if self._driver_alive():
            return True

        self._driver = None
        self._driver_attached = False

        if self._remote_debugging_reachable():
            if self._attach_driver():
                return True
            self.logger.warning(
                "[Instagram] CDP endpoint was reachable but Selenium "
                "could not attach; attempting a fresh browser launch."
            )

        if not self._launch_managed_chrome_fast():
            self.logger.error(
                "[Instagram] Could not start a controllable Chrome session."
            )
            return False

        if self._attach_driver(timeout_seconds=6.0):
            self.logger.info(
                "[Instagram] JARVIS Selenium session attached successfully."
            )
            return True

        self.logger.error(
            "[Instagram] Chrome is running on CDP port %s, but Selenium "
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
        with self._session_lock:
            if self._driver_alive():
                return True

            was_active = self.active
            self._driver = None
            self._driver_attached = False
            self.active = False
            self.page_state = self.STATE_IDLE

            if was_active:
                self.logger.info(
                    "[Instagram] Previous JARVIS Chrome session is no "
                    "longer alive; relaunching the persistent session."
                )

            return self._launch_driver_locked()

    def _quit_driver_quietly(self) -> None:
        if self._driver is not None:
            try:
                self._driver.quit()
            except Exception:
                pass
        self._driver = None
        self._driver_attached = False

    def is_active(self) -> bool:
        if not self.active:
            return False
        if not self._driver_alive():
            self.active = False
            self.page_state = self.STATE_IDLE
            return False
        return True

    def invalidate_session(self) -> None:
        self._quit_driver_quietly()
        self.active = False
        self.page_state = self.STATE_IDLE
        self.logger.info(
            "[Instagram] Session invalidated; persistent profile remains "
            "intact."
        )

    # ==========================================================
    # SMALL DOM HELPERS
    # ==========================================================

    def _on_instagram_domain(self) -> bool:
        try:
            return "instagram.com" in (self._driver.current_url or "").lower()
        except Exception:
            return False

    def _click_robust(self, element: Any) -> bool:
        try:
            self._driver.execute_script(
                "arguments[0].scrollIntoView({block:'center'});", element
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

        try:
            self._driver.execute_script("arguments[0].click();", element)
            return True
        except Exception:
            return False

    def _find_first_visible(self, selectors: tuple[str, ...]) -> Optional[Any]:
        for selector in selectors:
            try:
                elements = self._driver.find_elements(
                    By.CSS_SELECTOR, selector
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

    def _dismiss_popups(self) -> None:
        """
        Dismiss cookie-consent banners and "Turn on Notifications" /
        "Save your login info" dialogs Instagram frequently shows. Never
        touches login fields.
        """
        xpaths = self._COOKIE_CONSENT_XPATHS + self._DISMISS_POPUP_XPATHS
        for xpath in xpaths:
            try:
                elements = self._driver.find_elements(By.XPATH, xpath)
            except Exception:
                continue
            for element in elements:
                try:
                    if element.is_displayed():
                        self._click_robust(element)
                        time.sleep(0.2)
                        break
                except Exception:
                    continue

    def _is_logged_in(self) -> bool:
        """
        Best-effort login detection. Never reads/collects credentials;
        only inspects whether a login form is currently rendered.
        """
        try:
            for selector in self._LOGIN_FORM_SELECTORS:
                if self._driver.find_elements(By.CSS_SELECTOR, selector):
                    self.logged_in_state = False
                    return False
        except Exception:
            pass

        self.logged_in_state = True
        return True

    def _require_login(self, action: str) -> Optional[dict[str, Any]]:
        if not self._is_logged_in():
            self.logger.info(
                "[Instagram] Login required for action '%s'.", action
            )
            return self._result(
                False,
                action,
                error_type="login_required",
                message=(
                    "Instagram-এ লগইন করা নেই। ব্রাউজারে Instagram-এ "
                    "লগইন করুন।"
                ),
            )
        return None

    # ==========================================================
    # CURRENT-ITEM (viewport-visible reel/post) HELPERS
    # ==========================================================
    # Instagram's Reels/feed stream has no stable per-item URL while
    # scrolling, so "current content" is re-detected live via the DOM
    # each time an action runs (see class docstring).

    _JS_CLICK_ICON_IN_CURRENT_ITEM = """
    const wantedLabels = arguments[0].map(String);
    const wanted = new Set(wantedLabels.map(x => x.toLowerCase()));

    function visible(el) {
        if (!el) return false;
        const r = el.getBoundingClientRect();
        return r.width >= 8 && r.height >= 8 &&
               r.bottom > 0 && r.top < window.innerHeight &&
               r.right > 0 && r.left < window.innerWidth &&
               getComputedStyle(el).visibility !== 'hidden';
    }

    function findContainer() {
        const videos = Array.from(document.querySelectorAll('video'));
        const cx = window.innerWidth / 2;
        const cy = window.innerHeight / 2;
        let best = null, bestScore = -Infinity;
        for (const v of videos) {
            if (!visible(v)) continue;
            const r = v.getBoundingClientRect();
            const area = Math.max(0, Math.min(r.right, innerWidth) - Math.max(r.left, 0)) *
                         Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
            const centerDist = Math.hypot((r.left+r.width/2)-cx, (r.top+r.height/2)-cy);
            const playingBonus = !v.paused ? 500000 : 0;
            const score = playingBonus + area - centerDist * 1000;
            if (score > bestScore) { bestScore = score; best = v; }
        }
        if (!best) return null;
        let node = best;
        for (let i = 0; i < 24 && node; i++) {
            if (node.tagName === 'ARTICLE' || node.tagName === 'SECTION') return node;
            node = node.parentElement;
        }
        return best.parentElement || best;
    }

    function candidates(root) {
        const out = [];
        const nodes = root ? Array.from(root.querySelectorAll('button, [role="button"], svg[aria-label], [aria-label]')) : [];
        for (const el of nodes) {
            const label = (el.getAttribute('aria-label') || el.innerText || '').trim();
            if (!label || !visible(el)) continue;
            const low = label.toLowerCase();
            if (wanted.has(low)) out.push(el);
        }
        return out;
    }

    const container = findContainer();
    if (!container) return {ok: false, reason: 'no_current_item'};
    const matches = candidates(container);
    if (!matches.length) return {ok: false, reason: 'icon_not_found'};

    let el = matches[0];
    if (el.tagName === 'svg') el = el.closest('button,[role="button"]') || el.parentElement;
    if (!el) return {ok: false, reason: 'click_target_not_found'};
    try { el.scrollIntoView({block:'center', inline:'nearest'}); } catch(e) {}
    try { el.click(); } catch(e) { return {ok:false, reason:'click_failed'}; }
    return {ok:true, matched_label:(el.getAttribute('aria-label') || matches[0].getAttribute('aria-label') || '')};
    """

    _JS_PROBE_ICON_STATE = """
    const labels = arguments[0].map(String).map(x => x.toLowerCase());
    function visible(el) {
        if (!el) return false;
        const r = el.getBoundingClientRect();
        return r.width >= 8 && r.height >= 8 && r.bottom > 0 && r.top < innerHeight &&
               r.right > 0 && r.left < innerWidth && getComputedStyle(el).visibility !== 'hidden';
    }
    function findContainer() {
        const videos = Array.from(document.querySelectorAll('video'));
        const cx = innerWidth/2, cy = innerHeight/2;
        let best=null, bestScore=-Infinity;
        for (const v of videos) {
            if (!visible(v)) continue;
            const r=v.getBoundingClientRect();
            const area=Math.max(0,Math.min(r.right,innerWidth)-Math.max(r.left,0))*
                       Math.max(0,Math.min(r.bottom,innerHeight)-Math.max(r.top,0));
            const dist=Math.hypot(r.left+r.width/2-cx,r.top+r.height/2-cy);
            const playing=!v.paused?500000:0;
            const score=playing+area-dist*1000;
            if(score>bestScore){bestScore=score;best=v;}
        }
        if(!best)return null;
        let node=best;
        for(let i=0;i<24&&node;i++){if(node.tagName==='ARTICLE'||node.tagName==='SECTION')return node;node=node.parentElement;}
        return best.parentElement||best;
    }
    const root=findContainer();
    if(!root)return {found:false};
    const nodes=Array.from(root.querySelectorAll('button,[role="button"],svg[aria-label],[aria-label]'));
    for(const el of nodes){
        if(!visible(el))continue;
        const label=(el.getAttribute('aria-label')||el.innerText||'').trim();
        if(label && labels.includes(label.toLowerCase())) return {found:true,label:label};
    }
    return {found:false};
    """

    def _probe_current_item_icon(
        self, labels: tuple[str, ...]
    ) -> Optional[str]:
        try:
            result = self._driver.execute_script(
                self._JS_PROBE_ICON_STATE, list(labels)
            )
        except Exception:
            return None
        if isinstance(result, dict) and result.get("found"):
            return result.get("label")
        return None

    def _click_icon_in_current_item(
        self, labels: tuple[str, ...]
    ) -> dict[str, Any]:
        try:
            result = self._driver.execute_script(
                self._JS_CLICK_ICON_IN_CURRENT_ITEM, list(labels)
            )
        except Exception as exc:
            return {"ok": False, "reason": type(exc).__name__}
        if not isinstance(result, dict):
            return {"ok": False, "reason": "no_result"}
        return result

    # ==========================================================
    # NAVIGATION (spec section A)
    # ==========================================================

    def open_instagram(self) -> dict[str, Any]:
        with self._session_lock:
            if not self._ensure_driver():
                self.page_state = self.STATE_ERROR
                return self._result(
                    False,
                    "instagram_open",
                    error_type="browser_launch_failed",
                )

            try:
                current = self._driver.current_url or ""
                if "instagram.com" not in current.lower():
                    self._driver.get(self.IG_HOME)
                    time.sleep(1.0)

                self._dismiss_popups()

                self.active = True
                self.current_page = "home"
                self.current_section = "home"
                self.page_state = self.STATE_HOME
                self._pending_action = None
                self._share_candidates = []
                self._share_selected_index = None

                logged_in = self._is_logged_in()

                self._remember_action("open")

                if not logged_in:
                    return self._result(
                        True,
                        "instagram_open",
                        instagram_active=True,
                        logged_in=False,
                        message=(
                            "Instagram-এ লগইন করা নেই। ব্রাউজারে "
                            "Instagram-এ লগইন করুন।"
                        ),
                    )

                return self._result(
                    True,
                    "instagram_open",
                    instagram_active=True,
                    logged_in=True,
                    browser_profile=self._profile_dir,
                    page_state=self.page_state,
                )
            except Exception as exc:
                self.logger.exception(
                    "[Instagram] open failed: %s", exc
                )
                return self._result(
                    False,
                    "instagram_open",
                    error_type=type(exc).__name__,
                    error=str(exc),
                )

    def _goto(
        self,
        url: str,
        action: str,
        page: str,
        section: str,
        state: str,
    ) -> dict[str, Any]:
        with self._session_lock:
            if not self._ensure_driver():
                self.page_state = self.STATE_ERROR
                return self._result(
                    False, action, error_type="browser_launch_failed"
                )

            login_error = self._require_login(action)
            if login_error is not None:
                return login_error

            try:
                self._driver.get(url)
                time.sleep(1.0)
                self._dismiss_popups()

                self.active = True
                self.current_page = page
                self.current_section = section
                self.page_state = state
                self.current_content_type = None
                self.current_content_index = None
                # Explicit navigation abandons any in-progress
                # "awaiting text" comment/message prompt so a later,
                # unrelated bare utterance is never mistaken for
                # dictated comment/message text.
                self._pending_action = None
                self._remember_action(action)

                return self._result(
                    True,
                    action,
                    instagram_active=True,
                    page_state=self.page_state,
                    verified=self._on_instagram_domain(),
                )
            except Exception as exc:
                self.logger.exception(
                    "[Instagram] %s failed: %s", action, exc
                )
                return self._result(
                    False,
                    action,
                    error_type=type(exc).__name__,
                    error=str(exc),
                )

    def open_home(self) -> dict[str, Any]:
        return self._goto(
            self.IG_HOME, "instagram_open_home", "home", "home",
            self.STATE_HOME,
        )

    def open_reels(self) -> dict[str, Any]:
        result = self._goto(
            self.IG_REELS, "instagram_open_reels", "reels", "reels",
            self.STATE_REELS,
        )
        if result.get("success"):
            self.current_content_type = "reel"
        return result

    def open_messages(self) -> dict[str, Any]:
        return self._goto(
            self.IG_DIRECT_INBOX,
            "instagram_open_messages",
            "messages",
            "inbox",
            self.STATE_MESSAGES,
        )

    def open_explore(self) -> dict[str, Any]:
        return self._goto(
            self.IG_EXPLORE, "instagram_open_explore", "explore", "explore",
            self.STATE_EXPLORE,
        )

    def open_profile(self, username: str = "") -> dict[str, Any]:
        username = str(username or "").strip().lstrip("@")

        if not username:
            # Own profile: click the profile nav icon rather than
            # guessing a URL, since JARVIS never stores the user's
            # own handle.
            with self._session_lock:
                if not self._ensure_driver():
                    return self._result(
                        False,
                        "instagram_open_profile",
                        error_type="browser_launch_failed",
                    )

                login_error = self._require_login("instagram_open_profile")
                if login_error is not None:
                    return login_error

                try:
                    if "instagram.com" not in (
                        self._driver.current_url or ""
                    ):
                        self._driver.get(self.IG_HOME)
                        time.sleep(1.0)

                    profile_link = self._find_first_visible(
                        (
                            "a[href='/accounts/edit/']",
                            "img[alt*='profile picture']",
                        )
                    )
                    if profile_link is None:
                        return self._result(
                            False,
                            "instagram_open_profile",
                            error_type="profile_link_not_found",
                        )

                    self._click_robust(profile_link)
                    time.sleep(1.0)
                    self._dismiss_popups()

                    self.current_page = "profile"
                    self.current_section = "own_profile"
                    self.page_state = self.STATE_PROFILE
                    self._remember_action("open_profile")

                    return self._result(
                        True,
                        "instagram_open_profile",
                        target="own_profile",
                        page_state=self.page_state,
                    )
                except Exception as exc:
                    return self._result(
                        False,
                        "instagram_open_profile",
                        error_type=type(exc).__name__,
                        error=str(exc),
                    )

        result = self._goto(
            f"https://www.instagram.com/{username}/",
            "instagram_open_profile",
            "profile",
            username,
            self.STATE_PROFILE,
        )
        if result.get("success"):
            self.current_profile = username

            # Distinguish "profile not found" from a real navigation
            # failure, since both otherwise look like a normal page load.
            try:
                not_found = self._driver.find_elements(
                    By.XPATH,
                    "//*[contains(text(), \"Sorry, this page isn't "
                    "available.\")]",
                )
                if not_found:
                    result["success"] = False
                    result["error_type"] = "user_not_found"
                    result["target"] = username
            except Exception:
                pass

        return result

    # ==========================================================
    # SEARCH (spec section F)
    # ==========================================================

    def search_instagram(self, query: str) -> dict[str, Any]:
        query = str(query or "").strip()
        if not query:
            return self._result(
                False, "instagram_search", error_type="missing_query"
            )

        with self._session_lock:
            if not self._ensure_driver():
                return self._result(
                    False, "instagram_search",
                    error_type="browser_launch_failed",
                )

            login_error = self._require_login("instagram_search")
            if login_error is not None:
                return login_error

            try:
                if "instagram.com" not in (self._driver.current_url or ""):
                    self._driver.get(self.IG_HOME)
                    time.sleep(1.0)

                self._dismiss_popups()

                search_icon = self._find_first_visible(
                    ('svg[aria-label="Search"]',)
                )
                if search_icon is not None:
                    self._click_robust(search_icon)
                    time.sleep(0.4)

                search_input = self._find_first_visible(
                    (
                        "input[placeholder='Search']",
                        "input[placeholder='Search...']",
                        "input[aria-label='Search input']",
                    )
                )
                if search_input is None:
                    return self._result(
                        False,
                        "instagram_search",
                        error_type="search_input_not_found",
                    )

                search_input.click()
                search_input.clear()
                search_input.send_keys(query)
                time.sleep(1.0)

                results = self._collect_search_results()

                self.current_section = "search"
                self._remember_action("search")

                return self._result(
                    True,
                    "instagram_search",
                    query=query,
                    results=results,
                    results_count=len(results),
                )
            except Exception as exc:
                self.logger.exception(
                    "[Instagram] search failed: %s", exc
                )
                return self._result(
                    False,
                    "instagram_search",
                    error_type=type(exc).__name__,
                    error=str(exc),
                )

    def _collect_search_results(
        self, max_results: int = 8
    ) -> list[dict[str, str]]:
        results: list[dict[str, str]] = []
        try:
            anchors = self._driver.find_elements(
                By.CSS_SELECTOR, "a[href^='/']"
            )
        except Exception:
            anchors = []

        seen: set[str] = set()
        for anchor in anchors:
            try:
                href = anchor.get_attribute("href") or ""
            except StaleElementReferenceException:
                continue

            match = re.match(
                r"https://www\.instagram\.com/([A-Za-z0-9_.]+)/?$", href
            )
            if not match:
                continue

            username = match.group(1)
            if username in seen or username in (
                "explore", "reels", "direct", "accounts",
            ):
                continue
            seen.add(username)
            results.append({"username": username, "url": href})

            if len(results) >= max_results:
                break

        return results

    def open_profile_from_search(self, username: str) -> dict[str, Any]:
        """
        Best-effort safest-match resolution: search, then require the
        target username to appear (exact match preferred) among visible
        results before opening it. Never guesses a profile it can't
        confirm — this is the "similar username" safety rule from spec
        section D/F.
        """
        username = str(username or "").strip().lstrip("@")
        search_result = self.search_instagram(username)

        if not search_result.get("success"):
            return search_result

        results = search_result.get("results", [])
        target_lower = username.lower()

        exact = [r for r in results if r["username"].lower() == target_lower]
        if exact:
            return self.open_profile(exact[0]["username"])

        prefix_matches = [
            r for r in results if r["username"].lower().startswith(target_lower)
        ]
        if len(prefix_matches) == 1:
            return self.open_profile(prefix_matches[0]["username"])

        return self._result(
            False,
            "instagram_open_profile",
            error_type="user_not_found"
            if not results
            else "ambiguous_username",
            target=username,
            candidates=[r["username"] for r in results],
        )

    # ==========================================================
    # REELS CONTROL (spec section B)
    # ==========================================================

    def _visible_reel_signature(self) -> str:
        """Return a DOM signature for the reel currently occupying the viewport."""
        if not self.is_active():
            return ""
        try:
            return str(self._driver.execute_script("""
                function visible(v){const r=v.getBoundingClientRect();return r.width>40&&r.height>40&&r.bottom>0&&r.top<innerHeight;}
                const vs=Array.from(document.querySelectorAll('video')).filter(visible);
                if(!vs.length)return '';
                const cx=innerWidth/2,cy=innerHeight/2;
                vs.sort((a,b)=>{
                    const ar=a.getBoundingClientRect(), br=b.getBoundingClientRect();
                    const ap=!a.paused?1:0, bp=!b.paused?1:0;
                    const ad=Math.hypot(ar.left+ar.width/2-cx,ar.top+ar.height/2-cy);
                    const bd=Math.hypot(br.left+br.width/2-cx,br.top+br.height/2-cy);
                    return (bp-ap)*100000 + bd-ad;
                });
                const v=vs[0];
                const root=v.closest('article,section')||v.parentElement;
                if(!root)return v.currentSrc||v.src||String(v.getBoundingClientRect().top);
                const link=root.querySelector('a[href*="/reel/"]');
                if(link)return link.getAttribute('href')||'';
                const txt=(root.innerText||'').slice(0,300);
                return (v.currentSrc||v.src||'')+'|'+txt;
            """) or "")
        except Exception:
            return ""

    def _focus_reels_surface(self) -> bool:
        try:
            return bool(self._driver.execute_script("""
                const vs=Array.from(document.querySelectorAll('video'));
                const cy=innerHeight/2, cx=innerWidth/2;
                let best=null, score=-Infinity;
                for(const v of vs){
                    const r=v.getBoundingClientRect();
                    if(r.width<40||r.height<40||r.bottom<=0||r.top>=innerHeight)continue;
                    const area=Math.max(0,Math.min(r.right,innerWidth)-Math.max(r.left,0))*Math.max(0,Math.min(r.bottom,innerHeight)-Math.max(r.top,0));
                    const d=Math.hypot(r.left+r.width/2-cx,r.top+r.height/2-cy);
                    const s=(!v.paused?500000:0)+area-d*1000;
                    if(s>score){score=s;best=v;}
                }
                if(!best)return false;
                try{best.focus();}catch(e){}
                try{best.click();}catch(e){}
                return true;
            """))
        except Exception:
            return False

    def _reel_scroll(self, key: str, action: str) -> dict[str, Any]:
        if not self.is_active():
            return self._result(False, action, error_type="no_active_session")
        url = (self._driver.current_url or "") if self._driver else ""
        if self.page_state != self.STATE_REELS and "instagram.com/reels" not in url:
            # Auto-navigate to reels if user is already in Instagram session.
            open_result = self.open_reels()
            if not open_result.get("success"):
                return self._result(False, action, error_type="not_in_reels")
            time.sleep(0.8)

        going_next = key == Keys.ARROW_DOWN
        try:
            before = self._visible_reel_signature()
            self._focus_reels_surface()
            body = self._driver.find_element(By.TAG_NAME, "body")

            # Strategy 1: keyboard arrow on body
            body.send_keys(key)
            after = self._wait_reel_change(before, timeout=1.6)

            # Strategy 2: PageDown / PageUp
            if not after or after == before:
                body.send_keys(Keys.PAGE_DOWN if going_next else Keys.PAGE_UP)
                after = self._wait_reel_change(before, timeout=1.4)

            # Strategy 3: JS snap scroll (Instagram reels often use full-viewport snap)
            if not after or after == before:
                delta = "window.innerHeight * 0.95" if going_next else "-window.innerHeight * 0.95"
                self._driver.execute_script(
                    f"window.scrollBy({{top: {delta}, left: 0, behavior: 'instant'}});"
                )
                after = self._wait_reel_change(before, timeout=1.6)

            # Strategy 4: scroll the nearest scrollable parent of the active video
            if not after or after == before:
                self._driver.execute_script(
                    """
                    const dir = arguments[0];
                    const vs = Array.from(document.querySelectorAll('video'));
                    const cy = innerHeight/2, cx = innerWidth/2;
                    let best = null, score = -Infinity;
                    for (const v of vs) {
                      const r = v.getBoundingClientRect();
                      if (r.width < 40 || r.height < 40) continue;
                      const area = Math.max(0, Math.min(r.right, innerWidth) - Math.max(r.left, 0))
                                 * Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
                      const d = Math.hypot(r.left + r.width/2 - cx, r.top + r.height/2 - cy);
                      const s = (!v.paused ? 500000 : 0) + area - d * 1000;
                      if (s > score) { score = s; best = v; }
                    }
                    if (!best) return false;
                    let el = best;
                    for (let i = 0; i < 8 && el; i++) {
                      const st = getComputedStyle(el);
                      const canScroll = el.scrollHeight > el.clientHeight + 40
                        && (st.overflowY === 'auto' || st.overflowY === 'scroll' || el === document.scrollingElement);
                      if (canScroll) {
                        el.scrollBy({ top: dir * Math.max(el.clientHeight * 0.9, innerHeight * 0.8), behavior: 'instant' });
                        return true;
                      }
                      el = el.parentElement;
                    }
                    window.scrollBy({ top: dir * innerHeight * 0.95, behavior: 'instant' });
                    return true;
                    """,
                    1 if going_next else -1,
                )
                after = self._wait_reel_change(before, timeout=1.6)

            # If signature stayed empty both times, still treat as soft success —
            # Instagram DOM often hides stable IDs; the scroll likely still moved.
            changed = bool(after and before and after != before)
            empty_both = not before and not after
            if not changed and not empty_both and before == after:
                return self._result(
                    False,
                    action,
                    error_type="reel_did_not_change",
                    message="পরের রিলটি শনাক্ত করা যায়নি।",
                )

            self.page_state = self.STATE_REELS
            self.current_content_type = "reel"
            self._remember_action(action)
            return self._result(
                True,
                action,
                instagram_active=True,
                verified=changed,
                message="পরের রিল" if going_next else "আগের রিল",
            )
        except Exception as exc:
            return self._result(False, action, error_type=type(exc).__name__, error=str(exc))

    def _wait_reel_change(self, before: str, timeout: float = 1.5) -> str:
        deadline = time.time() + timeout
        after = before
        while time.time() < deadline:
            time.sleep(0.12)
            after = self._visible_reel_signature()
            if after and after != before:
                return after
        return after or self._visible_reel_signature()

    def reel_next(self) -> dict[str, Any]:
        return self._reel_scroll(Keys.ARROW_DOWN, "instagram_reel_next")

    def reel_previous(self) -> dict[str, Any]:
        return self._reel_scroll(Keys.ARROW_UP, "instagram_reel_previous")

    def _set_current_video_property(self, js_statement: str, action: str) -> dict[str, Any]:
        if not self.is_active():
            return self._result(False, action, error_type="no_active_session")
        login_error = self._require_login(action)
        if login_error is not None:
            return login_error
        try:
            result = self._driver.execute_script("""
                const statement = arguments[0];
                function visible(v){const r=v.getBoundingClientRect();return r.width>40&&r.height>40&&r.bottom>0&&r.top<innerHeight;}
                const vs=Array.from(document.querySelectorAll('video')).filter(visible);
                if(!vs.length)return {ok:false,reason:'no_active_video'};
                const cx=innerWidth/2,cy=innerHeight/2;
                vs.sort((a,b)=>{
                    const ar=a.getBoundingClientRect(),br=b.getBoundingClientRect();
                    const ap=!a.paused?1:0,bp=!b.paused?1:0;
                    const ad=Math.hypot(ar.left+ar.width/2-cx,ar.top+ar.height/2-cy);
                    const bd=Math.hypot(br.left+br.width/2-cx,br.top+br.height/2-cy);
                    return (bp-ap)*100000 + bd-ad;
                });
                const v=vs[0];
                try{v.focus();}catch(e){}
                try{v.click();}catch(e){}
                // statement is one of our fixed controller statements, not user input.
                Function('v', statement)(v);
                if(statement.includes('muted = false')) { try { const p=v.play(); if(p&&p.catch)p.catch(()=>{}); } catch(e){} }
                return {ok:true, muted:!!v.muted, paused:!!v.paused};
            """, js_statement)
            if not isinstance(result, dict) or not result.get('ok'):
                return self._result(False, action, error_type=(result or {}).get('reason','no_active_video'))
            self._remember_action(action)
            return self._result(True, action, instagram_active=True, verified=True, muted=result.get('muted'), paused=result.get('paused'))
        except Exception as exc:
            return self._result(False, action, error_type=type(exc).__name__, error=str(exc))

    def reel_play(self) -> dict[str, Any]:
        return self._set_current_video_property("v.play();", "instagram_reel_play")

    def reel_pause(self) -> dict[str, Any]:
        return self._set_current_video_property("v.pause();", "instagram_reel_pause")

    def reel_mute(self) -> dict[str, Any]:
        return self._set_current_video_property("v.muted = true;", "instagram_reel_mute")

    def reel_unmute(self) -> dict[str, Any]:
        return self._set_current_video_property("v.muted = false;", "instagram_reel_unmute")

    # ==========================================================
    # LIKE / UNLIKE (spec sections B, C, H)
    # ==========================================================

    def like_current_content(self) -> dict[str, Any]:
        return self._toggle_current_icon(
            want_present=self.ARIA_UNLIKE,
            other=self.ARIA_LIKE,
            action="instagram_like",
            success_message="Instagram Reel/Post liked.",
            already_message="Already liked; no action taken.",
        )

    def unlike_current_content(self) -> dict[str, Any]:
        return self._toggle_current_icon(
            want_present=self.ARIA_LIKE,
            other=self.ARIA_UNLIKE,
            action="instagram_unlike",
            success_message="Instagram Reel/Post unliked.",
            already_message="Already not liked; no action taken.",
        )

    def save_current_content(self) -> dict[str, Any]:
        return self._toggle_current_icon(
            want_present=self.ARIA_UNSAVE,
            other=self.ARIA_SAVE,
            action="instagram_save",
            success_message="Instagram Reel/Post saved.",
            already_message="Already saved; no action taken.",
        )

    def unsave_current_content(self) -> dict[str, Any]:
        return self._toggle_current_icon(
            want_present=self.ARIA_SAVE,
            other=self.ARIA_UNSAVE,
            action="instagram_unsave",
            success_message="Instagram Reel/Post removed from saved.",
            already_message="Already not saved; no action taken.",
        )

    def _toggle_current_icon(
        self,
        want_present: tuple[str, ...],
        other: tuple[str, ...],
        action: str,
        success_message: str,
        already_message: str,
    ) -> dict[str, Any]:
        """
        want_present = the aria-label that, if ALREADY on screen, means
        the target state is already achieved (e.g. for "like", that's
        "Unlike" — the icon shown once something is liked).
        other = the aria-label to click to reach the target state.
        """
        if not self.is_active():
            return self._result(
                False, action, error_type="no_active_session"
            )

        login_error = self._require_login(action)
        if login_error is not None:
            return login_error

        already_label = self._probe_current_item_icon(want_present)
        if already_label:
            self._remember_action(action)
            return self._result(
                True, action, already=True, message=already_message
            )

        click_result = self._click_icon_in_current_item(other)

        if not click_result.get("ok"):
            reason = click_result.get("reason", "icon_not_found")
            return self._result(False, action, error_type=reason)

        time.sleep(0.3)
        self._remember_action(action)
        return self._result(True, action, already=False, message=success_message)

    # ==========================================================
    # SHARE (spec section K)
    # ==========================================================

    def share_current_content(self) -> dict[str, Any]:
        """Open the current content's Share dialog and build a numbered list.

        The user chooses by number, not by friend name.  We only expose
        accounts that Instagram actually rendered in the visible dialog.
        """
        action = "instagram_share"
        if not self.is_active():
            return self._result(False, action, error_type="no_active_session")

        login_error = self._require_login(action)
        if login_error is not None:
            return login_error

        click_result = self._click_icon_in_current_item(self.ARIA_SHARE)
        if not click_result.get("ok"):
            return self._result(False, action, error_type=click_result.get("reason", "share_button_not_found"))

        if not self._wait_for_share_dialog(timeout=3.0):
            return self._result(False, action, error_type="share_dialog_not_found", message="Share option খুলেছি, কিন্তু share list পাওয়া যায়নি।")

        candidates = self._extract_share_candidates()
        if not candidates:
            return self._result(False, action, error_type="share_list_empty", message="Share list-এ কোনো account পাওয়া যায়নি।")

        self._share_candidates = candidates
        self._share_selected_index = None
        self._pending_action = "share_select"
        self._pending_target = ""
        self._remember_action(action)

        lines = [f"{i + 1} নম্বর — {item['name']}" for i, item in enumerate(candidates)]
        message = "Share list খুলেছি। " + " | ".join(lines) + " | কোন নম্বরে পাঠাব?"
        return self._result(
            True, action, share_menu_open=True, pending_action="share_select",
            share_candidates=candidates, message=message,
        )

    def _wait_for_share_dialog(self, timeout: float = 3.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                dialogs = self._driver.find_elements(By.CSS_SELECTOR, "div[role='dialog']")
                if any(self._is_element_visible(d) for d in dialogs):
                    return True
            except Exception:
                pass
            time.sleep(0.15)
        return False

    def _is_element_visible(self, element: Any) -> bool:
        try:
            return bool(element.is_displayed()) and element.size.get("width", 0) > 0 and element.size.get("height", 0) > 0
        except Exception:
            return False

    def _extract_share_candidates(self) -> list[dict[str, Any]]:
        """Extract visible recipient accounts from the active Share dialog."""
        script = r"""
        const dialog = [...document.querySelectorAll("div[role='dialog']")]
          .filter(d => { const r=d.getBoundingClientRect(); return r.width>0 && r.height>0; })
          .pop();
        if (!dialog) return [];

        const out = [];
        const seen = new Set();
        const blocked = new Set([
          'share', 'send', 'cancel', 'copy link', 'more options', 'search',
          'close', 'back', 'facebook', 'whatsapp', 'messenger'
        ]);
        function visible(el) {
          const r=el.getBoundingClientRect();
          return r.width>0 && r.height>0 && getComputedStyle(el).visibility !== 'hidden';
        }
        function add(name, href, el) {
          name=(name||'').replace(/\s+/g,' ').trim();
          if (!name) return;
          const low=name.toLowerCase();
          if (blocked.has(low) || name.length > 80) return;
          const key=(href||'')+'|'+low;
          if (seen.has(key)) return;
          seen.add(key);
          out.push({name, href: href || '', text: name});
        }

        // Prefer account/profile links: these are the least ambiguous.
        for (const a of dialog.querySelectorAll('a[href]')) {
          if (!visible(a)) continue;
          const href=a.getAttribute('href') || '';
          if (!/^\/[^/?#]+\/?(?:\?.*)?$/.test(href)) continue;
          const text=(a.innerText || a.textContent || '').trim();
          if (!text) continue;
          add(text.split('\n')[0], href, a);
        }

        // Fallback for dialogs where rows are div[role=button] without links.
        if (!out.length) {
          for (const b of dialog.querySelectorAll("div[role='button'], button")) {
            if (!visible(b)) continue;
            const text=(b.innerText || b.textContent || '').replace(/\s+/g,' ').trim();
            if (!text || text.length > 80) continue;
            const low=text.toLowerCase();
            if (blocked.has(low)) continue;
            if (/^(send|share|cancel|search|close|back|copy link)/i.test(text)) continue;
            add(text, '', b);
          }
        }
        return out.slice(0, 30);
        """
        try:
            result=self._driver.execute_script(script)
            return result if isinstance(result,list) else []
        except Exception as exc:
            self.logger.warning("[Instagram] share candidate extraction failed: %s", exc)
            return []

    def _parse_share_selection(self, selection: Any) -> Optional[int]:
        text=str(selection or '').strip().lower()
        if not text:
            return None
        m=re.search(r"[0-9]+", text)
        if m:
            n=int(m.group(0))
            return n if 1 <= n <= len(self._share_candidates) else None
        bn={"এক":1,"একটি":1,"দুই":2,"দুইটি":2,"তিন":3,"তিনটি":3,"চার":4,"চারটি":4,"পাঁচ":5,"পাঁচটি":5,"ছয়":6,"ছয়":6,"সাত":7,"আট":8,"নয়":9,"নয়":9,"দশ":10}
        for word,n in bn.items():
            if word in text and 1 <= n <= len(self._share_candidates):
                return n
        en={"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"ten":10}
        for word,n in en.items():
            if re.search(rf"\b{re.escape(word)}\b", text) and n <= len(self._share_candidates):
                return n
        return None

    def select_share_recipients(self, selection: Any = "") -> dict[str, Any]:
        """Select the numbered recipient and send the current Reel/post."""
        action="instagram_share_select"
        if self._pending_action != "share_select":
            return self._result(False, action, error_type="share_selection_not_pending")
        index=self._parse_share_selection(selection)
        if index is None:
            return self._result(False, action, error_type="invalid_share_number", message=f"১ থেকে {len(self._share_candidates)}-এর মধ্যে একটি নম্বর বলুন।")

        candidate=self._share_candidates[index-1]
        selected=False
        try:
            selected=bool(self._driver.execute_script(r"""
            const dialog=[...document.querySelectorAll("div[role='dialog']")].filter(d=>{const r=d.getBoundingClientRect();return r.width>0&&r.height>0;}).pop();
            if(!dialog) return false;
            const wanted=arguments[0], href=arguments[1];
            const els=[...dialog.querySelectorAll('a[href], div[role=button], button')];
            const el=els.find(e=>{const r=e.getBoundingClientRect();if(r.width<=0||r.height<=0)return false;const h=e.getAttribute('href')||'';const t=(e.innerText||e.textContent||'').replace(/\s+/g,' ').trim();return (href&&h===href)||(t===wanted)||t.startsWith(wanted+' ');});
            if(!el)return false; el.click(); return true;
            """, candidate.get("name",""), candidate.get("href","")))
        except Exception:
            selected=False
        if not selected:
            return self._result(False, action, error_type="share_recipient_not_clickable", message=f"{index} নম্বর account-টি select করা যায়নি।")

        self._share_selected_index=index
        time.sleep(0.35)
        sent=self._click_share_send_button()
        if not sent:
            return self._result(False, action, error_type="share_send_button_not_found", message=f"{index} নম্বর account select হয়েছে, কিন্তু Send button পাওয়া যায়নি।")

        self._pending_action=None
        self._pending_target=candidate.get("name","")
        self._share_candidates=[]
        self._share_selected_index=None
        self._remember_action("instagram_share")
        return self._result(True, action, target=candidate.get("name",""), target_index=index, message=f"{index} নম্বর account-এ Reel পাঠিয়ে দিয়েছি।")

    def _click_share_send_button(self) -> bool:
        selectors=("div[role='dialog'] button", "div[role='dialog'] div[role='button']")
        for selector in selectors:
            try:
                for el in self._driver.find_elements(By.CSS_SELECTOR, selector):
                    if not self._is_element_visible(el): continue
                    text=(el.text or '').strip().lower()
                    aria=(el.get_attribute('aria-label') or '').strip().lower()
                    if text in {"send","share"} or aria in {"send","share"}:
                        self._click_robust(el)
                        time.sleep(0.5)
                        return True
            except Exception:
                continue
        return False

    def cancel_share(self) -> dict[str, Any]:
        action="instagram_share_cancel"
        try:
            dialogs=self._driver.find_elements(By.CSS_SELECTOR,"div[role='dialog']")
            for d in reversed(dialogs):
                if self._is_element_visible(d):
                    for el in d.find_elements(By.CSS_SELECTOR,"button,div[role='button']"):
                        text=(el.text or '').strip().lower()
                        aria=(el.get_attribute('aria-label') or '').strip().lower()
                        if text in {"cancel","close"} or aria in {"cancel","close"}:
                            self._click_robust(el); break
                    break
        except Exception:
            pass
        self._pending_action=None; self._pending_target=""; self._share_candidates=[]; self._share_selected_index=None
        return self._result(True, action, message="Share cancelled.")

    def confirm_share(self) -> dict[str, Any]:
        """Finalize a share after recipient selection (Enter/Send already used in select)."""
        action = "instagram_share_confirm"
        if self._pending_action not in (None, "share_select", "share_confirm"):
            return self._result(False, action, error_type="share_not_pending")
        self._pending_action = None
        self._pending_target = ""
        self._share_candidates = []
        self._share_selected_index = None
        return self._result(True, action, message="Share confirmed.")

    def confirm_send_message(self) -> dict[str, Any]:
        """Compatibility stub — DM is sent immediately when text is provided."""
        action = "instagram_confirm_send_message"
        self._pending_action = None
        return self._result(
            True, action, message="Message already handled."
        )

    def cancel_send_message(self) -> dict[str, Any]:
        """Cancel a pending DM compose flow."""
        action = "instagram_cancel_send_message"
        self._pending_action = None
        self.current_conversation = ""
        return self._result(True, action, message="Message cancelled.")

    # ==========================================================
    # COMMENT (spec section I)
    # ==========================================================

    def comment_on_current(self, text: str = "") -> dict[str, Any]:
        action = "instagram_comment"
        text = str(text or "").strip()

        if not self.is_active():
            return self._result(
                False, action, error_type="no_active_session"
            )

        login_error = self._require_login(action)
        if login_error is not None:
            return login_error

        # Ensure the comment box is open/focused. Idempotent: clicking
        # the comment icon again when already open is harmless.
        self._click_icon_in_current_item(self.ARIA_COMMENT)
        time.sleep(0.4)

        comment_box = self._find_first_visible(
            (
                "textarea[aria-label='Add a comment…']",
                "textarea[aria-label='Add a comment...']",
                "form textarea",
            )
        )

        if comment_box is None:
            return self._result(
                False, action, error_type="comment_box_not_found"
            )

        if not text:
            self._pending_action = "comment"
            comment_box.click()
            return self._result(
                True,
                action,
                needs_text=True,
                message="কী comment করব?",
            )

        try:
            comment_box.click()
            comment_box.send_keys(text)
            time.sleep(0.2)
            comment_box.send_keys(Keys.ENTER)
        except Exception as exc:
            return self._result(
                False, action, error_type=type(exc).__name__, error=str(exc)
            )

        self._pending_action = None
        self._remember_action(action)
        return self._result(
            True, action, text=text, message="Comment posted."
        )

    # ==========================================================
    # FOLLOW / UNFOLLOW (spec sections G, L)
    # ==========================================================

    def follow_current_profile(self) -> dict[str, Any]:
        return self._toggle_follow(want_follow=True)

    def unfollow_current_profile(self) -> dict[str, Any]:
        return self._toggle_follow(want_follow=False)

    def _toggle_follow(self, want_follow: bool) -> dict[str, Any]:
        action = "instagram_follow" if want_follow else "instagram_unfollow"

        if not self.is_active():
            return self._result(
                False, action, error_type="no_active_session"
            )

        login_error = self._require_login(action)
        if login_error is not None:
            return login_error

        follow_button = self._find_button_by_text(("Follow",))
        following_button = self._find_button_by_text(("Following", "Requested"))

        if want_follow:
            if following_button is not None:
                return self._result(
                    True, action, already=True,
                    message="Already following.",
                )
            if follow_button is None:
                return self._result(
                    False, action, error_type="follow_button_not_found"
                )
            self._click_robust(follow_button)
            time.sleep(0.5)
            self._remember_action(action)
            return self._result(
                True, action, already=False,
                message=f"Now following {self.current_profile or 'profile'}.",
            )

        # Unfollow
        if follow_button is not None:
            return self._result(
                True, action, already=True, message="Already not following."
            )
        if following_button is None:
            return self._result(
                False, action, error_type="following_button_not_found"
            )

        self._click_robust(following_button)
        time.sleep(0.4)

        confirm = self._find_button_by_text(("Unfollow",))
        if confirm is not None:
            self._click_robust(confirm)
            time.sleep(0.4)

        self._remember_action(action)
        return self._result(
            True, action, already=False,
            message=f"Unfollowed {self.current_profile or 'profile'}.",
        )

    def _find_button_by_text(self, texts: tuple[str, ...]) -> Optional[Any]:
        for text in texts:
            xpath = (
                f"//button[normalize-space(.)='{text}'] | "
                f"//div[@role='button' and normalize-space(.)='{text}']"
            )
            try:
                elements = self._driver.find_elements(By.XPATH, xpath)
            except Exception:
                continue
            for element in elements:
                try:
                    if element.is_displayed():
                        return element
                except Exception:
                    continue
        return None

    # ==========================================================
    # SCROLL / FEED CONTROL (spec section M)
    # ==========================================================

    def scroll_down(self) -> dict[str, Any]:
        return self._scroll(400, "instagram_scroll_down")

    def scroll_up(self) -> dict[str, Any]:
        return self._scroll(-400, "instagram_scroll_up")

    def _scroll(self, delta: int, action: str) -> dict[str, Any]:
        if not self.is_active():
            return self._result(
                False, action, error_type="no_active_session"
            )
        try:
            self._driver.execute_script(f"window.scrollBy(0, {delta});")
            self._remember_action(action)
            return self._result(True, action, instagram_active=True)
        except Exception as exc:
            return self._result(
                False, action, error_type=type(exc).__name__, error=str(exc)
            )

    # ==========================================================
    # MESSAGES / DM (spec sections D, E)
    # ==========================================================

    def show_messages(self) -> dict[str, Any]:
        return self.open_messages()

    def send_message(
        self, username: str = "", text: str = ""
    ) -> dict[str, Any]:
        """
        Full DM flow (spec section D):
          1. Open Instagram Messages.
          2. Search the username.
          3. Identify the correct conversation with safest matching.
          4. Open the conversation.
          5. Locate the message input.
          6. Type the dictated message.
          7. Send it.

        Multi-turn: if `text` is empty, the conversation is opened and
        the controller returns needs_text=True; a follow-up call with
        just `text` (no username) reuses self.current_conversation.
        """
        action = "instagram_send_message"
        username = str(username or "").strip().lstrip("@")
        text = str(text or "").strip()

        if not username:
            username = self.current_conversation

        if not username:
            return self._result(
                False, action, error_type="missing_username"
            )

        if not self.is_active():
            return self._result(
                False, action, error_type="no_active_session"
            )

        login_error = self._require_login(action)
        if login_error is not None:
            return login_error

        # Only re-run the open-conversation flow if we're not already
        # sitting in that exact conversation (avoids re-searching on the
        # second turn of a two-turn "send message" -> "<dictated text>").
        if (
            self.current_conversation.lower() != username.lower()
            or self._pending_action != "message"
        ):
            open_result = self._open_conversation(username)
            if not open_result.get("success"):
                return open_result

        if not text:
            self._pending_action = "message"
            self.current_conversation = username
            return self._result(
                True,
                action,
                needs_text=True,
                target=username,
                message="কি মেসেজ পাঠাব?",
            )

        message_box = self._find_first_visible(
            (
                "textarea[placeholder='Message...']",
                "textarea[aria-label='Message']",
                "div[contenteditable='true'][aria-label='Message']",
            )
        )

        if message_box is None:
            return self._result(
                False, action, error_type="message_input_not_found",
                target=username,
            )

        try:
            message_box.click()
            message_box.send_keys(text)
            time.sleep(0.2)
            message_box.send_keys(Keys.ENTER)
        except Exception as exc:
            return self._result(
                False, action, error_type=type(exc).__name__, error=str(exc),
                target=username,
            )

        self._pending_action = None
        self._remember_action(action)
        return self._result(
            True, action, target=username, text=text,
            message=f"Message sent to {username}.",
        )

    def _open_conversation(self, username: str) -> dict[str, Any]:
        action = "instagram_open_conversation"

        with self._session_lock:
            if not self._ensure_driver():
                return self._result(
                    False, action, error_type="browser_launch_failed"
                )

            try:
                if "instagram.com/direct" not in (
                    self._driver.current_url or ""
                ):
                    self._driver.get(self.IG_DIRECT_INBOX)
                    time.sleep(1.0)
                    self._dismiss_popups()

                new_message_button = self._find_first_visible(
                    ('svg[aria-label="New message"]',)
                )
                if new_message_button is not None:
                    self._click_robust(new_message_button)
                    time.sleep(0.6)

                search_input = self._find_first_visible(
                    (
                        "input[placeholder='Search...']",
                        "input[name='queryBox']",
                    )
                )
                if search_input is None:
                    return self._result(
                        False, action, error_type="conversation_search_not_found",
                        target=username,
                    )

                search_input.click()
                search_input.send_keys(username)
                time.sleep(1.0)

                # Safest matching: require exact or unambiguous prefix
                # match among visible suggestion rows before opening a
                # conversation (spec: never open the wrong person).
                candidates = self._collect_dm_suggestion_candidates()
                target_lower = username.lower()

                exact = [
                    c for c in candidates
                    if c["username"].lower() == target_lower
                ]
                chosen = exact[0] if exact else None

                if chosen is None:
                    prefix = [
                        c for c in candidates
                        if c["username"].lower().startswith(target_lower)
                    ]
                    if len(prefix) == 1:
                        chosen = prefix[0]

                if chosen is None:
                    return self._result(
                        False,
                        action,
                        error_type="conversation_not_found"
                        if not candidates
                        else "ambiguous_username",
                        target=username,
                        candidates=[c["username"] for c in candidates],
                    )

                self._click_robust(chosen["element"])
                time.sleep(0.4)

                next_button = self._find_button_by_text(("Chat", "Next"))
                if next_button is not None:
                    self._click_robust(next_button)
                    time.sleep(0.8)

                self.current_conversation = username
                self.current_page = "messages"
                self.current_section = "conversation"
                self.page_state = self.STATE_MESSAGES

                return self._result(True, action, target=username)
            except Exception as exc:
                self.logger.exception(
                    "[Instagram] open_conversation failed: %s", exc
                )
                return self._result(
                    False, action, error_type=type(exc).__name__,
                    error=str(exc), target=username,
                )

    def _collect_dm_suggestion_candidates(self) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        try:
            rows = self._driver.find_elements(
                By.CSS_SELECTOR, "div[role='button']"
            )
        except Exception:
            rows = []

        for row in rows:
            try:
                if not row.is_displayed():
                    continue
                text = (row.text or "").strip()
            except Exception:
                continue

            if not text:
                continue

            first_line = text.splitlines()[0].strip()
            if not re.match(r"^[A-Za-z0-9_.]{1,30}$", first_line):
                continue

            candidates.append({"username": first_line, "element": row})

        return candidates

    def open_first_message(self) -> dict[str, Any]:
        return self._open_inbox_row(0, "instagram_open_first_message")

    def open_next_message(self) -> dict[str, Any]:
        if self.current_content_index is None:
            self.current_content_index = 0
        self.current_content_index += 1
        return self._open_inbox_row(
            self.current_content_index, "instagram_open_next_message"
        )

    def open_previous_message(self) -> dict[str, Any]:
        if self.current_content_index is None or self.current_content_index <= 0:
            return self._result(
                False,
                "instagram_open_previous_message",
                error_type="no_playback_context",
            )
        self.current_content_index -= 1
        return self._open_inbox_row(
            self.current_content_index, "instagram_open_previous_message"
        )

    def _open_inbox_row(self, index: int, action: str) -> dict[str, Any]:
        if not self.is_active():
            open_result = self.open_messages()
            if not open_result.get("success"):
                return open_result

        login_error = self._require_login(action)
        if login_error is not None:
            return login_error

        try:
            rows = self._driver.find_elements(
                By.CSS_SELECTOR, "div[role='listitem'], a[href^='/direct/t/']"
            )
            visible_rows = [r for r in rows if r.is_displayed()]

            if index < 0 or index >= len(visible_rows):
                return self._result(
                    False, action, error_type="conversation_not_found"
                )

            self._click_robust(visible_rows[index])
            time.sleep(0.6)

            self.current_content_index = index
            self._remember_action(action)

            return self._result(True, action, index=index)
        except Exception as exc:
            return self._result(
                False, action, error_type=type(exc).__name__, error=str(exc)
            )

    @property
    def pending_action(self) -> Optional[str]:
        """
        Public read of the multi-turn "awaiting text" state (spec
        sections D, I): "comment" while a comment box is open waiting
        for dictated text, "message" while a DM conversation is open
        waiting for dictated text, otherwise None.
        """
        return self._pending_action

    # ==========================================================
    # EXECUTE DISPATCH
    # ==========================================================

    def execute(self, action: str, **kwargs: Any) -> dict[str, Any]:
        action = str(action or "").strip().lower()

        aliases: dict[str, str] = {
            "open": "open_instagram",
            "open_instagram": "open_instagram",
            "open_home": "open_home",
            "open_reels": "open_reels",
            "open_messages": "open_messages",
            "open_inbox": "open_messages",
            "open_explore": "open_explore",
            "open_profile": "open_profile",
            "open_profile_from_search": "open_profile_from_search",
            "search": "search_instagram",
            "search_instagram": "search_instagram",

            "reel_next": "reel_next",
            "next": "reel_next",
            "reel_previous": "reel_previous",
            "previous": "reel_previous",
            "reel_play": "reel_play",
            "play": "reel_play",
            "reel_pause": "reel_pause",
            "pause": "reel_pause",
            "reel_mute": "reel_mute",
            "mute": "reel_mute",
            "reel_unmute": "reel_unmute",
            "unmute": "reel_unmute",

            "like": "like_current_content",
            "like_current_content": "like_current_content",
            "unlike": "unlike_current_content",
            "unlike_current_content": "unlike_current_content",

            "save": "save_current_content",
            "save_current_content": "save_current_content",
            "unsave": "unsave_current_content",
            "unsave_current_content": "unsave_current_content",

            "share": "share_current_content",
            "share_current_content": "share_current_content",
            "select_share_recipients": "select_share_recipients",
            "cancel_share": "cancel_share",

            "comment": "comment_on_current",
            "comment_on_current": "comment_on_current",

            "follow": "follow_current_profile",
            "follow_current_profile": "follow_current_profile",
            "unfollow": "unfollow_current_profile",
            "unfollow_current_profile": "unfollow_current_profile",

            "scroll_down": "scroll_down",
            "scroll_up": "scroll_up",

            "send_message": "send_message",
            "message": "send_message",
            "confirm_send_message": "confirm_send_message",
            "cancel_send_message": "cancel_send_message",
            "confirm_share": "confirm_share",

            "open_first_message": "open_first_message",
            "open_next_message": "open_next_message",
            "open_previous_message": "open_previous_message",
        }

        method_name = aliases.get(action)

        if method_name is None:
            return self._result(
                False, action or "unknown",
                error_type="unknown_instagram_action",
            )

        try:
            if method_name == "open_profile":
                username = kwargs.get("username") or kwargs.get("target") or ""
                return self.open_profile(str(username).strip())

            if method_name == "open_profile_from_search":
                username = kwargs.get("username") or kwargs.get("target") or ""
                return self.open_profile_from_search(str(username).strip())

            if method_name == "search_instagram":
                query = kwargs.get("query") or kwargs.get("target") or ""
                return self.search_instagram(str(query).strip())

            if method_name == "comment_on_current":
                text = kwargs.get("text") or kwargs.get("query") or ""
                return self.comment_on_current(str(text).strip())

            if method_name == "send_message":
                username = kwargs.get("username") or kwargs.get("target") or ""
                text = kwargs.get("text") or kwargs.get("query") or ""
                return self.send_message(
                    str(username).strip(), str(text).strip()
                )

            return getattr(self, method_name)()

        except Exception as exc:
            self.logger.exception(
                "[Instagram] Action failed: %s", exc
            )
            return self._result(
                False, action, error_type=type(exc).__name__, error=str(exc)
            )

    # ==========================================================
    # STATUS
    # ==========================================================

    def get_status(self) -> dict[str, Any]:
        return {
            "available": True,
            "controller": "InstagramController",
            "method": "selenium (real DOM interaction)",
            "active": self.active,
            "browser_alive": self._driver_alive(),
            "browser_profile": self._profile_dir,
            "profile_name": self._profile_name,
            "debug_port": self._debug_port,
            "persistent_session": True,
            "cdp_reachable": self._remote_debugging_reachable(),
            "page_state": self.page_state,
            "current_page": self.current_page,
            "current_section": self.current_section,
            "current_content_type": self.current_content_type,
            "current_content_index": self.current_content_index,
            "current_profile": self.current_profile,
            "current_conversation": self.current_conversation,
            "logged_in_state": self.logged_in_state,
            "last_action": self.last_action,
            "pending_action": self._pending_action,
            "supports": [
                "open", "open_home", "open_reels", "open_messages",
                "open_explore", "open_profile", "search",
                "reel_next", "reel_previous", "reel_play", "reel_pause",
                "reel_mute", "reel_unmute", "select_share_recipients", "cancel_share",
                "like", "unlike", "save", "unsave", "share", "comment",
                "follow", "unfollow", "scroll_down", "scroll_up",
                "send_message", "open_first_message", "open_next_message",
                "open_previous_message",
            ],
        }

    # ==========================================================
    # CLEANUP
    # ==========================================================

    def shutdown(self) -> None:
        with self._session_lock:
            self._quit_driver_quietly()
            self.active = False
            self.page_state = self.STATE_IDLE
            try:
                self._executor.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                self._executor.shutdown(wait=False)
            except Exception:
                pass

            self.logger.info(
                "[Instagram] Controller shutdown complete. Persistent "
                "Chrome profile preserved at %s.",
                self._profile_dir,
            )