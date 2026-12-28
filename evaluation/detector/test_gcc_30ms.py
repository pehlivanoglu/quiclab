"""The second condition on GCC's alarms: high enough, long enough, soon enough, and nothing before the sender knows it"""
import numpy as np
import pytest

from evaluation.detector import gcc_30ms as G

MS = 1000


def packets(*high, base=20.0, ack=50):
    """A packet every 10 ms for 20 s; high: (from ms, to ms, extra delay ms). The sender knows of it `ack` ms after sending"""
    out = []
    for t in range(0, 20_000, 10):
        extra = sum(x for a, b, x in high if a <= t < b)
        out.append((t * MS, int((t + base + extra) * MS), 1200, (t + ack) * MS))
    return out


@pytest.mark.parametrize("high, found", [
    ([(5000, 5500, 40)], 5150), ([(5000, 5500, 30)], 5150), ([(5000, 5500, 29)], None),      # 30 ms, held for 100 ms
    ([(5000, 5100, 200)], None), ([(5000, 5110, 200)], 5150),                                # too short, just long enough
    ([(5900, 7000, 40)], 6050), ([(6000, 7000, 40)], None)])                                 # at most 1 s after GCC's alarm
def test_confirmed(high, found):
    out = G.confirm(packets(*high), [(5060 * MS, 5070 * MS)])
    assert [a for a, _ in out] == ([] if found is None else [found * MS])


def test_it_starts_at_the_confirmation_and_ends_with_gcc():
    p = packets((5000, 6000, 40))
    assert G.confirm(p, [(5060 * MS, 5900 * MS)]) == [(5150 * MS, 5900 * MS)]
    assert G.confirm(p, [(5060 * MS, 5070 * MS)]) == [(5150 * MS, 5200 * MS)]
    assert G.confirm(p, [(5300 * MS, 5400 * MS)]) == [(5300 * MS, 5400 * MS)]               # already high: no waiting


def test_two_alarms_with_one_confirmation_are_one():
    assert len(G.confirm(packets((5000, 6000, 40)), [(5060 * MS, 5070 * MS), (5080 * MS, 5090 * MS)])) == 1


def test_a_lasting_higher_delay_becomes_the_new_lowest():
    p = packets((2000, 20_000, 40))
    assert G.confirm(p, [(5000 * MS, 5100 * MS)]) and not G.confirm(p, [(14_000 * MS, 14_100 * MS)])


def test_rolling_min_and_nothing_to_do():
    t = np.array([0, 1, 1, 2, 5]) * 1_000_000
    assert G.rolling_min(t, np.array([3.0, 1, 2, 4, 9]), 1.0).tolist() == [3, 1, 1, 1, 9]
    assert G.confirm([], [(1, 2)]) == [] and G.confirm(packets(), []) == []
