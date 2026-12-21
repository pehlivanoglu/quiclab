#!/usr/bin/env python3
"""Hard reader (refine.py), voted reader (vote.py) and voted reader with a per-block delay reference, next to
version a and NPR-A / B / C (user 2026-11-22 correction). Read-only on runs; outputs in refine/vote/.

    vote_eval.py emu [--jobs N]          -> refine/vote/emu-rows.jsonl   (77 multi-leaf in-scope emulation runs)
    vote_eval.py sim [--jobs N] [RUN..]  -> refine/vote/sim-rows.jsonl   (stage C runs with qdelay-ticks; resumable)
    vote_eval.py emu-npr / sim-npr [RUN..] -> refine/vote3/{emu,sim}-npr-rows.jsonl: NPR rows only, after the
                                           2026-11-23 fix of gscore.smallest (replace the NPR rows of the main files)
    vote_eval.py check                   -> per-block code with one block == the single-reference marks (test)

Readers x mark versions: hard and voted on a / b / c-D3 / c-D1 / c-D2 (refine.py docstring); voted + per-block
reference on c-D3 / c-D1 / c-D2; NPR-A (A-m0.20-f0.05), NPR-B, NPR-C (conf and provisional) on b / c-D3 / c-D1 /
c-D2 (emulation; re-run here on the same marks as the refinement readers); simulation NPR numbers come from the
existing sim-dm rows (pure delay marks, see vote_report.py).
Levels of the voted readers (user's decision; a range): share apart s in (0.1, 0.2, 0.3, 0.5) x minimum votes m in
(1, 2, 3, 5).
Per-block reference (switch): in each event, every reported group (of the same reader at the same level, before the
event) that has alarming members builds its own reference from them (median, the frozen rule's need-half count); a
member is tested against its own group's reference. Leave-one-out as in the single rule (emulation: always;
simulation: alarming clients when the group has <= 10 alarming). The only alarming member of a group keeps 1 (FLAG,
as the single rule's only-alarming-client case). Clients in a group with no alarming member, and clients not placed,
are tested against the single reference (FLAG).
Scoring: gscore.py (FlowBot precision / recall / F1 in two conventions, strict exact leaves, pair precision / recall
and leaf F1 as side columns; NPR trees: smallest reported group per client). Own events of a leaf: as
refine_eval.py. NPR readers (here also in the simulation, on the same marks) stop at 1 h CPU per reader and marks.
Item 3 (wrong-mark rates by leaf size and event type; expected exact share): err_counts, leaf_seq.
"""
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "refine" / "vote4"
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import refine as RF  # noqa: E402
import refine_eval as RE  # noqa: E402
import vote as V  # noqa: E402

ROOT = HERE.parents[3]
KS = (3, 5, 8, 18, 50, 100)
LEVELS = [(s, m) for s in (0.1, 0.2, 0.3, 0.5) for m in (1, 2, 3, 5)]
VERS = ("a", "b", "c-D3", "c-D1", "c-D2", "c2-D3", "c2-D1", "c2-D2", "c3-D3")   # c3-D3: C5 trial (2026-11-23)
VOTED_VERS = ("a", "b", "c-D3", "c-D1", "c-D2")   # voted reader: emulation comparison only (user 2026-11-23)
PB_VERS = ("c-D3", "c-D1", "c-D2")
NPR_VERS = ("b", "c-D3", "c-D1", "c-D2", "c2-D3")
SIZE_BINS = ((2, 4), (5, 12), (13, 50), (51, 10 ** 6))
c2 = lambda n: n * (n - 1) // 2  # noqa: E731


# ------------------------------------------------------------------------------------------------------- scoring
from gscore import Track, smallest  # noqa: E402


