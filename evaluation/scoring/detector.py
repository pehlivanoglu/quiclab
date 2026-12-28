"""Score the alarms of a detector against the congestion ground truth. The one scorer for every detector and experiment.

    .venv/bin/python -m evaluation.scoring.detector RUN [RUN ...] --detector gcc --out DIR

Reads the alarms in <RUN>/detector/<detector>.csv (run_id, client_id, t_on, t_off; run time in s). The labels and their
causes are computed from the recording. Writes to DIR
  episodes.csv   every congestion: cause of its start, first alarm, its delay
  runs.csv       the counts per run
  summary.csv    the measures, for all runs, per congestion controller and per queue type
Rules (docs/design/detector-scoring.md):
  - episodes with less than 1 s between the end of one and the start of the next are one congestion
  - found: a new alarm within 1 s after the latency started to rise (t_rise), before the congestion ends
  - a later alarm in the congestion does not count as found, and is not a false alarm either
  - false alarm: a new alarm in clear time; not between t_rise and the label's start, nor up to 0.5 s after the end
  - chance: the share found when the client's alarms are shifted in time (mean over 30 shifts)
  - a congestion that starts within 3 s after its client went up a quality is marked after_up: the sender itself may have caused
    it. All measures leave those out; `congestions_all` and `found_all` are with them (user, 2026-12-26)
  - repeated runs of a configuration (name-r1, name-r2) are added up; the summary is the mean over configurations
"""
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

import numpy as np

from evaluation.abr import after_up
from evaluation.truth import cause as K
from evaluation.truth import common as C
from evaluation.truth import congestion as G
from quiclab.config.scenario import load_scenario
from quiclab.config.schema import load_topology

FOUND_S = 1.0            # an alarm must come this soon after t_rise (user, 2026-12-25)
AFTER_S = 0.5            # an alarm this soon after the end still belongs to the congestion
SHIFTS, SHIFT_MIN_S = 30, 5.0
CAUSES = ("network", "recovering", "slow sender", "other", "not checked")
EPISODE = ("run_id", "client_id", "start", "t_rise", "t_onset", "t_end", "episodes", "found", "late", "first_alarm", "delay_s",
           "delay_after_label_s", "chance", "covered_s", "after_up", "normal_ms", "max_increase_ms", *(f"{x}_{d}" for d in G.PLAYER_MS for x in ("level", "t_miss")))
RUN = ("run_id", "config", "cc", "queue", "start", "congestions", "found", "late", "chance", "covered_s", "congested_s",
       "false_alarms", "clear_s", "ctrl_false_alarms", "ctrl_clear_s", "congestions_all", "found_all")
SUMMARY = ("group", "value", "start", "configs", "congestions", "found", "chance", "late", "delay_median_s", "delay_p90_s",
           "covered", "false_per_clear_hour", "ctrl_false_per_clear_hour", "congestions_all", "found_all")


def join(episodes: list[dict]) -> list[dict]:
    """Episodes of a client (the fields of the label and `start`), the close ones joined; `spans` keeps the labelled times"""
    out: list[dict] = []
    for e in sorted(episodes, key=lambda e: e["t_onset"]):
        if out and e["t_onset"] - out[-1]["t_end"] < K.JOIN_S:
            out[-1]["t_end"] = e["t_end"]
            out[-1]["spans"].append((e["t_onset"], e["t_end"]))
            out[-1]["max_increase_ms"] = float(np.fmax(out[-1]["max_increase_ms"], e["max_increase_ms"]))     # nan: no frame arrived
            for k in (f"t_miss_{d}" for d in G.PLAYER_MS):
                out[-1][k] = e[k] if out[-1][k] == "" else out[-1][k]
        else:
            out.append({**e, "spans": [(e["t_onset"], e["t_end"])]})
    return out


def first_alarm(on: np.ndarray, c: dict, limit: float) -> float | None:
    """The first new alarm of a congestion, at most `limit` s after its rise"""
    hit = on[(on >= c["t_rise"]) & (on <= min(c["t_end"], c["t_rise"] + limit))]
    return float(hit.min()) if len(hit) else None


def overlap(spans, others) -> float:
    return sum(max(0.0, min(b, d) - max(a, c)) for a, b in spans for c, d in others)


