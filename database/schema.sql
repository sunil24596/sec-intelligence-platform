-- ============================================================
-- SEC Intelligence Platform — MySQL Schema
-- ============================================================
-- Run this once to set up all tables.
-- Command: mysql -u root -p sec_intelligence < database/schema.sql

CREATE DATABASE IF NOT EXISTS sec_intelligence
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE sec_intelligence;

-- ─── 1. Funds (institutional investors / hedge funds) ────────────────────────
CREATE TABLE IF NOT EXISTS funds (
    id              INT UNSIGNED    AUTO_INCREMENT PRIMARY KEY,
    cik             VARCHAR(10)     NOT NULL UNIQUE COMMENT 'SEC Central Index Key (zero-padded to 10 digits)',
    fund_name       VARCHAR(255)    NOT NULL,
    fund_type       ENUM('hedge_fund','mutual_fund','pension','bank','insurance','other') DEFAULT 'other',
    city            VARCHAR(100),
    state           VARCHAR(50),
    country         VARCHAR(50)     DEFAULT 'US',
    is_active       BOOLEAN         DEFAULT TRUE,
    created_at      TIMESTAMP       DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP       DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    INDEX idx_cik (cik),
    INDEX idx_fund_name (fund_name),
    INDEX idx_is_active (is_active)
) COMMENT = 'Institutional investors tracked from SEC filings';


-- ─── 2. Securities (stocks / ETFs held) ──────────────────────────────────────
CREATE TABLE IF NOT EXISTS securities (
    id              INT UNSIGNED    AUTO_INCREMENT PRIMARY KEY,
    cusip           VARCHAR(9)      NOT NULL UNIQUE COMMENT '9-character CUSIP identifier',
    ticker          VARCHAR(10),
    company_name    VARCHAR(255)    NOT NULL,
    security_type   ENUM('COM','PUT','CALL','PRN','WAR','UNT','MFN','OTH') DEFAULT 'COM' COMMENT 'Share class from 13F',
    exchange        VARCHAR(20),
    sector          VARCHAR(100),
    created_at      TIMESTAMP       DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP       DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    INDEX idx_cusip (cusip),
    INDEX idx_ticker (ticker),
    INDEX idx_company_name (company_name)
) COMMENT = 'Securities (stocks/instruments) held by institutional investors';


-- ─── 3. Filings (metadata for each SEC submission) ───────────────────────────
CREATE TABLE IF NOT EXISTS filings (
    id              INT UNSIGNED    AUTO_INCREMENT PRIMARY KEY,
    fund_id         INT UNSIGNED    NOT NULL,
    form_type       ENUM('13F-HR','13G','13D','SC 13G','SC 13D','13F-HR/A') NOT NULL,
    accession_number VARCHAR(25)    NOT NULL UNIQUE COMMENT 'SEC accession number e.g. 0001067983-24-000011',
    filing_date     DATE            NOT NULL,
    period_of_report DATE           COMMENT 'Quarter-end date the filing covers',
    quarter         VARCHAR(7)      COMMENT 'Derived label e.g. Q1-2024',
    total_value_usd BIGINT UNSIGNED COMMENT 'Total portfolio value in thousands USD (from 13F cover page)',
    total_holdings  INT UNSIGNED    COMMENT 'Number of distinct positions',
    document_url    VARCHAR(500),
    status          ENUM('pending','parsed','failed') DEFAULT 'pending',
    created_at      TIMESTAMP       DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (fund_id) REFERENCES funds(id) ON DELETE CASCADE,
    INDEX idx_fund_id (fund_id),
    INDEX idx_form_type (form_type),
    INDEX idx_filing_date (filing_date),
    INDEX idx_period_of_report (period_of_report),
    INDEX idx_quarter (quarter),
    INDEX idx_status (status)
) COMMENT = 'SEC filing submissions metadata';


