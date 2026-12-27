"""Score the groups of a method against the grouping ground truth. The one scorer for every method and experiment.

    .venv/bin/python -m evaluation.scoring.grouping RUN [RUN ...] --methods hayes,flowmate --out DIR

Reads the answers in <RUN>/baselines/<method>.csv or <RUN>/grouping/<method>.csv (t_s = window start, window_s, client,
label; the same label in a window = one group). The truth is computed from the recording. Writes to DIR
  moments.csv   every stretch of time with the same truth and the same answer: both, and all measures
  groups.csv    every true group: found or not, after how long and at which answer
  runs.csv      the measures per run; sizes.csv the groups by size; summary.csv the mean over configurations, in total, per controller and queue type
Rules (docs/design/grouping.md):
  - at every moment the method's latest answer counts; an answer is known at the end of its window
  - only clients congested by the network at that moment are looked at, and only moments with at least two of them
  - exact: share of the true groups the method gives exactly
  - ari: adjusted Rand index; only while two or more links are congested
  - fb: precision, recall and F1 of FlowBot (Song et al. 2023, eq. 2-3); fbx: without the clients the method left alone
  - before the first answer every measure is 0
  - a true group is found when the method has it right for 1 s without a break, or until the group ends
  - bc: B-cubed (Bagga and Baldwin 1998): precision and recall of each client's group, mean over the clients. Large groups
    do not rule it as they rule the pair measures
  - sizes.csv: the true groups by their number of clients (the most at one moment)
  - means are over time, so a method that answers more often does not weigh more
  - moments with one congested link and with several are kept apart
"""
from __future__ import annotations

import argparse
import bisect
import csv
import random
import re
from collections import Counter
from pathlib import Path

import numpy as np

from evaluation.scoring.detector import queue_type
from evaluation.truth import cause as K
from evaluation.truth import common as C
from evaluation.truth import groups as T
from quiclab.config.scenario import load_scenario
from quiclab.config.schema import load_topology

ONE_GROUP, ALONE, RANDOM = "(all in one group)", "(all alone)", "(random groups)"
TRIVIAL = (ONE_GROUP, ALONE, RANDOM)
DRAWS = 20
STAYS_S = 1.0            # right for a few ms, while the first clients become congested, is chance
LINKS = ("one", "several")
SIZES = ((2, 5), (6, 20), (21, 60), (61, None))
MEASURES = ("exact", "ari", "fb_p", "fb_r", "fb_f1", "fbx_p", "fbx_r", "fbx_f1", "bc_p", "bc_r", "bc_f1", "groups_ratio")
MOMENT = ("run_id", "method", "t_start", "t_end", "links", "answer_no", "answer_at", "truth", "answer", *MEASURES)
GROUP = ("run_id", "method", "link", "t_start", "t_end", "clients", "size", "links", "found", "delay_s", "answers", "right_share")
RUN = ("run_id", "config", "cc", "queue", "method", "links", "scored_s", *MEASURES, "no_answer", "groups", "found", "right_share",
       "delay_median_s", "answers_median")
SUMMARY = ("group", "value", "links", "method", "configs", "scored_s", *MEASURES, "no_answer", "groups", "found", "right_share",
           "delay_median_s", "answers_median")
SIZE = ("size", "links", "method", "configs", "groups", "found", "right_share", "delay_median_s", "answers_median")


def clusters(label: dict) -> list[frozenset]:
    """{client: label} -> the groups"""
    out: dict = {}
    for client, x in label.items():
        out.setdefault(x, set()).add(client)
    return [frozenset(x) for x in out.values()]


def ari(truth: list[frozenset], answer: list[frozenset]) -> float:
    """Hubert and Arabie 1985: 1 = the same groups, 0 = as good as chance"""
    def pairs(n):
        return n * (n - 1) / 2
    together = sum(pairs(len(a & b)) for a in truth for b in answer)
    t, a = sum(pairs(len(x)) for x in truth), sum(pairs(len(x)) for x in answer)
    chance = t * a / pairs(sum(map(len, truth)))
    if (t + a) / 2 == chance:                            # both all alone, or both one group
        return 1.0
    return (together - chance) / ((t + a) / 2 - chance)


def flowbot(truth: list[frozenset], answer: list[frozenset]) -> tuple[float, float, float]:
    """Each group's clients that belong to its most common counterpart, over all clients"""
    n = sum(map(len, truth))
    if not n:
        return 0.0, 0.0, 0.0
    p = sum(max(len(x & y) for y in truth) for x in answer) / n
    r = sum(max(len(x & y) for y in answer) for x in truth) / n
    return p, r, 2 * p * r / (p + r)


