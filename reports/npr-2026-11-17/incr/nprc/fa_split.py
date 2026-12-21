#!/usr/bin/env python3
"""What the measured false-alarm and miss counts contain (user note 2026-11-24d, item 1; measurement only).
Quiet-time rule g 0.5 s / cap 1.5 s, b marks, events and marks of chosen.py (cache), the same member rule as the
GAP pair (errw.counts: simulation = a plan window holds t0 from 0.5 s before its start to 0.5 s after its end, 'up' =
everyone; emulation = the event's GT 'hot' sets). No duplicate-record correction (not in place).

False alarm = non-member with an observed mark 1. Its onset time t (aligned, as the events use it) is split into:
  (a) own congestion by the truth: a GT1 episode (truth/gt1.csv) on a hop of the client's path (plan egress nodes
      holding the client) with start - 0.5 <= t <= end + 0.5 (FLAG tolerance), or a plan window whose target holds
      the client starts within the event (t0 <= start <= close);
  (b) not (a): |t - nearest keyframe send time of that client| <= one frame interval (clients/<sid>-frames.csv,
      keyframe = 1, run clock from events.csv epoch; frame interval = median send spacing) and no plan window of the
      client holds t (start - 0.5 .. end + 0.5);
  (c) the rest.
Miss = member with an observed mark 0. Its congestion span = the plan window(s) of a target holding the client that
hold t0 (start - 0.5 .. end + 0.5; emulation: v3-stimuli windows of the hot targets holding the client; if none,
t0 .. close, FLAG). Split:
  (a) the member already alarmed in this congestion: an onset in [span start - 0.5, t0);
  (d) an onset of the member between t0 and the close that is not in the event (the event was closed by another
      rule, e.g. a duplicate record or a repeated alarm);
  (b) its next onset comes after the close and within the span (lateness = onset - close);
  (c) no onset in the span at all.
(first matching in the order a, d, b, c).

    fa_split.py --jobs N ; fa_split.py report     -> refine/fa-split/
"""
import csv
import json
import pickle
import sys
from bisect import bisect_left
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import cand as K  # noqa: E402
import chosen as C  # noqa: E402
import evwin as EV  # noqa: E402

OUT = HERE / "refine" / "fa-split"
C5_RUN = "sim-C-C5-T4-n1000-pfifo-r1"


def gt1(rd):
    p = rd / "truth" / "gt1.csv"
    out = {}
    if p.exists():
        for r in csv.DictReader(open(p)):
            out.setdefault(r["hop"], []).append((float(r["start_s"]), float(r["end_s"])))
    return out


def epoch_unix_ns(rd):
    import sim_groups as SG
    r = next(csv.DictReader(SG.read_text(rd / "events.csv").splitlines()))
    return int(r["applied_unix_ns"]) - round(float(r["applied_s"]) * 1e9)


class Keys:
    def __init__(self, rd):
        self.rd, self.ep, self.cache = rd, epoch_unix_ns(rd), {}

    def get(self, c):
        if c not in self.cache:
            import sim_groups as SG
            f = self.rd / "clients" / f"{c}-frames.csv"
            try:
                rows = list(csv.DictReader(SG.read_text(f).splitlines()))
            except Exception:  # noqa: BLE001
                self.cache[c] = (np.array([]), 0.0)
                return self.cache[c]
            s = np.array([int(r["send_us"]) for r in rows], dtype=float)
            kf = np.array([(int(r["send_us"]) * 1000 - self.ep) / 1e9 for r in rows if r["keyframe"] == "1"])
            fi = float(np.median(np.diff(s))) / 1e6 if len(s) > 1 else 0.0
            self.cache[c] = (np.sort(kf), fi)
        return self.cache[c]


def near_key(keys, c, t):
    kf, fi = keys.get(c)
    if not len(kf):
        return False
    j = bisect_left(kf, t)
    d = min(abs(kf[k] - t) for k in (j - 1, j) if 0 <= k < len(kf))
    return d <= fi