def score_client(episodes: list[dict], timeline: list[tuple[float, float, str]], alarms: list[tuple[float, float]]) -> dict:
    """timeline: gap-free labels of the client; alarms: (on, off). Alarms outside the labelled time are left out."""
    begin, end = timeline[0][0], timeline[-1][1]
    alarms = sorted((a, b) for a, b in alarms if begin <= a < end)
    on = np.array([a for a, _ in alarms])
    shifts = np.linspace(SHIFT_MIN_S, end - begin - SHIFT_MIN_S, SHIFTS) if end - begin > 2 * SHIFT_MIN_S else []
    shifted = [begin + (on - begin + d) % (end - begin) for d in shifts]
    rows = []
    for c in join(episodes):
        t = first_alarm(on, c, FOUND_S)
        rows.append({"start": c["start"], "t_rise": c["t_rise"], "t_onset": c["t_onset"], "t_end": c["t_end"],
                     "episodes": len(c["spans"]), "found": int(t is not None),
                     "late": int(t is None and first_alarm(on, c, np.inf) is not None),
                     "first_alarm": "" if t is None else t, "delay_s": "" if t is None else t - c["t_rise"],
                     "delay_after_label_s": "" if t is None else t - c["t_onset"],
                     "chance": float(np.mean([first_alarm(x, c, FOUND_S) is not None for x in shifted])) if shifted else 0.0,
                     "covered_s": overlap(alarms, c["spans"]), "congested_s": sum(b - a for a, b in c["spans"]),
                     "normal_ms": c["normal_ms"], "max_increase_ms": c["max_increase_ms"],
                     **{f"t_miss_{d}": c[f"t_miss_{d}"] for d in G.PLAYER_MS},
                     **{f"level_{d}": G.level(c["normal_ms"], c["max_increase_ms"], c[f"t_miss_{d}"], d) for d in G.PLAYER_MS}})
    # clear time without the surroundings of the congestions
    free = [(a, b) for a, b, word in timeline if word == "clear"]
    for r in rows:
        free = [x for a, b in free for x in ((a, min(b, r["t_rise"])), (max(a, r["t_end"] + AFTER_S), b)) if x[1] > x[0]]
    false_at = [(x, y) for x, y in alarms if any(a <= x < b for a, b in free)]
    return {"congestions": rows, "false": len(false_at), "clear_s": sum(b - a for a, b in free), "false_at": false_at, "free": free}


def queue_type(topo, scen) -> str:
    """The queue type of the rate-limited router outputs on the clients' paths, `mix` when they differ"""
    kinds = set()
    for sid, sub in topo.subscribers.items():
        for a, b in C._path_hops(topo, sub.connects_to, sid):
            if a in topo.routers and np.isfinite(K.rt.capacity_timeline(scen, (a, b))[0][1]):
                q = scen.router_queue(a).on(b).aqm
                kinds.add(q.value if q else "none")
    return kinds.pop() if len(kinds) == 1 else "mix" if kinds else "none"


