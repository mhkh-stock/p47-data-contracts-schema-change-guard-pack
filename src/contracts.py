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
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = ROOT / "contracts"
SOURCES = ["orders", "payments", "inventory"]
VALID_TYPES = {"string", "int", "decimal", "date"}


def load_contracts():
    """Return {source: [contract, ...] sorted by version}."""
    out = {s: [] for s in SOURCES}
    for path in sorted(CONTRACTS_DIR.glob("*_v*.json")):
        c = json.loads(path.read_text(encoding="utf-8"))
        c["_file"] = f"contracts/{path.name}"
        if c["source"] not in out:
            raise ValueError(f"{path.name}: unknown source {c['source']!r}")
        out[c["source"]].append(c)
    for source in SOURCES:
        out[source].sort(key=lambda c: c["version"])
        if not out[source]:
            raise ValueError(f"no contract found for source {source!r}")
    return out


def validate_contracts(contracts=None):
    """Structural validation. Returns a list of problems (empty = ok)."""
    contracts = contracts or load_contracts()
    problems = []
    for source, versions in contracts.items():
        seen_versions = set()
        for c in versions:
            tag = f"{source} v{c['version']}"
            if c["version"] in seen_versions:
                problems.append(f"{tag}: duplicate version")
            seen_versions.add(c["version"])
            for field in ("effective_from", "owner_role", "consumer_role",
                          "grain", "key_columns", "freshness", "volume",
                          "columns", "change_log"):
                if field not in c:
                    problems.append(f"{tag}: missing field {field}")
            names = [col["name"] for col in c["columns"]]
            if len(names) != len(set(names)):
                problems.append(f"{tag}: duplicate column names")
            for key in c["key_columns"]:
                if key not in names:
                    problems.append(f"{tag}: key column {key} not in columns")
            if c["freshness"]["business_date_column"] not in names:
                problems.append(f"{tag}: freshness column not in columns")
            if c["volume"]["min_rows"] > c["volume"]["max_rows"]:
                problems.append(f"{tag}: volume min > max")
            for col in c["columns"]:
                if col["type"] not in VALID_TYPES:
                    problems.append(f"{tag}.{col['name']}: bad type "
                                    f"{col['type']!r}")
                if not 0.0 <= col["max_null_rate"] <= 1.0:
                    problems.append(f"{tag}.{col['name']}: max_null_rate "
                                    "outside 0..1")
                if "enum" in col and not col["enum"]:
                    problems.append(f"{tag}.{col['name']}: empty enum")
            if c["effective_to"] and c["effective_to"] < c["effective_from"]:
                problems.append(f"{tag}: effective_to before effective_from")
        # versions must tile time without overlap
        for prev, nxt in zip(versions, versions[1:]):
            if prev["effective_to"] is None:
                problems.append(f"{source} v{prev['version']}: open-ended "
                                "but a later version exists")
            elif nxt["effective_from"] <= prev["effective_to"]:
                problems.append(f"{source}: v{prev['version']} and "
                                f"v{nxt['version']} overlap in time")
    return problems


def contract_for(source, drop_date, contracts=None):
    """The contract version in force on drop_date (ISO string)."""
    contracts = contracts or load_contracts()
    for c in contracts[source]:
        if c["effective_from"] <= drop_date and (
                c["effective_to"] is None or drop_date <= c["effective_to"]):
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
                    "is_key": "yes" if col["name"] in c["key_columns"] else "",
                    "description": col["description"],
                    "contract_file": c["_file"],
                })
    return rows


def main():
    contracts = load_contracts()
    problems = validate_contracts(contracts)
    if problems:
        for p in problems:
            print(f"CONTRACT PROBLEM: {p}")
        raise SystemExit(1)
    for source in SOURCES:
        for c in contracts[source]:
            print(f"{source} v{c['version']}: {len(c['columns'])} columns, "
                  f"key {','.join(c['key_columns'])}, "
                  f"{c['effective_from']} -> {c['effective_to'] or 'open'}, "
                  f"owner {c['owner_role']}")
    print(f"{len(catalogue_rows(contracts))} catalogue rows; "
          "all contracts valid.")


if __name__ == "__main__":
    main()
