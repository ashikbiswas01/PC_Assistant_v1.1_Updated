from __future__ import annotations

import json
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse


class DashboardController:
    """
    Local JARVIS Dashboard Bridge.

    Responsibilities:
    - Serve the JARVIS HTML dashboard.
    - Provide local REST API endpoints.
    - Send dashboard commands to the real JARVIS core.
    - Return JARVIS responses to the dashboard.
    - Keep synchronized chat history.
    - Open the dashboard in the default browser.
    """

    def __init__(
        self,
        jarvis: Any,
        voice_assistant: Any = None,
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> None:

        self.jarvis = jarvis
        self.voice_assistant = voice_assistant

        self.host = host
        self.port = int(port)

        self.dashboard_url = (
            f"http://{self.host}:{self.port}/"
        )

        self.dashboard_file = (
            self._resolve_dashboard_file()
        )

        self.server: Optional[
            ThreadingHTTPServer
        ] = None

        self.server_thread: Optional[
            threading.Thread
        ] = None

        self.running = False

        self._lock = threading.RLock()

        self._messages: list[
            dict[str, Any]
        ] = []

    # ==========================================================
    # DASHBOARD FILE RESOLUTION
    # ==========================================================

    def _resolve_dashboard_file(self) -> Path:
        """
        Find dashboard HTML from common locations.
        """

        base = Path(__file__).resolve().parent
        project_root = base.parent

        candidates = [
            base / "neural_dashboard.html",
            base / "jarvis_neural_dashboard.html",  # legacy filename
            base / "preview.html",
            project_root / "neural_dashboard.html",
            project_root / "jarvis_neural_dashboard.html",
            project_root / "preview.html",
            project_root / "dashboard" / "neural_dashboard.html",
            project_root / "dashboard" / "jarvis_neural_dashboard.html",
            project_root / "dashboard" / "preview.html",
        ]

        for path in candidates:
            try:
                if path.is_file():
                    return path
            except OSError:
                continue

        return project_root / "dashboard" / "neural_dashboard.html"

    # ==========================================================
    # START SERVER
    # ==========================================================

    def start(self) -> bool:

        if self.running and self.server is not None:
            return True

        if not self.dashboard_file.exists():

            raise FileNotFoundError(
                "Dashboard HTML not found: "
                f"{self.dashboard_file}"
            )

        controller = self

        class Handler(
            BaseHTTPRequestHandler
        ):
            """
            HTTP handler for local JARVIS dashboard.
            """

            # --------------------------------------------------
            # SILENT HTTP LOGGING
            # --------------------------------------------------

            def log_message(
                self,
                format: str,
                *args: Any,
            ) -> None:
                return

            # --------------------------------------------------
            # HEADERS
            # --------------------------------------------------

            def _send_headers(
                self,
                status: int = 200,
                content_type: str = (
                    "application/json"
                ),
            ) -> None:

                self.send_response(status)

                self.send_header(
                    "Content-Type",
                    f"{content_type}; charset=utf-8",
                )

                self.send_header(
                    "Cache-Control",
                    "no-store",
                )

                self.send_header(
                    "Access-Control-Allow-Origin",
                    "*",
                )

                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Content-Type",
                )

                self.send_header(
                    "Access-Control-Allow-Methods",
                    "GET,POST,OPTIONS",
                )

                self.end_headers()

            # --------------------------------------------------
            # JSON RESPONSE
            # --------------------------------------------------

            def _json(
                self,
                payload: Any,
                status: int = 200,
            ) -> None:

                try:

                    data = json.dumps(
                        payload,
                        ensure_ascii=False,
                    ).encode("utf-8")

                except Exception:

                    data = json.dumps(
                        {
                            "success": False,
                            "error": (
                                "json_serialization_failed"
                            ),
                        },
                        ensure_ascii=False,
                    ).encode("utf-8")

                    status = 500

                self._send_headers(
                    status=status,
                    content_type="application/json",
                )

                try:

                    self.wfile.write(data)

                except (BrokenPipeError, ConnectionResetError):

                    pass

            # --------------------------------------------------
            # READ JSON BODY
            # --------------------------------------------------

            def _read_json(
                self,
            ) -> dict[str, Any]:

                try:

                    length = int(
                        self.headers.get(
                            "Content-Length",
                            "0",
                        )
                    )

                except (ValueError, TypeError):

                    length = 0

                if length <= 0:
                    return {}

                try:

                    raw = self.rfile.read(length)

                    payload = json.loads(
                        raw.decode("utf-8")
                    )

                except Exception:

                    return {}

                if not isinstance(
                    payload,
                    dict,
                ):

                    return {}

                return payload

            # --------------------------------------------------
            # PATH
            # --------------------------------------------------

            def _path(self) -> str:

                return urlparse(
                    self.path
                ).path

            # --------------------------------------------------
            # GET
            # --------------------------------------------------

            def do_GET(self) -> None:

                path = self._path()

                # ----------------------------------------------
                # DASHBOARD HTML
                # ----------------------------------------------

                if path == "/":

                    try:

                        content = (
                            controller.dashboard_file
                            .read_text(
                                encoding="utf-8"
                            )
                            .encode("utf-8")
                        )

                        self._send_headers(
                            status=200,
                            content_type="text/html",
                        )

                        self.wfile.write(
                            content
                        )

                    except Exception as exc:

                        self._json(
                            {
                                "success": False,
                                "error": str(exc),
                            },
                            status=500,
                        )

                    return

                # ----------------------------------------------
                # STATUS
                # ----------------------------------------------

                if path == "/api/status":

                    self._json(
                        controller.get_status()
                    )

                    return

                # ----------------------------------------------
                # MESSAGE HISTORY
                # ----------------------------------------------

                if path == "/api/messages":

                    self._json(
                        {
                            "success": True,
                            "messages": (
                                controller.get_messages()
                            ),
                        }
                    )

                    return

                # ----------------------------------------------
                # HEALTH
                # ----------------------------------------------

                if path == "/api/health":

                    self._json(
                        {
                            "success": True,
                            "running": controller.running,
                            "jarvis_available": (
                                controller.jarvis is not None
                            ),
                            "assistant_available": (
                                controller.jarvis is not None
                            ),
                        }
                    )

                    return

                if path == "/api/live/status":
                    self._json(controller.live_status())
                    return

                if path == "/api/console":
                    self._json(controller.console_status())
                    return

                if path == "/api/voices":
                    self._json(controller.list_voices())
                    return

                if path == "/api/remote/qr.png":
                    try:
                        qr_path = (
                            Path(__file__).resolve().parent.parent
                            / "data"
                            / "remote_qr.png"
                        )
                        if not qr_path.exists():
                            try:
                                from remote.remote_server import get_remote_server
                                srv = get_remote_server()
                                if getattr(srv, "is_running", False):
                                    srv.save_qr_file(qr_path)
                            except Exception:
                                pass
                        if qr_path.exists():
                            data = qr_path.read_bytes()
                            self.send_response(200)
                            self.send_header("Content-Type", "image/png")
                            self.send_header("Cache-Control", "no-cache")
                            self.send_header("Content-Length", str(len(data)))
                            self.end_headers()
                            self.wfile.write(data)
                            return
                    except Exception:
                        pass
                    self._json(
                        {"success": False, "error": "QR not ready"},
                        status=404,
                    )
                    return

                if path == "/api/remote/info":
                    info = {
                        "ok": False,
                        "url": "",
                        "ip": "",
                        "port": 0,
                        "name": "",
                    }
                    try:
                        from remote.remote_server import get_remote_server
                        srv = get_remote_server()
                        if getattr(srv, "is_running", False):
                            info = {
                                "ok": True,
                                "url": srv.url,
                                "ip": srv.lan_ip,
                                "port": srv.port,
                                "name": srv.assistant_name,
                            }
                    except Exception as e:
                        info["error"] = type(e).__name__
                    self._json(info)
                    return

                self._json(
                    {
                        "success": False,
                        "error": "Not found",
                    },
                    status=404,
                )

            # --------------------------------------------------
            # OPTIONS
            # --------------------------------------------------

            def do_OPTIONS(self) -> None:

                self._send_headers(
                    status=204
                )

            # --------------------------------------------------
            # POST
            # --------------------------------------------------

            def do_POST(self) -> None:

                path = self._path()
                payload = self._read_json()

                # ----------------------------------------------
                # COMMAND
                # ----------------------------------------------

                if path == "/api/command":

                    command = str(
                        payload.get(
                            "command",
                            "",
                        )
                        or ""
                    ).strip()

                    if not command:

                        self._json(
                            {
                                "success": False,
                                "error": "empty_command",
                                "handled": True,
                            },
                            status=400,
                        )

                        return

                    result = (
                        controller.execute_command(
                            command
                        )
                    )

                    success = bool(
                        result.get(
                            "success",
                            False,
                        )
                    )

                    status = (
                        200
                        if success
                        else 400
                    )

                    self._json(
                        result,
                        status=status,
                    )

                    return

                # ----------------------------------------------
                # OPEN DASHBOARD
                # ----------------------------------------------

                if path == "/api/open":

                    result = (
                        controller.open_dashboard()
                    )

                    self._json(
                        result
                    )

                    return

                # ----------------------------------------------
                # LOCK
                # ----------------------------------------------

                if path == "/api/lock":

                    result = (
                        controller.lock_jarvis()
                    )

                    self._json(
                        result
                    )

                    return

                if path == "/api/live/start":
                    self._json(controller.live_start())
                    return

                if path == "/api/live/stop":
                    self._json(controller.live_stop())
                    return

                if path == "/api/live/mute":
                    self._json(controller.live_mute())
                    return

                if path == "/api/console/toggle":
                    self._json(controller.toggle_console())
                    return

                if path == "/api/console/hide":
                    self._json(controller.hide_console())
                    return

                if path == "/api/console/show":
                    self._json(controller.show_console())
                    return

                if path == "/api/voices":
                    self._json(controller.list_voices())
                    return

                if path == "/api/voices/set":
                    preset_id = ""
                    if isinstance(payload, dict):
                        preset_id = str(
                            payload.get("preset_id")
                            or payload.get("id")
                            or payload.get("voice")
                            or ""
                        )
                    self._json(controller.set_voice(preset_id))
                    return

                self._json(
                    {
                        "success": False,
                        "error": "Not found",
                    },
                    status=404,
                )

        try:

            self.server = (
                ThreadingHTTPServer(
                    (
                        self.host,
                        self.port,
                    ),
                    Handler,
                )
            )

            self.server.daemon_threads = True

            self.running = True

            self.server_thread = (
                threading.Thread(
                    target=self.server.serve_forever,
                    name="JARVIS-Dashboard-Server",
                    daemon=True,
                )
            )

            self.server_thread.start()

            return True

        except Exception:

            self.running = False

            if self.server is not None:

                try:
                    self.server.server_close()
                except Exception:
                    pass

                self.server = None

            raise

    # ==========================================================
    # STOP SERVER
    # ==========================================================


    # ==========================================================
    # CONSOLE WINDOW (CMD hide / unhide)
    # ==========================================================

    def console_status(self) -> dict:
        try:
            from core.console_window import status
            return status()
        except Exception as exc:
            return {"success": False, "error": str(exc), "hidden": False, "available": False}

    def toggle_console(self) -> dict:
        try:
            from core.console_window import toggle_console
            return toggle_console()
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def hide_console(self) -> dict:
        try:
            from core.console_window import hide_console
            return hide_console()
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def show_console(self) -> dict:
        try:
            from core.console_window import show_console
            return show_console()
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    # ==========================================================
    # VOICE PRESETS (Edge TTS)
    # ==========================================================

    def _voice_engine(self):
        va = self._voice_assistant()
        if va is None:
            return None
        return getattr(va, "voice", None)

    def list_voices(self) -> dict:
        try:
            engine = self._voice_engine()
            if engine is None:
                from voice.voice_engine import VoiceEngine
                presets = list(VoiceEngine.VOICE_PRESETS)
                return {
                    "success": True,
                    "presets": presets,
                    "current": None,
                    "available": False,
                }
            presets = engine.list_voice_presets()
            current = next((p for p in presets if p.get("selected")), None)
            return {
                "success": True,
                "presets": presets,
                "current": current,
                "available": True,
                "bn": getattr(engine, "edge_bengali_voice", None),
                "en": getattr(engine, "edge_english_voice", None),
            }
        except Exception as exc:
            return {"success": False, "error": str(exc), "presets": []}

    def set_voice(self, preset_id: str) -> dict:
        try:
            engine = self._voice_engine()
            if engine is None:
                return {
                    "success": False,
                    "error": "voice_engine_unavailable",
                }
            result = engine.set_voice_preset(str(preset_id or ""))
            if result.get("success") and hasattr(engine, "speak"):
                try:
                    name = (result.get("preset") or {}).get("name") or preset_id
                    engine.speak(
                        f"Voice changed to {name}.",
                        wait=False,
                    )
                except Exception:
                    pass
            return result
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def stop(self) -> None:

        self.running = False

        server = self.server
        self.server = None

        if server is not None:

            try:
                server.shutdown()
            except Exception:
                pass

            try:
                server.server_close()
            except Exception:
                pass

        thread = self.server_thread
        self.server_thread = None

        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):

            try:
                thread.join(timeout=2.0)
            except Exception:
                pass

    # ==========================================================
    # OPEN DASHBOARD
    # ==========================================================

    def open_dashboard(
        self,
    ) -> dict[str, Any]:

        try:

            if not self.running:

                self.start()

            opened = webbrowser.open(
                self.dashboard_url
            )

            return {
                "success": bool(opened) or True,
                "action": "open_dashboard",
                "url": self.dashboard_url,
                "handled": True,
            }

        except Exception as exc:

            return {
                "success": False,
                "action": "open_dashboard",
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # EXECUTE COMMAND
    # ==========================================================

    def execute_command(
        self,
        command: str,
    ) -> dict[str, Any]:

        command = str(command or "").strip()

        if not command:
            return {
                "success": False,
                "error": "empty_command",
                "handled": True,
            }

        if self.jarvis is None:
            return {
                "success": False,
                "error": "jarvis_unavailable",
                "handled": True,
            }

        try:
            # ======================================================
            # DASHBOARD -> REAL JARVIS CORE
            # ======================================================
            #
            # NOTE: jarvis.process_command() already records both
            # the user command and the JARVIS response into this
            # same DashboardController's chat history internally
            # (via _record_dashboard_user / _record_dashboard_jarvis).
            # Do NOT call record_message() again here for the user
            # command -- doing so produced duplicate chat bubbles
            # for every dashboard command and made it look like two
            # separate JARVIS pipelines were responding instead of
            # one central pipeline.
            # ======================================================

            result = self.jarvis.process_command(command)

            # ======================================================
            # NORMALIZE JARVIS RESULT
            # ======================================================

            if isinstance(result, dict):
                final_result = dict(result)

            elif result is None:
                final_result = {
                    "success": False,
                    "action": "empty_response",
                    "message": "JARVIS did not return a response.",
                    "handled": True,
                }

            else:
                final_result = {
                    "success": True,
                    "action": "conversation",
                    "message": str(result),
                    "handled": True,
                }

            # ======================================================
            # FINAL JARVIS MESSAGE
            # ======================================================

            message = str(
                final_result.get("message")
                or final_result.get("response")
                or ""
            ).strip()

            # ======================================================
            # JARVIS's response was already recorded into the
            # dashboard chat history inside jarvis.process_command()
            # above -- see the note in the DASHBOARD -> REAL JARVIS
            # CORE section. Recording it again here duplicated every
            # JARVIS reply in the dashboard UI.
            # ======================================================

            # ======================================================
            # OPTIONAL VOICE OUTPUT
            # ======================================================

            if (
                self.voice_assistant is not None
                and message
            ):
                try:
                    # Prefer speak_text (raw string) — direct TTS path.
                    speak_text = getattr(
                        self.voice_assistant,
                        "speak_text",
                        None,
                    )
                    if callable(speak_text):
                        speak_text(message)
                    else:
                        speak = getattr(
                            self.voice_assistant,
                            "speak_response",
                            None,
                        )
                        if callable(speak):
                            speak(message)
                except Exception:
                    pass

            # Make sure frontend always gets message
            final_result["message"] = message
            final_result["success"] = bool(
                final_result.get("success", True)
            )
            final_result["handled"] = True

            return final_result

        except Exception as exc:

            return {
                "success": False,
                "action": "command_error",
                "error": str(exc),
                "message": f"JARVIS error: {exc}",
                "handled": True,
            }
    # ==========================================================
    # LOCK JARVIS
    # ==========================================================

    
    def _voice_assistant(self):
        return getattr(self, "voice_assistant", None)

    def live_status(self) -> dict:
        va = self._voice_assistant()
        if va is None or not hasattr(va, "live_status"):
            return {"success": True, "active": False, "state": "idle", "muted": False}
        try:
            st = va.live_status()
            st["success"] = True
            return st
        except Exception as exc:
            return {"success": False, "active": False, "state": "idle", "error": str(exc)}

    def live_start(self) -> dict:
        va = self._voice_assistant()
        if va is None or not hasattr(va, "start_live_conversation"):
            return {"success": False, "error": "voice_unavailable", "message": "Voice assistant not connected."}
        try:
            return va.start_live_conversation()
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def live_stop(self) -> dict:
        va = self._voice_assistant()
        if va is None or not hasattr(va, "stop_live_conversation"):
            return {"success": True, "state": "idle"}
        try:
            return va.stop_live_conversation()
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def live_mute(self) -> dict:
        va = self._voice_assistant()
        if va is None or not hasattr(va, "_get_live"):
            return {"success": False, "error": "voice_unavailable"}
        try:
            live = va._get_live()
            if live is None:
                return {"success": False, "error": "live_unavailable"}
            muted = live.toggle_mute()
            return {"success": True, "muted": muted, "state": live.state}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def lock_jarvis(
        self,
    ) -> dict[str, Any]:

        if self.jarvis is None:

            return {
                "success": False,
                "error": "jarvis_unavailable",
                "handled": True,
            }

        try:

            lock_method = getattr(
                self.jarvis,
                "lock",
                None,
            )

            if not callable(lock_method):

                return {
                    "success": False,
                    "error": "lock_method_unavailable",
                    "handled": True,
                }

            lock_method()

            return {
                "success": True,
                "action": "lock",
                "message": "JARVIS locked.",
                "handled": True,
            }

        except Exception as exc:

            return {
                "success": False,
                "action": "lock",
                "error": str(exc),
                "handled": True,
            }

    # ==========================================================
    # STATUS
    # ==========================================================

    def get_status(
        self,
    ) -> dict[str, Any]:

        try:

            status = (
                self.jarvis.get_status()
                if self.jarvis is not None
                else {}
            )

        except Exception:

            status = {}

        if not isinstance(
            status,
            dict,
        ):

            status = {}

        # ------------------------------------------------------
        # Voice status
        # ------------------------------------------------------

        speaking = False
        listening = False

        if self.voice_assistant is not None:

            try:

                speaking = bool(
                    getattr(
                        self.voice_assistant,
                        "speaking",
                        False,
                    )
                )

            except Exception:
                pass

            try:

                listening = bool(
                    getattr(
                        self.voice_assistant,
                        "listening",
                        False,
                    )
                )

            except Exception:
                pass

        dashboard_status = {
            "running": self.running,
            "speaking": speaking,
            "listening": listening,
            "url": self.dashboard_url,
        }

        # Do not destroy an existing dashboard object.
        existing_dashboard = status.get(
            "dashboard"
        )

        if isinstance(
            existing_dashboard,
            dict,
        ):

            dashboard_status = {
                **existing_dashboard,
                **dashboard_status,
            }

        return {
            **status,
            "dashboard": dashboard_status,
        }

    # ==========================================================
    # RECORD MESSAGE
    # ==========================================================

    def record_message(
        self,
        role: str,
        text: str,
    ) -> None:

        text = str(
            text or ""
        ).strip()

        if not text:
            return

        normalized_role = (
            "user"
            if str(role).lower() == "user"
            else "jarvis"
        )

        entry = {
            "role": normalized_role,
            "text": text,
            "timestamp": (
                datetime.now().isoformat(
                    timespec="seconds"
                )
            ),
        }

        with self._lock:

            self._messages.append(
                entry
            )

            # Keep last 200 messages only.
            if len(
                self._messages
            ) > 200:

                self._messages = (
                    self._messages[-200:]
                )

    # ==========================================================
    # GET MESSAGES
    # ==========================================================

    def get_messages(
        self,
    ) -> list[dict[str, Any]]:

        with self._lock:

            return [
                dict(message)
                for message in self._messages
            ]

    # ==========================================================
    # CLEAR MESSAGES
    # ==========================================================

    def clear_messages(
        self,
    ) -> None:

        with self._lock:

            self._messages.clear()