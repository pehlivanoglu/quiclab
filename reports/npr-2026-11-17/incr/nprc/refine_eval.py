#!/usr/bin/env python3
"""Refinement reader on the existing data (user 2026-11-22, items A and B). Read-only on runs; outputs here.

    refine_eval.py emu [--jobs N] [--churn]     -> refine/emu-rows[-churn].jsonl  (77 multi-leaf in-scope runs)
    refine_eval.py alone [--jobs N]             -> refine/alone-rows.jsonl       (true leaf taken alone, 263 runs)
    refine_eval.py sim [--jobs N] [--churn]     -> refine/sim-rows[-churn].jsonl (stage C runs with qdelay-ticks)
    refine_eval.py report                       -> refine/refine.md

Versions: a (plan sets), b (alarm matrix), c-D1 / c-D2 / c-D3 (delay-confirmed; the detector's F1 input;
PROVISIONAL settings of dm_eval.py), c2-D1 / c2-D2 / c2-D3 (2026-11-23: a client that alarmed in the event is always
1; the delay rule decides only for clients that did not alarm: rose 1, flat 0, otherwise NA), c3-D1 / c3-D2 / c3-D3
(2026-11-23: c2, and a client whose alarm is already on at the event's t0 is NA, as the alarm matrix treats it,
whatever the delay rule says). See refine.py.
Own events of a leaf (FLAG): events whose plan hot sets name the leaf itself (emulation: the event's 'hot' list;
simulation: a plan window of the leaf containing t0 + 0.5 s). Upper-level (e.g. 'up') events are tree events, not
own events.
Churn (user answer 3; N1-N5 closed, sjoin / hjoin are load ramps): 10 % of the clients join at one third of the
run's events and another 10 % leave at two thirds (FLAG: shares 10 % / 10 %), drawn with
random.Random(f"{run}:churn:20261122"); a joining client's marks are ignored before it joins.
"""
import json
import random
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "refine"
sys.path[:0] = [str(HERE), str(HERE.parent)]
import os  # noqa: E402
os.environ.setdefault("DM_INPUT", "f1")
import refine as RF  # noqa: E402

VERS = ("a", "b", "c-D1", "c-D2", "c-D3")
C2_VERS = ("c2-D1", "c2-D2", "c2-D3")   # user 2026-11-23: alarm always 1, delay rule only for non-alarming clients
C3_VERS = ("c3-D1", "c3-D2", "c3-D3")
C2Z_VERS = ("c2z-D3",)   # user 2026-11-23, measurement only: alarm 1, delay rose 1, every other client 0 (no NA)   # user 2026-11-23: c2, and a client whose alarm is already on at t0 is NA
ROOT = HERE.parents[3]


