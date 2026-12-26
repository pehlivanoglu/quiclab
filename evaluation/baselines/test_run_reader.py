import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_reader import Run  # noqa: E402


def test_every_client_is_read_from_its_own_server(tmp_path):
    (tmp_path / "topology.yaml").write_text(yaml.safe_dump(
        {"publishers": {"p1": {}, "p2": {}}, "subscribers": {"c1": {"connects_to": "p1"}, "c2": {"connects_to": "p2"}}}))
    (tmp_path / "scenario.yaml").write_text(yaml.safe_dump(
        {"duration_s": 30, "routers": {"r1": {"egress": {"r2": {"aqm": "pie"}}}}}))      # no router-level queue
    (tmp_path / "events.csv").write_text("event,applied_s,applied_mono_ns\nepoch,0.5,2500000000\nend,30,32000000000\n")
    run = Run(tmp_path)
    assert run.subs == ["c1", "c2"] and run.duration == 30
    assert run.sender_file("c1", "acks") == tmp_path / "publishers" / "p1" / "c1-acks.csv"
    assert run.sender_file("c2", "owd") == tmp_path / "publishers" / "p2" / "c2-owd.csv"
    assert run.t_mono_us(3_000_000) == 1.0


def test_the_time_of_the_methods_when_clients_join_and_leave(tmp_path):
    def run(events):
        (tmp_path / "topology.yaml").write_text(yaml.safe_dump({"subscribers": {"c1": {}, "c2": {}, "c3": {}}}))
        (tmp_path / "scenario.yaml").write_text(yaml.safe_dump({"duration_s": 30, "events": events}))
        (tmp_path / "events.csv").write_text("event,applied_s,applied_mono_ns\nepoch,0,0\n")
        return Run(tmp_path)
    times = {"c1": (1.0, 29.0), "c2": (2.0, 28.0), "c3": (10.0, 20.0)}
    join, leave = [[{"type": t, "subscriber": c} for c in times] for t in ("join", "leave")]
    assert run([join[2], leave[2]]).span(times) == (2.0, 28.0)
    assert run(join).span(times) == (1.0, 20.0)             # every client joins later: from the first of them
    assert run(join + leave).span(times) == (1.0, 29.0)
