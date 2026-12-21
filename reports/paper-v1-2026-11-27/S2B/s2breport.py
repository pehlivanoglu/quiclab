#!/usr/bin/env python3
"""S2 Stage B report tables from s2b.py rows (scratchpad s2b/rows-emu.jsonl, rows-sim.jsonl, stage1.json).

    s2breport.py   -> S2B/b2-grouping.md, S2B/b2-grouping.csv, S2B/b3-cost.md, S2B/fb3.md (printed too)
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
sys.path[:0] = [str(REP / "npr-2026-11-17" / "incr" / "nprc")]
import fb_report as FBR  # noqa: E402

SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2b")
S1 = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s1/runs.csv")
NAMES = [("v2", "ours: grouping v2"), ("unmerged", "ours without the merge step (reader R1 alone)"),
         ("notol", "ours without the tolerance (p_miss = p_fa = 0)"),
         ("fb02", "FlowBot, radius 0.2 (published code)"), ("fb04", "FlowBot, radius 0.4 (paper)"),
         ("fbnn02", "FlowBot nearest neighbour, radius 0.2 (side row)"), ("fbnn04", "FlowBot nearest neighbour, radius 0.4 (side row)"),
         ("rmcat_sbd", "RFC 8382 SBD as implemented in the FlowBot code (rmcatSBD)"), ("dc_sbd", "dcSBD as implemented in the FlowBot code"),
         ("rfc8382", "RFC 8382, corrected (as written in the RFC)"), ("hayes", "Hayes et al. ToN 2020, corrected (dcSBD with step back)"),
         ("dcw", "DCW"), ("one", "all clients in one group"), ("alone", "every client alone")]
QUEUES = ("fq_codel", "codel", "pie", "red", "pfifo")


def bare(r):
    return r.split("-", 2)[2] if r.startswith("HO-") else r


def queue(r):
    for q in QUEUES:
        if f"-{q}-" in r:
            return q
    return "other"


def few(n):
    return " (few runs)" if n < 3 else ""


def metrics(rs, m):
    it = [({"events": r["events"], "leaves": r["leaves"]}, r["methods"][m]) for r in rs if m in r["methods"]]
    if not it:
        return None
    fb = FBR.own_fb(it)
    e = fb.get("end") or (None, None, None)
    mn = fb.get("mean") or (None, None, None)
    keys = ("leaves", "groups", "exact", "split", "mixed", "outside", "clients")
    fs = {k: sum(x["frag"][k] for _, x in it) for k in keys}
    we = [x.get("wrong_end") for _, x in it if x.get("wrong_end") is not None]
    nat = [r["native"][m] for r in rs if m in r.get("native", {})]
    tp, mp, tq = (sum(v[i] for v in nat) for i in range(3)) if nat else (0, 0, 0)
    return {"runs": len(it), "P": e[0], "R": e[1], "F1": e[2], "meanF1": mn[2], **fs,
            "wrong_end": sum(len(w) if isinstance(w, list) else w for w in we) if we else None,
            "nat_P": tp / mp if mp else None, "nat_R": tp / tq if tq else None, "nat_runs": len(nat)}


def f3(x):
    return "-" if x is None else f"{x:.3f}"


def table(sets, rows, L, C, note=""):
    L += ["| set | runs | method | end F1 | mean F1 | P / R (end, FlowBot measure) | exact / true leaves | split leaves | "
          "mixed groups | clients outside (share) | wrong merges at the end | own intervals: pair P / R |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, pred in sets:
        rs = [r for r in rows if pred(r)]
        if not rs:
            continue
        for m, lab in NAMES:
            x = metrics(rs, m)
            if x is None:
                continue
            nat = f"{f3(x['nat_P'])} / {f3(x['nat_R'])}" if x["nat_runs"] else "-"
            L.append(f"| {name}{few(x['runs'])} | {x['runs']} | {lab} | {f3(x['F1'])} | {f3(x['meanF1'])} | "
                     f"{f3(x['P'])} / {f3(x['R'])} | {x['exact']} / {x['leaves']} | {x['split']} | {x['mixed']} | "
                     f"{x['outside']} ({x['outside'] / max(1, x['clients']):.3f}) | "
                     f"{'-' if x['wrong_end'] is None else x['wrong_end']} | {nat} |")
            C.append([name, m, lab, x["runs"], x["F1"], x["meanF1"], x["P"], x["R"], x["exact"], x["leaves"], x["split"],
                      x["mixed"], x["outside"], x["clients"], x["wrong_end"], x["nat_P"], x["nat_R"]])
        L.append("| | | | | | | | | | | | |")
    if note:
        L += ["", note]
    L.append("")


def main():
    rows = []
    for f in ("rows-emu.jsonl", "rows-sim.jsonl"):
        p = SCR / f
        rows += [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []
    bad = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    camp = {x["name"]: x["campaign"] for x in csv.DictReader(open(S1))}
    mix = {}
    for s in ("emulation", "emulation, held-out"):
        c = Counter(re.sub(r"^2026-\d\d-\d\d_\d{4}_", "", camp.get(bare(r["run"]), "?")) for r in rows if r["set"] == s)
        mix[s] = ", ".join(f"{k} {v}" for k, v in c.most_common())
    n77 = f"list 77 ({mix['emulation']})"
    n107 = f"list 107 ({mix['emulation, held-out']})"
    L = ["# S2 Stage B: grouping table (B2), cost (B3), simulation needs (B4); FB-3", "",
         f"Rows {len(rows)}, errors {len(bad)} {[(b['run'], b['error'][:80]) for b in bad][:5]}.", ""]
    C = []
    emu = [("emulation pooled 184", lambda r: r["set"] in ("emulation", "emulation, held-out")),
           (n77, lambda r: r["set"] == "emulation"), (n107, lambda r: r["set"] == "emulation, held-out")]
    emu += [(f"emulation pooled 184, {q}", lambda r, q=q: r["set"] in ("emulation", "emulation, held-out") and queue(r["run"]) == q)
            for q in ("pfifo", "codel", "pie", "fq_codel", "red", "other")]
    emu += [("K6 E2 (GOP)", lambda r: r["set"].startswith("K6 E2"))]
    emu += [(f"K6 E2 GOP {g}", lambda r, g=g: r["set"].startswith("K6 E2") and f"gop{g}-" in r["run"]) for g in (500, 1000, 2000)]
    emu += [("K6 E3 (CoDel / fq_codel)", lambda r: r["set"].startswith("K6 E3")), ("together, 6 remaining", lambda r: r["set"] == "together")]
    L += ["## B2. Grouping, emulation (event closes of detector v3 at n = 6, own events by the plan rule)", ""]
    table(emu, rows, L, C)
    sim = []
    for nm, pre in (("simulation 100 clients", "simulation, 100 clients"), ("simulation 300 clients (dense)", "simulation, 300 clients")):
        sim += [(nm, lambda r, pre=pre: r["set"] == pre),
                (nm + ", pfifo only", lambda r, pre=pre: r["set"] == pre and queue(r["run"]) == "pfifo"),
                (nm + ", CoDel only (short queue limit, see note)", lambda r, pre=pre: r["set"] == pre and queue(r["run"]) == "codel")]
    sim += [("simulation C5 (1000 clients: T3u, T3u-sparse, T4)", lambda r: r["set"].startswith("simulation, C5")),
            ("simulation 1000 clients (B6 + uneven)", lambda r: "1000 clients" in r["set"])]
    L += ["## B2. Grouping, simulation (frozen-detector event closes: no n = 6 event list exists; preliminary)", ""]
    table(sim, rows, L, C, "CoDel rows of the 100 / 300-client sets: the simulation used a queue limit of 7.8 to 46.6 ms on "
          "the fast links against >= 122 ms in the testbed (simulation session). FlowBot 1000-client rows: the chain's "
          "finished runs only.")
    with open(HERE / "b2-grouping.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["set", "key", "method", "runs", "end F1", "mean F1", "P end", "R end", "exact", "true leaves", "split",
                    "mixed", "outside", "clients", "wrong merges end", "own-interval pair P", "own-interval pair R"])
        w.writerows(C)
    (HERE / "b2-grouping.md").write_text("\n".join(L) + "\n")
    # B3 cost
    K = ["## B3. Cost per decision (single core; measured where stated)", "",
         "| method | clients | runs | per decision p50 / p90 ms | decision | source |", "|---|---|---|---|---|---|"]
    by = defaultdict(list)
    for r in rows:
        n = r["clients"]
        cl = "8-20 (emulation)" if r["kind"] == "emu" else ("100" if n <= 150 else "300" if n <= 500 else "1000")
        v2 = r["methods"]["v2"]
        if v2.get("reader_ms_per_event") is not None and v2.get("ms_per_event") is not None:
            by[("ours: grouping v2 (reader + merge)", cl)].append(v2["reader_ms_per_event"] + v2["ms_per_event"])
    for (m, cl), v in sorted(by.items()):
        K.append(f"| {m} | {cl} | {len(v)} | {np.percentile(v, 50):.2f} / {np.percentile(v, 90):.2f} | per event close | "
                 "M: c7._read timers (reader_ms_per_event + merge ms_per_event), median over runs of the per-run mean |")
    fbc = defaultdict(list)
    items = {x["name"]: x for x in json.loads((P1 / "FB" / "items.json").read_text())}
    for f in sorted((P1 / "FB" / "out").glob("*.v9.json")):
        nm = f.name[:-8]
        if nm not in items:
            continue
        d = json.loads(f.read_text())
        if d["windows"]:
            fbc[items[nm]["kind"]].append(1000 * d["cpu_s"] / len(d["windows"]))
    for k, v in fbc.items():
        K.append(f"| FlowBot radius 0.2 (export not included) | {k} | {len(v)} | {np.percentile(v, 50):.1f} / "
                 f"{np.percentile(v, 90):.1f} | per 1.5 s window | M: fb_driver.py process CPU / windows (model, stage 1, clustering) |")
    k6 = HERE / "k6-sbd-labels.jsonl"
    if k6.exists():
        ws = []
        for x in k6.read_text().splitlines():
            r = json.loads(x)
            if "error" not in r:
                nwin = len(r["windows"]["rmcat_sbd"]) + len(r["windows"]["dc_sbd"]) + len(r["windows"]["dcw"])
                ws.append(1000 * r["wall_s"] / max(1, nwin))
        if ws:
            K.append(f"| RFC 8382 SBD + dcSBD + DCW together | 8 (K6) | {len(ws)} | {np.percentile(ws, 50):.1f} / "
                     f"{np.percentile(ws, 90):.1f} | per window (0.35 s SBD, 1.5 s DCW), all three methods | M: k6sbd.py wall "
                     "time / windows (input table included) |")
    fx = HERE / "sbdfix-labels.jsonl"
    if fx.exists():
        ws = []
        for x in fx.read_text().splitlines():
            r = json.loads(x)
            if "error" not in r:
                ws.append(1000 * r["wall_s"] / max(1, len(r["windows"]["rfc8382"]) + len(r["windows"]["hayes"])))
        if ws:
            K.append(f"| RFC 8382 corrected + Hayes corrected together | 8-20 (emulation) | {len(ws)} | {np.percentile(ws, 50):.2f} / "
                     f"{np.percentile(ws, 90):.2f} | per 0.35 s interval, both methods | M: sbdfix.py wall time / intervals "
                     "(log reading included) |")
    K += ["", "Missing: RFC 8382 SBD, dcSBD, DCW at 100 / 300 / 1000 clients (never run on simulation); FlowBot export "
          "time is per run, not per window (FB-flowbot.md section 3)."]
    (HERE / "b3-cost.md").write_text("\n".join(K) + "\n")
    # FB-3 stage 1
    F = ["## FB-3. FlowBot stage 1", ""]
    st = SCR / "stage1.json"
    if st.exists():
        S = json.loads(st.read_text())
        F += ["Bottlenecked flows per 1.5 s window by FlowBot's stage 1 (all flows of its table, sub-ctrl included). "
              "p10 / p50 / p90 of the per-window count pooled over windows; runs where no window reaches 10 are never "
              "grouped by the released clustering.", "",
              "| set | runs | windows | bottlenecked flows p10 / p50 / p90 | windows with >= 10 | runs with no window >= 10 |",
              "|---|---|---|---|---|---|"]
        groups = defaultdict(list)
        for nm, r in S.items():
            groups[r["set"]].append(r)
        for s, rs in sorted(groups.items()):
            w = sum(r["windows"] for r in rs)
            # pooled quantiles need the counts; per-run quantiles median instead
            F.append(f"| {s}{few(len(rs))} | {len(rs)} | {w} | {np.median([r['p10'] for r in rs]):.0f} / "
                     f"{np.median([r['p50'] for r in rs]):.0f} / {np.median([r['p90'] for r in rs]):.0f} (median over runs) | "
                     f"{sum(r['ge10'] for r in rs)} ({sum(r['ge10'] for r in rs) / max(1, w):.3f}) | "
                     f"{sum(r['max'] < 10 for r in rs)} |")
        F += ["", "Stage 1 against GT-L (corrected, chains merged; client windows, sub-ctrl out; window counted inside when "
              "its midpoint lies in an episode):", "",
              "| set | runs | client windows inside / outside | flagged inside | flagged outside |", "|---|---|---|---|---|"]
        for s, rs in sorted(groups.items()):
            c = Counter()
            n = 0
            for r in rs:
                if "gtl" in r:
                    c.update(r["gtl"])
                    n += 1
            if not n:
                continue
            ins, out = c["in_flag"] + c["in_no"], c["out_flag"] + c["out_no"]
            F.append(f"| {s}{few(n)} | {n} | {ins} / {out} | {c['in_flag'] / max(1, ins):.3f} | {c['out_flag'] / max(1, out):.3f} |")
    (HERE / "fb3.md").write_text("\n".join(F) + "\n")
    print("\n".join(L + K + F))


if __name__ == "__main__":
    main()
