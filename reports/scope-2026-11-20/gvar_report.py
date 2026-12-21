#!/usr/bin/env python3
"""Grouping on variant onsets: tables for item 9 (sym-cap) and item 10 (F). POST-HOC what-if; frozen readers.

    gvar_report.py symcap   -> symcap-grouping.md   (reference: factor/rows.jsonl, whole-run alignment)
    gvar_report.py F        -> F-grouping.md        (reference: minrtt/causal-rows.jsonl, running-minimum alignment)

Per run the min-RTT report's scoring (single_leaf.run_series + agg: pair P, recall, leaf F1, false-split rate) for
NPR-B, NPR-A and SETS-v1.1 plus the trivial baselines of the same reads (all in one / all alone / random); multi-leaf
and single-leaf runs apart (standing table format); runs without a truth leaf listed apart.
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
TRIV = ("all in one", "all alone", "random")


def load(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()]


def per_run(r):
    ser, kind, same = run_series(r)
    out = {}
    for name in CANDS + TRIV:
        s = ser.get(name, [])
        P = sum((x[0] for x in s), np.zeros(5))
        Fs = [x[1] for x in s if x[1] is not None]
        out[name] = {"P": P, "same": same * len(s), "Fsum": float(sum(Fs)), "nF": len(Fs), "reads": len(s)}
    return out, kind


def f(m, k):
    return "-" if not np.isfinite(m[k]) else f"{m[k]:.3f}"


def table(groups, labels):
    """groups: {label: [per_run outputs (dict, kind)]} in display order"""
    L = []
    for kind in ("multi-leaf", "single leaf"):
        L.append(f"### {kind} runs\n")
        if kind == "multi-leaf":
            L.append("| onsets | runs | candidate | pair P | recall | leaf F1 | false-split rate | reads |")
        else:
            L.append("| onsets | runs | candidate | false-split rate | runs with a false split | pair P | reads |")
        L.append("|---" * (8 if kind == "multi-leaf" else 7) + "|")
        for lab in labels:
            K = [x for x, k in groups[lab] if k == kind]
            if not K:
                continue
            for name in CANDS + (TRIV if lab == labels[0] else ()):
                m = agg([x[name] for x in K])
                rd = sum(x[name]["reads"] for x in K)
                if kind == "multi-leaf":
                    L.append(f"| {lab} | {len(K)} | {name} | {f(m, 'P')} | {f(m, 'R')} | {f(m, 'F')} | {f(m, 'FS')} | {rd} |")
                else:
                    w = sum(1 for x in K if x[name]["P"][2] > 0)
                    L.append(f"| {lab} | {len(K)} | {name} | {f(m, 'FS')} | {w} | {f(m, 'P')} | {rd} |")
        L.append("")
    return L


def events(rows):
    return {r["run"]: {k: len(r["events"][k]) for k in ("E1-0.5", "E0")} for r in rows if "error" not in r}


def main(mode):
    lost = {json.loads(x)["run"] for x in F.DIS.read_text().splitlines() if json.loads(x).get("early")}
    if mode == "symcap":
        new = [r for r in load(HERE / "gvar" / "symcap-rows.jsonl") if "error" not in r]
        ref = {r["run"]: r for r in load(HERE / "factor" / "rows.jsonl") if "error" not in r}
        names = [r["run"] for r in new if r["run"] in ref]
        groups = {"frozen": [per_run(ref[n]) for n in names], "sym-cap": [per_run(r) for r in new if r["run"] in ref]}
        evr, evn = events([ref[n] for n in names]), events(new)
        L = ["# Item 9: grouping on sym-cap alarms (2026-11-21; POST-HOC what-if; frozen readers)\n",
             f"Runs: {len(names)} in-scope validation runs (factor list, main + robustness, status in). Alignment: "
             "whole-run minimum RTT for both rows (GROUPING_MINRTT=whole-run; frozen reference = factor/rows.jsonl). "
             f"Client disconnects: {len(set(names) & lost)} of {len(names)} runs had a client whose connection ended "
             "early" + (f" ({', '.join(sorted(set(names) & lost))})" if set(names) & lost else "") + ".\n",
             f"Errors: {sum(1 for r in load(HERE / 'gvar' / 'symcap-rows.jsonl') if 'error' in r)}.\n"]
        L += table(groups, ["frozen", "sym-cap"])
        ch = [(n, evr[n], evn[n]) for n in names if evr.get(n) != evn.get(n)]
        L.append(f"## Events (as grouping sees them)\n\nEvent counts E1-0.5 / E0 summed: frozen "
                 f"{sum(v['E1-0.5'] for v in evr.values())} / {sum(v['E0'] for v in evr.values())}, sym-cap "
                 f"{sum(evn[n]['E1-0.5'] for n in names)} / {sum(evn[n]['E0'] for n in names)}; runs whose counts "
                 f"change: {len(ch)} of {len(names)}.\n")
        stim = defaultdict(lambda: [0, 0, 0])
        for n in names:
            ns = len(ref[n].get("stim") or [])
            stim["all"][0] += ns
            stim["all"][1] += evr[n]["E1-0.5"]
            stim["all"][2] += evn[n]["E1-0.5"]
        a = stim["all"]
        L.append(f"Events per planned stimulus window (E1-0.5): frozen {a[1] / a[0]:.2f}, sym-cap {a[2] / a[0]:.2f} "
                 f"({a[0]} windows).\n" if a[0] else "")
        out = HERE / "symcap-grouping.md"
    else:
        new = [r for r in load(HERE / "gvar" / "F-rows.jsonl") if "error" not in r]
        ref = {r["run"]: r for r in load(HERE / "minrtt" / "causal-rows.jsonl") if "error" not in r}
        by = defaultdict(list)
        for r in new:
            by[r["gvar"]].append(r)
        groups = {"frozen": [per_run(r) for r in ref.values()]}
        labels = ["frozen"]
        for v in sorted(by, key=lambda z: (z.split("-")[1], float(z.split("-")[2]) if len(z.split("-")) > 2 else 0,
                                           z)):
            groups[v] = [per_run(r) for r in by[v]]
            labels.append(v)
        L = ["# Item 10 (F): grouping on oracle, degraded and systematically late onsets (2026-11-21; POST-HOC what-if; "
             "frozen readers)\n",
             __import__("gvar").__doc__.split("\n\n", 3)[2].strip() + "\n",
             f"Runs: the 54-run min-RTT sample. Alignment: running minimum RTT (adapter default) for every row; frozen "
             f"reference = minrtt/causal-rows.jsonl. Client disconnects: {len(set(ref) & lost)} of {len(ref)}. Errors: "
             f"{sum(1 for r in load(HERE / 'gvar' / 'F-rows.jsonl') if 'error' in r)}.\n"]
        L += table(groups, labels)
        L.append("## Draws side by side (noise / miss / added false onsets; k = 1..3) and lateness\n")
        L.append("| axis | level | candidate | multi-leaf pair P k1 / k2 / k3 | leaf F1 k1 / k2 / k3 | single-leaf false-split "
                 "rate k1 / k2 / k3 |")
        L.append("|---" * 6 + "|")
        for ax, lv in sorted({(v.split("-")[1], v.split("-")[2]) for v in by if v.count("-") == 3}):
            for name in CANDS:
                cells = [[], [], []]
                for k in (1, 2, 3):
                    v = f"F-{ax}-{lv}-{k}"
                    K = groups.get(v, [])
                    mm = agg([x[name] for x, kd in K if kd == "multi-leaf"])
                    ms = agg([x[name] for x, kd in K if kd == "single leaf"])
                    cells[0].append(f(mm, "P"))
                    cells[1].append(f(mm, "F"))
                    cells[2].append(f(ms, "FS"))
                L.append(f"| {ax} | {lv} | {name} | " + " | ".join(" / ".join(c) for c in cells) + " |")
        L.append("")
        out = HERE / "F-grouping.md"
    out.write_text("\n".join(L) + "\n")
    print("\n".join(L[:80]))


if __name__ == "__main__":
    main(sys.argv[1])