-- ─── 4. Holdings (13F positions — fund owns X shares of Y stock) ─────────────
CREATE TABLE IF NOT EXISTS holdings (
    id              INT UNSIGNED    AUTO_INCREMENT PRIMARY KEY,
    filing_id       INT UNSIGNED    NOT NULL,
    fund_id         INT UNSIGNED    NOT NULL,
    security_id     INT UNSIGNED    NOT NULL,
    period_of_report DATE           NOT NULL,
    quarter         VARCHAR(7)      NOT NULL,
    shares_held     BIGINT UNSIGNED NOT NULL    COMMENT 'Number of shares',
    market_value    BIGINT UNSIGNED NOT NULL    COMMENT 'Market value in thousands USD',
    investment_discretion ENUM('SOLE','SHARED','OTHER') DEFAULT 'SOLE',
    voting_authority_sole   BIGINT UNSIGNED DEFAULT 0,
    voting_authority_shared BIGINT UNSIGNED DEFAULT 0,
    voting_authority_none   BIGINT UNSIGNED DEFAULT 0,
    created_at      TIMESTAMP       DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (filing_id)  REFERENCES filings(id)   ON DELETE CASCADE,
    FOREIGN KEY (fund_id)    REFERENCES funds(id)      ON DELETE CASCADE,
    FOREIGN KEY (security_id) REFERENCES securities(id) ON DELETE CASCADE,

    UNIQUE KEY uq_holding (fund_id, security_id, quarter),
    INDEX idx_fund_id (fund_id),
    INDEX idx_security_id (security_id),
    INDEX idx_quarter (quarter),
    INDEX idx_period_of_report (period_of_report),
    INDEX idx_market_value (market_value)
) COMMENT = '13F holdings — each row is one fund-security-quarter position';


-- ─── 5. Ownership (13G/13D — large ownership stake disclosures) ──────────────
CREATE TABLE IF NOT EXISTS ownership_disclosures (
    id              INT UNSIGNED    AUTO_INCREMENT PRIMARY KEY,
    filing_id       INT UNSIGNED    NOT NULL,
    fund_id         INT UNSIGNED    NOT NULL,
    security_id     INT UNSIGNED    NOT NULL,
    form_type       ENUM('13G','13D','SC 13G','SC 13D') NOT NULL,
    filing_date     DATE            NOT NULL,
    event_date      DATE            COMMENT 'Date ownership crossed the threshold',
    shares_owned    BIGINT UNSIGNED NOT NULL,
    percent_owned   DECIMAL(5,2)    NOT NULL    COMMENT 'Percentage of class owned',
    is_activist     BOOLEAN         DEFAULT FALSE COMMENT 'TRUE for 13D (active intent)',
    purpose_of_transaction TEXT     COMMENT 'Item 4 narrative from 13D',
    created_at      TIMESTAMP       DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (filing_id)   REFERENCES filings(id)    ON DELETE CASCADE,
    FOREIGN KEY (fund_id)     REFERENCES funds(id)       ON DELETE CASCADE,
    FOREIGN KEY (security_id) REFERENCES securities(id)  ON DELETE CASCADE,

    INDEX idx_fund_id (fund_id),
    INDEX idx_security_id (security_id),
    INDEX idx_form_type (form_type),
    INDEX idx_filing_date (filing_date),
    INDEX idx_is_activist (is_activist),
    INDEX idx_percent_owned (percent_owned)
) COMMENT = 'Large ownership disclosures from 13G and 13D filings';


