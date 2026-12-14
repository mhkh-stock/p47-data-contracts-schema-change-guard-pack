#!/usr/bin/env python3
"""P47 schema-change guard: judge every drop against its contract.

For each daily CSV in the landing zone the guard checks, as code:
header (missing / renamed / extra / reordered / duplicated columns),
malformed rows (extra or missing fields), types (incl. int->text,
int->decimal widening and decimal columns), real calendar dates,
null rates (blank and NULL/None tokens), enum values, key uniqueness
inside the drop and against earlier accepted drops, row-count volume
bounds, value ranges, median bounds (catches silent unit/currency
changes where the schema looks identical), cross-column rules and
freshness of every business date. A daily drop that never lands is
itself a finding: the expected source x date grid is audited and a
missing drop is quarantined on paper with an owner alert, never
silently absent.

Every finding is classified BREAKING or NON_BREAKING:
- BREAKING     -> the drop is QUARANTINED: not loaded to the
                  warehouse, an alert is raised for the owner.
- NON_BREAKING -> the drop loads (by column name), with a warning
                  alert so the change is contracted or reverted.
- No findings  -> ACCEPT.

Values are stripped of surrounding whitespace before judging and
loading, so what is judged is exactly what is stored. A UTF-8 BOM
(Excel's habit) is accepted. Observed drop value is None (unknown,
stated as such) when a money column is absent or unparseable --
never an invented number.

Alerts are written to the alert log (simulated delivery in this
SAMPLE pack: no real email/Slack message is sent; wiring the log
to a real channel is a client-environment step, stated plainly).

Run: python3 src/guard.py   (prints one line per drop)
"""
import csv
import re
import statistics
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contracts import (RULE_RE, SOURCES, contract_for,  # noqa: E402
                       load_contracts, parse_iso_date)

ROOT = Path(__file__).resolve().parents[1]
LANDING = ROOT / "data" / "landing"
INT_RE = re.compile(r"^-?\d+$")
DEC_RE = re.compile(r"^-?\d+\.\d+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FILE_RE = re.compile(
    r"^(" + "|".join(SOURCES) + r")_(\d{4}-\d{2}-\d{2})\.csv$",
    re.IGNORECASE)
NULL_TOKENS = {"null", "none"}


def finding(check, severity, detail):
    return {"check": check, "severity": severity, "detail": detail}


def is_null(raw):
    return raw is None or str(raw).strip() == "" or \
        str(raw).strip().lower() in NULL_TOKENS


def parse_number(raw):
    """Best-effort numeric value for quantification, else None."""
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def drop_value(source, rows, header=None, contract=None):
    """Observed money value of a drop, for held-back quantification.

    orders: sum(qty*unit_price - discount); payments: sum(amount);
    inventory: sum(qty_on_hand*unit_cost) snapshot valuation.
    If a money column was renamed, the sole unexpected numeric
    column is read under its drifted name so the quarantined drop
    can still be sized (the rename finding already names it).
    Returns None when the drop cannot be sized honestly (money
    column absent with no unique numeric stand-in, or unparseable
    values): the incident is still quarantined and alerted, with
    the value stated unknown. This sizes the incident; it never
    loads it.
    """
    needed = list({"orders": ("qty", "unit_price_pkr",
                               "discount_pkr"),
                   "payments": ("amount_pkr",),
                   "inventory": ("qty_on_hand",
                                 "unit_cost_pkr")}[source])
    if not rows:
        return None
    missing = [col for col in needed if col not in rows[0]]
    if missing:
        if header is None or contract is None or len(missing) != 1:
            return None
        known = {c["name"] for c in contract["columns"]}
        candidates = [h for h in dict.fromkeys(header)
                      if h not in known and all(
                          parse_number(r.get(h)) is not None
                          for r in rows)]
        if len(candidates) != 1:
            return None
        needed[needed.index(missing[0])] = candidates[0]
    total = 0.0
    for r in rows:
        vals = [parse_number(r.get(col)) for col in needed]
        if any(v is None for v in vals):
            return None
        if source == "orders":
            total += vals[0] * vals[1] - vals[2]
        elif source == "payments":
            total += vals[0]
        else:
            total += vals[0] * vals[1]
    return round(total)


