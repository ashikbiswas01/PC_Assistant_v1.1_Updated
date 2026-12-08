"""
Central assistant identity for PC Assistant.

This is the ONE place that knows the assistant's name. Every other module
must import the name from here and never hardcode it:

    from core.identity import ASSISTANT_NAME, ASSISTANT_NAME_BN

Project identity (fixed):
    project_name = "PC Assistant"
    publisher    = "Ashik Biswas"
    version      = "1.1"

Assistant identity (user configurable, persisted in .env):
    ASSISTANT_NAME      e.g. "Maya"            (default: "PC Assistant")
    ASSISTANT_NAME_BN   optional Bangla spelling, e.g. "মায়া"
    ASSISTANT_WAKE_ALIASES  optional comma separated extra wake spellings

The wake word is derived from the configured name. Changing the name in
.env (or through the setup wizard) and restarting is all that is needed.

Also contains:
    * legacy configuration migration (old JARVIS_* env keys -> ASSISTANT_*)
    * name validation
    * simple Latin <-> Bangla transliteration for wake-word matching
    * fuzzy wake-phrase matching that only accepts short utterances
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

PROJECT_NAME = "PC Assistant"
PUBLISHER = "Ashik Biswas"
VERSION = "1.1"
VERSION_FULL = "1.1.0"
DEFAULT_ASSISTANT_NAME = PROJECT_NAME
DEFAULT_ASSISTANT_NAME_BN = "পিসি অ্যাসিস্ট্যান্ট"

MAX_NAME_LENGTH = 30
MIN_NAME_LENGTH = 2

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT_DIR / ".env"

# Legacy value written by older installers as the "default" name. It is only
# treated as "not configured" when the user never confirmed a name.
_LEGACY_DEFAULT = "".join(("JAR", "VIS"))
_LEGACY_ENV_PREFIX = _LEGACY_DEFAULT + "_"


# ============================================================
# .env LOADING + MIGRATION
# ============================================================

def _load_env_file(path: Path = ENV_FILE) -> None:
    try:
        from dotenv import load_dotenv

        if path.exists():
            load_dotenv(path)
        return
    except Exception:
        pass
    # Minimal fallback parser when python-dotenv is unavailable.
    try:
        if not path.exists():
            return
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, _, v = s.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except Exception:
        pass


def migrate_env_file(path: Path = ENV_FILE) -> bool:
    """
    Rewrite legacy ``<OLD>_*`` keys in .env to ``ASSISTANT_*``.

    * values (API keys etc.) are preserved byte-for-byte
    * a backup copy ``.env.bak_pre_v1.1`` is made first (once)
    * a legacy default name is replaced by the new default
    Returns True when the file was changed.
    """
    try:
        if not path.exists():
            return False
        original = path.read_text(encoding="utf-8", errors="replace")
        lines = original.splitlines()
        existing_keys = set()
        for line in lines:
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                existing_keys.add(s.split("=", 1)[0].strip())

        configured = any(
            l.strip().startswith("ASSISTANT_NAME_CONFIGURED=1") for l in lines
        )
        out: list[str] = []
        changed = False
        for line in lines:
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                key, _, value = s.partition("=")
                key = key.strip()
                if key.upper().startswith(_LEGACY_ENV_PREFIX):
                    new_key = "ASSISTANT_" + key[len(_LEGACY_ENV_PREFIX):]
                    changed = True
                    if new_key in existing_keys:
                        continue  # new key already present -> drop legacy line
                    out.append(f"{new_key}={value.strip()}")
                    continue
                if (
                    key == "ASSISTANT_NAME"
                    and value.strip().strip('"').strip("'").upper() == _LEGACY_DEFAULT
                    and not configured
                ):
                    out.append(f"ASSISTANT_NAME={DEFAULT_ASSISTANT_NAME}")
                    changed = True
                    continue
            out.append(line)
        if changed:
            backup = path.with_name(path.name + ".bak_pre_v1.1")
            if not backup.exists():
                shutil.copy2(path, backup)
            path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
        return changed
    except Exception:
        return False


def _migrate_environ() -> None:
    """Mirror legacy process env vars onto the new ASSISTANT_* names."""
    for key in list(os.environ.keys()):
        if key.upper().startswith(_LEGACY_ENV_PREFIX):
            new_key = "ASSISTANT_" + key[len(_LEGACY_ENV_PREFIX):]
            os.environ.setdefault(new_key, os.environ[key])


# ============================================================
# NAME VALIDATION
# ============================================================

_BENGALI = r"\u0980-\u09FF"
_NAME_RE = re.compile(rf"^[A-Za-z0-9{_BENGALI}][A-Za-z0-9{_BENGALI} \-'.]*$")


def validate_name(raw: Optional[str]) -> tuple[str, str]:
    """
    Return (clean_name, error). ``error`` is empty when the name is usable.
    Empty input is NOT an error: it selects the default name.
    """
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not text:
        return DEFAULT_ASSISTANT_NAME, ""
    if len(text) > MAX_NAME_LENGTH:
        return "", f"Name is too long (max {MAX_NAME_LENGTH} characters)."
    if len(text) < MIN_NAME_LENGTH:
        return "", f"Name is too short (min {MIN_NAME_LENGTH} characters)."
    if not _NAME_RE.match(text):
        return "", (
            "Unsupported characters. Use letters (English or Bangla), "
            "digits, spaces, hyphen, apostrophe or dot."
        )
    if not re.search(rf"[A-Za-z{_BENGALI}]", text):
        return "", "Name must contain at least one letter."
    if "=" in text or "#" in text:
        return "", "Name must not contain '=' or '#'."
    return text, ""


# ============================================================
# TRANSLITERATION (approximate, for wake-word matching only)
# ============================================================

_L2B_CONS = {
    "kh": "খ", "gh": "ঘ", "chh": "ছ", "ch": "চ", "jh": "ঝ", "th": "থ",
    "dh": "ধ", "ph": "ফ", "bh": "ভ", "sh": "শ", "ng": "ং",
    "k": "ক", "g": "গ", "c": "ক", "j": "জ", "t": "ট", "d": "ড", "n": "ন",
    "p": "প", "b": "ব", "m": "ম", "y": "য়", "r": "র", "l": "ল", "s": "স",
    "h": "হ", "f": "ফ", "v": "ভ", "w": "ও", "z": "জ", "q": "ক", "x": "ক্স",
}
_L2B_VOWEL_IND = {
    "aa": "আ", "a": "অ", "i": "ই", "ee": "ঈ", "u": "উ", "oo": "ঊ",
    "e": "এ", "oi": "ঐ", "o": "ও", "ou": "ঔ",
}
_L2B_VOWEL_MATRA = {
    "aa": "া", "a": "া", "i": "ি", "ee": "ী", "u": "ু", "oo": "ূ",
    "e": "ে", "oi": "ৈ", "o": "ো", "ou": "ৌ",
}
_B2L_CONS = {
    "ক": "k", "খ": "kh", "গ": "g", "ঘ": "gh", "ঙ": "ng", "চ": "ch", "ছ": "chh",
    "জ": "j", "ঝ": "jh", "ঞ": "n", "ট": "t", "ঠ": "th", "ড": "d", "ঢ": "dh",
    "ণ": "n", "ত": "t", "থ": "th", "দ": "d", "ধ": "dh", "ন": "n", "প": "p",
    "ফ": "f", "ব": "b", "ভ": "v", "ম": "m", "য": "j", "র": "r", "ল": "l",
    "শ": "sh", "ষ": "sh", "স": "s", "হ": "h", "ড়": "r", "ঢ়": "r", "য়": "y",
    "ৎ": "t", "ং": "ng", "ঃ": "h", "ঁ": "",
}
_B2L_VOWEL_IND = {
    "অ": "o", "আ": "a", "ই": "i", "ঈ": "i", "উ": "u", "ঊ": "u", "ঋ": "ri",
    "এ": "e", "ঐ": "oi", "ও": "o", "ঔ": "ou",
}
_B2L_MATRA = {
    "া": "a", "ি": "i", "ী": "i", "ু": "u", "ূ": "u", "ৃ": "ri", "ে": "e",
    "ৈ": "oi", "ো": "o", "ৌ": "ou",
}
_HASANTA = "্"


def has_bengali(text: str) -> bool:
    return bool(re.search(f"[{_BENGALI}]", str(text or "")))


def latin_to_bengali(text: str) -> str:
    """Approximate phonetic Latin -> Bangla spelling (best effort)."""
    out: list[str] = []
    for word in str(text or "").lower().split():
        i, prev_cons, res = 0, False, []
        while i < len(word):
            matched = False
            for size in (3, 2, 1):
                chunk = word[i:i + size]
                if len(chunk) < size:
                    continue
                if chunk in _L2B_CONS and chunk not in ("a", "e", "i", "o", "u"):
                    if prev_cons and chunk not in ("ng",):
                        res.append(_HASANTA)
                    cons = _L2B_CONS[chunk]
                    if chunk == "y" and not prev_cons and not res:
                        cons = "য"
                    res.append(cons)
                    prev_cons = True
                    i += size
                    matched = True
                    break
                if chunk in _L2B_VOWEL_IND:
                    res.append(
                        _L2B_VOWEL_MATRA[chunk] if prev_cons
                        else _L2B_VOWEL_IND[chunk]
                    )
                    prev_cons = False
                    i += size
                    matched = True
                    break
            if not matched:
                if word[i].isdigit() or has_bengali(word[i]):
                    res.append(word[i])
                prev_cons = False
                i += 1
        out.append("".join(res))
    return " ".join(out)


def bengali_to_latin(text: str) -> str:
    """Approximate Bangla -> Latin romanisation (best effort)."""
    s = str(text or "")
    out: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        two = s[i:i + 2]
        if two in _B2L_CONS:
            out.append(_B2L_CONS[two]); i += 2; continue
        if ch in _B2L_CONS:
            out.append(_B2L_CONS[ch])
            nxt = s[i + 1] if i + 1 < len(s) else ""
            if nxt == _HASANTA:
                i += 2
            else:
                i += 1
                if not nxt or nxt not in _B2L_MATRA:
                    if nxt and nxt != " ":
                        out.append("o")
            continue
        if ch in _B2L_VOWEL_IND:
            out.append(_B2L_VOWEL_IND[ch]); i += 1; continue
        if ch in _B2L_MATRA:
            out.append(_B2L_MATRA[ch]); i += 1; continue
        if ch == _HASANTA:
            i += 1; continue
        out.append(ch.lower())
        i += 1
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _skeleton(text: str) -> str:
    """Lossy latin key used for fuzzy comparison across scripts."""
    t = bengali_to_latin(text) if has_bengali(text) else str(text or "").lower()
    t = re.sub(r"[^a-z0-9 ]", "", t)
    t = t.replace("aa", "a").replace("ee", "i").replace("oo", "u")
    t = re.sub(r"(.)\1+", r"\1", t)
    t = re.sub(r"[aeiou]+", "a", t)
    t = t.replace("w", "v").replace("z", "j").replace("c", "k").replace("q", "k")
    return re.sub(r"\s+", " ", t).strip()


# ============================================================
# IDENTITY OBJECT
# ============================================================

@dataclass
class AssistantIdentity:
    project_name: str = PROJECT_NAME
    assistant_name: str = DEFAULT_ASSISTANT_NAME
    assistant_name_bn: str = DEFAULT_ASSISTANT_NAME_BN
    publisher: str = PUBLISHER
    version: str = VERSION
    wake_aliases: list[str] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        return self.assistant_name

    @property
    def wake_word(self) -> str:
        return self.assistant_name

    @property
    def name_lc(self) -> str:
        return self.assistant_name.lower()

    def banner(self) -> str:
        return f"{self.assistant_name} AI Assistant"

    def as_dict(self) -> dict:
        return {
            "project_name": self.project_name,
            "assistant_name": self.assistant_name,
            "assistant_name_bn": self.assistant_name_bn,
            "display_name": self.display_name,
            "wake_word": self.wake_word,
            "publisher": self.publisher,
            "version": self.version,
        }



# Common speech-to-text Bangla spellings for popular English names.
# STT engines often produce phonetic variants that differ from pure
# transliteration (e.g. "Friday" -> ফ্রাইডে not ফ্রিডায়).
_NAME_STT_VARIANTS: dict[str, tuple[str, ...]] = {
    "friday": ("ফ্রাইডে", "ফ্রাইডয়", "ফ্রিডে", "ফ্রিডায়", "ফ্রাইড্যা", "friday"),
    "maya": ("মায়া", "মায়া", "maya"),
    "nova": ("নোভা", "nova"),
    "alfred": ("আলফ্রেড", "alfred"),
    "nora": ("নোরা", "nora"),
    "aria": ("আরিয়া", "আরিয়া", "aria"),
    "luna": ("লুনা", "luna"),
    "alexa": ("অ্যালেক্সা", "alexa"),
}


def _extra_stt_variants(name: str) -> list[str]:
    key = str(name or "").strip().lower()
    out: list[str] = []
    if key in _NAME_STT_VARIANTS:
        out.extend(_NAME_STT_VARIANTS[key])
    # Always include pure transliteration both ways
    if name and not has_bengali(name):
        bn = latin_to_bengali(name)
        if bn:
            out.append(bn)
    if name and has_bengali(name):
        lat = bengali_to_latin(name)
        if lat:
            out.append(lat)
    return out


def _build_identity() -> AssistantIdentity:
    raw = os.getenv("ASSISTANT_NAME", "")
    name, error = validate_name(raw)
    if error:
        name = DEFAULT_ASSISTANT_NAME
    configured = os.getenv("ASSISTANT_NAME_CONFIGURED", "").strip() == "1"
    if name.upper() == _LEGACY_DEFAULT and not configured:
        name = DEFAULT_ASSISTANT_NAME

    name_bn = os.getenv("ASSISTANT_NAME_BN", "").strip()
    if not name_bn:
        if name == DEFAULT_ASSISTANT_NAME:
            name_bn = DEFAULT_ASSISTANT_NAME_BN
        elif has_bengali(name):
            name_bn = name
        else:
            name_bn = latin_to_bengali(name)

    aliases: list[str] = []
    for candidate in (name, name_bn):
        if candidate and candidate not in aliases:
            aliases.append(candidate)
    if has_bengali(name):
        rev = bengali_to_latin(name)
        if rev and rev not in aliases:
            aliases.append(rev)
    if name == DEFAULT_ASSISTANT_NAME:
        for extra in ("pc assistant", "p c assistant", "pc assistance"):
            if extra not in aliases:
                aliases.append(extra)
    for extra in _extra_stt_variants(name):
        if extra and extra not in aliases:
            aliases.append(extra)
    for extra in re.split(r"[,;|]", os.getenv("ASSISTANT_WAKE_ALIASES", "")):
        extra = extra.strip()
        if extra and extra not in aliases:
            aliases.append(extra)

    return AssistantIdentity(
        assistant_name=name,
        assistant_name_bn=name_bn,
        wake_aliases=aliases,
    )


_IDENTITY: Optional[AssistantIdentity] = None


def get_identity(reload: bool = False) -> AssistantIdentity:
    global _IDENTITY
    if _IDENTITY is None or reload:
        _IDENTITY = _build_identity()
    return _IDENTITY


def reload_identity() -> AssistantIdentity:
    """Re-read .env (after a name change) and rebuild the identity."""
    migrate_env_file()
    _load_env_file()
    _migrate_environ()
    global ASSISTANT_NAME, ASSISTANT_NAME_BN, ASSISTANT_NAME_LC
    ident = get_identity(reload=True)
    ASSISTANT_NAME = ident.assistant_name
    ASSISTANT_NAME_BN = ident.assistant_name_bn
    ASSISTANT_NAME_LC = ident.name_lc
    return ident


# ============================================================
# WAKE PHRASE MATCHING
# ============================================================

_WAKE_PREFIXES = (
    "hey", "hi", "hello", "ok", "okay", "yo", "hay",
    "হেই", "হে", "হ্যালো", "হেলো", "হাই", "ওকে", "ওহে",
)
_PUNCT_RE = re.compile(r"[\s,.!?;:।|\"'`“”‘’…\-_]+")


def _normalize_phrase(text: str) -> str:
    t = str(text or "").strip().lower().replace("\u200c", "").replace("\u200d", "")
    t = _PUNCT_RE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def _strip_prefix(tokens: list[str]) -> list[str]:
    while tokens and tokens[0] in _WAKE_PREFIXES:
        tokens = tokens[1:]
    return tokens


def match_wake_phrase(text: str, identity: Optional[AssistantIdentity] = None) -> bool:
    """
    True only when the WHOLE utterance is (optionally "hey/hello/ok" +) the
    assistant name or one of its aliases. Longer sentences never match, so
    ordinary conversation that merely mentions the name does not wake it.
    Fuzzy tolerance is limited to speech-recognition spelling variants.
    """
    ident = identity or get_identity()
    tokens = _strip_prefix(_normalize_phrase(text).split())
    if not tokens:
        return False
    heard = " ".join(tokens)
    heard_key = _skeleton(heard)
    for alias in ident.wake_aliases:
        a_norm = _normalize_phrase(alias)
        if not a_norm:
            continue
        if heard == a_norm or heard.replace(" ", "") == a_norm.replace(" ", ""):
            return True
        a_key = _skeleton(alias)
        if not a_key or not heard_key:
            continue
        if len(tokens) > len(a_norm.split()):
            continue
        if heard_key == a_key:
            return True
        threshold = 0.86 if len(a_key) <= 5 else 0.82
        if SequenceMatcher(None, heard_key, a_key).ratio() >= threshold:
            return True
    return False


def strip_wake_phrase(text: str, identity: Optional[AssistantIdentity] = None) -> str:
    """Remove a leading wake phrase from a longer utterance ("Maya open x")."""
    ident = identity or get_identity()
    original = str(text or "").strip()
    words = original.split()
    for alias in sorted(ident.wake_aliases, key=lambda a: -len(a.split())):
        n = len(alias.split())
        for pre in (0, 1):
            head = words[: pre + n]
            if len(head) < pre + n:
                continue
            if pre == 1 and _normalize_phrase(head[0]) not in _WAKE_PREFIXES:
                continue
            if match_wake_phrase(" ".join(head), ident):
                return " ".join(words[pre + n:]).strip()
    return original


def name_variants_for_commands(identity: Optional[AssistantIdentity] = None) -> set[str]:
    ident = identity or get_identity()
    out = {ident.assistant_name.lower(), ident.assistant_name_bn}
    out.update(a.lower() for a in ident.wake_aliases)
    return {x for x in out if x}


# ============================================================
# PERSISTENCE
# ============================================================

def save_assistant_name(
    raw_name: str,
    name_bn: str = "",
    env_path: Path = ENV_FILE,
) -> tuple[bool, str]:
    """Validate + persist the assistant name into .env. Returns (ok, message)."""
    name, error = validate_name(raw_name)
    if error:
        return False, error
    values = {
        "ASSISTANT_NAME": name,
        "ASSISTANT_NAME_CONFIGURED": "1",
    }
    if name_bn.strip():
        values["ASSISTANT_NAME_BN"] = name_bn.strip()
    try:
        text = env_path.read_text(encoding="utf-8", errors="replace") if env_path.exists() else ""
        lines = text.splitlines()
        done: set[str] = set()
        out: list[str] = []
        for line in lines:
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k = s.split("=", 1)[0].strip()
                if k in values:
                    out.append(f"{k}={values[k]}")
                    done.add(k)
                    continue
            out.append(line)
        for k, v in values.items():
            if k not in done:
                out.append(f"{k}={v}")
        env_path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
        for k, v in values.items():
            os.environ[k] = v
        reload_identity()
        return True, name
    except Exception as exc:
        return False, f"Could not save name: {exc}"


# ============================================================
# COMPATIBILITY HELPERS (used by config / voice / commands)
# ============================================================

def wake_word() -> str:
    return get_identity().wake_word.lower()


def display_name() -> str:
    return get_identity().display_name


def assistant_description() -> str:
    ident = get_identity()
    return f"{ident.project_name} — {ident.assistant_name} AI Assistant ({ident.publisher})"


def build_wake_word_set(extra_aliases: Optional[list] = None) -> set[str]:
    """Full set of acceptable wake phrases from the configured name."""
    ident = get_identity()
    words: set[str] = set()
    bases = list(ident.wake_aliases)
    if extra_aliases:
        bases.extend(str(a) for a in extra_aliases if a)
    prefixes = (
        "", "hey ", "hello ", "ok ", "hi ", "okay ",
        "হ্যালো ", "হেই ", "হাই ", "ওকে ",
    )
    for base in bases:
        b = str(base or "").strip()
        if not b:
            continue
        words.add(b)
        words.add(b.lower())
        for p in prefixes:
            words.add(f"{p}{b}".strip())
            words.add(f"{p}{b.lower()}".strip())
    return {w for w in words if w and w.strip()}


def stop_phrases() -> set[str]:
    name_l = get_identity().name_lc
    phrases = {"stop", "থামো", "বন্ধ করো", "stop speaking"}
    if name_l:
        phrases.add(f"{name_l} stop")
        phrases.add(f"stop {name_l}")
    return phrases


def lock_phrases() -> set[str]:
    name_l = get_identity().name_lc
    phrases = {"lock", "লক", "লক করো"}
    if name_l:
        phrases.add(f"{name_l} lock")
        phrases.add(f"lock {name_l}")
    return phrases


def _clean_assistant_name(raw: str) -> str:
    name, err = validate_name(raw)
    return name if not err else ""


# ============================================================
# MODULE-LEVEL CONSTANTS (import-time bootstrap)
# ============================================================

migrate_env_file()
_load_env_file()
_migrate_environ()

_ident = get_identity()
ASSISTANT_NAME: str = _ident.assistant_name
ASSISTANT_NAME_BN: str = _ident.assistant_name_bn
ASSISTANT_NAME_LC: str = _ident.name_lc
PROJECT_NAME_CONST: str = PROJECT_NAME
