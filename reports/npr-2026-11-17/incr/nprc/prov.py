#!/usr/bin/env python3
"""NPR-C provisional vs confirmed output after the first events (user 2026-11-22, item 1). Stored events only.

    prov.py run [--jobs N]   -> prov-rows.jsonl
    prov.py report           -> prov.md

Outputs compared after K = 1, 2, 3, 5, 8, 12, 18 events (and at the input's last event):
  NPR-C provisional (nprc.Reader.provisional(): confirmed tree + R clients on their majority side + every tested
  node's current proposal as two groups), NPR-C confirmed (read()), the same two for NPR-C fixed, frozen NPR-B
  (incremental reader = frozen output), frozen NPR-A m0.20 f0.05.
Inputs:
  M  the 77 multi-leaf development runs in scope (nprc_emu.in_scope_multi), own order: pair precision / recall
     (a4-diag pair_loop, smallest group per client), leaf F1, groups output against true nodes.
  S  synthetic 1000 clients (synth_groups): homogeneous rho 0.4 / 0, heterogeneous (test d pool) rho 0.4 / 0, and
     the matrix-2 / combined-state pool (het2.py) rho 0.4 / 0: the same metrics.
  L  every true leaf of the 263 development runs taken alone (emu_split.leaf_seqs), own order and 20 random orders:
     share of sequences whose output after K events has more than one group (false split), by leaf size, single-leaf
     and multi-leaf runs apart.
"""
import json
import random
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import npr_b_incr as I  # noqa: E402
import npr_var  # noqa: E402
import step12  # noqa: E402
import nprc  # noqa: E402
import nprc_emu as NE  # noqa: E402
import emu_split  # noqa: E402

KS = (1, 2, 3, 5, 8, 12, 18)
OUTS = ("NPR-C prov", "NPR-C conf", "NPR-C fixed prov", "NPR-C fixed conf", "NPR-B", "NPR-A")


def outputs(events, clients, upto=None):
    """{K: {output name: [frozenset groups]}} for K in KS (<= len(events)) and the last event."""
    n = len(events) if upto is None else min(upto, len(events))
    marks = {k for k in KS if k <= n} | {n}
    rc = nprc.Reader(clients)
    rf = nprc.Reader(clients, refresh="fixed")
    rb = I.ReaderBIncr(clients)
    ra = npr_var.make("A-m0.20-f0.05", clients)
    out = {}
    for i, e in enumerate(events[:n], 1):
        col = step12.matrix_col(e, clients)
        for r_ in (rc, rf, rb):
            r_.add(col)
        ra.add(col)
        if i not in marks:
            continue
        fz = lambda G: [frozenset(g) for g in G]  # noqa: E731
        out[i] = {"NPR-C prov": fz(rc.provisional()), "NPR-C conf": fz(rc.read()["groups"][0.05]),
                  "NPR-C fixed prov": fz(rf.provisional()), "NPR-C fixed conf": fz(rf.read()["groups"][0.05]),
                  "NPR-B": fz(rb.read((0.05,))["groups"][0.05]),
                  "NPR-A": fz(ra.read((0.05,))["groups"][0.05])}
    return out, n


def score(out, clients, leaves, true_nodes):
    diag = NE.a4diag()
    import factor_report as F
    res = {}
    for k, d in out.items():
        res[k] = {}
        for name, G in d.items():
            P, _, _, _ = diag.pair_loop(clients, leaves, G, set())
            res[k][name] = {"prec": P[0] / (P[0] + P[1]) if P[0] + P[1] else None,
                            "rec": P[0] / (P[0] + P[2]) if P[0] + P[2] else None,
                            "lf1": F.leaf_f1_groups(G, leaves) if G else 0.0,
                            "groups": len(G), "true": true_nodes}
    return res


def m_part(line):
    r = json.loads(line)
    clients = list(r["clients"])
    leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
    tn = len({frozenset(v["members"]) for v in r["truth"].values() if len(v["members"]) >= 2})
    out, n = outputs(r["cands"]["E1-0.5"], clients)
    return {"input": "M", "run": r["run"], "aqm": r.get("aqm"), "events": n, "score": score(out, clients, leaves, tn)}


def s_part(args):
    rho, het, pool = args
    import synth_groups as S
    S.RHO, S.HET, S.POOL = rho, het, pool
    clients, truth, events = S.synth()
    leaves = {n: set(v["members"]) for n, v in truth.items() if v["level"] == "leaf"}
    out, n = outputs(events, clients, upto=max(KS))
    return {"input": "S", "run": f"synthetic{S.tag() or ' rho0.4'}", "events": n, "score": score(out, clients, leaves, 9)}


