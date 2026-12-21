#!/usr/bin/env python3
"""S1 (user note 2026-11-28): every emulation scenario cell and what it is for. Read only: specs, generators, plans, reports.

    s1.py <runs.csv>     (inventory scanner output: reports/inventory-2026-11-26/scripts/inv.py <dir>, re-run 2026-11-28 into the
                          scratchpad so that K6 is in it; the scanner reads run folders only)
    -> S1/s1-cells.csv, S1/s1-*.csv, S1/tables.md

Measured here: everything counted from runs.csv, the run plans (v3-plan.json, v3-stimuli.csv) and the score rows.
Hand-entered (S1/purposes.py, with file:line): purposes (SPEC / GUESS), family names, planned timing, topology sketches, models.
Detector per cell: detector v3 spans (B/rows*.jsonl, label v3-x1) against the step-B truth rows (546 list), the B4 rows
(microbenchmarks outside the 546 list) and the K6 step-B rows, scorer reports/dettab.py unchanged (as B-detector-v3.md).
Grouping per cell: grouping v2 = R1 + merge (a, jac, 0.5) from C10/rows.jsonl and C11/rows.jsonl (leaf truth), as C10 / C11.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
Q = HERE.parents[2]
sys.path[:0] = [str(HERE), str(P1), str(P1 / "B"), str(P1 / "C10"), str(P1 / "C7"), str(P1 / "C"), str(REP / "paper-v1-2026-11-26" / "B3"),
                str(REP / "npr-2026-11-17" / "incr" / "nprc"), str(REP / "npr-2026-11-17" / "incr"), str(Q / "scripts"), str(REP)]
import purposes as PU  # noqa: E402

QS = ("pfifo", "codel", "pie", "red", "fq_codel", "cake", "mixab")


def camp(c):
    s = c.split("_", 2)[-1]
    return {"v4-K1": "K1", "v4-K2": "K2", "v4-K3": "K3", "v4-K5": "K5", "v4-K6": "K6", "v4-K5-rerun": "K5-rerun",
            "v4-rerun": "v4-rerun", "v4-all": "v4-all"}.get(s, s)


def cellname(n):
    """cell of a run name; held-out copies in the C rows are named HO-<campaign>-<run> (same run folder)"""
    return re.sub(r"-r\d+$", "", re.sub(r"^HO-K\d-", "", n))


def kind_of(r):
    c = camp(r["campaign"])
    if "smoke" in c or c == "pinfix":
        return "smoke" if "smoke" in c else "probe (pinfix)"
    if r["block"] == "GATE" or (c == "v3" and r["block"] in ("G1", "G2", "G3")):
        return "gate"
    return "campaign"


def usable(r, repl):
    return (r["manifest_status"] in ("done", "not in manifest") and r["raw_logs"] == "complete" and kind_of(r) == "campaign"
            and not (r["rerun"] and "rerun" not in r["campaign"] and r["name"] in repl))


def jl(f):
    f = Path(f)
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip() and '"error"' not in x[:300]] if f.exists() else []


def plan_facts(path):
    """topology and timing measured from the run's plan (read only)"""
    p = Path(path) / "v3-plan.json"
    if not p.exists():
        return None
    pl = json.loads(p.read_text())
    eg = pl["egress"]
    sh = {k: e for k, e in eg.items() if e.get("shaped", True)}
    cls = {k: frozenset(e["clients"]) for k, e in eg.items()}
    shc = {k: cls[k] for k in sh}
    # levels: longest chain of shaped egresses with strictly nested client sets
    memo = {}

    def depth(k):
        if k not in memo:
            memo[k] = 1 + max([depth(j) for j in shc if shc[j] < shc[k]] or [0])
        return memo[k]
    levels = max([depth(k) for k in shc] or [0])
    # routers on a client's path: router names on the egress hops that carry it (hops 'a->b')
    allc = set().union(*cls.values()) if cls else set()
    rmax = 0
    for c in allc:
        rs = set()
        for k, e in eg.items():
            if c in e["clients"]:
                a, b = e["hop"].split("->")
                rs.add(a)
        rmax = max(rmax, len(rs))
    leaves = [k for k in shc if not any(shc[j] < shc[k] for j in shc)]
    cpl = sorted({len(shc[k]) for k in leaves})
    W = []
    sf = Path(path) / "v3-stimuli.csv"
    if sf.exists():
        for x in csv.DictReader(open(sf)):
            try:
                W.append((float(x["start"]), float(x["end"]), x["hop"], x["kind"]))
            except (KeyError, ValueError):
                pass
    W.sort()
    n = len(W)
    ov = sum(1 for i, (s, e, h, _k) in enumerate(W) if any(h2 != h and s2 - 0.5 <= e and s <= e2 + 0.5 for j, (s2, e2, h2, _) in enumerate(W) if j != i))
    tog = sum(1 for i, (s, e, h, _k) in enumerate(W) if any(h2 != h and abs(s2 - s) <= 0.5 for j, (s2, e2, h2, _) in enumerate(W) if j != i))
    gaps = [b[0] - a[0] for a, b in zip(W, W[1:]) if a[2] != b[2]]
    dur = float(pl.get("duration_s") or 0)
    return {"shaped": [f"{k}:{e['hop']}" for k, e in sh.items()], "unshaped": [f"{k}:{e['hop']}" for k, e in eg.items() if k not in sh],
            "levels": levels, "routers_on_path": rmax, "leaves": len(leaves), "clients_per_leaf": cpl,
            "hops_hit": sorted({w[2] for w in W}), "windows": n, "per_min": 60 * n / dur if dur else None,
            "overlap_other_link": ov / n if n else None, "start_with_other_link": tog / n if n else None,
            "gap_other_link_p50": float(np.median(gaps)) if gaps else None, "literature": pl.get("literature")}


