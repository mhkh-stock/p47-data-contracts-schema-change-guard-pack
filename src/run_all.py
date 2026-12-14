#!/usr/bin/env python3
"""Rebuild the whole P47 pack and run every check, in order.

Run: python3 src/run_all.py            (SAMPLE data, from scratch)
     python3 src/run_all.py --client   (skip data generation; judge
                                        the drops already in
                                        data/landing/ and label every
                                        output as client, not SAMPLE)
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEPS = ["build_db.py", "analysis.py", "build_charts.py",
         "build_workbook.py", "recalc.py", "build_report.py",
         "checks.py"]
CLIENT_STEPS = {"build_db.py", "analysis.py", "build_charts.py",
                "checks.py"}


def main():
    unknown = [a for a in sys.argv[1:] if a != "--client"]
    if unknown:
        print(f"FAIL: unknown argument(s) {unknown}; usage: "
              "python3 src/run_all.py [--client]")
        raise SystemExit(1)
    steps = list(STEPS)
    client = "--client" in sys.argv
    if not client:
        steps.insert(0, "generate_data.py")
    for step in steps:
        print(f"== src/{step}")
        cmd = [sys.executable, str(ROOT / "src" / step)]
        if client and step in CLIENT_STEPS:
            cmd.append("--client")
        r = subprocess.run(cmd, cwd=ROOT)
        if r.returncode != 0:
            print(f"FAIL: src/{step} exited {r.returncode}",
                  file=sys.stderr)
            raise SystemExit(r.returncode)
    print("P47 rebuild complete - all checks passed.")


if __name__ == "__main__":
    main()
