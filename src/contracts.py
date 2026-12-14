#!/usr/bin/env python3
"""P47 data contracts: load, validate and select the contract in force.

A contract is one JSON file per source per version in contracts/
(e.g. contracts/orders_v2.json). It states, in machine-readable form,
what the producer promised: columns, types, nullability and null-rate
caps, allowed enum values, the key, freshness, daily volume bounds,
value/median bounds, the owning team and the version history.

The guard (src/guard.py) never hard-codes a schema: it asks this
module for the contract in force on the drop date. An approved change
is a new contract version with a future effective_from date; an
unapproved change is drift and gets quarantined.

Run: python3 src/contracts.py   (prints the catalogue, validates all)
"""
import json
import re
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = ROOT / "contracts"
SOURCES = ["orders", "payments", "inventory"]
VALID_TYPES = {"string", "int", "decimal", "date"}
FILE_RE = re.compile(r"^([a-z_]+)_v(\d+)\.json$")
RULE_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*<=\s*"
    r"([A-Za-z_][A-Za-z0-9_]*(?:\s*\*\s*[A-Za-z_][A-Za-z0-9_]*)*)\s*$")


def parse_iso_date(value):
    """date for a real YYYY-MM-DD calendar date, else None."""
    if not isinstance(value, str) or \
            not re.match(r"^\d{4}-\d{2}-\d{2}$", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def load_contracts():
    """Return {source: [contract, ...] sorted by version}.

    A malformed contract file is a clean ValueError naming the file,
    never a traceback from deep inside the guard.
    """
    out = {s: [] for s in SOURCES}
    paths = sorted(CONTRACTS_DIR.glob("*.json"))
    if not paths:
        raise ValueError(f"no contract files found in {CONTRACTS_DIR}")
    for path in paths:
        m = FILE_RE.match(path.name)
        if not m:
            raise ValueError(
                f"{path.name}: contract files must be named "
                "<source>_v<version>.json")
        try:
            c = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError,
                json.JSONDecodeError) as e:
            raise ValueError(f"{path.name}: cannot read contract "
                             f"({e})") from None
        if not isinstance(c, dict):
            raise ValueError(f"{path.name}: contract must be a JSON "
                             "object")
        c["_file"] = f"contracts/{path.name}"
        source = c.get("source")
        if source not in out:
            raise ValueError(f"{path.name}: unknown source {source!r} "
                             f"(known: {SOURCES})")
        if source != m.group(1) or c.get("version") != int(m.group(2)):
            raise ValueError(
                f"{path.name}: file name says {m.group(1)} "
                f"v{m.group(2)} but the contract says {source} "
                f"v{c.get('version')!r}")
        out[source].append(c)
    for source in SOURCES:
        out[source].sort(key=lambda c: c["version"])
        if not out[source]:
            raise ValueError(f"no contract found for source {source!r}")
    return out


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate_contracts(contracts=None):
    """Structural validation. Returns a list of problems (empty = ok).

    Never raises on a malformed contract: every structural defect is
    reported as a named problem so the build can fail cleanly before
    touching the warehouse.
    """
    contracts = contracts or load_contracts()
    problems = []
    for source, versions in contracts.items():
        seen_versions = set()
        for c in versions:
            tag = f"{source} v{c.get('version')}"
            if c.get("version") in seen_versions:
                problems.append(f"{tag}: duplicate version")
            seen_versions.add(c.get("version"))
            if not isinstance(c.get("version"), int) or \
                    isinstance(c.get("version"), bool) or \
                    c["version"] < 1:
                problems.append(f"{tag}: version must be a positive int")
            for field in ("effective_from", "owner_role",
                          "consumer_role", "grain", "key_columns",
                          "freshness", "volume", "columns",
                          "change_log"):
                if field not in c:
                    problems.append(f"{tag}: missing field {field}")
            if parse_iso_date(c.get("effective_from")) is None:
                problems.append(f"{tag}: effective_from "
                                f"{c.get('effective_from')!r} is not a "
                                "real YYYY-MM-DD date")
            eff_to = c.get("effective_to")
            if eff_to is not None and parse_iso_date(eff_to) is None:
                problems.append(f"{tag}: effective_to {eff_to!r} is "
                                "not a real YYYY-MM-DD date or null")
            elif eff_to and parse_iso_date(c.get("effective_from")) \
                    and eff_to < c["effective_from"]:
                problems.append(f"{tag}: effective_to before "
                                "effective_from")
            columns = c.get("columns")
            if not isinstance(columns, list) or not columns:
                problems.append(f"{tag}: columns must be a non-empty "
                                "list")
                continue
            names = []
            for col in columns:
                if not isinstance(col, dict) or "name" not in col:
                    problems.append(f"{tag}: every column needs a name")
                    continue
                names.append(col["name"])
                ctag = f"{tag}.{col['name']}"
                for field in ("type", "required", "nullable",
                              "max_null_rate", "description"):
                    if field not in col:
                        problems.append(f"{ctag}: missing field {field}")
                if col.get("type") not in VALID_TYPES:
                    problems.append(f"{ctag}: bad type "
                                    f"{col.get('type')!r}")
                for field in ("required", "nullable"):
                    if field in col and \
                            not isinstance(col[field], bool):
                        problems.append(f"{ctag}: {field} must be "
                                        "true/false")
                rate = col.get("max_null_rate")
                if not _is_number(rate) or not 0.0 <= rate <= 1.0:
                    problems.append(f"{ctag}: max_null_rate outside "
                                    "0..1")
                elif col.get("nullable") is False and rate > 0:
                    problems.append(f"{ctag}: not nullable but "
                                    "max_null_rate > 0")
                if "enum" in col:
                    enum = col["enum"]
                    if not isinstance(enum, list) or not enum or \
                            not all(isinstance(v, str) and v
                                    for v in enum):
                        problems.append(f"{ctag}: enum must be a "
                                        "non-empty list of strings")
                    elif len(enum) != len(set(enum)):
                        problems.append(f"{ctag}: duplicate enum values")
                for lo, hi in (("min", "max"),
                               ("median_min", "median_max")):
                    for bound in (lo, hi):
                        if bound in col and not _is_number(col[bound]):
                            problems.append(f"{ctag}: {bound} must be "
                                            "a number")
                    if _is_number(col.get(lo)) and \
                            _is_number(col.get(hi)) and \
                            col[lo] > col[hi]:
                        problems.append(f"{ctag}: {lo} > {hi}")
            if len(names) != len(set(names)):
                problems.append(f"{tag}: duplicate column names")
            by_name = {col["name"]: col for col in columns
                       if isinstance(col, dict) and "name" in col}
            keys = c.get("key_columns")
            if not isinstance(keys, list) or not keys:
                problems.append(f"{tag}: key_columns must be a "
                                "non-empty list")
            else:
                for key in keys:
                    if key not in names:
                        problems.append(f"{tag}: key column {key} not "
                                        "in columns")
                    elif by_name[key].get("nullable") or \
                            not by_name[key].get("required"):
                        problems.append(f"{tag}: key column {key} must "
                                        "be required and not nullable")
            fresh = c.get("freshness")
            if not isinstance(fresh, dict):
                problems.append(f"{tag}: freshness must be an object")
            else:
                bcol = fresh.get("business_date_column")
                if bcol not in names:
                    problems.append(f"{tag}: freshness column not in "
                                    "columns")
                elif by_name[bcol].get("type") != "date":
                    problems.append(f"{tag}: freshness column {bcol} "
                                    "must be type date")
                lag = fresh.get("max_lag_days")
                if not isinstance(lag, int) or \
                        isinstance(lag, bool) or lag < 0:
                    problems.append(f"{tag}: freshness max_lag_days "
                                    "must be an int >= 0")
            vol = c.get("volume")
            if not isinstance(vol, dict):
                problems.append(f"{tag}: volume must be an object")
            else:
                lo, hi = vol.get("min_rows"), vol.get("max_rows")
                if not all(isinstance(v, int)
                           and not isinstance(v, bool)
                           for v in (lo, hi)) or lo < 0 or hi < lo:
                    problems.append(f"{tag}: volume must be ints with "
                                    "0 <= min_rows <= max_rows")
            rules = c.get("cross_column_rules", [])
            if not isinstance(rules, list):
                problems.append(f"{tag}: cross_column_rules must be a "
                                "list")
            else:
                for rule in rules:
                    m = RULE_RE.match(rule) \
                        if isinstance(rule, str) else None
                    if not m:
                        problems.append(
                            f"{tag}: unsupported cross-column rule "
                            f"{rule!r} (only 'col <= col [* col]' is "
                            "supported)")
                        continue
                    for name in [m.group(1)] + [
                            s.strip() for s in m.group(2).split("*")]:
                        if name not in names:
                            problems.append(
                                f"{tag}: cross-column rule {rule!r} "
                                f"names unknown column {name!r}")
                        elif by_name[name].get("type") not in (
                                "int", "decimal"):
                            problems.append(
                                f"{tag}: cross-column rule {rule!r} "
                                f"column {name} is not numeric")
            if not isinstance(c.get("change_log"), list):
                problems.append(f"{tag}: change_log must be a list")
        # versions must tile time without overlap or gap
        for prev, nxt in zip(versions, versions[1:]):
            if prev.get("effective_to") is None:
                problems.append(f"{source} v{prev.get('version')}: "
                                "open-ended but a later version exists")
                continue
            prev_to = parse_iso_date(prev["effective_to"])
            nxt_from = parse_iso_date(nxt.get("effective_from"))
            if prev_to is None or nxt_from is None:
                continue
            if nxt_from <= prev_to:
                problems.append(f"{source}: v{prev.get('version')} and "
                                f"v{nxt.get('version')} overlap in time")
            elif nxt_from != prev_to + timedelta(days=1):
                problems.append(
                    f"{source}: gap between v{prev.get('version')} "
                    f"(ends {prev['effective_to']}) and "
                    f"v{nxt.get('version')} (starts "
                    f"{nxt['effective_from']}); drops in the gap would "
                    "have no contract in force")
    return problems


