#!/usr/bin/env python3
"""Detector cost measured directly on the 1000-client run (user 2026-11-23 item 3). Read-only: the simulation
session's tick cache (/home/ubuntu/simcache-stageC, outside quiclab) and the run folder; nothing is written there.

    cost1000.py [--jobs N]   -> refine/vote4/cost1000.md (+ cost1000.json)

Per client: (1) tick building = shadow_v2_step1.ticks_for from the per-ACK sample dump, in memory, split into the
time spent parsing CSV files (pandas.read_csv of the dump and the sender log) and the rest (per-tick aggregation);
(2) CUSUM + alarm rule (shadow_v2_step3.run_cusum + step5.on_spans) on the cached tick file. CPU time
(process_time) per client, summed, divided by the run's 600 s = cores.
A live detector reads its ACKs as they arrive: it needs the per-tick aggregation (min OWD, bytes, losses per tick)
but no CSV parsing; the aggregation share is reported as the part of tick building a live detector needs (FLAG: an
upper bound, measured on the offline pandas code, a streaming implementation does O(1) work per ACK).
"""
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT / "simulation" / "simlab"), str(ROOT), str(ROOT / "scripts")]
RUN = ROOT / "simulation" / "runs" / "stageC-quic" / "quic-C3" / "sim-C-C3-uneven-n1000-pfifo-r1.a2"
CACHE = Path("/home/ubuntu/simcache-stageC") / "quic-C3" / RUN.name / "shadow-v2"
OUT = HERE / "refine" / "vote4"
# The run folder is compressed: topology / scenario / events are read from a decompressed copy outside quiclab
# (scratchpad), the per-client sender log is decompressed per client to a temporary file (decompression not timed)
TMP = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad/run1000") / RUN.name
_ctx = {}


def init():
    import pandas as pd
    import det_eval as d
    import frozen  # noqa: F401  (simlab: run adapter / paths as the simulation pipeline uses them)
    import shadow_v2_frozen as F
    import shadow_v2_step1 as s1
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    run = d.Run(TMP)
    fit = F.FROZEN["OWD"]
    s3.FLOORS.clear()
    s3.FLOORS.update(fit["floors"])
    s3.FIXED_STATS.clear()
    s3.FIXED_STATS.update(fit["stats"])
    orig = pd.read_csv
    acc = {"csv": 0.0}

    def timed(*a, **k):
        t = time.process_time()
        try:
            return orig(*a, **k)
        finally:
            acc["csv"] += time.process_time() - t
    s1.pd.read_csv = timed
    _ctx.update(run=run, s1=s1, s3=s3, s5=s5, F=F, fit=fit, acc=acc, T=s1.tick_s(run))


def one(s):
    if not _ctx:
        init()
    c = _ctx
    run, s1, s3, s5 = c["run"], c["s1"], c["s3"], c["s5"]
    rate = run.topology["subscribers"][s]["rate_kbps"] * 1000
    import os
    import subprocess
    import tempfile
    fd, sent = tempfile.mkstemp(suffix=".csv", dir=str(TMP))
    os.close(fd)
    subprocess.run(f"zstdcat {RUN / 'publishers' / 'pub' / (s + '-sent.csv.zst')} > {sent}", shell=True, check=True)
    run.sender_file = lambda sid, suffix: Path(sent)
    c["acc"]["csv"] = 0.0
    t = time.process_time()
    df = s1.ticks_for(run, s, CACHE / "v1-samples-owd", np.zeros(1, dtype=int), rate, c["T"])
    tick = time.process_time() - t
    csv = c["acc"]["csv"]
    t = time.process_time()
    r = s3.run_cusum(s3.load_flow(CACHE / "ticks-frozen-owd" / f"{s}.csv"), c["F"].LABEL["v2"] + " +hold gate:level+cap",
                     c["fit"]["g_ref"]["v2"], False)
    s5.on_spans(r, s3.THETA_ON)
    cus = time.process_time() - t
    os.unlink(sent)
    acks = float(df["acks"].sum()) if "acks" in df else None
    return s, tick, csv, cus, len(df), acks


def main(jobs):
    init()
    subs = [s for s in _ctx["run"].subs if (CACHE / "v1-samples-owd" / f"{s}.csv").exists()]
    t0 = time.time()
    with Pool(jobs, initializer=init) as p:
        res = list(p.imap_unordered(one, subs, chunksize=8))
    wall = 600.0
    tick = sum(r[1] for r in res)
    csv = sum(r[2] for r in res)
    cus = sum(r[3] for r in res)
    ticks = sum(r[4] for r in res)
    acks = sum(r[5] or 0 for r in res)
    T = _ctx["T"]
    cs = ticks * T
    L = ["# Detector cost on the 1000-client run, measured directly (user 2026-11-23 item 3)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n",
         f"Run {RUN.name}: {len(res)} clients, {cs:.0f} client-s, {acks:.0f} ACKs ({acks / cs:.1f} per client-second); "
         f"wall time of this measurement {time.time() - t0:.0f} s on {jobs} processes.\n",
         "| component | CPU s (all clients) | per client-second (ms) | per ACK (us) | cores for 1000 clients over 600 s |",
         "|---|---|---|---|---|"]
    for nm, v in (("tick building, total", tick), ("  of which CSV parsing (offline only)", csv),
                  ("  of which per-tick aggregation (needed live, upper bound)", tick - csv),
                  ("CUSUM + alarm rule", cus), ("detector total (offline)", tick + cus),
                  ("detector needed live (aggregation + CUSUM)", tick - csv + cus)):
        L.append(f"| {nm} | {v:.0f} | {1000 * v / cs:.3f} | {1e6 * v / acks if acks else float('nan'):.2f} | {v / wall:.3f} |")
    L.append("")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "cost1000.md").write_text("\n".join(L) + "\n")
    (OUT / "cost1000.json").write_text(json.dumps({"tick": tick, "csv": csv, "cusum": cus, "client_s": cs, "acks": acks}))
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 3)
