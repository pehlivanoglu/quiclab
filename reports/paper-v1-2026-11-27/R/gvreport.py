#!/usr/bin/env python3
"""Report of the merge-step variants (frozen, S, M-a, M-b): R/gvar.md, R/gvar-dense-B.png. Reads ROOT/gvar/*.

Grouping measures: R/cfg.py's (each leaf's last own event, way A = a configuration's repetitions' leaves pooled, then
the mean over configurations; pooled over all leaves beside). Configuration = run name without -rN.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402

ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27") / "gvar"
KINDS = ("frozen", "S", "Ma", "Mb")
LAB = {"frozen": "frozen", "S": "S (sparse)", "Ma": "M-a (fresh)", "Mb": "M-b (part's record)"}
POINTS = ((None, "last own event"), (1, "k = 1"), (3, "k = 3"), (5, "k = 5"), (10, "k = 10"))
MEAS = ("F1", "ARI", "exact", "outside")
SUF = "-test" if "--test" in sys.argv else ""
OUTD = (ROOT / "test-report") if SUF else HERE
OUTD.mkdir(parents=True, exist_ok=True)


def jl(p):
    rs = [json.loads(x) for x in open(p) if x.strip()]
    return [r for r in rs if "error" not in r], [r.get("run") for r in rs if "error" in r]


def setname(r):
    if r.get("src") == "emulation":
        return "grouping list"
    return "1000 clients" if r["clients"] >= 1000 else "dense 300"


def cell(run):
    return re.sub(r"^HO-K\d-", "", re.sub(r"-r\d+$", "", run))


def meta():
    out = {}
    for x in csv.DictReader(open(P1 / "S1" / "s1-cells.csv")):
        out[x["cell"]] = {"family": x["family"], "queue": x["queues"], "type": x["type"]}
    return out


def by_cfg(rows):
    g = defaultdict(list)
    for r in rows:
        g[CF.cfg_of(r["run"])].append(r)
    return g


def meas(rs, key):
    return CF.measure([x for r in rs for x in CF.entries(r, "v2", key)])


def main():
    MT = meta()
    L = ["# Merge-step variants: frozen, S, M-a, M-b (measured; my reading marked)", "",
         "Code: R/gvar.py (variants), R/gvrun.py (runs), R/gvreport.py. Proposals and answers: R/mcost-remedies.md. "
         "Frozen = grouping_v2 as it is. S = sparse storage. M-a / M-b = merge applied to the partition (joined block "
         "starts fresh / takes the record of its part with more joint events). No setting changed.", ""]
    ck, ckbad = jl(ROOT / "check.jsonl")
    L += [f"Checks (before the batch): S identical to frozen after every event on {sum(r['S_events_differ'] == 0 for r in ck)} "
          f"of {len(ck)} runs (largest score change at the end {max(r['S_max_score_change_end'] for r in ck):.3g}); M with joins "
          f"off identical to frozen on {sum(r['Moff_events_differ'] == 0 for r in ck)} of {len(ck)} runs. M-a / M-b: after "
          "every event of the 202 lists every client in one block, no pair of live blocks at or above the level.", ""]
    rows, rep = {}, {}
    for k in KINDS:
        rows[k], b1 = jl(ROOT / f"rows-{k}{SUF}.jsonl")
        rep[k], b2 = jl(ROOT / f"replay-{k}{SUF}.jsonl")
        if b1 or b2:
            L.append(f"Errors {LAB[k]}: rows {b1}, replay {b2}")
    sets = ("grouping list", "1000 clients", "dense 300")
    # ---- 1. grouping measures
    L += ["## 1. Grouping at each group's last own event and after k own events", "",
          "Mean over configurations (way A) / pooled over leaves. 'outside' = size-weighted share of a leaf's clients in "
          "no group of two or more.", ""]
    for s in sets:
        L += [f"### {s}", "", "| variant | point | F1 | ARI | exact | outside | configurations |", "|---|---|---|---|---|---|---|"]
        for k in KINDS:
            g = by_cfg([r for r in rows[k] if setname(r) == s])
            for key, lab in POINTS:
                A = [a for a in (meas(rs, key) for rs in g.values()) if a]
                P = meas([r for rs in g.values() for r in rs], key)
                cells = [f"{np.mean([a[m] for a in A]):.3f} / {P[m]:.3f}" if A and P else "-" for m in MEAS]
                L.append(f"| {LAB[k]} | {lab} | " + " | ".join(cells) + f" | {len(A)} |")
        L += ["", "F1 at the last own event against frozen, per configuration (lower / equal / higher):", ""]
        g0 = {c: meas(rs, None) for c, rs in by_cfg([r for r in rows["frozen"] if setname(r) == s]).items()}
        for k in KINDS[1:]:
            gk = {c: meas(rs, None) for c, rs in by_cfg([r for r in rows[k] if setname(r) == s]).items()}
            lo = eq = hi = 0
            for c, a in g0.items():
                b = gk.get(c)
                if a and b:
                    if abs(b["F1"] - a["F1"]) < 1e-12:
                        eq += 1
                    elif b["F1"] < a["F1"]:
                        lo += 1
                    else:
                        hi += 1
            L.append(f"- {LAB[k]}: {lo} / {eq} / {hi}")
        L.append("")
    # ---- 2. M-a against M-b after 1, 3, 5, 10 own events (all sets)
    L += ["## 2. M-a against M-b after 1, 3, 5 and 10 own events (mean over configurations)", "",
          "| set | point | F1 M-a / M-b | ARI M-a / M-b | exact M-a / M-b | outside M-a / M-b |", "|---|---|---|---|---|---|"]
    for s in sets:
        for key, lab in POINTS[1:] + POINTS[:1]:
            cs = []
            for m in MEAS:
                v = []
                for k in ("Ma", "Mb"):
                    A = [a for a in (meas(rs, key) for rs in by_cfg([r for r in rows[k] if setname(r) == s]).values()) if a]
                    v.append(f"{np.mean([a[m] for a in A]):.3f}" if A else "-")
                cs.append(" / ".join(v))
            L.append(f"| {s} | {lab} | " + " | ".join(cs) + " |")
    L.append("")
    # ---- 3. B, single-client blocks, joins, cycles
    L += ["## 3. Live blocks B and joins", "",
          "B after k events: mean over the runs reaching k (max in brackets). Joins / cycles (M only): blocks joined; "
          "joined blocks later split again by the reader.", "",
          "| set | variant | B@10 | B@25 | B@50 | B@100 | B end | share of 1-client blocks at the end | joins (total) | "
          "join-then-split cycles (total; runs with >= 1) |", "|---|---|---|---|---|---|---|---|---|---|"]
    for s in sets:
        for k in KINDS:
            rs = [r for r in rep[k] if setname(r) == s and r["events"]]
            cells = []
            for c in (10, 25, 50, 100):
                v = [r["B"][c - 1] for r in rs if r["events"] >= c]
                cells.append(f"{np.mean(v):.1f} ({max(v)})" if v else "-")
            end = [r["B"][-1] for r in rs]
            one = [sum(1 for x in r["end_sizes"] if x == 1) / len(r["end_sizes"]) for r in rs]
            jn = sum(r["joins"] or 0 for r in rs) if k in ("Ma", "Mb") else "-"
            cy = f"{sum(r['cycles'] or 0 for r in rs)}; {sum(1 for r in rs if r['cycles'])}" if k in ("Ma", "Mb") else "-"
            L.append(f"| {s} | {LAB[k]} | " + " | ".join(cells) + f" | {np.mean(end):.1f} ({max(end)}) | {np.mean(one):.3f} | {jn} | {cy} |")
    L.append("")
    L += ["Join-then-split cycles per run (M-a / M-b), runs with at least one:", "",
          "| run | set | M-a joins / cycles | M-b joins / cycles |", "|---|---|---|---|"]
    ra = {r["run"]: r for r in rep["Ma"]}
    rb = {r["run"]: r for r in rep["Mb"]}
    for run in sorted(set(ra) | set(rb), key=lambda x: -((ra.get(x) or {}).get("cycles") or 0)):
        a, b = ra.get(run, {}), rb.get(run, {})
        if (a.get("cycles") or 0) + (b.get("cycles") or 0):
            L.append(f"| {run} | {setname(a or b)} | {a.get('joins')} / {a.get('cycles')} | {b.get('joins')} / {b.get('cycles')} |")
    L.append("")
    # ---- 4. dense set, M-a and M-b separately
    L += ["## 4. Dense set (300 clients): frozen, M-a, M-b", "",
          "Withdrawn by frozen = client pairs in one reported group (>= 2 clients) after event t-1 and not after event t "
          "(both still placed), frozen method; kept = of those, pairs that the variant reports in one group after event "
          "t. B over the events: R/gvar-dense-B.png.", "",
          "| run | variant | B end (max) | F1 | ARI | exact | withdrawn by frozen | kept by the variant |", "|---|---|---|---|---|---|---|---|"]
    for run in sorted({r["run"] for r in rep["frozen"] if setname(r) == "dense 300"}):
        for k in ("frozen", "Ma", "Mb"):
            r = next((x for x in rep[k] if x["run"] == run), None)
            w = next((x for x in rows[k] if x["run"] == run), None)
            m = meas([w], None) if w else None
            if r is None:
                continue
            L.append(f"| {run} | {LAB[k]} | {r['B'][-1]} ({max(r['B'])}) | " +
                     (" | ".join(f"{m[x]:.3f}" for x in ("F1", "ARI", "exact")) if m else "- | - | -") +
                     f" | {r['frozen_withdrawn_client_pairs'] if r['frozen_withdrawn_client_pairs'] is not None else '-'} | "
                     f"{r['kept_by_variant'] if r['kept_by_variant'] is not None else '-'} |")
    L.append("")
    # ---- 5. families / weak spots
    L += ["## 5. Where each variant differs most from frozen (grouping list; F1 at the last own event)", "",
          "Per scenario family: mean over its configurations of (variant - frozen). Top 6 by absolute difference, then "
          "the weak spots: viewers that join (families with 'join' or 'churn'), per-flow queues (FQ-CoDel cells), the "
          "set-up of Hayes et al. (hytb).", ""]
    g0 = {c: meas(rs, None) for c, rs in by_cfg([r for r in rows["frozen"] if setname(r) == "grouping list"]).items()}
    for k in KINDS[1:]:
        gk = {c: meas(rs, None) for c, rs in by_cfg([r for r in rows[k] if setname(r) == "grouping list"]).items()}
        fam = defaultdict(list)
        for c, a in g0.items():
            b = gk.get(c)
            if a and b:
                mt = MT.get(cell(c), {"family": "?", "queue": "?", "type": "?"})
                fam[mt["family"]].append((b["F1"] - a["F1"], b["exact"] - a["exact"]))
        top = sorted(fam.items(), key=lambda kv: -abs(np.mean([x[0] for x in kv[1]])))[:6]
        L += [f"### {LAB[k]}", "", "| family | configurations | F1 diff (mean) | exact diff (mean) |", "|---|---|---|---|"]
        for f, v in top:
            L.append(f"| {f} | {len(v)} | {np.mean([x[0] for x in v]):+.3f} | {np.mean([x[1] for x in v]):+.3f} |")
        weak = {"viewers that join": lambda mt: "join" in mt["family"] or "churn" in mt["family"],
                "per-flow queues (FQ-CoDel)": lambda mt: "fq_codel" in mt["queue"],
                "Hayes et al. set-up (hytb)": lambda mt: mt["type"] == "hytb"}
        for name, sel in weak.items():
            v = []
            for c, a in g0.items():
                b = gk.get(c)
                mt = MT.get(cell(c), {"family": "?", "queue": "?", "type": "?"})
                if a and b and sel(mt):
                    v.append((a["F1"], b["F1"], a["exact"], b["exact"]))
            if v:
                L.append(f"| weak spot: {name} | {len(v)} | {np.mean([x[1] - x[0] for x in v]):+.3f} (frozen {np.mean([x[0] for x in v]):.3f}) | "
                         f"{np.mean([x[3] - x[2] for x in v]):+.3f} (frozen {np.mean([x[2] for x in v]):.3f}) |")
            else:
                L.append(f"| weak spot: {name} | 0 | - | - |")
        L.append("")
    # ---- 6. cost on the recorded runs
    L += ["## 6. Cost on the recorded runs (single process per run)", "",
          "| set | variant | ms/event p50 (median over runs) | ms/event p99 (max over runs) | stored pairs at the end mean (max) | "
          "peak RSS MB (max) |", "|---|---|---|---|---|---|"]
    for s in sets:
        for k in KINDS:
            rs = [r for r in rep[k] if setname(r) == s and r["events"]]
            P = [r["pairs"][-1] for r in rs]
            L.append(f"| {s} | {LAB[k]} | {np.median([r['ms_p50'] for r in rs]):.2f} | {max(r['ms_p99'] for r in rs):.2f} | "
                     f"{np.mean(P):.0f} ({max(P)}) | {max(r['peak_rss_mb'] for r in rs):.0f} |")
    L.append("")
    # ---- 7. synthetic grid
    S = [json.loads(f.read_text()) for f in sorted(ROOT.glob("synth-*.json"))]
    if S:
        L += ["## 7. Synthetic speed grid (L 10 links, q 0.9, single core; 500 events, 100 events in the cells with B = 10 000)", "",
              "first / last p50 = the first and the last min(100, events / 2) events (50 / 50 in the B = 10 000 cells).", "",
              "B = blocks at the start (the reader's own split of the starting block into B equal blocks, B / L per link); "
              "under M blocks are joined as the events go on (B end).", "",
              "| N | B | variant | events | ms/event p50 | p99 | first 100 p50 | last 100 p50 | refine / update / bound / groups p50 ms | "
              "stored pairs end | n_AB > 0 end | B end | joins / cycles | peak RSS MB |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for s in sorted(S, key=lambda s: (s["N"], s["B"], KINDS.index(s["kind"]))):
            p = s["parts_p50"]
            e, live, st, nz = s["trace"][-1]
            jc = f"{s['joins']} / {s['cycles']}" if s["joins"] is not None else "-"
            L.append(f"| {s['N']} | {s['B']} | {LAB[s['kind']]} | {s['events']} | {s['ms_p50']:.2f} | {s['ms_p99']:.2f} | {s['first_ms_p50']:.2f} | "
                     f"{s['last_ms_p50']:.2f} | {p['refine']:.2f} / {p['update']:.2f} / {p['bound']:.2f} / {p['groups']:.2f} | "
                     f"{st} | {nz} | {live} | {jc} | {s['peak_rss_mb']:.0f} |")
        miss = [f.name for f in ROOT.glob("synth-*.err")]
        if miss:
            L += ["", "Cells stopped (memory cap or error): " + ", ".join(miss)]
        L.append("")
    # ---- plot
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    runs = sorted({r["run"] for r in rep["frozen"] if setname(r) == "dense 300"})
    if runs:
        fig, axs = plt.subplots(1, len(runs), figsize=(3.2 * len(runs), 2.6), squeeze=False)
        for ax, run in zip(axs[0], runs):
            for k, col, ls in (("frozen", "#000000", "-"), ("Ma", "#1f77b4", "--"), ("Mb", "#d62728", ":")):
                r = next((x for x in rep[k] if x["run"] == run), None)
                if r:
                    ax.plot(range(1, len(r["B"]) + 1), r["B"], color=col, ls=ls, lw=1, label=LAB[k])
            ax.set_title(run.replace("sim-C-", ""), fontsize=7)
            ax.set_xlabel("event", fontsize=7)
            ax.tick_params(labelsize=7)
        axs[0][0].set_ylabel("live blocks B", fontsize=7)
        axs[0][0].legend(fontsize=6)
        fig.tight_layout()
        fig.savefig(OUTD / "gvar-dense-B.png", dpi=180)
        plt.close(fig)
    OUTD.mkdir(exist_ok=True)
    (OUTD / "gvar.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:40]))


if __name__ == "__main__":
    main()
