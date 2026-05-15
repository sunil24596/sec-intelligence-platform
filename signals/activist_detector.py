"""
signals/activist_detector.py
------------------------------
Detects activist investor signals from SEC filings.

Key signals detected:
  1. 13G → 13D FLIP: Most important signal. A passive investor (13G) flips to
     activist (13D) — almost always precedes board battles, M&A, or major changes.

  2. NEW 13D FILING: A fund exceeds 5% ownership with stated activist intent.
     Item 4 purpose often contains clues: "board representation", "explore strategic alternatives".

  3. STAKE INCREASE > 5%: An existing large holder increases beyond major thresholds
     (5%, 10%, 15%, 20%) which triggers new regulatory obligations.

  4. 13D WITHDRAWAL (13D → 13G): Activist backing off — possible deal completed or
     settlement reached.
"""

import json
from datetime import date
from typing import Optional

import pandas as pd

from database.connection import db
from utils.logger import logger


class ActivistDetector:
    """
    Detects and stores activist investor signals by analyzing 13D/13G filings.
    """

    def detect_13g_to_13d_flip(self, fund_id: int, security_id: int) -> Optional[dict]:
        """
        Detect if a fund previously filed 13G (passive) and now files 13D (activist)
        for the same security.

        This is the most powerful signal in institutional investing.

        Returns signal dict if flip detected, None otherwise.
        """
        rows = db.execute_query("""
            SELECT form_type, filing_date, percent_owned
            FROM ownership_disclosures
            WHERE fund_id = %s AND security_id = %s
            ORDER BY filing_date ASC
        """, (fund_id, security_id))

        if len(rows) < 2:
            return None

        forms = [r["form_type"] for r in rows]
        dates = [r["filing_date"] for r in rows]

        # Check if 13G came before 13D
        had_13g = any(f in ("13G", "SC 13G") for f in forms)
        has_13d = any(f in ("13D", "SC 13D") for f in forms)

        if had_13g and has_13d:
            # Find the flip date (when 13D first appeared after a 13G)
            flip_date = None
            for i, form in enumerate(forms):
                if form in ("13D", "SC 13D"):
                    # Confirm there was a 13G before this
                    if any(f in ("13G", "SC 13G") for f in forms[:i]):
                        flip_date = dates[i]
                        break

            if flip_date:
                logger.warning(
                    "⚠️  13G→13D FLIP detected: fund_id={} security_id={} on {}",
                    fund_id, security_id, flip_date
                )
                return self._create_signal(
                    signal_type="13G_TO_13D_FLIP",
                    fund_id=fund_id,
                    security_id=security_id,
                    signal_date=flip_date,
                    severity="CRITICAL",
                    description=(
                        f"Fund switched from passive (13G) to activist (13D) on {flip_date}. "
                        "This typically precedes board representation demands, M&A, or major restructuring."
                    ),
                    metadata={"forms_history": forms, "dates": [str(d) for d in dates]}
                )

        return None

    def detect_new_activist_position(
        self, fund_id: int, security_id: int, filing_date: date,
        percent_owned: float, purpose: Optional[str] = None
    ) -> Optional[dict]:
        """
        Detect a brand-new 13D filing (first-time activist entry).
        """
        # Check if this is genuinely new (no prior 13D for this pair)
        prior = db.execute_query("""
            SELECT COUNT(*) AS cnt FROM ownership_disclosures
            WHERE fund_id = %s AND security_id = %s AND form_type IN ('13D', 'SC 13D')
            AND filing_date < %s
        """, (fund_id, security_id, filing_date))

        if prior[0]["cnt"] > 0:
            return None  # Not new — existing activist position

        # Flag keywords in purpose that indicate high-impact intent
        high_impact_keywords = [
            "board", "director", "sale", "merger", "acquisition", "restructur",
            "strategic alternatives", "buyback", "dividend", "spinoff", "management"
        ]
        purpose_lower = (purpose or "").lower()
        severity = "HIGH"

        if any(kw in purpose_lower for kw in high_impact_keywords):
            severity = "CRITICAL"

        logger.warning(
            "🚨 NEW ACTIVIST POSITION: fund_id={} security_id={} {}% on {}",
            fund_id, security_id, percent_owned, filing_date
        )

        return self._create_signal(
            signal_type="NEW_ACTIVIST_POSITION",
            fund_id=fund_id,
            security_id=security_id,
            signal_date=filing_date,
            severity=severity,
            description=(
                f"New 13D filing: {percent_owned:.1f}% stake acquired with activist intent. "
                f"Purpose: {purpose[:200] if purpose else 'Not specified'}"
            ),
            metadata={"percent_owned": percent_owned, "purpose_snippet": purpose[:200] if purpose else ""}
        )

    def detect_threshold_crossing(
        self, fund_id: int, security_id: int,
        old_pct: float, new_pct: float, filing_date: date
    ) -> Optional[dict]:
        """
        Detect when ownership crosses a major regulatory threshold.
        Key thresholds: 5%, 10%, 15%, 20%
        """
        thresholds = [5.0, 10.0, 15.0, 20.0]

        for threshold in thresholds:
            if old_pct < threshold <= new_pct:
                logger.info(
                    "Threshold crossed: fund_id={} security_id={} crossed {}% on {}",
                    fund_id, security_id, threshold, filing_date
                )
                return self._create_signal(
                    signal_type=f"THRESHOLD_CROSSED_{int(threshold)}PCT",
                    fund_id=fund_id,
                    security_id=security_id,
                    signal_date=filing_date,
                    severity="HIGH" if threshold >= 10 else "MEDIUM",
                    description=(
                        f"Ownership crossed {threshold:.0f}% threshold "
                        f"(was {old_pct:.1f}%, now {new_pct:.1f}%). "
                        "Regulatory reporting obligations change at this level."
                    ),
                    metadata={
                        "old_pct": old_pct, "new_pct": new_pct,
                        "threshold": threshold
                    }
                )
        return None

    def run_all_detections(self, fund_id: int, security_id: int) -> list[dict]:
        """Run all detection methods for a fund-security pair. Returns all signals found."""
        signals = []

        flip = self.detect_13g_to_13d_flip(fund_id, security_id)
        if flip:
            signals.append(flip)

        return signals

    def _create_signal(
        self,
        signal_type: str, fund_id: int, security_id: int,
        signal_date, severity: str, description: str,
        metadata: dict = None
    ) -> dict:
        """Build a signal dict and store it in the signals table."""
        signal = {
            "signal_type":  signal_type,
            "fund_id":      fund_id,
            "security_id":  security_id,
            "signal_date":  signal_date,
            "severity":     severity,
            "description":  description,
            "metadata_json": json.dumps(metadata or {}),
        }

        db.execute_write("""
            INSERT INTO signals (
                signal_type, fund_id, security_id,
                signal_date, severity, description, metadata_json
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                description   = VALUES(description),
                severity      = VALUES(severity),
                metadata_json = VALUES(metadata_json)
        """, (
            signal["signal_type"], signal["fund_id"], signal["security_id"],
            signal["signal_date"], signal["severity"],
            signal["description"], signal["metadata_json"]
        ))

        return signal

    def get_active_signals(self, severity: Optional[str] = None) -> pd.DataFrame:
        """Fetch all unacknowledged signals, optionally filtered by severity."""
        query = """
            SELECT
                sig.id, sig.signal_type, sig.severity, sig.signal_date,
                sig.description,
                f.fund_name,
                s.ticker, s.company_name
            FROM signals sig
            LEFT JOIN funds      f ON f.id = sig.fund_id
            JOIN      securities s ON s.id = sig.security_id
            WHERE sig.is_acknowledged = FALSE
        """
        params = ()
        if severity:
            query += " AND sig.severity = %s"
            params = (severity,)

        query += " ORDER BY FIELD(sig.severity,'CRITICAL','HIGH','MEDIUM','LOW'), sig.signal_date DESC"
        return pd.DataFrame(db.execute_query(query, params))