# ------------------------------------------------------------------------------------------------------- streams
def run_readers(clients, n_ev, marks, pb_marks, leaves, own, npr=True, limit=3600.0, only_npr=False, voted=True):
    """marks: ver -> [(ins, out, na)]; pb_marks(ver, i, groups) -> (ins, out, na, raw counts).
    Returns rows (reader, ver, level, result) and the member-0 counts of the per-block runs. NPR readers stop at
    `limit` s of CPU per reader and mark version (the curve up to there is kept)."""
    rows = []
    n_own_seq = []
    acc = defaultdict(int)
    for i in range(n_ev):
        for n in own[i]:
            acc[n] += 1
        n_own_seq.append(dict(acc))
    for ver in (() if only_npr else VERS):
        M = marks[ver]
        tr = Track(clients, leaves, n_ev)
        R = RF.Refine(clients)
        for i in range(n_ev):
            t = time.perf_counter()
            R.add(*M[i])
            dt = time.perf_counter() - t
            tr.update(i, [g for g in R.block.values() if g], set(R.of), n_own_seq[i], dt)
        rows.append({"reader": "hard", "ver": ver, "level": None, **tr.result()})
        if not voted or ver not in VOTED_VERS:
            continue
        Rv = V.Voted(clients)
        trs = {lv: Track(clients, leaves, n_ev) for lv in LEVELS}
        for i in range(n_ev):
            t = time.perf_counter()
            Rv.add(*M[i])
            dt = time.perf_counter() - t
            for lv in LEVELS:
                t = time.perf_counter()
                g, pl = Rv.report(*lv)
                trs[lv].update(i, g, pl, n_own_seq[i], dt + time.perf_counter() - t)
        for lv in LEVELS:
            rows.append({"reader": "voted", "ver": ver, "level": lv, **trs[lv].result()})
    m0 = {}
    if pb_marks is not None and not only_npr:
        for ver in PB_VERS:
            for lv in LEVELS:
                Rv = V.Voted(clients)
                tr = Track(clients, leaves, n_ev)
                cnt = defaultdict(lambda: [0] * 6)
                tm = []
                for i in range(n_ev):
                    g, _ = Rv.report(*lv)
                    t = time.perf_counter()
                    ins, out, na, raw = pb_marks(ver, i, g)
                    tm.append(time.perf_counter() - t)
                    for k, v in raw.items():
                        cnt[k] = [a + b for a, b in zip(cnt[k], v)]
                    t = time.perf_counter()
                    Rv.add(ins, out, na)
                    g, pl = Rv.report(*lv)
                    tr.update(i, g, pl, n_own_seq[i], time.perf_counter() - t)
                res = tr.result()
                res["mark_ms_p50"] = 1000 * float(np.median(tm))
                rows.append({"reader": "voted-pb", "ver": ver, "level": lv, **res})
                m0[f"{ver}|{lv[0]}|{lv[1]}"] = dict(cnt)
    if npr:
        import npr_b_incr as I
        import npr_var
        import nprc
        idx = {c: k for k, c in enumerate(clients)}
        for ver in NPR_VERS:
            M = marks[ver]
            rd = {"NPR-A": npr_var.make("A-m0.20-f0.05", clients), "NPR-B": I.ReaderBIncr(clients),
                  "NPR-C": nprc.Reader(clients)}
            outs = {"NPR-A": ("NPR-A",), "NPR-B": ("NPR-B",), "NPR-C": ("NPR-C conf", "NPR-C prov")}
            trs = {k: Track(clients, leaves, n_ev) for v in outs.values() for k in v}
            cpu = {nm: 0.0 for nm in rd}
            stop = {}
            last = {}
            for i in range(n_ev):
                ins, out, na = M[i]
                col = np.zeros(len(clients))
                col[[idx[c] for c in ins]] = 1.0
                col[[idx[c] for c in na]] = np.nan
                for nm, r_ in rd.items():
                    if nm in stop:
                        continue
                    t = time.process_time()
                    r_.add(col)
                    if nm == "NPR-C":
                        o = {"NPR-C conf": r_.read()["groups"][0.05], "NPR-C prov": r_.provisional()}
                    else:
                        o = {nm: r_.read((0.05,))["groups"][0.05]}
                    dt = time.process_time() - t
                    cpu[nm] += dt
                    for k, G in o.items():
                        g, pl = smallest([frozenset(x) for x in G])
                        last[k] = (g, pl)
                        trs[k].update(i, g, pl, n_own_seq[i], dt)
                    if cpu[nm] > limit and i < n_ev - 1:
                        stop[nm] = i + 1
                        for k in outs[nm]:
                            trs[k].update(i, *last[k], n_own_seq[i], 0.0, force=True)
            for nm, ks in outs.items():
                for k in ks:
                    rows.append({"reader": k, "ver": ver, "level": None, **trs[k].result(stop.get(nm))})
    return rows, m0


