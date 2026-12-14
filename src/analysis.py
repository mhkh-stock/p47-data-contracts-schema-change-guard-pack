#!/usr/bin/env python3
"""P47 analysis: headline numbers from the warehouse + audit logs.

Writes outputs/contract_guard_summary.json -- the single source every
other deliverable (charts, workbook, PDF, README numbers) reads.

Damage-prevented figures are defined narrowly and honestly:
- rows/value HELD in quarantine (observed value of the held drop;
  unknown when a money column was absent, counted separately);
- in the SAMPLE only, the two planted silent-meaning changes are
  sized exactly: the paisa inventory drop (valuation as-landed
  minus valuation at true PKR) and the USD payments drop (observed
  numeric total, NOT converted at an invented exchange rate).
In --client mode no SAMPLE incident is assumed: damage_prevented
carries nulls and held drops are sized per drop only. The summary
labels itself honestly (sample true/false, business, period all
computed from the mode and the audit, never typed SAMPLE facts).

Run: python3 src/analysis.py [--client]   (after src/build_db.py)
"""
import csv
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contracts import SOURCES, load_contracts  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
DB = ROOT / "data" / "processed" / "contract_guard.db"


def fail(message):
    print(f"FAIL: {message}")
    raise SystemExit(1)


def load_csv(name):
    path = OUT / name
    if not path.exists():
        fail(f"{name} not found; run src/build_db.py first")
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def maybe_int(raw):
    return None if raw in ("", None) else int(raw)


