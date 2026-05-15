"""
ingestion/parser_13f.py
------------------------
Parses 13F-HR XML filings from SEC EDGAR.

A 13F filing is submitted quarterly by institutional investors (>$100M AUM).
It lists every equity position held as of quarter-end.

XML Structure (13F Information Table):
<informationTable>
  <infoTable>
    <nameOfIssuer>APPLE INC</nameOfIssuer>
    <titleOfClass>COM</titleOfClass>
    <cusip>037833100</cusip>
    <value>174000</value>           ← in thousands USD
    <shrsOrPrnAmt>
      <sshPrnamt>1013000</sshPrnamt>
      <sshPrnamtType>SH</sshPrnamtType>
    </shrsOrPrnAmt>
    <investmentDiscretion>SOLE</investmentDiscretion>
    <votingAuthority>
      <Sole>1013000</Sole>
      <Shared>0</Shared>
      <None>0</None>
    </votingAuthority>
  </infoTable>
  ...
</informationTable>
"""

import re
from typing import Optional
from bs4 import BeautifulSoup
import pandas as pd

from utils.logger import logger
from utils.helpers import clean_company_name


class Parser13F:
    """
    Parses a 13F-HR XML document into a structured list of holdings.
    """

    def parse(self, xml_content: str, filing_meta: dict) -> list[dict]:
        """
        Parse raw 13F XML into a list of holding dicts.

        Args:
            xml_content: Raw XML string of the 13F information table
            filing_meta: Dict with fund_id, accession_number, period_of_report, quarter

        Returns:
            List of holding dicts ready for DB insertion, e.g.:
            [
                {
                    "fund_id": 1,
                    "cusip": "037833100",
                    "company_name": "APPLE INC",
                    "security_type": "COM",
                    "shares_held": 1013000,
                    "market_value": 174000000,
                    "investment_discretion": "SOLE",
                    "quarter": "Q1-2024",
                    "period_of_report": "2024-03-31",
                },
                ...
            ]
        """
        soup = BeautifulSoup(xml_content, "lxml-xml")
        holdings = []

        info_tables = soup.find_all("infoTable")
        logger.info(
            "Parsing 13F for fund_id={} quarter={}: {} positions found",
            filing_meta.get("fund_id"), filing_meta.get("quarter"), len(info_tables)
        )

        for table in info_tables:
            try:
                holding = self._parse_info_table(table, filing_meta)
                if holding:
                    holdings.append(holding)
            except Exception as e:
                logger.warning("Skipping malformed infoTable entry: {}", e)
                continue

        logger.info(
            "Successfully parsed {}/{} holdings",
            len(holdings), len(info_tables)
        )
        return holdings

    def _parse_info_table(self, table, filing_meta: dict) -> Optional[dict]:
        """Parse a single <infoTable> block."""

        def get_text(tag_name: str) -> str:
            tag = table.find(tag_name)
            return tag.get_text(strip=True) if tag else ""

        company_name = clean_company_name(get_text("nameOfIssuer"))
        cusip        = get_text("cusip").replace("-", "").strip()
        title_class  = get_text("titleOfClass").upper().strip()

        # Market value is in thousands — convert to dollars
        value_raw = get_text("value").replace(",", "")
        market_value = int(value_raw) * 1000 if value_raw.isdigit() else 0

        # Shares
        shares_raw = get_text("sshPrnamt").replace(",", "")
        shares_held = int(shares_raw) if shares_raw.isdigit() else 0

        # Investment discretion
        discretion = get_text("investmentDiscretion").upper()
        if discretion not in ("SOLE", "SHARED", "OTHER"):
            discretion = "SOLE"

        # Voting authority
        voting_sole   = self._safe_int(get_text("Sole"))
        voting_shared = self._safe_int(get_text("Shared"))
        voting_none   = self._safe_int(get_text("None"))

        # Validate minimum required fields
        if not cusip or len(cusip) != 9:
            logger.debug("Skipping entry with invalid CUSIP: '{}'", cusip)
            return None

        if market_value == 0 and shares_held == 0:
            logger.debug("Skipping zero-value entry for {}", company_name)
            return None

        return {
            "fund_id":                filing_meta["fund_id"],
            "filing_id":              filing_meta.get("filing_id"),
            "cusip":                  cusip,
            "company_name":           company_name,
            "security_type":          title_class[:3] if title_class else "COM",
            "shares_held":            shares_held,
            "market_value":           market_value,
            "investment_discretion":  discretion,
            "voting_authority_sole":  voting_sole,
            "voting_authority_shared":voting_shared,
            "voting_authority_none":  voting_none,
            "quarter":                filing_meta["quarter"],
            "period_of_report":       filing_meta["period_of_report"],
        }

    @staticmethod
    def _safe_int(value: str) -> int:
        """Convert string to int safely, return 0 on failure."""
        try:
            return int(value.replace(",", "").strip())
        except (ValueError, AttributeError):
            return 0

    def to_dataframe(self, holdings: list[dict]) -> pd.DataFrame:
        """
        Convert parsed holdings list to a pandas DataFrame.
        Useful for analysis and Excel export.
        """
        if not holdings:
            return pd.DataFrame()

        df = pd.DataFrame(holdings)
        df["market_value_m"] = (df["market_value"] / 1_000_000).round(2)
        df["market_value_display"] = df["market_value"].apply(
            lambda x: f"${x/1_000_000:.1f}M"
        )
        return df.sort_values("market_value", ascending=False)
