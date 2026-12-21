"""C7 report: ../C7-merge-fragmentation.md and C7/*.csv from C7/rows.jsonl (c7.py read)."""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "C")]
import c7  # noqa: E402
import creport as CR  # noqa: E402
import fb_report as FB  # noqa: E402

MD = HERE.parent / "C7-merge-fragmentation.md"
READERS = ("R1", "R2", "R3")
BASE = c7.METHODS


def load():
    return [json.loads(x) for x in c7.OUT.read_text().splitlines() if x.strip()]


def few(rs):
    return " **(FEW RUNS)**" if len({r["run"] for r in rs}) < 3 else ""


def f3(v):
    return "-" if v is None or v != v else f"{v:.3f}"


def fb_end_mean(it):
    """it: [(p, x)] with x['ownsnap']; size-weighted FlowBot F1 by own events (fb_report.own_fb): end, mean."""
    fb = FB.own_fb(it)
    return (fb.get("end") or (None, None, None))[2], (fb.get("mean") or (None, None, None))[2]


def frag_sum(fs):
    keys = ("leaves", "groups", "exact", "split", "mixed", "outside", "clients")
    return {k: sum(f[k] for f in fs) for k in keys}


def frag_cells(s):
    return (f"{s['leaves']} | {s['groups']} | {s['exact']} | {s['split']} | {s['mixed']} | "
            f"{s['outside']} ({s['outside'] / s['clients']:.3f})" if s["clients"] else "-")


FRAG_HEAD = "true leaves | found groups | exact | split leaves | mixed groups | clients outside (share)"


def scen(run):
    r = re.sub(r"^HO-[^-]+-", "", run)
    r = re.sub(r"-r\d+(\.a\d+)?$", "", r)
    return r


# ---------------------------------------------------------------- Part 1
def part1(P, S, csvrows):
    L = ["## Part 1. Fragmentation columns, every method", "",
         "Definitions (same for every method, measured at the last event of the run, M):",
         "- **true leaf**: a leaf of the plan's tree with >= 2 clients (leaves of one client are not counted);",
         "- **found group**: a reported group of >= 2 clients. Readers: a block of >= 2 clients (the never-alarmed remainder "
         "block counts, Part 5.3). Baselines: clients sharing a label of the latest ended window with >= 2 clients;",
         "- **exact**: a true leaf equal to one found group (strict exact, gscore);",
         "- **split leaf**: a true leaf whose members lie in >= 2 found groups (members outside every group do not make a split);",
         "- **mixed group**: a found group holding members of >= 2 true leaves;",
         "- **client outside**: a client in no found group (a block of one, a pending client, a baseline client alone in its label);",
         "- end F1 / mean F1: FlowBot F1 by the leaf's own events, size-weighted (fb_report.own_fb: 'end' = each leaf's last "
         "own event, 'mean' = all own events), own convention; as in C-grouping-v3.md.",
         "Baselines are read at the same (detector v3) event closes as the readers; they have labels for dev 77 and held-out "
         "only (no labels for K6 and simulation: '-').", ""]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"### {name}{few(rs)}", "", f"| method | runs | end F1 | mean F1 | {FRAG_HEAD} |", "|---|---|---|---|---|---|---|---|---|---|"]
        for r in READERS:
            it = [(p, p["readers"][r]) for p in rs]
            e, m = fb_end_mean(it)
            s = frag_sum([x["frag"] for _, x in it])
            L.append(f"| {r} | {len(rs)} | {f3(e)} | {f3(m)} | {frag_cells(s)} |")
            csvrows.append({"data set": name, "method": r, "runs": len(rs), "end_f1": e, "mean_f1": m, **s})
        for meth, lab in BASE:
            bs = [p for p in rs if p.get("baselines")]
            if not bs:
                L.append(f"| {lab} | 0 | - | - | - | - | - | - | - | - |")
                continue
            it = [(p, p["baselines"][meth]) for p in bs]
            e, m = fb_end_mean(it)
            s = frag_sum([x["frag"] for _, x in it])
            L.append(f"| {lab} | {len(bs)}{few(bs)} | {f3(e)} | {f3(m)} | {frag_cells(s)} |")
            csvrows.append({"data set": name, "method": lab, "runs": len(bs), "end_f1": e, "mean_f1": m, **s})
        L.append("")
    return L


# ---------------------------------------------------------------- Part 2
RULE = {"hard": "block split by an event (hard cut)", "dev-miss": "miss-side counter", "dev-fa": "false-alarm-side counter",
        "alone": "alone mark (R2 counter)"}