def main():
    unknown_args = [a for a in sys.argv[1:] if a != "--client"]
    if unknown_args:
        fail(f"unknown argument(s) {unknown_args}; "
             "usage: python3 src/analysis.py [--client]")
    client = "--client" in sys.argv
    if not DB.exists():
        fail("warehouse not found; run src/build_db.py first")
    audit = load_csv("drop_audit_SAMPLE.csv")
    incidents = load_csv("drift_incident_log_SAMPLE.csv")
    quarantine = load_csv("quarantine_SAMPLE.csv")
    alerts = load_csv("alert_log_SAMPLE.csv")
    catalogue = load_csv("contract_catalogue_SAMPLE.csv")
    if not audit:
        fail("drop audit is empty; run src/build_db.py first")
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row

    def one(sql):
        return con.execute(sql).fetchone()[0]

    decisions = Counter(r["decision"] for r in audit)
    by_source = {}
    for source in SOURCES:
        rows = [r for r in audit if r["source"] == source]
        held_values = [maybe_int(r["value_pkr_observed"])
                       for r in rows if r["decision"] == "QUARANTINE"]
        by_source[source] = {
            "drops": len(rows),
            "accept": sum(1 for r in rows
                          if r["decision"] == "ACCEPT"),
            "accept_with_warning": sum(
                1 for r in rows
                if r["decision"] == "ACCEPT_WITH_WARNING"),
            "quarantine": sum(1 for r in rows
                              if r["decision"] == "QUARANTINE"),
            "rows_in_drops": sum(int(r["rows_in_drop"]) for r in rows),
            "rows_loaded": sum(int(r["loaded_rows"]) for r in rows),
            "rows_held": sum(int(r["rows_in_drop"]) for r in rows
                             if r["decision"] == "QUARANTINE"),
            "value_held_pkr_observed": sum(
                v for v in held_values if v is not None),
            "value_held_unknown_drops": sum(
                1 for v in held_values if v is None),
        }

    # SAMPLE-only planted-incident sizing; nulls in client mode or
    # when the planted drops are not in this audit.
    def quarantined(source, drop_date):
        for r in quarantine:
            if r["source"] == source and r["drop_date"] == drop_date:
                return r
        return None

    paisa = None if client else quarantined("inventory", "2026-11-22")
    usd = None if client else quarantined("payments", "2026-11-10")
    paisa_observed = maybe_int(paisa["value_pkr_observed"]) \
        if paisa else None
    damage = {
        "paisa_inventory_drop": paisa["drop_date"] if paisa else None,
        "paisa_valuation_as_landed_pkr": paisa_observed,
        "paisa_valuation_true_pkr": round(paisa_observed / 100)
        if paisa_observed is not None else None,
        "paisa_overstatement_prevented_pkr":
            paisa_observed - round(paisa_observed / 100)
            if paisa_observed is not None else None,
        "usd_payments_drop": usd["drop_date"] if usd else None,
        "usd_payments_observed_numeric_total":
            maybe_int(usd["value_pkr_observed"]) if usd else None,
        "note": "USD total is the as-landed numeric sum, not "
                "converted at an invented rate. Other quarantined "
                "drops are sized by rows/value held, not by an "
                "invented counterfactual."
                if not client else
                "Client mode: quarantined drops are sized by "
                "rows/value held per drop only; no counterfactual "
                "damage figure is invented.",
    }

    # Approved change derived from the contracts themselves: the
    # newest version above v1, its change-log entry, and the first
    # audited drop judged under it.
    contracts = load_contracts()
    approved = None
    for source in SOURCES:
        for c in contracts[source]:
            if c["version"] > 1 and (approved is None or
                                     c["effective_from"] >
                                     approved["effective_from"]):
                entry = next((e for e in c["change_log"]
                              if e.get("version") == c["version"]),
                             {})
                first = next((r for r in audit
                              if r["source"] == source
                              and int(r["contract_version"])
                              == c["version"]), None)
                approved = {
                    "source": source,
                    "from_version": c["version"] - 1,
                    "to_version": c["version"],
                    "effective_from": c["effective_from"],
                    "change": entry.get("change", ""),
                    "first_v2_drop_decision":
                        first["decision"] if first else None,
                }

    latest_inv_date = one("SELECT MAX(snapshot_date) FROM wh_inventory")
    held_values = [maybe_int(r["value_pkr_observed"])
                   for r in quarantine]
    summary = {
        "sample": not client,
        "business": "Hazara Distribution Co, Abbottabad"
                    if not client else
                    "Client drops in data/landing",
        "period": [min(r["drop_date"] for r in audit),
                   max(r["drop_date"] for r in audit)],
        "sources": list(SOURCES),
        "contracts": [
            {"source": r["source"], "version": r["version"],
             "effective_from": r["effective_from"],
             "effective_to": r["effective_to"],
             "owner_role": r["owner_role"],
             "contract_file": r["contract_file"]}
            for r in con.execute(
                "SELECT * FROM contract_registry "
                "ORDER BY source, version")],
        "catalogue_rows": len(catalogue),
        "drops_total": len(audit),
        "accept": decisions.get("ACCEPT", 0),
        "accept_with_warning": decisions.get("ACCEPT_WITH_WARNING", 0),
        "quarantine": decisions.get("QUARANTINE", 0),
        "accept_rate_pct": round(
            100 * (decisions.get("ACCEPT", 0)
                   + decisions.get("ACCEPT_WITH_WARNING", 0))
            / len(audit), 1),
        "by_source": by_source,
        "rows_in_drops": sum(int(r["rows_in_drop"]) for r in audit),
        "rows_loaded": sum(int(r["loaded_rows"]) for r in audit),
        "rows_held": sum(int(r["rows_held"]) for r in quarantine),
        "value_held_pkr_observed": sum(
            v for v in held_values if v is not None),
        "value_held_unknown_drops": sum(
            1 for v in held_values if v is None),
        "incidents_total": len(incidents),
        "incidents_breaking": sum(1 for r in incidents
                                  if r["severity"] == "BREAKING"),
        "incidents_non_breaking": sum(
            1 for r in incidents if r["severity"] == "NON_BREAKING"),
        "incidents_by_check": dict(Counter(
            r["check_name"] for r in incidents)),
        "alerts_total": len(alerts),
        "alerts_breaking": sum(1 for r in alerts
                               if r["severity"] == "BREAKING"),
        "alert_channel": "simulated_log_only (no real email/Slack sent)",
        "warehouse": {
            "wh_orders_rows": one("SELECT COUNT(*) FROM wh_orders"),
            "wh_orders_net_value_pkr": one(
                "SELECT COALESCE(SUM(qty*unit_price_pkr "
                "- discount_pkr), 0) FROM wh_orders"),
            "wh_orders_drop_days": one(
                "SELECT COUNT(DISTINCT drop_date) FROM wh_orders"),
            "wh_payments_rows": one(
                "SELECT COUNT(*) FROM wh_payments"),
            "wh_payments_total_pkr": one(
                "SELECT COALESCE(SUM(amount_pkr), 0) FROM wh_payments"),
            "wh_payments_drop_days": one(
                "SELECT COUNT(DISTINCT drop_date) FROM wh_payments"),
            "wh_inventory_rows": one(
                "SELECT COUNT(*) FROM wh_inventory"),
            "wh_inventory_snapshot_days": one(
                "SELECT COUNT(DISTINCT snapshot_date) "
                "FROM wh_inventory"),
            "latest_inventory_snapshot": latest_inv_date,
            "latest_inventory_valuation_pkr": one(
                "SELECT SUM(qty_on_hand*unit_cost_pkr) "
                "FROM wh_inventory WHERE snapshot_date = ?"
                .replace("?", f"'{latest_inv_date}'"))
            if latest_inv_date else None,
            "orders_with_promo_code": one(
                "SELECT COUNT(*) FROM wh_orders "
                "WHERE promo_code IS NOT NULL"),
        },
        "damage_prevented": damage,
        "approved_change": approved,
        "quarantine_detail": [
            {"source": r["source"], "drop_date": r["drop_date"],
             "rows_held": int(r["rows_held"]),
             "value_pkr_observed": maybe_int(r["value_pkr_observed"]),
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
             "warning": sum(
                 1 for r in audit if r["drop_date"] == d
                 and r["decision"] == "ACCEPT_WITH_WARNING"),
             "quarantine": sum(1 for r in audit
                               if r["drop_date"] == d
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
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(summary, indent=2) + "\n",
                   encoding="utf-8")
    tmp.replace(path)
    print(f"wrote outputs/{path.name}: {summary['drops_total']} drops, "
          f"{summary['accept']} accept, "
          f"{summary['accept_with_warning']} warning, "
          f"{summary['quarantine']} quarantine; "
          f"{summary['rows_loaded']:,} rows loaded, "
          f"{summary['rows_held']:,} held")


if __name__ == "__main__":
    main()
