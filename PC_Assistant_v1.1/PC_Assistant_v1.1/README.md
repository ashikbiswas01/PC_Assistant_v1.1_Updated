# PC Assistant v1.1

**Publisher:** Ashik Biswas  
**Type:** AI Assistant  
**Version:** 1.1.0 (v1.1)
**Default identity:** PC Assistant (custom name via setup)

---

## How to run (recommended)

1. Double-click **`Ashiks_Project.exe`**
2. If Windows shows a security warning → click **Run**
3. Confirm the Ashik's Project dialog → setup / start begins
4. **Setup asks for your Assistant name** (e.g. Maya, Friday, Nova, Alfred — default PC Assistant)
   - That name is the **unlock / wake word**
   - The AI speaks as that name everywhere
5. Enter API keys in `.env` when prompted

Next times the same EXE will start the assistant directly (when venv already exists).

To rename later: edit `ASSISTANT_NAME=...` in `.env` and restart.

### Alternative
- First time: `setup.bat`
- Later: `run.bat`

---

## About the Windows security warning

Windows shows **"Unknown Publisher"** for any file that is **not digitally signed** with a paid code-signing certificate.

| Field in warning | What you will see | Why |
|------------------|-------------------|-----|
| **Name** | `Ashiks_Project.exe` (or full path) | File name we set |
| **Publisher** | Unknown Publisher | Needs paid Authenticode certificate |
| **Type** | Application | Because it is a real `.exe`, not a `.bat` |

This is normal for personal / open-source tools. The software itself is Ashik Biswas's project.

To reduce the warning permanently on your PC:
1. Right-click `Ashiks_Project.exe` → **Properties**
2. Tick **Unblock** (if present) → Apply → OK  
   Or in PowerShell: `Unblock-File -Path ".\Ashiks_Project.exe"`

---

## API keys (`.env`)

```
GROQ_API_KEY=...
GEMINI_API_KEY=...
```

- Groq: https://console.groq.com/keys  
- Gemini: https://aistudio.google.com/apikey  

Windows 10/11 + internet required for first setup.

---

## v1.1 changes

- `Ashiks_Project.exe` fixed: now opens `setup.bat` / `run.bat` in a **real console** (before: blank cmd window, nothing happened)
- Exe now shows Company/Product info in **Properties → Details** (Ashik Biswas)
- Version bumped to **1.1.0**
- `setup.bat` / `run.bat` check that `main.py` is in the same folder (protects against nested folders)

## FRIDAY Live crash fix (0xC0000374 STATUS_HEAP_CORRUPTION)

**Root cause:** Concurrent PortAudio use — main READY loop kept opening `sr.Microphone()` while FRIDAY Live held a `RealtimeAudio` (PyAudio) stream; combined with `RealtimeAudio.stop()` closing streams without joining capture/playback threads and double `stop()` from LiveConversation.

**Fixes applied (minimal):**
1. `voice/realtime_audio.py` — thread-safe, idempotent `stop()`: signal → join threads → close streams → terminate once.
2. `voice/live_conversation.py` — single teardown owner (join loop first, then audio stop once).
3. `voice/voice_assistant.py` + `main.py` — do not open command-mode mic while Live is active.

**Tests:** `tests/test_audio_lifecycle.py` (7 unit tests, all mocked; no hardware required).

**Verify on Windows:** Start Live → speak → stop Live → process must stay alive; repeat 15–20×. Normal wake-word mode must still work when Live is off.

## Folder layout (single level only)

```
PC_Assistant_v1.1/  (folder may still be named JARVIS_v1.1 on existing installs)
  Ashiks_Project.exe
  main.py  config.py  setup.bat  run.bat ...
  core/  dashboard/  voice/
```

Do NOT put it inside another `jarvis-main/jarvis-main/` folder.
