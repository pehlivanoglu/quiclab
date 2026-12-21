#!/usr/bin/env python3
"""Cost of grouping with S (grouping_v2s, the adopted implementation) on the recorded simulation runs, frozen beside it
(task 2026-12-01, item 3). Event lists: the paper's simulation lists (analysis-cache simgv/cache, frozen detector):
100 clients (16 runs), the dense set C2 L10 300 (4 runs), 1000 clients (14 runs).

Per run and variant, one fresh process, single core, runs one after the other: GroupingV2(S).add event by event.
Per event: refinement ms (GroupingV2.t_split), merge ms (GroupingV2.t_merge: count update, bounds, groups), stored
pairs. At the end: peak RSS of the process, deep size of the reader and of the merge state (sys.getsizeof, shared
objects once; R/cost.py deep). Machine load is logged before and after every run (load average, MemAvailable,
running FlowBot train.py processes, .batch-slot entries).

    scost.py run     -> ROOT/scost/runs.jsonl
    scost.py report  -> R/scost.md
"""
import json
import os
import pickle
import resource
import subprocess
import sys
import time
from multiprocessing import Pool
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
Q = P1.parents[1]
sys.path[:0] = [str(HERE), str(P1)]
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
ROOT = CR / "scost"


def items():
    out = []
    for x in open(CR / "simgv" / "build.jsonl"):
        m = json.loads(x)
        if "error" in m:
            continue
        d = pickle.loads(Path(m["cache"]).read_bytes())
        n = len(d["clients"])
        g = "1000" if n >= 1000 else "300 dense" if (n == 300 and "-L10-" in m["run"]) else "100" if n == 100 else None
        if g:
            out.append({"group": g, "run": m["run"], "cache": m["cache"]})
    return out


def load():
    la = os.getloadavg()[0]
    av = next(int(x.split()[1]) // 1024 for x in open("/proc/meminfo") if x.startswith("MemAvailable"))
    fb = subprocess.run(["pgrep", "-fc", "flowbot/.venv-gpu/bin/python -I train.py"], capture_output=True, text=True).stdout.strip()
    slot = (Q / ".batch-slot").read_text().strip().splitlines() if (Q / ".batch-slot").exists() else []
    return {"t": time.strftime("%F %T"), "load1": la, "mem_avail_mb": av, "flowbot_procs": int(fb or 0),
            "batch_slot": [s[:160] for s in slot]}


def one(arg):
    variant, it = arg
    import grouping_v2 as V2
    import grouping_v2s as V2S
    import cost
    d = pickle.loads(Path(it["cache"]).read_bytes())
    G = (V2S.GroupingV2S if variant == "S" else V2.GroupingV2)(d["clients"])
    before = load()
    rd, mg, pairs = [], [], []
    for ins, outs, na in d["marks"]:
        a, b = G.t_split, G.t_merge
        G.add(ins, outs, na)
        rd.append(1000 * (G.t_split - a))
        mg.append(1000 * (G.t_merge - b))
        pairs.append(sum(len(v) for v in G.M.adj.values()) // 2)
    return {"variant": variant, **it, "clients": len(d["clients"]), "events": len(d["marks"]),
            "blocks_end": sum(1 for g in G.R.block.values() if g), "refine_ms": rd, "merge_ms": mg, "pairs": pairs,
            "pairs_nz_end": len(G.M.nz), "reader_bytes": cost.deep(G.R, set()), "merge_bytes": cost.deep(G.M, set()),
            "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, "load_before": before, "load_after": load()}


def one_w(arg):
    try:
        return one(arg)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": arg[1]["run"], "variant": arg[0], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def report():
    R = [json.loads(x) for x in open(ROOT / "runs.jsonl")]
    bad = [r for r in R if "error" in r]
    R = [r for r in R if "error" not in r]
    q = lambda v, p: float(np.percentile(v, p)) if v else float("nan")  # noqa: E731
    L = ["# Grouping cost with S (grouping_v2s) on the recorded simulation runs, frozen beside it", "",
         "Source: R/scost.py; raw results analysis-cache/paper-v1-2026-11-27/scost/runs.jsonl. One fresh process per run "
         "and variant, single core, runs one after the other. Event lists: the paper's simulation lists (frozen detector). "
         "Refinement = the reader (GroupingV2.t_split); merge = count update + bounds + groups (GroupingV2.t_merge). "
         "p50 / p99 over all events of the set (pooled); max = largest single event. Output of S = frozen output "
         "(R/s_check.py: identical on every run).", ""]
    if bad:
        L += ["Errors: " + ", ".join(f"{r['variant']} {r['run']}" for r in bad), ""]
    L += ["| clients | runs | variant | events | refinement ms p50 / p99 / max | merge ms p50 / p99 / max | "
          "stored pairs end p50 / max | pairs with n_AB > 0 end p50 / max | blocks end p50 / max | reader state MB max | "
          "merge state MB max | peak RSS MB max |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in ("100", "300 dense", "1000"):
        for v in ("frozen", "S"):
            rs = [r for r in R if r["group"] == g and r["variant"] == v]
            if not rs:
                continue
            rd = [x for r in rs for x in r["refine_ms"]]
            mg = [x for r in rs for x in r["merge_ms"]]
            pe = [r["pairs"][-1] for r in rs if r["pairs"]]
            nz = [r["pairs_nz_end"] for r in rs]
            be = [r["blocks_end"] for r in rs]
            L.append(f"| {g} | {len(rs)} | {v} | {sum(r['events'] for r in rs)} | {q(rd, 50):.3f} / {q(rd, 99):.3f} / {max(rd):.2f} | "
                     f"{q(mg, 50):.3f} / {q(mg, 99):.3f} / {max(mg):.2f} | {int(np.median(pe))} / {max(pe)} | "
                     f"{int(np.median(nz))} / {max(nz)} | {int(np.median(be))} / {max(be)} | "
                     f"{max(r['reader_bytes'] for r in rs) / 1e6:.2f} | {max(r['merge_bytes'] for r in rs) / 1e6:.2f} | "
                     f"{max(r['peak_rss_mb'] for r in rs):.0f} |")
    lb = [r["load_before"] for r in R] + [r["load_after"] for r in R]
    t0, t1 = min(x["t"] for x in lb), max(x["t"] for x in lb)
    L += ["", f"## Machine load during the measurement ({t0} to {t1})", "",
          f"- load average (1 min): {min(x['load1'] for x in lb):.1f} to {max(x['load1'] for x in lb):.1f} (24 cores);",
          f"- available memory: {min(x['mem_avail_mb'] for x in lb) / 1024:.0f} to {max(x['mem_avail_mb'] for x in lb) / 1024:.0f} GB;",
          f"- FlowBot train.py processes running: {sorted({x['flowbot_procs'] for x in lb})};",
          "- guarded batches (.batch-slot): " + "; ".join(sorted({s for x in lb for s in x["batch_slot"]})) + ".",
          "", "Times are wall clock under that load; nothing reserved."]
    (HERE / "scost.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    ROOT.mkdir(parents=True, exist_ok=True)
    if a[0] == "run":
        its = [(v, it) for it in items() for v in ("frozen", "S")]
        print(len(its), "runs x variants", flush=True)
        with Pool(1, maxtasksperchild=1) as p, (ROOT / "runs.jsonl").open("w") as fh:
            for k, r in enumerate(p.imap(one_w, its), 1):
                fh.write(json.dumps(r) + "\n")
                fh.flush()
                print(time.strftime("%T"), k, r["variant"], r["run"], r.get("error", ""), flush=True)
    elif a[0] == "report":
        report()
