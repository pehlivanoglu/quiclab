#!/usr/bin/env python3
"""Delay matrix + readers on a stage C simulation run (user 2026-11-22, item 1). Vectorised; read-only on the run.

    dm_sim.py run <run dir> [--settings D1,D2,D3] [--limit-s 3600]   -> sim-dm/<run>/rows.jsonl + <run>.md
    dm_sim.py cost <run dir> [--tile N]                              -> per-event cost of the matrix builder

Input (simulation session's format, sim/qdelay-ticks.npz): F1 [C, K] ms (min OWD sample of the ACKs in tick k minus
the running minimum, as the frozen detector), send_k [C, K] (send tick of that sample), alarm episodes
(alarm_client / alarm_on / alarm_off). Queueing delay by SEND tick: Q[c, send_k] = F1 (several samples in one send
tick: the smallest; FLAG). The emulation features (dmatrix.py) used the per-ACK mean by send tick; this one is the
detector's per-tick minimum: a difference in the input, not in the rule.
Events: sim/events-E1-0.5.json(.zst) (frozen event rule). Truth: the plan's leaf egresses (sim_groups.setup).
Rule and settings: dm_eval.py (D1 / D2 / D3; provisional, the user decides the values). Reference = median over the
event's alarming clients; for an alarming client the reference leaves it out when the event has <= 10 alarming
clients, and includes it otherwise (FLAG: the leave-one-out median of a large set differs from the full median by at
most one order statistic; this keeps the builder vectorised).
Readers per setting and on the alarm matrix: NPR-C (default, fixed, provisional), frozen NPR-B (incremental),
frozen NPR-A m0.20 f0.05; 1 h CPU limit per reader and setting. Scores after K = 1, 2, 3, 5, 8, 12, 18 events and
at the last read; first correct leaf (events, seconds from the first event) as nprc_emu.py (c).
"""
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
INC = HERE.parent
sys.path[:0] = [str(HERE), str(INC)]
import npr_b_incr as I  # noqa: E402
import npr_var  # noqa: E402
import step12  # noqa: E402
import nprc  # noqa: E402
import dm_eval as E  # noqa: E402
import sim_groups as SG  # noqa: E402

KS = (1, 2, 3, 5, 8, 12, 18, 50, 100)
SMALL_LOO = 10


def load(rd):
    z = np.load(rd / "sim" / "qdelay-ticks.npz", allow_pickle=False)
    names = [str(x) for x in z["clients"]]
    T = float(z["T"])
    F1, sk = z["F1"], z["send_k"]
    C, K = F1.shape
    Q = np.full((C, K + 64), np.inf, dtype=np.float32)
    ok = ~np.isnan(F1) & (sk >= 0) & (sk < K + 64)
    rows = np.nonzero(ok)[0]
    np.minimum.at(Q, (rows, sk[ok]), F1[ok])
    Q[np.isinf(Q)] = np.nan
    spans = {}
    for c, a, b in zip(z["alarm_client"], z["alarm_on"], z["alarm_off"]):
        spans.setdefault(names[int(c)], []).append((float(a), float(b)))
    return names, T, Q, spans


def gop_of(rd):
    import yaml
    try:
        pubs = yaml.safe_load(SG.read_text(rd / "topology.yaml")).get("publishers", {})
        return float(next(iter(pubs.values())).get("gop_ms", 1000)) / 1000.0
    except Exception:  # noqa: BLE001
        return 1.0


def feats_vec(Qs, R, nb):
    """Qs [C, L] own delay over baseline (first nb ticks) + span; R [L] reference. Returns arrays per client:
    n, slope, carry, rel_res; and scalars z, sd (as dmatrix.feats, vectorised)."""
    Rb, Rs = R[:nb], R[nb:]
    ob, os_ = Qs[:, :nb], Qs[:, nb:]
    M = ~np.isnan(Qs) & ~np.isnan(R)[None, :]
    n = M.sum(1)
    X = np.where(M, R[None, :], 0.0)
    Y = np.where(M, Qs, 0.0)
    sx, sy = X.sum(1), Y.sum(1)
    sxx, sxy = (X * X).sum(1), (X * Y).sum(1)
    with np.errstate(all="ignore"):
        var = sxx - sx * sx / np.maximum(n, 1)
        slope = np.where((n >= 10) & (var > 0), (sxy - sx * sy / np.maximum(n, 1)) / var, np.nan)
    rb = Rb[~np.isnan(Rb)]
    if len(rb) < 5 or np.all(np.isnan(Rs)):
        return n, slope, None, None, np.full(len(n), np.nan), np.full(len(n), np.nan)
    base, sd = float(np.median(rb)), float(np.std(rb))
    rise = float(np.nanmax(Rs) - base)
    z = rise / sd if sd > 0 else (np.inf if rise > 0 else 0.0)
    with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
        __import__("warnings").simplefilter("ignore")
        carry = (np.nanpercentile(os_, 90, axis=1) - np.nanmedian(ob, axis=1)) / rise if rise > 0 else np.full(len(n), np.nan)
        up = (~np.isnan(Rs) & (Rs > base + 3 * sd))[None, :] & ~np.isnan(os_)
        rel = np.where(up.any(1), np.nanmin(np.where(up, os_ - Rs[None, :], np.inf), axis=1) / rise, np.nan) \
            if rise > 0 else np.full(len(n), np.nan)
    return n, slope, z, sd, carry, rel


