"""
tests/test_ingestion.py
------------------------
Unit tests for the ingestion layer.
Tests parsers with sample XML/HTML data — no live API calls.
"""

import pytest
from unittest.mock import MagicMock, patch
from ingestion.parser_13f import Parser13F
from ingestion.parser_13d import Parser13D
from utils.helpers import format_cik, quarter_from_date, parse_filing_date
from datetime import date


# ─── Parser13F Tests ──────────────────────────────────────────────────────────

SAMPLE_13F_XML = """<?xml version="1.0"?>
<informationTable>
  <infoTable>
    <nameOfIssuer>APPLE INC</nameOfIssuer>
    <titleOfClass>COM</titleOfClass>
    <cusip>037833100</cusip>
    <value>174000</value>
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
  <infoTable>
    <nameOfIssuer>MICROSOFT CORP</nameOfIssuer>
    <titleOfClass>COM</titleOfClass>
    <cusip>594918104</cusip>
    <value>85000</value>
    <shrsOrPrnAmt>
      <sshPrnamt>250000</sshPrnamt>
      <sshPrnamtType>SH</sshPrnamtType>
    </shrsOrPrnAmt>
    <investmentDiscretion>SOLE</investmentDiscretion>
    <votingAuthority>
      <Sole>250000</Sole>
      <Shared>0</Shared>
      <None>0</None>
    </votingAuthority>
  </infoTable>
</informationTable>
"""

class TestParser13F:

    def setup_method(self):
        self.parser = Parser13F()
        self.filing_meta = {
            "fund_id":          1,
            "filing_id":        10,
            "quarter":          "Q1-2024",
            "period_of_report": "2024-03-31",
        }

    def test_parse_returns_correct_count(self):
        holdings = self.parser.parse(SAMPLE_13F_XML, self.filing_meta)
        assert len(holdings) == 2

    def test_parse_apple_holding(self):
        holdings = self.parser.parse(SAMPLE_13F_XML, self.filing_meta)
        apple = next(h for h in holdings if h["cusip"] == "037833100")
        assert apple["company_name"] == "APPLE INC"
        assert apple["shares_held"] == 1013000
        assert apple["market_value"] == 174_000_000   # value * 1000
        assert apple["investment_discretion"] == "SOLE"
        assert apple["quarter"] == "Q1-2024"

    def test_parse_assigns_fund_id(self):
        holdings = self.parser.parse(SAMPLE_13F_XML, self.filing_meta)
        for h in holdings:
            assert h["fund_id"] == 1

    def test_to_dataframe_sorted_by_value(self):
        holdings = self.parser.parse(SAMPLE_13F_XML, self.filing_meta)
        df = self.parser.to_dataframe(holdings)
        assert df.iloc[0]["cusip"] == "037833100"   # Apple is larger
        assert "market_value_m" in df.columns


# ─── Parser13D Tests ──────────────────────────────────────────────────────────

SAMPLE_13D_HTML = """<html><body>
<p>UNITED STATES SECURITIES AND EXCHANGE COMMISSION</p>
<p>SC 13D</p>
<p>Name of Issuer: ACME CORPORATION</p>
<p>CUSIP No. 000360206</p>
<p>Date of Event: 03/15/2024</p>
<p>Aggregate amount: 5,250,000</p>
<p>Percent of class: 7.8%</p>
<p>Item 4. Purpose of the Transaction</p>
<p>The Reporting Person intends to engage in discussions with the board of directors
regarding strategic alternatives including potential sale of the company.</p>
<p>Item 5. Interest in Securities</p>
<p>5,250,000 shares representing 7.8% of the class.</p>
</body></html>"""


class TestParser13D:

    def setup_method(self):
        self.parser = Parser13D()
        self.filing_meta = {
            "fund_id":    1,
            "filing_id":  None,
            "filing_date": "2024-03-20",
        }

    def test_parse_extracts_cusip(self):
        result = self.parser.parse(SAMPLE_13D_HTML, self.filing_meta)
        assert result["cusip"] == "000360206"

    def test_parse_extracts_percent(self):
        result = self.parser.parse(SAMPLE_13D_HTML, self.filing_meta)
        assert result["percent_owned"] == 7.8

    def test_is_activist_always_true(self):
        result = self.parser.parse(SAMPLE_13D_HTML, self.filing_meta)
        assert result["is_activist"] is True

    def test_purpose_extraction(self):
        result = self.parser.parse(SAMPLE_13D_HTML, self.filing_meta)
        assert result["purpose_of_transaction"] is not None
        assert "strategic" in result["purpose_of_transaction"].lower()


# ─── Helper Tests ─────────────────────────────────────────────────────────────

class TestHelpers:

    def test_format_cik_pads_to_10(self):
        assert format_cik(12345) == "0000012345"
        assert len(format_cik("999")) == 10

    def test_quarter_from_date(self):
        assert quarter_from_date(date(2024, 3, 31))  == "Q1-2024"
        assert quarter_from_date(date(2024, 6, 30))  == "Q2-2024"
        assert quarter_from_date(date(2024, 9, 30))  == "Q3-2024"
        assert quarter_from_date(date(2024, 12, 31)) == "Q4-2024"

    def test_parse_filing_date_formats(self):
        assert parse_filing_date("2024-03-31") == date(2024, 3, 31)
        assert parse_filing_date("20240331")   == date(2024, 3, 31)
        assert parse_filing_date("03/31/2024") == date(2024, 3, 31)
        assert parse_filing_date("invalid")    is None
