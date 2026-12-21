"""C9 report: ../C9-deferred-split.md and C9/*.csv from C9/rows.jsonl (c9.py read)."""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "C7"), str(HERE.parent / "C")]
import c9  # noqa: E402
import c7  # noqa: E402
import c7report as R7  # noqa: E402
import creport as CR  # noqa: E402

MD = HERE.parent / "C9-deferred-split.md"
f3, few, fb_end_mean, frag_sum, frag_cells, FRAG_HEAD = R7.f3, R7.few, R7.fb_end_mean, R7.frag_sum, R7.frag_cells, R7.FRAG_HEAD


def load():
    return [json.loads(x) for x in c9.OUT.read_text().splitlines() if x.strip()]


def variants(base, pols=c9.POLICIES):
    return [base] + [c9.dname(base, w, p) for w in c9.WAITS for p in pols]


def q(v, fmt="{:.0f}"):
    return f"{fmt.format(np.median(v))} / {fmt.format(np.percentile(v, 90))}" if v else "-"


DENSE = {"dense simulation: 300 clients": lambda p: p["set"] == "simulation, 300 clients",
         "dense simulation: 1000 clients, C3 / C4 / uneven (not C5)":
             lambda p: p["set"].startswith("simulation") and p["clients"] >= 1000 and "C5" not in p["set"]}


# ---------------------------------------------------------------- Part 1
def first_sep(splits, times):
    """leaf pair -> (first applied event index, applied time) of a correct split separating them"""
    out = {}
    for sp in splits:
        if not sp["correct"]:
            continue
        for a in sp["leaves_A"]:
            for b in sp["leaves_B"]:
                k = tuple(sorted((a, b)))
                if k not in out:
                    out[k] = (sp["ev"], sp["t_applied"])
    return out


