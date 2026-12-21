#!/usr/bin/env python3
"""FREEZE-6 tables (items 3 and 5). Reads scratchpad f6/rows.jsonl (paper_score.py), F6/calm.jsonl (f6pass.py calm),
F6/join-table.md. Writes F6/tables.md and F6/tables.csv. Every table names its run list and run count.

    f6report.py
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
P1 = HERE.parent
sys.path[:0] = [str(P1 / "D4"), str(P1.parent / "paper-v1-2026-11-26" / "B3"), str(P1.parent.parent / "scripts")]
import d4report3 as R3  # noqa: E402

SCR = R3.SCR.parent / "f6"
K6 = "2026-11-27_0036_v4-K6"
f3, f2, ms, few, cell = R3.f3, R3.f2, R3.ms, R3.few, R3.cell
MAIN = [("f6:n6", "detector v3, n = 6 (frozen)")]
BASES = [("D2-gcc", "GCC overuse detector"), ("D4-rfc8382", "RFC 8382 bottleneck test"), ("D1-bw", "BBR bandwidth drop")]
VARS = [("f6:noF2", "without slope (F1 + loss)"), ("f6:noloss", "without loss (F1 + F2)"), ("f6:noF1", "without queueing delay (F2 + loss)"),
        ("f6:const", "loss replaced by a constant allowance (-1 per interval, paper scale)")]
ITEM5 = [("f6:nomask", "without the BBR phase masks"), ("f6:cap2h", "cap of g at 2 h"), ("f6:cap8h", "cap of g at 8 h")]
ALL, NOC = R3.ALL, R3.NOC


def jl(p):
    return [json.loads(x) for x in open(p) if x.strip()]


def agg(rows, det, flt=lambda f: True):
    a = R3.agg(rows, det, flt)
    ov, eps_end = [], 0
    for r in rows:
        for s, f in r["flows"].items():
            if flt(f) and det in f["det"]:
                ov += f["det"][det].get("overhang", [])
                eps_end += f["det"][det]["ep"]
    a["ov"], a["ep_all"] = ov, eps_end
    return a


def m(a):
    x = R3.m(a)
    x["OV50"], x["OV90"] = R3.O.pc(a["ov"], 50), R3.O.pc(a["ov"], 90)
    x["OV_share"] = len(a["ov"]) / a["ep_all"] if a["ep_all"] else math.nan
    return x


H = ["runs", "P rule C", "P rule O", "GT1 P", "shifted P rule C / O / GT1", "onset R (off)", "alarm-on R (off)", "delay p50 / p90 ms",
     "delay GT1 p50 / p90 ms", "FA rule C", "FA rule O", "on at harm GT-L (GT-Q)", "lead >= 0.5 / 1 s", "alarms / flow-h", "duration p50 s"]


def cells(y):
    return [str(y["runs"]), f3(y["P_C"]), f3(y["P_O"]), f3(y["P_G1"]), f"{f3(y['S_C'])} / {f3(y['S_O'])} / {f3(y['S_G1'])}",
            f"{f3(y['R'])} ({f3(y['R0'])})", f"{f3(y['AON'])} ({f3(y['AON0'])})", f"{ms(y['D50'])} / {ms(y['D90'])}",
            f"{ms(y['G50'])} / {ms(y['G90'])}", f2(y["FA_C"]), f2(y["FA_O"]), f"{f3(y['H_L'])} ({f3(y['H_Q'])})",
            f"{f3(y['lead_L'][2])} / {f3(y['lead_L'][3])}", f"{y['al_h']:.1f}", f2(y["dur50"])]


def main():
    rows = [r for r in jl(SCR / "rows.jsonl")]
    bad = [r["run"] for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    import b3
    stepb = set()
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            stepb.add((h["campaign"], h["run"]))
    b4 = {}
    for it in json.load(open(P1.parent / "paper-v1-2026-11-26" / "B4" / "runs.json")):
        name = it["path"].rstrip("/").split("/")[-1]
        b4[(it["path"].rstrip("/").split("/")[-2], name)] = it
    key = lambda r: (r["campaign"], r["run"])  # noqa: E731
    mainr = [r for r in rows if key(r) in stepb]
    k6 = [r for r in rows if r["campaign"] == K6]
    b4r = [r for r in rows if key(r) in b4]
    other = [r for r in rows if r not in mainr and r not in k6 and r not in b4r]
    L = ["# FREEZE-6 tables (detector v3 at n = 6, G 72, fixed 33 ms interval)", "",
         f"Scored rows {len(rows)} (errors {len(bad)}). Run lists: **main** = the 546 step-B runs without CAKE and the S2/A1 removed runs = "
         f"{len(mainr)} runs; **K6** = {len(k6)} non-gate K6 runs; **B4** = the B4 microbenchmark list without CAKE and the removed runs = "
         f"{len(b4r)} runs; unassigned {len(other)}.", "",
         "Columns: P rule C / rule O = one-unit precision against the corrected GT-L (CLEAR false starts / all false starts outside "
         "episodes); GT1 P = own window rule; shifted = 100 shifted copies (main detector only); onset / alarm-on recall with need_path on "
         "(off); delay from the GT-L onset and from the GT1 start; FA rule C per CLEAR flow-hour, rule O per flow-hour outside GT-L episodes; "
         "on at harm = GT-H 600 on GT-L episodes (GT-Q unit in brackets); lead on GT-L episodes. FEW = fewer than 3 runs.", ""]
    csvrows = []

    def table(title, listname, rs, dets, note=""):
        n_runs = len({key(r) for r in rs})
        L.extend([f"## {title}", "", f"Run list: {listname}, {n_runs} runs." + (f" {note}" if note else ""), "",
                  "| detector | flows | " + " | ".join(H) + " |", "|---|---|" + "---|" * len(H)])
        for det, name in dets:
            for fl, flt in (ALL, NOC):
                y = m(agg(rs, det, flt))
                L.append(f"| {name}{few(y['runs'])} | {fl} | " + " | ".join(cells(y)) + " |")
                csvrows.append({"table": title, "list": listname, "detector": det, "flows": fl, **{k: v for k, v in y.items() if not isinstance(v, list)}})
        L.append("")

    def groups(title, listname, gs, dets=MAIN, note=""):
        L.extend([f"## {title}", "", f"Run list: {listname}." + (f" {note}" if note else ""), "",
                  "| group | detector | flows | " + " | ".join(H) + " |", "|---|---|---|" + "---|" * len(H)])
        for gname, rs in gs:
            for det, name in dets:
                for fl, flt in (ALL, NOC):
                    y = m(agg(rs, det, flt))
                    L.append(f"| {gname}{few(y['runs'])} | {name} | {fl} | " + " | ".join(cells(y)) + " |")
                    csvrows.append({"table": title, "list": listname, "group": gname, "detector": det, "flows": fl,
                                    **{k: v for k, v in y.items() if not isinstance(v, list)}})
        L.append("")

    table("1. Main row, baselines and signal variants", "main", mainr, MAIN + BASES + VARS,
          "Baselines from the detector pass (frame-interval replay of the C++ detector; they have no interval of their own to fix).")
    by = lambda pred, rs=mainr: [r for r in rs if pred(r)]  # noqa: E731
    groups("2. By queue type", "main", [(q, by(lambda r, q=q: r["aqm"] == q)) for q in ("pfifo", "codel", "pie", "fq_codel", "red", "mixab")])
    groups("3. By congestion controller", "main", [("BBR", by(lambda r: "copa" not in r["run"])), ("Copa", by(lambda r: "copa" in r["run"]))])
    groups("4. By frame rate (fixed 33 ms interval at every rate)", "main",
           [("15 fps (M5 fps15)", by(lambda r: "fps15" in r["run"])), ("30 fps siblings (v3-C2 s030u070, v4-A2 def; pfifo / CoDel)", by(lambda r: cell(r["run"]) in R3.O.SIB30)),
            ("60 fps (M5 fps60)", by(lambda r: "fps60" in r["run"]))])
    gop = []
    for e, sib in (("E1 sburst", "v4-A2-sburst-def-"), ("E2 hhier", "v4-A4-hhier-def-")):
        ek = [r for r in k6 if r["run"].startswith("v4-" + e.split()[0])]
        qs = sorted({r["aqm"] for r in ek})
        for g in ("500", "1000", "2000"):
            if g == "1000":
                gop.append((f"{e} GOP 1000 (main-list default cells {sib}*, {'/'.join(qs)})", [r for r in mainr if r["run"].startswith(sib) and r["aqm"] in qs]))
            else:
                gop.append((f"{e} GOP {g} (K6)", [r for r in ek if f"gop{g}" in r["run"]]))
    groups("5. By GOP length", "K6 (E1 / E2) and the main-list default cells for GOP 1000", gop)
    # B4 microbenchmarks by family / variant
    fam = defaultdict(list)
    for r in b4r:
        it = b4[key(r)]
        fam[f"{it['family']} / {it['variant']}"].append(r)
    groups("6. B4 microbenchmark variations", f"B4, {len(b4r)} runs", sorted(fam.items()))
    rl = [r for r in b4r if "-nloss-" in r["run"] or "-neglossh-" in r["run"]]
    groups("7. Weak spots", "random loss from B4; join and persistent overload from main",
           [("random loss (nloss, neglossh)", rl), ("join (sjoin + hjoin)", by(lambda r: r["type"] in ("sjoin", "hjoin"))),
            ("persistent overload (spersist + g-persist)", by(lambda r: r["type"] in ("spersist", "g-persist")))])
    # item 5
    table("8. Item 5: without the BBR phase masks; cap of g at 2 h / 4 h (frozen) / 8 h", "main", mainr, MAIN + ITEM5)
    L += ["Time the alarm stays on after the end of a GT-L episode (episodes whose end lies inside an alarm span; main list, all flows):", "",
          "| detector | episodes ended with the alarm on (share) | overhang p50 / p90 s |", "|---|---|---|"]
    for det, name in MAIN + ITEM5:
        y = m(agg(mainr, det))
        L.append(f"| {name} | {f3(y['OV_share'])} | {f2(y['OV50'])} / {f2(y['OV90'])} |")
    L.append("")
    # calm runs
    C = [r for r in jl(HERE / "calm.jsonl")]
    cbad = [r["run"] for r in C if "error" in r]
    C = [r for r in C if "error" not in r]
    sets = [("emulation calm (B2 list)", lambda r: r["src"] == "emulation"), ("K6 gate calm", lambda r: r["src"] == "K6 gate calm"),
            ("simulation QUIC calm", lambda r: r["src"] == "simulation QUIC")]
    L += ["## 9. Calm runs", "", f"Run lists: " + ", ".join(f"{n} {len({r['run'] for r in C if s(r)})} runs" for n, s in sets) +
          f" (CAKE and removed runs out; errors {len(cbad)}). Cells: alarms per wall flow-hour; FA rule C per CLEAR flow-hour; FA rule O per "
          "flow-hour outside GT-L episodes. Baselines have no calm pass.", "",
          "| detector | flows | " + " | ".join(n for n, _ in sets) + " |", "|---|---|" + "---|" * len(sets)]
    for det, name in MAIN + VARS + ITEM5:
        dk = det.split(":")[1]
        for fl, flt in (ALL, NOC):
            cc = []
            for _n, sel in sets:
                w = c = o = al = fc = fo = 0.0
                for r in C:
                    if not sel(r):
                        continue
                    for s, x in r["flows"].items():
                        if not flt({"sub_ctrl": x["ctrl"]}):
                            continue
                        w += x["wall_s"]
                        c += x["clear_s"]
                        o += x["out_s"]
                        al += x[dk][0]
                        fc += x[dk][1]
                        fo += x[dk][2]
                cc.append(f"{al / (w / 3600):.2f}; {fc / (c / 3600):.2f}; {fo / (o / 3600):.2f}" if w and c and o else "-")
            L.append(f"| {name} | {fl} | " + " | ".join(cc) + " |")
    L.append("")
    jt = (HERE / "join-table.md").read_text() if (HERE / "join-table.md").exists() else ""
    L += ["## 10. Join runs at n = 6, per second since the join start (main list, sjoin 14 + hjoin 4 = 18 runs, all at 30 fps)", "", jt]
    (HERE / "tables.md").write_text("\n".join(L) + "\n")
    keys = sorted({k for r in csvrows for k in r})
    with open(HERE / "tables.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(csvrows)
    print("\n".join(L[:60]))


if __name__ == "__main__":
    main()
