#!/usr/bin/env python3
"""R-GRP tables from rgrp.py's output and the S2-C rows. -> R/*.csv, R/grp-tables.md (printed)."""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2E"), str(P1 / "S2D")]
import s2breport as R  # noqa: E402
import s2creport as C  # noqa: E402
import s2e as E  # noqa: E402
import tables as TD  # noqa: E402

SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/rgrp")
S2C_ROWS = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2c/rows-emu.jsonl")
MAIN = [("v2", "ours: grouping v2"), ("unmerged", "ours without the merge step"), ("notol", "ours without the tolerance"),
        ("rfc8382", "RFC 8382 (corrected)"), ("hayes", "Hayes et al. (corrected)"), ("dcw", "DCW"),
        ("fb02", "FlowBot, published"), ("fbnn02", "FlowBot nearest neighbour (side)"), ("rmcat_sbd", "RFC 8382, FlowBot code (side)"),
        ("dc_sbd", "dcSBD, FlowBot code (side)"), ("one", "all clients in one group"), ("alone", "every client alone")]


def bare(r):
    return r.split("-", 2)[2] if r.startswith("HO-") else r


def family(r):
    return bare(r).split("-")[2]


def leaf_end(rs, m, lpred=lambda r, n, sz: True, k=None):
    """pooled over the leaves passing lpred, at the leaf's k-th own event (None = last): F1, ARI (a), exact count"""
    p = rr = w = a = 0.0
    ex = nl = 0
    runs = set()
    for r in rs:
        if m not in r["methods"]:
            continue
        for leaf, snap in r["methods"][m]["ownsnap"].items():
            sz = r["leaves"][leaf]
            if not snap or not lpred(r, leaf, sz):
                continue
            kk = str(max(int(x) for x in snap)) if k is None else str(k)
            if kk not in snap:
                continue
            e = snap[kk]
            p += sz * e[2]
            rr += sz * e[1]
            w += sz
            a += sz * (e[6] if len(e) > 6 else 0.0)
            ex += bool(e[0])
            nl += 1
            runs.add(r["run"])
    if not w:
        return None
    P, Rc = p / w, rr / w
    return {"F1": 2 * P * Rc / (P + Rc) if P + Rc else 0.0, "ARI": a / w, "exact": ex, "leaves": nl, "runs": len(runs)}


def fmt(x):
    return "-" if x is None else f"{x['F1']:.3f} / {x['ARI']:.3f} / {x['exact']} of {x['leaves']}" + R.few(x["runs"])


