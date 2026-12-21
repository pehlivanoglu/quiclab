#!/usr/bin/env python3
"""NPR-C tests (b) and (c) on the emulation development runs (user 2026-11-22). Stored events only, read-only.

    nprc_emu.py b [--jobs N]   -> b-rows.jsonl, then b.md
    nprc_emu.py c [--jobs N]   -> c-rows.jsonl, then c.md
    nprc_emu.py report         -> b.md, c.md from the rows

(b) Every true leaf of the 263 development runs taken alone (the E1-0.5 events with a member in the 1s, restricted to
    its members: emu_split.leaf_seqs), the run's own order and 20 random orders (random.Random(order - 1)); false split
    = some read outputs more than one group. Readers: NPR-C (default: doubling refresh, Bonferroni placement), NPR-C
    fixed, NPR-C e-BH (C4 switch), frozen NPR-B (incremental reader = frozen output), frozen NPR-A m0.20 f0.05, frozen
    SETS@E1-0.5 (k = 2). By leaf size, single-leaf runs and multi-leaf runs apart. For the 24- and 40-client
    single-leaf runs, any NPR-C fragment (own order) with its clients' rendition rate, misses (events where the client
    is neither 1 nor NA) and NA count.
(c) Multi-leaf development runs in scope (scope-2026-11-20/runs.jsonl status "in", >= 2 leaves): the same six readers
    on the run's own E1-0.5 events, one read per event. At the last read: pair precision / recall (a4-diag pair_loop:
    each client's smallest output group), leaf F1 (factor_report.leaf_f1_groups), groups output against true nodes
    (truth sets with >= 2 members). First correct split: the first read with an output group equal to a true leaf while
    some client outside that leaf has already alarmed (FLAG: otherwise the root, which holds only clients that have
    alarmed, equals the first leaf to alarm) (events and seconds from the run's first stimulus to that event's t0); also the read at which every true leaf is
    output. CPU per read.
"""
import json
import random
import sys
import time
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
INC = HERE.parent
NPRD = INC.parent
ROOT = NPRD.parents[1]
sys.path[:0] = [str(HERE), str(INC)]
import npr_b_incr as I  # noqa: E402  (frozen copies first)
import candidates  # noqa: E402
import npr_var  # noqa: E402
import step12  # noqa: E402
import nprc  # noqa: E402
import emu_split  # noqa: E402

sys.path += [str(NPRD / "a4-diag"), str(ROOT / "reports" / "scope-2026-11-20")]
PERMS = 20
READERS = ("NPR-C", "NPR-C fixed", "NPR-C e-BH", "NPR-B", "NPR-A", "SETS")


