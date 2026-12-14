#!/usr/bin/env python3
"""Build the P47 PDF report with reportlab.

Every number, date, label and narrative claim is computed from
the summary JSON; SAMPLE-only story (planted drifts, paisa/USD
sizing, seed) appears only in sample mode.

Run: python3 src/build_report.py   (after analysis + charts)
Output: outputs/data_contracts_guard_report_SAMPLE.pdf
"""
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Image, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table,
                                TableStyle)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
S = json.loads((OUT / "contract_guard_summary.json").read_text(
    encoding="utf-8"))
LABEL = "SAMPLE" if S.get("sample") else "CLIENT"
DAYS = len(S["daily"])
NAVY = colors.HexColor("#1A5276")
styles = getSampleStyleSheet()
H1 = ParagraphStyle("H1x", parent=styles["Heading1"], textColor=NAVY,
                    fontSize=17)
H2 = ParagraphStyle("H2x", parent=styles["Heading2"], textColor=NAVY,
                    fontSize=13)
BODY = ParagraphStyle("Bodyx", parent=styles["BodyText"], fontSize=10,
                      leading=14.5)
SMALL = ParagraphStyle("Smallx", parent=BODY, fontSize=8.5, leading=11.5)


def pkr(v):
    return f"PKR {v:,}" if v is not None else "unknown"


def table(data, widths, header=True, fontsize=8.5):
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    style = [("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
             ("FONTSIZE", (0, 0), (-1, -1), fontsize),
             ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#BDC3C7")),
             ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("TOPPADDING", (0, 0), (-1, -1), 3),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), NAVY),
                  ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                  ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
    t.setStyle(TableStyle(style))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica-Oblique", 8)
    canvas.setFillColor(colors.HexColor("#666666"))
    canvas.drawString(15 * mm, 12 * mm,
                      "SAMPLE -- Hazara Distribution Co is fictional; "
                      "all data is synthetic demo data."
                      if S.get("sample") else
                      "Client drops judged against the contracts in "
                      "contracts/.")
    canvas.drawRightString(195 * mm, 12 * mm, f"Page {doc.page}")
    canvas.restoreState()


