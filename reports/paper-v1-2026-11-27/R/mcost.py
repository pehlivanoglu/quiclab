#!/usr/bin/env python3
"""Cost of the merge step when the partition has many blocks (task 2026-11-30). Measurement only: the frozen grouping
code (grouping_v2.GroupingV2 = C/readers.Reader R1 + C7/c7.Merge) is used as it is.

    mcost.py replay [--jobs J]       Part 2: GroupingV2 on the recorded event lists (frozen detector, n = 6): the 184
                                     emulation grouping runs (s2b/cache-n6) and the 1000-client + dense 300-client
                                     simulation runs (simgv/cache) -> ROOT/mcost/replay.jsonl
    mcost.py synth N B L Q E [--seed S]   Part 3: one cell of the synthetic speed test (one process, single core)
                                     -> ROOT/mcost/synth-N-B-L-Q-E.json
    mcost.py report                  -> R/mcost.md, R/mcost-growth.png

Timing split (Part 3): the four steps of GroupingV2.add, called in the same order with the same arguments:
  refine = R.add (partition refinement); update = M.update (count update, incl. M.sync after splits);
  bound = M.scores (Clopper-Pearson bounds of the pairs with a count); groups = c7.components + the group sets.
The output is checked against GroupingV2.add itself on a short stream (identical groups).
"""
import json
import os
import pickle
import random
import resource
import sys
import time
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1)]
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
ROOT = CR / "mcost"


# ---------------------------------------------------------------------------------------------- Part 2
def items():
    out = []
    for x in open(CR / "s2b" / "build-n6.jsonl"):
        m = json.loads(x)
        if m.get("cfg") == "a" and "error" not in m and m["set"] in ("emulation", "emulation, held-out"):
            out.append({"src": "emulation", "set": m["set"], "run": m["run"], "cache": m["cache"]})
    for x in open(CR / "simgv" / "build.jsonl"):
        m = json.loads(x)
        if "error" in m:
            continue
        d = pickle.loads(Path(m["cache"]).read_bytes())
        n = len(d["clients"])
        if n >= 1000 or (n == 300 and "-L10-" in m["run"]):          # 1000 clients; dense set C2 L10 300
            out.append({"src": "simulation", "set": m["set"], "run": m["run"], "cache": m["cache"]})
    return out


