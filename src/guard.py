#!/usr/bin/env python3
"""P47 schema-change guard: judge every drop against its contract.

For each daily CSV in the landing zone the guard checks, as code:
header (missing / renamed / extra / reordered columns), types
(incl. int->text and int->decimal widening), null rates, enum
values, key uniqueness, row-count volume bounds, value ranges,
median bounds (catches silent unit/currency changes where the
schema looks identical), cross-column rules and freshness.

Every finding is classified BREAKING or NON_BREAKING:
- BREAKING     -> the drop is QUARANTINED: not loaded to the
                  warehouse, an alert is raised for the owner.
- NON_BREAKING -> the drop loads (by column name), with a warning
                  alert so the change is contracted or reverted.
- No findings  -> ACCEPT.

Alerts are written to the alert log (simulated delivery in this
SAMPLE pack: no real email/Slack message is sent; wiring the log
to a real channel is a client-environment step, stated plainly).

Run: python3 src/guard.py   (prints one line per drop)
"""
import csv
import re
import statistics
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contracts import SOURCES, contract_for, load_contracts  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LANDING = ROOT / "data" / "landing"
INT_RE = re.compile(r"^-?\d+$")
DEC_RE = re.compile(r"^-?\d+\.\d+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def finding(check, severity, detail):
    return {"check": check, "severity": severity, "detail": detail}


def parse_number(raw):
    """Best-effort numeric value for quantification, else None."""
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def drop_value(source, rows):
    """Observed money value of a drop, for held-back quantification.

    orders: sum(qty*unit_price - discount); payments: sum(amount);
    inventory: sum(qty_on_hand*unit_cost) snapshot valuation.
    Renamed price/cost columns are read under their drifted name so a
    quarantined drop can still be sized; comma-formatted text is
    parsed leniently. This sizes the incident; it never loads it.
    """
    total = 0.0
    seen = False
    for r in rows:
        if source == "orders":
            qty = parse_number(r.get("qty"))
            price = parse_number(r.get("unit_price_pkr",
                                       r.get("price_pkr")))
            disc = parse_number(r.get("discount_pkr")) or 0
            if qty is not None and price is not None:
                total += qty * price - disc
                seen = True
        elif source == "payments":
            amt = parse_number(r.get("amount_pkr"))
            if amt is not None:
                total += amt
                seen = True
        elif source == "inventory":
            qty = parse_number(r.get("qty_on_hand"))
            cost = parse_number(r.get("unit_cost_pkr"))
            if qty is not None and cost is not None:
                total += qty * cost
                seen = True
    return round(total) if seen else None


def evaluate_drop(source, drop_date, path, contract):
    """Judge one drop file against its contract. Returns a dict with
    decision, findings, row count, observed value and the raw rows."""
    findings = []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        rows = list(reader)
    cols = {c["name"]: c for c in contract["columns"]}
    required = [c["name"] for c in contract["columns"] if c["required"]]
    known = [c["name"] for c in contract["columns"]]

    # ---- header: missing / extra / reordered -------------------------
    missing = [c for c in required if c not in header]
    extra = [h for h in header if h not in cols]
    for m in missing:
        hint = (f"; unexpected column(s) {extra} present -- possible "
                "unapproved rename" if extra else "")
        findings.append(finding(
            "missing_required_column", "BREAKING",
            f"required column {m!r} is absent{hint}"))
    for e in extra:
        if not missing:
            findings.append(finding(
                "extra_column", "NON_BREAKING",
                f"column {e!r} is not in contract v{contract['version']}; "
                "ignored by the by-name loader -- contract it or drop it"))
    present_known = [h for h in header if h in cols]
    contract_order = [c for c in known if c in header]
    if present_known != contract_order:
        findings.append(finding(
            "column_order_changed", "NON_BREAKING",
            "column order differs from the contract; loader reads by "
            "name, so this cannot break reports"))

    # ---- volume --------------------------------------------------------
    vol = contract["volume"]
    if not vol["min_rows"] <= len(rows) <= vol["max_rows"]:
        findings.append(finding(
            "volume_out_of_bounds", "BREAKING",
            f"{len(rows)} rows landed, contract volume is "
            f"{vol['min_rows']}-{vol['max_rows']} rows/day "
            "(partial or duplicated file?)"))

    # ---- per-column: nulls, types, enums, ranges, medians -------------
    for name, col in cols.items():
        if name not in header:
            continue
        values = [r.get(name, "") for r in rows]
        nulls = sum(1 for v in values if v is None or str(v).strip() == "")
        null_rate = nulls / len(rows) if rows else 0.0
        if null_rate > col["max_null_rate"]:
            findings.append(finding(
                "null_rate_spike", "BREAKING",
                f"{name} is blank on {nulls}/{len(rows)} rows "
                f"({null_rate:.0%}), contract cap "
                f"{col['max_null_rate']:.0%}"))
        present = [str(v).strip() for v in values
                   if v is not None and str(v).strip() != ""]
        if col["type"] == "int" and present:
            bad_text = [v for v in present
                        if not INT_RE.match(v) and not DEC_RE.match(v)]
            widened = [v for v in present if DEC_RE.match(v)]
            if bad_text:
                findings.append(finding(
                    "type_change", "BREAKING",
                    f"{name} should be int but {len(bad_text)} value(s) "
                    f"arrive as text, e.g. {bad_text[0]!r}"))
            elif widened:
                integral = all(float(v) == int(float(v)) for v in widened)
                findings.append(finding(
                    "type_widening",
                    "NON_BREAKING" if integral else "BREAKING",
                    f"{name} arrives as decimal (e.g. {widened[0]!r}); "
                    + ("values stay integral, int->decimal widening is "
                       "safe" if integral else
                       "non-integral values would lose precision")))
        if col["type"] == "date" and present:
            bad = [v for v in present if not DATE_RE.match(v)]
            if bad:
                findings.append(finding(
                    "date_format_change", "BREAKING",
                    f"{name} should be YYYY-MM-DD but {len(bad)} value(s) "
                    f"arrive differently, e.g. {bad[0]!r}"))
        if "enum" in col and present:
            new_values = sorted(set(present) - set(col["enum"]))
            if new_values:
                n = sum(1 for v in present if v in new_values)
                findings.append(finding(
                    "enum_value_added", "BREAKING",
                    f"{name} has unapproved value(s) {new_values} on "
                    f"{n} row(s); contract v{contract['version']} allows "
                    f"{col['enum']}"))
        numeric = [parse_number(v) for v in present]
        numeric = [v for v in numeric if v is not None]
        if numeric and ("min" in col or "max" in col):
            lo, hi = col.get("min"), col.get("max")
            bad = [v for v in numeric
                   if (lo is not None and v < lo)
                   or (hi is not None and v > hi)]
            if bad:
                findings.append(finding(
                    "value_out_of_range", "BREAKING",
                    f"{name} has {len(bad)} value(s) outside contract "
                    f"range [{lo}, {hi}], e.g. {bad[0]:,.0f}"))
        if numeric and ("median_min" in col or "median_max" in col):
            med = statistics.median(numeric)
            if med < col.get("median_min", float("-inf")) or \
                    med > col.get("median_max", float("inf")):
                findings.append(finding(
                    "median_out_of_bounds", "BREAKING",
                    f"{name} median is {med:,.0f}, contract expects "
                    f"{col.get('median_min'):,}-{col.get('median_max'):,} "
                    "-- silent unit/currency change?"))

    # ---- key uniqueness --------------------------------------------------
    keys = contract["key_columns"]
    if all(k in header for k in keys) and rows:
        seen, dupes = set(), 0
        for r in rows:
            key = tuple(r.get(k, "") for k in keys)
            if key in seen:
                dupes += 1
            seen.add(key)
        if dupes:
            findings.append(finding(
                "duplicate_keys", "BREAKING",
                f"{dupes} duplicate key(s) on {'+'.join(keys)} inside "
                "one drop; loading would double-count"))

    # ---- cross-column rules ---------------------------------------------
    for rule in contract.get("cross_column_rules", []):
        lhs, rhs = [s.strip() for s in rule.split("<=")]
        factors = [s.strip() for s in rhs.split("*")]
        needed = [lhs] + factors
        if not all(n in header for n in needed):
            continue
        bad = 0
        for r in rows:
            vals = [parse_number(r.get(n)) for n in needed]
            if any(v is None for v in vals):
                continue
            rhs_val = 1.0
            for v in vals[1:]:
                rhs_val *= v
            if vals[0] > rhs_val:
                bad += 1
        if bad:
            findings.append(finding(
                "cross_column_rule", "BREAKING",
                f"{bad} row(s) break contract rule {rule!r}"))

    # ---- freshness ---------------------------------------------------------
    bcol = contract["freshness"]["business_date_column"]
    if bcol in header and rows:
        dates = [r[bcol] for r in rows if DATE_RE.match(r.get(bcol, ""))]
        if dates:
            newest = max(dates)
            lag = (date.fromisoformat(drop_date)
                   - date.fromisoformat(newest)).days
            if lag > contract["freshness"]["max_lag_days"] or lag < 0:
                findings.append(finding(
                    "stale_drop", "BREAKING",
                    f"newest {bcol} is {newest}, {lag} day(s) before the "
                    f"{drop_date} drop; contract allows "
                    f"{contract['freshness']['max_lag_days']} day(s) lag"))

    breaking = [f for f in findings if f["severity"] == "BREAKING"]
    if breaking:
        decision = "QUARANTINE"
    elif findings:
        decision = "ACCEPT_WITH_WARNING"
    else:
        decision = "ACCEPT"
    return {
        "source": source, "drop_date": drop_date,
        "file": path.name, "contract_version": contract["version"],
        "owner_role": contract["owner_role"],
        "rows": len(rows), "columns": header,
        "decision": decision, "findings": findings,
        "value_pkr_observed": drop_value(source, rows),
        "raw_rows": rows,
    }


def run_guard(landing=LANDING):
    """Judge every drop in the landing zone, oldest first."""
    contracts = load_contracts()
    results = []
    for path in sorted(Path(landing).glob("*.csv")):
        source, drop_date = path.stem.rsplit("_", 1)
        if source not in SOURCES:
            raise ValueError(f"unexpected landing file {path.name}")
        contract = contract_for(source, drop_date, contracts)
        results.append(evaluate_drop(source, drop_date, path, contract))
    results.sort(key=lambda r: (r["drop_date"], r["source"]))
    return results


def main():
    results = run_guard()
    for r in results:
        kinds = ",".join(sorted({f["check"] for f in r["findings"]}))
        print(f"{r['drop_date']} {r['source']:<10} v{r['contract_version']} "
              f"{r['rows']:>3} rows  {r['decision']:<20} {kinds}")
    q = sum(1 for r in results if r["decision"] == "QUARANTINE")
    w = sum(1 for r in results if r["decision"] == "ACCEPT_WITH_WARNING")
    print(f"{len(results)} drops judged: {len(results) - q - w} accept, "
          f"{w} accept-with-warning, {q} quarantine.")


if __name__ == "__main__":
    main()
