"""simulation/simlab/plan.py: the queues of a simulation run are the scenario's, also after a change of the link rate."""
import sys
from pathlib import Path

import pytest
import yaml

QUICLAB = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(QUICLAB / "simulation" / "simlab"), str(QUICLAB / "simulation" / "quic")]
others = {n: sys.modules.pop(n, None) for n in ("run", "plan")}      # experiments/run.py has the same short name
import plan as P  # noqa: E402
import qrun  # noqa: E402
for name, module in others.items():
    sys.modules.pop(name, None)
    if module:
        sys.modules[name] = module


def write(tmp: Path, queue: dict, steps=(), cc="bbr3") -> Path:
    topo = {"publishers": {"p": {"cc_algo": cc}}, "routers": {"r": {}}, "subscribers": {"c": {"connects_to": "p"}},
            "links": [{"from": "p", "to": "r"}, {"from": "r", "to": "c"}]}
    scen = {"duration_s": 20, "links": [{"from": "r", "to": "c", "forward": {"bandwidth_mbps": 12}}],
            "routers": {"r": {"egress": {"c": queue}}},
            "events": [{"at_s": t, "type": "link", "from": "r", "to": "c", "bandwidth_mbps": m} for t, m in steps]}
    (tmp / "topology.yaml").write_text(yaml.safe_dump(topo))
    (tmp / "scenario.yaml").write_text(yaml.safe_dump(scen))
    return tmp


def records(folder: Path, kind: str) -> list[dict]:
    return [dict(w.split("=", 1) for w in line.split()[1:]) for line in P.build(folder, folder, 1, "matched")
            if line.startswith(kind + " ")]


def egress(folder: Path) -> dict:
    return next(e for e in records(folder, "egress") if (e["node"], e["peer"]) == ("r", "c"))


def test_a_pfifo_keeps_its_time_when_the_rate_falls(tmp_path):
    write(tmp_path, {"aqm": "pfifo", "queue_limit_packets": 150}, [(5, 1.5), (8, 0.7), (12, 12), (15, 24)])
    e = egress(tmp_path)
    assert (e["limit_p"], e["limit_max_p"]) == ("150", "300")
    # 150 ms of 1500 B packets at every rate, but never fewer than 10
    assert [x["limit_p"] for x in records(tmp_path, "linkevent")] == ["19", "10", "150", "300"]


def test_a_queue_without_rate_changes_has_a_fixed_limit(tmp_path):
    assert "limit_max_p" not in egress(write(tmp_path, {"aqm": "pfifo", "queue_limit_packets": 150}))


def test_only_a_link_with_a_rate_can_drop(tmp_path):
    """The frames of 1000 clients leave at the same moment: a queue of 1000 packets on an unlimited link dropped 3-4 % of all"""
    write(tmp_path, {"aqm": "pfifo", "queue_limit_packets": 150})
    limits = {(e["node"], e["peer"]): int(e["limit_p"]) for e in records(tmp_path, "egress")}
    assert limits.pop(("r", "c")) == 150 and len(limits) == 3 and set(limits.values()) == {P.UNLIMITED_P} and P.UNLIMITED_P >= 1_000_000


def test_the_limit_of_codel_does_not_follow_the_rate(tmp_path):
    write(tmp_path, {"aqm": "codel", "queue_limit_packets": 1000, "ecn": False}, [(5, 1)])
    assert "limit_max_p" not in egress(tmp_path) and "limit_p" not in records(tmp_path, "linkevent")[0]


def test_red_has_the_testbeds_settings(tmp_path):
    from quiclab.orchestrator import shaping
    red = {"aqm": "red", "queue_limit_packets": 200, "red_min_bytes": 45000, "red_max_bytes": 150000, "ecn": False}
    e = egress(write(tmp_path, red))
    tc = shaping._red_profile(45000, 150000, 200)
    assert tc == f"limit {e['limit_b']} min {e['min_b']} max {e['max_b']} avpkt {e['avpkt']} burst 67 probability {e['max_p']}"
    assert float(e["qw"]) == 2.0 ** -shaping._red_wlog(45000, 67, 1200)


@pytest.mark.parametrize("queue, steps", [
    ({"aqm": "pfifo"}, []),                                                       # no limit
    ({"aqm": "codel", "ecn": False}, []),
    ({"aqm": "red", "queue_limit_packets": 200, "ecn": False}, [(5, 6)]),         # thresholds in bytes
    ({"aqm": "fq_codel", "queue_limit_packets": 1000, "ecn": False}, []),
])
def test_what_the_simulation_cannot_do_is_refused(tmp_path, queue, steps):
    with pytest.raises(P.Unsupported):
        P.build(write(tmp_path, queue, steps), tmp_path, 1, "matched")


def test_the_controller_follows_the_plan(tmp_path):
    q = {"aqm": "pfifo", "queue_limit_packets": 150}
    assert qrun.plan_cc(write(tmp_path, q, cc="bbr3")) == "bbr"        # picoquic's name of its BBRv3
    assert qrun.plan_cc(write(tmp_path, q, cc="bbr")) == "bbr1"
    with pytest.raises(SystemExit):
        qrun.plan_cc(write(tmp_path, q, cc="bbr2"))


def test_each_direction_has_its_own_delay_jitter_and_loss(tmp_path):
    folder = write(tmp_path, {"aqm": "pfifo", "queue_limit_packets": 150})
    topo, scen = (yaml.safe_load((folder / f).read_text()) for f in ("topology.yaml", "scenario.yaml"))
    topo["routers"]["r"] = {"queue_metrics": {"enabled": True}}
    (folder / "topology.yaml").write_text(yaml.safe_dump(topo))
    way = {"delay_ms": 20, "jitter_ms": 5, "loss_pct": 1}
    scen["links"][0]["reverse"] = way | {"jitter_distribution": "truncnormal", "jitter_keep_order": True}
    scen["events"] = [{"at_s": 5, "type": "link", "from": "r", "to": "c", "direction": "reverse", "delay_ms": 60}]
    (folder / "scenario.yaml").write_text(yaml.safe_dump(scen))
    line = next(x for x in records(folder, "link") if x["b"] == "c")
    assert (line["netem"], line["delay_ab"], line["delay_ba"], line["jitter_ab"], line["jitter_ba"], line["loss_ab"], line["loss_ba"]) == (
        "1", "0.0", "0.02", "0.0", "0.005", "0", "0.01")
    assert records(folder, "linkevent") == [{"t_s": "5", "a": "c", "b": "r", "delay_s": "0.06"}]
    assert "netem" not in next(x for x in records(folder, "link") if x["b"] == "r")
    scen["links"][0]["forward"] = {"bandwidth_mbps": 12, "delay_ms": 10}
    scen["events"][0] |= {"direction": "forward"}
    (folder / "scenario.yaml").write_text(yaml.safe_dump(scen))
    with pytest.raises(P.Unsupported):
        P.build(folder, folder, 1, "matched")
    scen["events"] = []
    scen["links"][0] = {"from": "r", "to": "c", "forward": {"bandwidth_mbps": 12}, "reverse": {"delay_ms": 20, "jitter_ms": 5}}
    (folder / "scenario.yaml").write_text(yaml.safe_dump(scen))
    with pytest.raises(P.Unsupported):                      # jitter that changes the order
        P.build(folder, folder, 1, "matched")
