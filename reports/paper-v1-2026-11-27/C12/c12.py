#!/usr/bin/env python3
"""C12 (user note 2026-11-28): does the queueing delay inside an event carry grouping information? Diagnosis only.

    c12.py list                       -> C12/items.json
    c12.py read [--jobs N] [--only a,b] -> C12/rows.jsonl (one line per run; resumable: runs already there are skipped)
    c12.py test <run>                 -> checks (z replay equal to the frozen code path; spans equal to the event marks)

Nothing in use changes: detector v3, grouping v2 / R1 and the event lists are read as they are. Read only on run folders.

Data sets (C7 / C11 event lists, detector v3 events in emulation, frozen-detector events in simulation): emulation dev 77,
the second development set (A.4 held-out list), K6 E2 / E3, the 'together' runs (C11), simulation 100 clients, dense
simulation sets (300 clients C2 L10; 1000 clients C3 / C4). Runs of blocks N1-N5 are left out everywhere (user note:
the held-out set N1-N5 is not used): 29 runs of the second development set, 3 'together' runs. C5 runs are not in the
note's list and are not read.

Per client, per tick (33 ms):
  x1 = F1, the detector's queueing delay in ms (min OWD sample of the tick minus the running minimum);
  x2 = F2 = F1[k] - F1[k-2] (the detector's slope, ms per 2 ticks);
  z1 = (F1 - mu) / max(sd, floor), clipped to +-4: the detector's own normalised value.
       Emulation: MEASURED, from a replay of the frozen run_cusum with one extra output (zc1_hist), source copied in this
       process (scripts/ unchanged); 'test' checks score and spans equal to the unmodified function.
       Simulation: GUESSED, approximation from F1 and the alarm episodes (the run keeps F1 only, not F2-F4 / loss): warm-up
       3 s of calm ticks, then EWMA (tau 60 s) on calm ticks; calm = no alarm episode [onset, end] within the last 1 s.
       The same approximation is also computed on emulation ('za') and compared with the measured z1 there.
Instants per event e (t0 = first onset, close): own alarm (alarm time of the client's episode whose onset is in
[t0, close]; alarming clients only), t0, close, and the max over the ticks ending in [t0, close]. Rise time: the
detector's onset - t0 (alarming clients), and 'rz' = start of the run of z1 >= 1 that holds the window max, searched back
up to 10 s, minus t0 (NaN when max z1 < 1) (FLAG: the 1).
Truth (scoring only): a leaf is congested in e when a window (plan) / a GT1 episode on a hop of its path overlaps
[t0 - 0.5, close + 0.5] (C8 rule, tol 0.5 s). Event class from the congested hops: one link / nested links (all
congested hops nested) / different subtrees (some two not nested). GT1 missing for the 300-client runs.
"""
from __future__ import annotations

import inspect
import json
import math
import pickle
import re
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(P1 / "C11"), str(P1 / "C10"), str(P1 / "C8"), str(P1 / "C7"), str(P1 / "C"),
                str(REP / "npr-2026-11-17" / "incr" / "nprc"), str(REP / "npr-2026-11-17" / "incr"), str(ROOT / "scripts"),
                str(REP)]
SCRATCH = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
CACHES = (REP / "npr-step0-2026-11-17" / "cache", REP / "npr-2026-11-17" / "frozen-2026-11-18" / "cache", SCRATCH / "tick-cache")
ROWS = SCRATCH / "c12" / "rows.jsonl"   # intermediate (large); the tables are written under C12/
NBLOCK = re.compile(r"(^|-)v4-N[1-5]-")
KEEP = ("emulation", "emulation, held-out", "K6 E2 (GOP)", "K6 E3 (CoDel / fq_codel)", "simulation, 100 clients",
        "simulation, 300 clients", "simulation, uneven 1000 clients")
