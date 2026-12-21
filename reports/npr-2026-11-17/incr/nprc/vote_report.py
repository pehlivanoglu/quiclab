#!/usr/bin/env python3
"""Grouping tables with the paper measures (user 2026-11-22): FlowBot P / R / F1 and the strict exact-leaf measure for
every reader, pair precision / recall as side columns; plus item 3 (wrong-mark rates and the expected exact share).

    vote_report.py   -> refine/vote3/vote.md

Inputs: refine/vote3/{emu,sim}-rows.jsonl (vote_eval.py) and refine/synth3/*.json (synth_refine.py).
Measures: gscore.py. Aggregation: FlowBot values are means over runs; 'events to F1 >= x' = runs reaching / all and
the median over the runs that reach it (first time ; and stays); exact share after k own events = pooled over the
true leaves (>= 2 clients) that had at least k own events (count in the header row of each table); 'own events to
exact share >= x' = smallest k (1..20) with the pooled share >= x.
User aims (2026-11-23: aims, not cut-offs; no pass / fail mark): FlowBot 0.80 at scale, 0.82 in the emulation (0.90
preferred), within 5 own events; strict measure the same levels, within 5 own events in the emulation and 10 own
events at 300 clients and above (simulation 100 clients: 5, FLAG; synthetic: 10). Every table gives the value at
that event count, the gap in points and the first own event count reaching the level (and from when it stays).
FlowBot by own events: per true leaf at its k-th own event, recall part and precision part (gscore.py); mean over
leaves weighted by leaf size; F1 = harmonic mean of the two weighted means (FLAG).
Own event rule: gscore.py (the same in every data set). Earlier numbers with a different rule: the first synthetic
run (refine/synth.md, 2026-11-22 22:40) counted 'up' events as own events of every leaf; superseded.
Provisional choices (user 2026-11-23): a client with no true leaf is a leaf of its own; the independence model of
the expected exact share.
"""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "refine" / __import__("os").environ.get("VOTE_OUT", "vote4")
KF = (1, 2, 3, 5, 7, 10, 18)
KO = (1, 2, 3, 5, 7, 10)
VER_ORDER = ("c3-D3", "c3-D1", "c3-D2", "c2-D3", "c2-D1", "c2-D2", "c-D3", "c-D1", "c-D2", "b")
SIZE_LAB = ("2-4", "5-12", "13-40", "41-100", ">100")


def load(name):
    f = OUT / name
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []


def at(scores, k):
    ks = sorted(int(x) for x in scores)
    kk = ks[-1] if k == "end" else max([x for x in ks if x <= k] or [ks[0]])
    return scores[str(kk)]


def mean(v, d=2):
    v = [x for x in v if x is not None]
    return f"{np.mean(v):.{d}f}" if v else "-"


def lvl(x):
    return "" if not x else f" s {x[0]} m {x[1]}"


def collect(runs):
    """(reader, ver, level) -> [(run record, row)]."""
    out = defaultdict(list)
    for r in runs:
        for x in r["rows"]:
            out[(x["reader"], x.get("ver", r.get("matrix", "")), tuple(x["level"]) if x.get("level") else None)].append((r, x))
    return out


def own_k(items, kmax=20):
    """per k: pooled exact share, size-weighted FlowBot P / R / F1 by own events, number of leaves."""
    res = {}
    for k in range(1, kmax + 1):
        n = ok = nr = 0
        wr = wp = w = 0.0
        for r, x in items:
            for leaf, snap in x["ownsnap"].items():
                v = snap.get(str(k)) or snap.get(k)
                if v is None:
                    continue
                sz = r["leaves"][leaf]
                n += 1
                ok += bool(v[0])
                nr += bool(v[4]) if len(v) > 4 else 0
                wr += sz * v[1]
                wp += sz * (v[2] if len(v) > 3 else float("nan"))
                w += sz
        P, R = (wp / w, wr / w) if w else (None, None)
        F = 2 * P * R / (P + R) if P and R and P == P else None
        res[k] = {"exact": ok / n if n else None, "near": nr / n if n else None, "P": P, "R": R, "F": F, "n": n}
    return res


