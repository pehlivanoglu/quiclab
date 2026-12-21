#!/usr/bin/env python3
"""S1 tables from S1/cells.json (s1.py) and the scanner's runs.csv: Part 1 table, Part 2 a-e. -> S1/tables.md, S1/s1-part2-*.csv

    s1tables.py <runs.csv>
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
sys.path.insert(0, str(HERE))
import s1  # noqa: E402

QS = ("pfifo", "codel", "pie", "red", "fq_codel", "cake", "mixab")


def wcsv(name, head, rows):
    with open(HERE / name, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(rows)


def esc(x):
    return str(x if x is not None else "").replace("|", "/").replace("\n", " ")


def main(runs_csv):
    C = json.load(open(HERE / "cells.json"))
    R = list(csv.DictReader(open(runs_csv)))
    repl = {r["name"] for r in R if "rerun" in r["campaign"]}
    U = [r for r in R if s1.usable(r, repl)]
    fam_of = {c["cell"]: c["family"] for c in C}
    L = []
    P = L.append
    # ---------------- Part 1
    blockvar = defaultdict(set)
    for c in C:
        blockvar[(c["campaign"], c.get("block"))].add(f"{c.get('type')}:{c.get('variant')}")
    P("## Part 1. Every cell (one row per cell; full columns in `S1/s1-cells.csv`)")
    P("")
    P("Order: campaign, block. Status: campaign = usable cell; gate / smoke / probe = not usable by the inventory rule (listed "
      "for completeness); not run = prepared only. Purpose: SPEC = written in the source (file:line), GUESS = my reading. "
      "Topology: levels = longest chain of nested shaped links; routers = routers on a client's path. Timing (measured from "
      "the run's plan): stimulus windows per minute, share of windows that overlap a window on another link (±0.5 s), share "
      "that start within 0.5 s of a window on another link. **FEW** = fewer than 3 usable runs.")
    order = ["v3", "K1", "K2", "K3", "K5", "K5-rerun", "v4-rerun", "K6", "held-out (prepared)"]
    for cp in order + sorted({c["campaign"] for c in C} - set(order)):
        cs = [c for c in C if c["campaign"] == cp]
        if not cs:
            continue
        P("")
        P(f"### {cp} ({len(cs)} cells, {sum(c.get('usable_runs', 0) for c in cs)} usable runs)")
        P("")
        P("| cell | status | family | purpose (source) | topology: levels / routers / leaves x clients; shaped links | stimuli: kinds, u, d; "
          "per min; overlap / start-with other link; planned timing | background | queues; CC; video settings off default | "
          "block varies | reps / seeds / length s / usable | data sets | v3 / v2 scored | main result (report) | modelled on |")
        P("|" + "---|" * 14)
        for c in cs:
            vid = []
            for k, dflt in (("fps", "30"), ("gop_ms", "1000 (default)"), ("ip_ratio", "4.0"), ("keyframe_phases_ms", "0"),
                            ("client_buffer_ms", "600 (default)"), ("sender_queue_ms", "1000 (default)"), ("adaptation", "off"),
                            ("jitter", ""), ("random_loss", ""), ("reverse_path", "")):
                v = c.get(k)
                if v not in (None, "", dflt):
                    vid.append(f"{k} {v}")
            if c.get("bitrates_kbps"):
                vid.append(f"rates {c['bitrates_kbps']}")
            res = "; ".join(x for x in (c.get("detector_v3_result") and f"det: {c['detector_v3_result']} [{c.get('detector_report')}]",
                                         c.get("grouping_v2_result") and f"grp: {c['grouping_v2_result']} [{c.get('grouping_report')}]") if x)
            few = " **FEW**" if c.get("few_runs") else ""
            P(f"| {esc(c['cell'])} | {c['status']} | {esc(c.get('family'))} | {esc(c.get('purpose'))} ({esc(c.get('purpose_source'))}) | "
              f"{esc(c.get('topology'))}: {c.get('levels', '')} / {c.get('routers_on_path', '')} / {c.get('leaves', '')} x {c.get('clients_per_leaf', '')}; "
              f"{esc(c.get('shaped_links'))}{'; unshaped ' + esc(c['unshaped_links']) if c.get('unshaped_links') else ''}; access: {esc(c.get('access_links'))} "
              f"(RTT {esc(c.get('base_rtt_ms'))}) | {esc(c.get('stim_kinds'))}, u {esc(c.get('stim_u'))}, d {esc(c.get('stim_d_s'))}; "
              f"{c.get('stim_per_min', '')}/min; {c.get('share_windows_overlapping_other_link', '')} / {c.get('share_windows_starting_with_other_link', '')}; "
              f"{esc(c.get('timing_planned'))}{'; churn ' + esc(c['churn']) if c.get('churn') else ''} | {esc(c.get('background'))} | "
              f"{esc(c.get('queues'))}; {esc(c.get('cc'))}; {esc(', '.join(vid))} | "
              f"{esc(', '.join(sorted(blockvar[(c['campaign'], c.get('block'))]))[:300])} | "
              f"{esc(c.get('reps'))} / {esc(c.get('seeds'))} / {esc(c.get('run_length_s'))} / {c.get('usable_runs', 0)}{few} | "
              f"{esc(c.get('data_sets'))} | {esc(c.get('scored_detector_v3'))} / {esc(c.get('scored_grouping_v2'))} | {esc(res)} | {esc(c.get('modelled_on'))} |")
    # ---------------- Part 2a
    P("")
    P("## Part 2. What the set covers")
    P("")
    P("### a) Families x queue types and congestion controllers (usable runs)")
    P("")
    fam = defaultdict(Counter)
    famcc = defaultdict(Counter)
    for r in U:
        f = fam_of.get(s1.cellname(r["name"]), "?")
        fam[f][r["aqm"]] += 1
        famcc[f][r["cc"]] += 1
    ccs = sorted({r["cc"] for r in U})
    P("| family | " + " | ".join(QS) + " | " + " | ".join(ccs) + " | total |")
    P("|---|" + "---|" * (len(QS) + len(ccs) + 1))
    rows = []
    for f in sorted(fam):
        tot = sum(fam[f].values())
        P(f"| {f} | " + " | ".join(str(fam[f][q]) if fam[f][q] else "·" for q in QS) + " | "
          + " | ".join(str(famcc[f][c]) if famcc[f][c] else "·" for c in ccs) + f" | {tot} |")
        rows.append([f] + [fam[f][q] for q in QS] + [famcc[f][c] for c in ccs] + [tot])
    wcsv("s1-part2a-family-queue-cc.csv", ["family", *QS, *ccs, "total"], rows)
    # ---------------- Part 2b
    P("")
    P("### b) Defaults-table parameters: values run (usable runs) and the cells that hold them")
    P("")
    P("| parameter | value | usable runs | cells (count) | cells (first 12) |")
    P("|---|---|---|---|---|")
    params = [("frame rate (fps)", "fps"), ("GOP (ms)", "gop_ms"), ("bitrates (kb/s x clients)", "bitrates_kbps"),
              ("client buffer (ms)", "client_buffer_ms"), ("sender queue (ms)", "sender_queue_ms"), ("adaptation", "adaptation"),
              ("base RTT set (ms)", "base_rtt_ms"), ("share s", "s"), ("load U", "U"), ("clients per run", "n_clients"),
              ("leaves", "leaves"), ("I/P ratio", "ip_ratio"), ("congestion controller", "cc"), ("background mode", "bg_mode")]
    rows = []
    for lab, k in params:
        by = defaultdict(list)
        for r in U:
            by[r[k] or "(none)"].append(r)
        for v, rs in sorted(by.items(), key=lambda x: -len(x[1])):
            cells = sorted({s1.cellname(r["name"]) for r in rs})
            P(f"| {lab} | {esc(v)} | {len(rs)} | {len(cells)} | {esc(', '.join(cells[:12]))}{' ...' if len(cells) > 12 else ''} |")
            rows.append([lab, v, len(rs), len(cells), " ".join(cells)])
    wcsv("s1-part2b-parameters.csv", ["parameter", "value", "usable runs", "cells", "cell list"], rows)
    # ---------------- Part 2c
    P("")
    P("### c) Topologies: every distinct shape (measured from the plans) and its usable runs")
    P("")
    P("Shape = topology name + shaped / unshaped link list. **>2 levels** = more than two nested shaped levels; **series** = more "
      "than one router on a client's path with the congestion on one hop of a chain (T-CHAIN3), or several routers in "
      "series (routers column).")
    P("")
    P("| topology | sketch | levels | routers on path | leaves x clients | shaped links | unshaped links | access | usable runs | cells | marks |")
    P("|---|---|---|---|---|---|---|---|---|---|---|")
    shp = defaultdict(lambda: [0, set(), None])
    for c in C:
        if c["status"] != "campaign":
            continue
        k = (c["topology"], c.get("shaped_links"), c.get("unshaped_links"))
        shp[k][0] += c["usable_runs"]
        shp[k][1].add(c["cell"])
        shp[k][2] = c
    rows = []
    for (t, shl, unl), (n, cells, c) in sorted(shp.items(), key=lambda x: (x[0][0], -x[1][0])):
        marks = []
        if (c.get("levels") or 0) > 2:
            marks.append("**>2 levels**")
        if t == "T-CHAIN3" or (c.get("routers_on_path") or 0) >= 3:
            marks.append(f"**series ({c.get('routers_on_path')} routers)**")
        P(f"| {t} | {esc(c.get('topology_sketch'))} | {c.get('levels')} | {c.get('routers_on_path')} | {c.get('leaves')} x {c.get('clients_per_leaf')} | "
          f"{esc(shl)} | {esc(unl)} | {esc(c.get('access_links'))} | {n} | {len(cells)} | {' '.join(marks)} |")
        rows.append([t, c.get("topology_sketch"), c.get("levels"), c.get("routers_on_path"), c.get("leaves"), c.get("clients_per_leaf"), shl, unl, n, len(cells), " ".join(marks)])
    wcsv("s1-part2c-topologies.csv", ["topology", "sketch", "levels", "routers on path", "leaves", "clients per leaf", "shaped", "unshaped", "usable runs", "cells", "marks"], rows)
    # ---------------- Part 2d
    P("")
    P("### d) Timing per family: how close in time different links are congested")
    P("")
    P("Planned (measured from every usable run's v3-stimuli.csv; runs with stimuli on >= 2 links only): share of stimulus windows "
      "that overlap a window on another link (±0.5 s), share that start within 0.5 s of one on another link, median gap "
      "between consecutive window starts on different links. Events (C8 measure, plan truth, tol 0.5 s; only where C8 rows "
      "exist, i.e. the second development set): share of detector events with >= 2 congested links, and of those in "
      "different subtrees.")
    P("")
    c8 = {}
    for x in (s1.P1 / "C8" / "rows.jsonl").read_text().splitlines():
        if x.strip():
            r = json.loads(x)
            if not r["set"].startswith("simulation"):
                c8[r["run"]] = r
    agg = defaultdict(lambda: defaultdict(list))
    for c in C:
        if c["status"] != "campaign":
            continue
        f = c["family"]
        if c.get("share_windows_overlapping_other_link") not in ("", None) and len((c.get("hops_hit") or "").split()) >= 2:
            agg[f]["ov"].append((float(c["share_windows_overlapping_other_link"]), c["usable_runs"]))
            agg[f]["st"].append((float(c["share_windows_starting_with_other_link"]), c["usable_runs"]))
            if c.get("gap_to_other_link_p50_s"):
                agg[f]["gap"].append((float(c["gap_to_other_link_p50_s"]), c["usable_runs"]))
        agg[f]["runs"].append(c["usable_runs"])
    for run, r in c8.items():
        f = fam_of.get(s1.cellname(run))
        if f is None:
            continue
        ev = r["ev"]
        agg[f]["c8n"].append(len(ev))
        agg[f]["c8m"].append(sum(1 for e in ev if len(e["plan0.5"]) >= 2))
        cl = {e["hop"]: frozenset(e["clients"]) for e in r["egress"]}
        agg[f]["c8s"].append(sum(1 for e in ev if len(e["plan0.5"]) >= 2 and not all(cl[a] <= cl[b] or cl[b] <= cl[a] for i, a in enumerate(e["plan0.5"]) for b in e["plan0.5"][i + 1:])))
    P("| family | usable runs | runs with >= 2 links hit | windows overlapping another link (run-weighted) | starting with another link | gap between links p50 s | "
      "C8 events | with >= 2 links | in different subtrees |")
    P("|---|---|---|---|---|---|---|---|---|")
    rows = []
    for f in sorted(agg):
        a = agg[f]
        wm = lambda v: (sum(x * w for x, w in v) / max(1, sum(w for _, w in v))) if v else None  # noqa: E731
        n8 = sum(a["c8n"])
        ov, st, gp = wm(a["ov"]), wm(a["st"]), wm(a["gap"])
        row = [f, sum(a["runs"]), sum(w for _, w in a["ov"]), ov, st, gp, n8, sum(a["c8m"]) / n8 if n8 else None, sum(a["c8s"]) / n8 if n8 else None]
        rows.append(row)
        F = lambda v, d=2: "-" if v is None else f"{v:.{d}f}"  # noqa: E731
        P(f"| {f} | {row[1]} | {row[2]} | {F(ov)} | {F(st)} | {F(gp, 1)} | {n8 or '-'} | {F(row[7])} | {F(row[8])} |")
    wcsv("s1-part2d-timing.csv", ["family", "usable runs", "runs >=2 links", "overlap share", "start-with share", "gap p50 s", "C8 events",
                                  "C8 >=2 links", "C8 different subtrees"], rows)
    # ---------------- Part 2e (cells with < 3 runs)
    few = [c for c in C if c["status"] == "campaign" and c.get("few_runs")]
    byc = Counter(c["campaign"] for c in few)
    P("")
    P("### e2) Cells with fewer than 3 usable runs")
    P("")
    P(f"{len(few)} of {sum(1 for c in C if c['status'] == 'campaign')} campaign cells: " + ", ".join(f"{k} {v}" for k, v in byc.most_common())
      + ". Full list: `S1/s1-part2e-few.csv`.")
    wcsv("s1-part2e-few.csv", ["cell", "campaign", "family", "usable runs", "data sets"],
         [[c["cell"], c["campaign"], c["family"], c["usable_runs"], c["data_sets"]] for c in few])
    (HERE / "tables.md").write_text("\n".join(L) + "\n")
    print(len(L), "lines")


if __name__ == "__main__":
    main(sys.argv[1])
