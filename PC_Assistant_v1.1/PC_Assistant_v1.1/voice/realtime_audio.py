from __future__ import annotations

import queue
import threading
import time
from typing import Optional

from core.logger import get_logger


logger = get_logger("RealtimeAudio")


# Global mic ownership — prevents concurrent PortAudio clients on Windows.
# Set by RealtimeAudio while Live owns the device; cleared after safe stop.
_mic_owner_lock = threading.Lock()
_mic_owned_by_live = False
_mic_cooldown_until = 0.0  # monotonic time; main loop should wait until this


def is_live_mic_active() -> bool:
    """True while Live RealtimeAudio owns the microphone."""
    with _mic_owner_lock:
        return _mic_owned_by_live or time.monotonic() < _mic_cooldown_until


def _set_live_mic_active(active: bool, cooldown_sec: float = 0.4) -> None:
    global _mic_owned_by_live, _mic_cooldown_until
    with _mic_owner_lock:
        _mic_owned_by_live = active
        if not active:
            _mic_cooldown_until = time.monotonic() + max(0.0, cooldown_sec)


class RealtimeAudio:
    """
    Low-latency microphone and speaker manager.

    Input:
        Microphone -> PCM audio chunks -> input_queue

    Output:
        output_queue -> Speaker

    Windows-safe: does not call PyAudio.terminate() on every stop
    (that corrupts PortAudio global state and causes ACCESS_VIOLATION
    when speech_recognition opens the next Microphone). Streams are
    closed; the PyAudio instance is reused or released only at process end.
    """

    def __init__(
        self,
        input_sample_rate: int = 16_000,
        output_sample_rate: int = 24_000,
        channels: int = 1,
        chunk_size: int = 320,
    ) -> None:

        self.input_sample_rate = input_sample_rate
        self.output_sample_rate = output_sample_rate
        self.channels = channels
        self.chunk_size = chunk_size

        self.input_queue: queue.Queue[bytes] = queue.Queue(maxsize=100)
        self.output_queue: queue.Queue[bytes] = queue.Queue(maxsize=100)

        self._running = False
        self._stopped = True
        self._lock = threading.Lock()

        self._input_thread: Optional[threading.Thread] = None
        self._output_thread: Optional[threading.Thread] = None

        self._pyaudio = None
        self._input_stream = None
        self._output_stream = None

    # ==========================================================
    # START
    # ==========================================================

    def start(self) -> bool:
        with self._lock:
            if self._running:
                return True

        if is_live_mic_active() and not self._running:
            # Another owner still in cooldown — wait briefly
            time.sleep(0.15)

        try:
            import pyaudio

            if self._pyaudio is None:
                self._pyaudio = pyaudio.PyAudio()

            self._input_stream = self._pyaudio.open(
                format=pyaudio.paInt16,
                channels=self.channels,
                rate=self.input_sample_rate,
                input=True,
                frames_per_buffer=self.chunk_size,
            )

            self._output_stream = self._pyaudio.open(
                format=pyaudio.paInt16,
                channels=self.channels,
                rate=self.output_sample_rate,
                output=True,
                frames_per_buffer=self.chunk_size,
            )

            self._running = True
            self._stopped = False
            _set_live_mic_active(True)

            self._input_thread = threading.Thread(
                target=self._capture_loop,
                name="JARVIS-Microphone",
                daemon=True,
            )
            self._output_thread = threading.Thread(
                target=self._playback_loop,
                name="JARVIS-Speaker",
                daemon=True,
            )
            self._input_thread.start()
            self._output_thread.start()

            logger.info("Realtime audio system started.")
            return True

        except Exception as exc:
            logger.error("Realtime audio startup failed: %s", exc)
            self.stop()
            return False

    # ==========================================================
    # MICROPHONE
    # ==========================================================

    def _capture_loop(self) -> None:
        while self._running:
            try:
                if self._input_stream is None:
                    break
                audio = self._input_stream.read(
                    self.chunk_size,
                    exception_on_overflow=False,
                )
                if not audio:
                    continue
                try:
                    self.input_queue.put_nowait(audio)
                except queue.Full:
                    try:
                        self.input_queue.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        self.input_queue.put_nowait(audio)
                    except queue.Full:
                        pass
            except Exception as exc:
                if self._running:
                    logger.warning("Microphone error: %s", exc)
                if not self._running:
                    break

    # ==========================================================
    # SPEAKER
    # ==========================================================

    def _playback_loop(self) -> None:
        while self._running:
            try:
                audio = self.output_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                if self._output_stream is not None:
                    self._output_stream.write(audio)
            except Exception as exc:
                if self._running:
                    logger.warning("Speaker error: %s", exc)
                if not self._running:
                    break

    # ==========================================================
    # GET / PLAY / CLEAR
    # ==========================================================

    def get_input(self, timeout: float = 0.1) -> bytes | None:
        try:
            return self.input_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def play_audio(self, audio_data: bytes) -> bool:
        if not audio_data:
            return False
        try:
            self.output_queue.put_nowait(audio_data)
            return True
        except queue.Full:
            logger.warning("Speaker queue is full.")
            return False

    def clear_input(self) -> None:
        while True:
            try:
                self.input_queue.get_nowait()
            except queue.Empty:
                break

    def clear_output(self) -> None:
        while True:
            try:
                self.output_queue.get_nowait()
            except queue.Empty:
                break

    # ==========================================================
    # STOP (thread-safe, idempotent, Windows-safe)
    # ==========================================================

    def stop(self) -> None:
        """
        Safe shutdown for Windows PortAudio:
        - Signal threads, stop streams, join threads, close streams.
        - Do NOT call PyAudio.terminate() here — that leaves PortAudio
          global state broken so the next sr.Microphone() crashes with
          ACCESS_VIOLATION (0xC0000005). Instance is reused on next start
          or released only via shutdown().
        """
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            self._running = False

        input_thread = self._input_thread
        output_thread = self._output_thread

        # Unblock any blocking read/write
        for stream in (self._input_stream, self._output_stream):
            if stream is None:
                continue
            try:
                stream.stop_stream()
            except Exception:
                pass

        if input_thread is not None and input_thread.is_alive():
            input_thread.join(timeout=1.5)
            if input_thread.is_alive():
                logger.warning("RealtimeAudio input thread did not exit within timeout.")

        if output_thread is not None and output_thread.is_alive():
            output_thread.join(timeout=1.0)
            if output_thread.is_alive():
                logger.warning("RealtimeAudio output thread did not exit within timeout.")

        for attr in ("_input_stream", "_output_stream"):
            stream = getattr(self, attr, None)
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
                setattr(self, attr, None)

        self._input_thread = None
        self._output_thread = None
        self.clear_input()
        self.clear_output()

        # Release ownership + short cooldown so main loop does not
        # open sr.Microphone while PortAudio is still settling.
        _set_live_mic_active(False, cooldown_sec=0.5)

        logger.info("Realtime audio system stopped.")

    def shutdown(self) -> None:
        """Full cleanup including PyAudio.terminate(). Call only on process exit."""
        self.stop()
        with self._lock:
            if self._pyaudio is not None:
                try:
                    self._pyaudio.terminate()
                except Exception:
                    pass
                self._pyaudio = None

    @property
    def running(self) -> bool:
        return self._running
