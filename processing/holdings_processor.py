"""
processing/holdings_processor.py
----------------------------------
Processes raw parsed holdings data:
  1. Resolves / inserts securities (CUSIP → security_id)
  2. Bulk-inserts holdings into MySQL
  3. Computes portfolio-level aggregates

This is the core ETL (Extract-Transform-Load) module.
"""

import pandas as pd
from typing import Optional

from database.connection import db
from utils.logger import logger
from utils.helpers import quarter_from_date, parse_filing_date


class HoldingsProcessor:
    """
    Transforms parsed 13F holdings into database records.
    """

    def process_and_store(
        self,
        holdings: list[dict],
        filing_id: int,
        fund_id: int
    ) -> int:
        """
        Main entry point: take a list of parsed holdings and store them.

        Steps:
          1. Resolve CUSIP → security_id (insert if new)
          2. Bulk insert into holdings table
          3. Return count of stored rows

        Args:
            holdings:  Output from Parser13F.parse()
            filing_id: FK to filings table
            fund_id:   FK to funds table

        Returns:
            Number of holdings stored
        """
        if not holdings:
            logger.warning("No holdings to process for filing_id={}", filing_id)
            return 0

        # Step 1: Resolve security IDs
        enriched = self._resolve_securities(holdings)

        # Step 2: Prepare rows for bulk insert
        rows = [
            (
                filing_id,
                fund_id,
                h["security_id"],
                h["period_of_report"],
                h["quarter"],
                h["shares_held"],
                h["market_value"],
                h.get("investment_discretion", "SOLE"),
                h.get("voting_authority_sole", 0),
                h.get("voting_authority_shared", 0),
                h.get("voting_authority_none", 0),
            )
            for h in enriched
            if h.get("security_id")
        ]

        # Step 3: Bulk insert with duplicate handling
        query = """
            INSERT INTO holdings (
                filing_id, fund_id, security_id,
                period_of_report, quarter,
                shares_held, market_value, investment_discretion,
                voting_authority_sole, voting_authority_shared, voting_authority_none
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                shares_held   = VALUES(shares_held),
                market_value  = VALUES(market_value)
        """

        count = db.execute_many(query, rows)
        logger.info(
            "Stored {} holdings for filing_id={} fund_id={}",
            count, filing_id, fund_id
        )
        return count

    def _resolve_securities(self, holdings: list[dict]) -> list[dict]:
        """
        For each holding, look up or insert the security by CUSIP.
        Attaches security_id to each holding dict in-place.
        """
        # Build unique CUSIP list from this batch
        cusips = list({h["cusip"] for h in holdings if h.get("cusip")})
        if not cusips:
            return holdings

        # Fetch existing securities in one query (avoid N+1)
        placeholders = ",".join(["%s"] * len(cusips))
        existing = db.execute_query(
            f"SELECT id, cusip FROM securities WHERE cusip IN ({placeholders})",
            tuple(cusips)
        )
        cusip_to_id = {row["cusip"]: row["id"] for row in existing}

        # Insert new securities not yet in DB
        new_cusips = [c for c in cusips if c not in cusip_to_id]
        if new_cusips:
            # Find their names from the holdings list
            cusip_name_map = {
                h["cusip"]: h.get("company_name", "UNKNOWN")
                for h in holdings
                if h.get("cusip") in new_cusips
            }
            new_rows = [
                (cusip, cusip_name_map.get(cusip, "UNKNOWN"),
                 self._infer_security_type(cusip_name_map.get(cusip, "")))
                for cusip in new_cusips
            ]
            insert_q = """
                INSERT IGNORE INTO securities (cusip, company_name, security_type)
                VALUES (%s, %s, %s)
            """
            db.execute_many(insert_q, new_rows)
            logger.info("Inserted {} new securities", len(new_rows))

            # Re-fetch to get the new IDs
            existing2 = db.execute_query(
                f"SELECT id, cusip FROM securities WHERE cusip IN ({placeholders})",
                tuple(cusips)
            )
            cusip_to_id = {row["cusip"]: row["id"] for row in existing2}

        # Attach security_id to each holding
        for h in holdings:
            h["security_id"] = cusip_to_id.get(h.get("cusip"))

        return holdings

    @staticmethod
    def _infer_security_type(company_name: str) -> str:
        """
        Infer security type from company name hints.
        Defaults to COM (common stock).
        """
        name = company_name.upper()
        if any(k in name for k in ["PUT", "CALL", "OPTION"]):
            return "OTH"
        if "WARRANT" in name:
            return "WAR"
        if any(k in name for k in ["BOND", "NOTE", "DEBENTURE"]):
            return "PRN"
        return "COM"

    # ─── Analytics ────────────────────────────────────────────────────────────

    def get_portfolio_summary(self, fund_id: int, quarter: str) -> dict:
        """
        Return high-level stats for a fund's portfolio in a given quarter.

        Returns:
            {
                "total_value": 123456789,
                "total_positions": 45,
                "top_10_concentration_pct": 62.3,
                "largest_holding": {"ticker": "AAPL", "value": 45000000}
            }
        """
        rows = db.execute_query("""
            SELECT
                COUNT(*)                      AS total_positions,
                SUM(h.market_value)           AS total_value,
                MAX(h.market_value)           AS max_position_value,
                s.ticker                      AS largest_holding_ticker,
                s.company_name                AS largest_holding_name
            FROM holdings h
            JOIN securities s ON s.id = h.security_id
            WHERE h.fund_id = %s AND h.quarter = %s
            GROUP BY s.ticker, s.company_name
            ORDER BY h.market_value DESC
            LIMIT 1
        """, (fund_id, quarter))

        if not rows:
            return {}

        row = rows[0]
        total_value = float(row["total_value"] or 0)

        # Top 10 concentration
        top10 = db.execute_query("""
            SELECT SUM(market_value) AS top10_value
            FROM (
                SELECT market_value FROM holdings
                WHERE fund_id = %s AND quarter = %s
                ORDER BY market_value DESC LIMIT 10
            ) t
        """, (fund_id, quarter))

        top10_value = float(top10[0]["top10_value"] or 0) if top10 else 0
        concentration = (top10_value / total_value * 100) if total_value > 0 else 0

        return {
            "total_value":              total_value,
            "total_positions":          row["total_positions"],
            "top_10_concentration_pct": round(concentration, 1),
            "largest_holding": {
                "ticker": row["largest_holding_ticker"],
                "name":   row["largest_holding_name"],
                "value":  row["max_position_value"],
            }
        }

    def get_holdings_dataframe(self, fund_id: int, quarter: str) -> pd.DataFrame:
        """Load holdings for a fund/quarter into a DataFrame for analysis."""
        rows = db.execute_query("""
            SELECT
                s.cusip, s.ticker, s.company_name, s.sector,
                h.shares_held, h.market_value,
                h.investment_discretion, h.quarter,
                ROUND(h.market_value * 100.0 / SUM(h.market_value) OVER(), 2) AS portfolio_pct
            FROM holdings h
            JOIN securities s ON s.id = h.security_id
            WHERE h.fund_id = %s AND h.quarter = %s
            ORDER BY h.market_value DESC
        """, (fund_id, quarter))

        return pd.DataFrame(rows)