def a4diag():
    import importlib.util
    spec = importlib.util.spec_from_file_location("a4diag", NPRD / "a4-diag" / "diag.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def reads(name, events, clients):
    """Groups after each event (list of lists of frozensets) and CPU per read."""
    if name == "SETS":
        t = time.process_time()
        G = candidates.run("SETS@E1-0.5", events, clients)
        c = (time.process_time() - t) / max(len(events), 1)
        return [[frozenset(x) for x in g] for g in G], [c] * len(G)
    if name.startswith("NPR-C"):
        rd = nprc.Reader(clients, refresh="fixed" if name == "NPR-C fixed" else "doubling", ebh=name == "NPR-C e-BH")
    elif name == "NPR-B":
        rd = I.ReaderBIncr(clients)
    else:
        rd = npr_var.make("A-m0.20-f0.05", clients)
    out, cpu = [], []
    for e in events:
        t = time.process_time()
        rd.add(step12.matrix_col(e, clients))
        g = rd.read((0.05,))["groups"][0.05]
        cpu.append(time.process_time() - t)
        out.append([frozenset(x) for x in g])
    return out, cpu


def b_part(line):
    r = json.loads(line)
    if "error" in r or not r["truth"]:
        return []
    res = []
    for n, mem, single, sub in emu_split.leaf_seqs(r):
        for order in range(PERMS + 1):
            seq = list(sub)
            if order:
                random.Random(order - 1).shuffle(seq)
            for name in READERS:
                if name in ("NPR-B", "NPR-A") :
                    continue                    # frozen calibration entries are read from rows-v3 (same rule)
                G, _ = reads(name, seq, mem)
                x = {"run": r["run"], "leaf": n, "size": len(mem), "single": single, "perm": order, "reader": name,
                     "split": any(len(g) > 1 for g in G), "events": len(seq)}
                if order == 0 and name == "NPR-C" and single and len(mem) >= 24 and x["split"]:
                    x["final"] = [sorted(g) for g in G[-1]]
                res.append(x)
    return res


def c_part(args):
    line, = args
    r = json.loads(line)
    diag = a4diag()
    import factor_report as F
    clients = list(r["clients"])
    leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
    true_nodes = {frozenset(v["members"]) for v in r["truth"].values() if len(v["members"]) >= 2}
    ev = r["cands"]["E1-0.5"]
    stim0 = min(r.get("first_stim", {}).values() or [ev[0]["t0"]]) if ev else None
    out = {"run": r["run"], "aqm": r.get("aqm"), "events": len(ev), "n_leaves": len(leaves),
           "true_nodes": len(true_nodes), "readers": {}}
    lsets = [frozenset(m) for m in leaves.values() if len(m) >= 2]
    for name in READERS:
        G, cpu = reads(name, ev, clients)
        if not G:
            continue
        last = G[-1]
        P, _, small, _ = diag.pair_loop(clients, leaves, last, set())
        prec = P[0] / (P[0] + P[1]) if P[0] + P[1] else None
        rec = P[0] / (P[0] + P[2]) if P[0] + P[2] else None
        ever, seen = [], set()
        for e in ev:
            seen |= set(e["ones"])
            ever.append(frozenset(seen))
        # a true leaf output while some client outside it has already alarmed (else the root alone equals the leaf)
        first = next((i for i, g in enumerate(G) if any(x in lsets and ever[i] - x for x in g)), None)
        allf = next((i for i, g in enumerate(G) if all(m in set(g) for m in lsets)), None)
        out["readers"][name] = {
            "groups": len(last), "prec": prec, "rec": rec,
            "leaf_f1": F.leaf_f1_groups(last, leaves),
            "first_ev": None if first is None else first + 1,
            "first_s": None if first is None else ev[first]["t0"] - stim0,
            "all_ev": None if allf is None else allf + 1,
            "all_s": None if allf is None else ev[allf]["t0"] - stim0,
            "cpu_p50": float(np.median(cpu)), "cpu_max": float(max(cpu)), "cpu_tot": float(sum(cpu))}
    return out


def in_scope_multi():
    S = {}
    for x in (ROOT / "reports" / "scope-2026-11-20" / "runs.jsonl").read_text().splitlines():
        if x.strip():
            j = json.loads(x)
            S[j["run"]] = j
    lines = []
    for x in (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        if "error" in r or not r["truth"]:
            continue
        s = S.get(r["run"])
        nl = sum(1 for v in r["truth"].values() if v["level"] == "leaf")
        if s and s["status"] == "in" and nl >= 2:
            lines.append(x)
    return lines


def run(which, jobs):
    if which == "b":
        lines = [x for x in (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines()
                 if x.strip()]
        with Pool(jobs) as p, (HERE / "b-rows.jsonl").open("w") as fh:
            for res in p.imap_unordered(b_part, lines):
                for x in res:
                    fh.write(json.dumps(x) + "\n")
    else:
        lines = in_scope_multi()
        with Pool(jobs) as p, (HERE / "c-rows.jsonl").open("w") as fh:
            for res in p.imap_unordered(c_part, [(x,) for x in lines]):
                fh.write(json.dumps(res) + "\n")
                fh.flush()


def fmt(v, d=2):
    return "-" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:.{d}f}"


def report():
    L = ["# NPR-C tests (b) and (c): emulation development runs (2026-11-22)\n", __doc__.split("\n\n", 2)[2].strip() + "\n"]
    f = HERE / "b-rows.jsonl"
    if f.exists():
        B = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
        agg = defaultdict(lambda: defaultdict(list))
        nev = defaultdict(list)
        for x in B:
            k = (x["size"], "single-leaf" if x["single"] else "multi-leaf")
            agg[(k, x["reader"])][x["perm"] == 0].append(x["split"])
            if x["perm"] == 0 and x["reader"] == "NPR-C":
                nev[k].append(x["events"])
        for line in (NPRD / "rows-v3-E1-0.5.jsonl").read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            for c in r.get("calibration", []):
                k = (c["size"], "single-leaf" if c["whole_run"] else "multi-leaf")
                for m, key in (("NPR-B", "B a0.05"), ("NPR-A", "A-m0.20-f0.05 a0.05")):
                    agg[(k, m)][c["perm"] == 0].append(bool(c[key]))
        L.append("## (b) False split of a true leaf taken alone, by leaf size (own order / 20 random orders)\n")
        L.append("| leaf size | leaf x order entries (NPR-C) | events p50 | " + " | ".join(READERS) + " |")
        L.append("|---" * (3 + len(READERS)) + "|")
        keys = sorted(nev, key=lambda z: (z[1], z[0]))
        for k in keys:
            cells = []
            for m in READERS:
                a = agg.get((k, m), {})
                cells.append(f"{fmt(np.mean(a[True]) if a.get(True) else None)} / "
                             f"{fmt(np.mean(a[False]) if a.get(False) else None)}")
            n = len(agg[(k, 'NPR-C')][True]) + len(agg[(k, 'NPR-C')][False])
            L.append(f"| {k[0]} ({k[1]}) | {n} | {np.median(nev[k]):.0f} | " + " | ".join(cells) + " |")
        L.append("")
        fr = [x for x in B if x.get("final")]
        L.append(f"NPR-C fragments in the 24- / 40-client single-leaf runs (own order): {len(fr)} runs with a split.\n")
        for x in fr:
            L.append(f"- {x['run']}: final groups {[len(g) for g in x['final']]}")
        L.append("")
    f = HERE / "c-rows.jsonl"
    if f.exists():
        C = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
        L.append(f"## (c) Multi-leaf development runs in scope ({len(C)} runs), last read and first correct split\n")
        L.append("| reader | pair precision p50 / mean | pair recall p50 / mean | leaf F1 mean | groups / true nodes "
                 "(sum over runs) | runs with no correct leaf | first correct leaf: events p50 / p90, s p50 / p90 | "
                 "all leaves output: share of runs, events p50, s p50 | CPU per read p50 / max s |")
        L.append("|---" * 9 + "|")
        for m in READERS:
            R = [c["readers"][m] for c in C if m in c["readers"]]
            if not R:
                continue
            pr = [x["prec"] for x in R if x["prec"] is not None]
            rc = [x["rec"] for x in R if x["rec"] is not None]
            lf = [x["leaf_f1"] for x in R if x["leaf_f1"] is not None]
            fe = [x["first_ev"] for x in R if x["first_ev"] is not None]
            fs = [x["first_s"] for x in R if x["first_s"] is not None]
            ae = [x["all_ev"] for x in R if x["all_ev"] is not None]
            as_ = [x["all_s"] for x in R if x["all_s"] is not None]
            g = sum(x["groups"] for x in R)
            tn = sum(c["true_nodes"] for c in C if m in c["readers"])
            p = lambda v, q: fmt(np.percentile(v, q), 1) if v else "-"  # noqa: E731
            L.append(f"| {m} | {fmt(np.median(pr) if pr else None, 3)} / {fmt(np.mean(pr) if pr else None, 3)} | "
                     f"{fmt(np.median(rc) if rc else None, 3)} / {fmt(np.mean(rc) if rc else None, 3)} | "
                     f"{fmt(np.mean(lf) if lf else None, 3)} | {g} / {tn} | {len(R) - len(fe)} | "
                     f"{p(fe, 50)} / {p(fe, 90)}, {p(fs, 50)} / {p(fs, 90)} | "
                     f"{len(ae) / len(R):.2f}, {p(ae, 50)}, {p(as_, 50)} | "
                     f"{fmt(np.median([x['cpu_p50'] for x in R]), 3)} / {fmt(max(x['cpu_max'] for x in R), 2)} |")
        L.append("")
        L.append("Per AQM (pair recall mean / leaf F1 mean / runs):\n")
        L.append("| aqm | " + " | ".join(READERS) + " |")
        L.append("|---" * (1 + len(READERS)) + "|")
        for aqm in sorted({c["aqm"] for c in C}, key=str):
            cells = []
            for m in READERS:
                R = [c["readers"][m] for c in C if c["aqm"] == aqm and m in c["readers"]]
                rc = [x["rec"] for x in R if x["rec"] is not None]
                lf = [x["leaf_f1"] for x in R if x["leaf_f1"] is not None]
                cells.append(f"{fmt(np.mean(rc) if rc else None, 3)} / {fmt(np.mean(lf) if lf else None, 3)} / {len(R)}")
            L.append(f"| {aqm} | " + " | ".join(cells) + " |")
        L.append("")
    (HERE / "bc.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2
    if a[:1] == ["report"]:
        report()
    else:
        run(a[0], jobs)
        report()
