# PC Assistant Refactor — Status Report

**Date:** 2026-12-05  
**Target identity:** Project = **PC Assistant** · Publisher = **Ashik Biswas** · Version = **1.1**  
**User-chosen name:** dynamic via `ASSISTANT_NAME` in `.env` (default **PC Assistant**)

---

## Completed

### Phase 1 — Audit
- Full inventory of ~65 source files
- JARVIS occurrence map (~1000+ hits)
- YouTube dual-open root cause documented
- Wake-word dual-accept bug documented
- Written to `AUDIT_REPORT.md`

### Phase 2 — Centralized identity
- **New module:** `core/identity.py`
  - `PROJECT_NAME`, `PUBLISHER`, `VERSION`, `DEFAULT_ASSISTANT_NAME`
  - `ASSISTANT_NAME`, `wake_word()`, `build_wake_word_set()`, `stop_phrases()`, `lock_phrases()`
- `config.py` imports and re-exports identity; default name is **PC Assistant**
- `STOP_COMMAND` / `LOCK_COMMAND` derived from configured name

### Phase 3 — JARVIS identity removal (partial, high-impact)
- Defaults no longer `JARVIS`
- `ai/personality.py` — `COMPANION_NAME` from config
- `setup_config.py` — branding + Enter → PC Assistant
- `setup.bat` / `run.bat` / `README.md` / `pyproject.toml` rebranded
- User-facing welcome / voice prompts cleaned in `main.py` and `voice_assistant.py`
- **Still remaining:** many comments, log labels, and the class name `Jarvis` in `core/jarvis.py` / attribute `self.jarvis` across modules (compatibility-preserving)

### Phase 4 — YouTube duplicate window fix
- `youtube/youtube_controller.py` `open()`:
  - If managed Chrome CDP is already up, **never** falls back to system browser
  - On attach failure: try native focus of existing YouTube window; otherwise clear error
  - System-browser open only when no owned CDP session exists

### Phase 6 — Wake word fix
- Removed hardcoded `jarvis` / `জার্ভিস` from `voice_assistant.WAKE_WORDS`
- Wake set built **only** from `core.identity.build_wake_word_set()`
- `voice_manager` default wake word from identity

### Phase 7 — Dashboard (partial)
- Defaults and titles → PC Assistant
- New file `dashboard/neural_dashboard.html` (legacy `jarvis_neural_dashboard.html` kept)
- Controller prefers neutral filename with legacy fallback
- localStorage keys prefer `pcAssistant*` with legacy fallback

### Phase 12 — Packaging
- `pyproject.toml`: name `pc-assistant`, requires-python `>=3.12`

---

## Verified in this environment

| Check | Result |
|-------|--------|
| `core.identity` default name | PC Assistant |
| `config.ASSISTANT_NAME` | PC Assistant |
| `config.WAKE_WORD` | pc assistant |
| `ai.personality.COMPANION_NAME` | PC Assistant |
| Syntax: config, identity, personality, voice_assistant, youtube_controller, setup_config, main | OK |
| Chrome/Selenium live YouTube test | **NOT TESTED** (Linux agent host, no interactive Windows Chrome) |
| Microphone / Edge-TTS live | **NOT TESTED** |
| Full unit test suite | **NOT PRESENT** as a formal suite in repo |

---

## Remaining / recommended follow-up

1. **Class rename (optional, high risk):** `class Jarvis` → `AssistantCore` with temporary alias `Jarvis = AssistantCore` and gradual import migration.
2. **Sweep remaining user-facing "JARVIS" strings** in `telegram_bridge.py`, `core/jarvis.py`, `commands/*`, logs.
3. **Env migration:** accept `UNLOCK_PIN` as alias for `JARVIS_UNLOCK_PIN`; same for `JARVIS_AI_PROVIDER` / `JARVIS_CHROME_*`.
4. **Phase 5:** Expand Bengali YouTube command normalization in intent/router if gaps remain after runtime testing on Windows.
5. **Phase 8:** Edge-TTS retry + pyttsx3 fallback — inspect `voice/text_to_speech.py` connection paths on Windows.
6. **Dashboard live name injection:** serve configured name from backend into HTML instead of client-only localStorage.
7. **Tests:** add unit tests for identity, wake-word set exclusion of jarvis, and YouTube open() no-double-browser branches (mock CDP).

---

## How to run on Windows 11

1. Place folder anywhere (paths are relative to project root).
2. First time: double-click `setup.bat` or `Ashiks_Project.exe`.
3. Setup asks for **Assistant name** — press Enter for **PC Assistant**, or type e.g. `Maya`.
4. Enter Groq API key (required).
5. Later starts: `run.bat` or the EXE.
6. To rename later: edit `ASSISTANT_NAME=...` in `.env` and restart.

Wake word becomes the name you chose. Old "Jarvis" / "জার্ভিস" only work if that is the configured name.