def split(rd, events, marks, members, wins_of, hops_of, G, ons_of, keys):
    fa, ms, late = Counter(), Counter(), []
    for i, (e, (ins, out, na)) in enumerate(zip(events, marks)):
        t0, cl = e["t0"], e["close"]
        mem = members(i)
        for c in ins - mem:
            t = e["m"][c]
            own = any(s - 0.5 <= t <= en + 0.5 for h in hops_of(c) for s, en in G.get(h, []))
            starts = any(t0 <= s <= cl for s, en in wins_of(c))
            if own or starts:
                fa["a"] += 1
            elif near_key(keys, c, t) and not any(s - 0.5 <= t <= en + 0.5 for s, en in wins_of(c)):
                fa["b"] += 1
            else:
                fa["c"] += 1
        for c in out & mem:
            sp = [(s, en) for s, en in wins_of(c) if s - 0.5 <= t0 <= en + 0.5]
            lo, hi = (min(s for s, _ in sp) - 0.5, max(en for _, en in sp) + 0.5) if sp else (t0, cl)
            ts = ons_of.get(c, [])
            if any(lo <= t < t0 for t in ts):
                ms["a"] += 1
            elif any(t0 <= t <= cl for t in ts):
                ms["d"] += 1
            else:
                nx = [t for t in ts if cl < t <= hi]
                if nx:
                    ms["b"] += 1
                    late.append(min(nx) - cl)
                else:
                    ms["c"] += 1
    return {"fa": dict(fa), "miss": dict(ms), "late": late}


