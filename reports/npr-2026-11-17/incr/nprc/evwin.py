#!/usr/bin/env python3
"""Event window sweep (user note 2026-11-23, items 2-6; measurement only, nothing in use changes).

The event list is rebuilt with the event window W = 0.5 (frozen), 1.0, 1.5, 2.0, 2.5 s, same rule otherwise
(npr0b.form_window, anchored at the first onset; NA by the STEP 0 rules), time only. Per W the delay rule D3 is
recomputed on the new events (same settings, same code) and the unchanged hard reader is run with marks b, c2-D3,
c2z-D3, scored by gscore.Track under two own-event rules:
  'now'  - as now: emulation = leaf in the event's GT 'hot' list; simulation = a plan window of the leaf has
           start <= t0 <= end + 0.5 s;
  'tol'  - plus t0 up to 0.5 s before the planned window start (simulation: start - 0.5 <= t0 <= end + 0.5;
           emulation: 'now' or a v3-stimuli.csv window of the leaf with start - 0.5 <= t0 <= end + 0.5 (FLAG)).
Sources: emulation = npr0b._worker of reports/npr-step0b-2026-11-17 (the code that wrote the stored rows; detector
replay into a temp dir, nothing written to the run) with form_window's W replaced; features = dmatrix.run_one
(DM_INPUT f1, as dm-feat3). Simulation = the stored frozen onsets (sim/events-E0.json members + sim/episodes-v2-owd
.json ends, evwin_lib.py); NA = 'in-alarm' only (FLAG: the stored lists also hold <= 76 'no-ack' client-events per
run, <= 0.1 %, not rebuilt). W = 0.5 is checked against the stored events (counts in 'check').

    evwin.py [--jobs N]   -> refine/evwin/{emu,sim}-rows.jsonl (resumable), then evwin_report.py
"""
import importlib.util
import json
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import refine as RF  # noqa: E402,F401
import refine_eval as RE  # noqa: E402
import vote_eval as VE  # noqa: E402
import evwin_lib as EL  # noqa: E402

WS = (0.5, 1.0, 1.5, 2.0, 2.5)
VERS = ("b", "c2-D3", "c2z-D3")
OUT = HERE / "refine" / "evwin"
ROOT = HERE.parents[3]
VE.VERS = VERS


# ----------------------------------------------------------------------------------------------- shared measures
def planned_groups(wins):
    """wins: [(start, end, target)] -> groups of windows whose starts lie within 0.5 s of the group's first start."""
    G = []
    for w in sorted(wins):
        if G and w[0] - G[-1][0][0] <= 0.5:
            G[-1].append(w)
        else:
            G.append([w])
    return G


def event_stats(events, wins, members_of, leaves):
    """Item 2. events: [{t0, m: {client: onset t}}]; wins [(start, end, target)]; members_of(target) -> clients."""
    G = planned_groups(wins)
    leaf_of = {c: n for n, m in leaves.items() for c in m}

    def group_at(t, c=None):
        best = None
        for gi, g in enumerate(G):
            for s, e, tg in g:
                if s - 0.5 <= t <= e + 0.5 and (c is None or c in members_of(tg)):
                    if best is None or G[best][0][0] < g[0][0]:
                        best = gi
        return best
    per = [0] * len(G)
    unmatched = joins = multi_alarm = multi_plan = 0
    for e in events:
        gi = group_at(e["t0"])
        if gi is None:
            unmatched += 1
        else:
            per[gi] += 1
        gs = {group_at(t, c) for c, t in e["m"].items()} - {None}
        joins += len(gs) >= 2
        multi_alarm += len({leaf_of[c] for c in e["m"] if c in leaf_of}) >= 2
        hot = set()
        for s, en, tg in wins:
            if s <= e["t0"] <= en + 0.5:
                hot |= members_of(tg)
        multi_plan += sum(1 for m in leaves.values() if m and m <= hot) >= 2
    return {"events": len(events), "planned": len(G), "planned_none": sum(1 for x in per if x == 0),
            "planned_split": sum(1 for x in per if x >= 2), "unmatched": unmatched, "joins": joins,
            "multi_alarm": multi_alarm, "multi_plan": multi_plan}


def final_blocks(clients, marks, leaves):
    out = {}
    for ver in VERS:
        R = RF.Refine(clients)
        for x in marks[ver]:
            R.add(*x)
        blocks = [b for b in R.block.values() if b]
        out[ver] = {n: [max((len(m & b) for b in blocks), default=0), sum(1 for b in blocks if m & b),
                        sum(1 for c in m if c not in R.of), len(m)] for n, m in leaves.items()}
    return out


