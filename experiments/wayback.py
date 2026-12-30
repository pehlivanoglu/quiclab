"""Six scenarios of the emulation again, with a bad way back (docs/design/harder-tests.md). The user starts them. Test only.

    .venv/bin/python experiments/run.py plan emulation-wayback --repeat 2           # 12 runs
    .venv/bin/python experiments/run.py start emulation-wayback --repeat 2 --truth-only --background

Plan and seed are those of the scenario it is made from; ONLY the way from the clients to the server differs. The recording without it is the
twin with the same seed. All values are assumptions but the 250 ms, which a cable modem without queue management has under an upload.
The simulator has the same: experiments/simulation_hard.py. There, and in N4, the uploads are UDP, because the simulator has no other TCP.
"""
from __future__ import annotations

import copy
import random
from dataclasses import replace

from experiments import emulation
from experiments.parts import UDP_WIRE, packets, queue
from quiclab.campaign import Plan

QUEUE_MS, FAR_MS = 250, 10                               # of the upload line, and one way behind it
UPLOAD_S, STEP_S, STEP_MS = (5, 20), (5, 20), (40, 80)   # how long, and how much longer the way back gets
FREE_S, EVERY_S = 4, 30                                  # distance of a clear time window to the events; without events, one window in so much time
UDP_LOAD, UDP_FLOWS, TCP_FLOWS = 1.05, 10, 2             # of the upload line


def behind(p: Plan, router: str) -> list[str]:
    """The clients connected to a router"""
    return [x["to"] for x in p.topology["links"] if x["from"] == router and x["to"] in p.topology["subscribers"]]


