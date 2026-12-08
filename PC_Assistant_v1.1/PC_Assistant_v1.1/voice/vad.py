"""
Lightweight Voice Activity Detection for Live Conversation.

Primary path: energy-based VAD (no extra dependencies).
Optional: webrtcvad if installed (better under noise).

Designed for 16 kHz mono PCM int16 chunks from RealtimeAudio.
"""

from __future__ import annotations

import struct
from typing import Optional

from core.logger import get_logger

logger = get_logger("VAD")

try:
    import webrtcvad  # type: ignore

    _HAS_WEBRTC = True
except Exception:
    webrtcvad = None  # type: ignore
    _HAS_WEBRTC = False


class EnergyVAD:
    """
    Simple RMS energy VAD with hangover frames.

    Suitable for 8GB PCs; no neural model required.
    """

    def __init__(
        self,
        sample_rate: int = 16_000,
        energy_threshold: float = 500.0,
        speech_hangover_frames: int = 8,
        silence_hangover_frames: int = 12,
        use_webrtc: bool = True,
    ) -> None:
        self.sample_rate = sample_rate
        self.energy_threshold = float(energy_threshold)
        self.speech_hangover_frames = max(1, speech_hangover_frames)
        self.silence_hangover_frames = max(1, silence_hangover_frames)

        self._speech_frames = 0
        self._silence_frames = 0
        self._is_speech = False

        self._webrtc = None
        if use_webrtc and _HAS_WEBRTC:
            try:
                self._webrtc = webrtcvad.Vad(2)  # 0-3 aggressiveness
                logger.info("VAD: webrtcvad enabled (mode=2).")
            except Exception as exc:
                logger.warning("VAD: webrtcvad init failed: %s", exc)
                self._webrtc = None
        else:
            logger.info(
                "VAD: energy-only mode (threshold=%.1f).",
                self.energy_threshold,
            )

    @staticmethod
    def rms_energy(pcm: bytes) -> float:
        if not pcm or len(pcm) < 2:
            return 0.0
        # Ensure even length for int16
        n = len(pcm) - (len(pcm) % 2)
        if n < 2:
            return 0.0
        samples = struct.unpack("<" + "h" * (n // 2), pcm[:n])
        if not samples:
            return 0.0
        acc = 0.0
        for s in samples:
            acc += float(s) * float(s)
        return (acc / len(samples)) ** 0.5

    def _webrtc_speech(self, pcm: bytes) -> Optional[bool]:
        if self._webrtc is None:
            return None
        # webrtcvad wants 10/20/30 ms frames at 8/16/32/48 kHz
        bytes_per_frame = int(self.sample_rate * 0.02) * 2  # 20ms int16
        if len(pcm) < bytes_per_frame:
            return None
        try:
            frame = pcm[:bytes_per_frame]
            return bool(self._webrtc.is_speech(frame, self.sample_rate))
        except Exception:
            return None

    def is_speech(self, pcm: bytes) -> bool:
        energy = self.rms_energy(pcm)
        energy_hit = energy >= self.energy_threshold

        webrtc_hit = self._webrtc_speech(pcm)
        if webrtc_hit is True:
            raw = True
        elif webrtc_hit is False and not energy_hit:
            raw = False
        else:
            raw = energy_hit

        if raw:
            self._speech_frames += 1
            self._silence_frames = 0
            if self._speech_frames >= self.speech_hangover_frames:
                self._is_speech = True
        else:
            self._silence_frames += 1
            self._speech_frames = 0
            if self._silence_frames >= self.silence_hangover_frames:
                self._is_speech = False

        return self._is_speech

    def reset(self) -> None:
        self._speech_frames = 0
        self._silence_frames = 0
        self._is_speech = False

    def calibrate_noise(self, pcm_chunks: list[bytes], margin: float = 2.5) -> float:
        """Raise threshold from ambient noise samples."""
        energies = [self.rms_energy(c) for c in pcm_chunks if c]
        if not energies:
            return self.energy_threshold
        avg = sum(energies) / len(energies)
        self.energy_threshold = max(200.0, avg * margin)
        logger.info("VAD calibrated energy_threshold=%.1f", self.energy_threshold)
        return self.energy_threshold
