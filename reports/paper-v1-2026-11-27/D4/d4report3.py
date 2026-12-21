#!/usr/bin/env python3
"""D4 version 3 tables. Reads scratchpad d4/rows3.jsonl, rows3-tick.jsonl, the old d4/rows.jsonl (Part 1c 'old'),
D4/calm3.jsonl, D4/tick-rows.jsonl, D4/group.csv. Writes D4/tables3.md and D4/det3.csv.

    d4report3.py
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import d4report as O  # noqa: E402  (helpers and the old aggregation)

SCR = O.SCR
P1 = O.P1
LV, BASES, NAME = O.LV, O.BASES, O.NAME
f3, f2, ms, few, cell, is_rl, jl = O.f3, O.f2, O.ms, O.few, O.cell, O.is_rl, O.jl
REMOVED = {r["run"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}
SUM = ("n", "in", "tp", "fp", "det", "ep", "aon", "clear_s", "fp_all", "out_s", "det0", "ep0", "aon0", "in_o", "fp_o",
       "fp_all_o", "out_s_o", "g1r", "g1_ep", "n_al")


def keep(r):
    return r["run"] not in REMOVED and r["aqm"] != "cake"


def main_run(r):
    return r["campaign"] != O.K6 and not is_rl(r["run"]) and keep(r)


def agg(rows, det, flt=lambda f: True):
    a = defaultdict(float)
    for k in ("lat", "g1_lat", "dur_al"):
        a[k] = []
    for k in ("hl", "hl_o", "hq"):
        a[k] = [0.0, 0.0, [0.0] * 4]
    runs = set()
    for r in rows:
        for s, f in r["flows"].items():
            if not flt(f) or det not in f["det"]:
                continue
            runs.add(r["run"])
            x = f["det"][det]
            for k in SUM:
                a[k] += x[k]
            a["t_all"] += f["t_all"]
            for k in ("lat", "g1_lat", "dur_al"):
                a[k] += x[k]
            for k in ("hl", "hl_o", "hq"):
                h = a[k]
                a[k] = [h[0] + x[k]["hn"], h[1] + x[k]["hon"], [u + v for u, v in zip(h[2], x[k]["lead"])]]
            sh = f["shift"].get(det)
            if sh:
                a["s_on"] = 1
                for k in ("n", "in", "fp", "fp_all", "g1r"):
                    a["s_" + k] += sh[k]
    a["runs"] = len(runs)
    return a


def q(u, v):
    return u / v if v else math.nan


def m(a):
    pc = O.pc
    hl, hlo, hq = a["hl"], a["hl_o"], a["hq"]
    return {"runs": a["runs"], "P_C": q(a["in"], a["in"] + a["fp"]), "P_O": q(a["in"], a["in"] + a["fp_all"]),
            "P_two": q(a["tp"], a["tp"] + a["fp"]), "P_G1": q(a["g1r"], a["n"]),
            "S_C": q(a["s_in"], a["s_in"] + a["s_fp"]) if a.get("s_on") else math.nan,
            "S_O": q(a["s_in"], a["s_in"] + a["s_fp_all"]) if a.get("s_on") else math.nan,
            "S_G1": q(a["s_g1r"], a["s_n"]) if a.get("s_on") else math.nan,
            "P_C_o": q(a["in_o"], a["in_o"] + a["fp_o"]), "P_O_o": q(a["in_o"], a["in_o"] + a["fp_all_o"]),
            "R": q(a["det"], a["ep"]), "AON": q(a["aon"], a["ep"]), "R0": q(a["det0"], a["ep0"]), "AON0": q(a["aon0"], a["ep0"]),
            "ep": a["ep"], "ep0": a["ep0"], "D50": pc(a["lat"], 50), "D90": pc(a["lat"], 90),
            "G50": pc(a["g1_lat"], 50), "G90": pc(a["g1_lat"], 90), "G_hit": q(len(a["g1_lat"]), a["g1_ep"]), "g1_ep": a["g1_ep"],
            "FA_C": q(a["fp"], a["clear_s"] / 3600), "FA_O": q(a["fp_all"], a["out_s"] / 3600), "FA_O_o": q(a["fp_all_o"], a["out_s_o"] / 3600),
            "H_L": q(hl[1], hl[0]), "hn_L": hl[0], "lead_L": [q(x, hl[0]) for x in hl[2]],
            "H_Lo": q(hlo[1], hlo[0]), "hn_Lo": hlo[0], "lead_Lo": [q(x, hlo[0]) for x in hlo[2]],
            "H_Q": q(hq[1], hq[0]), "hn_Q": hq[0], "lead_Q": [q(x, hq[0]) for x in hq[2]],
            "n_al": a["n_al"], "al_h": q(a["n_al"], a["t_all"] / 3600), "dur50": pc(a["dur_al"], 50), "dur90": pc(a["dur_al"], 90),
            "flow_h": a["t_all"] / 3600}


ALL, NOC = O.ALL, O.NOC


def calm(R, sel, det, flt):
    w = c = o = al = fc = fo = 0.0
    runs = set()
    for r in R:
        if "error" in r or not sel(r) or r.get("aqm") == "cake" or r["run"] in REMOVED:
            continue
        for s, x in r["flows"].items():
            if not flt({"sub_ctrl": x["ctrl"]}):
                continue
            runs.add(r["run"])
            w += x["wall_s"]
            c += x["clear_s"]
            o += x["out_s"]
            al += x[det][0]
            fc += x[det][1]
            fo += x[det][2]
    return {"runs": len(runs), "W": q(al, w / 3600), "C": q(fc, c / 3600), "O": q(fo, o / 3600), "wall_h": w / 3600, "clear_h": c / 3600,
            "out_h": o / 3600, "alarms": al, "fc": fc, "fo": fo}


def main():
    rows = [r for r in jl(SCR / "rows3.jsonl") if "error" not in r]
    bad = [r["run"] for r in jl(SCR / "rows3.jsonl") if "error" in r]
    mainr = [r for r in rows if main_run(r)]
    old = {r["run"]: r for r in jl(SCR / "rows.jsonl") if "error" not in r}
    oldmain = [old[r["run"]] for r in mainr if r["run"] in old]
    L = [f"Scored rows {len(rows)} (errors {len(bad)}{': ' + ', '.join(bad) if bad else ''}). Main list {len(mainr)} runs "
         f"(546 step-B runs without the runs of S2/A1-removed-runs.csv and CAKE). K6 and random-loss runs only in the breakdowns.", ""]
    csvrows = []
    # ---------------------------------------------------------------- Part 1b
    flows = [f for r in mainr for f in r["flows"].values()]
    eo = [f["ep_old"] for f in flows if not f["sub_ctrl"]]
    en = [f["ep_new"] for f in flows if not f["sub_ctrl"]]
    du = [x for f in flows for x in f["dur_new"]]
    duo = []
    L += ["## 1b. Episodes before / after the correction (main list, video flows; sub-ctrl has no GT-L episode)", "",
          "| | before | after |", "|---|---|---|",
          f"| episodes (onset >= warm-up) | {sum(eo)} | {sum(en)} |",
          f"| absorbed into a previous episode | - | {sum(f['absorbed'] for f in flows)} (filter-off view: {sum(f['absorbed0'] for f in flows)}) |",
          f"| per flow p10 / p50 / p90 | {np.percentile(eo, 10):.0f} / {np.percentile(eo, 50):.0f} / {np.percentile(eo, 90):.0f} | "
          f"{np.percentile(en, 10):.0f} / {np.percentile(en, 50):.0f} / {np.percentile(en, 90):.0f} |",
          f"| per flow mean | {np.mean(eo):.1f} | {np.mean(en):.1f} |",
          f"| duration p10 / p50 / p90 s (after) | | {np.percentile(du, 10):.2f} / {np.percentile(du, 50):.2f} / {np.percentile(du, 90):.2f} |",
          f"| harmful episodes (GT-H 600 on GT-L episodes) | {sum(f['hl_n_old'] for f in flows)} | {sum(f['hl_n'] for f in flows)} |", ""]
    # ---------------------------------------------------------------- Part 1c
    L += ["## 1c. Reference level: old truth (stored GT-L, old definitions) against the corrected GT-L, same definitions", "",
          "| detector | flows | precision (two units, old def.) old / new | onset recall old / new | alarm-on recall old / new | delay p50 / p90 ms old / new |",
          "|---|---|---|---|---|---|"]
    for det, name in [("v3-x1", NAME["v3-x1"]), *BASES]:
        for fl, flt in (ALL, NOC):
            a = O.m(O.agg(oldmain, det, flt))
            b = m(agg(mainr, det, flt))
            L.append(f"| {name} | {fl} | {f3(a['P_L'])} / {f3(b['P_two'])} | {f3(a['R'])} / {f3(b['R'])} | {f3(a['AON'])} / {f3(b['AON'])} | "
                     f"{ms(a['D50'])} / {ms(a['D90'])} → {ms(b['D50'])} / {ms(b['D90'])} |")
    L.append("")
    # ---------------------------------------------------------------- Part 2
    x = m(agg(mainr, "v3-x1"))
    xo = O.m(O.agg(oldmain, "v3-x1"))
    L += ["## 2. New definitions at the reference level, old and new value (all flows)", "",
          "| measure | old | new |", "|---|---|---|",
          f"| a) precision as used so far (episodes detected / (that + false starts), stored GT-L) | {f3(xo['P_L'])} | - |",
          f"| a) precision in one unit, rule C (CLEAR false starts): stored GT-L / corrected GT-L | {f3(x['P_C_o'])} | {f3(x['P_C'])} |",
          f"| a) precision in one unit, rule O (all false starts outside episodes): stored / corrected | {f3(x['P_O_o'])} | {f3(x['P_O'])} |",
          f"| d) FA per flow-hour outside episodes (rule O): stored / corrected; old 'wall-clock' rate (T1b Q3) | {f2(x['FA_O_o'])} (wall {f2(xo['FA_W'])}) | {f2(x['FA_O'])} |",
          f"| b) on at harm, GT-H 600 on GT-Q episodes (old unit, {x['hn_Q']:.0f} episodes) | {f3(x['H_Q'])} | - |",
          f"| b) on at harm, GT-H 600 on GT-L episodes: stored ({x['hn_Lo']:.0f}) / corrected ({x['hn_L']:.0f}) | {f3(x['H_Lo'])} | {f3(x['H_L'])} |",
          f"| b) lead >= 0 / 0.5 / 1 s, GT-Q unit | {' / '.join(f3(v) for v in (x['lead_Q'][0], x['lead_Q'][2], x['lead_Q'][3]))} | - |",
          f"| b) lead >= 0 / 0.5 / 1 s, GT-L unit stored / corrected | {' / '.join(f3(v) for v in (x['lead_Lo'][0], x['lead_Lo'][2], x['lead_Lo'][3]))} | "
          f"{' / '.join(f3(v) for v in (x['lead_L'][0], x['lead_L'][2], x['lead_L'][3]))} |",
          f"| c) precision against GT1: T1b Q7 (GT-Q W and d_obs, flows with GT-Q) / own window rule (all flows) | {f3(xo['P_G1'])} | {f3(x['P_G1'])} |", ""]
    # ---------------------------------------------------------------- Part 3
    dets = [*LV, *BASES]

    def block(title, head, fn, note=""):
        L.extend([f"### {title}", ""] + ([note, ""] if note else []) + ["| detector | flows | " + " | ".join(head) + " |", "|---|---|" + "---|" * len(head)])
        for det, name in dets:
            for fl, flt in (ALL, NOC):
                y = m(agg(mainr, det, flt))
                L.append(f"| {name} | {fl} | " + " | ".join(fn(y)) + " |")
                csvrows.append({"table": title, "group": "main", "detector": det, "flows": fl, **{k: v for k, v in y.items() if not isinstance(v, list)}})
        L.append("")

    L += ["## 3. Detector columns, corrected GT-L (main list)", ""]
    block("3a. Precision", ["GT-L, rule C", "GT-L, rule O", "GT1 (own window rule)", "shifted random: GT-L rule C / rule O", "shifted random: GT1"],
          lambda y: [f3(y["P_C"]), f3(y["P_O"]), f3(y["P_G1"]), f"{f3(y['S_C'])} / {f3(y['S_O'])}", f3(y["S_G1"])],
          "Shifted random alarms only for the three levels; baselines '-'.")
    block("3b. Recall", ["episodes (filter on)", "onset recall", "alarm-on recall", "episodes (filter off)", "onset recall, off", "alarm-on recall, off"],
          lambda y: [f"{y['ep']:.0f}", f3(y["R"]), f3(y["AON"]), f"{y['ep0']:.0f}", f3(y["R0"]), f3(y["AON0"])])
    block("3c. Delay", ["GT-L onset p50 / p90 ms", "GT1 episodes on the path", "GT1 share matched", "GT1 start p50 / p90 ms"],
          lambda y: [f"{ms(y['D50'])} / {ms(y['D90'])}", f"{y['g1_ep']:.0f}", f3(y["G_hit"]), f"{ms(y['G50'])} / {ms(y['G90'])}"])
    block("3e. On at harm and lead (GT-H 600; GT-L unit, corrected; GT-Q unit)", ["harmful GT-L episodes", "on at harm (GT-L)", "lead >= 0 / 0.25 / 0.5 / 1 s (GT-L)",
                                                                                 "on at harm (GT-Q unit)", "lead >= 0 / 0.5 / 1 s (GT-Q unit)"],
          lambda y: [f"{y['hn_L']:.0f}", f3(y["H_L"]), " / ".join(f3(v) for v in y["lead_L"]), f3(y["H_Q"]),
                     " / ".join(f3(v) for v in (y["lead_Q"][0], y["lead_Q"][2], y["lead_Q"][3]))])
    block("3f. Alarms", ["flow-hours", "alarm starts", "per flow-hour", "duration p50 / p90 s"],
          lambda y: [f"{y['flow_h']:.1f}", f"{y['n_al']:.0f}", f"{y['al_h']:.1f}", f"{f2(y['dur50'])} / {f2(y['dur90'])}"])
    R = jl(HERE / "calm3.jsonl")
    cbad = [r["run"] for r in R if "error" in r]
    CS = [("emulation calm", lambda r: r["src"] == "emulation"), ("K6 gate calm", lambda r: r["src"] == "K6 gate calm"),
          ("simulation QUIC calm", lambda r: r["src"] == "simulation QUIC")]
    L += ["### 3d. False alarms (rule C per CLEAR flow-hour, rule O per flow-hour outside GT-L episodes)", "",
          f"Calm runs: d4calm3.py, GT3 source B with need_path, chains merged (errors: {', '.join(cbad) if cbad else 'none'}). "
          "Calm cells: alarms per wall flow-hour; rule C; rule O (runs). Baselines: no calm pass ('-').", "",
          "| detector | flows | test runs: rule C | test runs: rule O | " + " | ".join(n for n, _ in CS) + " |", "|---|---|---|---|" + "---|" * len(CS)]
    for det, name in dets:
        for fl, flt in (ALL, NOC):
            y = m(agg(mainr, det, flt))
            cc = [calm(R, sel, det, flt) if det in dict(LV) else None for _, sel in CS]
            L.append(f"| {name} | {fl} | {f2(y['FA_C'])} | {f2(y['FA_O'])} | " +
                     " | ".join(f"{f2(c['W'])}; {f2(c['C'])}; {f2(c['O'])} ({c['runs']})" if c and c["runs"] else "-" for c in cc) + " |")
    L.append("")
    ch = {n: calm(R, sel, "v3-x1", ALL[1]) for n, sel in CS}
    L += ["Calm flow-hours (wall / CLEAR / outside episodes) and alarm counts at the reference: " +
          ", ".join(f"{n} {c['wall_h']:.1f} / {c['clear_h']:.1f} / {c['out_h']:.1f} h, {c['alarms']:.0f} alarms ({c['fc']:.0f} C, {c['fo']:.0f} O)" for n, c in ch.items()) + ".", ""]
    # ---------------------------------------------------------------- breakdowns
    H3 = ["runs", "P rule C", "P rule O", "GT1 P", "onset R", "alarm-on R", "onset R off", "delay GT-L p50 / p90", "delay GT1 p50 / p90",
          "FA rule C", "FA rule O", "FA rule C no sub-ctrl"]

    def brk(title, groups, note=""):
        L.extend([f"### {title}", ""] + ([note, ""] if note else []) + ["| group | level | " + " | ".join(H3) + " |", "|---|---|" + "---|" * len(H3)])
        for gname, rs in groups:
            for det, name in LV:
                y = m(agg(rs, det))
                z = m(agg(rs, det, NOC[1]))
                L.append(f"| {gname}{few(y['runs'])} | {name} | {y['runs']} | {f3(y['P_C'])} | {f3(y['P_O'])} | {f3(y['P_G1'])} | {f3(y['R'])} | {f3(y['AON'])} | "
                         f"{f3(y['R0'])} | {ms(y['D50'])} / {ms(y['D90'])} | {ms(y['G50'])} / {ms(y['G90'])} | {f2(y['FA_C'])} | {f2(y['FA_O'])} | {f2(z['FA_C'])} |")
                csvrows.append({"table": title, "group": gname, "detector": det, "flows": "with sub-ctrl", **{k: v for k, v in y.items() if not isinstance(v, list)}})
        L.append("")

    L += ["## 3. Breakdowns (columns a-d, all flows; last column rule C without sub-ctrl; FEW = fewer than 3 runs)", ""]
    by = lambda pred, rs=mainr: [r for r in rs if pred(r)]  # noqa: E731
    brk("3g. Queue type", [(qq, by(lambda r, qq=qq: r["aqm"] == qq)) for qq in ("pfifo", "codel", "pie", "fq_codel", "red", "mixab")],
        "mixab = the mixed-queue topology (own row).")
    brk("3h. Congestion controller", [("BBR", by(lambda r: "copa" not in r["run"])), ("Copa", by(lambda r: "copa" in r["run"]))])
    fps = [("15 fps (M5 fps15, v3 + v4)", by(lambda r: "fps15" in r["run"])),
           ("30 fps siblings (v3-C2 s030u070 + v4-A2 def, pfifo / CoDel)", by(lambda r: cell(r["run"]) in O.SIB30)),
           ("60 fps (M5 fps60, v3 + v4)", by(lambda r: "fps60" in r["run"]))]
    brk("3i. Frame rate", fps, "The persistence rule of GT-L depends on the frame rate: 4 of 5 frames at 30 fps, 2 of 2 at 15 fps, "
        "6 of 9 at 60 fps (user, D4 v3). The truth's own time scale therefore differs between the rows.")
    k6 = [r for r in rows if r["campaign"] == O.K6 and keep(r)]
    gop = []
    for e, sib in (("E1 sburst", "v4-A2-sburst-def-"), ("E2 hhier", "v4-A4-hhier-def-")):
        ek = [r for r in k6 if r["run"].startswith("v4-" + e.split()[0])]
        qs = sorted({r["aqm"] for r in ek})
        for g in ("500", "1000", "2000"):
            if g == "1000":
                gop.append((f"{e} GOP 1000 (default sibling {sib}*, {'/'.join(qs)})", [r for r in mainr if r["run"].startswith(sib) and r["aqm"] in qs]))
            else:
                gop.append((f"{e} GOP {g} (K6)", [r for r in ek if f"gop{g}" in r["run"]]))
    brk("3j. GOP length", gop)
    gate = {cell(r["run"]) for r in R if r.get("src") == "K6 gate calm"}
    L += ["K6 calm gate runs per GOP (alarms / wall h; rule C; rule O):", "", "| GOP | runs | " + " | ".join(n for _, n in LV) + " |", "|---|---|" + "---|" * len(LV)]
    for g, names in (("500", O.GOPCALM["500"]), ("1000 (the other gate runs)", tuple(sorted(gate - set(O.GOPCALM["500"]) - set(O.GOPCALM["2000"])))),
                     ("2000", O.GOPCALM["2000"])):
        cc = [calm(R, lambda r, nm=names: cell(r["run"]) in nm, det, ALL[1]) for det, _ in LV]
        L.append(f"| {g}{few(cc[0]['runs'])} | {cc[0]['runs']} | " + " | ".join(f"{f2(c['W'])}; {f2(c['C'])}; {f2(c['O'])}" for c in cc) + " |")
    L.append("")
    rl = [r for r in rows if is_rl(r["run"]) and keep(r)]
    weak = [("random loss (B4 rows: nloss s030u070 / def, neglossh def)", rl), ("join (sjoin + hjoin)", by(lambda r: r["type"] in ("sjoin", "hjoin"))),
            ("persistent overload (spersist + g-persist)", by(lambda r: r["type"] in ("spersist", "g-persist")))]
    brk("3k. Weak spots", weak, "Random-loss runs have no GT-L episode: only the false-alarm columns carry information.")
    # ---------------------------------------------------------------- Part 4 (fixed tick)
    T = {r["run"]: r for r in jl(HERE / "tick-rows.jsonl") if "error" not in r}
    ST = [r for r in jl(SCR / "rows3-tick.jsonl") if "error" not in r and keep(r)]
    grp = lambda run: "15" if "fps15" in run else "60" if "fps60" in run else "30"  # noqa: E731
    sets = [("frame", "frame interval", (("v3-n5", "n5"), ("v3-x1", "ref"), ("v3-n6", "n6"))),
            ("t25", "25 ms", (("t25-n5", "n5"), ("t25-n6", "n6"))), ("t50", "50 ms", (("t50-n5", "n5"), ("t50-n6", "n6")))]
    H = ["runs", "n intervals = ms", "P rule C", "P rule O", "GT1 P", "onset R", "alarm-on R", "delay p50 / p90 ms", "FA rule C", "FA rule O",
         "on at harm (GT-L)", "alarms", "empty ticks", "no-data ticks", "frames per tick p50"]
    L += ["## 4. Fixed measurement interval (frame-rate cells; FEW notice on every row: 8 runs at 15 and 60 fps, 14 at 30 fps)", "",
          "| fps | interval | level | " + " | ".join(H) + " |", "|---|---|---|" + "---|" * len(H)]
    res = {}
    for g in ("15", "30", "60"):
        rs = [r for r in ST if grp(r["run"]) == g]
        for tk, tname, ds in sets:
            tick = [v for r in rs for v in T[r["run"]]["ticks"][tk].values()]
            Tms = sorted({round(1000 * v["T"]) for v in tick})
            n_ = sum(v["n"] for v in tick)
            fr = [v["frames_p50"] for v in tick if v["frames_p50"] is not None]
            for det, lv in ds:
                y = m(agg(rs, det))
                res[(g, tk, lv)] = y
                nint = {"n5": 5, "n6": 6, "ref": 5.64}[lv]
                L.append(f"| {g} (few runs: {y['runs']}) | {tname} | {lv} | {y['runs']} | {'/'.join(f'{nint * t:.0f}' for t in Tms)} | {f3(y['P_C'])} | {f3(y['P_O'])} | "
                         f"{f3(y['P_G1'])} | {f3(y['R'])} | {f3(y['AON'])} | {ms(y['D50'])} / {ms(y['D90'])} | {f2(y['FA_C'])} | {f2(y['FA_O'])} | {f3(y['H_L'])} | "
                         f"{y['n_al']:.0f} | {sum(v['empty'] for v in tick) / n_:.3f} | {sum(v['no_data'] for v in tick) / n_:.3f} | {np.median(fr) if fr else '-'} |")
    rat = lambda u, v: f"{u / v:.2f}" if v and not math.isnan(u) and not math.isnan(v) and v > 0 else "-"  # noqa: E731
    L += ["", "Ratio to the 30 fps value (15 / 30, 60 / 30):", "", "| interval | level | delay p50 | delay p90 | FA rule C | FA rule O |", "|---|---|---|---|---|---|"]
    for tk, tname, ds in sets:
        for _d, lv in ds:
            c = [res.get((g, tk, lv)) for g in ("15", "30", "60")]
            if None in c:
                continue
            L.append(f"| {tname} | {lv} | " + " | ".join(f"{rat(c[0][k], c[1][k])}, {rat(c[2][k], c[1][k])}" for k in ("D50", "D90", "FA_C", "FA_O")) + " |")
    L.append("")
    (HERE / "tables3.md").write_text("\n".join(L) + "\n")
    keys = sorted({k for r in csvrows for k in r})
    with open(HERE / "det3.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(csvrows)
    print("\n".join(L))


if __name__ == "__main__":
    main()
