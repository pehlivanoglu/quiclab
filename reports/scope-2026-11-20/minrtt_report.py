#!/usr/bin/env python3
"""Min-RTT alignment report (user 2026-11-20): reproduction check and the causal what-if, old (whole-run) next to new
(running). Reads factor/rows.jsonl (whole-run), minrtt/repro-rows.jsonl, minrtt/causal-rows.jsonl.

    minrtt_report.py   -> minrtt-effect.md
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
from single_leaf import agg, run_series  # noqa: E402

CANDS = ("NPR-B", "NPR-A", "SETS-v1.1")


def per_run(r):
    ser, kind, same = run_series(r)
    out = {}
    for name in CANDS:
        s = ser[name]
        P = sum((x[0] for x in s), np.zeros(5))
        Fs = [x[1] for x in s if x[1] is not None]
        out[name] = {"P": P, "same": same * len(s), "Fsum": float(sum(Fs)), "nF": len(Fs), "reads": len(s)}
    return out, kind


def main():
    old = {json.loads(x)["run"]: json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines()}
    rep = [json.loads(x) for x in (HERE / "minrtt" / "repro-rows.jsonl").read_text().splitlines() if x.strip()]
    new = [json.loads(x) for x in (HERE / "minrtt" / "causal-rows.jsonl").read_text().splitlines() if x.strip()]
    lost = {json.loads(x)["run"] for x in F.DIS.read_text().splitlines() if json.loads(x).get("early")}
    L = ["# Min-RTT alignment: reproduction and causal what-if (2026-11-21; POST-HOC; frozen readers unchanged)\n",
         f"Client disconnects (standing rule): {len({r['run'] for r in new + rep} & lost)} of "
         f"{len({r['run'] for r in new + rep})} runs had a client whose connection ended early.\n",
         "Few-runs notice: 54-run sample (one seed per cell); per-cell comparisons rest on one run.\n",
         "Alignment: \"whole-run\" = the flow's minimum RTT over the whole run (every table to date; "
         "GROUPING_MINRTT=whole-run); \"running\" = the running minimum at each onset's alarm time (causal; SETS through "
         "the adapter's per-onset meta records, NPR through the what-if wrapper in minrtt_effect.py).\n"]
    L.append("## 1. Reproduction (GROUPING_MINRTT=whole-run)\n")
    L.append("| run | fields compared | differing fields |")
    L.append("|---|---|---|")
    for n in rep:
        o = old[n["run"]]
        keys = (set(o) | set(n)) - {"minrtt"}
        diff = sorted(k for k in keys if o.get(k) != n.get(k))
        L.append(f"| {n['run']} | {len(keys)} | {', '.join(diff) or 'none (identical)'} |")
    L.append("")

    # yardstick: per cell, |r1 - r2| of the old rows
    cell_runs = defaultdict(list)
    for r in old.values():
        if "error" not in r:
            cell_runs[r["run"].rsplit("-r", 1)[0]].append(r)
    rows, flags = [], []
    for n in new:
        if "error" in n:
            continue
        o = old[n["run"]]
        a, kind = per_run(o)
        b, _ = per_run(n)
        cell = n["run"].rsplit("-r", 1)[0]
        others = [x for x in cell_runs[cell] if x["run"] != n["run"]]
        yard = {}
        if others:
            y = min(others, key=lambda x: x["rep"])
            c, _ = per_run(y)
            for name in CANDS:
                ma, mc = agg([a[name]]), agg([c[name]])
                yard[name] = {k: abs(ma[k] - mc[k]) for k in ma}
        ev_old = {k: len(o["events"][k]) for k in ("E1-0.5", "E0")}
        ev_new = {k: len(n["events"][k]) for k in ("E1-0.5", "E0")}
        rec = {"run": n["run"], "kind": kind, "old": a, "new": b, "yard": yard, "ev_old": ev_old, "ev_new": ev_new,
               "shift": n.get("onset_shift", {})}
        rows.append(rec)
        for name in CANDS:
            ma, mb = agg([a[name]]), agg([b[name]])
            for k, lab in (("P", "pair P"), ("R", "recall"), ("F", "leaf F1"), ("FS", "false-split rate")):
                d = mb[k] - ma[k]
                yd = yard.get(name, {}).get(k)
                if np.isfinite(d) and abs(d) > 1e-9 and yd is not None and np.isfinite(yd) and abs(d) > yd:
                    flags.append((n["run"], name, lab, ma[k], mb[k], yd))

    L.append("## 2. Causal what-if, pooled (old = whole-run, new = running)\n")
    for kind in ("multi-leaf", "single leaf"):
        K = [r for r in rows if r["kind"] == kind]
        L.append(f"### {kind} runs ({len(K)})\n")
        if kind == "multi-leaf":
            L.append("| candidate | pair P old / new | recall old / new | leaf F1 old / new | false-split rate old / new |")
        else:
            L.append("| candidate | false-split rate old / new | runs with a false split old / new | pair P old / new |")
        L.append("|---" * 5 + "|" if kind == "multi-leaf" else "|---" * 4 + "|")
        for name in CANDS:
            ma = agg([r["old"][name] for r in K])
            mb = agg([r["new"][name] for r in K])
            f = lambda m, k: "-" if not np.isfinite(m[k]) else f"{m[k]:.3f}"  # noqa: E731
            if kind == "multi-leaf":
                L.append(f"| {name} | {f(ma, 'P')} / {f(mb, 'P')} | {f(ma, 'R')} / {f(mb, 'R')} | {f(ma, 'F')} / "
                         f"{f(mb, 'F')} | {f(ma, 'FS')} / {f(mb, 'FS')} |")
            else:
                wo = sum(1 for r in K if r["old"][name]["P"][2] > 0)
                wn = sum(1 for r in K if r["new"][name]["P"][2] > 0)
                L.append(f"| {name} | {f(ma, 'FS')} / {f(mb, 'FS')} | {wo} / {wn} | {f(ma, 'P')} / {f(mb, 'P')} |")
        L.append("")
    L.append("## 3. Events and onset shifts\n")
    sh = [r["shift"] for r in rows if r["shift"]]
    tot = sum(x["n"] for x in sh)
    mv = sum(x["moved"] for x in sh)
    L.append(f"Onsets: {tot}; moved by the causal alignment: {mv} ({mv / tot if tot else 0:.2f}); largest shift "
             f"{max((x['max_ms'] for x in sh), default=0):.3f} ms; p50 of the moved onsets per run (median over runs) "
             f"{np.median([x['p50_ms_moved'] for x in sh if x['moved']]) if mv else 0:.4f} ms.\n")
    ch = [r for r in rows if r["ev_old"] != r["ev_new"]]
    L.append(f"Runs whose event counts change: {len(ch)} of {len(rows)}"
             + (": " + "; ".join(f"{r['run']} E1-0.5 {r['ev_old']['E1-0.5']} -> {r['ev_new']['E1-0.5']}, "
                                 f"E0 {r['ev_old']['E0']} -> {r['ev_new']['E0']}" for r in ch) if ch else "") + ".\n")
    L.append("## 4. Per-run changes larger than the seed-to-seed difference of the same cell\n")
    L.append("Yardstick: |old r_k - old r_j| of the same cell (the run's other lowest seed), same metric and candidate.\n")
    if flags:
        L.append("| run | candidate | metric | old | new | seed-to-seed difference |")
        L.append("|---|---|---|---|---|---|")
        for f_ in flags:
            L.append(f"| {f_[0]} | {f_[1]} | {f_[2]} | {f_[3]:.3f} | {f_[4]:.3f} | {f_[5]:.3f} |")
    else:
        L.append("None.")
    L.append("")
    L.append("## 5. Per run (multi-leaf: pair P, single-leaf: false-split rate; old / new)\n")
    L.append("| run | kind | NPR-B | NPR-A | SETS-v1.1 | events E1-0.5 / E0 old -> new | onsets moved (max ms) |")
    L.append("|---|---|---|---|---|---|---|")
    for r in sorted(rows, key=lambda r: (r["kind"], r["run"])):
        k = "P" if r["kind"] == "multi-leaf" else "FS"
        cells = []
        for name in CANDS:
            a, b = agg([r["old"][name]])[k], agg([r["new"][name]])[k]
            cells.append("-" if not np.isfinite(a) else f"{a:.3f} / {b:.3f}")
        s = r["shift"]
        L.append(f"| {r['run']} | {r['kind']} | " + " | ".join(cells) + f" | {r['ev_old']['E1-0.5']} / {r['ev_old']['E0']}"
                 f" -> {r['ev_new']['E1-0.5']} / {r['ev_new']['E0']} | {s.get('moved', '-')} of {s.get('n', '-')} "
                 f"({s.get('max_ms', 0):.3f}) |")
    L.append("")
    (HERE / "minrtt-effect.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:60]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
