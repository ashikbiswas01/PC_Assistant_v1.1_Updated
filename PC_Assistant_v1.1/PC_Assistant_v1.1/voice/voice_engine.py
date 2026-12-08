from __future__ import annotations

import asyncio
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional

import pyttsx3
import speech_recognition as sr

from core.logger import get_logger


# Optional online Bengali TTS
try:
    import edge_tts
except ImportError:
    edge_tts = None

# Optional MP3 playback
try:
    import pygame
except ImportError:
    pygame = None


class VoiceEngine:
    """
    JARVIS Voice Engine

    Speech Recognition:
        Bengali
        English
        Banglish-friendly

    TTS:
        Bengali text -> Microsoft Edge Bengali TTS
        English text -> Windows pyttsx3

    IMPORTANT:
        pyttsx3 / Zira is NOT used for Bengali text.
        This prevents English Zira from being incorrectly
        used for Bengali speech.
    """

    def __init__(
        self,
        language: str = "bn-BD",
        speech_rate: int = 165,
        volume: float = 1.0,
    ) -> None:

        self.logger = get_logger(
            "VoiceEngine"
        )

        # ======================================================
        # LANGUAGE
        # ======================================================

        self.language = language

        self.languages = [
            "bn-BD",
            "en-US",
        ]

        # ======================================================
        # TTS
        # ======================================================

        self.speech_rate = speech_rate
        self.volume = volume

        try:
            from config import (
                TTS_PREFERRED_GENDER,
                TTS_EDGE_BENGALI_VOICE,
                TTS_EDGE_ENGLISH_VOICE,
            )
            preferred_gender = TTS_PREFERRED_GENDER or "female"
            edge_bn = TTS_EDGE_BENGALI_VOICE or "bn-BD-NabanitaNeural"
            edge_en = TTS_EDGE_ENGLISH_VOICE or "en-US-JennyNeural"
        except Exception:
            preferred_gender = "female"
            edge_bn = "bn-BD-NabanitaNeural"
            edge_en = "en-US-JennyNeural"

        self.preferred_gender = preferred_gender

        self.selected_voice_id: Optional[str] = None
        self.selected_voice_name: str = ""

        self.english_voice_id: Optional[str] = None
        self.english_voice_name: str = ""

        self.bengali_voice_id: Optional[str] = None
        self.bengali_voice_name: str = ""

        # Microsoft Edge neural voices (selected/verified at runtime on Windows).
        self.edge_bengali_voice = edge_bn
        # Use Edge neural TTS for English; pyttsx3 retained as offline fallback.
        self.edge_english_voice = edge_en

        # ======================================================
        # SPEECH RECOGNIZER
        # ======================================================

        self.recognizer = sr.Recognizer()

        # --------------------------------------------------------
        # ROOT-CAUSE FIX (see JARVIS_STT_FIX_NOTES.md):
        #
        # dynamic_energy_threshold=True was causing the energy
        # threshold to spike upward during the loud part of a
        # phrase (e.g. "জার্ভিস") and stay elevated into the
        # quieter trailing syllable ("লক"), so the low-energy
        # word-final consonant was misread as silence.
        #
        # Combined with a pause_threshold/non_speaking_duration
        # tuned below the library defaults ("for faster command
        # completion"), the recognizer ended phrase capture
        # before the trailing consonant's release burst finished,
        # truncating "জার্ভিস লক" -> "জার্ভিস ল".
        #
        # Fix: use a fixed energy threshold (recalibrated once
        # per listen() call via a longer, more stable
        # adjust_for_ambient_noise() call — see voice_assistant.py)
        # and restore near-default pause/phrase timings so short
        # Bengali commands are not clipped.
        # --------------------------------------------------------

        # Fixed energy threshold (recalibrated on every listen via
        # adjust_for_ambient_noise). Dynamic threshold previously
        # caused mid-phrase energy spikes that clipped short
        # Bangla endings (e.g. "জার্ভিস লক" -> "জার্ভিস ল").
        self.recognizer.dynamic_energy_threshold = False
        self.recognizer.energy_threshold = 300

        # Slightly more forgiving timing for short wake words
        # ("Hello" / "হ্যালো") and short Bangla commands while
        # still feeling responsive.
        self.recognizer.pause_threshold = 0.85
        self.recognizer.phrase_threshold = 0.3
        self.recognizer.non_speaking_duration = 0.55

        # ======================================================
        # STATE
        # ======================================================

        self.speaking = False
        self.listening = False

        self._tts_lock = threading.Lock()
        # Reused pyttsx3 engine — new engine every speak() caused
        # intermittent silent replies on Windows (COM/SAPI race).
        self._english_engine = None

        self._pygame_initialized = False

        # ======================================================
        # DETECT WINDOWS ENGLISH VOICE
        # ======================================================

        self._detect_preferred_voice()
        try:
            self.load_saved_voice_preference()
        except Exception:
            pass

        # ======================================================
        # LOG
        # ======================================================

        self.logger.info(
            "Voice engine initialized."
        )

        if self.english_voice_name:

            self.logger.info(
                "English TTS voice: "
                f"{self.english_voice_name}"
            )

        self.logger.info(
            "Bengali TTS engine: "
            f"Edge TTS ({self.edge_bengali_voice})"
        )

    # ==========================================================
    # WINDOWS VOICE DETECTION
    # ==========================================================

    def _detect_preferred_voice(
        self,
    ) -> None:
        """
        Detect a normal Windows English voice.

        IMPORTANT:
        We do NOT try to classify Zira as Bengali.
        """

        engine = None

        try:

            engine = pyttsx3.init()

            voices = engine.getProperty(
                "voices"
            )

            if not voices:

                return

            candidates = []

            for voice in voices:

                voice_id = str(
                    getattr(
                        voice,
                        "id",
                        "",
                    )
                )

                name = str(
                    getattr(
                        voice,
                        "name",
                        "",
                    )
                )

                full_text = (
                    f"{name} {voice_id}"
                ).lower()

                score = 0

                # English
                if (
                    "english" in full_text
                    or "en-us" in full_text
                    or "en_us" in full_text
                ):

                    score += 100

                # Female
                female_keywords = (
                    "female",
                    "zira",
                    "susan",
                    "hazel",
                    "samantha",
                    "jenny",
                )

                if any(
                    keyword in full_text
                    for keyword in female_keywords
                ):

                    score += 50

                candidates.append(
                    (
                        score,
                        voice_id,
                        name,
                    )
                )

            candidates.sort(
                key=lambda item: item[0],
                reverse=True,
            )

            if candidates:

                best = candidates[0]

                self.english_voice_id = best[1]
                self.english_voice_name = best[2]

                self.selected_voice_id = best[1]
                self.selected_voice_name = best[2]

                self.logger.info(
                    "Preferred English voice detected: "
                    f"{best[2]}"
                )

        except Exception as exc:

            self.logger.warning(
                "Voice detection failed: "
                f"{exc}"
            )

        finally:

            if engine is not None:

                try:
                    engine.stop()
                except Exception:
                    pass

    # ==========================================================
    # CREATE PYTTSX3 ENGINE
    # ==========================================================

    def _create_tts_engine(
        self,
    ):

        engine = pyttsx3.init()

        engine.setProperty(
            "rate",
            self.speech_rate,
        )

        engine.setProperty(
            "volume",
            max(
                0.0,
                min(
                    1.0,
                    self.volume,
                ),
            ),
        )

        if self.english_voice_id:

            try:

                engine.setProperty(
                    "voice",
                    self.english_voice_id,
                )

            except Exception as exc:

                self.logger.warning(
                    "Could not set English voice: "
                    f"{exc}"
                )

        return engine

    def _get_english_engine(self):
        """Return a cached pyttsx3 engine, creating one if needed."""
        if self._english_engine is None:
            self._english_engine = self._create_tts_engine()
        return self._english_engine

    def _reset_english_engine(self) -> None:
        """Drop a broken engine so the next speak recreates it."""
        engine = self._english_engine
        self._english_engine = None
        if engine is not None:
            try:
                engine.stop()
            except Exception:
                pass

    # ==========================================================
    # BENGALI DETECTION
    # ==========================================================

    @staticmethod
    def is_bengali_text(
        text: str,
    ) -> bool:
        """
        Detect Bengali Unicode characters.
        """

        if not text:

            return False

        return bool(
            re.search(
                r"[\u0980-\u09FF]",
                str(text),
            )
        )

    # ==========================================================
    # ENGLISH TTS
    # ==========================================================

    def _speak_english(
        self,
        text: str,
    ) -> bool:
        """
        Speak English using Windows TTS.

        Reuses one pyttsx3 engine. Creating a new engine on every
        call was a frequent cause of intermittent silent replies
        (COM/SAPI race on Windows). On failure we reset and retry
        once with a fresh engine.
        """

        # Preferred path: Edge neural English voice + pygame playback.
        # This avoids falsely treating a silent SAPI runAndWait() as audible success.
        if edge_tts is not None and pygame is not None:
            try:
                self.logger.info(
                    "English TTS using Edge neural voice: %s",
                    self.edge_english_voice,
                )
                if self._speak_bengali(
                    text,
                    voice=self.edge_english_voice,
                ):
                    return True
                self.logger.warning(
                    "Edge English TTS did not complete; falling back to Windows TTS."
                )
            except Exception as exc:
                self.logger.warning(
                    "Edge English TTS failed; falling back to Windows TTS: %s",
                    exc,
                )

        # Offline fallback: Windows SAPI / pyttsx3.
        for attempt in range(2):
            try:
                engine = self._get_english_engine()
                engine.say(text)
                engine.runAndWait()
                self.logger.info(
                    "Windows English TTS runAndWait completed (attempt %s).",
                    attempt + 1,
                )
                return True
            except Exception as exc:
                self.logger.warning(
                    "Windows English TTS failed (attempt %s): %s",
                    attempt + 1,
                    exc,
                )
                self._reset_english_engine()

        self.logger.error("English TTS failed after Edge and Windows fallback.")
        return False

    # ==========================================================
    # INITIALIZE PYGAME
    # ==========================================================

    def _ensure_pygame(
        self,
    ) -> bool:

        if pygame is None:

            self.logger.error(
                "pygame is not installed. "
                "Install it with: "
                "python -m pip install pygame"
            )

            return False

        try:

            if not self._pygame_initialized:

                pygame.mixer.init()

                self._pygame_initialized = True

            return True

        except Exception as exc:

            self.logger.exception(
                "pygame audio initialization failed: "
                f"{exc}"
            )

            return False

    # ==========================================================
    # EDGE BENGALI TTS
    # ==========================================================

    async def _edge_generate(
        self,
        text: str,
        output_path: str,
        voice: Optional[str] = None,
    ) -> None:

        # Slightly faster speech for lower Live latency (was +0%).
        communicate = edge_tts.Communicate(
            text,
            voice or self.edge_bengali_voice,
            rate="+18%",
            volume="+0%",
            pitch="+0Hz",
        )

        await communicate.save(
            output_path
        )

    def _run_edge_generate(
        self,
        text: str,
        output_path: str,
        voice: Optional[str] = None,
    ) -> None:
        """
        Run Edge TTS generation safely.

        asyncio.run() crashes if a loop is already running
        (e.g. Telegram / realtime paths). Always use a fresh
        dedicated loop in a sync context.
        """

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop is not None and loop.is_running():
            # Nested loop case: run in a worker thread with
            # its own event loop so we never call asyncio.run
            # inside an active loop.
            error_box: list[BaseException] = []

            def _worker() -> None:
                try:
                    asyncio.run(
                        self._edge_generate(text, output_path, voice=voice)
                    )
                except BaseException as exc:  # noqa: BLE001
                    error_box.append(exc)

            t = threading.Thread(target=_worker, daemon=True)
            t.start()
            t.join(timeout=60)
            if t.is_alive():
                raise TimeoutError(
                    "Edge TTS generation timed out (60s)."
                )
            if error_box:
                raise error_box[0]
            return

        asyncio.run(
            self._edge_generate(text, output_path, voice=voice)
        )

    # ==========================================================
    # BENGALI TTS
    # ==========================================================

    def _speak_bengali(
        self,
        text: str,
        voice: Optional[str] = None,
    ) -> bool:
        """
        Speak Bengali using Microsoft Edge TTS.

        This avoids trying to force English Zira to speak
        Bengali.
        """

        if edge_tts is None:

            msg = (
                "edge-tts is not installed. "
                "Install it with: "
                "python -m pip install edge-tts"
            )
            self.logger.error(msg)
            print(f"[JARVIS TTS] {msg}")
            return False

        if not self._ensure_pygame():

            msg = (
                "pygame audio init failed. "
                "Install/fix: python -m pip install pygame"
            )
            self.logger.error(msg)
            print(f"[JARVIS TTS] {msg}")
            return False

        temporary_file = None

        try:

            with tempfile.NamedTemporaryFile(
                suffix=".mp3",
                delete=False,
            ) as temp:

                temporary_file = temp.name

            # --------------------------------------------------
            # Generate Bengali speech (safe asyncio)
            # --------------------------------------------------

            self._run_edge_generate(
                text,
                temporary_file,
                voice=voice or self.edge_bengali_voice,
            )

            if not os.path.exists(
                temporary_file
            ):

                raise FileNotFoundError(
                    "Edge TTS audio file was not created. "
                    "Check internet connection."
                )

            file_size = os.path.getsize(temporary_file)
            if file_size < 100:
                raise RuntimeError(
                    f"Edge TTS produced empty/tiny file "
                    f"({file_size} bytes). Network may be blocked."
                )

            # --------------------------------------------------
            # Stop previous playback
            # --------------------------------------------------

            try:

                pygame.mixer.music.stop()

            except Exception:
                pass

            # --------------------------------------------------
            # Load MP3
            # --------------------------------------------------

            pygame.mixer.music.load(
                temporary_file
            )

            pygame.mixer.music.set_volume(
                self.volume
            )

            pygame.mixer.music.play()

            self.logger.info(
                f"JARVIS Edge TTS playback started (voice={voice or self.edge_bengali_voice})."
            )

            # --------------------------------------------------
            # Wait for playback
            # --------------------------------------------------

            while pygame.mixer.music.get_busy():

                time.sleep(
                    0.05
                )

            self.logger.info(
                "JARVIS Edge TTS playback completed."
            )

            return True

        except Exception as exc:

            self.logger.exception(
                "Bengali TTS failed: "
                f"{exc}"
            )
            print(f"[JARVIS TTS] Edge speech failed: {exc}")
            return False

        finally:

            try:

                pygame.mixer.music.stop()

            except Exception:
                pass

            # --------------------------------------------------
            # Remove temporary MP3
            # --------------------------------------------------

            if temporary_file:

                try:

                    Path(
                        temporary_file
                    ).unlink(
                        missing_ok=True
                    )

                except Exception:

                    pass

    # ==========================================================
    # SPEAK
    # ==========================================================

    def speak(
        self,
        text: str,
        wait: bool = True,
    ) -> bool:
        """
        Speak text.

        Bengali -> Edge TTS
        English -> Windows pyttsx3
        """

        if not text:

            return False

        text = str(
            text
        ).strip()

        if not text:

            return False

        with self._tts_lock:

            self.speaking = True

            try:

                is_bengali = (
                    self.is_bengali_text(
                        text
                    )
                )

                if is_bengali:

                    self.logger.info(
                        "JARVIS speaking [Bengali]: "
                        f"{text}"
                    )

                    success = (
                        self._speak_bengali(
                            text
                        )
                    )

                else:

                    self.logger.info(
                        "JARVIS speaking [English]: "
                        f"{text}"
                    )

                    success = (
                        self._speak_english(
                            text
                        )
                    )

                if success:

                    time.sleep(
                        0.10
                    )

                    self.logger.info(
                        "JARVIS speech completed."
                    )

                return success

            except Exception as exc:

                self.logger.exception(
                    "Text-to-speech failed: "
                    f"{exc}"
                )

                return False

            finally:

                self.speaking = False

    # ==========================================================
    # RECOGNIZE AUDIO
    # ==========================================================

    def recognize_audio(
        self,
        audio: sr.AudioData,
        preferred_language: Optional[str] = None,
    ) -> str:
        """
        Recognize an already-recorded audio sample.

        Central STT entry-point for the whole project.

        Strategy (mixed Bangla / English / Banglish):
            1. Preferred language (if supplied)
            2. bn-BD
            3. en-US

        Stops at the first successful non-empty transcript
        to keep latency low (does not send the same audio
        to every language model unnecessarily).
        """

        if audio is None:
            return ""

        # --------------------------------------------------
        # Diagnostic: approximate audio duration
        # --------------------------------------------------
        try:
            sample_rate = getattr(audio, "sample_rate", 16000) or 16000
            sample_width = getattr(audio, "sample_width", 2) or 2
            raw = audio.get_raw_data()
            duration_sec = (
                len(raw) / (sample_rate * sample_width) if raw else 0.0
            )
        except Exception:
            duration_sec = 0.0

        self.logger.info(
            "STT start | approx_duration=%.2fs | preferred=%s",
            duration_sec,
            preferred_language or self.language,
        )

        if duration_sec < 0.25:
            self.logger.info(
                "STT skipped: audio too short (%.2fs).",
                duration_sec,
            )
            return ""

        languages: list[str] = []

        primary = preferred_language or self.language
        if primary:
            languages.append(primary)

        # Always ensure both supported languages are tried
        # (order: preferred first, then the other one).
        for language in self.languages:
            if language not in languages:
                languages.append(language)

        tried: list[str] = []

        for language in languages:
            tried.append(language)

            try:
                text = self.recognizer.recognize_google(
                    audio,
                    language=language,
                )

                text = str(text or "").strip()

                if text:
                    self.logger.info(
                        "STT success | language=%s | text=%r | tried=%s",
                        language,
                        text,
                        tried,
                    )
                    return text

                self.logger.debug(
                    "STT empty result for language=%s",
                    language,
                )

            except sr.UnknownValueError:
                self.logger.debug(
                    "STT UnknownValueError for language=%s",
                    language,
                )
                continue

            except sr.RequestError as exc:
                self.logger.error(
                    "STT service error [%s]: %s",
                    language,
                    exc,
                )
                continue

            except Exception as exc:
                self.logger.warning(
                    "STT failed [%s]: %s",
                    language,
                    exc,
                )
                continue

        self.logger.info(
            "STT failed | no transcript | tried=%s | duration=%.2fs",
            tried,
            duration_sec,
        )
        return ""

    # ==========================================================
    # LISTEN
    # ==========================================================

    def listen(
        self,
        timeout: Optional[float] = 5,
        phrase_time_limit: Optional[float] = 10,
        language: Optional[str] = None,
    ) -> str:
        """
        Listen and recognize speech.
        """

        try:

            while self.speaking:

                time.sleep(
                    0.05
                )

            with sr.Microphone() as source:

                self.listening = True

                self.logger.info(
                    "Listening for voice input..."
                )

                self.recognizer.adjust_for_ambient_noise(
                    source,
                    duration=0.55,
                )

                try:

                    audio = (
                        self.recognizer.listen(
                            source,
                            timeout=timeout,
                            phrase_time_limit=phrase_time_limit,
                        )
                    )

                except sr.WaitTimeoutError:

                    self.logger.info(
                        "No speech detected."
                    )

                    return ""

            self.logger.info(
                "Voice captured. Processing..."
            )

            return self.recognize_audio(
                audio,
                preferred_language=language,
            )

        except Exception as exc:

            self.logger.exception(
                "Voice input failed: "
                f"{exc}"
            )

            return ""

        finally:

            self.listening = False

    # ==========================================================
    # LISTEN WITH AUDIO
    # ==========================================================

    def listen_with_audio(
        self,
        timeout: Optional[float] = 5,
        phrase_time_limit: Optional[float] = 10,
    ):
        """
        Capture exactly one microphone recording.

        Returns:
            text, AudioData
        """

        try:

            while self.speaking:

                time.sleep(
                    0.05
                )

            with sr.Microphone() as source:

                self.listening = True

                self.logger.info(
                    "Listening for voice input..."
                )

                self.recognizer.adjust_for_ambient_noise(
                    source,
                    duration=0.55,
                )

                try:

                    audio = (
                        self.recognizer.listen(
                            source,
                            timeout=timeout,
                            phrase_time_limit=phrase_time_limit,
                        )
                    )

                except sr.WaitTimeoutError:

                    self.logger.info(
                        "No speech detected."
                    )

                    return (
                        None,
                        None,
                    )

            self.logger.info(
                "Voice captured. Processing..."
            )

            text = (
                self.recognize_audio(
                    audio
                )
            )

            return (
                text or None,
                audio,
            )

        except Exception as exc:

            self.logger.exception(
                "Voice input failed: "
                f"{exc}"
            )

            return (
                None,
                None,
            )

        finally:

            self.listening = False

    # ==========================================================
    # LISTEN + RESPOND
    # ==========================================================

    def listen_and_respond(
        self,
        callback,
        language: Optional[str] = None,
    ) -> str:

        text = self.listen(
            language=language
        )

        if not text:

            return ""

        try:

            response = callback(
                text
            )

            if response is None:

                return text

            if isinstance(
                response,
                dict,
            ):

                message = response.get(
                    "message",
                    "",
                )

            else:

                message = str(
                    response
                )

            if message:

                self.speak(
                    message
                )

            return message

        except Exception as exc:

            self.logger.exception(
                "Voice response failed: "
                f"{exc}"
            )

            return ""

    # ==========================================================
    # MICROPHONE TEST
    # ==========================================================

    def test_microphone(
        self,
    ) -> bool:

        try:

            microphones = (
                sr.Microphone.list_microphone_names()
            )

            if not microphones:

                self.logger.warning(
                    "No microphone detected."
                )

                return False

            self.logger.info(
                "Microphones detected: "
                f"{len(microphones)}"
            )

            return True

        except Exception as exc:

            self.logger.exception(
                "Microphone test failed: "
                f"{exc}"
            )

            return False

    # ==========================================================
    # STATUS
    # ==========================================================

    def get_status(
        self,
    ) -> dict:

        return {
            "available": True,
            "language": self.language,
            "languages": self.languages,
            "listening": self.listening,
            "speaking": self.speaking,
            "speech_rate": self.speech_rate,
            "volume": self.volume,
            "preferred_gender": self.preferred_gender,
            "voice_name": self.selected_voice_name,
            "voice_id": self.selected_voice_id,
            "english_voice_name": self.english_voice_name,
            "english_voice_id": self.english_voice_id,
            "bengali_tts": (
                edge_tts is not None
            ),
            "bengali_voice": (
                self.edge_bengali_voice
            ),
        }

    # ==========================================================
    # SET LANGUAGE
    # ==========================================================

    def set_language(
        self,
        language: str,
    ) -> None:

        if not language:

            return

        self.language = str(
            language
        ).strip()

        self.logger.info(
            "Speech recognition language changed to: "
            f"{self.language}"
        )

    # ==========================================================
    # REFRESH VOICE
    # ==========================================================

    def refresh_voice(
        self,
    ) -> None:

        self.selected_voice_id = None
        self.selected_voice_name = ""

        self.english_voice_id = None
        self.english_voice_name = ""

        self._detect_preferred_voice()

    # ==========================================================
    # EDGE TTS VOICE PRESETS (dashboard selection)
    # ==========================================================

    VOICE_PRESETS = [
        {
            "id": "nabanita",
            "name": "Nabanita (BN Female)",
            "gender": "female",
            "bn": "bn-BD-NabanitaNeural",
            "en": "en-US-JennyNeural",
        },
        {
            "id": "pradeep",
            "name": "Pradeep (BN Male)",
            "gender": "male",
            "bn": "bn-BD-PradeepNeural",
            "en": "en-US-GuyNeural",
        },
        {
            "id": "tanishaa",
            "name": "Tanishaa (IN Female)",
            "gender": "female",
            "bn": "bn-IN-TanishaaNeural",
            "en": "en-US-AriaNeural",
        },
        {
            "id": "bashkar",
            "name": "Bashkar (IN Male)",
            "gender": "male",
            "bn": "bn-IN-BashkarNeural",
            "en": "en-US-DavisNeural",
        },
        {
            "id": "jenny",
            "name": "Jenny (US Female)",
            "gender": "female",
            "bn": "bn-BD-NabanitaNeural",
            "en": "en-US-JennyNeural",
        },
        {
            "id": "guy",
            "name": "Guy (US Male)",
            "gender": "male",
            "bn": "bn-BD-PradeepNeural",
            "en": "en-US-GuyNeural",
        },
        {
            "id": "aria",
            "name": "Aria (US Female)",
            "gender": "female",
            "bn": "bn-BD-NabanitaNeural",
            "en": "en-US-AriaNeural",
        },
        {
            "id": "davis",
            "name": "Davis (US Male)",
            "gender": "male",
            "bn": "bn-BD-PradeepNeural",
            "en": "en-US-DavisNeural",
        },
        {
            "id": "sonia",
            "name": "Sonia (UK Female)",
            "gender": "female",
            "bn": "bn-BD-NabanitaNeural",
            "en": "en-GB-SoniaNeural",
        },
        {
            "id": "ryan",
            "name": "Ryan (UK Male)",
            "gender": "male",
            "bn": "bn-BD-PradeepNeural",
            "en": "en-GB-RyanNeural",
        },
        {
            "id": "michelle",
            "name": "Michelle (US Female)",
            "gender": "female",
            "bn": "bn-BD-NabanitaNeural",
            "en": "en-US-MichelleNeural",
        },
        {
            "id": "natasha",
            "name": "Natasha (AU Female)",
            "gender": "female",
            "bn": "bn-BD-NabanitaNeural",
            "en": "en-AU-NatashaNeural",
        },
    ]

    def list_voice_presets(self) -> list:
        current_bn = getattr(self, "edge_bengali_voice", "") or ""
        current_en = getattr(self, "edge_english_voice", "") or ""
        out = []
        for p in self.VOICE_PRESETS:
            item = dict(p)
            item["selected"] = (
                current_bn == p["bn"] and current_en == p["en"]
            ) or current_bn == p["bn"] or current_en == p["en"]
            out.append(item)
        # mark best single match
        exact = [
            i for i, p in enumerate(out)
            if current_bn == p["bn"] and current_en == p["en"]
        ]
        if exact:
            for i, item in enumerate(out):
                item["selected"] = i == exact[0]
        return out

    def set_voice_preset(self, preset_id: str) -> dict:
        """Apply a named Edge TTS preset and persist preference."""
        preset_id = (preset_id or "").strip().lower()
        preset = None
        for p in self.VOICE_PRESETS:
            if p["id"] == preset_id:
                preset = p
                break
        if not preset:
            return {
                "success": False,
                "error": "unknown_preset",
                "presets": self.list_voice_presets(),
            }

        self.edge_bengali_voice = preset["bn"]
        self.edge_english_voice = preset["en"]
        self.preferred_gender = preset["gender"]
        self.selected_voice_name = preset["name"]

        # Persist for next run
        try:
            from pathlib import Path
            import json

            data_dir = Path(__file__).resolve().parent.parent / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            pref_path = data_dir / "voice_preference.json"
            pref_path.write_text(
                json.dumps(
                    {
                        "preset_id": preset["id"],
                        "bn": preset["bn"],
                        "en": preset["en"],
                        "gender": preset["gender"],
                        "name": preset["name"],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception as exc:
            self.logger.warning("Could not save voice preference: %s", exc)

        # Best-effort .env update so config reloads pick it up
        try:
            env_path = Path(__file__).resolve().parent.parent / ".env"
            if env_path.exists():
                lines = env_path.read_text(encoding="utf-8", errors="replace").splitlines()
                mapping = {
                    "TTS_EDGE_BENGALI_VOICE": preset["bn"],
                    "TTS_EDGE_ENGLISH_VOICE": preset["en"],
                    "TTS_PREFERRED_GENDER": preset["gender"],
                }
                seen = set()
                new_lines = []
                for line in lines:
                    key = line.split("=", 1)[0].strip() if "=" in line and not line.strip().startswith("#") else ""
                    if key in mapping:
                        new_lines.append(f"{key}={mapping[key]}")
                        seen.add(key)
                    else:
                        new_lines.append(line)
                for k, v in mapping.items():
                    if k not in seen:
                        new_lines.append(f"{k}={v}")
                env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        except Exception as exc:
            self.logger.warning("Could not update .env voices: %s", exc)

        self.logger.info(
            "Voice preset applied: %s (bn=%s en=%s)",
            preset["name"],
            preset["bn"],
            preset["en"],
        )
        return {
            "success": True,
            "preset": preset,
            "presets": self.list_voice_presets(),
        }

    def load_saved_voice_preference(self) -> None:
        """Load last dashboard-selected voice on engine start."""
        try:
            from pathlib import Path
            import json

            pref_path = (
                Path(__file__).resolve().parent.parent
                / "data"
                / "voice_preference.json"
            )
            if not pref_path.exists():
                return
            data = json.loads(pref_path.read_text(encoding="utf-8"))
            bn = (data.get("bn") or "").strip()
            en = (data.get("en") or "").strip()
            if bn:
                self.edge_bengali_voice = bn
            if en:
                self.edge_english_voice = en
            if data.get("gender"):
                self.preferred_gender = str(data["gender"]).lower()
            if data.get("name"):
                self.selected_voice_name = str(data["name"])
            self.logger.info(
                "Loaded saved voice preference: %s",
                data.get("name") or data.get("preset_id"),
            )
        except Exception as exc:
            self.logger.warning("load_saved_voice_preference failed: %s", exc)

    # ==========================================================
    # STOP SPEAKING
    # ==========================================================

    def stop_speaking(
        self,
    ) -> None:

        try:

            if pygame is not None:

                pygame.mixer.music.stop()

        except Exception:
            pass

        self.speaking = False

        self.logger.info(
            "Speech state reset."
        )