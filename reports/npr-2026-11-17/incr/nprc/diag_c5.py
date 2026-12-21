#!/usr/bin/env python3
"""Diagnostics of one C5 run (user 2026-11-23, items 1-5). Read-only: the run's existing outputs (qdelay-ticks,
events, windows) and a replay of the unchanged hard reader on the unchanged marks; nothing is changed.

    diag_c5.py RUN_DIR   -> refine/vote4/diag-<run>.md

1. Reader events (E1-0.5) against the plan's events (plan windows grouped by start time; windows starting within
   0.5 s of each other = one planned event). A reader event belongs to the planned event whose window (start - 0.5 s
   to end + 0.5 s) holds its t0; the first such reader event is the 'first piece', later ones are 'extra pieces'.
2. NA under c2-D3 (= delay-rule NA and not alarming): per client the delay rule's reason, as in dm_sim.build_matrix
   / vote_eval.sim_raw (D3, single reference): 'no alarming client' (the event has no alarm start: no reference),
   'reference rise too small' (z of the reference below the setting's z), 'too few samples' (n below one GOP of
   ticks), 'slope undefined' (fewer than 10 paired ticks or no variance), 'between the limits' (slope between lo and
   hi); split by member / non-member (window rule) and by single-leaf / multi-leaf event.
3. Not placed under c2-D3: replay of refine.Refine event by event: clients going placed -> waiting and waiting ->
   placed, contradictions (candidate set emptied, reset to all blocks), candidates per waiting client, and per
   client whether a waiting spell ends placed or lasts to the end.
4. Fragmentation under b: the final groups per true leaf (sizes), and every cut that splits a true leaf: event,
   extra piece or not (item 1), multi-leaf or not, how many members of that leaf did not alarm in it (marked 0 or
   NA), part sizes.
5. Share of a leaf's members that alarm in its own events (alarm start in the event = the event's 1s; and, second
   column, alarm start or alarm already on at t0): this run, next to the 100-client runs and the uneven 1000-client
   run (computed here the same way).
"""
import json
import math
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import refine as RF  # noqa: E402
import refine_eval as RE  # noqa: E402

ROOT = HERE.parents[3]
OUT = HERE / "refine" / "vote4"


def pct(x, ps=(10, 50, 90)):
    x = np.asarray(list(x), float)
    return " / ".join(f"{np.percentile(x, p):.2f}" for p in ps) if len(x) else "-"


def setup(rd):
    import dm_sim as DS
    import sim_groups as SG
    load = DS.load(rd)
    clients, events, leaves, hot, own, marks = RE.sim_inputs(rd, load)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    return load, clients, events, leaves, hot, own, marks, w, DS.gop_of(rd)


def members_w(e, w, leaves, cs):
    t0 = e["t0"]
    ns = {x["target"] for x in w if x["start"] <= t0 <= x["end"] + 0.5 or t0 < x["start"] <= t0 + 0.5}
    ns = {n for n in ns if n == "up" or n in leaves}
    mem = set(cs) if "up" in ns else set().union(*[leaves[n] for n in ns]) if ns else set()
    nl = sum(1 for m in leaves.values() if m <= mem)
    return mem, ns, nl


def reasons(load, e, clients, gop):
    """D3 single reference: client -> (mark, reason)."""
    import dm_eval as E
    import dm_sim as DS
    names, T, Q, spans = load
    idx = {c: i for i, c in enumerate(names)}
    st = E.SETTINGS["D3"]
    gop_ticks = int(round(gop / T))
    t_on, cl = e["t0"], e["close"]
    ones = [c for c in e["ones"] if c in idx]
    if not ones:
        return {c: (None, "no alarming client") for c in clients}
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
        out = {}
        for k, c in enumerate(cs):
            v = slope[k]
            if z is None:
                out[c] = (None, "no reference (reference empty)")
            elif z < st["z"]:
                out[c] = (None, "reference rise too small")
            elif n[k] < gop_ticks:
                out[c] = (None, "too few samples")
            elif np.isnan(v):
                out[c] = (None, "slope undefined")
            elif v >= hi:
                out[c] = (1, "rose")
            elif v <= lo:
                out[c] = (0, "flat")
            else:
                out[c] = (None, "between the limits")
        return out
    res = test([c for c in clients if c in idx], ref(ones))
    if len(ones) <= DS.SMALL_LOO:
        for c in ones:
            others = [o for o in ones if o != c]
            res[c] = (1, "only alarming client") if not others else test([c], ref(others))[c]
    return res


