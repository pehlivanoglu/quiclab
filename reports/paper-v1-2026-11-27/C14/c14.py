#!/usr/bin/env python3
"""C14: a truth-free delay rule on top of frozen grouping v2, go / no-go trial on 10 runs. Read only; nothing frozen is
edited (grouping v2, readers, c7, detector are imported unchanged; the variant wraps the reader object of one replay).

    c14.py rows [--only run,run] [--jobs N]  -> scratchpad c14/rows.jsonl
    c14.py report                            -> C14/c14-table.md, C14/c14-table.csv (+ stdout)

Values per client and event (only what the detector computes per tick; C12 section on cost):
  x1max   highest F1 (queueing delay, ms) in [t0, close];
  rise    detector onset - t0 for a client alarming in the event (onset in [t0, close]); for a client not alarming:
          rz = start of the z1 >= 1 run holding the window maximum - t0 (C12 rz);
  sd1     the detector's own calm deviation of F1 at t0 (the sd that normalises z1, floor included; run_cusum's var);
  rdur    alarm time - onset of that alarm (alarming clients only).
Emulation: tick files, run_cusum at G = 72 (copy with sd1 / zc1 histories, as c12.runz), spans by on_spans: the same
alarms the D4 n = 6 event lists were built from. Simulation: qdelay-ticks.npz, frozen-detector spans, z1 and sd1 from
c12.approx_z's replay (GUESSED, as C12), event lists of the frozen detector (preliminary).
Spread (user answer, option 1, no factor): x1 variant = median sd1 over the block's marked members; rise variant =
median rdur over the block's marked members.
U1 (after the reader's own step of the event, R.add): for every live block with >= 4 marked members having the value:
  sort, split at the largest gap with >= 2 clients on each side; if |median A - median B| > k x spread, the smaller side
  is cut off into a new block, everything else stays (user answer 2c). Equal sizes: the side with the higher values is
  cut (FLAG: tie rule, not asked). Logged in the reader's cutlog as kind "u1" (c7 counts it as a split).
U2 (before R.add): in every marked block (k > n - k of its judged members, the merge layer's rule c7.py:142), a member
  judged outside whose value lies within k x spread of the median of the marked members is NA in that event (user
  answer 3a) for the reader and for the merge counters.
Variants: x1 / rise, each U1, U2, both, k = 0.5 / 1 / 2; plus frozen v2. Scores: c7._read unchanged (rem, rem_merge),
ARI (a) through the S2-C hook, own events by the plan rule (emulation) / stored (simulation), as S2-B.
"""
from __future__ import annotations

import inspect
import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2C"), str(P1 / "S2B"), str(P1 / "C12")]
import s2c  # noqa: E402,F401  (ARI hook on gscore.Track; sets every path through s2b)
import s2b  # noqa: E402
import c12  # noqa: E402
import c7  # noqa: E402
import grouping_v2 as V2  # noqa: E402
import readers as RD  # noqa: E402

