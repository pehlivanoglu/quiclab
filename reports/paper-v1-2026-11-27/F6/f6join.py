#!/usr/bin/env python3
"""FREEZE-6 / answer to D5 item 3: the per-second table of D5 Part 3 (join runs) at n = 6 (G 72). The join runs are
all at 30 fps, so the frame interval is the fixed 33 ms tick of shadow_v3_n6 and only the level changes.
D5/d5join.py is run unchanged in this process with shadow_v3.G_REF set to shadow_v3_n6.G_REF (in memory only).

    f6join.py [--jobs N]   -> scratchpad f6/join-rows.jsonl ; f6join.py table -> F6/join-table.md
"""
from __future__ import annotations

import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "D5")]
import d5join as J  # noqa: E402

OUT = J.C.SCR.parent / "f6" / "join-rows.jsonl"


def init():
    import shadow_v3 as V
    import shadow_v3_n6 as N6
    V.G_REF = N6.G_REF


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "table":
        import d5report as R
        R.SCR = OUT.parent.parent
        src = OUT
        orig = R.jl
        R.jl = lambda p: orig(src) if Path(p).name == "join-rows.jsonl" else orig(p)
        R.HERE = HERE
        R.join()
        (HERE / "tables-join.md").rename(HERE / "join-table.md")
        sys.exit()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    ls = [x for x in J.C.lines() if '"type": "sjoin"' in x[:600] or '"type": "hjoin"' in x[:600]]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with Pool(jobs, initializer=init, maxtasksperchild=10) as p, OUT.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(J.row_w, ls), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(k, r["run"], r.get("error", ""), flush=True)
