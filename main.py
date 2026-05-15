"""
main.py
--------
Entry point for the SEC Intelligence Platform.
Orchestrates the full pipeline:
  1. Ingest 13F/13G/13D filings from SEC EDGAR
  2. Parse and store holdings in MySQL
  3. Run QoQ analysis
  4. Detect signals (activist, consensus)
  5. Generate Excel reports

Usage:
  python main.py --ingest --cik 1067983          # Ingest one fund
  python main.py --ingest --all                  # Ingest all tracked funds
  python main.py --report --fund-id 1            # Generate Excel report
  python main.py --signals                        # Re-run all signal detection
  python main.py --setup-db                       # Initialize MySQL schema

Run dashboard:
  streamlit run dashboard/app.py
"""

import argparse
import sys
from pathlib import Path

from config.settings import DB_CONFIG
from utils.logger import logger
from utils.helpers import format_cik, quarter_from_date, parse_filing_date


def setup_database():
    """Initialize the MySQL schema from schema.sql."""
    import mysql.connector
    logger.info("Setting up database schema...")
    schema_path = Path(__file__).parent / "database" / "schema.sql"

    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()
        sql = schema_path.read_text()

        # Execute each statement separately
        statements = [s.strip() for s in sql.split(";") if s.strip()]
        for stmt in statements:
            try:
                cursor.execute(stmt)
            except Exception as e:
                logger.debug("Statement skipped (may already exist): {}", str(e)[:80])

        conn.commit()
        conn.close()
        logger.info("✅ Database schema initialized successfully")
    except Exception as e:
        logger.error("Failed to setup database: {}", e)
        sys.exit(1)


def ingest_fund(cik: str) -> dict:
    """
    Full ingestion pipeline for a single fund.
    Fetches 13F filings, parses, stores, runs QoQ + signals.

    Returns summary dict with counts.
    """
    from database.connection import db
    from ingestion.edgar_client import EdgarClient
    from ingestion.parser_13f import Parser13F
    from ingestion.parser_13d import Parser13D
    from processing.holdings_processor import HoldingsProcessor
    from processing.qoq_analyzer import QoQAnalyzer
    from signals.activist_detector import ActivistDetector

    client    = EdgarClient()
    parser13f = Parser13F()
    parser13d = Parser13D()
    processor = HoldingsProcessor()
    analyzer  = QoQAnalyzer()
    detector  = ActivistDetector()

    summary = {"cik": cik, "holdings_stored": 0, "filings_processed": 0, "signals_detected": 0}

    # ── Step 1: Get or create fund record ─────────────────────────────────────
    logger.info("=" * 60)
    logger.info("Starting ingestion for CIK: {}", cik)

    submissions = client.get_submissions(cik)
    fund_name   = submissions.get("name", "Unknown Fund")

    existing = db.execute_query("SELECT id FROM funds WHERE cik=%s", (format_cik(cik),))
    if existing:
        fund_id = existing[0]["id"]
        logger.info("Fund already in DB: {} (id={})", fund_name, fund_id)
    else:
        db.execute_write(
            "INSERT INTO funds (cik, fund_name) VALUES (%s, %s)",
            (format_cik(cik), fund_name)
        )
        result  = db.execute_query("SELECT LAST_INSERT_ID() AS id")
        fund_id = result[0]["id"]
        logger.info("Inserted new fund: {} (id={})", fund_name, fund_id)

    # ── Step 2: Fetch and process 13F filings ─────────────────────────────────
    filings_13f = client.get_recent_13f_filings(cik, limit=8)
    logger.info("Processing {} 13F filings for {}", len(filings_13f), fund_name)

    for filing_meta in filings_13f:
        acc_no  = filing_meta["accessionNumber"]
        f_date  = filing_meta["filingDate"]
        r_date  = filing_meta.get("reportDate") or f_date
        quarter = quarter_from_date(parse_filing_date(r_date))

        # Skip if already processed
        existing_filing = db.execute_query(
            "SELECT id FROM filings WHERE accession_number=%s", (acc_no,)
        )
        if existing_filing:
            logger.info("Filing {} already processed — skipping", acc_no)
            continue

        # Store filing metadata
        db.execute_write("""
            INSERT IGNORE INTO filings
                (fund_id, form_type, accession_number, filing_date, period_of_report, quarter, status)
            VALUES (%s, %s, %s, %s, %s, %s, 'pending')
        """, (fund_id, filing_meta["form"], acc_no, f_date, r_date, quarter))

        filing_id_row = db.execute_query("SELECT LAST_INSERT_ID() AS id")
        filing_id     = filing_id_row[0]["id"]

        try:
            # Fetch the XML document
            index      = client.get_filing_index(cik, acc_no)
            doc_url    = _find_13f_xml_url(index)

            if not doc_url:
                logger.warning("No XML document found for filing {}", acc_no)
                continue

            xml_content = client.get_filing_document(doc_url)

            # Parse
            holdings = parser13f.parse(xml_content, {
                "fund_id":          fund_id,
                "filing_id":        filing_id,
                "quarter":          quarter,
                "period_of_report": r_date,
            })

            # Store
            count = processor.process_and_store(holdings, filing_id, fund_id)
            summary["holdings_stored"]   += count
            summary["filings_processed"] += 1

            # Mark filing as parsed
            db.execute_write(
                "UPDATE filings SET status='parsed', total_holdings=%s WHERE id=%s",
                (len(holdings), filing_id)
            )

            # Run QoQ analysis
            analyzer.analyze(fund_id, quarter)
            logger.info("✅ {} | {} | {} holdings", fund_name, quarter, count)

        except Exception as e:
            logger.error("Failed to process filing {}: {}", acc_no, e)
            db.execute_write("UPDATE filings SET status='failed' WHERE id=%s", (filing_id,))

    # ── Step 3: 13D/13G filings ───────────────────────────────────────────────
    filings_ownership = client.get_13g_13d_filings(cik, limit=20)
    for filing in filings_ownership:
        try:
            index   = client.get_filing_index(cik, filing["accessionNumber"])
            doc_url = _find_primary_document_url(index)
            if not doc_url:
                continue
            html    = client.get_filing_document(doc_url)
            parsed  = parser13d.parse(html, {
                "fund_id":    fund_id,
                "filing_id":  None,
                "filing_date": filing["filingDate"],
            })
            if parsed and parsed.get("cusip"):
                # Look up security_id by CUSIP
                sec = db.execute_query("SELECT id FROM securities WHERE cusip=%s", (parsed["cusip"],))
                if sec:
                    sec_id = sec[0]["id"]
                    db.execute_write("""
                        INSERT IGNORE INTO ownership_disclosures
                            (fund_id, security_id, form_type, filing_date,
                             shares_owned, percent_owned, is_activist, purpose_of_transaction)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """, (
                        fund_id, sec_id, filing["form"], filing["filingDate"],
                        parsed.get("shares_owned", 0), parsed.get("percent_owned", 0.0),
                        parsed.get("is_activist", False), parsed.get("purpose_of_transaction")
                    ))
                    signals = detector.run_all_detections(fund_id, sec_id)
                    summary["signals_detected"] += len(signals)
        except Exception as e:
            logger.debug("Skipping ownership filing {}: {}", filing["accessionNumber"], e)

    logger.info("=" * 60)
    logger.info(
        "Ingestion complete for {}: {} holdings, {} filings, {} signals",
        fund_name,
        summary["holdings_stored"],
        summary["filings_processed"],
        summary["signals_detected"],
    )
    return summary


