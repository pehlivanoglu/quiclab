"""Congestion ground truth per client, from the latency of its video frames (docs/design/ground-truth.md).

    .venv/bin/python -m evaluation.truth.congestion RUN [RUN ...]                     # -> <RUN>/truth/
    .venv/bin/python -m evaluation.truth.congestion RUN --late 200 --out DIR          # other parameters, one run

Reads only the frame logs, the events and the topology of a run. Writes
  congestion.csv           one row per congestion episode
  congestion-clients.csv   per client: normal latency, time per label, or status "normal unknown"
  congestion-timeline.csv  the labels congested / ambiguous / clear, gap-free from the end of a connection's start to its end
  congestion-params.json   the parameters used
Times are seconds since the run's epoch. The section numbers below are those of the spec.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from quiclab.config.schema import load_topology
from evaluation.truth import common as C

LATE, MIDDLE, CLEAR = 2, 1, 0       # state of a frame (4.4)
PLAYER_MS = (600, 400, 300)         # delay of the player for the levels of harm (4.10): the main one, then two shorter ones
LEVELS = ("mild", "serious", "harmful")


@dataclass(frozen=True)
class Params:                        # section 3
    deadline_ms: float = 600.0
    late_ms: float = 100.0
    clear_ms: float = 50.0
    hold_ms: float = 200.0
    base_pct: float = 10.0
    min_frames: int = 30
    tail_s: float = 2.0
    startup_s: float = 3.0


@dataclass
class Session:
    """The connection of a client: its frames in send order. Times in seconds; recv = inf when a frame never arrived."""
    send: np.ndarray
    recv: np.ndarray
    end: float                       # the client left, or the run ended
    pauses: list[tuple[float, float]]
    index: np.ndarray | None = None  # the frames' numbers


# ---------------------------------------------------------------- the rules (section 4)

def runs_of(mask: np.ndarray) -> list[tuple[int, int]]:
    """(first, last) index of every stretch of True"""
    edge = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(int), [0]])))
    return [(int(a), int(b) - 1) for a, b in zip(edge[::2], edge[1::2])]


def holds(send: np.ndarray, first: int, last: int, interval: float, p: Params) -> bool:
    """Do frames first..last cover HOLD? Half a frame interval of tolerance: at 30 fps six frames are exactly 200 ms,
    and timer jitter must not decide."""
    return send[last] - send[first] + interval >= p.hold_ms / 1000 - interval / 2


def normal_of(s: Session, p: Params) -> float | None:
    """4.3: the client's normal latency (s); None with too few frames"""
    lat = s.recv - s.send
    lat = lat[np.isfinite(lat)]
    return float(np.percentile(lat, p.base_pct)) if len(lat) >= p.min_frames else None


def first_miss(send: np.ndarray, latency_ms: np.ndarray, player_ms: float) -> float | str:
    """4.10: when the first frame that was not there in time should have been shown; "" without such a frame"""
    missed = latency_ms > player_ms
    return float(send[np.argmax(missed)] + player_ms / 1000) if missed.any() else ""


def level(normal_ms: float, max_increase_ms: float, t_miss: float | str, player_ms: float) -> str:
    """4.10: what a congestion did to a player that shows every frame player_ms after it was made"""
    if t_miss != "":
        return "harmful"
    return "serious" if max_increase_ms >= (player_ms - normal_ms) / 2 else "mild"