def err_counts(clients, marks, members, typ, leaves):
    """Item 3: per mark version, event type and true leaf size bin: [member 0, member NA, member 1, other 1,
    other NA, other 0] (member = client in the event's hot truth sets)."""
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    out = {}
    for ver in [v for v in ("b", "c-D3", "c-D1", "c-D2", "c2-D3", "c2-D1", "c2-D2", "c3-D3", "c3-D1", "c3-D2") if v in marks]:
        d = defaultdict(lambda: [0] * 6)
        for i, (ins, outs, na) in enumerate(marks[ver]):
            mem, t = members(i), typ(i)
            for c in clients:
                n = leaf_of.get(c)
                sz = len(leaves[n]) if n else 1
                b = next(lab for lo, hi, lab in ERR_BINS if lo <= sz <= hi)
                k = (0 if c in outs else 1 if c in na else 2) if c in mem else (3 if c in ins else 4 if c in na else 5)
                d[f"{t}|{b}"][k] += 1
        out[ver] = dict(d)
    return out


def leaf_seq(n_ev, leaves, members, own):
    """Per true leaf, for k = 1..10 own events: (member events, other events) seen up to its k-th own event (for the
    expected-exact model of item 3). Own = the leaf is congested itself; member events include upper-node events."""
    out = {}
    for n, m in leaves.items():
        if len(m) < 2:
            continue
        mv = ot = k = 0
        rec = {}
        one = next(iter(m))
        for i in range(n_ev):
            mem = members(i)
            if one in mem:
                mv += 1
                if n in own[i]:
                    k += 1
                    if k <= 10:
                        rec[k] = (mv, ot)
            else:
                ot += 1
        out[n] = rec
    return out


def run_meta(n_ev, leaves, members):
    """Split keys (user 2026-11-23): number of true leaves; share of events with several leaves hot (>= 2 leaves
    whose members are all in the event's hot truth sets, own or through an upper node)."""
    sev = 0
    for i in range(n_ev):
        mem = members(i)
        sev += sum(1 for m in leaves.values() if m and m <= mem) >= 2
    return {"n_leaves": len(leaves), "several_share": sev / n_ev if n_ev else 0.0}


ERR_BINS = ((1, 1, "1"), (2, 4, "2-4"), (5, 12, "5-12"), (13, 40, "13-40"), (41, 100, "41-100"), (101, 10 ** 9, ">100"))


# ------------------------------------------------------------------------------------------------------- delay rule
def ev_type(hot_names, leaves):
    hs = set(hot_names)
    if not hs:
        return "none"
    if any(h not in leaves for h in hs):
        return "upper node hot"
    return "one leaf hot" if len(hs) == 1 else "several leaves hot"


def tally(raw_m, clients, members, typ, cnt):
    """raw_m: client -> 1 / 0 / None (delay rule); cnt[type] = [mem0, mem1, memNA, calm1, calm0, calmNA]."""
    v = cnt.setdefault(typ, [0] * 6)
    for c in clients:
        m = raw_m.get(c)
        k = (0 if m == 0 else 1 if m == 1 else 2) if c in members else (3 if m == 1 else 4 if m == 0 else 5)
        v[k] += 1


def sim_ctx(rd):
    import dm_sim as DS
    names, T, Q, spans = DS.load(rd)
    return {"names": names, "T": T, "Q": Q, "spans": spans, "idx": {c: i for i, c in enumerate(names)},
            "gop": DS.gop_of(rd)}, (names, T, Q, spans)


