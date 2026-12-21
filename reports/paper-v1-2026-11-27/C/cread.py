#!/usr/bin/env python3
"""C2-C5 (note 2026-11-27 12:00): read the event lists with R1 (v1), R2 (v1 + alone counter), R3 (v1s); same events and
marks for all three; tolerance 0.05, level 95 % (p_miss = p_fa = 0.05, as the lead row).

    cread.py read [--jobs N]  -> C/read-rows.jsonl
    cread.py report           -> ../C-grouping-v3.md, C/*.csv

Event lists: emulation with detector v3 = C/build-rows.jsonl (cbuild.py); emulation with the frozen detector and every
simulation set = refine/corr/build-rows.jsonl (variant a) and B6 (2026-11-26) build rows; simulation rows are labelled
"frozen detector" (their onsets come from the frozen detector, note C1). Scores: gscore.Track (FlowBot by own events),
fb_report / evwin_report unchanged. Run folders are read only (plan, topology, truth/gt1.csv).
"""
from __future__ import annotations

import json
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
NPRC = REP / "npr-2026-11-17" / "incr" / "nprc"
sys.path[:0] = [str(HERE), str(NPRC), str(REP.parent / "scripts"), str(REP)]
import readers as RD  # noqa: E402

MODES = (("R1", "v1"), ("R2", "r2"), ("R3", "v1s"))
TOL, LV = 0.05, 0.95
OUT = HERE / "read-rows.jsonl"


def items():
    """(set, detector, run, pickle, run folder) for every event list."""
    import cbuild
    paths = {name: p for p, _s, name in cbuild.items()}
    out = []
    for x in (HERE / "build-rows.jsonl").read_text().splitlines():
        if x.strip() and '"error"' not in x[:300]:
            m = json.loads(x)
            out.append((m["set"], "v3", m["run"], m["cache"], paths.get(m["run"])))
    import evwin as EV
    sims = {Path(r).name: r for r in EV.sim_runs()}
    for x in (NPRC / "refine" / "corr" / "build-rows.jsonl").read_text().splitlines():
        if not x.strip():
            continue
        m = json.loads(x)
        if m["cfg"] != "a":
            continue
        if m["set"].startswith("emulation"):
            out.append((m["set"], "frozen", m["run"], m["cache"], paths.get(m["run"])))
        else:
            out.append((sim_label(m["set"]), m.get("detector", "frozen"), m["run"], m["cache"], sims.get(m["run"])))
    v3s = HERE / "build-rows-sim-v3.jsonl"     # simulation with detector v3 (cbuild.py sim); 'no v3 file' rows reported there
    if v3s.exists():
        for x in v3s.read_text().splitlines():
            if x.strip() and '"error"' not in x[:300]:
                m = json.loads(x)
                if m.get("status") == "no v3 file" or m.get("cfg") != "a":
                    continue
                out.append((sim_label(m["set"]), m.get("detector", "v3"), m["run"], m["cache"], m["run_dir"]))
    b6 = REP / "paper-v1-2026-11-26" / "B6"
    sys.path.insert(0, str(b6))
    import b6 as B6
    p6 = {r.name: str(r) for r in B6.RUNS}
    for x in (b6 / "build-rows.jsonl").read_text().splitlines():
        if x.strip() and '"error"' not in x[:300]:
            m = json.loads(x)
            if m["cfg"] == "a":
                out.append(("simulation, B6 1000 clients (" + B6.label(m["run"]) + ")", "frozen", m["run"], m["cache"], p6.get(m["run"])))
    return out


def sim_label(s):
    return s if not s.startswith("sim-C-C5-") else "simulation, C5 " + s.split("-C5-")[1].rsplit("-n1000", 1)[0]


def sim_missing_v3():
    """simulation runs listed by cbuild.py sim without a v3 file: [(run, reason)] (for the report notes)."""
    v3s = HERE / "build-rows-sim-v3.jsonl"
    if not v3s.exists():
        return []
    return [(m["run"], m["reason"]) for m in map(json.loads, filter(str.strip, v3s.read_text().splitlines()))
            if m.get("status") == "no v3 file"]


def run_meta(path):
    """duration, client rates, client hops, GT1 hop episodes (read-only)."""
    import csv
    import yaml
    from runpath import resolve
    import sim_groups as SG
    rd = resolve(path)
    plan = json.loads(SG.read_text(rd / "v3-plan.json"))
    topo = yaml.safe_load(SG.read_text(rd / "topology.yaml"))
    rates = {s: v.get("rate_kbps") for s, v in topo["subscribers"].items()}
    hops = {}
    for e in plan["egress"].values():
        for c in e["clients"]:
            hops.setdefault(c, []).append(e["hop"])
    egress = [{"hop": e["hop"], "clients": sorted(e["clients"]), "shaped": bool(e.get("shaped", True))} for e in plan["egress"].values()]
    G = {}
    g1 = rd / "truth" / "gt1.csv"
    if g1.exists():
        for r in csv.DictReader(open(g1)):
            G.setdefault(r["hop"], []).append((float(r["start_s"]), float(r["end_s"])))
    return float(plan["duration_s"]), rates, hops, G, egress