def first_reach(res, key, th):
    """(first k with value >= th, k from which it stays >= th up to the last k with data)."""
    ks = [k for k in sorted(res) if res[k][key] is not None]
    first = next((k for k in ks if res[k][key] >= th), None)
    bad = [k for k in ks if res[k][key] < th]
    stay = (max(bad) + 1 if bad else ks[0]) if ks and (not bad or max(bad) < ks[-1]) else None
    return first, stay


def reach(items, conv, lv):
    f = [x["reach"][conv][str(lv)] for _, x in items]
    a = [v[0] for v in f if v[0]]
    b = [v[1] for v in f if v[1]]
    n = len(items)
    return (f"{len(a)}/{n} {np.median(a):.0f}" if a else f"0/{n}") + " ; " + (f"{len(b)}/{n} {np.median(b):.0f}" if b else f"0/{n}")


def gap(res, key, aim, kt):
    """value at kt own events, its gap to the aim (points) and the first k reaching the aim, gap in events."""
    v = res.get(kt, {}).get(key)
    f, st = first_reach(res, key, aim)
    pts = "-" if v is None else f"{v:.2f} ({100 * (v - aim):+.0f} pts)"
    ev = "not reached" if f is None else f"k {f} ({f - kt:+d} events){'' if st is None else f', stays from {st}'}"
    return f"{pts}; {ev}"


def main_table(G, aim, keys, kt_strict):
    """aim: 0.80 at scale, 0.82 emulation (0.90 preferred everywhere); FlowBot within 5 own events, strict within
    kt_strict own events."""
    L = [f"Aims (not cut-offs): FlowBot {aim:.2f} (0.90 preferred) within 5 own events; strict {aim:.2f} (0.90 preferred) "
         f"within {kt_strict} own events. Gap = value at that event count minus the aim (points of the measure); events = "
         "first own event count reaching the aim minus the allowed count.\n",
         "| reader | FlowBot by own events: P / R / F1 at k 1 / 2 / 3 / 5 / 7 / 10 (size-weighted) | FlowBot own: value at "
         f"k 5, gap to {aim:.2f}; first k | same to 0.90 | strict 95 %: share of leaves at k 1 / 2 / 3 / 5 / 7 / 10 (leaves; exact 100 % share as side) | strict: "
         f"value at k {kt_strict}, gap to {aim:.2f}; first k | same to 0.90 | FlowBot F1 ('own') after 1 / 2 / 3 / 5 / 7 / 10 / 18 "
         "tree events ; end | end FlowBot P / R / F1 ('own') ; F1 ('excl') | tree events to F1 >= 0.80 / 0.90 (runs, p50 "
         "first ; stays) | strict 95 % share at the end (exact) | side: end pair P / R miss / R excl ; not placed | cost per event "
         "ms p50 |", "|---" * 13 + "|"]
    for key in keys:
        if key not in G:
            continue
        it = G[key]
        reader, ver, level = key
        f1 = [mean([at(x["scores"], k)["fb"]["own"][2] for _, x in it]) for k in KF]
        e = [at(x["scores"], "end") for _, x in it]
        res = own_k(it)
        cost = [c for _, x in it for c in x["cost_ms"]]
        stop = sum(1 for _, x in it if x.get("stopped_at"))
        fmt = lambda v: "-" if v is None else f"{v:.2f}"  # noqa: E731
        own_fb = " / ".join(f"{fmt(res[k]['P'])}/{fmt(res[k]['R'])}/{fmt(res[k]['F'])}" for k in KO)
        L.append(f"| {reader} {ver}{lvl(level)}{f' (stopped at 1 h: {stop})' if stop else ''} | {own_fb} | "
                 f"{gap(res, 'F', aim, 5)} | {gap(res, 'F', 0.9, 5)} | "
                 + " / ".join(fmt(res[k]["near"]) for k in KO) + f" (n {res[1]['n']}; exact, side: "
                 + " / ".join(fmt(res[k]["exact"]) for k in KO) + ") | "
                 f"{gap(res, 'near', aim, kt_strict)} | {gap(res, 'near', 0.9, kt_strict)} | {' / '.join(f1)} ; "
                 f"{mean([s['fb']['own'][2] for s in e])} | {mean([s['fb']['own'][0] for s in e])} / "
                 f"{mean([s['fb']['own'][1] for s in e])} / {mean([s['fb']['own'][2] for s in e])} ; "
                 f"{mean([s['fb']['excl'][2] for s in e])} | {reach(it, 'own', 0.8)} / {reach(it, 'own', 0.9)} | "
                 f"{mean([s.get('near') for s in e])} (exact {mean([s['exact'] for s in e])}) | {mean([s['prec'] for s in e])} / {mean([s['rec_miss'] for s in e])} / "
                 f"{mean([s['rec_excl'] for s in e])} ; {mean([s['unplaced'] for s in e], 3)} | "
                 f"{np.median(cost) if cost else float('nan'):.3f} |")
    return L