def sim_raw(ctx, e, clients, st_name, groups):
    """Delay marks (client -> 1 / 0 / None) of one event; groups None = single reference."""
    import dm_eval as E
    import dm_sim as DS
    st = E.SETTINGS[st_name]
    idx, Q, T, gop, spans = ctx["idx"], ctx["Q"], ctx["T"], ctx["gop"], ctx["spans"]
    gop_ticks = int(round(gop / T))
    t_on, cl = e["t0"], e["close"]
    ones = [c for c in e["ones"] if c in idx]
    if not ones:
        return {}
    open_ends = [b for c in e["ones"] for a, b in spans.get(c, []) if a <= cl <= b]
    ends = {"w": cl, "alarm": min(max(open_ends), t_on + 10.0) if open_ends else cl}
    lo_t = max(0, int((t_on - (st["lag"] + st["bg"]) * gop) / T))
    hi_t = int(max(ends.values()) / T) + 2
    Qw = Q[:, lo_t:hi_t]
    b_end = t_on - st["lag"] * gop
    b0 = max(0, max(0, int((b_end - st["bg"] * gop) / T)) - lo_t)
    b1 = max(0, int(b_end / T)) - lo_t
    s1 = int(ends[st["span"]] / T) + 1 - lo_t
    lo, hi = st["lohi"]

    def ref(rs):
        A = Qw[[idx[o] for o in rs]]
        with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
            __import__("warnings").simplefilter("ignore")
            R = np.nanmedian(A, axis=0)
            cn = np.sum(~np.isnan(A), axis=0)
        R[cn < max(1, math.ceil(len(rs) / 2))] = np.nan
        return R

    def test(cs, R):
        n, slope, z, sd, carry, rel = DS.feats_vec(Qw[[idx[c] for c in cs], b0:s1], R[b0:s1], b1 - b0)
        metric = carry if st["metric"] == "carry" else slope
        okz = z is not None and z >= st["z"]
        out = {}
        for k, c in enumerate(cs):
            v = metric[k]
            out[c] = (1 if v >= hi else 0 if v <= lo else None) if okz and n[k] >= gop_ticks and not np.isnan(v) else None
        return out

    def marks(cs, rs):
        cs = [c for c in cs if c in idx]
        if not cs:
            return {}
        out = test(cs, ref(rs))
        if len(rs) <= DS.SMALL_LOO:
            for c in cs:
                if c in rs:
                    others = [o for o in rs if o != c]
                    out[c] = 1 if not others else test([c], ref(others))[c]
        return out
    m = marks(clients, ones)
    if groups:
        so = set(ones)
        for g in groups:
            og = [c for c in g if c in so]
            if og and len(og) < len(ones):
                m.update(marks(sorted(g), og))
    return m


def combine(clients, raw, ones, na_alarm):
    """c version: delay 0 -> outside, 1 -> inside, no delay mark -> inside if alarmed, else NA."""
    ins, out, na = set(), set(), set()
    for c in clients:
        m = raw.get(c)
        if m == 0:
            out.add(c)
        elif m == 1 or c in ones:
            ins.add(c)
        else:
            na.add(c)
    return ins, out, na


