#!/usr/bin/env python3
"""Build the P47 Excel workbook with live formulas.

Labels, period, business and every note are computed from the
summary JSON, so a --client rebuild never claims SAMPLE facts.

Sheets: ReadMe | Dashboard | Contract_Catalogue | Drop_Audit |
Incident_Log | Quarantine | Warehouse_Totals | Method.
Drop-level rows are pasted from the guard audit; every headline on
the Dashboard is a live COUNTIF/SUMIF formula over Drop_Audit, so
the client can flip a decision and watch the numbers move.
Classic functions only (no post-2007 functions, so no _xlfn issue).
src/recalc.py + src/checks.py prove the formulas calculate.

Run: python3 src/build_workbook.py
Output: outputs/data_contracts_guard_workbook_SAMPLE.xlsx
"""
import csv
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
S = json.loads((OUT / "contract_guard_summary.json").read_text(
    encoding="utf-8"))
LABEL = "SAMPLE" if S.get("sample") else "CLIENT"
DAYS = len(S["daily"])


def maybe_int(raw):
    return None if raw in ("", None) else int(raw)
NAVY, GREY = "1A5276", "F2F3F4"
TITLE = Font(bold=True, size=14, color=NAVY)
HEAD = Font(bold=True, color="FFFFFF")
HFILL = PatternFill("solid", fgColor=NAVY)
BOLD = Font(bold=True)
NUM = '#,##0'
PCT = '0.0%'


