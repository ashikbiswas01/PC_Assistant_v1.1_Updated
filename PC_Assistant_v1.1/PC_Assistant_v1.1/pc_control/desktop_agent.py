"""Windows desktop mouse/keyboard agent for JARVIS.

Explicit low-level control only. Higher-level site flows stay in their
own controllers. pyautogui is optional so the rest of JARVIS still boots
if it is not installed.

Unicode / Bangla text is typed via clipboard paste so non-ASCII works.
"""

from __future__ import annotations

import time
from typing import Any


class DesktopAgent:
    """Thin pyautogui wrapper. Coordinates are screen pixels."""

    def __init__(self) -> None:
        self._pyautogui = None
        self._import_error = ""
        try:
            import pyautogui

            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.05
            self._pyautogui = pyautogui
        except Exception as exc:  # pragma: no cover - env dependent
            self._import_error = str(exc)

    @property
    def available(self) -> bool:
        return self._pyautogui is not None

    def _need(self) -> Any:
        if self._pyautogui is None:
            raise RuntimeError(
                "pyautogui is not installed "
                f"({self._import_error or 'import failed'}). "
                "pip install pyautogui pillow"
            )
        return self._pyautogui

    def get_status(self) -> dict[str, Any]:
        """Quick health snapshot for status / help commands."""
        info: dict[str, Any] = {
            "success": True,
            "action": "desktop_status",
            "available": self.available,
        }
        if not self.available:
            info["error"] = self._import_error or "pyautogui missing"
            return info
        try:
            size = self.screen_size()
            info["screen_width"] = size.get("width")
            info["screen_height"] = size.get("height")
            pos = self._pyautogui.position()
            info["mouse_x"] = int(pos[0])
            info["mouse_y"] = int(pos[1])
        except Exception as exc:
            info["success"] = False
            info["error"] = str(exc)
        return info

    def screen_size(self) -> dict[str, Any]:
        gui = self._need()
        width, height = gui.size()
        return {
            "success": True,
            "action": "screen_size",
            "width": int(width),
            "height": int(height),
        }

    def move(self, x: int, y: int, duration: float = 0.15) -> dict[str, Any]:
        self._need().moveTo(int(x), int(y), duration=max(0.0, float(duration)))
        return {"success": True, "action": "move", "x": int(x), "y": int(y)}

    def click(
        self,
        x: int | None = None,
        y: int | None = None,
        button: str = "left",
        clicks: int = 1,
    ) -> dict[str, Any]:
        gui = self._need()
        kwargs: dict[str, Any] = {
            "button": button if button in {"left", "right", "middle"} else "left",
            "clicks": max(1, int(clicks)),
        }
        if x is not None and y is not None:
            kwargs["x"] = int(x)
            kwargs["y"] = int(y)
        gui.click(**kwargs)
        return {"success": True, "action": "click", **kwargs}

    def double_click(
        self,
        x: int | None = None,
        y: int | None = None,
    ) -> dict[str, Any]:
        return self.click(x=x, y=y, button="left", clicks=2)

    def drag(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        duration: float = 0.35,
        button: str = "left",
    ) -> dict[str, Any]:
        gui = self._need()
        btn = button if button in {"left", "right", "middle"} else "left"
        gui.moveTo(int(x1), int(y1), duration=0.1)
        gui.dragTo(
            int(x2),
            int(y2),
            duration=max(0.05, float(duration)),
            button=btn,
        )
        return {
            "success": True,
            "action": "drag",
            "x1": int(x1),
            "y1": int(y1),
            "x2": int(x2),
            "y2": int(y2),
            "button": btn,
        }

    def screenshot(self, max_width: int = 1280) -> dict[str, Any]:
        """Capture the screen. Image is JPEG bytes, possibly downscaled.

        x_scale/y_scale map image pixels back to screen pixels.
        """
        gui = self._need()
        image = gui.screenshot()
        screen_w, screen_h = image.size
        scale = 1.0
        if max_width and screen_w > max_width:
            scale = max_width / float(screen_w)
            image = image.resize(
                (max(1, int(screen_w * scale)), max(1, int(screen_h * scale)))
            )
        import io

        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=70)
        return {
            "success": True,
            "action": "screenshot",
            "image_bytes": buffer.getvalue(),
            "mime": "image/jpeg",
            "image_width": image.size[0],
            "image_height": image.size[1],
            "screen_width": int(screen_w),
            "screen_height": int(screen_h),
            "x_scale": screen_w / float(image.size[0]),
            "y_scale": screen_h / float(image.size[1]),
        }

    def scroll(self, amount: int) -> dict[str, Any]:
        # Positive = up, negative = down (pyautogui convention).
        self._need().scroll(int(amount))
        return {"success": True, "action": "scroll", "amount": int(amount)}

    def type_text(self, text: str, interval: float = 0.02) -> dict[str, Any]:
        """Type text. Non-ASCII (Bangla etc.) uses clipboard + Ctrl+V."""
        value = str(text)
        gui = self._need()

        # ASCII-only path stays on write for speed / no clipboard side-effects.
        if value.isascii():
            gui.write(value, interval=max(0.0, float(interval)))
            return {
                "success": True,
                "action": "type",
                "text": value,
                "method": "write",
            }

        # Unicode path: clipboard paste.
        pasted = self._paste_via_clipboard(value)
        if pasted:
            return {
                "success": True,
                "action": "type",
                "text": value,
                "method": "clipboard",
            }

        # Last resort — may drop non-ASCII characters.
        gui.write(value, interval=max(0.0, float(interval)))
        return {
            "success": True,
            "action": "type",
            "text": value,
            "method": "write_fallback",
            "warning": "unicode paste failed; some characters may be missing",
        }

    def _paste_via_clipboard(self, text: str) -> bool:
        """Copy text to clipboard and paste with Ctrl+V. Returns True on success."""
        gui = self._need()
        old = None
        try:
            try:
                import pyperclip

                try:
                    old = pyperclip.paste()
                except Exception:
                    old = None
                pyperclip.copy(text)
            except Exception:
                # Fallback: tkinter clipboard (usually present on Windows + Python).
                try:
                    import tkinter as tk

                    root = tk.Tk()
                    root.withdraw()
                    try:
                        old = root.clipboard_get()
                    except Exception:
                        old = None
                    root.clipboard_clear()
                    root.clipboard_append(text)
                    root.update()
                    root.destroy()
                except Exception:
                    return False

            time.sleep(0.05)
            gui.hotkey("ctrl", "v")
            time.sleep(0.05)
            return True
        except Exception:
            return False
        finally:
            # Best-effort restore of previous clipboard.
            if old is not None:
                try:
                    import pyperclip

                    pyperclip.copy(str(old))
                except Exception:
                    try:
                        import tkinter as tk

                        root = tk.Tk()
                        root.withdraw()
                        root.clipboard_clear()
                        root.clipboard_append(str(old))
                        root.update()
                        root.destroy()
                    except Exception:
                        pass

    def press(self, key: str) -> dict[str, Any]:
        self._need().press(str(key))
        return {"success": True, "action": "press", "key": str(key)}

    def hotkey(self, *keys: str) -> dict[str, Any]:
        cleaned = [str(key).strip().lower() for key in keys if str(key).strip()]
        if not cleaned:
            return {"success": False, "action": "hotkey", "error": "no keys"}
        self._need().hotkey(*cleaned)
        return {"success": True, "action": "hotkey", "keys": cleaned}

    def run_steps(self, steps: list[dict[str, Any]]) -> dict[str, Any]:
        """Run a short explicit action list. Stops on the first failure."""
        done: list[dict[str, Any]] = []
        for index, step in enumerate(steps):
            action = str(step.get("action") or "").strip().lower()
            try:
                if action == "move":
                    result = self.move(int(step["x"]), int(step["y"]))
                elif action == "click":
                    result = self.click(
                        step.get("x"),
                        step.get("y"),
                        button=str(step.get("button") or "left"),
                        clicks=int(step.get("clicks") or 1),
                    )
                elif action == "double_click":
                    result = self.double_click(step.get("x"), step.get("y"))
                elif action == "drag":
                    result = self.drag(
                        int(step["x1"]),
                        int(step["y1"]),
                        int(step["x2"]),
                        int(step["y2"]),
                        duration=float(step.get("duration") or 0.35),
                        button=str(step.get("button") or "left"),
                    )
                elif action == "scroll":
                    result = self.scroll(int(step.get("amount") or -3))
                elif action == "type":
                    result = self.type_text(str(step.get("text") or ""))
                elif action == "press":
                    result = self.press(str(step.get("key") or "enter"))
                elif action == "hotkey":
                    result = self.hotkey(*list(step.get("keys") or []))
                elif action == "wait":
                    time.sleep(max(0.0, float(step.get("seconds") or 0.2)))
                    result = {"success": True, "action": "wait"}
                elif action == "screen_size":
                    result = self.screen_size()
                else:
                    result = {
                        "success": False,
                        "action": action or "unknown",
                        "error": f"unsupported step: {action}",
                    }
            except Exception as exc:
                result = {"success": False, "action": action, "error": str(exc)}
            done.append(result)
            if not result.get("success"):
                return {
                    "success": False,
                    "action": "desktop_steps",
                    "failed_at": index,
                    "steps": done,
                    "error": result.get("error"),
                }
        return {"success": True, "action": "desktop_steps", "steps": done}