def build_matrix(names, T, Q, spans, events, clients, gop, settings):
    """{setting: [events with ones / na]} and the time per event spent here."""
    idx = {c: i for i, c in enumerate(names)}
    cl_idx = np.array([idx[c] for c in clients])
    out = {s: [] for s in settings}
    t_ev = []
    gop_ticks = int(round(gop / T))
    for e in events:
        t0 = time.perf_counter()
        t_on, cl = e["t0"], e["close"]
        ones = [c for c in e["ones"] if c in idx]
        open_ends = [b for c in e["ones"] for a, b in spans.get(c, []) if a <= cl <= b]
        ends = {"w": cl, "alarm": min(max(open_ends), t_on + 10.0) if open_ends else cl}
        res = {}
        if ones:
            # only the ticks any setting reads: from the earliest baseline start to the latest span end
            lo_t = max(0, int((t_on - max(E.SETTINGS[s]["lag"] + E.SETTINGS[s]["bg"] for s in settings) * gop) / T))
            hi_t = int(max(ends.values()) / T) + 2
            Qw = Q[:, lo_t:hi_t]
            A = Qw[[idx[c] for c in ones]]
            with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
                __import__("warnings").simplefilter("ignore")
                R_all = np.nanmedian(A, axis=0)
                cnt = np.sum(~np.isnan(A), axis=0)
            R_all[cnt < max(1, math.ceil(len(ones) / 2))] = np.nan
            for s in settings:
                st = E.SETTINGS[s]
                b_end = t_on - st["lag"] * gop
                b0, b1 = max(0, int((b_end - st["bg"] * gop) / T)) - lo_t, max(0, int(b_end / T)) - lo_t
                b0 = max(0, b0)
                s1 = int(ends[st["span"]] / T) + 1 - lo_t
                Qs = Qw[cl_idx, b0:s1]
                n, slope, z, sd, carry, rel = feats_vec(Qs, R_all[b0:s1], b1 - b0)
                metric = carry if st["metric"] == "carry" else slope
                lo, hi = st["lohi"]
                m = np.full(len(clients), -1, int)                       # -1 = NA
                okz = z is not None and z >= st["z"]
                valid = okz & (n >= gop_ticks) & ~np.isnan(metric)
                m[valid & (metric >= hi)] = 1
                m[valid & (metric <= lo)] = 0
                # alarming clients of small events: leave-one-out reference
                if len(ones) <= SMALL_LOO:
                    for j, c in enumerate(clients):
                        if c not in e["ones"]:
                            continue
                        others = [o for o in ones if o != c]
                        if not others:
                            m[j] = 1                                     # only alarming client: keeps x = 1
                            continue
                        B = Qw[[idx[o] for o in others]]
                        with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
                            __import__("warnings").simplefilter("ignore")
                            Rl = np.nanmedian(B, axis=0)
                            cn = np.sum(~np.isnan(B), axis=0)
                        Rl[cn < max(1, math.ceil(len(others) / 2))] = np.nan
                        n1, sl1, z1, _, ca1, _ = feats_vec(Qw[[idx[c]], b0:s1], Rl[b0:s1], b1 - b0)
                        v = (ca1 if st["metric"] == "carry" else sl1)[0]
                        if z1 is None or z1 < st["z"] or n1[0] < gop_ticks or np.isnan(v):
                            m[j] = -1
                        else:
                            m[j] = 1 if v >= hi else (0 if v <= lo else -1)
                res[s] = m
        for s in settings:
            m = res.get(s)
            if m is None:
                out[s].append({**e, "ones": [], "na": {c: "dm-na" for c in clients}})
            else:
                out[s].append({**e, "ones": [c for c, v in zip(clients, m) if v == 1],
                               "na": {c: "dm-na" for c, v in zip(clients, m) if v == -1}})
        t_ev.append(time.perf_counter() - t0)
    return out, t_ev


