#!/usr/bin/env python3
"""K6 after the campaign (user note 2026-11-26 23:55, item 5): client-disconnect report, health table, runs that failed
a check. Read-only on the run folders (stored check files, client logs and frame logs); writes K6/AFTER.md, K6/after.json.
No detector scoring.

    after.py [campaign folder]   (default .runs/2026-11-27_0036_v4-K6)

Disconnects (the simulation session's rule, simulation/simlab/disconnects.py, carried to the testbed): a client is
disconnected when (a) its last completely received frame is more than END_TOL_S before the run's end, (b) it received
no frame, or (c) its log ends with a stop reason other than the normal one ("signal" at teardown, "duration reached").
A receive gap of at least GAP_S that ended is listed apart as a recovered stall. Reported, never a gate.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import det_eval as d  # noqa: E402

END_TOL_S, GAP_S = 2.0, 2.0          # the simulation report's values (simulation/simlab/disconnects.py:43-44)
NORMAL = ("signal", "duration reached")
CHECKS = ("1_load_share", "2_ecn", "3_mtu", "4_health", "5_surge", "6_phase")
V4 = ("path", "pause", "salvo")


def client_rows(rd: Path) -> list[dict]:
    run = d.Run(rd)
    end = run.duration
    out = []
    for sid in sorted(run.topology["subscribers"]):
        f = rd / "clients" / f"{sid}-frames.csv"
        log = rd / "logs" / f"{sid}.log"
        stop = None
        if log.exists():
            m = re.findall(r"stopping: (.*?) frames=", log.read_text(errors="ignore"))
            stop = m[-1] if m else None
        row = {"client": sid, "stop": stop, "frames": 0, "last_s": None, "gaps": [], "longest_gap_s": 0.0}
        if f.exists():
            x = pd.read_csv(f, usecols=["recv_us"]).dropna()
            if len(x):
                t = np.sort(np.array([run.t_unix_us(v) for v in x.recv_us.values]))
                row["frames"] = int(len(t))
                row["last_s"] = round(float(t[-1]), 3)
                g = np.diff(t)
                row["gaps"] = [[round(float(t[i]), 3), round(float(g[i]), 3)] for i in np.flatnonzero(g >= GAP_S)]
                row["longest_gap_s"] = round(float(g.max()), 3) if len(g) else 0.0
        why = []
        if row["frames"] == 0:
            why.append("no frame")
        elif row["last_s"] < end - d.SHUTDOWN_S - END_TOL_S:
            why.append(f"last frame {end - row['last_s']:.1f} s before the end")
        if stop is not None and stop not in NORMAL:
            why.append(f"stop: {stop}")
        row["disconnected"] = bool(why)
        row["why"] = "; ".join(why)
        out.append(row)
    return out


def main(argv):
    kdir = Path(argv[0]) if argv else ROOT / ".runs" / "2026-11-27_0036_v4-K6"
    runs = sorted(p for p in kdir.iterdir() if p.is_dir() and p.name.startswith("v4-"))
    R = []
    for rd in runs:
        v3c = json.loads((rd / "v3-checks.json").read_text()) if (rd / "v3-checks.json").exists() else {}
        v4c = json.loads((rd / "v4-checks.json").read_text()) if (rd / "v4-checks.json").exists() else {}
        chk = {k: (v3c[k].get("ok") if isinstance(v3c.get(k), dict) else v3c.get(k)) for k in CHECKS}
        c4 = {k: (v4c[k].get("ok") if isinstance(v4c.get(k), dict) else v4c.get(k)) for k in V4}
        cl = client_rows(rd)
        truth = sorted(x.name for x in (rd / "truth").glob("gt[123].csv")) if (rd / "truth").exists() else []
        R.append({"run": rd.name, "block": rd.name.split("-")[1], "checks": chk, "v4": c4, "clients": cl,
                  "truth": truth, "missing_checks": not v3c})
    (Path(__file__).with_name("after.json")).write_text(json.dumps(R, indent=0, default=float))
    f = lambda v: "ok" if v is True else "FAIL" if v is False else "-"  # noqa: E731
    L = [f"# K6 after the campaign: health, failed checks, client disconnects", "",
         f"Campaign {kdir.name}: {len(R)} run folders. Read-only (stored check files, client logs, frame logs); no detector "
         "scoring. All values measured.", ""]
    fails = [r for r in R if any(v is False for v in r["checks"].values()) or any(v is False for v in r["v4"].values())
             or r["missing_checks"]]
    L += ["## Runs that failed a check", ""]
    if fails:
        L += ["| run | failed |", "|---|---|"] + [f"| {r['run']} | " + ", ".join(
            [k for k, v in r["checks"].items() if v is False] + [f"v4 {k}" for k, v in r["v4"].items() if v is False]
            + (["no check file"] if r["missing_checks"] else [])) + " |" for r in fails]
    else:
        L.append("None: every run passed every check that applies to it (v3 checks 1-6, v4 path / pause / salvo).")
    L += ["", "## Health table per block (runs with ok / FAIL / not applicable per check)", "",
          "| block | runs | " + " | ".join(CHECKS) + " | v4 path / pause / salvo | GT1-3 written |", "|---|---|" + "---|" * len(CHECKS) + "---|---|"]
    for b in dict.fromkeys(r["block"] for r in R):
        rs = [r for r in R if r["block"] == b]
        cells = []
        for k in CHECKS:
            vals = [r["checks"][k] for r in rs]
            cells.append(f"{sum(v is True for v in vals)} / {sum(v is False for v in vals)} / {sum(v is None for v in vals)}")
        v4f = sum(any(v is False for v in r["v4"].values()) for r in rs)
        L.append(f"| {b} | {len(rs)} | " + " | ".join(cells) + f" | {v4f} failed | {sum(len(r['truth']) == 3 for r in rs)} / {len(rs)} |")
    L += ["", "## Client disconnects (reported, never a gate)", "",
          f"Rule as the simulation report: disconnected = last complete frame more than {END_TOL_S:g} s before the end, no "
          f"frame, or a stop reason other than {' / '.join(NORMAL)} in the client log. Recovered stalls = receive gaps of at "
          f"least {GAP_S:g} s that ended.", "",
          "| block | runs | clients | disconnected | recovered stalls (clients / gaps) | longest receive gap s |", "|---|---|---|---|---|---|"]
    for b in dict.fromkeys(r["block"] for r in R):
        rs = [r for r in R if r["block"] == b]
        cs = [c for r in rs for c in r["clients"]]
        L.append(f"| {b} | {len(rs)} | {len(cs)} | {sum(c['disconnected'] for c in cs)} | "
                 f"{sum(bool(c['gaps']) for c in cs)} / {sum(len(c['gaps']) for c in cs)} | "
                 f"{max((c['longest_gap_s'] for c in cs), default=0):.2f} |")
    dis = [(r["run"], c) for r in R for c in r["clients"] if c["disconnected"]]
    stl = [(r["run"], c) for r in R for c in r["clients"] if c["gaps"]]
    L += ["", "### Disconnected clients", ""]
    L += (["| run | client | why |", "|---|---|---|"] + [f"| {rn} | {c['client']} | {c['why']} |" for rn, c in dis]) if dis else ["None."]
    L += ["", "### Recovered stalls (gap >= 2 s)", ""]
    L += (["| run | client | gaps (start s, length s) |", "|---|---|---|"]
          + [f"| {rn} | {c['client']} | " + ", ".join(f"{a:.1f}: {g:.2f}" for a, g in c["gaps"]) + " |" for rn, c in stl]) if stl else ["None."]
    (Path(__file__).with_name("AFTER.md")).write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1:])
