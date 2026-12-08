"""
JARVIS Instagram package.

Exposes InstagramController, the deterministic, real-browser Instagram
automation engine used by CommandRouter. Mirrors the YouTube package's
structure (see youtube/__init__.py) for consistency.
"""

from .instagram_controller import InstagramController

__all__ = ["InstagramController"]