#!/usr/bin/env python3
"""P47 build: run the guard, load accepted drops to the warehouse.

Writes data/processed/contract_guard.db (generated locally, NOT
stored in the repo) plus the audit exports in outputs/:
drop_audit_SAMPLE.csv, drift_incident_log_SAMPLE.csv,
quarantine_SAMPLE.csv, alert_log_SAMPLE.csv,
contract_catalogue_SAMPLE.csv.

Quarantined drops (including daily drops that never landed) are
recorded, alerted (simulated log only -- no real email/Slack is
sent by this SAMPLE pack) and NOT loaded.

The warehouse is built in a temporary file and swapped in only on
complete success, and the CSV exports are replaced atomically, so
a failed build never destroys the previous good warehouse or
leaves half-written outputs. Empty logs are written header-only.

Run: python3 src/build_db.py [--client]
     (after src/generate_data.py for the SAMPLE; --client judges
     the drops already in data/landing/)
"""
import csv
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contracts import catalogue_rows, load_contracts, validate_contracts  # noqa: E402
from guard import is_null, run_guard  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
DB = ROOT / "data" / "processed" / "contract_guard.db"

WH_COLUMNS = {
    "orders": ["order_id", "order_date", "customer_id", "sku", "qty",
               "unit_price_pkr", "discount_pkr", "status", "channel",
               "warehouse_code", "promo_code"],
    "payments": ["payment_id", "payment_date", "order_id",
                 "amount_pkr", "method", "currency", "reference"],
    "inventory": ["sku", "warehouse_code", "snapshot_date",
                  "qty_on_hand", "qty_reserved", "unit_cost_pkr",
                  "reorder_level"],
}
INT_COLUMNS = {"qty", "unit_price_pkr", "discount_pkr", "amount_pkr",
               "qty_on_hand", "qty_reserved", "unit_cost_pkr",
               "reorder_level"}
FIELDS = {
    "drop_audit_SAMPLE.csv": [
        "source", "drop_date", "file_name", "contract_version",
        "rows_in_drop", "decision", "breaking_findings",
        "warning_findings", "value_pkr_observed", "loaded_rows"],
    "drift_incident_log_SAMPLE.csv": [
        "source", "drop_date", "contract_version", "check_name",
        "severity", "decision", "detail"],
    "quarantine_SAMPLE.csv": [
        "source", "drop_date", "file_name", "contract_version",
        "rows_held", "value_pkr_observed", "breaking_checks",
        "owner_role", "status"],
    "alert_log_SAMPLE.csv": [
        "raised_at", "source", "drop_date", "severity",
        "recipient_role", "channel", "message"],
}


def write_csv_atomic(path, rows, fieldnames):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)
    print(f"wrote outputs/{path.name} ({len(rows)} rows)")


def fail(message):
    print(f"FAIL: {message}")
    raise SystemExit(1)


