"""Run 'part' in hdb venv, then 'score' and 'report' in quiclab venv."""
import json
import pickle
import sys
from functools import partial
from multiprocessing import Pool
from pathlib import Path

import hdbq as Q

OUT = Q.QD / "current"
KINDS = ("emu", "lit", "sim")


def items(kind):
    return Q.jl(Q.A / f"items-{kind}.jsonl")


def fit(arg, single=False):
    result = Q.part_one(arg, current_only=True, allow_single=single)
    if "error" in result:
        raise RuntimeError(result)
    return result


def part(single=False):
    dest = Q.QD / "current-single" if single else OUT
    for kind in KINDS:
        (dest / "parts" / kind).mkdir(exist_ok=True, parents=True)
        with Pool(4) as pool:
            results = pool.map(partial(fit, single=single), [(kind, it) for it in items(kind)])
        print(kind, len(results), max(r["peak_rss_mb"] for r in results), flush=True)


def score_one(arg):
    import hdb as H
    kind, it = arg
    run = it["run"]
    data = json.loads((OUT / "parts" / kind / f"{run}.json").read_text())
    parts = data["parts"]["q3_current"]
    hayes = "-L7-" in run
    if hayes:
        d = pickle.loads(Path(it["cache"]).read_bytes())
    else:
        d, own = H.own_of(it, kind)
    assert data["clients"] == list(d["clients"])
    assert len(parts) == len(d["events"]) == len(d["marks"])
    for labels, (ins, _, _) in zip(parts, d["marks"]):
        assert set(labels) == set(ins), run
    stats = dict(events=len(parts), small=sum(len(p) < 4 for p in parts),
                 empty=sum(all(l < 0 for l in p.values()) for p in parts))
    if hayes:
        import hayes_score
        groups = [[{c for c, l in p.items() if l == label} for label in set(p.values()) if label >= 0]
                  for p in parts]
        result = hayes_score.score_partitions(it, d, {"current": groups})
        return {**result, **stats}
    methods = H.score_parts(d, own, {"current": parts})
    return dict(run=run, methods=methods, **stats)


def score():
    import hdb as H
    with Pool(4) as pool:
        for kind in KINDS:
            rows = pool.map(score_one, [(kind, it) for it in items(kind)])
            (OUT / f"rows-{kind}.jsonl").write_text("".join(H.dump(r) + "\n" for r in rows))
            print(kind, len(rows), flush=True)


def report():
    from statistics import mean
    sys.path.insert(0, str(Q.HERE.parent))
    import gco_report as G
    text = ["# Q3 restricted to current alarms", "",
            "Only clients marked 1 in this event enter the fit. Historical Q3 distances, Q0 = 2 ms, "
            "min_cluster_size = 2 and allow_single_cluster = False are unchanged. No clusters carry over. "
            "Excluded clients and noise are unplaced. The scorer still evaluates all clients.",
            "Scores are configuration means at each leaf's last own event. Event counts are pooled. "
            "Simulation uses the older frozen detector. Hayes uses run means over stimulus events.", ""]
    for kind, title in zip(KINDS, ["Emulation G", "FlowBot scenarios", "Simulation"]):
        scores = Q.jl(OUT / f"rows-{kind}.jsonl")
        baseline = {r["run"]: r for r in Q.jl(Q.QD / f"rows-{kind}.jsonl")}
        base = Q.jl(Q.A / "lit/rows-emu.jsonl") if kind == "lit" else Q.rows_all(kind)
        leaves = {r["run"]: r["leaves"] for r in base}
        rows = [r for r in scores if "-L7-" not in r["run"]]
        for r in rows:
            r["methods"]["q3"] = baseline[r["run"]]["methods"]["hdb_q3"]
            r["leaves"] = leaves[r["run"]]
        blocks = [(title, rows)]
        if kind == "lit":
            sets = {it["run"]: it["set"] for it in items(kind)}
            blocks.extend((s, [r for r in rows if sets[r["run"]] == s])
                          for s in sorted({sets[r["run"]] for r in rows}))
        for name, group in blocks:
            events, small, empty = [sum(r[key] for r in group) for key in ("events","small","empty")]
            text += [f"## {name} ({len(group)} runs)", "",
                     f"Of {events} events, {small} had fewer than four alarms. "
                     f"The restricted fit returned no cluster in {empty} events ({empty/events:.1%}).", "",
                     "| Method | Configs | F1 | ARI | Exact | Exact after first own event |",
                     "|---|---|---|---|---|---|"]
            for method in ("q3", "current"):
                p = G.grp(group, method)
                values = [G.f3(G.mean_of(p, k)[0]) for k in ("F1","ARI","exact","ex1")]
                text.append(f"| {method} | {len(p)} | " + " | ".join(values) + " |")
            text.append("")
        if kind == "lit":
            old = Q.jl(Q.A / "lit/hayes-scores.jsonl")
            new = [r for r in scores if "-L7-" in r["run"]]
            assert {r["run"] for r in old} == {r["run"] for r in new}
            text += ["## Hayes simulation topology (6 runs)", "",
                     "| Method | Recall | Specificity | F1 | Exact set held |", "|---|---|---|---|---|"]
            for rows_, m in [(old,"hdb_q3"), (new,"current")]:
                vals = [mean(r[m]["stim"][k] for r in rows_) for k in ("recall","specificity","F1")]
                vals.append(mean(r[m]["set_held"] for r in rows_))
                text.append(f"| {m} | " + " | ".join(f"{x:.3f}" for x in vals) + " |")
            text.append("")
    (Q.HERE / "q3-current.md").write_text("\n".join(text))
    print("\n".join(text))


if __name__ == "__main__":
    {"part-single": partial(part, single=True), "part": part, "score": score, "report": report}[sys.argv[1]]()
