#!/usr/bin/env python3
"""User decisions 2026-11-23c (measurement only; nothing in use changes): chosen setting = b marks, event window 1.0 s,
error-rate reader (errread2.RefineFixed) with one fixed pair for every data set, level 99 %; comparison = hard reader
with b at 1.0 s; reference = hard b at the frozen 0.5 s.

Pass 'build' (per run): events and b marks for these event configurations
  W0.5      E1 window 0.5 s (frozen)
  W1        E1 window 1.0 s (chosen)
  gG-cC     closing rule (item 4): an event opens at an onset; a later onset joins while it starts no later than g after
            the event's last onset and no later than C after t0 and its client is not yet in the event (FLAG: a repeated
            client closes the event and opens a new one, as E1); close = min(last onset + g, t0 + C) (FLAG); NA rules as
            E1 with that close. g 0.3 / 0.5 s, C 1.5 / 2.5 s.
  Emulation: npr0b._worker with its form functions patched (one call gives W1 and the four gap rules; held-out runs get a
  second call for W0.5; development runs reuse errw.py's W0.5 marks). Simulation: evwin_lib.sim_events with
  npr0b.form_window patched. Per configuration: b marks, own events (rule 'now'), truth error counts (as errw.py), event
  statistics (evwin.event_stats; event length = close - t0; onset span = last onset - t0).
  Data sets: emulation development = the 77 in-scope multi-leaf runs of reports/npr-step0b-2026-11-17/rows.jsonl (the
  NPR development set, a4.py --set dev); emulation held-out = runs of reports/npr-2026-11-17/valset.json (A.4 validation
  set, tables main + robustness) with scope status 'in' (scope-2026-11-20, by run name, FLAG) and >= 2 leaves; all
  simulation sets as evwin.py.
Pass 'read': readers per run and configuration (refine/chosen/read-rows.jsonl):
  W1: hard; fixed pair DEV (detector rates at W1 pooled over the emulation development runs, with the truth) at levels
      90 / 95 / 99 / 99.9 % x 0.5 / 1 / 2; OLD pair (emulation, W 0.5, used so far) at 99 %; TRUTH (the data set's own
      pooled rates at W1, upper limit only) at 99 %; emulation development only: LOO (DEV pair without the run being
      read) at 99 %.
  W0.5 and the gap rules: hard; DEV pair x1 at 99 %.

    chosen.py build --jobs N ; chosen.py read --jobs N ; chosen_report.py      -> refine/chosen/
"""
import csv
import json
import os
import pickle
import sys
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import errread2 as E2  # noqa: E402
import errw  # noqa: E402
import evwin as EV  # noqa: E402
import refine as RF  # noqa: E402
import refine_eval as RE  # noqa: E402
from gscore import Track  # noqa: E402

ROOT = HERE.parents[3]
OUT = HERE / "refine" / "chosen"
CACHE = errw.CACHE.parent / "chosen-cache"
GAPS = {"g0.3-c1.5": (0.3, 1.5), "g0.3-c2.5": (0.3, 2.5), "g0.5-c1.5": (0.5, 1.5), "g0.5-c2.5": (0.5, 2.5)}
CFGS = ("W0.5", "W1") + tuple(GAPS)
LEVELS = (0.90, 0.95, 0.99, 0.999)
FACTORS = (0.5, 1, 2)


def form_gap(ons, g, cap):
    ev, cur, last = [], None, None
    for o in ons:
        if cur is not None and o["t"] <= last + g and o["t"] <= cur["t0"] + cap and o["flow"] not in cur["m"]:
            cur["m"][o["flow"]] = o
            last = o["t"]
            continue
        if cur is not None:
            cur["close"] = min(last + g, cur["t0"] + cap)
            ev.append(cur)
        cur, last = {"t0": o["t"], "m": {o["flow"]: o}}, o["t"]
    if cur is not None:
        cur["close"] = min(last + g, cur["t0"] + cap)
        ev.append(cur)
    return ev


# ------------------------------------------------------------------------------------------------ emulation build
TICK_CACHE = errw.CACHE.parent / "tick-cache"   # outside quiclab (runs without tick files; the old cache is read first)


