"""
JARVIS Voice Verification System
---------------------------------

Voice enrollment and verification using Resemblyzer.

Important design:

    Microphone
        ↓
    One AudioData recording
        ↓
    Speech recognition
        ↓
    Wake word detected
        ↓
    SAME AudioData
        ↓
    Resemblyzer speaker embedding
        ↓
    Voice profile comparison

The verification system can therefore verify the exact
recording that was used to detect the wake word.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Optional, Any

import numpy as np
import sounddevice as sd
try:
    from resemblyzer import VoiceEncoder, preprocess_wav
    RESEMBLYZER_AVAILABLE = True
except ImportError:
    VoiceEncoder = None  # type: ignore
    preprocess_wav = None  # type: ignore
    RESEMBLYZER_AVAILABLE = False


class VoiceVerifier:
    """
    Handles voice enrollment and speaker verification.

    Supports both:
        - NumPy audio arrays
        - speech_recognition.AudioData
    """

    def __init__(
        self,
        profile_path: str = "data/voice_profile.npy",
        sample_rate: int = 16000,
        record_seconds: int = 5,
        threshold: float = 0.75,
    ) -> None:

        self.logger = logging.getLogger("VoiceVerifier")

        self.profile_path = Path(profile_path)
        self.sample_rate = int(sample_rate)
        self.record_seconds = int(record_seconds)
        self.threshold = float(threshold)

        self.last_similarity: Optional[float] = None

        self.profile_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.encoder = None
        if not RESEMBLYZER_AVAILABLE:
            self.logger.warning(
                "resemblyzer not installed; voice verification disabled."
            )
        else:
            self.encoder = VoiceEncoder()
            self.logger.info("Voice verifier initialized.")


    def _require_encoder(self) -> bool:
        if self.encoder is None:
            self.logger.warning("Voice verification unavailable (resemblyzer not installed).")
            return False
        return True

    # ==========================================================
    # AUDIO DATA CONVERSION
    # ==========================================================

    def audio_data_to_numpy(
        self,
        audio_data: Any,
    ) -> np.ndarray:
        """
        Convert speech_recognition.AudioData into
        normalized float32 NumPy audio.

        The returned audio is mono and intended for
        Resemblyzer processing.
        """

        if audio_data is None:
            raise ValueError(
                "AudioData is None."
            )

        # ------------------------------------------------------
        # speech_recognition.AudioData
        # ------------------------------------------------------

        if hasattr(
            audio_data,
            "get_raw_data",
        ):

            try:

                raw = audio_data.get_raw_data(
                    convert_rate=self.sample_rate,
                    convert_width=2,
                )

                if not raw:
                    raise ValueError(
                        "AudioData contains no raw audio."
                    )

                audio = np.frombuffer(
                    raw,
                    dtype=np.int16,
                ).astype(
                    np.float32
                )

                if audio.size == 0:
                    raise ValueError(
                        "Converted AudioData is empty."
                    )

                audio /= 32768.0

                return audio

            except Exception as exc:

                self.logger.exception(
                    "AudioData conversion failed: %s",
                    exc,
                )

                raise

        # ------------------------------------------------------
        # NumPy / array-like audio
        # ------------------------------------------------------

        try:

            audio = np.asarray(
                audio_data,
                dtype=np.float32,
            )

        except Exception as exc:

            raise TypeError(
                "Unsupported audio type. "
                "Expected speech_recognition.AudioData "
                "or NumPy audio."
            ) from exc

        if audio.size == 0:
            raise ValueError(
                "Audio array is empty."
            )

        audio = np.squeeze(
            audio
        )

        if audio.ndim != 1:

            raise ValueError(
                "Audio must be a mono 1-dimensional signal."
            )

        return audio.astype(
            np.float32
        )

    # ==========================================================
    # RECORD VOICE
    # ==========================================================

    def record_voice(
        self,
        seconds: Optional[float] = None,
    ) -> np.ndarray:
        """
        Record voice directly through sounddevice.
        """

        duration = (
            seconds
            if seconds is not None
            else self.record_seconds
        )

        duration = float(
            duration
        )

        if duration <= 0:
            raise ValueError(
                "Recording duration must be greater than zero."
            )

        self.logger.info(
            "Recording voice for %.2f seconds.",
            duration,
        )

        print()
        print("=" * 60)
        print("VOICE RECORDING")
        print("=" * 60)
        print(
            f"Speak naturally for {duration:.1f} seconds."
        )
        print("Recording...")
        print()

        try:

            audio = sd.rec(
                int(
                    duration
                    * self.sample_rate
                ),
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
            )

            sd.wait()

        except Exception as exc:

            self.logger.exception(
                "Microphone recording failed: %s",
                exc,
            )

            raise RuntimeError(
                f"Microphone recording failed: {exc}"
            ) from exc

        audio = np.squeeze(
            audio
        ).astype(
            np.float32
        )

        if audio.size == 0:
            raise ValueError(
                "No audio data received."
            )

        print(
            "Recording finished."
        )
        print()

        return audio

    # ==========================================================
    # CREATE EMBEDDING
    # ==========================================================

    def create_embedding(
        self,
        audio: Any,
    ) -> np.ndarray:
        """
        Create a normalized speaker embedding.

        Accepts:
            - speech_recognition.AudioData
            - NumPy audio
        """
        if not self._require_encoder():
            raise RuntimeError("Voice verification unavailable (resemblyzer not installed).")

        if audio is None:
            raise ValueError(
                "Audio data is None."
            )

        # Convert AudioData if necessary.
        audio_array = (
            self.audio_data_to_numpy(
                audio
            )
        )

        if audio_array.size == 0:
            raise ValueError(
                "No audio data received."
            )

        try:

            wav = preprocess_wav(
                audio_array,
                source_sr=self.sample_rate,
            )

            if wav.size == 0:
                raise ValueError(
                    "Audio preprocessing produced no data."
                )

            embedding = (
                self.encoder.embed_utterance(
                    wav
                )
            )

            embedding = np.asarray(
                embedding,
                dtype=np.float32,
            )

            norm = np.linalg.norm(
                embedding
            )

            if norm == 0:
                raise ValueError(
                    "Invalid zero voice embedding."
                )

            embedding = (
                embedding / norm
            )

            return embedding.astype(
                np.float32
            )

        except Exception as exc:

            self.logger.exception(
                "Voice embedding creation failed: %s",
                exc,
            )

            raise

    # ==========================================================
    # ENROLL
    # ==========================================================

    def enroll(
        self,
        samples: int = 3,
    ) -> bool:
        """
        Enroll the user's voice using multiple recordings.
        """
        if not self._require_encoder():
            print("Voice enrollment unavailable (resemblyzer not installed).")
            return False

        if samples <= 0:
            raise ValueError(
                "Number of samples must be greater than zero."
            )

        print()
        print("=" * 60)
        print("JARVIS VOICE ENROLLMENT")
        print("=" * 60)
        print()
        print(
            "Record your voice naturally for each sample."
        )
        print()

        embeddings: list[np.ndarray] = []

        for index in range(
            samples
        ):

            print(
                f"Sample {index + 1}/{samples}"
            )

            try:

                input(
                    "Press ENTER when ready..."
                )

                audio = (
                    self.record_voice()
                )

                embedding = (
                    self.create_embedding(
                        audio
                    )
                )

                embeddings.append(
                    embedding
                )

                print(
                    f"Sample {index + 1} "
                    "captured successfully."
                )

            except Exception as exc:

                self.logger.exception(
                    "Voice enrollment sample failed."
                )

                print(
                    f"Enrollment error: {exc}"
                )

                return False

            if index < samples - 1:

                time.sleep(
                    1
                )

        if not embeddings:

            self.logger.error(
                "No voice embeddings collected."
            )

            return False

        try:

            profile = np.mean(
                np.stack(
                    embeddings
                ),
                axis=0,
            )

            norm = np.linalg.norm(
                profile
            )

            if norm == 0:

                print(
                    "Invalid voice profile."
                )

                return False

            profile = (
                profile / norm
            ).astype(
                np.float32
            )

            np.save(
                self.profile_path,
                profile,
            )

        except Exception as exc:

            self.logger.exception(
                "Failed to save voice profile: %s",
                exc,
            )

            print(
                f"Failed to save voice profile: {exc}"
            )

            return False

        print()
        print("=" * 60)
        print("VOICE ENROLLMENT SUCCESSFUL")
        print("=" * 60)
        print()
        print(
            f"Profile saved to: "
            f"{self.profile_path}"
        )
        print()

        self.logger.info(
            "Voice enrollment completed successfully."
        )

        return True

    # ==========================================================
    # LOAD PROFILE
    # ==========================================================

    def load_profile(
        self,
    ) -> Optional[np.ndarray]:
        """
        Load enrolled voice profile.
        """

        if not self.profile_path.exists():

            self.logger.warning(
                "Voice profile does not exist."
            )

            return None

        try:

            profile = np.load(
                self.profile_path
            )

            profile = np.asarray(
                profile,
                dtype=np.float32,
            )

            if profile.size == 0:
                return None

            norm = np.linalg.norm(
                profile
            )

            if norm == 0:

                self.logger.warning(
                    "Voice profile contains zero vector."
                )

                return None

            return (
                profile / norm
            ).astype(
                np.float32
            )

        except Exception as exc:

            self.logger.exception(
                "Failed to load voice profile: %s",
                exc,
            )

            return None

    # ==========================================================
    # COSINE SIMILARITY
    # ==========================================================

    @staticmethod
    def cosine_similarity(
        first: np.ndarray,
        second: np.ndarray,
    ) -> float:
        """
        Calculate cosine similarity.
        """

        if first is None or second is None:
            return 0.0

        first = np.asarray(
            first,
            dtype=np.float32,
        )

        second = np.asarray(
            second,
            dtype=np.float32,
        )

        first_norm = np.linalg.norm(
            first
        )

        second_norm = np.linalg.norm(
            second
        )

        if (
            first_norm == 0
            or second_norm == 0
        ):
            return 0.0

        similarity = (
            np.dot(
                first,
                second,
            )
            / (
                first_norm
                * second_norm
            )
        )

        return float(
            similarity
        )

    # ==========================================================
    # VERIFY AUDIO
    # ==========================================================

    def verify_audio(
        self,
        audio_data: Any,
    ) -> bool:
        """
        Verify an already-recorded voice sample.

        IMPORTANT:
        This method does NOT record from the microphone.

        It uses the exact audio passed to it.
        """
        if not self._require_encoder():
            return False

        self.last_similarity = None

        profile = (
            self.load_profile()
        )

        if profile is None:

            print()
            print(
                "No enrolled voice profile found."
            )
            print(
                "Run voice enrollment first."
            )
            print()

            return False

        try:

            current_embedding = (
                self.create_embedding(
                    audio_data
                )
            )

            similarity = (
                self.cosine_similarity(
                    profile,
                    current_embedding,
                )
            )

            self.last_similarity = (
                similarity
            )

            print(
                f"Voice similarity: "
                f"{similarity:.3f}"
            )

            self.logger.info(
                "Voice similarity score: %.3f",
                similarity,
            )

            if similarity >= self.threshold:

                print()
                print(
                    "VOICE VERIFICATION: PASSED"
                )
                print(
                    "ACCESS GRANTED"
                )
                print()

                self.logger.info(
                    "Voice verification passed."
                )

                return True

            print()
            print(
                "VOICE VERIFICATION: FAILED"
            )
            print(
                "ACCESS DENIED"
            )
            print()

            self.logger.warning(
                "Voice verification failed."
            )

            return False

        except Exception as exc:

            self.logger.exception(
                "Voice verification failed: %s",
                exc,
            )

            print(
                f"Verification error: {exc}"
            )

            return False

    # ==========================================================
    # VERIFY NEW RECORDING
    # ==========================================================

    def verify(
        self,
        seconds: Optional[float] = None,
    ) -> bool:
        """
        Record a NEW sample and verify it.

        Kept for compatibility with existing code.

        For wake-word authentication, use verify_audio()
        so the same wake-word recording is reused.
        """

        self.last_similarity = None

        try:

            audio = (
                self.record_voice(
                    seconds=seconds
                )
            )

            return self.verify_audio(
                audio
            )

        except Exception as exc:

            self.logger.exception(
                "Voice verification failed: %s",
                exc,
            )

            return False

    # ==========================================================
    # PROFILE STATUS
    # ==========================================================

    def is_enrolled(
        self,
    ) -> bool:

        return self.profile_path.exists()

    # ==========================================================
    # DELETE PROFILE
    # ==========================================================

    def delete_profile(
        self,
    ) -> bool:

        try:

            if self.profile_path.exists():

                self.profile_path.unlink()

                self.last_similarity = None

                self.logger.info(
                    "Voice profile deleted."
                )

                return True

            return False

        except Exception as exc:

            self.logger.exception(
                "Failed to delete voice profile: %s",
                exc,
            )

            return False