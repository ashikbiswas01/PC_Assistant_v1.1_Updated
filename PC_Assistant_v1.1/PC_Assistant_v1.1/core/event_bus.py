from __future__ import annotations

import threading
from collections import defaultdict
from typing import Any, Callable, DefaultDict


EventCallback = Callable[..., None]


class EventBus:
    """
    Thread-safe event bus for JARVIS.

    Allows independent components such as:
        - JARVIS Core
        - Realtime Voice
        - Groq AI
        - Dashboard
        - Memory
        - Logger

    to communicate without tightly coupling each other.
    """

    def __init__(self) -> None:
        self._listeners: DefaultDict[
            str,
            list[EventCallback],
        ] = defaultdict(list)

        self._lock = threading.RLock()

    # ==========================================================
    # SUBSCRIBE
    # ==========================================================

    def subscribe(
        self,
        event_name: str,
        callback: EventCallback,
    ) -> None:

        if not event_name:
            raise ValueError(
                "event_name cannot be empty"
            )

        if not callable(callback):
            raise TypeError(
                "callback must be callable"
            )

        event_name = event_name.upper().strip()

        with self._lock:

            if callback not in self._listeners[event_name]:
                self._listeners[event_name].append(
                    callback
                )

    # ==========================================================
    # UNSUBSCRIBE
    # ==========================================================

    def unsubscribe(
        self,
        event_name: str,
        callback: EventCallback,
    ) -> None:

        event_name = event_name.upper().strip()

        with self._lock:

            listeners = self._listeners.get(
                event_name
            )

            if not listeners:
                return

            try:
                listeners.remove(callback)
            except ValueError:
                pass

            if not listeners:
                self._listeners.pop(
                    event_name,
                    None,
                )

    # ==========================================================
    # EMIT
    # ==========================================================

    def emit(
        self,
        event_name: str,
        **payload: Any,
    ) -> None:

        event_name = event_name.upper().strip()

        with self._lock:
            callbacks = list(
                self._listeners.get(
                    event_name,
                    [],
                )
            )

        for callback in callbacks:

            try:
                callback(**payload)

            except Exception:
                # A broken listener must never
                # crash the JARVIS event system.
                continue

    # ==========================================================
    # CLEAR
    # ==========================================================

    def clear(
        self,
        event_name: str | None = None,
    ) -> None:

        with self._lock:

            if event_name is None:
                self._listeners.clear()
                return

            self._listeners.pop(
                event_name.upper().strip(),
                None,
            )

    # ==========================================================
    # HAS LISTENERS
    # ==========================================================

    def has_listeners(
        self,
        event_name: str,
    ) -> bool:

        event_name = event_name.upper().strip()

        with self._lock:
            return bool(
                self._listeners.get(
                    event_name
                )
            )


# Global EventBus instance
event_bus = EventBus()