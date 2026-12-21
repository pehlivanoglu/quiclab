#!/usr/bin/env python3
"""Check (rerun at any time): grouping_v2s.GroupingV2S against the frozen grouping_v2.GroupingV2 after every event on
all recorded event lists (184 emulation grouping runs from analysis-cache s2b/cache-n6; 14 simulation runs with 1000
clients and the dense set C2 L10 300 from analysis-cache simgv/cache; list as R/mcost.py items()). Compared per
event: the reported groups and the placed clients. Read only; prints "identical on x of y runs" and writes
ROOT/s_check.jsonl (per run: events, events that differ, first such event, largest pair-score change at the end).

    s_check.py [--jobs J]
"""
import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")


def canon(res):
    groups, placed = res
    return sorted(sorted(g) for g in groups), sorted(placed)


def one(it):
    try:
        import grouping_v2 as V2
        import grouping_v2s as V2S
        d = pickle.loads(Path(it["cache"]).read_bytes())
        F, S = V2.GroupingV2(d["clients"]), V2S.GroupingV2S(d["clients"])
        diff = []
        for e, (ins, outs, na) in enumerate(d["marks"]):
            if canon(F.add(ins, outs, na)) != canon(S.add(ins, outs, na)):
                diff.append(e + 1)
        sf, ss = F.M.scores(F.R), S.M.scores(S.R)
        dmax = max([max(abs(a - b) for a, b in zip(sf[k][:2], ss[k][:2])) for k in sf if k in ss] + [0.0])
        missing = len(set(sf) ^ set(ss))
        return {"run": it["run"], "src": it["src"], "events": len(d["marks"]), "events_differ": len(diff),
                "first": diff[0] if diff else None, "max_score_change_end": dmax, "scored_pairs_differ": missing,
                "pairs_frozen": sum(len(v) for v in F.M.adj.values()) // 2,
                "pairs_S": sum(len(v) for v in S.M.adj.values()) // 2}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


if __name__ == "__main__":
    import mcost
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = mcost.items()
    with Pool(jobs, maxtasksperchild=8) as p:
        R = list(p.imap_unordered(one, its))
    (ROOT / "s_check.jsonl").write_text("".join(json.dumps(r) + "\n" for r in R))
    bad = [r for r in R if "error" in r]
    ok = [r for r in R if "error" not in r]
    same = [r for r in ok if r["events_differ"] == 0 and r["scored_pairs_differ"] == 0 and r["max_score_change_end"] == 0]
    print(f"identical on {len(same)} of {len(R)} runs (errors: {len(bad)}); events compared: {sum(r['events'] for r in ok)}; "
          f"stored pairs at the end, frozen {sum(r['pairs_frozen'] for r in ok)} / S {sum(r['pairs_S'] for r in ok)}")
    for r in ok:
        if r not in same:
            print(f"  differs: {r['run']}: {r['events_differ']} events, first {r['first']}, score change {r['max_score_change_end']:.3g}")
    for r in bad:
        print(f"  error: {r['run']}: {r['error']}")