def order(G):
    keys = [("hard", "a", None)]
    for v in VER_ORDER:
        keys.append(("hard", v, None))
        keys += sorted(k for k in G if k[0] == "voted" and k[1] == v)
        keys += sorted(k for k in G if k[0] == "voted-pb" and k[1] == v)
        keys += sorted(k for k in G if k[0].startswith("NPR") and k[1] == v)
    return keys


def err_table(R, title):
    """Item 3: rates per member and event by leaf size and event type; expected exact share vs measured (hard)."""
    L = [f"### {title}: wrong marks per client and event (item 3)\n",
         "Cell: member marked 0 / members ; other client marked 1 / other clients ; NA / all clients (shares). Member = "
         "client in the event's hot truth sets; event type from those sets.\n",
         "| marks | event type | " + " | ".join(f"leaf {b}" for b in SIZE_LAB) + " |", "|---" * (2 + len(SIZE_LAB)) + "|"]
    tot = defaultdict(lambda: [0] * 6)
    for r in R:
        for ver, d in r.get("err", {}).items():
            for k, v in d.items():
                tot[(ver, k)] = [a + b for a, b in zip(tot[(ver, k)], v)]
    for ver in ("b", "c-D3", "c-D1", "c-D2", "c2-D3", "c2-D1", "c2-D2", "c3-D3", "c3-D1", "c3-D2"):
        for typ in ("one leaf hot", "several leaves hot", "upper node hot"):
            cells = []
            for b in SIZE_LAB:
                v = tot.get((ver, f"{typ}|{b}"))
                if not v or sum(v) == 0:
                    cells.append("-")
                    continue
                m0, mn, m1, o1, on, o0 = v
                mem, oth = m0 + mn + m1, o1 + on + o0
                cells.append(f"{m0 / max(mem, 1):.3f} ; {o1 / max(oth, 1):.4f} ; {(mn + on) / max(mem + oth, 1):.3f}")
            L.append(f"| {'alarm (b)' if ver == 'b' else ver} | {typ} | " + " | ".join(cells) + " |")
    L.append("")
    # expected exact share from the rates alone
    L += ["Expected exact share after k own events if errors were independent (FLAG: hard reader; a leaf of n clients "
          "stays exact only if none of its members is marked 0 or NA in its member events and none is marked 1 or NA "
          "in the other events up to its k-th own event: (1 - p)^(n x member events) x (1 - q)^(n x other events), p "
          "and q pooled per leaf size over the data set; the need to separate the leaf from the others is ignored, so "
          "this is an upper bound) next to the measured share of the hard reader on the same marks.\n",
          "| marks | " + " | ".join(f"k {k}: expected / measured" for k in KO) + " |", "|---" * (1 + len(KO)) + "|"]
    G = collect(R)
    for ver in ("b", "c-D3", "c-D1", "c-D2", "c2-D3", "c2-D1", "c2-D2", "c3-D3", "c3-D1", "c3-D2"):
        pq = {}
        for b in SIZE_LAB:
            agg = [0] * 6
            for typ in ("one leaf hot", "several leaves hot", "upper node hot"):
                v = tot.get((ver, f"{typ}|{b}"))
                if v:
                    agg = [a + c for a, c in zip(agg, v)]
            m0, mn, m1, o1, on, o0 = agg
            pq[b] = ((m0 + mn) / max(m0 + mn + m1, 1), (o1 + on) / max(o1 + on + o0, 1))
        exp = defaultdict(list)
        for r in R:
            for leaf, rec in r.get("leaf_seq", {}).items():
                n = r["leaves"][leaf]
                b = next(lab for lab, lo, hi in zip(SIZE_LAB, (2, 5, 13, 41, 101), (4, 12, 40, 100, 10 ** 9)) if lo <= n <= hi)
                p, q = pq[b]
                for k, (mv, ot) in rec.items():
                    exp[int(k)].append((1 - p) ** (n * mv) * (1 - q) ** (n * ot))
        ex = own_k(G.get(("hard", ver, None), []))
        L.append(f"| {'alarm (b)' if ver == 'b' else ver} | " + " | ".join(
            f"{np.mean(exp[k]):.2f} / {ex[k]['exact']:.2f}" if exp.get(k) and ex[k]['exact'] is not None else "-" for k in KO) + " |")
    L.append("")
    return L


