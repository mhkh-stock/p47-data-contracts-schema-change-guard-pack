#!/usr/bin/env python3
"""P47 verification suite: independent recomputation, no guard trust.

The planted-truth manifest (data/raw/data_manifest.json) says what
SHOULD have happened to each of the 90 SAMPLE drops; this suite
checks the guard's audit against it drop by drop, recomputes every
audit value and warehouse row from the landing CSVs with plain
Python, reconciles every export cell and every summary field
against that recomputation, executes the analysis SQL, recalculates
the workbook formulas in LibreOffice (via src/recalc.py output),
reads the PDF text, and runs synthetic guard regressions (missing
drop, cross-day duplicate keys, BOM, duplicate header, malformed
rows, invalid dates, NULL tokens, renamed money columns, empty
landing). A check that cannot run fails loudly.

Run: python3 src/checks.py [--client]
(--client skips the SAMPLE manifest/README expectations and instead
verifies the summary labels itself as client.)
"""
import base64
import csv
import hashlib
import json
import re
import sqlite3
import sys
import tempfile
import zlib
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW, LANDING, OUT = ROOT / "data" / "raw", ROOT / "data" / "landing", \
    ROOT / "outputs"
CLIENT = "--client" in sys.argv
passed = failed = 0
failures = []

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


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        failures.append(f"{name} {detail}".strip())
        print(f"FAIL: {name} {detail}")


def eq(name, got, want, tol=0):
    if isinstance(got, (int, float)) and isinstance(want, (int, float)) \
            and not isinstance(got, bool) \
            and not isinstance(want, bool):
        ok = abs(got - want) <= tol
    else:
        ok = got == want
    check(name, ok, f"got {got!r} want {want!r}")


def load_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def maybe_int(raw):
    return None if raw in ("", None) else int(raw)


def is_null(raw):
    return raw is None or str(raw).strip() == "" or \
        str(raw).strip().lower() in ("null", "none")


def parse_number(raw):
    try:
        return float(str(raw).strip().replace(",", ""))
    except (ValueError, AttributeError):
        return None


