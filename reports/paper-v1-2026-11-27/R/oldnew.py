#!/usr/bin/env python3
"""Effect of the list change (note "One list ...", part C; user 2026-12-01): old lists against new lists with the SAME
detector and scoring everywhere, so that only the lists change. Reading only, one core, no run.

Detector and rule: the 2026-12-01 detector (rescore/spans.jsonl n6) and the confirmed rule (PRE 0.5 s, window to the
end of the GT-L period; GT-H 0.6 s), per-flow tallies of Main(fork) (analysis-cache/.../rnew/flows.jsonl, R/rnew.py
score), measures by rnew.measures unchanged (configuration = cfg_of; repetitions and video flows summed, then the mean
over configurations). Grouping: rescore/rows-emu.jsonl (current detector, variant S), measures as R/cfg.py.
Note: the published tables used the frozen detector; here both list columns use the current one.

Lists:
  old detection  = the published main list, R/inv.csv tag "(1) detection main" (F6 main_items, 539 runs)
  old grouping   = R/inv.csv tag "(2) grouping list" (184 runs: dev 77 + held-out 107)
  new            = R/lists-final.csv D (946 runs) / G (276 runs), K7 included
  added groups   = runs of the new list outside the old one, by their R/inv.csv category (K7 runs: "K7")

    oldnew.py   -> R/oldnew.md, R/oldnew/*.csv
"""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402
import rnew as RN  # noqa: E402

CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = HERE / "oldnew"
GMETH = (("v2", "ours (variant S)"), ("rfc8382", "RFC 8382 (corrected)"), ("hayes", "Hayes et al. (corrected)"), ("dcw", "DCW"),
         ("dc_sbd", "dcSBD (FlowBot code, side)"), ("rmcat_sbd", "RFC 8382 SBD (FlowBot code, side)"),
         ("one", "all in one group"), ("alone", "every client alone"))
KS = (1, 3, 5, 10)


def f3(x):
    return "-" if x is None else f"{x:.3f}"


def det_cols(o):
    dd = o["dist"] or {"Q50": None, "Q90": None}
    v = lambda t: None if t is None else t[0]  # noqa: E731
    return {"P_C": v(o["P_C"]), "P_O": v(o["P_O"]), "new_alarm": v(o["newR"]), "alarm_on": v(o["AON"]),
            "ton_p50_ms": None if dd["Q50"] is None else 1000 * dd["Q50"], "ton_p90_ms": None if dd["Q90"] is None else 1000 * dd["Q90"],
            "FA_C": v(o["FA_C"]), "FA_O": v(o["FA_O"]), "on_at_harm": v(o["H0.6_hon"]), "lead05": v(o["H0.6_l05b"]),
            "lead1": v(o["H0.6_l1b"]), "cfg_ev": o["cfg_ev"], "cfg_fa": o["cfg_fa"]}


def grp_cols(rows, m):
    rs = [r for r in rows if m in r["methods"]]
    by = defaultdict(list)
    for r in rs:
        by[CF.cfg_of(r["run"])].append(r)
    per = []
    for c, xs in by.items():
        a = CF.measure([x for r in xs for x in CF.entries(r, m, None)])
        if a is None:
            continue
        v = {k: a[k] for k in ("F1", "ARI", "exact", "outside")}
        fr = [r["methods"][m]["frag"] for r in xs]
        v["ungrouped_end"] = sum(f["outside"] for f in fr) / max(1, sum(f["clients"] for f in fr))
        for k in KS:
            e = CF.measure([x for r in xs for x in CF.entries(r, m, k)])
            v[f"exact@{k}"] = None if e is None else e["exact"]
        per.append(v)
    out = {k: (float(np.mean([p[k] for p in per if p[k] is not None])) if any(p[k] is not None for p in per) else None)
           for k in (per[0] if per else {})}
    out["cfgs"], out["runs"] = len(per), len(rs)
    return out


