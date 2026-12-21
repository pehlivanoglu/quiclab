#!/usr/bin/env python3
"""Emulation false splits by true-leaf size (user 2026-11-22, item 3b). Existing runs and rows only.

    emu_split.py [--jobs N]   -> emu-split.md

A. NPR-B and NPR-A (m0.20 f0.05), alpha 0.05: the stored STEP 2 calibration entries of the 263 development runs
   (rows-v3-E1-0.5.jsonl): every true leaf taken alone (the E1-0.5 events with a member in the 1s, restricted to its
   members), the run's own order and 20 random orders (random.Random(order - 1)); false split = some read outputs more
   than one group. By leaf size, single-leaf runs and multi-leaf runs apart.
B. SETS on the same leaf-alone event sequences (computed here: frozen candidates.run("SETS@E1-0.5"), k = 2; SETS-v1.1's
   own E0 events carry no per-leaf restriction in the stored rows), same orders, same rule.
C. The 24- and 40-client single-leaf runs (K1 G1 n24 / n40): NPR-B (incremental reader = frozen output) on the run's
   own events with the groups written; per final fragment (smallest output group of each client): clients, rendition
   rate and access delay (topology), misses (events with the leaf hot where the client is neither 1 nor NA), NA count,
   and the client's alarm lag (frozen v2-owd first alarm start - stimulus start, mean over the run's windows, from
   the step-B spans).
"""
import json
import random
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import npr_b_incr as I  # noqa: E402,F401  (frozen copies first)
import candidates  # noqa: E402
import step12  # noqa: E402

NPRD = HERE.parent
ROOT = NPRD.parents[1]
PERMS = 20


def leaf_seqs(r):
    out = []
    leaves = [(n, sorted(v["members"])) for n, v in r["truth"].items() if v["level"] == "leaf"]
    single = len(leaves) == 1
    ev = r["cands"]["E1-0.5"]
    for n, mem in leaves:
        sub = [e for e in ev if set(e["ones"]) & set(mem)]
        if len(mem) < 2 or len(sub) < 2:
            continue
        sub = [{**e, "ones": [c for c in e["ones"] if c in mem], "na": {c: x for c, x in e["na"].items() if c in mem}}
               for e in sub]
        out.append((n, mem, single, sub))
    return out


def sets_part(line):
    r = json.loads(line)
    if "error" in r or not r["truth"]:
        return []
    res = []
    for n, mem, single, sub in leaf_seqs(r):
        for order in range(PERMS + 1):
            seq = list(sub)
            if order:
                random.Random(order - 1).shuffle(seq)
            G = candidates.run("SETS@E1-0.5", seq, mem)
            res.append({"run": r["run"], "size": len(mem), "single": single, "perm": order,
                        "split": any(len(g) > 1 for g in G)})
    return res