def read_drop(path):
    """(header, stripped rows) exactly as a by-name loader sees it."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        raw = list(csv.reader(fh))
    header = [h.strip() for h in raw[0]] if raw else []
    rows = []
    for fields in raw[1:]:
        if not fields or all(f.strip() == "" for f in fields):
            continue
        row = {}
        for i, name in enumerate(header):
            if name not in row:
                row[name] = fields[i].strip() if i < len(fields) else ""
        rows.append(row)
    return header, rows


def recompute_value(source, header, rows, contract_columns):
    needed = list({"orders": ("qty", "unit_price_pkr",
                               "discount_pkr"),
                   "payments": ("amount_pkr",),
                   "inventory": ("qty_on_hand",
                                 "unit_cost_pkr")}[source])
    if not rows:
        return None
    missing = [c for c in needed if c not in rows[0]]
    if missing:
        if len(missing) != 1:
            return None
        candidates = [h for h in dict.fromkeys(header)
                      if h not in contract_columns and all(
                          parse_number(r.get(h)) is not None
                          for r in rows)]
        if len(candidates) != 1:
            return None
        needed[needed.index(missing[0])] = candidates[0]
    total = 0.0
    for r in rows:
        vals = [parse_number(r.get(c)) for c in needed]
        if any(v is None for v in vals):
            return None
        total += (vals[0] * vals[1] - vals[2] if source == "orders"
                  else vals[0] if source == "payments"
                  else vals[0] * vals[1])
    return round(total)


def pdf_text(path):
    data = path.read_bytes()
    texts = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        try:
            dec = zlib.decompress(
                base64.a85decode(m.group(1).strip(), adobe=True))
        except Exception:
            continue
        if len(dec) > 200_000 or b" Tj" not in dec:
            continue
        for s in re.findall(rb"\((?:\\.|[^()\\])*\)\s*Tj", dec):
            texts.append(s[1:s.rindex(b")")]
                         .replace(b"\\(", b"(").replace(b"\\)", b")")
                         .replace(b"\\\\", b"\\")
                         .decode("latin-1"))
    return " ".join(texts)


def synthetic_rows(contract, drop_date, n=None):
    n = n or contract["volume"]["min_rows"]
    rows = []
    for i in range(n):
        row = {}
        for col in contract["columns"]:
            name = col["name"]
            if "enum" in col:
                row[name] = col["enum"][0]
            elif col["type"] == "date":
                row[name] = drop_date
            elif col["type"] in ("int", "decimal"):
                value = col.get("median_min", col.get("min", 10))
                if name == "qty_on_hand":
                    value = 100
                if name == "qty_reserved":
                    value = 0
                row[name] = str(value)
            elif name in contract["key_columns"]:
                row[name] = f"{name}-{i}"
            else:
                row[name] = f"{name}-x"
        rows.append(row)
    return rows


def write_drop(path, rows, fields=None, bom=False, extra_field=False):
    fields = fields or list(rows[0].keys())
    lines = [",".join(fields)]
    for r in rows:
        lines.append(",".join(str(r.get(f, "")) for f in fields)
                     + (",SURPRISE" if extra_field else ""))
    data = ("\n".join(lines) + "\n").encode("utf-8")
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)


def guard_regressions(contracts):
    from contracts import contract_for
    from guard import evaluate_drop, run_guard
    import copy
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        day = "2026-12-01"
        contract = contract_for("orders", day, contracts)
        base = synthetic_rows(contract, day)

        def judge(name, rows, fields=None, bom=False, extra=False,
                  contract_override=None, source="orders",
                  drop_date=day):
            path = tmp / f"{name}.csv"
            if rows:
                write_drop(path, rows, fields, bom, extra)
            else:
                path.write_text(",".join(fields or []) + "\n")
            result = evaluate_drop(
                source, drop_date, path,
                contract_override or contract_for(source, drop_date,
                                                  contracts))
            return result

        def checks_of(result):
            return {f["check"] for f in result["findings"]}

        r = judge("clean", [dict(x) for x in base])
        eq("regression clean synthetic drop accepts",
           r["decision"], "ACCEPT")
        r = judge("bom", [dict(x) for x in base], bom=True)
        eq("regression BOM drop accepts", r["decision"], "ACCEPT")
        rows = [dict(x, status=" completed ", order_date=f" {day} ")
                for x in base]
        r = judge("whitespace", rows)
        check("regression whitespace judged and stored stripped",
              r["decision"] == "ACCEPT"
              and r["raw_rows"][0]["status"] == "completed"
              and r["raw_rows"][0]["order_date"] == day)
        fields = list(base[0].keys()) + ["qty"]
        r = judge("dupheader", [dict(x) for x in base], fields=fields)
        check("regression duplicate header quarantines",
              r["decision"] == "QUARANTINE"
              and "duplicate_column" in checks_of(r))
        r = judge("extrafield", [dict(x) for x in base], extra=True)
        check("regression extra field quarantines",
              "malformed_row" in checks_of(r))
        rows = [dict(x, order_date="2026-11-31") for x in base]
        r = judge("baddate", rows, drop_date="2026-11-30")
        check("regression invalid calendar date quarantines, no crash",
              "date_format_change" in checks_of(r))
        rows = [dict(x, customer_id="NULL") for x in base]
        r = judge("nulltoken", rows)
        check("regression NULL token counts as blank",
              "null_rate_spike" in checks_of(r))
        rows = [dict(x, qty="abc") for x in base]
        r = judge("qtytext", rows)
        check("regression qty text quarantines",
              "type_change" in checks_of(r))
        rows = [dict(x, qty="1.5", discount_pkr="0") for x in base]
        r = judge("qtydecimal", rows)
        check("regression non-integral widening quarantines",
              r["decision"] == "QUARANTINE"
              and "type_widening" in checks_of(r))
        modified = copy.deepcopy(contract)
        for col in modified["columns"]:
            if col["name"] == "qty":
                col["type"] = "decimal"
        rows = [dict(x, qty="abc") for x in base]
        r = judge("decimaltext", rows, contract_override=modified)
        check("regression decimal-typed text quarantines",
              "type_change" in checks_of(r))
        modified = copy.deepcopy(contract)
        for col in modified["columns"]:
            if col["name"] == "unit_price_pkr":
                col.pop("median_max", None)
                col["median_min"] = 999999
        r = judge("medianone", [dict(x) for x in base],
                  contract_override=modified)
        check("regression one-sided median bound, no crash",
              "median_out_of_bounds" in checks_of(r))
        rows = []
        for x in base:
            y = dict(x)
            y["price_pkr"] = y.pop("unit_price_pkr")
            rows.append(y)
        fields = ["price_pkr" if f == "unit_price_pkr" else f
                  for f in base[0]]
        r = judge("renamedprice", rows, fields=fields)
        check("regression renamed price quarantines but is sized",
              r["decision"] == "QUARANTINE"
              and "missing_required_column" in checks_of(r)
              and r["value_pkr_observed"] is not None)
        r = judge("headeronly", [], fields=list(base[0].keys()))
        check("regression header-only quarantines, value unknown",
              r["decision"] == "QUARANTINE"
              and r["value_pkr_observed"] is None
              and "volume_out_of_bounds" in checks_of(r))
        # missing drop + cross-day duplicate keys through run_guard
        landing = tmp / "landing"
        landing.mkdir()
        for source in ("orders", "payments", "inventory"):
            for d in ("2026-12-01", "2026-12-02"):
                if source == "payments" and d == "2026-12-02":
                    continue  # the missing drop
                c = contract_for(source, d, contracts)
                rows = synthetic_rows(c, d)
                if source == "orders" and d == "2026-12-02":
                    first = synthetic_rows(c, "2026-12-01")
                    rows = [dict(x, order_date=d) for x in first]
                write_drop(landing / f"{source}_{d}.csv", rows)
        results = run_guard(landing)
        by_key = {(r["source"], r["drop_date"]): r for r in results}
        eq("regression guard grid is sources x dates",
           len(results), 6)
        check("regression missing drop quarantined with alert finding",
              by_key[("payments", "2026-12-02")]["decision"]
              == "QUARANTINE"
              and "missing_drop" in checks_of(
                  by_key[("payments", "2026-12-02")]))
        check("regression cross-day duplicate keys quarantined",
              by_key[("orders", "2026-12-02")]["decision"]
              == "QUARANTINE"
              and "duplicate_keys_across_drops" in checks_of(
                  by_key[("orders", "2026-12-02")]))
        empty = tmp / "empty"
        empty.mkdir()
        try:
            run_guard(empty)
            check("regression empty landing fails clean", False)
        except ValueError:
            check("regression empty landing fails clean", True)
        (landing / "returns_2026-12-01.csv").write_text("a,b\n1,2\n")
        try:
            run_guard(landing)
            check("regression unknown landing file fails clean", False)
        except ValueError:
            check("regression unknown landing file fails clean", True)


def main():
    S = json.loads((OUT / "contract_guard_summary.json").read_text(
        encoding="utf-8"))
    audit = load_csv(OUT / "drop_audit_SAMPLE.csv")
    incidents = load_csv(OUT / "drift_incident_log_SAMPLE.csv")
    quarantine = load_csv(OUT / "quarantine_SAMPLE.csv")
    alerts = load_csv(OUT / "alert_log_SAMPLE.csv")
    catalogue = load_csv(OUT / "contract_catalogue_SAMPLE.csv")
    audit_by = {(r["source"], r["drop_date"]): r for r in audit}

    sys.path.insert(0, str(ROOT / "src"))
    from contracts import (SOURCES, catalogue_rows, contract_for,
                           load_contracts, validate_contracts)
    contracts = load_contracts()
    eq("contracts structurally valid", validate_contracts(contracts),
       [])
    eq("contract files", sum(len(v) for v in contracts.values()),
       len(S["contracts"]))
    if not CLIENT:
        eq("orders v1 in force 2026-11-19",
           contract_for("orders", "2026-11-19", contracts)["version"],
           1)
        eq("orders v2 in force 2026-11-20",
           contract_for("orders", "2026-11-20", contracts)["version"],
           2)
    expected_catalogue = catalogue_rows(contracts)
    eq("catalogue rows = promised columns", len(catalogue),
       len(expected_catalogue))
    eq("summary catalogue rows", S["catalogue_rows"],
       len(expected_catalogue))
    for i, (got, want) in enumerate(zip(catalogue,
                                        expected_catalogue)):
        eq(f"catalogue row {i} exact",
           got, {k: str(v) for k, v in want.items()})
    check("v2 approves promo_code + partially_dispatched",
          any(r["column"] == "promo_code"
              and r["contract_version"] == "2" for r in catalogue)
          and any("partially_dispatched" in r["enum"]
                  for r in catalogue))

    for src in ("guard.py", "build_db.py", "analysis.py"):
        text = (ROOT / "src" / src).read_text(encoding="utf-8")
        check(f"{src} never reads the manifest",
              "data_manifest" not in text
              and "expected_decision" not in text)

    guard_regressions(contracts)

    # ---- SAMPLE planted truth ------------------------------------------
    if not CLIENT:
        manifest = json.loads((RAW / "data_manifest.json").read_text(
            encoding="utf-8"))
        eq("manifest drops", manifest["drops_total"], 90)
        eq("audit drops", len(audit), 90)
        eq("landing files",
           len([p for p in LANDING.iterdir()
                if p.suffix.lower() == ".csv"]), 90)
        for d in manifest["drops"]:
            key = (d["source"], d["drop_date"])
            row = audit_by.get(key)
            check(f"decision {key[0]} {key[1]}",
                  row is not None
                  and row["decision"] == d["expected_decision"],
                  f"got {row and row['decision']} "
                  f"want {d['expected_decision']} "
                  f"({d['planted_kind']})")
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
        eq("representative file count",
           len(manifest["representative_files"]),
           len(list(RAW.glob("*_SAMPLE.csv"))))
        for name in manifest["representative_files"]:
            source, drop_date = name.split("_")[0], name.split("_")[1]
            check(f"representative {name} identical to landing drop",
                  (RAW / name).read_bytes()
                  == (LANDING / f"{source}_{drop_date}.csv")
                  .read_bytes())
        raw_bytes = sum(p.stat().st_size for p in RAW.glob("*"))
        check("data/raw total under 2MB", raw_bytes < 2_000_000,
              f"{raw_bytes} bytes")

    # ---- audit grid + decision/incident consistency ---------------------
    dates = sorted({r["drop_date"] for r in audit})
    expected_dates = []
    day = date.fromisoformat(dates[0])
    while day <= date.fromisoformat(dates[-1]):
        expected_dates.append(day.isoformat())
        day += timedelta(days=1)
    eq("audit dates contiguous", dates, expected_dates)
    eq("audit grid sources x dates", len(audit),
       len(SOURCES) * len(dates))
    for d in dates:
        for source in SOURCES:
            check(f"audit has {source} {d}",
                  (source, d) in audit_by)
    incidents_by = {}
    for i in incidents:
        incidents_by.setdefault((i["source"], i["drop_date"]),
                                []).append(i)
    for r in audit:
        key = (r["source"], r["drop_date"])
        here = incidents_by.get(key, [])
        breaking = [i for i in here if i["severity"] == "BREAKING"]
        warnings = [i for i in here
                    if i["severity"] == "NON_BREAKING"]
        eq(f"audit breaking count {key}",
           int(r["breaking_findings"]), len(breaking))
        eq(f"audit warning count {key}",
           int(r["warning_findings"]), len(warnings))
        want = ("QUARANTINE" if breaking else
                 "ACCEPT_WITH_WARNING" if warnings else "ACCEPT")
        eq(f"decision matches findings {key}", r["decision"], want)
        eq(f"loaded rows {key}", int(r["loaded_rows"]),
           0 if r["decision"] == "QUARANTINE"
           else int(r["rows_in_drop"]))
        contract = contract_for(r["source"], r["drop_date"], contracts)
        eq(f"contract version in force {key}",
           int(r["contract_version"]), contract["version"])
        if r["file_name"] == "(missing)":
            check(f"missing drop finding {key}",
                  any(i["check_name"] == "missing_drop"
                      for i in here) and int(r["rows_in_drop"]) == 0)
        else:
            header, rows = read_drop(LANDING / r["file_name"])
            eq(f"rows recomputed {key}", int(r["rows_in_drop"]),
               len(rows))
            eq(f"value recomputed {key}",
               maybe_int(r["value_pkr_observed"]),
               recompute_value(r["source"], header, rows,
                               {c["name"]
                                for c in contract["columns"]}))

    # ---- summary recomputed field by field ------------------------------
    eq("summary sample flag", S["sample"], not CLIENT)
    eq("summary business", S["business"],
       "Client drops in data/landing" if CLIENT
       else "Hazara Distribution Co, Abbottabad")
    eq("summary period", S["period"], [dates[0], dates[-1]])
    eq("summary sources", S["sources"], SOURCES)
    eq("summary contracts", S["contracts"], [
        {"source": source, "version": c["version"],
         "effective_from": c["effective_from"],
         "effective_to": c["effective_to"],
         "owner_role": c["owner_role"],
         "contract_file": c["_file"]}
        for source in sorted(contracts)
        for c in contracts[source]])
    decisions = Counter(r["decision"] for r in audit)
    eq("summary drops", S["drops_total"], len(audit))
    for decision, field in (("ACCEPT", "accept"),
                            ("ACCEPT_WITH_WARNING",
                             "accept_with_warning"),
                            ("QUARANTINE", "quarantine")):
        eq(f"summary {field}", S[field], decisions.get(decision, 0))
    eq("summary accept rate", S["accept_rate_pct"], round(
        100 * (decisions.get("ACCEPT", 0)
               + decisions.get("ACCEPT_WITH_WARNING", 0))
        / len(audit), 1))
    for source in SOURCES:
        rows = [r for r in audit if r["source"] == source]
        held = [maybe_int(r["value_pkr_observed"]) for r in rows
                if r["decision"] == "QUARANTINE"]
        eq(f"summary by_source {source}", S["by_source"][source], {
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
                v for v in held if v is not None),
            "value_held_unknown_drops": sum(
                1 for v in held if v is None)})
    eq("summary rows in", S["rows_in_drops"],
       sum(int(r["rows_in_drop"]) for r in audit))
    eq("summary rows loaded", S["rows_loaded"],
       sum(int(r["loaded_rows"]) for r in audit))
    eq("summary rows held", S["rows_held"],
       sum(int(r["rows_held"]) for r in quarantine))
    held_values = [maybe_int(r["value_pkr_observed"])
                   for r in quarantine]
    eq("summary value held", S["value_held_pkr_observed"],
       sum(v for v in held_values if v is not None))
    eq("summary value held unknown", S["value_held_unknown_drops"],
       sum(1 for v in held_values if v is None))
    eq("summary incidents", S["incidents_total"], len(incidents))
    eq("summary breaking", S["incidents_breaking"],
       sum(1 for i in incidents if i["severity"] == "BREAKING"))
    eq("summary non-breaking", S["incidents_non_breaking"],
       sum(1 for i in incidents if i["severity"] == "NON_BREAKING"))
    eq("summary incidents by check", S["incidents_by_check"],
       dict(Counter(i["check_name"] for i in incidents)))
    eq("summary alerts", S["alerts_total"], len(alerts))
    eq("summary alerts breaking", S["alerts_breaking"],
       sum(1 for a in alerts if a["severity"] == "BREAKING"))
    eq("summary daily", S["daily"], [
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
        for d in dates])
    eq("summary quarantine detail", S["quarantine_detail"], [
        {"source": r["source"], "drop_date": r["drop_date"],
         "rows_held": int(r["rows_held"]),
         "value_pkr_observed": maybe_int(r["value_pkr_observed"]),
         "breaking_checks": r["breaking_checks"]}
        for r in quarantine])
    eq("summary warning detail", S["warning_detail"], [
        {"source": r["source"], "drop_date": r["drop_date"],
         "check_name": r["check_name"]}
        for r in incidents if r["severity"] == "NON_BREAKING"])

    # quarantine / alert exports exact against audit + incidents
    expected_quarantine = []
    for r in audit:
        if r["decision"] != "QUARANTINE":
            continue
        contract = contract_for(r["source"], r["drop_date"], contracts)
        expected_quarantine.append({
            "source": r["source"], "drop_date": r["drop_date"],
            "file_name": r["file_name"],
            "contract_version": r["contract_version"],
            "rows_held": r["rows_in_drop"],
            "value_pkr_observed": r["value_pkr_observed"],
            "breaking_checks": ";".join(sorted({
                i["check_name"] for i in incidents
                if (i["source"], i["drop_date"])
                == (r["source"], r["drop_date"])
                and i["severity"] == "BREAKING"})),
            "owner_role": contract["owner_role"],
            "status": "held_not_loaded"})
    eq("quarantine export exact", quarantine, expected_quarantine)
    drops_with_findings = {(i["source"], i["drop_date"])
                           for i in incidents}
    eq("one alert per drop with findings", len(alerts),
       len(drops_with_findings))
    for a in alerts:
        key = (a["source"], a["drop_date"])
        row = audit_by[key]
        contract = contract_for(a["source"], a["drop_date"], contracts)
        check(f"alert {key} recipient/severity/channel",
              a["recipient_role"] == contract["owner_role"]
              and a["channel"] == "simulated_log_only"
              and a["severity"] == (
                  "BREAKING" if row["decision"] == "QUARANTINE"
                  else "NON_BREAKING")
              and a["raised_at"]
              == f"{a['drop_date']} 06:05 PKT (simulated)")
        check(f"alert {key} message names checks and rows",
              all(i["check_name"] in a["message"]
                  for i in incidents_by[key])
              and f"Rows {row['rows_in_drop']}" in a["message"])

    # ---- warehouse content recomputed from landing ----------------------
    expected_wh = {s: [] for s in SOURCES}
    inv_by_date = {}
    for r in audit:
        if r["decision"] == "QUARANTINE":
            continue
        _, rows = read_drop(LANDING / r["file_name"])
        for row in rows:
            vals = []
            for col in WH_COLUMNS[r["source"]]:
                v = row.get(col, "")
                if is_null(v):
                    vals.append(None)
                elif col in INT_COLUMNS:
                    vals.append(int(float(v)))
                else:
                    vals.append(v)
            expected_wh[r["source"]].append(
                tuple(vals + [r["drop_date"],
                              int(r["contract_version"])]))
            if r["source"] == "inventory":
                inv_by_date[r["drop_date"]] = inv_by_date.get(
                    r["drop_date"], 0) + int(float(
                        row["qty_on_hand"])) * int(float(
                            row["unit_cost_pkr"]))
    con = sqlite3.connect(ROOT / "data" / "processed"
                          / "contract_guard.db")
    for source in SOURCES:
        got = con.execute(f"SELECT * FROM wh_{source}").fetchall()
        eq(f"db wh_{source} content exact",
           sorted(got, key=repr), sorted(expected_wh[source],
                                         key=repr))
    W = S["warehouse"]
    orders = expected_wh["orders"]
    payments = expected_wh["payments"]
    inventory = expected_wh["inventory"]
    latest_inv = max(inv_by_date) if inv_by_date else None
    eq("summary warehouse", W, {
        "wh_orders_rows": len(orders),
        "wh_orders_net_value_pkr": sum(
            r[4] * r[5] - r[6] for r in orders),
        "wh_orders_drop_days": len({r[11] for r in orders}),
        "wh_payments_rows": len(payments),
        "wh_payments_total_pkr": sum(r[3] for r in payments),
        "wh_payments_drop_days": len({r[7] for r in payments}),
        "wh_inventory_rows": len(inventory),
        "wh_inventory_snapshot_days": len({r[2] for r in inventory}),
        "latest_inventory_snapshot": latest_inv,
        "latest_inventory_valuation_pkr":
            inv_by_date[latest_inv] if latest_inv else None,
        "orders_with_promo_code": sum(1 for r in orders
                                      if r[10] is not None)})
    # guard tables exact against exports
    eq("db drop_audit exact", con.execute(
        "SELECT source,drop_date,file_name,contract_version,"
        "rows_in_drop,decision,breaking_findings,warning_findings,"
        "value_pkr_observed,loaded_rows FROM drop_audit "
        "ORDER BY drop_date,source").fetchall(),
        [(r["source"], r["drop_date"], r["file_name"],
          int(r["contract_version"]), int(r["rows_in_drop"]),
          r["decision"], int(r["breaking_findings"]),
          int(r["warning_findings"]),
          maybe_int(r["value_pkr_observed"]),
          int(r["loaded_rows"]))
         for r in sorted(audit,
                         key=lambda x: (x["drop_date"], x["source"]))])
    eq("db incident_log exact", sorted(con.execute(
        "SELECT source,drop_date,contract_version,check_name,"
        "severity,detail,decision FROM incident_log").fetchall(),
        key=repr),
        sorted([(i["source"], i["drop_date"],
                 int(i["contract_version"]), i["check_name"],
                 i["severity"], i["detail"], i["decision"])
                for i in incidents], key=repr))
    eq("db quarantine_log exact", sorted(con.execute(
        "SELECT source,drop_date,file_name,contract_version,"
        "rows_held,value_pkr_observed,breaking_checks,owner_role,"
        "status FROM quarantine_log").fetchall(), key=repr),
        sorted([(r["source"], r["drop_date"], r["file_name"],
                 int(r["contract_version"]), int(r["rows_held"]),
                 maybe_int(r["value_pkr_observed"]),
                 r["breaking_checks"], r["owner_role"], r["status"])
                for r in quarantine], key=repr))
    eq("db alert_log exact", con.execute(
        "SELECT raised_at,source,drop_date,severity,recipient_role,"
        "channel,message FROM alert_log ORDER BY alert_id"
        ).fetchall(),
        [(a["raised_at"], a["source"], a["drop_date"], a["severity"],
          a["recipient_role"], a["channel"], a["message"])
         for a in alerts])
    eq("db contract_registry exact", con.execute(
        "SELECT source,version,effective_from,effective_to,"
        "owner_role,consumer_role,grain,key_columns,contract_file "
        "FROM contract_registry ORDER BY source,version").fetchall(),
        [(source, c["version"], c["effective_from"],
          c["effective_to"], c["owner_role"], c["consumer_role"],
          c["grain"], "+".join(c["key_columns"]), c["_file"])
         for source in sorted(contracts) for c in contracts[source]])

    # ---- damage prevented / approved change ------------------------------
    d = S["damage_prevented"]
    if CLIENT:
        check("client damage figures are null, not invented",
              d["paisa_overstatement_prevented_pkr"] is None
              and d["usd_payments_drop"] is None)
    else:
        paisa_row = next(r for r in quarantine
                         if r["source"] == "inventory"
                         and r["drop_date"] == "2026-11-22")
        usd_row = next(r for r in quarantine
                       if r["source"] == "payments"
                       and r["drop_date"] == "2026-11-10")
        eq("paisa as-landed", d["paisa_valuation_as_landed_pkr"],
           int(paisa_row["value_pkr_observed"]))
        eq("paisa true = as-landed / 100",
           d["paisa_valuation_true_pkr"],
           round(d["paisa_valuation_as_landed_pkr"] / 100))
        eq("paisa overstatement",
           d["paisa_overstatement_prevented_pkr"],
           d["paisa_valuation_as_landed_pkr"]
           - d["paisa_valuation_true_pkr"])
        eq("usd observed total",
           d["usd_payments_observed_numeric_total"],
           int(usd_row["value_pkr_observed"]))
    approved = S["approved_change"]
    if approved:
        contract = next(c for c in contracts[approved["source"]]
                        if c["version"] == approved["to_version"])
        eq("approved effective", approved["effective_from"],
           contract["effective_from"])
        first = next((r for r in audit
                      if r["source"] == approved["source"]
                      and int(r["contract_version"])
                      == approved["to_version"]), None)
        eq("approved first drop decision",
           approved["first_v2_drop_decision"],
           first["decision"] if first else None)
        if not CLIENT:
            eq("approved v2 first drop accepted clean",
               approved["first_v2_drop_decision"], "ACCEPT")

    # ---- analysis SQL executed -------------------------------------------
    queries_text = (ROOT / "sql" / "analysis_queries.sql").read_text(
        encoding="utf-8")
    sql_only = "\n".join(
        line for line in queries_text.splitlines()
        if not line.strip().startswith("--"))
    statements = [s.strip() for s in sql_only.split(";")
                  if "SELECT" in s.upper()]
    eq("analysis queries count", len(statements), 10)
    results = []
    for i, stmt in enumerate(statements, start=1):
        try:
            results.append(con.execute(stmt).fetchall())
            check(f"analysis query {i} executes", True)
        except sqlite3.Error as e:
            results.append([])
            check(f"analysis query {i} executes", False, str(e))
    if len(results) == 10:
        eq("q1 verdict counts", sorted(results[0]),
           sorted((s, dec, sum(1 for r in audit
                                if r["source"] == s
                                and r["decision"] == dec))
                  for s in SOURCES
                  for dec in ("ACCEPT", "ACCEPT_WITH_WARNING",
                              "QUARANTINE")
                  if any(r["source"] == s and r["decision"] == dec
                         for r in audit)))
        eq("q2 quarantine queue rows", len(results[1]),
           len(quarantine))
        eq("q3 findings total", sum(r[2] for r in results[2]),
           len(incidents))
        eq("q4 daily orders value sum", sum(r[2] for r in results[3]),
           W["wh_orders_net_value_pkr"])
        eq("q5 daily payments sum", sum(r[2] for r in results[4]),
           W["wh_payments_total_pkr"])
        eq("q5 daily payments rows", sum(r[3] for r in results[4]),
           W["wh_payments_rows"])
        if latest_inv:
            eq("q6 latest valuation",
               dict((r[0], r[1]) for r in results[5])[latest_inv],
               W["latest_inventory_valuation_pkr"])
        eq("q7 contract rows", len(results[6]), len(S["contracts"]))
        eq("q8 promo sum", sum(r[3] for r in results[7]),
           W["orders_with_promo_code"])
        eq("q9 alert rows", len(results[8]), len(alerts))
        eq("q10 reconciliation", sorted(results[9]),
           sorted((s, S["by_source"][s]["rows_in_drops"],
                   S["by_source"][s]["rows_loaded"],
                   S["by_source"][s]["rows_held"]) for s in SOURCES))
    con.close()

    # ---- workbook: every sheet against exports/summary -------------------
    from openpyxl import load_workbook
    wb_path = OUT / "data_contracts_guard_workbook_SAMPLE.xlsx"
    recalc_path = OUT / ".recalc" / wb_path.name
    check("workbook exists", wb_path.exists())
    check("recalc copy exists (run src/recalc.py)",
          recalc_path.exists())
    if wb_path.exists():
        wb = load_workbook(wb_path)
        eq("workbook sheets", wb.sheetnames,
           ["ReadMe", "Dashboard", "Contract_Catalogue", "Drop_Audit",
            "Incident_Log", "Quarantine", "Warehouse_Totals",
            "Method"])
        label = "SAMPLE" if S["sample"] else "CLIENT"
        check("workbook subtitle label",
              label in str(wb["ReadMe"]["A2"].value))
        readme_text = " ".join(
            str(c.value) for row in wb["ReadMe"].iter_rows()
            for c in row if c.value)
        check("workbook ReadMe result numbers",
              f"{S['drops_total']} drops judged" in readme_text
              and f"{S['quarantine']} quarantined" in readme_text)
        dash = wb["Dashboard"]
        dash_formulas = [c.value for row in dash.iter_rows()
                         for c in row
                         if isinstance(c.value, str)
                         and c.value.startswith("=")]
        check("dashboard has live formulas", len(dash_formulas) >= 12,
              f"{len(dash_formulas)} formulas")
        check("classic functions only (no _xlfn)",
              all("_xlfn" not in f for f in dash_formulas))
        last = 4 + len(audit)
        eq("dashboard drops formula", dash["B5"].value,
           f"=COUNTA(Drop_Audit!A5:A{last})")
        eq("dashboard value-held formula", dash["B13"].value,
           f'=SUMIF(Drop_Audit!F5:F{last},"QUARANTINE",'
           f"Drop_Audit!I5:I{last})")
        eq("dashboard paisa cell", dash["B19"].value,
           d["paisa_overstatement_prevented_pkr"]
           if d["paisa_overstatement_prevented_pkr"] is not None
           else "n/a")
        eq("dashboard alerts cell", dash["B20"].value,
           S["alerts_total"])
        ws = wb["Drop_Audit"]
        for i, r in enumerate(audit):
            got = [ws.cell(row=5 + i, column=j).value
                   for j in range(1, 11)]
            eq(f"workbook Drop_Audit row {i}", got,
               [r["source"], r["drop_date"], r["file_name"],
                int(r["contract_version"]), int(r["rows_in_drop"]),
                r["decision"], int(r["breaking_findings"]),
                int(r["warning_findings"]),
                maybe_int(r["value_pkr_observed"]),
                int(r["loaded_rows"])])
        ws = wb["Contract_Catalogue"]
        for i, r in enumerate(catalogue):
            parts = []
            if r["min"] != "":
                parts.append(f"min {r['min']}")
            if r["max"] != "":
                parts.append(f"max {r['max']}")
            if r["median_min"] != "" or r["median_max"] != "":
                parts.append(f"median {r['median_min'] or '-inf'}"
                             f"-{r['median_max'] or '+inf'}")
            bounds = r["enum"] or " ".join(parts)
            got = [ws.cell(row=5 + i, column=j).value
                   for j in range(1, 13)]
            got[9] = float(got[9])
            got[10] = got[10] or ""
            eq(f"workbook catalogue row {i}", got,
               [r["source"], int(r["contract_version"]),
                r["effective_from"], r["effective_to"],
                r["owner_role"], r["column"], r["type"],
                r["required"], r["nullable"],
                float(r["max_null_rate"]), bounds, r["description"]])
        ws = wb["Incident_Log"]
        for i, r in enumerate(incidents):
            got = [ws.cell(row=5 + i, column=j).value
                   for j in range(1, 8)]
            eq(f"workbook incident row {i}", got,
               [r["source"], r["drop_date"],
                int(r["contract_version"]), r["check_name"],
                r["severity"], r["decision"], r["detail"]])
        ws = wb["Quarantine"]
        for i, r in enumerate(quarantine):
            got = [ws.cell(row=5 + i, column=j).value
                   for j in range(1, 10)]
            eq(f"workbook quarantine row {i}", got,
               [r["source"], r["drop_date"], r["file_name"],
                int(r["contract_version"]), int(r["rows_held"]),
                maybe_int(r["value_pkr_observed"]),
                r["breaking_checks"], r["owner_role"], r["status"]])
        total_row = 5 + len(quarantine)
        eq("workbook quarantine total label",
           ws.cell(row=total_row, column=4).value, "TOTAL")
        ws = wb["Warehouse_Totals"]
        wh_values = [ws.cell(row=r, column=2).value
                     for r in range(5, 13)]
        eq("workbook warehouse values", wh_values,
           [W["wh_orders_rows"], W["wh_orders_net_value_pkr"],
            W["orders_with_promo_code"], W["wh_payments_rows"],
            W["wh_payments_total_pkr"], W["wh_inventory_rows"],
            W["latest_inventory_snapshot"],
            W["latest_inventory_valuation_pkr"]])
        method_text = " ".join(
            str(c.value) for row in wb["Method"].iter_rows()
            for c in row if c.value)
        check("workbook method limits computed",
              f"{len(dates)} days" in method_text
              and label in method_text)
    if recalc_path.exists():
        rwb = load_workbook(recalc_path, data_only=True)
        dash = rwb["Dashboard"]
        expected_dash = {
            "B5": S["drops_total"], "B6": S["accept"],
            "B7": S["accept_with_warning"], "B8": S["quarantine"],
            "B10": S["rows_in_drops"], "B11": S["rows_loaded"],
            "B12": S["rows_held"],
            "B13": S["value_held_pkr_observed"],
            "B14": S["incidents_breaking"],
            "B15": S["incidents_non_breaking"],
            "B16": S["by_source"]["orders"]["quarantine"],
            "B17": S["by_source"]["payments"]["quarantine"],
            "B18": S["by_source"]["inventory"]["quarantine"],
            "B20": S["alerts_total"]}
        for cell, want in expected_dash.items():
            eq(f"recalc dashboard {cell}", dash[cell].value, want)
        eq("recalc loaded share", dash["B9"].value,
           S["accept_rate_pct"] / 100, tol=0.001)
        qws = rwb["Quarantine"]
        total_row = 5 + len(quarantine)
        eq("recalc quarantine rows total",
           qws.cell(row=total_row, column=5).value, S["rows_held"])
        eq("recalc quarantine value total",
           qws.cell(row=total_row, column=6).value,
           S["value_held_pkr_observed"])
        errors = [f"{ws.title}!{c.coordinate}={c.value}"
                  for ws in rwb.worksheets for row in ws.iter_rows()
                  for c in row
                  if isinstance(c.value, str)
                  and c.value.startswith("#")]
        eq("recalc has no error values", errors, [])

    # ---- charts, PDF, LICENSE, docs ---------------------------------------
    for name in ("drop_decisions_timeline.png",
                 "incidents_by_check.png", "rows_loaded_vs_held.png",
                 "value_held_by_incident.png"):
        p = OUT / name
        check(f"chart {name} exists and is a PNG",
              p.exists() and p.stat().st_size > 10_000
              and p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")
    pdf = OUT / "data_contracts_guard_report_SAMPLE.pdf"
    check("pdf exists and is non-trivial",
          pdf.exists() and pdf.stat().st_size > 50_000)
    if pdf.exists():
        pages = len(re.findall(rb"/Type\s*/Page[^s]",
                               pdf.read_bytes()))
        check("pdf has at least 5 pages", pages >= 5, f"{pages} pages")
        text = pdf_text(pdf)
        for token in (str(S["accept"]), str(S["quarantine"]),
                      f"{S['rows_loaded']:,}", f"{S['rows_held']:,}",
                      f"PKR {W['wh_orders_net_value_pkr']:,}",
                      "SAMPLE" if S["sample"] else "Client"):
            check(f"pdf states {token!r}", token in text)
        if not CLIENT:
            check("pdf states paisa overstatement",
                  f"PKR {d['paisa_overstatement_prevented_pkr']:,}"
                  in text)
    lic = (ROOT / "LICENSE").read_bytes()
    blob = hashlib.sha1(b"blob " + str(len(lic)).encode() + b"\0"
                        + lic).hexdigest()
    eq("LICENSE canonical blob", blob[:8], "c21c637a")
    check("LICENSE is the All Rights Reserved text",
          b"All Rights Reserved" in lic and b"Muhammad Hashir" in lic)
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for token in ("data/processed/*.db", "data/landing/*.csv",
                  "outputs/.recalc/"):
        check(f".gitignore covers {token}", token in gitignore)
    requirements = (ROOT / "requirements.txt").read_text(
        encoding="utf-8")
    check("requirements matplotlib pin installs on Python 3.12",
          "matplotlib==3.8.4" in requirements
          and "matplotlib==3.6.3" not in requirements)
    ai_re = re.compile(r"\bAI\b|ChatGPT|Claude|GPT-?\d|"
                       r"artificial intelligence", re.IGNORECASE)
    for path in sorted(ROOT.rglob("*")):
        if path.is_file() and path.suffix in (".md", ".py", ".sql",
                                              ".json", ".txt") \
                and "landing" not in path.parts \
                and ".recalc" not in path.parts \
                and path.name != "checks.py":
            check(f"no AI mention in {path.relative_to(ROOT)}",
                  not ai_re.search(path.read_text(
                      encoding="utf-8", errors="ignore")))
    if not CLIENT:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for token in ("SAMPLE", "fictional", "Hazara Distribution Co",
                      f"{S['drops_total']} drops judged: "
                      f"{S['accept']} accept",
                      f"{S['accept_with_warning']} accept-with-warning",
                      f"{S['quarantine']} quarantined",
                      f"{S['accept_rate_pct']}%",
                      f"{S['rows_loaded']:,} rows loaded",
                      f"{S['rows_held']:,} rows held",
                      f"{S['incidents_total']} findings: "
                      f"{S['incidents_breaking']} breaking",
                      f"PKR {d['paisa_valuation_as_landed_pkr']:,}",
                      f"PKR {d['paisa_overstatement_prevented_pkr']:,}",
                      f"PKR {S['by_source']['orders']['value_held_pkr_observed']:,}",
                      f"PKR {W['wh_orders_net_value_pkr']:,}",
                      f"PKR {W['wh_payments_total_pkr']:,}",
                      f"PKR {W['latest_inventory_valuation_pkr']:,}",
                      f"{W['orders_with_promo_code']} loaded orders",
                      f"{S['alerts_total']} alerts",
                      f"{S['catalogue_rows']} promised columns",
                      "simulated", "matplotlib==3.8.4"):
            check(f"README states {token!r}", token in readme)
        package = (ROOT / "PACKAGE-NOTE.md").read_text(
            encoding="utf-8")
        for token in ("$20", "$65", "$140",
                      f"{S['accept']} accept",
                      f"{S['quarantine']} quarantined",
                      f"{S['rows_held']:,} rows held",
                      f"PKR {d['paisa_overstatement_prevented_pkr']:,}",
                      "simulated"):
            check(f"PACKAGE-NOTE states {token!r}", token in package)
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

    print(f"\n{passed} checks passed, {failed} failed.")
    if failures:
        print("Failures:")
        for f in failures:
            print(f"  - {f}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
