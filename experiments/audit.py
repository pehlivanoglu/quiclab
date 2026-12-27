"""Audit of the whole pipeline: runs whose right answer is known before they start. The user starts them.

    .venv/bin/python experiments/run.py start audit-quick --background          # one of each kind, about 20 minutes
    .venv/bin/python experiments/run.py start audit --repeat 3 --background     # the night

They test the testbed, the labels, the scorers and the runner. They are no results for the paper.

    pub - r0 - r1 - ra - r2 - a1        "core" r0 -> r1 (90 Mb/s) is shared by a*, b*, c*
           |    |    `- a2 a3 a4        leaf "a" r1 -> ra (40), leaf "b" r1 -> rb (25), leaf "c" r1 -> rc (25)
           |    |- rb - b1 b2 b3        ra -> r2 (40) carries only a1
           |    `- rc - c1 c2 c3        ctrl shares nothing and must never be congested
           `- ctrl

Kind      What happens                                              Right answer
calm      nothing, 240 s                                            no congestion
delay     the path of every client gets 30-200 ms longer for 3 s    below 50 ms clear, 50-100 ambiguous, above 100 congested
load      two leaves at 80-150 % for 6 s                            nobody up to 90 %, everybody from 120 % on; between: open
noise     only random loss or jitter                                no congestion caused by the network
group     one, two or three links congested at once                 the groups are the clients behind each link
churn     clients leave, join and pause while links are congested   as group, with the clients that are there
fast      a leaf of 400 Mb/s, 64 TCP flows, then UDP at 120 %       CoDel and PIE are not full with TCP; with the old limit they are
traffic   every kind of background traffic, a queue swap            all of it is sent; no expected congestion
long      600 s                                                     no drift, nothing missing
fault     one process is killed or stopped in the first recording   reported as faulty, then recorded again and sound
others    Hayes 2020 and FlowBot plans                              the other topologies run and are evaluated

`expect` in the plan says who should be congested, `links` where; `info.open` has the events without a known answer. They are
for the audit only: the labels come from the recording. The kinds are mixed at random, so that one that fails does not
stop the night with three bad recordings in a row. Seeds 2 and 3 repeat the kinds where chance matters.
"""
from __future__ import annotations

import contextlib
import io
import random
import subprocess
import time
from dataclasses import replace

from experiments.pilot import ACCESS, DROP_TO, FIRST_HOP_MS, UDP_WIRE, VIDEO_WIRE, Run, queue
from quiclab.campaign import Plan

LEAF = {"a": ("a1", "a2", "a3", "a4"), "b": ("b1", "b2", "b3"), "c": ("c1", "c2", "c3")}
ALL = tuple(c for x in LEAF.values() for c in x)
RATE = {"a1": 6000, "a2": 2500, "a3": 4000, "a4": 8000, "b1": 2500, "b2": 6000, "b3": 4000, "c1": 4000, "c2": 2500, "c3": 6000,
        "ctrl": 4000}                                                                             # kb/s
DELAY = {"a1": 10, "a2": 25, "a3": 45, "a4": 75, "b1": 20, "b2": 45, "b3": 30, "c1": 15, "c2": 60, "c3": 35, "ctrl": 15}      # one way, ms
LATER = {"b4": "b1", "c4": "c1"}                      # churn: clients that join later, with the rate and path of another one
MBPS = {"core": 90.0, "a": 40.0, "b": 25.0, "c": 25.0}
LINK = {"core": "r0->r1", "a": "r1->ra", "b": "r1->rb", "c": "r1->rc", "own": "ra->r2"}           # as in truth/congestion-groups.csv
CROSS_RTT_MS = {"core": 30, "a": 40, "b": 50, "c": 20}
CCS = ("bbr2", "bbr3", "cubic", "copa")
AQMS = ("pfifo", "codel", "pie", "red", "fq_codel")
START, OVER = 12, 1.3                                 # first event (s); load of a normal overload
ADDED_MS = (30, 40, 60, 70, 80, 90, 110, 130, 150, 200)                                           # delay: one per client, moved on every event
LOADS = (1.2, 0.8, 1.0, 1.5, 0.9, 1.1, 1.3)
FAST_MBPS = 400.0
FAULTS = ("client", "server", "tracer", "traffic")
FLOWBOT = ("capacity-60Mbps", "cross-0.9", "lag-40ms", "left-1bn-50flows", "left-4bn-150flows", "right-4bn-100flows")
QUICK = ("fast-codel", "delay-bbr2", "load-cubic-red", "group-bbr3-pfifo", "churn-copa-codel", "traffic-cubic", "fault-client", "fault-tracer",
         "Hayes-2020-TEACUP-0.5bdp-smoke", "FlowBot-2023-capacity-60Mbps")