FEATS = ("x1_al", "x1_t0", "x1_cl", "x1_mx", "x2_al", "x2_t0", "x2_cl", "x2_mx", "rise_on", "rz")
THR = (1.0, 2.0, 3.0)
TOL = 0.5
NS = 10          # sampled client pairs per leaf / leaf pair and event (AUC)
MAXLP = 12       # leaf pairs per event and feature (seeded sample when more)


def group_of(sset):
    if sset == "emulation":
        return "emulation dev 77"
    if sset == "emulation, held-out":
        return "second development set (no N1-N5)"
    if sset.startswith("K6"):
        return sset
    if sset.startswith("scope-excluded"):
        return "together (no N4)"
    if sset == "simulation, 100 clients":
        return "simulation 100"
    if sset == "simulation, 300 clients":
        return "DENSE: simulation 300 (C2 L10)"
    return "DENSE: simulation 1000 (C3 / C4)"


def items():
    import c7
    out = []
    for s, det, run, cache, path in c7.items():
        if (s in KEEP or s.startswith("simulation, B6")) and not NBLOCK.search(run):
            out.append([s, det, run, cache, path])
    paths = {x["name"]: x["path"] for x in json.loads((P1 / "C11" / "runs.json").read_text())}
    for ln in (P1 / "C11" / "build-rows.jsonl").read_text().splitlines():
        b = json.loads(ln)
        if b.get("cfg") == "a" and "error" not in b and not NBLOCK.search(b["run"]):
            out.append(["scope-excluded: always congested together", "v3", b["run"], b["cache"], paths[b["run"]]])
    return out


# ------------------------------------------------------------------ signals
_RUNZ = None


def runz():
    """frozen run_cusum with zc1_hist in its output (source copied into a private namespace; scripts/ untouched)"""
    global _RUNZ
    if _RUNZ is None:
        import shadow_v2_step3 as s3
        src = inspect.getsource(s3.run_cusum)
        old = 'return {"G": G,'
        assert src.count(old) == 1
        ns = dict(s3.__dict__)
        exec(compile(src.replace(old, 'return {"zc1": zc1_hist, "G": G,'), s3.__file__, "exec"), ns)
        _RUNZ = ns["run_cusum"]
    return _RUNZ


def tick_files(rd, subs):
    for base in [rd / "shadow-v2"] + [c / rd.parent.name / rd.name / "shadow-v2" for c in CACHES]:
        files = {s: base / "ticks-frozen-owd" / f"{s}.csv" for s in subs}
        if all(f.exists() for f in files.values()):
            return files
    raise FileNotFoundError(f"no OWD tick files for {rd}")


def approx_z(t, f1, bad, spans, T, floor):
    """GUESSED z1 from F1 and alarm episodes (see docstring); vectorised replay of the calm-tick statistics."""
    from scipy.signal import lfilter
    K = len(t)
    lag = int(round(1.0 / T))
    busy = np.zeros(K + 1)
    for a, e, on in spans:          # score > 0 from onset to end (FLAG)
        i0, i1 = np.searchsorted(t, on, "left"), np.searchsorted(t, e, "right")
        busy[i0] += 1
        busy[min(K, i1)] -= 1
    busy = np.cumsum(busy)[:K] > 0
    cb = np.concatenate(([0], np.cumsum(busy)))
    k = np.arange(K)
    calm = (cb[k] - cb[np.maximum(0, k - lag)]) == 0     # no busy tick in [k - lag, k)
    calm[0] = True
    good = ~bad
    fin = np.isfinite(f1)
    z = np.full(K, np.nan)
    cc = np.cumsum(calm & good)
    warm = int(round(3.0 / T))
    if not (cc >= warm).any():
        return z
    armed = int(np.argmax(cc >= warm))
    init = f1[:armed + 1][(calm & good & fin)[:armed + 1]]
    mu0, var0 = (float(init.mean()), float(init.var())) if len(init) else (0.0, 0.0)
    a = T / 60.0
    upd = np.flatnonzero(calm & good & fin & (k > armed))
    x = f1[upd].astype(float)
    mu = lfilter([a], [1, -(1 - a)], x, zi=[(1 - a) * mu0])[0]
    mu_prev = np.concatenate(([mu0], mu[:-1]))
    u = (x - mu_prev) * (x - mu)
    var = lfilter([a], [1, -(1 - a)], u, zi=[(1 - a) * var0])[0]
    # stats in use at tick k = after the last update strictly before k
    j = np.searchsorted(upd, k, "left") - 1
    m_k = np.where(j >= 0, mu[np.clip(j, 0, None)] if len(mu) else mu0, mu0)
    v_k = np.where(j >= 0, var[np.clip(j, 0, None)] if len(var) else var0, var0)
    sig = np.maximum(np.sqrt(np.maximum(v_k, 0.0)), floor)
    zz = np.clip((f1 - m_k) / sig, -4, 4)
    ok = good & fin & (k > armed)
    z[ok] = zz[ok]
    return z