def wrong1(events, marks, members):
    d1m = d1n = 0
    for i, e in enumerate(events):
        rose = marks["c2z-D3"][i][0] - set(e["ones"])
        mem = members(i)
        d1m += len(rose & mem)
        d1n += len(rose - mem)
    return {"delay1_members": d1m, "delay1_nonmembers": d1n}


def score(clients, events, marks, leaves, own):
    rows, _ = VE.run_readers(clients, len(events), marks, None, leaves, own, npr=False, voted=False)
    return rows


# ----------------------------------------------------------------------------------------------------- emulation
_N0B = None


def npr0b_mod():
    global _N0B
    if _N0B is None:
        p = ROOT / "reports" / "npr-step0b-2026-11-17" / "npr0b.py"
        spec = importlib.util.spec_from_file_location("npr0b_step0b", p)
        _N0B = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_N0B)
    return _N0B


def emu_events(rd, W):
    """(rows as the stored E1-0.5 rows, raw form_window events with onset times) at window W."""
    N = npr0b_mod()
    orig = N.form_window if not hasattr(N, "_orig_fw") else N._orig_fw
    N._orig_fw = orig
    cap = {}

    def fw(ons, w):
        ev = orig(ons, W if w == 0.5 else w)
        if w == 0.5:
            cap["ev"] = ev
        return ev
    N.form_window = fw
    N.CANDS = ("E1-0.5",)
    try:
        x = N._worker(rd)
    finally:
        N.form_window = orig
    if "error" in x:
        raise RuntimeError(x["error"])
    rows = x["cands"]["E1-0.5"]
    raw = [{"t0": e["t0"], "m": {c: o["t"] for c, o in e["m"].items()}} for e in cap["ev"] if e["m"]]
    assert len(raw) == len(rows)
    return rows, raw


def emu_part(args):
    line, sbline = args
    import dmatrix as DM
    from runpath import run_dir
    t_start = time.time()
    r = json.loads(line)
    rd = run_dir(r["campaign"], r["run"])
    sb = json.loads(sbline) if sbline else {"flows": {}}
    spans = {}
    for c in r["clients"]:
        sp = sb["flows"].get(c, {}).get("spans", [])
        spans[c] = json.loads(sp) if isinstance(sp, str) else sp
    clients = list(r["clients"])
    tr = r["truth"]
    leaves = {n: set(v["members"]) & set(clients) for n, v in tr.items() if v["level"] == "leaf"}
    import csv
    wins = [(float(x["start"]), float(x["end"]), x["target"]) for x in csv.DictReader(open(rd / "v3-stimuli.csv"))
            if x["target"] in tr]
    mem_of = lambda tg: set(tr[tg]["members"]) & set(clients)  # noqa: E731
    out = []
    for W in WS:
        rows, raw = emu_events(rd, W)
        check = None
        if W == 0.5:
            st = r["cands"]["E1-0.5"]
            check = {"stored": len(st), "rebuilt": len(rows),
                     "differ": sum(1 for p, q in zip(rows, st) if (p["t0"], p["ones"], p["na"], p["hot"]) != (q["t0"], q["ones"], q["na"], q["hot"]))
                     + abs(len(rows) - len(st))}
        rW = {**r, "cands": {"E1-0.5": rows}}
        j = DM.run_one((json.dumps(rW), sbline))
        marks = {v: RE.emu_marks(rW, j, v, spans) for v in VERS}
        own = [{h for h in e.get("hot", []) if h in leaves} for e in rows]
        tol = [own[i] | {tg for s, en, tg in wins if tg in leaves and s - 0.5 <= e["t0"] <= en + 0.5}
               for i, e in enumerate(rows)]

        def members(i):
            s = set()
            for h in rows[i].get("hot", []):
                if h in tr:
                    s |= set(tr[h]["members"])
            return s & set(clients)
        res = {"run": r["run"], "set": "emulation", "W": W, "clients": len(clients), "events": len(rows),
               "leaves": {n: len(m) for n, m in leaves.items()},
               "stats": event_stats(raw, wins, mem_of, leaves), "wrong1": wrong1(rows, marks, members),
               "final": final_blocks(clients, marks, leaves), "check": check,
               "own_pairs": {"now": sum(map(len, own)), "tol": sum(map(len, tol))},
               "rows": {"now": score(clients, rows, marks, leaves, own), "tol": score(clients, rows, marks, leaves, tol)}}
        out.append(res)
    return {"run": r["run"], "parts": out, "wall_s": time.time() - t_start}


