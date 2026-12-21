"""C10 report: ../C10-grouping-v2.md and C10/*.csv from C10/rows.jsonl (c10.py read)."""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / "C7"), str(HERE.parent / "C")]
import c7  # noqa: E402
import c7report as R7  # noqa: E402
import creport as CR  # noqa: E402
import grouping_v2 as V2  # noqa: E402

MD = HERE.parent / "C10-grouping-v2.md"
f3, few, fbm, fsum, fcells, FRAG_HEAD = R7.f3, R7.few, R7.fb_end_mean, R7.frag_sum, R7.frag_cells, R7.FRAG_HEAD
V2S = (V2.VAR, V2.SCORE, V2.LEVEL)
FB = (V2.VAR,) + V2.FALLBACK
SENS = (0.4, 0.5, 0.6, 0.7)


def load():
    return [json.loads(x) for x in (HERE / "rows.jsonl").read_text().splitlines() if x.strip()]


def dense(p):
    return p["set"] == "simulation, 300 clients" or (p["set"].startswith("simulation") and p["clients"] >= 1000
                                                     and "C5" not in p["set"])


def blocks(P):
    """[(block title, [(name, predicate)])]: main data sets, then the dense simulation block"""
    S = CR.dsets(P)
    main, dn = [], []
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        (dn if all(dense(p) for p in rs) else main).append((name, pred))
    return [("Main data sets", main), ("Dense simulation sets (stated problem case; not in the main results)", dn)]


def mr(rs, s):
    return R7.merge_rows(rs, "R1", *s)


def q(v, fmt="{:.0f}"):
    return f"{fmt.format(np.median(v))} / {fmt.format(np.percentile(v, 90))}" if v else "-"


def wcsv(name, rows):
    if not rows:
        return
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(HERE / name, "w", newline="") as fh:
        w = csv.DictWriter(fh, keys)
        w.writeheader()
        w.writerows(rows)


def mrow_cells(d):
    return (f"{f3(d['end'])} | {f3(d['mean'])} | {d['frag']['exact']} / {d['frag']['leaves']} | {d['wrong_end']} ({d['merges_end']}) | "
            f"{d['wrong_ev'] / max(1, d['nev']):.3f} | {d['rep_ok']} / {d['rep_n']} | {q(d['rep_ev'])} | {q(d['rep_s'], '{:.1f}')}")


