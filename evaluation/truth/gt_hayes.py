#!/usr/bin/env python3
"""gt-hayes: the ground truth of Hayes et al. 2020 (IEEE/ACM ToN, Section VI-B.2).

Rule (paper):
  - a link is a bottleneck in an interval of T = 350 ms when the queue into that link does not empty over the interval;
  - "Using a delay adjusted moving average of 15 T intervals (5.25 s), we consider a bottleneck to be stable when the
    associated queue does not empty in at least 50 % of those intervals";
  - flows that pass through several bottlenecks, competing with different flows on them, are ignored in the accuracy.
Choices where the paper is not specific (FLAG):
  - "does not empty" from queue samples: every sample in the interval has queue_packets > 0 (5 ms queue CSV where the
    run has it, else the coarser one; a sample spacing above T / 4 is flagged in meta.json, empties can be missed);
  - moving average: the last 15 intervals up to and including the current one (causal);
  - delay adjustment: per flow, a link's state is read one propagation delay (link to client, initial link delays)
    earlier, i.e. as it reaches the measurement point at the receiver;
  - a link counts for a flow only while the flow is in a session.
Per flow and interval: label = the stable bottleneck on its path (hop "a->b"); -1 none; "multi" when it has several
stable bottlenecks whose flow sets differ (ignored, paper); with several bottlenecks of the same flow set, the one
nearest the client. Grouping: flows with the same label (not -1 / multi) share a bottleneck.

    python3 evaluation/truth/gt_hayes.py RUN [RUN ...] [--out DIR]       # default <RUN>/gt-hayes
Outputs: links.csv (hop, interval, start_s, nonempty 0/1, stable_share), labels.csv (interval, start_s, flow, label),
meta.json.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evaluation.truth import common as C  # noqa: E402

T_S = 0.350
STABLE_N = 15
STABLE_SHARE = 0.5
NONE, MULTI = "-1", "multi"


def nonempty(t: np.ndarray, q: np.ndarray, n: int) -> np.ndarray:
    """Per interval k (k T .. (k + 1) T): 1 if the queue had packets at every sample in it (no sample: from the
    sample held at the interval start)."""
    out = np.zeros(n, dtype=np.int8)
    k = np.floor(t / T_S).astype(int)
    for i in range(n):
        sel = q[k == i]
        if len(sel):
            out[i] = int(np.all(sel > 0))
        else:
            out[i] = int(C.hold(t, q, np.array([i * T_S]))[0] > 0)
    return out


def compute(run: Path) -> tuple[list[dict], list[dict], dict]:
    data = C.load(run)
    n = int(np.floor((data.duration - C.SHUTDOWN_S) / T_S))
    starts = np.arange(n) * T_S
    ne = {h: nonempty(q.t, q.q, n) for h, q in data.queues.items()}
    c = {h: np.concatenate([[0], np.cumsum(x)]) for h, x in ne.items()}
    share = {h: np.array([(c[h][k + 1] - c[h][max(0, k + 1 - STABLE_N)]) / min(STABLE_N, k + 1) for k in range(n)])
             for h in ne}
    stable = {h: s >= STABLE_SHARE for h, s in share.items()}
    links = [{"hop": C.hop_name(h), "interval": k, "start_s": round(starts[k], 4), "nonempty": int(ne[h][k]),
              "stable_share": round(float(share[h][k]), 4)} for h in ne for k in range(n)]

    def downstream_s(hops, i):
        return sum(data.delay_ms.get(h, 0.0) for h in hops[i:]) / 1000

    # per flow: its stable bottlenecks per interval, delay adjusted
    bn = {}
    for flow, hops in data.flows.items():
        sess = data.sessions[flow]
        rows = [[] for _ in range(n)]
        for i, h in enumerate(hops):
            if h not in stable:
                continue
            lag = int(round(downstream_s(hops, i) / T_S))
            for k in range(n):
                j = k - lag
                if j >= 0 and stable[h][j] and any(a <= starts[k] < b for a, b in sess):
                    rows[k].append(h)
        bn[flow] = rows
    members = {}                                     # (hop, k) -> flows with that stable bottleneck
    for flow, rows in bn.items():
        for k, hs in enumerate(rows):
            for h in hs:
                members.setdefault((h, k), set()).add(flow)
    labels = []
    for flow, rows in bn.items():
        for k, hs in enumerate(rows):
            if not hs:
                lab = NONE
            elif len({frozenset(members[(h, k)]) for h in hs}) > 1:
                lab = MULTI
            else:
                lab = C.hop_name(hs[-1])
            labels.append({"interval": k, "start_s": round(starts[k], 4), "flow": flow, "label": lab})
    meta = {"truth": "gt-hayes", "T_s": T_S, "stable_intervals": STABLE_N, "stable_share": STABLE_SHARE,
            "duration_s": data.duration,
            "queues": {C.hop_name(h): {"source": q.source, "sample_interval_s": round(q.interval_s, 5), "delay_line_packets": round(q.delay_line, 2),
                                       "coarse": bool(q.interval_s > T_S / 4)} for h, q in data.queues.items()},
            "sessions": data.sessions}
    return links, labels, meta


def write(run: Path, out: Path | None = None) -> Path:
    out = out or Path(run) / "gt-hayes"
    links, labels, meta = compute(Path(run))
    C.write_csv(out / "links.csv", links, ["hop", "interval", "start_s", "nonempty", "stable_share"])
    C.write_csv(out / "labels.csv", labels, ["interval", "start_s", "flow", "label"])
    C.write_json(out / "meta.json", meta)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, help="output folder (one run only); default <RUN>/gt-hayes")
    a = ap.parse_args()
    if a.out and len(a.runs) > 1:
        ap.error("--out takes one run")
    for r in a.runs:
        print(write(r, a.out))


if __name__ == "__main__":
    main()