def emu_signals(path, clients):
    import det_eval as d
    import shadow_v3 as V3
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    from runpath import resolve
    rd = resolve(path)
    run = d.Run(rd)
    files = tick_files(rd, run.subs)
    V3.setup()
    floor = s3.FLOORS["F1"]
    rz = runz()
    per = {}
    for s in clients:
        df = s3.load_flow(files[s])
        r = rz(df, V3.LABEL, V3.G_REF, False)
        spans = s5.on_spans(r, s3.THETA_ON)
        f1 = df.F1.to_numpy(float)
        bad = df.masked.to_numpy(bool) | df.no_data.to_numpy(bool)
        z = np.where(np.isfinite(f1) & ~bad, r["zc1"], np.nan)
        T = float(np.median(np.diff(r["t"])))
        za = approx_z(r["t"], f1, bad, spans, T, floor)
        per[s] = (r["t"], f1, df.F2.to_numpy(float), z, za, spans)
    return stack(per, clients)


def stack(per, clients):
    K = max(len(v[0]) for v in per.values())
    t = max((v[0] for v in per.values()), key=len)
    M = {}
    for j, name in enumerate(("F1", "F2", "z1", "za")):
        A = np.full((len(clients), K), np.nan)
        for i, c in enumerate(clients):
            v = per[c][j + 1]
            assert np.allclose(per[c][0], t[:len(per[c][0])])
            A[i, :len(v)] = v
        M[name] = A
    M["t"] = t
    M["spans"] = {c: per[c][5] for c in clients}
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
    t = (np.arange(K) + 1) * T                       # tick k covers [kT, (k+1)T); ticks_for's t = right edge
    spans = {c: [] for c in cl}
    for ci, on, off, ons in zip(z["alarm_client"], z["alarm_on"], z["alarm_off"], z["alarm_onset"]):
        spans[cl[ci]].append((float(on), float(off), float(ons)))
    floor = fz.FROZEN["OWD"]["floors"]["F1"]
    idx = [cl.index(c) for c in clients]
    F1 = F1[idx]
    bad = bad[idx]
    F2 = F1 - np.concatenate((np.full((len(idx), 2), np.nan), F1[:, :-2]), axis=1)
    Z = np.stack([approx_z(t, F1[i], bad[i], spans[c], T, floor) for i, c in enumerate(clients)])
    return {"t": t, "F1": F1, "F2": F2, "z1": Z, "za": Z, "spans": {c: spans[c] for c in clients}, "z_guessed": True}


# ------------------------------------------------------------------ per event
def kidx(t, x):
    return int(np.clip(np.searchsorted(t, x, "right") - 1, 0, len(t) - 1))


