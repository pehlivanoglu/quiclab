#!/usr/bin/env python3
"""Activation latency against base RTT: our detector against GCC overuse + our hold (R/gco.py det output).
Reading only. Base RTT per flow = two-way propagation of the scenario's link delays along the client's path
(scripts/gt1.py base_rtts; no queueing). Periods: the matched set of R/gco_report.py (GT-L periods a >= 5 s that find
neither alarm on at a - 0.5 s); activation = first alarm start in [a - 0.5 s, b] minus a; 'never' kept (inf).
Per flow the median activation is also taken, so that each flow counts once (periods of one flow are correlated).

    gco_rtt.py   -> R/gcc-ourhold-full/rtt-latency.md, rtt-latency-flows.csv, rtt-latency.png
"""
import csv
import json
import math
import os
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfgscore as C  # noqa: E402

CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
W = Path(os.environ.get("GCO_DIR", CR / "gco"))
OUT = HERE / "gcc-ourhold-full"
OURS, ALT = "f6:n6", "gcc+ourhold"
BINS = [(0, 30), (30, 50), (50, 80), (80, 120), (120, 200), (200, 1e9)]


def rtts(rd):
    import det_eval as d
    import gt1
    return gt1.base_rtts(d.Run(rd))


def spearman(x, y):
    from scipy.stats import spearmanr
    ok = np.isfinite(x) & np.isfinite(y)
    return spearmanr(x[ok], y[ok]) if ok.sum() > 3 else (float("nan"), float("nan"))


