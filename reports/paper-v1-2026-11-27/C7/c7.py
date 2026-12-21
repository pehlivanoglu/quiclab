#!/usr/bin/env python3
"""C7 (user note 2026-11-27): fragmentation columns, split causes, merge-after-every-event repair layer, tolerant upper
groups. Re-reading of existing event lists only; nothing new is run, run folders are read only.

    c7.py read [--jobs N] [--only run,run]   -> C7/rows.jsonl
    c7.py report                             -> ../C7-merge-fragmentation.md, C7/*.csv

Event lists (as C-grouping-v3.md): emulation (dev 77, held-out 107, K6 E2 / E3) built with detector v3
(C/build-rows.jsonl); simulation (100 / 300 / 1000 clients) built with the FROZEN detector (refine/corr, B6).
Readers R1 (v1), R2 (v1 + alone counter), R3 (v1s) from C/readers.py, tolerance 0.05, level 95 %.
Baselines (RFC 8382 SBD, dcSBD, DCW): B2 window labels, B2 reading rule (latest ended window at the event close,
clients sharing a label with >= 2 clients form a group), read at the SAME (v3) event closes as the readers.

Merge layer (Part 3; reporting only, the reader's partition is never changed): after every closed event, on the
reader's blocks after that event:
  - a block is marked in the event when most of its judged members are marked (k > n - k, n = judged members);
  - c[A] = A's marked events (cumulative along its lineage: a piece starts with its parent's count);
  - pair (A, B): nAB = events in which both were marked; base = the count at which their counting starts;
      variant (a): counting starts when A and B were split from each other: siblings start nAB = 0, base = parent count;
      variant (b): the pieces inherit the parent's history: siblings start nAB = parent count, base = 0;
      both variants: a piece inherits its parent's pairs with every other block unchanged;
  - share A->B = nAB / (c[A] - base); L(A->B) = one-sided 95 % Clopper-Pearson lower bound = beta.ppf(0.05, nAB, nA - nAB + 1);
  - symmetric score: 'min' = min(L(A->B), L(B->A)) (proposal); alternative 'jac' = the bound of nAB / (nA + nB - nAB);
  - merged groups at level x = connected components of the graph 'score >= x' over the current blocks (FLAG: components,
    i.e. chaining allowed); levels 0.5 / 0.7 / 0.8 / 0.9.
The merge layer compares groups (blocks) only, never two clients.
"""
from __future__ import annotations

import json
import pickle
import sys
import time
from collections import defaultdict
from functools import lru_cache
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
CDIR = HERE.parent / "C"
NPRC = REP / "npr-2026-11-17" / "incr" / "nprc"
B2D = REP / "paper-v1-2026-11-26" / "B2"
sys.path[:0] = [str(CDIR), str(NPRC), str(REP.parent / "scripts"), str(REP), str(B2D)]
import readers as RD  # noqa: E402

OUT = HERE / "rows.jsonl"
TOL, LV = 0.05, 0.95
LEVELS = (0.5, 0.7, 0.8, 0.9)
SYMS = ("min", "jac")
VARS = ("a", "b")
MERGE_READERS = ("R1", "R2")
MODES = (("R1", "v1"), ("R2", "r2"), ("R3", "v1s"))
LATE_S = (1.0, 2.0, 5.0)
EVSNAP = (1, 2, 3, 5, 10, 20, 50, 100, 200, 400, 800)
METHODS = (("rmcat_sbd", "RFC 8382 SBD"), ("dc_sbd", "dcSBD"), ("dcw", "DCW"))


@lru_cache(maxsize=None)
def LB(j, m):
    from scipy.stats import beta
    return float(beta.ppf(0.05, j, m - j + 1)) if j > 0 and m >= j else 0.0


def items():
    import cread
    # emulation: detector v3 only; simulation: every detector (frozen and v3, labelled per row)
    return [i for i in cread.items() if i[0].startswith("simulation") or i[1] == "v3"]


