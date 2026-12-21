"""Summarize timings after nstd9_time.py finishes."""
import csv
import numpy as np
from scale_data import OUT, Q

rows=list(csv.DictReader((OUT/"nstd9-time.csv").open()))
lines=["# NSTD-9 single-core event timings","",
       "Intel Core i7-13700KF, logical CPU 2, one process and one thread. Each size had ten unmeasured warm-up events. "
       "Use the hdb environment with OMP_NUM_THREADS=1, OPENBLAS_NUM_THREADS=1 and MKL_NUM_THREADS=1, "
       "then run `taskset -c 2 python nstd9_time.py` and `python nstd9_time_report.py`. "
       "Raw measurements are in the analysis cache under hdb/extended/scale/nstd9-time.csv.","",
       "Timings are milliseconds per event, pooled over events. Prep converts and interpolates cached 33 ms tick minima. "
       "Pair time includes cumulative eligibility, marks, peaks, NSTD, history updates and combining the distances. "
       "Fit is sklearn HDBSCAN with a precomputed matrix, minimum cluster size 2 and single clusters disabled. "
       "Exclude the detector, ACK parsing, tick extraction, disk IO, initialization, validation and scoring. "
       "10 and 300 use fixed random subsets of 100 and 1000 clients (seed 42), keeping source event boundaries. "
       "Each full-size replay checks every assignment against the previous NSTD-9 results.",""]
for full in (True,False):
    lines.extend(["## All clients eligible" if full else "## All events including partial eligibility","",
                  "| Clients | Source | Runs | Events | Prep | Pair | Fit | Mean wall | Median wall | P95 wall | P99 wall | Mean CPU |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|"])
    for n in (10,100,300,1000):
        rr=[r for r in rows if int(r["n"])==n and (not full or int(r["eligible"])==n)]
        assert rr
        arr=lambda k:np.array([float(r[k]) for r in rr])
        total=arr("total")
        assert np.allclose(total,arr("prep")+arr("pair")+arr("fit"))
        v=[arr(k).mean() for k in ("prep","pair","fit","total")]+list(np.percentile(total,[50,95,99]))+[arr("cpu").mean()]
        lines.append(f"| {n} | {rr[0]['source']} | {len(set(r['run'] for r in rr))} | {len(rr)} | "+" | ".join(f"{x:.3f}" for x in v)+" |")
    lines.append("")
print("\n".join(lines[6:]))
assert len(rows)==6916
(Q.HERE/"nstd9-time.md").write_text("\n".join(lines)+"\n")