def l_part(line):
    r = json.loads(line)
    if "error" in r or not r["truth"]:
        return []
    res = []
    for n, mem, single, sub in emu_split.leaf_seqs(r):
        for order in range(21):
            seq = list(sub)
            if order:
                random.Random(order - 1).shuffle(seq)
            out, _ = outputs(seq, mem, upto=max(KS))
            res.append({"input": "L", "run": r["run"], "size": len(mem), "single": single, "perm": order,
                        "split": {k: {nm: len(G) > 1 for nm, G in d.items()} for k, d in out.items() if k in KS}})
    return res


def run(jobs):
    lines_all = [x for x in (HERE.parents[2] / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines()
                 if x.strip()]
    with Pool(jobs) as p, (HERE / "prov-rows.jsonl").open("w") as fh:
        for res in p.imap_unordered(s_part, [(None, False, ""), (0.0, False, ""), (None, True, ""), (0.0, True, ""),
                                              (None, True, "m2-comb"), (0.0, True, "m2-comb")]):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
        for res in p.imap_unordered(m_part, NE.in_scope_multi()):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
        for res in p.imap_unordered(l_part, lines_all):
            for x in res:
                fh.write(json.dumps(x) + "\n")


def f3(v):
    return "-" if v is None else f"{v:.3f}"


def report():
    R = [json.loads(x) for x in (HERE / "prov-rows.jsonl").read_text().splitlines() if x.strip()]
    L = ["# NPR-C provisional vs confirmed output after the first events (2026-11-22)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n"]
    M = [r for r in R if r["input"] == "M"]
    L.append(f"## M. Multi-leaf development runs in scope ({len(M)} runs, own order)\n")
    L.append("Cell = pair precision mean / pair recall mean / leaf F1 mean / groups output : true nodes (sums). "
             "A run with fewer than K events is scored at its last event.\n")
    L.append("| K events | " + " | ".join(OUTS) + " |")
    L.append("|---" * (1 + len(OUTS)) + "|")
    for k in KS + ("last",):
        cells = []
        for nm in OUTS:
            v = []
            for r in M:
                ks = sorted(int(x) for x in r["score"])
                kk = ks[-1] if k == "last" else max([x for x in ks if x <= k] or [ks[0]])
                v.append(r["score"][str(kk)][nm])
            pr = [x["prec"] for x in v if x["prec"] is not None]
            rc = [x["rec"] for x in v if x["rec"] is not None]
            cells.append(f"{f3(np.mean(pr) if pr else None)} / {f3(np.mean(rc) if rc else None)} / "
                         f"{np.mean([x['lf1'] or 0 for x in v]):.3f} / {sum(x['groups'] for x in v)}:{sum(x['true'] for x in v)}")
        L.append(f"| {k} | " + " | ".join(cells) + " |")
    L.append("")
    for r in [r for r in R if r["input"] == "S"]:
        L.append(f"## S. {r['run']} (1000 clients, leaves 10 / 50 / 100 / 340 / 500; 9 true nodes)\n")
        L.append("Cell = pair precision / pair recall / leaf F1 / groups output.\n")
        L.append("| K events | " + " | ".join(OUTS) + " |")
        L.append("|---" * (1 + len(OUTS)) + "|")
        for k in sorted(r["score"], key=int):
            L.append(f"| {k} | " + " | ".join(
                f"{f3(x['prec'])} / {f3(x['rec'])} / {x['lf1']:.3f} / {x['groups']}"
                for x in (r["score"][k][nm] for nm in OUTS)) + " |")
        L.append("")
    Lr = [r for r in R if r["input"] == "L"]
    L.append("## L. False split of a true leaf taken alone after K events (share of leaf x order sequences; own order "
             "and 20 random orders pooled)\n")
    agg = defaultdict(lambda: defaultdict(list))
    for r in Lr:
        key = (r["size"], "single-leaf" if r["single"] else "multi-leaf")
        for k, d in r["split"].items():
            for nm, v in d.items():
                agg[(key, nm)][int(k)].append(v)
    keys = sorted({k for k, _ in agg}, key=lambda z: (z[1], z[0]))
    for nm in ("NPR-C prov", "NPR-C fixed prov", "NPR-C conf", "NPR-B", "NPR-A"):
        L.append(f"### {nm}\n")
        L.append("| leaf size | " + " | ".join(f"K = {k}" for k in KS) + " |")
        L.append("|---" * (1 + len(KS)) + "|")
        for key in keys:
            d = agg[(key, nm)]
            L.append(f"| {key[0]} ({key[1]}) | " + " | ".join(
                f"{np.mean(d[k]):.2f} (n {len(d[k])})" if d.get(k) else "-" for k in KS) + " |")
        L.append("")
    (HERE / "prov.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:60]))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["run"]:
        run(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
        report()
    else:
        report()