def part2a(P, S, csvrows):
    L = ["## Part 2a. Splits that cut a true leaf: rule and ground truth", "",
         "Every cut of the reader is one split with two sides: hard cut = marked side / unmarked side of the block (its "
         "unjudged members become pending); counter cuts = the clients cut out / the rest of the block. A split **cuts a "
         "true leaf** when members of that leaf are on both sides. For each such (split, leaf) the **deviating clients** are "
         "the leaf's members on the side cut out (hard cut: the side with fewer of the leaf's members, ties the marked side); "
         "their ground truth at the split event (GT1 standing-queue episodes on the client's hops from 0.5 s before the "
         "event start to 0.5 s after its close, the C-report rule) is (M):",
         "- deviating client **marked**: queue on a hop of its own (not shared by the whole leaf) = *real queue on its own path*; "
         "else queue on the shared leaf link = *mates missed*; else *false alarm*;",
         "- deviating client **unmarked**: queue on the shared leaf link = *missed alarm* (of this client); else queue on a "
         "mate's own hop = *mates: real queue on their own path*; else *mates: false alarm*. *Late*: the unmarked client is "
         "marked in a later event starting within 1 / 2 / 5 s after this event's close (shown apart; no cut-off chosen).",
         "Counter cuts act on a count over many events; the GT here is that of the event that triggered the cut (FLAG).",
         "Simulation runs without truth/gt1.csv: 'no GT1'.", ""]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"### {name}{few(rs)}", "",
              "| reader | rule | splits | correct splits (no leaf on both sides) | splits cutting a leaf | deviating clients | "
              "real queue own path | mates missed | false alarm | missed alarm | mates: own-path queue | mates: false alarm | "
              "no GT1 | unmarked deviating: marked again within 1 / 2 / 5 s |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in READERS:
            sp = [s for p in rs for s in p["readers"][r]["splits"]]
            for kind in ("hard", "dev-miss", "dev-fa", "alone"):
                ks = [s for s in sp if s["kind"] == kind]
                if not ks:
                    continue
                gt = [g for s in ks for g in s["gt"]]
                c = Counter(g["class"] for g in gt)
                um = [g for g in gt if not g["marked"] and g["judged"]]
                late = " / ".join(str(sum(1 for g in um if g["late_s"] is not None and g["late_s"] <= x)) for x in c7.LATE_S)
                cells = [c.get(k, 0) for k in ("real queue on its own path", "mates missed (queue on the shared leaf link)", "false alarm",
                                                 "missed alarm (queue on the shared leaf link)", "mates: real queue on their own path",
                                                 "mates: false alarm", "no GT1")]
                L.append(f"| {r} | {RULE[kind]} | {len(ks)} | {sum(s['correct'] for s in ks)} | {sum(1 for s in ks if s['leaf_cut'])} | "
                         f"{len(gt)} | " + " | ".join(map(str, cells)) + f" | {late} (of {len(um)}) |")
                csvrows.append({"data set": name, "reader": r, "rule": kind, "splits": len(ks), "correct": sum(s["correct"] for s in ks),
                                "leaf_cut": sum(1 for s in ks if s["leaf_cut"]), "deviating": len(gt), **dict(c),
                                **{f"late<={x}s": sum(1 for g in um if g["late_s"] is not None and g["late_s"] <= x) for x in c7.LATE_S},
                                "unmarked_judged": len(um)})
        L.append("")
    return L


KS = (1, 2, 3, 5, 10, 20, 50, 100, 200, 400)


def part2b(P, S, csvrows):
    L = ["## Part 2b. Found groups per true leaf as the events go on", "",
         "Units per true leaf = distinct reader blocks (any size) holding its placed members + one per member not placed "
         "(1 = the leaf is in one block). (i) Right after the leaf's k-th own event: mean / p90 over the leaves that reach k "
         "(n leaves). (ii) After the run's i-th event (all events): units summed over all true leaves / true leaves. M.", ""]
    S2 = dict(S)
    S2["llong runs (emulation, dev + held-out)"] = lambda p: "llong" in p["run"] and p["set"].startswith("emulation")
    for name, pred in S2.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"### {name}{few(rs)}", "", "(i) by own events k: mean / p90 (n leaves)", "",
              "| reader | " + " | ".join(f"k={k}" for k in KS) + " |", "|---|" + "---|" * len(KS)]
        for r in READERS:
            cells = []
            for k in KS:
                v = [u for p in rs for n, us in p["readers"][r]["units"].items() for kk, u, _i in us if kk == k]
                cells.append(f"{np.mean(v):.2f} / {np.percentile(v, 90):.0f} ({len(v)})" if v else "-")
                csvrows.append({"data set": name, "reader": r, "axis": "own k", "x": k, "mean": np.mean(v) if v else None,
                                "p90": np.percentile(v, 90) if v else None, "n": len(v)})
            L.append(f"| {r} | " + " | ".join(cells) + " |")
        L += ["", "(ii) by event index i (runs reaching i)", "", "| reader | " + " | ".join(f"i={k}" for k in c7.EVSNAP) + " | end |",
              "|---|" + "---|" * (len(c7.EVSNAP) + 1)]
        for r in READERS:
            cells = []
            for k in list(c7.EVSNAP) + ["end"]:
                v = []
                for p in rs:
                    es = p["readers"][r]["evsnap"]
                    key = str(p["events"]) if k == "end" else str(k)
                    if key in es and es[key][1]:
                        v.append(es[key])
                if v:
                    cells.append(f"{sum(a for a, _ in v) / sum(b for _, b in v):.2f} ({len(v)})")
                else:
                    cells.append("-")
                csvrows.append({"data set": name, "reader": r, "axis": "event i", "x": k,
                                "mean": sum(a for a, _ in v) / sum(b for _, b in v) if v else None, "n": len(v)})
            L.append(f"| {r} | " + " | ".join(cells) + " |")
        L.append("")
    return L