NAMES = ("NPR-A", "NPR-B", "NPR-C conf", "NPR-C fixed conf", "NPR-C prov", "NPR-C fixed prov")


def first_stim(rd):
    try:
        w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
        return min(x["start"] for x in w)
    except Exception:  # noqa: BLE001
        return None


def readers_on(ev, clients, leaves, limit, t_stim):
    import prov as P
    tn = len({frozenset(v) for v in leaves.values() if len(v) >= 2}) + 1
    names = NAMES
    rc = nprc.Reader(clients)
    rf = nprc.Reader(clients, refresh="fixed")
    rb = I.ReaderBIncr(clients)
    ra = npr_var.make("A-m0.20-f0.05", clients)
    cpu = {n: 0.0 for n in ("C", "F", "B", "A")}
    cpu_ev = {"A": [], "B": []}
    alive = {"C": True, "F": True, "B": True, "A": True}
    lsets = [frozenset(m) for m in leaves.values() if len(m) >= 2]
    first, seen, scores, leaf_first = {}, set(), {}, {}
    last = {}
    for i, e in enumerate(ev, 1):
        col = step12.matrix_col(e, clients)
        seen |= set(e["ones"])
        G = {}
        for key, r_, nm in (("C", rc, None), ("F", rf, None), ("B", rb, None), ("A", ra, None)):
            if not alive[key]:
                continue
            t = time.process_time()
            r_.add(col)
            if key == "C":
                G["NPR-C conf"] = [frozenset(g) for g in r_.read()["groups"][0.05]]
                G["NPR-C prov"] = [frozenset(g) for g in r_.provisional()]
            elif key == "F":
                G["NPR-C fixed conf"] = [frozenset(g) for g in r_.read()["groups"][0.05]]
                G["NPR-C fixed prov"] = [frozenset(g) for g in r_.provisional()]
            else:
                G["NPR-B" if key == "B" else "NPR-A"] = [frozenset(g) for g in r_.read((0.05,))["groups"][0.05]]
            dt = time.process_time() - t
            cpu[key] += dt
            if key in cpu_ev:
                cpu_ev[key].append(round(1000 * dt, 2))
            if cpu[key] > limit:
                alive[key] = False
                last.setdefault("stopped", {})[key] = i
        for nm, g in G.items():
            if nm not in first and any(x in lsets and (frozenset(seen) - x) for x in g):
                first[nm] = (i, e["t0"] - (t_stim if t_stim is not None else ev[0]["t0"]))
            for x in g:                                   # per true leaf: first read that outputs it
                if x in lsets:
                    leaf_first.setdefault(nm, {}).setdefault(sorted(x)[0], i)
        last.update({nm: g for nm, g in G.items()})
        if i in KS or i == len(ev):
            scores[i] = P.score({i: {nm: last[nm] for nm in names if nm in last}}, clients, leaves, tn)[i]
    final = {nm: [sorted(g) for g in last[nm]] for nm in ("NPR-B", "NPR-A") if nm in last}
    return scores, first, cpu, last.get("stopped", {}), leaf_first, cpu_ev, final


def run(rd, settings, limit):
    rd = Path(rd)
    clients, events, leaves = SG.setup(rd)
    names, T, Q, spans = load(rd)
    gop = gop_of(rd)
    t_stim = first_stim(rd)
    od = HERE / "sim-dm" / rd.name
    od.mkdir(parents=True, exist_ok=True)
    t = time.perf_counter()
    mats, t_ev = build_matrix(names, T, Q, spans, events, clients, gop, settings)
    build_s = time.perf_counter() - t
    res = {"run": rd.name, "clients": len(clients), "events": len(events), "leaves": {n: len(v) for n, v in leaves.items()},
           "build_s": build_s, "build_per_event_ms_p50": 1000 * float(np.median(t_ev)),
           "build_per_event_ms_max": 1000 * float(max(t_ev)) if t_ev else None, "settings": {}}
    for s in ("alarm",) + tuple(settings):
        ev = events if s == "alarm" else mats[s]
        sc, first, cpu, stopped, lf, cpu_ev, final = readers_on(ev, clients, leaves, limit, t_stim)
        res["settings"][s] = {"scores": sc, "first": first, "cpu_s": cpu, "stopped_at": stopped,
                              "cpu_ms_per_event": {k: 1000 * v / max(len(ev), 1) for k, v in cpu.items()},
                              "leaf_first": lf, "cpu_ms_events": cpu_ev, "final_groups": final}
        (od / "rows.jsonl").write_text(json.dumps(res) + "\n")
    report(res, od)
    return res


