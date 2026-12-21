#!/usr/bin/env python3
"""Proposed rule-based lists for the general results (task 2026-12-01, part A). Reading only; nothing fixed.

Universe: R/inv.csv (healthy runs; R/inv.py). In scope (user, A.1): every healthy emulation run except the S2 A1
removed runs (fb*, CAKE), the two runs excluded as not reliable (npr-2026-11-17/valset.md:175) and gate runs.
Run attributes from S1/s1-cells.csv (cell = configuration without -rN / .aN / HO-Kn-): leaves, clients per leaf,
stimulus kinds. Configuration names: R/cfg.py cfg_of (strips -rN and .aN).

Proposed rules:
  D (detection): every in-scope run. Event runs are scored with F6/paper_score.py; runs without a planned stimulus
     (calm, negcalm) give the calm rows only (false alarms; no recall or delay).
  G (grouping): every in-scope run whose topology has at least two leaves holding two or more clients each, and at
     least one planned congestion stimulus (any stimulus kind except 'loss'; a run with only private access
     congestion or only loss has no shared link to group by).

    lists.py   -> R/lists-proposal.md, R/lists-proposal.csv
"""
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402
import k7prep as K7P  # noqa: E402

OUTNAME = Path("lists-final")
NOT_RELIABLE = {"v4-L11-spause-def-pfifo-r2", "v4-T2-sburst-jit5-pfifo-r2"}
# runs kept although a health check failed (user decisions; the reason is in the cited file)
KEPT_DESPITE_CHECK = {"v4-C1-sramp-copa-pfifo-r2": "K7 4_health: tracer and kernel drop counters differ by 1 of 81,207 "
                      "(user 2026-12-01; K7/HEALTH-EXCEPTIONS.md)"}
QN = {"pfifo": "drop-tail", "codel": "CoDel", "pie": "PIE", "red": "RED", "fq_codel": "FQ-CoDel"}


def cell(run):
    return re.sub(r"^HO-K\d-", "", CF.cfg_of(run))


def leaves2(x):
    n = int(x["leaves"] or 0)
    cpl = [int(v) for v in re.findall(r"\d+", x["clients_per_leaf"] or "")]
    if len(cpl) == 1:
        cpl = cpl * n
    return sum(1 for v in cpl if v >= 2)