def main(runs_csv):
    R = list(csv.DictReader(open(runs_csv)))
    repl = {r["name"] for r in R if "rerun" in r["campaign"]}
    # memberships
    together = {x["name"] for x in json.loads((P1 / "C11" / "runs.json").read_text())}
    b4 = {r["run"] for r in jl(REP / "paper-v1-2026-11-26" / "B4" / "rows.jsonl")}
    k6rows = {json.loads(x)["run"] for x in (P1 / "C" / "build-rows.jsonl").read_text().splitlines() if '"K6' in x}
    k6det = {r["run"] for r in jl(P1 / "B" / "k6-stepb.jsonl")}
    calm = {r["run"] for f in ("calm.jsonl", "calm2.jsonl") for r in jl(P1 / "B" / f)}
    c10 = {r["run"]: r for r in jl(P1 / "C10" / "rows.jsonl") if r["set"] in ("emulation", "emulation, held-out") or r["set"].startswith("K6")}
    c11 = {r["run"]: r for r in jl(P1 / "C11" / "rows.jsonl")}
    # detector v3 per cell
    import breport
    import b3
    S = breport.spans_all()
    truth = list(b3.stepb_rows()) + jl(REP / "paper-v1-2026-11-26" / "B4" / "rows.jsonl") + jl(P1 / "B" / "k6-stepb.jsonl")
    seen, T = set(), []
    for t in truth:
        if t["run"] not in seen:
            seen.add(t["run"])
            T.append(t)
    det_runs = {t["run"] for t in T if (S.get(t["run"]) or {}).get("v3-x1") is not None}
    dsc = breport.score(T, S, ["v3-x1"], gfun=lambda r: [cellname(r["run"])])
    # grouping v2 per cell
    import c7report as R7
    import grouping_v2 as V2
    V2S = (V2.VAR, V2.SCORE, V2.LEVEL)
    grows = defaultdict(list)
    for d in (c10, c11):
        for n, r in d.items():
            grows[cellname(n)].append(r)
    gsc = {c: R7.merge_rows(rs, "R1", *V2S) for c, rs in grows.items()}
    # cells
    by = defaultdict(list)
    for r in R:
        by[cellname(r["name"])].append(r)
    out = []
    for c, rs in sorted(by.items(), key=lambda x: (x[1][0]["campaign"], x[1][0]["block"], x[0])):
        r0 = rs[0]
        cp = camp(r0["campaign"])
        us = [r for r in rs if usable(r, repl)]
        pf = None
        for r in rs:
            pf = plan_facts(r["paths"].split(";")[0]) if r["paths"] else None
            if pf:
                break
        bkey = (cp if cp not in ("K5-rerun",) else "K5", r0["block"])
        typ = r0["type"]
        fam, purp, src, timing, model = PU.TYPES.get(typ, (typ or "-", "", "", "", ""))
        if bkey in PU.BLOCKS:
            f2, p2, s2 = PU.BLOCKS[bkey]
            fam = f2 or fam
            purp = p2 + ("" if not PU.TYPES.get(typ) else " | type: " + PU.TYPES[typ][1])
            src = s2 + ("; " + PU.TYPES[typ][2] if PU.TYPES.get(typ) else "")
        k = kind_of(r0)
        if k == "smoke":
            fam, purp, src = "smoke", "SPEC: smoke test of the suite or campaign before it starts (not usable).", "V3:300; V4:215; K6/READY.md"
        elif k == "probe (pinfix)":
            fam, purp, src = "fq_codel pinning probe", "SPEC: short runs that verify the fq_codel pinning fix per topology (not usable).", "PN:318-327"
        elif k == "gate" and bkey not in PU.BLOCKS:
            fam, purp, src = "gate", "SPEC: acceptance run at the start of the campaign: one CALM per topology and one run per new stimulus, automatic stop on failure (not usable).", "V4:216"
        if cp in ("v4-rerun", "K5-rerun"):
            purp = "SPEC: re-run of a flagged run, or the never-run I1 ip1.2 (reports/v4-health-2026-11-17/rerun-list.md). | " + purp
        top = PU.TOPO.get(r0["topology"], (r0["topology"], "", ""))
        sets = Counter()
        for r in rs:
            L = r["lists"].split()
            if "detector546" in L:
                sets["detector 546"] += 1
            if "dev77" in L:
                sets["dev 77"] += 1
            if "heldout107" in L:
                sets["second development set (A.4 held-out 107)"] += 1
            if r["name"] in k6rows:
                sets["K6 rows (grouping, C tables)"] += 1
            if r["name"] in k6det:
                sets["K6 rows (detector, B7)"] += 1
            if r["name"] in together:
                sets["together block"] += 1
            if r["name"] in calm:
                sets["calm tables (B-detector-v3.md B2)"] += 1
            if r["name"] in b4:
                sets["microbenchmark side tables (B4/B5)"] += 1
        dm = dsc.get(("v3-x1", c))
        gm = gsc.get(c)
        nd = sum(1 for r in rs if r["name"] in det_runs)
        nc = sum(1 for r in rs if r["name"] in calm)
        ng = len(grows.get(c, []))
        dres = (f"P {dm['P_Q']:.3f} / onset R {dm['R']:.3f} / delay p50 {1000 * dm['LOBS50']:.0f} ms ({dm['runs']} runs)"
                if dm and dm.get("P_Q") is not None and dm.get("R") is not None and dm["LOBS50"] == dm["LOBS50"] else
                (f"{dm['runs']} runs scored, no GT-L episodes / no precision" if dm else ""))
        gres = (f"end F1 {gm['end']:.3f}, exact {gm['frag']['exact']} / {gm['frag']['leaves']} leaves ({ng} runs)" if gm and gm.get("end") is not None else "")
        rep_d = ("B-detector-v3.md " + ("B7 (K6)" if cp == "K6" else "B1 (546 list)" if any("detector546" in r["lists"] for r in rs)
                 else "B5 (microbenchmark side tables)" if any(r["name"] in b4 for r in rs) else "") if nd else "")
        rep_g = ("C11-together-flowbot.md" if c in {cellname(x) for x in c11} else "C10-grouping-v2.md") if ng else ""
        aq = sorted({r["aqm"] for r in rs}, key=lambda a: QS.index(a) if a in QS else 99)
        row = {
            "cell": c, "campaign": cp, "block": r0["block"], "type": typ, "variant": r0["variant"], "status": k, "family": fam,
            "purpose": purp, "purpose_source": src, "modelled_on": model or ("Rubenstein et al. (BG-ONOFF, V4:91)" if r0["bg_mode"] == "onoff" else ""),
            "topology": top[0], "topology_sketch": top[1], "levels": pf["levels"] if pf else "", "routers_on_path": pf["routers_on_path"] if pf else "",
            "leaves": pf["leaves"] if pf else r0["leaves"], "clients": r0["n_clients"], "clients_per_leaf": "/".join(map(str, pf["clients_per_leaf"])) if pf else "",
            "shaped_links": " ".join(pf["shaped"]) if pf else r0["congestible_links"], "unshaped_links": " ".join(pf["unshaped"]) if pf else "",
            "access_links": top[2], "access_delay_ms": r0["access_delay_ms"], "base_rtt_ms": r0["base_rtt_ms"],
            "stim_kinds": r0["stim_kinds"], "stim_u": r0["stim_u"], "stim_d_s": r0["stim_d_s"], "stim_windows": r0["n_stim_windows"],
            "stim_per_min": f"{pf['per_min']:.2f}" if pf and pf["per_min"] is not None else "",
            "hops_hit": " ".join(pf["hops_hit"]) if pf else "", "timing_planned": timing,
            "share_windows_overlapping_other_link": f"{pf['overlap_other_link']:.2f}" if pf and pf["overlap_other_link"] is not None else "",
            "share_windows_starting_with_other_link": f"{pf['start_with_other_link']:.2f}" if pf and pf["start_with_other_link"] is not None else "",
            "gap_to_other_link_p50_s": f"{pf['gap_other_link_p50']:.1f}" if pf and pf["gap_other_link_p50"] is not None else "",
            "churn": r0["churn"], "background": f"{r0['bg_mode']} (s {r0['s']}, U {r0['U']}, point {r0['point']})",
            "queues": " ".join(aq), "cc": " ".join(sorted({r["cc"] for r in rs})), "fps": r0["fps"], "gop_ms": r0["gop_ms"],
            "ip_ratio": r0["ip_ratio"], "keyframe_phases_ms": r0["keyframe_phases_ms"], "bitrates_kbps": r0["bitrates_kbps"],
            "client_buffer_ms": r0["client_buffer_ms"], "sender_queue_ms": " ".join(sorted({r["sender_queue_ms"] for r in rs})),
            "adaptation": " ".join(sorted({r["adaptation"] for r in rs})), "jitter": r0["jitter"], "random_loss": r0["random_loss"],
            "reverse_path": r0["reverse_path"], "queue_limits": r0["queue_limits"],
            "reps": " ".join(sorted({r["rep"] for r in rs}, key=lambda x: int(x) if x.isdigit() else 0)),
            "seeds": " ".join(sorted({r["seed"] for r in rs}, key=lambda x: int(x) if x.isdigit() else 0)),
            "run_length_s": "/".join(sorted({str(int(float(r["duration_s"]))) for r in rs if r["duration_s"]})),
            "run_folders": len(rs), "usable_runs": len(us), "few_runs": "FEW (< 3 usable)" if 0 < len(us) < 3 else "",
            "stored": " ".join(sorted({f"{r['where']}:.runs/{r['campaign']}" for r in rs})),
            "data_sets": "; ".join(f"{k} {v}" for k, v in sets.items()) or ("not used" if us else "-"),
            "scope_status": " ".join(sorted({r["scope_status"] for r in rs if r["scope_status"]})),
            "valset_table": " ".join(sorted({r["valset_table"] for r in rs if r["valset_table"]})),
            "scored_detector_v3": f"yes ({nd} runs)" if nd else (f"calm table only ({nc} runs)" if nc else "no"), "scored_grouping_v2": f"yes ({ng} runs)" if ng else "no",
            "detector_v3_result": dres, "detector_report": rep_d, "grouping_v2_result": gres, "grouping_report": rep_g,
            "checks_failed_runs": sum(1 for r in rs if r["checks_failed"]),
        }
        out.append(row)
    for hc, typ, topo, qs in PU.HELD_OUT:
        out.append({"cell": f"{hc} (v4 held-out, never run)", "campaign": "held-out (prepared)", "block": hc, "type": typ, "status": "not run",
                    "family": "held-out", "purpose": "SPEC: the held-out validation set N1-N5, prepared and never run (V3:275; V4:210). "
                    "Not the K2 blocks N1-N5, which have the same names and were run.", "purpose_source": "V3:275; V4:210; scripts/v4_suite.py:802-808",
                    "topology": topo, "queues": qs, "seeds": "101-105", "run_folders": 0, "usable_runs": 0, "data_sets": "held-out (not run)",
                    "scored_detector_v3": "no", "scored_grouping_v2": "no"})
    keys = list(out[0])
    with open(HERE / "s1-cells.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)
    json.dump(out, open(HERE / "cells.json", "w"), indent=0, default=str)
    return R, out, repl


if __name__ == "__main__":
    R, out, repl = main(sys.argv[1])
    print(len(out), "cells;", Counter(o["status"] for o in out))