def _find_13f_xml_url(index: dict) -> str:
    """Find the 13F information table XML document URL in a filing index."""
    documents = index.get("documents", [])
    for doc in documents:
        doc_type = doc.get("type", "").upper()
        name     = doc.get("document", "").lower()
        if "information table" in doc_type.lower() or name.endswith(".xml"):
            return doc.get("url", "")
    # Fallback: first XML file
    for doc in documents:
        if doc.get("document", "").endswith(".xml"):
            return doc.get("url", "")
    base_url = index.get("base_url", "")
    if base_url:
        return base_url + "infotable.xml"
    return ""


def _find_primary_document_url(index: dict) -> str:
    """Find the primary document URL in a filing index."""
    documents = index.get("documents", [])
    for doc in documents:
        if doc.get("type", "").lower() in ("primary document", "sc 13g", "sc 13d"):
            return doc.get("url", "")
    return documents[0].get("url", "") if documents else ""


def generate_report(fund_id: int, quarter: str):
    """Generate Excel report for a fund/quarter."""
    from database.connection import db
    from reports.excel_generator import ExcelReportGenerator

    fund = db.execute_query("SELECT fund_name FROM funds WHERE id=%s", (fund_id,))
    if not fund:
        logger.error("Fund id={} not found", fund_id)
        return

    gen  = ExcelReportGenerator()
    path = gen.generate_portfolio_report(fund_id, fund[0]["fund_name"], quarter)
    logger.info("Report saved: {}", path)
    return path


# ─── CLI ──────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="SEC Intelligence Platform — CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py --setup-db
  python main.py --ingest --cik 1067983
  python main.py --report --fund-id 1 --quarter Q1-2024
  python main.py --signals
  streamlit run dashboard/app.py
        """
    )
    parser.add_argument("--setup-db",  action="store_true", help="Initialize MySQL schema")
    parser.add_argument("--ingest",    action="store_true", help="Run data ingestion")
    parser.add_argument("--cik",       type=str,            help="Fund CIK to ingest")
    parser.add_argument("--report",    action="store_true", help="Generate Excel report")
    parser.add_argument("--fund-id",   type=int,            help="Fund ID for report")
    parser.add_argument("--quarter",   type=str,            help="Quarter e.g. Q1-2024")
    parser.add_argument("--signals",   action="store_true", help="Re-run signal detection")

    args = parser.parse_args()

    if args.setup_db:
        setup_database()

    elif args.ingest:
        if not args.cik:
            logger.error("--cik is required for --ingest")
            sys.exit(1)
        summary = ingest_fund(args.cik)
        print(f"\n✅ Ingestion complete: {summary}")

    elif args.report:
        if not args.fund_id or not args.quarter:
            logger.error("--fund-id and --quarter required for --report")
            sys.exit(1)
        path = generate_report(args.fund_id, args.quarter)
        print(f"\n✅ Report saved: {path}")

    elif args.signals:
        from signals.consensus_tracker import ConsensusTracker
        tracker = ConsensusTracker()
        from database.connection import db
        quarters = db.execute_query("SELECT DISTINCT quarter FROM holdings ORDER BY quarter DESC LIMIT 4")
        for row in quarters:
            q = row["quarter"]
            logger.info("Running consensus detection for {}", q)
            buys  = tracker.detect_consensus_buys(q)
            sells = tracker.detect_consensus_sells(q)
            print(f"{q}: {len(buys)} consensus buys, {len(sells)} consensus sells")

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
