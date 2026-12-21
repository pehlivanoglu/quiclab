#!/usr/bin/env python3
"""Part B3 (user 2026-11-20, POST-HOC): pair P and leaf F1 against the concurrency fraction (N4 hconc f000 / f025 /
f050 / f100; L9 sbnsb sb vs nsb), NPR-B, NPR-A and SETS-v1.1; one-leaf and joint reads apart; reads before the
candidate's first accepted split apart from the reads after it; seeds side by side. From factor/rows.jsonl and
factor-episodes.jsonl (no re-run).

    conc_fig.py   -> conc-fig.md, conc-figs/conc.png

First accepted split: NPR-B / NPR-A, the first read whose root test is accepted (read trace); SETS-v1.1, the first read
with two or more groups (its own E0 events; a4.py first_split). The trigger is the episode type of that read (one
leaf: which leaf; joint; between episodes). Read = an event of the candidate's basis; pair P over summed pair counts,
leaf F1 the mean over reads (frozen Score rule, per-event values of factor_report).
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import factor_report as F  # noqa: E402

CANDS = ("NPR-B", "NPR-A", "SETS-v1.1")
XS = [("hconc f000", "-N4-hconc-f000-"), ("hconc f025", "-N4-hconc-f025-"), ("hconc f050", "-N4-hconc-f050-"),
      ("hconc f100", "-N4-hconc-f100-"), ("sbnsb sb", "-L9-sbnsb-sb-"), ("sbnsb nsb", "-L9-sbnsb-nsb-")]
COL = {"NPR-B": "#2a78d6", "NPR-A": "#eb6834", "SETS-v1.1": "#1baf7a"}
MK = {1: "o", 2: "s", 3: "^"}


def main():
    R = [json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and any(k in r["run"] for _, k in XS)]
    rows = []                     # per run x cand x (phase, kind)
    trig = []
    for r in R:
        per, eps, leaves = F.run_events(r)
        for name in CANDS:
            c = r["cands"][name]
            if name.startswith("NPR"):
                tr = r["readers"][name]["trace"]
                first = next((t["i"] for t in tr if t["tests"] and t["tests"][0]["accepted"]), None)
            else:
                first = next((i + 1 for i, pe in enumerate(c["per_event"]) if pe["n_groups"] > 1), None)
            ev = per[name]
            g = defaultdict(lambda: [np.zeros(5), []])
            for i, x in enumerate(ev):
                ep = eps[x["ep"]] if x["ep"] is not None else None
                kind = "between" if ep is None else ("joint" if ep["n_on"] >= 2 and len(leaves) >= 2 else "one")
                phase = ("post" if len(leaves) < 2 else          # one leaf: no split to wait for
                         "pre" if first is None or i + 1 < first else "post")
                g[(phase, kind)][0] += x["P"]
                if x["F"] is not None:
                    g[(phase, kind)][1].append(x["F"])
            for k, (P, Fs) in g.items():
                rows.append({"run": r["run"], "rep": r["rep"], "cand": name, "phase": k[0], "kind": k[1],
                             "P": P.tolist(), "F": Fs, "n": len(Fs) or int(sum(P) > 0)})
            if first is not None:
                x = ev[first - 1]
                ep = eps[x["ep"]] if x["ep"] is not None else None
                what = ("between episodes" if ep is None else "joint (" + "+".join(ep["leaves_on"]) + ")"
                        if ep["n_on"] >= 2 else "one leaf (" + ep["leaves_on"][0] + ")")
            else:
                what = "never" if len(leaves) >= 2 else "n/a (one leaf)"
            trig.append({"run": r["run"], "cand": name, "first": first, "of": len(ev), "trigger": what,
                         "leaves": len(leaves)})
    L = ["# Concurrency fraction figure (B3) (POST-HOC; scope v3; few runs: 3 runs per cell, seeds r1-r3 side by "
         "side)\n", "Client disconnects: none of these runs is in the disconnect list.\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n"]
    L.append("## Pair P / leaf F1 per cell, candidate, read phase and kind (pooled over seeds; per seed below)\n")
    L.append("| cell | candidate | pre-split one-leaf | pre-split joint | post-split one-leaf | post-split joint | "
             "post-split between |")
    L.append("|---" * 7 + "|")

    def pool(sel):
        X = [x for x in rows if sel(x)]
        P = sum((np.array(x["P"]) for x in X), np.zeros(5))
        Fs = [f for x in X for f in x["F"]]
        pp = P[0] / (P[0] + P[1]) if P[0] + P[1] else None
        return pp, (float(np.mean(Fs)) if Fs else None), len(Fs)
    for lab, key in XS:
        for name in CANDS:
            cells = []
            for ph, kd in (("pre", "one"), ("pre", "joint"), ("post", "one"), ("post", "joint"), ("post", "between")):
                pp, ff, n = pool(lambda x: key in x["run"] and x["cand"] == name and x["phase"] == ph and x["kind"] == kd)
                cells.append("-" if not n else f"{F.f3(pp)} / {F.f3(ff)} ({n})")
            L.append(f"| {lab} | {name} | " + " | ".join(cells) + " |")
    L.append("")
    L.append("## Per seed: post-split joint and one-leaf reads, pair P / leaf F1 (reads)\n")
    L.append("| cell | candidate | r1 one / joint | r2 one / joint | r3 one / joint |")
    L.append("|---|---|---|---|---|")
    for lab, key in XS:
        for name in CANDS:
            cells = []
            for rep in (1, 2, 3):
                part = []
                for kd in ("one", "joint"):
                    pp, ff, n = pool(lambda x: key in x["run"] and x["rep"] == rep and x["cand"] == name
                                     and x["phase"] == "post" and x["kind"] == kd)
                    part.append("-" if not n else f"{F.f3(pp)}/{F.f3(ff)} ({n})")
                cells.append("; ".join(part))
            L.append(f"| {lab} | {name} | " + " | ".join(cells) + " |")
    L.append("")
    L.append("## Events until the first accepted split, and what triggered it\n")
    L.append("| run | candidate | first split at read (of reads) | trigger |")
    L.append("|---|---|---|---|")
    for t in sorted(trig, key=lambda t: (t["run"], CANDS.index(t["cand"]))):
        L.append(f"| {t['run']} | {t['cand']} | {t['first'] if t['first'] else '-'} ({t['of']}) | {t['trigger']} |")
    L.append("")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#52514e", "xtick.color": "#52514e", "ytick.color": "#52514e"})
    panels = [("post", "one", "after first split, one-leaf reads"), ("post", "joint", "after first split, joint reads"),
              ("pre", None, "before first split, all reads")]
    fig, ax = plt.subplots(2, 3, figsize=(10, 5.6), sharey="row", sharex=True)
    for j, (ph, kd, title) in enumerate(panels):
        for i, (metric, mi) in enumerate((("pair P", 0), ("leaf F1", 1))):
            a = ax[i][j]
            a.grid(True, color="#e4e3df", lw=0.6)
            for ci, name in enumerate(CANDS):
                xs, ys = [], []
                for xi, (lab, key) in enumerate(XS):
                    pv = pool(lambda x: key in x["run"] and x["cand"] == name and x["phase"] == ph
                              and (kd is None or x["kind"] == kd))
                    xs.append(xi + (ci - 1) * 0.12)
                    ys.append(pv[mi] if pv[2] else np.nan)
                    for rep in (1, 2, 3):
                        sv = pool(lambda x: key in x["run"] and x["rep"] == rep and x["cand"] == name
                                  and x["phase"] == ph and (kd is None or x["kind"] == kd))
                        if sv[2] and sv[mi] is not None:
                            a.scatter(xi + (ci - 1) * 0.12, sv[mi], s=14, marker=MK[rep], facecolor="none",
                                      edgecolor=COL[name], lw=1, zorder=3)
                a.plot(xs[:4], ys[:4], color=COL[name], lw=2, label=name if (i, j) == (0, 0) else None)
                a.scatter(xs[4:], ys[4:], color=COL[name], s=22, zorder=4)
            a.set_ylim(0, 1.05)
            if i == 0:
                a.set_title(title, fontsize=8)
            if j == 0:
                a.set_ylabel(metric)
            a.axvline(3.5, color="#52514e", lw=0.8)
            a.set_xticks(range(len(XS)))
            a.set_xticklabels([x[0].replace("hconc ", "").replace("sbnsb ", "") for x in XS], rotation=0)
    ax[0][0].legend(frameon=False, fontsize=7, loc="lower left")
    fig.suptitle("hconc concurrency fraction (f000-f100) and sbnsb sb / nsb; lines = pooled, hollow markers = seeds "
                 "r1 o, r2 s, r3 ^ (post-hoc)", fontsize=8)
    fig.tight_layout()
    (HERE / "conc-figs").mkdir(exist_ok=True)
    fig.savefig(HERE / "conc-figs" / "conc.png", dpi=140, facecolor="#fcfcfb")
    L.append("![concurrency](conc-figs/conc.png)\n")
    (HERE / "conc-fig.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:40]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
