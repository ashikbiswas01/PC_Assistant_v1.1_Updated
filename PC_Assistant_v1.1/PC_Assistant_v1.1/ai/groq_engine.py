from __future__ import annotations

import os
from typing import Any, Optional

from dotenv import load_dotenv
from groq import Groq


# ============================================================
# ENVIRONMENT
# ============================================================

load_dotenv()

GROQ_API_KEY = os.getenv(
    "GROQ_API_KEY"
)

# Prefer .env GROQ_MODEL. Default to openai/gpt-oss-120b (public
# on Groq free/dev). Note: llama-3.1-8b-instant is often Enterprise-only.
# gpt-oss models are reasoning models — they spend completion tokens on
# internal "reasoning" before "content". max_tokens must be high enough
# or content comes back empty and JARVIS falls back to the
# "AI থেকে উত্তর পাওয়া যাচ্ছে না" message.
def _sanitize_model_id(raw: str | None) -> str:
    """
    Clean GROQ_MODEL from .env / environment.

    Common mistake: value is set as "GROQ_MODEL=llama-3.1-8b-instant"
    instead of just "llama-3.1-8b-instant". Strip that prefix so the
    API receives a valid model id.
    """
    value = (raw or "").strip().strip("\"'")
    if not value:
        return ""
    # Strip accidental "GROQ_MODEL=..." or "groq_model=..." prefix
    lower = value.lower()
    for prefix in ("groq_model=", "groq-model=", "model="):
        if lower.startswith(prefix):
            value = value[len(prefix):].strip().strip("\"'")
            lower = value.lower()
            break
    return value


MODEL = (
    _sanitize_model_id(os.getenv("GROQ_MODEL"))
    or "openai/gpt-oss-120b"
)

# Completion budget. Reasoning models (gpt-oss-*) need headroom so
# the spoken answer is not truncated to empty content.
_DEFAULT_MAX_TOKENS = 1024
_REASONING_MAX_TOKENS = 1536


def _max_tokens_for_model(model: str) -> int:
    name = (model or "").lower()
    if "gpt-oss" in name or "reasoning" in name:
        return _REASONING_MAX_TOKENS
    return _DEFAULT_MAX_TOKENS


def _message_text(message: Any) -> str:
    """
    Extract the spoken reply from a Groq chat message.

    gpt-oss models may put text in ``content``, or leave content
    empty while finishing early on reasoning. Prefer content; if
    empty, do not invent an answer from reasoning (that is internal
    chain-of-thought and not meant for the user).
    """
    if message is None:
        return ""
    content = getattr(message, "content", None)
    if content is None and isinstance(message, dict):
        content = message.get("content")
    text = str(content or "").strip()
    return text


