#!/usr/bin/env python3
"""P47 analysis: headline numbers from the warehouse + audit logs.

Writes outputs/contract_guard_summary.json -- the single source every
other deliverable (charts, workbook, PDF, README numbers) reads.

Damage-prevented figures are defined narrowly and honestly:
- rows/value HELD in quarantine (observed value of the held drop);
- the paisa inventory drop: valuation as-landed minus valuation at
  true PKR (observed/100) = the overstatement a naive loader would
  have published;
- the USD payments drop is sized at its observed (USD) numeric total
  and NOT converted at an invented exchange rate.
No counterfactual revenue is invented for the other incidents.

Run: python3 src/analysis.py   (after src/build_db.py)
"""
import csv
import json
import sqlite3
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
DB = ROOT / "data" / "processed" / "contract_guard.db"


def load_csv(name):
    with open(OUT / name, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    audit = load_csv("drop_audit_SAMPLE.csv")
    incidents = load_csv("drift_incident_log_SAMPLE.csv")
    quarantine = load_csv("quarantine_SAMPLE.csv")
    alerts = load_csv("alert_log_SAMPLE.csv")
    catalogue = load_csv("contract_catalogue_SAMPLE.csv")

    def one(sql):
        return con.execute(sql).fetchone()[0]

    decisions = Counter(r["decision"] for r in audit)
    by_source = {}
    for source in ("orders", "payments", "inventory"):
        rows = [r for r in audit if r["source"] == source]
        by_source[source] = {
            "drops": len(rows),
            "accept": sum(1 for r in rows if r["decision"] == "ACCEPT"),
            "accept_with_warning": sum(
                1 for r in rows if r["decision"] == "ACCEPT_WITH_WARNING"),
            "quarantine": sum(1 for r in rows
                              if r["decision"] == "QUARANTINE"),
            "rows_in_drops": sum(int(r["rows_in_drop"]) for r in rows),
            "rows_loaded": sum(int(r["loaded_rows"]) for r in rows),
            "rows_held": sum(int(r["rows_in_drop"]) for r in rows
                             if r["decision"] == "QUARANTINE"),
            "value_held_pkr_observed": sum(
                int(r["value_pkr_observed"]) for r in rows
                if r["decision"] == "QUARANTINE"),
        }

    paisa = next(r for r in quarantine
                 if r["source"] == "inventory"
                 and "median_out_of_bounds" in r["breaking_checks"])
    paisa_observed = int(paisa["value_pkr_observed"])
    usd = next(r for r in quarantine
               if r["source"] == "payments"
               and "enum_value_added" in r["breaking_checks"]
               and r["drop_date"] == "2026-11-10")

    latest_inv_date = one("SELECT MAX(snapshot_date) FROM wh_inventory")
    summary = {
        "sample": True,
        "business": "Hazara Distribution Co, Abbottabad",
        "period": [min(r["drop_date"] for r in audit),
                   max(r["drop_date"] for r in audit)],
        "sources": ["orders", "payments", "inventory"],
        "contracts": [
            {"source": r["source"], "version": r["version"],
             "effective_from": r["effective_from"],
             "effective_to": r["effective_to"],
             "owner_role": r["owner_role"],
             "contract_file": r["contract_file"]}
            for r in con.execute(
                "SELECT * FROM contract_registry ORDER BY source, version")],
        "catalogue_rows": len(catalogue),
        "drops_total": len(audit),
        "accept": decisions["ACCEPT"],
        "accept_with_warning": decisions["ACCEPT_WITH_WARNING"],
        "quarantine": decisions["QUARANTINE"],
        "accept_rate_pct": round(
            100 * (decisions["ACCEPT"]
                   + decisions["ACCEPT_WITH_WARNING"]) / len(audit), 1),
        "by_source": by_source,
        "rows_in_drops": sum(int(r["rows_in_drop"]) for r in audit),
        "rows_loaded": sum(int(r["loaded_rows"]) for r in audit),
        "rows_held": sum(int(r["rows_held"]) for r in quarantine),
        "value_held_pkr_observed": sum(
            int(r["value_pkr_observed"]) for r in quarantine),
        "incidents_total": len(incidents),
        "incidents_breaking": sum(1 for r in incidents
                                  if r["severity"] == "BREAKING"),
        "incidents_non_breaking": sum(1 for r in incidents
                                      if r["severity"] == "NON_BREAKING"),
        "incidents_by_check": dict(Counter(
            r["check_name"] for r in incidents)),
        "alerts_total": len(alerts),
        "alerts_breaking": sum(1 for r in alerts
                               if r["severity"] == "BREAKING"),
        "alert_channel": "simulated_log_only (no real email/Slack sent)",
        "warehouse": {
            "wh_orders_rows": one("SELECT COUNT(*) FROM wh_orders"),
            "wh_orders_net_value_pkr": one(
                "SELECT SUM(qty*unit_price_pkr - discount_pkr) "
                "FROM wh_orders"),
            "wh_orders_drop_days": one(
                "SELECT COUNT(DISTINCT drop_date) FROM wh_orders"),
            "wh_payments_rows": one("SELECT COUNT(*) FROM wh_payments"),
            "wh_payments_total_pkr": one(
                "SELECT SUM(amount_pkr) FROM wh_payments"),
            "wh_payments_drop_days": one(
                "SELECT COUNT(DISTINCT drop_date) FROM wh_payments"),
            "wh_inventory_rows": one("SELECT COUNT(*) FROM wh_inventory"),
            "wh_inventory_snapshot_days": one(
                "SELECT COUNT(DISTINCT snapshot_date) FROM wh_inventory"),
            "latest_inventory_snapshot": latest_inv_date,
            "latest_inventory_valuation_pkr": one(
                "SELECT SUM(qty_on_hand*unit_cost_pkr) FROM wh_inventory "
                f"WHERE snapshot_date = '{latest_inv_date}'"),
            "orders_with_promo_code": one(
                "SELECT COUNT(*) FROM wh_orders "
                "WHERE promo_code IS NOT NULL"),
        },
        "damage_prevented": {
            "paisa_inventory_drop": paisa["drop_date"],
            "paisa_valuation_as_landed_pkr": paisa_observed,
            "paisa_valuation_true_pkr": round(paisa_observed / 100),
            "paisa_overstatement_prevented_pkr":
                paisa_observed - round(paisa_observed / 100),
            "usd_payments_drop": usd["drop_date"],
            "usd_payments_observed_numeric_total":
                int(usd["value_pkr_observed"]),
            "note": "USD total is the as-landed numeric sum, not "
                    "converted at an invented rate. Other quarantined "
                    "drops are sized by rows/value held, not by an "
                    "invented counterfactual.",
        },
        "approved_change": {
            "source": "orders", "from_version": 1, "to_version": 2,
            "effective_from": "2026-11-20",
            "change": "optional nullable promo_code added; status "
                      "value partially_dispatched approved (it was "
                      "quarantined when it appeared unapproved on "
                      "2026-11-15)",
            "first_v2_drop_decision": next(
                r["decision"] for r in audit
                if r["source"] == "orders"
                and r["drop_date"] == "2026-11-20"),
        },
        "quarantine_detail": [
            {"source": r["source"], "drop_date": r["drop_date"],
             "rows_held": int(r["rows_held"]),
             "value_pkr_observed": int(r["value_pkr_observed"]),
             "breaking_checks": r["breaking_checks"]}
            for r in quarantine],
        "warning_detail": [
            {"source": r["source"], "drop_date": r["drop_date"],
             "check_name": r["check_name"]}
            for r in incidents if r["severity"] == "NON_BREAKING"],
        "daily": [
            {"drop_date": d,
             "accept": sum(1 for r in audit if r["drop_date"] == d
                           and r["decision"] == "ACCEPT"),
             "warning": sum(1 for r in audit if r["drop_date"] == d
                            and r["decision"] == "ACCEPT_WITH_WARNING"),
             "quarantine": sum(1 for r in audit if r["drop_date"] == d
                               and r["decision"] == "QUARANTINE"),
             "rows_loaded": sum(int(r["loaded_rows"]) for r in audit
                                if r["drop_date"] == d),
             "rows_held": sum(int(r["rows_in_drop"]) for r in audit
                              if r["drop_date"] == d
                              and r["decision"] == "QUARANTINE")}
            for d in sorted({r["drop_date"] for r in audit})],
    }
    con.close()
    path = OUT / "contract_guard_summary.json"
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"wrote outputs/{path.name}: {summary['drops_total']} drops, "
          f"{summary['accept']} accept, "
          f"{summary['accept_with_warning']} warning, "
          f"{summary['quarantine']} quarantine; "
          f"{summary['rows_loaded']:,} rows loaded, "
          f"{summary['rows_held']:,} held")


if __name__ == "__main__":
    main()
