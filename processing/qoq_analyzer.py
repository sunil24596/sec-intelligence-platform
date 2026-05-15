"""
processing/qoq_analyzer.py
---------------------------
Quarter-over-Quarter (QoQ) change analysis.

For each fund, after ingesting a new quarter's 13F holdings, this module:
  1. Compares current quarter positions vs previous quarter
  2. Classifies each change: NEW_POSITION, INCREASED, DECREASED, CLOSED, UNCHANGED
  3. Stores results in qoq_changes table
  4. Flags high-conviction moves (>25% increase, new >5% positions)
"""

import pandas as pd
from typing import Optional

from database.connection import db
from utils.logger import logger


class QoQAnalyzer:
    """
    Computes and stores quarter-over-quarter holding changes.
    """

    def analyze(self, fund_id: int, current_quarter: str) -> pd.DataFrame:
        """
        Main entry point. Run after a new quarter's 13F is ingested.

        Args:
            fund_id:          Fund to analyze
            current_quarter:  New quarter just ingested (e.g. "Q1-2024")

        Returns:
            DataFrame of all changes for this fund/quarter
        """
        previous_quarter = self._get_previous_quarter(current_quarter)

        logger.info(
            "Running QoQ analysis for fund_id={}: {} vs {}",
            fund_id, current_quarter, previous_quarter
        )

        current_df  = self._load_holdings(fund_id, current_quarter)
        previous_df = self._load_holdings(fund_id, previous_quarter) if previous_quarter else pd.DataFrame()

        if current_df.empty:
            logger.warning("No current holdings found for fund_id={} quarter={}", fund_id, current_quarter)
            return pd.DataFrame()

        changes_df = self._compute_changes(current_df, previous_df, current_quarter, previous_quarter)
        self._store_changes(changes_df, fund_id, current_quarter, previous_quarter)

        logger.info(
            "QoQ complete for fund_id={} {}: {} changes ({} new, {} closed, {} increased, {} decreased)",
            fund_id, current_quarter,
            len(changes_df),
            len(changes_df[changes_df.change_type == "NEW_POSITION"]),
            len(changes_df[changes_df.change_type == "CLOSED"]),
            len(changes_df[changes_df.change_type == "INCREASED"]),
            len(changes_df[changes_df.change_type == "DECREASED"]),
        )
        return changes_df

    def _load_holdings(self, fund_id: int, quarter: str) -> pd.DataFrame:
        """Load holdings for a specific fund/quarter from DB."""
        rows = db.execute_query("""
            SELECT
                h.security_id,
                s.ticker,
                s.company_name,
                h.shares_held,
                h.market_value
            FROM holdings h
            JOIN securities s ON s.id = h.security_id
            WHERE h.fund_id = %s AND h.quarter = %s
        """, (fund_id, quarter))
        return pd.DataFrame(rows)

    def _compute_changes(
        self,
        current:  pd.DataFrame,
        previous: pd.DataFrame,
        current_q: str,
        previous_q: Optional[str]
    ) -> pd.DataFrame:
        """
        Merge current and previous holdings and compute change metrics.
        """
        if previous.empty:
            # First quarter ingested — all positions are "NEW"
            current = current.copy()
            current["change_type"]      = "NEW_POSITION"
            current["shares_previous"]  = 0
            current["value_previous"]   = 0
            current["shares_delta"]     = current["shares_held"]
            current["value_delta"]      = current["market_value"]
            current["shares_pct_change"] = None
            current["current_quarter"]  = current_q
            current["previous_quarter"] = previous_q
            return current.rename(columns={
                "shares_held":    "shares_current",
                "market_value":   "value_current",
            })

        # Merge on security_id with outer join to catch new and closed
        merged = pd.merge(
            current.rename(columns={"shares_held": "shares_current", "market_value": "value_current"}),
            previous.rename(columns={"shares_held": "shares_previous", "market_value": "value_previous"})[
                ["security_id", "shares_previous", "value_previous"]
            ],
            on="security_id",
            how="outer"
        ).fillna(0)

        # Ensure numeric types
        for col in ["shares_current", "shares_previous", "value_current", "value_previous"]:
            merged[col] = merged[col].astype(float)

        # Deltas
        merged["shares_delta"] = merged["shares_current"] - merged["shares_previous"]
        merged["value_delta"]  = merged["value_current"]  - merged["value_previous"]

        # Percent change (avoid division by zero)
        merged["shares_pct_change"] = merged.apply(
            lambda r: round(r.shares_delta / r.shares_previous * 100, 2)
            if r.shares_previous > 0 else None,
            axis=1
        )

        # Classify change type
        merged["change_type"] = merged.apply(self._classify_change, axis=1)
        merged["current_quarter"]  = current_q
        merged["previous_quarter"] = previous_q

        return merged

    @staticmethod
    def _classify_change(row) -> str:
        """Classify a single position change."""
        curr = row["shares_current"]
        prev = row["shares_previous"]

        if prev == 0 and curr > 0:
            return "NEW_POSITION"
        if curr == 0 and prev > 0:
            return "CLOSED"
        if curr > prev:
            return "INCREASED"
        if curr < prev:
            return "DECREASED"
        return "UNCHANGED"

    def _store_changes(
        self, df: pd.DataFrame,
        fund_id: int, current_q: str, previous_q: Optional[str]
    ):
        """Bulk insert QoQ changes into qoq_changes table."""
        if df.empty:
            return

        rows = []
        for _, r in df.iterrows():
            rows.append((
                fund_id,
                int(r["security_id"]),
                current_q,
                previous_q,
                int(r.get("shares_current", 0)),
                int(r.get("shares_previous", 0)),
                int(r.get("shares_delta", 0)),
                float(r["shares_pct_change"]) if r["shares_pct_change"] is not None else None,
                int(r.get("value_current", 0)),
                int(r.get("value_previous", 0)),
                int(r.get("value_delta", 0)),
                r["change_type"],
            ))

        query = """
            INSERT INTO qoq_changes (
                fund_id, security_id, current_quarter, previous_quarter,
                shares_current, shares_previous, shares_delta, shares_pct_change,
                value_current, value_previous, value_delta, change_type
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
                shares_current   = VALUES(shares_current),
                shares_delta     = VALUES(shares_delta),
                shares_pct_change = VALUES(shares_pct_change),
                value_current    = VALUES(value_current),
                value_delta      = VALUES(value_delta),
                change_type      = VALUES(change_type)
        """
        db.execute_many(query, rows)

    def get_high_conviction_moves(
        self, fund_id: int, quarter: str, min_pct_increase: float = 25.0
    ) -> pd.DataFrame:
        """
        Return positions where a fund significantly increased allocation.
        These are "high conviction" bets — a key signal for investors.

        Args:
            fund_id:             Fund to analyze
            quarter:             Quarter to check
            min_pct_increase:    Minimum % increase to qualify (default 25%)
        """
        rows = db.execute_query("""
            SELECT
                s.ticker, s.company_name,
                q.shares_previous, q.shares_current, q.shares_delta,
                q.shares_pct_change, q.value_current,
                q.change_type
            FROM qoq_changes q
            JOIN securities s ON s.id = q.security_id
            WHERE q.fund_id = %s
              AND q.current_quarter = %s
              AND (
                  q.change_type = 'NEW_POSITION'
                  OR (q.change_type = 'INCREASED' AND q.shares_pct_change >= %s)
              )
            ORDER BY q.shares_pct_change DESC
        """, (fund_id, quarter, min_pct_increase))

        return pd.DataFrame(rows)

    @staticmethod
    def _get_previous_quarter(quarter: str) -> Optional[str]:
        """
        Compute the prior quarter label.
        Example: "Q1-2024" → "Q4-2023"
                 "Q3-2024" → "Q2-2024"
        """
        try:
            q_num, year = int(quarter[1]), int(quarter[3:])
            if q_num == 1:
                return f"Q4-{year - 1}"
            return f"Q{q_num - 1}-{year}"
        except (ValueError, IndexError):
            return None
