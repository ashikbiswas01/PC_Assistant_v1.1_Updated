"""
JARVIS Logger
Central logging system for the entire application.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional


# ==========================================================
# LOG DIRECTORY
# ==========================================================

BASE_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = BASE_DIR / "logs"

LOG_DIR.mkdir(
    parents=True,
    exist_ok=True,
)

LOG_FILE = LOG_DIR / "jarvis.log"


# ==========================================================
# LOGGER FORMAT
# ==========================================================

LOG_FORMAT = (
    "[%(asctime)s] "
    "[%(levelname)s] "
    "%(name)s: "
    "%(message)s"
)

DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


# ==========================================================
# CREATE LOGGER
# ==========================================================

def create_logger(
    name: str = "JARVIS",
    level: int = logging.INFO,
) -> logging.Logger:

    logger = logging.getLogger(name)

    logger.setLevel(level)

    # Prevent duplicate handlers
    logger.propagate = False

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        LOG_FORMAT,
        datefmt=DATE_FORMAT,
    )

    # ------------------------------------------------------
    # Console Handler
    # ------------------------------------------------------

    console_handler = logging.StreamHandler()

    console_handler.setLevel(level)

    console_handler.setFormatter(
        formatter
    )

    # ------------------------------------------------------
    # File Handler
    # ------------------------------------------------------

    file_handler = logging.FileHandler(
        LOG_FILE,
        encoding="utf-8",
    )

    file_handler.setLevel(level)

    file_handler.setFormatter(
        formatter
    )

    # ------------------------------------------------------
    # Attach handlers
    # ------------------------------------------------------

    logger.addHandler(
        console_handler
    )

    logger.addHandler(
        file_handler
    )

    return logger


# ==========================================================
# GET LOGGER
# ==========================================================

def get_logger(
    name: str = "JARVIS",
) -> logging.Logger:
    """
    Return an existing JARVIS logger or create one.
    """

    return create_logger(name)


# ==========================================================
# DEFAULT LOGGER
# ==========================================================

logger = get_logger("JARVIS")