def cache_of(run):
    B = [json.loads(x) for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    m = [x for x in B if x["run"] == run and x["cfg"] == K.CFG]
    if not m:
        raise RuntimeError(f"no chosen.py events for {run}")
    m = m[0]
    return pickle.loads(Path(m["cache"]).read_bytes())


def emu_one(rd):
    rd = Path(rd)
    x, names = C.emu_worker(rd, with_05=False)
    rows, raw = names[K.CFG]
    d = cache_of(x["run"])
    assert len(d["marks"]) == len(raw)
    cs = set(x["clients"])
    tr = x["truth"]
    plan = json.loads((rd / "v3-plan.json").read_text())
    eg = plan["egress"]
    hops = {c: [v["hop"] for v in eg.values() if c in v["clients"]] for c in cs}
    stim = [(float(w["start"]), float(w["end"]), w["target"]) for w in csv.DictReader(open(rd / "v3-stimuli.csv"))]
    nodecl = {n: set(v["clients"]) for n, v in eg.items()}
    wins = {c: [(s, e) for s, e, tg in stim if c in nodecl.get(tg, set())] for c in cs}

    def members(i):
        s = set()
        for h in rows[i].get("hot", []):
            if h in tr:
                s |= set(tr[h]["members"])
        return s & cs
    ons = {}
    for e in raw:
        for c, t in e["m"].items():
            ons.setdefault(c, []).append(t)
    return {"run": x["run"], "set": "emulation",
            **split(rd, raw, d["marks"], members, lambda c: wins[c], lambda c: hops[c], gt1(rd), ons, Keys(rd))}


def sim_one(rd):
    import r1
    import sim_groups as SG
    rd = Path(rd)
    clients, _, leaves = SG.setup(rd)
    cs = set(clients)
    ons = [o for o in EV.EL.sim_onsets(rd) if o["flow"] in cs]
    raw = C.form_gap(ons, *C.GAPS[K.CFG])
    raw = [{"t0": e["t0"], "close": e["close"], "m": {c: o["t"] for c, o in e["m"].items()}} for e in raw]
    d = cache_of(rd.name)
    assert len(d["marks"]) == len(raw)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    plan = json.loads(SG.read_text(rd / "v3-plan.json"))
    topo = {n: set(c) & cs for n, (lv, c) in r1.topo_sets(plan).items()}
    tgt = lambda t: cs if t == "up" else topo.get(t, set())  # noqa: E731
    eg = plan["egress"]
    hops = {}
    for v in eg.values():
        for c in v["clients"]:
            hops.setdefault(c, []).append(v["hop"])
    wins = {}
    for x in w:
        for c in tgt(x["target"]):
            wins.setdefault(c, []).append((x["start"], x["end"]))

    def members(i):
        ns = {x["target"] for x in w if x["start"] - 0.5 <= raw[i]["t0"] <= x["end"] + 0.5}
        return set(cs) if "up" in ns else set().union(*[tgt(n) for n in ns]) if ns else set()
    on = {}
    for o in ons:
        on.setdefault(o["flow"], []).append(o["t"])
    return {"run": rd.name, "set": EV.sim_set(rd.name, len(clients)),
            **split(rd, raw, d["marks"], members, lambda c: wins.get(c, []), lambda c: hops.get(c, []), gt1(rd), on, Keys(rd))}


def run(x):
    return sim_one(x) if "/simulation/" in x else emu_one(x)


def main(jobs):
    import nprc_emu as NE
    from runpath import run_dir
    OUT.mkdir(parents=True, exist_ok=True)
    emu = [str(run_dir(json.loads(l)["campaign"], json.loads(l)["run"])) for l in NE.in_scope_multi()]
    sim = [r for r in EV.sim_runs() if ("n100-" in r or "n300-" in r) and "-C5-" not in r] + [r for r in EV.sim_runs() if r.endswith(C5_RUN)]
    f = OUT / "rows.jsonl"
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    built = {json.loads(x)["run"] for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()}
    sim = [r for r in sim if Path(r).name in built]     # the same runs as the tables (evwin.sim_set)
    todo = [r for r in sim + emu if Path(r).name not in done]
    with Pool(jobs, maxtasksperchild=4) as p, f.open("a") as fh:
        for res in p.imap_unordered(run, todo):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


def report():
    built = {json.loads(x)["run"] for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()}
    P = [json.loads(x) for x in (OUT / "rows.jsonl").read_text().splitlines() if x.strip()]
    P = [p for p in P if p["run"] in built]
    order = ["emulation", "simulation, 100 clients", "simulation, 300 clients", C5_RUN]
    L = ["# False alarms and misses, split by cause (quiet-time rule g 0.5 s / cap 1.5 s, b marks; measured)\n", __doc__.split("    fa_split.py")[0].strip() + "\n",
         "| data set | runs | false alarms | (a) own congestion by the truth | (b) keyframe, no planned congestion | (c) rest |", "|---|---|---|---|---|---|"]
    for s in order:
        ps = [p for p in P if p["set"] == s or p["run"] == s and s == C5_RUN]
        if s == C5_RUN:
            ps = [p for p in P if p["run"] == C5_RUN]
        a = Counter()
        for p in ps:
            a.update(p["fa"])
        n = sum(a.values())
        if n:
            L.append(f"| {s} | {len(ps)} | {n} | " + " | ".join(f"{a[k]} ({a[k] / n:.1%})" for k in "abc") + " |")
    L += ["", "| data set | misses | (a) already alarmed in this congestion | (d) onset inside the event time, not in the event | (b) onset after the close | lateness s p50 / p90 | (c) no onset in the congestion |",
          "|---|---|---|---|---|---|---|"]
    for s in order:
        ps = [p for p in P if (p["run"] == C5_RUN if s == C5_RUN else p["set"] == s)]
        a = Counter()
        lt = []
        for p in ps:
            a.update(p["miss"])
            lt += p["late"]
        n = sum(a.values())
        if n:
            q = f"{np.percentile(lt, 50):.2f} / {np.percentile(lt, 90):.2f}" if lt else "-"
            L.append(f"| {s} | {n} | " + " | ".join(f"{a[k]} ({a[k] / n:.1%})" for k in "ad") + f" | {a['b']} ({a['b'] / n:.1%}) | {q} | {a['c']} ({a['c'] / n:.1%}) |")
    (OUT / "fa-split.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "report":
        report()
    else:
        main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
