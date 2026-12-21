#!/usr/bin/env python3
"""Scores of FlowBot (FB/out/*.json from fb_batch.py), the same measures as the other baselines and our detector.

    fb_score.py rows [--jobs N]   -> FB/rows.jsonl
    fb_score.py report            -> ../FB-flowbot.md, FB/fb-*.csv (flowbot_report.py)

Grouping: FlowBot's 1.5 s window labels are read exactly as the other baselines (c7.baselines: the latest ended window
at each event close; clients sharing a label with >= 2 clients form a group; FlowBot F1 by own events and the C7
Part 1 fragmentation columns), at the same event closes as the readers (emulation: detector v3 events; simulation:
frozen-detector events), with c7.METHODS / c7._LAB replaced in this process only. 'together' runs also against the
merged-leaf truth (C11, c11.base_second). Rows FB-9 = released setting (9 voters), FB-1 = nearest-neighbour side row.
Detector: FlowBot's stage 1 ('this flow is bottlenecked', random forest per 1.5 s window) as alarm spans per client
(consecutive flagged windows joined), scored with reports/dettab.py unchanged against the step-B truth rows (B
detector tables), next to detector v3's spans on the same runs. Simulation runs have no step-B truth rows: no
detector rows there.
"""
from __future__ import annotations

import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
sys.path[:0] = [str(HERE), str(P1 / "C11"), str(P1 / "C10"), str(P1 / "C7"), str(P1 / "C"), str(P1 / "B"),
                str(REP / "npr-2026-11-17" / "incr" / "nprc"), str(REP / "npr-2026-11-17" / "incr"), str(REP.parent / "scripts"), str(REP)]
OUT = HERE / "out"
ROWS = HERE / "rows.jsonl"
FBM = (("fb9", "FlowBot (released, 9 voters)"), ("fb1", "FlowBot (nearest neighbour, side row)"))


def labels_of(name):
    cl = (OUT / f"{name}.clients").read_text().split()
    out = {}
    for m, v in (("fb9", 9), ("fb1", 1)):
        f = OUT / f"{name}.v{v}.json"
        if not f.exists():
            return None, None
        r = json.loads(f.read_text())
        out[m] = [(t, w, [[cl[fl], lab] for fl, lab in labs]) for t, w, labs in r["windows"]]
        if m == "fb9":
            st = r["stage1"]
    spans = {}
    for t, flags in st:
        for fl, b in flags:
            c = cl[fl]
            sp = spans.setdefault(c, [])
            if b:
                if sp and abs(sp[-1][1] - t) < 1e-6:
                    sp[-1][1] = t + 1.5
                else:
                    sp.append([t, t + 1.5])
    return out, spans


def event_items():
    import c7
    its = {i[2]: i for i in c7.items()}
    for ln in (P1 / "C11" / "build-rows.jsonl").read_text().splitlines():
        b = json.loads(ln)
        if b.get("cfg") == "a" and "error" not in b:
            its[b["run"]] = ("scope-excluded: always congested together", "v3", b["run"], b["cache"], None)
    return its


def _row(item):
    import c7
    import b2
    from gscore import Track
    sset, det, name, cache, _path = item
    lab, spans = labels_of(name)
    if lab is None:
        return {"run": name, "error": "no FlowBot output"}
    d = pickle.loads(Path(cache).read_bytes())
    clients, leaves, own, events = d["clients"], d["leaves"], d["own"], d["events"]
    seq, acc = [], {}
    for i in range(len(events)):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    c7.METHODS = FBM
    c7._LAB = {b2.bare(name): lab}
    base = c7.baselines(name, clients, leaves, events, seq)
    res = {"set": sset, "run": name, "clients": len(clients), "events": len(events), "leaves": {n: len(m) for n, m in leaves.items()},
           "fb": base, "spans": spans}
    if sset.startswith("scope-excluded"):
        import c11
        rows = {json.loads(x)["name"]: json.loads(x) for x in (P1 / "C11" / "rows.jsonl").read_text().splitlines() if x.strip()} \
            if False else None
        c11r = next((json.loads(x) for x in (P1 / "C11" / "rows.jsonl").read_text().splitlines() if f'"{name}"' in x[:400]), None)
        if c11r is not None:
            ML = {k: set(v) for k, v in c11r["second_truth"]["leaves"].items()}
            mof = {n: k for k, v in ML.items() for n in leaves if leaves[n] <= v}
            seq2, acc = [], {}
            for i in range(len(events)):
                for n in {mof[n] for n in own[i] if n in mof}:
                    acc[n] = acc.get(n, 0) + 1
                seq2.append(dict(acc))
            b2.labels = lambda: {b2.bare(name): lab}
            res["fb_merged"] = c11.base_second(name, clients, ML, events, seq2)
            res["merged_leaves"] = {k: len(v) for k, v in ML.items()}
    return res


def row_w(item):
    try:
        return _row(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": item[2], "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "rows":
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
        its = event_items()
        names = {p.name.split(".v9.json")[0] for p in OUT.glob("*.v9.json")}
        todo = [its[n] for n in sorted(names) if n in its]
        print(len(todo), "runs with FlowBot output and an event list;", len(names) - len(todo), "without event list", flush=True)
        with Pool(jobs, maxtasksperchild=8) as p, ROWS.open("w") as fh:
            for k, r in enumerate(p.imap_unordered(row_w, todo), 1):
                fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
                if "error" in r:
                    print("  ", r["run"], r["error"], flush=True)
    elif a[0] == "report":
        import flowbot_report
        flowbot_report.main()
