#!/usr/bin/env python3
"""Error-aware hard reader (errread.RefineErr) with b marks at every window of the sweep (user note 2026-11-23;
measurement only). Events and b marks are built as in evwin.py (same code); own-event rule 'now' (FLAG: the
tolerance rule of item 3 is not decided).

Pass 1 ('rates'): per run and window, the b marks (cached as pickles outside quiclab) and the detector's error counts:
  miss = a member (in a truth set congested at t0: simulation a plan window holds t0 from 0.5 s before its start to
         0.5 s after its end, 'up' = everyone; emulation the event's GT 'hot' sets) with an observed mark (1 or 0)
         marked 0; p_miss = misses / observed member marks;
  false alarm = a non-member with an observed mark marked 1; p_fa = false alarms / observed non-member marks;
  pooled per data set and window (NA marks are not counted).
Pass 2 ('read'): per run and window, refine.Refine (hard, as now) and RefineErr at 95 % and 99 % with the data set's
rates; gscore.Track scores, ms per event (reader add), first exact per leaf (event, own events).

    errw.py rates --jobs N ; errw.py read --jobs N ; errw_report.py      -> refine/errw/
"""
import json
import os
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import evwin as EV  # noqa: E402
import errread as ER  # noqa: E402
import refine as RF  # noqa: E402
import refine_eval as RE  # noqa: E402
from gscore import Track  # noqa: E402

OUT = HERE / "refine" / "errw"
CACHE = Path(os.environ.get("ERRW_CACHE", "/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/"
                                          "5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad/errw-cache"))
LEVELS = (0.95, 0.99)


def counts(marks, members, cs):
    mo = mm = no = nf = 0
    for i, (ins, out, na) in enumerate(marks):
        mem = members(i)
        obs = ins | out
        mo += len(obs & mem)
        mm += len(out & mem)
        nm = obs - mem
        no += len(nm)
        nf += len(nm & ins)
    return {"mem_obs": mo, "miss": mm, "non_obs": no, "fa": nf}


def emu_one(args):
    line, _ = args
    from runpath import run_dir
    r = json.loads(line)
    rd = run_dir(r["campaign"], r["run"])
    clients = list(r["clients"])
    tr = r["truth"]
    leaves = {n: set(v["members"]) & set(clients) for n, v in tr.items() if v["level"] == "leaf"}
    out = []
    for W in EV.WS:
        rows, _ = EV.emu_events(rd, W)
        rW = {**r, "cands": {"E1-0.5": rows}}
        marks = RE.emu_marks(rW, None, "b")
        own = [{h for h in e.get("hot", []) if h in leaves} for e in rows]

        def members(i):
            s = set()
            for h in rows[i].get("hot", []):
                if h in tr:
                    s |= set(tr[h]["members"])
            return s & set(clients)
        out.append(save(r["run"], "emulation", W, clients, leaves, marks, own, counts(marks, members, set(clients))))
    return out


def sim_one(rd):
    import sim_groups as SG
    rd = Path(rd)
    clients, _, leaves = SG.setup(rd)
    ons = EV.EL.sim_onsets(rd)
    cs = set(clients)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    import r1
    plan = json.loads(SG.read_text(rd / "v3-plan.json"))
    topo = {n: set(c) & cs for n, (lv, c) in r1.topo_sets(plan).items()}
    mem_of = lambda tg: cs if tg == "up" else topo.get(tg, set())  # noqa: E731
    out = []
    for W in EV.WS:
        ev = EV.EL.sim_events(rd, W, clients, ons)
        marks = []
        for e in ev:
            ones, na = set(e["ones"]) & cs, set(e["na"]) & cs
            marks.append((ones, cs - ones - na, na))
        own = [{x["target"] for x in w if x["target"] in leaves and x["start"] <= e["t0"] <= x["end"] + 0.5} for e in ev]

        def members(i):
            ns = {x["target"] for x in w if x["start"] - 0.5 <= ev[i]["t0"] <= x["end"] + 0.5}
            return set(cs) if "up" in ns else set().union(*[mem_of(n) for n in ns]) if ns else set()
        out.append(save(rd.name, EV.sim_set(rd.name, len(clients)), W, clients, leaves, marks, own, counts(marks, members, cs)))
    return out