def part1(P, S, c_main, c_cost, c_late, c_snap):
    L = ["## Part 1. Deferred split", "",
         "Reader variants (C9/defer.py; P = proposal): the hard cut of a block that fails the miss-side tolerance waits. "
         "Clients of its unmarked side marked in a later event inside the wait count as marked (late marks). When the wait "
         "ends, the event is applied with the updated sides: no cut if the block now passes the miss-side tolerance, else "
         "the hard cut with the updated sides. Waits: **T = 1 / 2 / 5 s** (ends at the first event starting more than T after "
         "the close, or at the run end) and **next** (ends after the next event, whatever its start). No value chosen.", "",
         "Details (P; my choice = **absorb**, one alternative = **count**):",
         "1. *Another event touching the block while its cut waits.* absorb: its marks of the block's members are used only "
         "by the waiting cut (late marks); the event is not read for that block (no tolerance test, no counters, no second "
         "cut). count: the event is also read for the block as usual; a second would-be hard cut joins the waiting one.",
         "2. *Counters of the waiting event.* Both: updated when the wait ends, with the updated marks (if a cut follows they "
         "are reset anyway, as before). Alternative 'at once with the close-time marks' not run.",
         "3. *Does the late mark also count for the later event?* absorb: no (one congestion episode read as one event). "
         "count: yes.",
         "Only the hard cut waits; deviation cuts and R2's alone cut act at once. A wait whose block is split by another "
         "rule meanwhile (possible under count) is dropped and counted. Waits still open at the last event are not applied "
         "(the run ended before T; counted). The partition is scored at each event close as before, so a waiting cut is not "
         "yet visible.", "",
         "Columns as C7 Part 1 (found group = >= 2 clients; single clients outside). Main tables show the unchanged reader "
         "and **absorb**; **count** is in c9-part1.csv and in the absorb / count comparison below. M.", ""]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"### {name}{few(rs)}", "", f"| reader | runs | end F1 | mean F1 | {FRAG_HEAD} |", "|---|---|---|---|---|---|---|---|---|---|"]
        for b in ("R1", "R2"):
            for r in variants(b):
                it = [(p, p["readers"][r]) for p in rs]
                e, m = fb_end_mean(it)
                s = frag_sum([x["frag"] for _, x in it])
                c_main.append({"data set": name, "reader": r, "runs": len(rs), "end_f1": e, "mean_f1": m, **s})
                if r.endswith("count"):
                    continue
                L.append(f"| {r} | {len(rs)} | {f3(e)} | {f3(m)} | {frag_cells(s)} |")
        L.append("")
    # absorb vs count
    L += ["### absorb vs count (end F1 absorb / count; exact absorb / count; split leaves absorb / count)", "",
          "| data set | reader | " + " | ".join(f"T{w if w == 'next' else int(w)}" for w in c9.WAITS) + " |",
          "|---|---|" + "---|" * len(c9.WAITS)]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        for b in ("R1", "R2"):
            cells = []
            for w in c9.WAITS:
                xs = []
                for pol in c9.POLICIES:
                    it = [(p, p["readers"][c9.dname(b, w, pol)]) for p in rs]
                    xs.append((fb_end_mean(it)[0], frag_sum([x["frag"] for _, x in it])))
                cells.append(f"{f3(xs[0][0])} / {f3(xs[1][0])}; {xs[0][1]['exact']} / {xs[1][1]['exact']}; "
                             f"{xs[0][1]['split']} / {xs[1][1]['split']}")
            L.append(f"| {name}{few(rs)} | {b} | " + " | ".join(cells) + " |")
    L.append("")
    # Part 2a
    L += ["### Part 1, C7 Part 2a table: splits that cut a true leaf, by cause (unchanged reader and absorb)", "",
          "Classes as C7 Part 2a, taken at the cut's **own** event (the event that started the wait); for a deferred hard "
          "cut a client marked late counts as marked. 'marked again within 1 / 2 / 5 s' is measured from that event's close "
          "(clients still unmarked after the wait). Count policy in c9-part2a.csv.", ""]
    saved = R7.READERS
    try:
        R7.READERS = tuple(r for b in ("R1", "R2") for r in variants(b))
        rows2a = []
        part2a = R7.part2a(P, S, rows2a)
        keep = [x for x in part2a[part2a.index("") + 1:] if not ("|count |" in x)]
        L += [x for x in keep if not x.startswith("## ") and not x.startswith("Every cut") and not x.startswith("- deviating")
              and not x.startswith("Counter cuts") and not x.startswith("Simulation runs without")]
        c_main_2a = rows2a
    finally:
        R7.READERS = saved
    # Part 2b ii
    L += ["### Part 1, C7 Part 2b (ii): units per true leaf after the run's i-th event (all events)", "",
          "Units = distinct blocks holding a leaf's placed members + one per member not placed; summed over true leaves / "
          "true leaves (runs reaching i). Unchanged reader and absorb; count in c9-part2b.csv.", ""]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"#### {name}{few(rs)}", "", "| reader | " + " | ".join(f"i={k}" for k in c7.EVSNAP) + " | end |",
              "|---|" + "---|" * (len(c7.EVSNAP) + 1)]
        for b in ("R1", "R2"):
            for r in variants(b):
                cells = []
                for k in list(c7.EVSNAP) + ["end"]:
                    v = []
                    for p in rs:
                        es = p["readers"][r]["evsnap"]
                        key = str(p["events"]) if k == "end" else str(k)
                        if key in es and es[key][1]:
                            v.append(es[key])
                    val = sum(a for a, _ in v) / sum(b_ for _, b_ in v) if v else None
                    cells.append(f"{val:.2f} ({len(v)})" if v else "-")
                    c_snap.append({"data set": name, "reader": r, "event i": k, "units per leaf": val, "runs": len(v)})
                if not r.endswith("count"):
                    L.append(f"| {r} | " + " | ".join(cells) + " |")
        L.append("")
    # cost of waiting
    L += ["### Cost of waiting", "",
          "Per data set and reader variant, against the unchanged reader of the same runs (M):",
          "- waits: hard cuts that waited; of them **cut** (still failing the tolerance at the end of the wait) / **no cut** "
          "(passed with the late marks) / dropped (block split meanwhile) / open at the run end;",
          "- correct splits (no true leaf on both sides), unchanged / variant;",
          "- leaf pairs separated: a pair of true leaves is separated by the first correct split with one leaf on each "
          "side. Lost = separated by the unchanged reader, never by the variant; later = separated later (delay in events "
          "(applied event index) and seconds (applied time; a deferred cut applies at close + T, or at the next event's "
          "close), median / p90); earlier = separated earlier by the variant; also time from the run start to the first "
          "correct split of each leaf pair (median / p90 over pairs, seconds; applied time);",
          "- cost: reader time per event (ms, Python, single core, median / max over runs); kept while a cut waits: the two "
          "sides (client sets) and the late-mark list per waiting cut; max waiting cuts at once and max clients held.", ""]
    for name, pred in list(S.items()) + list(DENSE.items()):
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"#### {name}{few(rs)}", "",
              "| reader | waits: cut / no cut / dropped / open | wait s med / p90 | correct splits base / variant | leaf pairs "
              "(base) | lost | later: n, events med / p90, s med / p90 | earlier | first correct split from start s, base med / p90 "
              "-> variant med / p90 | ms per event base -> variant (med / max) | max waits / max held clients |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for b in ("R1", "R2"):
            for r in variants(b)[1:]:
                wc = Counter()
                wsec, cb, cv, npairs, lost, later, earlier = [], 0, 0, 0, 0, [], 0
                tb, tv, msb, msv, mw, mh = [], [], [], [], 0, 0
                for p in rs:
                    xb, xv = p["readers"][b], p["readers"][r]
                    d = xv["defer"]
                    for oj, aj, cut, sec in d["resolved"]:
                        wc["cut" if cut else "no cut"] += 1
                        wsec.append(sec)
                    wc["dropped"] += d["dropped"]
                    wc["open"] += d["open_end"]
                    mw, mh = max(mw, d["max_waits"]), max(mh, d["max_held"])
                    cb += sum(s["correct"] for s in xb["splits"])
                    cv += sum(s["correct"] for s in xv["splits"])
                    fb_, fv_ = first_sep(xb["splits"], None), first_sep(xv["splits"], None)
                    t_start = p["event_times"][0][0] if p["event_times"] else 0.0
                    for k, (ib, tb_) in fb_.items():
                        npairs += 1
                        tb.append(tb_ - t_start)
                        if k not in fv_:
                            lost += 1
                            continue
                        iv, tv_ = fv_[k]
                        tv.append(tv_ - t_start)
                        if tv_ > tb_ + 1e-9:
                            later.append((iv - ib, tv_ - tb_))
                        elif tv_ < tb_ - 1e-9:
                            earlier += 1
                    msb.append(xb["reader_ms_per_event"])
                    msv.append(xv["reader_ms_per_event"])
                row = {"data set": name, "reader": r, "runs": len(rs), "waits_cut": wc["cut"], "waits_nocut": wc["no cut"],
                       "waits_dropped": wc["dropped"], "waits_open": wc["open"],
                       "wait_s_med": np.median(wsec) if wsec else None, "wait_s_p90": np.percentile(wsec, 90) if wsec else None,
                       "correct_base": cb, "correct_variant": cv, "leaf_pairs": npairs, "lost": lost, "later": len(later),
                       "later_ev_med": np.median([a for a, _ in later]) if later else None,
                       "later_ev_p90": np.percentile([a for a, _ in later], 90) if later else None,
                       "later_s_med": np.median([b_ for _, b_ in later]) if later else None,
                       "later_s_p90": np.percentile([b_ for _, b_ in later], 90) if later else None, "earlier": earlier,
                       "first_base_s_med": np.median(tb) if tb else None, "first_variant_s_med": np.median(tv) if tv else None,
                       "first_base_s_p90": np.percentile(tb, 90) if tb else None,
                       "first_variant_s_p90": np.percentile(tv, 90) if tv else None,
                       "ms_base_med": np.median(msb), "ms_variant_med": np.median(msv), "ms_variant_max": max(msv),
                       "max_waits": mw, "max_held": mh}
                c_cost.append(row)
                L.append(f"| {r} | {wc['cut']} / {wc['no cut']} / {wc['dropped']} / {wc['open']} | {q(wsec, '{:.2f}')} | {cb} / {cv} | "
                         f"{npairs} | {lost} | {len(later)}, {q([a for a, _ in later])}, {q([b_ for _, b_ in later], '{:.1f}')} | "
                         f"{earlier} | {q(tb, '{:.1f}')} -> {q(tv, '{:.1f}')} | {np.median(msb):.3f} -> {np.median(msv):.3f} / "
                         f"{max(msv):.3f} | {mw} / {mh} |")
        L.append("")
    # late marks vs plan
    L += ["### Late marks against the plan truth", "",
          "Every late mark (client of a waiting cut's unmarked side, marked in a later event inside the wait), with the plan "
          "windows on the client's hops (+-0.5 s, the C8 rule) (M): **same episode** = one window overlaps both the cut's "
          "event and the later event; **same link, new episode** = no window spans both, but a hop with a window at the later "
          "event also had one at the cut's event; **other link** = the hops with a window at the later event had none at the "
          "cut's event (the mark belongs to another link's episode); **no window** = no window on its hops at the later event "
          "(a false alarm by the plan). Absorb policy (count has the same late marks up to dropped waits; CSV).", ""]
    for name, pred in list(S.items()) + list(DENSE.items()):
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"#### {name}{few(rs)}", "", "| reader | late marks | same episode | same link, new episode | other link | no window |",
              "|---|---|---|---|---|---|"]
        for b in ("R1", "R2"):
            for r in variants(b)[1:]:
                cnt, n = Counter(), 0
                for p in rs:
                    d = p["readers"][r]["defer"]
                    n += d["late_n"]
                    cnt.update(d["late_plan"] or {})
                c_late.append({"data set": name, "reader": r, "runs": len(rs), "late_marks": n, **cnt})
                if r.endswith("count"):
                    continue
                cells = [f"{cnt[k]} ({cnt[k] / n:.2f})" if n else "0" for k in
                         ("same episode", "same link, new episode", "other link", "no window")]
                L.append(f"| {r} | {n} | " + " | ".join(cells) + " |")
        L.append("")
    return L, c_main_2a