def contract_for(source, drop_date, contracts=None):
    """The contract version in force on drop_date (ISO string)."""
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r} (known: {SOURCES})")
    if parse_iso_date(drop_date) is None:
        raise ValueError(f"drop date {drop_date!r} is not a real "
                         "YYYY-MM-DD date")
    contracts = contracts or load_contracts()
    for c in contracts[source]:
        if c["effective_from"] <= drop_date and (
                c["effective_to"] is None
                or drop_date <= c["effective_to"]):
            return c
    raise ValueError(f"no {source} contract in force on {drop_date}")


def catalogue_rows(contracts=None):
    """One row per contract column, for the catalogue CSV / workbook."""
    contracts = contracts or load_contracts()
    rows = []
    for source in SOURCES:
        for c in contracts[source]:
            for col in c["columns"]:
                rows.append({
                    "source": source,
                    "contract_version": c["version"],
                    "effective_from": c["effective_from"],
                    "effective_to": c["effective_to"] or "open",
                    "owner_role": c["owner_role"],
                    "column": col["name"],
                    "type": col["type"],
                    "required": "yes" if col["required"] else "no",
                    "nullable": "yes" if col["nullable"] else "no",
                    "max_null_rate": col["max_null_rate"],
                    "enum": "|".join(col.get("enum", [])),
                    "min": col.get("min", ""),
                    "max": col.get("max", ""),
                    "median_min": col.get("median_min", ""),
                    "median_max": col.get("median_max", ""),
                    "is_key": "yes" if col["name"] in c["key_columns"]
                              else "",
                    "description": col["description"],
                    "contract_file": c["_file"],
                })
    return rows


def main():
    try:
        contracts = load_contracts()
    except ValueError as e:
        print(f"FAIL: {e}")
        raise SystemExit(1)
    problems = validate_contracts(contracts)
    if problems:
        for p in problems:
            print(f"CONTRACT PROBLEM: {p}")
        raise SystemExit(1)
    for source in SOURCES:
        for c in contracts[source]:
            print(f"{source} v{c['version']}: {len(c['columns'])} "
                  f"columns, key {','.join(c['key_columns'])}, "
                  f"{c['effective_from']} -> "
                  f"{c['effective_to'] or 'open'}, "
                  f"owner {c['owner_role']}")
    print(f"{len(catalogue_rows(contracts))} catalogue rows; "
          "all contracts valid.")


if __name__ == "__main__":
    main()