# ---------------------------------------------------------------- common measures
def frag_cols(groups, placed, clients, leaves):
    """Part 1 columns at one moment. groups: reported client sets (any size); a found group has >= 2 clients."""
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    big = [g for g in groups if len(g) >= 2]
    gid = {c: k for k, g in enumerate(big) for c in g}
    tl = {n: m for n, m in leaves.items() if len(m) >= 2}
    exact = sum(1 for n, m in tl.items() if any(g == m for g in big))
    split = sum(1 for n, m in tl.items() if len({gid[c] for c in m if c in gid}) >= 2)
    mixed = sum(1 for g in big if len({leaf_of.get(c, ("_", c)) for c in g}) >= 2)
    outside = sum(1 for c in clients if c not in gid)
    return {"leaves": len(tl), "leaves_all": len(leaves), "groups": len(big), "exact": exact, "split": split,
            "mixed": mixed, "outside": outside, "clients": len(clients),
            "outside_unplaced": sum(1 for c in clients if c not in placed)}


def per_leaf_units(R, leaves):
    """found units per true leaf: distinct blocks (any size) holding its placed members + one per member not placed."""
    out = {}
    for n, m in leaves.items():
        if len(m) < 2:
            continue
        bs = {R.of[c] for c in m if c in R.of}
        out[n] = len(bs) + sum(1 for c in m if c not in R.of)
    return out


# ---------------------------------------------------------------- merge layer
class Merge:
    def __init__(self, R, var):
        self.var = var
        self.c = {b: 0 for b in R.block}
        self.adj = {b: {} for b in R.block}
        self.nz = set()
        self.seen_children = set()
        self.max_pairs = 0

    def sync(self, R):
        for b, xs in list(R.children.items()):
            if b in self.seen_children:
                continue
            self.seen_children.add(b)
            cp = self.c.pop(b, 0)
            old = self.adj.pop(b, {})
            for x in xs:
                self.c[x] = cp
                self.adj.setdefault(x, {})
            for X, rec in old.items():
                self.adj[X].pop(b, None)
                k = (min(b, X), max(b, X))
                self.nz.discard(k)
                for x in xs:
                    r2 = list(rec)
                    self.adj[x][X] = self.adj[X][x] = r2
                    if r2[0] > 0:
                        self.nz.add((min(x, X), max(x, X)))
            for i, x in enumerate(xs):
                for y in xs[i + 1:]:
                    rec = [0, cp] if self.var == "a" else [cp, 0]
                    self.adj[x][y] = self.adj[y][x] = rec
                    if rec[0] > 0:
                        self.nz.add((min(x, y), max(x, y)))

    def update(self, R, inside, outside):
        self.sync(R)
        live = [b for b, g in R.block.items() if g]
        marked = []
        for b in live:
            g = R.block[b]
            k = len(g & inside)
            n = k + len(g & outside)
            if n and k > n - k:
                marked.append(b)
        for b in marked:
            self.c[b] += 1
        for i, x in enumerate(marked):
            for y in marked[i + 1:]:
                rec = self.adj[x][y]
                rec[0] += 1
                self.nz.add((min(x, y), max(x, y)))
        npairs = sum(len(v) for v in self.adj.values()) // 2
        self.max_pairs = max(self.max_pairs, npairs)
        return marked

    def scores(self, R):
        """(x, y) -> {'min': s, 'jac': s, 'nAB', 'nA', 'nB'} for live pairs with nAB > 0."""
        out = {}
        for x, y in self.nz:
            if not R.block.get(x) or not R.block.get(y):
                continue
            nab, base = self.adj[x][y]
            na, nb = self.c[x] - base, self.c[y] - base
            out[(x, y)] = (min(LB(nab, na), LB(nab, nb)), LB(nab, na + nb - nab), nab, na, nb)
        return out


