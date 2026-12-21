#!/usr/bin/env python3
"""Truth-free error-rate readers (user note 2026-11-23b, item 2; measurement only). Same events, b marks and own-event
rule 'now' as errw.py (its cached marks, refine/errw/rates-rows.jsonl), W 0.5 / 1.0 / 1.5 s, all data sets.

Readers per run and window: hard (refine.Refine); fixed pair x0.5 / x1 / x2 at 95 % and 99 % (errread2.RefineFixed);
online estimate from the x1 pair at 95 % and 99 % (errread2.RefineOnline).
Fixed pair (PROPOSAL, not chosen): the detector's pooled rates on the emulation runs at the frozen window 0.5 s from
refine/errw/rates.json (truth-based, emulation only; the same pair for every data set and window).

    errw2.py --jobs N ; errw2_report.py        -> refine/errw2/
"""
import json
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import errread2 as E2  # noqa: E402
import errw  # noqa: E402
import refine as RF  # noqa: E402
from gscore import Track  # noqa: E402

OUT = HERE / "refine" / "errw2"
WS = (0.5, 1.0, 1.5)


def base_pair():
    r = next(x for x in json.loads((errw.OUT / "rates.json").read_text()) if x["set"] == "emulation" and x["W"] == 0.5)
    return r["p_miss"], r["p_fa"]


def readers(clients, pm, pf):
    out = [("hard", lambda: RF.Refine(clients))]
    for f in (0.5, 1, 2):
        for lv in (95, 99):
            out.append((f"fix{f:g}-{lv}", lambda f=f, lv=lv: E2.RefineFixed(clients, pm * f, pf * f, lv / 100)))
    for lv in (95, 99):
        out.append((f"online-{lv}", lambda lv=lv: E2.RefineOnline(clients, pm, pf, lv / 100)))
    return out


def read_one(args):
    meta, (pm, pf) = args
    d = pickle.loads(Path(meta["cache"]).read_bytes())
    clients, leaves, marks, own = d["clients"], d["leaves"], d["marks"], d["own"]
    n_ev = len(marks)
    acc, seq = {}, []
    for i in range(n_ev):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    rows = []
    for name, mk in readers(clients, pm, pf):
        R = mk()
        tr = Track(clients, leaves, n_ev)
        for i in range(n_ev):
            t = time.perf_counter()
            R.add(*marks[i])
            dt = time.perf_counter() - t
            tr.update(i, [g for g in R.block.values() if g], set(R.of), seq[i], dt)
        x = {"reader": name, "ver": "b", **tr.result()}
        if name != "hard":
            x["kept"], x["dev_cuts"] = R.kept, R.dev_cuts
        if name.startswith("online"):
            x["rates_end"] = R.trace[-1] if R.trace else None
        rows.append(x)
    return {**{k: meta[k] for k in ("run", "set", "W")}, "clients": len(clients), "events": n_ev,
            "leaves": {n: len(m) for n, m in leaves.items()}, "pair": [pm, pf], "rows": rows}


def main(jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    pair = base_pair()
    M = [json.loads(x) for x in (errw.OUT / "rates-rows.jsonl").read_text().splitlines() if x.strip()]
    f = OUT / "read-rows.jsonl"
    done = {(json.loads(x)["run"], json.loads(x)["W"]) for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    items = [(m, pair) for m in M if m["W"] in WS and (m["run"], m["W"]) not in done]
    with Pool(jobs, maxtasksperchild=8) as p, f.open("a") as fh:
        for res in p.imap_unordered(read_one, items):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
