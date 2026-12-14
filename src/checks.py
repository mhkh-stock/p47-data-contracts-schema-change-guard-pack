#!/usr/bin/env python3
"""P47 verification suite: independent recomputation, no guard trust.

The planted-truth manifest (data/raw/data_manifest.json) says what
SHOULD have happened to each of the 90 drops; this suite checks the
guard's audit against it drop by drop, recomputes warehouse totals
from the landing CSVs with plain Python (accepted drops only),
reconciles every export against the summary JSON, recalculates the
workbook formulas in LibreOffice (via src/recalc.py output), and
checks the PDF, charts, LICENSE and the numbers printed in README.
A check that cannot run (e.g. no recalc copy) fails loudly.

Run: python3 src/checks.py [--client]
(--client skips the SAMPLE manifest expectations.)
"""
import csv
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW, LANDING, OUT = ROOT / "data" / "raw", ROOT / "data" / "landing", \
    ROOT / "outputs"
CLIENT = "--client" in sys.argv
passed = failed = 0
failures = []

# planted kind -> guard check that must appear on that drop
KIND_TO_CHECK = {
    "column_order_shuffle": "column_order_changed",
    "new_nullable_column": "extra_column",
    "column_renamed": "missing_required_column",
    "column_dropped": "missing_required_column",
    "enum_value_added": "enum_value_added",
    "type_change_text": "type_change",
    "type_widening": "type_widening",
    "duplicate_keys": "duplicate_keys",
    "null_rate_spike": "null_rate_spike",
    "date_format_change": "date_format_change",
    "currency_change": "enum_value_added",
    "row_count_collapse": "volume_out_of_bounds",
    "negative_amounts": "value_out_of_range",
    "negative_stock": "value_out_of_range",
    "stale_drop": "stale_drop",
    "unit_change_paisa": "median_out_of_bounds",
}


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        failures.append(f"{name} {detail}".strip())
        print(f"FAIL: {name} {detail}")


def eq(name, got, want, tol=0):
    if isinstance(got, (int, float)) and isinstance(want, (int, float)):
        ok = abs(got - want) <= tol
    else:
        ok = got == want
    check(name, ok, f"got {got!r} want {want!r}")


def load_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def num(raw):
    return float(str(raw).replace(",", ""))


