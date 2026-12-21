#!/usr/bin/env python3
"""Coverage target and missing runs (task 2026-12-01, Part 2). Reading only; nothing is planned in the suite, nothing run.

Target (the user's, to be confirmed), all at the default point DEF (s 0.30, U 0.50) on each type's DEF topology of the
v4 suite, configuration names in the existing scheme v4-<block>-<type>-<variant>-<aqm>, the block of the existing
sibling cell (same seeds across queues, as the suite's rule), Copa as in K3 C1 (variant 'copa', opts cc=copa):
  detection: calm, sburst, sramp, stcp, smild (3 levels, as T3) x {pfifo, codel, pie, red, fq_codel} with BBR,
             x {pfifo, codel} with Copa;
  grouping:  hhier, hindep, huneven, hshift, hconc (f050) x the five queues with BBR; hhier, hindep x {pfifo, codel}
             with Copa;
  plus every configuration of the two lists with one repetition topped up to two.
Existing runs per configuration: the detection main list and the grouping list (R/cov.csv); calm is in neither list,
its runs are counted from S1/s1-cells.csv usable runs (calm list). K6 runs are in neither list; listed as an option.
Durations: median planned length per type from the v4 plans (seconds); disk per run from K6 / K1 folder sizes.

    k7plan.py   -> R/k7-plan.md, R/k7-plan.csv
"""
import csv
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
Q5 = ("pfifo", "codel", "pie", "red", "fq_codel")
Q2 = ("pfifo", "codel")
# type -> (topology key, DEF topology name, duration s, disk GB per run, block BBR, variants BBR, block Copa, variant Copa)
T = {
    "calm":    ("base", "T-BASE", 120, 0.08, "A1", ["base"], "C1", ["copa-def"]),
    "sburst":  ("base", "T-BASE", 344, 0.36, "A2", ["def"], "C1", ["copa"]),
    "sramp":   ("base", "T-BASE", 223, 0.25, "A3", ["def"], "C1", ["copa"]),
    "stcp":    ("base", "T-BASE", 337, 0.36, "A3", ["def"], "C1", ["copa"]),
    "smild":   ("base", "T-BASE", 330, 0.35, "T3", ["u105", "u110", "u115"], "C1", ["copa-u105", "copa-u110", "copa-u115"]),
    "hhier":   ("split4l", "T-SPLIT4L", 956, 1.20, "A4", ["def"], "C1", ["copa"]),
    "hindep":  ("split4l", "T-SPLIT4L", 600, 0.75, "A5", ["def"], "C1", ["copa"]),
    "huneven": ("unevenl", "T-UNEVENL", 600, 1.03, "A6", ["def"], None, None),
    "hshift":  ("split4l", "T-SPLIT4L", 625, 0.80, "N1", ["def"], None, None),
    "hconc":   ("par k=2", "T-PARk (k 2)", 815, 0.78, "N4", ["f050"], None, None),
}
DET = ("calm", "sburst", "sramp", "stcp", "smild")
GRP = ("hhier", "hindep", "huneven", "hshift", "hconc")
COPA_DET, COPA_GRP = DET, ("hhier", "hindep")
# K6 runs (neither list) that match a target cell: configuration of the target -> K6 configuration (3 runs each)
K6 = {"v4-A6-huneven-def-fq_codel": "v4-E3-huneven-def-fq_codel", "v4-N4-hconc-f050-codel": "v4-E3-hconc-f050-codel",
      "v4-N4-hconc-f050-fq_codel": "v4-E3-hconc-f050-fq_codel"}
# AQM x topology pairs never run in any campaign so far (from the plans): flagged, not changed
NEVER = {("red", "split4l"), ("red", "unevenl"), ("red", "par k=2"), ("pie", "unevenl"), ("pie", "par k=2")}