def emu_worker(rd, with_05):
    """{cfg: (rows, raw)} from one or two npr0b._worker calls with patched form functions."""
    N = EV.npr0b_mod()
    import npr0
    olds = [ROOT / "reports" / "npr-step0-2026-11-17" / "cache", ROOT / "reports" / "npr-2026-11-17" / "frozen-2026-11-18" / "cache"]
    npr0.CACHE = next((o for o in olds if (o / rd.parent.name / rd.name).exists()), TICK_CACHE)
    fw0, fwh0, cands0 = N.form_window, N.form_while, N.CANDS
    orig = getattr(N, "_orig_fw", fw0)
    cap = {}
    names = {}

    def run(mapping_fw, mapping_wh, cands):
        def fw(ons, w):
            key = mapping_fw[w]
            ev = orig(ons, 1.0) if key == "W1" else orig(ons, 0.5) if key == "W0.5" else form_gap(ons, *GAPS[key])
            cap[key] = ev
            return ev

        def fwh(ons, maj):
            key = mapping_wh[maj]
            ev = form_gap(ons, *GAPS[key])
            cap[key] = ev
            return ev
        N.form_window, N.form_while, N.CANDS = fw, fwh, cands
        try:
            x = N._worker(rd)
        finally:
            N.form_window, N.form_while, N.CANDS = fw0, fwh0, cands0
        if "error" in x:
            raise RuntimeError(x["error"])
        for cand, key in (("E1-0.5", mapping_fw[0.5]), ("E1-1", mapping_fw[1.0]), ("E1-2", mapping_fw[2.0]),
                          ("E2", mapping_wh[False]), ("E3", mapping_wh[True])):
            if cand in x["cands"]:
                rows = x["cands"][cand]
                raw = [{"t0": e["t0"], "close": e["close"], "m": {c: o["t"] for c, o in e["m"].items()}} for e in cap[key] if e["m"]]
                assert len(raw) == len(rows)
                names[key] = (rows, raw)
        return x
    x = run({0.5: "W1", 1.0: "g0.3-c1.5", 2.0: "g0.3-c2.5"}, {False: "g0.5-c1.5", True: "g0.5-c2.5"},
            ("E1-0.5", "E1-1", "E1-2", "E2", "E3"))
    if with_05:
        run({0.5: "W0.5", 1.0: "W0.5", 2.0: "W0.5"}, {False: "g0.5-c1.5", True: "g0.5-c2.5"}, ("E1-0.5",))
    return x, names


def emu_build(args):
    rd, dset, row = args
    rd = Path(rd)
    x, names = emu_worker(rd, with_05=(dset != "emulation"))
    clients = list(x["clients"])
    cs = set(clients)
    tr = x["truth"]
    leaves = {n: set(v["members"]) & cs for n, v in tr.items() if v["level"] == "leaf"}
    wins = [(float(w["start"]), float(w["end"]), w["target"]) for w in csv.DictReader(open(rd / "v3-stimuli.csv"))
            if w["target"] in tr]
    mem_of = lambda tg: set(tr[tg]["members"]) & cs  # noqa: E731
    out = []
    for cfg in CFGS:
        if cfg == "W0.5" and dset == "emulation":
            out.append(reuse_05(row["run"], dset))
            continue
        rows, raw = names[cfg]
        marks = RE.emu_marks({**x, "cands": {"E1-0.5": rows}}, None, "b")
        own = [{h for h in e.get("hot", []) if h in leaves} for e in rows]

        def members(i):
            s = set()
            for h in rows[i].get("hot", []):
                if h in tr:
                    s |= set(tr[h]["members"])
            return s & cs
        out.append(save(row["run"], dset, cfg, clients, leaves, marks, own, errw.counts(marks, members, cs),
                        EV.event_stats(raw, wins, mem_of, leaves), raw))
    return out


def reuse_05(run, dset):
    f = errw.CACHE / f"{run}-W0.5.pkl"
    assert f.exists(), f
    return {"run": run, "set": dset, "cfg": "W0.5", "cache": str(f), "counts": None, "stats": None, "len": None}


