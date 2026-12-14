# P47 — Data Contracts & Schema-Change Guard Pack: tell me before a changed file breaks my reports

**Client (SAMPLE):** Hazara Distribution Co, Abbottabad — fictional
wholesale distributor · **Period:** 2026-11-01 → 2026-11-30, 30 days
· **Built:** 4 versioned data contracts (35 promised columns), a
schema-change guard, quarantine + alert log, SQLite warehouse ·
**Status: SAMPLE delivery on DEMO data**
**Tools:** Python · SQL (SQLite) · Excel (live formulas) · reportlab ·
matplotlib
**Deliverable:** `outputs/data_contracts_guard_workbook_SAMPLE.xlsx` +
`outputs/data_contracts_guard_report_SAMPLE.pdf` + contracts
(JSON) + contract catalogue / drop audit / incident / quarantine /
alert logs (CSV) — a guard in front of the warehouse, not another
report

> ⚠️ **What this is and is not.** Hazara Distribution Co is a
> fictional business and the 90 daily drops (orders, payments,
> inventory) are demo data, generated (seed 47) with schema drifts
> planted on known dates: renamed/dropped columns, a type change to
> comma-formatted text, a date-format change, new enum values,
> duplicate keys, a null-rate spike, a row-count collapse, negative
> amounts/stock, a stale re-sent file, and two silent meaning
> changes (PKR→USD payments, PKR→paisa inventory costs). No real
> business, person, phone or email is involved, and this is never
> claimed as real client work. Alerts are a **simulated** log — no
> real email/Slack message was sent. The method — contract per
> source, judge every drop before loading, quarantine breaking
> changes, alert the owner the same morning — is the product.

## Business question it answers

> "Every few weeks a supplier file changes shape and our reports
> break — or worse, don't break, they just go quietly wrong. Tell
> me **before** a changed file breaks my reports."

## Findings (computed from the SAMPLE guard run)

- **90 drops judged: 68 accept, 5 accept-with-warning,
  17 quarantined** (81.1% loaded). By source: orders 6 quarantined of
  30, payments 6 of 30, inventory 5 of 30. **4,646 rows loaded;
  1,045 rows held** in quarantine and never loaded (orders 367,
  payments 268, inventory 410).
- **24 findings: 19 breaking, 5 non-breaking.** Breaking: new enum
  value ×4, missing/renamed required column ×3, duplicate keys ×2,
  median (unit/currency) breach ×2, value out of range ×2, and one
  each of type change, date-format change, null-rate spike, volume
  collapse, stale drop, cross-column rule. Non-breaking (loaded,
  owner warned): column reordering ×2, extra nullable column ×2,
  integral int→decimal widening ×1.
- **The silent killers had no schema change to see.** On 2026-11-22
  inventory `unit_cost_pkr` arrived in **paisa (×100)**: a naive
  loader would have published a stock valuation of
  PKR 10,221,055,400 instead of PKR 102,210,554 — an overstatement
  of **PKR 10,118,844,846** prevented by the contract's median
  bound. On 2026-11-10 payments flipped **PKR→USD** (observed
  numeric total 11,507, held and never converted at an invented
  rate); the currency enum + median bound caught it.
- **Held value, sized honestly per source** (flows and snapshot
  valuations are never summed into one money number): orders held
  PKR 48,902,911 of order value; payments held PKR 11,436,877
  observed (including the USD drop at its numeric total);
  inventory held snapshots include the paisa-inflated valuation
  above.
- **An approved change is not an incident.** `partially_dispatched`
  appeared unapproved on 2026-11-15 and was quarantined. Both
  owners then agreed orders contract **v2** (optional `promo_code`
  + that status value) effective 2026-11-20; drops from that date
  loaded cleanly, and 258 loaded orders carry a promo code. Same
  kind of change, opposite outcome — the difference is the
  agreement, recorded before the file changed.
- **What reports read:** warehouse holds accepted drops only —
  1,468 orders (net value PKR 207,692,398, 24 drop days), 1,178
  payments (PKR 65,846,524, 24 drop days), 2,000 inventory rows
  (25 snapshot days; latest snapshot 2026-11-30 valuation
  PKR 120,771,088). Quarantined days show as flagged gaps in the
  audit, not as quiet days or wrong numbers.
- **22 alerts raised** (17 breaking, 5 warning), one per drop with
  findings, addressed to the owning team — simulated log only in
  this SAMPLE pack.

## The method (plainly stated)

**Contract first:** one JSON contract per source per version in
`contracts/` — columns, types, nullability + null-rate caps, enum
values, key, freshness, daily volume bounds, value/median bounds,
owner, version history. The catalogue CSV/workbook sheet is
generated from those files, so docs cannot drift from the guard.
**Judge before loading:** `src/guard.py` checks header
(missing/renamed/extra/reordered/duplicated), malformed rows, types,
real calendar dates, null rates (blank and NULL/None tokens), enums,
key uniqueness inside the drop and against earlier accepted drops
(a re-sent file quarantines instead of double-counting), volume,
ranges, median bounds, cross-column rules and freshness of every
business date — as code, against the contract version in force on
the drop date. A daily drop that never lands is itself quarantined
(`missing_drop`) with an owner alert, never silently absent; values
are whitespace-stripped before judging so judged values are the
stored values, and an Excel BOM is accepted. **Classify:** breaking → quarantine + alert, never
loaded, never hand-edited in; non-breaking → load by column name
(never by position) + warning. **Change by agreement:** a producer
change is a new contract version with a future effective date,
agreed by both owners first. **Verify:** `src/checks.py` compares
every verdict with the planted truth, recomputes warehouse totals
from the landing files (accepted drops only), and recalculates the
workbook in LibreOffice.