# ---------------------------------------------------------------------------------------------------- simulation
def sim_set(name, n):
    """data-set label of a simulation run. Stage C blocks C1-C4 by client count (as before), C5 by run name; any other
    block (the clean layouts, C6 on) gets its own label from the run name: 'simulation, <block> <layout>'."""
    import re
    if "-C5-" in name:
        return name
    m = re.match(r"sim-C-(C\d+)-(.+?)-n\d+-", name)
    if m and m.group(1) not in ("C1", "C2", "C3", "C4"):
        return f"simulation, {m.group(1)} {m.group(2)}"
    return {100: "simulation, 100 clients", 300: "simulation, 300 clients", 1000: "simulation, uneven 1000 clients"}.get(n)


def sim_part(rd):
    import dm_sim as DS
    import r1
    import sim_groups as SG
    t_start = time.time()
    rd = Path(rd)
    clients, stored, leaves = SG.setup(rd)
    names, T, Q, spans = DS.load(rd)
    ons = EL.sim_onsets(rd)
    cs = set(clients)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    plan = json.loads(SG.read_text(rd / "v3-plan.json"))
    topo = {n: set(c) & cs for n, (lv, c) in r1.topo_sets(plan).items()}
    mem_of = lambda tg: cs if tg == "up" else topo.get(tg, set())  # noqa: E731
    wins = [(x["start"], x["end"], x["target"]) for x in w if x["target"] == "up" or x["target"] in topo]
    gop = DS.gop_of(rd)
    out = []
    for W in WS:
        ev = EL.sim_events(rd, W, clients, ons)
        check = None
        if W == 0.5:
            check = {"stored": len(stored), "rebuilt": len(ev),
                     "differ": sum(1 for p, q in zip(ev, stored) if abs(p["t0"] - q["t0"]) > 1e-6 or p["ones"] != q["ones"])
                     + abs(len(ev) - len(stored)),
                     "na_diff": sum(len(set(p["na"]) ^ set(q["na"])) for p, q in zip(ev, stored))}
        mats, _ = DS.build_matrix(names, T, Q, spans, ev, clients, gop, ("D3",))
        marks = {v: [] for v in VERS}
        for i, e in enumerate(ev):
            ones, na = set(e["ones"]) & cs, set(e["na"]) & cs
            D = mats["D3"][i]
            d1, dna = set(D["ones"]), set(D["na"])
            d0 = cs - d1 - dna
            marks["b"].append((ones, cs - ones - na, na))
            marks["c2-D3"].append((ones | d1, d0 - ones, dna - ones))
            marks["c2z-D3"].append((ones | d1, cs - ones - d1, set()))
        hot = [{x["target"] for x in w if x["start"] <= e["t0"] <= x["end"] + 0.5} for e in ev]
        own = [{h for h in hs if h in leaves} for hs in hot]
        tol = [{x["target"] for x in w if x["target"] in leaves and x["start"] - 0.5 <= e["t0"] <= x["end"] + 0.5} for e in ev]

        def members(i):
            ns = {x["target"] for x in w if x["start"] - 0.5 <= ev[i]["t0"] <= x["end"] + 0.5}
            return set(cs) if "up" in ns else set().union(*[mem_of(n) for n in ns]) if ns else set()
        raw = [{"t0": e["t0"], "m": {}} for e in ev]
        for e, f in zip(raw, EL.npr0b.form_window([o for o in ons if o["flow"] in cs], W)):
            e["m"] = {c: o["t"] for c, o in f["m"].items()}
        res = {"run": rd.name, "set": sim_set(rd.name, len(clients)), "W": W, "clients": len(clients),
               "events": len(ev), "leaves": {n: len(m) for n, m in leaves.items()},
               "stats": event_stats(raw, wins, mem_of, leaves), "wrong1": wrong1(ev, marks, members),
               "final": final_blocks(clients, marks, leaves), "check": check,
               "own_pairs": {"now": sum(map(len, own)), "tol": sum(map(len, tol))},
               "rows": {"now": score(clients, ev, marks, leaves, own), "tol": score(clients, ev, marks, leaves, tol)}}
        out.append(res)
    return {"run": rd.name, "parts": out, "wall_s": time.time() - t_start}


EXCLUDE_DIRS = ("stageC-test-quic",)   # smoke runs of the simulation session (user note 2026-11-27): never a data set
SIM_ROOTS = (ROOT, Path("/mnt/sbddisk/quiclab"))   # quiclab first, then the same relative path on the external disk
RESCORE_V3 = Path("simulation") / "runs" / "stageC-quic" / "rescore-v3"


