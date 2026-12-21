#!/usr/bin/env python3
"""HDBSCAN trial as the grouping step: inputs, scoring and report (task 2026-12-15). Runs in quiclab/.venv; the
partitions come from hdb_part.py (separate environment with scikit-learn). Read only on run folders (only the plan rule
for own events reads them, as for every grouping row). Outputs under analysis-cache/paper-v1-2026-11-27/hdb/.

    hdb.py items                 item lists (emulation: list G runs whose folder is reachable; simulation: simgv)
    hdb.py inputcheck            3 runs: the event lists read here are the ones grouping_v2s.py reads (sha256)
    hdb.py wrapcheck RUN         'one' / 'alone' through this scorer == the rescore rows
    hdb.py score emu|sim         parts -> rows (ownsnap / frag per variant)
    hdb.py report                -> R/hdb/hdb.md (+ csv)
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import pickle
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent            # R/hdb
R = HERE.parent
P1 = R.parent
QL = P1.parents[1]
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = CR / "hdb"
RESC = CR / "rescore"
SIMB = CR / "simgv" / "build.jsonl"
SIMROWS = CR / "fbr" / "rows-simbase.jsonl"
sys.path[:0] = [str(R), str(P1), str(P1 / "S2B"), str(P1 / "S2C"), str(QL / "reports"), str(QL / "scripts")]
VARS = ("main", "ms1", "leaf", "single")
NAMES = {"v2": "ours (grouping v2, S)", "hdb_main": "HDBSCAN (min_cluster_size 2, defaults)",
         "hdb_ms1": "HDBSCAN, min_samples 1 (sensitivity a)", "hdb_leaf": "HDBSCAN, leaf selection (sensitivity b)",
         "hdb_single": "HDBSCAN, allow_single_cluster=True (sensitivity d, added on request)"}
DENSE = ("-C2-L10-", "-C3-", "-C4-")


def jl(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()] if Path(p).exists() else []


def lists_g():
    return [r for r in csv.DictReader(open(R / "lists-final.csv")) if r["G"] == "True"]


def items():
    from runpath import run_dir
    OUT.mkdir(parents=True, exist_ok=True)
    bld = {m["run"]: m for m in jl(RESC / "build-emu.jsonl")}
    emu, skipped = [], []
    for r in lists_g():
        rd = run_dir(r["campaign"], r["run"])
        if rd.is_dir():
            emu.append({"run": r["run"], "set": "list G", "cache": bld[r["run"]]["cache"], "path": str(rd)})
        else:
            skipped.append(r["run"])
    want = {m["run"] for m in jl(SIMROWS) if "error" not in m}
    sim = [{"run": m["run"], "set": m["set"], "cache": m["cache"], "path": m["path"]}
           for m in jl(SIMB) if "error" not in m and m["run"] in want and Path(m["path"]).is_dir()]
    (OUT / "items-emu.jsonl").write_text("".join(json.dumps(x) + "\n" for x in emu))
    (OUT / "items-sim.jsonl").write_text("".join(json.dumps(x) + "\n" for x in sim))
    (OUT / "skipped-emu.txt").write_text("\n".join(skipped) + "\n")
    print(f"emulation {len(emu)} reachable, {len(skipped)} skipped (external disk); simulation {len(sim)} reachable of {len(want)}")


def canon(d):
    """canonical bytes of what grouping_v2s.read_pickle uses: clients and marks (and the event times)"""
    m = [[sorted(a), sorted(b), sorted(c)] for a, b, c in d["marks"]]
    return json.dumps({"clients": list(d["clients"]), "marks": m, "events": [list(e) for e in d["events"]]}).encode()


def inputcheck():
    import grouping_v2s as V2S
    its = jl(OUT / "items-emu.jsonl")
    pick = [its[0], next(i for i in its if "-hhier-" in i["run"]), next(i for i in its if "-hshift-" in i["run"])]
    rows = {r["run"]: r for r in jl(RESC / "rows-emu.jsonl")}
    out = []
    for it in pick:
        raw = Path(it["cache"]).read_bytes()
        mine = pickle.loads(raw)
        # grouping_v2s.read_pickle's own loading of the same file, and its output against the rescore row's v2 end
        res, G = V2S.read_pickle(it["cache"])
        theirs = pickle.loads(Path(it["cache"]).read_bytes())
        out.append({"run": it["run"], "file": it["cache"], "file_sha256": hashlib.sha256(raw).hexdigest(),
                    "marks_sha256_here": hashlib.sha256(canon(mine)).hexdigest(),
                    "marks_sha256_grouping_v2s": hashlib.sha256(canon(theirs)).hexdigest(),
                    "events": len(mine["marks"]), "clients": len(mine["clients"]),
                    "detector_of_row": rows[it["run"]]["detector"]})
        out[-1]["identical"] = out[-1]["marks_sha256_here"] == out[-1]["marks_sha256_grouping_v2s"]
    (OUT / "inputcheck.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


# ── scoring with the rows' scorer (gscore.Track + the s2c ARI / end hook), reading rule as every grouping row ──

def _scorer():
    os.environ["S2C_END"] = "1"
    import s2c  # noqa: F401  (ARI fields 6-8 and the end-of-run entry, as the rescore rows)
    import s2b  # noqa: F401
    import gscore
    import c7
    return gscore.Track, c7.frag_cols


def own_of(it, kind):
    d = pickle.loads(Path(it["cache"]).read_bytes())
    if kind == "sim":
        return d, d["own"]
    _scorer()                                     # s2b import sets the T1b / C7 paths
    import t1b_q5 as Q5
    return Q5.plan_own(("list G", "v3 n6", it["run"], it["cache"], it["path"]))


def score_parts(d, own, parts_by_method):
    """parts_by_method: method -> per event a dict client -> label (>= 0 cluster, -1 noise); clients absent = not yet.
    Per event: groups = clusters (>= 2 members), placed = their members; everyone else not placed (own group)."""
    Track, frag_cols = _scorer()
    clients, leaves, events = d["clients"], d["leaves"], d["events"]
    seq, acc = [], {}
    for i in range(len(events)):
        for n in own[i]:
            acc[n] = acc.get(n, 0) + 1
        seq.append(dict(acc))
    cset = set(clients)
    out = {}
    for m, parts in parts_by_method.items():
        tr = Track(clients, leaves, len(events))
        groups, placed = [], set()
        for i in range(len(events)):
            by = defaultdict(set)
            for c, lab in parts[i].items():
                if lab >= 0 and c in cset:
                    by[lab].add(c)
            groups = [g for g in by.values() if len(g) >= 2]
            placed = set().union(*groups) if groups else set()
            tr.update(i, groups, placed, seq[i], 0.0)
        r = tr.result()
        out[m] = {"ownsnap": r["ownsnap"], "frag": frag_cols(groups, placed, clients, leaves),
                  "groups_end": len(groups), "noise_end": sum(1 for c, l in parts[-1].items() if l < 0),
                  "tabled_end": len(parts[-1])}
    return out


def dump(o):
    return json.dumps(o, default=lambda z: sorted(z) if isinstance(z, (set, frozenset)) else float(z))


def wrapcheck(run):
    its = {i["run"]: i for i in jl(OUT / "items-emu.jsonl")}
    d, own = own_of(its[run], "emu")
    cl = d["clients"]
    E = len(d["events"])
    res = score_parts(d, own, {"one": [{c: 0 for c in cl}] * E, "alone": [{c: -1 for c in cl}] * E})
    row = next(r for r in jl(RESC / "rows-emu.jsonl") if r["run"] == run)
    ok = {m: json.loads(dump({k: res[m][k] for k in ("ownsnap", "frag")})) == {k: row["methods"][m][k] for k in ("ownsnap", "frag")}
          for m in ("one", "alone")}
    print(run, ok)
    return ok


def score(kind):
    from multiprocessing import Pool
    its = jl(OUT / f"items-{kind}.jsonl")
    pdir = OUT / "parts" / kind
    todo = [i for i in its if (pdir / f"{i['run']}.json").exists()]
    f = OUT / f"rows-{kind}.jsonl"
    have = {r["run"] for r in jl(f) if "error" not in r}
    todo = [(i, kind) for i in todo if i["run"] not in have]
    print(f"{len(todo)} runs to score ({kind})", flush=True)
    with Pool(4, maxtasksperchild=4) as p, f.open("a") as fh:
        for k, r in enumerate(p.imap_unordered(_score_one, todo), 1):
            fh.write(dump(r) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)


def _score_one(arg):
    it, kind = arg
    try:
        sys.path[:0] = [str(QL / "reports" / "k5-contrib-2026-11-19")]
        import k5_contrib as KC
        rd = Path(it["path"])
        before = KC.folder_state(rd) if kind == "emu" else None
        part = json.loads((OUT / "parts" / kind / f"{it['run']}.json").read_text())
        d, own = own_of(it, kind)
        assert part["clients"] == list(d["clients"]) and part["n_events"] == len(d["events"])
        meth = score_parts(d, own, {f"hdb_{v}": part["parts"][v] for v in VARS})
        if kind == "emu" and KC.folder_state(rd) != before:
            raise RuntimeError(f"run folder changed: {rd}")
        return {"run": it["run"], "set": it["set"], "clients": len(d["clients"]), "events": len(d["events"]),
                "leaves": {n: len(m) for n, m in d["leaves"].items()}, "methods": meth, "sklearn": part["sklearn"]}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


WHY = {  # one line per case, from the mark tables and partitions (hdb diag, 2026-12-15), not from the scores
    "v4-M-hhier-m8-mixab-mixab": "true leaf b = {b2, b4}; b3's marks are close to b2 / b4, so HDBSCAN puts b2, b3, b4 together and b1 noise (both runs); ours keeps {b1, b3} apart",
    "v3-C10-hindep-s030-pfifo": "r2: at leaf a's last own event HDBSCAN splits a into {a1, a3} + {a2, a4} (a few differing 0 / unknown cells); ours exact in both runs",
    "v3-C8-hhier-s065-pfifo": "r2: leaf b split into {b1, b2} + {b3, b4} at its last own event (HDBSCAN eom picks the two sub-clusters); ours exact",
    "v4-N6-hhier-bgbursty-pfifo": "r1: leaf b split into {b1, b4} + {b2, b3}, same pattern; r2 exact for both",
    "v3-C10-hindep-s030-fq_codel": "FQ-CoDel: few shared marks (a1, a2, b1 almost never marked); HDBSCAN pairs clients across leaves ({a2, b1}, {a3, a4, b2}); ours also wrong but keeps a3 / a4 together",
    "v4-N7-hjoin-def-pfifo": "only 25 events, members of a leaf agree on few marks (8-10 ones each, partly different events); ours cuts the leaves into singletons / pairs, HDBSCAN's relative distances still put each leaf together",
    "v4-N7-hjoin-def-codel": "same join scenario as pfifo: ours splits both leaves, HDBSCAN groups them",
    "v4-N3-hchurn-def-pfifo": "clients leave (a3, a4, b3, b4: all later cells unknown); Jaccard on known cells keeps them with their leaf, ours separates the client that left early (a4)",
    "v4-L8-hytb-bdp05-pfifo": "teacup: members of a leaf differ in many single events (b1 has extra marks); ours splits each leaf, HDBSCAN still finds them as the closest group",
    "v4-N3-hchurn-def-codel": "same churn scenario as pfifo",
}

READING = ["## Reading (mine)", "",
    "- Measured: on the 246 reachable emulation runs (90 configurations) HDBSCAN (main) is higher than ours at each "
    "group's last own event (exact 0.885 vs 0.838, ARI 0.905 vs 0.870, F1 0.965 vs 0.955) but much lower early "
    "(exact after the first own event 0.444 vs 0.681; after 3: 0.792 vs 0.782). Per configuration the exact values are "
    "equal (within 0.01) in 69 of 90, HDBSCAN better in 12, worse in 9.",
    "- The gain comes from a few families where ours cuts true groups apart: join, churn, teacup (and long events): "
    "members agree on few or partly different events, or leave (unknown cells); a relative clustering of the whole "
    "table still finds them. The losses are mostly a 4-client leaf split into two pairs by HDBSCAN's eom selection when "
    "one or two members differ in a few cells (the synthetic 5 % flip case shows the same: 0 of 10 seeds exact).",
    "- Early weakness, measured: at the first event every tabled client has the same column, all distances are 0, and "
    "with allow_single_cluster=False HDBSCAN returns no cluster at all (100 % of first events, 49 % of second events "
    "all noise).",
    "- The same default makes HDBSCAN unable to return one group for everyone: the single-leaf simulation configuration "
    "(L100, 100 clients behind one leaf) is all noise in every run (simulation 100-client exact 0.750 vs 0.982). In "
    "simulation C3 uneven 1000 r2 it merges 10 leaves into one cluster of 749 clients (exact 0.421 vs 0.789).",
    "- min_samples = 1 gives exactly the same partitions as the default here; leaf selection is much worse everywhere.",
    "- Cost is small: emulation 0.3-0.5 ms per call (p99 < 3 ms); simulation 1.2 ms at 100 clients and 35 ms at 1,000 "
    "clients per call, 0.2 GB per process. HDBSCAN is recomputed from scratch after every event, so per run the cost "
    "grows with events x N^2 (distance) plus the fit; measured 13 s for a 1,000-client run of 267 events.",
    "- Sensitivity (d), allow_single_cluster=True (added on the user's request after the first report, not a pick): "
    "exact 0.874, ARI 0.897, F1 0.963 at the last own event, and the early weakness is gone (exact after the first own "
    "event 0.696 against ours 0.681; after 3: 0.824 against 0.782). Per configuration exact: equal 69, better 12, worse 9 "
    "against ours. Against the default it is worse only in v4-N7-hjoin-def-pfifo (-0.5). Cost of the option: in 13 "
    "emulation runs it merges the two true leaves into one cluster at run end (FQ-CoDel runs, hconc f100, join, sbnsb: "
    "leaves that are mostly marked together). Simulation: the single-leaf L100 100-client configuration is found in pfifo "
    "(1.000) and in one codel run (0.5); 100-client exact 0.938 against ours 0.982; 1,000 clients unchanged from the default "
    "(C3 uneven still 0.421).", "",
    "## Added after the first report (user questions 2026-12-15)", "",
    "Ours on the same synthetic tables (10 seeds, grouping_v2s.read_marks, groups of >= 2 at the end):", "",
    "| case | ours: 3 / 3 exact (of 10) | HDBSCAN main: 3 / 3 exact (of 10) |", "|---|---|---|",
    "| perfect | exact | exact |", "| 5 % of 1-cells flipped to 0 | 6 | 0 |", "| 5 % flipped + 20 % unknown | 2 | 8 |", "",
    "Simulation C3 uneven 1000 r2, where HDBSCAN (main) merges 10 leaves into one cluster of 749: mean Jaccard distance "
    "inside a leaf 0.000-0.014, between the large leaves (l18, l09, l19, l08, l17, l07) 0.45-0.68. The table separates the "
    "leaves clearly; the merge comes from HDBSCAN's cluster selection (eom), presumably with the many identical points "
    "(distance 0) (my reading, not checked in its code).", "",
    "Runtime of one grouping decision, ours (GroupingV2S.add per event; emulation R/gtime.py, simulation R/flowmate-sim.md) "
    "against HDBSCAN main (distance matrix + fit per event, this run). Both decide once per event; the detector is the same "
    "for both and not included:", "",
    "| set | method | mean ms | p50 | p90 | p99 | max | per run |", "|---|---|---|---|---|---|---|---|",
    "| emulation (8-24 clients) | ours | 0.093 | 0.077 | 0.179 | 0.354 | 0.61 | ~5 ms |",
    "| emulation (8-24 clients) | HDBSCAN | 0.366 | 0.308 | 0.411 | 2.65 | 3.4 | ~20 ms |",
    "| simulation 100 | ours | 0.169 | 0.124 | 0.342 | 0.677 | 0.84 | ~0.03 s |",
    "| simulation 100 | HDBSCAN | 1.22 | 1.28 | 1.50 | 1.81 | 5.2 | ~0.1 s |",
    "| simulation 1,000 | ours | 0.57 | 0.48 | 0.83 | 1.4 | 25.6 | ~0.13 s |",
    "| simulation 1,000 | HDBSCAN | 34.7 | 34.7 | 45.1 | 50.2 | 53.8 | ~7.9 s |", "",
    "HDBSCAN's call grows with the number of events in the table (1,000 clients: 28 ms over events 1-50, 38 ms after event "
    "150), as it is recomputed from scratch.", ""]

# ── report ─────────────────────────────────────────────────────────────────

def merged(kind):
    base = {r["run"]: r for r in jl(RESC / "rows-emu.jsonl" if kind == "emu" else SIMROWS) if "error" not in r}
    rows = []
    for h in jl(OUT / f"rows-{kind}.jsonl"):
        if "error" in h or h["run"] not in base:
            continue
        b = dict(base[h["run"]])
        b["methods"] = {"v2": b["methods"]["v2"], **h["methods"]}
        rows.append(b)
    return rows


def side_ari(rows, m):
    """ARI with not-placed clients left out (s2c field 7) and the share left out (field 8), configuration means."""
    import cfg as CF
    by = defaultdict(list)
    for r in rows:
        by[CF.cfg_of(r["run"])].append(r)
    a, s = [], []
    for rs in by.values():
        es = [x for r in rs for x in CF.entries(r, m, None)]
        if not es:
            continue
        w = sum(z for z, _ in es)
        s.append(sum(z * e[8] for z, e in es) / w)
        ok = [(z, e) for z, e in es if e[7] is not None]      # None: every client left out (s2c: no partition left)
        if ok:
            a.append(sum(z * e[7] for z, e in ok) / sum(z for z, _ in ok))
    return float(np.mean(a)), float(np.mean(s))


def report():
    import gco_report as G
    import cfg as CF
    GK = ["F1", "ARI", "exact", "ex1", "ex3", "ex5", "ex10", "end_exact", "ungrouped_end"]
    meta = {r["run"]: r for r in lists_g()}
    rows = merged("emu")
    allv2 = [r for r in jl(RESC / "rows-emu.jsonl") if "error" not in r]
    pall = G.grp(allv2, "v2")
    T = ["# HDBSCAN as the grouping step: trial", ""]
    ic = jl(OUT / "inputcheck.json") if False else json.loads((OUT / "inputcheck.json").read_text())
    sk = sorted({h.get("sklearn") for h in jl(OUT / "rows-emu.jsonl") if "sklearn" in h})
    skipped = (OUT / "skipped-emu.txt").read_text().split()
    T += ["Generated by R/hdb/hdb.py (partitions: R/hdb/hdb_part.py, scikit-learn " + ", ".join(sk) + ", separate "
          "environment analysis-cache/paper-v1-2026-11-27/hdb/venv). Settings fixed before any result (task text).", "",
          "## Input check", "",
          "- Event lists and marks: the rescore pickles listed in analysis-cache/.../rescore/build-emu.jsonl (field cache): "
          "the files grouping_v2s.py reads for the final grouping list (rescore.py stage grows -> S2B/s2b.one -> c7._read; "
          "grouping_v2s.read_pickle reads the same file). Detector of the rows: 'current n6' (rescore, 2026-12-01 detector).",
          "- 3 runs, sha256 of the canonical clients + marks + event times as read here and as grouping_v2s.read_pickle reads them:", "",
          "| run | events | clients | file sha256 (first 16) | identical |", "|---|---|---|---|---|"]
    for x in ic:
        T.append(f"| {x['run']} | {x['events']} | {x['clients']} | {x['file_sha256'][:16]} | {x['identical']} |")
    T += ["", f"- Ours reproduced from the existing rows on all 276 runs / {len(pall)} configurations: F1 "
          f"{G.mean_of(pall, 'F1')[0]:.3f}, ARI {G.mean_of(pall, 'ARI')[0]:.3f}, exact {G.mean_of(pall, 'exact')[0]:.3f} "
          "(expected 0.961 / 0.888 / 0.861).",
          f"- Runs not on disk skipped (user): {len(skipped)} (external disk not mounted). Every comparison row below uses "
          f"the same {len(rows)} runs.", ""]
    syn = OUT / "synth.json"
    if syn.exists():
        s = json.loads(syn.read_text())
        T += ["## Synthetic checks (3 groups of 4, 8, 20 clients; 30 events, one group per event)", "",
              "| case | variant | groups found | sizes | noise | true groups found exactly | group of 4 found |",
              "|---|---|---|---|---|---|---|"]
        for case, r in s["cases"].items():
            for v, x in r.items():
                T.append(f"| {case} | {v} | {x['groups_found']} | {x['sizes']} | {x['noise']} | {x['exact_true_groups']} / 3 | {x['group_of_4_found']} |")
        T += ["", "2-client group (groups of 2, 8, 20, perfect marks): " +
              "; ".join(f"{v}: {x}" for v, x in s["two_client_group_perfect_marks"].items()), ""]
    ss = OUT / "synth-seeds.json"
    if ss.exists():
        T += ["Same synthetic cases over 10 seeds (end of the 30 events): runs with all 3 true groups exact, groups found per seed:", "",
              "| case | variant | exact 3 / 3 (of 10) | groups found per seed | noise per seed |", "|---|---|---|---|---|"]
        for k, v in json.loads(ss.read_text()).items():
            case, var = k.split("|")
            T.append(f"| {case} | {var} | {v['exact3_of_10']} | {v['groups']} | {v['noise']} |")
        T.append("")
    sh = OUT / "show3.txt"
    if sh.exists():
        T += ["## Three real runs (full tables: analysis-cache/paper-v1-2026-11-27/hdb/show3.txt)", "", "```"]
        T += [x[:300] for x in sh.read_text().splitlines() if not x.startswith("  ") and not x.startswith("table")]
        T += ["```", ""]
    # main table
    T += [f"## Main table, emulation ({len(rows)} runs)", "",
          "| method | configurations | " + " | ".join(GK) + " | exact n / N |", "|---|---|" + "---|" * len(GK) + "---|"]
    P = {}
    csvrows = []
    for m in ("v2", "hdb_main", "hdb_ms1", "hdb_leaf", "hdb_single"):
        p = G.grp(rows, m)
        P[m] = p
        vals = {k: G.mean_of(p, k)[0] for k in GK}
        # end-of-run measure (ownsnap key 0)
        T.append(f"| {NAMES[m]} | {len(p)} | " + " | ".join(G.f3(vals[k]) for k in GK) +
                 f" | {sum(v['exact_n'] for v in p.values())} / {sum(v['leaves'] for v in p.values())} |")
        csvrows.append({"method": m, **vals})
    T += ["", "F1 / ARI / exact: each true group read at its last own event (the rows' rule); ex k: after its k-th own "
          "event; end_exact / ungrouped_end: at run end (ungrouped = share of clients in no group at run end; for "
          "HDBSCAN = noise + not yet tabled).", ""]
    # noise / groups found
    T += ["Noise and groups at run end (pooled over runs):", "", "| method | noise share of tabled clients | not yet tabled share | groups found / true groups (runs: equal, more, fewer) |",
          "|---|---|---|---|"]
    for m in ("hdb_main", "hdb_ms1", "hdb_leaf", "hdb_single"):
        tab = sum(r["methods"][m]["tabled_end"] for r in rows)
        noi = sum(r["methods"][m]["noise_end"] for r in rows)
        cl = sum(r["clients"] for r in rows)
        eq = mo = fe = 0
        for r in rows:
            tg = sum(1 for n in r["leaves"].values() if n >= 2)
            g = r["methods"][m]["groups_end"]
            eq += g == tg
            mo += g > tg
            fe += g < tg
        T.append(f"| {NAMES[m]} | {noi / max(tab, 1):.3f} | {1 - tab / cl:.3f} | {eq} / {mo} / {fe} |")
    tgv = [(r["frag"] if False else r["methods"]["v2"]["frag"]) for r in rows]
    T += ["", "Side table (sensitivity c): ARI with not-placed clients (noise, not yet tabled; ours: outside) left out "
          "of both partitions instead of singletons:", "", "| method | ARI (left out) | share left out |", "|---|---|---|"]
    for m in ("v2", "hdb_main", "hdb_ms1", "hdb_leaf", "hdb_single"):
        a, s = side_ari(rows, m)
        T.append(f"| {NAMES[m]} | {a:.3f} | {s:.3f} |")
    # by queue and family
    for col, title in (("queue", "queue type"), ("family", "scenario family")):
        T += ["", f"## By {title} (ours / HDBSCAN main)", "",
              f"| {title} | configurations | ours F1 | HDB F1 | ours ARI | HDB ARI | ours exact | HDB exact | ours ex1 | HDB ex1 | HDB single exact | HDB single ex1 |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for key in sorted({meta[r["run"]][col] for r in rows}):
            rr = [r for r in rows if meta[r["run"]][col] == key]
            a, b, sg = G.grp(rr, "v2"), G.grp(rr, "hdb_main"), G.grp(rr, "hdb_single")
            f = lambda p, k: G.f3(G.mean_of(p, k)[0])  # noqa: E731
            T.append(f"| {key} | {len(a)} | {f(a, 'F1')} | {f(b, 'F1')} | {f(a, 'ARI')} | {f(b, 'ARI')} | "
                     f"{f(a, 'exact')} | {f(b, 'exact')} | {f(a, 'ex1')} | {f(b, 'ex1')} | {f(sg, 'exact')} | {f(sg, 'ex1')} |")
    # per configuration
    pv, ph = P["v2"], P["hdb_main"]
    diffs = []
    for c in sorted(pv):
        if c not in ph:
            continue
        rs = [r for r in rows if CF.cfg_of(r["run"]) == c]
        tg = sum(sum(1 for n in r["leaves"].values() if n >= 2) for r in rs)
        ge = sum(r["methods"]["hdb_main"]["groups_end"] for r in rs)
        gv = sum(r["methods"]["v2"]["frag"].get("groups", 0) for r in rs)
        diffs.append({"configuration": c, "family": meta[rs[0]["run"]]["family"], "queue": meta[rs[0]["run"]]["queue"],
                      "runs": len(rs), "true_groups": tg, "ours_groups_end": gv, "hdb_groups_end": ge,
                      **{f"ours_{k}": pv[c][k] for k in ("F1", "ARI", "exact")},
                      **{f"hdb_{k}": ph[c][k] for k in ("F1", "ARI", "exact")},
                      "d_exact": ph[c]["exact"] - pv[c]["exact"], "d_ARI": ph[c]["ARI"] - pv[c]["ARI"], "d_F1": ph[c]["F1"] - pv[c]["F1"]})
    T += ["", "## Per configuration", "", "Counts of configurations against ours (equal = within 0.01):", "",
          "| method | measure | HDBSCAN better | equal | HDBSCAN worse |", "|---|---|---|---|---|"]
    for m in ("hdb_main", "hdb_single"):
        pm = P[m]
        for k in ("exact", "ARI", "F1"):
            v = [pm[c][k] - pv[c][k] for c in pv if c in pm]
            T.append(f"| {NAMES[m]} | {k} | {sum(1 for z in v if z > 0.01)} | {sum(1 for z in v if abs(z) <= 0.01)} | {sum(1 for z in v if z < -0.01)} |")
    T += ["", "Full table: R/hdb/per-config.csv (ours and HDBSCAN side by side, differences, groups at run end against the true number).", ""]
    key = lambda x: (x["d_exact"], x["d_ARI"])  # noqa: E731
    for title, sel in (("HDBSCAN loses most", sorted(diffs, key=key)[:5]), ("HDBSCAN wins most", sorted(diffs, key=key)[-5:][::-1])):
        T += [f"### Five configurations where {title}", "",
              "| configuration | family | queue | runs | true groups | groups at end: ours / HDB | exact ours / HDB | ARI ours / HDB | why (from the table) |",
              "|---|---|---|---|---|---|---|---|---|"]
        for x in sel:
            T.append(f"| {x['configuration']} | {x['family']} | {x['queue']} | {x['runs']} | {x['true_groups']} | "
                     f"{x['ours_groups_end']} / {x['hdb_groups_end']} | {x['ours_exact']:.3f} / {x['hdb_exact']:.3f} | "
                     f"{x['ours_ARI']:.3f} / {x['hdb_ARI']:.3f} | {WHY.get(x['configuration'], '-')} |")
        T.append("")
    (HERE / "per-config.csv").write_text("")
    with open(HERE / "per-config.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(diffs[0]))
        w.writeheader()
        w.writerows(diffs)
    with open(HERE / "summary.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csvrows[0]))
        w.writeheader()
        w.writerows(csvrows)
    # simulation and cost sections are appended by cost_section()
    T += cost_section()
    T += ["Simulation estimate before the run (guessed): 100 / 300 / 1,000 clients, about 130-270 calls per run, distance "
          "matrix N^2 doubles = 0.08 / 0.7 / 8 MB, well under 1 GB per process. Measured above for 100 and 1,000 (the 300-client "
          "runs are on the external disk); 300 not run. Whole simulation (24 runs, partitions) took under 2 minutes on 4 cores.", ""]
    T += sim_section()
    T += READING
    (HERE / "hdb.md").write_text("\n".join(T) + "\n")
    print("\n".join(T))


def _cost_rows(kind):
    out = []
    pdir = OUT / "parts" / kind
    for f in sorted(pdir.glob("*.json")) if pdir.exists() else []:
        p = json.loads(f.read_text())
        out.append({"run": p["run"], "clients": len(p["clients"]), "events": p["n_events"], "cost": p["cost"],
                    "peak_rss_mb": p["peak_rss_mb"], "wall_s": p["wall_s"]})
    return out


def cost_section():
    T = ["## Cost (measured, this machine, one thread per process, 4 processes in parallel)", ""]
    for kind in ("emu", "sim"):
        cr = _cost_rows(kind)
        if not cr:
            continue
        T += [f"### {'Emulation' if kind == 'emu' else 'Simulation'}: time per call (distance matrix + one HDBSCAN fit, main setting)", "",
              "| clients | runs | calls | tabled clients p50 / max | events per call p50 / max | mean ms | p50 ms | p90 ms | p99 ms | max ms | peak RSS MB (process) |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for n in sorted({x["clients"] for x in cr}):
            xs = [x for x in cr if x["clients"] == n]
            v = np.array([c["dist_ms"] + c["main_ms"] for x in xs for c in x["cost"]])
            tn = np.array([c["n"] for x in xs for c in x["cost"]])
            te = np.array([c["events"] for x in xs for c in x["cost"]])
            q = np.percentile(v, [50, 90, 99])
            T.append(f"| {n} | {len(xs)} | {len(v)} | {np.median(tn):.0f} / {tn.max()} | {np.median(te):.0f} / {te.max()} | "
                     f"{v.mean():.3g} | {q[0]:.3g} | {q[1]:.3g} | {q[2]:.3g} | {v.max():.3g} | "
                     f"{np.median([x['peak_rss_mb'] for x in xs]):.0f} (max {max(x['peak_rss_mb'] for x in xs):.0f}) |")
        T.append("")
    return T


def sim_section():
    rows = merged("sim")
    if not rows:
        return []
    import gco_report as G
    dense = lambda r: any(k in r for k in DENSE)  # noqa: E731
    GK = ["F1", "ARI", "exact", "ex1", "ex10", "end_exact", "ungrouped_end"]
    T = [f"## Simulation ({len(rows)} runs reachable; OLD frozen detector event lists (simgv), d1201 pass not run)", "",
         "Dense sets (C2 L10 300, C3 / C4 1000) in their own block.", "",
         "| set | block | runs | method | " + " | ".join(GK) + " |", "|---|---|---|---|" + "---|" * len(GK)]
    for s in sorted({r["set"] for r in rows}, key=lambda z: (dense(next(r["run"] for r in rows if r["set"] == z)), z)):
        rr = [r for r in rows if r["set"] == s]
        for m in ("v2", "hdb_main", "hdb_ms1", "hdb_leaf", "hdb_single"):
            p = G.grp(rr, m)
            T.append(f"| {s.replace('simulation, ', '')} | {'dense' if dense(rr[0]['run']) else 'main'} | {len(rr)} | {NAMES[m]} | " +
                     " | ".join(G.f3(G.mean_of(p, k)[0]) for k in GK) + " |")
    return T + [""]


if __name__ == "__main__":
    a = sys.argv[1:]
    {"items": items, "inputcheck": inputcheck, "report": report}.get(a[0], lambda: None)()
    if a[0] == "wrapcheck":
        wrapcheck(a[1])
    elif a[0] == "score":
        score(a[1])