# ---------------------------------------------------------------- Part 2 / 3 merge tables
def mrow(rs, r, v, s, x):
    d = R7.merge_rows(rs, r, v, s, x)
    d["chain"] = sum(p["merge"][f"{r}|{v}|{s}|{x}"].get("chain_end", 0) for p in rs)
    return d


MHEAD = (f"| reader | var | score | level | end F1 | mean F1 | {FRAG_HEAD} | wrong merges at end (of merged) | "
         "events with a wrong merge | leaf-cut splits repaired / n | repair events med / p90 | repair s med / p90 | "
         "merged groups only through chaining (end) |")
MSEP = "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"


def mline(r, v, s, x, d):
    return (f"| {r} | {v} | {s} | {x} | {f3(d['end'])} | {f3(d['mean'])} | {frag_cells(d['frag'])} | {d['wrong_end']} "
            f"({d['merges_end']}) | {d['wrong_ev'] / max(1, d['nev']):.3f} | {d['rep_ok']} / {d['rep_n']} | {R7.q2(d['rep_ev'])} | "
            f"{R7.q2s(d['rep_s'])} | {d['chain']} |")


def mcsv(name, rs, r, v, s, x, d):
    return {"data set": name, "reader": r, "var": v, "sym": s, "level": x, "runs": len(rs), "end_f1": d["end"],
            "mean_f1": d["mean"], **d["frag"], "wrong_end": d["wrong_end"], "merges_end": d["merges_end"],
            "events_wrong": d["wrong_ev"], "events": d["nev"], "repair_n": d["rep_n"], "repaired": d["rep_ok"],
            "repair_ev_med": np.median(d["rep_ev"]) if d["rep_ev"] else None,
            "repair_ev_p90": np.percentile(d["rep_ev"], 90) if d["rep_ev"] else None,
            "repair_s_med": np.median(d["rep_s"]) if d["rep_s"] else None,
            "repair_s_p90": np.percentile(d["rep_s"], 90) if d["rep_s"] else None, "chain_only_end": d["chain"]}


