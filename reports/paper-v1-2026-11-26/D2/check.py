#!/usr/bin/env python3
"""D2 check (user note 2026-11-26 18:25): every stage C run read as written (old form: carried t_onset kept) and with
its episodes cleaned in memory by the simulation's own rule (simlab/frozen.drop_carried_onsets = the new writer's form)
must give the same events under correction (a) and (a)+(b): corr.sim_build rows (duplicates, repeats, stats, split,
counts) and the pickled events / marks / own compared. Nothing is written into a run folder; pickles go to a temp dir."""
import json, sys, glob, pickle, tempfile
from multiprocessing import Pool
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "reports/npr-2026-11-17/incr/nprc"), str(ROOT / "simulation/simlab")]


def one(rd):
    import corr as X
    import sim_groups as SG
    from frozen import drop_carried_onsets
    orig = SG.read_text

    def cleaned(p):
        s = orig(p)
        if "episodes-v2-owd.json" in str(p):
            E = {k: [tuple(x) for x in v] for k, v in json.loads(s).items()}
            return json.dumps({k: [list(x) for x in v] for k, v in drop_carried_onsets(E)[0].items()})
        return s
    with tempfile.TemporaryDirectory() as t:
        X.CACHE = Path(t) / "old"
        A = X.sim_build(rd)
        X.CACHE = Path(t) / "new"
        SG.read_text = cleaned
        try:
            B = X.sim_build(rd)
        finally:
            SG.read_text = orig
        rows = all({k: v for k, v in x.items() if k != "cache"} == {k: v for k, v in y.items() if k != "cache"} for x, y in zip(A, B))
        pk = all(pickle.loads(Path(x["cache"]).read_bytes()) == pickle.loads(Path(y["cache"]).read_bytes()) for x, y in zip(A, B))
    E = {k: [tuple(x) for x in v] for k, v in json.loads(SG.read_text(Path(rd) / "sim" / "episodes-v2-owd.json")).items()}
    return {"run": Path(rd).name, "carried": drop_carried_onsets(E)[1], "rows_equal": rows, "events_equal": pk}


if __name__ == "__main__":
    runs = sorted({str(Path(p).parent.parent) for p in glob.glob(str(ROOT / "simulation/runs/stageC-quic/*/*/sim/episodes-v2-owd.json*"))})
    with Pool(4) as p:
        R = p.map(one, runs)
    out = Path(__file__).with_name("check.jsonl")
    out.write_text("".join(json.dumps(r) + "\n" for r in R))
    print(len(R), "runs; carried onsets", sum(r["carried"] for r in R), "; rows equal", sum(r["rows_equal"] for r in R),
          "; events equal", sum(r["events_equal"] for r in R))
    print([r["run"] for r in R if not (r["rows_equal"] and r["events_equal"])])
