"""
JARVIS Android Phone Controller
===============================
Voice-driven Android control through ADB (USB or Wi-Fi).

Requirements on the phone:
  - Developer options → USB debugging ON
  - (Optional) Wireless debugging for Wi-Fi ADB
  - Phone unlocked at least once after plug-in to allow the PC

PC requirements:
  - `adb` on PATH (Android platform-tools)

Security:
  - Dial / SMS / factory-style actions need explicit confirmation
    at the CommandRouter layer.
  - Never logs full SMS body or contact dumps by default.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional


# Common Android package names for voice "open X on phone"
APP_PACKAGES: dict[str, str] = {
    # English
    "youtube": "com.google.android.youtube",
    "chrome": "com.android.chrome",
    "browser": "com.android.chrome",
    "camera": "com.android.camera",
    "settings": "com.android.settings",
    "setting": "com.android.settings",
    "whatsapp": "com.whatsapp",
    "facebook": "com.facebook.katana",
    "messenger": "com.facebook.orca",
    "instagram": "com.instagram.android",
    "gmail": "com.google.android.gm",
    "maps": "com.google.android.apps.maps",
    "map": "com.google.android.apps.maps",
    "play store": "com.android.vending",
    "playstore": "com.android.vending",
    "spotify": "com.spotify.music",
    "telegram": "org.telegram.messenger",
    "phone": "com.android.dialer",
    "dialer": "com.android.dialer",
    "contacts": "com.android.contacts",
    "gallery": "com.android.gallery3d",
    "photos": "com.google.android.apps.photos",
    "clock": "com.android.deskclock",
    "calendar": "com.google.android.calendar",
    "files": "com.android.documentsui",
    "file manager": "com.android.documentsui",
    # Bangla / Banglish keys
    "ইউটিউব": "com.google.android.youtube",
    "ক্রোম": "com.android.chrome",
    "ক্যামেরা": "com.android.camera",
    "সেটিংস": "com.android.settings",
    "সেটিং": "com.android.settings",
    "হোয়াটসঅ্যাপ": "com.whatsapp",
    "হোয়াটসঅ্যাপ": "com.whatsapp",
    "ফেসবুক": "com.facebook.katana",
    "ইনস্টাগ্রাম": "com.instagram.android",
    "মেসেঞ্জার": "com.facebook.orca",
    "ম্যাপ": "com.google.android.apps.maps",
    "গ্যালারি": "com.android.gallery3d",
    "টেলিগ্রাম": "org.telegram.messenger",
    "ফোন": "com.android.dialer",
}


class AndroidPhoneController:
    """Thin, safe ADB wrapper used by JARVIS CommandRouter."""

    def __init__(
        self,
        adb_path: Optional[str] = None,
        device_serial: Optional[str] = None,
        logger: Any = None,
    ) -> None:
        self.logger = logger
        self.adb_path = (
            adb_path
            or os.getenv("ADB_PATH", "").strip()
            or shutil.which("adb")
            or "adb"
        )
        self.device_serial = (
            device_serial
            or os.getenv("ANDROID_SERIAL", "").strip()
            or None
        )
        self.timeout = float(os.getenv("ADB_TIMEOUT_SECONDS", "12") or 12)
        self._last_error = ""

        # Screenshot save folder (project data/)
        try:
            root = Path(__file__).resolve().parent.parent
            self.screenshot_dir = root / "data" / "phone_screenshots"
            self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            self.screenshot_dir = Path.cwd() / "phone_screenshots"
            self.screenshot_dir.mkdir(parents=True, exist_ok=True)

    # ----------------------------------------------------------
    # Low-level ADB
    # ----------------------------------------------------------

    def _log(self, level: str, msg: str) -> None:
        if self.logger is None:
            return
        try:
            getattr(self.logger, level, self.logger.info)(msg)
        except Exception:
            pass

    def _adb(
        self,
        *args: str,
        timeout: Optional[float] = None,
    ) -> tuple[bool, str]:
        cmd = [self.adb_path]
        if self.device_serial:
            cmd.extend(["-s", self.device_serial])
        cmd.extend(args)
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout or self.timeout,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            out = (proc.stdout or "") + (proc.stderr or "")
            out = out.strip()
            ok = proc.returncode == 0
            if not ok:
                self._last_error = out or f"adb exit {proc.returncode}"
            return ok, out
        except FileNotFoundError:
            self._last_error = "adb not found — install Android platform-tools"
            return False, self._last_error
        except subprocess.TimeoutExpired:
            self._last_error = "adb timed out"
            return False, self._last_error
        except Exception as exc:
            self._last_error = f"{type(exc).__name__}: {exc}"
            return False, self._last_error

    def available(self) -> bool:
        ok, out = self._adb("version")
        return ok and "Version" in out

    def devices(self) -> list[str]:
        ok, out = self._adb("devices")
        if not ok:
            return []
        serials: list[str] = []
        for line in out.splitlines():
            line = line.strip()
            if not line or line.startswith("List"):
                continue
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                serials.append(parts[0])
        return serials

    def connected(self) -> bool:
        serials = self.devices()
        if self.device_serial:
            return self.device_serial in serials
        return len(serials) > 0

    def ensure_connected(self) -> tuple[bool, str]:
        if not self.available():
            return False, (
                "ADB পাওয়া যায়নি। PC-তে Android platform-tools ইনস্টল করে PATH-এ রাখো।"
            )
        if not self.connected():
            return False, (
                "ফোন কানেক্ট নেই। USB debugging চালু করে ক্যাবল লাগাও, "
                "অথবা Wi-Fi ADB সেটআপ করো।"
            )
        return True, ""

    # ----------------------------------------------------------
    # Status
    # ----------------------------------------------------------

    def battery(self) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_battery", err)

        ok, out = self._adb("shell", "dumpsys", "battery")
        if not ok:
            return self._fail("phone_battery", out or self._last_error)

        level = None
        status = None
        plugged = None
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("level:"):
                try:
                    level = int(line.split(":", 1)[1].strip())
                except ValueError:
                    pass
            elif line.startswith("status:"):
                status = line.split(":", 1)[1].strip()
            elif line.startswith("plugged:"):
                plugged = line.split(":", 1)[1].strip()

        charging = plugged not in (None, "0")
        msg_bn = f"ফোনের ব্যাটারি {level if level is not None else '?'} শতাংশ"
        if charging:
            msg_bn += ", চার্জ হচ্ছে"
        msg_bn += "।"

        return {
            "success": True,
            "handled": True,
            "action": "phone_battery",
            "source": "phone",
            "message": msg_bn,
            "level": level,
            "status": status,
            "charging": charging,
        }

    def status(self) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_status", err)
        serials = self.devices()
        bat = self.battery()
        level = bat.get("level")
        msg = (
            f"ফোন কানেক্টেড ({', '.join(serials)}). "
            f"ব্যাটারি {level if level is not None else '?'}%।"
        )
        return {
            "success": True,
            "handled": True,
            "action": "phone_status",
            "source": "phone",
            "message": msg,
            "devices": serials,
            "battery": bat,
        }

    # ----------------------------------------------------------
    # Navigation / keys
    # ----------------------------------------------------------

    def keyevent(self, code: int) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_key", err)
        ok, out = self._adb("shell", "input", "keyevent", str(code))
        if not ok:
            return self._fail("phone_key", out or self._last_error)
        return {
            "success": True,
            "handled": True,
            "action": "phone_key",
            "source": "phone",
            "message": "ঠিক আছে।",
            "key": code,
        }

    def home(self) -> dict[str, Any]:
        r = self.keyevent(3)
        r["action"] = "phone_home"
        r["message"] = "হোম স্ক্রিনে নিয়ে গেছি।"
        return r

    def back(self) -> dict[str, Any]:
        r = self.keyevent(4)
        r["action"] = "phone_back"
        r["message"] = "ব্যাক করেছি।"
        return r

    def recent(self) -> dict[str, Any]:
        r = self.keyevent(187)
        r["action"] = "phone_recent"
        r["message"] = "রিসেন্ট অ্যাপ খুলেছি।"
        return r

    def power(self) -> dict[str, Any]:
        r = self.keyevent(26)
        r["action"] = "phone_power"
        r["message"] = "পাওয়ার বাটন প্রেস করেছি।"
        return r

    def screen_on(self) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_screen_on", err)
        self._adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
        return {
            "success": True,
            "handled": True,
            "action": "phone_screen_on",
            "source": "phone",
            "message": "স্ক্রিন অন করেছি।",
        }

    def screen_off(self) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_screen_off", err)
        self._adb("shell", "input", "keyevent", "KEYCODE_SLEEP")
        return {
            "success": True,
            "handled": True,
            "action": "phone_screen_off",
            "source": "phone",
            "message": "স্ক্রিন অফ করেছি।",
        }

    # ----------------------------------------------------------
    # Volume
    # ----------------------------------------------------------

    def volume_up(self, steps: int = 1) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_volume_up", err)
        steps = max(1, min(int(steps or 1), 10))
        for _ in range(steps):
            self._adb("shell", "input", "keyevent", "24")
        return {
            "success": True,
            "handled": True,
            "action": "phone_volume_up",
            "source": "phone",
            "message": f"ভলিউম বাড়িয়েছি ({steps})।",
        }

    def volume_down(self, steps: int = 1) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_volume_down", err)
        steps = max(1, min(int(steps or 1), 10))
        for _ in range(steps):
            self._adb("shell", "input", "keyevent", "25")
        return {
            "success": True,
            "handled": True,
            "action": "phone_volume_down",
            "source": "phone",
            "message": f"ভলিউম কমিয়েছি ({steps})।",
        }

    def volume_mute(self) -> dict[str, Any]:
        r = self.keyevent(164)
        r["action"] = "phone_mute"
        r["message"] = "সাউন্ড মিউট/আনমিউট টগল করেছি।"
        return r

    # ----------------------------------------------------------
    # Apps / URLs
    # ----------------------------------------------------------

    def open_app(self, name_or_package: str) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_open_app", err)

        raw = str(name_or_package or "").strip()
        if not raw:
            return self._fail("phone_open_app", "কোন অ্যাপ বলোনি।")

        package = APP_PACKAGES.get(raw.lower()) or APP_PACKAGES.get(raw)
        if not package:
            # fuzzy contains
            low = raw.lower()
            for key, pkg in APP_PACKAGES.items():
                if key in low or low in key:
                    package = pkg
                    break
        if not package and re.match(r"^[a-zA-Z0-9_.]+$", raw):
            package = raw  # assume already a package name

        if not package:
            return self._fail(
                "phone_open_app",
                f"'{raw}' অ্যাপ চিনতে পারিনি। YouTube, Chrome, WhatsApp বলতে পারো।",
            )

        # Try monkey launcher (works without knowing activity)
        ok, out = self._adb(
            "shell",
            "monkey",
            "-p",
            package,
            "-c",
            "android.intent.category.LAUNCHER",
            "1",
        )
        if not ok:
            # fallback: am start
            ok, out = self._adb(
                "shell",
                "am",
                "start",
                "-a",
                "android.intent.action.MAIN",
                "-c",
                "android.intent.category.LAUNCHER",
                "-p",
                package,
            )
        if not ok:
            return self._fail("phone_open_app", out or self._last_error)

        return {
            "success": True,
            "handled": True,
            "action": "phone_open_app",
            "source": "phone",
            "message": f"ফোনে {raw} খুলেছি।",
            "package": package,
        }

    def open_url(self, url: str) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_open_url", err)
        url = str(url or "").strip()
        if not url:
            return self._fail("phone_open_url", "URL খালি।")
        if not re.match(r"^https?://", url, re.I):
            url = "https://" + url
        ok, out = self._adb(
            "shell",
            "am",
            "start",
            "-a",
            "android.intent.action.VIEW",
            "-d",
            url,
        )
        if not ok:
            return self._fail("phone_open_url", out or self._last_error)
        return {
            "success": True,
            "handled": True,
            "action": "phone_open_url",
            "source": "phone",
            "message": "ফোনে লিংক খুলেছি।",
            "url": url,
        }

    # ----------------------------------------------------------
    # Input
    # ----------------------------------------------------------

    def type_text(self, text: str) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_type", err)
        text = str(text or "")
        # adb input text: spaces as %s, limited charset
        escaped = (
            text.replace("\\", "\\\\")
            .replace(" ", "%s")
            .replace("'", "\\'")
            .replace('"', '\\"')
            .replace("&", "\\&")
            .replace("<", "\\<")
            .replace(">", "\\>")
            .replace("(", "\\(")
            .replace(")", "\\)")
            .replace("|", "\\|")
            .replace(";", "\\;")
        )
        ok, out = self._adb("shell", "input", "text", escaped)
        if not ok:
            return self._fail("phone_type", out or self._last_error)
        return {
            "success": True,
            "handled": True,
            "action": "phone_type",
            "source": "phone",
            "message": "টেক্সট টাইপ করেছি।",
        }

    def tap(self, x: int, y: int) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_tap", err)
        ok, out = self._adb("shell", "input", "tap", str(int(x)), str(int(y)))
        if not ok:
            return self._fail("phone_tap", out or self._last_error)
        return {
            "success": True,
            "handled": True,
            "action": "phone_tap",
            "source": "phone",
            "message": "ট্যাপ করেছি।",
        }

    def swipe(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        duration_ms: int = 300,
    ) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_swipe", err)
        ok, out = self._adb(
            "shell",
            "input",
            "swipe",
            str(x1),
            str(y1),
            str(x2),
            str(y2),
            str(int(duration_ms)),
        )
        if not ok:
            return self._fail("phone_swipe", out or self._last_error)
        return {
            "success": True,
            "handled": True,
            "action": "phone_swipe",
            "source": "phone",
            "message": "সোয়াইপ করেছি।",
        }

    # ----------------------------------------------------------
    # Screenshot / camera
    # ----------------------------------------------------------

    def screenshot(self) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_screenshot", err)

        remote = "/sdcard/jarvis_shot.png"
        local = self.screenshot_dir / f"shot_{int(time.time())}.png"
        self._adb("shell", "screencap", "-p", remote)
        ok, out = self._adb("pull", remote, str(local))
        self._adb("shell", "rm", remote)
        if not ok or not local.exists():
            return self._fail("phone_screenshot", out or "screenshot pull failed")
        return {
            "success": True,
            "handled": True,
            "action": "phone_screenshot",
            "source": "phone",
            "message": f"ফোনের স্ক্রিনশট সেভ করেছি: {local.name}",
            "path": str(local),
        }

    def open_camera(self) -> dict[str, Any]:
        return self.open_app("camera")

    # ----------------------------------------------------------
    # Dial (confirmation required by router)
    # ----------------------------------------------------------

    def dial(self, number: str) -> dict[str, Any]:
        """Open dialer with number (does not auto-press call on all devices)."""
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_dial", err)
        number = re.sub(r"[^\d+]", "", str(number or ""))
        if len(number) < 3:
            return self._fail("phone_dial", "সঠিক নম্বর দাও।")
        ok, out = self._adb(
            "shell",
            "am",
            "start",
            "-a",
            "android.intent.action.DIAL",
            "-d",
            f"tel:{number}",
        )
        if not ok:
            return self._fail("phone_dial", out or self._last_error)
        return {
            "success": True,
            "handled": True,
            "action": "phone_dial",
            "source": "phone",
            "message": f"ডায়ালারে নম্বর সেট করেছি: {number}",
            "number": number,
        }

    def call(self, number: str) -> dict[str, Any]:
        """Place a call intent (CALL action — may need CALL_PHONE permission)."""
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_call", err)
        number = re.sub(r"[^\d+]", "", str(number or ""))
        if len(number) < 3:
            return self._fail("phone_call", "সঠিক নম্বর দাও।")
        ok, out = self._adb(
            "shell",
            "am",
            "start",
            "-a",
            "android.intent.action.CALL",
            "-d",
            f"tel:{number}",
        )
        if not ok:
            # fallback to dialer UI
            return self.dial(number)
        return {
            "success": True,
            "handled": True,
            "action": "phone_call",
            "source": "phone",
            "message": f"কল করার চেষ্টা করেছি: {number}",
            "number": number,
        }

    # ----------------------------------------------------------
    # Wi-Fi / airplane (best-effort; OEM dependent)
    # ----------------------------------------------------------

    def wifi(self, enable: bool) -> dict[str, Any]:
        ok, err = self.ensure_connected()
        if not ok:
            return self._fail("phone_wifi", err)
        arg = "enable" if enable else "disable"
        ok, out = self._adb("shell", "svc", "wifi", arg)
        if not ok:
            return self._fail("phone_wifi", out or self._last_error)
        return {
            "success": True,
            "handled": True,
            "action": "phone_wifi",
            "source": "phone",
            "message": "ওয়াই‑ফাই চালু করেছি।" if enable else "ওয়াই‑ফাই বন্ধ করেছি।",
        }

    # ----------------------------------------------------------
    # High-level voice parser
    # ----------------------------------------------------------

    def handle_command(self, command: str) -> Optional[dict[str, Any]]:
        """
        Parse a natural BN/EN phone command.
        Returns result dict, or None if this is not a phone command.
        """
        text = str(command or "").strip()
        if not text:
            return None

        low = text.lower()
        # Must look phone-related (avoid stealing PC commands)
        phone_cues = [
            "phone",
            "mobile",
            "android",
            "ফোন",
            "মোবাইল",
            "android",
            "on my phone",
            "ফোনে",
            "মোবাইলে",
        ]
        # Strong actions that still need a phone cue unless explicit
        is_phone = any(c in low or c in text for c in phone_cues)

        # Explicit patterns without needing "phone" word
        strong = [
            r"\bphone\b",
            r"ফোন",
            r"মোবাইল",
            r"adb",
        ]
        if not is_phone and not any(re.search(p, text, re.I) for p in strong):
            return None

        # --- status / battery ---
        if re.search(r"ব্যাটারি|battery|charge", text, re.I):
            return self.battery()
        if re.search(r"ফোন\s*(স্ট্যাটাস|status)|phone\s*status|ফোন\s*কানেক্ট", text, re.I):
            return self.status()

        # --- screenshot ---
        if re.search(r"স্ক্রিনশট|screenshot|screen\s*shot", text, re.I):
            return self.screenshot()

        # --- screen on/off ---
        if re.search(r"স্ক্রিন\s*অফ|screen\s*off|display\s*off|লক\s*স্ক্রিন", text, re.I):
            return self.screen_off()
        if re.search(r"স্ক্রিন\s*অন|screen\s*on|display\s*on|আনলক\s*স্ক্রিন", text, re.I):
            return self.screen_on()

        # --- navigation ---
        if re.search(r"\bhome\b|হোম", text, re.I) and is_phone:
            return self.home()
        if re.search(r"\bback\b|ব্যাক", text, re.I) and is_phone:
            return self.back()
        if re.search(r"recent|রিসেন্ট|অ্যাপ\s*সুইচ", text, re.I) and is_phone:
            return self.recent()

        # --- volume ---
        if re.search(r"ভলিউম\s*(বাড়া|বাড়া|up|increase)|volume\s*up|sound\s*up", text, re.I):
            return self.volume_up(2)
        if re.search(r"ভলিউম\s*(কমা|down|decrease)|volume\s*down|sound\s*down", text, re.I):
            return self.volume_down(2)
        if re.search(r"মিউট|mute|নিঃশব্দ", text, re.I) and is_phone:
            return self.volume_mute()

        # --- wifi ---
        if re.search(r"ওয়াই.?ফাই\s*(চালু|অন)|wifi\s*on|enable\s*wifi", text, re.I):
            return self.wifi(True)
        if re.search(r"ওয়াই.?ফাই\s*(বন্ধ|অফ)|wifi\s*off|disable\s*wifi", text, re.I):
            return self.wifi(False)

        # --- open app ---
        m = re.search(
            r"(?:ফোনে|মোবাইলে|on\s+(?:my\s+)?phone|phone\s+open|open\s+on\s+phone)\s+(.+)$",
            text,
            re.I,
        )
        if m:
            target = m.group(1).strip()
            target = re.sub(r"^(খুল|খোল|open|launch)\s+", "", target, flags=re.I)
            return self.open_app(target)

        m = re.search(
            r"(?:ফোন|phone|mobile).{0,12}(?:খুল|খোল|open|launch)\s+(.+)$",
            text,
            re.I,
        )
        if m:
            return self.open_app(m.group(1).strip())

        # "youtube on phone" / "ফোনে ইউটিউব"
        for name in APP_PACKAGES:
            if len(name) < 3:
                continue
            if name in low or name in text:
                if is_phone:
                    return self.open_app(name)

        # --- dial / call ---
        m = re.search(
            r"(?:কল\s*কর|call|dial|ফোন\s*কর).{0,20}?(?:\+?\d[\d\s\-]{6,})",
            text,
            re.I,
        )
        if m:
            num = re.search(r"\+?\d[\d\s\-]{6,}", text)
            if num:
                return self.dial(num.group(0))

        m = re.search(r"(?:কল\s*কর|call|dial)\s+(\+?\d[\d\s\-]{6,})", text, re.I)
        if m:
            return self.dial(m.group(1))

        # --- type text on phone ---
        m = re.search(
            r"(?:ফোনে|phone)\s*(?:লেখ|টাইপ|type|write)\s+(.+)$",
            text,
            re.I,
        )
        if m:
            return self.type_text(m.group(1).strip())

        # generic phone help
        if re.search(r"ফোন\s*(কন্ট্রোল|help|সাহায্য)|phone\s*help", text, re.I):
            return {
                "success": True,
                "handled": True,
                "action": "phone_help",
                "source": "phone",
                "message": (
                    "ফোন কমান্ড: ব্যাটারি, স্ক্রিনশট, স্ক্রিন অন/অফ, "
                    "ভলিউম, হোম/ব্যাক, ফোনে ইউটিউব খোল, "
                    "ওয়াইফাই অন/অফ, কল করো নম্বর।"
                ),
            }

        # "phone" alone → status
        if re.fullmatch(r"(ফোন|phone|mobile)", text.strip(), re.I):
            return self.status()

        return None

    # ----------------------------------------------------------
    # Helpers
    # ----------------------------------------------------------

    def _fail(self, action: str, message: str) -> dict[str, Any]:
        self._log("warning", f"{action}: {message}")
        return {
            "success": False,
            "handled": True,
            "action": action,
            "source": "phone",
            "message": message,
        }
