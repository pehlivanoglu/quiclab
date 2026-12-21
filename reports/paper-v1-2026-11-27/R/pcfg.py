#!/usr/bin/env python3
"""Per-configuration table and aggregations (note "ADDITION: one table with every configuration", user 2026-12-01).
Reading only, one core, no run.

Emulation: every configuration of R/lists-final.csv D (detection) and G (grouping), K7 included.
  detection  the 2026-12-01 detector and the confirmed rule (PRE 0.5 s, window to the end of the period; GT-H 0.6 s):
             Main(fork)'s per-flow tallies analysis-cache/.../rnew/flows.jsonl, rnew.measures unchanged applied to one
             configuration at a time (repetitions and video flows summed). Baselines: GCC overuse (D2-gcc), BBR bandwidth
             drop (D1-bw, not on Copa), RFC 8382 test (D4-rfc8382).
  grouping   rescore/rows-emu.jsonl (current detector, variant S), R/cfg.py measures at each leaf's last own event.
             Baselines RFC 8382 / Hayes (corrected), DCW. FlowBot: no row on the current detector's events (its rows
             exist only on the frozen detector's events of the 184 old grouping runs; R/oldnew.md) -> not in this table.
Simulation: the 23 configurations of the paper's simulation list (R/lists-final-sim.csv); grouping only, from the FROZEN
  detector (fbr/rows-simbase, rows-fi02, rows-fbr); detection empty (d1201 pending). Every simulation row is labelled.
Description columns from S1/s1-cells.csv (K7 cells: the sibling's row, R/k7prep.py s1_attrs); load U and video share s
from the S1 'background' field.

    pcfg.py   -> R/pcfg.csv (one row per configuration), R/pcfg.md (readable table + legend), R/pcfg-agg.md
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402
import k7prep as K7P  # noqa: E402
import rnew as RN  # noqa: E402

CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
P1 = HERE.parent
KS = (1, 3, 5, 10)
QORDER = ["drop-tail", "CoDel", "PIE", "RED", "FQ-CoDel", "mixab"]
BASE_DET = (("D2-gcc", "gcc"), ("D1-bw", "bbrdrop"), ("D4-rfc8382", "rfctest"))
BASE_GRP = (("rfc8382", "g_rfc"), ("hayes", "g_hayes"), ("dcw", "g_dcw"))


def s1(cell, S):
    return K7P.s1_attrs(re.sub(r"^HO-K\d-", "", cell), S) or {}


def bg(x):
    m = re.search(r"s ([0-9.]+), U ([0-9.]+)", x.get("background", ""))
    return (float(m.group(1)), float(m.group(2))) if m else (None, None)


def tot(L, path):
    t = 0.0
    for _fo, d in L:
        x = d
        for p in path:
            x = x.get(p, 0) if isinstance(x, dict) else 0
        t += x
    return t


def det_cfg(rows, M, det):
    o = RN.measures(rows, M, det, lambda k: True)
    E = RN.by_cfg(rows, M, det, lambda k: True, True)
    L = [x for v in E.values() for x in v]
    dd = o["dist"] or {"Q50": None, "Q90": None}
    v = lambda t: None if t is None else t[0]  # noqa: E731
    return {"periods": tot(L, ("main", "ep")), "harmful": tot(L, ("h", "0.6", "hn")), "starts": tot(L, ("main", "n")),
            "P_C": v(o["P_C"]), "P_O": v(o["P_O"]), "new_alarm": v(o["newR"]), "alarm_on": v(o["AON"]),
            "ton50": None if dd["Q50"] is None else 1000 * dd["Q50"], "ton90": None if dd["Q90"] is None else 1000 * dd["Q90"],
            "FA_C": v(o["FA_C"]), "FA_O": v(o["FA_O"]), "on_harm": v(o["H0.6_hon"]), "lead05": v(o["H0.6_l05b"]),
            "lead1": v(o["H0.6_l1b"])}


def grp_cfg(rs, m):
    rs = [r for r in rs if m in r["methods"]]
    if not rs:
        return None
    a = CF.measure([x for r in rs for x in CF.entries(r, m, None)])
    if a is None:
        return None
    o = {"groups": a["leaves"], "F1": a["F1"], "ARI": a["ARI"], "exact": a["exact"], "outside": a["outside"]}
    for k in KS:
        e = CF.measure([x for r in rs for x in CF.entries(r, m, k)])
        o[f"ex{k}"] = None if e is None else e["exact"]
    own = [max(int(x) for x in snap if x != "0") for r in rs for snap in r["methods"][m]["ownsnap"].values()
           if any(x != "0" for x in snap)]
    o["own_ev_p50"] = float(np.median(own)) if own else None
    return o


def main():
    S = {x["cell"]: x for x in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}
    lst = list(csv.DictReader(open(HERE / "lists-final.csv")))
    inv = {(r["campaign"], r["run"]): r for r in csv.DictReader(open(HERE / "inv.csv"))}
    M = RN.meta()
    frows = [r for r in RN.jl(CR / "rnew" / "flows.jsonl") if (r["campaign"], r["run"]) in M and "error" not in r]
    fby = defaultdict(list)
    for r in frows:
        fby[CF.cfg_of(r["run"])].append(r)
    grows = [json.loads(x) for x in (CR / "rescore" / "rows-emu.jsonl").read_text().splitlines() if x.strip()]
    gby = defaultdict(list)
    for r in grows:
        if "error" not in r:
            gby[CF.cfg_of(r["run"])].append(r)
    cfgs = defaultdict(list)
    for r in lst:
        if r["D"] == "True" or r["G"] == "True":
            cfgs[CF.cfg_of(r["run"])].append(r)
    out = []
    for c, rs in cfgs.items():
        x = s1(c, S)
        sh, U = bg(x)
        mem = sorted({t.split(" [")[0] for r in rs for t in [inv.get((r["campaign"], r["run"]), {}).get("category", "")]} |
                     ({"K7"} if any("K7" in r["campaign"] for r in rs) else set()))
        row = {"name": c, "environment": "emulation", "family": rs[0]["family"], "topology": rs[0]["topology"], "queue": rs[0]["queue"],
               "controller": rs[0]["cc"], "load_U": U, "video_share_s": sh, "clients": x.get("clients"), "leaves": x.get("leaves"),
               "clients_per_leaf": x.get("clients_per_leaf"), "reps": len({re.search(r"-r(\d+)", r["run"]).group(1) for r in rs}),
               "runs": len(rs), "hours": round(sum(float(r["hours"]) for r in rs), 2), "in_D": any(r["D"] == "True" for r in rs),
               "in_G": any(r["G"] == "True" for r in rs), "fa_only": all(r["fa_only"] == "True" for r in rs),
               "membership_before": "; ".join(m for m in mem if m), "detector": "2026-12-01", "few_runs": len(rs) < 3}
        if c in fby:
            for k, v in det_cfg(fby[c], M, "f6:n6").items():
                row[f"d_{k}"] = v
            for det, p in BASE_DET:
                o = det_cfg(fby[c], M, det)
                for k in ("P_C", "alarm_on", "ton50", "FA_C", "on_harm"):
                    row[f"{p}_{k}"] = o[k]
        if c in gby:
            o = grp_cfg(gby[c], "v2")
            if o:
                for k, v in o.items():
                    row[f"g_{k}"] = v
            for m, p in BASE_GRP:
                o = grp_cfg(gby[c], m)
                if o:
                    for k in ("F1", "ARI", "exact"):
                        row[f"{p}_{k}"] = o[k]
        out.append(row)
    # simulation (frozen detector)
    sim = list(csv.DictReader(open(HERE / "lists-final-sim.csv")))
    srows = {}
    for f in ("rows-simbase.jsonl", "rows-fi02.jsonl", "rows-fbr.jsonl"):
        for x in (CR / "fbr" / f).read_text().splitlines():
            if x.strip():
                r = json.loads(x)
                if r.get("methods") and r["run"].startswith("sim"):
                    srows.setdefault(r["run"], {"run": r["run"], "leaves": r["leaves"], "methods": {}, "clients": r["clients"]})
                    srows[r["run"]]["methods"].update(r["methods"])
    scf = defaultdict(list)
    for r in sim:
        scf[r["config"]].append(r)
    for c, rs in scf.items():
        have = [srows[r["run"]] for r in rs if r["run"] in srows]
        row = {"name": c, "environment": "simulation", "family": rs[0]["set"], "topology": "-", "queue": "CoDel" if "-codel" in c else "drop-tail",
               "controller": "picoquic bbr1", "runs": len(rs), "reps": len(rs), "in_D": False, "in_G": True,
               "membership_before": "simulation (paper list)", "few_runs": len(rs) < 3,
               "detector": "FROZEN v2 (old)" if have else "no event lists (not built)", "clients": have[0]["clients"] if have else None,
               "leaves": len(have[0]["leaves"]) if have else None}
        if have:
            o = grp_cfg(have, "v2")
            if o:
                for k, v in o.items():
                    row[f"g_{k}"] = v
            for m, p in (("fi02", "g_fbfi02"), ("fbr", "g_fbretr")):
                o = grp_cfg(have, m)
                if o:
                    for k in ("F1", "ARI", "exact"):
                        row[f"{p}_{k}"] = o[k]
        out.append(row)
    qi = {q: i for i, q in enumerate(QORDER)}
    out.sort(key=lambda r: (r["environment"], qi.get(r["queue"], 9), r["family"], r["name"]))
    keys = []
    for r in out:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(HERE / "pcfg.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        for r in out:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
    f3 = lambda v: "" if v is None else (f"{v:.3f}" if isinstance(v, float) else str(v))  # noqa: E731
    show = ["name", "environment", "family", "queue", "controller", "load_U", "runs", "d_periods", "d_P_C", "d_alarm_on", "d_ton50",
            "d_FA_C", "d_on_harm", "gcc_P_C", "gcc_alarm_on", "g_groups", "g_F1", "g_ARI", "g_exact", "g_ex1", "g_ex10",
            "g_rfc_exact", "g_hayes_exact", "g_dcw_exact", "detector"]
    L = ["# Per-configuration table", "", "R/pcfg.py (reading only); full columns in R/pcfg.csv (one row per configuration). Emulation: "
         "2026-12-01 detector, confirmed rule, grouping variant S. Simulation: grouping only, FROZEN detector (d1201 pending); "
         "detection empty. '*' after the name: fewer than 3 runs. Empty cell = not computable (no congestion period, no start, "
         "no leaf with >= 2 clients, no harmful period, or the detector does not apply, e.g. BBR drop on Copa).", "",
         "Legend: d_ = our detector; periods = GT-L periods; P_C precision rule C; alarm_on = alarm-on recall; ton50 = time to ON "
         "p50 ms; FA_C = false alarms per CLEAR flow-hour; on_harm = alarm on at harm (GT-H 0.6 s); gcc_ = GCC overuse; g_ = our "
         "grouping at each leaf's last own event (groups = true leaves with >= 2 clients, ex1 / ex10 = exact after 1 / 10 own "
         "events); g_rfc / g_hayes / g_dcw = baselines' exact share. In the CSV also: P rule O, new alarm, time to ON p90, FA rule O, "
         "lead 0.5 / 1 s, harmful periods, alarm starts, every baseline column, outside share, exact after 3 / 5, own events per "
         "group, FlowBot fi02 / retrained on simulation.", "",
         "| " + " | ".join(show) + " |", "|" + "---|" * len(show)]
    for r in out:
        L.append("| " + " | ".join((r["name"] + (" *" if r.get("few_runs") else "")) if k == "name" else f3(r.get(k)) for k in show) + " |")
    (HERE / "pcfg.md").write_text("\n".join(L) + "\n")
    agg(out)
    print(f"{len(out)} configurations ({sum(r['environment'] == 'emulation' for r in out)} emulation)")


def agg(out):
    emu = [r for r in out if r["environment"] == "emulation"]
    MEAS = [("detection, ours", ["d_P_C", "d_P_O", "d_new_alarm", "d_alarm_on", "d_ton50", "d_ton90", "d_FA_C", "d_FA_O", "d_on_harm",
                                 "d_lead05", "d_lead1"]),
            ("detection, baselines", [f"{p}_{k}" for _d, p in BASE_DET for k in ("P_C", "alarm_on", "ton50", "FA_C", "on_harm")]),
            ("grouping, ours", ["g_F1", "g_ARI", "g_exact", "g_outside", "g_ex1", "g_ex3", "g_ex5", "g_ex10"]),
            ("grouping, baselines", [f"{p}_{k}" for _m, p in BASE_GRP for k in ("F1", "ARI", "exact")])]

    def mean(rs, k):
        v = [r[k] for r in rs if r.get(k) is not None]
        return (float(np.mean(v)), float(np.median(v)), len(v)) if v else (None, None, 0)
    fmt = lambda t: "-" if t[0] is None else f"{t[0]:.3f} ({t[2]})"  # noqa: E731
    L = ["# Aggregations of the per-configuration table (emulation)", "",
         "R/pcfg.py from R/pcfg.csv. Every value is a mean over configurations; '(n)' = configurations with a value. b: per group "
         "the mean and, below, the median. c: balanced mean = mean of the group rows of b, each group the same weight. No "
         "configuration is left out; the user chooses the aggregation. Time to ON (ton50 / ton90): per configuration its own p50 / "
         "p90, then the mean over configurations (R/scoring-new-detector.md gives instead the p50 / p90 of the pooled "
         "distribution: 177 / 421 ms for ours, against 195 / 392 here).", ""]
    for dim, key, order in (("queue type", "queue", QORDER), ("controller", "controller", ["BBR", "Copa"]),
                            ("load U", "load_U", sorted({r["load_U"] for r in emu if r["load_U"] is not None}))):
        for title, cols in MEAS:
            L += [f"## {title} by {dim}", "", "| row | configurations | runs | " + " | ".join(cols) + " |", "|---|---|---|" + "---|" * len(cols)]
            L.append("| a. all (mean over configurations) | " + f"{len(emu)} | {sum(r['runs'] for r in emu)} | " +
                     " | ".join(fmt(mean(emu, k)) for k in cols) + " |")
            grp = {g: [r for r in emu if r[key] == g] for g in order}
            for g, rs in grp.items():
                if not rs:
                    continue
                L.append(f"| b. {g} | {len(rs)} | {sum(r['runs'] for r in rs)} | " + " | ".join(fmt(mean(rs, k)) for k in cols) + " |")
                L.append(f"| b. {g}, median | | | " + " | ".join("-" if mean(rs, k)[1] is None else f"{mean(rs, k)[1]:.3f}" for k in cols) + " |")
            for lab, keep in (("c. balanced, all", lambda g: True), ("c. balanced, without FQ-CoDel", lambda g: g != "FQ-CoDel")):
                if dim != "queue type" and "FQ" in lab:
                    continue
                vals = []
                for k in cols:
                    m = [mean(rs, k)[0] for g, rs in grp.items() if rs and keep(g) and mean(rs, k)[0] is not None]
                    vals.append("-" if not m else f"{np.mean(m):.3f} ({len(m)} groups)")
                L.append(f"| {lab} | | | " + " | ".join(vals) + " |")
            L.append("")
    L += ["## e. Weight of each group (share of configurations / runs)", ""]
    for dim, key in (("queue type", "queue"), ("controller", "controller"), ("load U", "load_U"), ("family", "family")):
        cc, rr = Counter(r[key] for r in emu), Counter()
        for r in emu:
            rr[r[key]] += r["runs"]
        n, m = sum(cc.values()), sum(rr.values())
        L += [f"**{dim}:** " + "; ".join(f"{g} {cc[g] / n:.1%} / {rr[g] / m:.1%}" for g in sorted(cc, key=lambda g: -cc[g])), ""]
    L += ["## What stands out (measured values only)", ""]
    for lab, k, rev in (("lowest precision (rule C), ours", "d_P_C", False), ("lowest alarm-on recall, ours", "d_alarm_on", False),
                        ("highest false-alarm rate (rule C), ours", "d_FA_C", True), ("lowest grouping F1, ours", "g_F1", False)):
        rs = sorted([r for r in emu if r.get(k) is not None], key=lambda r: r[k], reverse=rev)[:20]
        L += [f"### 20 configurations with the {lab}", "", "| configuration | value | family | queue | runs |", "|---|---|---|---|---|"] + \
             [f"| {r['name']}{' *' if r['few_runs'] else ''} | {r[k]:.3f} | {r['family']} | {r['queue']} | {r['runs']} |" for r in rs] + [""]
    (HERE / "pcfg-agg.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
