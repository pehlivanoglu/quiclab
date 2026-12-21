#!/usr/bin/env python3
"""Event-building corrections (user note 2026-11-24e; measurement only, nothing in use changes).

Event rule: quiet time g 0.5 s, cap 1.5 s (chosen.form_gap), b marks, own-event rule 'now'. Variants:
  base  as before (chosen.py cache, cfg g0.5-c1.5);
  a     duplicate records ignored: an onset record of a client whose t_onset equals that of an earlier record of the
        same client is dropped everywhere (event forming and the NA spans). Emulation: r1.onsets_at's list is filtered
        before npr0b._worker uses it (key (flow, t_onset rounded to 1e-9)); simulation: sim/events-E0 + episodes
        onsets filtered by (flow, aligned t rounded to 1e-9) (same client => same alignment, so equal t <=> equal
        t_onset);
  ab    (a) and: an onset of a client already in the open event does not close the event and is ignored (it does
        not extend the quiet time either, FLAG).
Counted per run: duplicates dropped by (a); repeats ignored by (b) (onsets of clients already in the open event,
within the quiet time and cap).
Per run and variant: b marks, own events, truth error counts (errw.counts), event statistics, and the split of the
counted false alarms and misses (fa_split.split, same definitions).
Readers (refine/corr/read-rows.jsonl): hard; v1 (lead, user note 2026-11-25: miss-side tolerance only) and v1s, each
with one value t used as p_miss and as the counter's rate at a 0-majority (FLAG for v1), t 0.01 / 0.025 / 0.05 / 0.075 /
0.10 / 0.15 at 90 / 95 / 99 %; v1 0.05 / 95 % with the variant's measured p_fa as counter rate (check); the two-sided reader (RefineErr) at 95 %
with the variant's pair pooled over the emulation development runs.

    corr.py build --jobs N ; corr.py read --jobs N ; corr_report.py     -> refine/corr/
"""
import csv
import json
import os
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import cand as K  # noqa: E402
import chosen as C  # noqa: E402
import errw  # noqa: E402
import evwin as EV  # noqa: E402
import fa_split as FS  # noqa: E402
import refine_eval as RE  # noqa: E402
import v3eval as VE  # noqa: E402

OUT = HERE / "refine" / "corr"
CACHE = errw.CACHE.parent / "corr-cache"
VARS = ("a", "ab")
TOLS = (0.01, 0.025, 0.05, 0.075, 0.10, 0.15)
LVS = (0.90, 0.95, 0.99)
G, CAP = C.GAPS[K.CFG]


def form_gapx(ons, ignore_repeat, cnt):
    ev, cur, last = [], None, None
    for o in ons:
        if cur is not None and o["t"] <= last + G and o["t"] <= cur["t0"] + CAP:
            if o["flow"] not in cur["m"]:
                cur["m"][o["flow"]] = o
                last = o["t"]
                continue
            cnt["repeats"] += 1
            if ignore_repeat:
                continue
        if cur is not None:
            cur["close"] = min(last + G, cur["t0"] + CAP)
            ev.append(cur)
        cur, last = {"t0": o["t"], "m": {o["flow"]: o}}, o["t"]
    if cur is not None:
        cur["close"] = min(last + G, cur["t0"] + CAP)
        ev.append(cur)
    return ev


def dedup(ons, key, cnt):
    seen, out = set(), []
    for o in ons:
        k = (o["flow"], round(key(o), 9))
        if k in seen:
            cnt["dups"] += 1
            continue
        seen.add(k)
        out.append(o)
    return out


def save(run, dset, var, clients, leaves, marks, own, raw, members, extra, det="frozen"):
    """pickle <CACHE>/<run>-<var>.pkl (frozen detector, name unchanged) or <run>-<det>-<var>.pkl (other detectors)"""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / (f"{run}-{var}.pkl" if det == "frozen" else f"{run}-{det}-{var}.pkl")
    with f.open("wb") as fh:
        pickle.dump({"clients": clients, "leaves": leaves, "marks": marks, "own": own,
                     "events": [(e["t0"], e["close"], len(e["m"])) for e in raw]}, fh)
    cs = set(clients)
    row = {"run": run, "set": dset, "cfg": var, "cache": str(f), "counts": errw.counts(marks, members, cs), **extra}
    if det != "frozen":
        row["detector"] = det
    return row


