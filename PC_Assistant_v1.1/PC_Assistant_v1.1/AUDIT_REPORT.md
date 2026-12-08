# PC Assistant / JARVIS v1.1 — Complete Project Audit Report

**Audit date:** 2026-12-05  
**Project root:** `/home/workdir/artifacts/JARVIS_v1.1`  
**Publisher:** Ashik Biswas  
**Current version string:** 1.1.0 / v1.1  

---

## 1. Project Inventory

### Top-level files
| File | Purpose |
|------|---------|
| `main.py` | Entry point, welcome messages, orchestration (~1713 lines) |
| `config.py` | Central configuration, ASSISTANT_NAME, paths, AI, security (~891 lines) |
| `setup_config.py` | Interactive .env setup wizard |
| `setup.bat` / `run.bat` | Windows setup & launch |
| `telegram_bridge.py` | Telegram remote control |
| `pyproject.toml` | Package metadata (name=`jarvis1`) |
| `requirements.txt` | Dependencies |
| `README.md`, `ASHIK_INSTRUCTIONS.txt`, `JARVIS_chalano.txt` | Docs |
| `Ashiks_Project.exe` | Launcher binary |

### Packages / modules
- `core/` — `jarvis.py` (main class, ~6025 lines), state, logger, camera, news, weather, event_bus
- `ai/` — engine, groq, gemini, ollama, personality, context, response_guard, tavily
- `voice/` — voice_assistant, wake_word, TTS, STT, realtime, manager, verifier, interrupt
- `youtube/` — `youtube_controller.py` (~3727 lines), `native_control.py`
- `browser/` — browser_controller, website_finder
- `dashboard/` — dashboard_controller, `jarvis_neural_dashboard.html`
- `commands/` — router, intent, confirmation
- `memory/` — database, conversation, memory_manager, person_memory
- `pc/` + `pc_control/` — PC automation, windows, apps, vision
- `instagram/`, `phone/`, `security/`

**Total non-cache source files:** ~65  
**JARVIS string occurrences:** ~1000+ across ~60 files (main.py 157, core/jarvis.py 80, voice_assistant 75, telegram 76, youtube 48, dashboard 40, config 33, …)

No `.env`, `data/`, or SQLite DBs present in this workspace snapshot (fresh / not-yet-run install).

---

## 2. Identity & Naming Findings

### Existing partial dynamic support
- `config.py`: `ASSISTANT_NAME = _clean_assistant_name(os.getenv("ASSISTANT_NAME","")) or "JARVIS"`
- `WAKE_WORD = env or ASSISTANT_NAME.lower()`
- `setup_config.py` prompts for `ASSISTANT_NAME`
- `voice_assistant.py` **adds** configured name to a **hardcoded** `WAKE_WORDS` set that always includes `jarvis` / `জার্ভিস`

### Hardcoded JARVIS identity (must change)
| Location | Issue |
|----------|--------|
| `config.py` default | `"JARVIS"` |
| `config.py` system prompt | `You are JARVIS, a warm...` |
| `config.py` | `STOP_COMMAND = "jarvis stop"`, `LOCK_COMMAND = "jarvis lock"` |
| `ai/personality.py` | `COMPANION_NAME = "JARVIS"`, `COMPANION_NAME_BN = "জার্ভিস"` |
| `voice/voice_assistant.py` | Class-level `WAKE_WORDS` always contains jarvis/জার্ভিস |
| `voice/voice_manager.py` | Default `wake_word="jarvis"` |
| `dashboard/jarvis_neural_dashboard.html` | Title, brand, chat header, placeholders, localStorage keys |
| `dashboard/dashboard_controller.py` | Paths to `jarvis_neural_dashboard.html`, logs, messages |
| `main.py` | Welcome strings containing "JARVIS" |
| `core/jarvis.py` | Class `Jarvis`, many log/UI strings |
| `setup.bat` / `run.bat` | Window titles & banners |
| `pyproject.toml` | `name = "jarvis1"`, description |
| Env vars | `JARVIS_AI_PROVIDER`, `JARVIS_UNLOCK_PIN`, `JARVIS_CHROME_*`, `JARVIS_VISION_*` |

### Wake-word bug (Phase 6)
Configured custom name is **added** to the set; JARVIS/জার্ভিস remain valid forever. User cannot disable old wake words by choosing a new name.

---

## 3. YouTube Duplicate-Open Bug (Phase 4)

**Root cause (confirmed in code):**

