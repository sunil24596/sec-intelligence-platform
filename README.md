# 📊 SEC Intelligence Platform

> An end-to-end institutional investment intelligence system built on SEC EDGAR public data.
> Tracks 13F, 13G, and 13D filings to surface activist signals, consensus moves, and portfolio shifts.

---

## 🏗️ Architecture

```
SEC EDGAR API (public)
       │
       ▼
 ingestion/ ──── edgar_client.py    ← HTTP client (rate-limited, retry)
               ├── parser_13f.py    ← 13F XML parser (quarterly holdings)
               ├── parser_13g.py    ← 13G parser (passive ownership)
               └── parser_13d.py    ← 13D parser (activist ownership)
       │
       ▼
 database/  ──── schema.sql         ← 7-table MySQL schema
               └── connection.py   ← Connection pool (mysql-connector)
       │
       ▼
 processing/ ─── holdings_processor.py  ← ETL: parse → resolve → bulk insert
               └── qoq_analyzer.py      ← Quarter-over-quarter change detection
       │
       ▼
 signals/   ──── activist_detector.py   ← 13G→13D flips, new activist entries
               └── consensus_tracker.py ← 5+ funds buying/selling same stock
       │
       ▼
 reports/   ──── excel_generator.py     ← 4-sheet openpyxl workbook
 dashboard/ ──── app.py                 ← Streamlit multi-page dashboard
```

---

## 🚀 Quick Start

### 1. Prerequisites
- Python 3.11+
- MySQL 8.0+
- VS Code (recommended)

### 2. Setup

```bash
# Clone and enter project
git clone https://github.com/yourusername/sec-intelligence-platform.git
cd sec-intelligence-platform

# Create virtual environment
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your MySQL credentials
```

### 3. Initialize Database

```bash
# Option A: via CLI
python main.py --setup-db

# Option B: via MySQL directly
mysql -u root -p < database/schema.sql
```

### 4. Ingest Your First Fund

```bash
# Berkshire Hathaway (CIK: 1067983)
python main.py --ingest --cik 1067983

# Renaissance Technologies
python main.py --ingest --cik 1037389
```

### 5. Generate Excel Report

```bash
python main.py --report --fund-id 1 --quarter Q1-2024
```

### 6. Launch Dashboard

```bash
streamlit run dashboard/app.py
# Opens at http://localhost:8501
```

---

## 🗄️ Database Schema

| Table                  | Description                                      |
|------------------------|--------------------------------------------------|
| `funds`                | Institutional investors (CIK, name, type)        |
| `securities`           | Stocks/instruments (CUSIP, ticker, company)      |
| `filings`              | SEC submission metadata (form, date, accession)  |
| `holdings`             | 13F positions (fund × security × quarter)        |
| `ownership_disclosures`| 13G/13D large ownership stakes                   |
| `signals`              | Derived alerts (activist, consensus, threshold)  |
| `qoq_changes`          | Quarter-over-quarter position deltas             |

---

## 📡 Key Signals Detected

| Signal | Form | Meaning |
|--------|------|---------|
| `13G_TO_13D_FLIP` | 13D | Passive investor turns activist — highest conviction signal |
| `NEW_ACTIVIST_POSITION` | 13D | First-time 5%+ stake with activist intent |
| `THRESHOLD_CROSSED_10PCT` | 13G/D | Ownership crosses key regulatory threshold |
| `CONSENSUS_BUY` | 13F | 5+ funds increased same position in same quarter |
| `CONSENSUS_SELL` | 13F | 5+ funds reduced same position |

---

## 🧱 Tech Stack

| Layer | Technology |
|-------|-----------|
| Language | Python 3.11 |
| Database | MySQL 8.0 |
| Data Processing | pandas, numpy |
| HTTP Client | requests + BeautifulSoup |
| Excel Reports | openpyxl |
| Dashboard | Streamlit + Plotly |
| Logging | loguru |
| Testing | pytest |

---

## 💼 Business Value

This platform replicates capabilities that typically cost **$50,000+/year** on Bloomberg Terminal or FactSet:
- Real-time 13F holdings tracking
- Activist investor early-warning system
- Institutional consensus signals
- Automated PDF/Excel reports

**Data Source:** SEC EDGAR (100% public, no API key required)

---

## 🧪 Running Tests

```bash
pytest tests/ -v
```

---

## 📁 Project Structure

```
sec_intelligence_platform/
├── config/             # Settings, constants
├── database/           # MySQL schema + connection pool
├── ingestion/          # SEC EDGAR API client + parsers
├── processing/         # Holdings ETL + QoQ analysis
├── signals/            # Activist & consensus detectors
├── reports/            # Excel report generator
├── dashboard/          # Streamlit app
├── utils/              # Logger, helpers
├── tests/              # Unit tests
├── output/excel/       # Generated reports
├── logs/               # Application logs
├── main.py             # CLI entry point
├── requirements.txt
└── .env.example
```

---

## 👨‍💻 Interview Talking Points

- **Domain knowledge:** Deep understanding of SEC filing types, investor behavior, regulatory triggers
- **System design:** Layered architecture (ingestion → processing → signals → reports)
- **Database design:** Normalized schema with indexes, views, bulk operations
- **Python OOP:** Each module is a clean class with single responsibility
- **Data engineering:** ETL pipeline, QoQ analysis, duplicate handling
- **Automation:** Excel reports generated programmatically from live data
- **Scale thinking:** Connection pooling, rate limiting, retry logic, bulk inserts
