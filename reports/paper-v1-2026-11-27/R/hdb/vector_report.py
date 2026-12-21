"""Summarize timing logs and check V8 consistency against full NSTD-9."""
from collections import defaultdict
import csv
import json
import numpy as np
import pickle
from vectors import OUT,ROOT,Q,inventory,KEYS
from scale_data import OUT as SCALE


def benchmark(lines):
    table={}
    for p in OUT.glob("bench-*.json"):
        n,k,status,elapsed,feat,edges,rss=json.loads(p.read_text())
        table[n,k]=(status,elapsed,feat,edges,rss)
    assert len(table)==63
    with (Q.HERE/"vectors-bench.csv").open("w",newline="") as f:
        w=csv.writer(f)
        w.writerow(["clients","method","status","seconds_or_limit","dense_feature_cpu_s","unique_candidate_edges","peak_process_MiB"])
        for (n,k),row in sorted(table.items()):
            w.writerow([n,f"V{k}",*row])
    lines.extend(["# Feature vector scaling","",
                  "## Synthetic scale probe","",
                  "One timed fifth event with 20 ticks, after four prior events. Each cell uses a fresh process pinned to a single logical CPU, with one numerical thread. "
                  "The table shows CPU seconds per event. Other tasks were active, including on sibling hardware threads. "
                  "A limit means the 30 CPU second budget expired. Peak process RSS includes Python and loaded libraries and is reported only for completed cells. "
                  "See [protocol](vectors-spec.md) and [raw cells](vectors-bench.csv).","",
                  "| Method | 1k (s) | 10k (s) | 100k (s) | Peak MiB 1k / 10k / 100k |","|---|---|---|---|---|"])
    for k in range(1,22):
        data=[table[n,k] for n in (1000,10000,100000)]
        vals=[f"{s:.4f}" if status=="ok" else "limit" for status,s,*_ in data]
        mem=[f"{row[-1]:.0f}" if row[-1] else "—" for row in data]
        lines.append(f"| V{k} | "+" | ".join(vals)+" | "+" / ".join(mem)+" |")


def replay(lines):
    data=defaultdict(list)
    changes=defaultdict(lambda:[0,0])
    for kind,it in inventory():
        name=it["run"]
        ref=pickle.loads((SCALE/(name+".fit.pkl")).read_bytes())["NSTD-9"]
        n=ref.shape[1]
        for suffix in ("dense","sparse","extra"):
            labels,costs=pickle.loads((OUT/(name+"."+suffix)).read_bytes())
            for e,k,eligible,dim,*ts in costs:
                if eligible==n:
                    data[n,k].append((dim,*ts))
            if suffix=="sparse":
                for x,y in zip(ref,labels[8]):
                    def canonical(row):
                        d={}
                        return [d.setdefault(v,len(d)) if v>=0 else v for v in row.tolist()]
                    changes[n][0]+=int(canonical(x)!=canonical(y))
                    changes[n][1]+=1
    lines.extend(["","## Real traces, all clients eligible","",
                  "Means over events with all clients eligible. Timings here are wall milliseconds under parallel replay, one numerical thread per worker. "
                  "Prep includes interpolation from cached ticks and feature construction. Sparse prep includes candidate search, and edge time covers exact distances on the retained pairs. "
                  "Fit includes sparse graph assembly. The last column counts unique undirected edges explicitly evaluated by the candidate methods. "
                  "Dense Euclidean methods delegate comparisons to sklearn. Their internal distance counts are not instrumented.",""])
    with (Q.HERE/"vectors-time.csv").open("w",newline="") as f:
        w=csv.writer(f)
        w.writerow(["clients","method","events","feature_and_search_ms","edge_ms","fit_ms","total_ms","p95_ms","candidate_pairs"])
        for n in sorted(changes,reverse=True):
            diff,count=changes[n]
            lines.extend([f"### {n} clients","",f"V8 partitions differ from NSTD-9 in {diff}/{count} events, including partial eligibility and ignoring label numbering.","",
                          "| Method | Events | Prep | Edges | Fit | Total | P95 | Explicit pairs |","|---|---|---|---|---|---|---|---|"])
            for k in range(1,22):
                rows=np.array(data[n,k])
                if not len(rows):
                    continue
                sparse=k in (8,19,20,21)
                prep=rows[:,1]+(rows[:,2] if sparse else 0)
                edges=rows[:,3] if sparse else np.zeros_like(prep)
                fit=rows[:,-1]
                total=prep+edges+fit
                times=np.array([prep.mean(),edges.mean(),fit.mean(),total.mean(),np.percentile(total,95)])*1000
                pairs=rows[:,0].mean() if sparse else None
                w.writerow([n,f"V{k}",len(rows),*times,pairs])
                v=[f"{x:.3f}" for x in times]
                if not sparse:
                    v[1]="—"
                lines.append(f"| V{k} | {len(rows)} | "+" | ".join(v)+" | "+(f"{pairs:.0f}" if sparse else "—")+" |")
            lines.append("")


if __name__=="__main__":
    lines=[]
    benchmark(lines)
    with (Q.HERE/"vectors-repeat.csv").open() as f:
        repeats=list(csv.DictReader(f))
    lines.extend(["","## Matched-load repeats at 100k","",
                  "Repeat the same synthetic input three times with one process per method and four methods in parallel. "
                  "Rotate the processes across CPUs 0, 2, 4 and 6 between repetitions, after the original batch. "
                  "The first probe had variable contention and V21 was added separately. Compare these [repeat trials](vectors-repeat.csv) for the four graph methods.","",
                  "| Method | Mean CPU s | Min s | Max s | Mean peak MiB | Edges |","|---|---|---|---|---|---|"])
    for k in (8,19,20,21):
        r=[x for x in repeats if int(x["method"])==k]
        assert len(r)==3 and all(x["status"]=="ok" for x in r)
        v=[float(x["seconds"]) for x in r]
        mem=np.mean([float(x["peak_mib"]) for x in r])
        lines.append(f"| V{k} | {np.mean(v):.3f} | {min(v):.3f} | {max(v):.3f} | {mem:.1f} | {r[0]['edges']} |")
    replay(lines)
    (Q.HERE/"vectors-time.md").write_text("\n".join(lines))
