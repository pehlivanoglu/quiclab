#!/usr/bin/env python3
"""Mark version c3 (user 2026-11-23; refine_eval.py docstring): hard reader on every data set with a, b, c-D3, c2-D3,
c3-D3, c3-D1, c3-D2, the same tables (gscore.py) and the wrong-mark counts. Read-only on runs.

    c3_eval.py [--jobs N]   -> refine/vote5/{emu,sim}-rows.jsonl (resumable); then vote_report with OUT = vote5
"""
import json
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import refine_eval as RE  # noqa: E402
import vote_eval as VE  # noqa: E402

VE.VERS = ("a", "b", "c-D3", "c2-D3", "c3-D3", "c3-D1", "c3-D2")
OUT = HERE / "refine" / "vote5"
ROOT = HERE.parents[3]


def emu_part(args):
    line, jline, sbline = args
    r = json.loads(line)
    j = json.loads(jline) if jline else None
    t = time.time()
    sb = json.loads(sbline) if sbline else {"flows": {}}
    spans = {}
    for c in r["clients"]:
        sp = sb["flows"].get(c, {}).get("spans", [])
        spans[c] = json.loads(sp) if isinstance(sp, str) else sp
    clients = list(r["clients"])
    tr = r["truth"]
    leaves = {n: set(v["members"]) for n, v in tr.items() if v["level"] == "leaf"}
    ev = r["cands"]["E1-0.5"]
    own = [{h for h in e.get("hot", []) if h in leaves} for e in ev]
    marks = {v: RE.emu_marks(r, j, v, spans) for v in VE.VERS}

    def members(i):
        s = set()
        for h in ev[i].get("hot", []):
            if h in tr:
                s |= set(tr[h]["members"])
        return s & set(clients)

    def typ(i):
        return VE.ev_type([h for h in ev[i].get("hot", []) if h in tr], leaves)
    rows, _ = VE.run_readers(clients, len(ev), marks, None, leaves, own, npr=False, voted=False)
    return {"run": r["run"], "aqm": r.get("aqm"), "clients": len(clients), "events": len(ev),
            "leaves": {n: len(m) for n, m in leaves.items()}, "own": [sorted(x) for x in own], "rows": rows,
            "m0_pb": {}, "m0_single": {}, "err": VE.err_counts(clients, marks, members, typ, leaves),
            "leaf_seq": VE.leaf_seq(len(ev), leaves, members, own), **VE.run_meta(len(ev), leaves, members),
            "wall_s": time.time() - t}


def sim_part(rd):
    rd = Path(rd)
    t = time.time()
    clients, events, leaves, hot, own, marks = RE.sim_inputs(rd)
    cs = set(clients)

    def members(i):
        return set(cs) if "up" in hot[i] else set().union(*[leaves[h] for h in own[i]]) if own[i] else set()
    typ = lambda i: VE.ev_type(hot[i] & ({"up"} | set(leaves)), leaves)  # noqa: E731
    rows, _ = VE.run_readers(clients, len(events), marks, None, leaves, own, npr=False, voted=False)
    return {"run": rd.name, "clients": len(clients), "events": len(events), "leaves": {n: len(m) for n, m in leaves.items()},
            "own": [sorted(x) for x in own], "rows": rows, "m0_pb": {}, "m0_single": {},
            "err": VE.err_counts(clients, marks, members, typ, leaves), "leaf_seq": VE.leaf_seq(len(events), leaves, members, own),
            **VE.run_meta(len(events), leaves, members), "wall_s": time.time() - t}


def main(jobs):
    import nprc_emu as NE
    OUT.mkdir(parents=True, exist_ok=True)
    lines = NE.in_scope_multi()
    sb = VE.sb_lines({json.loads(x)["run"] for x in lines})
    F = {json.loads(x)["run"]: x for x in (HERE / "dm-feat3.jsonl").read_text().splitlines() if x.strip()}
    for name, items, fn in (("emu-rows.jsonl", None, emu_part), ("sim-rows.jsonl", None, sim_part)):
        f = OUT / name
        done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
        if fn is emu_part:
            todo = [(x, F.get(json.loads(x)["run"]), sb.get(json.loads(x)["run"])) for x in lines if json.loads(x)["run"] not in done]
        else:
            todo = [str(p.parent.parent) for p in sorted((ROOT / "simulation" / "runs").rglob("qdelay-ticks.npz"))
                    if p.parent.parent.name not in done]
        with Pool(jobs) as p, f.open("a") as fh:
            for res in p.imap_unordered(fn, todo):
                fh.write(json.dumps(res) + "\n")
                fh.flush()
                print("done", res["run"], f"{res['wall_s']:.0f} s", flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
