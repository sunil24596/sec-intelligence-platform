"""
reports/excel_generator.py
---------------------------
Auto-generates professional Excel reports from SEC filing data.
Produces a multi-sheet workbook with:
  - Sheet 1: Portfolio Summary (fund overview, key metrics)
  - Sheet 2: All Holdings (sortable table with conditional formatting)
  - Sheet 3: QoQ Changes (color-coded buys/sells)
  - Sheet 4: Signals Dashboard (alerts ranked by severity)

This is your biggest differentiator in MNC interviews —
showing you can automate financial reporting end-to-end.
"""

from pathlib import Path
from datetime import datetime
from typing import Optional

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import (
    Font, Fill, PatternFill, Alignment, Border, Side,
    GradientFill
)
from openpyxl.utils import get_column_letter
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import ColorScaleRule, DataBarRule

from database.connection import db
from config.settings import EXCEL_DIR
from utils.logger import logger
from utils.helpers import format_currency


# ─── Color Palette ────────────────────────────────────────────────────────────
class Colors:
    DARK_BLUE    = "1F3864"
    MID_BLUE     = "2E75B6"
    LIGHT_BLUE   = "DDEEFF"
    GREEN        = "00B050"
    LIGHT_GREEN  = "E2EFDA"
    RED          = "FF0000"
    LIGHT_RED    = "FFCCCC"
    AMBER        = "FFC000"
    LIGHT_AMBER  = "FFFFE0"
    WHITE        = "FFFFFF"
    LIGHT_GRAY   = "F2F2F2"
    DARK_GRAY    = "404040"
    CRITICAL_RED = "C00000"


