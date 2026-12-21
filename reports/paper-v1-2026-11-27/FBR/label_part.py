#!/usr/bin/env python3
"""FBR step A (quiclab venv): plan-window labels for one exported FlowBot table part (FB/fb_export.py output).
Read only on the run folder.

    label_part.py <run folder> <part.csv.gz> <clients file> <out.csv.gz>

Label per flow and 5 ms step (PLAN.md): the plan window's link (hop) open at that time on the flow's path; with more
than one open, the hop with the fewest clients (nearest the client); none open: '-1'. Times re-based to the part's
first time (FlowBot's segment starts must be multiples of 1.5 s), rows cut to a multiple of 300 steps.
Output columns: run, flow, time, owd, rtt, slr, cwnd, label.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "C8"), str(P1 / "C"), str(P1.parent / "npr-2026-11-17" / "incr" / "nprc"),
                str(P1.parent / "npr-2026-11-17" / "incr"), str(P1.parents[1] / "scripts"), str(P1.parent)]
SEQ = 300


def main(rd, part, clients_file, out):
    import c8
    import cread
    egress = cread.run_meta(rd)[4]
    W, _ = c8.windows(rd, egress)
    hc = {e["hop"]: set(e["clients"]) for e in egress}
    cl = Path(clients_file).read_text().split()
    df = pd.read_csv(part)
    t0 = df.time.min()
    times = np.sort(df.time.unique())
    n = (len(times) // SEQ) * SEQ
    keep = set(times[:n])
    df = df[df.time.isin(keep)].copy()
    ts = np.sort(df.time.unique())
    lab = {}
    for f in sorted(df.flow.unique()):
        c = cl[int(f)]
        hops = [h for h, m in hc.items() if c in m]
        lv = np.full(len(ts), "-1", dtype=object)
        size = np.full(len(ts), np.inf)
        for s, e, h in W:
            if h not in hops:
                continue
            i0, i1 = np.searchsorted(ts, s, "left"), np.searchsorted(ts, e, "right")
            better = size[i0:i1] > len(hc[h])
            idx = np.arange(i0, i1)[better]
            lv[idx] = h
            size[idx] = len(hc[h])
        lab[int(f)] = dict(zip(ts, lv))
    df["label"] = [lab[int(f)][t] for f, t in zip(df.flow, df.time)]
    df["time"] = np.round(df.time - t0, 3)
    df[["run", "flow", "time", "owd", "rtt", "slr", "cwnd", "label"]].to_csv(out, index=False)
    print(out, len(df), "rows", df.flow.nunique(), "flows", n // SEQ, "segments",
          "label share != -1:", round(float((df.label != "-1").mean()), 3))


if __name__ == "__main__":
    main(*sys.argv[1:5])