def event_values(M, clients, t0, close):
    """{feature: [C] array} for one event (NaN where not defined) + z1 max / at close / at t0"""
    t = M["t"]
    k0, kc = kidx(t, t0), kidx(t, close)
    w = slice(k0, kc + 1)
    F1, F2, Z = M["F1"], M["F2"], M["z1"]
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            out = {"x1_t0": F1[:, k0], "x1_cl": F1[:, kc], "x1_mx": np.nanmax(F1[:, w], axis=1),
                   "x2_t0": F2[:, k0], "x2_cl": F2[:, kc], "x2_mx": np.nanmax(F2[:, w], axis=1),
                   "z1_mx": np.nanmax(Z[:, w], axis=1), "za_mx": np.nanmax(M["za"][:, w], axis=1),
                   "z1_cl": Z[:, kc], "z1_t0": Z[:, k0]}
    C = len(clients)
    al1, al2, ron, rz = (np.full(C, np.nan) for _ in range(4))
    back = int(round(10.0 / max(1e-3, float(t[1] - t[0]))))
    for i, c in enumerate(clients):
        sp = [s for s in M["spans"][c] if t0 - 1e-6 <= s[2] <= close + 1e-6]
        if sp:
            a, _e, on = sp[0]
            ka = kidx(t, a)
            al1[i], al2[i], ron[i] = F1[i, ka], F2[i, ka], on - t0
        zw = Z[i, w]
        if np.isfinite(zw).any() and np.nanmax(zw) >= 1.0:
            km = k0 + int(np.nanargmax(zw))
            j = km
            while j > max(0, km - back) and Z[i, j - 1] >= 1.0:
                j -= 1
            rz[i] = t[j] - t0
    out.update({"x1_al": al1, "x2_al": al2, "rise_on": ron, "rz": rz})
    return out


def r4(v):
    v = float(v)
    return float(f"{v:.4g}") if math.isfinite(v) else None


def q(v, p):
    v = v[np.isfinite(v)]
    return float(np.percentile(v, p)) if len(v) else None