def part2(P, S, c2):
    first = {}
    for x in c9.LEVELS:
        first[x] = next(n for n in range(1, 200) if c7.LB(n, n) >= x)
    L = ["## Part 2. Merge score per data set: min and jac, levels 0.5 / 0.6 / 0.7 / 0.8 / 0.9", "",
         "Unchanged readers R1 / R2, C7 Part 3 definitions (variant a: counting from the split; b: inherited history; "
         "**min** = min(L(A->B), L(B->A)); **jac** = 95 % lower bound of nAB / (nA + nB - nAB); merged groups = connected "
         "components of 'score >= level'). Columns as C7 Part 3 plus the merged groups at the end that exist only through "
         "chaining (Part 4.2). The min rows at 0.5 / 0.7 / 0.8 / 0.9 equal C7's (same code, M: checked on 7 lists).", "",
         "**First number of shared events at which each score can reach the level** (M, c7.LB): both scores are largest "
         "when the two blocks were marked only together (nAB = nA = nB = n); then min = L(n, n) and jac = L(n, n + n - n) "
         "= L(n, n) = 0.05^(1/n), so both reach a level at the same n: " +
         ", ".join(f"{x}: n = {first[x]} ({c7.LB(first[x], first[x]):.3f})" for x in c9.LEVELS) +
         ". With any unshared event jac is below min (nAB / (nA + nB - nAB) <= min(nAB / nA, nAB / nB)), so jac needs more "
         "shared events, e.g. nA = nAB + 1, nB = nAB: " +
         ", ".join(f"{x}: min n = {next(n for n in range(1, 400) if min(c7.LB(n, n + 1), c7.LB(n, n)) >= x)}, jac n = "
                   f"{next(n for n in range(1, 400) if c7.LB(n, n + 1) >= x)}" for x in c9.LEVELS) +
         " (jac and min coincide here since nA + nB - nAB = nA; they differ once both blocks have unshared events, e.g. "
         "nA = nB = nAB + 1: " +
         ", ".join(f"{x}: min {next(n for n in range(1, 400) if c7.LB(n, n + 1) >= x)}, jac "
                   f"{next(n for n in range(1, 400) if c7.LB(n, n + 2) >= x)}" for x in c9.LEVELS) + ").", ""]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"### {name}{few(rs)}", "", MHEAD, MSEP]
        for r in ("R1", "R2"):
            x0 = [(p, p["readers"][r]) for p in rs]
            e, m = fb_end_mean(x0)
            L.append(f"| {r} | unmerged | - | - | {f3(e)} | {f3(m)} | {frag_cells(frag_sum([y['frag'] for _, y in x0]))} | - | - | - | - | - | - |")
            for s in c7.SYMS:
                for v in c7.VARS:
                    for x in c9.LEVELS:
                        d = mrow(rs, r, v, s, x)
                        c2.append(mcsv(name, rs, r, v, s, x, d))
                        L.append(mline(r, v, s, x, d))
        L.append("")
    return L


