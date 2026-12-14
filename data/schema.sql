-- P47 warehouse + guard DDL (SQLite). SAMPLE pack.
-- Only ACCEPT / ACCEPT_WITH_WARNING drops ever reach wh_* tables.
-- Quarantined drops land in quarantine_log with their findings and
-- are never loaded, so reports can show a flagged gap instead of a
-- silently wrong number.

CREATE TABLE contract_registry (
    source           TEXT NOT NULL,
    version          INTEGER NOT NULL,
    effective_from   TEXT NOT NULL,
    effective_to     TEXT,
    owner_role       TEXT NOT NULL,
    consumer_role    TEXT NOT NULL,
    grain            TEXT NOT NULL,
    key_columns      TEXT NOT NULL,
    contract_file    TEXT NOT NULL,
    PRIMARY KEY (source, version)
);

CREATE TABLE drop_audit (
    source             TEXT NOT NULL,
    drop_date          TEXT NOT NULL,
    file_name          TEXT NOT NULL,
    contract_version   INTEGER NOT NULL,
    rows_in_drop       INTEGER NOT NULL,
    decision           TEXT NOT NULL
        CHECK (decision IN ('ACCEPT','ACCEPT_WITH_WARNING','QUARANTINE')),
    breaking_findings  INTEGER NOT NULL,
    warning_findings   INTEGER NOT NULL,
    value_pkr_observed INTEGER,
    loaded_rows        INTEGER NOT NULL,
    PRIMARY KEY (source, drop_date)
);

CREATE TABLE incident_log (
    source           TEXT NOT NULL,
    drop_date        TEXT NOT NULL,
    contract_version INTEGER NOT NULL,
    check_name       TEXT NOT NULL,
    severity         TEXT NOT NULL CHECK (severity IN ('BREAKING','NON_BREAKING')),
    detail           TEXT NOT NULL,
    decision         TEXT NOT NULL
);

CREATE TABLE quarantine_log (
    source             TEXT NOT NULL,
    drop_date          TEXT NOT NULL,
    file_name          TEXT NOT NULL,
    contract_version   INTEGER NOT NULL,
    rows_held          INTEGER NOT NULL,
    value_pkr_observed INTEGER,
    breaking_checks    TEXT NOT NULL,
    owner_role         TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'held_not_loaded'
);

CREATE TABLE alert_log (
    alert_id    INTEGER PRIMARY KEY,
    raised_at   TEXT NOT NULL,   -- simulated in this SAMPLE pack
    source      TEXT NOT NULL,
    drop_date   TEXT NOT NULL,
    severity    TEXT NOT NULL,
    recipient_role TEXT NOT NULL,
    channel     TEXT NOT NULL,   -- 'simulated_log_only' in this pack
    message     TEXT NOT NULL
);

-- Warehouse tables: accepted drops only, loaded by column name.
-- Extra uncontracted columns are NOT loaded; missing optional
-- contract columns load as NULL.
CREATE TABLE wh_orders (
    order_id       TEXT NOT NULL,
    order_date     TEXT NOT NULL,
    customer_id    TEXT,
    sku            TEXT NOT NULL,
    qty            INTEGER NOT NULL,
    unit_price_pkr INTEGER NOT NULL,
    discount_pkr   INTEGER NOT NULL,
    status         TEXT NOT NULL,
    channel        TEXT NOT NULL,
    warehouse_code TEXT NOT NULL,
    promo_code     TEXT,
    drop_date      TEXT NOT NULL,
    contract_version INTEGER NOT NULL,
    PRIMARY KEY (order_id)
);

CREATE TABLE wh_payments (
    payment_id     TEXT NOT NULL,
    payment_date   TEXT NOT NULL,
    order_id       TEXT NOT NULL,
    amount_pkr     INTEGER NOT NULL,
    method         TEXT NOT NULL,
    currency       TEXT NOT NULL,
    reference      TEXT NOT NULL,
    drop_date      TEXT NOT NULL,
    contract_version INTEGER NOT NULL,
    PRIMARY KEY (payment_id)
);

CREATE TABLE wh_inventory (
    sku            TEXT NOT NULL,
    warehouse_code TEXT NOT NULL,
    snapshot_date  TEXT NOT NULL,
    qty_on_hand    INTEGER NOT NULL,
    qty_reserved   INTEGER NOT NULL,
    unit_cost_pkr  INTEGER NOT NULL,
    reorder_level  INTEGER NOT NULL,
    drop_date      TEXT NOT NULL,
    contract_version INTEGER NOT NULL,
    PRIMARY KEY (sku, warehouse_code, snapshot_date)
);
