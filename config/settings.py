"""
config/settings.py
------------------
Central configuration loader.
Reads from .env file using python-dotenv.
All modules import from here — never use os.getenv() directly elsewhere.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from project root
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


# ─── Database ───────────────────────────────────────────────────────────────
DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "port":     int(os.getenv("DB_PORT", 3306)),
    "database": os.getenv("DB_NAME", "sec_intelligence"),
    "user":     os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
}

# ─── SEC EDGAR API ───────────────────────────────────────────────────────────
EDGAR_BASE_URL   = os.getenv("EDGAR_BASE_URL", "https://data.sec.gov")
EDGAR_USER_AGENT = os.getenv("EDGAR_USER_AGENT", "SEC-Intelligence-Platform admin@example.com")

# SEC requires a descriptive User-Agent; using a generic one causes 403 errors.
# Format: "CompanyName ContactEmail"   (SEC policy requirement)
EDGAR_HEADERS = {
    "User-Agent": EDGAR_USER_AGENT,
    "Accept-Encoding": "gzip, deflate",
    "Host": "data.sec.gov",
}

# Rate limit: SEC allows max 10 requests/second
EDGAR_RATE_LIMIT_DELAY = 0.15   # seconds between requests

# ─── Paths ───────────────────────────────────────────────────────────────────
OUTPUT_DIR   = BASE_DIR / os.getenv("OUTPUT_DIR", "output")
EXCEL_DIR    = OUTPUT_DIR / "excel"
LOG_DIR      = BASE_DIR / "logs"

# Auto-create output directories
for _dir in [OUTPUT_DIR, EXCEL_DIR, LOG_DIR]:
    _dir.mkdir(parents=True, exist_ok=True)

# ─── Logging ─────────────────────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# ─── Business Logic Constants ────────────────────────────────────────────────
# 13D is filed when ownership crosses 5% with activist intent
ACTIVIST_THRESHOLD_PCT = 5.0

# 13G is passive; 13D is active (activist). A flip is a key signal.
PASSIVE_TO_ACTIVE_SIGNAL = "13G_TO_13D_FLIP"

# Consensus buy: N or more funds increased a position in the same quarter
CONSENSUS_MIN_FUNDS = 5

# Form types we track
TRACKED_FORM_TYPES = ["13F-HR", "13G", "13D", "SC 13G", "SC 13D"]
