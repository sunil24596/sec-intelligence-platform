"""
utils/helpers.py
----------------
Shared utility functions used across all modules.
"""

import time
import re
from datetime import datetime, date
from typing import Optional
from functools import wraps

from utils.logger import logger
from config.settings import EDGAR_RATE_LIMIT_DELAY


# ─── Rate Limiter ─────────────────────────────────────────────────────────────
def rate_limited(func):
    """
    Decorator to enforce SEC EDGAR rate limit (max 10 req/sec).
    Adds a small delay after every decorated function call.
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)
        time.sleep(EDGAR_RATE_LIMIT_DELAY)
        return result
    return wrapper


# ─── Retry with Backoff ────────────────────────────────────────────────────────
def retry(max_attempts: int = 3, backoff_seconds: float = 2.0):
    """
    Decorator for retrying failed network calls with exponential backoff.

    Example:
        @retry(max_attempts=3, backoff_seconds=2.0)
        def fetch_filing(url):
            ...
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    wait = backoff_seconds * attempt
                    logger.warning(
                        "Attempt {}/{} failed for {}: {}. Retrying in {}s...",
                        attempt, max_attempts, func.__name__, e, wait
                    )
                    if attempt == max_attempts:
                        logger.error("All {} attempts failed for {}", max_attempts, func.__name__)
                        raise
                    time.sleep(wait)
        return wrapper
    return decorator


# ─── CIK Formatting ───────────────────────────────────────────────────────────
def format_cik(cik: str | int) -> str:
    """
    Pad CIK to 10 digits as required by SEC EDGAR API.

    Example:
        format_cik(12345) → "0000012345"
        format_cik("12345") → "0000012345"
    """
    return str(cik).strip().zfill(10)


def clean_cik(cik: str) -> str:
    """Remove leading zeros from CIK for display."""
    return str(int(cik))


# ─── Date Utilities ───────────────────────────────────────────────────────────
def parse_filing_date(date_str: str) -> Optional[date]:
    """
    Parse common SEC date formats.

    Handles:
        "2024-03-31"
        "20240331"
        "03/31/2024"
    """
    formats = ["%Y-%m-%d", "%Y%m%d", "%m/%d/%Y"]
    for fmt in formats:
        try:
            return datetime.strptime(date_str.strip(), fmt).date()
        except (ValueError, AttributeError):
            continue
    logger.warning("Could not parse date: {}", date_str)
    return None


def quarter_from_date(d: date) -> str:
    """
    Return the fiscal quarter label for a given date.

    Example:
        quarter_from_date(date(2024, 3, 31)) → "Q1-2024"
    """
    q = (d.month - 1) // 3 + 1
    return f"Q{q}-{d.year}"


# ─── Value Formatting ─────────────────────────────────────────────────────────
def format_currency(value: float) -> str:
    """Format large numbers in a readable way (e.g., $1.25B, $340M)."""
    abs_val = abs(value)
    if abs_val >= 1_000_000_000:
        return f"${value / 1_000_000_000:.2f}B"
    elif abs_val >= 1_000_000:
        return f"${value / 1_000_000:.2f}M"
    elif abs_val >= 1_000:
        return f"${value / 1_000:.1f}K"
    return f"${value:.2f}"


def clean_company_name(name: str) -> str:
    """Normalize company names from SEC filings."""
    if not name:
        return ""
    # Remove common suffixes and clean whitespace
    name = re.sub(r'\s+', ' ', name.strip())
    name = name.upper()
    return name
