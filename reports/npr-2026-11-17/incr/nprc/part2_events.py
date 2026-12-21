#!/usr/bin/env python3
"""Part 2, items 5 and 4 (user note 2026-11-23); measurement only, events rebuilt as in evwin.py (same code).

Item 5: per data set and window, planned events (evwin.planned_groups) with no event split by why:
  joined   = an event whose t0 lies in another planned event holds alarm onsets of this planned event (as evwin's
             'joins': onset of a covered client inside a window of this planned event, 0.5 s tolerance), and that event
             holds onsets of two or more planned events;
  absorbed = onsets of this planned event sit only in events whose t0 lies in another planned event's window (the event
             is assigned there by evwin's rule) and that hold onsets of this planned event only;
  silent   = no onset of any event belongs to this planned event.
  Also: planned events that HAVE an event but are joined with another planned event in some event (counted under
  'has event', not under 'no event').
Item 4: alarm-start spread per (leaf, planned congestion) as spread.py, at W 0.5 (onsets do not depend on W), with run,
  leaf, queue type, variant, cell, u, d, size per pair. -> refine/part2/events-rows.jsonl

    part2_events.py --jobs N
"""
import csv
import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import evwin as EV  # noqa: E402

OUT = HERE / "refine" / "part2"


def planned_why(events, wins, members_of):
    G = EV.planned_groups(wins)

    def group_at(t, c=None):
        best = None
        for gi, g in enumerate(G):
            for s, e, tg in g:
                if s - 0.5 <= t <= e + 0.5 and (c is None or c in members_of(tg)):
                    if best is None or G[best][0][0] < g[0][0]:
                        best = gi
        return best
    has = [0] * len(G)
    onset_in = [set() for _ in G]   # event indices holding onsets of the group
    joined_in = [False] * len(G)
    for i, e in enumerate(events):
        gi = group_at(e["t0"])
        if gi is not None:
            has[gi] += 1
        gs = {group_at(t, c) for c, t in e["m"].items()} - {None}
        for g in gs:
            onset_in[g].add(i)
            if len(gs) >= 2:
                joined_in[g] = True
    none = [g for g in range(len(G)) if has[g] == 0]
    return {"planned": len(G), "none": len(none),
            "none_joined": sum(1 for g in none if joined_in[g]),
            "none_absorbed": sum(1 for g in none if onset_in[g] and not joined_in[g]),
            "none_silent": sum(1 for g in none if not onset_in[g]),
            "has_joined": sum(1 for g in range(len(G)) if has[g] and joined_in[g])}


def spread_pairs(onsets, wins, leaves, info):
    out = []
    for g in EV.planned_groups([w for w in wins if w[2] in leaves]):
        for n in sorted({w[2] for w in g}):
            mem = leaves[n]
            ws = [w for w in g if w[2] == n]
            first = {}
            for c, t in onsets:
                if c in mem and any(s - 0.5 <= t <= e + 0.5 for s, e, *_ in ws):
                    if c not in first or t < first[c]:
                        first[c] = t
            v = sorted(first.values())
            out.append({**info, "leaf": n, "size": len(mem), "start": ws[0][0], "alarming": len(v),
                        "spread": v[-1] - v[0] if len(v) >= 2 else None, **(ws[0][3] if len(ws[0]) > 3 else {})})
    return out


def emu_one(line):
    from runpath import run_dir
    r = json.loads(line)
    rd = run_dir(r["campaign"], r["run"])
    clients = set(r["clients"])
    tr = r["truth"]
    leaves = {n: set(v["members"]) & clients for n, v in tr.items() if v["level"] == "leaf"}
    rows = list(csv.DictReader(open(rd / "v3-stimuli.csv")))
    wins = [(float(x["start"]), float(x["end"]), x["target"]) for x in rows if x["target"] in tr]
    winx = [(float(x["start"]), float(x["end"]), x["target"],
             {"cell": x.get("cell"), "u": x.get("u_nominal"), "d": x.get("d")}) for x in rows if x["target"] in tr]
    mem_of = lambda tg: set(tr[tg]["members"]) & clients  # noqa: E731
    res = {"run": r["run"], "set": "emulation", "aqm": r.get("aqm"), "variant": r.get("variant"), "block": r.get("block"),
           "topology": r.get("type"), "why": {}, "spread": []}
    for W in EV.WS:
        _, raw = EV.emu_events(rd, W)
        res["why"][str(W)] = planned_why(raw, wins, mem_of)
        if W == 0.5:
            ons = [(c, t) for e in raw for c, t in e["m"].items() if c in clients]
            res["spread"] = spread_pairs(ons, winx, leaves, {"run": r["run"], "aqm": r.get("aqm"),
                                                              "variant": r.get("variant"), "block": r.get("block")})
    return res


def sim_one(rd):
    import r1
    import sim_groups as SG
    rd = Path(rd)
    clients, _, leaves = SG.setup(rd)
    cs = set(clients)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    plan = json.loads(SG.read_text(rd / "v3-plan.json"))
    topo = {n: set(c) & cs for n, (lv, c) in r1.topo_sets(plan).items()}
    mem_of = lambda tg: cs if tg == "up" else topo.get(tg, set())  # noqa: E731
    wins = [(x["start"], x["end"], x["target"]) for x in w if x["target"] == "up" or x["target"] in topo]
    ons = [o for o in EV.EL.sim_onsets(rd) if o["flow"] in cs]
    q = next((t for t in ("fq_codel", "codel", "pfifo", "pie") if f"-{t}-" in rd.name), None)
    res = {"run": rd.name, "set": EV.sim_set(rd.name, len(clients)), "aqm": q, "why": {}, "spread": []}
    for W in EV.WS:
        raw = [{"t0": f["t0"], "m": {c: o["t"] for c, o in f["m"].items()}} for f in EV.EL.npr0b.form_window(ons, W)]
        res["why"][str(W)] = planned_why(raw, wins, mem_of)
    res["spread"] = spread_pairs([(o["flow"], o["t"]) for o in ons], [(x["start"], x["end"], x["target"]) for x in w],
                                 leaves, {"run": rd.name, "aqm": q})
    return res


def run(x):
    return emu_one(x) if x.startswith("{") else sim_one(x)


def main(jobs):
    import nprc_emu as NE
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "events-rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    emu = [x[0] if isinstance(x, tuple) else x for x in NE.in_scope_multi()]
    sim = [r for r in EV.sim_runs() if EV.sim_set(Path(r).name, 1000 if "n1000" in r else 300 if "n300" in r else 100 if "n100" in r else 0)]
    items = [x for x in emu if json.loads(x)["run"] not in done] + [x for x in sim if Path(x).name not in done]
    with Pool(jobs, maxtasksperchild=4) as p, f.open("a") as fh:
        for res in p.imap_unordered(run, items):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
            print("done", res["run"], flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
