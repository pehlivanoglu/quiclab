"""Hayes et al. 2020, Section VI-A (TEACUP testbed), on QuicLab's Mininet runner.

    .venv/bin/python baselines/hayes-2020/scenarios.py list
    .venv/bin/python baselines/hayes-2020/scenarios.py validate [CASE] [--seed N]
    .venv/bin/python baselines/hayes-2020/scenarios.py run CASE [--seed N]      # the user starts runs
    .venv/bin/python baselines/hayes-2020/scenarios.py smoke CASE [--seed N]    # 40 s wiring check

Fig. 1 as published: two test sources, each with its own 10 Mb/s access link (A, B), a common 25 Mb/s
link C to one sink, 50 ms one-way base delay (100 ms base RTT), symmetric links. Each source is its own
video server (publisher) with two measured flows, so the ACKs of the A flows return over A and those of
the B flows over B, and each server can run SBD on its own two flows.

Measured flows: QuicLab's video sender with the system defaults (QUIC, frame by frame, 30 fps, one
stream per GOP); CCA NewReno, the paper's (TCP NewReno). Background, per access link to the sink: four
exponential (Poisson) UDP flows and one Pareto-ON / exponential-OFF UDP source, ~80 % of the access link
on average. Queues: pfifo, 0.5 / 1 / 2 BDP at A, B and C (both directions).
`-reverse`: the paper's configuration, extra background on the ACK return path at C, 90 % on average.
A case and its `-reverse` twin are paired: same seed, same forward schedule, same capacities; only the
reverse background differs.
"""
import argparse
from pathlib import Path
import random
import subprocess
import sys
import uuid

import yaml

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from v3_suite import UDP_WIRE  # noqa: E402  (read-only: tc bytes per UDP payload byte at 1200 B)

PREFIX = "Hayes-2020-"
DURATION_S = 400            # Fig. 2 shows t = 50 .. 400 s
ACCESS_MBPS, COMMON_MBPS = 10.0, 25.0
OWD_MS = 50.0
BASE_RTT_S = 2 * OWD_MS / 1000
PKT_B = 1000                # the paper's packet size; BDP queues are counted in these
# Background per access link: ~80 % of 10 Mb/s (paper). Split between the steady Poisson flows and the
# heavy-tailed ON/OFF source is not published: local choice 6 + 2 Mb/s (burst peak 4 Mb/s, mean ON 2 s,
# mean OFF 2 s, Pareto shape 1.5).
STEADY_MBPS, BURST_PEAK_MBPS, MEAN_ON_S, MEAN_OFF_S, PARETO_SHAPE = 6.0, 4.0, 2.0, 2.0, 1.5
REVERSE_LOAD = 0.90         # of C, on the ACK path (paper); distribution not published: Poisson
VIDEO_KBPS = 1400           # per measured flow; the paper's flows are greedy TCP (see README)
CASES = {f"TEACUP-{q}bdp{'-reverse' if rev else ''}": (q, rev) for q in (0.5, 1, 2) for rev in (False, True)}


def wire(mbps: float, packet_b: int) -> float:
    """Payload rate that puts `mbps` on the wire for UDP packets of packet_b bytes."""
    return mbps / ((packet_b + 20 + 8 + 14) / packet_b)


def bdp_packets(mbps: float, factor: float) -> int:
    return max(2, round(factor * mbps * 1e6 * BASE_RTT_S / (8 * PKT_B)))


def onoff_periods(rng: random.Random, duration: float) -> list[list[float]]:
    """Pareto ON (mean MEAN_ON_S), exponential OFF (mean MEAN_OFF_S), random initial phase."""
    scale = MEAN_ON_S * (PARETO_SHAPE - 1) / PARETO_SHAPE
    periods, t = [], rng.uniform(0, MEAN_OFF_S)
    while t < duration:
        on = min(duration - t, scale * rng.paretovariate(PARETO_SHAPE))
        periods.append([round(t, 6), round(on, 6)])
        t += on + rng.expovariate(1 / MEAN_OFF_S)
    return periods


