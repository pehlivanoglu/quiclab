"""Tests of the bitrate adaptation, one client per link (docs/design/abr.md, section 8.2). The user starts them.

    .venv/bin/python experiments/run.py start abr --repeat 3 --background       # three runs of 3 minutes with all tests side by side
    .venv/bin/python -m evaluation.abr .runs/<campaign>                         # what each client did, and whether it is right

    pub-<controller>-<mode> - r0 ==link of the client==> its router - the client

Every test is made with BBR, CUBIC and Copa. The clients share no limited link, so each one is a test of its own. Each repetition
moves the changes of B2, B3, B5 and B6 to another place in the GOP. `right` is what the client must have done.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from experiments.parts import LOW, MIDDLE, SCREEN, TOP, queue
from quiclab.campaign import Plan

CCS = ("bbr3", "copa", "cubic")
IN_GOP_S = (0.3, 0.63, 0.97)          # of a repetition: how long after a keyframe the link changes
SHORT_IN_GOP_S = (0.3, 0.4, 0.5)      # B5: the link must be fast again well before the next keyframe
NOTHING = 0.05                        # Mb/s: about "no capacity"; the queue of a link without any rate would never empty again
DURATION = 180


@dataclass(frozen=True)
class Did:
    """What a client did. boundaries: of its log, with `t` in run seconds; change: when its link changed first"""
    boundaries: object
    change: float
    cc: str = ""

    def count(self, action: str) -> int:
        return int((self.boundaries.action == action).sum())

    @property
    def skips(self) -> int:
        return int(self.boundaries.skip.sum())

    def first(self, action: str) -> float:
        t = self.boundaries.t[self.boundaries.action == action]
        return float(t.iloc[0]) if len(t) else float("inf")

    @property
    def last(self) -> int:
        return int(self.boundaries.new_kbps.iloc[-1])

    @property
    def lowest(self) -> int:
        return int(self.boundaries.new_kbps.min())

    def reached(self, kbps: int, after: float = 0.0) -> float:
        t = self.boundaries.t[(self.boundaries.new_kbps == kbps) & (self.boundaries.t >= after)]
        return float(t.iloc[0]) if len(t) else float("inf")


@dataclass(frozen=True)
class Test:
    mbps: float
    start: int
    top: int
    what: str
    right: Callable[[Did], bool]
    mode: str = "no_up"
    changes: tuple[tuple[float, float], ...] = ()       # (s after the moment of the change, Mb/s)
    at: float = 60.0                                    # the keyframe before the first change
    moves: tuple[float, ...] = (0,)                     # to another place in the GOP in each repetition
    rtt_ms: float = 100
    loss: float = 0
    cc_free: tuple[str, ...] = field(default=())        # controllers for which `right` is not asked


TESTS = {
    "B1": Test(20, MIDDLE, SCREEN, "goes up to 10 Mb/s in 6-12 s, no DOWN and no SKIP",
               lambda d: d.reached(SCREEN) <= 14 and not d.count("DOWN") and not d.count("FAILED_UP") and not d.skips, "full"),
    "B2": Test(15, TOP, TOP, "first DOWN within 2 s, one DOWN, stays at 2 Mb/s",
               lambda d: d.first("DOWN") - d.change < 2 and d.count("DOWN") == 1 and d.last == MIDDLE, changes=((0, 3.5),), moves=IN_GOP_S),
    "B3": Test(15, TOP, TOP, "first DOWN within 2 s, one DOWN, to 0.8 Mb/s",
               lambda d: d.first("DOWN") - d.change < 2 and d.count("DOWN") == 1 and d.last == LOW, changes=((0, 2.2),), moves=IN_GOP_S),
    "B4": Test(4, MIDDLE, TOP, "about 8-12 failed UPs in 3 minutes", lambda d: 8 <= d.count("FAILED_UP") <= 12, "full"),
    "B5": Test(15, TOP, TOP, "one DOWN at most when the link is slow for 0.3 s", lambda d: d.count("DOWN") <= 1, changes=((0, 1), (0.3, 15)), moves=SHORT_IN_GOP_S),
    "B6": Test(15, TOP, TOP, "one DOWN at most when nothing gets through for 1 s", lambda d: d.count("DOWN") <= 1,
               changes=((0, NOTHING), (1, 15)), moves=IN_GOP_S),
    "B7": Test(0.5, LOW, TOP, "stays at 0.8 Mb/s with one SKIP after another (Copa: without)",
               lambda d: set(d.boundaries.new_kbps) == {LOW} and (d.skips > 10 or d.cc == "copa"), "full"),
    "B8": Test(6.5, TOP, TOP, "no DOWN with a link of 1.3 times the bitrate", lambda d: not d.count("DOWN")),
    "B9": Test(15, TOP, TOP, "down to 2 Mb/s for the 30 s of 4 Mb/s, back at 5 Mb/s 60 s later at most",
               lambda d: d.lowest == MIDDLE and d.reached(TOP, d.change + 30) - d.change - 30 <= 60, "full", changes=((0, 4), (30, 15))),
    "B10": Test(100, TOP, TOP, "no DOWN with 1 % loss (CUBIC may go down)", lambda d: not d.count("DOWN"), rtt_ms=200, loss=1, cc_free=("cubic",)),
}


def client(test: str, cc: str) -> str:
    return f"{test}-{cc}".lower()


def change_s(t: Test, seed: int) -> float:
    return t.at + t.moves[(seed - 1) % len(t.moves)]


def network(name: str, seed: int, tests: dict[str, Test], ccs=CCS, simulator=None) -> Plan:
    servers, subs, routers, links, events, egress, wires = {}, {}, {"r0": {}}, [], [], {}, []
    for test, t in tests.items():
        for cc in ccs:
            c, server = client(test, cc), f"pub-{cc}-{t.mode.replace('_', '')}"
            r = f"r-{c}"
            servers.setdefault(server, {"cc_algo": cc, "send_buffer_ms": 500, "ladder_kbps": [LOW, MIDDLE, TOP, SCREEN], "ip_ratio": 4,
                                        "seed": seed, "abr": {"mode": t.mode}})
            subs[c] = {"connects_to": server, "rate_kbps": t.top, "start_kbps": t.start}
            routers[r] = {}
            wires += [("r0", r), (r, c)]
            links += [{"from": "r0", "to": r, "forward": {"bandwidth_mbps": t.mbps}},
                      {"from": r, "to": c, "forward": {"delay_ms": t.rtt_ms / 2, **({"loss_pct": t.loss} if t.loss else {})}, "reverse": {"delay_ms": t.rtt_ms / 2}}]
            egress[r] = queue("pfifo", t.mbps)
            events += [{"at_s": round(change_s(t, seed) + after, 3), "type": "link", "from": "r0", "to": r, "bandwidth_mbps": mbps, "label": test}
                       for after, mbps in t.changes]
    routers["r0"] = {"queue_metrics": {"enabled": True, "interval_ms": 25}}
    topology = {"publishers": servers, "subscribers": subs, "routers": routers,
                "links": [{"from": a, "to": b} for a, b in [*((p, "r0") for p in servers), *wires]]}
    scenario = {"duration_s": DURATION, "links": links, "routers": {"r0": {"egress": egress}}, "events": sorted(events, key=lambda e: e["at_s"])}
    return Plan(name, topology, scenario, info={"cc": "+".join(ccs), "aqm": "pfifo", "tests": list(tests)}, simulator=simulator)


def plans(seed: int, simulator: bool = False) -> list[Plan]:
    """On the testbed all tests are in one run. The simulator has one server per run, so there each test is a run, with BBR;
    it has no random loss, so B10 is left out"""
    if not simulator:
        return [network("abr", seed, TESTS)]
    return [network(test.lower(), seed, {test: t}, ("bbr3",), simulator=()) for test, t in TESTS.items() if not t.loss]


def verdict(name: str, boundaries, seed: int) -> str:
    """right, wrong or free (nothing is asked) for the client `name`. boundaries: its log with `t`, run seconds"""
    test, _, cc = name.partition("-")
    t = TESTS[test.upper()]
    if cc in t.cc_free:
        return "free"
    return "right" if t.right(Did(boundaries, change_s(t, seed), cc)) else "wrong"