def main():
    S = json.loads((OUT / "contract_guard_summary.json").read_text(
        encoding="utf-8"))
    audit = load_csv(OUT / "drop_audit_SAMPLE.csv")
    incidents = load_csv(OUT / "drift_incident_log_SAMPLE.csv")
    quarantine = load_csv(OUT / "quarantine_SAMPLE.csv")
    alerts = load_csv(OUT / "alert_log_SAMPLE.csv")
    catalogue = load_csv(OUT / "contract_catalogue_SAMPLE.csv")
    audit_by = {(r["source"], r["drop_date"]): r for r in audit}

    # ---- contracts -----------------------------------------------------
    sys.path.insert(0, str(ROOT / "src"))
    from contracts import contract_for, load_contracts, validate_contracts
    contracts = load_contracts()
    eq("contracts structurally valid", validate_contracts(contracts), [])
    eq("contract files", sum(len(v) for v in contracts.values()), 4)
    eq("orders v1 in force 2026-11-19",
       contract_for("orders", "2026-11-19", contracts)["version"], 1)
    eq("orders v2 in force 2026-11-20",
       contract_for("orders", "2026-11-20", contracts)["version"], 2)
    total_cols = sum(len(c["columns"]) for v in contracts.values()
                     for c in v)
    eq("catalogue rows = promised columns", len(catalogue), total_cols)
    eq("summary catalogue rows", S["catalogue_rows"], total_cols)
    check("v2 approves promo_code + partially_dispatched",
          any(r["column"] == "promo_code" and r["contract_version"] == "2"
              for r in catalogue)
          and any("partially_dispatched" in r["enum"]
                  for r in catalogue))

    # ---- guard must not peek at the planted truth -----------------------
    for src in ("guard.py", "build_db.py", "analysis.py"):
        text = (ROOT / "src" / src).read_text(encoding="utf-8")
        check(f"{src} never reads the manifest",
              "data_manifest" not in text and "expected_decision"
              not in text)

    # ---- per-drop decisions vs planted truth ----------------------------
    if not CLIENT:
        manifest = json.loads((RAW / "data_manifest.json").read_text(
            encoding="utf-8"))
        eq("manifest drops", manifest["drops_total"], 90)
        eq("audit drops", len(audit), 90)
        eq("landing files", len(list(LANDING.glob("*.csv"))), 90)
        for d in manifest["drops"]:
            key = (d["source"], d["drop_date"])
            row = audit_by.get(key)
            check(f"decision {key[0]} {key[1]}",
                  row is not None
                  and row["decision"] == d["expected_decision"],
                  f"got {row and row['decision']} "
                  f"want {d['expected_decision']} ({d['planted_kind']})")
            check(f"rows {key[0]} {key[1]}",
                  row is not None
                  and int(row["rows_in_drop"]) == d["rows"])
            want_v = 2 if (d["source"] == "orders"
                           and d["drop_date"] >= "2026-11-20") else 1
            check(f"contract version {key[0]} {key[1]}",
                  row is not None
                  and int(row["contract_version"]) == want_v)
            if d["planted_kind"] in KIND_TO_CHECK:
                checks_here = {i["check_name"] for i in incidents
                               if (i["source"], i["drop_date"]) == key}
                check(f"finding {key[0]} {key[1]} {d['planted_kind']}",
                      KIND_TO_CHECK[d["planted_kind"]] in checks_here,
                      f"got {sorted(checks_here)}")
        # representative SAMPLE files are byte-identical landing copies
        eq("representative file count",
           len(manifest["representative_files"]),
           len(list(RAW.glob("*_SAMPLE.csv"))))
        for name in manifest["representative_files"]:
            source, drop_date = name.split("_")[0], name.split("_")[1]
            check(f"representative {name} identical to landing drop",
                  (RAW / name).read_bytes()
                  == (LANDING / f"{source}_{drop_date}.csv").read_bytes())
        raw_bytes = sum(p.stat().st_size for p in RAW.glob("*"))
        check("data/raw total under 2MB", raw_bytes < 2_000_000,
              f"{raw_bytes} bytes")

    # ---- decision arithmetic ---------------------------------------------
    eq("summary drops", S["drops_total"], len(audit))
    eq("decisions sum to drops",
       S["accept"] + S["accept_with_warning"] + S["quarantine"],
       S["drops_total"])
    for decision, field in (("ACCEPT", "accept"),
                            ("ACCEPT_WITH_WARNING", "accept_with_warning"),
                            ("QUARANTINE", "quarantine")):
        eq(f"summary {field}",
           S[field], sum(1 for r in audit if r["decision"] == decision))
    for source in ("orders", "payments", "inventory"):
        rows = [r for r in audit if r["source"] == source]
        b = S["by_source"][source]
        eq(f"{source} drops", b["drops"], len(rows))
        eq(f"{source} quarantine", b["quarantine"],
           sum(1 for r in rows if r["decision"] == "QUARANTINE"))
        eq(f"{source} rows loaded+held = rows in",
           b["rows_loaded"] + b["rows_held"], b["rows_in_drops"])
    eq("rows loaded+held = rows in",
       S["rows_loaded"] + S["rows_held"], S["rows_in_drops"])
    eq("daily rows_loaded sum", sum(d["rows_loaded"] for d in S["daily"]),
       S["rows_loaded"])
    eq("daily quarantine sum", sum(d["quarantine"] for d in S["daily"]),
       S["quarantine"])

    # ---- incidents / quarantine / alerts reconcile -------------------------
    eq("incidents total", S["incidents_total"], len(incidents))
    eq("breaking incidents", S["incidents_breaking"],
       sum(1 for i in incidents if i["severity"] == "BREAKING"))
    eq("non-breaking incidents", S["incidents_non_breaking"],
       sum(1 for i in incidents if i["severity"] == "NON_BREAKING"))
    check("breaking findings only on quarantined drops",
          all(audit_by[(i["source"], i["drop_date"])]["decision"]
              == "QUARANTINE"
              for i in incidents if i["severity"] == "BREAKING"))
    check("non-breaking findings only on warning drops",
          all(audit_by[(i["source"], i["drop_date"])]["decision"]
              == "ACCEPT_WITH_WARNING"
              for i in incidents if i["severity"] == "NON_BREAKING"))
    check("clean drops have no findings",
          all(not [i for i in incidents
                   if (i["source"], i["drop_date"])
                   == (r["source"], r["drop_date"])]
              for r in audit if r["decision"] == "ACCEPT"))
    eq("quarantine rows = quarantined drops", len(quarantine),
       S["quarantine"])
    eq("rows held", S["rows_held"],
       sum(int(r["rows_held"]) for r in quarantine))
    eq("value held", S["value_held_pkr_observed"],
       sum(int(r["value_pkr_observed"]) for r in quarantine))
    check("quarantine status held_not_loaded",
          all(r["status"] == "held_not_loaded" for r in quarantine))
    drops_with_findings = {(i["source"], i["drop_date"])
                           for i in incidents}
    eq("one alert per drop with findings", len(alerts),
       len(drops_with_findings))
    eq("summary alerts", S["alerts_total"], len(alerts))
    check("alerts honestly simulated",
          all(r["channel"] == "simulated_log_only" for r in alerts))

    # ---- warehouse recomputed from landing, accepted drops only -------------
    accepted = {(r["source"], r["drop_date"]) for r in audit
                if r["decision"] != "QUARANTINE"}
    wh = {"orders_rows": 0, "orders_value": 0, "payments_rows": 0,
          "payments_total": 0, "inventory_rows": 0, "promo": 0}
    inv_by_date = {}
    for source, drop_date in sorted(accepted):
        rows = load_csv(LANDING / f"{source}_{drop_date}.csv")
        if source == "orders":
            wh["orders_rows"] += len(rows)
            wh["orders_value"] += sum(
                int(num(r["qty"])) * int(num(r["unit_price_pkr"]))
                - int(num(r["discount_pkr"])) for r in rows)
            wh["promo"] += sum(1 for r in rows if r.get("promo_code"))
        elif source == "payments":
            wh["payments_rows"] += len(rows)
            wh["payments_total"] += sum(int(num(r["amount_pkr"]))
                                         for r in rows)
        else:
            wh["inventory_rows"] += len(rows)
            inv_by_date[drop_date] = sum(
                int(num(r["qty_on_hand"])) * int(num(r["unit_cost_pkr"]))
                for r in rows)
    latest_inv = max(inv_by_date)
    W = S["warehouse"]
    eq("wh orders rows recomputed", W["wh_orders_rows"],
       wh["orders_rows"])
    eq("wh orders value recomputed", W["wh_orders_net_value_pkr"],
       wh["orders_value"])
    eq("wh payments rows recomputed", W["wh_payments_rows"],
       wh["payments_rows"])
    eq("wh payments total recomputed", W["wh_payments_total_pkr"],
       wh["payments_total"])
    eq("wh inventory rows recomputed", W["wh_inventory_rows"],
       wh["inventory_rows"])
    eq("latest inventory snapshot", W["latest_inventory_snapshot"],
       latest_inv)
    eq("latest inventory valuation recomputed",
       W["latest_inventory_valuation_pkr"], inv_by_date[latest_inv])
    eq("promo orders recomputed", W["orders_with_promo_code"],
       wh["promo"])

    con = sqlite3.connect(ROOT / "data" / "processed"
                          / "contract_guard.db")
    for table, want in (("wh_orders", wh["orders_rows"]),
                        ("wh_payments", wh["payments_rows"]),
                        ("wh_inventory", wh["inventory_rows"]),
                        ("drop_audit", len(audit)),
                        ("incident_log", len(incidents)),
                        ("quarantine_log", len(quarantine)),
                        ("alert_log", len(alerts)),
                        ("contract_registry", 4)):
        eq(f"db {table} count",
           con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
           want)
    # quarantined drops absent, accepted drops present, per source
    for r in audit:
        n = con.execute(
            f"SELECT COUNT(*) FROM wh_{r['source']} WHERE drop_date = ?",
            (r["drop_date"],)).fetchone()[0]
        if r["decision"] == "QUARANTINE":
            check(f"quarantined {r['source']} {r['drop_date']} "
                  "absent from warehouse", n == 0, f"found {n} rows")
        else:
            check(f"accepted {r['source']} {r['drop_date']} "
                  "present in warehouse",
                  n == int(r["loaded_rows"]),
                  f"found {n} want {r['loaded_rows']}")
    con.close()

    # ---- damage-prevented arithmetic -----------------------------------------
    d = S["damage_prevented"]
    eq("paisa overstatement = as-landed - true",
       d["paisa_overstatement_prevented_pkr"],
       d["paisa_valuation_as_landed_pkr"]
       - d["paisa_valuation_true_pkr"])
    eq("paisa true = as-landed / 100",
       d["paisa_valuation_true_pkr"],
       round(d["paisa_valuation_as_landed_pkr"] / 100))
    usd_row = next(r for r in quarantine
                   if r["source"] == "payments"
                   and r["drop_date"] == d["usd_payments_drop"])
    eq("usd observed total matches quarantine row",
       d["usd_payments_observed_numeric_total"],
       int(usd_row["value_pkr_observed"]))
    eq("approved v2 first drop accepted clean",
       S["approved_change"]["first_v2_drop_decision"], "ACCEPT")

    # ---- workbook: formulas + LibreOffice recalc ------------------------------
    from openpyxl import load_workbook
    wb_path = OUT / "data_contracts_guard_workbook_SAMPLE.xlsx"
    recalc_path = OUT / ".recalc" / wb_path.name
    check("workbook exists", wb_path.exists())
    check("recalc copy exists (run src/recalc.py)", recalc_path.exists())
    if wb_path.exists():
        wb = load_workbook(wb_path)
        eq("workbook sheets", wb.sheetnames,
           ["ReadMe", "Dashboard", "Contract_Catalogue", "Drop_Audit",
            "Incident_Log", "Quarantine", "Warehouse_Totals", "Method"])
        dash_formulas = [c.value for row in wb["Dashboard"].iter_rows()
                         for c in row
                         if isinstance(c.value, str)
                         and c.value.startswith("=")]
        check("dashboard has live formulas", len(dash_formulas) >= 12,
              f"{len(dash_formulas)} formulas")
        check("classic functions only (no _xlfn)",
              all("_xlfn" not in f for f in dash_formulas))
    if recalc_path.exists():
        rwb = load_workbook(recalc_path, data_only=True)
        dash = rwb["Dashboard"]
        eq("recalc drops judged", dash["B5"].value, S["drops_total"])
        eq("recalc accept", dash["B6"].value, S["accept"])
        eq("recalc warning", dash["B7"].value,
           S["accept_with_warning"])
        eq("recalc quarantine", dash["B8"].value, S["quarantine"])
        eq("recalc loaded share", dash["B9"].value,
           S["accept_rate_pct"] / 100, tol=0.001)
        eq("recalc rows in", dash["B10"].value, S["rows_in_drops"])
        eq("recalc rows loaded", dash["B11"].value, S["rows_loaded"])
        eq("recalc rows held", dash["B12"].value, S["rows_held"])
        eq("recalc value held", dash["B13"].value,
           S["value_held_pkr_observed"])
        eq("recalc breaking findings", dash["B14"].value,
           S["incidents_breaking"])
        eq("recalc orders quarantined", dash["B16"].value,
           S["by_source"]["orders"]["quarantine"])
        eq("recalc payments quarantined", dash["B17"].value,
           S["by_source"]["payments"]["quarantine"])
        eq("recalc inventory quarantined", dash["B18"].value,
           S["by_source"]["inventory"]["quarantine"])
        errors = [f"{ws.title}!{c.coordinate}={c.value}"
                  for ws in rwb.worksheets for row in ws.iter_rows()
                  for c in row
                  if isinstance(c.value, str)
                  and c.value.startswith("#")]
        eq("recalc has no error values", errors, [])

    # ---- charts, PDF, LICENSE, docs -------------------------------------------
    for name in ("drop_decisions_timeline.png", "incidents_by_check.png",
                 "rows_loaded_vs_held.png", "value_held_by_incident.png"):
        p = OUT / name
        check(f"chart {name} exists and is non-trivial",
              p.exists() and p.stat().st_size > 10_000,
              f"{p.stat().st_size if p.exists() else 0} bytes")
    pdf = OUT / "data_contracts_guard_report_SAMPLE.pdf"
    check("pdf exists and is non-trivial",
          pdf.exists() and pdf.stat().st_size > 50_000)
    if pdf.exists():
        pages = len(re.findall(rb"/Type\s*/Page[^s]",
                               pdf.read_bytes()))
        check("pdf has at least 5 pages", pages >= 5, f"{pages} pages")
    lic = (ROOT / "LICENSE").read_bytes()
    eq("LICENSE is 270 bytes", len(lic), 270)
    check("LICENSE is the All Rights Reserved text",
          b"All Rights Reserved" in lic and b"Muhammad Hashir" in lic)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for token in ("SAMPLE", "fictional", "Hazara Distribution Co",
                  f"{S['quarantine']} quarantined",
                  f"{S['rows_held']:,}",
                  f"PKR {d['paisa_overstatement_prevented_pkr']:,}",
                  "simulated"):
        check(f"README states {token!r}", token in readme)
    package = (ROOT / "PACKAGE-NOTE.md").read_text(encoding="utf-8")
    for tier in ("$20", "$65", "$140"):
        check(f"PACKAGE-NOTE tier {tier}", tier in package)
    for doc in ("docs/method.md", "data/README.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        check(f"{doc} exists with SAMPLE honesty",
              "SAMPLE" in text and len(text) > 800)
    schema = (ROOT / "data" / "schema.sql").read_text(encoding="utf-8")
    for table in ("contract_registry", "drop_audit", "incident_log",
                  "quarantine_log", "alert_log", "wh_orders",
                  "wh_payments", "wh_inventory"):
        check(f"schema.sql defines {table}",
              f"CREATE TABLE {table}" in schema)
    queries = (ROOT / "sql" / "analysis_queries.sql").read_text(
        encoding="utf-8")
    eq("analysis queries count", queries.count("SELECT"), 10)

    print(f"\n{passed} checks passed, {failed} failed.")
    if failures:
        print("Failures:")
        for f in failures:
            print(f"  - {f}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
