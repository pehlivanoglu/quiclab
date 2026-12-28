"""What was there when a detector gave a false alarm? For every false alarm of the scorer (evaluation/scoring/detector.py).

    .venv/bin/python -m evaluation.scoring.false_alarms RUN [RUN ...] --detector gcc --out DIR

It explains and never changes a score: a false alarm stays a false alarm. All facts are taken from the client's own packets that
the sender learned about in the WINDOW_S before the alarm. Every alarm gets the first of these kinds that is true:
  early          the latency of the client's frames rose less than EARLY_S later: a congestion the detector saw before the label
  short delay    a frame sent up to WINDOW_S before or after the alarm was 50 ms or more over the client's normal latency, but no congestion followed
  router queue   the time the packets waited in routers grew by GREW_MS or more: a real queue, too short to delay the frames much
  other delay    the packets' delay grew by GREW_MS or more, but not in a router queue: jitter
  nothing        none of these
  not checked    the router records of the client cannot be used
`buffer_used` is the largest share of the client's normal buffer (docs/design/ground-truth.md, 4.10) that was used up in that time.
A queue is there often, also without an alarm. So every number stands beside the same number at random clear moments of the same
clients, RANDOM for each false alarm. Only what is more frequent at the alarms explains them.
"""
from __future__ import annotations

import argparse
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from evaluation.baselines.run_reader import Run
from evaluation.detector import gcc
from evaluation.scoring import detector as D
from evaluation.truth import cause as K
from evaluation.truth import common as C
from evaluation.truth import congestion as G
from quiclab.config.scenario import load_scenario
from quiclab.config.schema import load_topology

WINDOW_S = 0.5           # GCC's trendline looks back over 20 groups of packets, about this long
EARLY_S = 1.0            # as long as an alarm may come after the rise and still be found
GREW_MS = K.BUSY_MS
RANDOM = 3
KINDS = ("early", "short delay", "router queue", "other delay", "nothing", "not checked")
EDGES = (0, 5, 10, 20, 30, 50, 75, 100)                      # ms of queue growth, for the distribution; the last class is open
NUMBERS = ("queue_ms", "queue_grew_ms", "delay_grew_ms", "frame_ms", "buffer_used")
ALARM = ("run_id", "client_id", "cc", "t_on", "length_s", "kind", *NUMBERS, "since_keyframe_s", "since_congestion_s")
RUN = ("run_id", "config", "queue", "cc", "false_alarms", "clear_s", *(f"n_{k}" for k in KINDS), *(f"random_{k}" for k in KINDS),
       "keyframe", "random_keyframe", *(f"{w}{x}_{q}" for x in NUMBERS for w in ("", "random_") for q in ("median", "p90")),
       *(f"grew_{a}" for a in EDGES), *(f"random_grew_{a}" for a in EDGES))
SUMMARY = ("group", "value", "kind", "configs", "false_alarms", "share", "random_share", "per_clear_hour")
KEYFRAME_S = 0.5         # an alarm this soon after the client's keyframe was sent counts as "after a keyframe"


def growth(x: np.ndarray) -> float:
    """The largest rise from a value to a later one"""
    return float(np.max(x - np.minimum.accumulate(x))) if len(x) else 0.0


def kind_of(to_rise_s: float, frame_ms: float, queue_grew_ms: float, delay_grew_ms: float) -> str:
    """to_rise_s: from the alarm to the next congestion's rise, inf when there is none"""
    if to_rise_s <= EARLY_S:
        return "early"
    if frame_ms >= G.Params().clear_ms:
        return "short delay"
    if math.isnan(queue_grew_ms):
        return "not checked"
    if queue_grew_ms >= GREW_MS:
        return "router queue"
    return "other delay" if delay_grew_ms >= GREW_MS else "nothing"