def label(s: Session, normal: float, p: Params) -> tuple[list[dict], list[tuple[float, float, str]]]:
    """4.4-4.9: (episodes, timeline). The late frames of an episode are given as positions in the session (`late`)."""
    if not len(s.send):
        return [], []
    latency = s.recv - s.send
    increase = (latency - normal) * 1000
    state = np.where(increase >= p.late_ms, LATE, np.where(increase < p.clear_ms, CLEAR, MIDDLE))
    k = np.maximum.accumulate(np.minimum(s.recv, s.send + normal + p.late_ms / 1000))       # 4.5
    interval = float(np.median(np.diff(s.send))) if len(s.send) > 1 else 0.0
    clears = [r for r in runs_of(state == CLEAR) if holds(s.send, *r, interval, p)]
    episodes, after = [], 0
    for first, last in runs_of(state == LATE):
        if first < after or not holds(s.send, first, last, interval, p):
            continue
        back = next((c for c, _ in clears if c > first), None)
        after = len(s.send) if back is None else back
        rise = first                                         # 4.6: the first frame of the stretch without a clear one
        while rise and state[rise - 1] != CLEAR:
            rise -= 1
        inc, lat = increase[first:after], latency[first:after]
        late = state[first:after] == LATE
        t_on, t_end = min(k[first], s.end), min(s.end if back is None else k[back], s.end)
        t_rise = min(max(s.send[rise] + normal + p.clear_ms / 1000, episodes[-1]["t_end"] if episodes else 0.0), t_on)
        episodes.append({
            "t_rise": float(t_rise), "t_onset": t_on, "t_end": t_end, "normal_ms": normal * 1000,
            "max_increase_ms": float(inc[np.isfinite(inc)].max()) if np.isfinite(inc).any() else math.nan,
            "late_frames": int(late.sum()), "missing_frames": int(np.isinf(lat).sum()),
            "miss": int((lat * 1000 > p.deadline_ms).any()),
            **{f"t_miss_{d}": first_miss(s.send[first:after], lat * 1000, d) for d in PLAYER_MS},
            "server_pause": int(any(a < t_end and b > t_on for a, b in s.pauses)),
            "open_at_end": int(back is None), "late": first + np.flatnonzero(late)})

    # 4.8: congested over ambiguous over clear, painted between all the instants where a label can change
    start = float(s.send[0])
    nxt = np.append(np.minimum(k[1:], s.end), s.end)
    vague = [(float(k[i]), float(nxt[i])) for i in np.flatnonzero(state != CLEAR)] + s.pauses
    congested = [(e["t_onset"], e["t_end"]) for e in episodes]
    cuts = np.unique(np.clip([start, s.end, *(x for a in (vague, congested) for ab in a for x in ab)], start, s.end))
    name = np.zeros(len(cuts) - 1, int)
    for value, spans in ((1, vague), (2, congested)):
        for a, b in spans:
            name[np.searchsorted(cuts, max(a, start)):np.searchsorted(cuts, min(b, s.end))] = value
    timeline: list[tuple[float, float, str]] = []
    for a, b, v in zip(cuts[:-1], cuts[1:], name):
        word = ("clear", "ambiguous", "congested")[v]
        if timeline and timeline[-1][2] == word:
            timeline[-1] = (timeline[-1][0], float(b), word)
        else:
            timeline.append((float(a), float(b), word))
    return episodes, timeline


# ---------------------------------------------------------------- reading a run (sections 2, 4.1, 4.2)

def _rows(path: Path) -> list[dict]:
    with path.open() as f:
        return list(csv.DictReader(f))


def _pauses(index: np.ndarray, send: np.ndarray, start: float, fps: float) -> list[tuple[float, float]]:
    """Server pauses: (planned, real) time of every frame produced more than one frame interval late. Congestion does
    not delay production, so the two cannot be confused."""
    due = start + index / fps
    late = send - due > 1 / fps
    out: list[tuple[float, float]] = []
    for a, b in zip(due[late], send[late]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], float(b)))
        else:
            out.append((float(a), float(b)))
    return out


def load(run: Path, p: Params) -> dict[str, Session]:
    run = Path(run)
    topo = load_topology(run / "topology.yaml")
    events = _rows(run / "events.csv")
    epoch = events[0]
    if epoch["event"] != "epoch":
        raise ValueError(f"{run}: events.csv must start with the epoch row")
    zero = int(epoch["applied_unix_ns"]) / 1e3 - float(epoch["applied_s"]) * 1e6             # unix us of run time 0
    detail = dict(x.split("=", 1) for x in epoch["detail"].split() if "=" in x)
    stream_start = (int(detail["stream_start_unix_us"]) - zero) / 1e6
    end = next(float(e["applied_s"]) for e in events if e["event"] == "end")
    left = {e["target"]: float(e["applied_s"]) for e in events if e["event"] == "leave" and e["status"] == "applied"}
    out = {sid: Session(np.empty(0), np.empty(0), end, []) for sid in topo.subscribers}
    for path in sorted((run / "publishers").glob("*/*-frames.csv")):
        sid = path.name[:-len("-frames.csv")]
        sub, pub = topo.subscribers[sid], topo.publishers[path.parent.name]
        sent = {int(r["index"]): int(r["send_us"]) for r in _rows(path)}
        drops = path.with_name(f"{sid}-drops.csv")
        dropped = {int(r["index"]): int(r["t_us"]) - int(r["age_us"]) for r in _rows(drops)} if drops.exists() else {}
        client = run / "clients" / path.name
        got = {int(r["index"]): int(r["recv_us"]) for r in _rows(client)} if client.exists() else {}
        both = {**sent, **dropped}
        index = np.array(sorted(both), dtype=float)
        send = np.array([(both[i] - zero) / 1e6 for i in sorted(both)])
        recv = np.array([(got[i] - zero) / 1e6 if i in got else math.inf for i in sorted(both)])
        was_dropped = np.array([i in dropped for i in sorted(both)], dtype=bool)
        first = send[0] if len(send) else 0.0
        stop = left.get(sid, end)
        begin = first + p.startup_s                 # the CCA is still speeding up: not labelled, not in normal (4.1)
        pauses = [(max(a, begin), min(b, stop)) for a, b in _pauses(index, send, stream_start + sub.phase_ms / 1000, pub.fps)
                  if a < stop and b > begin]
        keep = (send >= begin) & (send <= stop) & (np.isfinite(recv) | was_dropped | (send < stop - p.tail_s))                # 4.1
        out[sid] = Session(send[keep], recv[keep], stop, pauses, index[keep].astype(int))
    return out


