"""FlowBot's scenarios with QuicLab's QUIC video clients on Mininet: `experiments/run.py start flowbot-2023`."""

import random
from collections import deque
from pathlib import Path
import sys
import tempfile

import yaml

from scenarios import catalog, generate

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
sys.path.insert(0, str(ROOT))
from quiclab.campaign import Plan
from quiclab.exceptions import OrchestratorError
from quiclab.config.schema import load_topology
from quiclab.config.scenario import load_scenario
from quiclab.orchestrator.routing import addressed_links
from quiclab.runtime import TESTBED_NODES, node_loopback_ips


def path_between(graph, src, dst):
    todo = deque([[src]])
    seen = {src}
    while todo:
        path = todo.popleft()
        if path[-1] == dst:
            return path
        for neighbor in graph[path[-1]]:
            if neighbor not in seen:
                seen.add(neighbor)
                todo.append(path + [neighbor])
    raise ValueError("unreachable endpoints")


def export(plan, folder, cca, sim=False):
    """Write topology.yaml + scenario.yaml. sim=True: the form simulation/simlab/plan.py accepts (no forced
    subscriber paths, ECN explicitly off on CoDel/PIE as Linux's default, no Mininet address-pool checks)."""
    graph = {i: [] for i in range(len(plan.nodes))}
    subs = {}
    pubs = {}
    routers = {}
    links = []
    queues = {}
    events = []
    routes = {}
    senders = []
    receivers = []

    def link(a, b, cap=10000, delay=0):
        spec = {"bandwidth_mbps": cap, "delay_ms": delay}
        links.append({"from": a, "to": b, "forward": spec, "reverse": dict(spec)})

    def node(i):
        return f"n{i}"

    phase_rng = random.Random(f"{plan.seed}/phase")
    sources = {row[0] for row in plan.traffic}
    for a, b, cap, delay, label, aqm, limit in plan.links:
        graph[a].append(b)
        graph[b].append(a)
        link(node(a), node(b), cap, delay)
        for i in (a, b):
            if i not in sources:
                routers[node(i)] = {}
        if label != "-":
            queues.setdefault(node(a), {"egress": {}})["egress"][node(b)] = {
                "aqm": aqm.lower(),
                "queue_limit_packets": limit,
                **({"ecn": False} if sim else {}),
            }
            mean = plan.groups[label]["cross_mbps"]
            if mean:
                start = plan.nodes.index("CloudLab") if "CloudLab" in plan.nodes else a
                tx, rx = f"tx-{label.lower()}", f"rx-{label.lower()}"
                link(tx, node(start))
                link(node(b), rx)
                name = label.lower()
                senders.append({"id": tx})
                receivers.append({"id": rx})
                routes[name] = {
                    "path": [
                        tx,
                        *([node(start)] if start != a else []),
                        node(a),
                        node(b),
                        rx,
                    ]
                }
                events.append(
                    dict(
                        type="ppbp",
                        id=name,
                        route=name,
                        at_s=0,
                        duration_s=plan.duration,
                        mean_mbps=mean,
                        burst_mbps=10,
                        mean_burst_s=0.547,
                        hurst=plan.groups[label]["hurst"],
                        seed=plan.seed + len(events),
                    )
                )
    for src, dst, port, rate, start, stop in plan.traffic:
        pub = node(src)
        # independent servers and flows: own video seed per server, own keyframe phase per flow
        config = pubs.setdefault(pub, dict(cc_algo=cca, seed=plan.seed * 1000 + len(pubs), ladder_kbps=[]))
        kbps = round(1000 * rate)
        if kbps not in config["ladder_kbps"]:
            config["ladder_kbps"].append(kbps)
        sub = f"s{port}"
        link(node(dst), sub)
        subs[sub] = dict(connects_to=pub, rate_kbps=kbps, phase_ms=phase_rng.randrange(0, 1000, 10))
        if not sim:
            subs[sub]["path"] = [*(node(i) for i in path_between(graph, src, dst)), sub]
        events.extend(
            [
                dict(type="join", subscriber=sub, at_s=start),
                dict(type="leave", subscriber=sub, at_s=stop),
            ]
        )
    topo = dict(
        publishers=pubs,
        subscribers=subs,
        routers=routers,
        links=[{"from": s["from"], "to": s["to"]} for s in links],
    )
    if routes:
        topo["traffic"] = dict(senders=senders, receivers=receivers, routes=routes)
    for pub in pubs.values():
        pub["ladder_kbps"].sort()
    for router in queues:
        routers[router] = {
            "queue_metrics": {
                "enabled": True,
                "interval_ms": 25,
                "queue_interval_ms": 5,
            }
        }
    scene = dict(
        duration_s=plan.duration,
        links=links,
        routers=queues,
        events=sorted(events, key=lambda e: e["at_s"]),
    )
    for name, data in (("topology", topo), ("scenario", scene)):
        (folder / f"{name}.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    top = load_topology(folder / "topology.yaml")
    load_scenario(folder / "scenario.yaml", top)
    if not sim:
        if len(node_loopback_ips(top)) > TESTBED_NODES:
            raise OrchestratorError(f"more than {TESTBED_NODES} nodes")
        addressed_links(top)


def plans(seed: int, cca: str = "cubic") -> list[Plan]:
    """Every scenario that fits the testbed's address space"""
    out = []
    for name, case in catalog().items():
        plan = generate(case, seed)
        with tempfile.TemporaryDirectory() as tmp:
            try:
                export(plan, Path(tmp), cca)
            except OrchestratorError as error:
                print(f"left out: {name}: {error}")
                continue
            topology, scenario = (yaml.safe_load((Path(tmp) / f"{x}.yaml").read_text()) for x in ("topology", "scenario"))
        members = "subscriber,left,right\n" + "".join(f"s{port},{left},{right}\n" for port, left, right, *_ in plan.members)
        out.append(Plan(name, topology, scenario, info={"case": name, "cca": cca, "seed": seed}, files={"membership.csv": members}))
    return out