def save(run, dset, W, clients, leaves, marks, own, cnt):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{run}-W{W:g}.pkl"
    with f.open("wb") as fh:
        pickle.dump({"clients": clients, "leaves": leaves, "marks": marks, "own": own}, fh)
    return {"run": run, "set": dset, "W": W, "counts": cnt, "cache": str(f)}


def read_one(args):
    meta, rates = args
    d = pickle.loads(Path(meta["cache"]).read_bytes())
    clients, leaves, marks, own = d["clients"], d["leaves"], d["marks"], d["own"]
    n_ev = len(marks)
    acc, seq = {}, []
    for i in range(n_ev):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    rows = []
    for name in ("hard", "err95", "err99"):
        R = RF.Refine(clients) if name == "hard" else ER.RefineErr(clients, rates["p_miss"], rates["p_fa"], int(name[3:]) / 100)
        tr = Track(clients, leaves, n_ev)
        for i in range(n_ev):
            t = time.perf_counter()
            R.add(*marks[i])
            dt = time.perf_counter() - t
            tr.update(i, [g for g in R.block.values() if g], set(R.of), seq[i], dt)
        x = {"reader": name, "ver": "b", "level": None, **tr.result(), "contradictions": R.contradictions}
        if name != "hard":
            x["kept"], x["dev_cuts"] = R.kept, R.dev_cuts
        rows.append(x)
    return {**{k: meta[k] for k in ("run", "set", "W")}, "clients": len(clients), "events": n_ev,
            "leaves": {n: len(m) for n, m in leaves.items()}, "own_total": seq[-1] if seq else {}, "rates": rates, "rows": rows}


def todo_runs():
    import nprc_emu as NE
    emu = [(x, None) for x in NE.in_scope_multi()]
    sim = [r for r in EV.sim_runs() if EV.sim_set(Path(r).name, 1000 if "n1000" in r else 300 if "n300" in r else 100 if "n100" in r else 0)]
    return emu, sim


def main(cmd, jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    if cmd == "rates":
        f = OUT / "rates-rows.jsonl"
        done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
        emu, sim = todo_runs()
        with Pool(jobs, maxtasksperchild=4) as p, f.open("a") as fh:
            for fn, items in ((emu_one, [x for x in emu if json.loads(x[0])["run"] not in done]),
                              (sim_one, [x for x in sim if Path(x).name not in done])):
                for res in p.imap_unordered(fn, items):
                    for x in res:
                        fh.write(json.dumps(x) + "\n")
                    fh.flush()
                    print("rates", res[0]["run"], flush=True)
        return
    M = [json.loads(x) for x in (OUT / "rates-rows.jsonl").read_text().splitlines() if x.strip()]
    pooled = {}
    for m in M:
        k = (m["set"], m["W"])
        a = pooled.setdefault(k, {"mem_obs": 0, "miss": 0, "non_obs": 0, "fa": 0})
        for q in a:
            a[q] += m["counts"][q]
    rates = {k: {**a, "p_miss": a["miss"] / a["mem_obs"] if a["mem_obs"] else 0.0,
                 "p_fa": a["fa"] / a["non_obs"] if a["non_obs"] else 0.0} for k, a in pooled.items()}
    (OUT / "rates.json").write_text(json.dumps([{"set": k[0], "W": k[1], **v} for k, v in rates.items()], indent=1))
    f = OUT / "read-rows.jsonl"
    done = set()
    if f.exists():
        done = {(json.loads(x)["run"], json.loads(x)["W"]) for x in f.read_text().splitlines() if x.strip()}
    items = [(m, rates[(m["set"], m["W"])]) for m in M if (m["run"], m["W"]) not in done]
    with Pool(jobs, maxtasksperchild=8) as p, f.open("a") as fh:
        for res in p.imap_unordered(read_one, items):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