class GroqEngine:
    """
    JARVIS Groq AI Engine.

    Responsibilities:
        - Natural conversation
        - Natural action responses
        - Realtime web-context answers
        - Website-name understanding
        - Bengali / English / Banglish language matching
        - Conversation continuity (via optional
          conversation_history passed into ask())

    IMPORTANT:
        Groq does NOT execute PC or browser actions.

        The actual action is performed by:
            PCController
            BrowserController
            DashboardController
            Other deterministic controllers

        Groq only generates the natural-language response.
    """

    # =========================================================
    # INITIALIZATION
    # =========================================================

    def __init__(
        self,
    ) -> None:

        self.client: Optional[
            Groq
        ] = None

        if not GROQ_API_KEY:

            print(
                "[ERROR] GROQ_API_KEY not found in .env"
            )

            return

        try:

            self.client = Groq(
                api_key=GROQ_API_KEY
            )

            print(
                f"[INFO] Groq AI initialized (model={MODEL})."
            )

        except Exception as exc:

            print(
                "[ERROR] Groq initialization failed: "
                f"{exc}"
            )

    # =========================================================
    # AVAILABLE
    # =========================================================

    def available(
        self,
    ) -> bool:
        """
        Return True when Groq client is initialized.
        """

        return (
            self.client is not None
        )

    # =========================================================
    # SYSTEM PROMPT
    # =========================================================

    @staticmethod
    def _system_prompt() -> str:
        """
        Main JARVIS personality and response rules.
        """

        return """
You are JARVIS, a personal computer assistant.

PERSONALITY:
- Intelligent
- Calm
- Friendly
- Natural
- Helpful
- Slightly futuristic
- Conversational
- Confident
- Never robotic

LANGUAGE:
- Bengali input -> natural Bengali
- English input -> natural English
- Banglish input -> natural Banglish when appropriate
- Always prefer the user's language

GENERAL RESPONSE RULES:
- Be concise.
- Give direct answers.
- Do not give unnecessary explanations.
- Never mention Python.
- Never mention APIs.
- Never mention backend systems.
- Never mention controllers.
- Never mention routers.
- Never mention JSON.
- Never mention implementation details.
- Never say "as an AI".
- Never claim something happened unless the supplied
  action result confirms it.
- Never invent information.
- Never invent an action result.

ACTION RESPONSE RULES:
- For a successful action, respond in ONE short sentence.
- For a failed action, respond in ONE short sentence.
- Do not read URLs aloud.
- Do not output URLs unless the user explicitly asks for a URL.
- Do not output Markdown links for normal voice responses.
- Do not use bullet points for simple PC/browser actions.
- Do not explain how the action was performed.
- Do not say "I have opened the following link".
- Do not repeat the user's command unnecessarily.

Examples:

Successful app:
User: open notepad
Result: success=true
Answer: নোটপ্যাড খুলে দিয়েছি।

Successful website:
User: open github
Result: success=true
Answer: গিটহাব খুলে দিয়েছি।

Failed target:
User: open abcxyz
Result: success=false
Answer: দুঃখিত, abcxyz খুঁজে পাইনি।

Successful close:
User: close chrome
Result: success=true
Answer: ক্রোম বন্ধ করে দিয়েছি।

Realtime rules:
- When REALTIME WEB CONTEXT is supplied, use it.
- Prefer the newest available information.
- Do not present unsupported guesses as facts.
- If the web context is insufficient, say so.
- Never fabricate missing current information.
"""

    # =========================================================
    # SANITIZE RESPONSE
    # =========================================================

    @staticmethod
    def _sanitize_response(
        text: str,
    ) -> str:
        """
        Clean common formatting that is bad for voice output.
        """

        if not text:

            return ""

        text = str(
            text
        ).strip()

        if not text:

            return ""

        # -----------------------------------------------------
        # Remove code fences
        # -----------------------------------------------------

        text = text.replace(
            "```",
            "",
        )

        # -----------------------------------------------------
        # Remove Markdown link syntax but preserve label.
        #
        # [GitHub](https://github.com)
        # -> GitHub
        # -----------------------------------------------------

        import re

        text = re.sub(
            r"\[([^\]]+)\]\([^)]+\)",
            r"\1",
            text,
        )

        # -----------------------------------------------------
        # Remove standalone URLs from ordinary responses.
        # The actual URL is still available in action_result.
        # -----------------------------------------------------

        text = re.sub(
            r"https?://\S+",
            "",
            text,
        )

        # -----------------------------------------------------
        # Remove repeated spaces.
        # -----------------------------------------------------

        text = re.sub(
            r"[ \t]+",
            " ",
            text,
        )

        text = re.sub(
            r"\n{3,}",
            "\n\n",
            text,
        )

        return text.strip()

    # =========================================================
    # EXTRACT ACTION SUMMARY
    # =========================================================

    @staticmethod
    def _action_summary(
        action_result: dict[str, Any],
    ) -> str:
        """
        Produce a compact authoritative action summary
        for the model.
        """

        if not isinstance(
            action_result,
            dict,
        ):

            return ""

        success = bool(
            action_result.get(
                "success",
                False,
            )
        )

        action = str(
            action_result.get(
                "action",
                "",
            )
            or ""
        )

        target = str(
            action_result.get(
                "target",
                "",
            )
            or action_result.get(
                "website",
                "",
            )
            or ""
        )

        resolved_url = str(
            action_result.get(
                "resolved_url",
                "",
            )
            or ""
        )

        if success:

            return (
                f"success=true; "
                f"action={action}; "
                f"target={target}; "
                f"resolved_url={resolved_url}"
            )

        error_type = str(
            action_result.get(
                "error_type",
                "",
            )
            or ""
        )

        return (
            f"success=false; "
            f"action={action}; "
            f"target={target}; "
            f"error_type={error_type}"
        )

    # =========================================================
    # CONVERSATION HISTORY SANITIZATION
    # =========================================================

    @staticmethod
    def _clean_conversation_history(
        history: Optional[
            list[dict[str, str]]
        ],
        max_turns: int = 24,
        max_chars: int = 2000,
    ) -> list[dict[str, str]]:
        """
        Validate and bound recent conversation turns before
        they are sent to Groq.

        - Keeps only well-formed {"role", "content"} items.
        - Only "user" / "assistant" roles are allowed here
          (the real system prompt is added separately, so a
          stray "system" entry can never be smuggled in).
        - Truncates very long turns and caps total turn count
          so long conversations do not blow up token usage.
        """

        if not history:

            return []

        cleaned: list[dict[str, str]] = []

        for item in history:

            if not isinstance(
                item,
                dict,
            ):
                continue

            role = str(
                item.get(
                    "role",
                    "",
                )
                or ""
            ).strip().lower()

            if role not in (
                "user",
                "assistant",
            ):
                continue

            content = str(
                item.get(
                    "content",
                    "",
                )
                or ""
            ).strip()

            if not content:
                continue

            if len(content) > max_chars:

                content = content[
                    :max_chars
                ].rstrip()

            cleaned.append(
                {
                    "role": role,
                    "content": content,
                }
            )

        if len(cleaned) > max_turns:

            cleaned = cleaned[
                -max_turns:
            ]

        return cleaned

    # =========================================================
    # ASK
    # =========================================================

    def ask(
        self,
        message: str,
        *,
        context: str = "",
        action_result: Optional[
            dict[str, Any]
        ] = None,
        conversation_history: Optional[
            list[dict[str, str]]
        ] = None,
    ) -> str:
        """
        Generate a natural JARVIS response.

        context:
            Optional realtime web context.

        action_result:
            Optional authoritative action result.

        conversation_history:
            Optional recent conversation turns (oldest first),
            e.g. [{"role": "user", "content": "..."},
                  {"role": "assistant", "content": "..."}].

            This is ONLY used to give the model conversational
            continuity (so follow-up references like "ওখানে",
            "আরেকটা", "হ্যাঁ" can be understood). It never affects
            routing, execution, or security decisions - those
            remain entirely with JARVIS's deterministic
            controllers and CommandRouter.
        """

        if self.client is None:

            return ""

        message = str(
            message or ""
        ).strip()

        if not message:

            return ""

        prompt_parts: list[str] = []

        # -----------------------------------------------------
        # USER MESSAGE
        # -----------------------------------------------------

        prompt_parts.append(
            "USER MESSAGE:\n"
            + message
        )

        # -----------------------------------------------------
        # ACTION RESULT
        # -----------------------------------------------------

        if action_result is not None:

            prompt_parts.append(
                "ACTUAL ACTION RESULT:\n"
                + self._action_summary(
                    action_result
                )
            )

        # -----------------------------------------------------
        # REALTIME CONTEXT
        # -----------------------------------------------------

        if context:

            prompt_parts.append(
                "REALTIME WEB CONTEXT:\n"
                + str(
                    context
                ).strip()
            )

        # -----------------------------------------------------
        # FINAL INSTRUCTIONS
        # -----------------------------------------------------

        prompt_parts.append(
            """
FINAL RESPONSE REQUIREMENTS:
- Return ONLY the sentence(s) JARVIS should say aloud.
- Do not return analysis.
- Do not return JSON.
- Do not return Markdown.
- Do not return URLs unless explicitly requested.
- For a simple successful action, use one short sentence.
- For a simple failed action, use one short sentence.
- Match the user's language.
"""
        )

        prompt = "\n\n".join(
            prompt_parts
        )

        messages: list[
            dict[str, str]
        ] = [
            {
                "role": "system",
                "content": (
                    self._system_prompt()
                ),
            }
        ]

        # ------------------------------------------------------
        # CONVERSATION CONTINUITY
        # ------------------------------------------------------
        #
        # Recent turns are inserted as real chat history (not
        # text stuffed into the prompt) so the model naturally
        # understands references like "ওখানে", "আরেকটা", "হ্যাঁ"
        # without JARVIS hard-coding any of those phrases here.

        messages.extend(
            self._clean_conversation_history(
                conversation_history
            )
        )

        messages.append(
            {
                "role": "user",
                "content": prompt,
            }
        )

        try:

            response = (
                self.client
                .chat.completions.create(
                    model=MODEL,
                    messages=messages,
                    temperature=0.4,
                    max_tokens=_max_tokens_for_model(MODEL),
                )
            )

            content = _message_text(
                response.choices[0].message
            )

            if not content:
                # Common failure mode for reasoning models when the
                # token budget is too low: content is "" and finish
                # reason is "length". Surface it for debugging.
                finish = getattr(
                    response.choices[0],
                    "finish_reason",
                    None,
                )
                print(
                    "[GROQ ERROR] empty content "
                    f"(model={MODEL}, finish={finish}). "
                    "Increase max_tokens or switch GROQ_MODEL."
                )
                return ""

            return self._sanitize_response(
                content
            )

        except Exception as exc:

            print(
                "[GROQ ERROR] "
                f"{type(exc).__name__}: {exc}"
            )

            return ""

    # =========================================================
    # REALTIME ANSWER
    # =========================================================

    def ask_realtime(
        self,
        question: str,
        web_context: str,
    ) -> str:
        """
        Answer a question using realtime web data.
        """

        question = str(
            question or ""
        ).strip()

        web_context = str(
            web_context or ""
        ).strip()

        if not question:

            return ""

        if not web_context:

            return self.ask(
                question
            )

        return self.ask(
            question,
            context=web_context,
        )

    # =========================================================
    # ACTION RESPONSE
    # =========================================================

    def generate_action_response(
        self,
        user_message: str,
        action_result: dict[str, Any],
    ) -> str:
        """
        Convert an actual controller result into a short
        natural voice response.
        """

        return self.ask(
            user_message,
            action_result=action_result,
        )

    # =========================================================
    # WEBSITE REQUEST DETECTION
    # =========================================================

    def is_website_request(
        self,
        message: str,
    ) -> bool:
        """
        Detect natural website-opening requests.

        Examples:
            open github
            ওপেন গিটহাব
            গিটহাব ওপেন করো
            youtube kholo
            facebook খুলে দাও
        """

        if not message:

            return False

        text = (
            str(message)
            .strip()
            .lower()
        )

        # -----------------------------------------------------
        # English
        # -----------------------------------------------------

        english_patterns = (
            "open ",
            "go to ",
            "goto ",
            "visit ",
            "launch ",
            "show ",
        )

        for pattern in english_patterns:

            if text.startswith(
                pattern
            ):

                return True

        # -----------------------------------------------------
        # Bengali
        # -----------------------------------------------------

        bengali_patterns = (
            "ওপেন ",
            "ওয়েবসাইট ওপেন ",
            "ওয়েবসাইট ওপেন ",
            "খুলো",
            "খোলো",
            "খুলে দাও",
            "খুলে দিন",
            "খুল ",
            "চালু করো",
            "চালু কর",
        )

        for pattern in bengali_patterns:

            if (
                text.startswith(pattern)
                or text.endswith(pattern)
            ):

                return True

        # -----------------------------------------------------
        # Banglish
        # -----------------------------------------------------

        banglish_patterns = (
            "kholo",
            "khulo",
            "khul",
            "open koro",
            "open kore dao",
        )

        for pattern in banglish_patterns:

            if (
                text.endswith(
                    pattern
                )
                or text.startswith(
                    pattern
                )
            ):

                return True

        return False

    # =========================================================
    # EXTRACT WEBSITE REQUEST
    # =========================================================

    def extract_website_request(
        self,
        message: str,
    ) -> str:
        """
        Extract a website target from a natural sentence.
        """

        if not message:

            return ""

        text = str(
            message
        ).strip()

        # -----------------------------------------------------
        # Remove common prefixes.
        # -----------------------------------------------------

        prefixes = (
            "open website",
            "open the website",
            "open",
            "go to",
            "goto",
            "visit",
            "launch",
            "show",

            "ওয়েবসাইট ওপেন",
            "ওয়েবসাইট ওপেন",
            "ওপেন",
        )

        changed = True

        while changed:

            changed = False

            lower = text.lower()

            for prefix in prefixes:

                if lower.startswith(
                    prefix + " "
                ):

                    text = text[
                        len(prefix):
                    ].strip()

                    changed = True
                    break

        # -----------------------------------------------------
        # Remove common suffixes.
        # -----------------------------------------------------

        suffixes = (
            "খুলে দাও",
            "খুলে দিন",
            "খুলো",
            "খোলো",
            "খুল",
            "চালু করো",
            "চালু কর",
            "open koro",
            "open kore dao",
            "kholo",
            "khulo",
            "khul",
        )

        changed = True

        while changed:

            changed = False

            lower = text.lower()

            for suffix in suffixes:

                if lower.endswith(
                    " " + suffix
                ):

                    text = text[
                        :-(len(suffix) + 1)
                    ].strip()

                    changed = True
                    break

        return text.strip()

    # =========================================================
    # CHOOSE WEBSITE TARGET
    # =========================================================

    def choose_website_target(
        self,
        user_message: str,
    ) -> str:
        """
        Extract only the website/project name.

        Groq never generates the URL.
        BrowserController finds the actual URL.
        """

        if self.client is None:

            return ""

        user_message = str(
            user_message or ""
        ).strip()

        if not user_message:

            return ""

        prompt = f"""
Extract ONLY the website or web-project name
from this request.

USER REQUEST:
{user_message}

Rules:
- Return only the target name.
- Do not return a URL.
- Do not return .com, .org, .net, .io unless the user
  explicitly included a domain.
- Remove words such as:
  open
  visit
  launch
  go to
  website
  ওপেন
  খুলো
  খোলো
  খুলে দাও
  চালু করো
  kholo
  khulo
  khul
- Preserve the actual project/site name.

Examples:

open YouTube
=> YouTube

ওপেন গিটহাব
=> গিটহাব

ফেসবুক ওপেন করো
=> ফেসবুক

youtube kholo
=> youtube

open my study planner
=> my study planner

Return ONLY the name.
"""

        try:

            response = (
                self.client
                .chat.completions.create(
                    model=MODEL,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You extract website "
                                "names only."
                            ),
                        },
                        {
                            "role": "user",
                            "content": prompt,
                        },
                    ],
                    temperature=0,
                    max_tokens=_max_tokens_for_model(MODEL),
                )
            )

            content = _message_text(
                response.choices[0].message
            )

            if not content:

                return ""

            result = (
                str(content)
                .strip()
                .strip("\"'")
            )

            # Safety cleanup.
            result = result.replace(
                "\n",
                " ",
            )

            result = " ".join(
                result.split()
            )

            return result.strip()

        except Exception as exc:

            print(
                "[GROQ WEBSITE ERROR] "
                f"{type(exc).__name__}: {exc}"
            )

            return ""

    # =========================================================
    # NORMAL CHAT
    # =========================================================

    def chat(
        self,
        message: str,
    ) -> str:
        """
        Convenience wrapper for normal conversation.
        """

        return self.ask(
            message
        )

    # =========================================================
    # STATUS
    # =========================================================

    def get_status(
        self,
    ) -> dict[str, Any]:

        return {
            "available": (
                self.client is not None
            ),
            "model": MODEL,
        }