def score_run(run: Path, detector: str, causes: list[dict] | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """(congestions, one row per cause, per client what evaluation/scoring/false_alarms.py explains) of a run.
    causes: the rows of K.compute when they are there already, which saves most of the time"""
    run = Path(run)
    topo = load_topology(run / "topology.yaml")
    scen = load_scenario(run / "scenario.yaml", topo)
    alarms: dict[str, list[tuple[float, float]]] = {}
    with (run / "detector" / f"{detector}.csv").open() as f:
        for r in csv.DictReader(f):
            alarms.setdefault(r["client_id"], []).append((float(r["t_on"]), float(r["t_off"])))
    if unknown := set(alarms) - set(topo.subscribers):
        raise ValueError(f"{run}: alarms of unknown clients {sorted(unknown)}")
    labels, clients, timeline = G.compute(run)
    causes = {(r["client_id"], r["t_onset"]): r["start"] for r in (K.compute(run)[0] if causes is None else causes)}
    episodes, checked, false, clear = [], [], {True: 0, False: 0}, {True: 0.0, False: 0.0}
    for c in clients:
        sid = c["client_id"]
        spans = [(t["t_start"], t["t_end"], t["label"]) for t in timeline if t["client_id"] == sid]
        if not spans:
            continue                                     # normal latency unknown
        r = score_client([e | {"start": causes[sid, e["t_onset"]]} for e in labels if e["client_id"] == sid], spans, alarms.get(sid, []))
        checked.append({"client_id": sid, "congestions": r["congestions"], "false_at": r["false_at"], "free": r["free"]})
        ctrl = sid.endswith("ctrl")
        false[ctrl] += r["false"]
        clear[ctrl] += r["clear_s"]
        episodes += [{"run_id": run.name, "client_id": sid, **x} for x in r["congestions"]]
    for e, marked in zip(episodes, after_up(run, episodes)):
        e["after_up"] = int(marked)
    ccs = {p.cc_algo for p in topo.publishers.values()}
    base = {"run_id": run.name, "config": re.sub(r"-r\d+$", "", run.name), "cc": ccs.pop() if len(ccs) == 1 else "mix",
            "queue": queue_type(topo, scen), "false_alarms": false[False], "clear_s": clear[False],
            "ctrl_false_alarms": false[True], "ctrl_clear_s": clear[True]}
    if lost := {e["start"] for e in episodes} - set(CAUSES):
        raise ValueError(f"{run}: unknown causes {sorted(lost)}")
    rows = []
    for start in CAUSES:
        every = [e for e in episodes if e["start"] == start]
        mine = [e for e in every if not e["after_up"]]
        rows.append(base | {"start": start, "congestions": len(mine),
                            **{k: sum(e[k] for e in mine) for k in ("found", "late", "chance", "covered_s", "congested_s")},
                            "congestions_all": len(every), "found_all": sum(e["found"] for e in every)})
    return episodes, rows, checked


def summarize(runs: list[dict], episodes: list[dict]) -> list[dict]:
    """The mean over configurations, in total and per controller and queue type"""
    config = {r["run_id"]: r["config"] for r in runs}
    out = []
    groups = [("all", "")] + [(k, v) for k in ("cc", "queue") for v in sorted({r[k] for r in runs})]
    for key, value in groups:
        inside = [r for r in runs if key == "all" or r[key] == value]
        for start in CAUSES:
            per: dict[str, dict] = {}
            for r in inside:
                if r["start"] == start:
                    t = per.setdefault(r["config"], dict.fromkeys(RUN[5:], 0))
                    for k in t:
                        t[k] += r[k]
            if not any(t["congestions_all"] for t in per.values()):
                continue

            def mean(top: str, under: str, scale: float = 1.0):
                x = [t[top] / t[under] * scale for t in per.values() if t[under]]
                return round(float(np.mean(x)), 4) if x else ""
            delay = [e["delay_s"] for e in episodes if e["start"] == start and e["found"] and not e["after_up"] and config[e["run_id"]] in per]
            out.append({"group": key, "value": value, "start": start, "configs": sum(t["congestions"] > 0 for t in per.values()),
                        "congestions": sum(t["congestions"] for t in per.values()), "found": mean("found", "congestions"),
                        "chance": mean("chance", "congestions"), "late": mean("late", "congestions"),
                        "delay_median_s": round(float(np.median(delay)), 3) if delay else "",
                        "delay_p90_s": round(float(np.percentile(delay, 90)), 3) if delay else "",
                        "covered": mean("covered_s", "congested_s"),
                        "false_per_clear_hour": mean("false_alarms", "clear_s", 3600),
                        "ctrl_false_per_clear_hour": mean("ctrl_false_alarms", "ctrl_clear_s", 3600),
                        "congestions_all": sum(t["congestions_all"] for t in per.values()), "found_all": mean("found_all", "congestions_all")})
    return out


def _round(rows: list[dict], fields) -> list[dict]:
    return [{k: round(r[k], 6) if isinstance(r[k], float) else r[k] for k in fields} for r in rows]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--detector", required=True, help="name of the alarm file in <RUN>/detector/")
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    episodes, runs = [], []
    for run in a.runs:
        e, r, _ = score_run(run, a.detector)
        episodes += e
        runs += r
    summary = summarize(runs, episodes)
    C.write_csv(a.out / "episodes.csv", _round(episodes, EPISODE), EPISODE)
    C.write_csv(a.out / "runs.csv", _round(runs, RUN), RUN)
    C.write_csv(a.out / "summary.csv", summary, SUMMARY)
    print(" ".join(f"{x[:12]:>12}" for x in SUMMARY))
    for r in summary:
        print(" ".join(f"{str(r[x])[:12]:>12}" for x in SUMMARY))


if __name__ == "__main__":
    main()