# ------------------------------------------------------------------------------------------------ simulation build
def sim_build(rd):
    import r1
    import sim_groups as SG
    rd = Path(rd)
    clients, _, leaves = SG.setup(rd)
    cs = set(clients)
    ons = EV.EL.sim_onsets(rd)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    plan = json.loads(SG.read_text(rd / "v3-plan.json"))
    topo = {n: set(c) & cs for n, (lv, c) in r1.topo_sets(plan).items()}
    mem_of = lambda tg: cs if tg == "up" else topo.get(tg, set())  # noqa: E731
    wins = [(x["start"], x["end"], x["target"]) for x in w if x["target"] == "up" or x["target"] in topo]
    dset = EV.sim_set(rd.name, len(clients))
    N = EV.EL.npr0b
    fw0 = N.form_window
    out = []
    for cfg in CFGS:
        if cfg == "W0.5":
            out.append(reuse_05(rd.name, dset))
            continue
        N.form_window = (lambda ons, W: fw0(ons, 1.0)) if cfg == "W1" else (lambda ons, W, k=cfg: form_gap(ons, *GAPS[k]))
        try:
            ev = EV.EL.sim_events(rd, 0.5, clients, ons)
            raw = [{"t0": f["t0"], "close": f["close"], "m": {c: o["t"] for c, o in f["m"].items()}}
                   for f in N.form_window([o for o in ons if o["flow"] in cs], 0.5)]
        finally:
            N.form_window = fw0
        marks = []
        for e in ev:
            ones, na = set(e["ones"]) & cs, set(e["na"]) & cs
            marks.append((ones, cs - ones - na, na))
        own = [{x["target"] for x in w if x["target"] in leaves and x["start"] <= e["t0"] <= x["end"] + 0.5} for e in ev]

        def members(i):
            ns = {x["target"] for x in w if x["start"] - 0.5 <= ev[i]["t0"] <= x["end"] + 0.5}
            return set(cs) if "up" in ns else set().union(*[mem_of(n) for n in ns]) if ns else set()
        out.append(save(rd.name, dset, cfg, clients, leaves, marks, own, errw.counts(marks, members, cs),
                        EV.event_stats(raw, wins, mem_of, leaves), raw))
    return out


def save(run, dset, cfg, clients, leaves, marks, own, cnt, stats, raw):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{run}-{cfg}.pkl"
    with f.open("wb") as fh:
        pickle.dump({"clients": clients, "leaves": leaves, "marks": marks, "own": own,
                     "events": [(e["t0"], e["close"], len(e["m"])) for e in raw]}, fh)
    ln = [e["close"] - e["t0"] for e in raw]
    sp = [max(e["m"].values()) - e["t0"] for e in raw]
    return {"run": run, "set": dset, "cfg": cfg, "cache": str(f), "counts": cnt, "stats": stats, "len": ln, "span": sp}


def heldout():
    S = {}
    for x in (ROOT / "reports" / "scope-2026-11-20" / "runs.jsonl").read_text().splitlines():
        if x.strip():
            j = json.loads(x)
            S[j["run"]] = j
    out = []
    for x in (HERE.parents[1] / "a4" / "valset" / "rows.jsonl").read_text().splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        if r.get("table") not in ("main", "robustness") or not r.get("truth"):
            continue
        if sum(1 for v in r["truth"].values() if v["level"] == "leaf") < 2:
            continue
        if S.get(r["run"], {}).get("status") != "in":
            continue
        out.append((r["path"], "emulation, held-out", {"run": f"HO-{r['campaign']}-{r['run_id']}"}))
    return out


def todo():
    import nprc_emu as NE
    from runpath import run_dir
    emu = []
    for line in NE.in_scope_multi():
        r = json.loads(line)
        emu.append((str(run_dir(r["campaign"], r["run"])), "emulation", {"run": r["run"]}))
    sim = [r for r in EV.sim_runs() if EV.sim_set(Path(r).name, 1000 if "n1000" in r else 300 if "n300" in r else 100 if "n100" in r else 0)]
    return emu, heldout(), sim


# ------------------------------------------------------------------------------------------------ read
def pooled(M, sel):
    a = Counter()
    for m in M:
        if sel(m) and m["counts"]:
            a.update(m["counts"])
    return (a["miss"] / a["mem_obs"] if a["mem_obs"] else 0.0, a["fa"] / a["non_obs"] if a["non_obs"] else 0.0)


