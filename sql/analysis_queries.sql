-- P47 analysis queries (SQLite, SAMPLE warehouse contract_guard.db).
-- Reports read wh_* (accepted drops only); the guard tables explain
-- every gap.

-- 1. Verdict counts per source
SELECT source, decision, COUNT(*) AS drops
FROM drop_audit GROUP BY source, decision ORDER BY source, decision;

-- 2. Quarantine queue: what is held, who owns the fix
SELECT source, drop_date, rows_held, value_pkr_observed,
       breaking_checks, owner_role
FROM quarantine_log ORDER BY drop_date, source;

-- 3. Findings by check and severity
SELECT check_name, severity, COUNT(*) AS findings
FROM incident_log GROUP BY check_name, severity
ORDER BY severity, findings DESC;

-- 4. Daily loaded sales value (flagged gaps where orders quarantined)
SELECT a.drop_date,
       a.decision AS orders_decision,
       COALESCE(SUM(o.qty * o.unit_price_pkr - o.discount_pkr), 0)
           AS net_order_value_pkr
FROM drop_audit a
LEFT JOIN wh_orders o ON o.drop_date = a.drop_date
WHERE a.source = 'orders'
GROUP BY a.drop_date, a.decision
ORDER BY a.drop_date;

-- 5. Payments loaded per day (USD/stale/partial days are gaps, not zeros
--    pretending to be quiet days)
SELECT a.drop_date, a.decision AS payments_decision,
       COALESCE(SUM(p.amount_pkr), 0) AS payments_pkr,
       COUNT(p.payment_id) AS payments_loaded
FROM drop_audit a
LEFT JOIN wh_payments p ON p.drop_date = a.drop_date
WHERE a.source = 'payments'
GROUP BY a.drop_date, a.decision
ORDER BY a.drop_date;

-- 6. Inventory valuation per accepted snapshot (never sum snapshots)
SELECT snapshot_date,
       SUM(qty_on_hand * unit_cost_pkr) AS valuation_pkr,
       SUM(qty_on_hand) AS units_on_hand
FROM wh_inventory
GROUP BY snapshot_date
ORDER BY snapshot_date;

-- 7. Contract versions in force and their owners
SELECT source, version, effective_from, effective_to, owner_role,
       contract_file
FROM contract_registry ORDER BY source, version;

-- 8. Promo-code uptake since approved contract v2 (2026-11-20)
SELECT drop_date, contract_version, COUNT(*) AS orders,
       SUM(CASE WHEN promo_code IS NOT NULL THEN 1 ELSE 0 END)
           AS with_promo
FROM wh_orders
GROUP BY drop_date, contract_version
ORDER BY drop_date;

-- 9. Alert history (simulated channel in this SAMPLE pack)
SELECT raised_at, source, drop_date, severity, recipient_role, channel
FROM alert_log ORDER BY drop_date, source;

-- 10. Reconciliation: rows in drops = rows loaded + rows held
SELECT source,
       SUM(rows_in_drop) AS rows_in_drops,
       SUM(loaded_rows) AS rows_loaded,
       SUM(rows_in_drop - loaded_rows) AS rows_held
FROM drop_audit GROUP BY source;