def facts(t: float, client: dict) -> dict:
    """What the sender's packets and the client's frames showed around the time t (run time, s)"""
    a, b = np.searchsorted(client["known"], [t - WINDOW_S, t], side="right")
    order = a + np.argsort(client["sent"][a:b], kind="stable")
    wait, delay = client["wait"][order], client["delay"][order]
    near = client["frame_ms"][slice(*np.searchsorted(client["frame_t"], [t - WINDOW_S, t + WINDOW_S]))]
    rises, ends, keys = client["rises"], client["ends"], client["keyframes"]
    later, before, key = np.searchsorted(rises, t), np.searchsorted(ends, t), np.searchsorted(keys, t, side="right")
    out = {"queue_ms": float(wait.max()) if len(wait) else 0.0, "queue_grew_ms": growth(wait), "delay_grew_ms": growth(delay),
           "frame_ms": float(near.max()) if len(near) else 0.0,
           "buffer_used": float(np.clip(near.max() / client["buffer_ms"], 0, 1)) if len(near) else 0.0,
           "since_keyframe_s": t - keys[key - 1] if key else "", "since_congestion_s": t - ends[before - 1] if before else ""}
    if client["unusable"]:
        out["queue_ms"] = out["queue_grew_ms"] = math.nan
    return out | {"kind": kind_of(rises[later] - t if later < len(rises) else math.inf, out["frame_ms"], out["queue_grew_ms"], out["delay_grew_ms"])}


def random_moments(free: list[tuple[float, float]], n: int, rng: np.random.Generator) -> np.ndarray:
    """n moments, uniform over the free time"""
    a, b = np.array(free).T
    ends = np.cumsum(b - a)
    x = rng.uniform(0, ends[-1], n)
    i = np.searchsorted(ends, x, side="right")
    return b[i] - (ends[i] - x)


def explain(run: Path, checked: list[dict]) -> tuple[list[dict], dict]:
    """(one row per false alarm, one row for the run). checked: from the scorer, per client client_id, congestions, false_at
    (t_on, t_off) and free (the clear time that false alarms are counted in)"""
    run = Path(run)
    topo = load_topology(run / "topology.yaml")
    scen = load_scenario(run / "scenario.yaml", topo)
    checked = [c for c in checked if not c["client_id"].endswith("ctrl")]
    noisy = [c for c in checked if c["false_at"]]
    reader = Run(run)
    epoch = pd.read_csv(run / "events.csv").iloc[0]
    zero_unix = int(epoch.applied_unix_ns) / 1e9 - float(epoch.applied_s)                  # s
    waits, unusable, _ = K.router_waits(run, topo, scen, reader.epoch_mono_ns,
                                        {c["client_id"]: C._path_hops(topo, topo.subscribers[c["client_id"]].connects_to, c["client_id"]) for c in noisy})
    sessions = G.load(run, G.Params()) if noisy else {}
    alarms, random = [], []
    for c in noisy:
        s = c["client_id"]
        sent, arrived, _, known = np.array(sorted(gcc.packets(reader, s), key=lambda p: p[3]), dtype=np.int64).T
        log = pd.read_csv(reader.sender_file(s, "pkts"), usecols=["send_mono_us"]).send_mono_us.to_numpy(np.int64)
        wait = np.sum([w for w, _ in waits[s].values()], axis=0) if waits[s] else np.zeros(len(log))
        frames = pd.read_csv(reader.sender_file(s, "frames"))
        session, normal = sessions[s], G.normal_of(sessions[s], G.Params())
        t_s = lambda us: (us * 1000 - reader.epoch_mono_ns) / 1e9  # noqa: E731
        client = {"known": t_s(known), "sent": sent, "delay": (arrived - sent) / 1e3, "wait": wait[np.minimum(np.searchsorted(log, sent), len(log) - 1)],
                  "frame_t": session.send, "frame_ms": (session.recv - session.send - normal) * 1e3, "unusable": s in unusable, "buffer_ms": max(G.PLAYER_MS[0] - normal * 1e3, 1.0),
                  "rises": np.array([x["t_rise"] for x in c["congestions"]]), "ends": np.array([x["t_end"] for x in c["congestions"]]),
                  "keyframes": np.sort(frames.send_us[frames.keyframe == 1].to_numpy()) / 1e6 - zero_unix}
        cc = topo.publishers[topo.subscribers[s].connects_to].cc_algo
        alarms += [{"run_id": run.name, "client_id": s, "cc": cc, "t_on": on, "length_s": off - on} | facts(on, client) for on, off in c["false_at"]]
        rng = np.random.default_rng([1, *s.encode()])                                       # the same moments in every evaluation
        random += [facts(t, client) for t in random_moments(c["free"], RANDOM * len(c["false_at"]), rng)]
    ccs = {p.cc_algo for p in topo.publishers.values()}
    row = {"run_id": run.name, "config": re.sub(r"-r\d+$", "", run.name), "queue": D.queue_type(topo, scen), "cc": ccs.pop() if len(ccs) == 1 else "mix",
           "false_alarms": len(alarms), "clear_s": sum(b - a for c in checked for a, b in c["free"])}
    for rows, count, word in ((alarms, "n_", ""), (random, "random_", "random_")):
        # the alarms are counted, the random moments scaled to the same number
        scale = 1 if rows is alarms else 1 / RANDOM
        row |= {f"{count}{k}": sum(x["kind"] == k for x in rows) * scale for k in KINDS}
        row[f"{word}keyframe"] = sum(x["since_keyframe_s"] != "" and x["since_keyframe_s"] <= KEYFRAME_S for x in rows) * scale
        for x in NUMBERS:
            v = [r[x] for r in rows if math.isfinite(r[x])]
            row |= {f"{word}{x}_median": float(np.median(v)) if v else "", f"{word}{x}_p90": float(np.percentile(v, 90)) if v else ""}
        grew = np.histogram([r["queue_grew_ms"] for r in rows if math.isfinite(r["queue_grew_ms"])], [*EDGES, np.inf])[0]
        row |= {f"{word}grew_{a}": int(n) * scale for a, n in zip(EDGES, grew)}
    return alarms, row


