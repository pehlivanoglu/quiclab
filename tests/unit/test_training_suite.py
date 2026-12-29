"""The training recordings (experiments/training.py, docs/design/training.md): every draw is a valid plan, keeps the rules of the scenarios
and differs from the test. Loads are worked out here from the finished plan."""
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments import emulation, training as T  # noqa: E402
from quiclab import campaign as Q  # noqa: E402

SEEDS = range(1, 9)
TCP_WIRE, UDP_WIRE, VIDEO_WIRE = 1514 / 1448, 1.035, 1.05


@pytest.fixture(scope="module")
def plans():
    return {(p.info["scenario"], seed): p for seed in SEEDS for p in T.plans(seed)}


def limits(p):
    return {(x["from"], x["to"]): x["forward"]["bandwidth_mbps"] for x in p.scenario["links"] if "bandwidth_mbps" in x.get("forward", {})}


def behind(p):
    up = {x["to"]: x["from"] for x in p.topology["links"] if not x["from"].startswith(("tx-", "pub"))}
    out = {x: [] for x in limits(p)}
    for c in p.topology["subscribers"]:
        node = c
        while node in up:
            if (up[node], node) in out:
                out[up[node], node].append(c)
            node = up[node]
    return out


def background(p, link):
    """mean load that is there all the time, on the wire"""
    out = 0
    for e in p.scenario["events"]:
        if e["type"] in ("bg", "salvo") and tuple(p.topology["traffic"]["routes"][e["route"]]["path"][1:3]) == link:
            out += e["rate_mbps"] * (TCP_WIRE if e["process"] == "tcp" else UDP_WIRE) if e["type"] == "bg" else \
                sum(f["bytes"] for f in e["flows"]) * 8 / 1e6 * TCP_WIRE / e["duration_s"]
    return out


def video(p, clients):
    return sum(p.topology["subscribers"][c]["rate_kbps"] for c in clients) / 1000 * VIDEO_WIRE


def slots(p):
    return sorted((e["start_s"], e["end_s"]) for e in (*p.expect, *p.info.get("open", [])) if e["event"] != "calm")


def test_sixty_runs_of_which_fifteen_validate(plans):
    assert len(plans) == 15 * len(SEEDS) and len({p.info["scenario"] for p in plans.values()}) == 15
    assert Counter(p.info["role"] for (_, seed), p in plans.items() if seed <= 4) == {"training": 45, "validation": 15}
    assert {p.scenario["duration_s"] for p in plans.values()} == {300}


def test_every_plan_is_valid(plans, tmp_path):
    for (_, seed), p in plans.items():
        Q.write_plan(tmp_path / str(seed), p)


def test_the_same_seed_draws_the_same_and_another_seed_another(plans):
    for p in T.plans(2):
        q = plans[p.info["scenario"], 2]
        assert (p.topology, p.scenario, p.expect) == (q.topology, q.scenario, q.expect)
    for kind in {k for k, _ in plans}:
        assert len({str(limits(plans[kind, s])) for s in SEEDS}) == len(SEEDS)


def test_links_loads_and_queues(plans):
    tested = {x for p in emulation.plans(1) for x in limits(p).values()}
    for (kind, seed), p in plans.items():
        links = behind(p)
        for x, mbps in limits(p).items():
            assert 8 <= mbps <= (400 if x[1] == "core" else 300) and all(abs(mbps - t) >= 0.5 for t in tested)
            calm, all_video = background(p, x), video(p, links[x])
            if kind == "E9":
                assert calm / mbps < 0.61 and (x[1] == "core" or (calm + all_video) / mbps <= 1.4)
            else:
                assert (calm + all_video) / mbps <= 0.66
            if x[1] != "core":                                     # the user's rule: a client's top quality is at most 80 % of what the others leave
                assert max(video(p, [c]) for c in links[x]) <= 0.81 * (mbps - calm)
        clients = [c for c in p.topology["subscribers"] if c != "ctrl"]
        assert 8 <= len(clients) <= 16 and not any("ctrl" in x for x in links.values())
        queue = {q["aqm"] for r in p.scenario["routers"].values() for q in r["egress"].values()}
        assert len(queue) == 1
    for name, queues in T.KINDS.items():
        kind = name.split("-")[0]
        seen = [plans[kind, s].info["aqm"] for s in (1, 2, 3, 4)]
        assert len(set(seen)) == min(4, len(queues)) and set(seen) <= set(queues)


