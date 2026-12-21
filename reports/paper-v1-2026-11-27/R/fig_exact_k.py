#!/usr/bin/env python3
"""Figure: share of exact groups against the number of own events k, mean over configurations (way A), four lines
(ours, DCW, Hayes et al., RFC 8382). Reads R/cfg.csv: exact_k<k>_A = exact leaves / leaves with >= k own events in the
configuration (its repetitions pooled); exact_A = the same at each leaf's last own event ("last" point).

Two versions:
  a  every configuration with a leaf of >= k own events enters at k (the number entering printed under the axis);
  b  one fixed set: the configurations with a leaf of >= K own events, K = the largest k with >= MIN_CFG of them
     (MIN_CFG = 40 is the user's rule for the draft); the same set at every k <= K and at "last".
x axis: logarithmic in k + 2 (k = 1 ... 50): the first events stay readable and the tail does not crowd; "last" set
apart at the right end.
Single column, no title, colour + marker + line style per method (readable in grey).

    fig_exact_k.py [outdir]   -> <outdir>/fig/exact-k.pdf and .png (version a); --b also draws version b
"""
import csv
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
KS = (1, 2, 3, 5, 7, 10, 15, 20, 30)        # cut at 30 (user 2026-11-30); 40 and 50 left out
MIN_CFG = 40
X_LAST = 80.0
import numpy as np  # noqa: E402
# label in cfg.csv -> (legend, colour, line style, marker); colours of distinct lightness so the grey print holds
# ours black solid and RFC 8382 wine #882255 dotted as in the detection figures; DCW and Hayes from Paul Tol's palette,
# away from that figure's blue #0072B2 and orange #E69F00, lightness spread for grey print
STYLE = [("ours (grouping v2)", "Ours", "#000000", "-", "o"),
         ("DCW", "DCW", "#44AA99", "--", "s"),
         ("Hayes et al. (corrected)", "Hayes et al.", "#DDCC77", "-.", "^"),
         ("RFC 8382 SBD (corrected)", "RFC 8382", "#882255", ":", "D")]


def load():
    d = defaultdict(dict)
    with open(HERE / "cfg.csv") as fh:
        for r in csv.DictReader(fh):
            d[r["method"]][r["configuration"]] = r
    return d


def val(x):
    return None if x in ("", "None") else float(x)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return (sum(xs) / len(xs), len(xs)) if xs else (None, 0)


def series(d, method, cfgs_at):
    """cfgs_at(k) -> configurations entering at k (k = 'last' for the last own event)"""
    out = {}
    for k in KS:
        out[k] = mean(val(d[method][c][f"exact_k{k}_A"]) for c in cfgs_at(k))
    out["last"] = mean(val(d[method][c]["exact_A"]) for c in cfgs_at("last"))
    return out


def draw(d, cfgs_at, ks, path, png, note, counts=True):
    plt.rcParams.update({"font.size": 8, "pdf.fonttype": 42, "ps.fonttype": 42, "font.family": "serif",
                         "axes.linewidth": 0.6, "lines.linewidth": 1.2, "lines.markersize": 3.8})
    fig, ax = plt.subplots(figsize=(3.4, 2.5))
    for key, lab, col, ls, mk in STYLE:
        s = series(d, key, cfgs_at)
        ax.plot(ks, [s[k][0] for k in ks], color=col, linestyle=ls, marker=mk, label=lab, markeredgewidth=0.6)
        ax.plot([X_LAST], [s["last"][0]], color=col, marker=mk, linestyle="none", markeredgewidth=0.6)
    ax.set_xscale("function", functions=(lambda x: np.log(np.maximum(x, 1e-9) + 2), lambda y: np.exp(y) - 2))
    ticks = list(ks) + [X_LAST]
    n = {k: len(cfgs_at(k)) for k in ks}
    n["last"] = len(cfgs_at("last"))
    ax.set_xticks(ticks)
    if counts:
        ax.set_xticklabels([f"{k}\n{n[k]}" for k in ks] + [f"last\n{n['last']}"], fontsize=6.5)
    else:
        ax.set_xticklabels([str(k) for k in ks] + ["last"], fontsize=7)
    ax.minorticks_off()
    ax.set_xlim(0.7, X_LAST * 1.15)
    ax.axvline(np.exp((np.log(ks[-1] + 2) + np.log(X_LAST + 2)) / 2) - 2, color="0.75", linewidth=0.6, linestyle=(0, (2, 2)))
    ax.set_ylim(0, 1)
    ax.set_xlabel("Own events of the group", labelpad=2)
    ax.set_ylabel("Share of exact groups")
    ax.grid(True, axis="y", color="0.88", linewidth=0.5)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=4, frameon=False, fontsize=7, handlelength=2.4,
              columnspacing=1.0)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    if png:
        fig.savefig(png, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return {lab: {str(k): series(d, key, cfgs_at)[k] for k in list(ks) + ["last"]} for key, lab, *_ in STYLE}, n


def main():
    outdir = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    prev = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    d = load()
    ours = d["ours (grouping v2)"]
    has = {k: {c for c, r in ours.items() if int(r[f"leaves_k{k}"]) > 0} for k in KS}
    allc = set(ours)
    # a: every configuration with a leaf of >= k own events (the paper's version, user 2026-11-30)
    (outdir / "fig").mkdir(exist_ok=True)
    va, na = draw(d, lambda k: allc if k == "last" else has[k], KS, outdir / "fig" / "exact-k.pdf",
                  outdir / "fig" / "exact-k.png", "")
    if "--b" not in sys.argv:
        for lab, s in va.items():
            print(lab, " ".join(f"{k}={x[0]:.3f}({x[1]})" for k, x in s.items()))
        return
    # b: fixed set
    K = max((k for k in KS if len(has[k]) >= MIN_CFG), default=None)
    fixed = has[K]
    ksb = tuple(k for k in KS if k <= K)
    vb, nb = draw(d, lambda k: fixed, ksb, outdir / "fig-exact-k-b.pdf", prev and prev / "fig-exact-k-b.png",
                  f" (the same {len(fixed)} configurations)", counts=False)
    print(f"version b: K = {K}, fixed set of {len(fixed)} configurations")
    for name, v, n in (("a", va, na), ("b", vb, nb)):
        print(f"version {name}: entering " + ", ".join(f"{k}: {x}" for k, x in n.items()))
        for lab, s in v.items():
            print("  ", lab, " ".join(f"{k}={x[0]:.3f}" for k, x in s.items() if x[0] is not None))


if __name__ == "__main__":
    main()
