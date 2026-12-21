#!/usr/bin/env python3
"""Inventory of the healthy runs against the paper's lists (task 2026-12-01). Reading only; no run, no new score.

Universe:
  emulation  = reports/inventory-2026-11-26/runs.csv (scanner output; K6 was made after it) with S1's usable rule
               (S1/s1.py usable: manifest done, raw logs complete, campaign run, not replaced by a rerun), plus the K6
               campaign folder (manifest 'done'; its 10 gate calm runs are gate runs, used in the calm list), and the K7 campaign
               folder(s) .runs/*_v4-K7 the same way (attributes of new K7 cells: R/k7prep.py s1_attrs);
  simulation = the same runs.csv, column usable == True (sim inventory 2026-11-26, unchanged).
Lists:
  (1) detection main list: F6/f6curve.main_items (539);
  (2) grouping list: analysis-cache s2b/build-n6.jsonl sets 'emulation' + 'emulation, held-out' (184; HO-Kn- names = the
      same folder);
  (3) separate blocks: F6 'B4' and 'K6' lists (analysis-cache f6/rows.jsonl, the scored rows of main + K6 + B4), the calm
      list (F6/calm.jsonl), the 'together' list (C11/runs.json), K6 grouping E2 / E3 (s2b sets), the simulation grouping
      sets (analysis-cache simgv/build.jsonl, the paper's simulation lists), S2 A1 removed runs (fb*, CAKE);
  (4) nowhere.
Values for groups outside (1) / (2): detection row from the existing f6 rows (frozen n = 6, video flows, paper_score),
calm row from F6/calm.jsonl, grouping row from the existing rows (s2c K6 E2 / E3); otherwise 'not scored'.

    inv.py   -> R/inv.md, R/inv.csv (one row per run)
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = P1.parent
Q = REP.parent
sys.path[:0] = [str(HERE), str(P1 / "F6"), str(P1 / "D4"), str(P1 / "S1")]
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
K6 = Q / ".runs" / "2026-11-27_0036_v4-K6"


def k7_dirs():
    """K7 campaign folders (scripts/run_k7_campaign.sh: .runs/<ts>_v4-K7), quiclab then the external disk"""
    return sorted({*Q.glob(".runs/*_v4-K7"), *Path("/mnt/sbddisk/quiclab").glob(".runs/*_v4-K7")}, key=lambda p: p.name)


def cellname(n):
    return re.sub(r"-r\d+$", "", re.sub(r"^HO-K\d-", "", n))


def jl(p):
    return [json.loads(x) for x in open(p) if x.strip()]


def universe():
    import s1
    R = list(csv.DictReader(open(REP / "inventory-2026-11-26" / "runs.csv")))
    emu = [r for r in R if r["source"] == "emulation"]
    repl = {r["name"] for r in emu if "rerun" in r["campaign"]}
    out = []
    for r in emu:
        kind = s1.kind_of(r)
        out.append({"src": "emulation", "campaign": r["campaign"], "run": r["name"], "kind": kind,
                    "healthy": s1.usable(r, repl), "dur_s": float(r["duration_s"] or 0), "aqm": r["aqm"]})
    import yaml
    for kd in [K6] + k7_dirs():
        if not (kd / "manifest.yaml").exists():
            continue
        man = yaml.safe_load((kd / "manifest.yaml").read_text()).get("runs") or {}
        for name, st in man.items():
            plan = kd / "_gen" / f"{name}-plan.json"
            dur = 0.0
            if plan.exists():
                p = json.loads(plan.read_text())
                dur = float(p.get("duration_s") or p.get("duration") or 0)
            out.append({"src": "emulation", "campaign": kd.name, "run": name, "kind": "gate" if "-GATE-" in name else "campaign",
                        "healthy": st == "done", "dur_s": dur, "aqm": name.rsplit("-", 2)[-2]})
    for r in R:
        if r["source"] != "emulation":
            out.append({"src": "simulation", "campaign": r["campaign"], "run": r["name"] or r["run"], "kind": "simulation",
                        "healthy": r["usable"] == "True", "dur_s": float(r["dur"] or r["duration_s"] or 0), "aqm": r["aqm"]})
    return out


def lists():
    import f6curve
    L = {"det": {(rd.parent.name, rd.name) for rd in f6curve.main_items()}}
    L["grp"], L["k6grp"] = set(), set()
    for m in jl(CR / "s2b" / "build-n6.jsonl"):
        if m.get("cfg") != "a" or "error" in m:
            continue
        (L["grp"] if m["set"] in ("emulation", "emulation, held-out") else L["k6grp"]).add(re.sub(r"^HO-K\d-", "", m["run"]))
    f6 = {(r["campaign"], r["run"]) for r in jl(CR / "f6" / "rows.jsonl") if "error" not in r}
    L["k6"] = {k for k in f6 if "K6" in k[0]}
    L["b4"] = f6 - L["det"] - L["k6"]
    L["calm"] = {(r["campaign"], r["run"]) for r in jl(P1 / "F6" / "calm.jsonl") if "error" not in r}
    L["together"] = {r["run"] for r in json.loads((P1 / "C11" / "runs.json").read_text())}
    L["removed"] = {r["run"]: r["family"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}
    L["simgrp"] = {m["run"] for m in jl(CR / "simgv" / "build.jsonl") if "error" not in m}
    return L


def where(u, L):
    k, n = (u["campaign"], u["run"]), u["run"]
    tags = []
    if k in L["det"]:
        tags.append("(1) detection main")
    if n in L["grp"]:
        tags.append("(2) grouping list")
    if k in L["k6"]:
        tags.append("(3) K6 block (F6 K6 list)")
    if n in L["k6grp"]:
        tags.append("(3) K6 grouping E2 / E3")
    if k in L["b4"]:
        tags.append("(3) B4 side tables (F6 B4 list)")
    if k in L["calm"] or (u["kind"] == "gate" and "calm" in n and "K6" in u["campaign"]):
        tags.append("(3) calm list (F6 calm, B2)")
    if n in L["together"]:
        tags.append("(3) 'together' list (C11)")
    if n in L["simgrp"]:
        tags.append("(3) simulation grouping sets")
    if n in L["removed"]:
        tags.append(f"removed by S2 A1 ({L['removed'][n]})")
    return tags or ["(4) nowhere"]


def main():
    import d4report3 as R3
    import cfg as CF
    import k7prep as K7P
    S = {x["cell"]: x for x in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}
    U = universe()
    L = lists()
    rows = []
    for u in U:
        if not u["healthy"] and not (u["kind"] == "gate" and (("(1)" in " ".join(where(u, L))) or "calm list" in " ".join(where(u, L)))):
            continue
        tags = where(u, L)
        fam = (K7P.s1_attrs(cellname(u["run"]), S) or {}).get("family") if u["src"] == "emulation" else f"simulation {u['campaign']}"
        cat = "(1)+(2)" if "(1) detection main" in tags and "(2) grouping list" in tags else \
              "(1)" if "(1) detection main" in tags else "(2)" if "(2) grouping list" in tags else \
              (" + ".join(t for t in tags if not t.startswith("removed")) or "(4) nowhere") + (f" [S2 A1 removed: {L['removed'][u['run']]}]" if u["run"] in L["removed"] else "")
        rows.append({**u, "family": fam or ("gate" if u["kind"] == "gate" else "?"), "config": re.sub(r"-r\d+$", "", u["run"]),
                     "where": "; ".join(tags), "category": cat})
    with open(HERE / "inv.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    # values
    f6 = {(r["campaign"], r["run"]): r for r in jl(CR / "f6" / "rows.jsonl") if "error" not in r}
    calm = {(r["campaign"], r["run"]): r for r in jl(P1 / "F6" / "calm.jsonl") if "error" not in r}
    grows = {r["run"]: r for r in jl(CR / "s2c" / "rows-emu-end.jsonl") if r["set"].startswith("K6")}
    grows.update({r["run"]: r for r in jl(CR / "gvar" / "rows-frozen.jsonl") if r.get("src") == "simulation" and "error" not in r})
    noc = R3.NOC[1]

    def det_row(rs):
        sc = [f6[(r["campaign"], r["run"])] for r in rs if (r["campaign"], r["run"]) in f6]
        if not sc:
            return None
        y = R3.m(R3.agg(sc, "f6:n6", noc))
        return f"{len(sc)} runs: P rule C {R3.f3(y['P_C'])}, alarm-on R {R3.f3(y['AON'])}, delay p50 / p90 {R3.ms(y['D50'])} / {R3.ms(y['D90'])} ms, FA rule C {R3.f2(y['FA_C'])} / h"

    def calm_row(rs):
        sc = [calm[(r["campaign"], r["run"])] for r in rs if (r["campaign"], r["run"]) in calm]
        if not sc:
            return None
        y = R3.calm(sc, lambda r: True, "n6", noc)
        return f"{y['runs']} calm runs: FA rule C {R3.f2(y['C'])} / CLEAR h, alarms {R3.f2(y['W'])} / flow-h"

    def grp_row(rs):
        g = [grows[r["run"]] for r in rs if r["run"] in grows]
        if not g:
            return None
        by = defaultdict(list)
        for r in g:
            by[CF.cfg_of(r["run"])].append(r)
        A = [a for a in (CF.measure([x for r in v for e in [CF.entries(r, "v2", None)] for x in e]) for v in by.values()) if a]
        import numpy as np
        return (f"{len(g)} runs, {len(A)} configurations: F1 {np.mean([a['F1'] for a in A]):.3f}, ARI {np.mean([a['ARI'] for a in A]):.3f}, "
                f"exact {np.mean([a['exact'] for a in A]):.3f} (mean over configurations)")
    grp = defaultdict(list)
    for r in rows:
        grp[(r["src"], r["family"], r["category"])].append(r)
    hdr = ["# Healthy runs against the paper's lists (inventory, reading only)", "",
           "Source and rules: R/inv.py docstring. One row per run: R/inv.csv. Hours = emulated (planned) duration. "
           "Configuration = run name without -rN. Category: (1) detection main list (539), (2) grouping list (184), "
           "(3) a separate block or table (named), (4) nowhere. Gate runs are counted only where a list uses them.", ""]
    T = Counter()
    L2 = ["## Table", "", "| source | family | category | configurations | runs | hours |", "|---|---|---|---|---|---|"]
    for (src, fam, cat), rs in sorted(grp.items(), key=lambda kv: (kv[0][0], kv[0][2], kv[0][1])):
        h = sum(r["dur_s"] for r in rs) / 3600
        L2.append(f"| {src} | {fam} | {cat} | {len({r['config'] for r in rs})} | {len(rs)} | {h:.1f} |")
        T[(src, cat.split(' ')[0] if cat.startswith('(') else cat)] += 0
    tot = defaultdict(lambda: [set(), 0, 0.0])
    for r in rows:
        key = (r["src"], "(1)/(2)" if r["category"] in ("(1)", "(2)", "(1)+(2)") else "removed (S2 A1)" if "removed" in r["category"] else
               "(3)" if r["category"].startswith("(3)") else "(4)")
        tot[key][0].add(r["config"])
        tot[key][1] += 1
        tot[key][2] += r["dur_s"] / 3600
    L1 = ["## Totals", "", "| source | category | configurations | runs | hours |", "|---|---|---|---|---|"]
    for k in sorted(tot):
        L1.append(f"| {k[0]} | {k[1]} | {len(tot[k][0])} | {tot[k][1]} | {tot[k][2]:.1f} |")
    L3 = ["", "## Values the groups outside the main lists would have (existing scores only; nothing re-scored)", "",
          "| source | family | category | runs | detection row (frozen n = 6, video flows) | grouping row (grouping v2) |", "|---|---|---|---|---|---|"]
    for (src, fam, cat), rs in sorted(grp.items(), key=lambda kv: (kv[0][0], kv[0][2], kv[0][1])):
        if cat in ("(1)", "(2)", "(1)+(2)"):
            continue
        d = calm_row(rs) if "calm" in cat else det_row(rs)
        g = grp_row(rs)
        L3.append(f"| {src} | {fam} | {cat} | {len(rs)} | {d or 'not scored'} | {g or 'not scored'} |")
    REASONS = ["", "## Why each group is outside lists (1) / (2): what is written down", "",
               "| group | reason as written | where | date |", "|---|---|---|---|",
               "| (1) the 546 / 539 detection list itself | the runs scored in the step-B audit; 539 = 546 without CAKE and the S2 A1 removed runs | scoring-audit-2026-11-19/stepb; FREEZE-6.md:11 | 2026-11-19; 2026-11-29 |",
               "| (2) the 184 grouping list | K1 development runs (77) + the A.4 held-out runs (107) | testbed-facts-2026-11-25/dev-runs.txt, heldout-runs.txt; S2-data-and-baselines.md:54-55 | 2026-11-25 |",
               "| grouping-type runs in (1) but not in (2) (e.g. v4-A4-hhier-def-fq_codel r2-r5, v3-C9-hdepth-tree16-fq_codel r2, parallel leaves) | reason not recorded (the two grouping lists were fixed by run name) | - | - |",
               "| B4 side tables (187 runs: sender queue, adaptation, Copa extras, random loss, stress, sbnsb, calm share / load) | 'usable microbenchmark runs outside the 546-run list' | paper-v1-2026-11-26/B4/summary.md:1 (user note) | 2026-11-26 |",
               "| why the B4 runs were outside the 546 list | reason not recorded; my reading: most are K5 runs (campaign started 2026-11-19 22:13, after the step-B audit) | - | - |",
               "| K6 block (66 runs; grouping E2 / E3 24 runs) | kept as its own list beside main and B4 | FREEZE-6.md:12; F6/tables.md:3 | 2026-11-29 (campaign 2026-11-27) |",
               "| why K6 is not merged into (1) / (2) | reason not recorded; my reading: made after both lists were fixed | - | - |",
               "| calm list (92 emulation + 10 K6 gate calm + 8 simulation) | runs without stimulus give false alarms only (calm table B2) | F6/tables.md:186; B-detector-v3.md B2 | reason not dated |",
               "| 'together' list (C11; 6 runs left after S2 A1) | 'scope-excluded': all congested links always congested together (scope rule) | S2-data-and-baselines.md:41; C11-together-flowbot.md; scope rule 2026-11-20 | 2026-11-20 |",
               "| S2 A1 removed: fb* (FlowBot set, 54 runs) and CAKE (7 runs) | the rule is written (name holds -fbload- / -fbcross- / -fblag- / -fbscale- / -fbcold-, or AQM CAKE); reason not recorded | S2-data-and-baselines.md:18-22 | 2026-11-28 |",
               "| (4) v4-L11-spause-def-pfifo-r2, v4-T2-sburst-jit5-pfifo-r2 | 'Excluded by name (not reliable / health_unverified)' (manifest health_unverified list) | npr-2026-11-17/valset.md:175 | 2026-11-19 |",
               "| simulation grouping sets (C1 100, C2 L10 300 dense, B6 1000, uneven 1000, C5) | own simulation block; dense set out of the main results, own block | S2-data-and-baselines.md:46; user decision 2026-11-27 (dense block) | 2026-11-27 |",
               "| simulation (4): stage-B2 streams / matched runs, C2 L50 / L100 300, quic-T, scale / smoke | reason not recorded here (the simulation reports are outside this inventory) | - | - |",
               "", "## The 376 configurations and 111 hours", "",
               "The Overview text itself is not in any file on this machine that I could search (reports, docs, recent md / tex). "
               "Reconstruction from this inventory (measured): emulation runs that are in (1), (2) or a separate block (3), without "
               "the S2 A1 removed runs = **377 configurations, 882 runs, 111.4 h**; (1) + (2) alone = 220 configurations, 542 runs, "
               "73.8 h; the separate blocks add 157 configurations (158 minus v4-C1-sjoin-copa-pfifo, which is in both) and 37.5 h: "
               "B4 side tables, the K6 block, the calm list and the 'together' runs (rows of the table above in category (3)). "
               "One configuration of difference to 376 is not resolved [reading: possibly a gate configuration counted or not]. "
               "Simulation is not in it (simulation healthy: 147 runs, 18.9 h). With the removed and the nowhere runs: 397 "
               "configurations, 943 runs, 117.1 h (S1 counts 383 usable campaign cells, 929 runs; it leaves out gate runs and K6 gate calm)."]
    (HERE / "inv.md").write_text("\n".join(hdr + L1 + [""] + L2 + L3 + REASONS) + "\n")
    print("\n".join(L1))


if __name__ == "__main__":
    main()
