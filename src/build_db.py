#!/usr/bin/env python3
"""P47 build: run the guard, load accepted drops to the warehouse.

Writes data/processed/contract_guard.db (generated locally, NOT
stored in the repo) plus the audit exports in outputs/:
drop_audit_SAMPLE.csv, drift_incident_log_SAMPLE.csv,
quarantine_SAMPLE.csv, alert_log_SAMPLE.csv,
contract_catalogue_SAMPLE.csv.

Quarantined drops are recorded, alerted (simulated log only -- no
real email/Slack is sent by this SAMPLE pack) and NOT loaded.

Run: python3 src/build_db.py   (after src/generate_data.py)
"""
import csv
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contracts import catalogue_rows, load_contracts, validate_contracts  # noqa: E402
from guard import run_guard  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
DB = ROOT / "data" / "processed" / "contract_guard.db"

WH_COLUMNS = {
    "orders": ["order_id", "order_date", "customer_id", "sku", "qty",
               "unit_price_pkr", "discount_pkr", "status", "channel",
               "warehouse_code", "promo_code"],
    "payments": ["payment_id", "payment_date", "order_id", "amount_pkr",
                 "method", "currency", "reference"],
    "inventory": ["sku", "warehouse_code", "snapshot_date", "qty_on_hand",
                  "qty_reserved", "unit_cost_pkr", "reorder_level"],
}
INT_COLUMNS = {"qty", "unit_price_pkr", "discount_pkr", "amount_pkr",
               "qty_on_hand", "qty_reserved", "unit_cost_pkr",
               "reorder_level"}


def write_csv(path, rows, fieldnames):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote outputs/{path.name} ({len(rows)} rows)")


def main():
    problems = validate_contracts()
    if problems:
        raise SystemExit(f"contract problems: {problems}")
    contracts = load_contracts()
    results = run_guard()
    OUT.mkdir(parents=True, exist_ok=True)
    DB.parent.mkdir(parents=True, exist_ok=True)
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.executescript((ROOT / "data" / "schema.sql").read_text(
        encoding="utf-8"))

    for source, versions in contracts.items():
        for c in versions:
            con.execute(
                "INSERT INTO contract_registry VALUES (?,?,?,?,?,?,?,?,?)",
                (source, c["version"], c["effective_from"],
                 c["effective_to"], c["owner_role"], c["consumer_role"],
                 c["grain"], "+".join(c["key_columns"]), c["_file"]))

    audit, incidents, quarantine, alerts = [], [], [], []
    for r in results:
        breaking = [f for f in r["findings"] if f["severity"] == "BREAKING"]
        warnings = [f for f in r["findings"]
                    if f["severity"] == "NON_BREAKING"]
        loaded = 0
        if r["decision"] != "QUARANTINE":
            cols = WH_COLUMNS[r["source"]]
            sql = (f"INSERT INTO wh_{r['source']} "
                   f"({','.join(cols)},drop_date,contract_version) "
                   f"VALUES ({','.join('?' * (len(cols) + 2))})")
            for row in r["raw_rows"]:
                vals = []
                for col in cols:
                    v = row.get(col, "")
                    if v == "" or v is None:
                        vals.append(None)
                    elif col in INT_COLUMNS:
                        vals.append(int(float(v)))
                    else:
                        vals.append(v)
                con.execute(sql, vals + [r["drop_date"],
                                         r["contract_version"]])
                loaded += 1
        con.execute(
            "INSERT INTO drop_audit VALUES (?,?,?,?,?,?,?,?,?,?)",
            (r["source"], r["drop_date"], r["file"], r["contract_version"],
             r["rows"], r["decision"], len(breaking), len(warnings),
             r["value_pkr_observed"], loaded))
        audit.append({
            "source": r["source"], "drop_date": r["drop_date"],
            "file_name": r["file"],
            "contract_version": r["contract_version"],
            "rows_in_drop": r["rows"], "decision": r["decision"],
            "breaking_findings": len(breaking),
            "warning_findings": len(warnings),
            "value_pkr_observed": r["value_pkr_observed"],
            "loaded_rows": loaded})
        for f in r["findings"]:
            con.execute("INSERT INTO incident_log VALUES (?,?,?,?,?,?,?)",
                        (r["source"], r["drop_date"], r["contract_version"],
                         f["check"], f["severity"], f["detail"],
                         r["decision"]))
            incidents.append({
                "source": r["source"], "drop_date": r["drop_date"],
                "contract_version": r["contract_version"],
                "check_name": f["check"], "severity": f["severity"],
                "decision": r["decision"], "detail": f["detail"]})
        if r["decision"] == "QUARANTINE":
            checks = ";".join(sorted({f["check"] for f in breaking}))
            con.execute(
                "INSERT INTO quarantine_log (source,drop_date,file_name,"
                "contract_version,rows_held,value_pkr_observed,"
                "breaking_checks,owner_role) VALUES (?,?,?,?,?,?,?,?)",
                (r["source"], r["drop_date"], r["file"],
                 r["contract_version"], r["rows"],
                 r["value_pkr_observed"], checks, r["owner_role"]))
            quarantine.append({
                "source": r["source"], "drop_date": r["drop_date"],
                "file_name": r["file"],
                "contract_version": r["contract_version"],
                "rows_held": r["rows"],
                "value_pkr_observed": r["value_pkr_observed"],
                "breaking_checks": checks,
                "owner_role": r["owner_role"],
                "status": "held_not_loaded"})
        if r["findings"]:
            severity = "BREAKING" if breaking else "NON_BREAKING"
            names = ";".join(sorted({f["check"] for f in r["findings"]}))
            message = (
                f"{r['source']} drop {r['drop_date']} "
                f"{'QUARANTINED (not loaded)' if breaking else 'loaded with warning'}"
                f" against contract v{r['contract_version']}: {names}. "
                f"Rows {r['rows']}, observed value PKR "
                f"{r['value_pkr_observed']:,}. Owner action: fix the "
                "producer or agree a new contract version; do not "
                "hand-edit the file into the warehouse.")
            con.execute(
                "INSERT INTO alert_log (raised_at,source,drop_date,"
                "severity,recipient_role,channel,message) "
                "VALUES (?,?,?,?,?,?,?)",
                (f"{r['drop_date']} 06:05 PKT (simulated)", r["source"],
                 r["drop_date"], severity, r["owner_role"],
                 "simulated_log_only", message))
            alerts.append({
                "raised_at": f"{r['drop_date']} 06:05 PKT (simulated)",
                "source": r["source"], "drop_date": r["drop_date"],
                "severity": severity, "recipient_role": r["owner_role"],
                "channel": "simulated_log_only", "message": message})
    con.commit()
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("wh_orders", "wh_payments", "wh_inventory",
                        "drop_audit", "incident_log", "quarantine_log",
                        "alert_log", "contract_registry")}
    con.close()

    write_csv(OUT / "drop_audit_SAMPLE.csv", audit, list(audit[0].keys()))
    write_csv(OUT / "drift_incident_log_SAMPLE.csv", incidents,
              list(incidents[0].keys()))
    write_csv(OUT / "quarantine_SAMPLE.csv", quarantine,
              list(quarantine[0].keys()))
    write_csv(OUT / "alert_log_SAMPLE.csv", alerts, list(alerts[0].keys()))
    cat = catalogue_rows(contracts)
    write_csv(OUT / "contract_catalogue_SAMPLE.csv", cat,
              list(cat[0].keys()))
    print(f"warehouse {DB.name}: {counts}")


if __name__ == "__main__":
    main()
