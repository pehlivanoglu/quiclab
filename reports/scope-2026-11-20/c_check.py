#!/usr/bin/env python3
"""Quick check C (user 2026-11-20, POST-HOC): in hconc f025 / f050 (and f000 / f100, sbnsb nsb for reference), is
NPR-B's lower pair P at joint episodes caused by an earlier accepted split being undone at that read? From the
existing factor rows only (factor/rows.jsonl: the frozen-equal read trace of NPR-B / NPR-A per event, explain.py);
NPR is not re-run.

    c_check.py   -> c-check.md, c-figs/*.png

Per read (E1-0.5 event with ones): the root test's log E and whether it was accepted (root = the two-leaf split here);
"separated" = both leaves are groups of their own at that read. An "undone" read = separated at the previous read and
not at this one. Each read is labelled by the episode it falls in (factor_report.episodes: one leaf / all leaves) or
"between".
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import factor_report as F  # noqa: E402

CELLS = ("-N4-hconc-f000-", "-N4-hconc-f025-", "-N4-hconc-f050-", "-N4-hconc-f100-", "-L9-sbnsb-nsb-")
READERS = ("NPR-B", "NPR-A")


def separated(groups, leaves):
    """groups = leaf mixes of the read; True if every leaf is a group holding exactly its members."""
    for n, s in leaves.items():
        if not any(g.get(n, 0) == len(s) and sum(g.values()) == len(s) for g in groups):
            return False
    return True


def main():
    R = [json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and any(c in r["run"] for c in CELLS)]
    L = ["# Quick check C: are joint-episode reads lower because an earlier split is undone? (POST-HOC; existing "
         "traces, NPR not re-run)\n"]
    L.append(f"Runs: {len(R)} (all seeds of the listed cells; few runs: 3 per cell). Client disconnects: none of these "
             "runs is in the disconnect list.\n")
    L.append(__doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n")
    L.append("| cell | reader | runs | reads (one leaf / all leaves / between) | separated share at one-leaf reads | "
             "at joint reads | undone reads (at joint / one-leaf / between) | re-separated later (of undone) | root "
             "log E p50 at one-leaf / joint reads | log E step p50 into a joint read / into a one-leaf read |")
    L.append("|---" * 10 + "|")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    (HERE / "c-figs").mkdir(exist_ok=True)
    by = defaultdict(list)
    for r in R:
        by[F.cell_of(r["run"])].append(r)
    for cell, X in sorted(by.items()):
        for name in READERS:
            cnt, sep, und, rese, le, step = Counter(), defaultdict(list), Counter(), [0, 0], defaultdict(list), \
                defaultdict(list)
            for r in X:
                leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
                eps = F.episodes(r["stim"], r["truth"])
                ev = r["events"]["E1-0.5"]
                tr = r["readers"][name]["trace"]
                prev_s, prev_le = None, None
                states = []
                for e, t in zip(ev, tr):
                    k = next((i for i, x in enumerate(eps) if x["start"] <= e["t0"] <= x["end"]), None)
                    lab = "between" if k is None else ("joint" if eps[k]["n_on"] >= 2 else "one")
                    s = separated(t["groups"], leaves)
                    lg = t["tests"][0]["logE"] if t["tests"] else None
                    cnt[lab] += 1
                    sep[lab].append(s)
                    if lg is not None:
                        le[lab].append(lg)
                        if prev_le is not None:
                            step[lab].append(lg - prev_le)
                    if prev_s and not s:
                        und[lab] += 1
                    states.append(s)
                    prev_s, prev_le = s, (lg if lg is not None else prev_le)
                for i in range(1, len(states)):
                    if states[i - 1] and not states[i]:
                        rese[1] += 1
                        rese[0] += any(states[i + 1:])
                if name == "NPR-B":
                    fig, ax = plt.subplots(figsize=(8, 2.4))
                    xs = list(range(1, len(tr) + 1))
                    ys = [t["tests"][0]["logE"] if t["tests"] else np.nan for t in tr]
                    labs = []
                    for e in ev[:len(tr)]:
                        k = next((i for i, x in enumerate(eps) if x["start"] <= e["t0"] <= x["end"]), None)
                        labs.append("between" if k is None else ("joint" if eps[k]["n_on"] >= 2 else "one"))
                    ax.plot(xs, ys, color="#52514e", lw=1)
                    for lab, col, mk in (("one", "#2a78d6", "o"), ("joint", "#eb6834", "s"),
                                         ("between", "#d6d5cf", "^")):
                        ii = [i for i, l in enumerate(labs) if l == lab]
                        ax.scatter([xs[i] for i in ii], [ys[i] for i in ii], color=col, s=14, marker=mk, label=lab,
                                   zorder=3)
                    thr = next((t["tests"][0]["thr_logE"] for t in tr if t["tests"]), 3.0)
                    ax.axhline(thr, color="#0b0b0b", lw=1, ls="--")
                    ax.set_xlabel("read (event)")
                    ax.set_ylabel("root log E")
                    ax.set_title(f"{r['run']} NPR-B root split log E (dashed: threshold)", fontsize=8)
                    ax.legend(frameon=False, fontsize=7, ncol=3)
                    ax.spines[["top", "right"]].set_visible(False)
                    fig.tight_layout()
                    fig.savefig(HERE / "c-figs" / f"logE-{r['run']}.png", dpi=130, facecolor="#fcfcfb")
                    plt.close(fig)
            med = lambda v: f"{np.median(v):.2f}" if v else "-"   # noqa: E731
            L.append(f"| {cell} | {name} | {len(X)} | {cnt['one']} / {cnt['joint']} / {cnt['between']} | "
                     f"{np.mean(sep['one']) if sep['one'] else float('nan'):.2f} | "
                     f"{np.mean(sep['joint']) if sep['joint'] else float('nan'):.2f} | "
                     f"{und['joint']} / {und['one']} / {und['between']} | {rese[0]} of {rese[1]} | "
                     f"{med(le['one'])} / {med(le['joint'])} | {med(step['joint'])} / {med(step['one'])} |")
    L.append("")
    L.append("Plots: c-figs/logE-<run>.png (NPR-B root log E per read, coloured by episode type).\n")
    (HERE / "c-check.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