def main():
    S = {x["cell"]: x for x in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}
    inv = list(csv.DictReader(open(HERE / "inv.csv")))
    rows = []
    for r in inv:
        if r["src"] != "emulation":
            continue
        out = None
        if "removed" in r["category"]:
            out = "S2 A1 removed (" + r["category"].split("removed: ")[-1].rstrip("]") + ")"
        elif r["run"] in NOT_RELIABLE:
            out = "not reliable (valset.md:175)"
        elif r["family"] == "gate" or "-GATE-" in r["run"]:
            out = "gate run"
        x = K7P.s1_attrs(cell(r["run"]), S)   # S1 row; K7 cells without one: the sibling's (R/k7prep.py)
        if x is None and not out:
            out = "no S1 cell (attributes unknown)"
        stim = [k.split(":")[0] for k in (x["stim_kinds"] if x else "").split() if k]
        congest = [k for k in stim if k != "loss"]
        l2 = leaves2(x) if x else 0
        inD = out is None
        topo = x["topology"] if x else "-"
        inG = out is None and l2 >= 2 and bool(congest) and topo != "T-HAYES"
        whyG = ("" if inG else out or ("fewer than two leaves with >= 2 clients" if l2 < 2 else
                                         "no planned congestion stimulus (calm / loss only)" if not congest else
                                         "true groups overlap (T-HAYES: per-link true sets)"))
        cur = r["category"]
        rows.append({"run": r["run"], "campaign": r["campaign"], "config": CF.cfg_of(r["run"]), "family": r["family"],
                     "queue": QN.get(x["queues"], x["queues"] or "-") if x else "-", "cc": (x["cc"] or "-").replace("bbr", "BBR").replace("copa", "Copa") if x else "-",
                     "hours": float(r["dur_s"]) / 3600, "current": cur, "out": out or "", "D": inD, "G": inG,
                     "why_not_G": whyG, "leaves2": l2, "topology": topo, "stim": " ".join(stim) or "none",
                     "calm_row_only": inD and not congest, "fa_only": inD and not congest})
    with open(HERE / OUTNAME.with_suffix(".csv").name, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    def size(rs):
        return len({r["config"] for r in rs}), len(rs), sum(r["hours"] for r in rs)

    def fmt(rs):
        c, n, h = size(rs)
        return f"{c} / {n} / {h:.1f}"
    D = [r for r in rows if r["D"]]
    G = [r for r in rows if r["G"]]
    curD = [r for r in rows if r["current"].startswith("(1)")]
    curG = [r for r in rows if r["current"] in ("(2)", "(1)+(2)")]
    L = ["# Lists for the general results (part A; fixed by the user 2026-12-01)", "",
         "Rules and sources: R/lists.py docstring; one row per run: R/lists-final.csv (simulation: R/lists-final-sim.csv). Cells: configurations / runs / "
         "emulated hours. Configuration = R/cfg.py cfg_of (strips -rN and .aN).", "",
         "## Rules", "",
         "- **D (detection):** every healthy in-scope emulation run (out: fb*, CAKE, the two not-reliable runs, gate runs). "
         "A run without a planned congestion stimulus (calm, negcalm, sshortrfc, random loss nloss / neglossh) counts for "
         "the false-alarm measures only; precision, recall, delay and the harm measures are means over the configurations "
         "with a planned congestion stimulus (every report states how many configurations each measure is a mean over).",
         "- **G (grouping):** every run of D whose topology has at least two leaves holding two or more clients each, with "
         "at least one planned congestion stimulus other than random loss, and whose true groups are disjoint sets of "
         "clients. T-HAYES (per-link true sets that overlap) stays out of G and in D; its grouping row is given separately.",
         "- Single-leaf runs stay out of G.",
         "- **Simulation, scale rows:** the 17 configurations of the paper (34 runs) and the six C2 L50 / L100 / uneven "
         "configurations with 300 clients (12 runs); the other twelve simulation configurations stay out.", "",
         "## Size", "", "| list | configurations / runs / hours |", "|---|---|",
         f"| detection, today (main list) | {fmt(curD)} |", f"| detection, rule D | {fmt(D)} |",
         f"| of which with a stimulus (detection rows) | {fmt([r for r in D if not r['calm_row_only']])} |",
         f"| of which without (false-alarm measures only) | {fmt([r for r in D if r['calm_row_only']])} |",
         f"| grouping, today (184 list) | {fmt(curG)} |", f"| grouping, rule G | {fmt(G)} |", ""]
    for name, lst, cur in (("D", D, curD), ("G", G, curG)):
        new = [r for r in lst if r not in cur]
        gone = [r for r in cur if r not in lst]
        L += [f"## Rule {name}: what it takes in beyond today's list (by current place)", "",
              "| current place | family | configurations / runs / hours |", "|---|---|---|"]
        g = defaultdict(list)
        for r in new:
            g[(r["current"], r["family"])].append(r)
        for (c, f), rs in sorted(g.items()):
            L.append(f"| {c} | {f} | {fmt(rs)} |")
        L += ["", f"Leaves out of today's list: {fmt(gone) if gone else 'nothing'}" +
              (" — " + "; ".join(sorted({f'{r['config']} ({r['out'] or r['why_not_G']})' for r in gone})) if gone else ""), ""]
    L += ["## Rule G: in-scope runs it leaves out, with the reason", "", "| reason | family | configurations / runs / hours |", "|---|---|---|"]
    g = defaultdict(list)
    for r in D:
        if not r["G"]:
            g[(r["why_not_G"], r["family"])].append(r)
    for (why, f), rs in sorted(g.items()):
        L.append(f"| {why} | {f} | {fmt(rs)} |")
    L += ["", "## Kept although a health check failed", "", "| run | reason |", "|---|---|"] + \
         [f"| {k} | {v} |" for k, v in KEPT_DESPITE_CHECK.items()]
    L += ["", "## Out of both lists (healthy emulation runs)", "", "| reason | configurations / runs / hours |", "|---|---|"]
    g = defaultdict(list)
    for r in rows:
        if r["out"]:
            g[r["out"]].append(r)
    for why, rs in sorted(g.items()):
        L.append(f"| {why} | {fmt(rs)} |")
    for name, lst in (("D", D), ("G", G)):
        for dim in ("family", "queue", "cc"):
            L += ["", f"## Rule {name} by {dim}", "", f"| {dim} | configurations / runs / hours | today's list |", "|---|---|---|"]
            cur = curD if name == "D" else curG
            for v in sorted({r[dim] for r in lst} | {r[dim] for r in cur}):
                L.append(f"| {v} | {fmt([r for r in lst if r[dim] == v])} | {fmt([r for r in cur if r[dim] == v])} |")
    # A.3 simulation configurations in no list
    R26 = {(x["campaign"], x["run"] or x["name"]): x for x in csv.DictReader(open(P1.parent / "inventory-2026-11-26" / "runs.csv"))
           if x["source"] != "emulation"}
    simr = [r for r in inv if r["src"] == "simulation"]
    sims = defaultdict(list)
    for r in simr:
        sims[CF.cfg_of(re.sub(r"-fast$", "", r["run"]))].append(r)
    L += ["", "## A.3 Simulation", "",
          "In the general rows at scale (the user's decision): the simulation grouping sets, the dense sets inside "
          f"(configurations / runs / hours: {fmt([{'config': CF.cfg_of(r['run']), 'hours': float(r['dur_s']) / 3600} for r in simr if 'grouping sets' in r['category']])}).", "",
          "Simulation configurations in no list (healthy, sim inventory 2026-11-26). Stage, status and the decision cited "
          "are from that inventory; 'scope' is my reading, for your decision.", "",
          "| configuration | campaigns (runs) | stage / status | decision cited in the inventory | why in no list | scope (reading) |",
          "|---|---|---|---|---|---|"]
    for c, rs in sorted(sims.items()):
        if any(not r["category"].startswith("(4)") for r in rs):
            continue
        x = R26.get((rs[0]["campaign"], rs[0]["run"]), {})
        st = x.get("stage", "")
        if st.startswith("B2") or st == "gate":
            why, scope = ("stage B2: the small simulated copies of emulation cells (8 to 24 clients) used to check the "
                          "simulator against the testbed; reason not recorded", "out (simulator check, not a result at scale)")
        elif st == "C" and "-C2-" in c:
            why, scope = ("stage C, 300 clients, L50 / L100 / uneven layouts: not in the simulation grouping sets (S2 A1 "
                          "lists only C2 L10); reason not recorded", "in (a scale configuration like the others)")
        elif st == "C-test":
            why, scope = ("test runs of the night chain 2026-11-22", "out (test)")
        else:
            why, scope = ("sizing / smoke runs for stage C", "out (test)")
        camps = ", ".join(f"{k} ({v})" for k, v in sorted({(r['campaign'], sum(1 for y in rs if y['campaign'] == r['campaign'])) for r in rs}))
        L.append(f"| {c} | {camps} | {st} / {x.get('status', '')} | {x.get('decision', '')} | {why} | {scope} |")
    (HERE / OUTNAME.with_suffix(".md").name).write_text("\n".join(L) + "\n")
    print("\n".join(L[:40]))


if __name__ == "__main__":
    main()