def components(live, edges):
    par = {b: b for b in live}

    def f(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for x, y in edges:
        a, b = f(x), f(y)
        if a != b:
            par[a] = b
    comp = defaultdict(list)
    for b in live:
        comp[f(b)].append(b)
    return list(comp.values())


# ---------------------------------------------------------------- cut sides (Part 2)
def cut_sides(R, idx):
    """(kind, side A = clients cut out / marked side, side B = the other side) of cutlog entry idx."""
    ev, kind, cs, n, k, info = R.cutlog[idx]
    if kind == "hard":
        return kind, set(cs), set(info["o"])
    if kind == "alone":
        return kind, set(cs), set(getattr(R, "restlog", {}).get(idx, ()))
    return kind, set(cs), set(info["rest"])


def _read(item, mask=None, modes=MODES, with_base=True, readers=None, mconf=None, rem=False, rem_merge=False):
    """mask (C8 diagnosis): per event True = the event feeds the merge counters and the upper-group covering;
    the reader's splitting always sees every event.
    C9: readers = [(name, factory(clients, events) -> reader)] instead of modes; mconf = {reader name: [(var, score,
    level)]} merge settings (default: every var / score / level for R1, R2); rem = also score each reader with the
    never-marked remainder blocks reported as outside ('rem_out'); rem_merge = C10 / grouping v2: merged groups none of
    whose clients was marked so far are reported as outside (not grouped) in every merge setting."""
    from gscore import Track
    import cread
    sset, det, run, cache, path = item
    d = pickle.loads(Path(cache).read_bytes())
    clients, leaves, marks, own, events = d["clients"], d["leaves"], d["marks"], d["own"], d["events"]
    dur, rates, hops, G, egress = cread.run_meta(path) if path else (None, {}, {}, {}, [])
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    seq, acc = [], {}
    for i in range(len(marks)):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    marked_at = defaultdict(list)       # client -> event indices where marked (for 'late')
    for i, (ins, _o, _na) in enumerate(marks):
        for c in ins:
            marked_at[c].append(i)
    ever_in = set(marked_at)
    res = {"set": sset, "detector": det, "run": run, "clients": len(clients), "events": len(events),
           "duration_s": dur, "leaves": {n: len(m) for n, m in leaves.items()}, "has_gt1": bool(G),
           "egress": egress, "leaf_members": {n: sorted(m) for n, m in leaves.items()}, "readers": {}, "merge": {}}

    def hop_q(hs, t0, close):
        return any(s - 0.5 <= close and t0 <= en + 0.5 for h in hs for s, en in G.get(h, []))

    if readers is None:
        readers = [(n, (lambda cl, ev, m=m: RD.Reader(cl, TOL, TOL, LV, mode=m))) for n, m in modes]
    if mconf is None:
        mconf = {n: [(v, s, x) for v in VARS for s in SYMS for x in LEVELS] for n in MERGE_READERS}
    for name, make in readers:
        R = make(clients, events)
        tr = Track(clients, leaves, len(events))
        conf = list(mconf.get(name, ()))
        ML = {v: Merge(R, v) for v in dict.fromkeys(k[0] for k in conf)}
        TM = {k: Track(clients, leaves, len(events)) for k in conf}
        trem = Track(clients, leaves, len(events)) if rem else None
        marked_sofar, rem_final, rdt = set(), None, 0.0
        mstat = {k: {"wrong_events": 0, "wrong_scen": defaultdict(int), "repair": [], "correct_back": [],
                     "final": None, "ms": [], "wrong_end": 0, "merges_end": 0, "chain_end": 0, "evsnap": {},
                    "placed_end": None} for k in TM}
        open_rep = {k: [] for k in TM}     # [split id, ev idx, S1, S2]
        open_cor = {k: [] for k in TM}     # [split id, ev idx, A, B, events merged]
        splits, ncut = [], 0
        units = defaultdict(list)          # leaf -> [(own k, units, event idx)]
        evsnap = {}
        tol_cov = []                       # Part 4 (i): per event, the tolerant candidate (block ids)
        last_own = {}
        for i in range(len(events)):
            ins, outs, _na = marks[i]
            t = time.perf_counter()
            R.add(ins, outs, _na)
            dt = time.perf_counter() - t
            rdt += dt
            live_groups = [g for g in R.block.values() if g]
            tr.update(i, live_groups, set(R.of), seq[i], dt)
            marked_sofar |= ins
            if trem is not None:
                gone = set().union(*[g for g in live_groups if not (g & marked_sofar)]) if live_groups else set()
                rg = [g for g in live_groups if g & marked_sofar]
                trem.update(i, rg, set(R.of) - gone, seq[i], dt)
                rem_final = (rg, set(R.of) - gone)
            # ---- new cuts -> splits (Part 2)
            while ncut < len(R.cutlog):
                kind, A, B = cut_sides(R, ncut)
                info = R.cutlog[ncut][5]
                oi = info.get("origin", i) if isinstance(info, dict) else i   # C9: a deferred cut's own event
                t0, close, _n = events[oi]
                ins_c, outs_c = marks[oi][0], marks[oi][1]
                lA = {leaf_of.get(c) for c in A} - {None}
                lB = {leaf_of.get(c) for c in B} - {None}
                both = lA & lB
                sp = {"id": len(splits), "cut": ncut, "ev": i, "origin": oi, "kind": kind, "nA": len(A), "nB": len(B),
                      "t_applied": info.get("t_applied", events[i][1]) if isinstance(info, dict) else events[i][1],
                      "late": info.get("late") if isinstance(info, dict) else None,
                      "leaf_cut": sorted(both), "correct": bool(A and B and not both), "gt": [],
                      "leaves_A": sorted(lA), "leaves_B": sorted(lB),
                      "sides": {n: [sorted(A & leaves[n]), sorted(B & leaves[n])] for n in both}}
                if kind.startswith("dev"):
                    sp["marked_side_cut"] = R.cutlog[ncut][5].get("marked_side_cut")
                for n in both:
                    a_, b_ = A & leaves[n], B & leaves[n]
                    if kind == "hard":
                        D, M = (a_, b_) if len(a_) <= len(b_) else (b_, a_)
                    else:
                        D, M = a_, b_
                    shared = set.intersection(*[set(hops.get(c, [])) for c in leaves[n]]) if leaves[n] else set()
                    for c in D:
                        dm = c in ins_c or (kind == "hard" and c in A)
                        own_h = set(hops.get(c, [])) - shared
                        mate_own = set().union(*[set(hops.get(x, [])) for x in M]) - shared if M else set()
                        if not G:
                            cls = "no GT1"
                        elif dm:
                            cls = ("real queue on its own path" if hop_q(own_h, t0, close) else
                                   "mates missed (queue on the shared leaf link)" if hop_q(shared, t0, close) else
                                   "false alarm")
                        else:
                            cls = ("missed alarm (queue on the shared leaf link)" if hop_q(shared, t0, close) else
                                   "mates: real queue on their own path" if hop_q(mate_own, t0, close) else
                                   "mates: false alarm")
                        late = None
                        if not dm and c in outs_c:
                            nxt = [j for j in marked_at.get(c, []) if j > oi]
                            late = (events[nxt[0]][0] - close) if nxt else None
                        sp["gt"].append({"leaf": n, "client": c, "marked": dm, "class": cls, "late_s": late,
                                         "judged": c in ins_c or c in outs_c})
                    for k in TM:
                        open_rep[k].append([sp["id"], i, set(a_), set(b_)])
                if sp["correct"]:
                    for k in TM:
                        open_cor[k].append([sp["id"], i, set(A), set(B), 0, None])
                splits.append(sp)
                ncut += 1
            # ---- Part 2b units per leaf
            for n, k in seq[i].items():
                if k != last_own.get(n) and len(leaves.get(n, ())) >= 2:
                    last_own[n] = k
                    m = leaves[n]
                    units[n].append((k, len({R.of[c] for c in m if c in R.of}) + sum(1 for c in m if c not in R.of), i))
            if (i + 1) in EVSNAP or i == len(events) - 1:
                u = per_leaf_units(R, leaves)
                evsnap[i + 1] = [sum(u.values()), len(u)]
            # ---- Part 4 (i) tolerant candidate (R1 only)
            if name == "R1":
                st = []
                for b, g in R.block.items():
                    if not g:
                        continue
                    k = len(g & ins)
                    n = k + len(g & outs)
                    if k:
                        st.append(((n - k) / n, b, k, n))
                st.sort()
                best, K, N = [], 0, 0
                for j, (share, b, k, n) in enumerate(st):
                    K, N = K + k, N + n
                    if N - K <= R._U(N, TOL, LV):
                        best = [x[1] for x in st[:j + 1]]
                tol_cov.append(set(best) if mask is None or mask[i] else set())
            # ---- Part 3 merge
            placed = set(R.of)
            for v, M in ML.items():
                t = time.perf_counter()
                if mask is None or mask[i]:
                    M.update(R, ins, outs)
                else:
                    M.sync(R)
                S = M.scores(R)
                live = [b for b, g in R.block.items() if g]
                comps = {}
                need = [(s, x) for (vv, s, x) in TM if vv == v]
                for s, x in need:
                    s_i = SYMS.index(s)
                    comps[(s, x)] = components(live, [p for p, sc in S.items() if sc[s_i] >= x])
                dtm = time.perf_counter() - t
                for s, x in need:
                    key = (v, s, x)
                    cs = comps[(s, x)]
                    mg = [set().union(*[R.block[b] for b in comp]) for comp in cs]
                    placed_k = placed
                    if rem_merge:      # never-marked groups: not yet grouped (clients outside)
                        kept = [(comp, g) for comp, g in zip(cs, mg) if g & marked_sofar]
                        gone = set().union(*[g for g in mg if not (g & marked_sofar)]) if mg else set()
                        cs, mg = [c_ for c_, _ in kept], [g for _, g in kept]
                        placed_k = placed - gone
                    mstat[key]["ms"].append(1000 * dtm / len(need))
                    TM[key].update(i, mg, placed_k, seq[i], dtm)
                    # wrong merges
                    nw = 0
                    for comp, g in zip(cs, mg):
                        if len(comp) < 2:
                            continue
                        lu = {leaf_of.get(c, ("_", c)) for c in g}
                        if len(lu) > max(len({leaf_of.get(c, ("_", c)) for c in R.block[b]}) for b in comp):
                            nw += 1
                    if nw:
                        mstat[key]["wrong_events"] += 1
                    gof = {c: j for j, g in enumerate(mg) for c in g}
                    keep = []
                    for rec in open_rep[key]:
                        sid, e0, S1, S2 = rec
                        a_, b_ = S1 & placed_k, S2 & placed_k
                        if not a_ or not b_:
                            if not (S1 | S2) & placed_k:
                                mstat[key]["repair"].append((sid, None, None, "gone"))
                                continue
                            keep.append(rec)
                            continue
                        if len({gof[c] for c in a_ | b_}) == 1:
                            mstat[key]["repair"].append((sid, i - e0, events[i][1] - events[e0][1], "ok"))
                        else:
                            keep.append(rec)
                    open_rep[key] = keep
                    for rec in open_cor[key]:
                        a_, b_ = rec[2] & placed_k, rec[3] & placed_k
                        if a_ and b_ and len({gof[c] for c in a_ | b_}) == 1:
                            rec[4] += 1
                            rec[5] = rec[5] if rec[5] is not None else i - rec[1]
                    if (i + 1) in EVSNAP or i == len(events) - 1:   # units per true leaf of the merged groups
                        us = [len({gof[c] for c in m if c in gof}) + sum(1 for c in m if c not in gof)
                              for m in leaves.values() if len(m) >= 2]
                        mstat[key]["evsnap"][i + 1] = [sum(us), len(us)]
                    if i == len(events) - 1:
                        mstat[key]["final"] = sorted(sorted(g) for g in mg)
                        mstat[key]["placed_end"] = sorted(placed_k)
                        mstat[key]["wrong_end"] = nw
                        mstat[key]["merges_end"] = sum(1 for comp in cs if len(comp) >= 2)
                        s_i = SYMS.index(s)

                        def edge(a, b):
                            sc = S.get((min(a, b), max(a, b)))
                            return sc is not None and sc[s_i] >= x
                        # C9 Part 4.2: merged groups that exist only through chaining (not every pair of blocks >= x)
                        mstat[key]["chain_end"] = sum(1 for comp in cs if len(comp) >= 3 and not all(
                            edge(a, b) for ia, a in enumerate(comp) for b in comp[ia + 1:]))
                        if nw:
                            mstat[key]["wrong_scen"][run] += 1
        # end of run
        final = [set(g) for g in R.block.values() if g]
        row = {**tr.result(), "frag": frag_cols(final, set(R.of), clients, leaves), "splits": splits,
               "units": {n: v for n, v in units.items()}, "evsnap": evsnap, "cuts_by_kind": defaultdict(int),
               "remainder": [len(g) for g in final if not (g & ever_in)],
               "remainder_mixed": [len({leaf_of.get(c, ("_", c)) for c in g}) >= 2 for g in final if not (g & ever_in)],
               "never_alarmed": len(set(clients) - ever_in)}
        for sp in splits:
            row["cuts_by_kind"][sp["kind"]] += 1
        row["cost_ms"] = None
        # C10 Part 5: clients cut (either side of any cut) and never marked after their last cut
        last_cut = {}
        for idx in range(len(R.cutlog)):
            _k, A_, B_ = cut_sides(R, idx)
            for c in A_ | B_:
                last_cut[c] = R.cutlog[idx][0] - 1
        alone_end = {c for g in final if len(g) == 1 for c in g} | (set(clients) - set(R.of))
        row["cut_never_marked"] = [[c, j, c in alone_end] for c, j in sorted(last_cut.items())
                                   if not any(e > j for e in marked_at.get(c, []))]
        row["reader_ms_per_event"] = 1000 * rdt / max(1, len(events))
        if trem is not None:
            rg, pl = rem_final if rem_final else ([], set())
            row["rem_out"] = {"ownsnap": trem.result()["ownsnap"], "frag": frag_cols(rg, pl, clients, leaves)}
        if hasattr(R, "latelog"):
            row["defer"] = {"latelog": R.latelog, "dropped": R.dropped, "resolved": R.resolved, "max_waits": R.max_waits,
                            "max_held": R.max_held, "open_end": R.open_at_end()}
        if name == "R1":
            R.covered = [c if mask is None or mask[j] else set() for j, c in enumerate(R.covered)]
            row["c6"] = cread.upper_groups(R, len(events))
            R.covered = tol_cov
            row["c6tol"] = cread.upper_groups(R, len(events))
        # merged
        for key, T in TM.items():
            v, s, x = key
            ms = mstat[key]
            fg = [set(g) for g in ms["final"]] if ms["final"] is not None else final
            fpl = set(ms["placed_end"]) if ms["placed_end"] is not None else set(R.of)
            for rec in open_rep[key]:
                ms["repair"].append((rec[0], None, None, "never"))
            ms["correct_back"] = [(r[0], r[4], r[5], len(events) - 1 - r[1]) for r in open_cor[key]]
            tres = T.result()
            res["merge"][f"{name}|{v}|{s}|{x}"] = {"ownsnap": tres["ownsnap"], "scores_end": tres["scores"].get(len(events)),
                                                  "frag": frag_cols(fg, fpl, clients, leaves),
                                                  "evsnap": ms["evsnap"], "final": ms["final"],
                                                  "wrong_events": ms["wrong_events"], "wrong_end": ms["wrong_end"],
                                                  "merges_end": ms["merges_end"], "chain_end": ms["chain_end"],
                                                  "repair": ms["repair"],
                                                  "correct_back": ms["correct_back"],
                                                  "ms_per_event": sum(ms["ms"]) / max(1, len(ms["ms"]))}
        for v, M in ML.items():
            S = M.scores(R)
            res["merge"][f"{name}|{v}|counters"] = {
                "blocks": len([b for b, g in R.block.items() if g]), "pairs_end": sum(len(a) for a in M.adj.values()) // 2,
                "pairs_max": M.max_pairs, "pairs_nonzero_end": len(S),
                # Part 4 (ii): every live pair at the end (score min, jac, nAB, nA, nB, blocks' leaves)
                "pairs": [[sc[0], sc[1], sc[2], sc[3], sc[4], _maj(R.block[x], leaf_of), _maj(R.block[y], leaf_of)]
                          for (x, y), sc in S.items()],
                "zero_pairs_by_class": _zero_pairs(R, S, leaf_of)}
        row.pop("scores", None)
        row["scores_end"] = tr.result()["scores"].get(len(events))
        res["readers"][name] = row
    # baselines at the same event closes
    res["baselines"] = baselines(run, clients, leaves, events, seq) if with_base else None
    return res


def _maj(g, leaf_of):
    cnt = defaultdict(int)
    for c in g:
        cnt[leaf_of.get(c, "?")] += 1
    return max(sorted(cnt), key=cnt.get)


def _zero_pairs(R, S, leaf_of):
    live = [b for b, g in R.block.items() if g]
    maj = {b: _maj(R.block[b], leaf_of) for b in live}
    out = defaultdict(int)
    for i, x in enumerate(live):
        for y in live[i + 1:]:
            if (min(x, y), max(x, y)) not in S:
                out[f"{maj[x]}|{maj[y]}"] += 1
    return dict(out)


_LAB = None


def baselines(run, clients, leaves, events, seq):
    global _LAB
    import bisect
    from gscore import Track
    import b2
    if _LAB is None:
        _LAB = b2.labels()
    w = _LAB.get(b2.bare(run))
    if w is None:
        return None
    cset = set(clients)
    out = {}
    for meth, _ in METHODS:
        wins = sorted(w[meth], key=lambda z: z[0] + z[1])
        ends = [a + b for a, b, _ in wins]
        tr = Track(clients, leaves, len(events))
        groups, placed = [], set()
        for i, (t0, close, _n) in enumerate(events):
            j = bisect.bisect_right(ends, close + 1e-9) - 1
            groups, placed = [], set()
            if j >= 0:
                by = {}
                for c, lab in wins[j][2]:
                    if c in cset:
                        by.setdefault(lab, set()).add(c)
                groups = [g for g in by.values() if len(g) >= 2]
                placed = set().union(*groups) if groups else set()
            tr.update(i, groups, placed, seq[i], 0.0)
        r = tr.result()
        out[meth] = {"ownsnap": r["ownsnap"], "frag": frag_cols(groups, placed, clients, leaves)}
    return out


def read_w(item):
    try:
        return _read(item)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"set": item[0], "detector": item[1], "run": item[2], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "read":
        its = items()
        if "--only" in a:
            its = [i for i in its if i[2] in a[a.index("--only") + 1].split(",")]
        out = Path(a[a.index("--out") + 1]) if "--out" in a else OUT
        print(len(its), "event lists", flush=True)
        t = time.time()
        with Pool(jobs, maxtasksperchild=4) as p, out.open("w") as fh:
            for i, r in enumerate(p.imap_unordered(read_w, its), 1):
                fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
                fh.flush()
                if i % 20 == 0 or "error" in r:
                    print(f"  {i}/{len(its)} {r['run']} {r.get('error', '')} {time.time() - t:.0f}s", flush=True)
    elif a[0] == "report":
        import c7report
        c7report.main()