def main():
    cov = list(csv.DictReader(open(HERE / "cov.csv")))
    runs = defaultdict(int)
    for x in cov:
        runs[(x["list"], x["configuration"])] = int(x["runs"])
    s1 = {x["cell"]: x for x in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}
    cells = []
    for lst, types, copa in (("detection", DET, COPA_DET), ("grouping", GRP, COPA_GRP)):
        for t in types:
            topo, tname, dur, gb, blk, vars_, cblk, cvars = T[t]
            for cc, block, vs, qs in (("BBR", blk, vars_, Q5), ("Copa", cblk, cvars, Q2)):
                if cc == "Copa" and t not in copa:
                    continue
                for v in vs:
                    for q in qs:
                        name = f"v4-{block}-{t}-{v}-{q}"
                        usable = int(s1[name]["usable_runs"] or 0) if name in s1 else 0
                        if t == "calm":
                            have, where = usable, "calm list (S1 usable runs)"
                        else:
                            have = max(runs[(lst, name)], runs[(lst, "HO-K2-" + name)], runs[(lst, "HO-K3-" + name)])
                            where = lst
                        cells.append({"list": lst, "type": t, "cc": cc, "queue": q, "configuration": name, "topology": tname,
                                      "point": "DEF", "existing_runs": have, "usable_runs": usable, "where": where, "duration_s": dur, "disk_gb": gb,
                                      "k6_option": K6.get(name, ""), "never_run_pair": (q, topo) in NEVER,
                                      "reason": "target"})
    # one-repetition configurations of the lists
    target_names = {c["configuration"] for c in cells}
    for x in cov:
        if int(x["runs"]) == 1 and x["configuration"] not in target_names:
            m = re.match(r"(v\d)-([A-Za-z0-9]+)-", x["configuration"])
            dur = next((T[k][2] for k in T if f"-{k}-" in x["configuration"]), None)
            cells.append({"list": x["list"], "type": x["type"], "cc": x["cc"], "queue": x["queue_raw"], "configuration": x["configuration"],
                          "topology": x["topology"], "point": x["point"] or f"U {x['U']} s {x['s']}", "existing_runs": 1,
                          "usable_runs": int(s1.get(re.sub(r"^HO-K\\d-", "", x["configuration"]), {}).get("usable_runs") or 0),
                          "where": x["list"], "duration_s": dur or int(float(str(x["run_length"]).split("/")[0] or 0)),
                          "disk_gb": 0.4, "k6_option": "", "never_run_pair": False, "reason": "one repetition"})
    need = []
    for c in cells:
        c["list_runs"] = c["existing_runs"]
        c["add_existing"] = max(0, min(2, c["usable_runs"]) - c["existing_runs"]) if c["where"] != "calm list (S1 usable runs)" else 0
        c["gate_run"] = "-GATE-" in c["configuration"] or c["configuration"].startswith("v3-G3-")
        n = 0 if c["gate_run"] else max(0, 2 - c["existing_runs"] - c["add_existing"])
        top = c["existing_runs"] + c["add_existing"]
        c["existing_runs"] = max(c["existing_runs"], c["usable_runs"]) if c["add_existing"] else c["existing_runs"]
        c["new_runs"] = n
        c["new_names"] = " ".join(f"{c['configuration']}-r{c['existing_runs'] + i + 1}" for i in range(n))
        c["seeds"] = " ".join(str(c["existing_runs"] + i + 1) for i in range(n))
        if n or c["add_existing"] or c["gate_run"]:
            need.append(c)
    with open(HERE / "k7-plan.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(cells[0]))
        w.writeheader()
        w.writerows(cells)

    def total(sel):
        rs = [c for c in need if sel(c)]
        n = sum(c["new_runs"] for c in rs)
        h = sum(c["new_runs"] * c["duration_s"] for c in rs) / 3600
        gb = sum(c["new_runs"] * c["disk_gb"] for c in rs)
        return n, h, gb, len(rs)
    tgt = lambda c: c["reason"] == "target"  # noqa: E731
    V = [("(1) full target", lambda c: True),
         ("(2) without RED", lambda c: not (tgt(c) and c["queue"] == "red")),
         ("(3) without RED, S-TCP, H-CONC", lambda c: not (tgt(c) and (c["queue"] == "red" or c["type"] in ("stcp", "hconc")))),
         ("(1') full target, K6 runs used where they match", lambda c: not c["k6_option"]),
         ("(2') without RED, K6 runs used", lambda c: not c["k6_option"] and not (tgt(c) and c["queue"] == "red")),
         ("(3') without RED, S-TCP, H-CONC, K6 runs used", lambda c: not c["k6_option"] and not (tgt(c) and (c["queue"] == "red" or c["type"] in ("stcp", "hconc")))),
         ("(4) as (2'), S-MILD one level (u110) for the new queues and for Copa",
          lambda c: not c["k6_option"] and not (tgt(c) and c["queue"] == "red")
          and not (c["type"] == "smild" and c["existing_runs"] == 0 and "u110" not in c["configuration"]))]
    L = ["# Minimum set of new emulation runs: target cells, missing runs, totals (proposal; nothing planned or run)", "",
         "Code: R/k7plan.py; every target cell with its existing runs: R/k7-plan.csv. Target as in the request, at DEF on the "
         "v4 DEF topology of each type; names in the existing scheme with the block of the sibling cell; new cells get 2 "
         "repetitions (seeds 1, 2, the seeds of the sibling cells: same seed across queues). Durations: median planned "
         "length of the type in the v4 plans. Disk: K6 / K1 folder sizes per type.", "",
         "## Totals", "", "| version | cells to fill | new runs | emulated hours | disk GB (approx.) |", "|---|---|---|---|---|"]
    for name, sel in V:
        n, h, gb, k = total(sel)
        L.append(f"| {name} | {k} | {n} | {h:.1f} | {gb:.0f} |")
    L += ["", "Wall time is about 1.1 x emulated time (K6: 9.9 h emulated, 10.8 h wall), plus the gate block (about 20 min).", "",
          "## Cells to fill", "",
          "| list | type | controller | queue | configuration | topology / point | runs in the list (usable folders) | new runs (names) | seeds | s per run | note |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in sorted(need, key=lambda c: (c["reason"] != "target", c["list"], list(T).index(c["type"]) if c["type"] in T else 99, c["cc"], c["queue"])):
        note = []
        if c["k6_option"]:
            note.append(f"K6 has {c['k6_option']} (3 runs, neither list)")
        if c["never_run_pair"]:
            note.append("this queue never ran on this topology")
        if c["add_existing"]:
            note.append(f"{c['usable_runs']} usable runs exist; add {c['add_existing']} existing run(s) to the list, no new run")
        if c["gate_run"]:
            note.append("gate run (the suite makes gate cells with one seed, per campaign): cannot be repeated as written; keep with the few-runs notice or leave out of the list (your choice)")
        elif c["reason"] != "target":
            note.append("one repetition in the list")
        if c["type"] == "calm":
            note.append("calm list, not the main list")
        L.append(f"| {c['list']} | {c['type']} | {c['cc']} | {c['queue']} | {c['configuration']} | {c['topology']} / {c['point']} | "
                 f"{c['list_runs']} ({c['usable_runs']}) | {c['new_runs']}: {c['new_names']} | {c['seeds']} | {c['duration_s']} | {'; '.join(note)} |")
    (HERE / "k7-plan.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