def evaluate_drop(source, drop_date, path, contract):
    """Judge one drop file against its contract. Returns a dict with
    decision, findings, row count, observed value and the raw rows
    (whitespace-stripped, so judged values are the stored values)."""
    findings = []
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.reader(fh)
            raw_rows = list(reader)
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise ValueError(f"{path.name}: cannot read drop ({e})") \
            from None
    header = [h.strip() for h in raw_rows[0]] if raw_rows else []
    rows = []
    malformed = 0
    for fields in raw_rows[1:]:
        if not fields or all(f.strip() == "" for f in fields):
            continue  # blank line, not a data row
        if len(fields) != len(header):
            malformed += 1
        row = {}
        for i, name in enumerate(header):
            # first occurrence wins; a duplicated header is itself
            # a breaking finding below, never a silent overwrite
            if name not in row:
                row[name] = fields[i].strip() if i < len(fields) \
                    else ""
        rows.append(row)
    if malformed:
        findings.append(finding(
            "malformed_row", "BREAKING",
            f"{malformed} row(s) do not have the header's "
            f"{len(header)} fields (extra or missing values); "
            "loading would silently drop or invent data"))
    dup_header = sorted({h for h in header if header.count(h) > 1})
    if dup_header:
        findings.append(finding(
            "duplicate_column", "BREAKING",
            f"column(s) {dup_header} appear more than once in the "
            "header; which copy is real cannot be guessed"))
    cols = {c["name"]: c for c in contract["columns"]}
    required = [c["name"] for c in contract["columns"] if c["required"]]
    known = [c["name"] for c in contract["columns"]]

    # ---- header: missing / extra / reordered -------------------------
    missing = [c for c in required if c not in header]
    extra = [h for h in dict.fromkeys(header) if h not in cols]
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
                f"column {e!r} is not in contract "
                f"v{contract['version']}; ignored by the by-name "
                "loader -- contract it or drop it"))
    present_known = [h for h in dict.fromkeys(header) if h in cols]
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
        nulls = sum(1 for v in values if is_null(v))
        null_rate = nulls / len(rows) if rows else 0.0
        if rows and null_rate > col["max_null_rate"]:
            findings.append(finding(
                "null_rate_spike", "BREAKING",
                f"{name} is blank on {nulls}/{len(rows)} rows "
                f"({null_rate:.0%}), contract cap "
                f"{col['max_null_rate']:.0%}"))
        present = [str(v).strip() for v in values if not is_null(v)]
        if col["type"] in ("int", "decimal") and present:
            bad_text = [v for v in present
                        if not INT_RE.match(v) and not DEC_RE.match(v)]
            widened = [v for v in present if DEC_RE.match(v)]
            if bad_text:
                findings.append(finding(
                    "type_change", "BREAKING",
                    f"{name} should be {col['type']} but "
                    f"{len(bad_text)} value(s) arrive as text, "
                    f"e.g. {bad_text[0]!r}"))
            elif col["type"] == "int" and widened:
                integral = all(float(v) == int(float(v))
                               for v in widened)
                findings.append(finding(
                    "type_widening",
                    "NON_BREAKING" if integral else "BREAKING",
                    f"{name} arrives as decimal (e.g. {widened[0]!r}); "
                    + ("values stay integral, int->decimal widening "
                       "is safe" if integral else
                       "non-integral values would lose precision")))
        if col["type"] == "date" and present:
            bad = [v for v in present if parse_iso_date(v) is None]
            if bad:
                findings.append(finding(
                    "date_format_change", "BREAKING",
                    f"{name} should be a real YYYY-MM-DD date but "
                    f"{len(bad)} value(s) arrive differently, "
                    f"e.g. {bad[0]!r}"))
        if "enum" in col and present:
            new_values = sorted(set(present) - set(col["enum"]))
            if new_values:
                n = sum(1 for v in present if v in new_values)
                findings.append(finding(
                    "enum_value_added", "BREAKING",
                    f"{name} has unapproved value(s) {new_values} on "
                    f"{n} row(s); contract v{contract['version']} "
                    f"allows {col['enum']}"))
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
            lo = col.get("median_min")
            hi = col.get("median_max")
            if (lo is not None and med < lo) or \
                    (hi is not None and med > hi):
                lo_s = f"{lo:,}" if lo is not None else "-inf"
                hi_s = f"{hi:,}" if hi is not None else "+inf"
                findings.append(finding(
                    "median_out_of_bounds", "BREAKING",
                    f"{name} median is {med:,.0f}, contract expects "
                    f"{lo_s}-{hi_s} -- silent unit/currency change?"))

    # ---- key uniqueness inside the drop --------------------------------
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
        m = RULE_RE.match(rule) if isinstance(rule, str) else None
        if not m:
            raise ValueError(
                f"{source} contract v{contract['version']}: "
                f"unsupported cross-column rule {rule!r} (only "
                "'col <= col [* col]' is supported)")
        needed = [m.group(1)] + [s.strip()
                                  for s in m.group(2).split("*")]
        if not all(n in header for n in needed):
            continue  # absent column already a breaking finding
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

    # ---- freshness: every business date inside the lag window ----------
    bcol = contract["freshness"]["business_date_column"]
    if bcol in header and rows:
        drop_day = parse_iso_date(drop_date)
        max_lag = contract["freshness"]["max_lag_days"]
        dated = [parse_iso_date(r.get(bcol, "")) for r in rows]
        dated = [d for d in dated if d is not None]
        stale = [d for d in dated
                 if (drop_day - d).days > max_lag or d > drop_day]
        if stale:
            findings.append(finding(
                "stale_drop", "BREAKING",
                f"{len(stale)} row(s) have {bcol} outside the "
                f"freshness window (newest {max(dated)}, oldest "
                f"{min(dated)}, drop {drop_date}, contract allows "
                f"{max_lag} day(s) lag and no future dates) -- "
                "stale or re-sent extract?"))

    return _result(source, drop_date, path.name, contract, rows,
                   header, findings)


