#!/usr/bin/env python3
"""
Interactive first-run / setup config writer for PC Assistant.

Required:
  - ASSISTANT_NAME  (default: PC Assistant if user presses Enter)
  - GROQ_API_KEY

Optional (Enter to skip / keep existing):
  - GEMINI_API_KEY
  - TAVILY_API_KEY
  - TELEGRAM_BOT_TOKEN
  - TELEGRAM_CHAT_ID
  - UNLOCK_PIN / JARVIS_UNLOCK_PIN (legacy key still accepted)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"

# key, required?, label, help, url
FIELDS: list[tuple[str, bool, str, str, str]] = [
    (
        "ASSISTANT_NAME",
        True,
        "Assistant name",
        "Unlock / wake word / spoken identity (default: PC Assistant). Examples: Maya, Friday, Nova, Alfred",
        "",
    ),
    (
        "USER_NAME",
        False,
        "Your name (owner)",
        "How the assistant addresses you (default: Ashik). Example: Rahim, Sara",
        "",
    ),
    (
        "GROQ_API_KEY",
        True,
        "Groq API key",
        "Main AI brain — required to run",
        "https://console.groq.com/keys",
    ),
    (
        "GEMINI_API_KEY",
        False,
        "Gemini API key",
        "Optional — realtime voice / Gemini features",
        "https://aistudio.google.com/apikey",
    ),
    (
        "TAVILY_API_KEY",
        False,
        "Tavily API key",
        "Optional — live web search",
        "https://tavily.com",
    ),
    (
        "TELEGRAM_BOT_TOKEN",
        False,
        "Telegram bot token",
        "Optional — remote control via Telegram bot",
        "https://t.me/BotFather",
    ),
    (
        "TELEGRAM_CHAT_ID",
        False,
        "Telegram chat ID",
        "Optional — your Telegram user/chat id (with bot token)",
        "",
    ),
    (
        "JARVIS_UNLOCK_PIN",
        False,
        "Unlock PIN",
        "Optional — PIN for Telegram / remote PC unlock (stored as JARVIS_UNLOCK_PIN for compatibility)",
        "",
    ),
]

DEFAULT_ASSISTANT_NAME = "PC Assistant"


def _read_env(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, _, v = s.partition("=")
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def _mask(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return "(empty)"
    if len(v) <= 6:
        return "*" * len(v)
    return v[:3] + "…" + v[-3:]


def _write_env(path: Path, values: dict[str, str]) -> None:
    """Merge values into .env preserving other keys and comments when possible."""
    existing_text = ""
    if path.exists():
        existing_text = path.read_text(encoding="utf-8", errors="replace")

    lines = existing_text.splitlines() if existing_text else []
    keys_written: set[str] = set()
    out: list[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in values:
                out.append(f"{k}={values[k]}")
                keys_written.add(k)
                continue
        out.append(line)

    # Append any missing keys at end
    missing = [k for k in values if k not in keys_written]
    if missing:
        if out and out[-1].strip():
            out.append("")
        out.append("# --- setup_config ---")
        for k in missing:
            out.append(f"{k}={values[k]}")

    path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def _prompt(label: str, required: bool, current: str, help_text: str, url: str) -> str:
    print()
    print(f"  {label}" + ("  [REQUIRED]" if required else "  [optional — Enter to skip]"))
    if help_text:
        print(f"    {help_text}")
    if url:
        print(f"    Get it: {url}")
    if current:
        print(f"    Current: {_mask(current)}")
        hint = "Keep current / new value"
    else:
        hint = "Value"
    try:
        raw = input(f"  {hint}: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        if required and not current:
            print("[ERROR] Required field cancelled.")
            sys.exit(1)
        return current

    if not raw:
        return current
    return raw


def main() -> int:
    print()
    print("=" * 56)
    print("  PC Assistant v1.1 — Setup Configuration")
    print("  Publisher: Ashik Biswas")
    print("=" * 56)
    print()
    print("  Project  : PC Assistant")
    print("  Required : Assistant name (Enter = PC Assistant) + Groq API key")
    print("  Optional : Gemini, Tavily, Telegram, Unlock PIN")
    print("  (Press Enter on optional fields to skip / keep current)")
    print()

    current = _read_env(ENV_PATH)
    updated: dict[str, str] = dict(current)

    for key, required, label, help_text, url in FIELDS:
        cur = current.get(key, "")
        # Placeholder junk counts as empty
        if cur.lower() in {"your_key_here", "gsk_xxxx", "xxxx", "changeme"}:
            cur = ""

        while True:
            val = _prompt(label, required, cur, help_text, url)
            # ASSISTANT_NAME: empty → default PC Assistant
            if key == "ASSISTANT_NAME":
                if not val:
                    val = cur or DEFAULT_ASSISTANT_NAME
                val = re.sub(r"\s+", " ", val).strip()[:40]
                if not val:
                    print("  → Invalid name. Try again.")
                    continue
                updated[key] = val
                break
            if required and not val:
                print("  → This field is required. Please enter a value.")
                continue
            updated[key] = val
            break

    # Ensure telegram enabled flag if token present
    if updated.get("TELEGRAM_BOT_TOKEN"):
        updated.setdefault("TELEGRAM_ENABLED", "true")

    _write_env(ENV_PATH, updated)

    name = updated.get("ASSISTANT_NAME") or DEFAULT_ASSISTANT_NAME
    print()
    print("=" * 56)
    print(f"  Saved → {ENV_PATH.name}")
    print(f"  Assistant : {name}")
    print(f"  Unlock    : say \"{name}\"")
    print(f"  Groq      : {'set' if updated.get('GROQ_API_KEY') else 'MISSING'}")
    print(f"  Gemini    : {'set' if updated.get('GEMINI_API_KEY') else 'skipped'}")
    print(f"  Tavily    : {'set' if updated.get('TAVILY_API_KEY') else 'skipped'}")
    print(
        f"  Telegram  : {'set' if updated.get('TELEGRAM_BOT_TOKEN') else 'skipped'}"
    )
    print(
        f"  Unlock PIN: {'set' if updated.get('JARVIS_UNLOCK_PIN') else 'skipped'}"
    )
    print("=" * 56)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