def main(a):
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2
    L = ["# Emulation: false splits of true leaves by leaf size, NPR-B / NPR-A / SETS (2026-11-22)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n"]
    # A
    cal = defaultdict(lambda: defaultdict(list))
    for x in (NPRD / "rows-v3-E1-0.5.jsonl").read_text().splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        for c in r.get("calibration", []):
            k = (c["size"], "single-leaf" if c["whole_run"] else "multi-leaf")
            for m, key in (("NPR-B", "B a0.05"), ("NPR-A", "A-m0.20-f0.05 a0.05")):
                cal[(k, m)][c["perm"] == 0].append(bool(c[key]))
            cal[(k, "events")][True].append(c["events"])
            cal[(k, "runs")][True].append(r["run"])
    # B
    lines = [x for x in (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines() if x.strip()]
    sets = defaultdict(lambda: defaultdict(list))
    with Pool(jobs) as p:
        for res in p.imap_unordered(sets_part, lines):
            for x in res:
                sets[(x["size"], "single-leaf" if x["single"] else "multi-leaf")][x["perm"] == 0].append(x["split"])
    L.append("## A + B. False split of a true leaf taken alone, by leaf size (own order / 20 random orders)\n")
    L.append("| leaf size | runs | leaf x order entries | events p50 | NPR-B | NPR-A (m0.20 f0.05) | SETS@E1-0.5 (k = 2) |")
    L.append("|---" * 7 + "|")
    keys = sorted({k for k, _ in cal if _ == "events"}, key=lambda z: (z[1], z[0]))
    f = lambda v: f"{np.mean(v):.2f}" if v else "-"  # noqa: E731
    for k in keys:
        ev = cal[(k, "events")][True]
        cell = lambda m: f"{f(cal[(k, m)][True])} / {f(cal[(k, m)][False])}"  # noqa: E731
        s = sets.get(k, {})
        L.append(f"| {k[0]} ({k[1]}) | {len(set(cal[(k, 'runs')][True]))} | {len(ev)} | {np.median(ev):.0f} | "
                 f"{cell('NPR-B')} | {cell('NPR-A')} | {f(s.get(True, []))} / {f(s.get(False, []))} |")
    L.append("")
    # C
    L.append("## C. The 24- and 40-client single-leaf runs: what the NPR-B fragments have in common\n")
    import yaml
    sb = {}
    want = set()
    for x in lines:
        r = json.loads(x)
        if r["run"].startswith("v4-G1-sburst-n24") or r["run"].startswith("v4-G1-sburst-n40"):
            want.add(r["run"])
    with (ROOT / "reports" / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl").open() as fh:
        for x in fh:
            n = x[9:x.find('"', 9)]
            if n in want:
                rr = json.loads(x)
                sb[n] = ({s: f["spans"] for s, f in rr["flows"].items()}, [s_[0] for s_ in rr.get("stimuli", [])])
    sys.path.insert(0, str(ROOT / "reports"))
    from runpath import run_dir
    for x in lines:
        r = json.loads(x)
        if r["run"] not in want:
            continue
        clients = list(r["clients"])
        ev = r["cands"]["E1-0.5"]
        rd = I.ReaderBIncr(clients)
        G = []
        for e in ev:
            rd.add(step12.matrix_col(e, clients))
            G = [frozenset(g) for g in rd.read((0.05,))["groups"][0.05]]
        small = {}
        for c in clients:
            cg = [g for g in G if c in g]
            if cg:
                small[c] = min(cg, key=lambda g: (len(g), sorted(g)))
        topo = yaml.safe_load((run_dir(r["campaign"], r["run"]) / "topology.yaml").read_text())
        rate = {s: v.get("rate_kbps") for s, v in topo["subscribers"].items()}
        delay = {}
        for lk in topo.get("links", []):
            if lk.get("to") in rate:
                delay[lk["to"]] = (lk.get("forward") or {}).get("delay_ms")
        miss = {c: sum(1 for e in ev if e.get("hot") and c not in e["ones"] and c not in e["na"]) for c in clients}
        nas = {c: sum(1 for e in ev if c in e["na"]) for c in clients}
        spans, stim = sb.get(r["run"], ({}, []))
        lag = {}
        for c in clients:
            ls = []
            for s0 in stim:
                st = [a_ for a_, b_ in spans.get(c, []) if s0 - 1 <= a_ <= s0 + 10]
                if st:
                    ls.append(st[0] - s0)
            lag[c] = float(np.mean(ls)) if ls else None
        frags = defaultdict(list)
        for c in clients:
            frags[small.get(c, ("none",))].append(c)
        L.append(f"### {r['run']}: {len(ev)} events; final output {len(G)} groups; fragments (smallest group per client): "
                 f"{sorted((len(v) for v in frags.values()), reverse=True)}\n")
        L.append("| fragment | clients | rate kb/s | access delay ms | misses mean | NA mean | alarm lag mean s |")
        L.append("|---|---|---|---|---|---|---|")
        for i, (k, v) in enumerate(sorted(frags.items(), key=lambda z: -len(z[1]))):
            rv = sorted({rate.get(c) for c in v}, key=str)
            dv = sorted({delay.get(c) for c in v}, key=str)
            lg = [lag[c] for c in v if lag[c] is not None]
            L.append(f"| {'none' if k == ('none',) else i + 1} | {len(v)} | {rv} | {dv} | "
                     f"{np.mean([miss[c] for c in v]):.2f} | {np.mean([nas[c] for c in v]):.2f} | "
                     f"{np.mean(lg) if lg else float('nan'):.3f} |")
        L.append("")
    (HERE / "emu-split.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:30]))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
