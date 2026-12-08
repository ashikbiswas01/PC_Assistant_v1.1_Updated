"""
Live Conversation — phone-call style continuous voice chat.

States: idle | listening | thinking | speaking | muted

Pipeline:
  Mic → VAD → end-of-utterance → STT → Groq stream → sentence TTS → Speaker
  Barge-in: user speech while speaking → stop TTS + cancel AI → listen

Uses ASSISTANT_NAME from core.identity (never hardcodes a fixed assistant brand).
"""

from __future__ import annotations

import re
import threading
import time
from enum import Enum
from typing import Any, Callable, Optional

from core.logger import get_logger

logger = get_logger("LiveConversation")


class LiveState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    MUTED = "muted"


_SENTENCE_END = re.compile(r"([.!?…।]+)(\s+|$)")


def _assistant_label() -> str:
    try:
        from core.identity import ASSISTANT_NAME

        return str(ASSISTANT_NAME or "Assistant").strip() or "Assistant"
    except Exception:
        return "Assistant"


def _live_system_prompt() -> str:
    name = _assistant_label()
    try:
        from config import USER_NAME

        user = str(USER_NAME or "friend").strip() or "friend"
    except Exception:
        user = "friend"
    return (
        f"You are {name}, talking to {user} on a live voice phone call. "
        "Reply in the same language the user just used (Bengali, English, or Banglish). "
        "Keep answers SHORT: 1–3 natural spoken sentences. No lists, no markdown, "
        "no stage directions. Do not greet every turn. Do not say you are an AI "
        "unless asked. Warm, close-friend tone; in Bangla always use তুমি (never আপনি/তুই/বস)."
    )


