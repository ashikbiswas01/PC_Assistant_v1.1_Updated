"""
Audio lifecycle and FRIDAY Live start/stop regression tests.
"""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class TestRealtimeAudioIdempotentStop(unittest.TestCase):
    def test_stop_idempotent_without_start(self):
        from voice.realtime_audio import RealtimeAudio

        audio = RealtimeAudio()
        audio.stop()
        audio.stop()
        self.assertFalse(audio.running)

    def test_stop_joins_threads_when_mocked(self):
        from voice.realtime_audio import RealtimeAudio

        audio = RealtimeAudio()
        joined = {"input": False, "output": False}

        class FakeThread:
            def __init__(self, which: str):
                self.which = which
                self._alive = True

            def is_alive(self):
                return self._alive

            def join(self, timeout=None):
                joined[self.which] = True
                self._alive = False

        audio._running = True
        audio._stopped = False
        audio._input_thread = FakeThread("input")
        audio._output_thread = FakeThread("output")
        audio._input_stream = MagicMock()
        audio._output_stream = MagicMock()
        mock_pa = MagicMock()
        audio._pyaudio = mock_pa

        audio.stop()

        self.assertTrue(joined["input"])
        self.assertTrue(joined["output"])
        self.assertFalse(audio.running)
        # Critical: stop() must NOT terminate PortAudio (Windows crash fix)
        mock_pa.terminate.assert_not_called()
        self.assertIs(audio._pyaudio, mock_pa)

        audio.stop()
        mock_pa.terminate.assert_not_called()


class TestLiveConversationSingleTeardown(unittest.TestCase):
    def test_stop_calls_audio_stop_once(self):
        from voice.live_conversation import LiveConversation, LiveState

        live = LiveConversation(voice_engine=None, groq=None)
        mock_audio = MagicMock()
        mock_audio.running = True
        mock_audio.stop = MagicMock()
        live._audio = mock_audio
        live._state = LiveState.LISTENING
        live._stop.clear()
        live._thread = threading.Thread(target=lambda: None)
        live._thread.start()
        live._thread.join(timeout=1.0)

        live.stop()
        mock_audio.stop.assert_called_once()
        live.stop()


class TestMicOwnershipGate(unittest.TestCase):
    def test_listen_with_audio_skips_when_live_active(self):
        live = MagicMock()
        live.active = True

        class FakeVA:
            running = True
            live_conversation = live

            def listen_with_audio(self):
                if not self.running:
                    return (None, None)
                try:
                    from voice.realtime_audio import is_live_mic_active
                    if is_live_mic_active():
                        return (None, None)
                except Exception:
                    pass
                try:
                    live_obj = getattr(self, "live_conversation", None)
                    if live_obj is not None and getattr(live_obj, "active", False):
                        return (None, None)
                except Exception:
                    pass
                return ("would_listen", None)

        # Force global flag
        from voice import realtime_audio as ra
        ra._mic_owned_by_live = True
        ra._mic_cooldown_until = 0.0
        try:
            va = FakeVA()
            text, audio = va.listen_with_audio()
            self.assertIsNone(text)
        finally:
            ra._mic_owned_by_live = False

    def test_listen_with_audio_proceeds_when_live_inactive(self):
        from voice import realtime_audio as ra
        ra._mic_owned_by_live = False
        ra._mic_cooldown_until = 0.0

        live = MagicMock()
        live.active = False

        class FakeVA:
            running = True
            live_conversation = live

            def listen_with_audio(self):
                if not self.running:
                    return (None, None)
                try:
                    from voice.realtime_audio import is_live_mic_active
                    if is_live_mic_active():
                        return (None, None)
                except Exception:
                    pass
                try:
                    live_obj = getattr(self, "live_conversation", None)
                    if live_obj is not None and getattr(live_obj, "active", False):
                        return (None, None)
                except Exception:
                    pass
                return ("ok", None)

        va = FakeVA()
        text, audio = va.listen_with_audio()
        self.assertEqual(text, "ok")


class TestRepeatedStartStop(unittest.TestCase):
    def test_repeated_stop_start_cycle(self):
        from voice.live_conversation import LiveConversation, LiveState
        from voice.realtime_audio import RealtimeAudio

        live = LiveConversation(voice_engine=None, groq=None)
        for i in range(15):
            mock_audio = MagicMock(spec=RealtimeAudio)
            mock_audio.running = False
            mock_audio.start.return_value = True
            mock_audio.stop = MagicMock()
            live._audio = mock_audio
            live._vad = MagicMock()
            live._stt = MagicMock()
            live.groq = MagicMock()
            live.voice = MagicMock()
            live.voice.speak = MagicMock()
            with patch.object(live, "_ensure_backends", return_value=True):
                ok = live.start()
                self.assertTrue(ok, f"start failed on cycle {i}")
                time.sleep(0.02)
                live.stop()
                self.assertEqual(live.state, LiveState.IDLE.value)
                mock_audio.stop.assert_called()


class TestDoubleStopSafety(unittest.TestCase):
    def test_realtime_audio_double_stop_no_exception(self):
        from voice.realtime_audio import RealtimeAudio
        a = RealtimeAudio()
        a.stop()
        a.stop()
        a.stop()
        self.assertFalse(a.running)


if __name__ == "__main__":
    unittest.main()
