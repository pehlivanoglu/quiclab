#!/usr/bin/env python3
"""D4 report tables (Parts 2-4, Part 6). Reads only the outputs of d4score / d4pass / d4group / d4tick.

    d4report.py det     -> D4/tables-det.md + D4/det-*.csv     (Parts 2-3)
    d4report.py group   -> D4/tables-group.md + D4/group.csv   (Part 4)
    d4report.py tick    -> D4/tables-tick.md + D4/tick.csv     (Part 6)
"""
from __future__ import annotations

import csv
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
SCR = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/17702663-b377-4c54-8472-38043146a953/scratchpad/d4")
K6 = "2026-11-27_0036_v4-K6"
LV = [("v3-n5", "n = 5 (G 60)"), ("v3-x1", "reference (G 67.7, n 5.64)"), ("v3-n6", "n = 6 (G 72)")]
BASES = [("D1-bw", "D1 bandwidth"), ("D2-gcc", "D2 GCC overuse"), ("D3-10ms-200ms", "D3 fixed 10 ms / 200 ms"),
         ("D4-rfc8382", "D4 RFC 8382"), ("frozen", "frozen v2 detector (F3 on)")]
NAME = dict(LV + BASES)
SIB30 = ("v3-C2-sburst-s030u070-pfifo", "v3-C2-sburst-s030u070-codel", "v4-A2-sburst-def-pfifo", "v4-A2-sburst-def-codel")


def jl(p):
    return [json.loads(x) for x in open(p) if x.strip()]


def cell(run):
    return re.sub(r"-r\d+$", "", run)


def is_rl(run):
    return "-nloss-" in run or "-neglossh-" in run


def main_run(r):
    return r["campaign"] != K6 and not is_rl(r["run"]) and r["aqm"] != "cake"


def pc(v, q):
    return float(np.percentile(v, q)) if v else math.nan


def f3(x):
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.3f}"


def f2(x):
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.2f}"


def ms(x):
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{1000 * x:.0f}"


def few(n):
    return " **FEW**" if n < 3 else ""


# ------------------------------------------------------------------------------------------- aggregation
KEYS = ("tp", "fp", "det", "ep", "aon", "det0", "ep0", "aon0", "clear_s", "fp_all", "hn", "hon", "g1_ep", "n_al")


def agg(rows, det, flt=lambda f: True):
    a = defaultdict(float)
    a["lat"], a["g1_lat"], a["dur_al"], a["lead"] = [], [], [], [0.0] * 4
    runs = set()
    for r in rows:
        for s, f in r["flows"].items():
            if not flt(f) or det not in f["det"]:
                continue
            runs.add(r["run"])
            x = f["det"][det]
            for k in KEYS:
                a[k] += x[k]
            a["t_all"] += f["t_all"]
            a["lat"] += x["lat"]
            a["g1_lat"] += x["g1_lat"]
            a["dur_al"] += x["dur_al"]
            a["lead"] = [u + v for u, v in zip(a["lead"], x["lead"])]
            if f["noq"]:
                a["nq_n"] += x["g1_n"]
                a["nq_tp"] += x["g1_tp"]
            else:
                a["g1_n"] += x["g1_n"]
                a["g1_tp"] += x["g1_tp"]
            sh = f["shift"].get(det)
            if sh:
                a["s_ltp"] += sh["l_tp"]
                a["s_lfp"] += sh["l_fp"]
                if not f["noq"]:
                    a["s_g1n"] += sh["g1_n"]
                    a["s_g1tp"] += sh["g1_tp"]
                a["s_on"] = 1
    a["runs"] = len(runs)
    return a