def teacup(factor: float, reverse: bool, seed: int, duration: float) -> tuple[dict, dict, dict]:
    rng = random.Random(seed)   # drawn in the same order with and without `reverse`: paired schedules
    phase_rng = random.Random(f"{seed}/phase")
    sym = lambda mbps: {"forward": {"bandwidth_mbps": mbps}, "reverse": {"bandwidth_mbps": mbps}}  # noqa: E731
    pubs, subs, links, cond, queues, senders, receivers, routes, events, members = {}, {}, [], [], {}, [], [], {}, [], {}

    def link(a, b, spec=None):
        links.append({"from": a, "to": b})
        if spec:
            cond.append({"from": a, "to": b, **spec})

    def queue(a, b, packets):
        queues.setdefault(a, {"egress": {}})["egress"][b] = {"aqm": "pfifo", "queue_limit_packets": packets}

    for src, acc in (("src1", "ra"), ("src2", "rb")):
        # independent sources: own video seed per server, own keyframe phase per flow (drawn from a separate
        # generator, so the background schedules stay paired across variants)
        pubs[src] = {"cc_algo": "newreno", "ladder_kbps": [VIDEO_KBPS], "seed": seed * 10 + int(src[-1])}
        link(src, acc)                                   # host to its access router, unshaped
        link(acc, "rm", sym(ACCESS_MBPS))                # A or B
        queue(acc, "rm", bdp_packets(ACCESS_MBPS, factor))
        queue("rm", acc, bdp_packets(ACCESS_MBPS, factor))
    link("rm", "rs", sym(COMMON_MBPS))                   # C
    queue("rm", "rs", bdp_packets(COMMON_MBPS, factor))
    queue("rs", "rm", bdp_packets(COMMON_MBPS, factor))
    for src, acc, name in (("src1", "ra", "A"), ("src2", "rb", "B")):
        flows = []
        for k in range(2):
            sid = f"s{src[-1]}{k + 1}"
            subs[sid] = {"connects_to": src, "rate_kbps": VIDEO_KBPS, "phase_ms": phase_rng.randrange(0, 1000, 10)}
            link("rs", sid, {"forward": {"delay_ms": OWD_MS}, "reverse": {"delay_ms": OWD_MS}})
            flows.append(sid)
        members[name] = {"edge": [acc, "rm"], "direction": "forward", "flows": flows}
        tx, rx = f"tx-{name.lower()}", f"rx-{name.lower()}"
        senders.append(tx)
        receivers.append(rx)
        link(tx, acc, sym(1000.0))
        link("rs", rx, sym(1000.0))
        routes[f"bg-{name.lower()}"] = {"path": [tx, acc, "rm", "rs", rx]}
        events.append({"at_s": 0, "type": "bg", "id": f"steady-{name.lower()}", "route": f"bg-{name.lower()}",
                       "duration_s": duration, "process": "poisson", "rate_mbps": round(wire(STEADY_MBPS, PKT_B), 4),
                       "flow_weights": [1.0] * 4, "packet_size_bytes": PKT_B, "seed": rng.randrange(1, 10**6)})
        events.append({"at_s": 0, "type": "bg", "id": f"bursty-{name.lower()}", "route": f"bg-{name.lower()}",
                       "duration_s": duration, "process": "poisson",
                       "rate_mbps": round(wire(BURST_PEAK_MBPS, PKT_B), 4), "packet_size_bytes": PKT_B,
                       "seed": rng.randrange(1, 10**6), "periods": onoff_periods(rng, duration)})
    members["C"] = {"edge": ["rm", "rs"], "direction": "forward", "flows": sorted(subs)}
    members["C-reverse"] = {"edge": ["rs", "rm"], "direction": "reverse", "flows": sorted(subs)}
    senders.append("tx-rev")
    receivers.append("rx-rev")
    link("tx-rev", "rs", sym(1000.0))
    link("rm", "rx-rev", sym(1000.0))
    routes["ack-path"] = {"path": ["tx-rev", "rs", "rm", "rx-rev"]}
    rev_seed = rng.randrange(1, 10**6)                   # drawn in both variants: pairing
    if reverse:
        events.append({"at_s": 0, "type": "bg", "id": "ack-load", "route": "ack-path", "duration_s": duration,
                       "process": "poisson", "rate_mbps": round(wire(REVERSE_LOAD * COMMON_MBPS, PKT_B), 4),
                       "flow_weights": [1.0] * 9, "packet_size_bytes": PKT_B, "seed": rev_seed})
    routers = {}
    for r in ("ra", "rb", "rm", "rs"):
        routers[r] = {"queue_metrics": {"enabled": True, "interval_ms": 25, "queue_interval_ms": 5}}
    topo = {"publishers": pubs, "subscribers": subs, "routers": routers, "links": links,
            "traffic": {"senders": [{"id": x} for x in senders], "receivers": [{"id": x} for x in receivers],
                        "routes": routes}}
    scen = {"duration_s": duration,
            "link_defaults": {d: {"bandwidth_mbps": 1000} for d in ("forward", "reverse")},
            "links": cond, "routers": queues,
            "events": sorted(events, key=lambda e: e["at_s"])}
    return topo, scen, members


def write(name: str, seed: int, smoke: bool) -> Path:
    factor, reverse = CASES[name]
    topo, scen, members = teacup(factor, reverse, seed, 40.0 if smoke else DURATION_S)
    folder = BASE / "configs" / (PREFIX + name + ("-smoke" if smoke else "")) / str(seed)
    folder.mkdir(parents=True, exist_ok=True)
    for key, data in (("topology", topo), ("scenario", scen), ("membership", members)):
        (folder / f"{key}.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    return folder


def main() -> None:
    names = [PREFIX + c for c in CASES]
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("action", choices=["list", "validate", "run", "smoke"])
    p.add_argument("name", nargs="?", choices=names)
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args()
    if a.action == "list":
        print("\n".join(names))
        return
    if a.action in ("run", "smoke") and not a.name:
        p.error("run / smoke need a case")
    for name in [a.name] if a.name else names:
        folder = write(name[len(PREFIX):], a.seed, a.action == "smoke")
        cmd = [sys.executable, "-m", "quiclab", "--runs-dir", str(BASE / "runs"),
               "validate" if a.action == "validate" else "run",
               "-c", str(folder / "topology.yaml"), "-s", str(folder / "scenario.yaml")]
        if a.action == "validate":
            subprocess.run(cmd, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
            print("valid", folder.relative_to(BASE))
            continue
        run_id = f"{folder.parent.name}-s{a.seed}-{uuid.uuid4().hex[:8]}"
        try:
            subprocess.run([*cmd, "--run-id", run_id], cwd=ROOT, check=True)
        finally:
            run_dir = BASE / "runs" / run_id
            if run_dir.is_dir():
                (run_dir / "membership.yaml").write_text((folder / "membership.yaml").read_text())
        # ground truths of both papers, into the run folder (quiclab/truth)
        sys.path.insert(0, str(ROOT))
        from truth import gt_flowbot, gt_hayes
        gt_flowbot.write(run_dir)
        gt_hayes.write(run_dir)


if __name__ == "__main__":
    main()
