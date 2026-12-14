# P47 data (SAMPLE)

All files are synthetic SAMPLE data for Hazara Distribution Co,
Abbottabad — a fictional wholesale distributor. Generated
deterministically by `src/generate_data.py` (seed 47). Money is
whole PKR unless a planted drift says otherwise (USD payments on
2026-11-10, paisa inventory costs on 2026-11-22 — both quarantined,
never loaded).

Three source systems drop one CSV a day, 2026-11-01 → 2026-11-30:
orders (ERP), payments (bank/gateway), inventory (WMS snapshot) =
90 drops. The full simulated landing zone (`data/landing/*.csv`)
and the built warehouse (`data/processed/contract_guard.db`) are
generated locally and are NOT stored in the repo; rebuild both with
`python3 src/run_all.py`. The repo carries 26 representative drops
in `data/raw/` — clean day 1 per source, every drift day, and the
approved contract-v2 day — byte-identical copies of the landing
drops (the checks prove it).

| File pattern | What it is |
|---|---|
| `raw/orders_2026-11-01_clean_SAMPLE.csv` | Clean orders drop under contract v1 |
| `raw/orders_2026-11-05_column_order_shuffle_SAMPLE.csv` | Non-breaking: columns shuffled, loads by name |
| `raw/orders_2026-11-08_new_nullable_column_SAMPLE.csv` | Non-breaking: extra `delivery_note` column |
| `raw/orders_2026-11-12_column_renamed_SAMPLE.csv` | Breaking: `unit_price_pkr` → `price_pkr` |
| `raw/orders_2026-11-15_enum_value_added_SAMPLE.csv` | Breaking: unapproved status `partially_dispatched` |
| `raw/orders_2026-11-18_type_change_text_SAMPLE.csv` | Breaking: `discount_pkr` as comma-formatted text |
| `raw/orders_2026-11-20_approved_contract_v2_SAMPLE.csv` | Approved change: first drop under orders contract v2 (`promo_code`) |
| `raw/orders_2026-11-23_duplicate_keys_SAMPLE.csv` | Breaking: 8 duplicate `order_id` values |
| `raw/orders_2026-11-26_null_rate_spike_SAMPLE.csv` | Breaking: `customer_id` blank on ~35% of rows |
| `raw/orders_2026-11-28_date_format_change_SAMPLE.csv` | Breaking: `order_date` as DD/MM/YYYY |
| `raw/payments_2026-11-01_clean_SAMPLE.csv` | Clean payments drop under contract v1 |
| `raw/payments_2026-11-06_column_order_shuffle_SAMPLE.csv` | Non-breaking: columns shuffled |
| `raw/payments_2026-11-10_currency_change_SAMPLE.csv` | Breaking: currency PKR → USD, amounts shrink |
| `raw/payments_2026-11-14_column_dropped_SAMPLE.csv` | Breaking: `reference` column dropped |
| `raw/payments_2026-11-17_row_count_collapse_SAMPLE.csv` | Breaking: only 6 rows (partial file) |
| `raw/payments_2026-11-21_enum_value_added_SAMPLE.csv` | Breaking: unapproved method `raast` |
| `raw/payments_2026-11-25_negative_amounts_SAMPLE.csv` | Breaking: 12 negative `amount_pkr` values |
| `raw/payments_2026-11-29_stale_drop_SAMPLE.csv` | Breaking: every `payment_date` 7 days old |
| `raw/inventory_2026-11-01_clean_SAMPLE.csv` | Clean inventory snapshot under contract v1 |
| `raw/inventory_2026-11-07_new_nullable_column_SAMPLE.csv` | Non-breaking: extra `bin_location` column |
| `raw/inventory_2026-11-11_type_widening_SAMPLE.csv` | Non-breaking: `qty_on_hand` as integral decimals |
| `raw/inventory_2026-11-13_column_renamed_SAMPLE.csv` | Breaking: `sku` → `item_code` |
| `raw/inventory_2026-11-16_negative_stock_SAMPLE.csv` | Breaking: 15 negative `qty_on_hand` rows |
| `raw/inventory_2026-11-19_duplicate_keys_SAMPLE.csv` | Breaking: 10 duplicate sku+warehouse keys |
| `raw/inventory_2026-11-22_unit_change_paisa_SAMPLE.csv` | Breaking: `unit_cost_pkr` in paisa (×100) |
| `raw/inventory_2026-11-27_enum_value_added_SAMPLE.csv` | Breaking: unapproved warehouse `WH-03` |
| `raw/data_manifest.json` | Planted-truth manifest (seed, all 90 drops, expected verdicts) — for `src/checks.py` only; the guard never reads it |
| `schema.sql` | Warehouse + guard-table DDL |

Landing files are named `<source>_YYYY-MM-DD.csv`; the guard
audits the full source × date grid, so a missing daily drop is
quarantined as `missing_drop` rather than silently absent.

Planted drifts are the point of the sample, not data errors to
hide: 17 drops must quarantine, 5 must load with a warning, 68
must load clean (including the approved-v2 day). The checks fail
if any verdict differs.