def part3(P, S, c3):
    L = ["## Part 3. Deferred split followed by the merge layer", "",
         "Variant (a), score min at 0.7 and jac at 0.5 only (to keep the table small; no decision implied). Unchanged reader "
         "rows first. Policy absorb in the tables; count in c9-part3.csv. M.", ""]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"### {name}{few(rs)}", "", MHEAD, MSEP]
        for b in ("R1", "R2"):
            for r in variants(b):
                for v, s, x in c9.PART3:
                    d = mrow(rs, r, v, s, x)
                    c3.append(mcsv(name, rs, r, v, s, x, d))
                    if not r.endswith("count"):
                        L.append(mline(r, v, s, x, d))
        L.append("")
    L += ["### Do R1 and R2 still differ? (end F1 R1 / R2; runs where the final merged partitions differ / runs)", "",
          "| data set | setting | unchanged | " + " | ".join(f"T{w if w == 'next' else int(w)} absorb" for w in c9.WAITS) + " |",
          "|---|---|---|" + "---|" * len(c9.WAITS)]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        for v, s, x in c9.PART3:
            cells = []
            for w in [None] + list(c9.WAITS):
                r1 = "R1" if w is None else c9.dname("R1", w, "absorb")
                r2 = "R2" if w is None else c9.dname("R2", w, "absorb")
                a, b_ = R7.merge_rows(rs, r1, v, s, x), R7.merge_rows(rs, r2, v, s, x)
                nd = sum(1 for p in rs if p["merge"][f"{r1}|{v}|{s}|{x}"]["frag"] != p["merge"][f"{r2}|{v}|{s}|{x}"]["frag"])
                cells.append(f"{f3(a['end'])} / {f3(b_['end'])}; {nd} / {len(rs)}")
            L.append(f"| {name}{few(rs)} | {v} {s} {x} | " + " | ".join(cells) + " |")
    L += ["", "(Runs 'differ' = the Part 1 columns of the final merged partitions differ; a coarse test, M.)", ""]
    return L