def replay_one(it):
    import grouping_v2 as V2
    d = pickle.loads(Path(it["cache"]).read_bytes())
    clients, leaves, marks = d["clients"], d["leaves"], d["marks"]
    G = V2.GroupingV2(clients)
    B, P, NZ = [], [], []
    for ins, outs, na in marks:
        G.add(ins, outs, na)
        live = {b for b, g in G.R.block.items() if g}
        B.append(len(live))
        P.append(sum(len(v) for v in G.M.adj.values()) // 2)
        NZ.append(sum(1 for x, y in G.M.nz if x in live and y in live))
    sizes = sorted(len(g) for g in G.R.block.values() if g)
    return {**{k: it[k] for k in ("src", "set", "run")}, "clients": len(clients),
            "leaves2": sum(1 for v in leaves.values() if len(v) >= 2), "leaves": len(leaves), "events": len(marks),
            "B": B, "pairs": P, "nz_live": NZ, "nz_all": len(G.M.nz), "end_sizes": sizes}


def withdraw_one(it):
    """frozen method: merges it withdraws. After every event: the merge components of the live blocks
    (c7.components on the pairs with score >= level, as GroupingV2.add). A withdrawal = two blocks, both still live
    (same block id, not split), in one component after event t-1 and in different components after event t.
    Also counted: edges (pair score >= level) that fall below the level while both blocks stay live."""
    import grouping_v2 as V2
    import c7                                            # path set by grouping_v2
    d = pickle.loads(Path(it["cache"]).read_bytes())
    G = V2.GroupingV2(d["clients"])
    prev_comp, prev_edges = {}, set()
    wd_pairs = wd_events = edge_drop = 0
    first = None
    for e, (ins, outs, na) in enumerate(d["marks"]):
        G.add(ins, outs, na)
        live = [b for b, g in G.R.block.items() if g]
        edges = {p for p, sc in G.M.scores(G.R).items() if sc[G.si] >= G.level}
        comp = {}
        for i, cc in enumerate(c7.components(live, edges)):
            for b in cc:
                comp[b] = i
        lv = set(live)
        n = 0
        groups_prev = defaultdict(list)
        for b, i in prev_comp.items():
            if b in lv:
                groups_prev[i].append(b)
        for bs in groups_prev.values():
            for i, x in enumerate(bs):
                for y in bs[i + 1:]:
                    if comp[x] != comp[y]:
                        n += 1
        edge_drop += sum(1 for (x, y) in prev_edges - edges if x in lv and y in lv)
        if n:
            wd_events += 1
            wd_pairs += n
            first = e + 1 if first is None else first
        prev_comp, prev_edges = comp, edges
    return {**{k: it[k] for k in ("src", "set", "run")}, "clients": len(d["clients"]), "events": len(d["marks"]),
            "withdrawn_block_pairs": wd_pairs, "events_with_withdrawal": wd_events, "first_event": first,
            "edges_dropped": edge_drop}


def withdraw_w(it):
    try:
        return withdraw_one(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def replay_w(it):
    try:
        return replay_one(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


# ---------------------------------------------------------------------------------------------- Part 3
def timed_add(G, ins, outs, na, T):
    """GroupingV2.add's steps, timed one by one (same calls, same order)"""
    import c7
    t0 = time.perf_counter()
    G.R.add(ins, outs, na)
    t1 = time.perf_counter()
    G.marked |= ins
    G.M.update(G.R, ins, outs)
    t2 = time.perf_counter()
    S = G.M.scores(G.R)
    t3 = time.perf_counter()
    live = [b for b, g in G.R.block.items() if g]
    comps = c7.components(live, [p for p, sc in S.items() if sc[G.si] >= G.level])
    groups = [set().union(*[G.R.block[b] for b in comp]) for comp in comps]
    gone = set().union(*[g for g in groups if not (g & G.marked)]) if groups else set()
    groups = [g for g in groups if g & G.marked]
    t4 = time.perf_counter()
    T.append((t1 - t0, t2 - t1, t3 - t2, t4 - t3))
    return groups, set(G.R.of) - gone


def synth_setup(n, b, links, seed):
    """N clients, L links of N / L clients, every link cut into B / L equal blocks: the reader's own split
    (_new_blocks) of the starting block into the B parts; the merge layer picks it up through its own sync."""
    import grouping_v2 as V2
    rng = random.Random(seed)
    clients = [f"c{i}" for i in range(n)]
    G = V2.GroupingV2(clients)
    per = n // b
    parts = [set(clients[i * per:(i + 1) * per]) for i in range(b)]
    parts[-1] |= set(clients[b * per:])
    root = next(iter(G.R.block))
    ids = G.R._new_blocks(root, parts)
    link_of = {x: i * links // b for i, x in enumerate(ids)}
    return G, rng, ids, link_of, clients


def synth(n, b, links, q, events, seed=1):
    G, rng, ids, link_of, clients = synth_setup(n, b, links, seed)
    t = time.perf_counter()
    G.M.sync(G.R)                                   # the B-way split's pair records (timed apart: one-off)
    t_sync = time.perf_counter() - t
    T, pairs = [], []
    by_link = defaultdict(list)
    for x in ids:
        by_link[link_of[x]].append(x)
    allc = set(clients)
    for e in range(events):
        lk = rng.randrange(links)
        hit = [x for x in by_link[lk] if rng.random() < q]
        ins = set().union(*[G.R.block[x] for x in hit]) if hit else set()
        timed_add(G, ins, allc - ins, set(), T)
        if e in (0, events - 1) or (e + 1) % 50 == 0:
            pairs.append((e + 1, sum(len(v) for v in G.M.adj.values()) // 2, len(G.M.nz)))
    T = np.array(T) * 1000
    tot = T.sum(axis=1)
    k = min(100, events // 2)
    res = {"N": n, "B": b, "L": links, "q": q, "events": events, "seed": seed,
           "blocks_end": sum(1 for g in G.R.block.values() if g), "sync_s": t_sync,
           "total_ms_p50": float(np.percentile(tot, 50)), "total_ms_p99": float(np.percentile(tot, 99)),
           "parts_ms_p50": dict(zip(("refine", "update", "bound", "groups"), map(float, np.percentile(T, 50, axis=0)))),
           "parts_ms_p99": dict(zip(("refine", "update", "bound", "groups"), map(float, np.percentile(T, 99, axis=0)))),
           "first_ms_p50": float(np.median(tot[:k])), "last_ms_p50": float(np.median(tot[-k:])),
           "pairs_stored_nz": pairs, "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024}
    return res


def check(n=300, b=30, links=3, q=0.8, events=60):
    """timed_add must give GroupingV2.add's output"""
    G1, rng1, ids1, lk1, cl = synth_setup(n, b, links, 7)
    G2, rng2, ids2, lk2, _ = synth_setup(n, b, links, 7)
    allc = set(cl)
    T = []
    for e in range(events):
        hit = [x for x in ids1 if lk1[x] == e % links and rng1.random() < q]
        ins = set().union(*[G1.R.block[x] for x in hit]) if hit else set()
        a = G1.add(set(ins), allc - ins, set())
        bb = timed_add(G2, set(ins), allc - ins, set(), T)
        assert sorted(map(sorted, a[0])) == sorted(map(sorted, bb[0])) and a[1] == bb[1], e
    return True


CHECK = (10, 25, 50, 100)


def family_of(r):
    import csv
    import re
    global _FAM
    if r["src"] == "simulation":
        return r["set"].replace("simulation, ", "sim: ")
    if "_FAM" not in globals():
        _FAM = {x["cell"]: x["family"] for x in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}
    return "emu: " + _FAM.get(re.sub(r"^HO-K\d-", "", re.sub(r"-r\d+$", "", r["run"])), "?")


def report():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    R = [json.loads(x) for x in open(ROOT / "replay.jsonl")]
    bad = [r["run"] for r in R if "error" in r]
    R = [r for r in R if "error" not in r]
    grp = defaultdict(list)
    for r in R:
        grp[(r["clients"], family_of(r))].append(r)
    keys = sorted(grp, key=lambda k: (k[0], k[1]))
    f1 = lambda v: f"{v:.1f}"  # noqa: E731
    L = ["# Merge-step cost with many blocks: measurements", "",
         "Part 1 (code reading): R/mcost-part1.md. Code: R/mcost.py. Measured values first, my reading marked.", "",
         f"## Part 2: growth of B in the recorded runs (measured; {len(R)} event lists, errors: {', '.join(bad) or 'none'})", "",
         "Event lists: 184 emulation grouping runs (frozen detector n = 6, analysis-cache s2b/cache-n6), 14 simulation "
         "runs with 1000 clients and the dense set C2 L10 300 (4 runs) (analysis-cache simgv/cache). GroupingV2 replayed "
         "event by event. B = live blocks after the event. Links = leaves of the event list's truth with >= 2 clients. "
         "Values: mean over the runs of the group (max in brackets); 'B at k' over the runs that reach k events.", "",
         "### a. B after 10, 25, 50, 100 events and at the end", "",
         "| clients | family | runs | links (>= 2 clients) | events | B@10 | B@25 | B@50 | B@100 | B end | B end / links |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k in keys:
        rs = grp[k]
        cells = []
        for c in CHECK:
            v = [r["B"][c - 1] for r in rs if r["events"] >= c]
            cells.append(f"{f1(np.mean(v))} ({max(v)}) [{len(v)}]" if v else "-")
        end = [r["B"][-1] for r in rs if r["events"]]
        lk = [r["leaves2"] for r in rs]
        ratio = [r["B"][-1] / r["leaves2"] for r in rs if r["events"] and r["leaves2"]]
        L.append(f"| {k[0]} | {k[1]} | {len(rs)} | {f1(np.mean(lk))} | {f1(np.mean([r['events'] for r in rs]))} | " +
                 " | ".join(cells) + f" | {f1(np.mean(end)) if end else '-'} ({max(end) if end else '-'}) | "
                 f"{f1(np.mean(ratio)) if ratio else '-'} |")
    L += ["", "[n] after a value = runs reaching that event.", "",
          "### b. New blocks per quarter of each run's events (mean per family)", "",
          "Quarter q = events (q-1)E/4 + 1 ... qE/4; new blocks = B at its end - B at its start (B = 1 before the first "
          "event). Runs with >= 8 events.", "",
          "| clients | family | runs | Q1 | Q2 | Q3 | Q4 | share of the end B made in Q4 |", "|---|---|---|---|---|---|---|---|"]
    for k in keys:
        rs = [r for r in grp[k] if r["events"] >= 8]
        if not rs:
            continue
        Q = []
        for r in rs:
            E, b = r["events"], [1] + r["B"]
            cut = [round(i * E / 4) for i in range(5)]
            Q.append([b[cut[i + 1]] - b[cut[i]] for i in range(4)])
        Q = np.array(Q, dtype=float)
        sh = [q[3] / max(1, sum(q)) for q in Q]
        L.append(f"| {k[0]} | {k[1]} | {len(rs)} | " + " | ".join(f1(x) for x in Q.mean(axis=0)) + f" | {np.mean(sh):.2f} |")
    L += ["", "### c, d. At the end: small blocks, stored pairs, pairs with a count", "",
          "'n_AB > 0': the count of the frozen code's `nz` = the pair's joint count rec[0] (events in which both blocks "
          "were marked, since they were split apart; c7.py:146-150), not n_A or n_B (at least one marked). Share = "
          "pairs with n_AB > 0 among live blocks / all stored pairs, pooled over the group's runs.", "",
          "| clients | family | runs | share of blocks with 1 client | share < 3 clients | stored pairs mean (max) | "
          "pairs with n_AB > 0 (live) mean (max) | share of stored pairs with n_AB > 0 (pooled) | B(B-1)/2 check |",
          "|---|---|---|---|---|---|---|---|---|"]
    for k in keys:
        rs = [r for r in grp[k] if r["events"]]
        if not rs:
            continue
        s1 = [sum(1 for x in r["end_sizes"] if x == 1) / len(r["end_sizes"]) for r in rs]
        s3 = [sum(1 for x in r["end_sizes"] if x < 3) / len(r["end_sizes"]) for r in rs]
        P = [r["pairs"][-1] for r in rs]
        Z = [r["nz_live"][-1] for r in rs]
        ok = all(r["pairs"][-1] >= r["B"][-1] * (r["B"][-1] - 1) // 2 for r in rs)
        L.append(f"| {k[0]} | {k[1]} | {len(rs)} | {np.mean(s1):.3f} | {np.mean(s3):.3f} | {f1(np.mean(P))} ({max(P)}) | "
                 f"{f1(np.mean(Z))} ({max(Z)}) | {sum(Z) / max(1, sum(P)):.3f} | {'stored >= B(B-1)/2 in every run' if ok else 'NOT'} |")
    # e. plot
    cs = sorted({r["clients"] for r in R})
    fig, axs = plt.subplots(1, len(cs), figsize=(3.2 * len(cs), 2.8), squeeze=False)
    for ax, c in zip(axs[0], cs):
        rs = [r for r in R if r["clients"] == c]
        for r in rs:
            ax.plot(range(1, len(r["B"]) + 1), r["B"], lw=0.6, alpha=0.6, color="#1f4e79" if r["src"] == "emulation" else "#8c2d04")
        ax.set_title(f"{c} clients ({len(rs)} runs)", fontsize=8)
        ax.set_xlabel("event", fontsize=7)
        ax.tick_params(labelsize=7)
        ax.grid(True, color="0.9", lw=0.5)
    axs[0][0].set_ylabel("live blocks B", fontsize=7)
    fig.tight_layout()
    fig.savefig(HERE / "mcost-growth.png", dpi=180)
    plt.close(fig)
    L += ["", "### e. B against the event index", "", "R/mcost-growth.png: one line per run, one panel per client count "
          "(blue emulation, brown simulation).", ""]
    # Part 3
    S = [json.loads(f.read_text()) for f in sorted(ROOT.glob("synth-*.json"))]
    if S:
        L += ["## Part 3: synthetic speed test of the merge step (measured, single core)", "",
              "| N | B | L | q | events | stored pairs end | pairs with count end | ms/event p50 | p99 | refine p50 | update p50 | "
              "bound p50 | groups p50 | first 100 p50 | last 100 p50 | peak RSS MB | one-off B-way split s |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for s in sorted(S, key=lambda s: (s["N"], s["B"])):
            p = s["parts_ms_p50"]
            e, st, nz = s["pairs_stored_nz"][-1]
            L.append(f"| {s['N']} | {s['B']} | {s['L']} | {s['q']} | {s['events']} | {st} | {nz} | {s['total_ms_p50']:.2f} | "
                     f"{s['total_ms_p99']:.2f} | {p['refine']:.2f} | {p['update']:.2f} | {p['bound']:.2f} | {p['groups']:.2f} | "
                     f"{s['first_ms_p50']:.2f} | {s['last_ms_p50']:.2f} | {s['peak_rss_mb']:.0f} | {s['sync_s']:.1f} |")
    (HERE / "mcost.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    ROOT.mkdir(parents=True, exist_ok=True)
    if a[0] == "report":
        report()
        sys.exit(0)
    if a[0] == "replay":
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
        its = items()
        print(len(its), "event lists", flush=True)
        with Pool(jobs, maxtasksperchild=4) as p, (ROOT / "replay.jsonl").open("w") as fh:
            for k, r in enumerate(p.imap_unordered(replay_w, its), 1):
                fh.write(json.dumps(r) + "\n")
                fh.flush()
                if "error" in r or k % 25 == 0:
                    print(time.strftime("%T"), k, r["run"], r.get("error", ""), flush=True)
    elif a[0] == "withdraw":
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
        its = items()
        with Pool(jobs, maxtasksperchild=4) as p, (ROOT / "withdraw.jsonl").open("w") as fh:
            for r in p.imap_unordered(withdraw_w, its):
                fh.write(json.dumps(r) + "\n")
        print("done", len(its))
    elif a[0] == "check":
        print("timed_add == GroupingV2.add:", check())
    elif a[0] == "synth":
        n, b, links, q, ev = int(a[1]), int(a[2]), int(a[3]), float(a[4]), int(a[5])
        seed = int(a[a.index("--seed") + 1]) if "--seed" in a else 1
        r = synth(n, b, links, q, ev, seed)
        (ROOT / f"synth-{n}-{b}-{links}-{q:g}-{ev}.json").write_text(json.dumps(r, indent=1))
        print(json.dumps({k: v for k, v in r.items() if k != "pairs_stored_nz"}))