def main():
    OUT.mkdir(exist_ok=True)
    inv = {(r["campaign"], r["run"]): r for r in csv.DictReader(open(HERE / "inv.csv"))}
    lst = list(csv.DictReader(open(HERE / "lists-final.csv")))
    D = {(r["campaign"], r["run"]) for r in lst if r["D"] == "True"}
    G = {(r["campaign"], r["run"]) for r in lst if r["G"] == "True"}
    hours = {(r["campaign"], r["run"]): float(r["hours"]) for r in lst}
    old_D = {k for k, r in inv.items() if "(1) detection main" in r["where"]}
    old_G = {k for k, r in inv.items() if "(2) grouping list" in r["where"]}

    def label(k):
        if "K7" in k[0]:
            return "K7 (new campaign)"
        c = inv.get(k, {}).get("category", "?")
        return c.split(" [")[0]
    M = RN.meta()
    rows = [r for r in RN.jl(CR / "rnew" / "flows.jsonl") if (r["campaign"], r["run"]) in M and "error" not in r]
    L = ["# Effect of the list change: old lists against new lists, same detector and rule", "",
         "R/oldnew.py (reading only). Detector of 2026-12-01 and the confirmed rule on both sides (only the lists change); "
         "per-flow tallies analysis-cache/.../rnew/flows.jsonl (R/rnew.py), measures rnew.measures unchanged (mean over "
         "configurations, repetitions and video flows summed). Grouping: rescore/rows-emu.jsonl (current detector, variant S), "
         "R/cfg.py measures at each leaf's last own event. All values measured [M]; '-' = not computable (no configuration of "
         "the group has the needed period or start).", ""]
    # sizes
    def size(S):
        cf = {CF.cfg_of(k[1]) for k in S}
        return len(cf), len(S), sum(hours.get(k, 0) for k in S)
    old_D_in = old_D & D
    L += ["## Size of the lists", "", "| list | configurations | runs | hours |", "|---|---|---|---|"]
    for name, S in (("old detection (published main)", old_D), ("new detection D", D), ("old grouping", old_G), ("new grouping G", G)):
        c, n, h = size(S)
        L.append(f"| {name} | {c} | {n} | {h:.1f} |")
    L += ["", f"Old detection runs no longer in D: {len(old_D - D)} {sorted(k[1] for k in old_D - D)[:6]}; old grouping runs no "
          f"longer in G: {len(old_G - G)} {sorted(k[1] for k in old_G - G)[:6]}.", ""]
    # detection
    added = defaultdict(set)
    for k in D - old_D:
        added[label(k)].add(k)
    sets = [("old list", old_D_in), ("new list", D)] + [(f"added: {g}", s) for g, s in sorted(added.items(), key=lambda x: -len(x[1]))]
    COLS = ["P_C", "P_O", "new_alarm", "alarm_on", "ton_p50_ms", "ton_p90_ms", "FA_C", "FA_O", "on_at_harm", "lead05", "lead1"]
    csvrows = []
    L += ["## Detection (main rule)", "",
          "Columns: precision rule C / rule O; new alarm (share of periods with an alarm start in the window, the new rule's onset "
          "recall); alarm on; time to ON p50 / p90 ms; false alarms per CLEAR flow-hour (C) and per flow-hour outside periods (O); "
          "alarm on at harm (GT-H 0.6 s); lead >= 0.5 s / >= 1 s. cfg = configurations with a stimulus / with false-alarm time.", ""]
    for det, name in RN.DETS:
        L += [f"### {name}", "", "| set | runs | cfg ev / fa | " + " | ".join(COLS) + " |", "|---|---|---|" + "---|" * len(COLS)]
        for sname, S in sets:
            o = RN.measures(rows, M, det, (lambda S: lambda k: k in S)(S))
            c = det_cols(o)
            if not c["cfg_ev"] and not c["cfg_fa"]:
                L.append(f"| {sname} | {len(S)} | 0 / 0 | " + " | ".join("-" for _ in COLS) + " |")
                continue
            L.append(f"| {sname} | {len(S)} | {c['cfg_ev']} / {c['cfg_fa']} | " +
                     " | ".join(("-" if c[k] is None else f"{c[k]:.0f}") if k.startswith("ton") else
                                (("-" if c[k] is None else f"{c[k]:.2f}") if k.startswith("FA") else f3(c[k])) for k in COLS) + " |")
            csvrows.append({"part": "detection", "detector": name, "set": sname, "runs": len(S), **c})
        L.append("")
    # grouping (testbed)
    grows = [json.loads(x) for x in (CR / "rescore" / "rows-emu.jsonl").read_text().splitlines() if x.strip()]
    grows = [r for r in grows if "error" not in r]
    gk = {}
    for r in grows:
        hits = [k for k in G if k[1] == r["run"]]
        gk[r["run"]] = hits[0] if hits else None
    oldG_names = {k[1] for k in old_G & G}
    gadded = defaultdict(set)
    for k in G - old_G:
        gadded[label(k)].add(k[1])
    gsets = [("old list", oldG_names), ("new list", {k[1] for k in G})] + \
            [(f"added: {g}", s) for g, s in sorted(gadded.items(), key=lambda x: -len(x[1]))]
    GC = ["F1", "ARI", "exact", "outside", "ungrouped_end"] + [f"exact@{k}" for k in KS]
    L += ["## Grouping on the testbed (current detector, variant S, at each leaf's last own event)", "",
          "outside = size-weighted share of a leaf's clients in no group at its last own event; ungrouped_end = clients in no "
          "group of >= 2 at run end; exact@k after the leaf's k-th own event.", ""]
    for m, name in GMETH:
        L += [f"### {name}", "", "| set | configurations | runs | " + " | ".join(GC) + " |", "|---|---|---|" + "---|" * len(GC)]
        for sname, S in gsets:
            o = grp_cols([r for r in grows if r["run"] in S], m)
            L.append(f"| {sname} | {o['cfgs']} | {o['runs']} | " + " | ".join(f3(o.get(k)) for k in GC) + " |")
            csvrows.append({"part": "grouping", "detector": name, "set": sname, "runs": o["runs"], **o})
        L.append("")
    # FlowBot on the testbed: only the old 184 runs, events of the frozen detector
    L += ["### FlowBot (paper's 2-input model fi02; retrained fbr_owdslr) - old list only, events of the FROZEN detector", "",
          "analysis-cache/.../fbr/rows-fi02.jsonl, rows-fbr.jsonl hold the 184 old grouping runs, read at the frozen detector's event "
          "closes; no rows for the 92 added runs or for the current detector's events. Not comparable with the rows above "
          "(other event closes); shown for completeness.", "",
          "| model | configurations | runs | " + " | ".join(GC) + " |", "|---|---|---|" + "---|" * len(GC)]
    for f, key, name in (("rows-fi02.jsonl", "fi02", "FlowBot fi02"), ("rows-fbr.jsonl", "fbr", "FlowBot retrained")):
        rr = [json.loads(x) for x in (CR / "fbr" / f).read_text().splitlines() if x.strip()]
        rr = [r for r in rr if r.get("set", "").startswith("emulation") and r.get("methods")]
        o = grp_cols(rr, key)
        L.append(f"| {name} | {o['cfgs']} | {o['runs']} | " + " | ".join(f3(o.get(k)) for k in GC) + " |")
    L += ["", "## Grouping at scale (simulation)", "",
          "Not computable as old against new with one detector: every simulation row is from the frozen detector (the d1201 pass "
          "is pending), and the only configurations the new list adds at scale (C2 300-client L50 / L100 / uneven, 6 "
          "configurations, 12 runs) have no event lists at any detector version. The dense sets (C2 L10 300, C3 / C4 1000) were "
          "already in the simulation rows; R/sec75-data.md B gives them per client count. To be redone after d1201.", "",
          "## Added groups: what cannot be computed", "",
          "False-alarm-only groups (calm, negcalm, nloss, neglossh, sshortrfc) have no GT-L period: they enter FA C / FA O only; "
          "precision, recall, time to ON and harm columns show '-' for them, and the mean over configurations of the full "
          "list simply does not include them in those columns (each measure averages over the configurations where it is "
          "defined; 'cfg ev / fa' gives the counts)."]
    (HERE / "oldnew.md").write_text("\n".join(L) + "\n")
    keys = sorted({k for r in csvrows for k in r}, key=lambda k: (k not in ("part", "detector", "set", "runs"), k))
    with open(OUT / "oldnew.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        for r in csvrows:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items() if k in keys and not isinstance(v, (set, frozenset))})
    print("\n".join(L[:20]))


if __name__ == "__main__":
    main()