LEAF_BINS = ((1, 1, "1"), (2, 2, "2"), (3, 4, "3-4"), (5, 10, "5-10"), (11, 10 ** 6, "> 10"))
SEV_BINS = ((0, 0.25, "< 25 %"), (0.25, 0.60, "25-60 %"), (0.60, 1.01, "> 60 %"))
SPLIT_READERS = (("hard", "a", None), ("hard", "b", None), ("hard", "c-D3", None), ("hard", "c2-D3", None),
                 ("hard", "c2-D1", None), ("hard", "c2-D2", None), ("hard", "c3-D3", None), ("hard", "c3-D1", None), ("hard", "c3-D2", None), ("NPR-B", "c2-D3", None), ("NPR-B", "c-D3", None))


def split_tables(R, aim, kt, title):
    """User 2026-11-23: every table split by the number of true leaves in the run and by the share of events with
    several leaves hot. Cell: FlowBot F1 (own events) at k 5 / strict 95 % share at k kt / strict 95 % at the end
    (runs)."""
    L = []
    for lab, key, bins in (("number of true leaves in the run", "n_leaves", LEAF_BINS),
                           ("share of events with several leaves hot", "several_share", SEV_BINS)):
        groups = []
        for lo, hi, name in bins:
            rr = [r for r in R if r.get(key) is not None and lo <= r[key] <= hi] if key == "n_leaves" else \
                [r for r in R if r.get(key) is not None and lo <= r[key] < hi]
            if rr:
                groups.append((name, rr))
        if not groups:
            continue
        L += [f"### {title}: split by {lab}\n",
              f"Cell: FlowBot F1 by own events at k 5 / strict 95 % share at k {kt} / strict 95 % share at the end (runs). "
              f"Aim {aim:.2f}.\n",
              "| reader | " + " | ".join(f"{name} ({len(rr)} runs)" for name, rr in groups) + " |",
              "|---" * (1 + len(groups)) + "|"]
        for k in SPLIT_READERS:
            cells = []
            for name, rr in groups:
                it = collect(rr).get(k)
                if not it:
                    cells.append("-")
                    continue
                res = own_k(it)
                f = lambda v: "-" if v is None else f"{v:.2f}"  # noqa: E731
                e = mean([at(x["scores"], "end").get("near") for _, x in it])
                cells.append(f"{f(res[5]['F'])} / {f(res[kt]['near'])} / {e}")
            L.append(f"| {k[0]} {k[1]} | " + " | ".join(cells) + " |")
        L.append("")
    return L