def main():
    out = json.loads((SCR / "rgrp-out.json").read_text())
    rows = [json.loads(x) for x in S2C_ROWS.read_text().splitlines() if x.strip()]
    rows = [r for r in rows if "error" not in r and r["set"] in ("emulation", "emulation, held-out")]
    L = []
    # 1. miss rate and epsilon
    cnt = out["counts"]
    tot = Counter()
    lists = defaultdict(Counter)
    setof = {r["run"]: r["set"] for r in rows}
    for run, c in cnt.items():
        tot.update(c)
        lists[setof.get(run, "?")].update(c)
    L += ["## 1. Miss rate at n = 6 and the tolerance epsilon", "",
          "| set | judged clients behind a hot link (client-events) | of them not marked (miss) | miss rate | judged clients behind no hot link | of them marked (false alarm) | false-alarm rate |",
          "|---|---|---|---|---|---|---|"]
    for name, c in [("emulation pooled 184", tot), ("list 77", lists["emulation"]), ("list 107", lists["emulation, held-out"])]:
        L.append(f"| {name} | {c['mem_obs']} | {c['miss']} | {c['miss'] / max(1, c['mem_obs']):.4f} | {c['non_obs']} | {c['fa']} | "
                 f"{c['fa'] / max(1, c['non_obs']):.4f} |")
    er = [x for x in out["eps"] if "error" not in x]
    L += ["", "| epsilon (p_miss = p_fa) | grouping v2: end F1 | ARI (a) | exact / 414 | split | mixed | clients outside | wrong merges at the end | reader R1 alone: end F1 / ARI (a) / exact |",
          "|---|---|---|---|---|---|---|---|---|"]
    C1 = []
    for e in (0.01, 0.02, 0.05, 0.10, 0.15):
        x = R.metrics(er, f"v2 eps {e}")
        a = C.ari_of(er, f"v2 eps {e}")
        y = R.metrics(er, f"R1 eps {e}")
        b = C.ari_of(er, f"R1 eps {e}")
        L.append(f"| {e}{' (frozen)' if e == 0.05 else ''} | {x['F1']:.3f} | {a['a']:.3f} | {x['exact']} | {x['split']} | {x['mixed']} | "
                 f"{x['outside']} ({x['outside'] / max(1, x['clients']):.3f}) | {x['wrong_end']} | {y['F1']:.3f} / {b['a']:.3f} / {y['exact']} |")
        C1.append([e, x["F1"], a["a"], x["exact"], x["split"], x["mixed"], x["outside"], x["wrong_end"], y["F1"], b["a"], y["exact"]])
    with open(HERE / "r1-epsilon.csv", "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["epsilon", "v2 end F1", "v2 ARI a", "v2 exact", "split", "mixed", "outside", "wrong merges end", "R1 end F1", "R1 ARI a", "R1 exact"])
        wr.writerows(C1)
    # 2. breakdowns (leaf's last own event; exact counted there)
    def nleaf(r):
        return sum(1 for v in r["leaves"].values() if v >= 2)
    splits = [("queue type", lambda r: R.queue(r["run"]), None),
              ("true leaves per run (>= 2 clients)", lambda r: {1: "1", 2: "2"}.get(nleaf(r), "3-4" if nleaf(r) <= 4 else "5+"), None),
              ("clients per leaf", None, lambda sz: "2" if sz == 2 else "3-4" if sz <= 4 else "5-8" if sz <= 8 else "9+"),
              ("scenario family", lambda r: family(r["run"]), None)]
    C2 = []
    for title, rkey, lkey in splits:
        if rkey:
            vals = sorted({rkey(r) for r in rows})
        else:
            vals = ["2", "3-4", "5-8", "9+"]
        L += ["", f"## 2. By {title} (cell: end F1 / ARI (a) / exact of leaves; leaf's last own event)", "",
              "| " + title + " | runs | " + " | ".join(lab for _m, lab in MAIN[:7]) + " |", "|---|---|" + "---|" * 7]
        for v in vals:
            if rkey:
                rs = [r for r in rows if rkey(r) == v]
                lp = lambda r, n, sz: True  # noqa: E731
            else:
                rs = rows
                lp = lambda r, n, sz, v=v: lkey(sz) == v  # noqa: E731
            cells = [leaf_end(rs, m, lp) for m, _ in MAIN]
            nrun = cells[0]["runs"] if cells[0] else 0
            L.append(f"| {v}{R.few(nrun)} | {nrun} | " + " | ".join(fmt(c).replace(R.few(c['runs']) if c else '', '') for c in cells[:7]) + " |")
            for (m, lab), c in zip(MAIN, cells):
                if c:
                    C2.append([title, v, m, lab, c["runs"], c["leaves"], c["F1"], c["ARI"], c["exact"]])
    with open(HERE / "r2-breakdowns.csv", "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["split", "value", "key", "method", "runs", "leaves", "end F1", "ARI a", "exact"])
        wr.writerows(C2)
    # 3. leaves not exact at their last own event (= never exact-and-staying, the same set by definition)
    rep = {x["run"]: x for x in out["replay"] if "error" not in x}
    bad = []
    for r in rows:
        snap = r["methods"]["v2"]["ownsnap"]
        for leaf, s in snap.items():
            if not s or r["leaves"][leaf] < 2:
                continue
            e = s[str(max(int(k) for k in s))]
            if not e[0]:
                f = rep[r["run"]]["feats"].get(leaf, {})
                q = R.queue(r["run"])
                cause = ("FQ-CoDel" if q == "fq_codel" else
                         "client that never alarms" if f.get("never_alarm") else
                         "links congested together (every own event shared with one other leaf)" if f.get("together_max", 0) >= 1.0 else
                         "late alarms (judged unmarked in an own event, marked in the next event)" if f.get("late", 0) > 0 else "other")
                bad.append({"run": r["run"], "family": family(r["run"]), "queue": q, "leaf": leaf, "size": r["leaves"][leaf],
                            "cause": cause, "own_events": f.get("own_events"), "never_alarm": f.get("never_alarm"),
                            "late": f.get("late"), "together_max": round(f.get("together_max", 0.0), 3),
                            "split_end": None})
    L += ["", f"## 3. Leaves not exact at their last own event: {len(bad)} of {sum(1 for r in rows for v in r['leaves'].values() if v >= 2)}", "",
          "| cause (first rule that applies, in this order) | leaves | families (runs' scenario type: leaves) |", "|---|---|---|"]
    by = defaultdict(list)
    for b in bad:
        by[b["cause"]].append(b)
    order = ["FQ-CoDel", "client that never alarms", "links congested together (every own event shared with one other leaf)",
             "late alarms (judged unmarked in an own event, marked in the next event)", "other"]
    for cz in order:
        v = by.get(cz, [])
        fam = Counter(b["family"] for b in v)
        L.append(f"| {cz} | {len(v)} | {', '.join(f'{k}: {n}' for k, n in fam.most_common())} |")
    with open(HERE / "r3-not-exact.csv", "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(bad[0]) if bad else ["run"])
        wr.writeheader()
        wr.writerows(bad)
    # 4. merges over time
    made = [x["made"] for x in rep.values()]
    wd = [x["withdrawn"] for x in rep.values()]
    L += ["", "## 4. Merge step over time", "",
          f"Merges made per run (a pair of reader blocks reported in one group that was not at the previous event): total "
          f"{sum(made)}, runs with any {sum(1 for m in made if m)}, p50 / p90 {np.percentile(made, 50):.0f} / {np.percentile(made, 90):.0f}. "
          f"Withdrawn (a merged pair of live blocks no longer merged): total {sum(wd)}, runs with any {sum(1 for m in wd if m)}.", "",
          "| after own event | leaves | leaves whose group holds a wrong merge | wrong merged groups standing in the run (mean) | ARI (a): v2 | reader R1 alone | R1 + never-marked blocks outside (v2's rule 3, no merge) |",
          "|---|---|---|---|---|---|---|"]
    for k in ("1", "3", "10"):
        es = [(v[k]) for x in rep.values() for v in x["per_leaf_k"].values() if k in v]
        wts = np.array([e["size"] for e in es], float)
        L.append(f"| {k} | {len(es)} | {sum(e['leaf_in_wrong'] for e in es)} | {np.mean([e['wrong_standing'] for e in es]):.3f} | "
                 f"{np.average([e['ari_v2'] for e in es], weights=wts):.3f} | {np.average([e['ari_r1'] for e in es], weights=wts):.3f} | "
                 f"{np.average([e['ari_rem'] for e in es], weights=wts):.3f} |")
    # 5. upper-link events
    L += ["", "## 5. Events on a link above several leaves", "",
          "| runs | tree depth (shaped hops nested) | runs | events with a plan window on such a link at t0 | of them cutting no leaf block | share | root only / a non-root upper link |",
          "|---|---|---|---|---|---|---|"]
    for name, pred in (("all 184", lambda d: True), ("more than two levels (depth >= 3)", lambda d: d >= 3), ("two levels (depth 2)", lambda d: d == 2)):
        rs = [x for x in rep.values() if pred(x["depth"])]
        ev = [e for x in rs for e in x["up_events"]]
        nc = sum(1 for e in ev if not e["cut_leaf"])
        rt = sum(1 for e in ev if e["root"])
        L.append(f"| {name} | {sorted({x['depth'] for x in rs})} | {len(rs)}{R.few(len(rs))} | {len(ev)} | {nc} | "
                 f"{nc / max(1, len(ev)):.3f} | {rt} / {len(ev) - rt} |")
    deep = sorted({family(x["run"]) for x in rep.values() if x["depth"] >= 3})
    L += ["", f"Families with depth >= 3: {deep}."]
    # 6. figure CSV
    with open(HERE / "r6-by-k.csv", "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["key", "method", "k", "leaves with >= k own events", "exact share (size-weighted)", "exact leaves", "F1", "ARI a"])
        for m, lab in TD.NAMES:
            for k in range(1, 21):
                c = E.cells(rows, m, k)
                if c:
                    wr.writerow([m, lab, k, c["leaves"], round(c["exact_share"], 4), c["exact"], round(c["F1"], 4), round(c["ARI"], 4)])
    (HERE / "grp-tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
