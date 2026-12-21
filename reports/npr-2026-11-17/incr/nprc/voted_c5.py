#!/usr/bin/env python3
"""Voted reader (vote.py, unchanged; levels vote_eval.LEVELS) on a C5 run with marks b and c2z-D3 at the frozen E1-0.5
events (user 2026-11-23); hard reader rows next to it; time per event (reader add + report, ms).

    voted_c5.py RUN_DIR   -> refine/evwin/voted-<run>.jsonl and .md
"""
import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import refine_eval as RE  # noqa: E402
import vote_eval as VE  # noqa: E402
import fb_report as FB  # noqa: E402

VE.VERS = ("b", "c2z-D3")
VE.VOTED_VERS = ("b", "c2z-D3")
OUT = HERE / "refine" / "evwin"


def main(rd):
    rd = Path(rd)
    clients, events, leaves, hot, own, marks = RE.sim_inputs(rd)
    rows, _ = VE.run_readers(clients, len(events), marks, None, leaves, own, npr=False, voted=True)
    r = {"run": rd.name, "clients": len(clients), "events": len(events), "leaves": {n: len(m) for n, m in leaves.items()}}
    (OUT / f"voted-{rd.name}.jsonl").write_text(json.dumps({**r, "rows": rows}) + "\n")
    report(rd.name)


def report(name):
    d = json.loads((OUT / f"voted-{name}.jsonl").read_text())
    rows = d["rows"]
    r = {k: d[k] for k in ("run", "clients", "events", "leaves")}
    rd, clients, events = Path(name), range(d["clients"]), range(d["events"])
    L = [f"# Voted reader on {rd.name} (E1-0.5 frozen, {len(events)} events, {len(clients)} clients)\n",
         "Levels (s, m) as vote_eval.LEVELS. FlowBot P/R/F1 by own events k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : "
         "true leaves | not placed | time per event ms mean / p50 / p90 / max (voted: add + report at this level).\n",
         "| reader | level | marks | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | ms per event |",
         "|---|---|---|---|---|---|---|---|---|"]
    tl = sum(1 for v in r["leaves"].values() if v >= 2)
    for x in rows:
        fb = FB.own_fb([(r, x)])
        e = FB.at(x["scores"], "end")
        c = np.array(x["cost_ms"])
        L.append(f"| {x['reader']} | {x['level'] or '-'} | {x['ver']} | " + " / ".join(FB.fmt3(fb.get(k)) for k in FB.KO)
                 + f" | {FB.fmt3(fb.get('end'))} | {FB.fmt3(fb.get('mean'))} | {e['groups']} : {tl} | {e['unplaced']:.3f} | "
                 f"{c.mean():.2f} / {np.percentile(c, 50):.2f} / {np.percentile(c, 90):.2f} / {c.max():.2f} |")
    (OUT / f"voted-{rd.name}.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    report(Path(sys.argv[2]).name) if sys.argv[1] == "report" else main(sys.argv[1])
