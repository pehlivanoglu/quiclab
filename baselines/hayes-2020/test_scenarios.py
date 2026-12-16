from scenarios import Experiment, teacup


def test_teacup_forward_and_ack_paths():
    e = Experiment(1)
    teacup(e, 2, True)
    assert e.b.routes["bg-a"]["path"][1:-1] == ["a", "merge", "end"]
    assert e.b.routes["bg-b"]["path"][1:-1] == ["b", "merge", "end"]
    assert e.b.routes["return"]["path"][1:-1] == ["end", "merge"]
    assert e.queues["end"]["egress"]["merge"]["queue_limit_packets"] == 625