def test_paths_and_impairments(plans):
    for (kind, _), p in plans.items():
        cc = {c: p.topology["publishers"][s["connects_to"]]["cc_algo"] for c, s in p.topology["subscribers"].items()}
        for x in p.scenario["links"]:
            if x["to"] in cc:
                f = x["forward"]
                assert 5 <= f["delay_ms"] <= 100
                assert not ({"loss_pct", "jitter_ms"} & set(f)) or kind == "E14"
                assert not (f.get("loss_pct") and cc[x["to"]] == "cubic") and not (f.get("jitter_ms") and cc[x["to"]] == "copa")
            assert not ("bandwidth_mbps" in x.get("forward", {}) and len(x["forward"]) > 1)          # the router trace needs this
        shifted = sum("phase_ms" in s for s in p.topology["subscribers"].values())
        assert shifted in (0, len(cc) - 1)
    assert sum(any("phase_ms" in s for s in p.topology["subscribers"].values()) for p in plans.values()) == len(plans) // 2


def test_events_keep_their_distance_and_congest_one_link_per_client(plans):
    for (kind, _), p in plans.items():
        times = slots(p)
        assert all(20 <= a < b <= 275.01 for a, b in times) and all(b[0] - a[1] >= 24.99 for a, b in zip(times, times[1:]))
        if kind in ("E11", "E12", "E14", "E15"):
            assert not times and [e["expect"] for e in p.expect] == [[]]
            continue
        assert 3 <= len(times) <= 6
        for e in p.expect:
            assert e["expect"] and len(e["expect"]) == len(set(e["expect"]))
        for start, end in times:                                   # also in the events without a planned answer
            hit = [tuple(p.topology["traffic"]["routes"][v["route"]]["path"][1:3]) for v in p.scenario["events"]
                   if v["type"] in ("bursts", "flow") and start - 0.01 <= v["at_s"] <= end]
            who = [c for x in set(hit) for c in behind(p)[x]]
            assert len(who) == len(set(who))


def test_the_calm_kinds_always_have_room(plans):
    for (kind, _), p in plans.items():
        if kind not in ("E11", "E12", "E13", "E14", "E15"):
            continue
        assert not any(e["type"] in ("salvo", "flow") for e in p.scenario["events"])
        links = behind(p)
        for x, mbps in limits(p).items():
            lowest = min([mbps, *(e["bandwidth_mbps"] for e in p.scenario["events"] if e["type"] == "link" and e["to"] == x[1] and "bandwidth_mbps" in e)])
            more = max([0, *(e["bursts"][0]["rate_mbps"] * UDP_WIRE for e in p.scenario["events"] if e["type"] == "bursts" and e["route"] == x[1])])
            assert (background(p, x) + video(p, links[x]) + more) / lowest <= 0.86


def test_the_planned_overloads_are_overloads(plans):
    """With all video at its lowest quality the link is still too small: E1, E2 by their traffic, E7 by its rate"""
    for (kind, _), p in plans.items():
        if kind not in ("E1", "E2"):
            continue
        links, mbps = behind(p), limits(p)
        for e in p.scenario["events"]:
            if e["type"] == "bursts":
                x = tuple(p.topology["traffic"]["routes"][e["route"]]["path"][1:3])
                floor = (background(p, x) + e["bursts"][0]["rate_mbps"] * UDP_WIRE + 0.8 * VIDEO_WIRE * len(links[x])) / mbps[x]
                assert 1.04 <= floor <= 1.41 and ("ramp_up_s" in e) == (kind == "E1")
                assert kind == "E2" or 18 <= e["ramp_up_s"] <= 61


def test_the_simulated_draws(plans, tmp_path):
    """Only what the simulator has, and other draws than on the testbed"""
    sys.path.insert(0, str(Path(T.__file__).parents[1] / "simulation" / "simlab"))
    import plan as S
    for seed in SEEDS:
        made = T.plans(seed, simulator=True)
        assert [p.info["scenario"] for p in made] == list(T.SIMULATED) and all(p.simulator == () for p in made)
        for p in made:
            folder = tmp_path / f"{p.name}-{seed}"
            topology, scenario = Q.write_plan(folder, p)
            topology.rename(folder / "topology.yaml")
            scenario.rename(folder / "scenario.yaml")
            assert S.build(folder, tmp_path / "out.plan", seed, ack="matched")     # it refuses what it cannot simulate
            assert {x["cc_algo"] for x in p.topology["publishers"].values()} == {"bbr3"}
            assert limits(p) != limits(plans[p.info["scenario"], seed]) and p.name.split("-")[1] == "sim"
            links = behind(p)
            for x, mbps in limits(p).items():
                if p.info["scenario"] != "E9":
                    assert (background(p, x) + video(p, links[x])) / mbps <= 0.66
