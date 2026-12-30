"""The scenarios with a bad way back and the harder simulations: what differs from the twin, and what the events do to the links."""
import copy
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments import emulation, simulation as S, simulation_hard as H, wayback as W  # noqa: E402
from quiclab import campaign as Q  # noqa: E402

SEEDS = (1, 2, 3)


@pytest.fixture(scope="module")
def pairs():
    twins = {(p.name, s): p for s in SEEDS for p in emulation.plans(s)}
    return [(p, twins[p.info["twin"], s], s) for s in SEEDS for p in W.plans(s)]


@pytest.fixture(scope="module")
def hard():
    return {s: {p.info["scenario"]: p for p in H.plans(s)} for s in (1, 2)}


def without_way_back(p):
    """The plan with everything of the way back taken out again"""
    top, scn = copy.deepcopy(p.topology), copy.deepcopy(p.scenario)
    names = [k[3:] for k in top["traffic"]["routes"] if k.startswith("up-")]
    added = {f"{a}-{x}" for x in names for a in ("home", "up", "in")}
    home = {x["to"]: x["from"] for x in top["links"] if x["to"] in added and x["to"].startswith("home-")}
    for x in (*top["links"], *scn["links"], *(e for e in scn["events"] if e["type"] == "link")):
        x["from"] = home.get(x["from"], x["from"])
    extra = added.__contains__
    scn["events"] = [e for e in scn["events"] if e.get("direction") != "reverse" and not str(e.get("id", "")).startswith("upload")]
    for x in (top, scn):
        x["links"] = [y for y in x["links"] if not extra(y["to"]) and not extra(y["from"]) and y["from"] != y["to"]]
        x["routers"] = {k: v for k, v in x["routers"].items() if not extra(k)}
    traffic = top["traffic"]
    traffic["senders"], traffic["receivers"] = ([x for x in traffic[k] if not extra(x["id"])] for k in ("senders", "receivers"))
    traffic["routes"] = {k: v for k, v in traffic["routes"].items() if not extra(k)}
    for x in scn["links"]:
        if x["to"] in top["subscribers"]:
            x.pop("reverse")
    return top, scn


def test_only_the_way_back_differs(pairs):
    assert len(pairs) == 6 * len(SEEDS)
    for p, twin, _ in pairs:
        top, scn = copy.deepcopy(twin.topology), copy.deepcopy(twin.scenario)
        for x in scn["links"]:
            if x["to"] in top["subscribers"]:
                x.pop("reverse")
        got = without_way_back(p)
        assert got[0] == top and {k: v for k, v in got[1].items() if k != "events"} == {k: v for k, v in scn.items() if k != "events"}
        key = lambda e: (e["at_s"], repr(sorted(e.items(), key=lambda x: x[0])))  # noqa: E731
        assert sorted(got[1]["events"], key=key) == sorted(scn["events"], key=key) and p.expect == twin.expect


def test_the_bad_way_back_meets_events_and_clear_time(pairs):
    for p, _, seed in pairs:
        slots = sorted((e["start_s"], e["end_s"]) for e in (*p.expect, *p.info.get("open", [])) if e["event"] != "calm")
        times = [(e["at_s"], e["at_s"] + (e.get("duration_s") or e["bursts"][0]["duration_s"])) for e in p.scenario["events"]
                 if str(e.get("id", "")).startswith("upload")]
        if times and slots:
            inside = sum(any(a <= x and y <= b + 0.01 for a, b in slots) for x, y in times)
            assert 0.35 < inside / len(times) < 0.65
        assert all(0 < x < y < p.scenario["duration_s"] for x, y in times)


def test_values_are_legal_and_the_runner_accepts_them(pairs, hard):
    for p in [x for x, _, _ in pairs] + list(hard[1].values()):
        for x in p.scenario["links"]:
            r = x.get("reverse", {})
            assert r.get("delay_ms", 99) > 3 * r.get("jitter_ms", 0)
    Q.check([p for p, _, s in pairs if s == 1]) if hasattr(Q, "check") else None


def test_sim1w_is_n4w(pairs, hard):
    n4 = next(p for p, _, s in pairs if s == 1 and p.info["scenario"] == "N4w")
    sim = hard[1]["SIM1w"]
    assert sim.topology == n4.topology and sim.scenario == n4.scenario and sim.simulator is not None and n4.simulator is None


def test_sim2w_is_sim2h_with_a_bad_way_back(hard):
    for plans in hard.values():
        h, w = plans["SIM2h"], plans["SIM2w"]
        keep = lambda p: [e for e in p.scenario["events"] if not str(e.get("id", "")).startswith("upload") and e.get("direction") != "reverse"]  # noqa: E731
        strip = lambda e: {k: v for k, v in e.items() if k != "from"}  # noqa: E731
        assert [strip(e) for e in keep(h)] == [strip(e) for e in keep(w)] and not h.info["way_back"] and len(w.info["way_back"]) == 6


def test_no_client_is_behind_two_congested_links(hard):
    for plans in hard.values():
        for name in ("SIM2h", "SIM3h", "SIM4h", "SIM5h"):
            up = {x["to"]: x["from"] for x in plans[name].topology["links"] if re.fullmatch(r"r\d(-\d+)?", x["to"]) and x["from"].startswith("r")}
            events = {}
            for e in plans[name].scenario["events"]:
                label = e.get("id") if e["type"] == "bursts" else e.get("label", "")
                if m := re.match(r"(e\d+)-(r\d(?:-\d+)?)$", str(label)):
                    events.setdefault(m[1], set()).add(m[2])
            assert events and not any(up.get(x) in links for links in events.values() for x in links)


def test_all_kinds_of_event_and_sane_rates(hard):
    text = " ".join(e["what"] for e in hard[1]["SIM2h"].info["open"])
    assert all(x in text for x in ("strong", "short", "slow", "pulses", "falls")) and re.search(r" at \d+%", text)
    for plans in hard.values():
        for p in plans.values():
            assert all(b["rate_mbps"] > 0 and b["duration_s"] > 0 for e in p.scenario["events"] if e["type"] == "bursts" for b in e["bursts"])
            assert max(e["at_s"] for e in p.scenario["events"]) < p.scenario["duration_s"]
    assert S.MANY and max(len(p.topology["subscribers"]) for p in hard[1].values()) == 1000