class Tree:
    """One run: collects the events and what they should do"""

    def __init__(self, name: str, cc: str, aqm: str, seed: int, jitter_ms: float = 0, loss_pct: float = 0, later: bool = False,
                 mbps: dict[str, float] | None = None, limit: int = 0, shifted: bool = False):
        self.name, self.cc, self.seed, self.jitter_ms, self.loss_pct = name, cc, seed, jitter_ms, loss_pct
        self.run = Run(name, cc, aqm)
        self.mbps, self.limit, self.shifted = MBPS | (mbps or {}), limit, shifted      # limit: of every queue in packets, 0 = the rule
        self.members = {k: list(v) for k, v in LEAF.items()}
        self.rate, self.delay = dict(RATE), dict(DELAY)
        for new, like in LATER.items() if later else ():
            self.members[new[0]].append(new)
            self.rate[new], self.delay[new] = RATE[like], DELAY[like]
        self.events: list[dict] = []
        self.expect: list[dict] = []
        self.open: list[dict] = []

    def router(self, c: str) -> str:
        return "r0" if c == "ctrl" else "r2" if c == "a1" else f"r{c[0]}"

    def cross(self, link: str, load: float) -> float:
        """payload rate of the UDP traffic that brings a link to `load` with the first clients' video on it"""
        clients = ALL if link == "core" else LEAF[link]
        return round((load * self.mbps[link] - sum(RATE[c] for c in clients) / 1000 * VIDEO_WIRE) / UDP_WIRE, 3)

    def hit(self, link: str, load: float = OVER, flows: int = 10) -> tuple[str, ...]:
        """The clients that an overload with `flows` UDP flows should congest: all behind the link. fq_codel gives every flow the
        same share and what one leaves goes to the others, so there only those that need more than their share"""
        clients = ALL if link == "core" else LEAF[link]
        if self.run.aqm != "fq_codel":
            return clients
        need = {c: RATE[c] / 1000 * VIDEO_WIRE for c in clients} | {i: self.cross(link, load) * UDP_WIRE / flows for i in range(flows)}
        left, n = self.mbps[link], len(need)
        for x in sorted(need.values()):
            if x > left / n:
                break
            left, n = left - x, n - 1
        return tuple(c for c in clients if n and need[c] > left / n)

    def queue(self, mbps: float) -> dict:
        return queue(self.run, mbps) | ({"queue_limit_packets": self.limit} if self.limit else {})

    def add(self, at: float, event: str, /, **more) -> None:
        self.events.append({"at_s": at, "type": event, **more})

    def overload(self, at: float, seconds: float, link: str, load: float = OVER, tcp: bool = False, parallel: int = 8, parts: int = 1) -> None:
        eid = f"{link}-{round(at * 10)}"
        if tcp:
            self.add(at, "flow", kind="tcp", id=eid, route=link, duration_s=seconds, cc="cubic", parallel=parallel)
        elif (rate := self.cross(link, load)) > 0:
            for i in range(parts):                         # one process sends up to about 250 Mb/s
                self.add(at, "bursts", id=f"{eid}-{i}" if i else eid, route=link, process="poisson", flow_weights=[1.0] * 10, seed=self.seed + 100 * i,
                         bursts=[{"start_s": 0, "duration_s": seconds, "rate_mbps": round(rate / parts, 3)}])

    def should(self, event: str, what: str, start: float, end: float, links: dict[str, tuple] | None = None, **more) -> None:
        """links: {link: the clients that should be congested there}"""
        links = {LINK.get(k, k): sorted(v) for k, v in (links or {}).items()}
        self.expect.append({"event": event, "what": what, "start_s": start, "end_s": end, "expect": sorted(c for x in links.values() for c in x),
                            "links": links, **more})

    def plan(self, seconds: float, kind: str, disturb=None) -> Plan:
        routers = ("r0", "r1", "ra", "rb", "rc", "r2")
        wires = [("pub", "r0"), ("r0", "r1"), ("r1", "ra"), ("r1", "rb"), ("r1", "rc"), ("ra", "r2")]
        ends = {"core": ("r0", "r1"), "a": ("r1", "ra"), "b": ("r1", "rb"), "c": ("r1", "rc")}
        topology = {
            "publishers": {"pub": {"cc_algo": self.cc, "send_buffer_ms": 500, "ladder_kbps": sorted(set(RATE.values())), "seed": self.seed}},
            "subscribers": {c: {"connects_to": "pub", "rate_kbps": r, "phase_ms": 85 * i if self.shifted else 0} for i, (c, r) in enumerate(self.rate.items())},
            "routers": {r: {"queue_metrics": {"enabled": True, "interval_ms": 25}} for r in routers},
            "traffic": {"senders": [{"id": f"tx-{x}"} for x in ends], "receivers": [{"id": f"rx-{x}"} for x in ends],
                        "routes": {x: {"path": [f"tx-{x}", a, b, f"rx-{x}"]} for x, (a, b) in ends.items()}},
            "links": [{"from": x, "to": y} for x, y in (*wires, *((f"tx-{x}", a) for x, (a, _) in ends.items()),
                                                        *((b, f"rx-{x}") for x, (_, b) in ends.items()), *((self.router(c), c) for c in self.rate))]}

        def access(c: str) -> dict:
            out = {"delay_ms": self.delay[c]}
            if self.jitter_ms:
                out |= {"jitter_ms": self.jitter_ms, "jitter_distribution": "truncnormal", "jitter_keep_order": True}
            return out | ({"loss_pct": self.loss_pct} if self.loss_pct else {})
        first = {"delay_ms": FIRST_HOP_MS}
        links = [{"from": "pub", "to": "r0", "forward": first, "reverse": first},
                 *({"from": a, "to": b, "forward": {"bandwidth_mbps": self.mbps[x]}} for x, (a, b) in ends.items()),
                 {"from": "ra", "to": "r2", "forward": {"bandwidth_mbps": ACCESS}},
                 *({"from": f"tx-{x}", "to": a, "forward": {"delay_ms": CROSS_RTT_MS[x] / 2}} for x, (a, _) in ends.items()),
                 *({"from": b, "to": f"rx-{x}", "reverse": {"delay_ms": CROSS_RTT_MS[x] / 2}} for x, (_, b) in ends.items()),
                 *({"from": self.router(c), "to": c, "forward": access(c), "reverse": access(c)} for c in self.rate)]
        egress: dict[str, dict] = {"r0": {}, "r1": {}, "ra": {"r2": self.queue(ACCESS if self.run.aqm == "pfifo" else DROP_TO)}}      # as in the pilot
        for x, (a, b) in ends.items():
            egress[a][b] = self.queue(self.mbps[x])
        scenario = {"duration_s": seconds, "links": links, "routers": {r: {"aqm": "pfifo", "egress": e} for r, e in egress.items()},
                    "events": sorted(self.events, key=lambda e: e["at_s"])}
        info = {"kind": kind, "cc": self.cc, "aqm": self.run.aqm, "jitter_ms": self.jitter_ms, "loss_pct": self.loss_pct, "open": self.open}
        return Plan(self.name, topology, scenario, self.expect, info, disturb=disturb)


