#!/usr/bin/env python3
"""POST-HOC (user 2026-11-20, item D): per L1 / L2 run, from explain/rows.jsonl and fb/rows.jsonl (no new computation):
matrix cell shares 1 / 0 / NA (no-ack, in-alarm, absent), highest root log E and its event, first accepted split,
grouping events per stimulus episode (events with t0 inside the episode's [start, end]) and between episodes."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "disconnect-2026-11-20"))


def load(p):
    return {r["run"]: r for r in (json.loads(x) for x in p.read_text().splitlines() if x.strip()) if "error" not in r}


def shares(r):
    c = Counter()
    for m in r["matrix"]:
        for part in ("own", "other"):
            for k, v in m[part].items():
                c[k] += v
    n = sum(c.values())
    return {k: c[k] / n for k in ("1", "0", "NA:no-ack", "NA:in-alarm", "NA:absent")}, n


def root_stats(tr):
    le = [(t["i"], t["tests"][0]["logE"], t["tests"][0]["thr_logE"]) for t in tr if t["tests"]]
    best = max(le, key=lambda z: z[1]) if le else None
    acc = [t["i"] for t in tr if t["tests"] and t["tests"][0]["accepted"]]
    any_acc = [t["i"] for t in tr if any(x["accepted"] for x in t["tests"])]
    return best, (acc[0] if acc else None), len(acc), len(tr)


def episodes(fb):
    ep = sorted({(float(s["start"]), float(s["end"])) for s in fb["stim"]})
    return ep


def per_episode(fb, ep):
    t = np.array([e["t0"] for e in fb["events"]["E1-0.5"]])
    inside = [int(((t >= a) & (t <= b)).sum()) for a, b in ep]
    outside = int(len(t) - sum(inside))
    return inside, outside


def diag_path(run):
    import diag
    return next(r["path"] for r in diag.a4_rows() if r["run"] == run)


def main():
    ex, fbr = load(HERE / "explain" / "rows.jsonl"), load(HERE / "fb" / "rows.jsonl")
    L = ["| run | events | 1 | 0 | NA no-ack | NA in-alarm | NA absent | NPR-B max root log E (event) | NPR-B root "
         "accepted (first; n events) | NPR-A max root log E (event) | NPR-A root accepted (first; n) | 4-leaf split "
         "B / A | events per episode p50 [min-max] (episodes) | events between episodes | clients ended early "
         "(of video clients): client run-time s, reason, reconnected, absent share |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    import disconnect as dc
    dis = {}
    for run in sorted(ex):
        r, fb = ex[run], fbr.get(run)
        d = dc.scan(Path(fb["path"]) if fb and "path" in fb else Path(diag_path(run)))
        dis[run] = d
        dtxt = (f"{len(d['early'])}: " + "; ".join(f"{e['client']} {e['t_s']} s, {' / '.join(e['reason'])}, "
                f"{'back ' + str(e['t_back_s']) if e['reconnected'] else 'no'}, {e['absent_share']:.2f}"
                for e in d["early"])) if d.get("early") else "0"
        sh, _ = shares(r)
        cells = []
        for name in ("NPR-B", "NPR-A"):
            best, first, nacc, n = root_stats(r["readers"][name]["trace"])
            cells.append(f"{best[1]:.2f} ({best[0]})" if best else "-")
            cells.append(f"{first if first else 'never'}; {nacc}")
        ep = episodes(fb) if fb else []
        ins, outs = per_episode(fb, ep) if fb else ([], None)
        epc = f"{int(np.median(ins))} [{min(ins)}-{max(ins)}] ({len(ins)})" if ins else "-"
        L.append(f"| {run} | {len(r['matrix'])} | " + " | ".join(f"{sh[k]:.3f}" for k in
                 ("1", "0", "NA:no-ack", "NA:in-alarm", "NA:absent")) + " | " + " | ".join(cells) + " | "
                 f"{r['readers']['NPR-B']['first_4leaf_event'] or 'never'} / {r['readers']['NPR-A']['first_4leaf_event'] or 'never'}"
                 f" | {epc} | {outs} | {dtxt} |")
    txt = "\n".join(L) + "\n"
    (HERE / "summary-d.md").write_text(txt)
    (HERE / "summary-d-disconnect.json").write_text(json.dumps(dis, indent=1))
    print(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
