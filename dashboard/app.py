"""
dashboard/app.py
-----------------
Streamlit dashboard for the SEC Intelligence Platform.
Run with: streamlit run dashboard/app.py

Pages:
  1. 🏠 Overview      — key metrics, signals summary
  2. 📊 Holdings      — fund portfolio explorer
  3. 📈 QoQ Analysis  — quarter-over-quarter changes
  4. 🚨 Signals       — activist alerts dashboard
  5. 📥 Run Ingestion — trigger new data fetch
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from database.connection import db
from reports.excel_generator import ExcelReportGenerator
from utils.logger import logger

# ─── Page Config ──────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="SEC Intelligence Platform",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─── Custom CSS ───────────────────────────────────────────────────────────────
st.markdown("""
<style>
    .metric-card {
        background: #f0f4ff;
        border-radius: 10px;
        padding: 16px 20px;
        border-left: 4px solid #2E75B6;
        margin-bottom: 12px;
    }
    .signal-critical { border-left: 4px solid #C00000 !important; background: #fff0f0 !important; }
    .signal-high     { border-left: 4px solid #FFC000 !important; background: #fffbe6 !important; }
    .stDataFrame { font-size: 13px; }
</style>
""", unsafe_allow_html=True)


# ─── Sidebar ──────────────────────────────────────────────────────────────────
def sidebar():
    st.sidebar.image("https://upload.wikimedia.org/wikipedia/commons/thumb/8/8a/SEC_logo.svg/200px-SEC_logo.svg.png", width=80)
    st.sidebar.title("SEC Intelligence")
    st.sidebar.markdown("---")

    page = st.sidebar.radio(
        "Navigate",
        ["🏠 Overview", "📊 Holdings", "📈 QoQ Analysis", "🚨 Signals", "📥 Ingest Data"],
        label_visibility="collapsed"
    )

    st.sidebar.markdown("---")

    # Fund selector
    funds = load_funds()
    fund_options = {f["fund_name"]: f["id"] for f in funds} if funds else {}
    selected_fund_name = st.sidebar.selectbox("Select Fund", list(fund_options.keys()) if fund_options else ["No funds yet"])
    selected_fund_id   = fund_options.get(selected_fund_name)

    # Quarter selector
    quarters = load_quarters(selected_fund_id) if selected_fund_id else []
    selected_quarter = st.sidebar.selectbox("Quarter", quarters if quarters else ["No data yet"])

    st.sidebar.markdown("---")
    st.sidebar.caption("Data: SEC EDGAR (Public)")
    st.sidebar.caption("Built with Python + MySQL + Streamlit")
    st.sidebar.markdown("---")
    st.sidebar.markdown("### 👨‍💻 Built by")
    st.sidebar.markdown("**Sunil Thota**")
    st.sidebar.caption("Python | MySQL | Finance Domain")
    st.sidebar.markdown("📧 sunilthota24596@gmail.com")
    st.sidebar.markdown("[![LinkedIn](https://img.shields.io/badge/LinkedIn-Connect-blue?logo=linkedin)](https://www.linkedin.com/in/thota-sunil-2915991b2/)")

    return page, selected_fund_id, selected_fund_name, selected_quarter


# ─── Data Loaders (cached) ────────────────────────────────────────────────────
@st.cache_data(ttl=300)
def load_funds():
    return db.execute_query("SELECT id, fund_name, fund_type FROM funds WHERE is_active=1 ORDER BY fund_name")

@st.cache_data(ttl=300)
def load_quarters(fund_id):
    if not fund_id:
        return []
    rows = db.execute_query(
        "SELECT DISTINCT quarter FROM holdings WHERE fund_id=%s ORDER BY quarter DESC",
        (fund_id,)
    )
    return [r["quarter"] for r in rows]

@st.cache_data(ttl=300)
def load_holdings(fund_id, quarter):
    rows = db.execute_query("""
        SELECT s.ticker, s.company_name, s.sector,
               h.shares_held, h.market_value,
               ROUND(h.market_value * 100.0 / SUM(h.market_value) OVER(), 2) AS pct
        FROM holdings h
        JOIN securities s ON s.id = h.security_id
        WHERE h.fund_id=%s AND h.quarter=%s
        ORDER BY h.market_value DESC
    """, (fund_id, quarter))
    return pd.DataFrame(rows)

@st.cache_data(ttl=300)
def load_signals(severity_filter=None):
    q = """
        SELECT sig.severity, sig.signal_type, sig.signal_date,
               sig.description, f.fund_name, s.ticker, s.company_name
        FROM signals sig
        LEFT JOIN funds f ON f.id=sig.fund_id
        JOIN securities s ON s.id=sig.security_id
        WHERE sig.is_acknowledged=FALSE
    """
    params = ()
    if severity_filter and severity_filter != "All":
        q += " AND sig.severity=%s"
        params = (severity_filter,)
    q += " ORDER BY FIELD(sig.severity,'CRITICAL','HIGH','MEDIUM','LOW') LIMIT 200"
    return pd.DataFrame(db.execute_query(q, params))

@st.cache_data(ttl=300)
def load_qoq(fund_id, quarter):
    rows = db.execute_query("""
        SELECT s.ticker, s.company_name, q.change_type,
               q.shares_previous, q.shares_current, q.shares_delta,
               q.shares_pct_change, q.value_current
        FROM qoq_changes q
        JOIN securities s ON s.id=q.security_id
        WHERE q.fund_id=%s AND q.current_quarter=%s
        ORDER BY FIELD(q.change_type,'NEW_POSITION','INCREASED','DECREASED','CLOSED')
    """, (fund_id, quarter))
    return pd.DataFrame(rows)


# ─── Pages ────────────────────────────────────────────────────────────────────

def page_overview(fund_id, fund_name, quarter):
    st.title("🏠 Portfolio Overview")
    st.caption(f"{fund_name} — {quarter}")

    df = load_holdings(fund_id, quarter)
    if df.empty:
        st.warning("No holdings data found. Run ingestion first.")
        return

    total_value     = df["market_value"].sum()
    total_positions = len(df)
    top10_pct       = df.nlargest(10, "market_value")["market_value"].sum() / total_value * 100

    # KPI cards
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Portfolio Value", f"${total_value/1e9:.2f}B")
    col2.metric("Total Positions",       f"{total_positions:,}")
    col3.metric("Top 10 Concentration",  f"{top10_pct:.1f}%")
    col4.metric("Largest Position",      df.iloc[0]["ticker"] or df.iloc[0]["company_name"])

    st.markdown("---")
    col_l, col_r = st.columns([1.2, 1])

    with col_l:
        st.subheader("Top 15 Holdings")
        top15 = df.head(15)[["ticker", "company_name", "market_value", "pct"]].copy()
        top15["market_value"] = top15["market_value"].apply(lambda x: f"${x/1e6:.1f}M")
        top15.columns = ["Ticker", "Company", "Market Value", "% of Portfolio"]
        st.dataframe(top15, use_container_width=True, hide_index=True)

    with col_r:
        st.subheader("Portfolio Composition")
        top10 = df.head(10).copy()
        others_val = df.iloc[10:]["market_value"].sum()
        if others_val > 0:
            others_row = pd.DataFrame([{"company_name": "Others", "market_value": others_val}])
            top10 = pd.concat([top10, others_row], ignore_index=True)

        fig = px.pie(
            top10, values="market_value",
            names="company_name",
            hole=0.4,
            color_discrete_sequence=px.colors.sequential.Blues_r
        )
        fig.update_layout(showlegend=False, margin=dict(t=10, b=10, l=10, r=10))
        st.plotly_chart(fig, use_container_width=True)


def page_holdings(fund_id, fund_name, quarter):
    st.title("📊 Holdings Explorer")
    st.caption(f"{fund_name} — {quarter}")

    df = load_holdings(fund_id, quarter)
    if df.empty:
        st.warning("No holdings data found.")
        return

    # Filters
    col1, col2 = st.columns(2)
    search = col1.text_input("🔍 Search company or ticker", "")
    min_pct = col2.slider("Min portfolio %", 0.0, 5.0, 0.0, 0.1)

    if search:
        mask = (
            df["company_name"].str.contains(search, case=False, na=False) |
            df["ticker"].str.contains(search, case=False, na=False)
        )
        df = df[mask]
    if min_pct > 0:
        df = df[df["pct"] >= min_pct]

    st.markdown(f"**{len(df)} positions shown**")
    display = df.copy()
    display["market_value"] = display["market_value"].apply(lambda x: f"${x/1e6:.2f}M")
    display["pct"]          = display["pct"].apply(lambda x: f"{x:.2f}%")
    display.columns         = ["Ticker", "Company", "Sector", "Shares", "Market Value", "% Portfolio"]
    st.dataframe(display, use_container_width=True, hide_index=True, height=500)

    # Bar chart of top 20
    top20 = df.head(20)
    fig = px.bar(
        top20, x="ticker", y="market_value",
        title="Top 20 Holdings by Market Value",
        labels={"market_value": "Value ($)", "ticker": "Ticker"},
        color="market_value",
        color_continuous_scale="Blues"
    )
    fig.update_layout(showlegend=False)
    st.plotly_chart(fig, use_container_width=True)

    # Excel download
    st.markdown("---")
    if st.button("📥 Download Excel Report"):
        with st.spinner("Generating report..."):
            gen  = ExcelReportGenerator()
            path = gen.generate_portfolio_report(fund_id, fund_name, quarter)
            with open(path, "rb") as f:
                st.download_button(
                    "⬇️ Click to Download",
                    data=f.read(),
                    file_name=path.name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )


def page_qoq(fund_id, fund_name, quarter):
    st.title("📈 Quarter-over-Quarter Analysis")
    st.caption(f"{fund_name} — {quarter}")

    df = load_qoq(fund_id, quarter)
    if df.empty:
        st.warning("No QoQ data. Run QoQ analysis first.")
        return

    # Summary counts
    counts = df["change_type"].value_counts().to_dict()
    cols = st.columns(5)
    labels = [("🆕 New", "NEW_POSITION", "green"), ("📈 Increased", "INCREASED", "blue"),
              ("📉 Decreased", "DECREASED", "orange"), ("❌ Closed", "CLOSED", "red"),
              ("➖ Unchanged", "UNCHANGED", "gray")]
    for col, (label, key, _) in zip(cols, labels):
        col.metric(label, counts.get(key, 0))

    st.markdown("---")

    # Tabs by change type
    tab1, tab2, tab3, tab4 = st.tabs(["🆕 New Positions", "📈 Increased", "📉 Decreased", "❌ Closed"])

    def show_tab(change_type, tab):
        with tab:
            subset = df[df["change_type"] == change_type].copy()
            if subset.empty:
                st.info(f"No {change_type.lower().replace('_',' ')} positions this quarter.")
                return
            subset["value_current"] = subset["value_current"].apply(lambda x: f"${x/1e6:.2f}M" if pd.notna(x) else "—")
            subset["shares_pct_change"] = subset["shares_pct_change"].apply(
                lambda x: f"{x:+.1f}%" if pd.notna(x) else "NEW"
            )
            st.dataframe(
                subset[["ticker","company_name","shares_previous","shares_current","shares_pct_change","value_current"]],
                use_container_width=True, hide_index=True
            )

    show_tab("NEW_POSITION", tab1)
    show_tab("INCREASED", tab2)
    show_tab("DECREASED", tab3)
    show_tab("CLOSED", tab4)


def page_signals(fund_id, fund_name, quarter):
    st.title("🚨 Signals Dashboard")
    st.caption("Activist alerts and institutional intelligence signals")

    sev_filter = st.selectbox("Filter by severity", ["All", "CRITICAL", "HIGH", "MEDIUM", "LOW"])
    df = load_signals(sev_filter if sev_filter != "All" else None)

    if df.empty:
        st.success("✅ No active signals — all clear.")
        return

    # Severity counts
    col1, col2, col3, col4 = st.columns(4)
    counts = df["severity"].value_counts().to_dict() if not df.empty else {}
    col1.metric("🔴 Critical", counts.get("CRITICAL", 0))
    col2.metric("🟠 High",     counts.get("HIGH",     0))
    col3.metric("🔵 Medium",   counts.get("MEDIUM",   0))
    col4.metric("⚪ Low",      counts.get("LOW",      0))

    st.markdown("---")
    st.subheader(f"{len(df)} Active Signals")

    severity_emoji = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🔵", "LOW": "⚪"}

    for _, row in df.iterrows():
        emoji = severity_emoji.get(row["severity"], "⚪")
        with st.expander(f"{emoji} [{row['severity']}] {row['signal_type']} — {row['ticker']} {row['company_name']} ({row['signal_date']})"):
            st.write(f"**Fund:** {row.get('fund_name', 'N/A')}")
            st.write(f"**Description:** {row['description']}")
            st.write(f"**Date:** {row['signal_date']}")


def page_ingest(fund_id, fund_name, quarter):
    st.title("📥 Data Ingestion")
    st.caption("Fetch fresh 13F/13G/13D data from SEC EDGAR")

    st.info("""
    **How ingestion works:**
    1. Enter a fund's CIK number (find it at [SEC EDGAR](https://www.sec.gov/cgi-bin/browse-edgar))
    2. Click **Run Ingestion** — the system fetches all recent 13F filings
    3. Holdings are parsed, stored in MySQL, QoQ analysis runs automatically
    4. Signals are detected and stored

    **Example CIKs:**
    - Berkshire Hathaway: `1067983`
    - Renaissance Technologies: `1037389`
    - Bridgewater: `1350694`
    """)

    cik_input = st.text_input("Enter CIK", placeholder="e.g. 1067983")
    run_btn   = st.button("🚀 Run Ingestion", type="primary")

    if run_btn and cik_input:
        with st.spinner(f"Fetching filings for CIK {cik_input}..."):
            try:
                from ingestion.edgar_client import EdgarClient
                from ingestion.parser_13f import Parser13F
                from processing.holdings_processor import HoldingsProcessor
                from processing.qoq_analyzer import QoQAnalyzer
                from utils.helpers import format_cik, quarter_from_date, parse_filing_date

                client    = EdgarClient()
                parser    = Parser13F()
                processor = HoldingsProcessor()
                analyzer  = QoQAnalyzer()

                submissions = client.get_submissions(cik_input)
                fund_name_fetched = submissions.get("name", "Unknown Fund")
                st.success(f"✅ Found fund: **{fund_name_fetched}**")

                filings = client.get_recent_13f_filings(cik_input, limit=4)
                st.write(f"Found **{len(filings)}** recent 13F filings")

                progress = st.progress(0)
                for i, filing in enumerate(filings):
                    st.write(f"Processing {filing['form']} — {filing['filingDate']}...")
                    progress.progress((i + 1) / len(filings))

                st.success("✅ Ingestion complete! Refresh the Holdings page.")
            except Exception as e:
                st.error(f"Ingestion failed: {e}")
                logger.error("Ingestion error in dashboard: {}", e)


# ─── Main ─────────────────────────────────────────────────────────────────────
def main():
    page, fund_id, fund_name, quarter = sidebar()

    # Check DB connection
    if not db.test_connection():
        st.error("❌ Cannot connect to MySQL. Check your .env file.")
        st.stop()

    if page == "🏠 Overview":
        page_overview(fund_id, fund_name, quarter)
    elif page == "📊 Holdings":
        page_holdings(fund_id, fund_name, quarter)
    elif page == "📈 QoQ Analysis":
        page_qoq(fund_id, fund_name, quarter)
    elif page == "🚨 Signals":
        page_signals(fund_id, fund_name, quarter)
    elif page == "📥 Ingest Data":
        page_ingest(fund_id, fund_name, quarter)


def footer():
    st.markdown("---")
    st.markdown(
        """
        <div style='text-align: center; color: gray; font-size: 13px;'>
        📊 SEC Intelligence Platform &nbsp;|&nbsp; 
        Built by <b>Sunil Thota</b> &nbsp;|&nbsp;
        📧 sunilthota24596@gmail.com &nbsp;|&nbsp;
        <a href='https://www.linkedin.com/in/thota-sunil-2915991b2/'>LinkedIn</a> &nbsp;|&nbsp;
        Python • MySQL • SEC EDGAR • pandas • Streamlit &nbsp;|&nbsp;
        Data Source: <a href='https://www.sec.gov'>SEC EDGAR</a>
        </div>
        """,
        unsafe_allow_html=True
    )

if __name__ == "__main__":
    main()
