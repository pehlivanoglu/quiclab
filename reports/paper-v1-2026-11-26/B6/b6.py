#!/usr/bin/env python3
"""B6 (user note 2026-11-26): grouping on the seven 1000-client stage C runs not read before, chosen setting with
the duplicate-record correction (a); comparison readers as refine/corr.

    b6.py build [--jobs N]   -> B6/build-rows.jsonl (corr.sim_build unchanged; pickles in the scratchpad corr-cache)
    b6.py read  [--jobs N]   -> B6/read-rows.jsonl (v3eval.read_one unchanged; the five table readers only)
    b6.py report             -> B6/summary-tables.md

Nothing is added to refine/corr (its tables stay as they are). Pairs for the two-sided reader: refine/corr/pairs.json
(emulation development runs, variant a; unchanged). Set label per run = its stage C cell (the evwin label would pool
L50 / L100 / uneven as "uneven 1000"). The existing uneven r1.a2 row is shown beside them from refine/corr.
Folder state of each run compared before / after; nothing is written into a run folder.
"""
from __future__ import annotations

import json
import re
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
NPRC = REP / "npr-2026-11-17" / "incr" / "nprc"
sys.path[:0] = [str(NPRC), str(REP / "k5-contrib-2026-11-19")]
import corr as X  # noqa: E402
import evwin_report as EVR  # noqa: E402
import k5_contrib as K  # noqa: E402
import v3eval as VE  # noqa: E402

SIM = REP.parent / "simulation" / "runs" / "stageC-quic"
RUNS = [SIM / "quic-C3" / f"sim-C-C3-{c}-n1000-pfifo-{r}" for c, r in
        (("L50", "r1"), ("L50", "r2"), ("L100", "r1"), ("L100", "r2"), ("uneven", "r2"))] + \
       [SIM / "quic-C4" / f"sim-C-C4-L50-n1000-pfifo-{r}" for r in ("r1", "r2")]
ROWS = (("v1 t0.05 95", "**v1 0.05, 95 %**"), ("v1 t0.05 95 pfpair", "v1 0.05, 95 %, counter rate p_fa of pair"),
        ("v1s t0.05 95", "v1s 0.05, 95 %"), ("hard", "hard"), ("err 95", "two-sided, 95 %"))
CL = (("< 10", 2, 9), ("10-49", 10, 49), ("50-199", 50, 199), (">= 200", 200, 10 ** 9))


def label(run: str) -> str:
    m = re.match(r"sim-C-(C\d)-(\w+)-n1000-pfifo-(r\d)", run)
    return f"{m.group(1)} {m.group(2)} 1000" if m else run


def _build(rd):
    try:
        before = K.folder_state(rd)
        res = X.sim_build(rd)
        if K.folder_state(rd) != before:
            raise RuntimeError(f"run folder changed: {rd}")
        for x in res:
            x["set"] = label(rd.name)
        return res
    except Exception as ex:  # noqa: BLE001
        import traceback
        return [{"run": rd.name, "error": repr(ex), "tb": traceback.format_exc()[-2500:]}]


def build(jobs):
    f = HERE / "build-rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip() and '"error"' not in x} if f.exists() else set()
    todo = [r for r in RUNS if r.name not in done]
    print(f"{len(todo)} runs to build", flush=True)
    with Pool(jobs, maxtasksperchild=1) as p, f.open("a") as fh:
        for res in p.imap_unordered(_build, todo):
            for x in res:
                fh.write(json.dumps(x, default=float) + "\n")
            fh.flush()
            print("built", res[0]["run"], res[0].get("error", ""), flush=True)


def read(jobs):
    P = json.loads((X.OUT / "pairs.json").read_text())
    M = [json.loads(x) for x in (HERE / "build-rows.jsonl").read_text().splitlines() if x.strip() and '"error"' not in x]
    keep = {r for r, _ in ROWS}
    items = [(m, [x for x in X.readers(m["cfg"], P) if x[0] in keep]) for m in M if m["cfg"] == "a"]
    with Pool(jobs, maxtasksperchild=1) as p, (HERE / "read-rows.jsonl").open("w") as fh:
        for res in p.imap_unordered(VE.read_one, items):
            fh.write(json.dumps(res, default=float) + "\n")
            fh.flush()
            print("read", res["run"], flush=True)


def cls(i):
    import numpy as np
    out = []
    for _, lo, hi in CL:
        v, nv = [], 0
        for p, x in i:
            for n, sz in p["leaves"].items():
                if lo <= sz <= hi:
                    f = x["first"].get(n)
                    if f:
                        v.append(f[1])
                    else:
                        nv += 1
        out.append("-" if not v and not nv else (f"{np.median(v):.0f} / {np.percentile(v, 90):.0f}" if v else "- / -")
                   + f"; never {nv}/{len(v) + nv}")
    return out


def report():
    import numpy as np
    R = [json.loads(x) for x in (HERE / "read-rows.jsonl").read_text().splitlines() if x.strip()]
    old = [json.loads(x) for x in (X.OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
    old = [p for p in old if p["set"] == "simulation, uneven 1000 clients" and p["cfg"] == "a"]
    for p in old:
        p["set"] = "C3 uneven 1000 (r1.a2, refine/corr)"
    M = {json.loads(x)["run"]: json.loads(x) for x in (HERE / "build-rows.jsonl").read_text().splitlines()
         if x.strip() and '"error"' not in x and json.loads(x)["cfg"] == "a"}
    L = ["# B6: grouping on the seven unread 1000-client stage C runs (user note 2026-11-26)\n", __doc__.strip() + "\n",
         "## Duplicates (a) and events\n", "| run | clients | events | onset records dropped as duplicates (a) |", "|---|---|---|---|"]
    for p in sorted(R, key=lambda p: p["run"]):
        L.append(f"| {p['run']} | {p['clients']} | {p['events']} | {M[p['run']].get('dups', '-')} |")
    L += ["", "## Tables (lead row v1 0.05 / 95 %, correction (a)); few-runs notice: every cell has 1 or 2 runs\n",
          "FlowBot P/R/F1 at k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event "
          "mean / p90; then the separation event per leaf-size class (median / p90 own events; never / leaves).\n"]
    for s in sorted({p["set"] for p in R}) + sorted({p["set"] for p in old}):
        src = [p for p in R + old if p["set"] == s]
        L += [f"### {s} ({len(src)} run{'s' if len(src) != 1 else ''}; FEW RUNS)\n",
              "| reader | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event | "
              + " | ".join(c[0] for c in CL) + " |", "|---|---|---|---|---|---|---|" + "---|" * len(CL)]
        for rd, lab in ROWS:
            it = [(p, x) for p in src for x in p["rows"] if x["reader"] == rd]
            if it:
                c = np.concatenate([np.array(x["cost_ms"]) for _, x in it])
                L.append(f"| {lab} | {EVR.fb_row(it)} | {1000 * c.mean():.0f} / {1000 * np.percentile(c, 90):.0f} | "
                         + " | ".join(cls(it)) + " |")
        L.append("")
    (HERE / "summary-tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    j = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2
    {"build": lambda: build(j), "read": lambda: read(j), "report": report}[a[0]]()
