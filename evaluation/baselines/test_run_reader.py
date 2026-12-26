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