# ------------------------------------------------------------------------------------------------------- simulation
def sim_part(rd, only_npr=False):
    rd = Path(rd)
    t_start = time.time()
    ctx, load = sim_ctx(rd)
    clients, events, leaves, hot, own, marks = RE.sim_inputs(rd, load)
    cs = set(clients)
    single = {}

    def members(i):
        return set(cs) if "up" in hot[i] else set().union(*[leaves[h] for h in own[i]]) if own[i] else set()

    def pb(ver, i, groups):
        st = ver.split("-")[1]
        e = events[i]
        raw = sim_raw(ctx, e, clients, st, [g for g in groups if len(g) >= 2])
        ins, out, na = combine(clients, raw, set(e["ones"]) & cs, None)
        cnt = {}
        tally(raw, clients, members(i), ev_type(hot[i] & ({"up"} | set(leaves)), leaves), cnt)
        return ins, out, na, cnt
    if only_npr:
        rows, _ = run_readers(clients, len(events), marks, None, leaves, own, npr=True, only_npr=True)
        return {"run": rd.name, "rows": rows, "wall_s": time.time() - t_start}
    # single-reference member-0 counts (same code, one block)
    for st in ("D3", "D1", "D2"):
        cnt = {}
        for i, e in enumerate(events):
            raw = sim_raw(ctx, e, clients, st, None)
            tally(raw, clients, members(i), ev_type(hot[i] & ({"up"} | set(leaves)), leaves), cnt)
        single[st] = cnt
    typ = lambda i: ev_type(hot[i] & ({"up"} | set(leaves)), leaves)  # noqa: E731
    err = err_counts(clients, marks, members, typ, leaves)
    seq = leaf_seq(len(events), leaves, members, own)
    rows, m0 = run_readers(clients, len(events), marks, None, leaves, own, npr=False, voted=False)
    # user 2026-11-23 item 5: per event, share of clients whose alarm is already on at t0; NA share under c2 / c3
    spans = load[3]
    es = {"on_t0": [], "na_c2": [], "na_c3": []}
    for i, e in enumerate(events):
        es["on_t0"].append(sum(1 for c in clients if any(a <= e["t0"] <= b for a, b in spans.get(c, []))) / len(clients))
        es["na_c2"].append(len(marks["c2-D3"][i][2]) / len(clients))
        es["na_c3"].append(len(marks["c3-D3"][i][2]) / len(clients))
    return {"run": rd.name, "clients": len(clients), "events": len(events), "leaves": {n: len(m) for n, m in leaves.items()},
            "own": [sorted(x) for x in own], "rows": rows, "m0_pb": m0, "m0_single": single, "err": err,
            "leaf_seq": seq, **run_meta(len(events), leaves, members), "event_stats": es, "wall_s": time.time() - t_start}


# ------------------------------------------------------------------------------------------------------- emulation
def emu_ctx(r, sbline):
    import dmatrix  # noqa: F401  (sets the scripts path, as for the delay-matrix builder)
    import det_eval as d
    import f1input
    import shadow_v2_step1 as s1
    import yaml
    from runpath import run_dir
    rd = run_dir(r["campaign"], r["run"])
    run = d.Run(rd)
    ev = r["cands"]["E1-0.5"]
    nt = int(math.ceil((max(e["close"] for e in ev) + 12) / 0.033)) + 10
    ticks = {}
    for c in r["clients"]:
        q = f1input.send_indexed(run, c, nt, s1.tick_s(run))
        if q is not None:
            ticks[c] = q
    sb = json.loads(sbline) if sbline else {"flows": {}}
    spans = {}
    for c in r["clients"]:
        sp = sb["flows"].get(c, {}).get("spans", [])
        spans[c] = json.loads(sp) if isinstance(sp, str) else sp
    try:
        pubs = yaml.safe_load((rd / "topology.yaml").read_text()).get("publishers", {})
        gop = float(next(iter(pubs.values())).get("gop_ms", 1000)) / 1000.0
    except Exception:  # noqa: BLE001
        gop = 1.0
    return {"ticks": ticks, "spans": spans, "gop": gop}


