#!/usr/bin/env python3
"""Report of the event-window sweep (evwin.py; user note 2026-11-23, items 1-6). -> refine/evwin/evwin.md"""
import json
from collections import defaultdict
from pathlib import Path

import fb_report as FB

HERE = Path(__file__).resolve().parent
OUT = HERE / "refine" / "evwin"
WS = (0.5, 1.0, 1.5, 2.0, 2.5)
VERS = ("b", "c2-D3", "c2z-D3")
TABLE_VERS = ("b", "c2-D3")   # user 2026-11-23: c2z left out of the tables; its wrong-1 share kept (item 6)
ITEM5_WS = (0.5, 1.0)        # user 2026-11-23: item 5 at 0.5 s and 1.0 s, b only
SETS = ("emulation", "simulation, 100 clients", "simulation, 300 clients", "simulation, uneven 1000 clients")


def wl(W):
    return f"{W:g} s (FROZEN)" if W == 0.5 else f"{W:g} s"


def load():
    P = []
    for f in ("emu-rows.jsonl", "sim-rows.jsonl"):
        p = OUT / f
        if p.exists():
            for x in p.read_text().splitlines():
                if x.strip():
                    P += json.loads(x)["parts"]
    return P


def items_of(parts, rule, ver):
    out = []
    for p in parts:
        for x in p["rows"][rule]:
            if x["ver"] == ver:
                out.append((p, x))
    return out


def fb_row(it):
    fb = FB.own_fb(it)
    e = [FB.at(x["scores"], "end") for _, x in it]
    g = sum(s["groups"] for s in e)
    tl = sum(sum(1 for v in p["leaves"].values() if v >= 2) for p, _ in it)
    up = sum(s["unplaced"] for s in e) / len(e)
    return (" / ".join(FB.fmt3(fb.get(k)) for k in FB.KO) + f" | {FB.fmt3(fb.get('end'))} | {FB.fmt3(fb.get('mean'))} | "
            f"{g} : {tl} | {up:.3f}")