def _read(item):
    from gscore import Track
    sset, det, run, cache, path = item
    d = pickle.loads(Path(cache).read_bytes())
    clients, leaves, marks, own, events = d["clients"], d["leaves"], d["marks"], d["own"], d["events"]
    dur, rates, hops, G, egress = run_meta(path) if path else (None, {}, {}, {}, [])
    seq, acc = [], {}
    for i in range(len(marks)):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    single = {n: next(iter(m)) for n, m in leaves.items() if len(m) == 1}
    res = {"set": sset, "detector": det, "run": run, "clients": len(clients), "events": len(events), "duration_s": dur,
           "leaves": {n: len(m) for n, m in leaves.items()},
           "single_alarm_events": sum(1 for e in events if e[2] == 1), "rows": []}
    for name, mode in MODES:
        R = RD.Reader(clients, TOL, TOL, LV, mode=mode)
        tr = Track(clients, leaves, len(events))
        sep = {}
        for i in range(len(events)):
            t = time.perf_counter()
            R.add(*marks[i])
            dt = time.perf_counter() - t
            tr.update(i, [g for g in R.block.values() if g], set(R.of), seq[i], dt)
            for n, c in single.items():
                if n not in sep:
                    b = R.of.get(c)
                    if b is not None and R.block.get(b) == {c}:
                        sep[n] = (i, seq[i].get(n, 0))
        # alone cuts: R1 hard cut of a single marked client; R2 alone-counter cut; R3 false-alarm-side deviation cut
        kinds = {"R1": ("hard",), "R2": ("alone",), "R3": ("dev-fa",)}[name]
        cuts = []
        for ev, kind, cs, n, k, info in R.cutlog:
            if kind not in kinds or len(cs) != 1 or (kind == "hard" and k != 1):
                continue
            c = next(iter(cs))
            t0, close, _ = events[ev - 1]
            real = any(s - 0.5 <= close and t0 <= en + 0.5 for h in hops.get(c, []) for s, en in G.get(h, []))
            cuts.append({"ev": ev, "client": c, "rate": rates.get(c), "leaf_size": len(leaves.get(leaf_of.get(c), ())),
                         "real_queue": real, "info": info if kind == "alone" else None, "single_alarm_event": events[ev - 1][2] == 1})
        alone_cut_clients = {x["client"] for x in cuts}
        c6 = upper_groups(R, len(events)) if name == "R1" else None
        final = sorted(sorted(m) for m in R.block.values() if m)
        res["rows"].append({"reader": name, **tr.result(), "alone_cuts": cuts, "c6": c6, "final_groups": final,
                            "pending_end": sorted(R.pending),
                            "alone_marks": len(R.alone_marks),
                            "alone_marks_never_cut": sum(1 for _ev, c in R.alone_marks if c not in alone_cut_clients),
                            "single_sep": {n: list(v) for n, v in sep.items()}, "single_leaves": list(single)})
    res["rates"] = {c: rates.get(c) for c in clients}
    res["egress"] = egress
    res["leaf_members"] = {n: sorted(m) for n, m in leaves.items()}
    return res


SNAP = (2, 3, 5, 10)


def upper_groups(R, n_ev):
    """C6 side output (does not change the partition): per final group its candidate sets of final groups, from the
    groups covered together by an event (a covered block id stands for its final descendants). Candidates = the
    covered sets observed (>= 2 groups); j = events covering all of S, m = events covering >= 1 group of S, lower bound
    = one-sided 95 % Clopper-Pearson of j / m. Snapshots after the group's 2nd / 3rd / 5th / 10th covering event (only
    events up to then) and at the end; top 10 kept per snapshot."""
    from scipy.stats import beta
    t0 = time.perf_counter()
    F = {b: frozenset(m) for b, m in R.block.items() if m}
    cov = [frozenset(x for b in c for x in RD.final_of(R, b)) for c in R.covered]
    out = {"groups": {str(b): sorted(m) for b, m in F.items()}, "snap": {}, "n_cand_end": {}, "cand_end": []}

    def ranked(g, upto):
        evs = cov[:upto + 1]
        cands = {c for c in evs if g in c and len(c) >= 2}
        rk = []
        for S in cands:
            j = sum(1 for c in evs if S <= c)
            m = sum(1 for c in evs if c & S)
            lb = float(beta.ppf(0.05, j, m - j + 1)) if j > 0 else 0.0
            rk.append((lb, j, m, sorted(S)))
        rk.sort(key=lambda x: (-x[0], -x[1]))
        return rk
    for g in F:
        idx = [e for e, c in enumerate(cov) if g in c]
        sn = {}
        for k in SNAP:
            if len(idx) >= k:
                rk = ranked(g, idx[k - 1])
                sn[str(k)] = {"n": len(rk), "top": [[x[0], x[1], x[2], [str(y) for y in x[3]]] for x in rk[:10]]}
        rk = ranked(g, n_ev - 1)
        sn["end"] = {"n": len(rk), "top": [[x[0], x[1], x[2], [str(y) for y in x[3]]] for x in rk[:2]], "events": len(idx)}
        out["snap"][str(g)] = sn
        out["n_cand_end"][str(g)] = len(rk)
    out["cand_end"] = [[str(y) for y in sorted(S)] for S in {c for c in cov if len(c) >= 2}]
    out["ms_per_event"] = 1000 * (time.perf_counter() - t0) / max(1, n_ev)
    return out


def read_w(item):
    try:
        return _read(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"set": item[0], "detector": item[1], "run": item[2], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "read":
        its = items()
        if "--only" in a:
            its = [i for i in its if i[2] in a[a.index("--only") + 1].split(",")]
        print(len(its), "event lists", flush=True)
        with Pool(jobs, maxtasksperchild=8) as p, OUT.open("w") as fh:
            for i, r in enumerate(p.imap_unordered(read_w, its), 1):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                if i % 20 == 0 or "error" in r:
                    print(f"  {i}/{len(its)} {r['run']} {r.get('error', '')}", flush=True)
    elif a[0] == "report":
        import creport
        creport.main()