def bcubed(truth: list[frozenset], answer: list[frozenset]) -> tuple[float, float, float]:
    """For every client: which share of its group in the answer belongs there, and which share of its true group is there"""
    n = sum(map(len, truth))
    both = [(len(a & b), len(a), len(b)) for a in truth for b in answer]
    p, r = sum(x * x / b for x, _, b in both) / n, sum(x * x / a for x, a, _ in both) / n
    return p, r, 2 * p * r / (p + r)


def measure(truth: dict[str, str], answer: dict[str, object] | None) -> dict:
    """truth: {client: link} of the scored clients; answer: {client: label} of the method, of any clients, or None"""
    several = len(set(truth.values())) > 1
    if answer is None:
        return {k: 0.0 for k in MEASURES} | {"ari": 0.0 if several else None}
    size = Counter(answer.values())
    mine = {c: ("label", answer[c]) if c in answer else ("none", c) for c in truth}
    grouped = [c for c in truth if c in answer and size[answer[c]] > 1]
    t, a = clusters(truth), clusters(mine)
    fb = flowbot(t, a)
    bc = bcubed(t, a)
    fbx = flowbot(clusters({c: truth[c] for c in grouped}), clusters({c: mine[c] for c in grouped}))
    return {"exact": len(set(t) & set(a)) / len(t), "ari": ari(t, a) if several else None, "fb_p": fb[0], "fb_r": fb[1], "fb_f1": fb[2],
            "fbx_p": fbx[0], "fbx_r": fbx[1], "fbx_f1": fbx[2],
            "bc_p": bc[0], "bc_r": bc[1], "bc_f1": bc[2], "groups_ratio": len(a) / len(t)}


def trivial(truth: dict[str, str], method: str) -> dict:
    """The measures of an answer that knows nothing. Random: groups of the true sizes, mean over DRAWS"""
    clients = sorted(truth)
    if method == ONE_GROUP:
        return measure(truth, dict.fromkeys(clients, 0))
    if method == ALONE:
        return measure(truth, dict(zip(clients, range(len(clients)))))
    rng, labels, draws = random.Random(1), [truth[c] for c in clients], []
    for _ in range(DRAWS):
        rng.shuffle(labels)
        draws.append(measure(truth, dict(zip(clients, labels))))
    return {k: None if draws[0][k] is None else float(np.mean([d[k] for d in draws])) for k in MEASURES}


def text(label: dict) -> str:
    return " | ".join(sorted(";".join(sorted(x)) for x in clusters(label)))


def moments(links: list[dict], answers: list[tuple[float, dict]], method: str) -> list[dict]:
    """links: the congested link of every client over time (groups.py); answers: (known at, {client: label}) in time order"""
    known = [t for t, _ in answers]
    span = [t for r in links for t in (r["t_start"], r["t_end"])]
    edges = sorted(set(span) | {t for t in known if span and min(span) < t < max(span)})
    out = []
    for a, b in zip(edges, edges[1:]):
        truth = {r["client_id"]: r["link"] for r in links if r["t_start"] <= a and r["t_end"] >= b}
        if len(truth) < 2:
            continue
        n = bisect.bisect_right(known, a)
        answer = answers[n - 1][1] if n else None
        if method in TRIVIAL:
            m, shown = trivial(truth, method), ""
        else:
            m, shown = measure(truth, answer), "" if answer is None else text({c: answer.get(c, ("none", c)) for c in truth})
        row = {"method": method, "t_start": a, "t_end": b, "links": LINKS[len(set(truth.values())) > 1], "answer_no": n or "",
               "answer_at": known[n - 1] if n else "", "truth": text(truth), "answer": shown, **m,
               "exact_links": {link for link in truth.values() if answer is not None and method not in TRIVIAL
                               and _is_exact(truth, answer, link)},
               "link_of": truth}
        last = out[-1] if out else None
        same = ("links", "answer_no", "truth", "exact_links", "link_of")
        if last and last["t_end"] == a and all(last[k] == row[k] for k in same):
            last["t_end"] = b
        else:
            out.append(row)
    return out


def _is_exact(truth: dict[str, str], answer: dict, link: str) -> bool:
    inside = {c for c, x in truth.items() if x == link}
    labels = {answer.get(c, ("none", c)) for c in inside}
    return len(labels) == 1 and not any(answer.get(c, ("none", c)) in labels for c in truth if c not in inside)


