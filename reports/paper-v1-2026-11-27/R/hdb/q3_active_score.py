"""Rescore cached Q3-current partitions at every event with an active target."""
from collections import Counter, defaultdict
from itertools import chain
import json
import pickle
from pathlib import Path

import hdbq as Q
import hdb as H
import hayes_score
from q3_current import OUT, items, KINDS


def pairs(n):
    return n * (n - 1) // 2


def measure(targets, labels):
    active = set(chain.from_iterable(targets))
    groups = defaultdict(set)
    for client, label in labels.items():
        if label >= 0:
            groups[label].add(client)
    predicted = {frozenset(g) for g in groups.values() if len(g) >= 2}
    hits = sum(frozenset(t) in predicted for t in targets)
    tp = 0
    for t in targets:
        counts = Counter(labels.get(c, -1) for c in t)
        tp += sum(pairs(n) for k, n in counts.items() if k >= 0)
    return Counter(events=1, groups=len(targets), hits=hits, complete=int(hits == len(targets)),
                   tp=tp, actual=sum(pairs(len(t)) for t in targets),
                   predicted=sum(pairs(len(g)) - pairs(len(g - active)) for g in predicted),
                   empty=int(not predicted))


def run(kind, it, single=False):
    name = it["run"]
    if "-L7-" in name:
        d = pickle.loads(Path(it["cache"]).read_bytes())
        truth, _ = hayes_score.truth(Path(it["path"]), d["events"])
        targets = [[s] if link else [] for link, s in truth]
        title = "Hayes"
    else:
        d, own = H.own_of(it, kind)
        targets = [[d["leaves"][n] for n in ns] for ns in own]
        title = {"emu": "Emulation G", "lit": "FlowBot", "sim": "Simulation"}[kind]
    dest = Q.QD / "current-single" if single else OUT
    parts = json.loads((dest / "parts" / kind / f"{name}.json").read_text())["parts"]["q3_current"]
    for ts, labels, marks in zip(targets, parts, d["marks"], strict=True):
        assert set(labels) == set(marks[0]), name
        if ts:
            assert sum(map(len, ts)) == len(set(chain.from_iterable(ts)))
            event = measure(ts, labels)
            if len(ts) == 1 and set(labels) == set(ts[0]):
                event.update(perfect=1, recovered=event["hits"], no_cluster=event["empty"])
            yield title, event


def main(single=False):
    totals = defaultdict(Counter)
    for kind in KINDS:
        for it in items(kind):
            for title, event in run(kind, it, single):
                totals[title, "all"].update(event)
                totals[title, "one" if event["groups"] == 1 else "multiple"].update(event)
    lines = ["# Current-alarm Q3 scored on active groups", "",
             "Targets are the existing plan-based own sets at event start (cached own sets for simulation, "
             "stimulated link for Hayes). Events without targets are skipped. Each target counts once per event. "
             "Exact requires the full predicted cluster to equal the target. Missing or noise clients cannot "
             "complete a group. Unrelated clusters are ignored. Event exact requires all targets to match. "
             "Pair F1 pools pairs with at least one active endpoint. No configuration weighting.", "",
             "| Dataset | Active groups per event | Groups matched | Group exact | Events complete | Event exact | Pair F1 | Events without clusters |",
             "|---|---|---|---|---|---|---|---|"]
    for (title, subset), r in totals.items():
        h, g, c, e = (r[k] for k in ("hits", "groups", "complete", "events"))
        f1 = 2*r["tp"] / (r["actual"] + r["predicted"])
        lines.append(f"| {title} | {subset} | {h}/{g} | {h/g:.2%} | {c}/{e} | {c/e:.2%} | {f1:.3f} | {r['empty']} |")
    lines += ["", f"allow_single_cluster = {single}", "",
              "One active group and the detector selected exactly its members.", "",
              "| Dataset | Events | Exact | No cluster |", "|---|---|---|---|"]
    for (title, subset), r in totals.items():
        if subset == "one":
            lines.append(f"| {title} | {r['perfect']} | {r['recovered']} | {r['no_cluster']} |")
    text = "\n".join(lines) + "\n"
    (Q.HERE / ("q3-active-single.md" if single else "q3-active-score.md")).write_text(text)
    print(text)


if __name__ == "__main__":
    import sys
    main("--single" in sys.argv)
