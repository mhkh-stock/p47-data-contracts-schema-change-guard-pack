#!/usr/bin/env python3
"""P47 charts (SAMPLE, from outputs/contract_guard_summary.json).

1. drop_decisions_timeline.png -- accept / warning / quarantine by day
2. incidents_by_check.png      -- findings by check, breaking vs not
3. rows_loaded_vs_held.png     -- rows loaded vs held, by source
4. value_held_by_incident.png  -- observed value held per quarantined drop

Run: python3 src/build_charts.py
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
S = json.loads((OUT / "contract_guard_summary.json").read_text(
    encoding="utf-8"))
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
    ax.set_xticks(x[::2])
    ax.set_xticklabels([d["drop_date"][5:] for d in daily[::2]],
                       rotation=45, ha="right")
    ax.set_ylim(0, 3.6)
    ax.set_yticks([0, 1, 2, 3])
    ax.set_ylabel("drops per day (3 sources)")
    ax.set_title("P47 SAMPLE: every daily drop judged against its "
                 "contract, Nov 2026\n"
                 f"{S['drops_total']} drops: {S['accept']} accept, "
                 f"{S['accept_with_warning']} warning, "
                 f"{S['quarantine']} quarantined")
    ax.legend(frameon=False, fontsize=8, loc="upper center",
              bbox_to_anchor=(0.5, -0.22), ncol=3)
    save(fig, "drop_decisions_timeline.png")


def incidents():
    by = S["incidents_by_check"]
    # breaking vs non-breaking split per check, from the detail lists
    non_breaking = {}
    for w in S["warning_detail"]:
        non_breaking[w["check_name"]] = non_breaking.get(
            w["check_name"], 0) + 1
    checks = sorted(by, key=lambda c: -by[c])
    breaking = [by[c] - non_breaking.get(c, 0) for c in checks]
    warning = [non_breaking.get(c, 0) for c in checks]
    fig, ax = plt.subplots(figsize=(10, 4.6))
    y = list(range(len(checks)))
    ax.barh(y, breaking, color=RED, label="Breaking (quarantine)")
    ax.barh(y, warning, left=breaking, color=AMBER,
            label="Non-breaking (loaded, warning)")
    ax.set_yticks(y)
    ax.set_yticklabels([c.replace("_", " ") for c in checks], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("findings in 30 days (SAMPLE)")
    ax.set_title("Drift findings by guard check: breaking vs non-breaking")
    for i, c in enumerate(checks):
        ax.text(by[c] + 0.05, i, str(by[c]), va="center", fontsize=8)
    ax.legend(frameon=False, fontsize=8)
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
    ax.set_ylabel("rows (30 daily drops per source)")
    ax.set_title("Rows loaded vs held back, by source (SAMPLE)\n"
                 f"{S['rows_loaded']:,} loaded, {S['rows_held']:,} held")
    for i, s in enumerate(sources):
        ax.text(i, loaded[i] / 2, f"{loaded[i]:,}", ha="center",
                color="white", fontsize=9)
        ax.text(i, loaded[i] + held[i] / 2, f"{held[i]:,}", ha="center",
                color="white", fontsize=9)
    ax.legend(frameon=False, fontsize=8)
    save(fig, "rows_loaded_vs_held.png")


def value_held():
    q = sorted(S["quarantine_detail"],
               key=lambda r: -r["value_pkr_observed"])
    labels = [f"{r['source']} {r['drop_date'][5:]}" for r in q]
    values = [r["value_pkr_observed"] / 1e6 for r in q]
    fig, ax = plt.subplots(figsize=(10, 5.2))
    y = list(range(len(q)))
    ax.barh(y, values, color=RED)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("observed value of held drop (PKR millions, log scale; "
                  "payments 11-10 is the USD numeric total)")
    ax.set_xscale("log")
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}m"))
    ax.set_title("Value held back per quarantined drop (SAMPLE)\n"
                 "inventory 11-22 is the paisa valuation that would "
                 "have overstated stock ~100x")
    save(fig, "value_held_by_incident.png")


def main():
    timeline()
    incidents()
    rows_by_source()
    value_held()


if __name__ == "__main__":
    main()
