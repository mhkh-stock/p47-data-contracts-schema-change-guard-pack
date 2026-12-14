#!/usr/bin/env python3
"""P47 charts (from outputs/contract_guard_summary.json).

1. drop_decisions_timeline.png -- accept / warning / quarantine by day
2. incidents_by_check.png      -- findings by check, breaking vs not
3. rows_loaded_vs_held.png     -- rows loaded vs held, by source
4. value_held_by_incident.png  -- observed value held per quarantined drop

Every title, label and count is computed from the summary (sample
or client, period, days, sources), and empty/zero/negative held
values render honestly instead of crashing a log scale.

Run: python3 src/build_charts.py [--client]
"""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
S = json.loads((OUT / "contract_guard_summary.json").read_text(
    encoding="utf-8"))
LABEL = "SAMPLE" if S.get("sample") else "CLIENT"
DAYS = len(S["daily"])
GREEN, AMBER, RED, NAVY = "#1e8449", "#d4ac0d", "#c0392b", "#1a5276"
plt.rcParams.update({"font.size": 9, "axes.spines.top": False,
                     "axes.spines.right": False})


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUT / name, dpi=160)
    plt.close(fig)
    print(f"wrote outputs/{name}")


def timeline():
    daily = S["daily"]
    x = list(range(len(daily)))
    fig, ax = plt.subplots(figsize=(11, 4.2))
    ax.bar(x, [d["accept"] for d in daily], color=GREEN, label="Accept")
    ax.bar(x, [d["warning"] for d in daily],
           bottom=[d["accept"] for d in daily], color=AMBER,
           label="Accept with warning (non-breaking)")
    ax.bar(x, [d["quarantine"] for d in daily],
           bottom=[d["accept"] + d["warning"] for d in daily],
           color=RED, label="Quarantine (breaking, not loaded)")
    step = 1 if len(daily) <= 16 else 2
    ax.set_xticks(x[::step])
    ax.set_xticklabels([d["drop_date"][5:] for d in daily[::step]],
                       rotation=45, ha="right")
    per_day = max((d["accept"] + d["warning"] + d["quarantine"]
                   for d in daily), default=0)
    ax.set_ylim(0, per_day + 0.6)
    ax.set_yticks(list(range(per_day + 1)))
    ax.set_ylabel(f"drops per day ({len(S['sources'])} sources)")
    ax.set_title(f"P47 {LABEL}: every daily drop judged against its "
                 f"contract, {S['period'][0]} to {S['period'][1]}\n"
                 f"{S['drops_total']} drops: {S['accept']} accept, "
                 f"{S['accept_with_warning']} warning, "
                 f"{S['quarantine']} quarantined")
    ax.legend(frameon=False, fontsize=8, loc="upper center",
              bbox_to_anchor=(0.5, -0.22), ncol=3)
    save(fig, "drop_decisions_timeline.png")


def incidents():
    by = S["incidents_by_check"]
    non_breaking = {}
    for w in S["warning_detail"]:
        non_breaking[w["check_name"]] = non_breaking.get(
            w["check_name"], 0) + 1
    checks = sorted(by, key=lambda c: (-by[c], c))
    breaking = [by[c] - non_breaking.get(c, 0) for c in checks]
    warning = [non_breaking.get(c, 0) for c in checks]
    fig, ax = plt.subplots(figsize=(10, 4.6))
    if checks:
        y = list(range(len(checks)))
        ax.barh(y, breaking, color=RED, label="Breaking (quarantine)")
        ax.barh(y, warning, left=breaking, color=AMBER,
                label="Non-breaking (loaded, warning)")
        ax.set_yticks(y)
        ax.set_yticklabels([c.replace("_", " ") for c in checks],
                           fontsize=8)
        ax.invert_yaxis()
        for i, c in enumerate(checks):
            ax.text(by[c] + 0.05, i, str(by[c]), va="center",
                    fontsize=8)
        ax.legend(frameon=False, fontsize=8)
    else:
        ax.text(0.5, 0.5, "No findings: every drop matched its "
                "contract", ha="center", va="center",
                transform=ax.transAxes)
        ax.set_yticks([])
    ax.set_xlabel(f"findings in {DAYS} days ({LABEL})")
    ax.set_title("Drift findings by guard check: breaking vs "
                 "non-breaking")
    save(fig, "incidents_by_check.png")