def emu_build(args):
    rd, dset, name = args
    rd = Path(rd)
    import npr0
    import r1
    N = EV.npr0b_mod()
    olds = [C.ROOT / "reports" / "npr-step0-2026-11-17" / "cache", C.ROOT / "reports" / "npr-2026-11-17" / "frozen-2026-11-18" / "cache"]
    npr0.CACHE = next((o for o in olds if (o / rd.parent.name / rd.name).exists()), C.TICK_CACHE)
    out = []
    orig_on, fw0, fwh0, cands0 = r1.onsets_at, N.form_window, N.form_while, N.CANDS
    for var in VARS:
        cnt = {"dups": 0, "repeats": 0}
        cap = {}

        def on_wrap(*a, **k):
            cfg, rec, ons = orig_on(*a, **k)
            return cfg, rec, dedup(ons, lambda o: o["t_onset"], cnt)

        def fw(ons, w):
            c = cnt if w == 0.5 else {"dups": 0, "repeats": 0}
            ev = form_gapx(ons, var == "ab", c)
            if w == 0.5:
                cap["ev"], cap["ons"] = ev, ons
            return ev
        r1.onsets_at, N.form_window, N.form_while, N.CANDS = on_wrap, fw, (lambda ons, maj: fw(ons, -1)), ("E1-0.5",)
        try:
            x = N._worker(rd)
        finally:
            r1.onsets_at, N.form_window, N.form_while, N.CANDS = orig_on, fw0, fwh0, cands0
        if "error" in x:
            raise RuntimeError(x["error"])
        rows = x["cands"]["E1-0.5"]
        raw = [{"t0": e["t0"], "close": e["close"], "m": {c: o["t"] for c, o in e["m"].items()}} for e in cap["ev"] if e["m"]]
        assert len(raw) == len(rows)
        clients = list(x["clients"])
        cs = set(clients)
        tr = x["truth"]
        leaves = {n: set(v["members"]) & cs for n, v in tr.items() if v["level"] == "leaf"}
        marks = RE.emu_marks({**x, "cands": {"E1-0.5": rows}}, None, "b")
        own = [{h for h in e.get("hot", []) if h in leaves} for e in rows]
        mem = []
        for e in rows:
            s = set()
            for h in e.get("hot", []):
                if h in tr:
                    s |= set(tr[h]["members"])
            mem.append(s & cs)
        members = lambda i: mem[i]  # noqa: E731
        plan = json.loads((rd / "v3-plan.json").read_text())
        eg = plan["egress"]
        hops = {c: [v["hop"] for v in eg.values() if c in v["clients"]] for c in cs}
        stim = [(float(w["start"]), float(w["end"]), w["target"]) for w in csv.DictReader(open(rd / "v3-stimuli.csv"))]
        nodecl = {n: set(v["clients"]) for n, v in eg.items()}
        wins = {c: [(s, e) for s, e, tg in stim if c in nodecl.get(tg, set())] for c in cs}
        ons_of = {}
        for o in cap["ons"]:
            ons_of.setdefault(o["flow"], []).append(o["t"])
        sp = FS.split(rd, raw, marks, members, lambda c: wins[c], lambda c: hops[c], FS.gt1(rd), ons_of, FS.Keys(rd))
        wins_tr = [(s, e, tg) for s, e, tg in stim if tg in tr]
        st = EV.event_stats(raw, wins_tr, lambda tg: set(tr[tg]["members"]) & cs, leaves)
        out.append(save(name, dset, var, clients, leaves, marks, own, raw, members, {**cnt, "split": sp, "stats": st}))
    return out


