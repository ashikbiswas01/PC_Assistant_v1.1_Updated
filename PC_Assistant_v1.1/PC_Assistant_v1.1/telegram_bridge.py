from __future__ import annotations

import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

import requests

from core.logger import get_logger


class TelegramBridge:
    """
    Full remote control bridge for JARVIS via Telegram.

    - Startup online notification
    - Full JARVIS command routing (any text JARVIS understands)
    - Voice messages (Bangla priority via Groq Whisper)
    - Sensitive action confirmation (shutdown / restart / sleep / lock)
    - Screenshot support
    - Runs in background thread
    """

    SENSITIVE_KEYWORDS = (
        "shutdown", "শাটডাউন", "বন্ধ কর", "পাওয়ার অফ",
        "restart", "রিস্টার্ট", "রিবুট",
        "sleep", "স্লিপ", "স্লিপ মোড",
        "lock", "লক", "লক কর",
    )

    def __init__(
        self,
        pc_controller: Any = None,
        jarvis: Any = None,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        on_command: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.logger = get_logger("TelegramBridge")

        self.pc = pc_controller
        self.jarvis = jarvis
        self.on_command = on_command

        self.bot_token = (
            bot_token or os.getenv("TELEGRAM_BOT_TOKEN", "")
        ).strip()

        self.chat_id = (
            chat_id or os.getenv("TELEGRAM_CHAT_ID", "")
        ).strip()

        self.api = f"https://api.telegram.org/bot{self.bot_token}"
        self.running = False
        self._thread: Optional[threading.Thread] = None
        self._offset = 0

        # Pending confirmation for sensitive actions
        self._pending_action: Optional[str] = None
        self._pending_time = 0.0

        # PIN unlock flow (Telegram -> ask code -> unlock)
        self._awaiting_unlock_pin = False
        self._unlock_pin_attempts = 0
        self._max_unlock_attempts = 3

        # Companion / news helpers
        self._last_user_activity = time.time()
        self._last_checkin_sent = 0.0
        self._last_concern_sent = 0.0

        # Prevent duplicate offline messages on multi-path shutdown.
        self._offline_notified = False

        if not self.bot_token or not self.chat_id:
            self.logger.warning(
                "TelegramBridge: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing."
            )
        else:
            self.logger.info("TelegramBridge initialized (full control mode).")

    # =========================================================
    # PUBLIC API
    # =========================================================

    def start(self) -> bool:
        if not self.bot_token or not self.chat_id:
            self.logger.error(
                "Cannot start TelegramBridge – credentials missing."
            )
            return False

        if self.running:
            return True

        self.running = True
        self._thread = threading.Thread(
            target=self._poll_loop,
            name="JARVIS-TelegramBridge",
            daemon=True,
        )
        self._thread.start()

        self.send_online_notification()
        self.logger.info("TelegramBridge started (full control).")
        return True

    def stop(self) -> None:
        # Send offline BEFORE marking stopped, while network is still up.
        try:
            self.send_offline_notification(reason="JARVIS stopped")
        except Exception as exc:
            self.logger.warning("Offline notify on stop failed: %s", exc)
        self.running = False
        self.logger.info("TelegramBridge stopped.")

    def send_message(self, text: str, parse_mode: str = "HTML") -> bool:
        if not self.bot_token or not self.chat_id:
            self.logger.warning(
                "Cannot send message – bot_token or chat_id missing."
            )
            return False

        # Telegram message limit ~4096 chars
        text = str(text or "").strip()
        if not text:
            return False
        if len(text) > 4000:
            text = text[:3990] + "\n\n...(truncated)"

        try:
            response = requests.post(
                f"{self.api}/sendMessage",
                json={
                    "chat_id": self.chat_id,
                    "text": text,
                    "parse_mode": parse_mode,
                },
                timeout=15,
            )

            if response.status_code == 200:
                data = response.json()
                if data.get("ok"):
                    return True
                description = data.get("description", "Unknown error")
                self.logger.warning(
                    "Telegram API rejected message: %s | chat_id=%s",
                    description,
                    self.chat_id,
                )
                return False

            try:
                err = response.json()
                description = err.get("description", response.text)
            except Exception:
                description = response.text

            self.logger.warning(
                "Telegram sendMessage failed [%s]: %s | chat_id=%s",
                response.status_code,
                description,
                self.chat_id,
            )
            return False

        except Exception as exc:
            self.logger.warning(
                "Failed to send Telegram message: %s | chat_id=%s",
                exc,
                self.chat_id,
            )
            return False

    def send_online_notification(self) -> None:
        # New session — allow offline notify again on next stop.
        self._offline_notified = False
        now = datetime.now().strftime("%d %b %Y, %I:%M %p")

        message = (
            "🟢 <b>JARVIS Online</b>\n\n"
            f"বস, আমি অনলাইন হয়ে গেছি।\n"
            f"<b>Time:</b> {now}\n"
            f"<b>PC:</b> Active\n\n"
            "টেলিগ্রাম থেকে পুরো PC কন্ট্রোল করতে পারবেন।\n"
            "নিউজ, আনলক, স্ক্রিনশট — সব এখান থেকে।\n\n"
            "<b>Quick:</b>\n"
            "• /news – নিউজ ব্রিফিং\n"
            "• পিসি আনলক / /unlock – PIN দিয়ে আনলক\n"
            "• /status  /screenshot  /lock  /shutdown\n"
            "• যেকোনো কমান্ড লিখুন বা ভয়েস পাঠান"
        )

        ok = self.send_message(message)
        if ok:
            self.logger.info("Online notification sent successfully.")
        else:
            self.logger.warning(
                "Online notification FAILED. Check TELEGRAM_CHAT_ID "
                "and make sure you sent /start to the bot."
            )

    def send_offline_notification(
        self,
        reason: str = "PC/JARVIS stopped",
    ) -> bool:
        """Mirror of online notify — Boss sees when session is down.

        Safe to call multiple times; only the first successful path sends.
        Must run while network is still available (before OS power-off).
        """
        if self._offline_notified:
            return True
        if not self.bot_token or not self.chat_id:
            self.logger.warning(
                "Offline notify skipped – bot_token or chat_id missing."
            )
            return False

        now = datetime.now().strftime("%d %b %Y, %I:%M %p")
        reason_text = (reason or "PC/JARVIS stopped").strip()
        message = (
            "🔴 <b>JARVIS Offline</b>\n\n"
            "বস, আমি অফলাইন হয়ে গেছি।\n"
            f"<b>Time:</b> {now}\n"
            f"<b>PC:</b> Offline\n"
            f"<b>Reason:</b> {reason_text}\n\n"
            "এখন Telegram কমান্ড PC তে পৌঁছাবে না।\n"
            "JARVIS আবার চালু হলে 🟢 Online মেসেজ পাবেন।"
        )

        ok = self.send_message(message)
        if ok:
            self._offline_notified = True
            self.logger.info("Offline notification sent successfully.")
        else:
            self.logger.warning(
                "Offline notification FAILED. Check network / TELEGRAM_CHAT_ID."
            )
        return ok

    # =========================================================
    # INTERNAL POLLING
    # =========================================================

    def _poll_loop(self) -> None:
        while self.running:
            try:
                response = requests.get(
                    f"{self.api}/getUpdates",
                    params={
                        "offset": self._offset,
                        "timeout": 25,
                        "allowed_updates": ["message"],
                    },
                    timeout=30,
                )

                if response.status_code != 200:
                    time.sleep(3)
                    continue

                data = response.json()
                if not data.get("ok"):
                    time.sleep(3)
                    continue

                for update in data.get("result", []):
                    self._offset = update["update_id"] + 1
                    self._handle_update(update)

            except Exception as exc:
                self.logger.warning("Telegram poll error: %s", exc)
                time.sleep(5)

    def _handle_update(self, update: dict) -> None:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        chat_id = str(chat.get("id", ""))

        # Security: only owner
        if chat_id != str(self.chat_id):
            self.logger.warning(
                "Ignored message from unknown chat_id=%s", chat_id
            )
            return

        text = (message.get("text") or "").strip()
        if text:
            self._process_text_command(text)
            return

        voice = message.get("voice") or message.get("audio")
        if voice:
            self._process_voice(voice)
            return

    # =========================================================
    # COMMAND PROCESSING (FULL JARVIS CONTROL)
    # =========================================================

    def _process_text_command(self, text: str) -> None:
        text = text.strip()
        if not text:
            return

        lower = text.lower().strip()
        self._last_user_activity = time.time()

        # --- PIN unlock reply ---
        if self._awaiting_unlock_pin:
            self._handle_unlock_pin_reply(text)
            return

        # --- News yes/no when a headline is pending ---
        if self._news_pending_yes_no(lower):
            return

        # --- Confirmation flow ---
        if self._pending_action:
            if lower in {"yes", "হ্যাঁ", "ha", "confirm", "ok", "হ্যা", "y"}:
                action = self._pending_action
                self._pending_action = None
                # Power actions: notify offline FIRST while network is up.
                action_lower = str(action).lower()
                if any(
                    key in action_lower
                    for key in (
                        "shutdown",
                        "restart",
                        "sleep",
                        "শাটডাউন",
                        "রিস্টার্ট",
                        "স্লিপ",
                    )
                ):
                    if "restart" in action_lower or "রিস্টার্ট" in action_lower:
                        self.send_offline_notification(reason="PC restart")
                    elif "sleep" in action_lower or "স্লিপ" in action_lower:
                        self.send_offline_notification(reason="PC sleep")
                    else:
                        self.send_offline_notification(reason="PC shutdown")
                self._run_through_jarvis(action)
                return

            if lower in {"no", "না", "cancel", "নাহ", "n"}:
                self._pending_action = None
                self.send_message("❌ Action cancelled.")
                return

            self.send_message(
                "⚠️ Pending confirmation.\nReply <b>yes</b> or <b>no</b>."
            )
            return

        # --- Built-in help ---
        if lower in {"/start", "start", "/help", "help", "সাহায্য"}:
            self.send_message(
                "<b>JARVIS Remote Control</b>\n\n"
                "You have <b>full control</b>. Send any command JARVIS understands.\n\n"
                "<b>Quick commands:</b>\n"
                "• /status – PC / JARVIS status\n"
                "• /screenshot – Screen capture\n"
                "• /camera – Webcam photo\n"
                "• /unlock – Unlock JARVIS for remote use\n"
                "• /unmute – Turn sound on\n"
                "• /lock – Lock PC\n"
                "• /shutdown /restart /sleep\n"
                "• /ig – Instagram control help\n\n"
                "<b>Examples:</b>\n"
                "• open notepad\n"
                "• play music on youtube\n"
                "• ইনস্টাগ্রাম রিলস খোলো\n"
                "• what time is it\n\n"
                "You can also send <b>voice messages</b> in Bangla or English."
            )
            return

        # --- Instagram help + shortcuts ---
        if lower in {"/ig", "/instagram", "ig help", "instagram help"}:
            self.send_message(
                "<b>Instagram Voice / Telegram Control</b>\n\n"
                "<b>Shortcuts:</b>\n"
                "• /ig_open – Instagram খোলো\n"
                "• /ig_reels – Reels খোলো\n"
                "• /ig_home – Home feed\n"
                "• /ig_dm – Messages / Inbox\n"
                "• /ig_explore – Explore\n"
                "• /ig_next – পরের রিল\n"
                "• /ig_prev – আগের রিল\n"
                "• /ig_like – লাইক\n"
                "• /ig_unlike – আনলাইক\n"
                "• /ig_save – সেভ\n"
                "• /ig_share – শেয়ার\n"
                "• /ig_mute – মিউট\n"
                "• /ig_unmute – আনমিউট\n"
                "• /ig_pause – পজ\n"
                "• /ig_play – প্লে\n\n"
                "<b>Natural Bangla (text or voice):</b>\n"
                "• ইনস্টাগ্রাম খোলো / রিলস খোলো\n"
                "• পরের রিল / আগের রিল / লাইক দাও\n"
                "• সাউন্ড বন্ধ করো / সাউন্ড চালু করো\n"
                "• রাফি-কে মেসেজ দাও\n"
                "• রাফি-কে বলো আমি আসছি\n"
                "• এই রিলে দারুণ কমেন্ট করো\n"
                "• আশিকের প্রোফাইল খোলো\n"
                "• ইনস্টাগ্রামে আশিক খুঁজো"
            )
            return

        ig_shortcuts = {
            "/ig_open": "ইনস্টাগ্রাম খোলো",
            "/ig_reels": "রিলস খোলো",
            "/ig_home": "ইনস্টাগ্রাম হোমে যাও",
            "/ig_dm": "ইনস্টাগ্রাম মেসেজে যাও",
            "/ig_inbox": "ইনস্টাগ্রাম মেসেজে যাও",
            "/ig_explore": "এক্সপ্লোর খোলো",
            "/ig_profile": "প্রোফাইল খোলো",
            "/ig_next": "পরের রিল",
            "/ig_prev": "আগের রিল",
            "/ig_like": "লাইক দাও",
            "/ig_unlike": "আনলাইক করো",
            "/ig_save": "সেভ করো",
            "/ig_unsave": "আনসেভ করো",
            "/ig_share": "শেয়ার করো",
            "/ig_mute": "মিউট করো",
            "/ig_unmute": "আনমিউট করো",
            "/ig_pause": "রিল পজ করো",
            "/ig_play": "রিল চালাও",
            "/ig_follow": "ফলো করো",
            "/ig_unfollow": "আনফলো করো",
            "/ig_comment": "কমেন্ট করো",
        }
        if lower in ig_shortcuts:
            self._run_through_jarvis(ig_shortcuts[lower])
            return

        # --- Quick slash commands ---
        if lower in {"/status", "status", "স্ট্যাটাস"}:
            self._cmd_status()
            return

        if lower in {"/screenshot", "screenshot", "স্ক্রিনশট"}:
            self._cmd_screenshot()
            return

        if lower in {
            "/camera",
            "camera",
            "/webcam",
            "webcam",
            "ক্যামেরা",
            "ক্যামেরা দেখাও",
        }:
            self._cmd_camera()
            return

        if lower in {
            "/unlock",
            "unlock",
            "আনলক",
            "আনলক কর",
            "jarvis unlock",
            "pc unlock",
            "পিসি আনলক",
            "পিসি আনলক কর",
            "unlock pc",
            "আনলক পিসি",
        }:
            self._start_unlock_pin_challenge()
            return

        # News commands
        if lower in {
            "/news",
            "news",
            "নিউজ",
            "খবর",
            "নিউজ বলো",
            "খবর বলো",
            "news briefing",
        }:
            self._cmd_news()
            return

        if lower in {
            "জাতীয়",
            "ন্যাশনাল",
            "national",
            "আন্তর্জাতিক",
            "ইন্টারন্যাশনাল",
            "international",
            "দুইটাই",
            "both",
            "জাতীয় নিউজ",
            "আন্তর্জাতিক নিউজ",
        }:
            self._cmd_news_preference(lower)
            return

        if lower in {
            "/unmute",
            "unmute",
            "আনমিউট",
            "সাউন্ড চালু",
            "volume up",
        }:
            self._try_unmute_media()
            # Also route natural command
            self._run_through_jarvis("unmute")
            return

        if lower in {"/lock", "lock", "লক"}:
            self._ask_confirmation("lock pc")
            return

        if lower in {"/shutdown", "shutdown", "শাটডাউন"}:
            self._ask_confirmation("shutdown")
            return

        if lower in {"/restart", "restart", "রিস্টার্ট"}:
            self._ask_confirmation("restart")
            return

        if lower in {"/sleep", "sleep", "স্লিপ"}:
            self._ask_confirmation("sleep")
            return

        # --- Sensitive natural language detection ---
        if self._looks_sensitive(lower):
            self._ask_confirmation(text)
            return

        # --- Everything else → Full JARVIS ---
        self._run_through_jarvis(text)

    def _looks_sensitive(self, text: str) -> bool:
        t = text.lower()
        return any(k in t for k in self.SENSITIVE_KEYWORDS)

    def _ask_confirmation(self, action: str) -> None:
        self._pending_action = action
        self._pending_time = time.time()
        self.send_message(
            f"⚠️ Confirm this action?\n\n"
            f"<b>{action}</b>\n\n"
            "Reply with <b>yes</b> or <b>no</b>."
        )

    def _run_through_jarvis(self, command: str) -> None:
        """Route command to full JARVIS pipeline, reply on Telegram, and speak."""
        self.send_message(f"⏳ Processing: <i>{command}</i>")

        try:
            result = None

            # 1) Preferred: full Jarvis.process_command
            if self.jarvis is not None and hasattr(self.jarvis, "process_command"):
                try:
                    # Keep JARVIS unlocked for remote session
                    if hasattr(self.jarvis, "set_authenticated"):
                        self.jarvis.set_authenticated(True)
                    elif hasattr(self.jarvis, "authenticated"):
                        self.jarvis.authenticated = True

                    if hasattr(self.jarvis, "touch_activity"):
                        self.jarvis.touch_activity()

                    result = self.jarvis.process_command(command)

                    # If this looks like a media/youtube command, try unmute
                    if self._looks_like_media_command(command):
                        self._try_unmute_media()

                except Exception as inner_exc:
                    self.logger.exception(
                        "process_command failed: %s", inner_exc
                    )
                    self.send_message(f"❌ Command error: {inner_exc}")
                    return

            # 2) Fallback: custom callback
            elif self.on_command is not None:
                result = self.on_command(command)

            # 3) Last resort: direct PCController for basic actions
            elif self.pc is not None:
                result = self._pc_fallback(command)

            else:
                self.send_message(
                    "❌ JARVIS core not connected to Telegram bridge."
                )
                return

            reply = self._extract_reply(result)
            if not reply:
                reply = "✅ Done."

            # Always reply on Telegram
            self.send_message(reply)

            # Also speak on PC speakers (so local voice output works)
            self._speak_on_pc(reply)

        except Exception as exc:
            self.logger.exception("Command failed: %s", exc)
            self.send_message(f"❌ Error: {exc}")

    def _speak_on_pc(self, text: str) -> None:
        """Make JARVIS speak the reply on the PC speakers."""
        text = str(text or "").strip()
        if not text or self.jarvis is None:
            return

        # Strip simple HTML tags for speech
        clean = (
            text.replace("<b>", "")
            .replace("</b>", "")
            .replace("<i>", "")
            .replace("</i>", "")
            .replace("<code>", "")
            .replace("</code>", "")
            .replace("❌", "")
            .replace("✅", "")
            .replace("⏳", "")
            .strip()
        )
        if not clean:
            return

        try:
            # Best path: system event consumed by VoiceAssistant
            if hasattr(self.jarvis, "_emit_system_event"):
                self.jarvis._emit_system_event(
                    "telegram_reply",
                    clean,
                    spoken=True,
                    data={"source": "telegram"},
                )
                self.logger.info("Spoken system event emitted for Telegram reply.")
                return
        except Exception as exc:
            self.logger.warning("System event speak failed: %s", exc)

        # Fallback: try common speak methods if attached later
        for attr in ("speak", "say", "tts"):
            try:
                method = getattr(self.jarvis, attr, None)
                if callable(method):
                    method(clean)
                    return
            except Exception:
                pass

    def _looks_like_media_command(self, command: str) -> bool:
        t = command.lower()
        keywords = (
            "youtube", "play", "video", "music", "song",
            "ইউটিউব", "প্লে", "গান", "মিউজিক", "ভিডিও",
            "volume", "unmute", "mute", "sound",
        )
        return any(k in t for k in keywords)

    def _try_unmute_media(self) -> None:
        """Best-effort unmute / volume for YouTube or media after play."""
        try:
            router = getattr(self.jarvis, "command_router", None)
            if router is None:
                return

            youtube = getattr(router, "youtube", None)
            if youtube is None:
                return

            # Try common unmute / volume methods if they exist
            for name in (
                "unmute",
                "youtube_unmute",
                "set_volume",
                "volume_up",
            ):
                method = getattr(youtube, name, None)
                if callable(method):
                    try:
                        if name == "set_volume":
                            method(80)
                        else:
                            method()
                        self.logger.info("Media unmute attempted via %s", name)
                        break
                    except Exception:
                        continue

            # Also send a quiet unmute command through router if supported
            try:
                if hasattr(router, "route"):
                    router.route("unmute youtube")
            except Exception:
                pass

        except Exception as exc:
            self.logger.warning("Unmute media failed: %s", exc)

    def _extract_reply(self, result: Any) -> str:
        if result is None:
            return ""

        if isinstance(result, str):
            return result.strip()

        if isinstance(result, dict):
            for key in ("message", "response", "text", "reply"):
                val = result.get(key)
                if val:
                    text = str(val).strip()
                    if result.get("success") is False and not text.startswith("❌"):
                        return f"❌ {text}"
                    if result.get("success") and not text.startswith("✅"):
                        return f"✅ {text}"
                    return text

            action = str(result.get("action") or "").strip()
            target = str(result.get("target") or "").strip()

            if result.get("success") is False:
                err = (
                    result.get("error")
                    or result.get("error_type")
                    or "Command failed"
                )
                # Friendlier labels for common YouTube failures.
                friendly = {
                    "browser_launch_failed": (
                        "YouTube browser খোলা যায়নি। "
                        "Chrome আছে কিনা দেখুন, অথবা PC তে নিজে YouTube খুলে আবার চেষ্টা করুন।"
                    ),
                    "no_active_session": (
                        "কোনো active YouTube session নেই। আগে YouTube খুলুন।"
                    ),
                    "no_youtube_window": (
                        "YouTube window পাওয়া যায়নি। আগে YouTube খুলুন।"
                    ),
                    "missing_query": "কী সার্চ করব বলুন।",
                }
                err_key = str(result.get("error_type") or "")
                if err_key in friendly:
                    return f"❌ {friendly[err_key]}"
                return f"❌ {err}"

            if result.get("success"):
                if action.startswith("youtube_open") or action == "youtube_open":
                    return "✅ YouTube খোলা হয়েছে।"
                if action.startswith("youtube_search"):
                    q = result.get("query") or target
                    return f"✅ YouTube search: {q}" if q else "✅ YouTube search done."
                if action.startswith("youtube_"):
                    return f"✅ {action.replace('youtube_', '').replace('_', ' ').title()}."
                if target:
                    return f"✅ {target}"
                return "✅ Done."

        return str(result).strip()

    def _pc_fallback(self, command: str) -> dict:
        """Minimal fallback if Jarvis is not wired."""
        lower = command.lower()
        try:
            if "lock" in lower:
                return self.pc.lock_pc()
            if "shutdown" in lower:
                return self.pc.shutdown()
            if "restart" in lower:
                return self.pc.restart()
            if "sleep" in lower:
                return self.pc.sleep()
            if "status" in lower:
                return self.pc.get_status()
        except Exception as exc:
            return {"success": False, "error": str(exc)}

        return {
            "success": False,
            "message": "PCController-only mode. Full JARVIS not connected.",
        }

    # =========================================================
    # STATUS / SCREENSHOT
    # =========================================================

    def _cmd_status(self) -> None:
        try:
            if self.pc is not None and hasattr(self.pc, "get_status"):
                status = self.pc.get_status()
                if isinstance(status, dict) and "error" not in status:
                    msg = (
                        "📊 <b>PC Status</b>\n\n"
                        f"CPU: {status.get('cpu_percent', '?')}%\n"
                        f"RAM: {status.get('memory_percent', '?')}%\n"
                        f"Disk: {status.get('disk_percent', '?')}%\n"
                        f"Idle: {status.get('jarvis_idle_seconds', '?')}s"
                    )
                    self.send_message(msg)
                    return

            if self.jarvis is not None and hasattr(self.jarvis, "get_status"):
                status = self.jarvis.get_status()
                msg = (
                    "📊 <b>JARVIS Status</b>\n\n"
                    f"Running: {status.get('running')}\n"
                    f"State: {status.get('state')}\n"
                    f"Authenticated: {status.get('authenticated')}\n"
                    f"AI: {status.get('ai', {}).get('primary', '?')}"
                )
                self.send_message(msg)
                return

            self.send_message("Status unavailable.")
        except Exception as exc:
            self.send_message(f"Could not get status: {exc}")

    def _cmd_screenshot(self) -> None:
        try:
            from mss import mss
            from PIL import Image

            with mss() as sct:
                monitor = sct.monitors[1]
                shot = sct.grab(monitor)
                temp_path = Path(tempfile.gettempdir()) / "jarvis_screenshot.png"
                Image.frombytes(
                    "RGB", shot.size, shot.bgra, "raw", "BGRX"
                ).save(temp_path)

            with open(temp_path, "rb") as photo:
                requests.post(
                    f"{self.api}/sendPhoto",
                    data={"chat_id": self.chat_id},
                    files={"photo": photo},
                    timeout=30,
                )

            self.send_message("📸 Screenshot sent.")
            temp_path.unlink(missing_ok=True)

        except Exception as exc:
            self.logger.warning("Screenshot failed: %s", exc)
            self.send_message(
                "Screenshot needs: pip install mss Pillow\n"
                f"Error: {exc}"
            )

    def _cmd_camera(self) -> None:
        """Capture photo from PC webcam and send to Telegram."""
        self.send_message("📷 Opening camera...")

        try:
            import cv2

            # Try common camera indexes
            cap = None
            for index in (0, 1, 2):
                test = cv2.VideoCapture(index, cv2.CAP_DSHOW)
                if test is not None and test.isOpened():
                    cap = test
                    break
                if test is not None:
                    test.release()

            if cap is None:
                # Fallback without CAP_DSHOW (non-Windows)
                for index in (0, 1, 2):
                    test = cv2.VideoCapture(index)
                    if test is not None and test.isOpened():
                        cap = test
                        break
                    if test is not None:
                        test.release()

            if cap is None or not cap.isOpened():
                self.send_message(
                    "❌ No camera found.\n"
                    "Make sure a webcam is connected and not used by another app."
                )
                return

            # Warm up a few frames
            frame = None
            for _ in range(8):
                ok, frame = cap.read()
                if not ok:
                    frame = None
                time.sleep(0.05)

            cap.release()

            if frame is None:
                self.send_message("❌ Could not capture image from camera.")
                return

            temp_path = Path(tempfile.gettempdir()) / "jarvis_camera.jpg"
            cv2.imwrite(str(temp_path), frame)

            with open(temp_path, "rb") as photo:
                requests.post(
                    f"{self.api}/sendPhoto",
                    data={
                        "chat_id": self.chat_id,
                        "caption": "📷 JARVIS Camera",
                    },
                    files={"photo": photo},
                    timeout=30,
                )

            self.send_message("✅ Camera photo sent.")
            temp_path.unlink(missing_ok=True)

        except ImportError:
            self.send_message(
                "❌ Camera needs OpenCV.\n"
                "Install with:\n<code>pip install opencv-python</code>"
            )
        except Exception as exc:
            self.logger.warning("Camera capture failed: %s", exc)
            self.send_message(f"❌ Camera error: {exc}")

    def _start_unlock_pin_challenge(self) -> None:
        """Ask Boss for PIN before unlocking JARVIS / PC session."""
        try:
            from config import JARVIS_UNLOCK_PIN
        except Exception:
            JARVIS_UNLOCK_PIN = ""

        pin = (JARVIS_UNLOCK_PIN or "").strip()
        if not pin:
            self.send_message(
                "⚠️ বস, এখনো <b>JARVIS_UNLOCK_PIN</b> সেট করা নেই।\n"
                ".env ফাইলে PIN বসিয়ে JARVIS রিস্টার্ট করুন।\n\n"
                "নিরাপত্তার জন্য PIN ছাড়া আনলক করা যাবে না।"
            )
            return

        self._awaiting_unlock_pin = True
        self._unlock_pin_attempts = 0
        self.send_message(
            "🔐 <b>পিসি আনলক</b>\n\n"
            "বস, আনলক করতে আপনার <b>কোড / PIN</b> টা পাঠান।\n"
            "শুধু সংখ্যা লিখুন। বাতিল করতে <b>cancel</b> লিখুন।"
        )

    def _handle_unlock_pin_reply(self, text: str) -> None:
        lower = text.strip().lower()
        if lower in {"cancel", "না", "no", "বাতিল", "cancel কর"}:
            self._awaiting_unlock_pin = False
            self._unlock_pin_attempts = 0
            self.send_message("❌ আনলক বাতিল করা হয়েছে বস।")
            return

        try:
            from config import JARVIS_UNLOCK_PIN
        except Exception:
            JARVIS_UNLOCK_PIN = ""

        expected = (JARVIS_UNLOCK_PIN or "").strip()
        given = text.strip()

        if not expected:
            self._awaiting_unlock_pin = False
            self.send_message("⚠️ PIN কনফিগ নেই। .env চেক করুন বস।")
            return

        if given == expected:
            self._awaiting_unlock_pin = False
            self._unlock_pin_attempts = 0
            self._complete_unlock_after_pin()
            return

        self._unlock_pin_attempts += 1
        left = self._max_unlock_attempts - self._unlock_pin_attempts
        if left <= 0:
            self._awaiting_unlock_pin = False
            self._unlock_pin_attempts = 0
            self.send_message(
                "🚫 বস, অনেকবার ভুল কোড দিয়েছেন। আনলক বন্ধ করা হলো।\n"
                "পরে আবার <b>পিসি আনলক</b> লিখুন।"
            )
            return

        self.send_message(
            f"❌ কোড মিলল না বস। আর {left} বার চেষ্টা করতে পারবেন।\n"
            "আবার PIN পাঠান, অথবা <b>cancel</b> লিখুন।"
        )

    def _complete_unlock_after_pin(self) -> None:
        """PIN matched — unlock JARVIS session + best-effort wake Windows."""
        try:
            if self.jarvis is None:
                self.send_message("❌ JARVIS core কানেক্টেড না। আনলক সম্ভব না।")
                return

            if hasattr(self.jarvis, "unlock"):
                try:
                    self.jarvis.unlock(reason="telegram_pin")
                except TypeError:
                    self.jarvis.unlock()
            elif hasattr(self.jarvis, "set_authenticated"):
                self.jarvis.set_authenticated(True)
            else:
                self.jarvis.authenticated = True

            if hasattr(self.jarvis, "touch_activity"):
                self.jarvis.touch_activity()

            windows_note = ""
            try:
                import ctypes
                ctypes.windll.user32.mouse_event(0x0001, 1, 1, 0, 0)
                windows_note = (
                    "\n\nℹ️ ডিসপ্লে ওয়েক করার চেষ্টা করা হয়েছে।\n"
                    "Windows লক স্ক্রিনে আলাদা পাসওয়ার্ড থাকলে "
                    "সেটা ম্যানুয়ালি দিতে হতে পারে (সিকিউরিটি লিমিট)।"
                )
            except Exception:
                windows_note = (
                    "\n\nℹ️ JARVIS সেশন আনলক হয়ে গেছে। "
                    "Windows লক স্ক্রিন থাকলে পাসওয়ার্ড লাগতে পারে।"
                )

            self.send_message(
                "🔓 <b>আনলক সফল</b>\n\n"
                "বস, কোড মিলেছে। JARVIS আনলক — "
                "এখন টেলিগ্রাম থেকে পুরো কন্ট্রোল করতে পারবেন।"
                f"{windows_note}"
            )
            self.logger.info("JARVIS unlocked via Telegram PIN.")

        except Exception as exc:
            self.logger.exception("Unlock after PIN failed: %s", exc)
            self.send_message(f"❌ Unlock failed: {exc}")

    def _cmd_unlock(self) -> None:
        """Backward-compatible entry — starts PIN challenge."""
        self._start_unlock_pin_challenge()

    # =========================================================
    # NEWS (Telegram)
    # =========================================================

    def _news_service(self):
        if self.jarvis is None:
            return None
        return getattr(self.jarvis, "news", None)

    def _cmd_news(self) -> None:
        news = self._news_service()
        if news is None:
            self.send_message(
                "বস, নিউজ সার্ভিস এখনো রেডি না। একটু পর আবার চেষ্টা করুন।"
            )
            return
        try:
            if not news.preference:
                html = news.startup_briefing_text()
            else:
                items = news.headlines_for_preference(5)
                body = news.format_headlines(items, html=True)
                html = f"📰 <b>বস, আপনার নিউজ আপডেট</b>\n\n{body}"
            self.send_message(html)
        except Exception as exc:
            self.logger.warning("Telegram news failed: %s", exc)
            self.send_message(f"❌ নিউজ আনতে সমস্যা: {exc}")

    def _cmd_news_preference(self, choice: str) -> None:
        news = self._news_service()
        if news is None:
            self.send_message("বস, নিউজ সার্ভিস রেডি না।")
            return
        msg = news.set_preference(choice)
        self.send_message(msg)
        # Immediately show a few headlines for that preference
        items = news.headlines_for_preference(5)
        if not items:
            # fetch once
            try:
                news.poll_once()
                items = news.headlines_for_preference(5)
            except Exception:
                pass
        if items:
            self.send_message(
                "এই দেখুন বস:\n\n" + news.format_headlines(items, html=True)
            )

    def _news_pending_yes_no(self, lower: str) -> bool:
        news = self._news_service()
        if news is None or not news.has_pending_offer():
            return False
        stage = news.pending_stage()
        if lower in {
            "detail", "details", "ডিটেলস", "ডিটেইলস",
            "বিস্তারিত", "পুরাটা", "পুরো", "full",
        }:
            detail = news.tell_details()
            if detail:
                self.send_message(detail)
            return True
        if lower in {
            "yes", "হ্যাঁ", "ha", "হ্যা", "y",
            "বলো", "বল", "bolo", "bol", "ok", "okay", "শুনি", "বলুন",
        }:
            if stage == "headline":
                detail = news.tell_details()
            else:
                detail = news.tell_headline()
            if detail:
                self.send_message(detail)
            return True
        if lower in {
            "no", "না", "n", "নাহ", "থাক", "পরে", "later",
            "নাহ্", "দরকার নেই", "চাই না",
        }:
            self.send_message(news.decline_pending())
            return True
        return False

    def notify_new_headline(self, item) -> None:
        """Soft-ask only — no title until Boss says বলো."""
        news = self._news_service()
        if news is None:
            return
        if not news.has_pending_offer() or news._pending_offer is not item:
            news.mark_offered(item)
        self.send_message(news.offer_message(item))

    def notify_news_reminder(self, item) -> None:
        news = self._news_service()
        if news is None:
            return
        news.mark_offered(item)
        self.send_message(news.reminder_message(item))


    # =========================================================
    # COMPANION CHECK-IN (call from outside periodically)
    # =========================================================

    def companion_tick(self) -> None:
        """Friendly check-in if Boss is silent too long."""
        try:
            from config import (
                COMPANION_MODE_ENABLED,
                COMPANION_CHECKIN_SECONDS,
                COMPANION_CONCERN_SECONDS,
            )
        except Exception:
            return

        if not COMPANION_MODE_ENABLED:
            return

        silent = time.time() - self._last_user_activity
        now = time.time()

        if silent >= COMPANION_CONCERN_SECONDS and (
            now - self._last_concern_sent
        ) > COMPANION_CONCERN_SECONDS:
            self._last_concern_sent = now
            self.send_message(
                "বস, অনেকক্ষণ কথা বলছেন না... "
                "মন খারাপ নাকি? সব ঠিক আছে তো? আমি এখানেই আছি।"
            )
            return

        if silent >= COMPANION_CHECKIN_SECONDS and (
            now - self._last_checkin_sent
        ) > COMPANION_CHECKIN_SECONDS:
            self._last_checkin_sent = now
            self.send_message(
                "বস কি করছো? কিছু লাগলে বলো, আমি রেডি আছি।"
            )

    # =========================================================
    # VOICE (Bangla priority)
    # =========================================================

    def _process_voice(self, voice: dict) -> None:
        self.send_message("🎤 Voice message received. Processing...")

        try:
            file_id = voice.get("file_id")
            if not file_id:
                self.send_message("Could not get voice file.")
                return

            file_info = requests.get(
                f"{self.api}/getFile",
                params={"file_id": file_id},
                timeout=15,
            ).json()

            file_path = file_info.get("result", {}).get("file_path")
            if not file_path:
                self.send_message("Could not download voice file.")
                return

            audio_url = (
                f"https://api.telegram.org/file/bot{self.bot_token}/{file_path}"
            )
            audio_data = requests.get(audio_url, timeout=30).content

            temp_ogg = Path(tempfile.gettempdir()) / "jarvis_voice.ogg"
            temp_ogg.write_bytes(audio_data)

            text = self._transcribe_audio(temp_ogg)
            temp_ogg.unlink(missing_ok=True)

            if not text:
                self.send_message(
                    "Sorry, I could not understand the voice message."
                )
                return

            self.send_message(f"🗣 Understood: <b>{text}</b>")
            self._process_text_command(text)

        except Exception as exc:
            self.logger.exception("Voice processing failed: %s", exc)
            self.send_message("Failed to process voice message.")

    def _transcribe_audio(self, audio_path: Path) -> str:
        try:
            groq_key = os.getenv("GROQ_API_KEY", "").strip()
            if not groq_key:
                return ""

            from groq import Groq

            client = Groq(api_key=groq_key)
            lang = os.getenv("TELEGRAM_VOICE_LANGUAGE", "bn").strip() or "bn"

            with open(audio_path, "rb") as f:
                transcription = client.audio.transcriptions.create(
                    file=f,
                    model="whisper-large-v3",
                    language=lang,
                    response_format="text",
                )
            return str(transcription).strip()

        except Exception as exc:
            self.logger.warning("Groq Whisper failed: %s", exc)
            return ""
