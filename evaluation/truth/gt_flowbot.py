#!/usr/bin/env python3
"""gt-flowbot: FlowBot's ground truth (Song et al. 2023, Section IV-F; the authors' code
flowbot/src/siamese/preprocess.py DataGetter.get_double_queues / get_truth_from_queue).

Rule, as the authors' code does it, every 5 ms:
  q_win(queue) = mean of the queue length over the last 10 samples (50 ms);
  a flow's label = the candidate queue with the largest q_win when that q_win >= 50 packets, else -1 (no bottleneck).
FlowBot's candidates are a flow's two possible bottlenecks (left / right middle link). Generalised here: every router
egress on the flow's forward path with queue samples. The paper excludes times with two queues above the threshold by
scenario design, not by the label rule; the code picks the larger one, as here. Ties go to the hop nearest the client.
Detection intervals (FlowBot evaluation): 1.5 s; a flow's interval label = its most frequent 5 ms label (pandas mode:
the smallest label among equally frequent ones).

Queue samples: the 5 ms queue CSV of router-metrics where the run has it, else the coarser CSV; a 5 ms grid holds the
last sample. The 50 ms window is kept in time.

    python3 evaluation/truth/gt_flowbot.py RUN [RUN ...] [--out DIR]      # default <RUN>/gt-flowbot
Outputs: labels.csv (flow, start_s, end_s, label: hop "a->b" or -1, run-length over the 5 ms grid),
intervals.csv (interval, start_s, flow, label, share of the interval with that label), meta.json.
A flow's label is written for its whole run time; sessions (join / leave) are in meta.json for the scorer.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evaluation.truth import common as C  # noqa: E402

TH_PKT = 50          # FlowBot th = 50
STEP_S = 0.005       # FlowBot's sampling interval
WINDOW_S = 0.050     # rolling(10) at 5 ms
INTERVAL_S = 1.5     # FlowBot's detection interval
NONE = "-1"


def windowed(t: np.ndarray, q: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """Mean of the grid-held queue over (t - WINDOW_S, t] (FlowBot: rolling(10, min_periods=1) at 5 ms)."""
    x = C.hold(t, q, grid)
    n = max(1, round(WINDOW_S / STEP_S))
    c = np.concatenate([[0.0], np.cumsum(x)])
    hi = np.arange(1, len(x) + 1)
    lo = np.maximum(0, hi - n)
    return (c[hi] - c[lo]) / (hi - lo)


def compute(run: Path) -> tuple[list[dict], list[dict], dict]:
    data = C.load(run)
    grid = np.arange(0, data.duration - C.SHUTDOWN_S, STEP_S)
    qwin = {h: windowed(q.t, q.q, grid) for h, q in data.queues.items()}
    labels = {}
    for flow, hops in data.flows.items():
        cand = [h for h in hops if h in qwin]
        if not cand:
            labels[flow] = [NONE] * len(grid)
            continue
        m = np.stack([qwin[h] for h in cand])                  # path order: last = nearest the client
        best = len(cand) - 1 - np.argmax(m[::-1], axis=0)       # largest; ties to the hop nearest the client
        top = m[best, np.arange(len(grid))]
        names = np.array([C.hop_name(h) for h in cand])
        labels[flow] = np.where(top >= TH_PKT, names[best], NONE).tolist()
    rows = C.segments(grid, labels, STEP_S)
    per = max(1, round(INTERVAL_S / STEP_S))
    inter = []
    for k in range(int(np.ceil(len(grid) / per))):
        for flow, lab in labels.items():
            cnt = Counter(lab[k * per:(k + 1) * per])
            top = max(cnt.values())
            label = min(x for x, n in cnt.items() if n == top)
            inter.append({"interval": k, "start_s": round(k * INTERVAL_S, 4), "flow": flow, "label": label,
                          "share": round(top / sum(cnt.values()), 4)})
    meta = {"truth": "gt-flowbot", "threshold_packets": TH_PKT, "step_s": STEP_S, "window_s": WINDOW_S,
            "interval_s": INTERVAL_S, "duration_s": data.duration,
            "queues": {C.hop_name(h): {"source": q.source, "sample_interval_s": round(q.interval_s, 5), "delay_line_packets": round(q.delay_line, 2)}
                       for h, q in data.queues.items()},
            "candidates": {f: [C.hop_name(h) for h in hops if h in data.queues] for f, hops in data.flows.items()},
            "presence": data.presence}
    return rows, inter, meta


def write(run: Path, out: Path | None = None) -> Path:
    out = out or Path(run) / "gt-flowbot"
    rows, inter, meta = compute(Path(run))
    C.write_csv(out / "labels.csv", rows, ["flow", "start_s", "end_s", "label"])
    C.write_csv(out / "intervals.csv", inter, ["interval", "start_s", "flow", "label", "share"])
    C.write_json(out / "meta.json", meta)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, help="output folder (one run only); default <RUN>/gt-flowbot")
    a = ap.parse_args()
    if a.out and len(a.runs) > 1:
        ap.error("--out takes one run")
    for r in a.runs:
        print(write(r, a.out))


if __name__ == "__main__":
    main()