def opts_tables():
    """User 2026-11-23 item 2: options for clients NA at a cut (refine_opts.py), hard reader, c2-D3."""
    rows = load("opts-rows.jsonl")
    if not rows:
        return []
    L = ["## Clients not placed: options a / b2 / b3 / b5 / c (hard reader, c2-D3; user 2026-11-23 item 2)\n",
         (HERE / "refine_opts.py").read_text().split('"""')[1].strip() + "\n"]
    sets = [("emulation, 77 runs", [r for r in rows if r["set"] == "emu"], 0.82, 5)]
    for n in (100, 300, 1000):
        sets.append((f"simulation, {n} clients", [r for r in rows if r["set"] == "sim" and r["clients"] == n], 0.80, 5 if n < 300 else 10))
    for title, R, aim, kt in sets:
        if not R:
            continue
        G = collect(R)
        L += [f"### {title} ({len(R)} runs)\n",
              f"| option | not placed after 3 / 5 / 18 / 50 events ; end | wrong placements at the end | FlowBot F1 by own events k 5 | "
              f"strict 95 % at k {kt} (gap to {aim:.2f}; first k) | strict 95 % at the end (exact) | cost per event ms p50 / max |",
              "|---|---|---|---|---|---|---|"]
        for o in ("c", "a", "b2", "b3", "b5"):
            it = G.get((f"hard-{o}", "c2-D3", None))
            if not it:
                continue
            res = own_k(it)
            e = [at(x["scores"], "end") for _, x in it]
            up = " / ".join(mean([at(x["scores"], k).get("unplaced") for _, x in it], 3) for k in (3, 5, 18, 50))
            cost = [c for _, x in it for c in x["cost_ms"]]
            L.append(f"| {o}{' (reference)' if o == 'c' else ''} | {up} ; {mean([s.get('unplaced') for s in e], 3)} | "
                     f"{mean([s.get('wrong') for s in e], 3)} | {'-' if res[5]['F'] is None else f'{res[5][chr(70)]:.2f}'} | "
                     f"{gap(res, 'near', aim, kt)} | {mean([s.get('near') for s in e])} ({mean([s['exact'] for s in e])}) | "
                     f"{np.median(cost):.3f} / {max(cost):.2f} |")
        L.append("")
    return L


