#!/usr/bin/env python3
"""Diagnosis of C5 runs under the quiet-time rule g 0.5 s / cap 1.5 s, b marks (user note 2026-11-24c; measurement only).
Events and marks: chosen.py cache (g0.5-c1.5); onset times re-formed with chosen.form_gap (checked equal t0).
Readers: hard, err 95 (GAP pair, two-sided), v1s 95.

Per run:
  - events : planned (chosen build statistics);
  - largest block per leaf at the end, blocks holding members, not placed;
  - every cut that splits a true leaf (hard and err 95): a cut after which the leaf's placed members lie in more blocks;
    listed when >= 2 members move away (single-member moves counted only). Per cut: event, t0, close, the leaf's
    1s / 0s / NA, the leaf's own plan window near t0, its member onsets in [start - 0.5, end + 0.5] and a label:
      outside   no window of the leaf holds t0 (start - 0.5 .. end + 0.5)
      duplicate the event was closed by a second onset record of a member at the same instant (same client, same t)
      repeat    the event was closed by a client already in it starting a new alarm within the quiet time and the cap
                (the E1 repeated-client rule of chosen.form_gap); the next event takes the rest of the burst
      early     the event opened before the leaf's first burst onset and closed before its last one (another
                client's onset opened it)
      cap       the event reached the 1.5 s cap with burst onsets after the close
      quiet     a gap > 0.5 s between consecutive burst onsets (the quiet time closed the event inside the burst)
      partial   members of the leaf have no onset in the window at all (they stay 0 in every event of it)
      other
    (first matching label in this order; the numbers are given so the label can be checked);
  - every pair of leaves not separated at the end (a block holds >= 50 % of both): planned congestions of A without B
    and of B without A (leaf congested = its members inside the window's target set) and, for each such congestion,
    the events in it with A's and B's 1s / 0s / NA.

    diag_gap.py <run dir> [...]      -> refine/diag-gap/<run>.md
"""
import json
import pickle
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import cand as K  # noqa: E402
import chosen as C  # noqa: E402
import errread3 as V  # noqa: E402
import evwin as EV  # noqa: E402
import refine as RF  # noqa: E402

OUT = HERE / "refine" / "diag-gap"


def leaf_blocks(R, mem):
    return {b: len(m & mem) for b, m in R.block.items() if m & mem}


