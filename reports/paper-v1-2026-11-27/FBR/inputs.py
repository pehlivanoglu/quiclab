"""FBR answer item 2a / 2c: the four FlowBot inputs in the authors' data and in our exports, side by side. Reading only.
Runs under the flowbot CPU venv (python -I; torch to read the caches).

    inputs.py  -> FBR/inputs.md, FBR/inputs.csv

Authors' data = the per-window statistics shipped in the FlowBot repository (flowbot/src/bin_cls/stat_df_bin_cls.csv,
stat_df_eva-Apr01.csv; 24 runs each, 1.5 s windows): level = cwnd_avg, slr_avg, and the owd / rtt value of the row
(one sample per window: the files carry no owd / rtt mean); variation = owd_std, rtt_std, slr_std, cwnd_std.
Ours = the FBR training exports (WORK/stats: the same six statistics per window and flow, every window; WORK caches: the
stored 300 x 4 samples, every 3rd window, for the owd / rtt level = sample mean). isbtnk: authors = their queue label;
ours = the plan label of the window (mode of the 5 ms plan labels): 1 = a plan congestion window open on the flow's path
for most of the window, -1 = not.
"""
import glob
import os

import numpy as np
import pandas as pd
import torch

WORK = "/home/ubuntu/Research/Repos/multirelay/fbr-work"
A = "/home/ubuntu/Research/Repos/multirelay/flowbot/src/bin_cls/"
OUT = "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FBR/"
Q = (1, 10, 50, 90, 99)


def q(v):
    v = np.asarray(v, dtype=float)
    v = v[~np.isnan(v)]
    return np.percentile(v, Q) if len(v) else [np.nan] * len(Q)


def main():
    rows = []
    for f in ("stat_df_bin_cls.csv", "stat_df_eva-Apr01.csv"):
        s = pd.read_csv(A + f)
        src = "authors " + f.replace("stat_df_", "").replace(".csv", "")
        for name, col in (("owd level s (one sample)", "owd"), ("rtt level s (one sample)", "rtt"), ("slr level", "slr_avg"),
                          ("cwnd level bytes", "cwnd_avg"), ("owd std in window s", "owd_std"), ("rtt std in window s", "rtt_std"),
                          ("slr std in window", "slr_std"), ("cwnd std in window bytes", "cwnd_std")):
            rows.append([src, name, "all", len(s), *q(s[col])])
        for b, lab in ((1, "isbtnk 1"), (-1, "isbtnk -1")):
            rows.append([src, "cwnd std in window bytes", lab, int((s.isbtnk == b).sum()), *q(s.loc[s.isbtnk == b, "cwnd_std"])])
    st = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(os.path.join(WORK, "stats", "*.csv.gz")))], ignore_index=True)
    src = f"ours ({len(glob.glob(os.path.join(WORK, 'stats', '*.csv.gz')))} slices of {len(os.listdir(os.path.join(WORK, 'done')))} runs)"
    for name, col in (("slr level", "slr_avg"), ("cwnd level bytes", "cwnd_avg"), ("owd std in window s", "owd_std"),
                      ("rtt std in window s", "rtt_std"), ("slr std in window", "slr_std"), ("cwnd std in window bytes", "cwnd_std")):
        rows.append([src, name, "all", len(st), *q(st[col])])
    for b, lab in ((1, "plan window open (isbtnk 1)"), (-1, "no plan window (isbtnk -1)")):
        rows.append([src, "cwnd std in window bytes", lab, int((st.isbtnk == b).sum()), *q(st.loc[st.isbtnk == b, "cwnd_std"])])
    lv = {"owd": [], "rtt": []}
    for f in sorted(glob.glob(os.path.join(WORK, "*_sim-*", "indexed_samples_*.pt")))[::4]:
        d, _i, _l = torch.load(f)
        for r in d.values():
            for t in r.values():
                for s in t.values():
                    lv["owd"].append(float(s[:, 0].mean()))
                    lv["rtt"].append(float(s[:, 1].mean()))
    rows.append([src, "owd level s (window mean)", "all (every 4th cache file)", len(lv["owd"]), *q(lv["owd"])])
    rows.append([src, "rtt level s (window mean)", "all (every 4th cache file)", len(lv["rtt"]), *q(lv["rtt"])])
    df = pd.DataFrame(rows, columns=["source", "input", "subset", "n windows", "p1", "p10", "p50", "p90", "p99"])
    df.to_csv(OUT + "inputs.csv", index=False)
    L = ["| input | source | subset | n | p1 | p10 | p50 | p90 | p99 |", "|---|---|---|---|---|---|---|---|---|"]
    for name in df.input.unique():
        for _, r in df[df.input == name].iterrows():
            L.append(f"| {name} | {r.source} | {r.subset} | {r['n windows']} | " + " | ".join(f"{r[c]:.4g}" for c in ("p1", "p10", "p50", "p90", "p99")) + " |")
    open(OUT + "inputs.md", "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