class ExcelReportGenerator:
    """
    Generates a polished multi-sheet Excel report for a fund's portfolio analysis.
    """

    def generate_portfolio_report(
        self,
        fund_id: int,
        fund_name: str,
        quarter: str,
        output_filename: Optional[str] = None
    ) -> Path:
        """
        Generate the full portfolio analysis Excel workbook.

        Args:
            fund_id:          Fund to report on
            fund_name:        Display name (used in headers)
            quarter:          e.g. "Q1-2024"
            output_filename:  Optional custom filename

        Returns:
            Path to the saved .xlsx file
        """
        logger.info("Generating Excel report for {} {}", fund_name, quarter)

        wb = Workbook()
        wb.remove(wb.active)   # Remove default empty sheet

        # Load all data upfront
        holdings_df = self._load_holdings(fund_id, quarter)
        qoq_df      = self._load_qoq_changes(fund_id, quarter)
        signals_df  = self._load_signals()

        # Build each sheet
        self._sheet_summary(wb, fund_name, quarter, holdings_df)
        self._sheet_holdings(wb, holdings_df, quarter)
        self._sheet_qoq_changes(wb, qoq_df, quarter)
        self._sheet_signals(wb, signals_df)

        # Save
        if not output_filename:
            safe_name = fund_name.replace(" ", "_").replace("/", "-")
            output_filename = f"{safe_name}_{quarter}_Report_{datetime.now():%Y%m%d}.xlsx"

        output_path = EXCEL_DIR / output_filename
        wb.save(output_path)

        logger.info("Report saved: {}", output_path)
        return output_path

    # ─── Sheet 1: Summary ─────────────────────────────────────────────────────

    def _sheet_summary(
        self, wb: Workbook, fund_name: str, quarter: str, df: pd.DataFrame
    ):
        ws = wb.create_sheet("Portfolio Summary")
        ws.sheet_view.showGridLines = False
        ws.column_dimensions["A"].width = 28
        ws.column_dimensions["B"].width = 22

        # Title banner
        ws.merge_cells("A1:B1")
        title_cell = ws["A1"]
        title_cell.value = f"📊 {fund_name}"
        title_cell.font      = Font(name="Calibri", size=16, bold=True, color=Colors.WHITE)
        title_cell.fill      = PatternFill("solid", fgColor=Colors.DARK_BLUE)
        title_cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 36

        # Sub-title
        ws.merge_cells("A2:B2")
        sub = ws["A2"]
        sub.value     = f"Institutional Holdings Report — {quarter}"
        sub.font      = Font(name="Calibri", size=11, color=Colors.WHITE)
        sub.fill      = PatternFill("solid", fgColor=Colors.MID_BLUE)
        sub.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[2].height = 24

        ws.append([])  # spacer

        # Key metrics
        if not df.empty:
            total_value      = df["market_value"].sum()
            total_positions  = len(df)
            top10_value      = df.nlargest(10, "market_value")["market_value"].sum()
            concentration    = (top10_value / total_value * 100) if total_value > 0 else 0
            avg_position     = total_value / total_positions if total_positions > 0 else 0

            metrics = [
                ("Total Portfolio Value",     format_currency(total_value)),
                ("Total Positions",           f"{total_positions:,}"),
                ("Top 10 Concentration",      f"{concentration:.1f}%"),
                ("Avg Position Size",         format_currency(avg_position)),
                ("Largest Holding",           df.iloc[0]["company_name"] if not df.empty else "N/A"),
                ("Largest Position Value",    format_currency(df.iloc[0]["market_value"]) if not df.empty else "N/A"),
                ("Report Generated",          datetime.now().strftime("%Y-%m-%d %H:%M")),
                ("Data Source",               "SEC EDGAR"),
            ]
        else:
            metrics = [("No data available", "—")]

        for label, value in metrics:
            row = ws.max_row + 1
            label_cell = ws.cell(row=row, column=1, value=label)
            value_cell = ws.cell(row=row, column=2, value=value)
            label_cell.font = Font(name="Calibri", size=11, bold=True, color=Colors.DARK_GRAY)
            value_cell.font = Font(name="Calibri", size=11, color=Colors.MID_BLUE)
            label_cell.fill = PatternFill("solid", fgColor=Colors.LIGHT_GRAY)
            ws.row_dimensions[row].height = 22

        # Top 10 Holdings mini-table
        if not df.empty:
            ws.append([])
            ws.append(["TOP 10 HOLDINGS", ""])
            header_row = ws.max_row
            ws.cell(header_row, 1).font = Font(bold=True, color=Colors.WHITE)
            ws.cell(header_row, 2).font = Font(bold=True, color=Colors.WHITE)
            for col in [1, 2]:
                ws.cell(header_row, col).fill = PatternFill("solid", fgColor=Colors.MID_BLUE)

            ws.append(["Company", "Market Value"])
            for _, row_data in df.nlargest(10, "market_value").iterrows():
                ws.append([row_data["company_name"], format_currency(row_data["market_value"])])

    # ─── Sheet 2: All Holdings ─────────────────────────────────────────────────

    def _sheet_holdings(self, wb: Workbook, df: pd.DataFrame, quarter: str):
        ws = wb.create_sheet("Holdings")
        ws.sheet_view.showGridLines = False

        if df.empty:
            ws.append(["No holdings data available"])
            return

        headers = [
            "Rank", "CUSIP", "Ticker", "Company Name", "Security Type",
            "Shares Held", "Market Value ($)", "Portfolio %",
            "Discretion", "Quarter"
        ]

        # Header row
        ws.append(headers)
        for col_idx, header in enumerate(headers, 1):
            cell = ws.cell(1, col_idx)
            cell.value     = header
            cell.font      = Font(bold=True, color=Colors.WHITE, name="Calibri")
            cell.fill      = PatternFill("solid", fgColor=Colors.DARK_BLUE)
            cell.alignment = Alignment(horizontal="center")

        ws.row_dimensions[1].height = 20

        # Data rows
        total_value = df["market_value"].sum()
        for rank, (_, row) in enumerate(df.iterrows(), 1):
            pct = row["market_value"] / total_value * 100 if total_value > 0 else 0
            ws.append([
                rank,
                row.get("cusip", ""),
                row.get("ticker", ""),
                row.get("company_name", ""),
                row.get("security_type", "COM"),
                row.get("shares_held", 0),
                row.get("market_value", 0),
                round(pct, 2),
                row.get("investment_discretion", "SOLE"),
                quarter,
            ])

            # Alternate row shading
            if rank % 2 == 0:
                for col in range(1, len(headers) + 1):
                    ws.cell(rank + 1, col).fill = PatternFill("solid", fgColor=Colors.LIGHT_GRAY)

        # Column widths
        widths = [6, 12, 10, 40, 15, 18, 20, 14, 14, 10]
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width

        # Add data bar for market value column (col 7)
        last_row = ws.max_row
        ws.conditional_formatting.add(
            f"G2:G{last_row}",
            DataBarRule(start_type="min", end_type="max", color=Colors.MID_BLUE)
        )

        # Freeze top row
        ws.freeze_panes = "A2"

        # Auto-filter
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"

    # ─── Sheet 3: QoQ Changes ─────────────────────────────────────────────────

    def _sheet_qoq_changes(self, wb: Workbook, df: pd.DataFrame, quarter: str):
        ws = wb.create_sheet("QoQ Changes")
        ws.sheet_view.showGridLines = False

        headers = [
            "Ticker", "Company Name", "Change Type",
            "Shares (Prev)", "Shares (Current)", "Shares Δ", "% Change",
            "Value (Current)"
        ]
        ws.append(headers)

        # Color map for change types
        change_colors = {
            "NEW_POSITION": Colors.LIGHT_GREEN,
            "INCREASED":    "C6EFCE",
            "DECREASED":    Colors.LIGHT_AMBER,
            "CLOSED":       Colors.LIGHT_RED,
            "UNCHANGED":    Colors.WHITE,
        }

        for col_idx, header in enumerate(headers, 1):
            cell = ws.cell(1, col_idx)
            cell.font = Font(bold=True, color=Colors.WHITE, name="Calibri")
            cell.fill = PatternFill("solid", fgColor=Colors.DARK_BLUE)

        if not df.empty:
            for _, row in df.iterrows():
                change_type = str(row.get("change_type", "UNCHANGED"))
                ws.append([
                    row.get("ticker", ""),
                    row.get("company_name", ""),
                    change_type,
                    row.get("shares_previous", 0),
                    row.get("shares_current", 0),
                    row.get("shares_delta", 0),
                    f"{row['shares_pct_change']:.1f}%" if row.get("shares_pct_change") else "N/A",
                    row.get("value_current", 0),
                ])
                # Color code by change type
                row_color = change_colors.get(change_type, Colors.WHITE)
                for col in range(1, len(headers) + 1):
                    ws.cell(ws.max_row, col).fill = PatternFill("solid", fgColor=row_color)

        for i, width in enumerate([10, 38, 16, 16, 16, 16, 12, 18], 1):
            ws.column_dimensions[get_column_letter(i)].width = width

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"

    # ─── Sheet 4: Signals ─────────────────────────────────────────────────────

    def _sheet_signals(self, wb: Workbook, df: pd.DataFrame):
        ws = wb.create_sheet("🚨 Signals")
        ws.sheet_view.showGridLines = False

        severity_colors = {
            "CRITICAL": Colors.CRITICAL_RED,
            "HIGH":     Colors.AMBER,
            "MEDIUM":   Colors.MID_BLUE,
            "LOW":      Colors.LIGHT_GRAY,
        }
        severity_text_colors = {
            "CRITICAL": Colors.WHITE,
            "HIGH":     Colors.DARK_GRAY,
            "MEDIUM":   Colors.WHITE,
            "LOW":      Colors.DARK_GRAY,
        }

        headers = ["Severity", "Signal Type", "Date", "Fund", "Ticker", "Company", "Description"]
        ws.append(headers)
        for col_idx, h in enumerate(headers, 1):
            c = ws.cell(1, col_idx)
            c.font = Font(bold=True, color=Colors.WHITE, name="Calibri")
            c.fill = PatternFill("solid", fgColor=Colors.DARK_BLUE)

        if not df.empty:
            for _, row in df.iterrows():
                severity = str(row.get("severity", "MEDIUM"))
                ws.append([
                    severity,
                    row.get("signal_type", ""),
                    str(row.get("signal_date", "")),
                    row.get("fund_name", ""),
                    row.get("ticker", ""),
                    row.get("company_name", ""),
                    row.get("description", "")[:200],
                ])
                sev_fill  = severity_colors.get(severity, Colors.LIGHT_GRAY)
                sev_text  = severity_text_colors.get(severity, Colors.DARK_GRAY)
                for col in range(1, len(headers) + 1):
                    c = ws.cell(ws.max_row, col)
                    if col == 1:
                        c.fill = PatternFill("solid", fgColor=sev_fill)
                        c.font = Font(bold=True, color=sev_text, name="Calibri")

        for i, width in enumerate([12, 30, 14, 28, 10, 30, 60], 1):
            ws.column_dimensions[get_column_letter(i)].width = width

        ws.freeze_panes = "A2"

    # ─── Data Loaders ─────────────────────────────────────────────────────────

    def _load_holdings(self, fund_id: int, quarter: str) -> pd.DataFrame:
        rows = db.execute_query("""
            SELECT s.cusip, s.ticker, s.company_name, s.security_type,
                   h.shares_held, h.market_value, h.investment_discretion
            FROM holdings h
            JOIN securities s ON s.id = h.security_id
            WHERE h.fund_id = %s AND h.quarter = %s
            ORDER BY h.market_value DESC
        """, (fund_id, quarter))
        return pd.DataFrame(rows)

    def _load_qoq_changes(self, fund_id: int, quarter: str) -> pd.DataFrame:
        rows = db.execute_query("""
            SELECT s.ticker, s.company_name,
                   q.change_type, q.shares_previous, q.shares_current,
                   q.shares_delta, q.shares_pct_change, q.value_current
            FROM qoq_changes q
            JOIN securities s ON s.id = q.security_id
            WHERE q.fund_id = %s AND q.current_quarter = %s
            ORDER BY FIELD(q.change_type,'NEW_POSITION','INCREASED','DECREASED','CLOSED','UNCHANGED'),
                     ABS(q.shares_pct_change) DESC
        """, (fund_id, quarter))
        return pd.DataFrame(rows)

    def _load_signals(self) -> pd.DataFrame:
        rows = db.execute_query("""
            SELECT sig.severity, sig.signal_type, sig.signal_date,
                   sig.description, f.fund_name, s.ticker, s.company_name
            FROM signals sig
            LEFT JOIN funds      f ON f.id = sig.fund_id
            JOIN      securities s ON s.id = sig.security_id
            WHERE sig.is_acknowledged = FALSE
            ORDER BY FIELD(sig.severity,'CRITICAL','HIGH','MEDIUM','LOW')
            LIMIT 100
        """)
        return pd.DataFrame(rows)