def report(res, od):
    sets = list(res["settings"])
    L = [f"# {res['run']}: readers on the alarm matrix and the delay matrices D1 / D2 / D3 (PROVISIONAL settings; "
         "2026-11-22)\n", __doc__.split("\n\n", 2)[2].strip() + "\n",
         f"Clients {res['clients']}; events {res['events']}; leaves {res['leaves']}.\n",
         f"Delay-matrix builder: {res['build_s']:.1f} s for D1-D3 and all events; per event (all three settings) p50 "
         f"{res['build_per_event_ms_p50']:.1f} ms, max {res['build_per_event_ms_max']:.1f} ms.\n",
         "Cell = pair precision / pair recall / leaf F1 / groups : true nodes. First leaf = first read with an output "
         "group equal to a true leaf while a client outside it has alarmed (event; s from the first stimulus).\n"]
    for nm in NAMES:
        L.append(f"## {nm}\n")
        L.append("| K | " + " | ".join(sets) + " |")
        L.append("|---" * (1 + len(sets)) + "|")
        ks = sorted({int(k) for s_ in sets for k in res["settings"][s_]["scores"]})
        for k in ks:
            cells = []
            for s_ in sets:
                x = res["settings"][s_]["scores"].get(k, res["settings"][s_]["scores"].get(str(k), {})).get(nm)
                cells.append("-" if not x else f"{x['prec'] or 0:.3f} / {x['rec'] or 0:.3f} / {x['lf1']:.3f} / "
                                              f"{x['groups']}:{x['true']}")
            L.append(f"| {k} | " + " | ".join(cells) + " |")
        cells = []
        for s_ in sets:
            f = res["settings"][s_]["first"].get(nm)
            cells.append("none" if not f else f"{f[0]} ev, {f[1]:.0f} s")
        L.append("| first leaf | " + " | ".join(cells) + " |")
        key = {"NPR-A": "A", "NPR-B": "B", "NPR-C conf": "C", "NPR-C prov": "C", "NPR-C fixed conf": "F",
               "NPR-C fixed prov": "F"}[nm]
        L.append("| CPU ms per event | " + " | ".join(
            f"{res['settings'][s_]['cpu_ms_per_event'][key]:.1f}" + (" (1 h limit hit)" if key in res['settings'][s_]['stopped_at'] else "")
            for s_ in sets) + " |")
        L.append("")
    (od / f"{res['run']}.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:12]))


def cost(rd, tile):
    """Builder cost per event with the run's clients replicated `tile` times (Q rows copied; the events' alarming
    sets replicated the same way): a measurement at tile x clients on real series."""
    rd = Path(rd)
    clients, events, leaves = SG.setup(rd)
    names, T, Q, spans = load(rd)
    gop = gop_of(rd)
    if tile > 1:
        names2 = [f"{n}~{k}" for k in range(tile) for n in names]
        Q = np.vstack([Q] * tile)
        spans = {f"{n}~{k}": v for k in range(tile) for n, v in spans.items()}
        clients = [f"{c}~{k}" for k in range(tile) for c in clients]
        events = [{**e, "ones": [f"{c}~{k}" for k in range(tile) for c in e["ones"]],
                   "na": {f"{c}~{k}": v for k in range(tile) for c, v in e["na"].items()}} for e in events]
        names = names2
    _, t_ev = build_matrix(names, T, Q, spans, events[:60], clients, gop, ("D1",))
    print(f"{len(clients)} clients, {len(t_ev)} events, one setting: per event p50 {1000 * np.median(t_ev):.1f} ms, "
          f"p90 {1000 * np.percentile(t_ev, 90):.1f} ms, max {1000 * max(t_ev):.1f} ms")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["run"]:
        st = tuple(a[a.index("--settings") + 1].split(",")) if "--settings" in a else ("D1", "D2", "D3")
        lim = float(a[a.index("--limit-s") + 1]) if "--limit-s" in a else 3600.0
        run(a[1], st, lim)
    elif a[:1] == ["cost"]:
        cost(a[1], int(a[a.index("--tile") + 1]) if "--tile" in a else 1)
    else:
        print(__doc__)