def main(rd):
    import r1
    import sim_groups as SG
    rd = Path(rd)
    clients, _, leaves = SG.setup(rd)
    cs = set(clients)
    ons = [o for o in EV.EL.sim_onsets(rd) if o["flow"] in cs]
    raw = C.form_gap(ons, *C.GAPS[K.CFG])
    B = [json.loads(x) for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    m = next(x for x in B if x["run"] == rd.name and x["cfg"] == K.CFG)
    d = pickle.loads(Path(m["cache"]).read_bytes())
    marks = d["marks"]
    assert len(raw) == len(marks) and all(abs(e["t0"] - t[0]) < 1e-9 for e, t in zip(raw, d["events"]))
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    plan = json.loads(SG.read_text(rd / "v3-plan.json"))
    topo = {n: set(c) & cs for n, (lv, c) in r1.topo_sets(plan).items()}
    tgt = lambda t: cs if t == "up" else topo.get(t, set())  # noqa: E731
    cong = {n: [x for x in w if mem <= tgt(x["target"])] for n, mem in leaves.items()}
    pm, pf = json.loads((K.OUT / "pairs.json").read_text())["GAP"]
    st = m["stats"]
    L = [f"# {rd.name}: diagnosis, quiet-time rule g 0.5 s / cap 1.5 s, b marks\n", __doc__.split("Per run:")[0].strip() + "\n",
         f"Events : planned {st['events']} : {st['planned']}; planned split {st['planned_split']}; planned with no event "
         f"{st['planned_none']}; events joining separate congestion {st['joins']}.\n",
         "Leaves: " + ", ".join(f"{n} {len(v)} clients, {len(cong[n])} planned windows" for n, v in sorted(leaves.items())) + ".\n"]
    readers = {"hard": RF.Refine(clients), "err 95": V.RefineV(clients, pm, pf, 0.95, mode="err"),
               "v1s 95": V.RefineV(clients, pm, pf, 0.95, mode="v1s")}
    cuts = {k: [] for k in readers}
    single = {k: 0 for k in readers}
    for i, x in enumerate(marks):
        for name, R in readers.items():
            before = {n: leaf_blocks(R, mem) for n, mem in leaves.items()}
            R.add(*x)
            if name == "v1s 95":
                continue
            for n, mem in leaves.items():
                after = leaf_blocks(R, mem)
                if len(after) > len(before[n]):
                    moved = sum(after.values()) - max(after.values())
                    moved_b = sum(before[n].values()) - max(before[n].values()) if before[n] else 0
                    if moved - moved_b >= 2:
                        cuts[name].append((i, n, moved - moved_b))
                    else:
                        single[name] += 1
    L += ["## Largest block per leaf at the end (members in it / size; blocks holding members; not placed)\n",
          "| leaf | " + " | ".join(readers) + " |", "|---|" + "---|" * len(readers)]
    for n, mem in sorted(leaves.items()):
        cells = []
        for R in readers.values():
            lb = leaf_blocks(R, mem)
            cells.append(f"{max(lb.values()) if lb else 0} / {len(mem)}; {len(lb)}; {sum(1 for c in mem if c not in R.of)}")
        L.append(f"| {n} | " + " | ".join(cells) + " |")
    L.append("")

    def describe(i, n):
        e, (ins, out, na) = raw[i], marks[i]
        mem = leaves[n]
        t0, cl = e["t0"], e["close"]
        last = max(o["t"] for o in e["m"].values())
        ids = {id(o) for o in e["m"].values()}
        nxt = next((o for o in ons if o["t"] >= t0 and id(o) not in ids), None)
        rep = nxt is not None and nxt["flow"] in e["m"] and nxt["t"] <= last + 0.5 and nxt["t"] <= t0 + 1.5
        dup = rep and abs(nxt["t"] - e["m"][nxt["flow"]]["t"]) < 1e-6
        why = (f"; closed by {'a duplicate onset record (same client, same time) of ' if dup else 'a repeated alarm of ' if rep else 'quiet time or cap'}"
               f"{nxt['flow'] if rep else ''}{f' at {nxt[chr(116)]:.3f}' if nxt is not None else ''}")
        base_add = why
        win = [x for x in w if x["target"] in (n,) or mem <= tgt(x["target"])]
        hold = [x for x in win if x["start"] - 0.5 <= t0 <= x["end"] + 0.5]
        base = f"t0 {t0:.2f} close {cl:.2f} (len {cl - t0:.2f}){base_add}; {n} 1s {len(ins & mem)}, 0s {len(out & mem)}, NA {len(na & mem)}"
        if not hold:
            near = min(win, key=lambda x: abs(x["start"] - t0)) if win else None
            return base + (f"; nearest window {near['start']:.2f}-{near['end']:.2f} ({near['target']})" if near else "") + "; label outside"
        x = min(hold, key=lambda x: abs(x["start"] - t0))
        bo = sorted(o["t"] for o in ons if o["flow"] in mem and x["start"] - 0.5 <= o["t"] <= x["end"] + 0.5)
        first = {}
        for o in ons:
            if o["flow"] in mem and x["start"] - 0.5 <= o["t"] <= x["end"] + 0.5 and o["flow"] not in first:
                first[o["flow"]] = o["t"]
        fo = sorted(first.values())
        gaps = np.diff(fo) if len(fo) > 1 else np.array([0.0])
        silent = len(mem) - len(first)
        lab = ("duplicate" if dup and fo and fo[-1] > last else "repeat" if rep and fo and fo[-1] > last else
               "early" if fo and t0 < fo[0] - 1e-6 and cl < fo[-1] else
               "cap" if abs(cl - (t0 + 1.5)) < 1e-6 and fo and fo[-1] > cl else
               "quiet" if gaps.max() > 0.5 else
               "partial" if silent > 0 else "other")
        return (base + f"; window {x['start']:.2f}-{x['end']:.2f} ({x['target']}); first onsets of {len(first)}/{len(mem)} members "
                f"{fo[0]:.2f}-{fo[-1]:.2f} (spread {fo[-1] - fo[0]:.2f} s, largest gap {gaps.max():.2f} s), members after close "
                f"{sum(1 for t in fo if t > cl)}; label {lab}") if fo else base + "; no member onset in window; label partial"
    for name in ("hard", "err 95"):
        L += [f"## Cuts that split a true leaf, {name} ({len(cuts[name])} listed; {single[name]} single-member moves not listed)\n"]
        for i, n, mv in cuts[name]:
            L.append(f"- event {i}, leaf {n}, {mv} members moved: " + describe(i, n))
        lab = {}
        for i, n, _ in cuts[name]:
            s = describe(i, n).split("label ")[-1]
            lab[s] = lab.get(s, 0) + 1
        L.append(f"\nLabels: {lab}\n")
    for name in ("hard", "err 95"):
        R = readers[name]
        pairs = []
        for a in sorted(leaves):
            for b in sorted(leaves):
                if a < b and any(len(blk & leaves[a]) * 2 >= len(leaves[a]) and len(blk & leaves[b]) * 2 >= len(leaves[b]) for blk in R.block.values()):
                    pairs.append((a, b))
        L += [f"## Leaf pairs not separated at the end, {name}: {pairs or 'none'}\n"]
        for a, b in pairs:
            for p, q in ((a, b), (b, a)):
                only = [x for x in cong[p] if not any(abs(y["start"] - x["start"]) <= 0.5 for y in cong[q])]
                L.append(f"- {p} congested without {q}: {len(only)} of {len(cong[p])} planned windows")
                for x in only:
                    evs = [i for i, e in enumerate(raw) if x["start"] - 0.5 <= e["t0"] <= x["end"] + 0.5]
                    for i in evs:
                        ins, out, na = marks[i]
                        L.append(f"  - window {x['start']:.2f}-{x['end']:.2f} ({x['target']}), event {i} t0 {raw[i]['t0']:.2f}: "
                                 f"{p} 1s {len(ins & leaves[p])} 0s {len(out & leaves[p])} NA {len(na & leaves[p])}; "
                                 f"{q} 1s {len(ins & leaves[q])} 0s {len(out & leaves[q])} NA {len(na & leaves[q])}")
                    if not evs:
                        L.append(f"  - window {x['start']:.2f}-{x['end']:.2f} ({x['target']}): no event")
        L.append("")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{rd.name}.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    for r in sys.argv[1:]:
        main(r)