**Limits, stated upfront:** SAMPLE data, one fictional business,
30 days, CSV drops, PKR only, whole rupees. Alerts are simulated —
wiring the alert log to a real email/Slack channel is a
client-environment step. The guard proves a drop matches its
contract; it cannot prove the contract is the right promise, it
does not fix the producer, and a meaning change inside every bound
(e.g. two similar columns swapped) can still pass. Median/volume
bounds are tuned to this SAMPLE's volumes and are re-agreed per
client source before go-live. `--client` judges the drops already
in `data/landing/` without regenerating SAMPLE data, and every
output labels itself client (summary `sample: false`, no SAMPLE
incident figures assumed); output file names keep their SAMPLE
suffix. A held drop whose money column cannot be sized is stated
as value unknown, never invented.

## What is inside

| File | What it does |
|---|---|
| `outputs/data_contracts_guard_workbook_SAMPLE.xlsx` | The deliverable: ReadMe + Dashboard (live COUNTIF/SUMIF formulas) + Contract_Catalogue (35) + Drop_Audit (90) + Incident_Log + Quarantine + Warehouse_Totals + Method |
| `outputs/data_contracts_guard_report_SAMPLE.pdf` | The deliverable: 5-page report — verdicts, quarantine table, breaking vs non-breaking, approved-change workflow, limits |
| `outputs/drop_decisions_timeline.png` | Accept / warning / quarantine by day |
| `outputs/incidents_by_check.png` | Findings by guard check, breaking vs non-breaking |
| `outputs/rows_loaded_vs_held.png` / `value_held_by_incident.png` | Rows loaded vs held by source; observed value held per quarantined drop |
| `outputs/contract_catalogue_SAMPLE.csv` | The 35 promised columns as data, generated from `contracts/*.json` |
| `outputs/drop_audit_SAMPLE.csv` | All 90 drops: contract version, rows, verdict, findings, loaded rows |
| `outputs/drift_incident_log_SAMPLE.csv` | All 24 findings with severity and plain-English detail |
| `outputs/quarantine_SAMPLE.csv` / `alert_log_SAMPLE.csv` | 17 held drops with owner; 22 simulated alerts |
| `outputs/contract_guard_summary.json` | Machine-readable headline numbers — every other file reads it |
| `contracts/orders_v1.json` / `orders_v2.json` / `payments_v1.json` / `inventory_v1.json` | The contracts: promise, owner, version, effective dates, change log |
| `data/raw/*_SAMPLE.csv` | 26 representative drops (clean day 1, every drift day, the approved-v2 day); see `data/README.md` |
| `data/raw/data_manifest.json` | Planted-truth manifest for the checks only — the guard never reads it |
| `data/landing/*.csv` | Full 90-drop simulated landing zone (generated locally; NOT stored in the repo) |
| `data/processed/contract_guard.db` | Built warehouse + guard tables (SQLite — generated locally; NOT stored in the repo) |
| `data/schema.sql` | Warehouse + contract registry / audit / incident / quarantine / alert DDL |
| `sql/analysis_queries.sql` | 10 queries: verdicts, quarantine queue, flagged-gap daily reports, reconciliation |
| `docs/method.md` | Run-book: classification rules, approved-change workflow, limits |
| `src/generate_data.py` | Makes the SAMPLE drops (seed 47; NOT run on a real client) |
| `src/contracts.py` / `guard.py` | Contract load/validate/select; the guard engine |
| `src/build_db.py` / `analysis.py` | Guard → warehouse + audit exports; headlines → summary JSON |
| `src/build_charts.py` / `build_workbook.py` / `build_report.py` | 4 charts; workbook with live formulas; PDF report |
| `src/recalc.py` | Recalculates the workbook in LibreOffice (headless) |
| `src/checks.py` | Verification suite — planted-truth comparison, independent recompute, LibreOffice recalc |
| `src/run_all.py` | One-command rebuild + checks (`--client` skips SAMPLE generation) |
| `requirements.txt` | Pinned: `openpyxl==3.1.2`, `reportlab==5.0.1`, `matplotlib==3.8.4`, `numpy==1.26.4` (Python 3.12) |

## How it fits together

```
contracts/*.json (promise per source, versioned, owned)
        │
daily drops ──▶ guard (judge before loading) ──▶ ACCEPT ──▶ warehouse ──▶ reports
                        │                            ▲
                        ├── non-breaking ── load by name + warning alert
                        └── BREAKING ──▶ quarantine (never loaded) + owner alert
approved change = new contract version, effective-dated, agreed first
```

## Rebuild

```
python3 src/run_all.py
```