class LiveConversation:
    """
    Continuous live voice session. Independent from wake-word command mode.
    """

    def __init__(
        self,
        voice_engine: Any = None,
        groq: Any = None,
        on_state: Optional[Callable[[str], None]] = None,
        on_transcript: Optional[Callable[[str], None]] = None,
        on_reply: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.voice = voice_engine
        self.groq = groq
        self.on_state = on_state
        self.on_transcript = on_transcript
        self.on_reply = on_reply

        self._state = LiveState.IDLE
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._muted = False
        self._cancel_ai = threading.Event()
        self._pending_tts: list[str] = []
        self._history: list[dict[str, str]] = []
        self._max_history = 12

        # Audio / VAD
        self._audio = None
        self._vad = None
        self._stt = None
        self._sample_rate = 16_000
        self._chunk = 320  # 20ms @ 16k

        self._barge_hits = 0
        # Need ~500ms of sustained loud speech to barge-in (was 160ms —
        # speaker echo was cutting every reply mid-sentence).
        try:
            from config import LIVE_BARGE_IN_FRAMES
            self._barge_need = max(12, int(LIVE_BARGE_IN_FRAMES))
        except Exception:
            self._barge_need = 25
        self._barge_grace_sec = 0.45  # ignore mic right after TTS starts
        self._speak_started_at = 0.0
        # Faster end-of-utterance → lower latency to first spoken reply
        self._silence_to_end = 0.48
        self._min_utterance = 0.28
        self._max_utterance = 12.0

    # ----------------------------------------------------------
    # State
    # ----------------------------------------------------------

    @property
    def state(self) -> str:
        return self._state.value

    @property
    def active(self) -> bool:
        return self._state != LiveState.IDLE and not self._stop.is_set()

    def _set_state(self, state: LiveState) -> None:
        with self._lock:
            self._state = state
        label = _assistant_label()
        logger.info("[%s Live] state → %s", label, state.value)
        if self.on_state:
            try:
                self.on_state(state.value)
            except Exception:
                pass

    def status(self) -> dict:
        return {
            "active": self.active,
            "state": self.state,
            "muted": self._muted,
            "assistant": _assistant_label(),
        }

    # ----------------------------------------------------------
    # Lifecycle
    # ----------------------------------------------------------

    def start(self) -> bool:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return True
            self._stop.clear()
            self._cancel_ai.clear()
            self._muted = False

        if not self._ensure_backends():
            return False

        self._thread = threading.Thread(
            target=self._run_loop,
            name="LiveConversation",
            daemon=True,
        )
        self._thread.start()
        self._set_state(LiveState.LISTENING)
        try:
            if self.voice is not None:
                name = _assistant_label()
                self.voice.speak(
                    f"{name} live conversation শুরু। বলো, শুনছি।",
                    wait=True,
                )
        except Exception:
            pass
        return True

    def stop(self) -> None:
        """
        Single teardown owner.
        Signal loop → join thread → stop audio once (idempotent).
        """
        self._stop.set()
        self._cancel_ai.set()
        try:
            if self.voice is not None:
                self.voice.stop_speaking()
        except Exception:
            pass
        # Join the live loop first so it cannot call get_input after we tear down audio
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._thread = None
        # Only one place owns final audio cleanup
        try:
            if self._audio is not None:
                self._audio.stop()
        except Exception:
            pass
        self._set_state(LiveState.IDLE)
        logger.info("[%s Live] stopped.", _assistant_label())

    def toggle_mute(self) -> bool:
        self._muted = not self._muted
        if self._muted:
            self._set_state(LiveState.MUTED)
        else:
            self._set_state(LiveState.LISTENING)
        return self._muted

    def interrupt(self) -> None:
        """User barge-in or explicit interrupt."""
        self._cancel_ai.set()
        try:
            if self.voice is not None:
                self.voice.stop_speaking()
        except Exception:
            pass
        with self._lock:
            self._pending_tts.clear()
        if self.active and not self._muted:
            self._set_state(LiveState.LISTENING)

    # ----------------------------------------------------------
    # Backends
    # ----------------------------------------------------------

    def _ensure_backends(self) -> bool:
        try:
            from voice.vad import EnergyVAD
            from voice.realtime_audio import RealtimeAudio
            from voice.streaming_stt import StreamingSTT
        except Exception as exc:
            logger.error("Live backends import failed: %s", exc)
            return False

        if self._vad is None:
            try:
                from config import LIVE_VAD_ENERGY_THRESHOLD
                vad_thr = float(LIVE_VAD_ENERGY_THRESHOLD)
            except Exception:
                vad_thr = 900.0
            self._vad = EnergyVAD(
                sample_rate=self._sample_rate,
                energy_threshold=vad_thr,
            )
        if self._audio is None:
            self._audio = RealtimeAudio(
                input_sample_rate=self._sample_rate,
                output_sample_rate=self._sample_rate,
                channels=1,
                chunk_size=self._chunk,
            )
        if not self._audio.running:
            if not self._audio.start():
                logger.error("RealtimeAudio failed to start.")
                return False

        if self._stt is None:
            self._stt = StreamingSTT(
                sample_rate=self._sample_rate,
                silence_timeout=self._silence_to_end,
                max_segment_seconds=self._max_utterance,
            )
            self._stt.set_transcriber(self._transcribe_wav)

        if self.groq is None:
            try:
                from ai.groq_realtime import GroqRealtime

                self.groq = GroqRealtime(system_prompt=_live_system_prompt())
            except Exception as exc:
                logger.error("GroqRealtime init failed: %s", exc)
                return False

        if self.voice is None:
            try:
                from voice.voice_engine import VoiceEngine

                self.voice = VoiceEngine()
            except Exception as exc:
                logger.error("VoiceEngine init failed: %s", exc)
                return False

        return True

    def _transcribe_wav(self, wav_bytes: bytes) -> Optional[str]:
        """Use speech_recognition on a WAV buffer."""
        try:
            import speech_recognition as sr
            import io

            recognizer = sr.Recognizer()
            with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
                audio = recognizer.record(source)
            # Prefer Bengali then English
            for lang in ("bn-BD", "en-US"):
                try:
                    text = recognizer.recognize_google(audio, language=lang)
                    if text and str(text).strip():
                        return str(text).strip()
                except Exception:
                    continue
        except Exception as exc:
            logger.warning("STT failed: %s", exc)
        return None

    # ----------------------------------------------------------
    # Main loop
    # ----------------------------------------------------------

    def _run_loop(self) -> None:
        assert self._audio is not None and self._vad is not None and self._stt is not None
        speech_started = None
        last_voice = None

        while not self._stop.is_set():
            if self._muted:
                time.sleep(0.05)
                continue

            pcm = self._audio.get_input(timeout=0.05)
            if not pcm:
                # end utterance on prolonged silence handled inside STT via process
                continue

            is_speech = self._vad.is_speech(pcm)
            now = time.time()

            # Barge-in while assistant is speaking — ignore speaker echo:
            # grace period after TTS start + require longer sustained speech.
            if self._state == LiveState.SPEAKING and is_speech:
                if (now - self._speak_started_at) < self._barge_grace_sec:
                    self._barge_hits = 0
                else:
                    self._barge_hits += 1
                    if self._barge_hits >= self._barge_need:
                        logger.info("Barge-in detected.")
                        self.interrupt()
                        self._barge_hits = 0
                        self._stt.reset()
                        speech_started = None
                        continue
            else:
                if self._state != LiveState.SPEAKING:
                    self._barge_hits = 0

            if self._state in (LiveState.THINKING, LiveState.SPEAKING):
                # Don't accumulate user audio into a new STT segment while we talk,
                # except barge-in path above.
                continue

            if self._state == LiveState.LISTENING:
                text = self._stt.process_audio(pcm, is_speech, now)
                if is_speech:
                    if speech_started is None:
                        speech_started = now
                    last_voice = now
                if text:
                    speech_started = None
                    last_voice = None
                    self._handle_user_text(text)

        # Audio teardown is owned exclusively by stop(). Do not call
        # _audio.stop() here — avoids double terminate / race on Windows.
        pass

    # ----------------------------------------------------------
    # AI + TTS
    # ----------------------------------------------------------

    def _handle_user_text(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return

        # Ignore pure wake-word-only in live mode (already active)
        try:
            from core.identity import match_wake_phrase

            if match_wake_phrase(text):
                return
        except Exception:
            pass

        logger.info("Live user: %s", text)
        if self.on_transcript:
            try:
                self.on_transcript(text)
            except Exception:
                pass

        self._history.append({"role": "user", "content": text})
        self._history = self._history[-self._max_history :]

        self._cancel_ai.clear()
        self._set_state(LiveState.THINKING)

        full_parts: list[str] = []
        buffer = ""

        def on_chunk(chunk: str) -> None:
            nonlocal buffer
            if self._cancel_ai.is_set():
                return
            if not chunk:
                return
            buffer += chunk
            full_parts.append(chunk)
            # Flush complete sentences early for lower latency TTS
            while True:
                m = _SENTENCE_END.search(buffer)
                if not m:
                    break
                end = m.end()
                sentence = buffer[:end].strip()
                buffer = buffer[end:]
                if sentence:
                    self._speak_sentence(sentence)

        def on_complete(response: str) -> None:
            nonlocal buffer
            if self._cancel_ai.is_set():
                self._set_state(LiveState.LISTENING)
                return
            # Flush remainder
            tail = (buffer or "").strip()
            if not tail and response:
                # If no sentence boundaries, speak whole reply once
                already = "".join(full_parts).strip()
                if not already:
                    tail = response.strip()
            if tail:
                self._speak_sentence(tail)
            buffer = ""
            final = (response or "".join(full_parts)).strip()
            if final:
                self._history.append({"role": "assistant", "content": final})
                self._history = self._history[-self._max_history :]
                if self.on_reply:
                    try:
                        self.on_reply(final)
                    except Exception:
                        pass
            self._set_state(LiveState.LISTENING)

        def on_error(err: Exception) -> None:
            logger.error("Live AI error: %s", err)
            self._set_state(LiveState.LISTENING)
            try:
                if self.voice is not None:
                    self.voice.speak("একটু সমস্যা হয়েছে, আবার বলো।", wait=False)
            except Exception:
                pass

        try:
            self.groq.stream_background(
                user_text=text,
                on_chunk=on_chunk,
                on_complete=on_complete,
                on_error=on_error,
                conversation=list(self._history[:-1]),  # prior turns
            )
        except TypeError:
            # Older signature without conversation=
            try:
                self.groq.stream_background(
                    user_text=text,
                    on_chunk=on_chunk,
                    on_complete=on_complete,
                    on_error=on_error,
                )
            except Exception as exc:
                on_error(exc)
        except Exception as exc:
            on_error(exc)

    def _speak_sentence(self, text: str) -> None:
        if self._cancel_ai.is_set() or not text.strip():
            return
        if self.voice is None:
            return
        self._barge_hits = 0
        self._speak_started_at = time.time()
        self._set_state(LiveState.SPEAKING)
        try:
            # wait=True keeps sentence order; barge-in calls stop_speaking
            self.voice.speak(text.strip(), wait=True)
        except TypeError:
            try:
                self.voice.speak(text.strip())
            except Exception as exc:
                logger.warning("TTS failed: %s", exc)
        except Exception as exc:
            logger.warning("TTS failed: %s", exc)
