#!/usr/bin/env python3
"""FlowBot radius 0.2 against 0.4, preliminary (note FB-2, 2026-11-28). fb_score.py unchanged; its reader is reused
with two methods: fb9 = radius 0.2 (FB/out/<run>.v9.json, the chain's output) and fb4 = radius 0.4
(FB/out-r04/<run>.v9.json, fb_batch_r.py). Both read at the current event closes (c7 caches, own events as they are
stored there), exactly as fb_score.py.

    fb_score_r.py rows [--jobs N]  -> FB/rows-r04.jsonl
    fb_score_r.py report           -> FB/fb2-radius.md, FB/fb2-radius.csv
"""
from __future__ import annotations

import csv
import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fb_score as S  # noqa: E402

OUT4 = HERE / "out-r04"
ROWS = HERE / "rows-r04.jsonl"
S.FBM = (("fb9", "FlowBot radius 0.2 (published code)"), ("fb4", "FlowBot radius 0.4 (paper)"))


def labels_of(name):
    cl = (S.OUT / f"{name}.clients").read_text().split()
    cl4 = (OUT4 / f"{name}.clients").read_text().split()
    assert cl == cl4, name
    out = {}
    for m, f in (("fb9", S.OUT / f"{name}.v9.json"), ("fb4", OUT4 / f"{name}.v9.json")):
        r = json.loads(f.read_text())
        out[m] = [(t, w, [[cl[fl], lab] for fl, lab in labs]) for t, w, labs in r["windows"]]
    return out, {}


S.labels_of = labels_of

SETS = [("emulation list 77", lambda s: s == "emulation"), ("emulation list 107 (A.4 runs)", lambda s: s == "emulation, held-out"),
        ("emulation pooled 184", lambda s: s in ("emulation", "emulation, held-out")),
        ("K6 E2 (GOP)", lambda s: s.startswith("K6 E2")), ("K6 E3 (CoDel / fq_codel)", lambda s: s.startswith("K6 E3")),
        ("together, 6 remaining", lambda s: s.startswith("scope-excluded")), ("simulation 100 clients", lambda s: s == "simulation, 100 clients")]


def report():
    sys.path[:0] = [str(HERE.parent / "C7")]
    import c7report as R7
    rows = [json.loads(x) for x in ROWS.read_text().splitlines() if x.strip()]
    bad = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    L = ["PRELIMINARY: read at the current event closes (detector v3 / frozen-detector event lists as cached, own events "
         "as stored in those caches). All baseline rows are read again after the detector level is chosen.", "",
         f"Rows {len(rows)}, errors {len(bad)}.", "",
         "| set | runs | radius | end F1 | mean F1 | exact / true leaves | clients outside (share) |", "|---|---|---|---|---|---|---|"]
    C = []
    for name, pred in SETS:
        rs = [r for r in rows if pred(r["set"])]
        if not rs:
            continue
        for m, lab in S.FBM:
            it = [({"events": r["events"], "leaves": r["leaves"]}, r["fb"][m]) for r in rs]
            e, mm = R7.fb_end_mean(it)
            fs = R7.frag_sum([x["frag"] for _, x in it])
            few = " (few runs)" if len(rs) < 3 else ""
            L.append(f"| {name}{few} | {len(rs)} | {lab} | {e:.3f} | {mm:.3f} | {fs['exact']} / {fs['leaves']} | "
                     f"{fs['outside']} ({fs['outside'] / max(1, fs['clients']):.3f}) |")
            C.append([name, len(rs), lab, e, mm, fs["exact"], fs["leaves"], fs["outside"], fs["clients"]])
    (HERE / "fb2-radius.md").write_text("\n".join(L) + "\n")
    with open(HERE / "fb2-radius.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["set", "runs", "method", "end F1", "mean F1", "exact", "true leaves", "outside", "clients"])
        w.writerows(C)
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "rows":
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
        its = S.event_items()
        names = {p.name.split(".v9.json")[0] for p in OUT4.glob("*.v9.json")}
        todo = [its[n] for n in sorted(names) if n in its]
        print(len(todo), "runs with both outputs and an event list;", len(names) - len(todo), "without event list", flush=True)
        with Pool(jobs, maxtasksperchild=8) as p, ROWS.open("w") as fh:
            for r in p.imap_unordered(S.row_w, todo):
                fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
                if "error" in r:
                    print("  ", r["run"], r["error"], flush=True)
    elif a[0] == "report":
        report()
