#!/usr/bin/env python3
"""Figures for the Results section (single column, no title in the plot, readable in grey). Reads only.

    rfig.py --out DIR [--pooled]
        DIR/fig/delay-cdf.pdf   a. CDF of the detection delay, four detectors (R/delays.csv, main list, video flows).
                                   Default: every configuration has total weight 1 (each episode weighted 1 / episodes of its
                                   configuration), matching way A. --pooled: every detected episode weight 1.
        DIR/fig/delay-fa.pdf    b. delay p50 against FA rule C per flow-hour, way A means: our detector as a line over
                                   n = 3 ... 12 (DIR/ra-curve.csv), the three baselines as points (DIR/rpool-config.csv).
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
NAMES = {"f6:n6": "Our detector", "D2-gcc": "GCC overuse", "D1-bw": "BBR bandwidth drop", "D4-rfc8382": "RFC 8382 test"}
# One colour per detector, spaced in lightness so that it stays distinguishable in grey (CIELAB L*: black 0, wine 32,
# blue 46, orange 71); line styles differ as well. Shared with the grouping figure where a method appears in both:
# ours = black, RFC 8382 = wine #882255.
STYLE = {"f6:n6": dict(color="#000000", ls="-", lw=1.4), "D2-gcc": dict(color="#0072B2", ls="--", lw=1.1),
         "D1-bw": dict(color="#E69F00", ls="-.", lw=1.2), "D4-rfc8382": dict(color="#882255", ls=":", lw=1.4)}
MARK = {"D2-gcc": "s", "D1-bw": "^", "D4-rfc8382": "D"}
W, H = 3.4, 2.3   # inches, one column


def setup():
    plt.rcParams.update({"font.size": 8, "axes.labelsize": 8, "legend.fontsize": 7, "xtick.labelsize": 7, "ytick.labelsize": 7,
                         "font.family": "serif", "pdf.fonttype": 42, "axes.linewidth": 0.6, "lines.markersize": 4})


def cell(run):
    return run.rsplit("-r", 1)[0]


def cdf(out, pooled):
    v = defaultdict(list)
    for r in csv.DictReader(open(HERE / "delays.csv")):
        if r["sub_ctrl"] == "True":
            continue
        v[r["detector"]].append((cell(r["run"]), float(r["delay_ms"])))
    fig, ax = plt.subplots(figsize=(W, H))
    for d in ("f6:n6", "D2-gcc", "D1-bw", "D4-rfc8382"):
        x = np.array([t for _c, t in v[d]])
        cnt = defaultdict(int)
        for c, _t in v[d]:
            cnt[c] += 1
        w = np.ones(len(x)) if pooled else np.array([1.0 / cnt[c] for c, _t in v[d]])
        o = np.argsort(x)
        y = np.cumsum(w[o]) / w.sum()
        ax.step(x[o] / 1000, y, where="post", label=NAMES[d], **STYLE[d])
    ax.set_xlim(0, 2.0)
    ax.set_ylim(0, 1.0)
    ax.set_xlabel("Detection delay (s)")
    ax.set_ylabel("Share of detected episodes" if pooled else "Share of detected episodes\n(configurations weighted equally)")
    ax.grid(True, color="0.85", lw=0.4)
    ax.legend(loc="lower right", frameon=False)
    fig.tight_layout(pad=0.3)
    p = out / "fig" / ("delay-cdf-pooled.pdf" if pooled else "delay-cdf.pdf")
    fig.savefig(p)
    print("wrote", p)


def delay_fa(out):
    cp = out / "ra-curve.csv"
    if not cp.exists():
        print("skip b: no", cp)
        return
    cur = [r for r in csv.DictReader(open(cp))]
    base = defaultdict(lambda: defaultdict(list))
    for r in csv.DictReader(open(out / "rpool-config.csv")):
        if r["flows"].startswith("without") and r["detector"] in MARK:
            for k in ("A_D50", "A_FA_C"):
                if r[k] not in ("", "None"):
                    base[r["detector"]][k].append(float(r[k]))
    fig, ax = plt.subplots(figsize=(W, H))
    x = [float(r["FA_C"]) for r in cur]
    y = [1000 * float(r["D50"]) for r in cur]
    ax.plot(x, y, marker="o", color="0.0", lw=1.2, ms=3, label="Our detector, n = 3 … 12")
    for r, xi, yi in zip(cur, x, y):
        if r["n"] in ("3", "6", "12"):
            ax.annotate(f"n = {r['n']}", (xi, yi), textcoords="offset points", xytext=(-30, 4) if r["n"] == "3" else (4, 3), fontsize=6.5)
    nos = defaultdict(list)
    for r in csv.DictReader(open(out / "rpool-config.csv")):
        if r["flows"].startswith("without") and r["detector"] == "f6:n6" and "-sjoin-" not in r["configuration"] and "-hjoin-" not in r["configuration"]:
            for k in ("A_D50", "A_FA_C"):
                if r[k] not in ("", "None"):
                    nos[k].append(float(r[k]))
    ax.plot([np.mean(nos["A_FA_C"])], [1000 * np.mean(nos["A_D50"])], marker="o", ls="none", color="#000000", mfc="white", mew=1.0, ms=5,
            label="Our detector, n = 6, without slow rise")
    for d, mk in MARK.items():
        b = base[d]
        ax.plot([np.mean(b["A_FA_C"])], [1000 * np.mean(b["A_D50"])], marker=mk, ls="none", color=STYLE[d]["color"], mfc="white",
                mew=1.0, label=NAMES[d])
    ax.set_xscale("log")
    ax.set_xlabel("False alarms per flow-hour (rule C)")
    ax.set_ylabel("Detection delay p50 (ms)")
    ax.grid(True, which="both", color="0.88", lw=0.4)
    ax.legend(loc="upper right", frameon=False)
    fig.tight_layout(pad=0.3)
    p = out / "fig" / "delay-fa.pdf"
    fig.savefig(p)
    print("wrote", p)


if __name__ == "__main__":
    a = sys.argv[1:]
    out = Path(a[a.index("--out") + 1]).resolve()
    assert not str(out).startswith(("/tmp", str(HERE.parents[2].resolve()))), "output must be outside /tmp and quiclab"
    (out / "fig").mkdir(parents=True, exist_ok=True)
    setup()
    cdf(out, "--pooled" in a)
    delay_fa(out)