def calm(cc: str, seed: int) -> Plan:
    t = Tree(f"calm-{cc}", cc, "pfifo", seed)
    t.should("calm", "nothing happens", START, 239)
    return t.plan(240, "calm")


def delay(cc: str, seed: int) -> Plan:
    t = Tree(f"delay-{cc}", cc, "pfifo", seed)

    def step(at: float, seconds: float, added: dict[str, int], name: str, what: str) -> None:
        for c, ms in added.items():
            for when, value in ((at, DELAY[c] + ms), (at + seconds, DELAY[c])):
                t.add(when, "link", **{"from": t.router(c), "to": c, "delay_ms": value, "label": name})
        late = {f"{t.router(c)}->{c}": [c] for c, ms in added.items() if ms > 100 and seconds >= 0.3}
        t.should(name, what, at, at + seconds, late, added_ms=added)
    at = START
    for i in range(5):
        step(at, 3, {c: ADDED_MS[(n + 3 * i) % len(ADDED_MS)] for n, c in enumerate(ALL)}, f"longer-{i + 1}", "30-200 ms more, by client")
        at += 14
    step(at, 0.1, dict.fromkeys(ALL, 150), "blink", "150 ms more for 0.1 s: too short")
    step(at + 12, 0.6, dict.fromkeys(ALL, 150), "short", "150 ms more for 0.6 s")
    return t.plan(at + 24, "delay")