# ---------------------------------------------------------------- Part 3
def q2(v):
    return f"{np.median(v):.0f} / {np.percentile(v, 90):.0f}" if v else "-"


def q2s(v):
    return f"{np.median(v):.1f} / {np.percentile(v, 90):.1f}" if v else "-"


def merge_rows(rs, r, v, s, x):
    key = f"{r}|{v}|{s}|{x}"
    it = [(p, p["merge"][key]) for p in rs]
    e, m = fb_end_mean(it)
    fs = frag_sum([y["frag"] for _, y in it])
    rep = [t for _, y in it for t in y["repair"]]
    ok = [t for t in rep if t[3] == "ok"]
    gone = sum(1 for t in rep if t[3] == "gone")
    cb = [t for _, y in it for t in y["correct_back"]]
    wrong_end = sum(y["wrong_end"] for _, y in it)
    merges_end = sum(y["merges_end"] for _, y in it)
    wev = sum(y["wrong_events"] for _, y in it)
    nev = sum(p["events"] for p, _ in it)
    return {"end": e, "mean": m, "frag": fs, "rep_n": len(rep) - gone, "rep_ok": len(ok), "rep_gone": gone,
            "rep_ev": [t[1] for t in ok], "rep_s": [t[2] for t in ok], "cb_n": len(cb), "cb_ever": sum(1 for t in cb if t[1] > 0),
            "cb_events": [t[1] for t in cb if t[1] > 0], "cb_end": None, "wrong_end": wrong_end, "merges_end": merges_end,
            "wrong_ev": wev, "nev": nev}