def load_csv(name):
    with open(OUT / name, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def sheet(wb, name, title, widths, first=False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = name
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws["A1"] = title
    ws["A1"].font = TITLE
    ws["A2"] = ((f"SAMPLE data -- {S['business']} (fictional), "
                 f"{S['period'][0]} to {S['period'][1]}. "
                 "Not real client work.") if S.get("sample") else
                (f"CLIENT drops -- {S['period'][0]} to "
                 f"{S['period'][1]}."))
    ws["A2"].font = Font(italic=True, size=9, color="666666")
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    return ws


def header(ws, row, values):
    for i, v in enumerate(values, start=1):
        c = ws.cell(row=row, column=i, value=v)
        c.font = HEAD
        c.fill = HFILL
        c.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[row].height = 30


def main():
    audit = load_csv("drop_audit_SAMPLE.csv")
    incidents = load_csv("drift_incident_log_SAMPLE.csv")
    quarantine = load_csv("quarantine_SAMPLE.csv")
    catalogue = load_csv("contract_catalogue_SAMPLE.csv")
    wb = Workbook()

    # ---- ReadMe -------------------------------------------------------
    ws = sheet(wb, "ReadMe", "P47 -- Data Contracts & Schema-Change "
               "Guard Pack", [28, 110], first=True)
    lines = [
        ("Question", "Tell me before a changed file breaks my reports."),
        ("Answer", "A written contract per source file, a guard that "
                   "judges every daily drop against it before loading, "
                   "quarantine for breaking changes, and an alert to "
                   "the owning team the same morning."),
        (f"{LABEL} result", f"{S['drops_total']} drops judged: "
                          f"{S['accept']} accept, "
                          f"{S['accept_with_warning']} accept with warning, "
                          f"{S['quarantine']} quarantined and NOT loaded."),
        ("Held back", f"{S['rows_held']:,} rows never reached the "
                      "warehouse. Held value is sized per drop on the "
                      "Quarantine sheet -- order/payment flows and "
                      "inventory snapshot valuations are not summed "
                      "into one money number."),
        ("Approved change",
         (f"{S['approved_change']['source']} contract "
          f"v{S['approved_change']['to_version']} effective "
          f"{S['approved_change']['effective_from']}: "
          f"{S['approved_change']['change']}")
         if S.get("approved_change") else
         "No approved contract change in this period."),
        ("How to use", "Dashboard for headlines (live formulas), "
                       "Contract_Catalogue for the promises, Drop_Audit "
                       "for every drop's verdict, Incident_Log / "
                       "Quarantine for what broke and what was held."),
        ("Honesty",
         ("SAMPLE data for a fictional business, seed 47, drifts "
          "planted on known dates. Alerts are a simulated log -- "
          "no real email/Slack was sent.") if S.get("sample") else
         ("Client drops judged against the contracts in contracts/. "
          "Alerts are a simulated log -- no real email/Slack was "
          "sent; wiring a real channel is a client-environment "
          "step.")),
    ]
    r = 4
    for k, v in lines:
        ws.cell(row=r, column=1, value=k).font = BOLD
        c = ws.cell(row=r, column=2, value=v)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[r].height = 30
        r += 1

    # ---- Drop_Audit (dashboard formulas point here) -------------------
    ws = sheet(wb, "Drop_Audit", f"Every drop judged ({LABEL})",
               [12, 12, 30, 10, 11, 20, 11, 11, 18, 11])
    header(ws, 4, ["Source", "Drop date", "File", "Contract v",
                   "Rows in drop", "Decision", "Breaking findings",
                   "Warning findings", "Value observed (PKR)",
                   "Rows loaded"])
    for i, row in enumerate(audit):
        r = 5 + i
        vals = [row["source"], row["drop_date"], row["file_name"],
                int(row["contract_version"]), int(row["rows_in_drop"]),
                row["decision"], int(row["breaking_findings"]),
                int(row["warning_findings"]),
                maybe_int(row["value_pkr_observed"]), int(row["loaded_rows"])]
        for j, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=j, value=v)
            if j in (5, 7, 8, 9, 10):
                c.number_format = NUM
        if row["decision"] == "QUARANTINE":
            ws.cell(row=r, column=6).fill = PatternFill(
                "solid", fgColor="F5CBA7")
    last = 4 + len(audit)
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:J{last}"

    # ---- Dashboard (live formulas over Drop_Audit) ----------------------
    ws = sheet(wb, "Dashboard", f"Guard headlines ({LABEL}, live formulas)",
               [44, 20, 62])
    header(ws, 4, ["Measure", "Value", "How it is computed / note"])
    da = "Drop_Audit"
    rows = [
        ("Drops judged", f"=COUNTA({da}!A5:A{last})", '0',
         f"{len(S['sources'])} sources x {DAYS} days"),
        ("Accept", f'=COUNTIF({da}!F5:F{last},"ACCEPT")', '0',
         "Loaded, no findings"),
        ("Accept with warning (non-breaking)",
         f'=COUNTIF({da}!F5:F{last},"ACCEPT_WITH_WARNING")', '0',
         "Loaded by column name; owner alerted to contract or revert"),
        ("Quarantine (breaking, NOT loaded)",
         f'=COUNTIF({da}!F5:F{last},"QUARANTINE")', '0',
         "Held out of the warehouse; owner alerted same morning"),
        ("Loaded share of drops", "=IF(B5=0,0,(B6+B7)/B5)", PCT,
         "(accept + warning) / drops judged"),
        ("Rows in all drops", f"=SUM({da}!E5:E{last})", NUM, ""),
        ("Rows loaded to warehouse", f"=SUM({da}!J5:J{last})", NUM,
         "Accepted drops only"),
        ("Rows held in quarantine", "=B10-B11", NUM,
         "Rows that never reached a report"),
        ("Value held (PKR, observed)",
         f'=SUMIF({da}!F5:F{last},"QUARANTINE",{da}!I5:I{last})', NUM,
         "Arithmetic sum of per-drop observed values ONLY: it mixes "
         "order/payment flows with inventory snapshot valuations and "
         "includes the paisa-inflated drop -- size incidents per "
         "source on Quarantine, never quote this as money lost"),
        ("Breaking findings", f"=SUM({da}!G5:G{last})", '0',
         "One drop can carry several findings"),
        ("Warning findings", f"=SUM({da}!H5:H{last})", '0', ""),
        ("Orders quarantined",
         f'=COUNTIFS({da}!A5:A{last},"orders",{da}!F5:F{last},'
         f'"QUARANTINE")', '0', ""),
        ("Payments quarantined",
         f'=COUNTIFS({da}!A5:A{last},"payments",{da}!F5:F{last},'
         f'"QUARANTINE")', '0', ""),
        ("Inventory quarantined",
         f'=COUNTIFS({da}!A5:A{last},"inventory",{da}!F5:F{last},'
         f'"QUARANTINE")', '0', ""),
        ("Paisa overstatement prevented (PKR)",
         S["damage_prevented"]["paisa_overstatement_prevented_pkr"]
         if S["damage_prevented"]
         ["paisa_overstatement_prevented_pkr"] is not None
         else "n/a", NUM,
         (f"Inventory {S['damage_prevented']['paisa_inventory_drop']} "
          "valuation as-landed minus true PKR")
         if S["damage_prevented"]["paisa_inventory_drop"] else
         "No paisa-type incident sized in this run; held drops are "
         "sized per drop on Quarantine"),
        ("Alerts raised (simulated log)", S["alerts_total"], '0',
         "Simulated log only; no real email/Slack sent"),
    ]
    r = 5
    for name, value, fmt, note in rows:
        ws.cell(row=r, column=1, value=name)
        c = ws.cell(row=r, column=2, value=value)
        c.number_format = fmt
        if name.startswith(("Quarantine", "Rows held", "Value held")):
            ws.cell(row=r, column=1).font = BOLD
            c.font = BOLD
        ws.cell(row=r, column=3, value=note).alignment = Alignment(
            wrap_text=True, vertical="top")
        r += 1

    # ---- Contract_Catalogue ---------------------------------------------
    ws = sheet(wb, "Contract_Catalogue",
               "Contract catalogue (one row per promised column)",
               [12, 10, 13, 13, 30, 20, 10, 10, 10, 11, 26, 44])
    header(ws, 4, ["Source", "Version", "Effective from", "Effective to",
                   "Owner role", "Column", "Type", "Required", "Nullable",
                   "Max null rate", "Enum / bounds", "Description"])
    r = 5
    for row in catalogue:
        bound_parts = []
        if row["min"] != "":
            bound_parts.append(f"min {row['min']}")
        if row["max"] != "":
            bound_parts.append(f"max {row['max']}")
        if row["median_min"] != "" or row["median_max"] != "":
            bound_parts.append(
                f"median {row['median_min'] or '-inf'}"
                f"-{row['median_max'] or '+inf'}")
        bounds = row["enum"] or " ".join(bound_parts)
        vals = [row["source"], int(row["contract_version"]),
                row["effective_from"], row["effective_to"],
                row["owner_role"], row["column"], row["type"],
                row["required"], row["nullable"],
                float(row["max_null_rate"]), bounds, row["description"]]
        for j, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=j, value=v)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if j == 10:
                c.number_format = PCT
        ws.row_dimensions[r].height = 28
        r += 1
    ws.freeze_panes = "A5"

    # ---- Incident_Log ------------------------------------------------------
    ws = sheet(wb, "Incident_Log", f"Drift findings ({LABEL})",
               [12, 12, 10, 26, 14, 20, 95])
    header(ws, 4, ["Source", "Drop date", "Contract v", "Check",
                   "Severity", "Decision", "Detail"])
    r = 5
    for row in incidents:
        vals = [row["source"], row["drop_date"],
                int(row["contract_version"]), row["check_name"],
                row["severity"], row["decision"], row["detail"]]
        for j, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=j, value=v)
            c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[r].height = 30
        r += 1
    ws.freeze_panes = "A5"

    # ---- Quarantine ---------------------------------------------------------
    ws = sheet(wb, "Quarantine", f"Held drops -- never loaded ({LABEL})",
               [12, 12, 32, 10, 11, 18, 34, 32, 16])
    header(ws, 4, ["Source", "Drop date", "File", "Contract v",
                   "Rows held", "Value observed (PKR)",
                   "Breaking checks", "Owner role", "Status"])
    r = 5
    for row in quarantine:
        vals = [row["source"], row["drop_date"], row["file_name"],
                int(row["contract_version"]), int(row["rows_held"]),
                maybe_int(row["value_pkr_observed"]), row["breaking_checks"],
                row["owner_role"], row["status"]]
        for j, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=j, value=v)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if j in (5, 6):
                c.number_format = NUM
        r += 1
    qlast = r - 1
    ws.cell(row=r, column=4, value="TOTAL").font = BOLD
    for col in (5, 6):
        letter = get_column_letter(col)
        c = ws.cell(row=r, column=col,
                    value=(f"=SUM({letter}5:{letter}{qlast})"
                           if quarantine else 0))
        c.number_format = NUM
        c.font = BOLD
    ws.freeze_panes = "A5"

    # ---- Warehouse_Totals -----------------------------------------------------
    w = S["warehouse"]
    ws = sheet(wb, "Warehouse_Totals",
               f"What reports read: accepted drops only ({LABEL})",
               [46, 20, 62])
    header(ws, 4, ["Warehouse measure", "Value", "Note"])
    rows = [
        ("Orders rows loaded", w["wh_orders_rows"], NUM,
         f"from {w['wh_orders_drop_days']} accepted drop days"),
        ("Orders net value loaded (PKR)", w["wh_orders_net_value_pkr"],
         NUM, "SUM(qty*unit_price - discount), accepted drops only"),
        ("Orders with promo_code (contract v2)",
         w["orders_with_promo_code"], NUM,
         (f"Approved contract column, from "f"{S['approved_change']['effective_from']}") if S.get("approved_change") else "Promo codes loaded"),
        ("Payments rows loaded", w["wh_payments_rows"], NUM,
         f"from {w['wh_payments_drop_days']} accepted drop days"),
        ("Payments total loaded (PKR)", w["wh_payments_total_pkr"], NUM,
         "Quarantined payment drops held out, never converted or ""hand-edited in"),
        ("Inventory snapshot rows loaded", w["wh_inventory_rows"], NUM,
         f"{w['wh_inventory_snapshot_days']} accepted snapshot days"),
        ("Latest accepted inventory snapshot",
         w["latest_inventory_snapshot"], '@', ""),
        ("Latest inventory valuation (PKR)",
         w["latest_inventory_valuation_pkr"], NUM,
         "Latest accepted snapshot only -- daily snapshots are never "
         "summed together"),
    ]
    r = 5
    for name, value, fmt, note in rows:
        ws.cell(row=r, column=1, value=name)
        c = ws.cell(row=r, column=2, value=value)
        c.number_format = fmt
        ws.cell(row=r, column=3, value=note).alignment = Alignment(
            wrap_text=True, vertical="top")
        r += 1

    # ---- Method ----------------------------------------------------------------
    ws = sheet(wb, "Method", "Method and honest limits", [30, 105])
    lines = [
        ("Rule", "No file loads on trust. Every drop is judged against "
                 "the contract version in force on its date, before "
                 "loading. Breaking = quarantine + alert; non-breaking "
                 "= load by name + warning."),
        ("Breaking", "Missing/renamed required column, type change to "
                     "text, date-format change, new enum value, "
                     "duplicate keys, null-rate spike, volume collapse, "
                     "out-of-range values, median (unit/currency) "
                     "breach, stale drop."),
        ("Non-breaking", "Column reordering (loader reads by name), "
                         "extra nullable column (ignored, must be "
                         "contracted or dropped), integral int->decimal "
                         "widening."),
        ("Approved change", "Agree it first, bump the contract version "
                            "with a future effective date, then ship."
                            + (f" Worked example: "
                               f"{S['approved_change']['source']} "
                               f"v{S['approved_change']['to_version']} "
                               f"from "
                               f"{S['approved_change']['effective_from']}."
                               if S.get("approved_change") else "")),
        ("Alerts", "Simulated log only in this pack -- no real "
                   "email/Slack was sent. Wiring to a real channel is "
                   "a client-environment step."),
        ("Limits", f"{LABEL} data, {DAYS} days, CSV drops, PKR. "
                   "The guard proves a drop matches its "
                   "contract; it cannot prove the contract itself is "
                   "the right promise, and it does not fix the "
                   "producer -- it stops the damage and names the owner."),
    ]
    r = 4
    for k, v in lines:
        ws.cell(row=r, column=1, value=k).font = BOLD
        c = ws.cell(row=r, column=2, value=v)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[r].height = 42
        r += 1

    order = ["ReadMe", "Dashboard", "Contract_Catalogue", "Drop_Audit",
             "Incident_Log", "Quarantine", "Warehouse_Totals", "Method"]
    wb._sheets = [wb[n] for n in order]
    path = OUT / "data_contracts_guard_workbook_SAMPLE.xlsx"
    wb.save(path)
    print(f"wrote {path.name}: {wb.sheetnames}")


if __name__ == "__main__":
    main()
