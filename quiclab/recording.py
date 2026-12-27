"""Is a finished run a sound recording? (user, 2026-12-24; extended 2026-12-25)

Asks whether the planned run took place and was written down completely, never what came out of it: a congested or
strange run is sound. The one check for every experiment; a faulty run is recorded again.
In the 2026-12-21 campaign slow disk writes caused sending pauses and lost tracer events in 226 of 250 runs, and
nothing reported the pauses.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import numpy as np

from .config.scenario import load_scenario
from .config.schema import load_topology
from .runtime import edge_interfaces

PAUSE_S = 0.25       # longest silence with 11 clients: 0.047 s; with 4 clients on an overloaded link: 0.153 s (2026-12-26)
WARMUP_S = 5.0       # clients are still starting
# Normal values of the 28 runs up to 2026-12-25 in brackets.
EVENT_LATE_S = 0.1   # [3 ms]
START_S = 5.0        # from connecting to the first frame [2.9 s, on a congested path]
TAIL_S = 1.0         # a log may end this long before its client does [0.05 s]
SENT_SHARE = 0.9     # of the planned UDP cross traffic [0.96]
LINK_OK_SHARE = 0.95 # of the 20 ms windows of a busy link within 5 % of its rate [0.998]
RATE_SHARE = 0.1     # the mean video rate may differ this much from the plan [0.04]
CLOCK_US = 1000      # the wall clock against the monotonic clock over a run [8 us]
SETTLE_S = 5.0       # a frame whose last packet left this long before its client's end must have arrived or been cancelled
NORMAL_MS = 50       # a client's normal latency above its path's planned delay [0-24]
CPU_IDLE = 0.1       # of the host, in its busiest second [0.67]
SENDER_LOGS = ("frames", "drops", "cc", "acks", "applimited", "pkts", "pktacks")


def send_times(run_dir: Path) -> tuple[np.ndarray, float]:
    """(sorted send times of all clients' packets, end of the scenario), seconds since the run epoch"""
    import pandas as pd
    with (run_dir / "events.csv").open() as f:
        at = {e["event"]: int(e["applied_mono_ns"]) / 1e3 for e in csv.DictReader(f) if e["event"] in ("epoch", "end")}
    files = sorted((run_dir / "publishers").glob("*/*-pkts.*"))
    if not files:
        raise FileNotFoundError(f"{run_dir}: no sender packet log")
    c = ["send_mono_us"]
    t = np.concatenate([(pd.read_parquet(p, columns=c) if p.suffix == ".parquet" else pd.read_csv(p, usecols=c))
                       .send_mono_us.to_numpy(float) for p in files])
    return (np.sort(t) - at["epoch"]) / 1e6, (at["end"] - at["epoch"]) / 1e6


def pauses(t: np.ndarray, lo: float, hi: float) -> list[tuple[float, float]]:
    """(last packet before, first packet after) of every silence longer than PAUSE_S"""
    t = t[(t >= lo) & (t <= hi)]
    return [(float(t[i]), float(t[i + 1])) for i in np.flatnonzero(np.diff(t) > PAUSE_S)]


def simulated(run: Path) -> bool:
    return (run / "sim" / "meta.json").exists()


def _simulator(run: Path) -> list[str]:
    """In place of _host and _network: a simulation has no machine that can be too slow. Its network is made from the scenario itself"""
    with (run / "gtq-health.csv").open() as f:
        health = {r[0]: r[1] for r in csv.reader(f) if len(r) > 1}
    why = [f"router trace: {health.get('invalid_reasons')}"] if health.get("gt_q_invalid") != "0" else []
    late = json.loads((run / "sim" / "meta.json").read_text()).get("late_arrivals")
    return why + [f"{late} packets were written down too late (sim/meta.json)"] * (late != 0) + _traces(run)


def _traces(run: Path) -> list[str]:
    with (run / "router-trace" / "interfaces.csv").open() as f:
        return [f"no packet trace of {r['iface']}" for r in csv.DictReader(f)
                if not any((run / "router-trace").glob(f"{r['iface']}-packets.*"))]


def _host(run: Path) -> list[str]:
    """The machine and the router tracer."""
    with (run / "gtq-health.csv").open() as f:
        health = {r[0]: r[1] for r in csv.reader(f) if len(r) > 1}
    why = []
    if health.get("tracer_started") != "1" or health.get("tracer_stopped_clean") != "1":
        why.append("the router tracer did not run cleanly")
    if health.get("lost_events") != "0":
        why.append(f"{health.get('lost_events')} tracer events lost")
    if health.get("gt_q_invalid") != "0" or health.get("invalid_reasons"):
        why.append(f"router trace: {health.get('invalid_reasons')}")
    for key, v in health.items():
        if key.endswith(".win20_within5") and v and float(v) < LINK_OK_SHARE:
            why.append(f"{key.split('.')[0]} kept its planned rate in only {float(v):.0%} of the time")
    if not health.get("cpu_idle_min") or float(health["cpu_idle_min"]) < CPU_IDLE:
        why.append(f"host CPU idle only {health.get('cpu_idle_min') or '(unknown)'} in the busiest second")
    why += _traces(run)
    t, end = send_times(run)
    p = pauses(t, WARMUP_S, end)
    if p:
        why.append(f"{len(p)} sending pause(s), longest {max(b - a for a, b in p):.2f} s")
    return why


_UNIT = {"us": 1e-3, "ms": 1, "s": 1e3, "Kbit": 1e-3, "Mbit": 1, "Gbit": 1e3, "bit": 1e-6, "%": 1, "": 1, "p": 1, "b": 1, "Kb": 1024, "Mb": 1024**2}


def _installed(text: str) -> dict:
    """The settings in `tc qdisc show` + `tc class show` of one interface: ms, Mb/s, percent, packets or bytes"""
    out: dict = {}

    def number(words: str, line: str) -> float | None:
        m = re.search(words + r" ([\d.]+)(us|ms|s|[KMG]?bit|[KM]?b|%|p)?(?=\s|$)", line)
        return float(m[1]) * _UNIT[m[2] or ""] if m else None

    for line in text.splitlines():
        kind = line.split()[1] if len(line.split()) > 1 else ""
        if line.startswith("class htb"):
            out["bandwidth"] = number("rate", line)
        elif line.startswith("qdisc netem"):
            jitter = re.search(r"delay \S+\s+([\d.]+)(us|ms|s)\b", line)
            out |= {"delay": number("delay", line) or 0, "loss": number("loss", line) or 0, "ordered": " rate " in line,
                    "jitter": float(jitter[1]) * _UNIT[jitter[2]] if jitter else 0}
        elif line.startswith("qdisc") and " 20: " in line:
            out |= {"queue": kind, "limit": number("limit", line), "ecn": bool(re.search(r"\becn\b", line)),
                    "red min": number("min", line), "red max": number("max", line)}
    return out


def _network(run: Path, topology, scenario) -> list[str]:
    """What tc reported at the start is what the scenario asks for, on both ends of every link. tc prints
    times with three digits (122.273 ms as 122ms) and not the jitter's distribution, which is therefore not checked.
    Changes during the run are in _events and in the link rate."""
    from .orchestrator.mininet_backend import bdp_queue_limit
    blocks = {}
    for block in (run / "qdiscs.txt").read_text().split("== ")[1:]:
        head, _, text = block.partition("\n")
        blocks[tuple(head.split())] = _installed(text)
    why = []
    for edge, link in zip(edge_interfaces(topology), topology.links):
        for node, peer, iface, spec in zip((edge.a, edge.b), (edge.b, edge.a), (edge.a_iface, edge.b_iface),
                                           scenario.initial_link(link.from_, link.to)):
            if (node, iface) not in blocks:
                why.append(f"{node} -> {peer}: settings not recorded")
                continue
            want = {"bandwidth": spec.bandwidth_mbps, "delay": spec.delay_ms or 0, "jitter": spec.jitter_ms or 0,
                    "loss": spec.loss_pct or 0, "ordered": spec.jitter_keep_order, "queue": None}
            if node in topology.routers and (q := scenario.router_queue(node).on(peer)).aqm:
                want["queue"] = q.aqm.value
                limit = bdp_queue_limit(topology, scenario, (node, peer), spec, q.queue_limit_bdp) if q.queue_limit_bdp else q.queue_limit_packets
                if limit and q.aqm.value != "cake":
                    want["limit"] = limit * (1500 if q.aqm.value == "red" else 1)      # RED's limit is in bytes
                if q.aqm.value in ("red", "codel", "pie", "fq_codel"):
                    want["ecn"] = q.ecn is not False
                if q.aqm.value == "red":
                    want |= {f"red {x}": v for x, v in (("min", q.red_min_bytes), ("max", q.red_max_bytes)) if v}
            has = {"bandwidth": None, "delay": 0, "jitter": 0, "loss": 0, "ordered": False, "queue": None} | blocks[node, iface]
            for key, w in want.items():
                h = has.get(key)
                same = abs(h - w) <= 0.005 * w if isinstance(w, (int, float)) and isinstance(h, (int, float)) else h == w
                if not same:
                    why.append(f"{node} -> {peer}: {key} is {h}, planned {w}")
    return why


def _events(rows: list[dict]) -> list[str]:
    """Every planned event took effect, on time."""
    why = []
    for e in rows:
        if e["status"] != "applied":
            why.append(f"{e['event']} at {e['at_s']} s: {e['status']} {e['error']}".rstrip())
        elif e["at_s"] and e["event"] not in ("epoch", "end") and float(e["applied_s"]) - float(e["at_s"]) > EVENT_LATE_S:
            why.append(f"{e['event']} at {e['at_s']} s came {float(e['applied_s']) - float(e['at_s']):.1f} s late")
    return why


def _clients(run: Path, topology, scenario, zero_us: float, zero_mono_us: float, end: float) -> list[str]:
    """Every client got the planned video from the planned CCA, and was logged on both sides for as long as it was
    connected. zero_us, zero_mono_us: run time 0 on the wall clock and on the monotonic clock"""
    import pandas as pd
    why = []
    for sid, sub in topology.subscribers.items():
        pub = run / "publishers" / sub.connects_to
        need = [pub / f"{sid}-{x}.csv" for x in SENDER_LOGS] + [run / "clients" / f"{sid}-{x}.csv" for x in ("frames", "playback")]
        missing = [f"{p.parent.name}/{p.name}" for p in need if not p.exists()]
        if missing:
            why.append(f"{sid}: no {', '.join(missing)}")
            continue
        joined, left = scenario.presence(sid)
        stop = end if left is None else left
        frames = pd.read_csv(pub / f"{sid}-frames.csv", usecols=["index", "size", "send_us"])
        sent = (frames.send_us.to_numpy(float) - zero_us) / 1e6
        server = topology.publishers[sub.connects_to]
        got = pd.read_csv(run / "clients" / f"{sid}-frames.csv", usecols=["index"])
        play = pd.read_csv(run / "clients" / f"{sid}-playback.csv", usecols=["t_us", "frames"])
        if not len(sent) or not len(play) or sent[0] > joined + START_S:
            why.append(f"{sid}: no video in its first {START_S:g} s")
            continue
        # a planned pause at the very end: the video stops there
        last = min([stop] + [e.at_s for e in scenario.pauses() if e.subscriber == sid and e.at_s + e.duration_s > stop - 2])
        if sent[-1] < last - TAIL_S:
            why.append(f"{sid}: the server's last frame is at {sent[-1]:.1f} s, not {last:.1f}")
        heard = (float(play.t_us.iloc[-1]) - zero_us) / 1e6
        if heard < stop - TAIL_S:
            why.append(f"{sid}: the client's log ends at {heard:.1f} s, not {stop:.1f}")
        if len(got) != play.frames.iloc[-1]:
            why.append(f"{sid}: {len(got)} received frames logged, the client counted {play.frames.iloc[-1]}")
        used = set(pd.read_csv(pub / f"{sid}-cc.csv", usecols=["cc"]).cc)
        if used != {server.cc_algo}:
            why.append(f"{sid}: congestion control {', '.join(map(str, sorted(used))) or '(none)'}, planned {server.cc_algo}")
        rate = frames["size"].mean() * 8 * server.fps / 1000
        if abs(rate / sub.rate_kbps - 1) > RATE_SHARE:
            why.append(f"{sid}: video of {rate:.0f} kb/s, planned {sub.rate_kbps}")
        settled = set(frames["index"][sent < min(stop, last) - SETTLE_S])
        lost = settled - set(got["index"]) - set(pd.read_csv(pub / f"{sid}-drops.csv", usecols=["index"])["index"])
        if lost:        # on an overloaded link a frame can still be leaving at the end
            lost -= _leaving(pub, sid, zero_mono_us + (min(stop, last) - SETTLE_S) * 1e6)
        if lost:
            why.append(f"{sid}: {len(lost)} frame(s) neither arrived nor cancelled, first {min(lost)}")
    return why


def _leaving(pub: Path, sid: str, after_us: float) -> set[int]:
    """The frames of which a packet left later than that (monotonic us)"""
    import pandas as pd
    pkts = pd.read_csv(pub / f"{sid}-pkts.csv", usecols=["send_mono_us", "streams"], dtype={"streams": str})
    streams = {int(x) for s in pkts.streams[pkts.send_mono_us > after_us].dropna() for x in s.split(";") if x}
    frames = pd.read_csv(pub / f"{sid}-frames.csv", usecols=["index", "stream"])
    return set(frames["index"][frames.stream.isin(streams)])


def _traffic(run: Path, scenario) -> list[str]:
    """The planned cross traffic was sent: UDP by amount, TCP (which adapts) only that it ran."""
    import pandas as pd
    why = []
    for e in scenario.events:
        base = run / "traffic" / getattr(e, "id", "")
        if e.type == "flow":
            path = base.with_name(f"{e.id}.csv")
            rows = list(csv.DictReader(path.open())) if path.exists() else []
            if not rows or any(r["start_s"] == "error" for r in rows) or not sum(float(r["bytes"] or 0) for r in rows):
                why.append(f"traffic {e.id}: the iperf3 flow failed")
        elif e.type in ("ppbp", "bursts", "bg", "salvo"):
            flows, sent = (base.with_name(f"{e.id}-{x}.csv") for x in ("flows", "sent"))
            if not sent.exists():
                why.append(f"traffic {e.id}: no log")
                continue
            tcp = e.type == "salvo" or getattr(e, "process", "") == "tcp"
            # -flows.csv counts to the last packet; -sent.csv of runs before 2026-12-26 lacks the last bin
            amount = (pd.read_csv(flows).bytes if flows.exists() and not tcp else pd.read_csv(sent).sent_bytes).sum()
            plan = 0.0
            if not tcp:
                b = pd.read_csv(base.with_name(f"{e.id}-bursts.csv"))
                plan = float((b.rate_mbps * b.duration_s).sum()) * 1e6 / 8
            if amount <= 0 if tcp else amount < SENT_SHARE * plan:
                why.append(f"traffic {e.id}: sent {amount / 1e6:.2f} MB" + ("" if tcp else f" of {plan / 1e6:.2f}"))
    return why


def fault(run_dir: Path) -> str:
    """"" for a sound recording, else what is wrong with it. A check that cannot be made is a fault too."""
    run = Path(run_dir)
    try:
        topology = load_topology(run / "topology.yaml")
        scenario = load_scenario(run / "scenario.yaml", topology)
        with (run / "events.csv").open() as f:
            rows = list(csv.DictReader(f))
        start, end = (next(r for r in rows if r["event"] == x) for x in ("epoch", "end"))
        zero_us, zero_mono_us = (int(end[k]) / 1e3 - float(end["applied_s"]) * 1e6 for k in ("applied_unix_ns", "applied_mono_ns"))
        why = (_simulator(run) if simulated(run) else _host(run) + _network(run, topology, scenario)) + _events(rows) + _clients(run, topology, scenario, zero_us, zero_mono_us, float(end["applied_s"])) + _traffic(run, scenario)
        moved = [int(r["applied_unix_ns"]) - int(r["applied_mono_ns"]) for r in (start, end)]
        if abs(moved[1] - moved[0]) / 1e3 > CLOCK_US:
            why.append(f"the wall clock moved {(moved[1] - moved[0]) / 1e6:.1f} ms during the run")
        if not (run / "code.json").exists() or not json.loads((run / "code.json").read_text()).get("commit"):
            why.append("the code version is not recorded")
        if not (run / "truth" / "congestion.csv").exists():
            why.append("no congestion labels")
        return "; ".join(why)
    except Exception as e:  # noqa: BLE001  one unreadable run must not end the campaign; three in a row do
        return f"recording check failed: {e!r}"


def warnings(run_dir: Path, expect=()) -> list[str]:
    """What to look at in a sound run. Never a reason to record it again: that would pick the results.
    expect: (start s, end s, clients that should be congested) of the planned events"""
    run = Path(run_dir)
    from .orchestrator.mininet_backend import _path_hops
    topology = load_topology(run / "topology.yaml")
    scenario = load_scenario(run / "scenario.yaml", topology)
    delay = {}                                       # of every link direction (ms)
    for link in topology.links:
        there, back = scenario.initial_link(link.from_, link.to)
        delay[link.from_, link.to], delay[link.to, link.from_] = there.delay_ms or 0, back.delay_ms or 0
    out = []
    if not (run / "code.json").exists():
        out.append("older recording: network settings and code version were not written down")
    elif (code := json.loads((run / "code.json").read_text()))["changed"]:
        out.append(f"made with {len(code['changed'])} uncommitted file(s)")
    with (run / "truth" / "congestion-clients.csv").open() as f:
        for r in csv.DictReader(f):
            if r["status"] != "labelled":
                out.append(f"{r['client_id']}: {r['status']}")
                continue
            path = sum(delay[hop] for hop in _path_hops(topology, topology.subscribers[r["client_id"]].connects_to, r["client_id"]))
            if float(r["normal_ms"]) > path + NORMAL_MS:
                out.append(f"{r['client_id']}: normal latency {float(r['normal_ms']):.0f} ms on a path of {path:g} ms; "
                           "congested most of the time? Then its labels miss congestion")
            if r["client_id"].endswith("ctrl") and float(r["congested_s"]) > 0:
                out.append(f"{r['client_id']} shares no bottleneck but was congested for {r['congested_s']} s")
    with (run / "truth" / "congestion.csv").open() as f:
        episodes = [(r["client_id"], float(r["t_onset"]), float(r["t_end"])) for r in csv.DictReader(f)]
    for a, b, clients in expect:
        calm = sorted(set(clients) - {c for c, on, off in episodes if on < b + 1 and off > a})
        if calm:
            out.append(f"not congested at {a:g}-{b:g} s as planned: {', '.join(calm)}")
        still = sorted({c for c, on, off in episodes if on < a < off})
        if still:
            out.append(f"still congested from before when the event at {a:g} s starts: {', '.join(still)}")
    return out