def sim_build(rd, sim_dir=None, det="frozen"):
    """rd = the run folder (plan, topology, windows, GT1, raw output); sim_dir = the detector's folder
    (episodes + events-E0.json; default <rd>/sim); det = detector label (frozen | v3)."""
    import r1
    import sim_groups as SG
    rd = Path(rd)
    clients, _, leaves = SG.setup(rd)
    cs = set(clients)
    ons0 = [o for o in EV.EL.sim_onsets(rd, sim_dir, det) if o["flow"] in cs]
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    plan = json.loads(SG.read_text(rd / "v3-plan.json"))
    topo = {n: set(c) & cs for n, (lv, c) in r1.topo_sets(plan).items()}
    tgt = lambda t: cs if t == "up" else topo.get(t, set())  # noqa: E731
    hops = {}
    for v in plan["egress"].values():
        for c in v["clients"]:
            hops.setdefault(c, []).append(v["hop"])
    wins = {}
    for x in w:
        for c in tgt(x["target"]):
            wins.setdefault(c, []).append((x["start"], x["end"]))
    wtr = [(x["start"], x["end"], x["target"]) for x in w if x["target"] == "up" or x["target"] in topo]
    dset = EV.sim_set(rd.name, len(clients))
    N = EV.EL.npr0b
    fw0 = N.form_window
    out = []
    for var in VARS:
        cnt = {"dups": 0, "repeats": 0}
        ons = dedup(ons0, lambda o: o["t"], cnt)
        cap = {}

        def fw(o, W):
            cap["ev"] = form_gapx(o, var == "ab", cnt)
            return cap["ev"]
        N.form_window = fw
        try:
            ev = EV.EL.sim_events(rd, 0.5, clients, ons)
        finally:
            N.form_window = fw0
        raw = [{"t0": e["t0"], "close": e["close"], "m": {c: o["t"] for c, o in e["m"].items()}} for e in cap["ev"]]
        marks = []
        for e in ev:
            ones, na = set(e["ones"]) & cs, set(e["na"]) & cs
            marks.append((ones, cs - ones - na, na))
        own = [{x["target"] for x in w if x["target"] in leaves and x["start"] <= e["t0"] <= x["end"] + 0.5} for e in ev]
        mem = []
        for e in ev:
            ns = {x["target"] for x in w if x["start"] - 0.5 <= e["t0"] <= x["end"] + 0.5}
            mem.append(set(cs) if "up" in ns else set().union(*[tgt(n) for n in ns]) if ns else set())
        members = lambda i: mem[i]  # noqa: E731
        ons_of = {}
        for o in ons:
            ons_of.setdefault(o["flow"], []).append(o["t"])
        sp = FS.split(rd, raw, marks, members, lambda c: wins.get(c, []), lambda c: hops.get(c, []), FS.gt1(rd), ons_of, FS.Keys(rd))
        st = EV.event_stats(raw, wtr, tgt, leaves)
        out.append(save(rd.name, dset, var, clients, leaves, marks, own, raw, members, {**cnt, "split": sp, "stats": st}, det))
    return out


def _call(x):
    return emu_build(x) if isinstance(x, tuple) else sim_build(x)


def build(jobs):
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "build-rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    emu, ho, sim = C.todo()
    built = {json.loads(x)["run"] for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()}
    items = [(r, s, d["run"]) for r, s, d in emu + ho if d["run"] not in done] + [r for r in sim if Path(r).name in built and Path(r).name not in done]
    with Pool(jobs, maxtasksperchild=2) as p, f.open("a") as fh:
        for res in p.imap_unordered(_call, items):
            for x in res:
                fh.write(json.dumps(x) + "\n")
            fh.flush()
            print("built", res[0]["run"], flush=True)


def pair(M, var):
    return C.pooled(M, lambda m: m["set"] == "emulation" and m["cfg"] == var)


def readers(var, P):
    R = [("hard", None), ("err 95", dict(p_miss=P[var][0], p_fa=P[var][1], level=0.95, mode="err"))]
    for md in ("v1", "v1s"):
        for lv in LVS:
            for t in TOLS:
                R.append((f"{md} t{t:g} {lv * 100:g}", dict(p_miss=t, p_fa=t, level=lv, mode=md)))
    # counter-rate check for the lead row (FLAG): v1 at 0.05 / 95 % with the variant's measured p_fa as counter rate
    R.append(("v1 t0.05 95 pfpair", dict(p_miss=0.05, p_fa=P[var][1], level=0.95, mode="v1")))
    return R


def read(jobs):
    M = [json.loads(x) for x in (OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    B = [json.loads(x) for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    base = [{**m, "cfg": "base"} for m in B if m["cfg"] == K.CFG]
    P = {"base": tuple(json.loads((K.OUT / "pairs.json").read_text())["GAP"]), "a": pair(M, "a"), "ab": pair(M, "ab")}
    (OUT / "pairs.json").write_text(json.dumps(P, indent=1))
    f = OUT / "read-rows.jsonl"
    done = {(json.loads(x)["run"], json.loads(x)["cfg"]) for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    items = [(m, readers(m["cfg"], P)) for m in base + M if (m["run"], m["cfg"]) not in done]
    with Pool(jobs, maxtasksperchild=8) as p, f.open("a") as fh:
        for res in p.imap_unordered(VE.read_one, items):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


if __name__ == "__main__":
    a = sys.argv[1:]
    j = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2
    build(j) if a[0] == "build" else read(j)
