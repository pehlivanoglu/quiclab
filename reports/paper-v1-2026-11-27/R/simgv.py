#!/usr/bin/env python3
"""Grouping v2 on the recorded simulation runs: blocks, timing, mark errors, block sizes (user 2026-11-30, cost items
4-6). Read only; nothing frozen changes.

Event lists: the paper's simulation event lists (frozen detector; C/cread.items: the 100- and 300-client sets, C5, the
uneven 1000 run and B6's 1000-client runs), rebuilt with corr.sim_build unchanged (their pickles were lost with the
scratchpad). The pickles go to ROOT/simgv/cache. Each pickle also holds `members`: per event the clients of a congested
link, i.e. the clients of every plan window covering the event's t0 within 0.5 s (corr.sim_build's `mem`, the set
errw.counts already uses for miss / false alarm).

    simgv.py build [--jobs J] [--only run,run]  -> ROOT/simgv/build.jsonl (+ check against the original build counts)
    simgv.py replay [--jobs J]                  -> ROOT/simgv/replay.jsonl
    simgv.py report                             -> R/simgv.md

Replay: GroupingV2 (grouping_v2.py, frozen setting) event by event. Per event: live reader blocks; reader and merge
time (GroupingV2.t_split / t_merge, wall clock, single process); marked clients outside the congested link / observed
clients outside it (false alarm share); unmarked clients of the congested link / its observed clients (miss share).
Clients marked n/a in the event are left out of both. At the end: live block sizes.
"""
import json
import os
import pickle
import sys
import time
from multiprocessing import Pool
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1)]
ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27") / "simgv"
CHECK = (1, 10, 50, 100)
NPRC_ROWS = P1.parents[0] / "npr-2026-11-17" / "incr" / "nprc" / "refine" / "corr" / "build-rows.jsonl"
B6_ROWS = P1.parents[0] / "paper-v1-2026-11-26" / "B6" / "build-rows.jsonl"


def group_of(sset, clients):
    return "1000" if clients >= 1000 else str(clients)


def sims():
    import s2b  # noqa: F401  (paths)
    import cread
    return [(s, run, path) for s, det, run, cache, path in cread.items() if s.startswith("simulation")]


def patch():
    import s2b  # noqa: F401
    import corr as X
    if getattr(X, "_simgv", False):
        return X
    X.CACHE = ROOT / "cache"
    X.VARS = ("a",)
    save0 = X.save

    def save(run, dset, var, clients, leaves, marks, own, raw, members, extra, det="frozen"):
        row = save0(run, dset, var, clients, leaves, marks, own, raw, members, extra, det)
        f = Path(row["cache"])
        d = pickle.loads(f.read_bytes())
        d["members"] = [set(members(i)) for i in range(len(marks))]
        f.write_bytes(pickle.dumps(d))
        return row
    X.save = save
    X._simgv = True
    return X


def build_one(item):
    sset, run, path = item
    t = time.time()
    try:
        X = patch()
        rows = X.sim_build(Path(path))
        r = next(x for x in rows if x["cfg"] == "a")
        return {"set": sset, "run": run, "path": path, "cache": r["cache"], "counts": r["counts"],
                "events": r["stats"].get("events"), "wall_s": round(time.time() - t, 1)}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"set": sset, "run": run, "path": path, "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def original_counts():
    out = {}
    for f in (NPRC_ROWS, B6_ROWS):
        for x in f.read_text().splitlines():
            if x.strip():
                m = json.loads(x)
                if m.get("cfg") == "a" and not m.get("set", "").startswith("emulation"):
                    out[m["run"]] = (m["counts"], m["stats"].get("events"))
    return out


def replay_one(m):
    import grouping_v2 as V2
    d = pickle.loads(Path(m["cache"]).read_bytes())
    clients, leaves, marks, mem = d["clients"], d["leaves"], d["marks"], d["members"]
    G = V2.GroupingV2(clients)
    per = []
    t0 = time.time()
    for i, (ins, outs, na) in enumerate(marks):
        a, b = G.t_split, G.t_merge
        G.add(ins, outs, na)
        live = sum(1 for g in G.R.block.values() if g)
        obs = ins | outs
        cong, non = obs & mem[i], obs - mem[i]
        per.append({"blocks": live, "reader_ms": 1000 * (G.t_split - a), "merge_ms": 1000 * (G.t_merge - b),
                    "cong": len(cong), "miss": len(cong - ins), "non": len(non), "fa": len(non & ins)})
    sizes = sorted(len(g) for g in G.R.block.values() if g)
    return {"set": m["set"], "run": m["run"], "clients": len(clients), "leaves": len(leaves),
            "leaf_sizes": sorted(len(v) for v in leaves.values()), "events": len(marks), "per_event": per,
            "end_block_sizes": sizes, "wall_s": round(time.time() - t0, 1)}


def replay_w(m):
    try:
        return replay_one(m)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": m["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def pool_write(fn, its, jobs, out):
    with Pool(jobs, maxtasksperchild=1) as p, out.open("w") as fh:
        for k, res in enumerate(p.imap_unordered(fn, its), 1):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
            print(f"{time.strftime('%T')} {k}/{len(its)} {res['run']} {'ERROR ' + res['error'] if 'error' in res else res.get('wall_s')}",
                  flush=True)


