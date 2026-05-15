"""
tests/test_processing.py
-------------------------
Unit tests for QoQ analysis and signal detection logic.
All DB calls are mocked — pure logic testing.
"""

import pytest
import pandas as pd
from unittest.mock import MagicMock, patch

from processing.qoq_analyzer import QoQAnalyzer
from signals.consensus_tracker import ConsensusTracker


class TestQoQAnalyzer:

    def setup_method(self):
        self.analyzer = QoQAnalyzer()

    def test_classify_new_position(self):
        row = pd.Series({"shares_current": 1000, "shares_previous": 0})
        assert self.analyzer._classify_change(row) == "NEW_POSITION"

    def test_classify_closed(self):
        row = pd.Series({"shares_current": 0, "shares_previous": 5000})
        assert self.analyzer._classify_change(row) == "CLOSED"

    def test_classify_increased(self):
        row = pd.Series({"shares_current": 6000, "shares_previous": 5000})
        assert self.analyzer._classify_change(row) == "INCREASED"

    def test_classify_decreased(self):
        row = pd.Series({"shares_current": 3000, "shares_previous": 5000})
        assert self.analyzer._classify_change(row) == "DECREASED"

    def test_classify_unchanged(self):
        row = pd.Series({"shares_current": 5000, "shares_previous": 5000})
        assert self.analyzer._classify_change(row) == "UNCHANGED"

    def test_get_previous_quarter_mid_year(self):
        assert self.analyzer._get_previous_quarter("Q3-2024") == "Q2-2024"

    def test_get_previous_quarter_year_boundary(self):
        assert self.analyzer._get_previous_quarter("Q1-2024") == "Q4-2023"

    def test_get_previous_quarter_q4(self):
        assert self.analyzer._get_previous_quarter("Q4-2024") == "Q3-2024"

    def test_compute_changes_first_quarter(self):
        """When previous is empty, all positions should be NEW_POSITION."""
        current = pd.DataFrame([
            {"security_id": 1, "ticker": "AAPL", "company_name": "Apple", "shares_held": 1000, "market_value": 150000},
            {"security_id": 2, "ticker": "MSFT", "company_name": "Microsoft", "shares_held": 500, "market_value": 80000},
        ])
        previous = pd.DataFrame()   # No prior quarter
        result = self.analyzer._compute_changes(current, previous, "Q1-2024", None)
        assert (result["change_type"] == "NEW_POSITION").all()
        assert len(result) == 2

    def test_compute_changes_detects_closed(self):
        """Position in previous but not in current → CLOSED."""
        current = pd.DataFrame([
            {"security_id": 1, "ticker": "AAPL", "company_name": "Apple", "shares_held": 1000, "market_value": 150000},
        ])
        previous = pd.DataFrame([
            {"security_id": 1, "ticker": "AAPL", "company_name": "Apple", "shares_held": 900,  "market_value": 130000},
            {"security_id": 2, "ticker": "MSFT", "company_name": "Microsoft", "shares_held": 500, "market_value": 80000},
        ])
        result = self.analyzer._compute_changes(current, previous, "Q2-2024", "Q1-2024")
        closed = result[result["change_type"] == "CLOSED"]
        assert len(closed) == 1
        assert closed.iloc[0]["security_id"] == 2