def _read(item):
    import c7
    import c8
    import cread
    sset, det, run, cache, path = item
    t_start = time.time()
    d = pickle.loads(Path(cache).read_bytes())
    clients, leaves, marks, own, events = d["clients"], d["leaves"], d["marks"], d["own"], d["events"]
    _dur, _r, hops, _G, egress = cread.run_meta(path)
    W, G = c8.windows(path, egress)
    cl = {e["hop"]: frozenset(e["clients"]) for e in egress}
    path_hops = {n: {e["hop"] for e in egress if set(e["clients"]) >= m} for n, m in leaves.items()}
    M = sim_signals(path, clients) if det == "frozen" else emu_signals(path, clients)
    ci = {c: i for i, c in enumerate(clients)}
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    import zlib
    rng = np.random.default_rng(zlib.crc32(run.encode()))
    srcs = {"plan": [(s, e, h) for s, e, h in W]}
    if G:
        srcs["gt1"] = [(s, e, h) for h, eps in G.items() for s, e, *_ in eps]
    aqm = next((a for a in ("fq_codel", "cake", "codel", "pie", "pfifo", "red") if f"-{a}-" in run or run.endswith(f"-{a}")), None)
    if aqm is None:
        import sim_groups as SG
        from runpath import resolve
        try:
            aqm = json.loads(SG.read_text(resolve(path) / "v3-plan.json")).get("aqm")
        except Exception:  # noqa: BLE001
            aqm = "?"
    res = {"set": sset, "group": group_of(sset), "det": det, "run": run, "aqm": aqm, "clients": len(clients),
           "events": len(events), "z_guessed": bool(M.get("z_guessed")), "has_gt1": bool(G),
           "leaf_sizes": {n: len(m) for n, m in leaves.items()}, "leafstat": {}, "auc": {}, "sep": [],
           "zcmp": None, "allev": [], "late": [], "splits": []}
    vals = []
    for i, (t0, close, _k) in enumerate(events):
        V = event_values(M, clients, t0, close)
        vals.append(V)
        ins, outs, na = marks[i]
        cong = {}
        for src, wins in srcs.items():
            hs = sorted({h for s, e, h in wins if s - TOL <= close and t0 <= e + TOL})
            cls = (None if not hs else "one link" if len(hs) == 1 else
                   "nested links" if all(c8.nested(a, b, cl) for j, a in enumerate(hs) for b in hs[j + 1:]) else
                   "different subtrees")
            cl_leaves = sorted(n for n in leaves if path_hops[n] & set(hs) and len(leaves[n]) >= 2)
            cong[src] = (cls, cl_leaves, set(hs))
            if cls is None:
                continue
            # item 2: within-leaf spread, leaf pairs
            idx = {n: np.array([ci[c] for c in sorted(leaves[n])]) for n in cl_leaves}
            for f in FEATS:
                v = V[f]
                st = {}
                for n in cl_leaves:
                    x = v[idx[n]]
                    x = x[np.isfinite(x)]
                    if len(x) >= 2:
                        st[n] = x
                        res["leafstat"].setdefault(f"{src}|{cls}|{f}", []).append(
                            [len(x)] + [r4(v) for v in (np.median(x), np.percentile(x, 10), np.percentile(x, 90),
                                                        np.percentile(x, 25), np.percentile(x, 75))])
                        if len(x) >= 4:   # two random halves of one leaf: the same-leaf reference of item 4
                            p = rng.permutation(x)
                            h1, h2 = p[:len(p) // 2], p[len(p) // 2:]
                            res["sep"].append([src, cls, f, "same leaf (halves)", n, len(x),
                                               abs(float(np.median(h1) - np.median(h2))),
                                               float(np.percentile(h1, 90) - np.percentile(h1, 10)),
                                               float(np.percentile(h2, 90) - np.percentile(h2, 10)),
                                               float(np.percentile(h1, 75) - np.percentile(h1, 25)),
                                               float(np.percentile(h2, 75) - np.percentile(h2, 25))])
                        a = rng.choice(len(x), size=(NS, 2))
                        a = a[a[:, 0] != a[:, 1]]
                        res["auc"].setdefault(f"{src}|{cls}|{f}|0", []).extend(r4(abs(x[p0] - x[p1])) for p0, p1 in a)
                ns = sorted(st)
                lp = [(A, B) for j, A in enumerate(ns) for B in ns[j + 1:]]
                if len(lp) > MAXLP:      # at most MAXLP leaf pairs per event (seeded sample)
                    lp = [lp[j] for j in sorted(rng.choice(len(lp), MAXLP, replace=False))]
                if True:
                    for A, B in lp:
                        xa, xb = st[A], st[B]
                        shared = any(cl[h] >= leaves[A] | leaves[B] for h in cong[src][2])
                        res["sep"].append([src, cls, f, "different leaves" + (" (shared congested link)" if shared else ""), A, B,
                                           abs(float(np.median(xa) - np.median(xb))),
                                           float(np.percentile(xa, 90) - np.percentile(xa, 10)),
                                           float(np.percentile(xb, 90) - np.percentile(xb, 10)),
                                           float(np.percentile(xa, 75) - np.percentile(xa, 25)),
                                           float(np.percentile(xb, 75) - np.percentile(xb, 25))])
                        pa, pb = rng.integers(0, len(xa), NS), rng.integers(0, len(xb), NS)
                        res["auc"].setdefault(f"{src}|{cls}|{f}|{2 if shared else 1}", []).extend(
                            r4(abs(xa[u] - xb[w])) for u, w in zip(pa, pb))
        # item 3 (all events): judged-out clients by truth, z1 max in the window
        cls_p, cl_p, _h = cong["plan"]
        cong_cl = set().union(*[leaves[n] for n in cl_p]) if cl_p else set()
        row = {"ev": i, "cls": cls_p}
        for lab, S in (("member judged out", outs & cong_cl), ("member alarmed", ins & cong_cl),
                       ("calm judged out", outs - cong_cl)):
            z = V["z1_mx"][[ci[c] for c in S]] if S else np.array([])
            za = V["za_mx"][[ci[c] for c in S]] if S else np.array([])
            row[lab] = [len(S), int(np.isfinite(z).sum())] + [int((z >= th).sum()) for th in THR] + \
                       [int((za >= th).sum()) for th in THR] + [int(((z >= th) & (za >= th)).sum()) for th in THR]
        res["allev"].append(row)
    # measured vs guessed z (emulation only): agreement of z1 max >= 1 / 2 / 3 over every client and event
    if not M.get("z_guessed"):
        a = np.concatenate([v["z1_mx"] for v in vals])
        b = np.concatenate([v["za_mx"] for v in vals])
        ok = np.isfinite(a) & np.isfinite(b)
        res["zcmp"] = {"n": int(ok.sum()), "mad": float(np.median(np.abs(a[ok] - b[ok]))) if ok.any() else None,
                       "agree": [float(((a[ok] >= th) == (b[ok] >= th)).mean()) if ok.any() else None for th in THR],
                       "both": [int(((a[ok] >= th) & (b[ok] >= th)).sum()) for th in THR],
                       "meas": [int((a[ok] >= th).sum()) for th in THR], "gues": [int((b[ok] >= th).sum()) for th in THR]}
    # items 3 / 4a: R1 splits (C7 Part 2a)
    r = c7._read(tuple(item), modes=(("R1", "v1"),), with_base=False)
    x = r["readers"]["R1"]
    marked_at = {}
    for i, (ins, _o, _na) in enumerate(marks):
        for c in ins:
            marked_at.setdefault(c, []).append(i)
    seen = set()
    for sp in x["splits"]:
        oi = sp["origin"]
        ins, outs, na = marks[oi]
        t0, close, _k = events[oi]
        V = vals[oi]
        cls_p, cl_p, _h = (None, [], set())
        # plan truth of the origin event
        hs = sorted({h for s, e, h in srcs["plan"] if s - TOL <= close and t0 <= e + TOL})
        cl_p = [n for n in leaves if path_hops[n] & set(hs) and len(leaves[n]) >= 2]
        cong_cl = set().union(*[leaves[n] for n in cl_p]) if cl_p else set()
        calm_out = outs - cong_cl
        zc = V["z1_mx"][[ci[c] for c in calm_out]] if calm_out else np.array([])
        for n in sp["leaf_cut"]:
            gts = [g for g in sp["gt"] if g["leaf"] == n]
            cls = sorted({g["class"] for g in gts})
            o = sorted(leaves[n] & outs)
            zo = V["z1_mx"][[ci[c] for c in o]] if o else np.array([])
            res["splits"].append({"ev": oi, "leaf": n, "size": len(leaves[n]), "kind": sp["kind"], "class": cls,
                                  "outs": len(o), "zo_min": float(np.nanmin(zo)) if len(zo) and np.isfinite(zo).any() else None,
                                  "zo_nan": int((~np.isfinite(zo)).sum()) if len(zo) else 0,
                                  "calm_out": len(calm_out), "calm_raised": [int((zc >= th).sum()) for th in THR]})
            # item 3: mates of 'mates missed' clients, judged out in the event
            for g in gts:
                if not g["class"].startswith("mates missed"):
                    continue
                a_, b_ = sp["sides"][n]
                mates = (set(b_) if g["client"] in a_ else set(a_)) & outs
                for m in sorted(mates):
                    if (oi, m) in seen:
                        continue
                    seen.add((oi, m))
                    nx = [j for j in marked_at.get(m, []) if j > oi]
                    k = ci[m]
                    intime = sorted(leaves[n] & ins)
                    zi = V["z1_mx"][[ci[c] for c in intime]] if intime else np.array([])
                    xi = V["x1_mx"][[ci[c] for c in intime]] if intime else np.array([])
                    oth = [c for c in clients if leaf_of.get(c) != n and c not in ins]
                    oc = [c for c in oth if c in cong_cl]
                    ocalm = [c for c in oth if c not in cong_cl]
                    zoc = V["z1_mx"][[ci[c] for c in oc]] if oc else np.array([])
                    zcm = V["z1_mx"][[ci[c] for c in ocalm]] if ocalm else np.array([])
                    res["late"].append({"ev": oi, "leaf": n, "mate": m, "late_s": (events[nx[0]][0] - close) if nx else None,
                                        "z1": float(V["z1_mx"][k]), "za": float(V["za_mx"][k]), "x1": float(V["x1_mx"][k]),
                                        "z1_cl": float(V["z1_cl"][k]),
                                        "intime_z1_med": q(zi, 50), "intime_x1_med": q(xi, 50), "intime_n": len(intime),
                                        "oth_cong_n": len(oc), "oth_cong_ge": [int((zoc >= th).sum()) for th in THR],
                                        "oth_calm_n": len(ocalm), "oth_calm_ge": [int((zcm >= th).sum()) for th in THR],
                                        "oth_calm_z1_med": q(zcm, 50)})
    sep = {}
    for rr in res["sep"]:
        sep.setdefault("|".join(map(str, rr[:4])), []).append([r4(v) for v in rr[6:]])
    res["sep"] = sep
    res["n_splits"] = len(x["splits"])
    res["wall_s"] = round(time.time() - t_start, 1)
    return res


def read_w(item):
    try:
        return _read(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": item[2], "set": item[0], "error": repr(ex), "tb": traceback.format_exc()[-3000:]}


def test(run):
    """the modified run_cusum gives the unmodified score / G; spans equal; event inside-marks have a span onset"""
    import det_eval as d
    import shadow_v3 as V3
    import shadow_v2_step3 as s3
    from runpath import resolve
    it = next(i for i in items() if i[2] == run)
    rd = resolve(it[4])
    files = tick_files(rd, d.Run(rd).subs)
    V3.setup()
    for s, f in list(files.items())[:4]:
        df = s3.load_flow(f)
        a = s3.run_cusum(df, V3.LABEL, V3.G_REF, False)
        b = runz()(df, V3.LABEL, V3.G_REF, False)
        print(s, "score equal", np.array_equal(a["score"], b["score"]), "G equal", np.array_equal(a["G"], b["G"]))
    dd = pickle.loads(Path(it[3]).read_bytes())
    M = emu_signals(it[4], dd["clients"]) if it[1] == "v3" else sim_signals(it[4], dd["clients"])
    miss = tot = 0
    for (t0, close, _k), (ins, _o, _n) in zip(dd["events"], dd["marks"]):
        for c in ins:
            tot += 1
            miss += not any(t0 - 1e-6 <= sp[2] <= close + 1e-6 for sp in M["spans"][c])
    print("inside marks", tot, "without a span onset in [t0, close]:", miss)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "list":
        its = items()
        (HERE / "items.json").write_text(json.dumps(its, indent=0))
        from collections import Counter
        print(len(its), Counter(group_of(i[0]) for i in its))
    elif a[0] == "test":
        test(a[1])
    elif a[0] == "read":
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
        its = json.loads((HERE / "items.json").read_text())
        if "--only" in a:
            keep = set(a[a.index("--only") + 1].split(","))
            its = [i for i in its if i[2] in keep]
        done = set()
        if ROWS.exists():
            done = {json.loads(x)["run"] for x in ROWS.read_text().splitlines() if x.strip() and '"error"' not in x[:300]}
        its = [i for i in its if i[2] not in done]
        its.sort(key=lambda i: "1000" in i[0] or "B6" in i[0])     # 1000-client runs last
        print(len(its), "runs to read", flush=True)
        with Pool(jobs, maxtasksperchild=4) as p, ROWS.open("a") as fh:
            for k, r in enumerate(p.imap_unordered(read_w, its), 1):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                print(f"  {k}/{len(its)} {r['run']} {r.get('wall_s', '')} {r.get('error', '')[:200]}", flush=True)