def main():
    E, S = load("emu-rows.jsonl"), load("sim-rows.jsonl")
    # NPR rows re-computed after the gscore.smallest fix (2026-11-23) replace those of the main files
    # (sim-rows lines after the first 16 were computed with the fixed code: the run restarted after the fix)
    for R, f, pre in ((E, "emu-npr-rows.jsonl", 0), (S, "sim-npr-rows.jsonl", 0)):
        fix = {x["run"]: x["rows"] for x in load(f)}
        for k, r in enumerate(R):
            if r["run"] in fix:
                r["rows"] = [x for x in r["rows"] if not x["reader"].startswith("NPR")] + fix[r["run"]]
            elif k < pre:
                r["npr_unfixed"] = True
    nf = sum(1 for r in E + S if r.get("npr_unfixed"))
    L = ["# Grouping with the paper measures: FlowBot and strict 95 % leaves (2026-11-23; PROVISIONAL delay settings)\n",
         (HERE / "gscore.py").read_text().split('"""')[1].strip() + "\n", __doc__.split("\n\n", 2)[2].strip() + "\n",
         (HERE / "vote_eval.py").read_text().split('"""')[1].split("\n\n", 1)[1].strip() + "\n",
         "Input: delay matrices from the detector's F1.\n",
         f"NPR rows: fixed smallest-group partition (2026-11-23); runs whose NPR rows are not yet re-computed: {nf} "
         "(their NPR rows count clients twice and are not valid).\n"]
    sets = [("emulation, 77 multi-leaf runs", E, 0.82), ("simulation, 100 clients", [r for r in S if r["clients"] == 100], 0.80),
            ("simulation, 300 clients", [r for r in S if r["clients"] == 300], 0.80)]
    for r in S:
        if r["clients"] >= 1000:
            sets.append((f"simulation, {r['clients']} clients: {r['run']}", [r], 0.80))
    # user 2026-11-23: the new scenario (1,000 clients, 3-4 leaves, ~3 events / min, mostly single-leaf events) is the
    # main result row, first in the report (runs named sim-C-C5-T4-n1000-... and sim-C-C5-T3u-n1000-...)
    main_runs = [r for r in S if "-C5-" in r["run"]]      # sim-C-C5-T4-n1000-..., sim-C-C5-T3u-n1000-...
    for fam in ("T4", "T3u"):
        fr = [r for r in main_runs if f"-C5-{fam}-" in r["run"]]
        if fr:
            sets.insert(0, (f"MAIN RESULT: new scenario C5-{fam}, 1,000 clients", fr, 0.80))
    for title, R, th in sets:
        if not R:
            L.append(f"## {title}: no rows yet\n")
            continue
        G = collect(R)
        L += [f"## {title} ({len(R)} runs; target {th:.2f}{', better 0.90' if 'emulation' in title else ''})\n"]
        kt = 5 if 'emulation' in title or R[0]['clients'] < 300 else 10
        L += main_table(G, th, order(G), kt)
        L.append("")
        L += split_tables(R, th, kt, title)
        L += err_table(R, title)
    # runs at 300 clients and above
    L += ["## Simulation runs at 300 clients and above (topologies)\n",
          "| run | clients | true leaves (sizes) | events | share of events with several leaves hot |", "|---|---|---|---|---|"]
    for r in S:
        if r["clients"] >= 300:
            L.append(f"| {r['run']} | {r['clients']} | {r.get('n_leaves')} ({', '.join(str(v) for v in sorted(r['leaves'].values(), reverse=True))}) | "
                     f"{r['events']} | {r.get('several_share', 0):.2f} |")
    L.append("")
    L += opts_tables()
    for f in ("truthw.md", "diag.md", "cost.md", "cost1000.md"):
        if (OUT / f).exists():
            L += ["", (OUT / f).read_text().replace("\n# ", "\n## ").replace("# ", "## ", 1), ""]
    # synthetic: cost and memory only (user 2026-11-23: not used for accuracy)
    syn = [json.loads(f.read_text()) for f in sorted((HERE / "refine" / "synth3").glob("*.json")) if "-npr-" not in f.name]
    syn += [json.loads(f.read_text()) for f in sorted((HERE / "refine" / "synth4").glob("*.json"))]
    syn = [x for x in syn if x["T"] in (360, 7000)]
    if syn:
        L += ["## Synthetic test: cost and memory only (not used for accuracy, user 2026-11-23)\n",
              "| clients | events | matrix | reader | CPU per event ms p50 | stopped at 1 h CPU (event) | peak memory MB |", "|---|---|---|---|---|---|---|"]
        for x in sorted(syn, key=lambda z: (z["N"], z["T"], z["matrix"], z["reader"])):
            c = [v for row in x["rows"][:1] for v in row["cost_ms"]]
            L.append(f"| {x['N']} | {x['T']} | {x['matrix']} | {x['reader']} | {np.median(c) if c else float('nan'):.2f} | "
                     f"{x['stopped_at'] or 'no'} | {x['peak_rss_mb']:.0f} |")
        L.append("")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "vote.md").write_text("\n".join(L) + "\n")
    print(f"wrote {OUT / 'vote.md'} ({len(L)} lines)")
    import fb_report   # 2026-11-23 format (FlowBot by own events, C5 main result first)
    fb_report.main(OUT.name)


if __name__ == "__main__":
    main()
