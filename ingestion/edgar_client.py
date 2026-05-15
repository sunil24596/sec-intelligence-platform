import requests
from config.settings import EDGAR_BASE_URL, EDGAR_HEADERS
from utils.logger import logger
from utils.helpers import rate_limited, retry, format_cik

WWW_HEADERS = {"User-Agent": "Sunil Thota sunil@gmail.com"}

class EdgarClient:

    def __init__(self):
        self.base_url = EDGAR_BASE_URL
        self.session  = requests.Session()
        self.session.headers.update(EDGAR_HEADERS)

    @retry(max_attempts=3, backoff_seconds=2.0)
    @rate_limited
    def get_submissions(self, cik):
        padded_cik = format_cik(cik)
        url = f"{self.base_url}/submissions/CIK{padded_cik}.json"
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        return response.json()

    @retry(max_attempts=3, backoff_seconds=2.0)
    @rate_limited
    def get_filing_index(self, cik, accession_number):
        cik_int      = int(str(cik).strip())
        acc_no_clean = accession_number.replace("-", "")
        base_url     = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_no_clean}/"
        index_url    = f"{base_url}{accession_number}-index.htm"
        response     = requests.get(index_url, headers=WWW_HEADERS, timeout=30)
        response.raise_for_status()
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(response.text, "lxml")
        documents = []
        for row in soup.select("table tr"):
            cells = row.find_all("td")
            if len(cells) >= 3:
                link = cells[2].find("a")
                if link and link.get("href"):
                    href = link["href"]
                    full_url = f"https://www.sec.gov{href}" if href.startswith("/") else href
                    documents.append({"type": cells[0].get_text(strip=True), "document": link.get_text(strip=True), "url": full_url})
        return {"documents": documents, "base_url": base_url}

    @retry(max_attempts=3, backoff_seconds=2.0)
    @rate_limited
    def get_filing_document(self, url):
        response = requests.get(url, headers=WWW_HEADERS, timeout=60)
        response.raise_for_status()
        return response.text

    def get_recent_13f_filings(self, cik, limit=8):
        data         = self.get_submissions(cik)
        recent       = data.get("filings", {}).get("recent", {})
        forms        = recent.get("form", [])
        acc_numbers  = recent.get("accessionNumber", [])
        dates        = recent.get("filingDate", [])
        report_dates = recent.get("reportDate", [])
        results = []
        for form, acc, date, rdate in zip(forms, acc_numbers, dates, report_dates):
            if form in ("13F-HR", "13F-HR/A"):
                results.append({"accessionNumber": acc, "filingDate": date, "reportDate": rdate, "form": form, "cik": str(cik)})
                if len(results) >= limit:
                    break
        logger.info("Found {} 13F filings for CIK {}", len(results), cik)
        return results

    def get_13g_13d_filings(self, cik, limit=20):
        data        = self.get_submissions(cik)
        recent      = data.get("filings", {}).get("recent", {})
        forms       = recent.get("form", [])
        acc_numbers = recent.get("accessionNumber", [])
        dates       = recent.get("filingDate", [])
        target      = {"SC 13G", "SC 13D", "SC 13G/A", "SC 13D/A", "13G", "13D"}
        results     = []
        for form, acc, date in zip(forms, acc_numbers, dates):
            if form in target:
                results.append({"accessionNumber": acc, "filingDate": date, "form": form, "cik": str(cik)})
                if len(results) >= limit:
                    break
        logger.info("Found {} 13G/13D filings for CIK {}", len(results), cik)
        return results

edgar_client = EdgarClient()