def emu_raw(ctx, e, clients, st_name, groups):
    """Delay marks as dmatrix.run_one + dm_eval.mark (leave-one-out reference), per block when groups given."""
    import dm_eval as E
    import dmatrix as DM
    st = E.SETTINGS[st_name]
    ticks, spans, gop = ctx["ticks"], ctx["spans"], ctx["gop"]
    TICK = DM.TICK
    t0, cl = e["t0"], e["close"]
    ones = [c for c in e["ones"] if c in ticks]
    open_ends = [b for c in e["ones"] for a, b in spans.get(c, []) if a <= cl <= b]
    ends = {"w": cl, "2s": t0 + 2.0, "alarm": min(max(open_ends), t0 + 10.0) if open_ends else cl}
    b_end = t0 - st["lag"] * gop
    b_sl = slice(max(0, int((b_end - st["bg"] * gop) / TICK)), max(0, int(b_end / TICK)))
    s_sl = slice(int(b_end / TICK), int(ends[st["span"]] / TICK) + 1)
    key = f"{st['span']}|{st['bg']}|{st['lag']:g}"
    gof = {}
    for k, g in enumerate(groups or []):
        for c in g:
            gof[c] = k
    gm = defaultdict(list)
    for c in ones:
        if c in gof:
            gm[gof[c]].append(c)
    out = {}
    for c in clients:
        if c not in ticks:
            continue
        x = 1 if c in e["ones"] else (None if c in e["na"] else 0)
        others = [o for o in ones if o != c]
        if groups and c in gof and gm.get(gof[c]):
            og = [o for o in gm[gof[c]] if o != c]
            if og:
                others = og
            elif c in ones:
                out[c] = 1                          # only alarming member of its group keeps 1 (FLAG)
                continue
        fc = {"x": x}
        if others:
            Mo = np.vstack([ticks[o] for o in others])
            need = max(1, math.ceil(len(others) / 2))
            with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
                __import__("warnings").simplefilter("ignore")
                R = np.nanmedian(Mo, axis=0)
            R[np.sum(~np.isnan(Mo), axis=0) < need] = np.nan
            fc[key] = DM.feats(ticks[c], R, b_sl, s_sl)
        out[c] = E.mark(fc, st)
    return out


def emu_part(args):
    line, jline, sbline = args[:3]
    only_npr = len(args) > 3 and args[3]
    r = json.loads(line)
    j = json.loads(jline) if jline else None
    t_start = time.time()
    clients = list(r["clients"])
    tr = r["truth"]
    leaves = {n: set(v["members"]) for n, v in tr.items() if v["level"] == "leaf"}
    ev = r["cands"]["E1-0.5"]
    own = [{h for h in e.get("hot", []) if h in leaves} for e in ev]
    marks = {v: RE.emu_marks(r, j, v) for v in VERS}
    if only_npr:
        rows, _ = run_readers(clients, len(ev), marks, None, leaves, own, npr=True, only_npr=True)
        return {"run": r["run"], "rows": rows, "wall_s": time.time() - t_start}
    ctx = emu_ctx(r, sbline)

    def members(i):
        s = set()
        for h in ev[i].get("hot", []):
            if h in tr:
                s |= set(tr[h]["members"])
        return s & set(clients)

    def typ(i):
        return ev_type([h for h in ev[i].get("hot", []) if h in tr], leaves)

    def pb(ver, i, groups):
        e = ev[i]
        raw = emu_raw(ctx, e, clients, ver.split("-")[1], [g for g in groups if len(g) >= 2])
        ins, out, na = combine(clients, raw, set(e["ones"]), None)
        cnt = {}
        tally(raw, clients, members(i), typ(i), cnt)
        return ins, out, na, cnt
    single = {}
    for st in ("D3", "D1", "D2"):
        cnt = {}
        for i, e in enumerate(ev):
            tally(emu_raw(ctx, e, clients, st, None), clients, members(i), typ(i), cnt)
        single[st] = cnt
    err = err_counts(clients, marks, members, typ, leaves)
    seq = leaf_seq(len(ev), leaves, members, own)
    rows, m0 = run_readers(clients, len(ev), marks, pb, leaves, own, npr=True)
    return {"run": r["run"], "aqm": r.get("aqm"), "clients": len(clients), "events": len(ev),
            "leaves": {n: len(m) for n, m in leaves.items()}, "own": [sorted(x) for x in own], "rows": rows,
            "m0_pb": m0, "m0_single": single, "err": err, "leaf_seq": seq, **run_meta(len(ev), leaves, members),
            "wall_s": time.time() - t_start}