def _result(source, drop_date, file_name, contract, rows, header,
            findings):
    breaking = [f for f in findings if f["severity"] == "BREAKING"]
    if breaking:
        decision = "QUARANTINE"
    elif findings:
        decision = "ACCEPT_WITH_WARNING"
    else:
        decision = "ACCEPT"
    return {
        "source": source, "drop_date": drop_date,
        "file": file_name, "contract_version": contract["version"],
        "owner_role": contract["owner_role"],
        "rows": len(rows), "columns": header,
        "decision": decision, "findings": findings,
        "value_pkr_observed": drop_value(source, rows, header,
                                         contract),
        "raw_rows": rows,
        "key_columns": list(contract["key_columns"]),
        "business_date_column":
            contract["freshness"]["business_date_column"],
    }


def _missing_result(source, drop_date, contract):
    return _result(
        source, drop_date, "(missing)", contract, [], [],
        [finding("missing_drop", "BREAKING",
                 f"no {source} drop landed for {drop_date}; the "
                 "contract promises one file per day, so the gap is "
                 "quarantined and alerted, never silently absent")])


def _cross_drop_keys(result):
    """Warehouse identity of each row, for cross-drop duplicates.

    Orders/payments keys are unique forever; an inventory snapshot
    row is identified by key + snapshot date (the same SKU in the
    same warehouse legitimately reappears in the next snapshot).
    """
    keys = result["key_columns"]
    out = []
    for r in result["raw_rows"]:
        key = tuple(r.get(k, "") for k in keys)
        if result["source"] == "inventory":
            key = key + (r.get(result["business_date_column"], ""),)
        out.append(key)
    return out


def run_guard(landing=LANDING):
    """Judge every drop in the landing zone, oldest first.

    The expected grid is every contracted source on every date from
    the first to the last landed drop; a missing daily drop becomes
    a quarantined missing_drop result. A later drop repeating keys
    from an earlier accepted drop is quarantined as
    duplicate_keys_across_drops (a re-sent file can never crash or
    double-count the warehouse). Unknown or misnamed files and an
    empty landing zone are clean ValueErrors.
    """
    landing = Path(landing)
    if not landing.is_dir():
        raise ValueError(f"landing zone {landing} does not exist")
    contracts = load_contracts()
    landed = {}
    unknown = []
    for path in sorted(landing.iterdir()):
        if path.is_dir() or path.name.startswith("."):
            continue
        m = FILE_RE.match(path.name)
        if not m or parse_iso_date(m.group(2)) is None:
            unknown.append(path.name)
            continue
        key = (m.group(1).lower(), m.group(2))
        if key in landed:
            raise ValueError(
                f"two landing files for {key[0]} {key[1]}: "
                f"{landed[key].name} and {path.name}")
        landed[key] = path
    if unknown:
        raise ValueError(
            "unexpected landing file(s) "
            f"{sorted(unknown)}; expected "
            "<source>_YYYY-MM-DD.csv for sources "
            f"{SOURCES}")
    if not landed:
        raise ValueError(
            f"no drops found in {landing}; expected daily "
            "<source>_YYYY-MM-DD.csv files")
    dates = sorted({d for _, d in landed})
    first, last = parse_iso_date(dates[0]), parse_iso_date(dates[-1])
    results = []
    day = first
    while day <= last:
        ds = day.isoformat()
        for source in SOURCES:
            contract = contract_for(source, ds, contracts)
            path = landed.get((source, ds))
            if path is None:
                results.append(_missing_result(source, ds, contract))
            else:
                results.append(evaluate_drop(source, ds, path,
                                             contract))
        day += timedelta(days=1)
    results.sort(key=lambda r: (r["drop_date"], r["source"]))
    # cross-drop duplicate keys: first accepted drop wins
    seen = {s: set() for s in SOURCES}
    for r in results:
        if r["decision"] == "QUARANTINE":
            continue
        keys = _cross_drop_keys(r)
        dupes = [k for k in keys if k in seen[r["source"]]]
        if dupes:
            r["findings"].append(finding(
                "duplicate_keys_across_drops", "BREAKING",
                f"{len(dupes)} key(s) on "
                f"{'+'.join(r['key_columns'])} were already loaded "
                "from an earlier accepted drop (re-sent file?); "
                "loading would double-count"))
            r["decision"] = "QUARANTINE"
        else:
            seen[r["source"]].update(keys)
    return results


def main():
    try:
        results = run_guard()
    except ValueError as e:
        print(f"FAIL: {e}")
        raise SystemExit(1)
    for r in results:
        kinds = ",".join(sorted({f["check"] for f in r["findings"]}))
        print(f"{r['drop_date']} {r['source']:<10} "
              f"v{r['contract_version']} {r['rows']:>3} rows  "
              f"{r['decision']:<20} {kinds}")
    q = sum(1 for r in results if r["decision"] == "QUARANTINE")
    w = sum(1 for r in results
            if r["decision"] == "ACCEPT_WITH_WARNING")
    print(f"{len(results)} drops judged: {len(results) - q - w} accept, "
          f"{w} accept-with-warning, {q} quarantine.")


if __name__ == "__main__":
    main()
