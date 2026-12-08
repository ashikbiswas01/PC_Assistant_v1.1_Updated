"""Vision desktop agent for JARVIS.

Looks at a screenshot, asks a Groq vision model where to act, then
runs a short click/type/scroll plan through DesktopAgent.

Supports natural phrases ("click on the blue button"), multi-step
tasks ("open Facebook and post a status"), and remembers the last
focused screen region across rounds.

Explicit coordinate commands stay in desktop_commands.py.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from typing import Any, Optional


# ---------------------------------------------------------------------------
# Natural-language matchers (Bangla + English)
# ---------------------------------------------------------------------------

_CLICK_ON = re.compile(
    r"^(?:double[\s-]?click|ডাবল\s*ক্লিক|right[\s-]?click|রাইট\s*ক্লিক|click|ক্লিক)"
    r"\s+(?:on|the|অন|এ|তে)?\s*(.+)$",
    re.IGNORECASE,
)
_SCREEN = re.compile(
    r"^(?:screen|vision|ভিশন|স্ক্রিনে|দেখে|desktop)"
    r"(?:\s+(?:do|click|করো|ক্লিক|কর|action))?\s+(.+)$",
    re.IGNORECASE,
)
_TYPE_INTO = re.compile(
    r"^(?:type\s+(?:into|in|on)|লিখে\s*দাও|বক্সে\s*লিখো|type)\s+"
    r"(?:the\s+)?(.+?)\s*(?:this|এই|:|-|with|text)\s+(.+)$",
    re.IGNORECASE,
)
# "type hello in the search box" / "search box e hello type koro"
_TYPE_IN_FIELD = re.compile(
    r"^(?:type|লিখো|লেখ|টাইপ)\s+(.+?)\s+"
    r"(?:in|into|on|এ|তে)\s+(?:the\s+)?(.+)$",
    re.IGNORECASE,
)
# Broad multi-step / complex desktop tasks.
# IMPORTANT: Do NOT match simple "open facebook" / "open youtube" /
# "ওপেন গুগল" — those must go to CommandRouter browser/PC open path.
# Only multi-step phrases (open X and/then do Y) belong here.
_COMPLEX = re.compile(
    r"^(?:"
    # open X and/then Y  (requires a second action)
    r"(?:open|খুলে|খোলো|open\s+up)\s+.+"
    r"(?:\s+(?:and|then|and\s+then|পরে|এরপর|এবং)\s+.+)"
    # site/app + post/status/share style tasks
    r"|(?:facebook|instagram|youtube|chrome|notepad|whatsapp|messenger)"
    r".*(?:status|post|post\s+a|লিখ|দেও|দাও|share)"
    r"|(?:post|share|write)\s+(?:a\s+)?(?:status|message|comment|caption)"
    r"|(?:fill|complete|submit|save|download|upload)\s+.+"
    r"|.*(?:and then|then|পরে|এরপর|and)\s+(?:click|type|press|open|post|submit)"
    r")$",
    re.IGNORECASE,
)
# Catch-all soft vision intents that should not fall through to chat
_SOFT_VISION = re.compile(
    r"(?:"
    r"\b(?:click|ক্লিক|double[\s-]?click|right[\s-]?click)\b.+"
    r"|\b(?:type|টাইপ|লিখ)\b.+(?:box|field|input|search|bar|এলাকা|বক্স)"
    r"|\b(?:scroll|স্ক্রল)\b.+(?:to|until|পর্যন্ত)"
    r"|\b(?:press|hit)\b.+(?:button|btn|key)"
    r"|(?:blue|red|green|white|black|primary|submit|ok|cancel|save|next|login)"
    r"\s+(?:button|btn|link|icon|tab)"
    r")",
    re.IGNORECASE,
)

_MAX_ACTIONS = 5
_MAX_ROUNDS_DEFAULT = 3
_MAX_ROUNDS_CEILING = 5
_FOCUS_DECAY_SECONDS = 90.0


def parse_vision_command(command: str) -> Optional[dict[str, Any]]:
    """Return a structured vision instruction or None if not a vision cmd."""
    text = " ".join(str(command or "").strip().split())
    if not text:
        return None

    # Leave bare coordinate clicks to the explicit desktop parser.
    if re.fullmatch(
        r"(?:click|ক্লিক|double click|ডাবল ক্লিক|right click|রাইট ক্লিক)"
        r"(?:\s+\d+\s+\d+)?",
        text,
        flags=re.IGNORECASE,
    ):
        return None

    # type into X : text  /  type text in the search box
    match = _TYPE_INTO.match(text)
    if match:
        target = match.group(1).strip(" \"'")
        payload = match.group(2).strip().strip(" \"'")
        if target and payload:
            return {
                "instruction": (
                    f"Click the '{target}' field or control so it is focused, "
                    f"then type this exact text: {payload}"
                ),
                "kind": "type_into",
                "target": target,
                "text": payload,
            }

    match = _TYPE_IN_FIELD.match(text)
    if match:
        payload = match.group(1).strip(" \"'")
        target = match.group(2).strip(" \"'")
        # Avoid treating pure "type hello" (desktop) as vision.
        if target and payload and not re.fullmatch(r"\d+", target):
            return {
                "instruction": (
                    f"Click the '{target}' field or control so it is focused, "
                    f"then type this exact text: {payload}"
                ),
                "kind": "type_into",
                "target": target,
                "text": payload,
            }

    match = _SCREEN.match(text)
    if match:
        instruction = match.group(1).strip()
        if re.search(r"\b(?:click|ক্লিক)\b", text, flags=re.IGNORECASE):
            instruction = f"Click {instruction}"
        if instruction:
            return {
                "instruction": instruction,
                "kind": "screen",
                "target": instruction,
            }

    match = _CLICK_ON.match(text)
    if match:
        target = match.group(1).strip(" \"'")
        target = re.sub(
            r"^(?:the|a|an|এই|সেই)\s+",
            "",
            target,
            flags=re.IGNORECASE,
        ).strip()
        if not target or re.fullmatch(r"\d+\s+\d+", target):
            return None
        clicks = (
            2
            if re.match(r"^(?:double|ডাবল)", text, flags=re.IGNORECASE)
            else 1
        )
        button = (
            "right"
            if re.match(r"^(?:right|রাইট)", text, flags=re.IGNORECASE)
            else "left"
        )
        verb = (
            "Right-click"
            if button == "right"
            else ("Double-click" if clicks == 2 else "Click")
        )
        return {
            "instruction": f"{verb} the '{target}' control on screen",
            "kind": "click_on",
            "target": target,
            "button": button,
            "clicks": clicks,
        }

    # Multi-step / complex natural tasks — never hijack plain open/close.
    # Plain "open facebook", "go to youtube", "ওপেন গুগল" must fall through
    # to CommandRouter (browser / PC), not the vision loop.
    _plain_open = re.match(
        r"^(?:"
        r"open(?:\s+the)?(?:\s+website|\s+web|\s+app)?|"
        r"go\s+to|goto|visit|launch|"
        r"ওপেন|খুলো|খোলো|খুলে\s*দাও|চালু\s*করো"
        r")\s+\S+$",
        text,
        flags=re.IGNORECASE,
    )
    if _plain_open:
        return None

    if _COMPLEX.match(text) or _SOFT_VISION.search(text):
        return {
            "instruction": text,
            "kind": "complex",
            "target": text[:80],
            "multi_step": True,
        }

    return None


def _extract_json(raw: str) -> dict[str, Any]:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError("vision model did not return JSON")
    data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("vision JSON was not an object")
    return data


class VisionAgent:
    """Screenshot → plan → act loop with focus memory."""

    def __init__(self, desktop: Any) -> None:
        self.desktop = desktop
        self.model = os.getenv(
            "JARVIS_VISION_MODEL",
            "qwen/qwen3.8-27b",
        ).strip()
        try:
            default_rounds = int(
                os.getenv("JARVIS_VISION_ROUNDS", str(_MAX_ROUNDS_DEFAULT))
            )
            self.max_rounds = max(
                1, min(_MAX_ROUNDS_CEILING, default_rounds)
            )
        except ValueError:
            self.max_rounds = _MAX_ROUNDS_DEFAULT

        # Last successful focus region in screen pixels.
        # Helps the model stay on the same UI area across rounds.
        self._focus: Optional[dict[str, Any]] = None
        self._focus_at: float = 0.0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def act(self, command: str) -> Optional[dict[str, Any]]:
        parsed = parse_vision_command(command)
        if parsed is None:
            return None
        if self.desktop is None or not getattr(self.desktop, "available", False):
            return self._fail(
                parsed,
                "pyautogui is not installed. pip install pyautogui",
            )

        # Complex multi-step gets a few extra rounds by default.
        rounds_budget = self.max_rounds
        if parsed.get("multi_step") or parsed.get("kind") == "complex":
            rounds_budget = min(_MAX_ROUNDS_CEILING, self.max_rounds + 1)

        try:
            shot = self.desktop.screenshot()
            all_steps: list[dict[str, Any]] = []
            plan: dict[str, Any] = {}
            result: dict[str, Any] = {"success": True, "steps": []}
            round_index = 0

            for round_index in range(rounds_budget):
                plan = self._plan(
                    shot,
                    parsed["instruction"],
                    prior_steps=all_steps,
                    round_index=round_index,
                    rounds_budget=rounds_budget,
                    multi_step=bool(parsed.get("multi_step")),
                )
                steps = self._steps_from_plan(plan, shot, parsed)
                if not steps:
                    if all_steps:
                        # Previous rounds did work; model says nothing left.
                        break
                    reason = str(plan.get("reason") or "target not visible")
                    return self._fail(parsed, reason)

                result = self.desktop.run_steps(steps)
                executed = result.get("steps") or steps
                all_steps.extend(executed)
                self._update_focus(executed, plan)

                if not result.get("success"):
                    break
                if plan.get("done", True) or round_index + 1 >= rounds_budget:
                    break

                # Brief pause so UI can react before next screenshot.
                time.sleep(0.35)
                shot = self.desktop.screenshot()
            else:
                result = {"success": True, "steps": all_steps}

        except Exception as exc:
            return self._fail(parsed, str(exc))

        ok = bool(result.get("success"))
        label = str(plan.get("label") or parsed.get("target") or "screen")
        message = (
            f"স্ক্রিনে {label} এ কাজ করেছি।"
            if _has_bangla(command)
            else f"Did that on screen: {label}."
        )
        if not ok:
            message = (
                "স্ক্রিনে কাজটা শেষ হয়নি।"
                if _has_bangla(command)
                else "Could not finish the screen action."
            )
        return {
            "success": ok,
            "handled": True,
            "source": "vision",
            "action": "vision_act",
            "target": parsed.get("target") or "",
            "label": label,
            "steps": all_steps,
            "rounds": round_index + 1,
            "focus": self._focus,
            "message": message,
            "error": result.get("error"),
        }

    # ------------------------------------------------------------------
    # Focus memory
    # ------------------------------------------------------------------

    def _update_focus(
        self,
        steps: list[dict[str, Any]],
        plan: dict[str, Any],
    ) -> None:
        """Remember last click / label so the next plan can stay local."""
        focus_hint = plan.get("focus")
        if isinstance(focus_hint, dict):
            try:
                self._focus = {
                    "x": int(focus_hint.get("x", 0)),
                    "y": int(focus_hint.get("y", 0)),
                    "label": str(plan.get("label") or ""),
                    "w": int(focus_hint.get("w") or 200),
                    "h": int(focus_hint.get("h") or 120),
                }
                self._focus_at = time.time()
                return
            except (TypeError, ValueError):
                pass

        for step in reversed(steps):
            if step.get("action") == "click" and step.get("success", True):
                try:
                    self._focus = {
                        "x": int(step["x"]),
                        "y": int(step["y"]),
                        "label": str(plan.get("label") or ""),
                        "w": 220,
                        "h": 140,
                    }
                    self._focus_at = time.time()
                    return
                except (KeyError, TypeError, ValueError):
                    continue

    def _focus_prompt_snippet(self) -> str:
        if not self._focus:
            return ""
        if time.time() - self._focus_at > _FOCUS_DECAY_SECONDS:
            self._focus = None
            return ""
        f = self._focus
        return (
            f" Recent focus was near screen pixel ({f.get('x')}, {f.get('y')}) "
            f"label '{f.get('label')}'. Prefer continuing near that region "
            "unless the request clearly needs another area. "
        )

    # ------------------------------------------------------------------
    # Planning
    # ------------------------------------------------------------------

    def _plan(
        self,
        shot: dict[str, Any],
        instruction: str,
        prior_steps: Optional[list[dict[str, Any]]] = None,
        round_index: int = 0,
        rounds_budget: int = 3,
        multi_step: bool = False,
    ) -> dict[str, Any]:
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is not configured")
        from groq import Groq

        encoded = base64.b64encode(shot["image_bytes"]).decode("ascii")
        history = ""
        if prior_steps:
            # Keep history compact — only action summary.
            summary = []
            for s in prior_steps[-12:]:
                act = s.get("action")
                if act == "click":
                    summary.append(
                        f"click({s.get('x')},{s.get('y')})"
                    )
                elif act == "type":
                    summary.append(f"type({str(s.get('text') or '')[:40]})")
                elif act == "hotkey":
                    summary.append(f"hotkey({'+'.join(s.get('keys') or [])})")
                elif act == "press":
                    summary.append(f"press({s.get('key')})")
                elif act == "scroll":
                    summary.append(f"scroll({s.get('amount')})")
                elif act == "wait":
                    summary.append("wait")
            history = f" Already did: {', '.join(summary)}. "

        multi_hint = ""
        if multi_step:
            multi_hint = (
                " This is a multi-step task. Break it into small UI actions. "
                "Use hotkeys when faster (e.g. ctrl+l for address bar, "
                "win for Start). After opening an app/site, set done=false "
                "so a later round can finish typing/posting. "
            )

        prompt = (
            "You are a Windows desktop vision controller for JARVIS. "
            f"User request: {instruction}. "
            f"Look {round_index + 1} of {rounds_budget}. "
            f"{history}"
            f"{self._focus_prompt_snippet()}"
            f"{multi_hint}"
            "Reply with JSON only, no markdown. "
            "Schema: {"
            '"found": true, '
            '"done": false, '
            '"label": "short name of target", '
            '"focus": {"x": 0, "y": 0, "w": 200, "h": 120}, '
            '"actions": [{"action": "click", "x": 0, "y": 0, '
            '"button": "left", "clicks": 1}]'
            "}. "
            "Allowed actions: click, type, press, hotkey, scroll, wait, drag. "
            'hotkey uses {"action": "hotkey", "keys": ["ctrl", "l"]}. '
            'type uses {"action": "type", "text": "..."}. '
            'wait uses {"action": "wait", "seconds": 0.4}. '
            'drag uses {"action": "drag", "x1": 0, "y1": 0, "x2": 100, "y2": 100}. '
            "x and y are pixels in THIS image "
            f"({shot['image_width']}x{shot['image_height']}). "
            f"At most {_MAX_ACTIONS} actions this round. "
            "Prefer the most visible matching control. "
            "For 'blue button' / colored UI, match color + label. "
            "For search/input boxes, click the box first then type. "
            "Set done true only when the full user request is finished. "
            "If the target is not visible, "
            '{"found": false, "done": true, "reason": "why"}.'
        )

        client = Groq(api_key=api_key)
        completion = client.chat.completions.create(
            model=self.model,
            temperature=0,
            max_tokens=450,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{shot['mime']};base64,{encoded}",
                            },
                        },
                    ],
                }
            ],
        )
        raw = completion.choices[0].message.content or ""
        return _extract_json(raw)

    def _steps_from_plan(
        self,
        plan: dict[str, Any],
        shot: dict[str, Any],
        parsed: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if not plan.get("found", True):
            return []
        actions = plan.get("actions") or []
        if not isinstance(actions, list):
            return []
        x_scale = float(shot.get("x_scale") or 1)
        y_scale = float(shot.get("y_scale") or 1)
        screen_w = int(shot.get("screen_width") or 0)
        screen_h = int(shot.get("screen_height") or 0)
        steps: list[dict[str, Any]] = []
        for item in actions[:_MAX_ACTIONS]:
            if not isinstance(item, dict):
                continue
            action = str(item.get("action") or "").strip().lower()
            if action == "click":
                try:
                    x = int(float(item["x"]) * x_scale)
                    y = int(float(item["y"]) * y_scale)
                except (KeyError, TypeError, ValueError):
                    continue
                if screen_w and screen_h:
                    x = min(max(0, x), screen_w - 1)
                    y = min(max(0, y), screen_h - 1)
                steps.append(
                    {
                        "action": "click",
                        "x": x,
                        "y": y,
                        "button": parsed.get("button")
                        or item.get("button")
                        or "left",
                        "clicks": int(
                            parsed.get("clicks")
                            or item.get("clicks")
                            or 1
                        ),
                    }
                )
            elif action == "type":
                text = str(item.get("text") or parsed.get("text") or "")
                if text:
                    steps.append({"action": "type", "text": text})
            elif action == "press":
                steps.append(
                    {
                        "action": "press",
                        "key": str(item.get("key") or "enter"),
                    }
                )
            elif action == "hotkey":
                keys = item.get("keys") or []
                if isinstance(keys, str):
                    keys = keys.replace("+", " ").split()
                cleaned = [
                    str(key).strip().lower()
                    for key in keys
                    if str(key).strip()
                ]
                if cleaned:
                    steps.append({"action": "hotkey", "keys": cleaned})
            elif action == "scroll":
                steps.append(
                    {
                        "action": "scroll",
                        "amount": int(item.get("amount") or -3),
                    }
                )
            elif action == "wait":
                steps.append(
                    {
                        "action": "wait",
                        "seconds": float(item.get("seconds") or 0.35),
                    }
                )
            elif action == "drag":
                try:
                    x1 = int(float(item["x1"]) * x_scale)
                    y1 = int(float(item["y1"]) * y_scale)
                    x2 = int(float(item["x2"]) * x_scale)
                    y2 = int(float(item["y2"]) * y_scale)
                except (KeyError, TypeError, ValueError):
                    continue
                if screen_w and screen_h:
                    x1 = min(max(0, x1), screen_w - 1)
                    y1 = min(max(0, y1), screen_h - 1)
                    x2 = min(max(0, x2), screen_w - 1)
                    y2 = min(max(0, y2), screen_h - 1)
                steps.append(
                    {
                        "action": "drag",
                        "x1": x1,
                        "y1": y1,
                        "x2": x2,
                        "y2": y2,
                        "duration": float(item.get("duration") or 0.35),
                        "button": str(item.get("button") or "left"),
                    }
                )
        return steps

    @staticmethod
    def _fail(parsed: dict[str, Any], error: str) -> dict[str, Any]:
        return {
            "success": False,
            "handled": True,
            "source": "vision",
            "action": "vision_act",
            "target": parsed.get("target") or "",
            "message": error,
            "error": error,
        }


def _has_bangla(text: str) -> bool:
    return bool(re.search(r"[\u0980-\u09FF]", str(text or "")))