def rows_by_source():
    sources = S["sources"]
    loaded = [S["by_source"][s]["rows_loaded"] for s in sources]
    held = [S["by_source"][s]["rows_held"] for s in sources]
    fig, ax = plt.subplots(figsize=(8.5, 4.4))
    x = list(range(len(sources)))
    ax.bar(x, loaded, color=NAVY, label="Rows loaded to warehouse")
    ax.bar(x, held, bottom=loaded, color=RED,
           label="Rows held in quarantine")
    ax.set_xticks(x)
    ax.set_xticklabels(sources)
    drops = ", ".join(f"{s} {S['by_source'][s]['drops']}"
                      for s in sources)
    ax.set_ylabel(f"rows (drops judged: {drops})")
    ax.set_title(f"Rows loaded vs held back, by source ({LABEL})\n"
                 f"{S['rows_loaded']:,} loaded, {S['rows_held']:,} held")
    for i in range(len(sources)):
        if loaded[i]:
            ax.text(i, loaded[i] / 2, f"{loaded[i]:,}", ha="center",
                    color="white", fontsize=9)
        if held[i]:
            ax.text(i, loaded[i] + held[i] / 2, f"{held[i]:,}",
                    ha="center", color="white", fontsize=9)
    ax.legend(frameon=False, fontsize=8)
    save(fig, "rows_loaded_vs_held.png")


def value_held():
    q = [r for r in S["quarantine_detail"]
         if r["value_pkr_observed"] is not None]
    unknown = S.get("value_held_unknown_drops", 0)
    q = sorted(q, key=lambda r: -r["value_pkr_observed"])
    fig, ax = plt.subplots(figsize=(10, 5.2))
    if not q:
        ax.text(0.5, 0.5,
                "No quarantined drop with a known observed value"
                + (f" ({unknown} held drop(s) could not be sized)"
                   if unknown else ""),
                ha="center", va="center", transform=ax.transAxes)
        ax.set_yticks([])
        ax.set_title(f"Value held back per quarantined drop ({LABEL})")
        save(fig, "value_held_by_incident.png")
        return
    labels = [f"{r['source']} {r['drop_date'][5:]}" for r in q]
    values = [r["value_pkr_observed"] / 1e6 for r in q]
    y = list(range(len(q)))
    ax.barh(y, values, color=RED)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8)
    ax.invert_yaxis()
    if all(v > 0 for v in values):
        ax.set_xscale("log")
        ax.xaxis.set_major_formatter(
            FuncFormatter(lambda v, _: f"{v:g}m"))
        scale = "log scale"
    else:
        scale = "linear scale (zero/negative held values present)"
    note = f"; {unknown} held drop(s) not sized (value unknown)" \
        if unknown else ""
    ax.set_xlabel("observed value of held drop (PKR millions, "
                  f"{scale}){note}")
    biggest = q[0]
    ax.set_title(f"Value held back per quarantined drop ({LABEL})\n"
                 f"largest: {biggest['source']} "
                 f"{biggest['drop_date']} at PKR "
                 f"{biggest['value_pkr_observed']:,}")
    save(fig, "value_held_by_incident.png")


def main():
    unknown_args = [a for a in sys.argv[1:] if a != "--client"]
    if unknown_args:
        print(f"FAIL: unknown argument(s) {unknown_args}")
        raise SystemExit(1)
    timeline()
    incidents()
    rows_by_source()
    value_held()


if __name__ == "__main__":
    main()