def load(cc: str, aqm: str, seed: int) -> Plan:
    t, at = Tree(f"load-{cc}-{aqm}", cc, aqm, seed), START
    for x in LOADS:
        for link in "ab":
            t.overload(at, 6, link, x)
        name, what = f"load-{x * 100:.0f}", f"leaves a and b at {x:.0%}"
        if 0.9 < x < 1.2:
            t.open.append({"event": name, "what": what, "start_s": at, "end_s": at + 6})
        else:
            t.should(name, what, at, at + 6, {link: LEAF[link] for link in "ab"} if x > 1 else {})
        at += 18
    return t.plan(at, "load")


def noise(cc: str, what: str, seed: int) -> Plan:
    t = Tree(f"noise-{cc}-{what}", cc, "pfifo", seed, **{"loss01": {"loss_pct": 0.1}, "loss1": {"loss_pct": 1}, "jitter10": {"jitter_ms": 10}}[what])
    t.open.append({"event": what, "what": "no congestion caused by the network", "start_s": 0, "end_s": 90})
    return t.plan(90, "noise")


def group(cc: str, aqm: str, seed: int, tcp: bool = False, shifted: bool = False) -> Plan:
    """shifted: keyframes at different moments; everywhere else all clients get theirs together"""
    t = Tree(f"group-{cc}-{aqm}{'-tcp' if tcp else ''}{'-shifted' if shifted else ''}", cc, aqm, seed, shifted=shifted)
    leaf = {k: t.hit(k) for k in LEAF}
    both, everyone = {k: leaf[k] for k in "ab"}, {"core": t.hit("core")}
    for link in "ab":
        t.overload(12, 8, link, tcp=tcp)
    t.should("two", "leaves a and b at once", 12, 20, both)
    t.overload(34, 8, "core", tcp=tcp)
    t.should("core", "the core link, shared by all", 34, 42, everyone)
    for link in "abc":
        t.overload(56, 8, link, tcp=tcp)
    t.should("three", "leaves a, b and c at once", 56, 64, leaf)
    t.overload(78, 10, "a", tcp=tcp)
    t.overload(82, 10, "b", tcp=tcp)
    t.should("shifted", "leaf a, 4 s later also b", 78, 92, both)
    t.add(106, "link", **{"from": "ra", "to": "r2", "bandwidth_mbps": DROP_TO, "label": "a1's own link drops"})
    t.add(114, "link", **{"from": "ra", "to": "r2", "bandwidth_mbps": ACCESS, "label": "a1's own link is back"})
    t.overload(106, 8, "b", tcp=tcp)
    t.should("own", "a1's own link at 4 Mb/s, and leaf b", 106, 114, {"own": ("a1",), "b": leaf["b"]})
    t.overload(128, 35, "c", tcp=tcp)
    t.overload(142, 8, "a", tcp=tcp)
    t.should("long", "leaf c for 35 s, leaf a for 8 s inside it", 128, 163, {"c": leaf["c"], "a": leaf["a"]})
    return t.plan(178, "group")