def summarize(runs: list[dict]) -> list[dict]:
    """Shares of the kinds: the mean over configurations, in total, per controller and per queue type. Repeated runs are added up"""
    out = []
    for key, value in [("all", "")] + [(k, v) for k in ("cc", "queue") for v in sorted({r[k] for r in runs})]:
        mine = [r for r in runs if key == "all" or r[key] == value]
        for kind in KINDS:
            per: dict[str, np.ndarray] = {}
            for r in mine:
                per[r["config"]] = per.get(r["config"], 0) + np.array([r[f"n_{kind}"], r[f"random_{kind}"], r["false_alarms"], r["clear_s"]], float)
            some = [x for x in per.values() if x[2]]
            if some:
                out.append({"group": key, "value": value, "kind": kind, "configs": len(some), "false_alarms": int(sum(x[0] for x in some)),
                            "share": float(np.mean([x[0] / x[2] for x in some])), "random_share": float(np.mean([x[1] / x[2] for x in some])),
                            "per_clear_hour": float(np.mean([x[0] / x[3] * 3600 for x in per.values() if x[3]]))})
    return out


def distribution(runs: list[dict]) -> list[dict]:
    """How much the queue grew: share of the false alarms and of the random moments per class, mean over configurations"""
    out = []
    for a, b in zip(EDGES, [*EDGES[1:], ""]):
        per: dict[str, np.ndarray] = {}
        for r in runs:
            n = [sum(r[f"{w}grew_{x}"] for x in EDGES) for w in ("", "random_")]
            per[r["config"]] = per.get(r["config"], 0) + np.array([r[f"grew_{a}"], n[0], r[f"random_grew_{a}"], n[1]], float)
        some = [x for x in per.values() if x[1] and x[3]]
        if some:
            out.append({"from_ms": a, "to_ms": b, "share": float(np.mean([x[0] / x[1] for x in some])), "random_share": float(np.mean([x[2] / x[3] for x in some]))})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--detector", required=True, help="name of the alarm file in <RUN>/detector/")
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    alarms, runs = [], []
    for run in a.runs:
        rows, row = explain(run, D.score_run(run, a.detector)[2])
        alarms += rows
        runs.append(row)
    C.write_csv(a.out / "false-alarms.csv", D._round(alarms, ALARM), ALARM)
    C.write_csv(a.out / "false-alarms-runs.csv", D._round(runs, RUN), RUN)
    C.write_csv(a.out / "false-alarms-summary.csv", D._round(summarize(runs), SUMMARY), SUMMARY)
    for r in summarize(runs):
        if r["group"] == "all":
            print(f"{r['kind']:>13} {r['false_alarms']:>7} {r['share']:7.1%}   at random moments {r['random_share']:6.1%}   {r['per_clear_hour']:7.1f} per clear hour")
    for r in distribution(runs):
        print(f"queue grew {r['from_ms']:>3}-{r['to_ms'] or '':<3} ms {r['share']:7.1%}   at random moments {r['random_share']:6.1%}")


if __name__ == "__main__":
    main()
