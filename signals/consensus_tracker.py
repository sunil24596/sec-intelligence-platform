"""
signals/consensus_tracker.py
------------------------------
Tracks consensus buying/selling across multiple funds.

Consensus Buy  = 5+ funds increased the same position in the same quarter.
                 High conviction signal — multiple smart money managers agree.

Consensus Sell = 5+ funds reduced or closed the same position.
                 Potential warning sign for the stock.
"""

import json
import pandas as pd
from typing import Optional

from database.connection import db
from config.settings import CONSENSUS_MIN_FUNDS
from utils.logger import logger


class ConsensusTracker:
    """
    Identifies consensus moves across multiple institutional investors.
    """

    def detect_consensus_buys(
        self, quarter: str, min_funds: int = CONSENSUS_MIN_FUNDS
    ) -> pd.DataFrame:
        """
        Find securities where >= min_funds funds INCREASED their position.

        Args:
            quarter:    Quarter to analyze e.g. "Q1-2024"
            min_funds:  Minimum number of funds required (default: 5)

        Returns:
            DataFrame with columns: ticker, company_name, fund_count, avg_pct_increase
        """
        rows = db.execute_query("""
            SELECT
                s.ticker,
                s.company_name,
                COUNT(DISTINCT q.fund_id)            AS fund_count,
                ROUND(AVG(q.shares_pct_change), 2)   AS avg_pct_increase,
                SUM(q.value_current)                 AS total_value_invested,
                GROUP_CONCAT(f.fund_name SEPARATOR ', ') AS buying_funds
            FROM qoq_changes q
            JOIN securities s ON s.id = q.security_id
            JOIN funds      f ON f.id = q.fund_id
            WHERE q.current_quarter = %s
              AND q.change_type IN ('INCREASED', 'NEW_POSITION')
            GROUP BY q.security_id, s.ticker, s.company_name
            HAVING COUNT(DISTINCT q.fund_id) >= %s
            ORDER BY fund_count DESC, total_value_invested DESC
        """, (quarter, min_funds))

        df = pd.DataFrame(rows)

        if not df.empty:
            logger.info(
                "Consensus buys in {}: {} securities bought by {}+ funds",
                quarter, len(df), min_funds
            )
            # Create and store signals for each consensus buy
            for _, row in df.iterrows():
                self._store_consensus_signal(
                    signal_type="CONSENSUS_BUY",
                    security_id=self._get_security_id(row["ticker"]),
                    quarter=quarter,
                    description=(
                        f"{row['fund_count']} institutional funds increased position in "
                        f"{row['company_name']} ({row['ticker']}) in {quarter}. "
                        f"Avg increase: {row['avg_pct_increase']:.1f}%"
                    ),
                    severity="HIGH" if row["fund_count"] >= 10 else "MEDIUM",
                    metadata={
                        "fund_count": int(row["fund_count"]),
                        "avg_pct_increase": float(row["avg_pct_increase"] or 0),
                        "buying_funds": row["buying_funds"]
                    }
                )

        return df

    def detect_consensus_sells(
        self, quarter: str, min_funds: int = CONSENSUS_MIN_FUNDS
    ) -> pd.DataFrame:
        """
        Find securities where >= min_funds funds DECREASED or CLOSED their position.
        """
        rows = db.execute_query("""
            SELECT
                s.ticker,
                s.company_name,
                COUNT(DISTINCT q.fund_id)           AS fund_count,
                ROUND(AVG(q.shares_pct_change), 2)  AS avg_pct_decrease,
                GROUP_CONCAT(f.fund_name SEPARATOR ', ') AS selling_funds
            FROM qoq_changes q
            JOIN securities s ON s.id = q.security_id
            JOIN funds      f ON f.id = q.fund_id
            WHERE q.current_quarter = %s
              AND q.change_type IN ('DECREASED', 'CLOSED')
            GROUP BY q.security_id, s.ticker, s.company_name
            HAVING COUNT(DISTINCT q.fund_id) >= %s
            ORDER BY fund_count DESC
        """, (quarter, min_funds))

        df = pd.DataFrame(rows)
        if not df.empty:
            logger.info(
                "Consensus sells in {}: {} securities sold by {}+ funds",
                quarter, len(df), min_funds
            )
        return df

    def get_most_popular_new_positions(
        self, quarter: str, top_n: int = 20
    ) -> pd.DataFrame:
        """
        Find securities that were newly added by the most funds in a quarter.
        These are "crowded new entries" — worth watching closely.
        """
        rows = db.execute_query("""
            SELECT
                s.ticker,
                s.company_name,
                COUNT(DISTINCT q.fund_id)       AS new_buyers,
                SUM(q.value_current)            AS total_new_value
            FROM qoq_changes q
            JOIN securities s ON s.id = q.security_id
            WHERE q.current_quarter = %s AND q.change_type = 'NEW_POSITION'
            GROUP BY q.security_id, s.ticker, s.company_name
            ORDER BY new_buyers DESC
            LIMIT %s
        """, (quarter, top_n))

        return pd.DataFrame(rows)

    def _store_consensus_signal(
        self, signal_type: str, security_id: Optional[int],
        quarter: str, description: str, severity: str, metadata: dict
    ):
        """Insert a consensus signal into the signals table."""
        if not security_id:
            return
        try:
            db.execute_write("""
                INSERT INTO signals (
                    signal_type, security_id, quarter,
                    signal_date, severity, description, metadata_json
                ) VALUES (%s, %s, %s, CURDATE(), %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    description   = VALUES(description),
                    metadata_json = VALUES(metadata_json)
            """, (
                signal_type, security_id, quarter,
                severity, description, json.dumps(metadata)
            ))
        except Exception as e:
            logger.error("Failed to store consensus signal: {}", e)

    def _get_security_id(self, ticker: Optional[str]) -> Optional[int]:
        """Look up security_id by ticker."""
        if not ticker:
            return None
        rows = db.execute_query(
            "SELECT id FROM securities WHERE ticker = %s LIMIT 1",
            (ticker,)
        )
        return rows[0]["id"] if rows else None