# ---------------------------------------------------------------- output (section 5)

EPISODE = ("run_id", "client_id", "t_rise", "t_onset", "t_end", "normal_ms", "max_increase_ms", "late_frames", "missing_frames",
           "miss", "server_pause", "open_at_end", *(f"t_miss_{d}" for d in PLAYER_MS))
CLIENT = ("run_id", "client_id", "status", "normal_ms", "frames", "missing_frames", "congested_s", "ambiguous_s", "clear_s")


def compute(run: Path, p: Params = Params()) -> tuple[list[dict], list[dict], list[dict]]:
    """(episodes, clients, timeline) of a run"""
    run = Path(run)
    episodes, clients, timeline = [], [], []
    for sid, s in load(run, p).items():
        normal = normal_of(s, p)
        row = {"run_id": run.name, "client_id": sid, "status": "labelled" if normal is not None else "normal unknown",
               "normal_ms": "" if normal is None else round(normal * 1000, 3), "frames": len(s.send),
               "missing_frames": int(np.isinf(s.recv).sum()),
               "congested_s": "", "ambiguous_s": "", "clear_s": ""}
        if normal is not None:
            total = dict.fromkeys(("congested", "ambiguous", "clear"), 0.0)
            found, spans = label(s, normal, p)
            episodes += [{"run_id": run.name, "client_id": sid,
                          **{key: round(v, 6 if key.startswith("t_") else 3) if isinstance(v, float) else v for key, v in e.items() if key in EPISODE}}
                         for e in found]
            for a, b, word in spans:
                total[word] += b - a
                timeline.append({"client_id": sid, "t_start": round(a, 6), "t_end": round(b, 6), "label": word})
            row.update({f"{word}_s": round(v, 3) for word, v in total.items()})
        clients.append(row)
    return episodes, clients, timeline


def write(run: Path, out: Path | None = None, p: Params = Params()) -> Path:
    out = Path(out) if out else Path(run) / "truth"
    episodes, clients, timeline = compute(run, p)
    C.write_csv(out / "congestion.csv", episodes, EPISODE)
    C.write_csv(out / "congestion-clients.csv", clients, CLIENT)
    C.write_csv(out / "congestion-timeline.csv", timeline, ("client_id", "t_start", "t_end", "label"))
    C.write_json(out / "congestion-params.json", asdict(p))
    return out


def main() -> None:
    d = Params()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, help="output folder (one run only); default <RUN>/truth")
    ap.add_argument("--deadline", type=float, default=d.deadline_ms, help="ms")
    ap.add_argument("--late", type=float, default=d.late_ms, help="ms; the clear limit follows as half of it")
    ap.add_argument("--hold", type=float, default=d.hold_ms, help="ms")
    ap.add_argument("--base-pct", type=float, default=d.base_pct)
    ap.add_argument("--startup", type=float, default=d.startup_s, help="s at the start of every connection that are left out")
    a = ap.parse_args()
    p = Params(a.deadline, a.late, a.late / 2, a.hold, a.base_pct, startup_s=a.startup)
    if a.out and len(a.runs) > 1:
        ap.error("--out takes one run")
    if p != d and not a.out:
        ap.error("other parameters than the default need --out, so that the run's labels are not overwritten")
    for run in a.runs:
        print(write(run, a.out, p))


if __name__ == "__main__":
    main()