def true_groups(rows: list[dict], answers: list[tuple[float, dict]]) -> list[dict]:
    """Every time two or more clients were congested on the same link (pauses under 1 s belong to it): when the method had
    the group right first, and it stayed so for STAYS_S. answers: how many answers it gave after the group appeared, that one included; 0: an older one
    was right already"""
    pieces: dict[str, list[list[dict]]] = {}
    for r in rows:
        for link, n in Counter(r["link_of"].values()).items():
            if n < 2:
                continue
            old = pieces.setdefault(link, [])
            if old and r["t_start"] - old[-1][-1]["t_end"] < K.JOIN_S:
                old[-1].append(r)
            else:
                old.append([r])
    out = []
    for link, events in pieces.items():
        for e in events:
            t0, total = e[0]["t_start"], sum(r["t_end"] - r["t_start"] for r in e)
            right = [r for r in e if link in r["exact_links"]]
            start = _stays(e, link)
            several = sum(r["t_end"] - r["t_start"] for r in e if r["links"] == "several")
            out.append({"method": e[0]["method"], "link": link, "t_start": t0, "t_end": e[-1]["t_end"],
                        "clients": ";".join(sorted({c for r in e for c, x in r["link_of"].items() if x == link})),
                        "size": max(Counter(r["link_of"].values())[link] for r in e), "links": LINKS[bool(several >= total / 2)], "found": int(start is not None),
                        "delay_s": "" if start is None else start - t0,
                        "answers": "" if start is None else sum(t0 < t <= start for t, _ in answers),
                        "right_share": sum(r["t_end"] - r["t_start"] for r in right) / total})
    return sorted(out, key=lambda g: g["t_start"])


def _stays(rows: list[dict], link: str) -> float | None:
    """Start of the first stretch in which the link's group is right for STAYS_S, or until the last of its rows"""
    start, seconds = None, 0.0
    for r in rows:
        if link not in r["exact_links"]:
            start, seconds = None, 0.0
            continue
        start = r["t_start"] if start is None else start
        seconds += r["t_end"] - r["t_start"]
        if seconds >= STAYS_S:
            return float(start)
    return None if start is None else float(start)


def read_answers(run: Path, method: str) -> list[tuple[float, dict]]:
    files = [f for f in (run / x / f"{method}.csv" for x in ("baselines", "grouping")) if f.exists()]
    if len(files) != 1:
        raise FileNotFoundError(f"{run}: {len(files)} answer files of {method}")
    out: dict[float, dict] = {}
    with files[0].open() as f:
        for r in csv.DictReader(f):
            out.setdefault(round(float(r["t_s"]) + float(r["window_s"]), 6), {})[r["client"]] = r["label"]
    return sorted(out.items())


def _mean(rows: list[dict], key: str) -> float | str:
    """Over time"""
    x = [(r[key], r["t_end"] - r["t_start"]) for r in rows if r[key] is not None]
    total = sum(w for _, w in x)
    return sum(v * w for v, w in x) / total if total else ""


def score_run(run: Path, methods: list[str]) -> tuple[list[dict], list[dict], list[dict]]:
    """(moments, true groups, one row per method and number of links)"""
    run = Path(run)
    topo = load_topology(run / "topology.yaml")
    ccs = {p.cc_algo for p in topo.publishers.values()}
    base = {"run_id": run.name, "config": re.sub(r"-r\d+$", "", run.name), "cc": ccs.pop() if len(ccs) == 1 else "mix",
            "queue": queue_type(topo, load_scenario(run / "scenario.yaml", topo))}
    links, _ = T.compute(run)
    all_moments, all_groups, rows = [], [], []
    for method in (*methods, *TRIVIAL):
        answers = [] if method in TRIVIAL else read_answers(run, method)
        found = moments(links, answers, method)
        groups = [] if method in TRIVIAL else true_groups(found, answers)
        for n in LINKS:
            mine = [r for r in found if r["links"] == n]
            if not mine:
                continue
            seconds = sum(r["t_end"] - r["t_start"] for r in mine)
            g = [x for x in groups if x["links"] == n]
            none = "" if method in TRIVIAL else sum(r["t_end"] - r["t_start"] for r in mine if not r["answer_no"]) / seconds
            rows.append(base | {"method": method, "links": n, "scored_s": seconds, **{k: _mean(mine, k) for k in MEASURES}, "no_answer": none,
                                **_of_groups(g)})
        all_moments += [{"run_id": run.name, **r} for r in found]
        all_groups += [{"run_id": run.name, **g} for g in groups]
    return all_moments, all_groups, rows