# ---------------------------------------------------------------- Part 4
def part4(P, S, c4):
    L = ["## Part 4. Short questions", "", "### 4.1 Remainder block reported as 'not yet grouped'", "",
         "Variant scoring (M): at every event, a block none of whose members was marked so far is reported as outside "
         "(its clients are singletons in the 'own' convention), instead of as a group. Unchanged reader otherwise. "
         "Emulation sets only.", "",
         f"| data set | reader | runs with a remainder at the end | scoring | end F1 | mean F1 | {FRAG_HEAD} |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, pred in S.items():
        if name.startswith("simulation"):
            continue
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        for r in ("R1", "R2"):
            nrem = sum(1 for p in rs if p["readers"][r]["remainder"])
            for lab, key in (("as a group (C7)", None), ("as outside", "rem_out")):
                it = [(p, p["readers"][r] if key is None else p["readers"][r][key]) for p in rs]
                e, m = fb_end_mean(it)
                s = frag_sum([x["frag"] for _, x in it])
                c4.append({"data set": name, "reader": r, "scoring": lab, "runs": len(rs), "runs_with_remainder": nrem,
                           "end_f1": e, "mean_f1": m, **s})
                L.append(f"| {name}{few(rs)} | {r} | {nrem} | {lab} | {f3(e)} | {f3(m)} | {frag_cells(s)} |")
    L += ["", "### 4.2 Chaining", "",
          "**Yes** (M, code): every merge table in C7 and C9 builds merged groups as connected components of the graph "
          "'score >= level' over the blocks (c7.components, union-find); no table uses cliques or another rule. Merged "
          "groups at the end that exist only through chaining = components of >= 3 blocks in which some pair of blocks has "
          "score below the level. R1 / R2 below: chaining-only groups / merged groups (>= 2 blocks) at the end, summed over "
          "runs.", "",
          "| data set | reader | var | score | " + " | ".join(f"level {x}" for x in c9.LEVELS) + " |",
          "|---|---|---|---|" + "---|" * len(c9.LEVELS)]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        for r in ("R1", "R2"):
            for v in c7.VARS:
                for s in c7.SYMS:
                    cells = []
                    for x in c9.LEVELS:
                        ks = [p["merge"][f"{r}|{v}|{s}|{x}"] for p in rs]
                        ch, mg = sum(k.get("chain_end", 0) for k in ks), sum(k["merges_end"] for k in ks)
                        cells.append(f"{ch} / {mg}")
                    L.append(f"| {name}{few(rs)} | {r} | {v} | {s} | " + " | ".join(cells) + " |")
    L.append("")
    return L


def main():
    P = [p for p in load() if "error" not in p]
    S = CR.dsets(P)
    runs = Counter(p["set"] for p in P)
    c1, c1c, c1l, c1s, c2, c3, c4 = [], [], [], [], [], [], []
    L = ["# C9: deferred split against late alarms, merge score per data set (user note 2026-11-27)", "",
         "Re-reading of existing event lists only (no new runs; run folders read only). Data sets as C7: " +
         ", ".join(f"{k}: {v}" for k, v in sorted(runs.items())) +
         ". Emulation events with **detector v3**, simulation events with the **frozen detector**. Readers R1 (v1) and R2 "
         "(v1 + alone counter), tolerance 0.05, level 95 %. Definitions of C7 Part 1 (found group = >= 2 clients; single "
         "clients outside). Code: C9/defer.py (reader variant), C9/c9.py (read), C9/c9report.py (this file); C/readers.py "
         "and C7/c7.py got hooks only (identical output, checked). Compute: 6 cores, < 10 GB (G: 6 workers of < 1.5 GB), 75 s "
         "wall per read.", "",
         "Marks: everything in the tables is measured (M) unless marked P (proposal, waits for the user) or G (guess). "
         "**(FEW RUNS)** = fewer than 3 runs in that cell. No threshold, level or waiting time was chosen.", ""]
    l1, c2a = part1(P, S, c1, c1c, c1l, c1s)
    L += l1
    L += part2(P, S, c2)
    L += part3(P, S, c3)
    L += part4(P, S, c4)
    L += ["## Notes and limits", "",
          "- The deferred reader changes only when a hard cut happens and with which sides; it never sees future events "
          "beyond its wait (causal with a delay of T or one event).",
          "- 'Late' is measured from the cut event's close to the later event's **start**, as in C8 item 5.",
          "- Waits open at the last event are not applied (column 'open'); the end partition then still holds that block.",
          "- Split-level C7 Part 2a classes for deferred cuts use the cut's own event (GT1 window of that event), with late "
          "marks counted as marked; repair (Parts 2 / 3) is timed from the event at which the cut was applied.",
          "- Files changed: C/readers.py (Reader.add split into _event / _block / _hard / _pending; identical partitions, "
          "cut logs and C6 cover on 60 lists x 3 modes, test_readers.py 30 / 30), C7/c7.py (_read hooks: reader factory, "
          "merge settings, remainder scoring, deferred cut origin, chaining count, leaf sides of each split; C7 output "
          "identical on 7 lists). New: C9/defer.py, C9/c9.py, C9/c9report.py, C9/rows.jsonl, C9/*.csv, this file. Nothing "
          "committed.", ""]
    MD.write_text("\n".join(L) + "\n")
    for n, r in (("c9-part1.csv", c1), ("c9-part2a.csv", c2a), ("c9-part2b.csv", c1s), ("c9-wait-cost.csv", c1c),
                 ("c9-late-plan.csv", c1l), ("c9-part2-merge.csv", c2), ("c9-part3.csv", c3), ("c9-part4-remainder.csv", c4)):
        R7.HERE_SAVE = R7.HERE
        R7.HERE = HERE
        try:
            R7.wcsv(n, r)
        finally:
            R7.HERE = R7.HERE_SAVE
    print(MD, len(L), "lines")


if __name__ == "__main__":
    main()
