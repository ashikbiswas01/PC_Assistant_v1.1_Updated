from __future__ import annotations

import threading
import time
from typing import Optional

from core.event_bus import event_bus
from core.logger import get_logger

from ai.groq_realtime import GroqRealtime
from voice.realtime_audio import RealtimeAudio
from voice.streaming_stt import StreamingSTT


logger = get_logger("RealtimeVoice")


class RealtimeVoice:
    """
    JARVIS low-latency voice pipeline.

    Architecture:

        Microphone
            ↓
        RealtimeAudio
            ↓
        VAD / Speech segmentation
            ↓
        StreamingSTT
            ↓
        CommandRouter / Groq
            ↓
        Streaming response
            ↓
        TTS

    IMPORTANT:
        Security and voice authentication remain
        outside this class.
    """

    def __init__(
        self,
        groq: GroqRealtime,
        audio: RealtimeAudio,
        stt: StreamingSTT,
    ) -> None:

        self.groq = groq
        self.audio = audio
        self.stt = stt

        self._running = False

        self._thread: Optional[
            threading.Thread
        ] = None

        self._processing = False

        self._lock = threading.RLock()

        self._wire_events()

    # ==========================================================
    # EVENT WIRING
    # ==========================================================

    def _wire_events(self) -> None:

        event_bus.subscribe(
            "JARVIS_INTERRUPTED",
            self._handle_interrupt,
        )

    # ==========================================================
    # START
    # ==========================================================

    def start(self) -> bool:

        if self._running:
            return True

        logger.info(
            "Starting realtime voice pipeline..."
        )

        if not self.audio.start():

            logger.error(
                "Realtime audio failed to start."
            )

            return False

        self._running = True

        self._thread = threading.Thread(
            target=self._audio_loop,
            name="JARVIS-RealtimeVoice",
            daemon=True,
        )

        self._thread.start()

        event_bus.emit(
            "REALTIME_VOICE_STARTED"
        )

        logger.info(
            "Realtime voice pipeline started."
        )

        return True

    # ==========================================================
    # AUDIO LOOP
    # ==========================================================

    def _audio_loop(self) -> None:

        while self._running:

            audio = self.audio.get_input(
                timeout=0.1
            )

            if audio is None:
                continue

            timestamp = time.monotonic()

            # --------------------------------------------------
            # VAD placeholder
            # --------------------------------------------------
            #
            # The actual VAD will be connected when we inspect
            # your current speech recognition implementation.
            #
            # For now every incoming frame is treated as speech.
            #
            # This MUST NOT be considered final production VAD.

            is_speech = True

            try:

                text = self.stt.process_audio(
                    pcm_data=audio,
                    is_speech=is_speech,
                    timestamp=timestamp,
                )

                if text:

                    self._handle_user_text(
                        text
                    )

            except Exception as exc:

                logger.error(
                    "Realtime audio processing failed: %s",
                    exc,
                )

    # ==========================================================
    # USER TEXT
    # ==========================================================

    def _handle_user_text(
        self,
        text: str,
    ) -> None:

        text = text.strip()

        if not text:
            return

        logger.info(
            "Realtime user speech: %s",
            text,
        )

        event_bus.emit(
            "USER_TRANSCRIPTION",
            text=text,
        )

        # ------------------------------------------------------
        # Prevent overlapping AI requests.
        # ------------------------------------------------------

        with self._lock:

            if self._processing:

                logger.info(
                    "AI request already running."
                )

                return

            self._processing = True

        event_bus.emit(
            "AI_STARTED",
            text=text,
        )

        self.groq.stream_background(
            user_text=text,
            on_chunk=self._on_ai_chunk,
            on_complete=self._on_ai_complete,
            on_error=self._on_ai_error,
        )

    # ==========================================================
    # AI CHUNK
    # ==========================================================

    def _on_ai_chunk(
        self,
        chunk: str,
    ) -> None:

        if not chunk:
            return

        event_bus.emit(
            "AI_PARTIAL_RESPONSE",
            text=chunk,
        )

    # ==========================================================
    # AI COMPLETE
    # ==========================================================

    def _on_ai_complete(
        self,
        response: str,
    ) -> None:

        with self._lock:
            self._processing = False

        logger.info(
            "Groq response completed."
        )

        event_bus.emit(
            "AI_RESPONSE",
            text=response,
        )

        event_bus.emit(
            "AI_RESPONSE_COMPLETE",
            text=response,
        )

    # ==========================================================
    # AI ERROR
    # ==========================================================

    def _on_ai_error(
        self,
        error: Exception,
    ) -> None:

        with self._lock:
            self._processing = False

        logger.error(
            "Realtime AI error: %s",
            error,
        )

        event_bus.emit(
            "REALTIME_AI_ERROR",
            error=error,
        )

    # ==========================================================
    # INTERRUPT
    # ==========================================================

    def _handle_interrupt(
        self,
        **_: object,
    ) -> None:

        logger.info(
            "Realtime voice interruption."
        )

        self.audio.clear_output()

        with self._lock:
            self._processing = False

    # ==========================================================
    # SEND TEXT
    # ==========================================================

    def send_text(
        self,
        text: str,
    ) -> None:

        self._handle_user_text(
            text
        )

    # ==========================================================
    # STOP
    # ==========================================================

    def stop(self) -> None:

        self._running = False

        self.audio.stop()

        event_bus.emit(
            "REALTIME_VOICE_STOPPED"
        )

        logger.info(
            "Realtime voice pipeline stopped."
        )

    # ==========================================================
    # STATUS
    # ==========================================================

    @property
    def running(self) -> bool:
        return self._running

    @property
    def processing(self) -> bool:
        return self._processing