def churn_plan(run, clients, n_events):
    rng = random.Random(f"{run}:churn:20261122")
    cs = sorted(clients)
    rng.shuffle(cs)
    k = max(1, round(0.1 * len(cs)))
    return {"join": {c: n_events // 3 for c in cs[:k]}, "leave": {c: (2 * n_events) // 3 for c in cs[k:2 * k]}}


# -------------------------------------------------------------------------------------------- emulation
def emu_marks(r, j, ver, spans=None):
    """spans (client -> alarm spans) is needed for c3 only."""
    import dm_eval as E
    clients = list(r["clients"])
    tr = r["truth"]
    ev = r["cands"]["E1-0.5"]
    feats = {e["i"]: e for e in j["events"]} if j else {}
    M = []
    for i, e in enumerate(ev):
        if ver == "a":
            ins = set()
            for h in e.get("hot", []):
                if h in tr:
                    ins |= set(tr[h]["members"])
            ins &= set(clients)
            M.append((ins, set(clients) - ins, set()))
            continue
        ones, na = set(e["ones"]), set(e["na"])
        if ver == "b":
            M.append((ones & set(clients), set(clients) - ones - na, na & set(clients)))
            continue
        st = E.SETTINGS[ver.split("-")[1]]
        fe = feats.get(i, {}).get("c", {})
        ins, out, nas = set(), set(), set()
        c2 = ver.startswith("c2-") or ver.startswith("c3-")
        on_t0 = {c for c, sp in (spans or {}).items() if any(a <= e["t0"] <= b for a, b in sp)} \
            if ver.startswith("c3-") else set()
        for c in clients:
            fc = fe.get(c)
            m = None if fc is None else E.mark(fc, st)
            if ver.startswith("c2z-"):      # c2z: alarm 1, delay rose 1, everyone else 0
                (ins if (c in ones or m == 1) else out).add(c)
                continue
            if c2 and c in ones:            # c2: an alarming client is always 1; the delay rule decides the others
                ins.add(c)
            elif c in on_t0:                # c3: alarm already on at t0 -> NA, whatever the delay rule says
                nas.add(c)
            elif m == 0:
                out.add(c)
            elif m == 1:
                ins.add(c)
            elif c in ones and not c2:
                ins.add(c)
            else:
                nas.add(c)
        M.append((ins, out, nas))
    return M


def emu_part(args):
    line, jline, churn = args
    r = json.loads(line)
    j = json.loads(jline) if jline else None
    clients = list(r["clients"])
    tr = r["truth"]
    leaves = {n: set(v["members"]) for n, v in tr.items() if v["level"] == "leaf"}
    ev = r["cands"]["E1-0.5"]
    own = [{h for h in e.get("hot", []) if h in leaves} for e in ev]
    ch = churn_plan(r["run"], clients, len(ev)) if churn else None
    out = []
    for ver in VERS:
        M = emu_marks(r, j, ver)
        res = RF.run_stream(clients, ev, lambda i: M[i], leaves, lambda i: own[i], ch)
        res.pop("unplaced_series", None)
        out.append({"run": r["run"], "aqm": r.get("aqm"), "ver": ver, "events": len(ev),
                    "leaves": {n: len(m) for n, m in leaves.items()}, **res})
    return out


def alone_part(args):
    line, jline = args
    import emu_split
    r = json.loads(line)
    if "error" in r or not r["truth"]:
        return []
    j = json.loads(jline) if jline else None
    res = []
    for ver in ("b", "c-D1", "c-D2", "c-D3"):
        M = emu_marks(r, j, ver) if (ver == "b" or j) else None
        if M is None:
            continue
        ev = r["cands"]["E1-0.5"]
        for n, mem, single, _ in emu_split.leaf_seqs(r):
            ms = set(mem)
            idx = [i for i, e in enumerate(ev) if set(e["ones"]) & ms]
            seq = [(M[i][0] & ms, M[i][1] & ms, M[i][2] & ms) for i in idx]
            for order in range(21):
                s = list(seq)
                if order:
                    random.Random(order - 1).shuffle(s)
                R = RF.Refine(sorted(ms))
                split5 = None
                for k, (a_, b_, c_) in enumerate(s, 1):
                    R.add(a_, b_, c_)
                    whole = len(R.groups()) == 1 and R.groups()[0] == frozenset(R.placed()) and len(R.placed()) == len(ms)
                    if k == 5:
                        split5 = not whole
                whole = len(R.groups()) == 1 and len(R.placed()) == len(ms)
                res.append({"run": r["run"], "ver": ver, "size": len(ms), "single": single, "perm": order,
                            "split5": split5, "split_end": not whole, "events": len(s),
                            "blocks_end": sorted((len(g) for g in R.block.values()), reverse=True)})
    return res


def emu(jobs, churn):
    import nprc_emu as NE
    F = {json.loads(x)["run"]: x for x in (HERE / "dm-feat3.jsonl").read_text().splitlines() if x.strip()}
    todo = [(x, F.get(json.loads(x)["run"]), churn) for x in NE.in_scope_multi()]
    OUT.mkdir(exist_ok=True)
    with Pool(jobs) as p, (OUT / f"emu-rows{'-churn' if churn else ''}.jsonl").open("w") as fh:
        for res in p.imap_unordered(emu_part, todo):
            for x in res:
                fh.write(json.dumps(x) + "\n")


def alone(jobs):
    F = {json.loads(x)["run"]: x for x in (HERE / "dm-feat3.jsonl").read_text().splitlines() if x.strip()}
    lines = [x for x in (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines() if x.strip()]
    OUT.mkdir(exist_ok=True)
    with Pool(jobs) as p, (OUT / "alone-rows.jsonl").open("w") as fh:
        for res in p.imap_unordered(alone_part, [(x, F.get(json.loads(x)["run"])) for x in lines]):
            for x in res:
                fh.write(json.dumps(x) + "\n")


# -------------------------------------------------------------------------------------------- simulation
def sim_inputs(rd, load=None):
    """clients, events, leaves, hot / own sets per event and the marks of every version (shared with vote_eval)."""
    import dm_sim as DS
    import sim_groups as SG
    clients, events, leaves = SG.setup(rd)
    names, T, Q, spans = load if load else DS.load(rd)
    mats, _ = DS.build_matrix(names, T, Q, spans, events, clients, DS.gop_of(rd), ("D1", "D2", "D3"))
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    cs = set(clients)
    hot = [{x["target"] for x in w if x["start"] <= e["t0"] <= x["end"] + 0.5} for e in events]
    own = [{h for h in hs if h in leaves} for hs in hot]
    marks = {}
    for ver in VERS + C2_VERS + C3_VERS + C2Z_VERS:
        M = []
        for i, e in enumerate(events):
            ones, na = set(e["ones"]) & cs, set(e["na"]) & cs
            if ver == "a":
                ins = set(cs) if "up" in hot[i] else set().union(*[leaves[h] for h in own[i]]) if own[i] else set()
                M.append((ins, cs - ins, set()))
            elif ver == "b":
                M.append((ones, cs - ones - na, na))
            else:
                D = mats[ver.split("-")[1]][i]
                d1, dna = set(D["ones"]), set(D["na"])
                d0 = cs - d1 - dna
                if ver.startswith("c2-"):       # alarming clients always 1; delay rule for the others
                    M.append((ones | d1, d0 - ones, dna - ones))
                elif ver.startswith("c2z-"):    # alarm 1, delay rose 1, every other client 0 (no NA)
                    M.append((ones | d1, cs - ones - d1, set()))
                elif ver.startswith("c3-"):     # c2, and clients whose alarm is already on at t0 are NA
                    on = {c for c in cs - ones if any(a <= e["t0"] <= b for a, b in spans.get(c, []))}
                    M.append((ones | (d1 - on), d0 - ones - on, (dna - ones) | on))
                else:
                    ins = d1 | ((ones & dna))
                    M.append((ins, d0, dna - ones))
        marks[ver] = M
    return clients, events, leaves, hot, own, marks


def sim_part(args):
    rd, churn = args
    rd = Path(rd)
    clients, events, leaves, hot, own, marks = sim_inputs(rd)
    ch = churn_plan(rd.name, clients, len(events)) if churn else None
    out = []
    for ver in VERS:
        M = marks[ver]
        res = RF.run_stream(clients, events, lambda i: M[i], leaves, lambda i: own[i], ch)
        out.append({"run": rd.name, "ver": ver, "events": len(events), "clients": len(clients),
                    "leaves": {n: len(m) for n, m in leaves.items()}, **res})
    return out


def sim(jobs, churn):
    runs = sorted(str(p.parent.parent) for p in (ROOT / "simulation" / "runs").rglob("qdelay-ticks.npz"))
    OUT.mkdir(exist_ok=True)
    f = OUT / f"sim-rows{'-churn' if churn else ''}.jsonl"
    done = set()
    if f.exists():
        done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()}
    todo = [(r, churn) for r in runs if Path(r).name not in done]
    with Pool(jobs) as p, f.open("a") as fh:
        for res in p.imap_unordered(sim_part, todo):
            for x in res:
                fh.write(json.dumps(x) + "\n")
            fh.flush()


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2
    churn = "--churn" in a
    if a[0] == "emu":
        emu(jobs, churn)
    elif a[0] == "alone":
        alone(jobs)
    elif a[0] == "sim":
        sim(jobs, churn)
