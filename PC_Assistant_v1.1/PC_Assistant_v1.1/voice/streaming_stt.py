from __future__ import annotations

import io
import wave
from typing import Optional

from core.logger import get_logger


logger = get_logger("StreamingSTT")


class StreamingSTT:
    """
    Low-latency speech-to-text adapter.

    Responsibilities:
        - Collect PCM audio
        - Detect speech boundaries
        - Build WAV segments
        - Send completed segments to the
          configured transcription backend

    The actual STT backend is injected so the existing
    JARVIS speech recognition system can be reused later.
    """

    def __init__(
        self,
        sample_rate: int = 16_000,
        channels: int = 1,
        silence_timeout: float = 0.8,
        max_segment_seconds: float = 12.0,
    ) -> None:

        self.sample_rate = sample_rate
        self.channels = channels

        self.silence_timeout = silence_timeout
        self.max_segment_seconds = (
            max_segment_seconds
        )

        self._audio_buffer = bytearray()

        self._speech_active = False
        self._speech_started_at: Optional[float] = None
        self._last_voice_at: Optional[float] = None

        self._transcriber = None

    # ==========================================================
    # SET TRANSCRIBER
    # ==========================================================

    def set_transcriber(
        self,
        transcriber,
    ) -> None:

        self._transcriber = transcriber

    # ==========================================================
    # RESET
    # ==========================================================

    def reset(self) -> None:

        self._audio_buffer.clear()

        self._speech_active = False

        self._speech_started_at = None
        self._last_voice_at = None

    # ==========================================================
    # PROCESS PCM
    # ==========================================================

    def process_audio(
        self,
        pcm_data: bytes,
        is_speech: bool,
        timestamp: float,
    ) -> Optional[str]:

        if not pcm_data:
            return None

        if is_speech:

            if not self._speech_active:

                self._speech_active = True

                self._speech_started_at = (
                    timestamp
                )

                logger.debug(
                    "Speech segment started."
                )

            self._last_voice_at = timestamp

            self._audio_buffer.extend(
                pcm_data
            )

            return None

        # ------------------------------------------------------
        # No speech
        # ------------------------------------------------------

        if not self._speech_active:
            return None

        self._audio_buffer.extend(
            pcm_data
        )

        if self._last_voice_at is None:
            return None

        silence_duration = (
            timestamp
            - self._last_voice_at
        )

        speech_duration = 0.0

        if self._speech_started_at is not None:

            speech_duration = (
                timestamp
                - self._speech_started_at
            )

        if (
            silence_duration
            >= self.silence_timeout
        ):

            return self._finish_segment()

        if (
            speech_duration
            >= self.max_segment_seconds
        ):

            return self._finish_segment()

        return None

    # ==========================================================
    # FINISH SEGMENT
    # ==========================================================

    def _finish_segment(
        self,
    ) -> Optional[str]:

        if not self._audio_buffer:
            self.reset()
            return None

        audio = bytes(
            self._audio_buffer
        )

        self.reset()

        if self._transcriber is None:

            logger.warning(
                "No STT transcriber configured."
            )

            return None

        try:

            wav_data = self._pcm_to_wav(
                audio
            )

            text = self._transcriber(
                wav_data
            )

            if text:
                return str(text).strip()

        except Exception as exc:

            logger.error(
                "STT transcription failed: %s",
                exc,
            )

        return None

    # ==========================================================
    # PCM -> WAV
    # ==========================================================

    def _pcm_to_wav(
        self,
        pcm_data: bytes,
    ) -> bytes:

        buffer = io.BytesIO()

        with wave.open(
            buffer,
            "wb",
        ) as wav:

            wav.setnchannels(
                self.channels
            )

            wav.setsampwidth(2)

            wav.setframerate(
                self.sample_rate
            )

            wav.writeframes(
                pcm_data
            )

        return buffer.getvalue()

    # ==========================================================
    # FORCE FINISH
    # ==========================================================

    def flush(self) -> Optional[str]:

        if not self._audio_buffer:
            self.reset()
            return None

        return self._finish_segment()