def m(a):
    d = lambda u, v: a[u] / a[v] if a[v] else math.nan  # noqa: E731
    return {"runs": a["runs"], "P_L": a["tp"] / (a["tp"] + a["fp"]) if a["tp"] + a["fp"] else math.nan,
            "P_G1": d("g1_tp", "g1_n"), "nq_G1": d("nq_tp", "nq_n"), "nq_n": a["nq_n"],
            "S_L": a["s_ltp"] / (a["s_ltp"] + a["s_lfp"]) if a.get("s_on") and a["s_ltp"] + a["s_lfp"] else math.nan,
            "S_G1": d("s_g1tp", "s_g1n") if a.get("s_on") else math.nan,
            "R": d("det", "ep"), "AON": d("aon", "ep"), "R0": d("det0", "ep0"), "AON0": d("aon0", "ep0"), "ep": a["ep"], "ep0": a["ep0"],
            "D50": pc(a["lat"], 50), "D90": pc(a["lat"], 90), "G50": pc(a["g1_lat"], 50), "G90": pc(a["g1_lat"], 90),
            "G_hit": len(a["g1_lat"]) / a["g1_ep"] if a["g1_ep"] else math.nan, "g1_ep": a["g1_ep"],
            "FA_C": a["fp"] / (a["clear_s"] / 3600) if a["clear_s"] else math.nan,
            "FA_W": a["fp_all"] / (a["t_all"] / 3600) if a["t_all"] else math.nan,
            "HARM": d("hon", "hn"), "hn": a["hn"], "lead": [x / a["hn"] if a["hn"] else math.nan for x in a["lead"]],
            "n_al": a["n_al"], "al_h": a["n_al"] / (a["t_all"] / 3600) if a["t_all"] else math.nan,
            "dur50": pc(a["dur_al"], 50), "dur90": pc(a["dur_al"], 90), "flow_h": a["t_all"] / 3600}


ALL = ("with sub-ctrl", lambda f: True)
NOC = ("without sub-ctrl", lambda f: not f["sub_ctrl"])


# ------------------------------------------------------------------------------------------- calm runs
def calm_rows():
    sys.path[:0] = [str(P1.parent / "paper-v1-2026-11-26" / "G"), str(P1.parent.parent / "scripts"), str(P1.parent)]
    import calm as C
    aqm = {it["run"]: it.get("aqm") for it in C.items()}
    R = {r["run"]: r for r in jl(P1 / "B" / "calm.jsonl")}
    for r in jl(HERE / "calm.jsonl"):
        if "error" in r:
            continue
        for s, x in r["flows"].items():
            R[r["run"]]["flows"][s].update({k: v for k, v in x.items() if k.startswith("v3-n")})
    return list(R.values()), aqm


def calm_cell(R, aqm, sel, det, flt):
    w = c = al = fa = 0.0
    runs = set()
    for r in R:
        if not sel(r) or aqm.get(r["run"]) == "cake":
            continue
        for s, x in r["flows"].items():
            if not flt({"sub_ctrl": x["ctrl"]}) or det not in x:
                continue
            runs.add(r["run"])
            w += x["wall_s"]
            c += x["clear_s"]
            al += x[det][0]
            fa += x[det][1]
    return {"runs": len(runs), "alarms": al, "W": al / (w / 3600) if w else math.nan, "C": fa / (c / 3600) if c else math.nan,
            "wall_h": w / 3600, "clear_h": c / 3600}


CALMSETS = [("emulation calm", lambda r: r["src"] == "emulation"), ("K6 gate calm", lambda r: r["src"] == "K6 gate calm"),
            ("simulation QUIC calm", lambda r: r["src"] == "simulation QUIC")]
GOPCALM = {"500": ("v4-GATE-calm-base-gop500-pfifo", "v4-GATE-calm-split4l-gop500-pfifo"),
           "2000": ("v4-GATE-calm-base-gop2000-pfifo", "v4-GATE-calm-split4l-gop2000-pfifo")}