def churn(cc: str, aqm: str, seed: int) -> Plan:
    t = Tree(f"churn-{cc}-{aqm}", cc, aqm, seed, later=True)
    t.overload(12, 8, "a", tcp=True)
    t.overload(12, 8, "b", tcp=True)
    t.add(16, "leave", subscriber="b1")
    t.should("leaving", "8 TCP flows on leaves a and b; b1 leaves in it", 12, 20, {k: LEAF[k] for k in "ab"})
    t.add(30, "join", subscriber="b4")
    t.overload(44, 8, "b")
    t.overload(44, 8, "c")
    t.add(47, "pause", subscriber="c2", duration_s=2)
    t.should("paused", "leaves b and c; the video of c2 pauses in it", 44, 52, {"b": ("b2", "b3", "b4"), "c": LEAF["c"]})
    t.add(60, "leave", subscriber="a2")
    t.overload(66, 8, "core")
    t.should("changed", "the core link, with other clients than at the start", 66, 74, {"core": [c for c in (*ALL, "b4") if c not in ("a2", "b1")]})
    t.add(85, "join", subscriber="c4")
    return t.plan(98, "churn")


def fast(aqm: str, seed: int, limit: int = 0) -> Plan:
    """limit 1000: the old rule, to see that the new one makes the difference"""
    t = Tree(f"fast-{aqm}{f'-{limit}' if limit else ''}", "bbr2", aqm, seed, mbps={"a": FAST_MBPS}, limit=limit)
    t.overload(12, 12, "a", tcp=True, parallel=64)
    t.open.append({"event": "tcp", "what": "64 TCP flows on leaf a (400 Mb/s)", "start_s": 12, "end_s": 24})
    t.overload(40, 8, "a", 1.2, parts=2)
    t.should("udp", "leaf a (400 Mb/s) at 120 %", 40, 48, {"a": t.hit("a", 1.2, 20)})
    return t.plan(64, "fast")


def traffic(cc: str, seed: int) -> Plan:
    t = Tree(f"traffic-{cc}", cc, "pfifo", seed)
    t.add(0, "bg", id="bg-poisson", route="a", duration_s=88, rate_mbps=5, process="poisson", flow_weights=[1.0, 2.0, 3.0], seed=seed)
    t.add(0, "bg", id="bg-periods", route="core", duration_s=88, rate_mbps=8, process="poisson", periods=[[10, 10], [40, 20]], seed=seed)
    t.add(0, "bg", id="bg-tcp", route="b", duration_s=88, rate_mbps=2, process="tcp", cc="cubic", on_s=2, off_s=3)
    t.add(0, "ppbp", id="ppbp", route="c", duration_s=88, mean_mbps=4, burst_mbps=1, seed=seed)
    t.add(20, "bursts", id="ramp", route="a", process="poisson", ramp_up_s=3, ramp_down_s=3, seed=seed,
          bursts=[{"start_s": 0, "duration_s": 12, "rate_mbps": 8}])
    t.add(30, "salvo", id="salvo", route="a", duration_s=20, cc="cubic", flows=[{"start_s": s, "bytes": 200_000} for s in range(0, 16, 2)])
    t.add(40, "bursts", id="asv", route="b", process="asv", asv={"rendition_kbps": 4000, "key_spread_ms": 30, "p_spread_ms": 10},
          bursts=[{"start_s": 0, "duration_s": 15, "rate_mbps": 4}])
    t.add(60, "flow", kind="udp", id="udp", route="c", duration_s=10, rate_mbps=4)
    t.add(75, "aqm", router="rb", aqm="codel", queue_limit_packets=1000, ecn=False)
    t.open.append({"event": "background", "what": "all kinds of background traffic", "start_s": 0, "end_s": 88})
    return t.plan(90, "traffic")


