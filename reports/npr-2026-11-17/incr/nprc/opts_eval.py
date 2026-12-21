#!/usr/bin/env python3
"""Options a / b2 / b3 / b5 / c for clients NA at a cut (refine_opts.py), hard reader, c2-D3 marks, all data sets
(user 2026-11-23 item 2). Read-only on runs.

    opts_eval.py [--jobs N]   -> refine/vote4/opts-rows.jsonl (resumable)

Per run and option: gscore.Track (FlowBot, strict 95 %, exact), the share of clients not placed and the share of
placed clients in a group whose most common true leaf is not their own ('wrong placements') after 1, 2, 3, 5, 7, 8,
10, 18, 50, 100 events and at the end, and the cost per event.
"""
import json
import os
import sys
import time
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import refine as RF  # noqa: E402
import refine_eval as RE  # noqa: E402
import refine_opts as O  # noqa: E402
from gscore import KS, Track  # noqa: E402

OUT = HERE / "refine" / "vote4"
ROOT = HERE.parents[3]
OPTS = {"c": lambda cl: RF.Refine(cl), "a": lambda cl: O.RefineKeep(cl), "b2": lambda cl: O.RefineVote(cl, 2),
        "b3": lambda cl: O.RefineVote(cl, 3), "b5": lambda cl: O.RefineVote(cl, 5)}
VER = "c2-D3"


def wrong(groups, leaf_of):
    w = n = 0
    for g in groups:
        cnt = Counter(leaf_of.get(c) for c in g)
        top = cnt.most_common(1)[0][0]
        n += len(g)
        w += sum(v for k, v in cnt.items() if k != top)
    return w / n if n else 0.0


def stream(clients, M, leaves, own):
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    acc = defaultdict(int)
    seq = []
    for i in range(len(M)):
        for n in own[i]:
            acc[n] += 1
        seq.append(dict(acc))
    rows = []
    for nm, mk in OPTS.items():
        R = mk(clients)
        tr = Track(clients, leaves, len(M))
        for i in range(len(M)):
            t = time.perf_counter()
            R.add(*M[i])
            dt = time.perf_counter() - t
            G = [g for g in R.block.values() if g]
            tr.update(i, G, set(R.of), seq[i], dt)
            if (i + 1) in KS or i == len(M) - 1:
                tr.scores[i + 1]["wrong"] = wrong(G, leaf_of)
        rows.append({"reader": f"hard-{nm}", "ver": VER, "level": None, **tr.result()})
    return rows


def emu_part(args):
    line, jline = args
    r = json.loads(line)
    j = json.loads(jline) if jline else None
    leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
    ev = r["cands"]["E1-0.5"]
    own = [{h for h in e.get("hot", []) if h in leaves} for e in ev]
    M = RE.emu_marks(r, j, VER)
    return {"run": r["run"], "set": "emu", "clients": len(r["clients"]), "leaves": {n: len(m) for n, m in leaves.items()},
            "rows": stream(list(r["clients"]), M, leaves, own)}


def sim_part(rd):
    rd = Path(rd)
    clients, events, leaves, hot, own, marks = RE.sim_inputs(rd)
    return {"run": rd.name, "set": "sim", "clients": len(clients), "leaves": {n: len(m) for n, m in leaves.items()},
            "rows": stream(clients, marks[VER], leaves, own)}


def main(jobs):
    import nprc_emu as NE
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "opts-rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    F = {json.loads(x)["run"]: x for x in (HERE / "dm-feat3.jsonl").read_text().splitlines() if x.strip()}
    emu = [(x, F.get(json.loads(x)["run"])) for x in NE.in_scope_multi() if json.loads(x)["run"] not in done]
    sims = [str(p.parent.parent) for p in sorted((ROOT / "simulation" / "runs").rglob("qdelay-ticks.npz"))
            if p.parent.parent.name not in done]
    with Pool(jobs) as p, f.open("a") as fh:
        for res in p.imap_unordered(emu_part, emu):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
        for res in p.imap_unordered(sim_part, sims):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
            print("done", res["run"], flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
