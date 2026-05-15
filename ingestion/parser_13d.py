"""
ingestion/parser_13d.py
------------------------
Parses SC 13D filings from SEC EDGAR.

13D = Filed when an investor acquires >5% of a public company WITH ACTIVIST INTENT.
      This is the most important signal in our platform — it almost always precedes
      significant corporate action (board seats, M&A, spinoffs, buybacks).

Key items extracted:
  - Item 4: Purpose of the Transaction (activist's stated goals)
  - Item 5: Interest in Securities (shares owned, percent of class)
  - Cover page: Filer name, subject company, CUSIP

13D filings are HTML/text documents — not XML like 13F.
"""

import re
from typing import Optional
from bs4 import BeautifulSoup

from utils.logger import logger
from utils.helpers import parse_filing_date, clean_company_name


class Parser13D:
    """
    Extracts key activist signals from SC 13D HTML filings.
    """

    def parse(self, html_content: str, filing_meta: dict) -> Optional[dict]:
        """
        Parse a 13D document and return a structured ownership disclosure dict.

        Args:
            html_content: Raw HTML of the 13D filing
            filing_meta:  Dict with fund_id, accession_number, filing_date

        Returns:
            Dict ready for ownership_disclosures table insertion
        """
        soup = BeautifulSoup(html_content, "lxml")
        text = soup.get_text(separator="\n", strip=True)
        lines = [l.strip() for l in text.splitlines() if l.strip()]

        logger.debug(
            "Parsing 13D for fund_id={}", filing_meta.get("fund_id")
        )

        return {
            "fund_id":                  filing_meta["fund_id"],
            "filing_id":                filing_meta.get("filing_id"),
            "form_type":                "13D",
            "filing_date":              filing_meta["filing_date"],
            "event_date":               self._extract_event_date(lines),
            "cusip":                    self._extract_cusip(text),
            "subject_company":          self._extract_subject_company(lines),
            "shares_owned":             self._extract_shares_owned(lines),
            "percent_owned":            self._extract_percent_owned(lines),
            "is_activist":              True,   # 13D is always activist
            "purpose_of_transaction":   self._extract_purpose(lines),
        }

    # ─── Private Extraction Helpers ───────────────────────────────────────────

    def _extract_cusip(self, text: str) -> Optional[str]:
        """Extract 9-character CUSIP using regex."""
        match = re.search(r'\b([A-Z0-9]{9})\b', text)
        if match:
            return match.group(1)
        # Try labeled format: "CUSIP No. 037833100"
        match = re.search(r'CUSIP\s+(?:No\.?\s*)?([A-Z0-9]{9})', text, re.IGNORECASE)
        return match.group(1) if match else None

    def _extract_subject_company(self, lines: list[str]) -> Optional[str]:
        """Extract the name of the company being reported on."""
        for i, line in enumerate(lines):
            if "name of issuer" in line.lower() or "issuer" in line.lower():
                # Company name is usually on the next non-empty line
                for j in range(i + 1, min(i + 4, len(lines))):
                    candidate = lines[j].strip()
                    if candidate and not candidate.lower().startswith("name"):
                        return clean_company_name(candidate)
        return None

    def _extract_event_date(self, lines: list[str]) -> Optional[str]:
        """Extract the date the ownership threshold was crossed."""
        for line in lines:
            if "date of event" in line.lower() or "event date" in line.lower():
                # Look for a date pattern after this label
                match = re.search(
                    r'(\d{1,2}[/\-]\d{1,2}[/\-]\d{4}|\d{4}[/\-]\d{2}[/\-]\d{2})',
                    line
                )
                if match:
                    return match.group(1)
        return None

    def _extract_shares_owned(self, lines: list[str]) -> int:
        """
        Extract total shares owned from Item 5 or cover page.
        Handles commas and parenthetical notes.
        """
        for line in lines:
            if "aggregate amount" in line.lower() or "shares" in line.lower():
                # Extract largest number from this line
                nums = re.findall(r'[\d,]+', line)
                if nums:
                    try:
                        return max(int(n.replace(",", "")) for n in nums)
                    except ValueError:
                        continue
        return 0

    def _extract_percent_owned(self, lines: list[str]) -> float:
        """Extract percent of class owned."""
        for line in lines:
            if "percent" in line.lower() or "percentage" in line.lower():
                match = re.search(r'(\d+\.?\d*)\s*%', line)
                if match:
                    return float(match.group(1))
        return 0.0

    def _extract_purpose(self, lines: list[str]) -> Optional[str]:
        """
        Extract Item 4 — Purpose of Transaction.
        This is the activist's stated agenda: board seats, M&A, restructuring etc.
        We return the first 500 chars of that section.
        """
        in_item4 = False
        purpose_lines = []

        for line in lines:
            if re.match(r'^item\s+4', line, re.IGNORECASE):
                in_item4 = True
                continue
            if in_item4:
                # Stop at Item 5
                if re.match(r'^item\s+5', line, re.IGNORECASE):
                    break
                if len(line) > 20:   # Skip short/header lines
                    purpose_lines.append(line)
                if len(purpose_lines) > 10:
                    break

        if purpose_lines:
            full_text = " ".join(purpose_lines)
            return full_text[:500].strip()
        return None