-- ─── 6. Signals (derived alerts — analyst-ready output) ──────────────────────
CREATE TABLE IF NOT EXISTS signals (
    id              INT UNSIGNED    AUTO_INCREMENT PRIMARY KEY,
    signal_type     VARCHAR(50)     NOT NULL COMMENT 'e.g. 13G_TO_13D_FLIP, CONSENSUS_BUY, NEW_POSITION',
    fund_id         INT UNSIGNED,
    security_id     INT UNSIGNED    NOT NULL,
    quarter         VARCHAR(7),
    signal_date     DATE            NOT NULL,
    description     TEXT,
    severity        ENUM('LOW','MEDIUM','HIGH','CRITICAL') DEFAULT 'MEDIUM',
    is_acknowledged BOOLEAN         DEFAULT FALSE,
    metadata_json   JSON            COMMENT 'Extra context — fund list, pct change, etc.',
    created_at      TIMESTAMP       DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (fund_id)     REFERENCES funds(id)       ON DELETE SET NULL,
    FOREIGN KEY (security_id) REFERENCES securities(id)  ON DELETE CASCADE,

    INDEX idx_signal_type (signal_type),
    INDEX idx_security_id (security_id),
    INDEX idx_signal_date (signal_date),
    INDEX idx_severity (severity),
    INDEX idx_is_acknowledged (is_acknowledged)
) COMMENT = 'Derived signals — activist entry, consensus buys, large new positions';


-- ─── 7. QoQ Changes (quarter-over-quarter holding deltas) ────────────────────
CREATE TABLE IF NOT EXISTS qoq_changes (
    id                  INT UNSIGNED    AUTO_INCREMENT PRIMARY KEY,
    fund_id             INT UNSIGNED    NOT NULL,
    security_id         INT UNSIGNED    NOT NULL,
    current_quarter     VARCHAR(7)      NOT NULL,
    previous_quarter    VARCHAR(7),
    shares_current      BIGINT,
    shares_previous     BIGINT,
    shares_delta        BIGINT,
    shares_pct_change   DECIMAL(8,2),
    value_current       BIGINT,
    value_previous      BIGINT,
    value_delta         BIGINT,
    change_type         ENUM('NEW_POSITION','INCREASED','DECREASED','CLOSED','UNCHANGED') NOT NULL,
    created_at          TIMESTAMP       DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (fund_id)     REFERENCES funds(id)       ON DELETE CASCADE,
    FOREIGN KEY (security_id) REFERENCES securities(id)  ON DELETE CASCADE,

    UNIQUE KEY uq_qoq (fund_id, security_id, current_quarter),
    INDEX idx_fund_id (fund_id),
    INDEX idx_security_id (security_id),
    INDEX idx_current_quarter (current_quarter),
    INDEX idx_change_type (change_type),
    INDEX idx_shares_pct_change (shares_pct_change)
) COMMENT = 'Quarter-over-quarter position changes per fund per security';

-- ─── Useful Views ─────────────────────────────────────────────────────────────

-- Top holdings by market value for current quarter
CREATE OR REPLACE VIEW vw_top_holdings AS
SELECT
    f.fund_name,
    s.ticker,
    s.company_name,
    h.quarter,
    h.shares_held,
    h.market_value,
    RANK() OVER (PARTITION BY h.fund_id, h.quarter ORDER BY h.market_value DESC) AS rank_in_portfolio
FROM holdings h
JOIN funds      f ON f.id = h.fund_id
JOIN securities s ON s.id = h.security_id;


-- Active activist positions (13D filings)
CREATE OR REPLACE VIEW vw_activist_positions AS
SELECT
    f.fund_name,
    s.ticker,
    s.company_name,
    od.filing_date,
    od.percent_owned,
    od.shares_owned,
    od.purpose_of_transaction
FROM ownership_disclosures od
JOIN funds      f ON f.id = od.fund_id
JOIN securities s ON s.id = od.security_id
WHERE od.form_type IN ('13D','SC 13D')
ORDER BY od.filing_date DESC;


-- Unacknowledged high-priority signals
CREATE OR REPLACE VIEW vw_active_signals AS
SELECT
    sig.signal_type,
    sig.severity,
    sig.signal_date,
    sig.description,
    f.fund_name,
    s.ticker,
    s.company_name
FROM signals sig
LEFT JOIN funds      f ON f.id = sig.fund_id
JOIN      securities s ON s.id = sig.security_id
WHERE sig.is_acknowledged = FALSE
ORDER BY
    FIELD(sig.severity, 'CRITICAL','HIGH','MEDIUM','LOW'),
    sig.signal_date DESC;