SCR = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/b3b4d4fa-c4df-4d42-a092-054bbcc96886/scratchpad/c14")
RUNS = json.loads(Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/b3b4d4fa-c4df-4d42-a092-054bbcc96886/scratchpad/pick.json").read_text())
G6 = 72.0
KS = (0.5, 1.0, 2.0)
VARIANTS = [("v2", None, None)] + [(f"{u}-{q}", u, q) for q in ("x1", "rise") for u in ("U1", "U2", "both")]


# ── signals ───────────────────────────────────────────────────────────────

def runz_sd():
    import shadow_v2_step3 as s3
    src = inspect.getsource(s3.run_cusum)
    a = "zc1_hist, zc3_hist = np.full(n, np.nan), np.full(n, np.nan)"
    b = 'zc1_hist[k], zc3_hist[k] = zc_now["F1"], zc_now["F3"]'
    c = 'return {"G": G,'
    assert src.count(a) == src.count(b) == src.count(c) == 1
    src = src.replace(a, a + "\n    sd1_hist = np.full(n, np.nan)")
    src = src.replace(b, b + '\n        sd1_hist[k] = max(math.sqrt(max(var["F1"], 0.0)), FLOORS["F1"])')
    src = src.replace(c, 'return {"zc1": zc1_hist, "sd1": sd1_hist, "G": G,')
    ns = dict(s3.__dict__)
    exec(compile(src, s3.__file__, "exec"), ns)
    return ns["run_cusum"]


def approx_z_sd(t, f1, bad, spans, T, floor):
    """c12.approx_z with the deviation it uses returned as well (same code path)"""
    src = inspect.getsource(c12.approx_z)
    old = "    z[ok] = zz[ok]\n    return z"
    assert src.count(old) == 1
    ns = dict(c12.__dict__)
    exec(compile(src.replace(old, "    z[ok] = zz[ok]\n    return z, sig").replace("return z\n", "return z, None\n", 1)
                 .replace("def approx_z(", "def approx_z_sd("), c12.__file__, "exec"), ns)
    return ns["approx_z_sd"](t, f1, bad, spans, T, floor)


def emu_signals(path, clients):
    import det_eval as d
    import shadow_v3 as V3
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    from runpath import resolve
    rd = resolve(path)
    run = d.Run(rd)
    files = c12.tick_files(rd, run.subs)
    V3.setup()
    rz = runz_sd()
    per = {}
    T = None
    for s in clients:
        df = s3.load_flow(files[s])
        r = rz(df, V3.LABEL, G6, False)
        spans = s5.on_spans(r, s3.THETA_ON)
        f1 = df.F1.to_numpy(float)
        bad = df.masked.to_numpy(bool) | df.no_data.to_numpy(bool)
        z = np.where(np.isfinite(f1) & ~bad, r["zc1"], np.nan)
        T = float(np.median(np.diff(r["t"])))
        per[s] = (r["t"], f1, df.F2.to_numpy(float), z, r["sd1"], spans)
    M = c12.stack({s: (v[0], v[1], v[2], v[3], v[4], v[5]) for s, v in per.items()}, clients)
    M["sd1"] = M.pop("za")          # stack's 4th array slot carries sd1 here
    M["T"] = T
    return M


def sim_signals(path, clients):
    import shadow_v2_frozen as fz
    from runpath import resolve
    rd = resolve(path)
    z = np.load(rd / "sim" / "qdelay-ticks.npz")
    cl = list(z["clients"])
    T = float(z["T"])
    F1 = z["F1"].astype(float)
    bad = z["masked"] | z["no_data"]
    K = F1.shape[1]
    t = (np.arange(K) + 1) * T
    spans = {c: [] for c in cl}
    for ci, on, off, ons in zip(z["alarm_client"], z["alarm_on"], z["alarm_off"], z["alarm_onset"]):
        spans[cl[ci]].append((float(on), float(off), float(ons)))
    floor = fz.FROZEN["OWD"]["floors"]["F1"]
    idx = [cl.index(c) for c in clients]
    F1, bad = F1[idx], bad[idx]
    Z, S = [], []
    for i, c in enumerate(clients):
        zz, sg = approx_z_sd(t, F1[i], bad[i], spans[c], T, floor)
        Z.append(zz)
        S.append(sg if sg is not None else np.full(K, np.nan))
    return {"t": t, "F1": F1, "F2": F1 * np.nan, "z1": np.stack(Z), "sd1": np.stack(S), "spans": {c: spans[c] for c in clients},
            "T": T, "z_guessed": True}


def values(M, clients, t0, close):
    ev = c12.event_values({**M, "za": M["z1"]}, clients, t0, close)
    t = M["t"]
    k0 = c12.kidx(t, t0)
    rdur = np.full(len(clients), np.nan)
    for i, c in enumerate(clients):
        sp = [s for s in M["spans"][c] if t0 - 1e-6 <= s[2] <= close + 1e-6]
        if sp:
            rdur[i] = sp[0][0] - sp[0][2]
    rise = np.where(np.isfinite(ev["rise_on"]), ev["rise_on"], ev["rz"])
    return {"x1": ev["x1_mx"], "rise": rise, "sd1": M["sd1"][:, k0], "rdur": rdur, "alarm": np.isfinite(ev["rise_on"])}


# ── the variant ───────────────────────────────────────────────────────────

MOVED = set()
_mu = c7.Merge.update


def merge_update(self, R, inside, outside):
    return _mu(self, R, inside, outside - MOVED if MOVED else outside)


c7.Merge.update = merge_update


class Variant:
    """wraps one RD.Reader: U2 before its add, U1 after it; records block maps for the split comparison"""

    def __init__(self, R, clients, events, V, use, q, k, base_splits, leaves):
        self.R, self.clients, self.events, self.V, self.use, self.q, self.k = R, clients, events, V, use, q, k
        self.ci = {c: i for i, c in enumerate(clients)}
        self.i = -1
        self.stats = {"u1_cuts": 0, "u2_na": 0, "u2_moved_clients": 0}
        self.pend = [dict(s) for s in base_splits]
        self.leaf_of = {c: n for n, m in leaves.items() for c in m}
        self.base = []

    def __getattr__(self, name):
        return getattr(self.R, name)

    def _val(self, c, key):
        v = self.V[self.i][key][self.ci[c]]
        return float(v) if np.isfinite(v) else None

    def _spread(self, cs):
        key = "sd1" if self.q == "x1" else "rdur"
        v = [self._val(c, key) for c in cs]
        v = [x for x in v if x is not None]
        return float(np.median(v)) if v else None

    def add(self, inside, outside, na):
        global MOVED
        self.i += 1
        MOVED = set()
        if self.use in ("U2", "both"):
            for b, g in list(self.R.block.items()):
                if not g:
                    continue
                kk = len(g & inside)
                n = kk + len(g & outside)
                if not (n and kk > n - kk):
                    continue
                mv = [x for x in (self._val(c, self.q) for c in g & inside) if x is not None]
                sp = self._spread(g & inside)
                if not mv or sp is None:
                    continue
                ref = float(np.median(mv))
                for c in g & outside:
                    v = self._val(c, self.q)
                    if v is not None and abs(v - ref) <= self.k * sp:
                        MOVED.add(c)
            if MOVED:
                self.stats["u2_na"] += 1
                self.stats["u2_moved_clients"] += len(MOVED)
                outside, na = outside - MOVED, set(na) | MOVED
        n0 = len(self.R.cutlog)
        self.R.add(inside, outside, na)
        if self.use is None:
            for j in range(n0, len(self.R.cutlog)):
                _k, A, B = c7.cut_sides(self.R, j)
                la = {self.leaf_of.get(c) for c in A} - {None}
                lb = {self.leaf_of.get(c) for c in B} - {None}
                self.base.append({"ev": self.i, "A": sorted(A), "B": sorted(B), "correct": bool(A and B and not (la & lb))})
        if self.use in ("U1", "both"):
            for b, g in list(self.R.block.items()):
                if not g or b not in self.R.block:
                    continue
                mk = [(self._val(c, self.q), c) for c in sorted(g & inside)]
                mk = sorted((v, c) for v, c in mk if v is not None)
                if len(mk) < 4:
                    continue
                gaps = [(mk[j + 1][0] - mk[j][0], j) for j in range(1, len(mk) - 2)]   # >= 2 on each side
                gap, j = max(gaps)
                lo, hi = [c for _, c in mk[:j + 1]], [c for _, c in mk[j + 1:]]
                sp = self._spread([c for _, c in mk])
                if sp is None:
                    continue
                d = abs(float(np.median([v for v, _ in mk[j + 1:]])) - float(np.median([v for v, _ in mk[:j + 1]])))
                if d > self.k * sp:
                    cut = lo if len(lo) < len(hi) else hi          # smaller side; equal: the higher values (FLAG)
                    rest = sorted(set(g) - set(cut))
                    self.R.cutlog.append((self.i, "u1", frozenset(cut), len(g), len(mk), {"rest": rest}))
                    self.R._new_blocks(b, [set(cut), set(rest)])
                    self.stats["u1_cuts"] += 1
        # correct base splits: first event with A and B in different blocks
        of = self.R.of
        for s in self.pend:
            if "sep" not in s and self.i >= 0:
                ba = {of.get(c) for c in s["A"]} - {None}
                bb = {of.get(c) for c in s["B"]} - {None}
                if not (ba & bb):
                    s["sep"] = self.i


# ── one run ───────────────────────────────────────────────────────────────

def one(item):
    import pickle
    kind, (sset, det, run, cache, path) = item
    t0w = time.time()
    if kind == "emu":
        d, own = s2b.Q5.plan_own((sset, det, run, cache, path))
    else:
        d = pickle.loads(Path(cache).read_bytes())
        own = d["own"]
    clients, leaves, events = d["clients"], d["leaves"], d["events"]
    M = emu_signals(path, clients) if kind == "emu" else sim_signals(path, clients)
    V = [values(M, clients, t0, close) for t0, close, _n in events]
    d2 = dict(d)
    d2["own"] = own
    p = SCR / "tmp" / f"{run}.pkl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(pickle.dumps(d2))
    key = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
    out = {"kind": kind, "set": sset, "run": run, "clients": len(clients), "events": len(events), "leaves": {n: len(m) for n, m in leaves.items()},
           "T": M["T"], "rows": {}}
    base_splits = []
    try:
        for name, use, q in VARIANTS:
            for k in ([None] if use is None else KS):
                holder = {}

                def fac(cl, ev, use=use, q=q, k=k):
                    w = Variant(RD.Reader(cl, V2.TOL, V2.TOL, V2.LV, mode=V2.READER_MODE), clients, events, V, use, q, k,
                                [s for s in base_splits if s["correct"]], leaves)
                    holder["w"] = w
                    return w
                r = c7._read((sset, det, run, str(p), path), with_base=False, readers=[("R1", fac)],
                             mconf={"R1": [(V2.VAR, V2.SCORE, V2.LEVEL)]}, rem=True, rem_merge=True)
                w = holder["w"]
                if use is None:
                    base_splits = w.base
                m = r["merge"][key]
                a = s2c.__dict__  # noqa: F841
                res = {"ownsnap": m["ownsnap"], "frag": m["frag"], "wrong_end": m.get("wrong_end"),
                       "wrong_events": m.get("wrong_events"), "merge_ms": m.get("ms_per_event"),
                       "reader_ms": r["readers"]["R1"].get("reader_ms_per_event"), "stats": w.stats}
                if use is not None:
                    sep = [(s.get("sep"), s["ev"]) for s in w.pend]
                    res["base_correct"] = len(sep)
                    res["delayed"] = sum(1 for x, e in sep if x is not None and x > e)
                    res["prevented"] = sum(1 for x, e in sep if x is None)
                    res["earlier"] = sum(1 for x, e in sep if x is not None and x < e)
                else:
                    res["splits"] = len(w.base)
                    res["correct_splits"] = sum(s["correct"] for s in w.base)
                out["rows"][name if k is None else f"{name}|k{k:g}"] = res
    finally:
        p.unlink(missing_ok=True)
    out["wall_s"] = round(time.time() - t0w, 1)
    return out


def one_w(item):
    try:
        return one(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": item[1][2], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    SCR.mkdir(parents=True, exist_ok=True)
    if a[0] == "report":
        import c14report
        c14report.main()
        sys.exit()
    keep = set(a[a.index("--only") + 1].split(",")) if "--only" in a else set(RUNS)
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = [i for i in s2b.items() if i[1][2] in keep]
    print(len(its), "runs", flush=True)
    out = SCR / ("rows-test.jsonl" if "--only" in a else "rows.jsonl")
    with Pool(jobs, maxtasksperchild=1) as p, out.open("w") as fh:
        for r in p.imap_unordered(one_w, its):
            fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            print(r["run"], r.get("wall_s"), r.get("error", "")[:200], flush=True)