# ------------------------------------------------------------------------------------------- Parts 2-3
def det_tables():
    rows = [r for r in jl(SCR / "rows.jsonl") if "error" not in r]
    bad = [r["run"] for r in jl(SCR / "rows.jsonl") if "error" in r]
    main = [r for r in rows if main_run(r)]
    ncake = sum(1 for r in rows if r["campaign"] != K6 and not is_rl(r["run"]) and r["aqm"] == "cake")
    L = [f"Scored rows {len(rows)} (errors {len(bad)}{': ' + ', '.join(bad) if bad else ''}). Main list: 546 step-B runs minus {ncake} CAKE = "
         f"{len(main)} runs (no fb* run is in the 546 list). K6 and random-loss runs only in Part 3.", ""]
    csvrows = []
    dets = [*LV, *BASES]

    def block(title, head, fn, note=""):
        L.extend([f"### {title}", ""] + ([note, ""] if note else []) + ["| detector | flows | " + " | ".join(head) + " |",
                                                                        "|---|---|" + "---|" * len(head)])
        for det, name in dets:
            for fl, flt in (ALL, NOC):
                x = m(agg(main, det, flt))
                L.append(f"| {name} | {fl} | " + " | ".join(fn(x)) + " |")
                csvrows.append({"table": title, "detector": det, "flows": fl, **{k: v for k, v in x.items() if k != "lead"},
                                **{f"lead>={t}": v for t, v in zip((0, 0.25, 0.5, 1.0), x["lead"])}})
        L.append("")

    block("2a. Precision", ["GT-L precision", "GT1 precision (flows with GT-Q, T1b Q7)", "GT1: starts inside a GT1 episode, flows without GT-Q (n)",
                            "shifted random: GT-L", "shifted random: GT1"],
          lambda x: [f3(x["P_L"]), f3(x["P_G1"]), f"{f3(x['nq_G1'])} ({x['nq_n']:.0f})", f3(x["S_L"]), f3(x["S_G1"])],
          "Shifted random alarms only for the three levels (each level's own spans, 100 shifts); baselines '-'.")
    block("2b. Recall against GT-L", ["episodes (filter on)", "onset recall", "alarm-on recall", "episodes (filter off)", "onset recall, filter off",
                                      "alarm-on recall, filter off"],
          lambda x: [f"{x['ep']:.0f}", f3(x["R"]), f3(x["AON"]), f"{x['ep0']:.0f}", f3(x["R0"]), f3(x["AON0"])])
    block("2c. Detection delay", ["GT-L onset: p50 / p90 ms", "GT1 episodes on the path", "GT1: share with an alarm start in the window",
                                  "GT1 start: p50 / p90 ms"],
          lambda x: [f"{ms(x['D50'])} / {ms(x['D90'])}", f"{x['g1_ep']:.0f}", f3(x["G_hit"]), f"{ms(x['G50'])} / {ms(x['G90'])}"])
    block("2e. On at harm (GT-H 600) and lead", ["harmful GT-Q episodes", "on at harm", "lead >= 0 s", "lead >= 0.25 s", "lead >= 0.5 s", "lead >= 1 s"],
          lambda x: [f"{x['hn']:.0f}", f3(x["HARM"]), *[f3(v) for v in x["lead"]]])
    block("2f. Alarms", ["flow-hours", "alarm starts", "per flow-hour", "duration p50 s", "duration p90 s"],
          lambda x: [f"{x['flow_h']:.1f}", f"{x['n_al']:.0f}", f"{x['al_h']:.1f}", f2(x["dur50"]), f2(x["dur90"])])
    # 2d with calm runs
    R, aqm = calm_rows()
    head = ["test runs: FA / CLEAR h", "test runs: FA / wall h"] + [f"{n}: alarms / wall h, FA / CLEAR h (runs)" for n, _ in CALMSETS]
    L += ["### 2d. False alarms", "", "Test runs: the main list (FA / CLEAR flow-hour = flow_score as today; FA / wall-clock flow-hour = "
          "fa_all false starts over all flow time after the warm-up, T1b Q3). Calm runs (B2 list, CAKE calm runs left out): all alarm "
          "starts per wall flow-hour, and FA per CLEAR flow-hour (bpass calm). Baselines and the frozen detector have no calm pass "
          "on these runs ('-'; not run here, they do not depend on n).", "",
          "| detector | flows | " + " | ".join(head) + " |", "|---|---|" + "---|" * len(head)]
    for det, name in dets:
        for fl, flt in (ALL, NOC):
            x = m(agg(main, det, flt))
            cc = [calm_cell(R, aqm, sel, det, flt) for _, sel in CALMSETS]
            L.append(f"| {name} | {fl} | {f2(x['FA_C'])} | {f2(x['FA_W'])} | " +
                     " | ".join(f"{f2(c['W'])}, {f2(c['C'])} ({c['runs']})" if c["runs"] else "-" for c in cc) + " |")
            csvrows.append({"table": "2d", "detector": det, "flows": fl, "FA_C": x["FA_C"], "FA_W": x["FA_W"],
                            **{f"{n} W": c["W"] for (n, _), c in zip(CALMSETS, cc)}, **{f"{n} C": c["C"] for (n, _), c in zip(CALMSETS, cc)}})
    L.append("")
    cw = {n: calm_cell(R, aqm, sel, "v3-x1", ALL[1]) for n, sel in CALMSETS}
    L += ["Calm flow-hours (wall / CLEAR): " + ", ".join(f"{n} {c['wall_h']:.1f} / {c['clear_h']:.1f}" for n, c in cw.items()) + ".", ""]

    # ---------------------------------------------------------------- Part 3
    L += ["## Part 3 tables", "", "Columns a-d, all flows (with sub-ctrl); last column FA / CLEAR h without sub-ctrl. FEW = fewer than 3 runs.", ""]
    H3 = ["runs", "GT-L P", "GT1 P", "onset R", "alarm-on R", "onset R filter off", "delay GT-L p50 / p90 ms", "delay GT1 p50 / p90 ms",
          "FA / CLEAR h", "FA / wall h", "FA / CLEAR h no sub-ctrl"]

    def brk(title, groups, note=""):
        L.extend([f"### {title}", ""] + ([note, ""] if note else []) + ["| group | level | " + " | ".join(H3) + " |", "|---|---|" + "---|" * len(H3)])
        for gname, rs in groups:
            for det, name in LV:
                x = m(agg(rs, det))
                y = m(agg(rs, det, NOC[1]))
                L.append(f"| {gname}{few(x['runs'])} | {name} | {x['runs']} | {f3(x['P_L'])} | {f3(x['P_G1'])} | {f3(x['R'])} | {f3(x['AON'])} | "
                         f"{f3(x['R0'])} | {ms(x['D50'])} / {ms(x['D90'])} | {ms(x['G50'])} / {ms(x['G90'])} | {f2(x['FA_C'])} | {f2(x['FA_W'])} | {f2(y['FA_C'])} |")
                csvrows.append({"table": title, "group": gname, "detector": det, **{k: v for k, v in x.items() if k != "lead"}, "FA_C_noctrl": y["FA_C"]})
        L.append("")

    by = lambda pred, rs=main: [r for r in rs if pred(r)]  # noqa: E731
    brk("3a. Queue type", [(q, by(lambda r, q=q: r["aqm"] == q)) for q in ("pfifo", "codel", "pie", "fq_codel", "red", "mixab")],
        "mixab = a mixed-queue topology (its own row).")
    brk("3b. Congestion controller", [("BBR", by(lambda r: "copa" not in r["run"])), ("Copa", by(lambda r: "copa" in r["run"]))])
    fpsg = [("15 fps (M5 fps15, v3 + v4)", by(lambda r: "fps15" in r["run"])), ("30 fps siblings (v3-C2 s030u070 + v4-A2 def, pfifo / CoDel)",
                                                                              by(lambda r: cell(r["run"]) in SIB30)),
            ("60 fps (M5 fps60, v3 + v4)", by(lambda r: "fps60" in r["run"]))]
    for c in sorted({cell(r["run"]) for r in main if "fps15" in r["run"] or "fps60" in r["run"] or cell(r["run"]) in SIB30}):
        fpsg.append((c, by(lambda r, c=c: cell(r["run"]) == c)))
    brk("3c. Frame rate", fpsg, "Rows per fps pooled, then per cell.")
    k6 = [r for r in rows if r["campaign"] == K6]
    gop = []
    for e, ty, sib in (("E1 sburst", "sburst", "v4-A2-sburst-def-"), ("E2 hhier", "hhier", "v4-A4-hhier-def-")):
        ek = [r for r in k6 if r["run"].startswith("v4-" + e.split()[0])]
        qs = sorted({r["aqm"] for r in ek})
        for g in ("500", "1000", "2000"):
            if g == "1000":
                rs = [r for r in main if r["run"].startswith(sib) and r["aqm"] in qs]
                lab = f"{e} GOP 1000 (default sibling {sib}*, {'/'.join(qs)})"
            else:
                rs = [r for r in ek if f"gop{g}" in r["run"]]
                lab = f"{e} GOP {g} (K6)"
            gop.append((lab, rs))
            for q in qs:
                gop.append((f"  {lab.split(' (')[0]} {q}", [r for r in rs if r["aqm"] == q]))
    brk("3d. GOP length", gop, "GOP 1000 ms = the default; its rows are the 546-list default cells of the same scenario and queue types.")
    # GOP calm gate
    L += ["K6 calm gate runs per GOP (alarms / wall h, FA / CLEAR h; all flows):", "", "| GOP | runs | " + " | ".join(n for _, n in LV) + " |",
          "|---|---|" + "---|" * len(LV)]
    allgate = {cell(r["run"]) for r in R if r["src"] == "K6 gate calm"}
    for g, names in (("500", GOPCALM["500"]), ("1000 (the other six gate runs)", tuple(sorted(allgate - set(GOPCALM["500"]) - set(GOPCALM["2000"])))),
                     ("2000", GOPCALM["2000"])):
        cc = [calm_cell(R, aqm, lambda r, nm=names: cell(r["run"]) in nm, det, ALL[1]) for det, _ in LV]
        L.append(f"| {g}{few(cc[0]['runs'])} | {cc[0]['runs']} | " + " | ".join(f"{f2(c['W'])}, {f2(c['C'])}" for c in cc) + " |")
    L.append("")
    rl = [r for r in rows if is_rl(r["run"])]
    weak = [("random loss (nloss s030u070 / def, neglossh def; B4 microbenchmark rows)", rl)]
    for c in sorted({cell(r["run"]) for r in rl}):
        weak.append((f"  {c}", [r for r in rl if cell(r["run"]) == c]))
    jn = by(lambda r: r["type"] in ("sjoin", "hjoin"))
    weak.append(("join (sjoin + hjoin)", jn))
    for c in sorted({cell(r["run"]) for r in jn}):
        weak.append((f"  {c}", [r for r in jn if cell(r["run"]) == c]))
    po = by(lambda r: r["type"] in ("spersist", "g-persist"))
    weak.append(("persistent overload (spersist + g-persist)", po))
    for c in sorted({cell(r["run"]) for r in po}):
        weak.append((f"  {c}", [r for r in po if cell(r["run"]) == c]))
    brk("3e. Weak spots", weak, "Random-loss runs: their step-B rows from B4 (outside the 546 list); CAKE runs left out everywhere.")
    (HERE / "tables-det.md").write_text("\n".join(L) + "\n")
    keys = sorted({k for r in csvrows for k in r})
    with open(HERE / "det.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(csvrows)
    print("\n".join(L))


# ------------------------------------------------------------------------------------------- Part 4
def group_tables():
    sys.path[:0] = [str(P1 / "C7"), str(P1 / "C8"), str(P1 / "C"), str(P1.parent / "npr-2026-11-17" / "incr" / "nprc"),
                    str(P1.parent / "npr-2026-11-17" / "incr"), str(P1.parent.parent / "scripts"), str(P1.parent), str(P1)]
    import c7report as R7
    rows = jl(SCR / "group-rows.jsonl")
    bad = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    c10 = {json.loads(x)["run"]: json.loads(x) for x in open(P1 / "C10" / "rows.jsonl") if x.strip()}
    import grouping_v2 as V2
    key = f"R1|{V2.VAR}|{V2.SCORE}|{V2.LEVEL}"
    chk = Counter("same" if c10[r["run"]]["merge"][key]["scores_end"] == r["gt1"]["scores_end"] and
                  c10[r["run"]]["merge"][key]["ownsnap"] == r["gt1"]["ownsnap"] else "differs" for r in rows if r["level"] == "ref" and r["run"] in c10)
    sets = [("77 runs", lambda r: r["set"] == "emulation"), ("107 runs (ordinary runs; earlier called held-out)", lambda r: r["set"] == "emulation, held-out"),
            ("77 + 107 pooled", lambda r: r["set"] in ("emulation", "emulation, held-out")),
            ("K6 E2 (GOP)", lambda r: r["set"].startswith("K6 E2")), ("  K6 E2 GOP 500", lambda r: r["set"].startswith("K6 E2") and "gop500" in r["run"]),
            ("  K6 E2 GOP 2000", lambda r: r["set"].startswith("K6 E2") and "gop2000" in r["run"]),
            ("K6 E3 (CoDel / fq_codel)", lambda r: r["set"].startswith("K6 E3"))]
    L = [f"Event lists read {len(rows)}, errors {len(bad)}. Reference level, GT1 arm, against C10/rows.jsonl (end scores and own snapshots): {dict(chk)}.", "",
         "| data set | level | own events by | runs | events | events / min | own (leaf, event) pairs | end F1 | mean F1 | exact / true leaves | split leaves | "
         "clients outside (share) | wrong merges at the end | mixed groups |", "|---|---|---|" + "---|" * 11]
    out = []
    for sname, pred in sets:
        for lvl, lname in (("n5", "n = 5"), ("ref", "reference"), ("n6", "n = 6")):
            rs = [r for r in rows if r["level"] == lvl and pred(r)]
            if not rs:
                continue
            ev = sum(r["events"] for r in rs)
            mins = sum(r["duration"] for r in rs) / 60
            for arm, aname in (("gt1", "GT1"), ("plan", "plan rule")):
                it = [({"events": r["events"], "leaves": r["leaves"]}, r[arm]) for r in rs]
                e, mm = R7.fb_end_mean(it)
                fs = R7.frag_sum([y["frag"] for _, y in it])
                we = sum(y["wrong_end"] for _, y in it)
                pairs = sum(r["own_diff"]["own GT1" if arm == "gt1" else "own plan"] for r in rs)
                L.append(f"| {sname}{few(len(rs))} | {lname} | {aname} | {len(rs)} | {ev} | {ev / mins:.2f} | {pairs} | {f3(e)} | {f3(mm)} | "
                         f"{fs['exact']} / {fs['leaves']} | {fs['split']} | {fs['outside']} ({fs['outside'] / fs['clients']:.3f}) | {we} | {fs['mixed']} |")
                out.append({"set": sname, "level": lvl, "own": arm, "runs": len(rs), "events": ev, "ev_per_min": ev / mins, "own_pairs": pairs,
                            "end_F1": e, "mean_F1": mm, **fs, "wrong_end": we})
    (HERE / "tables-group.md").write_text("\n".join(L) + "\n")
    with open(HERE / "group.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    print("\n".join(L))


# ------------------------------------------------------------------------------------------- Part 6
def tick_tables():
    T = {r["run"]: r for r in jl(HERE / "tick-rows.jsonl") if "error" not in r}
    ref, d4 = {}, {}
    for f, dst in ((P1 / "B" / "rows.jsonl", ref), (HERE / "rows.jsonl", d4)):
        for x in open(f):
            if x[9:x.index('"', 9)] in T:
                r = json.loads(x)
                dst[r["run"]] = r["spans"]
    for run, r in T.items():
        r["frame_ok"] = (r["spans"]["frame-x1"] == ref[run]["v3-x1"] and r["spans"]["frame-n5"] == d4[run]["v3-n5"]
                         and r["spans"]["frame-n6"] == d4[run]["v3-n6"])
    S = [r for r in jl(SCR / "rows-tick.jsonl") if "error" not in r]
    grp = lambda run: "15" if "fps15" in run else "60" if "fps60" in run else "30"  # noqa: E731
    sets = [("frame", "frame interval", (("v3-n5", "n5"), ("v3-x1", "ref"), ("v3-n6", "n6"))),
            ("t25", "25 ms", (("t25-n5", "n5"), ("t25-n6", "n6"))), ("t50", "50 ms", (("t50-n5", "n5"), ("t50-n6", "n6")))]
    H = ["runs", "tick ms", "n intervals = ms", "GT-L P", "GT1 P", "onset R", "alarm-on R", "delay GT-L p50 / p90 ms", "FA / CLEAR h", "FA / wall h",
         "on at harm", "alarms", "empty ticks", "no-data ticks", "frames per tick p50"]
    L = [f"Runs with fixed-tick spans {len(T)}, scored {len(S)}. Frame-interval rebuild equal to the spans used for the frame-interval rows (B v3-x1, D4 v3-n5 / v3-n6) on "
         f"{sum(1 for r in T.values() if r.get('frame_ok'))} / {len(T)} runs.", "",
         "| fps | interval | level | " + " | ".join(H) + " |", "|---|---|---|" + "---|" * len(H)]
    res = {}
    for g in ("15", "30", "60"):
        rs = [r for r in S if grp(r["run"]) == g]
        for tk, tname, dets in sets:
            tick = [v for r in rs for v in T[r["run"]]["ticks"][tk].values()]
            Tms = sorted({round(1000 * v["T"]) for v in tick})
            n_ = sum(v["n"] for v in tick)
            emp = sum(v["empty"] for v in tick) / n_ if n_ else math.nan
            nod = sum(v["no_data"] for v in tick) / n_ if n_ else math.nan
            fr = [v["frames_p50"] for v in tick if v["frames_p50"] is not None]
            for det, lv in dets:
                x = m(agg(rs, det))
                nint = {"n5": 5, "n6": 6, "ref": 5.64}[lv]
                res[(g, tk, lv)] = x
                L.append(f"| {g}{few(x['runs'])} | {tname} | {lv} | {x['runs']} | {'/'.join(map(str, Tms))} | {'/'.join(f'{nint * t:.0f}' for t in Tms)} | "
                         f"{f3(x['P_L'])} | {f3(x['P_G1'])} | {f3(x['R'])} | {f3(x['AON'])} | {ms(x['D50'])} / {ms(x['D90'])} | {f2(x['FA_C'])} | "
                         f"{f2(x['FA_W'])} | {f3(x['HARM'])} | {x['n_al']:.0f} | {emp:.3f} | {nod:.3f} | {np.median(fr) if fr else '-'} |")
    L += ["", "Ratio to the 30 fps value (15 fps / 30 fps, 60 fps / 30 fps):", "",
          "| interval | level | delay p50: 15 / 30, 60 / 30 | delay p90: 15 / 30, 60 / 30 | FA / CLEAR h: 15 / 30, 60 / 30 | FA / wall h: 15 / 30, 60 / 30 |",
          "|---|---|---|---|---|---|"]
    rat = lambda a, b: f"{a / b:.2f}" if b and not math.isnan(a) and not math.isnan(b) and b > 0 else "-"  # noqa: E731
    for tk, tname, dets in sets:
        for _det, lv in dets:
            c = [res.get((g, tk, lv)) for g in ("15", "30", "60")]
            if None in c:
                continue
            L.append(f"| {tname} | {lv} | " + " | ".join(f"{rat(c[0][k], c[1][k])}, {rat(c[2][k], c[1][k])}" for k in ("D50", "D90", "FA_C", "FA_W")) + " |")
    (HERE / "tables-tick.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    {"det": det_tables, "group": group_tables, "tick": tick_tables}[sys.argv[1]]()