def _of_groups(g: list[dict]) -> dict:
    right = [x for x in g if x["found"]]
    return {"groups": len(g), "found": len(right) / len(g) if g else "", "right_share": float(np.mean([x["right_share"] for x in g])) if g else "",
            "delay_median_s": float(np.median([x["delay_s"] for x in right])) if right else "",
            "answers_median": float(np.median([x["answers"] for x in right])) if right else ""}


def summarize(runs: list[dict], groups: list[dict]) -> list[dict]:
    """The mean over configurations; the repeated runs of one are put together first, weighted by their scored time"""
    config = {r["run_id"]: r["config"] for r in runs}
    order = {m: i for i, m in enumerate(dict.fromkeys(r["method"] for r in runs))}
    out = []
    for key, value in [("all", "")] + [(k, v) for k in ("cc", "queue") for v in sorted({r[k] for r in runs})]:
        for n in LINKS:
            for method in order:
                mine = [r for r in runs if (key == "all" or r[key] == value) and r["links"] == n and r["method"] == method]
                if not mine:
                    continue
                names = sorted({r["config"] for r in mine})
                per = []
                for name in names:
                    same = [r for r in mine if r["config"] == name]
                    g = _of_groups([x for x in groups if config[x["run_id"]] == name and x["links"] == n and x["method"] == method])
                    one = {k: g[k] for k in ("found", "right_share")}
                    for k in (*MEASURES, "no_answer"):
                        x = [(r[k], r["scored_s"]) for r in same if r[k] != ""]
                        one[k] = sum(v * w for v, w in x) / sum(w for _, w in x) if x else ""
                    per.append(one)
                pooled = _of_groups([x for x in groups if config[x["run_id"]] in names and x["links"] == n and x["method"] == method])

                def mean(k):
                    x = [p[k] for p in per if p[k] != ""]
                    return float(np.mean(x)) if x else ""
                out.append({"group": key, "value": value, "links": n, "method": method, "configs": len(names),
                            "scored_s": sum(r["scored_s"] for r in mine), **{k: mean(k) for k in (*MEASURES, "no_answer", "found", "right_share")},
                            "groups": pooled["groups"], "delay_median_s": pooled["delay_median_s"], "answers_median": pooled["answers_median"]})
    return out


def by_size(runs: list[dict], groups: list[dict]) -> list[dict]:
    """How many of the true groups of each size a method found: the mean over configurations. Without the answers that know
    nothing: they are not followed group by group"""
    config = {r["run_id"]: r["config"] for r in runs}
    out = []
    for low, high in SIZES:
        for n in LINKS:
            here = [g for g in groups if g["links"] == n and low <= g["size"] <= (high or g["size"])]
            for method in dict.fromkeys(g["method"] for g in here):
                mine = [g for g in here if g["method"] == method]
                per = [_of_groups([g for g in mine if config[g["run_id"]] == c]) for c in sorted({config[g["run_id"]] for g in mine})]
                out.append({"size": f"{low}-{high}" if high else f"more than {low - 1}", "links": n, "method": method, "configs": len(per)} | _of_groups(mine)
                           | {k: float(np.mean([p[k] for p in per])) for k in ("found", "right_share")})
    return out


def _tidy(rows: list[dict], fields) -> list[dict]:
    return [{k: "" if r[k] is None else round(r[k], 6) if isinstance(r[k], float) else r[k] for k in fields} for r in rows]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--methods", required=True, help="names of the answer files, with commas")
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    all_moments, all_groups, rows = [], [], []
    for run in a.runs:
        m, g, r = score_run(run, a.methods.split(","))
        all_moments += m
        all_groups += g
        rows += r
    summary = summarize(rows, all_groups)
    C.write_csv(a.out / "moments.csv", _tidy(all_moments, MOMENT), MOMENT)
    C.write_csv(a.out / "groups.csv", _tidy(all_groups, GROUP), GROUP)
    C.write_csv(a.out / "runs.csv", _tidy(rows, RUN), RUN)
    C.write_csv(a.out / "summary.csv", _tidy(summary, SUMMARY), SUMMARY)
    C.write_csv(a.out / "sizes.csv", _tidy(by_size(rows, all_groups), SIZE), SIZE)
    shown = ("links", "method", "configs", "scored_s", "exact", "ari", "fb_f1", "groups_ratio", "no_answer", "groups", "found", "delay_median_s", "answers_median")
    print(" ".join(f"{x[:18]:>18}" for x in shown))
    for r in _tidy(summary, shown + ("group",)):
        if r["group"] == "all":
            print(" ".join(f"{str(round(r[x], 3) if isinstance(r[x], float) else r[x])[:18]:>18}" for x in shown))


if __name__ == "__main__":
    main()
