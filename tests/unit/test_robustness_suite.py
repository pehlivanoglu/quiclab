"""The recordings unlike the training (experiments/robustness.py, docs/design/training.md): valid plans in which one thing differs"""
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments import robustness as R, training as T  # noqa: E402
from quiclab import campaign as Q  # noqa: E402
from quiclab.config.scenario import load_scenario  # noqa: E402
from quiclab.config.schema import PublisherConfig, load_topology  # noqa: E402
from quiclab.orchestrator.mininet_backend import _path_hops, gtq_trace_interfaces  # noqa: E402

SEEDS = (1, 2, 3, 4)


@pytest.fixture(scope="module")
def plans():
    return {(p.info["scenario"], p.info["version"], seed): p for seed in SEEDS for p in R.plans(seed)}


def flat(x, path=()):
    """{path: value} of nested dicts and lists"""
    if isinstance(x, (dict, list)) and x:
        items = x.items() if isinstance(x, dict) else enumerate(x)
        return {k: v for a, b in items for k, v in flat(b, (*path, a)).items()}
    return {path: x}


def differences(p, q):
    a, b = (flat(json.loads(json.dumps([x.topology, x.scenario]))) for x in (p, q))
    return {k: (a.get(k), b.get(k)) for k in a.keys() | b.keys() if a.get(k) != b.get(k)}


def pairs(plans, version):
    return [(plans[kind, "reference", s], p) for (kind, v, s), p in plans.items() if v == version]


def test_thirty_nine_runs_a_seed_and_all_valid(plans, tmp_path):
    assert Counter(s for _, _, s in plans) == dict.fromkeys(SEEDS, 39) and not any((k, v) == ("E9", "fixed") for k, v, _ in plans)
    assert {p.info["role"] for p in plans.values()} == {"test"} and {p.scenario["duration_s"] for p in plans.values()} == {300}
    for (_, _, seed), p in plans.items():
        Q.write_plan(tmp_path / str(seed), p)


def test_the_reference_is_a_new_draw_of_the_training(plans):
    drawn = {p.name: p for p in T.plans(R.FIRST_DRAW)}
    trained = [p for s in range(1, 9) for p in T.plans(s)]
    for (_, version, seed), p in plans.items():
        if version == "reference" and seed == 1:
            q = drawn[p.name.removesuffix("-reference")]
            assert (p.topology, p.scenario, p.expect) == (q.topology, q.scenario, q.expect)
            assert all(p.scenario != t.scenario for t in trained)


def test_the_reference_is_recorded_twice(plans):
    twice = pairs(plans, "reference2")
    assert len(twice) == 5 * len(SEEDS) and not any(differences(a, b) for a, b in twice)


def test_at_60_fps_the_adaptation_waits_as_long(plans):
    """It counts frames, so it gets twice as many: 200 ms and 133 ms, as with 30 fps"""
    for a, b in pairs(plans, "fps60"):
        assert {(k[-1], v[1]) for k, v in differences(a, b).items()} == {("fps", 60), ("hold_ticks", 12), ("on_time_ticks", 8)}
        for p in (a, b):
            for x in p.topology["publishers"].values():
                x = PublisherConfig.model_validate(x)
                assert x.abr.mode == "full" and (x.abr.hold_ticks / x.fps, x.abr.on_time_ticks / x.fps) == pytest.approx((0.2, 4 / 30))


@pytest.mark.parametrize("version,key,value", [("gop2s", "gop_ms", 2000), ("fixed", "mode", "fixed"), ("ackloss", "loss_pct", 2.0)])
def test_one_setting_differs(plans, version, key, value):
    for a, b in pairs(plans, version):
        changed = differences(a, b)
        assert changed and {(k[-1], v[1]) for k, v in changed.items()} == {(key, value)}
        if version == "ackloss":
            assert all("reverse" in k for k in changed) and len(changed) == len(b.topology["subscribers"])


def test_jitter_only_on_the_way_back(plans):
    for a, b in pairs(plans, "ackjitter"):
        changed = differences(a, b)
        assert all("reverse" in k for k in changed) and {k[-1] for k in changed} <= {"jitter_ms", "jitter_distribution", "jitter_keep_order", "delay_ms"}
        for x in b.scenario["links"]:
            if x["to"] in b.topology["subscribers"]:
                assert x["reverse"]["jitter_ms"] == 5 and x["reverse"]["delay_ms"] >= 16


def test_the_upload_line(plans, tmp_path):
    for a, b in pairs(plans, "upload"):
        files = Q.write_plan(tmp_path / str(b.info["draw"]), b)
        topology = load_topology(files[0])
        scenario = load_scenario(files[1], topology)
        assert b.topology["subscribers"] == a.topology["subscribers"] and b.expect == a.expect
        slow = {(x["from"], x["to"]) for x in b.scenario["links"] if "bandwidth_mbps" in x.get("reverse", {})}
        for c, sub in topology.subscribers.items():                              # one upload line on the way back, none for ctrl
            assert len(slow & set(_path_hops(topology, sub.connects_to, c))) == (c != "ctrl")
        # towards the clients the queues are the same as before, and the upload line is not among the traced ones
        limited = {h for v in gtq_trace_interfaces(topology, scenario).values() for _, h in v}
        assert limited == {(x["from"], x["to"]) for x in a.scenario["links"] if "bandwidth_mbps" in x.get("forward", {})}
        old, new = ([e for e in p.scenario["events"] if not str(e.get("id", "")).startswith("upload")] for p in (a, b))
        assert [e["at_s"] for e in old] == [e["at_s"] for e in new] and len(old) == len(new)
        for route in (r for n, r in b.topology["traffic"]["routes"].items() if n.startswith("up-")):
            assert not {tuple(route["path"][i:i + 2]) for i in range(3)} & limited


def test_uploads_during_events_and_in_clear_time(plans):
    for (kind, version, _), p in plans.items():
        if version != "upload":
            continue
        slots = [(e["start_s"], e["end_s"]) for e in (*p.expect, *p.info.get("open", [])) if e["event"] != "calm"]
        times = p.info["uploads"]
        assert 3 <= len(times) <= 6 and all(3 <= b - a <= 20.01 and 20 <= a and b <= 297 for a, b in times)
        during = [any(a < y and b > x for x, y in slots) for a, b in times]
        assert not any(during) if kind == "E11" else during == [i % 2 == 0 for i in range(len(times))]