def plan_events(w, leaves):
    lw = sorted((x["start"], x["end"], x["target"]) for x in w if x["target"] in leaves or x["target"] == "up")
    pe, cur = [], []
    for s, e, t in lw:
        if cur and s - cur[0][0] > 0.5:
            pe.append(cur)
            cur = []
        cur.append((s, e, t))
    if cur:
        pe.append(cur)
    return pe


def main(rd):
    rd = Path(rd)
    load, clients, events, leaves, hot, own, marks, w, gop = setup(rd)
    cs = set(clients)
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    L = [f"# Diagnostics of {rd.name} (user 2026-11-23)\n", __doc__.split("\n\n", 2)[2].strip() + "\n",
         f"{len(clients)} clients, leaves " + ", ".join(f"{n} {len(m)}" for n, m in leaves.items()) + f", {len(events)} reader events.\n"]
    # ---------------------------------------------------------------- 1
    pe = plan_events(w, leaves)
    assign = {}
    early_t0 = []
    for i, e in enumerate(events):
        t0 = e["t0"]
        hit = [k for k, p in enumerate(pe) if any(s - 0.5 <= t0 <= en + 0.5 for s, en, _ in p)]
        early = [k for k, p in enumerate(pe) if any(s - 0.5 <= t0 < s for s, en, _ in p)]
        if early:
            early_t0.append((i, min(s for s, en, _ in pe[early[0]]) - t0))
        assign[i] = hit[0] if hit else None
    by_pe = defaultdict(list)
    for i, k in assign.items():
        if k is not None:
            by_pe[k].append(i)
    extra = {}
    for k, ii in by_pe.items():
        ii = sorted(ii, key=lambda i: events[i]["t0"])
        for j in ii[1:]:
            extra[j] = (k, events[j]["t0"] - events[ii[0]]["t0"])
    other = [i for i, k in assign.items() if k is None]
    split = Counter(len(v) for v in by_pe.values())
    L += ["## 1. Reader events against the plan's events\n",
          f"Planned events {len(pe)} (windows starting within 0.5 s grouped; leaf targets "
          f"{Counter(len(p) for p in pe)} windows per planned event); reader events {len(events)}: first pieces "
          f"{len(by_pe)}, extra pieces {len(extra)}, outside every planned window {len(other)}; planned events with no "
          f"reader event {len(pe) - len(by_pe)}.\n",
          "Planned events by number of reader events: " + ", ".join(f"{k}: {v}" for k, v in sorted(split.items())) + ".\n",
          f"A reader event is matched to a planned event when its t0 lies from 0.5 s before the window start to 0.5 s after "
          f"its end (FLAG: the 0.5 s before the start added after a first pass showed t0 just before the start); "
          f"{len(early_t0)} reader events have t0 before the planned start, by p10 / p50 / p90 "
          f"{pct([d for _, d in early_t0])} s.\n",
          "| extra piece | planned event (start, leaves) | seconds after the first piece | alarming clients in it (event 1s) | "
          "of which in the planned leaves | first piece's 1s |", "|---|---|---|---|---|---|"]
    for j, (k, dt) in sorted(extra.items(), key=lambda z: events[z[0]]["t0"]):
        p = pe[k]
        tl = {t for _, _, t in p}
        mem = set().union(*[leaves[t] for t in tl if t in leaves]) if tl - {"up"} else cs
        first = min(by_pe[k], key=lambda i: events[i]["t0"])
        ones = set(events[j]["ones"]) & cs
        L.append(f"| {j} (t0 {events[j]['t0']:.1f}) | {p[0][0]:.1f} {sorted(tl)} | {dt:.2f} | {len(ones)} | {len(ones & mem)} | "
                 f"{len(set(events[first]['ones']) & cs)} |")
    for j in other:
        t0 = events[j]["t0"]
        d = min(min(abs(t0 - s), abs(t0 - en - 0.5)) for p in pe for s, en, _ in p)
        L.append(f"| {j} (t0 {t0:.1f}) | none (nearest window edge {d:.1f} s away) | - | {len(set(events[j]['ones']) & cs)} | - | - |")
    L.append("")
    # ---------------------------------------------------------------- 2
    tab = defaultdict(Counter)
    ev_na = []
    for i, e in enumerate(events):
        mem, ns, nl = members_w(e, w, leaves, cs)
        kind = "multi-leaf" if nl >= 2 else ("single-leaf" if nl == 1 else "no leaf")
        na = marks["c2-D3"][i][2]
        rs = reasons(load, e, clients, gop) if na else {}
        for c in clients:
            grp = "member" if c in mem else "non-member"
            tab[(kind, grp)]["all"] += 1
            if c in na:
                tab[(kind, grp)]["NA"] += 1
                tab[(kind, grp)][rs.get(c, (None, "?"))[1]] += 1
        ev_na.append((i, len(na) / len(clients), kind, len(na & mem), len(na - mem)))
    reasons_all = sorted({k for v in tab.values() for k in v} - {"all", "NA"})
    L += ["## 2. NA under c2-D3: who and why\n",
          "| event kind | clients | client-events | NA share | " + " | ".join(reasons_all) + " |", "|---" * (4 + len(reasons_all)) + "|"]
    for key in sorted(tab):
        v = tab[key]
        L.append(f"| {key[0]} | {key[1]} | {v['all']} | {v['NA'] / max(v['all'], 1):.3f} | "
                 + " | ".join(f"{v[r] / max(v['NA'], 1):.2f}" for r in reasons_all) + " |")
    hi = sorted(ev_na, key=lambda z: -z[1])[:10]
    L += ["", "Events with the highest NA share (event, NA share, kind, NA members / NA non-members, extra piece?):\n",
          "; ".join(f"{i}: {s:.2f} {k} {a}/{b}{' extra' if i in extra else ''}" for i, s, k, a, b in hi) + "\n"]
    # ---------------------------------------------------------------- 3
    R = RF.Refine(clients)
    out_n, back_n, contra, cands = [], [], [], []
    spell = {}
    spells = []
    for i in range(len(events)):
        before = set(R.of)
        c0 = R.contradictions
        R.add(*marks["c2-D3"][i])
        after = set(R.of)
        lost, back = before - after, after - before
        out_n.append(len(lost))
        back_n.append(len(back))
        contra.append(R.contradictions - c0)
        for c in lost:
            spell[c] = i
        for c in back:
            if c in spell:
                spells.append((spell.pop(c), i, "placed again"))
        cands.append([len(R._resolve(v)) for v in R.pending.values()])
    for c, s in spell.items():
        spells.append((s, None, "waiting to the end"))
    nc = [x for v in cands for x in v]
    L += ["## 3. Not placed under c2-D3: transitions (replay of the unchanged hard reader)\n",
          f"Clients going placed -> waiting per event: total {sum(out_n)}, events with any {sum(1 for x in out_n if x)}; "
          f"waiting -> placed: total {sum(back_n)}; contradictions (candidate set emptied, reset to all blocks): {sum(contra)}.\n",
          f"Waiting spells: {len(spells)}; ended placed again {sum(1 for s in spells if s[2] == 'placed again')} "
          f"(events waited p10 / p50 / p90 {pct([b - a for a, b, k in spells if b is not None])}); "
          f"waiting to the end {sum(1 for s in spells if s[2] == 'waiting to the end')}.\n",
          f"Candidates per waiting client (over all events): p10 / p50 / p90 {pct(nc)}; max {max(nc) if nc else '-'}.\n",
          "| event | t0 | kind | extra piece | placed -> waiting | waiting -> placed | waiting after | candidates per waiting client p50 / max |",
          "|---|---|---|---|---|---|---|---|"]
    for i in range(len(events)):
        if out_n[i] or back_n[i]:
            _, _, nl = members_w(events[i], w, leaves, cs)
            wa = sum(1 for _ in cands[i])
            L.append(f"| {i} | {events[i]['t0']:.1f} | {'multi' if nl >= 2 else 'single' if nl == 1 else 'none'} | "
                     f"{'yes' if i in extra else ''} | {out_n[i]} | {back_n[i]} | {wa} | "
                     f"{(np.median(cands[i]) if cands[i] else 0):.0f} / {max(cands[i]) if cands[i] else 0} |")
    L.append("")
    # ---------------------------------------------------------------- 4
    Rb = RF.Refine(clients)
    cuts = []
    for i in range(len(events)):
        before = set(Rb.children)
        ins, outs, na = marks["b"][i]
        Rb.add(ins, outs, na)
        for b in set(Rb.children) - before:
            bi, bo = Rb.children[b]
            mi = Counter(leaf_of[c] for c in Rb.block.get(bi, ()) if c in leaf_of) if bi in Rb.block else Counter()
            mo = Counter(leaf_of[c] for c in Rb.block.get(bo, ()) if c in leaf_of) if bo in Rb.block else Counter()
            for n in set(mi) & set(mo):
                _, _, nl = members_w(events[i], w, leaves, cs)
                nota = len(leaves[n] - ins)
                cuts.append((i, n, mi[n], mo[n], i in extra, nl >= 2, nota, len(leaves[n] & na)))
    L += ["## 4. Fragmentation under b\n", "Final groups per true leaf (sizes):\n"]
    for n, m in leaves.items():
        sizes = sorted((len(g & m) for g in Rb.block.values() if g & m), reverse=True)
        L.append(f"- {n} ({len(m)}): {sizes}; not placed {len(m - set(Rb.of))}")
    L += ["", "| cut event | t0 | leaf split | members on the alarming side / other side | extra piece | multi-leaf | "
          "leaf members not alarming (0 or NA) | of which NA |", "|---|---|---|---|---|---|---|---|"]
    for i, n, a, b, ex, ml, nota, nna in cuts:
        L.append(f"| {i} | {events[i]['t0']:.1f} | {n} | {a} / {b} | {'yes' if ex else ''} | {'yes' if ml else ''} | {nota} | {nna} |")
    L.append("")
    # ---------------------------------------------------------------- 5
    L += ["## 5. Share of a leaf's members that alarm in its own events\n",
          "| data set | own (leaf, event) pairs | alarm start in the event: mean, p10 / p50 / p90 | alarm start or already on at t0: mean, p10 / p50 / p90 |",
          "|---|---|---|---|"]
    others = [p.parent.parent for p in sorted((ROOT / "simulation" / "runs" / "stageC-quic").rglob("qdelay-ticks.npz"))
              if "-n100-" in p.parent.parent.name or "uneven-n1000" in p.parent.parent.name]
    for title, rds in ((rd.name, [rd]), ("simulation, 100 clients", [r for r in others if "-n100-" in r.name]),
                       ("simulation, uneven 1000 clients", [r for r in others if "uneven-n1000" in r.name])):
        a1, a2 = [], []
        for r in rds:
            if r == rd:
                ld, cl_, ev_, lv_, hot_, own_ = load, clients, events, leaves, hot, own
            else:
                import dm_sim as DS
                import sim_groups as SG
                ld = DS.load(r)
                cl_, ev_, lv_ = SG.setup(r)
                ww = json.loads(SG.read_text(r / "grouping" / "windows.json"))
                hot_ = [{x["target"] for x in ww if x["start"] <= e["t0"] <= x["end"] + 0.5} for e in ev_]
                own_ = [{h for h in hs if h in lv_} for hs in hot_]
            sp = ld[3]
            for i, e in enumerate(ev_):
                ones = set(e["ones"])
                for n in own_[i]:
                    m = lv_[n]
                    a1.append(len(m & ones) / len(m))
                    on = {c for c in m if any(a <= e["t0"] <= b for a, b in sp.get(c, []))}
                    a2.append(len(m & (ones | on)) / len(m))
        L.append(f"| {title} | {len(a1)} | {np.mean(a1):.2f}, {pct(a1)} | {np.mean(a2):.2f}, {pct(a2)} |")
    L.append("")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"diag-{rd.name}.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1])