def main():
    unknown_args = [a for a in sys.argv[1:] if a != "--client"]
    if unknown_args:
        fail(f"unknown argument(s) {unknown_args}; "
             "usage: python3 src/build_db.py [--client]")
    try:
        contracts = load_contracts()
    except ValueError as e:
        fail(str(e))
    problems = validate_contracts(contracts)
    if problems:
        fail("contract problems: " + "; ".join(problems))
    try:
        results = run_guard()
    except ValueError as e:
        fail(str(e))
    OUT.mkdir(parents=True, exist_ok=True)
    DB.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = DB.with_name(DB.name + ".tmp")
    if tmp_db.exists():
        tmp_db.unlink()
    con = sqlite3.connect(tmp_db)
    try:
        con.executescript((ROOT / "data" / "schema.sql").read_text(
            encoding="utf-8"))
        for source, versions in contracts.items():
            for c in versions:
                con.execute(
                    "INSERT INTO contract_registry "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (source, c["version"], c["effective_from"],
                     c["effective_to"], c["owner_role"],
                     c["consumer_role"], c["grain"],
                     "+".join(c["key_columns"]), c["_file"]))
        audit, incidents, quarantine, alerts = [], [], [], []
        for r in results:
            breaking = [f for f in r["findings"]
                        if f["severity"] == "BREAKING"]
            warnings = [f for f in r["findings"]
                        if f["severity"] == "NON_BREAKING"]
            loaded = 0
            if r["decision"] != "QUARANTINE":
                cols = WH_COLUMNS[r["source"]]
                sql = (f"INSERT INTO wh_{r['source']} "
                       f"({','.join(cols)},drop_date,"
                       f"contract_version) "
                       f"VALUES ({','.join('?' * (len(cols) + 2))})")
                for row in r["raw_rows"]:
                    vals = []
                    for col in cols:
                        v = row.get(col, "")
                        if is_null(v):
                            vals.append(None)
                        elif col in INT_COLUMNS:
                            number = float(v)
                            if number != int(number):
                                raise ValueError(
                                    f"{r['source']} {r['drop_date']}: "
                                    f"{col}={v!r} is not a whole "
                                    "number but the warehouse column "
                                    "is INTEGER; agree a contract / "
                                    "warehouse change, never truncate")
                            vals.append(int(number))
                        else:
                            vals.append(v)
                    con.execute(sql, vals + [r["drop_date"],
                                             r["contract_version"]])
                    loaded += 1
            con.execute(
                "INSERT INTO drop_audit VALUES (?,?,?,?,?,?,?,?,?,?)",
                (r["source"], r["drop_date"], r["file"],
                 r["contract_version"], r["rows"], r["decision"],
                 len(breaking), len(warnings),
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
                con.execute(
                    "INSERT INTO incident_log VALUES (?,?,?,?,?,?,?)",
                    (r["source"], r["drop_date"],
                     r["contract_version"], f["check"], f["severity"],
                     f["detail"], r["decision"]))
                incidents.append({
                    "source": r["source"], "drop_date": r["drop_date"],
                    "contract_version": r["contract_version"],
                    "check_name": f["check"], "severity": f["severity"],
                    "decision": r["decision"], "detail": f["detail"]})
            if r["decision"] == "QUARANTINE":
                checks = ";".join(sorted({f["check"]
                                           for f in breaking}))
                con.execute(
                    "INSERT INTO quarantine_log (source,drop_date,"
                    "file_name,contract_version,rows_held,"
                    "value_pkr_observed,breaking_checks,owner_role) "
                    "VALUES (?,?,?,?,?,?,?,?)",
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
                names = ";".join(sorted({f["check"]
                                          for f in r["findings"]}))
                value = r["value_pkr_observed"]
                value_text = (f"PKR {value:,}" if value is not None
                              else "unknown (money column absent or "
                                   "unparseable)")
                message = (
                    f"{r['source']} drop {r['drop_date']} "
                    f"{'QUARANTINED (not loaded)' if breaking else 'loaded with warning'}"
                    f" against contract v{r['contract_version']}: "
                    f"{names}. Rows {r['rows']}, observed value "
                    f"{value_text}. Owner action: fix the producer "
                    "or agree a new contract version; do not "
                    "hand-edit the file into the warehouse.")
                con.execute(
                    "INSERT INTO alert_log (raised_at,source,"
                    "drop_date,severity,recipient_role,channel,"
                    "message) VALUES (?,?,?,?,?,?,?)",
                    (f"{r['drop_date']} 06:05 PKT (simulated)",
                     r["source"], r["drop_date"], severity,
                     r["owner_role"], "simulated_log_only", message))
                alerts.append({
                    "raised_at": f"{r['drop_date']} 06:05 PKT "
                                 "(simulated)",
                    "source": r["source"], "drop_date": r["drop_date"],
                    "severity": severity,
                    "recipient_role": r["owner_role"],
                    "channel": "simulated_log_only",
                    "message": message})
        con.commit()
        counts = {t: con.execute(
            f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("wh_orders", "wh_payments", "wh_inventory",
                      "drop_audit", "incident_log", "quarantine_log",
                      "alert_log", "contract_registry")}
    except (ValueError, sqlite3.Error) as e:
        con.close()
        if tmp_db.exists():
            tmp_db.unlink()
        fail(f"build failed, previous warehouse and outputs left "
             f"untouched: {e}")
    con.close()
    os.replace(tmp_db, DB)
    exports = {"drop_audit_SAMPLE.csv": audit,
               "drift_incident_log_SAMPLE.csv": incidents,
               "quarantine_SAMPLE.csv": quarantine,
               "alert_log_SAMPLE.csv": alerts}
    for name, rows in exports.items():
        write_csv_atomic(OUT / name, rows, FIELDS[name])
    cat = catalogue_rows(contracts)
    write_csv_atomic(OUT / "contract_catalogue_SAMPLE.csv", cat,
                     list(cat[0].keys()))
    print(f"warehouse {DB.name}: {counts}")


if __name__ == "__main__":
    main()