# ---------------------------------------------------------------- Part 1
def part1(P, c1):
    fails = []
    L = ["## Part 1. Check before the rebuild", "",
         f"Grouping v2 = R1 + merge layer (var {V2.VAR}, score {V2.SCORE}, level {V2.LEVEL}, components) + never-marked groups "
         f"reported as outside. Fallback = the same with score {V2.FALLBACK[0]} at {V2.FALLBACK[1]}. Unmerged R1 = the reader's "
         "blocks as in C-grouping-v3.md / C7 (the remainder block counts as a group). Columns as C7 Part 3: wrong merges at the "
         "end = merged groups of >= 2 blocks spanning more true leaves than any of their blocks (of all merged groups); share of "
         "events with >= 1 wrong merge; repaired = leaf-cut splits whose two sides end up in one reported group (of n); repair "
         "time in events and seconds, median / p90. M.",
         "**Pass rule (user):** outside the dense block, v2 has no wrong merge at the end in any data set, and its end F1 is "
         "not below the unmerged R1 by more than 0.005 in any data set.", ""]
    head = ("| data set | runs | setting | end F1 | mean F1 | exact / true leaves | wrong merges at end (of merged) | "
            "events with a wrong merge | repaired / n | repair events med / p90 | repair s med / p90 | pass |")
    for title, sets in blocks(P):
        L += [f"### {title}", "", head, "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for name, pred in sets:
            rs = [p for p in P if pred(p)]
            e, m = fbm([(p, p["readers"]["R1"]) for p in rs])
            fs = fsum([p["readers"]["R1"]["frag"] for p in rs])
            L.append(f"| {name}{few(rs)} | {len(rs)} | unmerged R1 | {f3(e)} | {f3(m)} | {fs['exact']} / {fs['leaves']} | - | - | - | - | - | |")
            c1.append({"block": title, "data set": name, "runs": len(rs), "setting": "unmerged R1", "end_f1": e, "mean_f1": m,
                       "exact": fs["exact"], "leaves": fs["leaves"]})
            for lab, s in (("v2: jac 0.5", V2S), ("fallback: min 0.7", FB)):
                d = mr(rs, s)
                ok = d["wrong_end"] == 0 and d["end"] is not None and d["end"] >= e - 0.005
                if lab.startswith("v2") and not ok and not title.startswith("Dense"):
                    fails.append(name)
                pas = ("PASS" if ok else "**FAIL**") if lab.startswith("v2") and not title.startswith("Dense") else ""
                L.append(f"| {name}{few(rs)} | {len(rs)} | {lab} | {mrow_cells(d)} | {pas} |")
                c1.append({"block": title, "data set": name, "runs": len(rs), "setting": lab, "end_f1": d["end"], "mean_f1": d["mean"],
                           "exact": d["frag"]["exact"], "leaves": d["frag"]["leaves"], "wrong_end": d["wrong_end"],
                           "merges_end": d["merges_end"], "events_wrong": d["wrong_ev"], "events": d["nev"],
                           "repaired": d["rep_ok"], "repair_n": d["rep_n"],
                           "repair_ev_med": np.median(d["rep_ev"]) if d["rep_ev"] else None,
                           "repair_ev_p90": np.percentile(d["rep_ev"], 90) if d["rep_ev"] else None,
                           "repair_s_med": np.median(d["rep_s"]) if d["rep_s"] else None,
                           "repair_s_p90": np.percentile(d["rep_s"], 90) if d["rep_s"] else None, "pass": ok if lab.startswith("v2") else None})
        L.append("")
    return L, fails


# ---------------------------------------------------------------- Part 3
def part3(P, c3a, c3b, c3c, c3d):
    L = ["## Part 3. Grouping tables (grouping v2; replaces the tables of C-grouping-v3.md, which is kept)", "",
         "Detector v3 for emulation; simulation rows with the **frozen detector** (per-row label: every simulation row here is "
         "frozen; re-scored v3 rows will appear as '<set>, detector v3'). Methods: **grouping v2**; **unmerged R1** (remainder "
         "as a group, as before); **R1, remainder outside** (side row: v2's rule 3 without merging); baselines RFC 8382 SBD, "
         "dcSBD, DCW where they have labels (dev 77, held-out 107; B2 window labels read at the same event closes). Columns "
         "as C7 Part 1, at the last event: true leaves (>= 2 clients), found groups (>= 2 clients), exact, split leaves, mixed "
         "groups, clients outside (a client in no found group: a group of one, a pending client, a not-yet-grouped client). "
         "end F1 / mean F1: FlowBot F1 by the leaf's own events, size-weighted; 'mean' averages every own event of each leaf "
         "from its first one (fb_report.own_fb). M.", "",
         "### 3a. Per data set", ""]
    for title, sets in blocks(P):
        L += [f"#### {title}", "", f"| data set | method | runs | end F1 | mean F1 | {FRAG_HEAD} |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for name, pred in sets:
            rs = [p for p in P if pred(p)]
            rows = [("grouping v2", [(p, p["merge"]["R1|" + "|".join(map(str, V2S))]) for p in rs]),
                    ("unmerged R1", [(p, p["readers"]["R1"]) for p in rs]),
                    ("R1, remainder outside", [(p, p["readers"]["R1"]["rem_out"]) for p in rs])]
            for meth, lab in c7.METHODS:
                bs = [p for p in rs if p.get("baselines") and p["baselines"].get(meth)]
                if bs:
                    rows.append((lab, [(p, p["baselines"][meth]) for p in bs]))
            for lab, it in rows:
                e, m = fbm(it)
                s = fsum([x["frag"] for _, x in it])
                L.append(f"| {name}{few([p for p, _ in it])} | {lab} | {len(it)} | {f3(e)} | {f3(m)} | {fcells(s)} |")
                c3a.append({"block": title, "data set": name, "method": lab, "runs": len(it), "end_f1": e, "mean_f1": m, **s})
        L.append("")
    # 3b per queue type / cc
    L += ["### 3b. Emulation by queue type and by congestion controller (grouping v2 / unmerged R1)", "",
          "Queue type = the plan's 'aqm'; congestion controller = topology.yaml 'cc_algo' (mvfst BBRv1 unless Copa). M.", "",
          f"| data set | by | value | runs | v2 end F1 | v2 mean F1 | v2: {FRAG_HEAD} | R1 end F1 | R1 exact | R1 split leaves |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    S = CR.dsets(P)
    for name in ("emulation dev (77)", "emulation held-out (107)", "emulation held-out without teacup",
                 "K6 E2 (hhier, GOP 500 / 2000)", "K6 E3 CoDel (hconc, gsize2)", "K6 E3 fq_codel (hconc, huneven)"):
        rs0 = [p for p in P if S[name](p)]
        for by in ("aqm", "cc"):
            for val in sorted({str(p["meta"][by]) for p in rs0 if p.get("meta")}):
                rs = [p for p in rs0 if p.get("meta") and str(p["meta"][by]) == val]
                it = [(p, p["merge"]["R1|" + "|".join(map(str, V2S))]) for p in rs]
                e, m = fbm(it)
                s = fsum([x["frag"] for _, x in it])
                e1, _ = fbm([(p, p["readers"]["R1"]) for p in rs])
                s1 = fsum([p["readers"]["R1"]["frag"] for p in rs])
                L.append(f"| {name} | {by} | {val} | {len(rs)}{few(rs)} | {f3(e)} | {f3(m)} | {fcells(s)} | {f3(e1)} | {s1['exact']} | {s1['split']} |")
                c3b.append({"data set": name, "by": by, "value": val, "runs": len(rs), "v2_end_f1": e, "v2_mean_f1": m,
                            **{f"v2_{k}": v for k, v in s.items()}, "r1_end_f1": e1, "r1_exact": s1["exact"], "r1_split": s1["split"]})
    L.append("")
    # 3c groups per leaf by event index
    L += ["### 3c. Found units per true leaf after the run's i-th event (grouping v2 / unmerged R1)", "",
          "Units = distinct reported groups holding a leaf's members + one per member outside (1 = the leaf is one group); "
          "summed over true leaves / true leaves, runs reaching i (n). M.", ""]
    for title, sets in blocks(P):
        L += [f"#### {title}", "", "| data set | method | " + " | ".join(f"i={k}" for k in c7.EVSNAP) + " | end |",
              "|---|---|" + "---|" * (len(c7.EVSNAP) + 1)]
        for name, pred in sets:
            rs = [p for p in P if pred(p)]
            for lab, get in (("grouping v2", lambda p: p["merge"]["R1|" + "|".join(map(str, V2S))]["evsnap"]),
                             ("unmerged R1", lambda p: p["readers"]["R1"]["evsnap"])):
                cells = []
                for k in list(c7.EVSNAP) + ["end"]:
                    v = []
                    for p in rs:
                        es = get(p)
                        key = str(p["events"]) if k == "end" else str(k)
                        if key in es and es[key][1]:
                            v.append(es[key])
                    val = sum(a for a, _ in v) / sum(b for _, b in v) if v else None
                    cells.append(f"{val:.2f} ({len(v)})" if v else "-")
                    c3c.append({"block": title, "data set": name, "method": lab, "event i": k, "units per leaf": val, "runs": len(v)})
                L.append(f"| {name}{few(rs)} | {lab} | " + " | ".join(cells) + " |")
        L.append("")
    # 3d wrong merges / repair: see Part 1 (same columns); 3e cost
    L += ["### 3d. Wrong merges and repair time", "", "Per data set in Part 1 (rows 'v2: jac 0.5'); CSV c10-part1.csv. M.", "",
          "### 3e. Cost per event and counters kept", "",
          "Measured (M) with the frozen entry point (grouping_v2.GroupingV2) on every event list, Python, one core per list: "
          "splitting = Reader.add; merge layer = counter update + scores + components + remainder rule. ms per event, median / "
          "max over runs. Counters kept: one block per reader block, one entry (nAB, base) per pair of live blocks (c[A] per "
          "block); at the end and the maximum over the run.", "",
          "| clients | runs | splitting ms | merge ms | sum ms | blocks at end med / max | pair entries max: med / max |",
          "|---|---|---|---|---|---|---|"]
    for lab, lo, hi in (("8-20 (emulation)", 1, 99), ("100", 100, 100), ("300", 300, 300), ("1000", 1000, 1000)):
        rs = [p for p in P if lo <= p["clients"] <= hi]
        if not rs:
            continue
        sp = [p["v2_check"]["split_ms_per_event"] for p in rs]
        mg = [p["v2_check"]["merge_ms_per_event"] for p in rs]
        sm = [a + b for a, b in zip(sp, mg)]
        bl = [p["v2_check"]["blocks_end"] for p in rs]
        pm = [p["v2_check"]["pairs_max"] for p in rs]
        L.append(f"| {lab} | {len(rs)}{few(rs)} | {np.median(sp):.3f} / {max(sp):.3f} | {np.median(mg):.3f} / {max(mg):.3f} | "
                 f"{np.median(sm):.3f} / {max(sm):.3f} | {np.median(bl):.0f} / {max(bl)} | {np.median(pm):.0f} / {max(pm)} |")
        c3d.append({"clients": lab, "runs": len(rs), "split_ms_med": np.median(sp), "split_ms_max": max(sp), "merge_ms_med": np.median(mg),
                    "merge_ms_max": max(mg), "sum_ms_med": np.median(sm), "sum_ms_max": max(sm), "blocks_end_med": np.median(bl),
                    "blocks_end_max": max(bl), "pairs_max_med": np.median(pm), "pairs_max_max": max(pm)})
    L.append("")
    # 3f metric
    from gscore import score
    leaves = {"x": {"x1", "x2", "x3", "x4"}, "y": {"y1", "y2"}}
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    groups = [{"x1", "x2", "x3"}]      # x4 cut off alone; y1, y2 never marked -> not yet grouped
    placed = {"x1", "x2", "x3", "x4"}
    sc, _, _ = score(groups, placed, set(leaf_of), leaf_of, {n: len(m) for n, m in leaves.items()})
    P_, R_, F_ = sc["fb"]["own"]
    L += ["### 3f. How 'not yet grouped' clients and clients outside enter precision and recall", "",
          "Both count the same way ('own' convention, gscore.score / Track, M): every client outside a reported group of >= 2 "
          "(a client cut off alone, a pending client, a not-yet-grouped client of the never-marked remainder) is a group of "
          "its own. It adds 1 to the precision sum (a group of one is pure) and it is a candidate group of its leaf in the "
          "recall, so a leaf whose members are all outside has recall 1 / |leaf|. N = all present clients. Precision = (1/N) "
          "sum over reported groups of the members of the group's most common leaf; recall = (1/N) sum over leaves of the "
          "leaf's members in its most common group; F1 = 2PR / (P + R). Tables score each leaf right after its own events.",
          f"**Worked example** (computed with gscore.score): leaves x = {{x1..x4}}, y = {{y1, y2}}; v2 reports one group "
          "{x1, x2, x3}; x4 was cut off and is alone; y1, y2 were never marked (remainder) and are not yet grouped. N = 6. "
          "Precision: {x1, x2, x3} -> 3; x4 -> 1; y1 -> 1; y2 -> 1; P = 6 / 6 = "
          f"{P_:.3f}. Recall: leaf x -> its most common group {{x1, x2, x3}}: 3; leaf y -> y1 alone (or y2): 1; R = 4 / 6 = "
          f"{R_:.3f}. F1 = {F_:.3f}. Reported as one remainder group {{y1, y2}} (the old rule) leaf y would score 2 and F1 "
          "would rise; that is the case rule 3 removes: a group nobody ever saw congested.", ""]
    return L


# ---------------------------------------------------------------- Part 4
def part4(P, c4):
    S = {"emulation pooled (dev + held-out + K6)": lambda p: not p["set"].startswith("simulation"),
         "simulation pooled, non-dense (100 clients, C5)": lambda p: p["set"].startswith("simulation") and not dense(p),
         "dense simulation pooled (stated problem case)": dense}
    L = ["## Part 4. Sensitivity of the Jaccard level (shown as sensitivity; the level is not re-chosen from it)", "",
         "Grouping v2 with the level changed only. Exact share = exact / true leaves; wrong merges at the end (of merged "
         "groups); median repair time of the repaired leaf-cut splits. M.", "",
         "| data sets | runs | level | end F1 | exact share | wrong merges at end (of merged) | repaired / n | repair events median | repair s median |",
         "|---|---|---|---|---|---|---|---|---|"]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        for x in SENS:
            d = mr(rs, ("a", "jac", x))
            ex = d["frag"]["exact"] / max(1, d["frag"]["leaves"])
            rs_med = f"{np.median(d['rep_s']):.1f}" if d["rep_s"] else "-"
            L.append(f"| {name}{few(rs)} | {len(rs)} | {x} | {f3(d['end'])} | {ex:.3f} | {d['wrong_end']} ({d['merges_end']}) | "
                     f"{d['rep_ok']} / {d['rep_n']} | {np.median(d['rep_ev']) if d['rep_ev'] else '-'} | "
                     f"{rs_med} |")
            c4.append({"data sets": name, "runs": len(rs), "level": x, "end_f1": d["end"], "mean_f1": d["mean"], "exact_share": ex,
                       "exact": d["frag"]["exact"], "leaves": d["frag"]["leaves"], "wrong_end": d["wrong_end"], "merges_end": d["merges_end"],
                       "repaired": d["rep_ok"], "repair_n": d["rep_n"],
                       "repair_ev_median": np.median(d["rep_ev"]) if d["rep_ev"] else None,
                       "repair_s_median": np.median(d["rep_s"]) if d["rep_s"] else None})
    L.append("")
    return L


# ---------------------------------------------------------------- Part 5
def part5(P, c5):
    S = CR.dsets(P)
    key = "R1|" + "|".join(map(str, V2S))
    L = ["## Part 5. What the merge step does not fix (for the Limitations section)", ""]
    # (1) FQ-CoDel
    L += ["### 5.1 FQ-CoDel: pieces of one leaf never reach the level", "",
          "Split leaves at the end under grouping v2 (a true leaf in >= 2 reported groups), by queue type; for the split "
          "leaves, the best Jaccard bound between two blocks of that leaf at the end (pairs whose blocks both have that leaf "
          "as their main leaf; no pair = the pieces were never marked together). M.", "",
          "| data set | queue type | runs | true leaves | split leaves (v2) | split leaves (unmerged R1) | split v2 leaves: best same-leaf bound med / max (n with a pair) |",
          "|---|---|---|---|---|---|---|"]
    for name in ("emulation dev (77)", "emulation held-out (107)", "K6 E3 fq_codel (hconc, huneven)"):
        rs0 = [p for p in P if S[name](p)]
        for aqm in sorted({p["meta"]["aqm"] for p in rs0 if p.get("meta")}):
            rs = [p for p in rs0 if p.get("meta") and p["meta"]["aqm"] == aqm]
            nl = sv = sr = 0
            best = []
            for p in rs:
                m = p["merge"][key]
                fin = [set(g) for g in m["final"]]
                gof = {c: j for j, g in enumerate(fin) if len(g) >= 2 for c in g}
                pairs = p["merge"].get("R1|a|counters", {}).get("pairs", [])
                for n, mem in p["leaf_members"].items():
                    if len(mem) < 2:
                        continue
                    nl += 1
                    if len({gof[c] for c in mem if c in gof}) >= 2:
                        sv += 1
                        b = [pp[1] for pp in pairs if pp[5] == n]
                        best.append(max(b) if b else None)
                sr += p["readers"]["R1"]["frag"]["split"]
            bb = [b for b in best if b is not None]
            L.append(f"| {name} | {aqm} | {len(rs)}{few(rs)} | {nl} | {sv} | {sr} | "
                     f"{(f'{np.median(bb):.3f} / {max(bb):.3f}' if bb else '-')} ({len(bb)} of {len(best)}) |")
            c5.append({"item": "fq_codel", "data set": name, "aqm": aqm, "runs": len(rs), "leaves": nl, "split_v2": sv, "split_r1": sr,
                       "best_bound_med": np.median(bb) if bb else None, "best_bound_max": max(bb) if bb else None, "with_pair": len(bb)})
    L.append("")
    # (2) always together
    L += ["### 5.2 Links that are always congested together", "",
          "Pairs of true leaves whose congestion by the plan always comes together: every window on an egress of one leaf's "
          "path (its leaf egress or an egress above it) overlaps a window on the other leaf's path, both ways, +-0.5 s "
          "(leaves with >= 1 window). Such a pair cannot be told apart by co-occurrence; counted: pairs, runs, "
          "and pairs whose two leaves end in one reported v2 group (a mixed group by the truth). M.", "",
          "Two truths side by side: the plan's windows and GT1 standing-queue episodes (GT1: emulation and simulation runs with "
          "truth/gt1.csv). Also the closest pair per run: the largest min(share of A's episodes overlapping B's, share of B's "
          "overlapping A's) over leaf pairs (median / max over runs).", "",
          "| data set | truth | runs | runs with such a pair | pairs | leaves involved | pairs in one v2 group at the end | closest pair share med / max |",
          "|---|---|---|---|---|---|---|---|"]
    for title, sets in blocks(P):
        for name, pred in sets:
            for src in ("plan", "gt1"):
                rs = [p for p in P if pred(p) and p.get("meta") and src in p["meta"]["together"]]
                if not rs:
                    continue
                pr = [(p, a, b) for p in rs for a, b, *_ in p["meta"]["together"][src]]

                def joined(groups, p, a, b):
                    A, B = set(p["leaf_members"][a]), set(p["leaf_members"][b])
                    return any(g & A and g & B for g in groups)
                jv = sum(1 for p, a, b in pr if joined([set(g) for g in p["merge"][key]["final"] if len(g) >= 2], p, a, b))
                lv = {(p["run"], x) for p, a, b in pr for x in (a, b)}
                bs = [p["meta"]["best_share"][src] for p in rs]
                L.append(f"| {name}{few(rs)} | {src} | {len(rs)} | {len({p['run'] for p, _, _ in pr})} | {len(pr)} | {len(lv)} | {jv} | "
                         f"{np.median(bs):.2f} / {max(bs):.2f} |")
                c5.append({"item": "together", "data set": name, "truth": src, "runs": len(rs),
                           "runs_with": len({p['run'] for p, _, _ in pr}), "pairs": len(pr), "leaves": len(lv), "merged_v2": jv,
                           "closest_share_med": float(np.median(bs)), "closest_share_max": max(bs)})
    tot = sum(r["pairs"] for r in c5 if r["item"] == "together")
    L += ["", f"**Result (M): {tot} leaf pairs are always congested together in the data sets read here, by either truth.** "
          "The limitation is a property of the method (blocks marked in exactly the same events cannot be told apart by "
          "co-occurrence), not one measured in these runs; the closest pairs (max over runs) reach 0.91-0.93 in emulation dev / "
          "held-out, 0.95 in simulation 100 clients and 0.94-0.96 in the dense sets; C5 stays below 0.30.", ""]
    # (3) dense
    L += ["### 5.3 The dense sets", "", "Grouping v2 in the dense block (Part 1 / Part 3a; M):", "",
          f"| data set | runs | end F1 v2 / R1 | exact / true leaves v2 / R1 | split leaves v2 / R1 | clients outside v2 / R1 |", "|---|---|---|---|---|---|"]
    for name, pred in blocks(P)[1][1]:
        rs = [p for p in P if pred(p)]
        d = mr(rs, V2S)
        e1 = fbm([(p, p["readers"]["R1"]) for p in rs])[0]
        s1 = fsum([p["readers"]["R1"]["frag"] for p in rs])
        L.append(f"| {name}{few(rs)} | {len(rs)} | {f3(d['end'])} / {f3(e1)} | {d['frag']['exact']} / {s1['exact']} of {s1['leaves']} | "
                 f"{d['frag']['split']} / {s1['split']} | {d['frag']['outside']} / {s1['outside']} |")
        c5.append({"item": "dense", "data set": name, "runs": len(rs), "v2_end_f1": d["end"], "r1_end_f1": e1, "v2_exact": d["frag"]["exact"],
                   "r1_exact": s1["exact"], "leaves": s1["leaves"], "v2_split": d["frag"]["split"], "r1_split": s1["split"]})
    L += ["", "C8 / C9 showed why (M there): in these sets episodes of different links start 0.48 s (300 clients) and 0.75-0.83 s "
          "(1,000 clients) apart at the median, below or near the event rule's 0.5 s quiet time, so one event mixes links.", ""]
    # (4) single clients cut and never marked again
    L += ["### 5.4 Single clients cut and never marked again", "",
          "Clients that were on either side of a cut and are never marked in any event after their last cut (so no later "
          "event can bring them back); of them, those alone at the end (a block of one or pending: outside every group in v2 "
          "too, since the merge layer only joins blocks that are marked together). M.", "",
          "| data set | runs | clients | cut and never marked again | of them alone at the end |", "|---|---|---|---|---|"]
    for title, sets in blocks(P):
        for name, pred in sets:
            rs = [p for p in P if pred(p)]
            cn = [x for p in rs for x in p["readers"]["R1"]["cut_never_marked"]]
            L.append(f"| {name}{few(rs)} | {len(rs)} | {sum(p['clients'] for p in rs)} | {len(cn)} | {sum(1 for x in cn if x[2])} |")
            c5.append({"item": "cut_never_marked", "data set": name, "runs": len(rs), "clients": sum(p["clients"] for p in rs),
                       "cut_never_marked": len(cn), "alone_end": sum(1 for x in cn if x[2])})
    L.append("")
    return L


def main():
    P = [p for p in load() if "error" not in p]
    runs = Counter(p["set"] for p in P)
    c1, c3a, c3b, c3c, c3d, c4, c5 = [], [], [], [], [], [], []
    l1, fails = part1(P, c1)
    chk = sum(p["v2_check"]["ownsnap_equal"] and p["v2_check"]["final_equal"] for p in P)
    first = ("**Pass rule: PASSED. Grouping v2 = Jaccard at 0.5** (no data set outside the dense block has a wrong merge at "
             "the end or an end F1 more than 0.005 below unmerged R1)." if not fails else
             f"**Pass rule: FAILED in {', '.join(fails)}. Continuing with the fallback (min at 0.7).**")
    L = ["# C10: grouping v2 (user note 2026-11-27)", "", first, "",
         "Re-reading of existing event lists only (no new runs; run folders read only). Data sets: " +
         ", ".join(f"{k}: {v}" for k, v in sorted(runs.items())) +
         ". Emulation with **detector v3**, simulation with the **frozen detector** (labelled per row). Setting frozen in "
         "GROUPING-V2.md; one entry point `grouping_v2.py`. The tables come from c7._read (R1 + the merge settings); the entry "
         f"point was run on every list next to it and gives identical output: {chk} / {len(P)} lists with equal per-own-event "
         "scores and equal final groups (M). Compute: 6 cores, < 10 GB (G: parent 2.3 GB, 6 workers), 70 s wall for the read.",
         "", "Marks: M measured, G guess, P proposal. **(FEW RUNS)** = fewer than 3 runs. No threshold or level was chosen here.",
         "Dense simulation sets (C2 L10 300 clients; C3 / C4 1,000 clients) are in every table in their own block.", ""]
    L += l1
    L += part3(P, c3a, c3b, c3c, c3d)
    L += part4(P, c4)
    L += part5(P, c5)
    L += ["## Notes", "",
          "- Run lists: smoke runs of the simulation session (`simulation/runs/stageC-test-quic/`, e.g. `quic-T6/sim-C-T6-*`) are "
          "excluded by folder name in both lists (`evwin.EXCLUDE_DIRS`, applied in `sim_runs()` and `sim_runs_v3()`; a "
          "`rescore-v3/sim-C-T6-*` folder is skipped too). Before this, the frozen list held two such runs "
          "(`stageC-test-quic/quic-T/sim-C-T-T{3u,4}-n40-pfifo-r1`); neither was in any build row or table.",
          "- The frozen run list now also follows the lookup rule (quiclab, then `/mnt/sbddisk/quiclab`): the 4 C2 L10 and 6 C5 "
          "runs moved to the external disk had lost their run folder path (no plan / GT1 metadata in a re-read); all 46 are "
          "found again (22 on the external disk).",
          "- Carried onsets as null in rescore-v3 files: checked once when the first re-scored C1 L10 run exists (TODO).",
          "- Files: new grouping_v2.py, GROUPING-V2.md, C10/c10.py, C10/c10report.py, C10/rows.jsonl, C10/*.csv, this file; "
          "changed C7/c7.py (rem_merge option, merge-group units by event, final groups, cut-never-marked list; defaults "
          "unchanged), npr-2026-11-17/incr/nprc/evwin.py (smoke-run exclusion, external lookup in sim_runs), paper-vs-code.md "
          "(grouping part). C-grouping-v3.md kept unchanged. Nothing committed.", ""]
    MD.write_text("\n".join(L) + "\n")
    for n, r in (("c10-part1-check.csv", c1), ("c10-part3a-tables.csv", c3a), ("c10-part3b-aqm-cc.csv", c3b),
                 ("c10-part3c-units.csv", c3c), ("c10-part3e-cost.csv", c3d), ("c10-part4-sensitivity.csv", c4),
                 ("c10-part5-limits.csv", c5)):
        wcsv(n, r)
    print(MD, len(L), "lines; fails:", fails)


if __name__ == "__main__":
    main()