def long(cc: str, seed: int) -> Plan:
    t = Tree(f"long-{cc}", cc, "pfifo", seed)
    for i, at in enumerate(range(30, 570, 60)):
        links = ("ab", "bc", "ca")[i % 3]
        for link in links:
            t.overload(at, 8, link)
        t.should(f"minute-{i + 1}", f"leaves {links[0]} and {links[1]}", at, at + 8, {k: LEAF[k] for k in links})
    return t.plan(600, "long")


def disturbance(what: str):
    """Breaks one thing 20 s after the clients have started, from outside the container"""
    def in_container(container: str, *command: str) -> bool:
        return subprocess.run(["docker", "exec", container, *command], capture_output=True).returncode == 0

    def work(container: str) -> None:
        for _ in range(120):
            if in_container(container, "pgrep", "-f", "qvideo-client"):
                break
            time.sleep(0.5)
        else:
            return print(f"   audit: no client in {container}, nothing was broken", flush=True)
        time.sleep(20)
        if what == "server":
            done = in_container(container, "pkill", "-STOP", "-f", "qvideo-server")
            time.sleep(1)
            done = in_container(container, "pkill", "-CONT", "-f", "qvideo-server") and done
        else:
            pattern = {"client": "--id=a2", "tracer": "^bpftrace", "traffic": "--mode=send"}[what]
            done = in_container(container, "pkill", "-KILL", "-f", "--", pattern)
        print(f"   audit: {what} {'broken on purpose; this recording must be called faulty' if done else 'NOT broken'}", flush=True)
    return work


def fault(what: str, seed: int) -> Plan:
    t = Tree(f"fault-{what}", "bbr2", "pfifo", seed)
    t.add(10, "bg", id="steady", route="b", duration_s=48, rate_mbps=3, process="poisson", seed=seed)
    t.should("steady", "3 Mb/s more on leaf b", 10, 58)
    return t.plan(60, "fault", disturbance(what))


def others(seed: int) -> list[Plan]:
    """Plans of the baselines, for their topologies: two servers, up to 168 clients"""
    from experiments.run import suite
    with contextlib.redirect_stdout(io.StringIO()):                       # FlowBot lists the plans it leaves out
        hayes, flowbot = suite("hayes-2020-smoke")(seed), suite("flowbot-2023")(seed)
    chosen = [p for p in flowbot if p.name.removeprefix("FlowBot-2023-") in FLOWBOT]
    assert len(chosen) == len(FLOWBOT)
    return [replace(p, info={**p.info, "kind": "others"}) for p in (*hayes, *chosen)]


def plans(seed: int, quick: bool = False) -> list[Plan]:
    out = [delay(cc, seed) for cc in CCS]
    out += [load(cc, aqm, seed) for cc in CCS for aqm in ("pfifo", "codel", "red")]
    out += [group(cc, aqm, seed) for cc in CCS for aqm in (AQMS if seed <= 2 else ("pfifo", "codel", "fq_codel"))]
    if seed <= 2:
        out += [churn(cc, aqm, seed) for cc in CCS for aqm in ("pfifo", "codel")]
    if seed == 1:
        out += [calm(cc, seed) for cc in CCS] + [noise(cc, x, seed) for cc in CCS for x in ("loss01", "loss1", "jitter10")]
        out += [group(cc, "pfifo", seed, tcp=True) for cc in CCS] + [group(cc, "pfifo", seed, shifted=True) for cc in CCS] + [traffic(cc, seed) for cc in CCS] + [long(cc, seed) for cc in ("bbr2", "cubic")]
        out += [fast(aqm, seed) for aqm in AQMS] + [fast(aqm, seed, 1000) for aqm in ("codel", "pie")]
        out += [fault(x, seed) for x in FAULTS] + others(seed)
    if quick:
        by_name = {p.name: p for p in out}
        return [by_name[x] for x in QUICK if x in by_name]
    random.Random(seed).shuffle(out)
    return out