def sim_runs_v3():
    """(found, missing) for detector v3. found = [(run folder, detector folder)]:
      - a re-scored run: <root>/simulation/runs/stageC-quic/rescore-v3/<run>/sim/episodes-v3-owd.json(.zst), the run
        folder (plan, topology, windows, GT1, raw) found by name among the simulation run folders;
      - a run scored with v3 from the start: <run>/sim/episodes-v3-owd.json(.zst), detector folder = <run>/sim.
    missing = [(run folder, reason)] for every simulation run folder (one with sim/ and v3-plan.json) without a v3
    episodes file, and for a rescore-v3 folder whose run folder is not found; reported, never dropped silently.
    The quiclab copy wins over the external copy of the same relative path."""
    has = lambda d, n: (d / n).exists() or (d / (n + ".zst")).exists()  # noqa: E731
    runs, seen = {}, set()
    for root in SIM_ROOTS:
        base = root / "simulation" / "runs"
        if not base.exists():
            continue
        for plan in sorted(base.rglob("v3-plan.json*")):
            rd = plan.parent
            rel = rd.relative_to(root)
            if RESCORE_V3 in rel.parents or rel in seen or not (rd / "sim").is_dir() or set(EXCLUDE_DIRS) & set(rel.parts):
                continue
            seen.add(rel)
            runs.setdefault(rd.name, rd)
    found, missing, done = [], [], set()
    for root in SIM_ROOTS:
        rs = root / RESCORE_V3
        if not rs.exists():
            continue
        for sd in sorted(rs.glob("*/sim")):
            name = sd.parent.name
            if name.startswith("sim-C-T6-"):     # a smoke run re-scored by mistake: excluded as its run folder
                continue
            if name in done or not (has(sd, "episodes-v3-owd.json") and has(sd, "events-E0.json")):
                continue
            if name not in runs:
                missing.append((str(sd.parent), "rescore-v3 folder without a run folder"))
                continue
            found.append((str(runs[name]), str(sd)))
            done.add(name)
    for name, rd in sorted(runs.items()):
        if name in done:
            continue
        if has(rd / "sim", "episodes-v3-owd.json") and has(rd / "sim", "events-E0.json"):
            found.append((str(rd), str(rd / "sim")))
        else:
            missing.append((str(rd), "no v3 episodes file yet"))
    return found, missing


def sim_runs():
    """frozen-detector simulation runs (sim/events-E0.json + sim/episodes-v2-owd.json, .zst accepted), found by their
    qdelay-ticks.npz under simulation/runs/ in quiclab, then at the same relative path on the external disk (a run
    moved there is still listed; the quiclab copy wins). Smoke-run folders (EXCLUDE_DIRS) are never listed."""
    out, seen = [], set()
    for root in SIM_ROOTS:
        base = root / "simulation" / "runs"
        if not base.exists():
            continue
        for p in sorted(base.rglob("qdelay-ticks.npz*")):
            rd = p.parent.parent
            rel = rd.relative_to(root)
            if set(EXCLUDE_DIRS) & set(rel.parts) or RESCORE_V3 in rel.parents or rel in seen:
                continue
            has = lambda n: (rd / "sim" / n).exists() or (rd / "sim" / (n + ".zst")).exists()  # noqa: E731  (sim session compresses after scoring)
            if has("events-E0.json") and has("episodes-v2-owd.json"):
                seen.add(rel)
                out.append(str(rd))
    return out


def main(jobs, only=None):
    import nprc_emu as NE
    OUT.mkdir(parents=True, exist_ok=True)
    lines = NE.in_scope_multi()
    sb = VE.sb_lines({json.loads(x)["run"] for x in lines})
    for name, fn in (("emu-rows.jsonl", emu_part), ("sim-rows.jsonl", sim_part)):
        if only and only not in name:
            continue
        f = OUT / name
        done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
        if fn is emu_part:
            todo = [(x, sb.get(json.loads(x)["run"])) for x in lines if json.loads(x)["run"] not in done]
        else:
            todo = [r for r in sim_runs() if Path(r).name not in done
                    and sim_set(Path(r).name, 1000 if "n1000" in r else 300 if "n300" in r else 100 if "n100" in r else 0)]
        with Pool(jobs, maxtasksperchild=4) as p, f.open("a") as fh:
            for res in p.imap_unordered(fn, todo):
                fh.write(json.dumps(res) + "\n")
                fh.flush()
                print("done", res["run"], f"{res['wall_s']:.0f} s", flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2, a[a.index("--only") + 1] if "--only" in a else None)