def q(xs, p):
    return float(np.percentile(xs, p)) if xs else float("nan")


def report():
    R = [json.loads(x) for x in (ROOT / "replay.jsonl").read_text().splitlines() if x.strip()]
    bad = [r for r in R if "error" in r]
    R = [r for r in R if "error" not in r]
    sets = {}
    for r in R:
        sets.setdefault(group_of(r["set"], r["clients"]), []).append(r)
    L = ["# Grouping v2 on the recorded simulation runs (cost items 4-6)", "",
         "Measured by R/simgv.py on the paper's simulation event lists (frozen detector), rebuilt with corr.sim_build "
         "unchanged. Times are wall clock, single process; see the load note below.", ""]
    if bad:
        L += [f"Runs with errors (left out): {', '.join(r['run'] for r in bad)}", ""]
    L += ["## Item 4: live blocks and time per event", "",
          "Value at event k of each run; p50 / max over the runs that reach event k. 'end' is each run's last event. "
          "True leaves: p50 / max over the runs.", "",
          "| clients | runs | true leaves | point | runs reaching | blocks p50 / max | reader ms p50 / max | merge ms p50 / max |",
          "|---|---|---|---|---|---|---|---|"]
    for g in ("100", "300", "1000"):
        rs = sets.get(g, [])
        if not rs:
            continue
        lv = [r["leaves"] for r in rs]
        for k in list(CHECK) + ["end"]:
            pts = [r["per_event"][-1] if k == "end" else r["per_event"][k - 1] for r in rs if k == "end" or r["events"] >= k]
            if not pts:
                L.append(f"| {g} | {len(rs)} | {int(np.median(lv))} / {max(lv)} | {k} | 0 | - | - | - |")
                continue
            f = lambda key: f"{q([p[key] for p in pts], 50):.3g} / {max(p[key] for p in pts):.3g}"  # noqa: E731
            L.append(f"| {g} | {len(rs)} | {int(np.median(lv))} / {max(lv)} | {k} | {len(pts)} | {f('blocks')} | "
                     f"{f('reader_ms')} | {f('merge_ms')} |")
    L += ["", "## Item 5: mark errors per event, as the grouping sees them", "",
          "Per event: false alarm share = marked clients outside the congested link / observed clients outside it; "
          "miss share = unmarked clients of the congested link / its observed clients (events with a congested link "
          "only). Clients n/a in the event are left out. p50 / p90 over all events of the set (pooled), and the "
          "pooled share (sum / sum).", "",
          "| clients | runs | events | FA share p50 / p90 per event | FA pooled | events with a congested link | "
          "miss share p50 / p90 per event | miss pooled |", "|---|---|---|---|---|---|---|---|"]
    for g in ("100", "300", "1000"):
        rs = sets.get(g, [])
        if not rs:
            continue
        P = [p for r in rs for p in r["per_event"]]
        fa = [p["fa"] / p["non"] for p in P if p["non"]]
        mi = [p["miss"] / p["cong"] for p in P if p["cong"]]
        L.append(f"| {g} | {len(rs)} | {len(P)} | {q(fa, 50):.4f} / {q(fa, 90):.4f} | "
                 f"{sum(p['fa'] for p in P) / max(1, sum(p['non'] for p in P)):.4f} | {len(mi)} | "
                 f"{q(mi, 50):.4f} / {q(mi, 90):.4f} | {sum(p['miss'] for p in P) / max(1, sum(p['cong'] for p in P)):.4f} |")
    L += ["", "## Item 6: block sizes at the end of the 1000-client runs", "",
          "| run | clients | true leaves | events | blocks | 1 client | 2 clients | 3-9 | 10-99 | >= 100 | largest |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(sets.get("1000", []), key=lambda r: r["run"]):
        s = r["end_block_sizes"]
        c = lambda lo, hi: sum(1 for x in s if lo <= x <= hi)  # noqa: E731
        L.append(f"| {r['run']} | {r['clients']} | {r['leaves']} | {r['events']} | {len(s)} | {c(1, 1)} | {c(2, 2)} | "
                 f"{c(3, 9)} | {c(10, 99)} | {c(100, 10 ** 9)} | {max(s)} |")
    (HERE / "simgv.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    ROOT.mkdir(parents=True, exist_ok=True)
    if a[0] == "build":
        its = sims()
        if "--only" in a:
            keep = set(a[a.index("--only") + 1].split(","))
            its = [i for i in its if i[1] in keep]
        out = ROOT / ("build-test.jsonl" if "--only" in a else "build.jsonl")
        print(f"{len(its)} simulation event lists", flush=True)
        pool_write(build_one, its, jobs, out)
        orig = original_counts()
        for x in out.read_text().splitlines():
            m = json.loads(x)
            if "error" in m:
                continue
            o = orig.get(m["run"])
            now = (m["counts"], m["events"])
            print(f"check {m['run']}: " + ("same as the original build" if o == now else f"DIFFERS: now {now}, was {o}"))
    elif a[0] == "replay":
        src = ROOT / ("build-test.jsonl" if "--test" in a else "build.jsonl")
        its = [json.loads(x) for x in src.read_text().splitlines() if x.strip() and '"error"' not in x]
        pool_write(replay_w, its, jobs, ROOT / ("replay-test.jsonl" if "--test" in a else "replay.jsonl"))
    elif a[0] == "report":
        report()
