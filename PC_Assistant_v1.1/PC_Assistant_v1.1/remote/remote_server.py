"""
PC Assistant — Phone Remote Control
====================================
QR pair → mobile web app:
  • Touchpad mouse / clicks / scroll / keyboard
  • Live screen preview
  • Phone MIC → PC voice commands (STT on PC, then process_voice_command)

Uses stdlib HTTP + optional qrcode/pillow. Windows input via ctypes SendInput.
"""

from __future__ import annotations

import base64
import io
import json
import os
import socket
import tempfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

# ---------------------------------------------------------------------------
# Windows input helpers (ctypes)
# ---------------------------------------------------------------------------

_INPUT_OK = False
try:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_WHEEL = 0x0800
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    MAPVK_VK_TO_VSC = 0

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", INPUT_UNION)]

    _EXTRA = ctypes.c_ulong(0)
    _INPUT_OK = True
except Exception:
    _INPUT_OK = False


def _send_input(*inputs: "INPUT") -> None:
    if not _INPUT_OK:
        return
    n = len(inputs)
    arr = (INPUT * n)(*inputs)
    user32.SendInput(n, ctypes.byref(arr), ctypes.sizeof(INPUT))


def mouse_move_rel(dx: int, dy: int) -> None:
    if not _INPUT_OK:
        return
    mi = MOUSEINPUT(dx, dy, 0, MOUSEEVENTF_MOVE, 0, ctypes.pointer(_EXTRA))
    _send_input(INPUT(INPUT_MOUSE, INPUT_UNION(mi=mi)))


def mouse_click(button: str = "left") -> None:
    if not _INPUT_OK:
        return
    if button == "right":
        down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    elif button == "middle":
        down, up = MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
    else:
        down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    for flag in (down, up):
        mi = MOUSEINPUT(0, 0, 0, flag, 0, ctypes.pointer(_EXTRA))
        _send_input(INPUT(INPUT_MOUSE, INPUT_UNION(mi=mi)))


def mouse_wheel(delta: int) -> None:
    if not _INPUT_OK:
        return
    mi = MOUSEINPUT(0, 0, int(delta) * 120, MOUSEEVENTF_WHEEL, 0, ctypes.pointer(_EXTRA))
    _send_input(INPUT(INPUT_MOUSE, INPUT_UNION(mi=mi)))


def key_tap(vk: int) -> None:
    if not _INPUT_OK:
        return
    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    for flags in (0, KEYEVENTF_KEYUP):
        ki = KEYBDINPUT(vk, scan, flags, 0, ctypes.pointer(_EXTRA))
        _send_input(INPUT(INPUT_KEYBOARD, INPUT_UNION(ki=ki)))


def key_unicode(ch: str) -> None:
    if not _INPUT_OK or not ch:
        return
    for c in ch:
        code = ord(c)
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            ki = KEYBDINPUT(0, code, flags, 0, ctypes.pointer(_EXTRA))
            _send_input(INPUT(INPUT_KEYBOARD, INPUT_UNION(ki=ki)))


VK = {
    "enter": 0x0D,
    "backspace": 0x08,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "delete": 0x2E,
    "ctrl": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "f5": 0x74,
}


def type_text(text: str) -> None:
    for ch in text:
        if ch == "\n":
            key_tap(VK["enter"])
        elif ch == "\t":
            key_tap(VK["tab"])
        else:
            key_unicode(ch)




def _system_stats() -> dict:
    out = {"cpu": 0, "ram": 0, "gpu": 0, "ok": True}
    try:
        import psutil
        out["cpu"] = int(psutil.cpu_percent(interval=0.15))
        out["ram"] = int(psutil.virtual_memory().percent)
    except Exception:
        out["ok"] = False
    # GPU optional (nvidia-smi)
    try:
        import subprocess
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode == 0 and r.stdout.strip():
            out["gpu"] = int(float(r.stdout.strip().splitlines()[0]))
    except Exception:
        pass
    return out


