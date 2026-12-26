"""Why a frame was late (evaluation/truth/cause.py)"""
import math
import sys
from pathlib import Path

import numpy as np
import pytest

QL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(QL))
from evaluation.truth import cause as K  # noqa: E402
from evaluation.truth import congestion as G  # noqa: E402

INF = math.inf


def why(sent, wait, mine, increase, dropped=(), size=2000, ready=0.0, cancelled=None):
    """Packets of 1000 bytes"""
    drop = np.zeros(len(sent), bool)
    drop[list(dropped)] = True
    return K.frame_cause(np.array(sent, float), np.array(wait, float), drop, np.array(mine, int), np.full(len(sent), 1000),
                         size, ready, increase, cancelled)[0]


@pytest.mark.parametrize("expected,case", [
    ("drop", dict(sent=[0, 1, 90], wait=[0, 0, 0], mine=[0, 1, 2], increase=120, dropped=[1])),
    ("queue", dict(sent=[0, 1], wait=[110, 119], mine=[0, 1], increase=120)),
    ("other", dict(sent=[0, 1], wait=[1, 1], mine=[0, 1], increase=120)),                                    # jitter on the path
    ("other", dict(sent=[0, 1, 110], wait=[0, 0, 0], mine=[0, 1, 2], increase=120)),                         # random loss: resent, held only 1 ms
    ("wait", dict(sent=[10, 20, 100, 110], wait=[40, 40, 0, 0], mine=[2, 3], increase=120)),
    ("wait", dict(sent=[10, 20, 100, 110], wait=[0, 0, 0, 0], mine=[2, 3], increase=120, dropped=[0])),
    ("cca", dict(sent=[10, 20, 100, 110], wait=[1, 1, 0, 0], mine=[2, 3], increase=120)),
    ("cca", dict(sent=[*range(10, 20), 100, 110], wait=[9, 9, *[0] * 10], mine=[10, 11], increase=120)),     # 2 of 10 met a queue
    ("cca", dict(sent=[100, 110], wait=[0, 0], mine=[0, 1], increase=120)),                                  # nothing else was sent
    ("wait", dict(sent=[10, 400], wait=[50, 60], mine=[], increase=INF, cancelled=500)),                     # cancelled before a byte left
    ("cca", dict(sent=[10, 400], wait=[0, 0], mine=[], increase=INF, cancelled=500)),
    ("other", dict(sent=[0, 1], wait=[0, 0], mine=[0, 1], increase=INF, cancelled=500)),                     # all left at once, then lost on the path
])
def test_frame(expected, case):
    assert why(**case) == expected


def test_the_link_that_made_a_frame_late():
    core, leaf = ("r0", "r1"), ("r1", "ra")

    def link(kind, shown_by, core_wait, leaf_wait, core_drop=(), leaf_drop=()):
        hops = {}
        for hop, wait, drops in ((core, core_wait, core_drop), (leaf, leaf_wait, leaf_drop)):
            hops[hop] = np.array(wait, float), np.isin(range(len(wait)), drops)
        return K.frame_link(kind, np.array(shown_by), hops)
    assert link("queue", [1], [90, 10], [0, 80]) == leaf                        # the last packet counts, not the first
    assert link("drop", [0], [90, 0], [0, 0], leaf_drop=[0]) == leaf            # waited in the core, dropped at the leaf
    assert link("wait", [0, 1, 2], [90, 0, 0], [6, 6, 6]) == leaf               # most packets
    assert link("wait", [0, 1], [6, 6], [40, 40]) == leaf                       # as many packets: the longer wait
    assert link("wait", [0, 1], [40, 40], [0, 0], leaf_drop=[1]) == core


def test_labels_give_the_late_frames_of_an_episode():
    send = np.arange(300) / 30
    lat = np.full(300, 0.05)
    lat[100:120] = 0.3
    lat[110] = 0.05
    e, = G.label(G.Session(send, send + lat, 10.0, []), 0.05, G.Params())[0]
    assert e["late"].tolist() == [i for i in range(100, 120) if i != 110]


def parts(kinds, after_network=False):
    """One late frame every 0.1 s from 10 s on"""
    known = 10 + np.arange(len(kinds)) / 10
    return [(round(a, 3), round(b, 3), w) for a, b, w in K.parts_of(kinds, known, 10.0, 10 + len(kinds) / 10, after_network)]


def test_parts():
    assert parts(["drop"] * 3 + ["queue", "wait"]) == [(10, 10.5, "network")]
    assert parts(["wait"] * 5 + ["cca"] * 5) == [(10, 10.5, "network"), (10.5, 11, "recovering")]
    assert parts(["cca"] * 5) == [(10, 10.5, "slow sender")]
    assert parts(["cca"] * 5, after_network=True) == [(10, 10.5, "recovering")]
    assert parts(["cca"] * 5 + ["drop"] * 5) == [(10, 10.5, "slow sender"), (10.5, 11, "network")]
    assert parts(["other"] * 5) == [(10, 10.5, "other")]


def test_a_part_shorter_than_200_ms_joins_its_neighbour():
    assert parts(["wait"] * 5 + ["cca"] + ["wait"] * 5) == [(10, 11.1, "network")]
    assert parts(["cca"] + ["wait"] * 5) == [(10, 10.6, "network")]
    assert parts(["drop"] + ["cca"] * 9) == [(10, 11, "recovering")]             # one real drop, then only the sender is slow
    assert parts(["cca"] * 6 + ["drop"] + ["cca"] * 3) == [(10, 11, "slow sender")]           # the drop came later: not its cause
    assert parts(["cca", "drop"] * 5)[0][0] == 10 and parts(["cca", "drop"] * 5)[-1][1] == 11
