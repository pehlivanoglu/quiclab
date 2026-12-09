#!/usr/bin/env python3
"""Near-miss comparison (user 2026-11-20): on the cells of the 10 TCP near misses, the longest receive gap of each
near-miss client and how long it lasts past the end of the surge it started in, TCP stand-in next to picoquic
(--qack matched). Read-only on the run folders.

    nice -n 19 .venv/bin/python3 simulation/quic/nearmiss.py > reports/sim-quic/b2/nearmiss.md

Receive gap: between consecutive completely received frames (clients/<sid>-frames.csv recv_us, run clock as
disconnects.py). Surge: the stimulus window (grouping/windows.json) with the latest start at or before the gap start
whose end is at most 3 s before it ("past the surge end" = gap end - window end; negative = ended inside it).
FLAG: picoquic's BBR is not mvfst's BBR; ACK policy = recorded patch matched to the testbed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "simlab"))
import disconnects as D  # noqa: E402

import paths  # noqa: E402  (quiclab first, else the external disk; user 2026-11-21)
B2T = paths.resolve(QUICLAB / "simulation" / "runs" / "stageB2-streams")
B2Q = paths.resolve(HERE / "runs" / "quic-b2-matched")
CASES = [  # (TCP run, TCP column, client) from reports/sim-disconnects/README.md section 3
    (B2T / "streams-matched" / "sim-B-A4-hhier-def-pfifo-r2", "matched", "b1"),
    (B2T / "streams-matched" / "sim-B-G1-sburst-n16-pfifo-r1", "matched", "sub-05"),
    (B2T / "streams-matched" / "sim-B-G1-sburst-n16-pfifo-r2", "matched", "sub-15"),
    (B2T / "streams-matched" / "sim-B-G1-sburst-n24-pfifo-r2", "matched", "sub-10"),
    (B2T / "streams-spec" / "sim-B-G1-sburst-n24-pfifo-r1", "spec", "sub-14"),
    (B2T / "streams-spec" / "sim-B-G1-sburst-n24-pfifo-r2", "spec", "sub-12"),
] + [(paths.resolve(QUICLAB / "simulation" / "runs" / "scale300" / "sim-Cs-G1-sburst-n300-pfifo-r1-fast"), "matched", s)
     for s in ("sub-06", "sub-135", "sub-173", "sub-276")]
Q300 = paths.resolve(HERE / "runs" / "quic-scale" / "sim-Cs-G1-sburst-n300-pfifo-r1-fast")


def gaps(rd: Path) -> dict:
    e0, _ = D.epochs_us(rd)
    out = {}
    for f in sorted((rd / "clients").glob("*-frames.csv")):
        t = np.sort((pd.read_csv(f, usecols=["recv_us"])["recv_us"].to_numpy(float) - e0) / 1e6)
        if len(t) > 1:
            g = np.diff(t)
            k = int(g.argmax())
            out[f.name.removesuffix("-frames.csv")] = (float(t[k]), float(t[k + 1]), float(g[k]))
    return out


def surge(wins: list[dict], t0: float):
    c = [w for w in wins if w["start"] <= t0 and w["end"] >= t0 - 3.0]
    return max(c, key=lambda w: w["start"]) if c else None


def row(rd: Path, sid: str, G: dict, wins: list[dict]) -> str:
    if sid not in G:
        return "- | - | - | -"
    a, b, g = G[sid]
    w = surge(wins, a)
    past = f"{b - w['end']:+.2f} s (surge {w['start']:.1f}-{w['end']:.1f} s, u {w.get('u')})" if w else "no surge"
    return f"{g:.2f} | {a:.2f}-{b:.2f} | {past}"


def main() -> None:
    print("# Near-miss comparison: longest receive gap, TCP stand-in vs picoquic (matched ACK)\n")
    print("FLAG: picoquic's BBR is not mvfst's BBR; ACK policy = recorded patch matched to the testbed. QUIC has only "
          "the matched column (user 2026-11-20): the two TCP near misses of the spec column are compared with QUIC "
          "matched on the same cell.\n")
    print("| cell | TCP column | client | TCP longest gap s | TCP gap from-to s | TCP gap end past surge end | QUIC longest gap s | QUIC gap from-to s | QUIC gap end past surge end |")
    print("|---|---|---|---|---|---|---|---|---|")
    cells = {}
    for rd, col, sid in CASES:
        qd = Q300 if "scale300" in str(rd) else B2Q / rd.name
        wins = json.loads((rd / "grouping" / "windows.json").read_text())
        for d in (rd, qd):
            if d not in cells:
                cells[d] = gaps(d)
        print(f"| {rd.name} | {col} | {sid} | {row(rd, sid, cells[rd], wins)} | {row(qd, sid, cells[qd], wins)} |")
    print("\n## Whole cell: every client's longest receive gap (s), p50 / p90 / max\n")
    print("| cell | TCP column | TCP | QUIC |\n|---|---|---|---|")
    seen = set()
    for rd, col, _ in CASES:
        if rd in seen:
            continue
        seen.add(rd)
        qd = Q300 if "scale300" in str(rd) else B2Q / rd.name
        f = lambda G: " / ".join(f"{x:.2f}" for x in np.percentile([v[2] for v in G.values()], [50, 90, 100]))  # noqa: E731
        print(f"| {rd.name} | {col} | {f(cells[rd])} | {f(cells[qd])} |")


if __name__ == "__main__":
    main()