def _power_action(action: str) -> dict:
    """Windows power actions. Restart/shutdown use 30s delay so user can cancel."""
    action = (action or "").lower().strip()
    try:
        if action == "lock":
            if _INPUT_OK:
                ctypes.windll.user32.LockWorkStation()  # type: ignore[attr-defined]
            return {"ok": True, "action": "lock"}
        if action == "sleep":
            # Hibernate=False, Force=True, DisableWake=False
            try:
                ctypes.windll.PowrProf.SetSuspendState(0, 1, 0)  # type: ignore[attr-defined]
            except Exception:
                import subprocess
                subprocess.Popen(
                    ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            return {"ok": True, "action": "sleep"}
        if action in ("restart", "reboot"):
            import subprocess
            subprocess.Popen(
                ["shutdown", "/r", "/t", "30", "/c", "PC Assistant: restart in 30s"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"ok": True, "action": "restart", "delay": 30}
        if action in ("shutdown", "shut down", "poweroff"):
            import subprocess
            subprocess.Popen(
                ["shutdown", "/s", "/t", "30", "/c", "PC Assistant: shutdown in 30s"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"ok": True, "action": "shutdown", "delay": 30}
        if action == "abort":
            import subprocess
            subprocess.Popen(
                ["shutdown", "/a"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"ok": True, "action": "abort"}
        return {"ok": False, "error": "unknown action"}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def get_lan_ip() -> str:
    """Best-effort LAN IPv4 so phone on same Wi-Fi can reach this PC.
    Tries outbound UDP, then hostname, then interface scan. Skips 127.x.
    """
    candidates: list[str] = []

    def _ok(ip: str) -> bool:
        if not ip or ip.startswith("127.") or ip.startswith("169.254."):
            return False
        if ":" in ip:  # skip IPv6 here
            return False
        return True

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.4)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if _ok(ip):
            return ip
        candidates.append(ip)
    except Exception:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if _ok(ip):
                return ip
            candidates.append(ip)
    except Exception:
        pass

    try:
        import subprocess
        # Windows: ipconfig parse (best effort)
        r = subprocess.run(
            ["ipconfig"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        lines = (r.stdout or "").splitlines()
        for i, line in enumerate(lines):
            low = line.lower()
            if "ipv4" in low and ":" in line:
                ip = line.split(":")[-1].strip()
                if _ok(ip):
                    # prefer private ranges
                    if ip.startswith(("192.168.", "10.", "172.")):
                        return ip
                    candidates.append(ip)
    except Exception:
        pass

    for ip in candidates:
        if _ok(ip):
            return ip
    return "127.0.0.1"


# ---------------------------------------------------------------------------
# Speech-from-phone helpers
# ---------------------------------------------------------------------------

def _audio_bytes_to_text(data: bytes, content_type: str = "") -> tuple[Optional[str], str]:
    """
    Transcribe phone audio on the PC.
    Accepts WAV (best) or webm/ogg/mp4 if ffmpeg is available.
    Returns (text_or_None, status_message).
    """
    if not data or len(data) < 64:
        return None, "empty audio"

    ct = (content_type or "").lower()
    tmp_dir = Path(tempfile.mkdtemp(prefix="pca_voice_"))
    try:
        # Prefer WAV path for speech_recognition
        wav_path = tmp_dir / "in.wav"
        src_path = tmp_dir / "in.bin"

        is_wav = data[:4] == b"RIFF" or "wav" in ct
        if is_wav:
            wav_path.write_bytes(data)
        else:
            src_path.write_bytes(data)
            # Try ffmpeg convert → wav 16k mono
            import shutil
            import subprocess

            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                # Last resort: try open as wav anyway
                wav_path.write_bytes(data)
            else:
                ext = "webm"
                if "ogg" in ct:
                    ext = "ogg"
                elif "mp4" in ct or "m4a" in ct:
                    ext = "mp4"
                elif "mpeg" in ct or "mp3" in ct:
                    ext = "mp3"
                src_named = tmp_dir / f"in.{ext}"
                src_named.write_bytes(data)
                cmd = [
                    ffmpeg, "-y", "-i", str(src_named),
                    "-ac", "1", "-ar", "16000", "-f", "wav", str(wav_path),
                ]
                r = subprocess.run(cmd, capture_output=True, timeout=30)
                if r.returncode != 0 or not wav_path.exists():
                    return None, "audio convert failed (ffmpeg)"

        try:
            import speech_recognition as sr
        except ImportError:
            return None, "SpeechRecognition not installed on PC"

        recognizer = sr.Recognizer()
        with sr.AudioFile(str(wav_path)) as source:
            audio = recognizer.record(source)

        # Try Google free STT first (needs internet), then offline fallbacks
        text = None
        errors = []
        for lang in ("bn-BD", "en-US", "en-IN"):
            try:
                text = recognizer.recognize_google(audio, language=lang)
                if text and text.strip():
                    return text.strip(), f"ok ({lang})"
            except Exception as e:
                errors.append(f"{lang}:{type(e).__name__}")

        try:
            text = recognizer.recognize_google(audio)
            if text and text.strip():
                return text.strip(), "ok"
        except Exception as e:
            errors.append(f"default:{type(e).__name__}")

        return None, "no speech (" + ", ".join(errors[:3]) + ")"
    except Exception as e:
        return None, f"stt error: {type(e).__name__}"
    finally:
        try:
            import shutil
            shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Mobile HTML app (PWA-style)
# ---------------------------------------------------------------------------

REMOTE_HTML = r"""<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover"/>
<meta name="apple-mobile-web-app-capable" content="yes"/>
<meta name="mobile-web-app-capable" content="yes"/>
<meta name="theme-color" content="#0a0c12"/>
<link rel="manifest" href="/manifest.json"/>
<title>%%NAME%% Remote</title>
<style>
:root{
  --bg:#0a0c12; --glass:rgba(28,32,44,.55); --glass2:rgba(40,46,62,.72);
  --stroke:rgba(255,255,255,.10); --stroke2:rgba(255,255,255,.16);
  --text:#f2f4f8; --muted:#9aa3b5; --accent:#6ea8ff; --danger:#ff5c6c;
  --ok:#3dd68c; --warn:#f0b429; --shadow:0 10px 40px rgba(0,0,0,.45);
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;padding:0;height:100%;background:var(--bg);color:var(--text);
  font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
  overscroll-behavior:none}
body{
  min-height:100dvh;
  background:
    radial-gradient(900px 500px at 50% -10%, rgba(80,120,220,.18), transparent 55%),
    radial-gradient(700px 400px at 90% 80%, rgba(40,80,160,.12), transparent 50%),
    var(--bg);
  padding:14px 14px 88px;
}
.pill-top{
  display:inline-flex;align-items:center;gap:8px;
  margin:6px auto 14px;padding:6px 14px;border-radius:999px;
  background:rgba(0,0,0,.35);border:1px solid var(--stroke);
  font-size:.72rem;letter-spacing:.04em;color:var(--muted);
}
.pill-top .led{width:7px;height:7px;border-radius:50%;background:var(--ok);box-shadow:0 0 8px var(--ok)}
h1{font-size:1.35rem;font-weight:700;letter-spacing:.02em;margin:0 0 14px;text-align:center}
.stats{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px;margin-bottom:18px}
.stat{
  background:linear-gradient(160deg, rgba(255,255,255,.08), rgba(255,255,255,.02));
  border:1px solid var(--stroke);border-radius:16px;padding:14px 8px;text-align:center;
  backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);box-shadow:var(--shadow);
}
.stat .v{font-size:1.35rem;font-weight:700}
.stat .l{font-size:.7rem;color:var(--muted);margin-top:4px;letter-spacing:.06em}
.stat.hot{background:linear-gradient(160deg, rgba(180,140,60,.28), rgba(40,30,10,.35));border-color:rgba(240,180,60,.35)}
.section{margin:18px 0 8px;font-size:.78rem;color:var(--muted);letter-spacing:.04em}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.gbtn{
  background:linear-gradient(165deg, rgba(255,255,255,.09), rgba(255,255,255,.02));
  border:1px solid var(--stroke);border-radius:18px;padding:18px 10px;
  color:var(--text);font-weight:600;font-size:.9rem;
  backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);
  box-shadow:var(--shadow);display:flex;flex-direction:column;align-items:center;gap:8px;
  min-height:78px;cursor:pointer;user-select:none;
}
.gbtn:active{transform:scale(.97);background:rgba(255,255,255,.06)}
.gbtn svg,.gbtn .ico{width:22px;height:22px;opacity:.9}
.gbtn.danger{color:var(--danger)}
.gbtn.danger .ico{color:var(--danger)}
.hint{font-size:.68rem;color:var(--muted);line-height:1.45;margin:10px 2px 0}
.seg{
  display:flex;background:rgba(0,0,0,.28);border:1px solid var(--stroke);
  border-radius:14px;padding:4px;gap:4px;margin-bottom:12px;
  backdrop-filter:blur(12px);
}
.seg button{
  flex:1;border:0;background:transparent;color:var(--muted);
  padding:10px 6px;border-radius:10px;font-weight:600;font-size:.82rem;
}
.seg button.on{background:rgba(255,255,255,.12);color:var(--text);box-shadow:0 2px 10px rgba(0,0,0,.25)}
.pad{
  touch-action:none;user-select:none;height:36vh;min-height:210px;
  background:linear-gradient(160deg, rgba(255,255,255,.06), rgba(255,255,255,.015));
  border:1px solid var(--stroke);border-radius:22px;
  display:flex;align-items:center;justify-content:center;
  color:var(--muted);font-size:.85rem;margin-bottom:12px;
  box-shadow:inset 0 0 50px rgba(0,0,0,.25), var(--shadow);
  position:relative;overflow:hidden;
  backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);
}
.pad::after{
  content:"";position:absolute;inset:0;
  background:radial-gradient(circle at var(--x,50%) var(--y,50%), rgba(110,168,255,.18), transparent 42%);
  pointer-events:none;
}
.row{display:flex;gap:8px;margin-bottom:10px}
.row button,.keys button,.mini{
  flex:1;border:0;border-radius:14px;padding:14px 8px;font-weight:600;font-size:.88rem;
  color:var(--text);
  background:linear-gradient(165deg, rgba(255,255,255,.1), rgba(255,255,255,.03));
  border:1px solid var(--stroke);backdrop-filter:blur(12px);
}
.row button:active,.keys button:active{transform:scale(.97)}
.primary{background:linear-gradient(135deg,#3b82f6,#2563eb)!important;border:none!important}
.keys{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:12px}
.mic-wrap{text-align:center;padding:8px 0 4px}
.mic-btn{
  width:118px;height:118px;border-radius:50%;margin:8px auto 12px;border:0;
  display:flex;align-items:center;justify-content:center;font-size:2.3rem;
  background:linear-gradient(160deg, rgba(255,255,255,.1), rgba(255,255,255,.02));
  border:2px solid var(--stroke2);box-shadow:var(--shadow);color:var(--text);
}
.mic-btn.recording{
  border-color:var(--danger);
  background:linear-gradient(145deg,#7f1d1d,#450a0a);
  animation:pulse 1s infinite;
}
@keyframes pulse{
  0%,100%{box-shadow:0 0 0 0 rgba(255,92,108,.45)}
  50%{box-shadow:0 0 0 18px rgba(255,92,108,0)}
}
.mic-status{color:var(--muted);font-size:.82rem;min-height:1.3em}
.mic-result{
  margin-top:12px;text-align:left;padding:12px;border-radius:14px;
  background:rgba(0,0,0,.28);border:1px solid var(--stroke);
  font-size:.9rem;white-space:pre-wrap;min-height:48px
}
input[type=text]{
  width:100%;border-radius:14px;border:1px solid var(--stroke);
  background:rgba(0,0,0,.3);color:var(--text);padding:13px 14px;
  font-size:1rem;margin:8px 0
}
.screen-wrap{margin-top:8px;border-radius:14px;overflow:hidden;border:1px solid var(--stroke);background:#000;display:none}
.screen-wrap img{width:100%;display:block}
.bottom{
  position:fixed;left:12px;right:12px;bottom:12px;z-index:50;
  display:flex;gap:4px;padding:6px;border-radius:22px;
  background:rgba(16,18,26,.82);border:1px solid var(--stroke);
  backdrop-filter:blur(22px);-webkit-backdrop-filter:blur(22px);
  box-shadow:0 12px 40px rgba(0,0,0,.5);
}
.bottom button{
  flex:1;border:0;background:transparent;color:var(--muted);
  padding:10px 4px 8px;border-radius:16px;font-size:.68rem;font-weight:600;
  display:flex;flex-direction:column;align-items:center;gap:4px;
}
.bottom button .ico{font-size:1.15rem;line-height:1}
.bottom button.on{background:rgba(255,255,255,.1);color:var(--text)}
.panel{display:none}
.panel.active{display:block}
.toast{
  position:fixed;left:50%;top:18px;transform:translateX(-50%);
  background:rgba(20,24,36,.92);border:1px solid var(--stroke2);
  padding:10px 16px;border-radius:12px;font-size:.82rem;z-index:99;
  opacity:0;pointer-events:none;transition:opacity .25s;backdrop-filter:blur(12px);
  max-width:90vw;text-align:center
}
.toast.show{opacity:1}
</style>
</head>
<body>
  <div class="toast" id="toast"></div>
  <div style="text-align:center">
    <div class="pill-top"><span class="led" id="dot"></span><span id="st">Connecting…</span></div>
    <h1 id="titleName">%%NAME%%</h1>
  </div>

  <!-- PC TAB -->
  <div class="panel active" id="panel-pc">
    <div class="stats">
      <div class="stat" id="statCpu"><div class="v" id="cpuV">—</div><div class="l">CPU</div></div>
      <div class="stat" id="statGpu"><div class="v" id="gpuV">—</div><div class="l">GPU</div></div>
      <div class="stat" id="statRam"><div class="v" id="ramV">—</div><div class="l">RAM</div></div>
    </div>

    <div class="section">Power</div>
    <div class="grid2">
      <button class="gbtn" id="btnLock"><span class="ico">🔒</span>Lock</button>
      <button class="gbtn" id="btnSleep"><span class="ico">🌙</span>Sleep</button>
      <button class="gbtn danger" id="btnRestart"><span class="ico">↻</span>Restart</button>
      <button class="gbtn danger" id="btnShutdown"><span class="ico">⏻</span>Shut down</button>
    </div>
    <p class="hint">Restart / Shut down wait <b>30 seconds</b> on the PC so you can save work. Hold 0.8s to confirm. Use Abort if needed.</p>
    <div class="row" style="margin-top:10px">
      <button class="mini" id="btnAbort" style="color:var(--warn)">Abort power timer</button>
    </div>

    <div class="section">Trackpad speed</div>
    <div class="seg" id="segPad">
      <button data-v="1.0">Slow</button>
      <button data-v="1.6">Normal</button>
      <button data-v="2.2" class="on">Fast</button>
      <button data-v="3.2">Faster</button>
    </div>
    <div class="section">Scroll speed</div>
    <div class="seg" id="segScroll">
      <button data-v="1">Slow</button>
      <button data-v="2" class="on">Normal</button>
      <button data-v="4">Fast</button>
    </div>
    <p class="hint">How far the pointer moves for a finger move, and how many lines two fingers scroll.</p>
  </div>

  <!-- PAD TAB -->
  <div class="panel" id="panel-pad">
    <div class="pad" id="pad">Drag = move · Tap = click</div>
    <div class="row">
      <button class="primary" id="btnL">Left</button>
      <button id="btnR">Right</button>
      <button id="btnM">Middle</button>
    </div>
    <div class="row">
      <button id="btnUp">Scroll ↑</button>
      <button id="btnDn">Scroll ↓</button>
      <button id="btnShot">Screen</button>
    </div>
    <div class="screen-wrap" id="screenWrap"><img id="screen" alt="PC screen"/></div>
  </div>

  <!-- KEYS TAB -->
  <div class="panel" id="panel-keys">
    <div class="keys">
      <button data-k="up">↑</button>
      <button data-k="down">↓</button>
      <button data-k="left">←</button>
      <button data-k="right">→</button>
      <button data-k="enter">Enter</button>
      <button data-k="backspace">Bksp</button>
      <button data-k="tab">Tab</button>
      <button data-k="esc">Esc</button>
      <button data-k="space">Space</button>
      <button data-k="win">Win</button>
      <button data-k="f5">F5</button>
      <button data-k="delete">Del</button>
    </div>
    <input type="text" id="typeBox" placeholder="Type text → send to PC keyboard" autocomplete="off" autocorrect="off"/>
    <div class="row">
      <button class="primary" id="btnType">Send keys</button>
      <button id="btnTypeEnter">Send + Enter</button>
    </div>
    <p class="hint">Keyboard বাটন PC তে real key পাঠায়। নিচের বক্স দিয়ে লেখা type করা যায়।</p>
  </div>

  <!-- VOICE / MIC TAB -->
  <div class="panel" id="panel-mic">
    <div class="mic-wrap">
      <button class="mic-btn" id="btnMic" title="Tap to talk">🎤</button>
      <div class="mic-status" id="micStatus">Tap mic — phone mic → PC assistant</div>
      <div class="row">
        <button class="primary" id="btnPush">Hold to Talk</button>
        <button id="btnSendText">Send as text</button>
      </div>
      <input type="text" id="cmdBox" placeholder="Or type a command for the assistant" autocomplete="off"/>
      <div class="mic-result" id="micResult">Recognized command will show here…</div>
    </div>
    <p class="hint">Mic permission allow করো। Same Wi‑Fi লাগবে। PC তে internet থাকলে Google STT (বাংলা + English) ভালো কাজ করে।</p>
  </div>

  <!-- NOW / INFO -->
  <div class="panel" id="panel-now">
    <div class="stat" style="margin-bottom:12px;text-align:left;padding:16px">
      <div style="font-size:.75rem;color:var(--muted)">Paired PC</div>
      <div style="font-size:1.05rem;font-weight:700;margin-top:4px" id="infoName">%%NAME%%</div>
      <div style="font-size:.8rem;color:var(--muted);margin-top:8px" id="infoNet">—</div>
    </div>
    <p class="hint">এই পেজ বুকমার্ক করো। অন্য PC তে assistant চালালে নতুন QR / URL লাগবে (network IP বদলায়)।</p>
  </div>

  <nav class="bottom">
    <button data-tab="now"><span class="ico">♪</span>Now</button>
    <button data-tab="pad"><span class="ico">▢</span>Pad</button>
    <button data-tab="keys"><span class="ico">⌨️</span>Keys</button>
    <button data-tab="mic"><span class="ico">🎤</span>Mic</button>
    <button data-tab="pc" class="on"><span class="ico">🖥️</span>PC</button>
  </nav>

<script>
const TOKEN = "%%TOKEN%%";
const NAME = "%%NAME%%";
const api = (path, body) => fetch(path, {
  method: "POST",
  headers: {"Content-Type":"application/json", "X-Token": TOKEN},
  body: JSON.stringify(body || {})
}).then(r => r.json()).catch(() => ({ok:false, error:"network"}));

function toast(msg){
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast._tm);
  toast._tm = setTimeout(() => t.classList.remove("show"), 2200);
}

const st = document.getElementById("st");
const dot = document.getElementById("dot");
fetch("/api/ping", {headers:{"X-Token": TOKEN}})
  .then(r => r.json()).then(j => {
    if (j.ok) {
      st.textContent = "Connected · " + (j.name || NAME);
      document.getElementById("infoName").textContent = j.name || NAME;
      document.getElementById("infoNet").textContent = (j.ip || "") + (j.port ? (":" + j.port) : "");
      document.getElementById("titleName").textContent = j.name || NAME;
      dot.style.background = "#3dd68c";
    } else {
      st.textContent = "Auth failed — rescan QR";
      dot.style.background = "#ff5c6c";
    }
  }).catch(() => {
    st.textContent = "Offline — same Wi‑Fi?";
    dot.style.background = "#ff5c6c";
  });

/* Tabs */
document.querySelectorAll(".bottom button").forEach(b => {
  b.onclick = () => {
    document.querySelectorAll(".bottom button").forEach(x => x.classList.remove("on"));
    document.querySelectorAll(".panel").forEach(x => x.classList.remove("active"));
    b.classList.add("on");
    const p = document.getElementById("panel-" + b.dataset.tab);
    if (p) p.classList.add("active");
  };
});

/* Stats poll */
function refreshStats(){
  fetch("/api/stats", {headers:{"X-Token": TOKEN}})
    .then(r => r.json()).then(j => {
      if (!j) return;
      document.getElementById("cpuV").textContent = (j.cpu ?? "—") + "%";
      document.getElementById("gpuV").textContent = (j.gpu ?? 0) + "%";
      document.getElementById("ramV").textContent = (j.ram ?? "—") + "%";
      document.getElementById("statRam").classList.toggle("hot", (j.ram||0) >= 75);
      document.getElementById("statCpu").classList.toggle("hot", (j.cpu||0) >= 85);
    }).catch(()=>{});
}
refreshStats();
setInterval(refreshStats, 2500);

/* Power — hold 800ms for danger actions */
function holdAction(el, action, needHold){
  let tm = null, armed = false;
  const start = (e) => {
    e.preventDefault();
    if (!needHold){ doPower(action); return; }
    armed = false;
    el.style.outline = "2px solid rgba(255,92,108,.6)";
    tm = setTimeout(() => { armed = true; doPower(action); el.style.outline = ""; }, 800);
  };
  const end = (e) => {
    e.preventDefault();
    clearTimeout(tm);
    el.style.outline = "";
    if (needHold && !armed) toast("Hold 0.8s to confirm " + action);
  };
  el.addEventListener("touchstart", start, {passive:false});
  el.addEventListener("touchend", end, {passive:false});
  el.addEventListener("mousedown", start);
  el.addEventListener("mouseup", end);
  el.addEventListener("mouseleave", end);
}
async function doPower(action){
  const j = await api("/api/power", {action});
  if (j.ok) toast((j.action || action) + (j.delay ? (" in " + j.delay + "s") : " ✓"));
  else toast(j.error || "failed");
}
holdAction(document.getElementById("btnLock"), "lock", false);
holdAction(document.getElementById("btnSleep"), "sleep", false);
holdAction(document.getElementById("btnRestart"), "restart", true);
holdAction(document.getElementById("btnShutdown"), "shutdown", true);
document.getElementById("btnAbort").onclick = () => doPower("abort");

/* Sensitivity */
let sens = 2.2, scrollDelta = 2;
function wireSeg(id, apply){
  document.querySelectorAll("#"+id+" button").forEach(b => {
    b.onclick = () => {
      document.querySelectorAll("#"+id+" button").forEach(x => x.classList.remove("on"));
      b.classList.add("on");
      apply(parseFloat(b.dataset.v));
    };
  });
}
wireSeg("segPad", v => { sens = v; });
wireSeg("segScroll", v => { scrollDelta = v; });

/* ---- MIC ---- */
let mediaRecorder = null, chunks = [], recording = false, streamRef = null;
const micBtn = document.getElementById("btnMic");
const micStatus = document.getElementById("micStatus");
const micResult = document.getElementById("micResult");

async function ensureMic(){
  if (streamRef) return streamRef;
  streamRef = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation:true, noiseSuppression:true, channelCount:1 }
  });
  return streamRef;
}
function pickMime(){
  const types = ["audio/webm;codecs=opus","audio/webm","audio/ogg;codecs=opus","audio/mp4",""];
  for (const t of types){
    if (!t || (window.MediaRecorder && MediaRecorder.isTypeSupported(t))) return t;
  }
  return "";
}
async function startRec(){
  if (recording) return;
  try{
    const stream = await ensureMic();
    chunks = [];
    const mime = pickMime();
    mediaRecorder = mime ? new MediaRecorder(stream, {mimeType: mime}) : new MediaRecorder(stream);
    mediaRecorder.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
    mediaRecorder.onstop = uploadAudio;
    try { mediaRecorder.start(250); } catch(e){ mediaRecorder.start(); }
    recording = true;
    micBtn.classList.add("recording");
    micStatus.textContent = "Recording… release / tap again to send";
  }catch(err){
    micStatus.textContent = "Mic permission denied — Settings থেকে allow করো";
    micResult.textContent = String(err);
    toast("Mic blocked");
  }
}
function stopRec(){
  if (!recording || !mediaRecorder) return;
  try{ mediaRecorder.stop(); }catch(e){}
  recording = false;
  micBtn.classList.remove("recording");
  micStatus.textContent = "Sending to PC…";
}
async function uploadAudio(){
  try{
    const mime = (mediaRecorder && mediaRecorder.mimeType) || "audio/webm";
    const blob = new Blob(chunks, {type: mime});
    if (blob.size < 80){
      micStatus.textContent = "Too short — hold longer";
      return;
    }
    const fd = new FormData();
    fd.append("audio", blob, "voice.webm");
    const r = await fetch("/api/voice", { method:"POST", headers:{"X-Token": TOKEN}, body: fd });
    const j = await r.json();
    if (j.ok){
      micStatus.textContent = "Done";
      micResult.textContent = "Heard: " + (j.text || "(empty)") + (j.reply ? ("\\n\\nPC: " + j.reply) : "");
    } else {
      micStatus.textContent = "Failed";
      micResult.textContent = (j.error || "unknown") + (j.text ? ("\\nPartial: " + j.text) : "");
    }
  }catch(e){
    micStatus.textContent = "Upload error";
    micResult.textContent = String(e);
  }
}
micBtn.addEventListener("click", () => { recording ? stopRec() : startRec(); });
const pushBtn = document.getElementById("btnPush");
const holdStart = (e) => { e.preventDefault(); startRec(); };
const holdEnd = (e) => { e.preventDefault(); stopRec(); };
pushBtn.addEventListener("touchstart", holdStart, {passive:false});
pushBtn.addEventListener("touchend", holdEnd, {passive:false});
pushBtn.addEventListener("mousedown", holdStart);
pushBtn.addEventListener("mouseup", holdEnd);
pushBtn.addEventListener("mouseleave", () => { if (recording) stopRec(); });

document.getElementById("btnSendText").onclick = async () => {
  const t = document.getElementById("cmdBox").value.trim();
  if (!t) return;
  micStatus.textContent = "Sending text command…";
  const j = await api("/api/command", {text: t});
  if (j.ok){
    micResult.textContent = "Sent: " + t + (j.reply ? ("\\n\\nPC: " + j.reply) : "");
    document.getElementById("cmdBox").value = "";
  } else micResult.textContent = j.error || "failed";
  micStatus.textContent = j.ok ? "Done" : "Failed";
};

/* Touchpad */
const pad = document.getElementById("pad");
let lastX=null, lastY=null, moved=false;
pad.addEventListener("touchstart", e => {
  const t = e.touches[0]; lastX=t.clientX; lastY=t.clientY; moved=false;
  pad.style.setProperty("--x", ((t.clientX-pad.getBoundingClientRect().left)/pad.clientWidth*100)+"%");
  pad.style.setProperty("--y", ((t.clientY-pad.getBoundingClientRect().top)/pad.clientHeight*100)+"%");
  e.preventDefault();
}, {passive:false});
pad.addEventListener("touchmove", e => {
  const t = e.touches[0];
  if (lastX!=null){
    const dx = Math.round((t.clientX - lastX) * sens);
    const dy = Math.round((t.clientY - lastY) * sens);
    if (dx || dy){ api("/api/move", {dx, dy}); moved=true; }
  }
  lastX=t.clientX; lastY=t.clientY;
  pad.style.setProperty("--x", ((t.clientX-pad.getBoundingClientRect().left)/pad.clientWidth*100)+"%");
  pad.style.setProperty("--y", ((t.clientY-pad.getBoundingClientRect().top)/pad.clientHeight*100)+"%");
  e.preventDefault();
}, {passive:false});
pad.addEventListener("touchend", e => {
  if (!moved) api("/api/click", {button:"left"});
  lastX=lastY=null; e.preventDefault();
}, {passive:false});

document.getElementById("btnL").onclick = () => api("/api/click", {button:"left"});
document.getElementById("btnR").onclick = () => api("/api/click", {button:"right"});
document.getElementById("btnM").onclick = () => api("/api/click", {button:"middle"});
document.getElementById("btnUp").onclick = () => api("/api/wheel", {delta: scrollDelta});
document.getElementById("btnDn").onclick = () => api("/api/wheel", {delta: -scrollDelta});

/* Keys */
document.querySelectorAll(".keys button").forEach(b => {
  b.onclick = async () => {
    const j = await api("/api/key", {key: b.dataset.k});
    if (!j.ok) toast("Key failed");
  };
});
document.getElementById("btnType").onclick = async () => {
  const t = document.getElementById("typeBox").value;
  if (!t) return;
  const j = await api("/api/type", {text: t});
  if (j.ok){ toast("Typed"); document.getElementById("typeBox").value=""; }
  else toast(j.error || "type failed");
};
document.getElementById("btnTypeEnter").onclick = async () => {
  const t = document.getElementById("typeBox").value;
  await api("/api/type", {text: t});
  await api("/api/key", {key: "enter"});
  document.getElementById("typeBox").value = "";
  toast("Sent + Enter");
};

/* Screen */
let shotOn = false, shotTimer = null;
document.getElementById("btnShot").onclick = () => {
  shotOn = !shotOn;
  const wrap = document.getElementById("screenWrap");
  wrap.style.display = shotOn ? "block" : "none";
  if (shotOn) refreshShot(); else if (shotTimer) clearTimeout(shotTimer);
};
function refreshShot(){
  if (!shotOn) return;
  fetch("/api/screenshot?t=" + Date.now(), {headers:{"X-Token": TOKEN}})
    .then(r => r.blob())
    .then(b => {
      document.getElementById("screen").src = URL.createObjectURL(b);
      shotTimer = setTimeout(refreshShot, 1200);
    })
    .catch(() => { shotTimer = setTimeout(refreshShot, 2000); });
}
</script>
</body>
</html>
"""


MANIFEST_JSON = """{
  "name": "PC Assistant Remote",
  "short_name": "PC Remote",
  "start_url": "/",
  "display": "standalone",
  "background_color": "#0b1220",
  "theme_color": "#0b1220",
  "orientation": "portrait",
  "icons": []
}
"""


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

class RemoteControlServer:
    def __init__(self, port: int = 8766, assistant_name: str = "PC Assistant") -> None:
        self.port = port
        self.assistant_name = assistant_name or "PC Assistant"
        self.token = base64.urlsafe_b64encode(os.urandom(18)).decode("ascii").rstrip("=")
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self.lan_ip = get_lan_ip()
        # Optional: jarvis / voice_assistant hooks set from main.py
        self.voice_assistant: Any = None
        self.command_handler: Optional[Callable[[str], Any]] = None

    def bind_voice_assistant(self, va: Any) -> None:
        """Attach VoiceAssistant so phone audio becomes process_voice_command."""
        self.voice_assistant = va

        def _handle(text: str) -> Any:
            if va is None:
                return None
            try:
                result = va.process_voice_command(text)
                # Speak reply on PC if possible
                try:
                    reply = ""
                    if isinstance(result, dict):
                        reply = str(result.get("message") or result.get("response") or "")
                    if reply and hasattr(va, "voice") and va.voice is not None:
                        speak = getattr(va.voice, "speak", None) or getattr(va, "speak", None)
                        if callable(speak):
                            speak(reply)
                    elif reply and hasattr(va, "speak"):
                        va.speak(reply)
                except Exception:
                    pass
                return result
            except Exception:
                return None

        self.command_handler = _handle

    @property
    def url(self) -> str:
        # Refresh LAN IP so QR stays valid after Wi‑Fi change / other PC
        try:
            self.lan_ip = get_lan_ip()
        except Exception:
            pass
        return f"http://{self.lan_ip}:{self.port}/?t={self.token}"

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> str:
        if self._running:
            return self.url
        self.lan_ip = get_lan_ip()
        handler = self._make_handler()
        last_err: Optional[Exception] = None
        for p in range(self.port, self.port + 20):
            try:
                self._httpd = ThreadingHTTPServer(("0.0.0.0", p), handler)
                self.port = p
                break
            except OSError as e:
                last_err = e
                self._httpd = None
        if not self._httpd:
            raise RuntimeError(f"Could not bind remote port: {last_err}")

        self._running = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True, name="RemoteControl")
        self._thread.start()
        return self.url

    def stop(self) -> None:
        self._running = False
        if self._httpd:
            try:
                self._httpd.shutdown()
            except Exception:
                pass
            try:
                self._httpd.server_close()
            except Exception:
                pass
        self._httpd = None

    def make_qr_png_bytes(self) -> Optional[bytes]:
        try:
            import qrcode
            qr = qrcode.QRCode(box_size=8, border=2)
            qr.add_data(self.url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        except Exception:
            return None

    def make_qr_ascii(self) -> str:
        try:
            import qrcode
            qr = qrcode.QRCode(border=1)
            qr.add_data(self.url)
            qr.make(fit=True)
            buf = io.StringIO()
            qr.print_ascii(out=buf, invert=True)
            return buf.getvalue()
        except Exception:
            return f"Open on phone:\n{self.url}"

    def save_qr_file(self, path: Optional[Path] = None) -> Optional[Path]:
        data = self.make_qr_png_bytes()
        if not data:
            return None
        if path is None:
            path = Path(__file__).resolve().parent.parent / "data" / "remote_qr.png"
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def _check_token(self, handler: BaseHTTPRequestHandler) -> bool:
        tok = handler.headers.get("X-Token") or ""
        if not tok:
            qs = parse_qs(urlparse(handler.path).query)
            tok = (qs.get("t") or [""])[0]
        return tok == self.token

    def _run_command(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty command"}
        reply = ""
        if self.command_handler:
            try:
                result = self.command_handler(text)
                if isinstance(result, dict):
                    reply = str(
                        result.get("message")
                        or result.get("response")
                        or result.get("speech")
                        or ""
                    )
                elif result is not None:
                    reply = str(result)
            except Exception as e:
                return {"ok": False, "text": text, "error": f"handler: {type(e).__name__}"}
        return {"ok": True, "text": text, "reply": reply}

    def _make_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _json(self, code: int, obj: dict) -> None:
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)

            def _read_json(self) -> dict:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0:
                    return {}
                try:
                    return json.loads(self.rfile.read(n).decode("utf-8"))
                except Exception:
                    return {}

            def _read_multipart_audio(self) -> tuple[bytes, str]:
                """Parse simple multipart or raw body for audio."""
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0:
                    return b"", ""
                raw = self.rfile.read(n)
                ctype = self.headers.get("Content-Type") or ""
                if "multipart/form-data" in ctype:
                    # boundary parse
                    try:
                        boundary = None
                        for part in ctype.split(";"):
                            part = part.strip()
                            if part.startswith("boundary="):
                                boundary = part.split("=", 1)[1].strip().strip('"')
                        if not boundary:
                            return raw, ctype
                        b = boundary.encode("ascii", errors="ignore")
                        parts = raw.split(b"--" + b)
                        for p in parts:
                            if b"name=\"audio\"" in p or b"filename=" in p:
                                # header / body split
                                if b"\r\n\r\n" in p:
                                    head, body = p.split(b"\r\n\r\n", 1)
                                elif b"\n\n" in p:
                                    head, body = p.split(b"\n\n", 1)
                                else:
                                    continue
                                body = body.rstrip(b"\r\n-")
                                # content-type of part
                                pct = "audio/webm"
                                for line in head.split(b"\n"):
                                    if line.lower().startswith(b"content-type:"):
                                        pct = line.split(b":", 1)[1].strip().decode("ascii", "ignore")
                                return body, pct
                    except Exception:
                        return raw, ctype
                return raw, ctype

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Token")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path
                qs = parse_qs(parsed.query)

                if path in ("/", "/index.html", "/app"):
                    tok = (qs.get("t") or [""])[0]
                    html = REMOTE_HTML.replace("%%TOKEN%%", tok or server.token)
                    html = html.replace("%%NAME%%", server.assistant_name or "PC Assistant")
                    body = html.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if path == "/manifest.json":
                    body = MANIFEST_JSON.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/manifest+json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if path == "/qr.png":
                    data = server.make_qr_png_bytes()
                    if not data:
                        self.send_error(503, "QR not available")
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return

                if path == "/api/ping":
                    if not server._check_token(self):
                        self._json(401, {"ok": False, "error": "bad token"})
                        return
                    self._json(200, {"ok": True, "name": server.assistant_name, "ip": server.lan_ip, "port": server.port})
                    return

                if path == "/api/stats":
                    if not server._check_token(self):
                        self._json(401, {"ok": False, "error": "bad token"})
                        return
                    self._json(200, _system_stats())
                    return

                if path == "/api/info":
                    # public-ish pairing info (still needs token for control)
                    self._json(200, {
                        "ok": True,
                        "name": server.assistant_name,
                        "ip": server.lan_ip,
                        "port": server.port,
                        "url": server.url,
                    })
                    return

                if path == "/api/screenshot":
                    if not server._check_token(self):
                        self.send_error(401)
                        return
                    png = _capture_screen_png()
                    if not png:
                        self.send_error(501, "Screenshot unavailable")
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(png)))
                    self.end_headers()
                    self.wfile.write(png)
                    return

                self.send_error(404)

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path
                if not server._check_token(self):
                    self._json(401, {"ok": False, "error": "bad token"})
                    return

                if path == "/api/voice":
                    data, ctype = self._read_multipart_audio()
                    text, status = _audio_bytes_to_text(data, ctype)
                    if not text:
                        self._json(200, {"ok": False, "error": status, "text": ""})
                        return
                    result = server._run_command(text)
                    result["stt"] = status
                    self._json(200, result)
                    return

                data = self._read_json()

                if path == "/api/command":
                    self._json(200, server._run_command(str(data.get("text") or "")))
                    return
                if path == "/api/move":
                    mouse_move_rel(int(data.get("dx") or 0), int(data.get("dy") or 0))
                    self._json(200, {"ok": True})
                    return
                if path == "/api/click":
                    mouse_click(str(data.get("button") or "left"))
                    self._json(200, {"ok": True})
                    return
                if path == "/api/wheel":
                    mouse_wheel(int(data.get("delta") or 0))
                    self._json(200, {"ok": True})
                    return
                if path == "/api/key":
                    k = str(data.get("key") or "").lower()
                    if k in VK:
                        key_tap(VK[k])
                    self._json(200, {"ok": True})
                    return
                if path == "/api/type":
                    type_text(str(data.get("text") or ""))
                    self._json(200, {"ok": True})
                    return
                if path == "/api/power":
                    self._json(200, _power_action(str(data.get("action") or "")))
                    return
                if path == "/api/stats":
                    self._json(200, _system_stats())
                    return
                if path == "/api/sensitivity":
                    # client-only hint; acknowledge
                    self._json(200, {"ok": True, "trackpad": data.get("trackpad"), "scroll": data.get("scroll")})
                    return

                self._json(404, {"ok": False})

        return Handler


def _capture_screen_png() -> Optional[bytes]:
    try:
        import ctypes
        from ctypes import wintypes
        import struct
        import zlib

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        user32.SetProcessDPIAware()
        w = user32.GetSystemMetrics(0)
        h = user32.GetSystemMetrics(1)
        # Downscale for phone bandwidth
        scale = 1
        if w > 1280:
            scale = max(1, w // 960)
        rw, rh = w // scale, h // scale

        hdc = user32.GetDC(0)
        mhdc = gdi32.CreateCompatibleDC(hdc)
        bmp = gdi32.CreateCompatibleBitmap(hdc, rw, rh)
        gdi32.SelectObject(mhdc, bmp)
        # StretchBlt if scaled
        if scale > 1:
            gdi32.SetStretchBltMode(mhdc, 3)  # COLORONCOLOR
            gdi32.StretchBlt(mhdc, 0, 0, rw, rh, hdc, 0, 0, w, h, 0x00CC0020)
        else:
            gdi32.BitBlt(mhdc, 0, 0, rw, rh, hdc, 0, 0, 0x00CC0020)

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        bi = BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.biWidth = rw
        bi.biHeight = -rh
        bi.biPlanes = 1
        bi.biBitCount = 24
        bi.biCompression = 0
        row = ((rw * 3 + 3) & ~3)
        size = row * rh
        buf = (ctypes.c_char * size)()
        gdi32.GetDIBits(mhdc, bmp, 0, rh, buf, ctypes.byref(bi), 0)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mhdc)
        user32.ReleaseDC(0, hdc)

        def chunk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        raw_rows = []
        for y in range(rh):
            row_bytes = bytearray(buf[y * row : y * row + rw * 3])
            for x in range(rw):
                i = x * 3
                row_bytes[i], row_bytes[i + 2] = row_bytes[i + 2], row_bytes[i]
            raw_rows.append(b"\x00" + bytes(row_bytes))
        raw = b"".join(raw_rows)
        png = b"\x89PNG\r\n\x1a\n"
        png += chunk(b"IHDR", struct.pack(">IIBBBBB", rw, rh, 8, 2, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(raw, 1))
        png += chunk(b"IEND", b"")
        return png
    except Exception:
        return None


_singleton: Optional[RemoteControlServer] = None
_lock = threading.Lock()


def get_remote_server(assistant_name: str = "PC Assistant", port: int = 8766) -> RemoteControlServer:
    global _singleton
    with _lock:
        if _singleton is None:
            _singleton = RemoteControlServer(port=port, assistant_name=assistant_name)
        else:
            _singleton.assistant_name = assistant_name
        return _singleton
