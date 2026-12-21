#!/usr/bin/env python3
"""Grouping tables in the user's format of 2026-11-23 (strict measure dropped): FlowBot precision / recall / F1 by the
leaf's own events after 1, 2, 3, 5, 7, 10 own events and at the end, the mean over all own events from the first one
on (every own event of the run, weighted by leaf size), groups reported against true leaves and the share of clients
not placed; tree events as a second view. C5 (main scenario) runs first, with their event statistics.

    fb_report.py [OUT]   -> refine/<OUT>/fb.md   (OUT = vote4 by default; vote5 holds c3)

FlowBot by own events (gscore.py): per true leaf at its k-th own event, recall part (members in its most common
reported group / leaf size) and precision part (members of that group in this leaf / group size); P and R are means
over the leaves weighted by leaf size, F1 = harmonic mean of the two. 'End' = the same over the leaves' last own
event. 'Mean' = the same pooled over all (leaf, own event) pairs from the first own event on (FLAG: rows written
before 2026-11-23 18:00 keep own events 1-20 only; later rows keep all).
'c3 >= c2 from k' = the first own-event count at which c3-D3's F1 equals or passes c2-D3's (k 1..20).
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
KO = (1, 2, 3, 5, 7, 10)
ROWS_SHOWN = (("hard", "c2z-D3"), ("hard", "c3-D3"), ("hard", "c2-D3"), ("hard", "c-D3"), ("hard", "b"), ("hard", "a"),
              ("NPR-B", "c2-D3"), ("NPR-A", "c2-D3"))


def load(out, name):
    f = HERE / "refine" / out / name
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []


def at(scores, k):
    ks = sorted(int(x) for x in scores)
    kk = ks[-1] if k == "end" else max([x for x in ks if x <= k] or [ks[0]])
    return scores[str(kk)]


def own_fb(items):
    """per k: size-weighted P / R / F1 (k = int), 'end' (each leaf's last own event) and 'mean' (all pairs)."""
    acc = defaultdict(lambda: [0.0, 0.0, 0.0])
    for r, x in items:
        for leaf, snap in x["ownsnap"].items():
            sz = r["leaves"][leaf]
            ks = sorted(int(k) for k in snap)
            for k in ks:
                v = snap[str(k)] if str(k) in snap else snap[k]
                for key in (k, "mean"):
                    a = acc[key]
                    a[0] += sz * v[2]
                    a[1] += sz * v[1]
                    a[2] += sz
            if ks:
                v = snap[str(ks[-1])] if str(ks[-1]) in snap else snap[ks[-1]]
                a = acc["end"]
                a[0] += sz * v[2]
                a[1] += sz * v[1]
                a[2] += sz
    out = {}
    for k, (p, r, w) in acc.items():
        P, R = p / w, r / w
        out[k] = (P, R, 2 * P * R / (P + R) if P + R else 0.0)
    return out


def leaf_unplaced(items, ks=(1, 2, 3, 5, 10)):
    """share of a leaf's clients not placed right after its k-th own event (pooled, size-weighted); rows from
    2026-11-23 18:00 on only (ownsnap entry 6)."""
    out = {}
    for k in ks:
        u = w = 0.0
        for r, x in items:
            for leaf, snap in x["ownsnap"].items():
                v = snap.get(str(k)) or snap.get(k)
                if v is not None and len(v) > 5:
                    sz = r["leaves"][leaf]
                    u += sz * v[5]
                    w += sz
        out[k] = u / w if w else None
    return out


def fmt3(t):
    return "-" if t is None else f"{t[0]:.2f}/{t[1]:.2f}/{t[2]:.2f}"


def table(title, runs, L):
    G = defaultdict(list)
    for r in runs:
        for x in r["rows"]:
            if x.get("level"):
                continue
            G[(x["reader"], x["ver"])].append((r, x))
    L += [f"### {title} ({len(runs)} runs)\n",
          "| reader | marks | FlowBot P/R/F1 by own events: k 1 / 2 / 3 / 5 / 7 / 10 | end | mean over all own events | "
          "groups : true leaves (end) | not placed (end) | tree events: F1 after 5 / 18 ; end |", "|---" * 8 + "|"]
    fbs = {}
    for key in ROWS_SHOWN:
        it = G.get(key)
        if not it:
            continue
        fb = own_fb(it)
        fbs[key] = fb
        e = [at(x["scores"], "end") for _, x in it]
        g = sum(s["groups"] for s in e)
        tl = sum(sum(1 for v in r["leaves"].values() if v >= 2) for r, _ in it)
        up = np.mean([s["unplaced"] for s in e])
        tree = " / ".join(f"{np.mean([at(x['scores'], k)['fb']['own'][2] for _, x in it]):.2f}" for k in (5, 18))
        L.append(f"| {key[0]} | {key[1]} | " + " / ".join(fmt3(fb.get(k)) for k in KO) + f" | {fmt3(fb.get('end'))} | "
                 f"{fmt3(fb.get('mean'))} | {g} : {tl} | {up:.3f} | {tree} ; "
                 f"{np.mean([s['fb']['own'][2] for s in e]):.2f} |")
    c2, c3 = fbs.get(("hard", "c2-D3")), fbs.get(("hard", "c3-D3"))
    if c2 and c3:
        k = next((k for k in range(1, 21) if k in c2 and k in c3 and c3[k][2] >= c2[k][2] - 1e-9), None)
        L.append(f"\nc3-D3 F1 equals or passes c2-D3 from own event k = {k if k else 'never (k 1-20)'}"
                 + ("" if not k else f" (c3 {c3[k][2]:.2f} vs c2 {c2[k][2]:.2f}); mean over all own events c3 "
                    f"{c3['mean'][2]:.2f} vs c2 {c2['mean'][2]:.2f}") + ".\n")
    lu = {key: leaf_unplaced(it) for key, it in G.items() if key in ROWS_SHOWN}
    if any(v[1] is not None for v in lu.values()):
        L += ["Share of a leaf's clients not placed after its 1 / 2 / 3 / 5 / 10 own events:\n",
              "| reader | marks | k 1 / 2 / 3 / 5 / 10 |", "|---|---|---|"]
        for key in ROWS_SHOWN:
            if key in lu and lu[key][1] is not None:
                L.append(f"| {key[0]} | {key[1]} | " + " / ".join("-" if v is None else f"{v:.3f}" for v in lu[key].values()) + " |")
        L.append("")
    L.append("")


def main(out="vote4"):
    E, S = load(out, "emu-rows.jsonl"), load(out, "sim-rows.jsonl")
    for R, f in ((E, "emu-npr-rows.jsonl"), (S, "sim-npr-rows.jsonl")):
        fix = {x["run"]: x["rows"] for x in load(out, f)}
        for r in R:
            if r["run"] in fix:
                r["rows"] = [x for x in r["rows"] if not x["reader"].startswith("NPR")] + fix[r["run"]]
    L = [f"# Grouping tables, FlowBot by own events (2026-11-23 format; refine/{out})\n", __doc__.split("\n\n", 2)[2].strip() + "\n"]
    c5 = [r for r in S if "-C5-" in r["run"]]
    for r in c5:
        L.append(f"## MAIN RESULT: {r['run']} ({r['clients']} clients, {r.get('n_leaves')} leaves, {r['events']} events, "
                 f"several leaves hot in {r.get('several_share', 0):.2f} of the events)\n")
        es = r.get("event_stats")
        if es:
            L += ["| per event | mean | p10 / p50 / p90 |", "|---|---|---|"]
            for k, lab in (("on_t0", "clients whose alarm is already on at t0"), ("na_c2", "NA share, c2-D3"),
                           ("na_c3", "NA share, c3-D3")):
                v = es.get(k, [])
                if v:
                    L.append(f"| {lab} | {np.mean(v):.3f} | " + " / ".join(f"{np.percentile(v, p):.3f}" for p in (10, 50, 90)) + " |")
            L.append("")
        table(f"{r['run']}", [r], L)
    sets = [("emulation, 77 multi-leaf runs", E)] + [(f"simulation, {n} clients", [r for r in S if r["clients"] == n and "-C5-" not in r["run"]])
                                                      for n in (100, 300, 1000)]
    for title, R in sets:
        if R:
            L.append(f"## {title}\n")
            table(title, R, L)
    (HERE / "refine" / out / "fb.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main(*(sys.argv[1:2] or ["vote4"]))