def sb_lines(names):
    out = {}
    with (ROOT / "reports" / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl").open() as fh:
        for x in fh:
            n = x[9:x.find('"', 9)]
            if n in names:
                out[n] = x
    return out


def emu(jobs, only_npr=False):
    import nprc_emu as NE
    F = {json.loads(x)["run"]: x for x in (HERE / "dm-feat3.jsonl").read_text().splitlines() if x.strip()}
    lines = NE.in_scope_multi()
    names = {json.loads(x)["run"] for x in lines}
    sb = sb_lines(names)
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / ("emu-npr-rows.jsonl" if only_npr else "emu-rows.jsonl")
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    todo = [(x, F.get(json.loads(x)["run"]), sb.get(json.loads(x)["run"]), only_npr) for x in lines
            if json.loads(x)["run"] not in done]
    with Pool(jobs) as p, f.open("a") as fh:
        for res in p.imap_unordered(emu_part, todo):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
            print("done", res["run"], f"{res['wall_s']:.0f} s", flush=True)


def sim_npr_part(rd):
    return sim_part(rd, only_npr=True)


def sim(jobs, only, only_npr=False):
    runs = sorted(str(p.parent.parent) for p in (ROOT / "simulation" / "runs").rglob("qdelay-ticks.npz"))
    if only:
        runs = [r for r in runs if Path(r).name in only]
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / ("sim-npr-rows.jsonl" if only_npr else "sim-rows.jsonl")
    done = {json.loads(x)["run"] for x in f.read_text().splitlines() if x.strip()} if f.exists() else set()
    todo = [r for r in runs if Path(r).name not in done]
    with Pool(jobs) as p, f.open("a") as fh:
        for res in p.imap_unordered(sim_npr_part if only_npr else sim_part, todo):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
            print("done", res["run"], f"{res['wall_s']:.0f} s", flush=True)


def check():
    """Per-block code with one block (= all clients) and with groups=None must equal the single-reference marks."""
    import dm_eval as E
    import nprc_emu as NE
    rd = ROOT / "simulation" / "runs" / "stageC-quic" / "quic-C1" / "sim-C-C1-uneven-n100-pfifo-r1"
    ctx, load = sim_ctx(rd)
    clients, events, leaves, hot, own, marks = RE.sim_inputs(rd, load)
    bad = 0
    for i, e in enumerate(events):
        a = sim_raw(ctx, e, clients, "D3", None)
        b = sim_raw(ctx, e, clients, "D3", [set(clients)])
        ins, out, na = combine(clients, a, set(e["ones"]), None)
        bad += (ins, out, na) != tuple(marks["c-D3"][i]) or a != b
    print("sim D3: events differing", bad, "of", len(events))
    F = {json.loads(x)["run"]: x for x in (HERE / "dm-feat3.jsonl").read_text().splitlines() if x.strip()}
    line = NE.in_scope_multi()[0]
    r = json.loads(line)
    sb = sb_lines({r["run"]})
    ctx = emu_ctx(r, sb.get(r["run"]))
    j = json.loads(F[r["run"]])
    M = RE.emu_marks(r, j, "c-D3")
    bad = 0
    for i, e in enumerate(r["cands"]["E1-0.5"]):
        a = emu_raw(ctx, e, list(r["clients"]), "D3", None)
        b = emu_raw(ctx, e, list(r["clients"]), "D3", [set(r["clients"])])
        ins, out, na = combine(list(r["clients"]), a, set(e["ones"]), None)
        bad += (ins, out, na) != tuple(M[i]) or a != b
    print("emu", r["run"], "D3: events differing", bad, "of", len(r["cands"]["E1-0.5"]))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2
    if a[0] == "emu":
        emu(jobs)
    elif a[0] == "emu-npr":
        emu(jobs, only_npr=True)
    elif a[0] == "sim":
        sim(jobs, [x for x in a[1:] if x.startswith("sim-")])
    elif a[0] == "sim-npr":
        sim(jobs, [x for x in a[1:] if x.startswith("sim-")], only_npr=True)
    elif a[0] == "check":
        check()
