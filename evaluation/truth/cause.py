"""Why the frames of a congestion episode were late, from the router's packet records (docs/design/ground-truth.md, 6).

    .venv/bin/python -m evaluation.truth.cause RUN [RUN ...]
        # -> <RUN>/truth/congestion-cause.csv (per episode), congestion-cause-parts.csv (over time)

For scoring and the validation table only: it reads the labels and never changes them. Every late frame gets the first
of these that is true:
  drop    a router dropped one of its packets
  queue   the packet that arrived last waited in router queues for at least half of the frame's increase
  wait    the frame waited at the server, and one link of its path was congested for at least half of that time: a packet,
          of anybody, was waiting there for more than 5 ms in total, or one was dropped less than 50 ms before
  cca     the frame waited at the server, and the network was free: the congestion controller held it back
  other   none of these: injected loss or jitter
From them an episode is cut into parts of at least 200 ms:
  network       drop, queue or wait
  recovering    cca after a network part, a drop or a long queue in the same episode, or less than 1 s after network
                congestion: the network is free again, the sender still slow
  slow sender   cca with no such congestion before it
  other
`start` is what started the episode: the cause of the first part, or network when a real drop or queue (the first two causes,
not `wait`: the keyframes of all clients make a short queue every second) in its first 200 ms left the sender slow. "not checked": a link that can queue has no usable packet records.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
import pandas as pd

from evaluation.truth import common as C
from evaluation.truth import congestion as G
from quiclab import router_trace as rt
from quiclab.config.scenario import load_scenario
from quiclab.config.schema import load_topology
from quiclab.runtime import node_loopback_ips

BUSY_SHARE = 0.5         # of the frame's wait at the server: the keyframes of all clients make a short queue every second
DROP_MS = 50.0           # a link stays congested this long after a drop: the queue may be short then (PIE, RED)
BUSY_MS = 5.0            # a packet that waited longer met a queue (CoDel's target, RFC 8289)
MATCH_MIN = 0.95         # share of the client's router packets that must be recognised
KINDS = ("drop", "queue", "wait", "cca", "other")
NETWORK = ("drop", "queue", "wait")
PARTS = ("network", "recovering", "slow sender", "other")
PART_S = 0.2             # the shortest part: HOLD of the label
JOIN_S = 1.0             # episodes closer than this are one congestion (user, 2026-12-25; also in the scorer)
FIELDS = ("run_id", "client_id", "t_onset", "t_end", "late_frames", *KINDS, "network_share", "start",
          *(f"{x.replace(' ', '_')}_s" for x in PARTS))
PART_FIELDS = ("run_id", "client_id", "t_start", "t_end", "cause")


def frame_cause(sent_ms: np.ndarray, wait_ms: np.ndarray, dropped: np.ndarray, mine: np.ndarray, sizes: np.ndarray,
                frame_size: int, ready_ms: float, increase_ms: float, cancelled_ms: float | None,
                busy: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]]) -> tuple[str, np.ndarray | tuple[str, str] | None]:
    """All packets of the client in send order: send time, total wait in routers, dropped by one. mine: positions of the
    frame's packets, resends too. increase_ms: inf when the frame never arrived; then cancelled_ms or None.
    busy: the links of the path and when each was congested (busy_times). Returns the cause and what shows it: the positions
    of the packets for drop and queue, the link for wait."""
    if dropped[mine].any():
        return "drop", mine[dropped[mine]]
    through = np.cumsum(sizes[mine])
    full = np.searchsorted(through, frame_size)              # the packet with which all bytes had left once
    if full < len(mine):
        left = sent_ms[mine[full]]
    else:
        left = cancelled_ms if cancelled_ms is not None else sent_ms[mine[-1]] if len(mine) else ready_ms
    held = max(left - ready_ms, 0.0)                          # waiting at the server
    arrived = math.isfinite(increase_ms)
    routers = 0.0
    if arrived and len(mine):
        last = mine[np.argmax(sent_ms[mine] + wait_ms[mine])]
        routers = wait_ms[last]
        if routers >= increase_ms / 2:
            return "queue", np.array([last])
    if held + routers < (increase_ms / 2 if arrived else BUSY_MS):
        return "other", None
    if held:
        share = {hop: overlap(times, ready_ms, left) / held for hop, times in busy.items()}
        link = max(share, key=share.get, default=None)
        if link and share[link] >= BUSY_SHARE:
            return "wait", link
    return "cca" if held >= routers else "other", None


def busy_times(enq_ms: np.ndarray, deq_ms: np.ndarray, wait_ms: np.ndarray, drops_ms: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """When a link was congested: (starts, ends), apart and in order. Every packet that waited more than BUSY_MS counts from
    entering to leaving the queue, every drop for DROP_MS"""
    long = wait_ms > BUSY_MS
    a, b = np.r_[enq_ms[long], drops_ms], np.r_[deq_ms[long], drops_ms + DROP_MS]
    if not len(a):
        return a, b
    order = np.argsort(a, kind="stable")
    a, b = a[order], np.maximum.accumulate(b[order])
    first = np.flatnonzero(np.r_[True, a[1:] > b[:-1]])
    return a[first], b[np.r_[first[1:] - 1, len(a) - 1]]


def overlap(times: tuple[np.ndarray, np.ndarray], x: float, y: float) -> float:
    """How much of x..y lies in the times (busy_times)"""
    a, b = times
    i, j = np.searchsorted(b, x), np.searchsorted(a, y)
    return float(np.maximum(np.minimum(b[i:j], y) - np.maximum(a[i:j], x), 0).sum())


def frame_link(kind: str, shown_by: np.ndarray, hops: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]]) -> tuple[str, str]:
    """The link that made the frame late. hops: (wait ms, dropped) per packet at every link of the path. drop: where its
    packets were dropped; queue: where its last packet waited longest"""
    def score(hop):
        wait, dropped = hops[hop][0][shown_by], hops[hop][1][shown_by]
        return dropped.sum() if kind == "drop" else 0, wait.sum()
    return max(hops, key=score)


def merge_short(runs: list[list], t_end: float) -> list[list]:
    """Pieces [start, word] in time order, gap-free up to t_end, until none is shorter than PART_S: the shortest goes to the
    one before it, the first to the one after it"""
    while len(runs) > 1:
        length = np.diff([x[0] for x in runs] + [t_end])
        i = int(np.argmin(length))
        if length[i] >= PART_S:
            break
        if i == 0:
            runs[1][0] = runs[0][0]
        del runs[i]
        runs = [x for n, x in enumerate(runs) if n == 0 or x[1] != runs[n - 1][1]]
    return runs


def parts_of(kinds: list[str], known: np.ndarray, t_onset: float, t_end: float, after_network: bool) -> list[tuple[float, float, str]]:
    """The parts of an episode. kinds, known: cause and decision time of its late frames; after_network: network
    congestion ended less than JOIN_S before it"""
    runs: list[list] = []                    # [start, cause]
    for kind, t in zip(kinds, known):
        word = "network" if kind in NETWORK else kind
        if not runs or runs[-1][1] != word:
            runs.append([float(t) if runs else t_onset, word])
    runs = merge_short(runs, t_end)
    first = next((float(t) for kind, t in zip(kinds, known) if kind in ("drop", "queue")), math.inf)
    ends = [x[0] for x in runs[1:]] + [t_end]
    # a drop or a long queue in the first 200 ms of a part, too short for a part of its own, still came first
    first = min([first] + [a for a, word in runs if word == "network"])
    return [(a, b, word if word != "cca" else "recovering" if after_network or first < a + PART_S else "slow sender")
            for (a, word), b in zip(runs, ends)]


def router_waits(run: Path, topo, scen, zero_mono_ns: int, flows: dict[str, list[tuple[str, str]]]):
    """({client: {hop: (wait ms, dropped) per packet of its sender log}}, {client: why it cannot be checked},
    {hop: when it was congested, run time in ms})"""
    with (run / rt.TRACE_DIR / "interfaces.csv").open() as f:
        hop_of = {r["iface"]: tuple(r["hop"].split("->")) for r in C.csv.DictReader(f)}
    ips = node_loopback_ips(topo)
    ends = {s: (topo.subscribers[s].connects_to, ips[topo.subscribers[s].connects_to], ips[s]) for s in flows}
    matched = rt.match_run(run, rt.trace_tables(run, list(hop_of)), ends)
    out, unusable, busy = {}, {}, {}
    for s, hops in flows.items():
        n = len(rt.read_sender_packets(run / "publishers" / ends[s][0] / f"{s}-pkts.csv"))
        out[s] = {}
        for hop in hops:
            out[s][hop] = np.zeros(n), np.zeros(n, bool)
            limited = any(math.isfinite(rate) for _, rate in rt.capacity_timeline(scen, hop))
            if limited and hop not in hop_of.values():
                unusable[s] = f"no packet records of {hop[0]} -> {hop[1]}"
    for (iface, s), m in matched.items():
        if m["rate"] < MATCH_MIN:
            unusable[s] = f"{iface}: only {m['rate']:.0%} of the packets recognised"
    for iface, table in rt.trace_tables(run, list(hop_of)):
        delays = rt.delay_timeline(scen, hop_of[iface])
        enq, deq, gone = (table[c].to_numpy(np.int64) for c in ("t_enq_ns", "t_deq_ns", "t_drop_ns"))
        through, lost = (enq >= 0) & (deq >= 0), (table["kind"] == "drop").to_numpy()
        ms = lambda t: (t - zero_mono_ns) / 1e6  # noqa: E731
        busy[hop_of[iface]] = busy_times(ms(enq[through]), ms(deq[through]), (deq - enq)[through] / 1e6 - rt.step_at(
            delays, ms(enq[through]) / 1e3), ms(np.sort(gone[lost])))
        for s in flows:
            if (iface, s) not in matched:
                continue
            m = matched[iface, s]
            ok = m["idx"] >= 0
            rows, idx = table.loc[m["row"][ok]], m["idx"][ok]
            enq, deq = rows["t_enq_ns"].to_numpy(np.int64), rows["t_deq_ns"].to_numpy(np.int64)
            wait = (deq - enq) / 1e6 - rt.step_at(delays, (enq - zero_mono_ns) / 1e9)      # without the delay added there
            wait, drop = np.where((enq >= 0) & (deq >= 0), np.maximum(wait, 0), 0), (rows["kind"] == "drop").to_numpy()
            out[s][hop_of[iface]][0][idx] += wait
            out[s][hop_of[iface]][1][idx] |= drop
    return out, unusable, busy


def compute(run: Path, p: G.Params = G.Params()) -> tuple[list[dict], list[dict]]:
    """(episodes, parts)"""
    return with_links(run, p)[:2]


def with_links(run: Path, p: G.Params = G.Params()) -> tuple[list[dict], list[dict], dict]:
    """(episodes, parts, {client: [(decision time, link) of every late frame with a network cause]}): for the groups"""
    run = Path(run)
    topo = load_topology(run / "topology.yaml")
    scen = load_scenario(run / "scenario.yaml", topo)
    flows = {s: C._path_hops(topo, sub.connects_to, s) for s, sub in topo.subscribers.items()}
    epoch = pd.read_csv(run / "events.csv").iloc[0]
    zero_mono = int(epoch.applied_mono_ns) - round(float(epoch.applied_s) * 1e9)
    zero_unix = int(epoch.applied_unix_ns) / 1e6 - float(epoch.applied_s) * 1e3         # ms
    health = rt.read_health(run)
    bad = "" if health.get("gt_q_invalid") == "0" else "invalid router records"
    if not bad:
        routers, unusable, busy = router_waits(run, topo, scen, zero_mono, flows)
    rows, parts, links = [], [], {}
    for s, session in G.load(run, p).items():
        normal = G.normal_of(session, p)
        if normal is None:
            continue
        episodes, _ = G.label(session, normal, p)
        if not episodes:
            continue
        base = {"run_id": run.name, "client_id": s}
        times = [{"t_onset": round(e["t_onset"], 6), "t_end": round(e["t_end"], 6), "late_frames": e["late_frames"]} for e in episodes]
        if bad or s in unusable:
            rows += [base | t | {"start": "not checked"} for t in times]
            parts += [base | {"t_start": t["t_onset"], "t_end": t["t_end"], "cause": "not checked"} for t in times]
            continue
        pub = run / "publishers" / topo.subscribers[s].connects_to
        frames = pd.read_csv(pub / f"{s}-frames.csv", index_col="index")
        drops = pd.read_csv(pub / f"{s}-drops.csv", index_col="index")
        pkts = pd.read_csv(pub / f"{s}-pkts.csv", dtype={"streams": str})
        sent = pkts.send_mono_us.to_numpy() / 1e3 - zero_mono / 1e6
        sizes = pkts["size"].to_numpy()
        of: dict[int, list[int]] = {}                        # stream -> positions of its packets
        for i, streams in enumerate(pkts.streams.fillna("")):
            for x in filter(None, streams.split(";")):
                of.setdefault(int(x), []).append(i)
        wait = np.sum([w for w, _ in routers[s].values()], axis=0)
        dropped = np.any([d for _, d in routers[s].values()], axis=0)
        path = {hop: busy[hop] for hop in flows[s] if hop in busy}
        known = np.maximum.accumulate(np.minimum(session.recv, session.send + normal + p.late_ms / 1000))
        network_end = -math.inf
        for e, t in zip(episodes, times):
            kinds = []
            for i in e["late"]:
                k = int(session.index[i])
                f = (frames if k in frames.index else drops).loc[k]
                cancelled = drops.t_us[k] / 1e3 - zero_unix if k in drops.index else None
                kind, shown_by = frame_cause(sent, wait, dropped, np.array(of.get(int(f.stream), []), int), sizes, int(f["size"]), session.send[i] * 1e3,
                              (session.recv[i] - session.send[i] - normal) * 1e3, cancelled, path)
                kinds.append(kind)
                if kind in NETWORK:
                    link = shown_by if kind == "wait" else frame_link(kind, shown_by, routers[s])
                    links.setdefault(s, []).append((round(float(known[i]), 6), "->".join(link)))
            n = {x: kinds.count(x) for x in KINDS}
            cut = parts_of(kinds, known[e["late"]], e["t_onset"], e["t_end"], e["t_onset"] - network_end < JOIN_S)
            start = "network" if cut[0][2] == "recovering" and e["t_onset"] - network_end >= JOIN_S else cut[0][2]
            network_end = max([network_end] + [b for _, b, word in cut if word in ("network", "recovering")])
            seconds = {f"{x.replace(' ', '_')}_s": round(sum(b - a for a, b, word in cut if word == x), 3) for x in PARTS}
            rows.append(base | t | n | {"network_share": round(sum(n[x] for x in NETWORK) / len(kinds), 3), "start": start} | seconds)
            parts += [base | {"t_start": round(a, 6), "t_end": round(b, 6), "cause": word} for a, b, word in cut]
    return rows, parts, links


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, help="output folder (one run only); default <RUN>/truth")
    a = ap.parse_args()
    if a.out and len(a.runs) > 1:
        ap.error("--out takes one run")
    for run in a.runs:
        out = a.out or run / "truth"
        episodes, parts = compute(run)
        C.write_csv(out / "congestion-cause.csv", episodes, FIELDS)
        C.write_csv(out / "congestion-cause-parts.csv", parts, PART_FIELDS)
        print(out)


if __name__ == "__main__":
    main()