def readers_for(m, P):
    cl = None
    R = []
    if m["cfg"] == "W1":
        R.append(("hard", None))
        for lv in LEVELS:
            for f in FACTORS:
                R.append((f"dev x{f:g} {lv * 100:g}", (P["dev"][0] * f, P["dev"][1] * f, lv)))
        R.append(("old 99", (*P["old"], 0.99)))
        R.append(("truth 99", (*P["truth"][(m["set"], "W1")], 0.99)))
        if m["set"] == "emulation":
            R.append(("loo 99", (*P["loo"][m["run"]], 0.99)))
    else:
        R += [("hard", None), ("dev x1 99", (*P["dev"], 0.99))]
    return R


def read_one(args):
    meta, rlist = args
    d = pickle.loads(Path(meta["cache"]).read_bytes())
    clients, leaves, marks, own = d["clients"], d["leaves"], d["marks"], d["own"]
    n_ev = len(marks)
    acc, seq = {}, []
    for i in range(n_ev):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    rows = []
    for name, par in rlist:
        R = RF.Refine(clients) if par is None else E2.RefineFixed(clients, *par)
        tr = Track(clients, leaves, n_ev)
        for i in range(n_ev):
            t = time.perf_counter()
            R.add(*marks[i])
            dt = time.perf_counter() - t
            tr.update(i, [g for g in R.block.values() if g], set(R.of), seq[i], dt)
        x = {"reader": name, "ver": "b", "pair": list(par[:2]) if par else None, **tr.result()}
        rows.append(x)
    return {**{k: meta[k] for k in ("run", "set", "cfg")}, "clients": len(clients), "events": n_ev,
            "leaves": {n: len(m) for n, m in leaves.items()}, "rows": rows}


def main(cmd, jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    fb = OUT / "build-rows.jsonl"
    if cmd == "build":
        done = {json.loads(x)["run"] for x in fb.read_text().splitlines() if x.strip()} if fb.exists() else set()
        emu, ho, sim = todo()
        items = [(emu_build, x) for x in emu + ho if x[2]["run"] not in done] + [(sim_build, r) for r in sim if Path(r).name not in done]
        with Pool(jobs, maxtasksperchild=4) as p, fb.open("a") as fh:
            for res in p.imap_unordered(_call, items):
                for x in res:
                    fh.write(json.dumps(x) + "\n")
                fh.flush()
                print("built", res[0]["run"], flush=True)
        return
    M = [json.loads(x) for x in fb.read_text().splitlines() if x.strip()]
    P = {"dev": pooled(M, lambda m: m["set"] == "emulation" and m["cfg"] == "W1")}
    old = next(x for x in json.loads((errw.OUT / "rates.json").read_text()) if x["set"] == "emulation" and x["W"] == 0.5)
    P["old"] = (old["p_miss"], old["p_fa"])
    P["truth"] = {(s, "W1"): pooled(M, lambda m, s=s: m["set"] == s and m["cfg"] == "W1") for s in {m["set"] for m in M}}
    P["loo"] = {m["run"]: pooled(M, lambda q, r=m["run"]: q["set"] == "emulation" and q["cfg"] == "W1" and q["run"] != r)
                for m in M if m["set"] == "emulation" and m["cfg"] == "W1"}
    dev_runs = sorted({m["run"] for m in M if m["set"] == "emulation" and m["cfg"] == "W1"})
    (OUT / "pairs.json").write_text(json.dumps({"dev": P["dev"], "dev_runs": dev_runs, "old": P["old"],
                                                "truth": {f"{k[0]}|{k[1]}": v for k, v in P["truth"].items()},
                                                "loo": P["loo"]}, indent=1))
    f = OUT / "read-rows.jsonl"
    done = {(json.loads(x)["run"], json.loads(x)["cfg"]) for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    items = [(m, readers_for(m, P)) for m in M if (m["run"], m["cfg"]) not in done]
    with Pool(jobs, maxtasksperchild=8) as p, f.open("a") as fh:
        for res in p.imap_unordered(read_one, items):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


def _call(x):
    fn, a = x
    return fn(a)


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