def windows(p: Plan, seed: int, what: str, seconds: tuple[float, float]) -> list[tuple[float, float]]:
    """In turn during an event and in the clear time after one, so that the bad way back meets both; without events, spread over the run"""
    rng, end_s, out = random.Random(f"{what}-{p.name}-{seed}"), p.scenario["duration_s"], []
    slots = sorted((e["start_s"], e["end_s"]) for e in (*p.expect, *p.info.get("open", [])) if e["event"] != "calm")
    if not slots:
        spans = [(15 + EVERY_S * i, 15 + EVERY_S * (i + 1) - FREE_S) for i in range(int((end_s - 20) // EVERY_S))]
    else:
        after = [b for a, b in slots[1:]] and [a for a, _ in slots[1:]]
        first = rng.randrange(2)
        spans = [(a, b) if i % 2 == first else (b + FREE_S, nxt - FREE_S) for i, ((a, b), nxt) in enumerate(zip(slots, [*after, end_s - 1]))]
    for a, b in spans:
        length = min(rng.uniform(*seconds), b - a)
        if length >= 1:
            at = rng.uniform(a, b - length)
            out.append((round(at, 3), round(at + length, 3)))
    return out


def reverse_of(p: Plan, clients) -> list[dict]:
    clients = set(clients)
    return [x for x in p.scenario["links"] if x["to"] in clients]


def radio(p: Plan, clients, jitter_ms: float = 0, loss_pct: float = 0) -> None:
    """Jitter that keeps the order, and random loss. The delay is at least three deviations, where the jitter is cut"""
    for x in reverse_of(p, clients):
        if loss_pct:
            x["reverse"]["loss_pct"] = loss_pct
        if jitter_ms:
            x["reverse"] |= {"jitter_ms": jitter_ms, "jitter_distribution": "truncnormal", "jitter_keep_order": True,
                             "delay_ms": max(x["reverse"]["delay_ms"], round(3 * jitter_ms) + 1)}


def delay_steps(p: Plan, name: str, clients, seed: int) -> None:
    """The way back of a group gets longer for a while, as after a change of the route"""
    rng = random.Random(f"step-{name}-{p.name}-{seed}")
    for i, (a, b) in enumerate(windows(p, seed, f"step-{name}", STEP_S)):
        more = round(rng.uniform(*STEP_MS))
        for x in reverse_of(p, clients):
            for at, ms in ((a, x["reverse"]["delay_ms"] + more), (b, x["reverse"]["delay_ms"])):
                p.scenario["events"].append({"at_s": at, "type": "link", "from": x["from"], "to": x["to"], "direction": "reverse", "delay_ms": ms,
                                             "label": f"back{i + 1}-{name}"})


def upload(p: Plan, router: str, seed: int, mbps: float, clients=None, name: str = "", aqm: str = "pfifo", tcp: bool = True) -> None:
    """Clients get a home router, whose line towards the server is slow and filled by uploads from a computer at home:

        x - home-x - clients           home-x -> x has a rate and a queue, x -> home-x has not
        in-x - x   up-x - home-x       the uploads go from up-x to in-x"""
    top, scn, clients, name = p.topology, p.scenario, set(clients or behind(p, router)), name or router
    home, sender, receiver, times = f"home-{name}", f"up-{name}", f"in-{name}", windows(p, seed, f"upload-{name}", UPLOAD_S)
    for x in (*top["links"], *scn["links"], *(e for e in scn["events"] if e["type"] == "link")):
        if x["from"] == router and x["to"] in clients:
            x["from"] = home
    top["routers"][home] = {"queue_metrics": {"enabled": True, "interval_ms": 25}}
    top["links"] += [{"from": router, "to": home}, {"from": home, "to": sender}, {"from": router, "to": receiver}]
    top["traffic"]["senders"].append({"id": sender})
    top["traffic"]["receivers"].append({"id": receiver})
    top["traffic"]["routes"][sender] = {"path": [sender, home, router, receiver]}
    far = {"delay_ms": FAR_MS}
    scn["links"] += [{"from": router, "to": home, "reverse": {"bandwidth_mbps": mbps}}, {"from": router, "to": receiver, "forward": far, "reverse": far}]
    scn["routers"][home] = {"egress": {router: {"aqm": aqm, "queue_limit_packets": packets(mbps, QUEUE_MS)} if aqm == "pfifo" else queue(aqm, mbps)}}
    for i, (a, b) in enumerate(times):
        one = {"at_s": a, "id": f"upload{i + 1}-{name}", "route": sender}
        if tcp:
            scn["events"].append(one | {"type": "flow", "kind": "tcp", "duration_s": round(b - a, 3), "cc": "cubic", "parallel": TCP_FLOWS})
        else:
            source = random.Random(f"udp-{name}-{p.name}-{seed}-{i}").randrange(10**9)
            scn["events"].append(one | {"type": "bursts", "process": "poisson", "seed": source, "flow_weights": [1.0] * UDP_FLOWS, "bursts": [
                {"start_s": 0, "duration_s": round(b - a, 3), "rate_mbps": round(UDP_LOAD * mbps / UDP_WIRE, 3)}]})


def finish(p: Plan, name: str, way: dict[str, str]) -> Plan:
    """way: group -> its way back in words"""
    p.scenario["events"].sort(key=lambda e: e["at_s"])
    p.info.update(role="test", way_back=way, twin=p.name)
    return replace(p, name=name)


def four_kinds(p: Plan, seed: int, jitter_ms: float, tcp: bool) -> dict[str, str]:
    """Another way back for each of the four groups l1 to l4"""
    radio(p, behind(p, "l3"), jitter_ms=jitter_ms)
    radio(p, behind(p, "l4"), loss_pct=2)
    delay_steps(p, "l2", behind(p, "l2"), seed)
    upload(p, "l1", seed, 20, tcp=tcp)
    return {"l1": "upload", "l2": "delay steps", "l3": f"jitter {jitter_ms} ms", "l4": "loss 2 %"}


def quiet_evening(p: Plan, seed: int) -> dict[str, str]:
    return four_kinds(p, seed, 8, tcp=True)


def planned_overload(p: Plan, seed: int) -> dict[str, str]:
    return four_kinds(p, seed, 5, tcp=False)


def busy_region_evening(p: Plan, seed: int) -> dict[str, str]:
    for x in emulation.LEAVES:
        upload(p, x, seed, 20)
    return dict.fromkeys(emulation.LEAVES, "upload")


def ordinary_weekday(p: Plan, seed: int) -> dict[str, str]:
    radio(p, behind(p, "l2"), jitter_ms=3)
    radio(p, behind(p, "l3"), loss_pct=0.5)
    upload(p, "l1", seed, 20, aqm="codel")
    return {"l1": "upload, codel", "l2": "jitter 3 ms", "l3": "loss 0.5 %", "l4": "clean"}


def family_and_sports_bar(p: Plan, seed: int) -> dict[str, str]:
    for x in ("home", "venue"):
        upload(p, x, seed, 10)
    return dict.fromkeys(("home", "venue"), "upload")


def train_commuters(p: Plan, seed: int) -> dict[str, str]:
    groups = ("venue", *emulation.PHONES)
    for x in groups:
        radio(p, behind(p, x), jitter_ms=8, loss_pct=1)
    return dict.fromkeys(groups, "jitter 8 ms, loss 1 %")


CHANGES = {"N1": quiet_evening, "N4": planned_overload, "Q1": busy_region_evening, "S6": ordinary_weekday, "S8": family_and_sports_bar,
           "S10": train_commuters}


def plans(seed: int) -> list[Plan]:
    out = []
    for p in emulation.plans(seed):
        short, _, story = p.name.partition("-")
        if short in CHANGES:
            q = copy.deepcopy(p)
            way = CHANGES[short](q, seed)
            q.info["scenario"] = f"{short}w"
            out.append(finish(q, f"{short}w-{story}", way))
    return out