def part3(P, S, csvrows, wrongcsv):
    from scipy.stats import beta
    lb = [(n, 0.05 ** (1 / n), float(beta.ppf(0.05, n, 1))) for n in range(1, 31)]
    first = {x: next(n for n, a, b in lb if b >= x) for x in c7.LEVELS}
    L = ["## Part 3. Repair by merging after every event (reporting only; the readers' splitting is unchanged)", "",
         "**This step compares groups (reader blocks), never two clients.** Definitions (P = proposal, waits for the user):",
         "- block marked in an event (P): most of its judged members marked (k > n - k);",
         "- c[A] = A's marked events (a piece starts with its parent's count); pair (A, B): nAB = events with both marked;",
         "- variant (a): a pair's counting starts when A and B were split from each other (siblings: nAB = 0, nA = c[A] - c[parent at the split]);",
         "  variant (b): pieces inherit the parent's history (siblings: nAB = nA = nB = the parent's count at the split). In both, a "
         "piece inherits its parent's pair counts with every other block;",
         "- L(A -> B) = one-sided 95 % Clopper-Pearson lower bound of nAB / nA = beta.ppf(0.05, nAB, nA - nAB + 1);",
         "- symmetric score (P): **min** = min(L(A -> B), L(B -> A)) (the stricter direction; used in the main tables); "
         "alternative **jac** = the bound of nAB / (nA + nB - nAB) (CSV c7-merge.csv and the comparison table below);",
         "- merged groups at level x = connected components of 'score >= x' over the blocks after the event (P; chaining "
         "allowed). No warm-up rule. Levels 0.5 / 0.7 / 0.8 / 0.9 side by side; no level chosen.", "",
         "Bounds when nAB = nA = n (all shared), from the code (c7.LB, scipy beta.ppf; equal to 0.05^(1/n)) (M): " +
         ", ".join(f"n={n}: {b:.3f}" for n, a, b in lb if n in (1, 2, 3, 4, 5, 8, 9, 13, 14, 28, 29, 30)) +
         ". First n reaching the level: " + ", ".join(f"{x}: n = {first[x]}" for x in c7.LEVELS) +
         " (the note's 5 / 9 / 14 / 29 confirmed).", "",
         "Columns: end F1 / mean F1 (as Part 1); Part 1 columns; **wrong merges** = merged groups of >= 2 blocks at the end "
         "whose clients span more true leaves than any of its blocks alone (of merged groups at the end) and the share of "
         "events with >= 1 wrong merge; **repair** of splits that cut a true leaf: repaired = a later (or the same) event at "
         "which the leaf's placed members from both sides are in one merged group; events / seconds (close to close) "
         "median / p90; never = not repaired by the end (pieces whose clients all left the placed set are dropped); "
         "**correct splits merged back** (sides share no true leaf): ever merged back / correct splits, events merged median.", ""]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        L += [f"### {name}{few(rs)}", "",
              f"| reader | var | level | end F1 | mean F1 | {FRAG_HEAD} | wrong merges at end (of merged) | events with a wrong merge | "
              "leaf-cut splits repaired / n | repair events med / p90 | repair s med / p90 | correct splits merged back / n | events merged med |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in c7.MERGE_READERS:
            x0 = [(p, p["readers"][r]) for p in rs]
            e, m = fb_end_mean(x0)
            L.append(f"| {r} | unmerged | - | {f3(e)} | {f3(m)} | {frag_cells(frag_sum([y['frag'] for _, y in x0]))} | - | - | - | - | - | - | - |")
            for v in c7.VARS:
                for s in c7.SYMS:
                    for x in c7.LEVELS:
                        d = merge_rows(rs, r, v, s, x)
                        csvrows.append({"data set": name, "reader": r, "var": v, "sym": s, "level": x, "runs": len(rs),
                                        "end_f1": d["end"], "mean_f1": d["mean"], **d["frag"], "wrong_end": d["wrong_end"],
                                        "merges_end": d["merges_end"], "events_wrong": d["wrong_ev"], "events": d["nev"],
                                        "repair_n": d["rep_n"], "repaired": d["rep_ok"],
                                        "repair_ev_med": np.median(d["rep_ev"]) if d["rep_ev"] else None,
                                        "repair_ev_p90": np.percentile(d["rep_ev"], 90) if d["rep_ev"] else None,
                                        "repair_s_med": np.median(d["rep_s"]) if d["rep_s"] else None,
                                        "repair_s_p90": np.percentile(d["rep_s"], 90) if d["rep_s"] else None,
                                        "correct_n": d["cb_n"], "correct_merged_back": d["cb_ever"]})
                        if s != "min":
                            continue
                        L.append(f"| {r} | {v} | {x} | {f3(d['end'])} | {f3(d['mean'])} | {frag_cells(d['frag'])} | "
                                 f"{d['wrong_end']} ({d['merges_end']}) | {d['wrong_ev'] / max(1, d['nev']):.3f} | "
                                 f"{d['rep_ok']} / {d['rep_n']} | {q2(d['rep_ev'])} | {q2s(d['rep_s'])} | "
                                 f"{d['cb_ever']} / {d['cb_n']} | {np.median(d['cb_events']) if d['cb_events'] else '-'} |")
        L.append("")
    # wrong-merge scenarios
    L += ["### Wrong merges by scenario (R1, score min, merged groups at the end spanning more leaves than any of their blocks)", "",
          "| scenario | runs | " + " | ".join(f"{v} {x}" for v in c7.VARS for x in c7.LEVELS) + " |",
          "|---|---|" + "---|" * (len(c7.VARS) * len(c7.LEVELS))]
    by = defaultdict(list)
    for p in P:
        by[(p["set"].split(",")[0] if not p["set"].startswith("sim") else "simulation", scen(p["run"]))].append(p)
    for (st, sc), ps in sorted(by.items()):
        cnt = [sum(p["merge"][f"R1|{v}|min|{x}"]["wrong_end"] for p in ps) for v in c7.VARS for x in c7.LEVELS]
        if not any(cnt):
            continue
        L.append(f"| {st}: {sc} | {len(ps)}{few(ps)} | " + " | ".join(map(str, cnt)) + " |")
        wrongcsv.append({"set": st, "scenario": sc, "runs": len(ps), **{f"{v} {x}": c for (v, x), c in
                                                                     zip([(v, x) for v in c7.VARS for x in c7.LEVELS], cnt)}})
    L.append("")
    return L


def part3_extra(P, S, costcsv):
    L = ["### Symmetric score: min vs jac (R1, every data set pooled by group)", "",
         "| data sets | var | level | end F1 min / jac | wrong at end min / jac | repaired min / jac (of n) |", "|---|---|---|---|---|---|"]
    groups = {"emulation (dev + held-out + K6)": lambda p: not p["set"].startswith("sim"),
              "simulation (all sizes)": lambda p: p["set"].startswith("sim")}
    for g, pred in groups.items():
        rs = [p for p in P if pred(p)]
        for v in c7.VARS:
            for x in c7.LEVELS:
                a, b = merge_rows(rs, "R1", v, "min", x), merge_rows(rs, "R1", v, "jac", x)
                L.append(f"| {g} | {v} | {x} | {f3(a['end'])} / {f3(b['end'])} | {a['wrong_end']} / {b['wrong_end']} | "
                         f"{a['rep_ok']} / {b['rep_ok']} (of {a['rep_n']}) |")
    L += ["", "### R1 vs R2 after merging (score min): end F1 R1 / R2", "", "| data sets | var | " +
          " | ".join(f"level {x}" for x in c7.LEVELS) + " | unmerged |", "|---|---|" + "---|" * (len(c7.LEVELS) + 1)]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        for v in c7.VARS:
            cells = []
            for x in c7.LEVELS:
                a, b = merge_rows(rs, "R1", v, "min", x), merge_rows(rs, "R2", v, "min", x)
                cells.append(f"{f3(a['end'])} / {f3(b['end'])}")
            u1 = fb_end_mean([(p, p["readers"]["R1"]) for p in rs])[0]
            u2 = fb_end_mean([(p, p["readers"]["R2"]) for p in rs])[0]
            L.append(f"| {name}{few(rs)} | {v} | " + " | ".join(cells) + f" | {f3(u1)} / {f3(u2)} |")
    L += ["", "### Cost of the merge layer", "",
          "Measured (M) on this machine, single core, Python: time per event for one counting variant = counter update + "
          "scores + components for both symmetric scores and all four levels, divided by 8 (one (score, level) setting); "
          "counters kept = c[A] per block + one entry (nAB, base) per pair of live blocks (dense: every pair of blocks "
          "descends from the first block); max over the run.", "",
          "| clients | runs | reader | var | ms per event per setting: median / max over runs | blocks at end median / max | "
          "pair entries max: median / max | pairs with nAB > 0 at end median / max |", "|---|---|---|---|---|---|---|---|"]
    for lab, lo, hi in (("8-20 (emulation)", 1, 99), ("100", 100, 100), ("300", 300, 300), ("1000", 1000, 1000)):
        rs = [p for p in P if lo <= p["clients"] <= hi]
        if not rs:
            continue
        for r in c7.MERGE_READERS:
            for v in c7.VARS:
                ms = [np.mean([p["merge"][f"{r}|{v}|{s}|{x}"]["ms_per_event"] for s in c7.SYMS for x in c7.LEVELS]) for p in rs]
                ct = [p["merge"][f"{r}|{v}|counters"] for p in rs]
                bl = [c["blocks"] for c in ct]
                pm = [c["pairs_max"] for c in ct]
                nz = [c["pairs_nonzero_end"] for c in ct]
                L.append(f"| {lab} | {len(rs)} | {r} | {v} | {np.median(ms):.3f} / {max(ms):.3f} | {np.median(bl):.0f} / {max(bl)} | "
                         f"{np.median(pm):.0f} / {max(pm)} | {np.median(nz):.0f} / {max(nz)} |")
                costcsv.append({"clients": lab, "reader": r, "var": v, "runs": len(rs), "ms_med": np.median(ms), "ms_max": max(ms),
                                "blocks_med": np.median(bl), "blocks_max": max(bl), "pairs_max_med": np.median(pm), "pairs_max_max": max(pm)})
    L.append("")
    return L


# ---------------------------------------------------------------- Part 4
def part4(P, S, lcsv):
    L = ["## Part 4. Upper groups with a tolerance", "",
         "### (i) C6 measure with tolerant covering (R1)", "",
         "An event covers a candidate set S of blocks when, over the judged clients of S (n), at most u(n) are unmarked, "
         "u(n) = the reader's 95 % quantile of Bin(n, 0.05) (R._U). **Candidate generation** (P, one candidate per event): the "
         "blocks with >= 1 marked judged member are sorted by their unmarked share (lowest first); the candidate is the longest "
         "prefix whose union passes the test (a block's own test is the prefix of length 1). A block id stands for its final "
         "descendants (as C6). Then exactly the C6 scoring of C-grouping-v3.md (cread.upper_groups, creport.c6_table): "
         "candidate sets = these per-event sets (>= 2 final groups), j = events whose candidate contains all of S, m = events "
         "whose candidate meets S, lower bound = one-sided 95 % Clopper-Pearson of j / m; fragments of one leaf not ranked.", ""]
    for lab, pred in (("Emulation (detector v3)", lambda p: not p["set"].startswith("sim")),
                      ("Simulation (frozen detector)", lambda p: p["set"].startswith("sim"))):
        rows = [{"detector": p["detector"], "set": p["set"], "run": p["run"], "egress": p["egress"],
                 "rows": [{"reader": "R1", "c6": p["readers"]["R1"]["c6tol"]}]} for p in P if pred(p)]
        sub = CR.c6_table(rows)
        sub = [x.replace("## C6. Upper groups (side output of R1; the partition is unchanged)", f"#### {lab}: tolerant covering")
               .replace("### ", "##### ") for x in sub]
        # drop the C6 definition paragraph (stated above)
        sub = [x for x in sub if not x.startswith("Covered group = a block kept whole")]
        L += sub
    L += ["### (ii) Distribution of L between blocks (Part 3 counters, R1, at the end of each run)", "",
          "Pairs of live blocks at the end; a block's leaf = the leaf of most of its clients. Classes (M, from the plan's "
          "shaped egresses): **same leaf** (pieces of one leaf); **same upper link** (different leaves both under a shaped "
          "egress that does not hold every client); **root only** (different leaves sharing only a shaped link that holds "
          "every client); **unrelated** (no shared shaped link). L = score min. Pairs that were never marked together have "
          "L = 0 (counted in n). No level chosen; the shares at 0.5 / 0.7 / 0.8 / 0.9 show whether the classes separate.", "",
          "| data set | var | class | pairs | share with nAB > 0 | L p50 / p90 / p99 / max | share L >= 0.5 / 0.7 / 0.8 / 0.9 |",
          "|---|---|---|---|---|---|---|"]
    for name, pred in S.items():
        rs = [p for p in P if pred(p)]
        if not rs:
            continue
        for v in c7.VARS:
            cls = defaultdict(list)
            for p in rs:
                leaves = {n: set(m) for n, m in p["leaf_members"].items()}
                allc = set().union(*leaves.values()) if leaves else set()
                ups = [set(e["clients"]) for e in p["egress"] if e["shaped"]]

                def klass(a, b):
                    if a == b:
                        return "same leaf"
                    A, B = leaves.get(a, set()), leaves.get(b, set())
                    sh = [u for u in ups if A and B and A <= u and B <= u]
                    if any(not allc <= u for u in sh):
                        return "same upper link"
                    return "root only" if sh else "unrelated"
                ct = p["merge"][f"R1|{v}|counters"]
                for sc in ct["pairs"]:
                    cls[klass(sc[5], sc[6])].append(sc[0])
                for k, n in ct["zero_pairs_by_class"].items():
                    a, b = k.split("|")
                    cls[klass(a, b)] += [0.0] * n
            for k in ("same leaf", "same upper link", "root only", "unrelated"):
                x = cls.get(k, [])
                if not x:
                    continue
                a = np.array(x)
                L.append(f"| {name}{few(rs)} | {v} | {k} | {len(a)} | {np.mean(a > 0):.3f} | "
                         + " / ".join(f"{np.percentile(a, q):.2f}" for q in (50, 90, 99)) + f" / {a.max():.2f} | "
                         + " / ".join(f"{np.mean(a >= t):.3f}" for t in c7.LEVELS) + " |")
                lcsv.append({"data set": name, "var": v, "class": k, "pairs": len(a), "nonzero": float(np.mean(a > 0)),
                             **{f"p{q}": float(np.percentile(a, q)) for q in (50, 90, 99)}, "max": float(a.max()),
                             **{f">={t}": float(np.mean(a >= t)) for t in c7.LEVELS}})
    L.append("")
    return L


# ---------------------------------------------------------------- Part 5
def part5(P):
    from gscore import score
    L = ["## Part 5. Short questions", ""]
    # 5.1 fbcold
    B = HERE.parent / "B" / "rows.jsonl"
    fo, fo_never, oth, oth_never = [], 0, [], 0
    nf = no = 0
    for x in B.read_text().splitlines():
        if "fbcold" not in x[:120] and "spersist" not in x[:120] and "fbload" not in x[:120]:
            continue
        m = json.loads(x)
        sp = m["spans"]["v3-x1"]
        for c, s in sp.items():
            if c == "sub-ctrl":
                continue
            if "fbcold" in m["run"]:
                nf += 1
                if s:
                    fo.append(s[0][2])
                else:
                    fo_never += 1
            else:
                no += 1
                if s:
                    oth.append(s[0][2])
                else:
                    oth_never += 1
    L += ["### 5.1 The fbcold block", "",
          "From scripts/v4_suite.py (M, code): cell L5 `fbcold`, k = 4 parallel leaves (16 clients), PIE and CoDel, 10 seeds "
          "each (20 runs), bursty background, literature block. Per leaf `st.surge(x, 0.0, 1.2, COLD_D, kind=\"persist\", "
          "cold=True)`: a persistent surge u = 1.2 on every leaf **from t = 0** for COLD_D = 30 s; the clients **join** at "
          "random times between 0.05 s and COLD_JOIN_S = 3 s; the run lasts COLD_S = 45 s (v4_suite.py lines 55-56, 486-492). "
          "Every other block starts the clients on an idle path and congests later; here the queue is already building "
          "when each flow starts, i.e. during the detector's warm-up, when its queueing-delay reference (the minimum one-way "
          "delay seen so far) is learned on a path that already has a queue.",
          f"Measured from B/rows.jsonl (detector v3 x1, M): fbcold {nf} client flows, {fo_never} ({fo_never / max(1, nf):.2f}) never "
          f"alarm; first onset median {np.median(fo):.1f} s, p10 / p90 {np.percentile(fo, 10):.1f} / {np.percentile(fo, 90):.1f} s "
          f"(surge from 0 to 30 s). For comparison spersist + fbload (persistent surges starting later on an idle path): {no} "
          f"flows, {oth_never} ({oth_never / max(1, no):.2f}) never alarm. Hence the low alarm-on recall (0.405) and the long "
          "delay (p50 2363 ms, p90 14411 ms): GT-L sees one long harmful episode from the join on, the detector fires late "
          "(once the queue grows beyond the level it learned as its reference) or not at all. Why the reference is high (G): "
          "the minimum delay is taken while the surge's queue already exists; no tick-level check was run for this note.", ""]
    # 5.2 metric
    leaves = {"x": {"x1", "x2", "x3", "x4"}, "y": {"y1", "y2"}}
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    groups = [{"x1", "x2", "x3"}, {"x4", "y1"}]
    placed = set().union(*groups)
    present = set(leaf_of)
    sc, (ex, nr), _ = score(groups, placed, present, leaf_of, {n: len(m) for n, m in leaves.items()})
    P_, R_, F_ = sc["fb"]["own"]
    L += ["### 5.2 The grouping metric as computed (gscore.score, Track)", "",
          "- **Direction.** Precision runs over the reported groups: each group is matched to its most common true leaf, "
          "P = (1/N) sum over groups of the members of that leaf. Recall runs over the true leaves: each leaf is matched to "
          "its most common reported group, R = (1/N) sum over leaves of its members in that group. F1 = 2PR / (P + R). "
          "Both are matched many-to-one (two groups may pick the same leaf, two leaves the same group).",
          "- **Weights.** Every client weighs 1 (sums of clients over N); no group or leaf weights. In the tables (fb_report.own_fb) "
          "each leaf's P and R parts (its most common group: members / leaf size, and the share of that group in the leaf) are "
          "taken right after the leaf's own events and averaged weighted by leaf size; 'end' = each leaf's last own event, "
          "'mean' = all its own events.",
          "- **Clients outside any group.** 'own' convention (the one reported): each counts as a group of its own: it adds 1 "
          "to the precision sum (a group of one is pure) and it is a candidate group of its leaf in the recall (so a leaf "
          "whose members are all outside scores recall 1/|leaf|). N = all present clients. ('excl' leaves them out of N; side "
          "column only.) A block of one and an unplaced client score the same.",
          "- **FlowBot eq. 2 and 3** (Song et al., ICNP 2023) define precision and recall exactly this way over predicted groups "
          "and true groups, by the majority match. Differences here: (1) FlowBot scores one final grouping; we score after "
          "each own event of a leaf and average by leaf size (P/R per leaf, then pooled); (2) the treatment of ungrouped "
          "clients (FlowBot has every flow in some group; our 'own' convention makes the unplaced clients singletons); (3) "
          "a client in no true leaf counts as a leaf of its own.",
          f"- **Worked example** (M, computed with gscore.score): leaves x = {{x1..x4}}, y = {{y1, y2}}; reported groups "
          "{x1, x2, x3}, {x4, y1}; y2 not placed (N = 6). Precision: group 1 -> leaf x, 3 members; group 2 -> tie x/y, 1; "
          "y2 alone -> 1; P = (3 + 1 + 1) / 6 = "
          f"{P_:.3f}. Recall: leaf x -> group 1 (3), leaf y -> group 2 or y2 alone (1); R = (3 + 1) / 6 = {R_:.3f}. "
          f"F1 = {F_:.3f}. Strict exact: no leaf equals a group -> 0 of 2; mixed groups: 1; split leaves: x (groups 1 and 2).", ""]
    # 5.3 remainder
    rem = defaultdict(lambda: [0, 0, 0, [], 0])
    for p in P:
        g = "simulation" if p["set"].startswith("sim") else "emulation"
        x = p["readers"]["R1"]
        a = rem[g]
        a[0] += 1
        if x["remainder"]:
            a[1] += 1
            a[3] += x["remainder"]
            a[2] += sum(x["remainder_mixed"])
        a[4] += x["never_alarmed"]
    L += ["### 5.3 The never-alarmed remainder", "",
          "Every reader starts with one block holding all clients. A client that is never marked is never cut, so all "
          "never-marked clients stay together in that first block (or in the piece of it that never held a marked "
          "client): the **remainder**. It is reported like any other block: a found group if it has >= 2 clients. The metric "
          "scores it like any group: in precision it is matched to its most common leaf (members of other leaves count as "
          "wrong); in recall a leaf whose members are all in it is whole; in strict exact it counts only if it equals one leaf; "
          "in Part 1 it is a mixed group when it holds >= 2 leaves. No special flag or exclusion (FLAG: a proposal to report it "
          "as 'unknown' would change P).", "",
          "| data sets | runs | runs with a remainder block at the end (R1) | remainder clients | remainder blocks mixing >= 2 leaves | never-marked clients |",
          "|---|---|---|---|---|---|"]
    for g, a in rem.items():
        L.append(f"| {g} | {a[0]} | {a[1]} | {sum(a[3])} | {a[2]} | {a[4]} |")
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
    P = [p for p in load() if "error" not in p]
    S = CR.dsets(P)
    c1, c2a, c2b, c3, cw, cc, cl = [], [], [], [], [], [], []
    runs = Counter(p["set"] for p in P)
    L = ["# C7: fragmentation, split causes, merging after every event, tolerant upper groups (user note 2026-11-27)", "",
         "Re-reading of existing event lists only (no new runs). Same data sets as C-grouping-v3.md: " +
         ", ".join(f"{k}: {v}" for k, v in sorted(runs.items())) +
         ". Emulation events with **detector v3**; simulation events with the **frozen detector** (labelled). Readers R1 "
         "(v1), R2 (v1 + alone counter), R3 (v1s), tolerance 0.05, level 95 %; R3 shown where it costs nothing (Parts 1, 2). "
         "Code: C7/c7.py (read), C7/c7report.py (this file); readers.py now also logs both sides of each cut (no change to "
         "the partition: test_readers.py 30 / 30 runs identical to errread3). Compute: 6 cores, ~7 GB, 90 s wall.", "",
         "Marks: everything in the tables is measured (M) unless a row or note says P (proposal, waits for the user) or G "
         "(guess). **(FEW RUNS)** = fewer than 3 runs in that cell. No threshold, level or cut-off was chosen.", ""]
    L += part1(P, S, c1)
    L += part2a(P, S, c2a)
    L += part2b(P, S, c2b)
    L += part3(P, S, c3, cw)
    L += part3_extra(P, S, cc)
    L += part4(P, S, cl)
    L += part5(P)
    L += ["## Notes, corrections, limits", "",
          "- **Correction to C-grouping-v3.md (C4, R3 rows).** readers.py labelled every deviation cut 'dev-miss' because p_miss = "
          "p_fa = 0.05 (the label was chosen by comparing the two probabilities). Labels now come from the side (k > n - k: miss "
          "side; k < n - k: false-alarm side). The partitions never changed (test_readers.py: 30 / 30 runs identical to "
          "errread3). Effect: C4's R3 alone-cut columns, previously all 0, are now filled; C/read-rows.jsonl and "
          "C-grouping-v3.md were regenerated (only C4 R3 rows and timing columns changed; C6 changed in the third decimal "
          "because candidates tied in bound and j are ordered by set iteration, which differs between processes - FLAG).",
          "- **'Real queue on its own path' is 0 by construction** in every data set: no leaf of >= 2 clients has a hop that is "
          "private to one of its clients in the plans (463 emulation leaves, 358 simulation leaves checked), so GT1 can only "
          "say 'queue on the shared leaf link' or 'no queue'. A per-client cause (e.g. access-link or application) is not "
          "visible to GT1 here.",
          "- Simulation 300-client runs have no truth/gt1.csv: their Part 2a GT column is 'no GT1'.",
          "- **llong runs are long in time (~800 s) but have only ~24 events** each (few congestion episodes); the runs with "
          "the most events are the 600 s simulation runs (up to 295 events) and they are in Part 2b(ii) by data set.",
          "- Repair and correct-split counts are per (split, leaf) pair; a leaf cut twice counts twice. Under variant (b), "
          "pieces of a correct split start with L = parent bound, so they can be merged back immediately ('events merged' "
          "counts every event in which the two sides were in one merged group).",
          "- Baselines are read at detector v3's event closes (not the frozen ones of B2), so their numbers differ slightly from "
          "B2/summary.md; the window labels and the reading rule are B2's.",
          "- Files changed: C/readers.py (cut sides logged; side label fix), C/cread.py (alone-cut info only for R2's alone cuts, "
          "JSON fix), new C7/c7.py, C7/c7report.py, C7/rows.jsonl, C7/*.csv, this file; regenerated C/read-rows.jsonl, "
          "C-grouping-v3.md, C/*.csv. Nothing committed. Run folders read only.", ""]
    MD.write_text("\n".join(L) + "\n")
    for n, r in (("c7-part1.csv", c1), ("c7-part2a.csv", c2a), ("c7-part2b.csv", c2b), ("c7-merge.csv", c3),
                 ("c7-wrong-scenarios.csv", cw), ("c7-cost.csv", cc), ("c7-L-classes.csv", cl)):
        wcsv(n, r)
    print(MD, len(L), "lines")
