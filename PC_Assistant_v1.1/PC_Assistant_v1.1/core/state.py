from __future__ import annotations

from enum import Enum
from threading import RLock
from typing import Any, Optional


# ============================================================
# JARVIS STATES
# ============================================================


class JarvisState(Enum):
    """
    Represents the current operating state of JARVIS.

    State flow:

        LOCKED
            ↓
        READY
            ↓
        LISTENING
            ↓
        PROCESSING
            ↓
        SPEAKING
            ↓
        READY

    STOPPING and SHUTDOWN are terminal/control states.
    """

    # JARVIS is waiting for authentication.
    LOCKED = "locked"

    # Authentication successful.
    # JARVIS can accept commands.
    READY = "ready"

    # JARVIS is listening to the user.
    LISTENING = "listening"

    # JARVIS is processing a command or AI request.
    PROCESSING = "processing"

    # JARVIS is speaking to the user.
    SPEAKING = "speaking"

    # JARVIS is stopping an active task.
    STOPPING = "stopping"

    # JARVIS application is shutting down.
    SHUTDOWN = "shutdown"


# ============================================================
# STATE MANAGER
# ============================================================


class StateManager:
    """
    Central runtime state manager for JARVIS.

    Responsibilities
    ----------------
    - Maintain JARVIS operating state.
    - Maintain authentication status.
    - Track wake-word detection.
    - Track current command/task.
    - Track pending confirmation requests.
    - Provide safe state transitions.
    - Prevent command processing while locked.
    - Provide a stable API for core, command router,
      voice layer and dashboard.

    IMPORTANT
    ---------
    Authentication itself is NOT decided here.

    VoiceVerifier / SecurityManager remain responsible for
    authentication decisions.

    StateManager only records the result supplied by the
    security layer.
    """

    def __init__(self) -> None:
        """
        Initialize JARVIS in a locked and unauthenticated state.
        """

        self._lock = RLock()

        # ----------------------------------------------------
        # Primary operating state
        # ----------------------------------------------------

        self._state = JarvisState.LOCKED

        # ----------------------------------------------------
        # Security/session state
        # ----------------------------------------------------

        self._authenticated = False
        self._wake_word_detected = False

        # ----------------------------------------------------
        # Current command/task information
        # ----------------------------------------------------

        self._current_command: Optional[str] = None
        self._active_task: Optional[str] = None

        # ----------------------------------------------------
        # Confirmation state
        # ----------------------------------------------------

        self._pending_confirmation: Optional[str] = None
        self._pending_action: Optional[str] = None
        self._pending_data: dict[str, Any] = {}

    # ========================================================
    # CURRENT STATE
    # ========================================================

    @property
    def state(self) -> JarvisState:
        """
        Return the current JARVIS state.
        """

        with self._lock:
            return self._state

    @property
    def state_value(self) -> str:
        """
        Return the current state as a string.
        """

        with self._lock:
            return self._state.value

    # ========================================================
    # SET STATE
    # ========================================================

    def set_state(self, new_state: JarvisState) -> bool:
        """
        Change the current JARVIS state.

        Returns
        -------
        bool
            True when the state was changed successfully.

        Raises
        ------
        ValueError
            If new_state is not a JarvisState.
        """

        if not isinstance(new_state, JarvisState):
            raise ValueError("Invalid JARVIS state.")

        with self._lock:
            self._state = new_state

            # A shutdown state always invalidates the active
            # authenticated session.
            if new_state == JarvisState.SHUTDOWN:
                self._authenticated = False
                self._wake_word_detected = False

        return True

    # ========================================================
    # LOCK
    # ========================================================

    def lock(self) -> None:
        """
        Lock the JARVIS command system.

        Locking also clears authentication and active
        command/session information.
        """

        with self._lock:
            self._authenticated = False
            self._wake_word_detected = False

            self._current_command = None
            self._active_task = None

            self.clear_confirmation()

            self._state = JarvisState.LOCKED

    # ========================================================
    # UNLOCK / AUTHENTICATION
    # ========================================================

    def unlock(self) -> bool:
        """
        Mark JARVIS as authenticated and ready.

        IMPORTANT:
        This method does not perform authentication.

        VoiceVerifier/SecurityManager must make the actual
        authentication decision first.
        """

        with self._lock:
            if self._state == JarvisState.SHUTDOWN:
                return False

            self._authenticated = True
            self._state = JarvisState.READY

        return True

    def set_authenticated(self, authenticated: bool) -> bool:
        """
        Record an authentication result.

        This method only records the result.
        It does not calculate or verify authentication.
        """

        with self._lock:
            if self._state == JarvisState.SHUTDOWN:
                return False

            self._authenticated = bool(authenticated)

            if authenticated:
                self._state = JarvisState.READY
            else:
                self._state = JarvisState.LOCKED

        return True

    def is_authenticated(self) -> bool:
        """
        Return whether the current JARVIS session is authenticated.
        """

        with self._lock:
            return self._authenticated

    # ========================================================
    # WAKE WORD
    # ========================================================

    def set_wake_word_detected(self, detected: bool = True) -> None:
        """
        Record whether the wake word was detected.

        Wake-word detection itself is handled by the voice layer.
        """

        with self._lock:
            self._wake_word_detected = bool(detected)

    def wake_word_detected(self) -> bool:
        """
        Return whether the wake word has been detected.
        """

        with self._lock:
            return self._wake_word_detected

    def clear_wake_word(self) -> None:
        """
        Clear the wake-word detection flag.
        """

        with self._lock:
            self._wake_word_detected = False

    # ========================================================
    # LISTENING
    # ========================================================

    def start_listening(self) -> bool:
        """
        Set JARVIS to listening mode.

        JARVIS cannot listen for commands while locked,
        shutting down or stopping.
        """

        with self._lock:
            if not self._authenticated:
                return False

            if self._state in {
                JarvisState.SHUTDOWN,
                JarvisState.STOPPING,
            }:
                return False

            self._state = JarvisState.LISTENING

        return True

    # ========================================================
    # PROCESSING
    # ========================================================

    def start_processing(
        self,
        command: Optional[str] = None,
    ) -> bool:
        """
        Set JARVIS to processing mode.

        Optionally stores the command currently being processed.
        """

        with self._lock:
            if not self._authenticated:
                return False

            if self._state in {
                JarvisState.LOCKED,
                JarvisState.SHUTDOWN,
                JarvisState.STOPPING,
            }:
                return False

            if command is not None:
                self._current_command = str(command).strip() or None

            self._state = JarvisState.PROCESSING

        return True

    # ========================================================
    # SPEAKING
    # ========================================================

    def start_speaking(self) -> bool:
        """
        Set JARVIS to speaking mode.
        """

        with self._lock:
            if not self._authenticated:
                return False

            if self._state in {
                JarvisState.LOCKED,
                JarvisState.SHUTDOWN,
                JarvisState.STOPPING,
            }:
                return False

            self._state = JarvisState.SPEAKING

        return True

    # ========================================================
    # STOPPING
    # ========================================================

    def start_stopping(self) -> bool:
        """
        Put JARVIS into stopping mode.

        Returns False if JARVIS is already shut down.
        """

        with self._lock:
            if self._state == JarvisState.SHUTDOWN:
                return False

            self._state = JarvisState.STOPPING

        return True

    # ========================================================
    # READY
    # ========================================================

    def set_ready(self) -> bool:
        """
        Return JARVIS to the normal ready state.
        """

        with self._lock:
            if not self._authenticated:
                return False

            if self._state == JarvisState.SHUTDOWN:
                return False

            self._state = JarvisState.READY

        return True

    # ========================================================
    # SHUTDOWN
    # ========================================================

    def shutdown(self) -> bool:
        """
        Put JARVIS into shutdown state.

        Authentication/session information is cleared.
        """

        with self._lock:
            self._authenticated = False
            self._wake_word_detected = False

            self._current_command = None
            self._active_task = None

            self.clear_confirmation()

            self._state = JarvisState.SHUTDOWN

        return True

    # ========================================================
    # CURRENT COMMAND
    # ========================================================

    def set_current_command(
        self,
        command: Optional[str],
    ) -> None:
        """
        Store the command currently being processed.
        """

        with self._lock:
            value = str(command or "").strip()
            self._current_command = value or None

    def get_current_command(self) -> Optional[str]:
        """
        Return the current command.
        """

        with self._lock:
            return self._current_command

    def clear_current_command(self) -> None:
        """
        Clear the current command.
        """

        with self._lock:
            self._current_command = None

    # ========================================================
    # ACTIVE TASK
    # ========================================================

    def set_active_task(
        self,
        task: Optional[str],
    ) -> None:
        """
        Store the currently active task.
        """

        with self._lock:
            value = str(task or "").strip()
            self._active_task = value or None

    def get_active_task(self) -> Optional[str]:
        """
        Return the currently active task.
        """

        with self._lock:
            return self._active_task

    def clear_active_task(self) -> None:
        """
        Clear the active task.
        """

        with self._lock:
            self._active_task = None

    # ========================================================
    # CONFIRMATION
    # ========================================================

    def set_confirmation(
        self,
        action: str,
        message: Optional[str] = None,
        data: Optional[dict[str, Any]] = None,
    ) -> None:
        """
        Store a pending confirmation request.

        Used for confirmation-aware operations such as:

            shutdown
            restart
            sleep
            sign out

        The StateManager does not approve the action.
        It only stores the pending request.
        """

        with self._lock:
            self._pending_action = str(action or "").strip() or None
            self._pending_confirmation = (
                str(message).strip()
                if message is not None
                else None
            )
            self._pending_data = dict(data or {})

    def has_pending_confirmation(self) -> bool:
        """
        Return whether a confirmation request is pending.
        """

        with self._lock:
            return self._pending_action is not None

    def get_pending_confirmation(self) -> Optional[str]:
        """
        Return the pending confirmation message.
        """

        with self._lock:
            return self._pending_confirmation

    def get_pending_action(self) -> Optional[str]:
        """
        Return the pending action name.
        """

        with self._lock:
            return self._pending_action

    def get_pending_data(self) -> dict[str, Any]:
        """
        Return a copy of pending confirmation data.
        """

        with self._lock:
            return dict(self._pending_data)

    def clear_confirmation(self) -> None:
        """
        Clear all pending confirmation information.
        """

        with self._lock:
            self._pending_confirmation = None
            self._pending_action = None
            self._pending_data = {}

    # ========================================================
    # STATE CHECKS
    # ========================================================

    def is_locked(self) -> bool:
        """
        Check whether JARVIS is locked.
        """

        with self._lock:
            return self._state == JarvisState.LOCKED

    def is_ready(self) -> bool:
        """
        Check whether JARVIS is ready.
        """

        with self._lock:
            return self._state == JarvisState.READY

    def is_listening(self) -> bool:
        """
        Check whether JARVIS is listening.
        """

        with self._lock:
            return self._state == JarvisState.LISTENING

    def is_processing(self) -> bool:
        """
        Check whether JARVIS is processing.
        """

        with self._lock:
            return self._state == JarvisState.PROCESSING

    def is_speaking(self) -> bool:
        """
        Check whether JARVIS is speaking.
        """

        with self._lock:
            return self._state == JarvisState.SPEAKING

    def is_stopping(self) -> bool:
        """
        Check whether JARVIS is stopping.
        """

        with self._lock:
            return self._state == JarvisState.STOPPING

    def is_shutdown(self) -> bool:
        """
        Check whether JARVIS is shutting down.
        """

        with self._lock:
            return self._state == JarvisState.SHUTDOWN

    # ========================================================
    # BUSY STATE
    # ========================================================

    def is_busy(self) -> bool:
        """
        Check whether JARVIS is currently busy.
        """

        with self._lock:
            return self._state in {
                JarvisState.PROCESSING,
                JarvisState.SPEAKING,
                JarvisState.STOPPING,
            }

    # ========================================================
    # COMMAND ACCEPTANCE
    # ========================================================

    def can_accept_command(self) -> bool:
        """
        Return whether JARVIS is currently allowed to accept
        a user command.

        Security boundary:
        Authentication must already be successful.
        """

        with self._lock:
            return (
                self._authenticated
                and self._state
                in {
                    JarvisState.READY,
                    JarvisState.LISTENING,
                }
            )

    # ========================================================
    # STATUS
    # ========================================================

    def get_status(self) -> str:
        """
        Return the current state as text.
        """

        with self._lock:
            return self._state.value

    def get_status_dict(self) -> dict[str, Any]:
        """
        Return a complete runtime status snapshot.

        Useful for:
            - dashboard
            - logs
            - debugging
            - controller status
        """

        with self._lock:
            return {
                "state": self._state.value,
                "authenticated": self._authenticated,
                "wake_word_detected": self._wake_word_detected,
                "current_command": self._current_command,
                "active_task": self._active_task,
                "pending_confirmation": (
                    self._pending_action is not None
                ),
                "pending_action": self._pending_action,
            }

    # ========================================================
    # RESET SESSION
    # ========================================================

    def reset_session(self) -> None:
        """
        Reset the active JARVIS session without shutting down
        the application.

        The result is the same secure baseline as LOCKED.
        """

        self.lock()