def main():
    P = load()
    by = defaultdict(lambda: defaultdict(list))
    for p in P:
        by[p["set"]][p["W"]].append(p)
    order = [s for s in SETS if s in by] + sorted(s for s in by if s not in SETS)
    L = ["# Event-window sweep (user note 2026-11-23, items 1-6; measurement only, nothing in use changes)\n",
         __import__("evwin").__doc__.strip() + "\n",
         "Data sets: " + "; ".join(f"{s}: {len(by[s][0.5])} runs" for s in order) + ".\n"]
    # check
    L += ["## Check: W = 0.5 rebuilt against the stored events\n", "| data set | runs | events stored / rebuilt | events that differ | NA client-events that differ (simulation) |",
          "|---|---|---|---|---|"]
    for s in order:
        c = [p["check"] for p in by[s][0.5]]
        L.append(f"| {s} | {len(c)} | {sum(x['stored'] for x in c)} / {sum(x['rebuilt'] for x in c)} | {sum(x['differ'] for x in c)} | "
                 f"{sum(x.get('na_diff', 0) for x in c) if 'na_diff' in c[0] else '-'} |")
    L.append("")
    # item 2
    L += ["## Item 2: event building by window (time only)\n",
          "Planned event = plan windows (simulation grouping/windows.json, emulation v3-stimuli.csv) whose starts lie within "
          "0.5 s of each other. An event belongs to the planned event (latest start) one of whose windows holds its t0, from "
          "0.5 s before the start to 0.5 s after the end (as diag_c5.py). 'Joins separately starting congestion' = the "
          "event's alarm onsets belong to two or more different planned events (each onset: the planned event of a window "
          "that covers the client and holds the onset time, same tolerance). Multi-leaf (plan) = two or more leaves whose "
          "members are all in a window holding t0 (start <= t0 <= end + 0.5 s; run_meta's rule); multi-leaf (alarm) = "
          "alarming clients from two or more leaves.\n",
          "| data set | W | events : planned | planned split into >= 2 events | planned with no event | events outside every window | events joining separately starting congestion | multi-leaf share (plan / alarm) |",
          "|---|---|---|---|---|---|---|---|"]
    for s in order:
        for W in WS:
            st = [p["stats"] for p in by[s].get(W, [])]
            if not st:
                continue
            t = {k: sum(x[k] for x in st) for k in st[0]}
            L.append(f"| {s} | {wl(W)} | {t['events']} : {t['planned']} | {t['planned_split']} | {t['planned_none']} | "
                     f"{t['unmatched']} | {t['joins']} | {t['multi_plan'] / t['events']:.3f} / {t['multi_alarm'] / t['events']:.3f} |")
    L.append("")
    # item 3
    L += ["## Item 3: own-event counts, rule as now vs with 0.5 s before the planned start\n",
          "(leaf, own event) pairs summed over the runs; 'tol' adds events whose t0 lies up to 0.5 s before a window start "
          "of the leaf (emulation: added to the GT 'hot' rule, FLAG).\n",
          "| data set | W | own pairs now | own pairs tol | change |", "|---|---|---|---|---|"]
    for s in order:
        for W in WS:
            ps = by[s].get(W, [])
            if ps:
                a, b = sum(p["own_pairs"]["now"] for p in ps), sum(p["own_pairs"]["tol"] for p in ps)
                L.append(f"| {s} | {wl(W)} | {a} | {b} | {b - a:+d} ({(b - a) / a if a else 0:+.1%}) |")
    L.append("")
    # item 4
    L += ["## Item 4: grouping tables (hard reader, unchanged) by window and own-event rule\n",
          "FlowBot P/R/F1 by own events (fb_report.py): k 1 / 2 / 3 / 5 / 7 / 10 | end | mean over all own events | "
          "groups : true leaves (end) | not placed (end).\n"]
    for s in order:
        for rule in ("now", "tol"):
            L += [f"### {s}, own-event rule '{rule}'\n",
                  "| W | marks | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed |",
                  "|---|---|---|---|---|---|---|"]
            for W in WS:
                for ver in TABLE_VERS:
                    it = items_of(by[s].get(W, []), rule, ver)
                    if it:
                        L.append(f"| {wl(W)} | {ver} | {fb_row(it)} |")
            L.append("")
    # item 5
    L += ["## Item 5: C5 runs, b and c2z per own event\n"]
    for s in order:
        if "-C5-" not in s:
            continue
        ps = {p["W"]: p for lst in by[s].values() for p in lst}
        fix = {}
        for ver in ("b", "c2z-D3"):
            fix[ver] = next((W for W in WS if W in ps and all(v[1] == 1 and v[2] == 0 for n, v in ps[W]["final"][ver].items()
                                                             if n == "l03")), None)
        Wb = fix["b"]
        L.append(f"### {s}\n")
        L.append(f"Smallest window at which l03 ends in one block with no member left out: b {fix['b']}, c2z {fix['c2z-D3']} "
                 "(windows tried 0.5-2.5 s). Tables below: b at 0.5 s and 1.0 s.\n")
        for W in [w for w in ITEM5_WS if w in ps]:
            p = ps[W]
            for rule in ("now", "tol"):
                rows = {x["ver"]: x for x in p["rows"][rule]}
                leaves = sorted(p["leaves"])
                kmax = max((max(map(int, rows[v]["ownsnap"][n]), default=0) for v in ("b",) for n in leaves), default=0)
                L += [f"W {wl(W)}, own rule '{rule}': recall per own event k (pooled FlowBot recall, size-weighted; per leaf "
                      "recall part in brackets, '-' = the leaf has no k-th own event)\n",
                      "| k | b |", "|---|---|"]
                for k in range(1, kmax + 1):
                    cells = []
                    for v in ("b",):
                        x = rows[v]
                        fb = FB.own_fb([(p, {"ownsnap": {n: {str(k): x["ownsnap"][n][str(k)]} for n in leaves
                                                          if str(k) in x["ownsnap"][n]}})])
                        per = " ".join(f"{n}:{x['ownsnap'][n][str(k)][1]:.2f}" if str(k) in x["ownsnap"][n] else f"{n}:-" for n in leaves)
                        cells.append(f"{fb[k][1]:.2f} [{per}]" if k in fb else "-")
                    L.append(f"| {k} | " + " | ".join(cells) + " |")
                L.append("")
            L += [f"W {wl(W)}: largest block per leaf at the end (leaf members in it / leaf size; blocks holding members; not placed)\n",
                  "| leaf | b |", "|---|---|"]
            for n in sorted(p["leaves"]):
                L.append(f"| {n} | " + " | ".join(f"{p['final'][v][n][0]} / {p['final'][v][n][3]}; {p['final'][v][n][1]}; "
                                                    f"{p['final'][v][n][2]}" for v in ("b",)) + " |")
            L.append("")
    # item 6
    L += ["## Item 6: c2z, delay-rule 1s among clients that did not alarm\n",
          "Member = in a truth set congested at t0 (simulation: a window holds t0 from 0.5 s before its start to 0.5 s after "
          "its end, 'up' = every client; emulation: the event's GT 'hot' sets). Share = non-members / all such 1s.\n",
          "| data set | W | delay 1s: members | non-members | non-member share |", "|---|---|---|---|---|"]
    for s in order:
        for W in WS:
            ps = by[s].get(W, [])
            if ps:
                m = sum(p["wrong1"]["delay1_members"] for p in ps)
                n = sum(p["wrong1"]["delay1_nonmembers"] for p in ps)
                L.append(f"| {s} | {wl(W)} | {m} | {n} | {n / (m + n) if m + n else 0:.3f} |")
    L.append("")
    (OUT / "evwin.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
