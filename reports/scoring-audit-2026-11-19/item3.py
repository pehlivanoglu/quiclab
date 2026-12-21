#!/usr/bin/env python3
"""Item 3 (user order 2026-11-21): what the GT-L onset recall means, from stepb/rows.jsonl (the 547 in-scope 5a runs;
frozen detector, current rules of stepb_report.flow_score, which reproduce the 5a numbers exactly).

    item3.py [--jobs N]   -> item3.md

a. Every GT-L episode the onset rule counts as missed, split into (i) an alarm already on when the episode began
   (a span started before the window and still on at t_on), (ii) an alarm that started later than the 2 s window but
   inside the episode, (iii) no alarm start in the episode; per campaign x AQM, PIE apart, smild episodes with
   d > 10 s (GT-L episodes starting inside an smild stimulus window with d > 10 s), and the join cells (sjoin, hjoin).
b. Per planned stimulus window and client: the GT-L episodes starting in [start, end + 1 s] (fragmentation: more than
   one per client and stimulus) and the onset recall over them; "stimulus recall" = share of client-stimuli with at
   least one detected episode. By AQM.
c. Sensitivity rows only (the 10 ms rule stays): GT-L at d_enter 5 / 10 / 20 ms (d_stay = d_enter / 2 for 5 and 20,
   proposed), detector scores against each, per AQM, with the number of truth episodes. The label code (CLEAR time) of
   the 10 ms view is used for every threshold, so the false-alarm column is approximate for 5 / 20 ms.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stepb_report as S  # noqa: E402

ROOT = HERE.parents[1]


def part(r):
    S.prep(r)
    camp = r["campaign"].split("_")[-1]
    aqm = r["aqm"]
    typ = r.get("type") or ""
    join = typ in ("sjoin", "hjoin")
    smild_long = [(a, b) for a, b, tg, u, d, k in r["stimuli"] if typ == "smild" and d and float(d) > 10]
    out = {"a": defaultdict(lambda: np.zeros(5)), "b": defaultdict(lambda: np.zeros(6)), "c": defaultdict(list)}
    for s, f in r["flows"].items():
        T = S.flow_score(f, r["duration"], {})
        v = np.array([T["ep"], T["det"], T["miss_on"], T["miss_later"], T["miss_none"]], float)
        for g in (f"{camp} {aqm}", f"AQM {aqm}", "all") + (("join cells",) if join else ()):
            out["a"][g] += v
        if smild_long:
            f2 = dict(f, gtl=[(a, b) for a, b in f["gtl"] if any(lo <= a <= hi + 1 for lo, hi in smild_long)])
            T2 = S.flow_score(f2, r["duration"], {})
            out["a"]["smild d > 10 s"] += np.array([T2["ep"], T2["det"], T2["miss_on"], T2["miss_later"],
                                                    T2["miss_none"]], float)
        # b: per stimulus
        starts = sorted(a for a, b in f["spans"] if a >= S.WARM)
        for lo, hi, tg, u, d, k in r["stimuli"]:
            E = [(a, b) for a, b in f["gtl"] if lo <= a <= hi + 1.0 and a >= S.WARM]
            if not E:
                continue
            det = sum(1 for a, b in E if any(a - S.PRE <= z <= min(b, a + S.POST) for z in starts))
            out["b"][f"AQM {aqm}"] += np.array([1, len(E), det, det > 0, len(E) > 1, 0])
            out["b"]["all"] += np.array([1, len(E), det, det > 0, len(E) > 1, 0])
        # c: thresholds
        for key, lab in (("gtl5", "5 ms"), ("gtl", "10 ms"), ("gtl20", "20 ms")):
            f3 = dict(f, gtl=f[key])
            T3 = S.flow_score(f3, r["duration"], {})
            for g in (f"AQM {aqm}", "all"):
                out["c"][(g, lab)].append({k: T3[k] for k in ("ep", "det", "aon", "tp", "fp", "calm_s")})
    out["a"] = dict(out["a"])
    out["b"] = dict(out["b"])
    out["c"] = dict(out["c"])
    return out


def main():
    R = [json.loads(x) for x in (HERE / "stepb" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r]
    lost = {json.loads(x)["run"] for x in (ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl").read_text()
            .splitlines() if json.loads(x).get("early")}
    A, B, C = defaultdict(lambda: np.zeros(5)), defaultdict(lambda: np.zeros(6)), defaultdict(list)
    jobs = int(sys.argv[sys.argv.index("--jobs") + 1]) if "--jobs" in sys.argv else 8
    with Pool(jobs) as p:
        for o in p.imap_unordered(part, R, chunksize=2):
            for g, v in o["a"].items():
                A[g] += v
            for g, v in o["b"].items():
                B[g] += v
            for g, v in o["c"].items():
                C[g] += v
    used = {r["run"] for r in R}
    L = ["# Item 3: what the GT-L onset recall means (2026-11-21; 547 in-scope runs; frozen detector, current rules)\n",
         f"Client disconnects (standing rule): {len(used & lost)} of {len(used)} runs had a client whose connection "
         "ended early.\n", "Few-runs notice: per campaign x AQM rows rest on 2-80 runs; the smild row on 12 runs.\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n"]
    L.append("## a. Missed GT-L episodes by what the alarm did\n")
    L.append("| group | GT-L episodes | onset recall | missed | (i) alarm already on | (ii) alarm later than 2 s | (iii) no "
             "alarm |")
    L.append("|---" * 7 + "|")
    order = sorted(A, key=lambda g: (g != "all", not g.startswith("AQM"), g))
    for g in order:
        ep, det, on, lat, none = A[g]
        miss = ep - det
        sh = lambda x: f"{int(x)} ({x / miss:.2f})" if miss else "0"  # noqa: E731
        L.append(f"| {g} | {int(ep)} | {det / ep if ep else float('nan'):.3f} | {int(miss)} | {sh(on)} | {sh(lat)} | "
                 f"{sh(none)} |")
    L.append("")
    L.append("## b. GT-L episodes per stimulus and client, and recall per stimulus\n")
    L.append("| group | client-stimuli with a GT-L episode | GT-L episodes per client-stimulus | share with more than one "
             "(fragmented) | onset recall over these episodes | stimulus recall (>= 1 detected) |")
    L.append("|---" * 6 + "|")
    for g in sorted(B, key=lambda g: (g != "all", g)):
        n, ep, det, anyd, frag, _ = B[g]
        L.append(f"| {g} | {int(n)} | {ep / n:.2f} | {frag / n:.2f} | {det / ep:.3f} | {anyd / n:.3f} |")
    L.append("")
    L.append("## c. GT-L threshold sensitivity (sensitivity rows only; the 10 ms rule stays)\n")
    L.append("| group | threshold | GT-L episodes | onset recall | alarm-on recall | GT-L precision | FA / min (10 ms CLEAR "
             "time) |")
    L.append("|---" * 7 + "|")
    for (g, lab) in sorted(C, key=lambda k: (k[0] != "all", k[0], float(k[1].split()[0]))):
        X = C[(g, lab)]
        s = lambda k: sum(x[k] for x in X)  # noqa: E731
        ep = s("ep")
        L.append(f"| {g} | {lab} | {int(ep)} | {s('det') / ep if ep else float('nan'):.3f} | "
                 f"{s('aon') / ep if ep else float('nan'):.3f} | "
                 f"{s('tp') / (s('tp') + s('fp')) if s('tp') + s('fp') else float('nan'):.3f} | "
                 f"{s('fp') / (s('calm_s') / 60) if s('calm_s') else float('nan'):.3f} |")
    L.append("")
    (HERE / "item3.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:50]))


if __name__ == "__main__":
    main()
