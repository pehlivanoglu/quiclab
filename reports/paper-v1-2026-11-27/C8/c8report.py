"""C8 report: ../C8-overlap.md and C8/*.csv from C8/rows.jsonl (c8.py read)."""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "C7"), str(HERE.parent / "C")]
import c8  # noqa: E402
import c7  # noqa: E402
import c7report as R7  # noqa: E402
import creport as CR  # noqa: E402

MD = HERE.parent / "C8-overlap.md"
SRC = (("plan", 0.0), ("plan", 0.5), ("gt1", 0.0), ("gt1", 0.5))
f3 = R7.f3
few = R7.few


def load():
    return [json.loads(x) for x in c8.OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]


def det(rs):
    return "detector v3" if rs[0]["detector"] == "v3" else "frozen detector"


def pc(v, qs=(10, 50, 90), fmt="{:.2f}"):
    return " / ".join(fmt.format(np.percentile(v, q)) for q in qs) if len(v) else "-"


def subtrees(ls, cl):
    return any(not (cl[a] <= cl[b] or cl[b] <= cl[a]) for i, a in enumerate(ls) for b in ls[i + 1:])


def cl_of(p):
    return {e["hop"]: frozenset(e["clients"]) for e in p["egress"]}


def item1(P, S, out):
    L = ["## 1. Overlap of true congested links inside each detected event", "",
         "For every detected event: the true links congested inside its window [t0 - tol, close + tol] (plan = planned "
         "stimulus windows; GT1 = standing-queue episodes; links = the plan's egress hops). Shares of events with 0 / 1 / 2 / "
         ">= 3 congested links; 'different subtrees' = >= 2 congested links of which two are not nested (neither holds the "
         "other's clients); 'clean' = >= 1 link and all nested (one link plus links above it). Event window = close - t0 "
         "(the event rule: quiet time 0.5 s, at most 1.5 s). Onset gap = time between the starts of consecutive true episodes "
         "on different links (all windows / episodes of the run, sorted by start). All M.", "",
         "| data set | detector | runs | events | truth, tol | 0 / 1 / 2 / >= 3 links | different subtrees | clean | links per event mean / p90 | "
         "event window s p50 / p90 | onset gap s p10 / p50 / p90 |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        win = [e["close"] - e["t0"] for p in rs for e in p["ev"]]
        for src, tol in SRC:
            key = f"{src}{tol}"
            evs = [(p, e) for p in rs for e in p["ev"] if e[key] is not None]
            if not evs:
                L.append(f"| {name}{few(rs)} | {det(rs)} | {len(rs)} | - | {src}, {tol} | no {src} truth | - | - | - | - | - |")
                continue
            n = np.array([len(e[key]) for _, e in evs])
            st = np.mean([subtrees(e[key], cl_of(p)) for p, e in evs])
            cln = np.mean([len(e[key]) >= 1 and not subtrees(e[key], cl_of(p)) for p, e in evs])
            gaps = [g for p in rs for g in p["gaps"][src]]
            nr = len({p["run"] for p, _ in evs})
            sh = " / ".join(f"{np.mean(n == k):.3f}" for k in (0, 1, 2)) + f" / {np.mean(n >= 3):.3f}"
            L.append(f"| {name}{few(rs)} | {det(rs)} | {nr} | {len(evs)} | {src}, {tol} | {sh} | {st:.3f} | {cln:.3f} | "
                     f"{n.mean():.1f} / {np.percentile(n, 90):.0f} | {pc(win, (50, 90))} | {pc(gaps)} |")
            out.append({"data set": name, "detector": det(rs), "runs": nr, "events": len(evs), "truth": src, "tol": tol,
                        **{f"share_{k}": float(np.mean(n == k)) for k in (0, 1, 2)}, "share_3plus": float(np.mean(n >= 3)),
                        "different_subtrees": float(st), "clean": float(cln), "links_mean": float(n.mean()),
                        "window_p50": float(np.percentile(win, 50)), "window_p90": float(np.percentile(win, 90)),
                        **({f"gap_p{q}": float(np.percentile(gaps, q)) for q in (10, 50, 90)} if gaps else {})})
    L.append("")
    return L


def rate(p):
    mins = p["duration_s"] / 60
    nl = len(p["leaves"])
    return p["events"] / mins, p["events"] / nl / mins, np.mean([v / mins for v in p["own_events"].values()])


def item2(P, S, out):
    L = ["## 2. Event rate", "",
         "Events per minute (run duration); events per leaf per minute = events / leaves / minute; own events per leaf per "
         "minute = events in which the leaf's own link is congested (plan, the scorer's own-event rule) / minute, mean over "
         "leaves. Median (min - max) over runs. M.", "",
         "| data set | detector | runs | clients | leaves | events per minute | events per leaf per minute | own events per leaf per minute |",
         "|---|---|---|---|---|---|---|---|"]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        r = np.array([rate(p) for p in rs])
        cells = [f"{np.median(r[:, j]):.2f} ({r[:, j].min():.2f} - {r[:, j].max():.2f})" for j in range(3)]
        L.append(f"| {name}{few(rs)} | {det(rs)} | {len(rs)} | {np.median([p['clients'] for p in rs]):.0f} | "
                 f"{np.median([len(p['leaves']) for p in rs]):.0f} | " + " | ".join(cells) + " |")
        out.append({"data set": name, "runs": len(rs), **{k: float(np.median(r[:, j])) for j, k in enumerate(("ev_min", "ev_leaf_min", "own_leaf_min"))}})
    L.append("")
    return L


def top1(P, key, which, ks=("5", "end")):
    """C6 a-part 'top-1 = nearest upper link' (creport.c6_table rule) for groups with a true upper link."""
    acc = {k: [0, 0] for k in ks}
    for p in P:
        c6 = p["out"][key][which]
        eg = [e for e in p["egress"] if e["shaped"]]
        minimal = [frozenset(e["clients"]) for e in eg if not any(set(f["clients"]) < set(e["clients"]) for f in eg)]
        uppers = [frozenset(e["clients"]) for e in eg if sum(1 for m in minimal if m < set(e["clients"])) >= 2]
        internal = any(t in p["run"] for t in ("hhier", "hdepth", "huneven"))
        if not uppers and not internal:
            continue
        leaf_of = {c: m for m in minimal for c in m}
        groups = {g: set(m) for g, m in c6["groups"].items()}

        def leaf_g(g):
            cnt = defaultdict(int)
            for c in groups.get(g, ()):
                if c in leaf_of:
                    cnt[leaf_of[c]] += 1
            return max(cnt, key=cnt.get) if cnt else None
        under = {u: frozenset(m for m in minimal if m <= u) for u in uppers}
        for g, sn in c6["snap"].items():
            lf = leaf_g(g)
            if lf is None:
                continue
            anc = sorted([u for u in uppers if lf <= u], key=len)
            if not anc:
                continue
            for k in ks:
                if k not in sn:
                    continue
                top = [t for t in sn[k]["top"] if len(frozenset(leaf_g(x) for x in t[3]) - {None}) >= 2]
                acc[k][0] += 1
                acc[k][1] += bool(top) and frozenset(leaf_g(x) for x in top[0][3]) - {None} == under[anc[0]]
    return {k: (v[1] / v[0] if v[0] else None, v[0]) for k, v in acc.items()}


def score_block(rs, key):
    o = [(p, p["out"][key]) for p in rs if key in p["out"]]
    if not o:
        return None
    e, _m = R7.fb_end_mean([(p, x) for p, x in o])
    fr = R7.frag_sum([x["frag"] for _, x in o])
    res = {"runs": len(o), "clean_events": sum(x["clean_events"] for _, x in o), "events": sum(p["events"] for p, _ in o),
           "end": e, "exact": fr["exact"], "leaves": fr["leaves"], "split": fr["split"], "lv": {}}
    for x in c7.LEVELS:
        k = f"R1|a|min|{x}"
        it = [(p, y["merge"][k]) for p, y in o]
        me, _ = R7.fb_end_mean(it)
        rep = [t for _, y in it for t in y["repair"]]
        res["lv"][x] = {"end": me, "exact": sum(y["frag"]["exact"] for _, y in it), "wrong": sum(y["wrong_end"] for _, y in it),
                        "rep_ok": sum(1 for t in rep if t[3] == "ok"), "rep_n": sum(1 for t in rep if t[3] != "gone")}
    pp = [p for p, _ in o]
    res["c6"] = top1(pp, key, "c6")
    res["c6tol"] = top1(pp, key, "c6tol")
    return res


def fmt_t(t, k):
    v, n = t.get(k, (None, 0))
    return f"{f3(v)} ({n})"


def item3(P, S, out):
    L = ["## 3. Re-scored with clean events only (DIAGNOSIS: the events are selected with the ground truth; not a method)", "",
         "The reader's splitting sees every event (unchanged). Only the merge counters (C7 Part 3, variant (a) = counts from "
         "the split, score min, levels 0.5 / 0.7 / 0.8 / 0.9) and the upper-group covering of both C7 Part 4 definitions "
         "(strict C6 cover; tolerant u(n) cover) are fed with the clean events. The merged output is still scored after every "
         "event. Clean = plan truth, tol 0.5 s (main) or GT1 truth, tol 0.5 s (side; not for 300 clients). Columns: events "
         "used / all; R1 unmerged end F1, exact / true leaves (unchanged by construction); per level end F1, exact, wrong "
         "merges at the end, leaf-cut splits repaired / n; C6 top-1 = nearest upper link after 5 covering events and at the "
         "end (groups with a true upper link, n), strict and tolerant. All M.", ""]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"### {name}{few(rs)} ({det(rs)})", "",
              "| events used | events used / all | R1 end F1 | exact / leaves | " + " | ".join(f"merge {x}: F1, exact, wrong, repaired" for x in c7.LEVELS)
              + " | C6 strict top-1 after 5 / end | C6 tolerant top-1 after 5 / end |",
              "|---|---|---|---|" + "---|" * len(c7.LEVELS) + "---|---|"]
        for key, lab in (("all", "all events"), ("plan", "clean (plan)"), ("gt1", "clean (GT1)")):
            b = score_block(rs, key)
            if b is None:
                L.append(f"| {lab} | no truth | - | - | " + " | ".join("-" for _ in c7.LEVELS) + " | - | - |")
                continue
            fewc = " **(FEW RUNS)**" if b["runs"] < 3 else ""
            cells = [f"{f3(v['end'])}, {v['exact']}, {v['wrong']}, {v['rep_ok']} / {v['rep_n']}" for v in b["lv"].values()]
            L.append(f"| {lab}{fewc} | {b['clean_events']} / {b['events']} ({b['clean_events'] / max(1, b['events']):.3f}) | {f3(b['end'])} | "
                     f"{b['exact']} / {b['leaves']} | " + " | ".join(cells) +
                     f" | {fmt_t(b['c6'], '5')} / {fmt_t(b['c6'], 'end')} | {fmt_t(b['c6tol'], '5')} / {fmt_t(b['c6tol'], 'end')} |")
            for x, v in b["lv"].items():
                out.append({"data set": name, "events": lab, "used": b["clean_events"], "all": b["events"], "level": x,
                            "r1_end_f1": b["end"], "exact": b["exact"], "leaves": b["leaves"], "merge_end_f1": v["end"],
                            "merge_exact": v["exact"], "wrong": v["wrong"], "repaired": v["rep_ok"], "repair_n": v["rep_n"],
                            "c6_top1_5": b["c6"]["5"][0], "c6_top1_end": b["c6"]["end"][0],
                            "c6tol_top1_5": b["c6tol"]["5"][0], "c6tol_top1_end": b["c6tol"]["end"][0]})
        L.append("")
    return L