def main():
    OUT.mkdir(exist_ok=True)
    P = []          # (run, flow, rtt_s, act_ours, act_alt)
    F = []          # per flow medians
    for line in open(W / "det.jsonl"):
        r = json.loads(line)
        if "error" in r or r.get("fa_only"):
            continue
        try:
            rt = rtts(C.rpath(f".runs/{r['campaign']}/{r['run']}"))
        except Exception:  # noqa: BLE001
            continue
        for s, fo in r["flows"].items():
            if OURS not in fo["det"] or ALT not in fo["det"] or s not in rt:
                continue
            po, pa = fo["det"][OURS]["x"]["per"], fo["det"][ALT]["x"]["per"]
            lo, la = [], []
            for (a, io, xo), (_a, ia, xa) in zip(po, pa):
                if io or ia:
                    continue
                vo = math.inf if xo is None else xo
                va = math.inf if xa is None else xa
                P.append((r["run"], s, rt[s], vo, va))
                lo.append(vo)
                la.append(va)
            if lo:
                F.append({"run": r["run"], "flow": s, "rtt_ms": round(1000 * rt[s], 1), "periods": len(lo),
                          "ours_p50_ms": 1000 * float(np.median(lo)), "alt_p50_ms": 1000 * float(np.median(la)),
                          "ours_never": float(np.mean(np.isinf(lo))), "alt_never": float(np.mean(np.isinf(la)))})
    with open(OUT / "rtt-latency-flows.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(F[0]))
        w.writeheader()
        w.writerows(F)
    rt = np.array([p[2] for p in P])
    ao, aa = np.array([p[3] for p in P]), np.array([p[4] for p in P])
    f3 = lambda x, d=0: "never" if not np.isfinite(x) else f"{x:.{d}f}"  # noqa: E731
    L = ["# Activation latency against base RTT: our detector against GCC overuse + our hold", "",
         "R/gco_rtt.py, from analysis-cache/.../gco/det.jsonl (946 runs, event runs only). Base RTT = two-way link propagation "
         "along the client's path (scripts/gt1.py base_rtts; no queueing delay). Matched periods only (neither alarm on at "
         "a - 0.5 s); activation = first alarm start in [a - 0.5 s, b] minus a; 'never' counted (p50 / p90 'never' if the "
         f"never share exceeds 50 / 10 %). Periods: {len(P)}; flows: {len(F)}; base RTTs present: "
         f"{sorted({round(1000 * x) for x in rt})[:20]} ms.", "",
         "## 1. By base RTT bin (pooled periods)", "",
         "| base RTT ms | periods | flows | ours p50 ms | ours p90 ms | ours within 400 ms | ours never | GCC+hold p50 ms | GCC+hold p90 ms | "
         "GCC+hold within 400 ms | GCC+hold never | ours p50 in RTTs | GCC+hold p50 in RTTs |", "|" + "---|" * 13]
    rows_csv = []
    for lo_, hi_ in BINS:
        m = (rt * 1000 >= lo_) & (rt * 1000 < hi_)
        if not m.any():
            continue
        nf = len({(P[i][0], P[i][1]) for i in np.flatnonzero(m)})
        o, a = ao[m], aa[m]
        mr = float(np.median(rt[m]))
        q = lambda v, p: float(np.percentile(v, p))  # noqa: E731
        row = {"bin": f"{lo_}-{hi_ if hi_ < 1e8 else 'inf'}", "periods": int(m.sum()), "flows": nf, "median_rtt_ms": 1000 * mr,
               "ours_p50": 1000 * q(o, 50), "ours_p90": 1000 * q(o, 90), "ours_w400": float((o <= 0.4).mean()), "ours_never": float(np.isinf(o).mean()),
               "alt_p50": 1000 * q(a, 50), "alt_p90": 1000 * q(a, 90), "alt_w400": float((a <= 0.4).mean()), "alt_never": float(np.isinf(a).mean())}
        rows_csv.append(row)
        L.append(f"| {row['bin']} | {row['periods']} | {nf} | {f3(row['ours_p50'])} | {f3(row['ours_p90'])} | {row['ours_w400']:.3f} | "
                 f"{row['ours_never']:.3f} | {f3(row['alt_p50'])} | {f3(row['alt_p90'])} | {row['alt_w400']:.3f} | {row['alt_never']:.3f} | "
                 f"{f3(row['ours_p50'] / 1000 / mr, 2)} | {f3(row['alt_p50'] / 1000 / mr, 2)} |")
    with open(OUT / "rtt-latency-bins.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows_csv[0]))
        w.writeheader()
        w.writerows(rows_csv)
    # dependence: per-flow medians against RTT
    fr = np.array([f["rtt_ms"] for f in F], float)
    fo = np.array([f["ours_p50_ms"] for f in F], float)
    fa = np.array([f["alt_p50_ms"] for f in F], float)
    L += ["", "## 2. Dependence on RTT (one value per flow: its median activation over its matched periods)", "",
          "| detector | flows with a finite median | Spearman rho (latency vs RTT) | p | least-squares slope ms per ms RTT | intercept ms | latency / RTT p50 | latency / RTT p90 |",
          "|---|---|---|---|---|---|---|---|"]
    for lab, v in (("our detector", fo), ("GCC overuse + our hold", fa)):
        ok = np.isfinite(v)
        rho, p = spearman(fr, v)
        sl, ic = np.polyfit(fr[ok], v[ok], 1) if ok.sum() > 3 else (float("nan"), float("nan"))
        ratio = v[ok] / fr[ok]
        L.append(f"| {lab} | {ok.sum()} | {rho:.3f} | {p:.2g} | {sl:.2f} | {ic:.0f} | {np.median(ratio):.2f} | {np.percentile(ratio, 90):.2f} |")
    L += ["", "Activation in RTT units, pooled periods (latency / the flow's base RTT; 'never' excluded here, its share is in section 1):", "",
          "| detector | p10 | p25 | p50 | p75 | p90 |", "|---|---|---|---|---|---|"]
    for lab, v in (("our detector", ao), ("GCC overuse + our hold", aa)):
        ok = np.isfinite(v)
        rr = v[ok] / rt[ok]
        L.append(f"| {lab} | " + " | ".join(f"{np.percentile(rr, p):.2f}" for p in (10, 25, 50, 75, 90)) + " |")
    # confounding: RTT bins mix scenario families (80-120 ms is mostly the T-HAYES teacup runs)
    fam = {r["run"]: r["family"] for r in csv.DictReader(open(HERE / "lists-final.csv"))}
    keep = np.array([fam[f["run"]] != "teacup replication" for f in F])
    L += ["", "## 3. Scenario confounding", "", "RTT bins are not one scenario: 80-120 ms holds mostly the T-HAYES teacup runs "
          "(64 of 102 flows), where our detector is weak for reasons other than RTT. Two controls:", "",
          "| control | detector | flows | Spearman rho | slope ms per ms RTT |", "|---|---|---|---|---|"]
    for lab, v in (("our detector", fo), ("GCC overuse + our hold", fa)):
        ok = np.isfinite(v) & keep
        rho, _p = spearman(fr[ok], v[ok])
        L.append(f"| without the teacup runs | {lab} | {ok.sum()} | {rho:.3f} | {np.polyfit(fr[ok], v[ok], 1)[0]:.2f} |")
    sel = [f for f in F if fam[f["run"]].startswith("RTT")]
    rs = sorted({float(f["rtt_ms"]) for f in sel})
    L += ["", "Designed RTT sweep (family 'RTT': the same scenario at different access delays; per-flow medians, then the "
          f"median per RTT; {len(sel)} flows, 1-3 flows per RTT value, small):", "",
          "| base RTT ms | " + " | ".join(f"{r:g}" for r in rs) + " |", "|---|" + "---|" * len(rs)]
    for lab, k in (("our detector p50 ms", "ours_p50_ms"), ("GCC overuse + our hold p50 ms", "alt_p50_ms")):
        L.append(f"| {lab} | " + " | ".join(f"{np.median([f[k] for f in sel if float(f['rtt_ms']) == r]):.0f}" for r in rs) + " |")
    (OUT / "rtt-latency.md").write_text("\n".join(L) + "\n")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axs = plt.subplots(1, 2, figsize=(9, 3.6))
        x = [r["median_rtt_ms"] for r in rows_csv]
        for key, lab, c in (("ours", "our detector", "#c0504d"), ("alt", "GCC overuse + our hold", "#b07d2b")):
            axs[0].plot(x, [r[f"{key}_p50"] for r in rows_csv], "o-", color=c, label=f"{lab}, p50")
            axs[0].plot(x, [r[f"{key}_p90"] if np.isfinite(r[f"{key}_p90"]) else np.nan for r in rows_csv], "s--", color=c, alpha=0.6, label=f"{lab}, p90")
        axs[0].plot(x, x, "k:", lw=0.8, label="1 RTT")
        axs[0].set_xlabel("base RTT (bin median, ms)")
        axs[0].set_ylabel("activation latency (ms)")
        axs[0].legend(fontsize=6.5)
        axs[0].grid(alpha=0.3)
        for v, lab, c in ((fo, "our detector", "#c0504d"), (fa, "GCC overuse + our hold", "#b07d2b")):
            ok = np.isfinite(v)
            axs[1].scatter(fr[ok] + np.random.default_rng(0).uniform(-2, 2, ok.sum()), v[ok], s=4, alpha=0.25, color=c, label=lab)
        axs[1].set_xlabel("base RTT of the flow (ms, jittered)")
        axs[1].set_ylabel("median activation per flow (ms)")
        axs[1].set_ylim(0, 1500)
        axs[1].legend(fontsize=6.5)
        axs[1].grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(OUT / "rtt-latency.png", dpi=150)
    except Exception as ex:  # noqa: BLE001
        print("no figure:", ex)
    print("\n".join(L))


if __name__ == "__main__":
    main()
