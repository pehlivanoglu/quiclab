#!/usr/bin/env python3
"""Reader variants v1 / v2 (errread3.py; user note 2026-11-24b; measurement only). Event rule g 0.5 s / cap 1.5 s,
b marks, GAP pair (refine/cand/pairs.json), events and marks of chosen.py (refine/chosen/build-rows.jsonl).
Check before the run: errread3 with the repeat rule off ('err') gives the same blocks and pending clients as
errread2.RefineFixed on 24 run x level cases (2026-11-24).

Readers per run: hard; err (RefineFixed, as now) 95 / 99; v1 95 / 99; v2 K 4 / 16 x age 30 / unlimited x drop / inherit
at 95 / 99. Held-out emulation also: err, v1, v2 (K 16, unlimited, inherit; FLAG: one setting for the sweep) with
p_miss = GAP and p_fa 0.06 .. 0.14, at 95 / 99.

    v3eval.py --jobs N ; v3eval_report.py      -> refine/v3/
"""
import json
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import cand as K  # noqa: E402
import chosen as C  # noqa: E402
import errread3 as V  # noqa: E402
import refine as RF  # noqa: E402
from gscore import Track  # noqa: E402

OUT = HERE / "refine" / "v3"
V2SET = [(k, a, inh) for k in (4, 16) for a in (30, None) for inh in (False, True)]


def readers(m, pm, pf):
    R = [("hard", None)]
    for lv in (0.95, 0.99):
        L = f"{lv * 100:g}"
        R += [(f"err {L}", dict(p_miss=pm, p_fa=pf, level=lv, mode="err")),
              (f"v1 {L}", dict(p_miss=pm, p_fa=pf, level=lv, mode="v1"))]
        for k, a, inh in V2SET:
            R.append((f"v2 K{k} age{a or 'inf'} {'inherit' if inh else 'drop'} {L}",
                      dict(p_miss=pm, p_fa=pf, level=lv, mode="v2", K=k, age=a, inherit=inh)))
    if m["set"] == "emulation, held-out":
        for fa in K.FAS:
            for lv in (0.95, 0.99):
                for mode in ("err", "v1", "v2"):
                    R.append((f"sweep {mode} fa{fa:.2f} {lv * 100:g}", dict(p_miss=pm, p_fa=fa, level=lv, mode=mode, K=16, age=None, inherit=True)))
    return R


def read_one(args):
    meta, rlist = args
    d = pickle.loads(Path(meta["cache"]).read_bytes())
    clients, leaves, marks, own = d["clients"], d["leaves"], d["marks"], d["own"]
    n_ev = len(marks)
    acc, seq = {}, []
    for i in range(n_ev):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    rows = []
    for name, par in rlist:
        R = RF.Refine(clients) if par is None else V.RefineV(clients, **par)
        tr = Track(clients, leaves, n_ev)
        for i in range(n_ev):
            t = time.perf_counter()
            R.add(*marks[i])
            dt = time.perf_counter() - t
            tr.update(i, [g for g in R.block.values() if g], set(R.of), seq[i], dt)
        x = {"reader": name, **tr.result()}
        if par is not None:
            x.update(kept=R.kept, dev_cuts=R.dev_cuts, cand_cuts=R.cand_cuts, mem_block_max=R.mem_block_max,
                     mem_ids_max=R.mem_ids_max, mem_ids_mean=R.mem_ids_sum / R.mem_events if R.mem_events else 0.0,
                     blocks_end=sum(1 for b in R.block.values() if b))
        rows.append(x)
    return {**{k: meta[k] for k in ("run", "set", "cfg")}, "clients": len(clients), "events": n_ev,
            "leaves": {n: len(m) for n, m in leaves.items()}, "rows": rows}


def main(jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    pm, pf = json.loads((K.OUT / "pairs.json").read_text())["GAP"]
    M = [json.loads(x) for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    f = OUT / "read-rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    items = [(m, readers(m, pm, pf)) for m in M if m["cfg"] == K.CFG and m["run"] not in done]
    items.sort(key=lambda z: -z[0].get("events", 0) if False else 0)
    with Pool(jobs, maxtasksperchild=8) as p, f.open("a") as fh:
        for res in p.imap_unordered(read_one, items):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