def item4(P, out):
    sims = [p for p in P if p["set"].startswith("simulation")]
    L = ["## 4. Densest vs sparsest third of the simulation runs (all events, C7 results; no truth used to select)", "",
         f"{len(sims)} simulation runs ranked by events per minute (main) and, side by side, by events per leaf per minute; "
         "thirds by rank. Columns as item 3 (all events), plus the share of clean events (plan, tol 0.5) and the client "
         "counts in the third. M.", ""]
    for j, lab in ((0, "events per minute"), (1, "events per leaf per minute")):
        srt = sorted(sims, key=lambda p: rate(p)[j])
        k = len(srt) // 3
        parts = (("sparsest third", srt[:k]), ("middle third", srt[k:len(srt) - k]), ("densest third", srt[len(srt) - k:]))
        L += [f"### ranked by {lab}", "",
              "| third | runs | clients (runs) | rate range | clean share | R1 end F1 | exact / leaves | split leaves | merge 0.7: F1, exact, wrong, repaired | "
              "C6 strict top-1 end | C6 tolerant top-1 end |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for nm, rs in parts:
            b = score_block(rs, "all")
            sizes = defaultdict(int)
            for p in rs:
                sizes[p["clients"]] += 1
            rr = [rate(p)[j] for p in rs]
            cl = np.mean([bool(e["plan0.5"]) and not subtrees(e["plan0.5"], cl_of(p)) for p in rs for e in p["ev"]])
            v = b["lv"][0.7]
            L.append(f"| {nm} | {len(rs)} | " + ", ".join(f"{s} ({n})" for s, n in sorted(sizes.items())) +
                     f" | {min(rr):.2f} - {max(rr):.2f} | {cl:.3f} | {f3(b['end'])} | {b['exact']} / {b['leaves']} | {b['split']} | "
                     f"{f3(v['end'])}, {v['exact']}, {v['wrong']}, {v['rep_ok']} / {v['rep_n']} | {fmt_t(b['c6'], 'end')} | {fmt_t(b['c6tol'], 'end')} |")
            out.append({"ranking": lab, "third": nm, "runs": len(rs), "rate_min": min(rr), "rate_max": max(rr), "clean": float(cl),
                        "r1_end_f1": b["end"], "exact": b["exact"], "leaves": b["leaves"], "split": b["split"],
                        "m07_end_f1": v["end"], "m07_exact": v["exact"], "m07_wrong": v["wrong"],
                        "c6_top1_end": b["c6"]["end"][0], "c6tol_top1_end": b["c6tol"]["end"][0],
                        "sizes": dict(sizes)})
        L.append("")
    return L


def item5(P, S, out):
    L = ["## 5. Clients cut because their leaf mates missed (C7 Part 2a class 'mates missed', R1)", "",
         "Case = (split, leaf, cut client) with the client marked, its judged mates on the other side unmarked, and GT1 showing "
         "a standing queue on the shared leaf link. Per data set: cases, distinct events; congested links in those events (plan, "
         "tol 0.5: mean, share >= 2, share in different subtrees); the leaf link's GT1 queue in the event (max queueing delay "
         "q_max ms of the overlapping episodes, median / p90; drops median) next to the same for **whole-leaf alarms** (events "
         "in which every judged member of a leaf (>= 2) was marked); the missed mates: marked in a later event starting within "
         "1 / 2 / 5 s after the close, never; and the leaf's members whose alarm was already on (NA, not judged) in that event. "
         "Data sets without GT1 (300 clients) have no cases by construction. All M.", "",
         "| data set | cases | events | links mean / >= 2 / subtrees | q_max ms median / p90 (cases) | q_max ms median / p90 (whole-leaf) | "
         "drops median cases / whole-leaf | links mean whole-leaf | missed mates | late within 1 / 2 / 5 s | never marked again | leaf members already on (NA) / leaf members |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        cs = [(p, c) for p in rs for c in p["out"]["all"].get("mates_missed", [])]
        wh = [w for p in rs for w in p["whole"] if w["q"] is not None]
        if not cs:
            L.append(f"| {name}{few(rs)} | 0 | - | - | - | " + (pc([w['q'][0] for w in wh], (50, 90), '{:.0f}') if wh else '-') + " | - | - | - | - | - | - |")
            continue
        evn = len({(p["run"], c["ev"]) for p, c in cs})
        lk = np.array([c["links_plan"] for _, c in cs])
        sub = np.mean([c["subtrees_plan"] for _, c in cs])
        q = [c["q"][0] for _, c in cs if c["q"]]
        dr = [c["q"][1] for _, c in cs if c["q"]]
        lat = [x for _, c in cs for x in c["mates_late_s"]]
        lt = " / ".join(str(sum(1 for x in lat if x is not None and x <= t)) for t in c7.LATE_S)
        nv = sum(1 for x in lat if x is None)
        na = sum(c["leaf_na"] for _, c in cs)
        lsz = sum(c["leaf_size"] for _, c in cs)
        L.append(f"| {name}{few(rs)} | {len(cs)} | {evn} | {lk.mean():.1f} / {np.mean(lk >= 2):.3f} / {sub:.3f} | "
                 f"{pc(q, (50, 90), '{:.0f}')} | {pc([w['q'][0] for w in wh], (50, 90), '{:.0f}')} | "
                 f"{np.median(dr) if dr else '-'} / {np.median([w['q'][1] for w in wh]) if wh else '-'} | "
                 f"{np.mean([w['links_plan'] for w in wh]):.1f} | {len(lat)} | {lt} | {nv} | {na} / {lsz} |")
        out.append({"data set": name, "cases": len(cs), "events": evn, "links_mean": float(lk.mean()), "links_2plus": float(np.mean(lk >= 2)),
                    "subtrees": float(sub), "q_med_cases": float(np.median(q)) if q else None,
                    "q_med_whole": float(np.median([w["q"][0] for w in wh])) if wh else None,
                    "mates": len(lat), **{f"late<={t}": sum(1 for x in lat if x is not None and x <= t) for t in c7.LATE_S},
                    "never": nv, "na": na, "leaf_members": lsz})
    L.append("")
    return L


def wcsv(name, rows):
    if not rows:
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(HERE / name, "w", newline="") as fh:
        w = csv.DictWriter(fh, keys)
        w.writeheader()
        w.writerows(rows)


def main():
    P = load()
    S = {k: v for k, v in CR.dsets(P).items() if k.startswith("simulation") or k.startswith("emulation held-out")}
    S["simulation, all 1000-client runs"] = lambda p: p["set"].startswith("simulation") and p["clients"] == 1000
    o1, o2, o3, o4, o5 = [], [], [], [], []
    L = ["# C8: do overlapping congestion events explain the simulation results? (user note 2026-11-27)", "",
         c8.__doc__.strip().split("\n\n", 1)[1], "",
         f"Runs: {len(P)} ({sum(1 for p in P if p['set'].startswith('sim'))} simulation, frozen detector; "
         f"{sum(1 for p in P if not p['set'].startswith('sim'))} emulation held-out, detector v3). Reader R1. Code: C8/c8.py, "
         "C8/c8report.py (C7/c7.py got an optional event mask; with no mask its output is unchanged). Compute: 6 cores, "
         "~9 GB peak, ~2 min wall. Everything measured (M) unless marked; **(FEW RUNS)** = fewer than 3 runs. No threshold or "
         "level chosen.", ""]
    L += item1(P, S, o1)
    L += item2(P, S, o2)
    L += item3(P, S, o3)
    L += item4(P, o4)
    L += item5(P, S, o5)
    L += notes(P)
    MD.write_text("\n".join(L) + "\n")
    for n, r in (("c8-overlap.csv", o1), ("c8-rate.csv", o2), ("c8-clean-rescore.csv", o3), ("c8-thirds.csv", o4), ("c8-mates-missed.csv", o5)):
        wcsv(n, r)
    print(MD, len(L))


def notes(P):
    """true upper links per set and how often the plan congests them (M)."""
    L = ["## 6. Notes", "",
         "### Upper links in the truth (measured from the plans; affects C6 / C7 Part 4 and item 3)", "",
         "True upper link = a shaped egress holding >= 2 true leaves (the C6 rule). Events with an upper link = events whose "
         "plan-congested links (tol 0.5) include one; non-root = an upper link that does not hold every client.", "",
         "| data set | runs | upper links per run: root / non-root | events with an upper link (share) | of these clean | events with a non-root upper link |",
         "|---|---|---|---|---|---|"]
    S = {k: v for k, v in CR.dsets(P).items() if k.startswith("simulation") or k == "emulation held-out (107)"}
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        nr = nn = eu = ec = enr = ne = 0
        for p in rs:
            cl = cl_of(p)
            leafsets = [set(v) for v in p["leaf_members"].values()]
            allc = set().union(*leafsets)
            up = {h for e, h in ((e, e["hop"]) for e in p["egress"]) if e["shaped"] and sum(1 for l in leafsets if l < cl[h]) >= 2}
            nr += sum(1 for h in up if allc <= cl[h])
            nn += sum(1 for h in up if not allc <= cl[h])
            for e in p["ev"]:
                ne += 1
                ls = e["plan0.5"]
                if any(h in up for h in ls):
                    eu += 1
                    ec += not subtrees(ls, cl)
                    enr += any(h in up and not allc <= cl[h] for h in ls)
        L.append(f"| {name}{few(rs)} | {len(rs)} | {nr / len(rs):.1f} / {nn / len(rs):.1f} | {eu} ({eu / max(1, ne):.3f}) | {ec} | {enr} |")
    L += ["", "In every simulation run the only true upper link is the root r1->r2 (all clients); the C5 plans never congest it "
          "(T3u / T3u-sparse / T4: 0 events), so 'top-1 = nearest upper link' (= all leaves together) has no event to learn from "
          "there, with or without clean events. In C1-C4 the root is congested, but mostly together with leaf links of other "
          "subtrees. (M)", "",
          "- Clean events keep the splitting unchanged by construction (only counters and covering are masked): the unmerged "
          "R1 columns are identical in all three rows of item 3.",
          "- GT1 q_max in the simulation runs sits near 41-42 ms in most episodes (both case and whole-leaf columns): it does "
          "not separate the cases; the drop counts do. (M)",
          "- Files: new C8/c8.py, C8/c8report.py, C8/rows.jsonl, C8/*.csv, this file; C7/c7.py got an optional event mask "
          "(mask=None: output unchanged). Nothing committed; run folders read only.", ""]
    return L
