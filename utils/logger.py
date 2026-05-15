"""
utils/logger.py
---------------
Centralized logging setup using loguru.
Import `logger` from this module in every other file.

Usage:
    from utils.logger import logger
    logger.info("Fetching filings for CIK: {}", cik)
    logger.error("Failed to parse filing: {}", e)
"""

import sys
from loguru import logger
from config.settings import LOG_LEVEL, LOG_DIR

# Remove default handler
logger.remove()

# Console handler — colorized, human-readable
logger.add(
    sys.stdout,
    level=LOG_LEVEL,
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
           "<level>{level: <8}</level> | "
           "<cyan>{name}</cyan>:<cyan>{line}</cyan> — "
           "<level>{message}</level>",
    colorize=True,
)

# File handler — structured, rotates daily, keeps 30 days
logger.add(
    LOG_DIR / "sec_platform_{time:YYYY-MM-DD}.log",
    level="DEBUG",
    format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{line} — {message}",
    rotation="00:00",    # New file every midnight
    retention="30 days", # Keep last 30 days
    compression="zip",
)

# Export
__all__ = ["logger"]