def main():
    doc = SimpleDocTemplate(
        str(OUT / "data_contracts_guard_report_SAMPLE.pdf"), pagesize=A4,
        leftMargin=15 * mm, rightMargin=15 * mm, topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"P47 Data Contracts & Schema-Change Guard ({LABEL})",
        author="Hashir (SAMPLE delivery)" if S.get("sample")
        else "Hashir")
    e = []
    e.append(Paragraph("Tell me before a changed file breaks my reports",
                       H1))
    if S.get("sample"):
        intro = (
            "P47 -- Data Contracts &amp; Schema-Change Guard Pack "
            "(SAMPLE delivery). Hazara Distribution Co, Abbottabad "
            "is a <b>fictional</b> wholesale distributor; its three "
            "source systems (ERP orders, bank/gateway payments, WMS "
            "inventory) drop one CSV a day, "
            f"{S['period'][0]} to {S['period'][1]}. The data is "
            "synthetic (seed 47) with schema drifts planted on known "
            "dates. This is never claimed as real client work; it "
            "proves the method.")
    else:
        intro = (
            "P47 -- Data Contracts &amp; Schema-Change Guard Pack. "
            f"{len(S['sources'])} source systems "
            f"({', '.join(S['sources'])}) drop one CSV a day, "
            f"{S['period'][0]} to {S['period'][1]}, judged against "
            "the contract version in force on each drop date before "
            "anything loads.")
    e.append(Paragraph(intro, BODY))
    e.append(Spacer(1, 4 * mm))
    e.append(table([
        ["Verdict", "Drops", "What happened"],
        ["Accept", str(S["accept"]),
         "Matched the contract; loaded to the warehouse."],
        ["Accept with warning", str(S["accept_with_warning"]),
         "Non-breaking change (reordered columns, extra nullable "
         "column, integral type widening); loaded by name, owner "
         "alerted."],
        ["Quarantine", str(S["quarantine"]),
         "Breaking change; NOT loaded, owner alerted the same "
         "morning, reports show a flagged gap instead of a wrong "
         "number."],
        ["Total judged", str(S["drops_total"]),
         f"{S['rows_loaded']:,} rows loaded, {S['rows_held']:,} rows "
         "held. Held value is sized per drop in the quarantine table "
         "(order/payment flows and inventory snapshot valuations are "
         "never summed into one money number)."],
    ], [38 * mm, 22 * mm, 112 * mm]))
    e.append(Spacer(1, 3 * mm))
    d = S["damage_prevented"]
    if d["paisa_overstatement_prevented_pkr"] is not None and \
            d["usd_payments_drop"]:
        e.append(Paragraph(
        "The two silent killers were caught without any schema change "
        "to see: on <b>" + d["paisa_inventory_drop"] + "</b> inventory "
        "unit costs arrived in paisa (x100) -- a naive loader would "
        f"have published a stock valuation of "
        f"{pkr(d['paisa_valuation_as_landed_pkr'])} instead of "
        f"{pkr(d['paisa_valuation_true_pkr'])}, an overstatement of "
        f"<b>{pkr(d['paisa_overstatement_prevented_pkr'])}</b> prevented. "
        "On <b>" + d["usd_payments_drop"] + "</b> payments flipped from "
        "PKR to USD; the drop was held at its observed numeric total "
        f"({d['usd_payments_observed_numeric_total']:,}) and never "
        "converted at an invented rate. The median bounds and currency "
        "enum in the contracts are what make these visible.", BODY))
    elif S["quarantine"]:
        e.append(Paragraph(
            f"{S['quarantine']} drop(s) were quarantined before "
            f"loading and {S['rows_held']:,} row(s) held; each held "
            "drop is sized per drop in the quarantine table, with "
            "no counterfactual damage figure invented.", BODY))
    else:
        e.append(Paragraph(
            "No drop was quarantined in this period: every drop "
            "matched its contract (warnings, if any, are listed in "
            "the incident log).", BODY))
    e.append(Spacer(1, 3 * mm))
    e.append(Image(str(OUT / "drop_decisions_timeline.png"),
                   width=180 * mm, height=69 * mm))
    e.append(PageBreak())

    e.append(Paragraph("What broke, drop by drop", H2))
    e.append(Paragraph(
        f"{S['incidents_total']} findings in {DAYS} days: "
        f"{S['incidents_breaking']} breaking, "
        f"{S['incidents_non_breaking']} non-breaking. Every "
        "quarantined drop below was stopped before loading; the "
        "owning team got the alert (simulated log in this pack -- "
        "no real email/Slack was sent).", BODY))
    e.append(Spacer(1, 3 * mm))
    rows = [["Source", "Drop date", "Rows held", "Value observed",
             "Breaking checks"]]
    if not S["quarantine_detail"]:
        rows.append(["-", "-", "0", "-", "no drops quarantined"])
    for q in S["quarantine_detail"]:
        rows.append([q["source"], q["drop_date"], f"{q['rows_held']:,}",
                     pkr(q["value_pkr_observed"]),
                     q["breaking_checks"].replace(";", ", ")])
    e.append(table(rows, [24 * mm, 24 * mm, 20 * mm, 36 * mm, 68 * mm],
                   fontsize=8))
    e.append(Spacer(1, 3 * mm))
    e.append(Image(str(OUT / "incidents_by_check.png"),
                   width=170 * mm, height=78 * mm))
    e.append(PageBreak())

    e.append(Paragraph("Breaking vs non-breaking: the classification",
                       H2))
    e.append(table([
        ["Change", "Verdict", "Why"],
        ["Column renamed / dropped (required)", "BREAKING",
         "Reports reading the old name break or go blank."],
        ["Type int -> formatted text (commas)", "BREAKING",
         "Sums fail or silently coerce; money must stay numeric."],
        ["Date format YYYY-MM-DD -> DD/MM/YYYY", "BREAKING",
         "Day/month swap corrupts every time series quietly."],
        ["New enum value (status/method/warehouse)", "BREAKING",
         "Downstream CASE logic and filters miss the new value."],
        ["Duplicate keys in one drop", "BREAKING",
         "Loading double-counts orders, payments or stock."],
        ["Null-rate spike on a key column", "BREAKING",
         "Joins drop rows; customer analysis goes blind."],
        ["Row-count collapse", "BREAKING",
         "A partial file looks like a quiet day, not an error."],
        ["Negative amounts / stock", "BREAKING",
         "Reversals or errors mixed into a clean feed."],
        ["Unit/currency flip (paisa, USD)", "BREAKING",
         "Schema identical, meaning 100x / wrong currency. "
         "Median bounds + currency enum catch it."],
        ["Stale drop re-sent", "BREAKING",
         "Yesterday's numbers under today's date."],
        ["Column order shuffled", "NON-BREAKING",
         "Loader reads by name, never by position."],
        ["Extra nullable column", "NON-BREAKING",
         "Ignored on load; owner must contract it or drop it."],
        ["int -> integral decimal (120.0)", "NON-BREAKING",
         "Widening with integral values loses nothing."],
        ["Approved contract v2 change", "NOT AN INCIDENT",
         "Agreed first, versioned, effective-dated -- see next page."],
    ], [58 * mm, 34 * mm, 80 * mm], fontsize=8.5))
    e.append(Spacer(1, 3 * mm))
    e.append(Image(str(OUT / "rows_loaded_vs_held.png"),
                   width=150 * mm, height=78 * mm))
    e.append(PageBreak())

    e.append(Paragraph("The contracts, and how a change is approved",
                       H2))
    rows = [["Source", "Version", "Effective", "Owner role", "File"]]
    for c in S["contracts"]:
        rows.append([c["source"], f"v{c['version']}",
                     f"{c['effective_from']} -> "
                     f"{c['effective_to'] or 'open'}",
                     c["owner_role"], c["contract_file"]])
    e.append(table(rows, [24 * mm, 18 * mm, 42 * mm, 52 * mm, 36 * mm],
                   fontsize=8))
    e.append(Spacer(1, 3 * mm))
    approved = S.get("approved_change")
    catalogue_text = (
        f"The catalogue holds {S['catalogue_rows']} promised columns "
        "(type, nullability, null-rate cap, enum, range and median "
        "bounds, key flag) generated from the contract JSON files, "
        "so documentation cannot drift from the guard. ")
    if approved and S.get("sample"):
        workflow = (
            "The approved-change workflow, worked end to end in this "
            "SAMPLE: (1) the ERP team proposes promo_code and the "
            "new status partially_dispatched; (2) when "
            "partially_dispatched appears early and unapproved on "
            "2026-11-15 it is quarantined like any other drift -- "
            "approval is not retroactive; (3) both owners agree "
            "contract v2 on 2026-11-17 with effective date "
            "2026-11-20; (4) from 2026-11-20 drops carry promo_code "
            f"and load cleanly ({S['warehouse']['orders_with_promo_code']} "
            "loaded orders carry a promo code). Same change, two "
            "outcomes: the difference is the agreement, recorded "
            "before the file changed.")
    elif approved:
        workflow = (
            f"Approved change in this period: {approved['source']} "
            f"contract v{approved['from_version']} to "
            f"v{approved['to_version']} effective "
            f"{approved['effective_from']} -- {approved['change']} "
            "Approval is never retroactive: the same change shipped "
            "before its effective date is quarantined as drift.")
    else:
        workflow = (
            "No approved contract change took effect in this "
            "period. The workflow: agree the change first, bump the "
            "contract version with a future effective date, then "
            "ship; the same change shipped early is quarantined as "
            "drift, because approval is never retroactive.")
    e.append(Paragraph(catalogue_text + workflow, BODY))
    e.append(Spacer(1, 3 * mm))
    e.append(Image(str(OUT / "value_held_by_incident.png"),
                   width=170 * mm, height=88 * mm))
    e.append(PageBreak())

    w = S["warehouse"]
    e.append(Paragraph("What reports read now", H2))
    e.append(table([
        ["Warehouse measure", "Value", "Note"],
        ["Orders loaded", f"{w['wh_orders_rows']:,} rows",
         f"{w['wh_orders_drop_days']} accepted drop days"],
        ["Orders net value", pkr(w["wh_orders_net_value_pkr"]),
         "Accepted drops only"],
        ["Payments loaded", f"{w['wh_payments_rows']:,} rows",
         f"{w['wh_payments_drop_days']} accepted drop days"],
        ["Payments total", pkr(w["wh_payments_total_pkr"]),
         "Quarantined payment drops held out, never converted"],
        ["Inventory snapshots", f"{w['wh_inventory_rows']:,} rows",
         f"{w['wh_inventory_snapshot_days']} accepted snapshot days"],
        ["Latest valuation",
         pkr(w["latest_inventory_valuation_pkr"]),
         (f"snapshot {w['latest_inventory_snapshot']} only; daily "
          "snapshots are never summed")
         if w["latest_inventory_snapshot"] else
         "no accepted inventory snapshot in this period"],
    ], [52 * mm, 42 * mm, 78 * mm]))
    e.append(Spacer(1, 3 * mm))
    e.append(Paragraph("Method and honest limits", H2))
    e.append(Paragraph(
        "No file loads on trust. The guard (src/guard.py) judges each "
        "drop against the contract version in force on its date: "
        "header, types, null rates, enums, key uniqueness, volume, "
        "ranges, median bounds, cross-column rules and freshness -- "
        "all as code, all before loading. Breaking drops are "
        "quarantined with their findings and an alert to the owning "
        "team; non-breaking drops load by column name with a "
        "warning. Quarantined data is never hand-edited into the "
        "warehouse: the producer fixes and re-sends, or both owners "
        "agree a new contract version. <b>Limits:</b> "
        + (f"SAMPLE data, one fictional business, {DAYS} days, "
           "CSV drops, PKR only. " if S.get("sample") else
           f"{DAYS} days of client CSV drops, PKR only. ")
        + "Alerts are a simulated log in this pack -- no real "
        "email/Slack was sent; wiring a real channel is a "
        "client-environment step. The guard proves a drop matches "
        "its contract; it cannot prove the contract is the right "
        "promise, it does not fix the producer, and a producer that "
        "changes meaning inside every bound (e.g. swapping two "
        "similar columns) can still pass -- contracts shrink the "
        "blast radius, they do not repeal the need for owners who "
        "talk to each other.", BODY))
    doc.build(e, onFirstPage=footer, onLaterPages=footer)
    print("wrote outputs/data_contracts_guard_report_SAMPLE.pdf")


if __name__ == "__main__":
    main()