1. `open()` → `_ensure_driver()` → `_launch_driver_locked()`
2. `_launch_managed_chrome_fast()` does `subprocess.Popen([chrome, …, YOUTUBE_HOME])` → **Chrome window + YouTube tab already open**
3. CDP port may be verified (`Verified JARVIS Chrome CDP endpoint`)
4. `_attach_driver()` fails → log `CDP attach failed on port 9223`
5. `_launch_driver_locked()` returns `False`
6. `open()` then calls `_open_via_system_browser()` / `native_open_home()` / `webbrowser.open` → **second YouTube**

**Contributing factors:**
- Selenium attach after external Popen is fragile (timing, Chrome version, options mismatch)
- Fallback always opens another browser instead of reporting error or reusing the already-started process
- Log messages still say "JARVIS Chrome"

**Required fix direction:**
- Prefer single ownership path: either pure Selenium launch **or** pure Popen+attach, not both with aggressive system-browser fallback
- If managed Chrome was started and CDP is up, never open system browser
- On attach failure after own launch: retry attach, or close only the owned process and surface a clear error
- Never kill user Chrome profiles

---

## 4. Dashboard Findings (Phase 7)

- Static HTML: hardcoded "JARVIS AI", title, boot lines, chat header, settings default
- `localStorage` keys: `jarvisHue`, `jarvisName`
- Controller looks for `jarvis_neural_dashboard.html` in several paths
- Dashboard has a name editor, but it is client-side only and does not drive core identity

---

## 5. File / Folder Rename Candidates (Phase 10)

| Current | Proposed (safe) | Notes |
|---------|-----------------|-------|
| `core/jarvis.py` | `core/assistant_core.py` | Class rename `Jarvis` → `AssistantCore` or keep class name with alias for compatibility |
| `dashboard/jarvis_neural_dashboard.html` | `dashboard/neural_dashboard.html` | Update all path lookups |
| Project folder `JARVIS_v1.1` | Keep or document as legacy path | Moving root may break user installs; prefer internal renames |
| Env `JARVIS_*` | Accept both `JARVIS_*` and neutral names during migration | Preserve API keys / pins |

**Compatibility rule:** Prefer aliases + dual-read of env keys over hard breaks.

---

## 6. Change Plan (by phase)

### Phase 2 — Centralized identity
- Add `core/identity.py` (or expand `config.py`) with:
  - `PROJECT_NAME = "PC Assistant"`
  - `PUBLISHER = "Ashik Biswas"`
  - `VERSION = "1.1"`
  - `assistant_name` (from env, default `"PC Assistant"`)
  - `wake_word`, `display_name`, helpers for Bengali variants
- All modules import from this single source
- `setup_config.py`: default prompt text → PC Assistant; validate length/empty

### Phase 3 — Remove JARVIS identity
- Default `ASSISTANT_NAME` → `"PC Assistant"`
- Personality `COMPANION_NAME` driven by config
- System prompts use `{assistant_name}`
- STOP/LOCK commands use dynamic name (or generic "stop"/"lock" + name variants)
- User-facing strings, banners, logs, Telegram messages
- Keep migration comments only where needed for env keys

### Phase 4 — YouTube single session
- Fix launch/attach sequence so a successful Popen + CDP never triggers system-browser open
- On attach failure after own launch: retry, then error (optionally terminate only owned process)
- Clear logging without dual open

### Phase 5 — YouTube voice commands
- Audit command router / intent for EN + BN phrases; extend normalization where missing
- Ensure like/subscribe gated on page state

### Phase 6 — Wake word
- Remove hardcoded `jarvis`/`জার্ভিস` from `WAKE_WORDS`
- Build wake set **only** from configured `ASSISTANT_NAME` + sensible variants (hey/hello/ok + Bengali forms when name is Bengali)
- Sync `voice_manager` default with config

### Phase 7 — Dashboard
- Parameterize title/brand from server (or inject config)
- Rename HTML file; update controller paths
- Default branding PC Assistant

### Phase 8 — Voice / personality / TTS
- Dynamic greetings
- Edge-TTS retry + pyttsx3 fallback (investigate connection failure)

### Phase 9 — Preserve features
- No removal of AI providers, memory, Telegram, PC control, security

### Phase 10 — Renames
- File renames + import updates; dual path support where needed

### Phase 11–12 — Tests, Windows startup
- Compile/import checks; document what cannot be tested in this Linux sandbox
- Fix bat/pyproject branding; keep relative paths

---

## 7. Risk Notes

- `core/jarvis.py` is 6k lines; class rename requires careful import sweep
- Selenium/Chrome behavior cannot be fully validated on this Linux agent host
- Existing user `.env` with `ASSISTANT_NAME=JARVIS` must continue to work; only the **default** changes to PC Assistant
- Database schemas (if any) should not be renamed unless migration is implemented

---

## 8. Status

**Audit complete.** Implementation proceeds from Phase 2 onward without further approval, per project instructions.
