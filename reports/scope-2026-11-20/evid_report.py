#!/usr/bin/env python3
"""Report of the in-episode evidence measurement (evid.py rows). DEVELOPMENT on validation runs, POST-HOC; seed r1
only; measurement, no method. Every constant is a sweep; tables give the result as a function of it.

    evid_report.py   -> evid-report.md, evid-figs/*.png

Pooled match share of a pair class = sum(matched sub-events of a and of b) / sum(sub-events of a and of b) over the
pairs' alarm intersections. Separation = same-leaf share - different-leaf share.
Two bases: for each run the share of sub-events (rises + falls) present under one base and not under the other
(+-10 ms), by alarm span length. The FB cells (L1, L2) use the frozen base in the main tables when that share is
>= MATERIAL in spans >= 10 s (stated in the report; both bases are always shown in the base table).
Reference for "would sub-events alone suggest a split" (descriptive only, not a rule): per (base, tau, A, w), the
midpoint between the same-leaf and different-leaf pooled shares of the positive control (A4 hhier, leaf-only
pieces); a same-leaf pair of a single-leaf control below it is counted.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROWS = HERE / "evid" / "rows"
FIG = HERE / "evid-figs"
ROOT = HERE.parents[1]
DIS = ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl"
MATERIAL = 0.10                    # (proposed) share of differing sub-events in spans >= 10 s
BLUE, ORANGE, AQUA, YELLOW = "#2a78d6", "#eb6834", "#1baf7a", "#eda100"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"


def cls(r):
    n = r["run"]
    if "-hconc-f100-" in n or "-sbnsb-nsb-" in n or "-L1-" in n or "-L2-" in n:
        return "a: always together"
    if "-hconc-f025-" in n or "-hconc-f050-" in n:
        return "a: partly together"
    if "-hconc-f000-" in n:
        return "a: never together (par)"
    if r["group"] == "b" or "-sbnsb-sb-" in n:
        return "b: single leaf (control)"
    return "c: shared upstream (control)"


def f_(x, d=3):
    return "-" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x:.{d}f}"


def load():
    R = []
    for p in sorted(ROWS.glob("*.json")):
        if p.name.endswith(".error.json"):
            continue
        R.append(json.loads(p.read_text()))
    return R


def share(rows):
    na = sum(x[0] + x[1] for x in rows)
    m = sum(x[2] + x[3] for x in rows)
    return (m / na if na else None), na


def main():
    FIG.mkdir(exist_ok=True)
    R = load()
    C = R[0]["constants"]
    TAUS, AMPS, GAPS, WINS, DTS = C["TAUS"], C["AMPS"], C["GAPS"], C["WINS"], C["DTS"]
    lost = {json.loads(x)["run"] for x in DIS.read_text().splitlines() if x.strip() and json.loads(x).get("early")}
    L = ["# In-episode evidence measurement (DEVELOPMENT on validation runs, POST-HOC; seed r1 only; measurement, "
         "no method)\n", "@@FIRST@@\n"]
    lr = sorted({r["run"] for r in R} & lost)
    L.append(f"Client disconnects (standing rule): {len(lr)} of {len(R)} runs had a client whose connection ended "
             f"early: {lr or 'none'}.\n")
    L.append(f"Few-runs notice: one r1 run per cell and AQM ({len(R)} runs); every number is from 1-8 runs per class. "
             "No test; a description.\n")
    noal = [r["run"] for r in R if not any(r["spans"].values())]
    if noal:
        L.append(f"Runs with no alarm span at all (nothing to measure, the gate is the detector): {noal}.\n")
    L.append(__doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n")
    L.append("Constants (evid.py docstring): " + json.dumps(C) + "\n")

    # ---------------------------------------------------------------- base comparison
    L.append("## 0. Rolling 10 s base vs base frozen at alarm start\n")
    L.append("Share of sub-events (rises + falls) present under one base and not the other (+-10 ms), pooled over "
             "spans; columns: span length (s). Per (tau, A).\n")
    bins = ["0-2", "2-5", "5-10", "10-20", ">=20"]

    def lb(x):
        return bins[min(np.searchsorted([2, 5, 10, 20], x, side="right"), 4)]
    agg = defaultdict(lambda: np.zeros(4))
    spans_n = defaultdict(int)
    fbflag = {}
    for r in R:
        fb = "-L1-" in r["run"] or "-L2-" in r["run"]
        for c in r["counts"]:
            spans_n[("FB" if fb else "other", lb(c["len"]))] += 1
            for k, v in c["base_diff"].items():
                tau, amp, _ = k.split("|")
                agg[("FB" if fb else "other", lb(c["len"]), tau, amp)] += np.array(v)
    L.append("| cells | tau s | A ms | " + " | ".join(f"{b} (spans)" for b in bins) + " |")
    L.append("|---" * (3 + len(bins)) + "|")
    long_diff = []
    for grp in ("FB", "other"):
        for tau in TAUS:
            for amp in AMPS:
                cells = []
                for b in bins:
                    v = agg[(grp, b, str(tau), str(amp))]
                    tot = v[0] + v[1]
                    d = (v[2] + v[3]) / tot if tot else None
                    cells.append(f"{f_(d)} ({spans_n[(grp, b)]})")
                    if grp == "FB" and b in ("10-20", ">=20") and d is not None:
                        long_diff.append(d)
                L.append(f"| {grp} | {tau} | {amp} | " + " | ".join(cells) + " |")
    fb_frozen = bool(long_diff) and max(long_diff) >= MATERIAL
    L.append(f"\nFB spans >= 10 s: differing share {f_(min(long_diff) if long_diff else None)}-"
             f"{f_(max(long_diff) if long_diff else None)} over (tau, A). Criterion (proposed): >= {MATERIAL}. "
             f"Main tables use the **{'frozen' if fb_frozen else 'rolling'}** base for the FB cells and the rolling "
             "base elsewhere.\n")

    def base_of(r):
        return "frozen" if fb_frozen and ("-L1-" in r["run"] or "-L2-" in r["run"]) else "roll"

    # ---------------------------------------------------------------- 1. counts
    L.append("## 1. Sub-events per alarm-second (median over client spans; rises / falls / loss bursts)\n")
    L.append("Per class and AQM; rises at each (tau, A); loss bursts at each gap G. Spans of every length.\n")
    hdr = [f"rise {t}/{a}" for t in TAUS for a in AMPS] + [f"loss g{g}" for g in GAPS]
    L.append("| class | AQM | spans | span s p50 | " + " | ".join(hdr) + " |")
    L.append("|---" * (4 + len(hdr)) + "|")
    by = defaultdict(list)
    for r in R:
        for c in r["counts"]:
            by[(cls(r), r["aqm"])].append((r, c))
    for k in sorted(by):
        X = by[k]
        vals = []
        for t in TAUS:
            for a in AMPS:
                vals.append(np.median([c["n"][f"{base_of(r)}|{t}|{a}|rise"] / max(c["len"], 1e-9) for r, c in X]))
        for g in GAPS:
            vals.append(np.median([c["n"][f"loss|{g}"] / max(c["len"], 1e-9) for r, c in X]))
        L.append(f"| {k[0]} | {k[1]} | {len(X)} | {np.median([c['len'] for _, c in X]):.1f} | "
                 + " | ".join(f"{v:.2f}" for v in vals) + " |")
    L.append("")

    # ---------------------------------------------------------------- 2. co-occurrence
    def pooled(sel_run, sel_pair, kind_of, label="all|all"):
        """-> {w: (share, n)} pooled over runs/pairs; kind_of(r) -> key string."""
        out = {}
        for wi, w in enumerate(WINS):
            rows = []
            for r in R:
                if not sel_run(r):
                    continue
                k = kind_of(r)
                for p in r["pairs"]:
                    if sel_pair(r, p) and label in p["by"] and k in p["by"][label]:
                        rows.append(p["by"][label][k][wi])
            out[w] = share(rows)
        return out

    L.append("## 2. Co-occurrence: pooled match share, same leaf vs different leaf, against the window W\n")
    L.append("Each cell: same-leaf share / different-leaf share (separation). Rows: class x sub-event kind x (tau, A); "
             "columns: W (s). Sub-events counted (same / different) in the last column at the widest W.\n")
    classes = ["a: always together", "a: partly together", "a: never together (par)", "c: shared upstream (control)"]
    L.append("| class | kind | tau | A | " + " | ".join(f"W {w}" for w in WINS) + " | n same / diff |")
    L.append("|---" * (5 + len(WINS)) + "|")
    SEP = {}
    for cl in classes:
        for kind in ("rise", "fall"):
            for t in TAUS:
                for a in AMPS:
                    s = pooled(lambda r: cls(r) == cl, lambda r, p: p["same_leaf"],
                               lambda r: f"{base_of(r)}|{t}|{a}|{kind}")
                    d = pooled(lambda r: cls(r) == cl, lambda r, p: not p["same_leaf"],
                               lambda r: f"{base_of(r)}|{t}|{a}|{kind}")
                    SEP[(cl, kind, t, a)] = (s, d)
                    L.append(f"| {cl} | {kind} | {t} | {a} | " + " | ".join(
                        f"{f_(s[w][0], 2)} / {f_(d[w][0], 2)} ({'-' if s[w][0] is None or d[w][0] is None else f'{s[w][0] - d[w][0]:+.2f}'})"
                        for w in WINS) + f" | {s[WINS[-1]][1]} / {d[WINS[-1]][1]} |")
        for g in GAPS:
            s = pooled(lambda r: cls(r) == cl, lambda r, p: p["same_leaf"], lambda r: f"loss|{g}")
            d = pooled(lambda r: cls(r) == cl, lambda r, p: not p["same_leaf"], lambda r: f"loss|{g}")
            SEP[(cl, "loss", g, None)] = (s, d)
            L.append(f"| {cl} | loss | g {g} | - | " + " | ".join(
                f"{f_(s[w][0], 2)} / {f_(d[w][0], 2)}" for w in WINS) + f" | {s[WINS[-1]][1]} / {d[WINS[-1]][1]} |")
    L.append("")

    # figure: always-together and positive control, rises, small multiples over (tau, A)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 8, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
                         "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False})
    for cl in ("a: always together", "a: partly together", "c: shared upstream (control)"):
        fig, ax = plt.subplots(len(TAUS), len(AMPS), figsize=(9, 6.2), sharex=True, sharey=True)
        for i, t in enumerate(TAUS):
            for j, a in enumerate(AMPS):
                s, d = SEP[(cl, "rise", t, a)]
                x = [w * 1000 for w in WINS]
                axx = ax[i][j]
                axx.grid(True, color=GRID, lw=0.6)
                axx.plot(x, [s[w][0] if s[w][0] is not None else np.nan for w in WINS], color=BLUE, lw=2,
                         marker="o", ms=4, label="same leaf")
                axx.plot(x, [d[w][0] if d[w][0] is not None else np.nan for w in WINS], color=ORANGE, lw=2,
                         marker="s", ms=4, label="different leaf")
                axx.set_xscale("log")
                axx.set_ylim(0, 1)
                axx.set_title(f"tau {int(t * 1000)} ms, A {a:g} ms", color=INK, fontsize=8)
                if i == len(TAUS) - 1:
                    axx.set_xlabel("matching window W (ms)")
                if j == 0:
                    axx.set_ylabel("matched share (rises)")
        ax[0][0].legend(frameon=False, loc="lower right")
        fig.suptitle(f"{cl}: rises matched in the other client, same vs different leaf (r1, post-hoc)", color=INK)
        fig.tight_layout()
        fn = FIG / f"cooc-{cl.split(':')[1].strip().replace(' ', '-').replace('(', '').replace(')', '')}.png"
        fig.savefig(fn, dpi=130, facecolor="#fcfcfb")
        plt.close(fig)
        L.append(f"![{cl}]({fn.relative_to(HERE)})\n")

    # hconc by concurrency fraction; positive control by piece label
    L.append("### 2b. hconc by concurrency fraction and A4 by stimulus piece (rises; same / different leaf share)\n")
    L.append("| subset | tau | A | " + " | ".join(f"W {w}" for w in WINS) + " |")
    L.append("|---" * (3 + len(WINS)) + "|")
    subsets = [(f"hconc {f}", lambda r, f=f: f"-hconc-{f}-" in r["run"], "all|all") for f in ("f000", "f025", "f050",
                                                                                              "f100")]
    subsets += [("sbnsb nsb", lambda r: "-sbnsb-nsb-" in r["run"], "all|all")]
    for lab in ("upstream", "leaf"):
        subsets.append((f"A4 hhier, {lab} pieces", lambda r: "-A4-hhier-" in r["run"], lab))
    for name, sel, lab in subsets:
        for t in (TAUS[1],) if False else TAUS:
            for a in AMPS:
                def agg_lab(same):
                    out = {}
                    for wi, w in enumerate(WINS):
                        rows = []
                        for r in R:
                            if not sel(r):
                                continue
                            k = f"{base_of(r)}|{t}|{a}|rise"
                            for p in r["pairs"]:
                                if p["same_leaf"] != same:
                                    continue
                                for key, res in p["by"].items():
                                    if (lab == "all|all" and key == "all|all") or (lab != "all|all" and
                                                                                    key.split("|")[0] == lab):
                                        rows.append(res[k][wi])
                        out[w] = share(rows)
                    return out
                s, d = agg_lab(True), agg_lab(False)
                if name.startswith("A4"):
                    SEP[("A4", lab, t, a)] = (s, d)
                L.append(f"| {name} | {t} | {a} | " + " | ".join(f"{f_(s[w][0], 2)} / {f_(d[w][0], 2)}" for w in WINS)
                         + " |")
    L.append("")

    # matched-time spread
    L.append("### 2c. Spread of matched sub-event times |dt| p50 (ms), rises, W = 200 ms (median over pairs)\n")
    L.append("| class | tau | A | same leaf | different leaf |")
    L.append("|---|---|---|---|---|")
    for cl in classes + ["b: single leaf (control)"]:
        for t in TAUS:
            for a in AMPS:
                v = {True: [], False: []}
                for r in R:
                    if cls(r) != cl:
                        continue
                    for p in r["pairs"]:
                        x = p["by"]["all|all"][f"{base_of(r)}|{t}|{a}|rise"][-1]
                        if x[4] is not None:
                            v[p["same_leaf"]].append(x[4] * 1000)
                L.append(f"| {cl} | {t} | {a} | {f_(np.median(v[True]) if v[True] else None, 1)} | "
                         f"{f_(np.median(v[False]) if v[False] else None, 1)} |")
    L.append("")

    # ---------------------------------------------------------------- 3. persistent differences
    L.append("## 3. Persistent-difference risk (same-leaf pairs only)\n")
    L.append("Pooled rise match share of same-leaf pairs split by rendition (same / different rate) and by base-delay "
             "difference (|base median a - b|: < 2 ms, 2-10 ms, >= 10 ms); all classes with a leaf of >= 2 clients.\n")
    L.append("| class | tau | A | W | same rate | different rate | dbase < 2 | 2-10 | >= 10 |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for cl in classes + ["b: single leaf (control)"]:
        for t in TAUS:
            for a in AMPS:
                for wi in (1, 2, 4):
                    g = defaultdict(list)
                    for r in R:
                        if cls(r) != cl:
                            continue
                        k = f"{base_of(r)}|{t}|{a}|rise"
                        for p in r["pairs"]:
                            if not p["same_leaf"]:
                                continue
                            x = p["by"]["all|all"][k][wi]
                            g["rate_same" if p["same_rate"] else "rate_diff"].append(x)
                            db = p["dbase_ms"]
                            if db is not None:
                                g["b0" if db < 2 else "b1" if db < 10 else "b2"].append(x)
                    L.append(f"| {cl} | {t} | {a} | {WINS[wi]} | " + " | ".join(
                        f"{f_(share(g[q])[0], 2)} ({len(g[q])})" for q in ("rate_same", "rate_diff", "b0", "b1", "b2"))
                        + " |")
    L.append("")
    L.append("### 3b. Single-leaf controls: same-leaf pairs below the positive-control midpoint (descriptive)\n")
    L.append("Midpoint = (same + different) / 2 of A4 hhier leaf-only pieces at the same (tau, A, W). Share of "
             "control pairs (per AQM) whose own rise match share is below it.\n")
    L.append("| AQM | tau | A | " + " | ".join(f"W {w}" for w in WINS) + " |")
    L.append("|---" * (3 + len(WINS)) + "|")
    ctl = [r for r in R if cls(r) == "b: single leaf (control)"]
    for aqm in sorted({r["aqm"] for r in ctl}):
        for t in TAUS:
            for a in AMPS:
                cells = []
                for wi, w in enumerate(WINS):
                    s, d = SEP[("A4", "leaf", t, a)]
                    if s[w][0] is None or d[w][0] is None:
                        cells.append("-")
                        continue
                    mid = (s[w][0] + d[w][0]) / 2
                    vals = []
                    for r in ctl:
                        if r["aqm"] != aqm:
                            continue
                        for p in r["pairs"]:
                            x = p["by"]["all|all"][f"roll|{t}|{a}|rise"][wi]
                            sh, n = share([x])
                            if n:
                                vals.append(sh < mid)
                    cells.append(f"{f_(np.mean(vals) if vals else None, 2)} ({len(vals)})")
                L.append(f"| {aqm} | {t} | {a} | " + " | ".join(cells) + " |")
    L.append("")

    # ---------------------------------------------------------------- 4. matrix view
    L.append("## 4. Matrix view (non-pairwise): client x sub-event columns per union alarm episode\n")
    L.append("Mean over episodes (weighted by columns) of: all-1 share, leaf-pure share (1 set = the non-NA members of "
             "one leaf, >= 2 clients), leaf-consistent share (1s inside one leaf), mixed share (1s in >= 2 leaves), "
             "single-client share; distinct patterns per column; mean Jaccard of nearby columns. Rises; base as "
             "above.\n")
    L.append("| class | AQM | tau | A | W | episodes | columns | all-1 | pure | consistent | mixed | single | patterns "
             "/ column | Jaccard |")
    L.append("|---" * 14 + "|")
    for cl in classes + ["b: single leaf (control)"]:
        for aqm in sorted({r["aqm"] for r in R if cls(r) == cl}):
            for t in TAUS:
                for a in AMPS:
                    for w in (WINS[1], WINS[2], WINS[4]):
                        acc = defaultdict(float)
                        ne, ncol = 0, 0
                        for r in R:
                            if cls(r) != cl or r["aqm"] != aqm:
                                continue
                            for ep in r["matrix"]:
                                st = ep["stats"].get(f"{base_of(r)}|{t}|{a}|{w}")
                                if not st or not st.get("cols"):
                                    continue
                                ne += 1
                                ncol += st["cols"]
                                for q in ("all1", "pure", "consistent", "mixed", "single"):
                                    acc[q] += st[q] * st["cols"]
                                acc["patterns"] += st["patterns"]
                                if st["jaccard"] is not None:
                                    acc["jac"] += st["jaccard"] * st["cols"]
                        if not ncol:
                            continue
                        L.append(f"| {cl} | {aqm} | {t} | {a} | {w} | {ne} | {ncol} | " + " | ".join(
                            f"{acc[q] / ncol:.2f}" for q in ("all1", "pure", "consistent", "mixed", "single"))
                            + f" | {acc['patterns'] / ncol:.2f} | {acc['jac'] / ncol:.2f} |")
    L.append("")
    # pictures
    from matplotlib.colors import ListedColormap
    for r in R:
        eps = [ep for ep in r["matrix"] if "example" in ep]
        if not eps:
            continue
        b = base_of(r)
        cols, cuts = [], []
        for ep in sorted(eps, key=lambda e: -len(e["example"].get(b, [])))[:3]:
            cols += ep["example"].get(b, [])
            cuts.append(len(cols))
        if not cols:
            continue
        M = np.array([[2 if v == "NA" else v for v in c[1]] for c in cols], dtype=float).T
        fig, ax = plt.subplots(figsize=(min(12, 2 + 0.06 * M.shape[1]), 0.25 * M.shape[0] + 1.2))
        ax.imshow(M, aspect="auto", interpolation="nearest",
                  cmap=ListedColormap(["#fcfcfb", BLUE, "#d6d5cf"]), vmin=0, vmax=2)
        order = r["order"]
        ax.set_yticks(range(len(order)))
        ax.set_yticklabels([f"{c} ({r['leaf_of'][c]})" for c in order], fontsize=7)
        for c_ in cuts[:-1]:
            ax.axvline(c_ - 0.5, color=INK, lw=1)
        prev = None
        for i, c in enumerate(order):
            if prev is not None and r["leaf_of"][c] != prev:
                ax.axhline(i - 0.5, color=ORANGE, lw=1.5)
            prev = r["leaf_of"][c]
        ax.set_xlabel(f"sub-event columns (rises, tau 50 ms, A 5 ms, W 20 ms; {b} base); 3 longest episodes; "
                      "blue = 1, white = 0, gray = NA", fontsize=7)
        ax.set_title(f"{r['run']}: client x sub-event (r1, post-hoc)", color=INK, fontsize=8)
        fig.tight_layout()
        fn = FIG / f"matrix-{r['run']}.png"
        fig.savefig(fn, dpi=130, facecolor="#fcfcfb")
        plt.close(fig)
        L.append(f"![matrix {r['run']}]({fn.relative_to(HERE)})\n")

    # ---------------------------------------------------------------- 5. curve view
    L.append("## 5. Curve view: correlation of the differenced queue-delay series (median over pairs)\n")
    L.append("| class | bin DT s | same leaf | different leaf | same leaf, same rate | same leaf, different rate | "
             "pairs same / diff |")
    L.append("|---|---|---|---|---|---|---|")
    for cl in classes + ["b: single leaf (control)"]:
        for dt in DTS:
            g = defaultdict(list)
            for r in R:
                if cls(r) != cl:
                    continue
                for p in r["pairs"]:
                    v = p["by"]["all|all"].get("curve", {}).get(str(dt))
                    if v is None:
                        continue
                    g["s" if p["same_leaf"] else "d"].append(v)
                    if p["same_leaf"]:
                        g["sr" if p["same_rate"] else "dr"].append(v)
            L.append(f"| {cl} | {dt} | " + " | ".join(f_(np.median(g[q]) if g[q] else None, 2) for q in
                                                      ("s", "d", "sr", "dr")) + f" | {len(g['s'])} / {len(g['d'])} |")
    L.append("")

    # ---------------------------------------------------------------- 6. router view
    L.append("## 6. Router view: per-leaf queue delay, correlation of the differenced series while both leaves' "
             "clients are in alarm\n")
    L.append("Per run: time with both leaves in alarm, pieces >= 1 s, correlation over all pieces, and the share of "
             "pieces with correlation >= 0.8 / 0.9 / 0.95, per bin DT.\n")
    L.append("| run | class | AQM | both-alarm s | pieces | " + " | ".join(
        f"DT {dt}: rho (share >= .8/.9/.95)" for dt in DTS) + " |")
    L.append("|---" * (5 + len(DTS)) + "|")
    for r in R:
        for row in r["router"]:
            cells = []
            for dt in DTS:
                pp = [x[2] for x in row["per_piece"][str(dt)] if x[2] is not None]
                cells.append(f"{f_(row['corr'][str(dt)], 2)} (" + "/".join(
                    f_(np.mean([v >= th for v in pp]) if pp else None, 2) for th in (0.8, 0.9, 0.95)) + ")")
            L.append(f"| {r['run']} | {cls(r)} | {r['aqm']} | {row['both_alarm_s']:.0f} | {row['pieces']} | "
                     + " | ".join(cells) + " |")
    L.append("")

    # ---------------------------------------------------------------- 7. by AQM
    L.append("## 7. By AQM: separation (same - different leaf rise match share) per run class and AQM\n")
    L.append("Range over (tau, A) at each W; fq_codel shown in its own rows.\n")
    L.append("| class | AQM | " + " | ".join(f"W {w}" for w in WINS) + " |")
    L.append("|---" * (2 + len(WINS)) + "|")
    for cl in classes:
        for aqm in sorted({r["aqm"] for r in R if cls(r) == cl}):
            cells = []
            for wi, w in enumerate(WINS):
                seps = []
                for t in TAUS:
                    for a in AMPS:
                        s = pooled(lambda r: cls(r) == cl and r["aqm"] == aqm, lambda r, p: p["same_leaf"],
                                   lambda r: f"{base_of(r)}|{t}|{a}|rise")[w][0]
                        d = pooled(lambda r: cls(r) == cl and r["aqm"] == aqm, lambda r, p: not p["same_leaf"],
                                   lambda r: f"{base_of(r)}|{t}|{a}|rise")[w][0]
                        if s is not None and d is not None:
                            seps.append(s - d)
                cells.append(f"{min(seps):+.2f} to {max(seps):+.2f}" if seps else "-")
            L.append(f"| {cl} | {aqm} | " + " | ".join(cells) + " |")
    L.append("")

    # episode length (separation by piece length, always-together and control c)
    L.append("### 7b. By piece length: separation (rises) for always-together and shared-upstream runs\n")
    L.append("| class | piece length s | tau | A | " + " | ".join(f"W {w}" for w in WINS) + " |")
    L.append("|---" * (4 + len(WINS)) + "|")
    for cl in ("a: always together", "a: partly together", "c: shared upstream (control)"):
        for ln in ("0-2", "2-5", "5-10", "10-20", ">=20"):
            for t in TAUS:
                for a in (AMPS[0], AMPS[1], AMPS[2]):
                    cells = []
                    for wi, w in enumerate(WINS):
                        rows = {True: [], False: []}
                        for r in R:
                            if cls(r) != cl:
                                continue
                            k = f"{base_of(r)}|{t}|{a}|rise"
                            for p in r["pairs"]:
                                for key, res in p["by"].items():
                                    if key != "all|all" and key.split("|")[1] == ln:
                                        rows[p["same_leaf"]].append(res[k][wi])
                        s, d = share(rows[True])[0], share(rows[False])[0]
                        cells.append("-" if s is None or d is None else f"{s - d:+.2f}")
                    if any(c != "-" for c in cells):
                        L.append(f"| {cl} | {ln} | {t} | {a} | " + " | ".join(cells) + " |")
    L.append("")
    fl = HERE / "evid-first.md"                  # first lines, written by hand after reading the numbers
    txt = "\n".join(L) + "\n"
    txt = txt.replace("@@FIRST@@", fl.read_text().strip() if fl.exists() else "(first lines pending)")
    (HERE / "evid-report.md").write_text(txt)
    print(f"written: {len(L)} lines; FB base: {'frozen' if fb_frozen else 'rolling'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
