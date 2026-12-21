#!/usr/bin/env python3
"""Mark version c2z (user 2026-11-23, measurement only; refine_eval.py): hard reader, unchanged, on every data set
with a, b, c-D3, c2-D3, c3-D3 and c2z-D3, the tables of fb_report.py; plus, per run, the delay rule's 1s among the
clients that did not alarm, split into members / non-members of the congested leaves (window rule) = wrong 1s.

    c2z_eval.py [--jobs N]   -> refine/vote6/{emu,sim}-rows.jsonl (resumable), then fb_report.py vote6
"""
import json
import sys
from pathlib import Path

import c3_eval as C

C.VE.VERS = ("a", "b", "c-D3", "c2-D3", "c3-D3", "c2z-D3")
C.OUT = C.HERE / "refine" / "vote6"


def wrong1_emu(r, marks):
    tr = r["truth"]
    cl = set(r["clients"])
    d1n = d1m = 0
    for i, e in enumerate(r["cands"]["E1-0.5"]):
        mem = set()
        for h in e.get("hot", []):
            if h in tr:
                mem |= set(tr[h]["members"])
        rose = marks["c2z-D3"][i][0] - set(e["ones"])
        d1m += len(rose & mem & cl)
        d1n += len(rose - mem)
    return {"delay1_members": d1m, "delay1_nonmembers": d1n}


_emu, _sim = C.emu_part, C.sim_part


def emu_part(args):
    res = _emu(args)
    line, jline, sbline = args
    r = json.loads(line)
    j = json.loads(jline) if jline else None
    res["wrong1"] = wrong1_emu(r, {"c2z-D3": C.RE.emu_marks(r, j, "c2z-D3")})
    return res


def sim_part(rd):
    res = _sim(rd)
    import sim_groups as SG
    rd = Path(rd)
    clients, events, leaves, hot, own, marks = C.RE.sim_inputs(rd)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    cs = set(clients)
    d1n = d1m = 0
    for i, e in enumerate(events):
        t0 = e["t0"]
        ns = {x["target"] for x in w if x["start"] - 0.5 <= t0 <= x["end"] + 0.5}
        ns = {n for n in ns if n == "up" or n in leaves}
        mem = set(cs) if "up" in ns else set().union(*[leaves[n] for n in ns]) if ns else set()
        rose = marks["c2z-D3"][i][0] - set(e["ones"])
        d1m += len(rose & mem)
        d1n += len(rose - mem)
    res["wrong1"] = {"delay1_members": d1m, "delay1_nonmembers": d1n}
    return res


C.emu_part, C.sim_part = emu_part, sim_part

if __name__ == "__main__":
    a = sys.argv[1:]
    C.main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
