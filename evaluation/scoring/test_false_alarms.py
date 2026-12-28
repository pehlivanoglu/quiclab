"""What explains a false alarm: the kinds, the facts around it, the random moments and the means over configurations"""
import math

import numpy as np
import pytest

from evaluation.scoring import false_alarms as F


@pytest.mark.parametrize("to_rise, frame, queue, delay, kind", [
    (0.4, 80, 60, 60, "early"), (1.0, 0, 0, 0, "early"), (1.1, 50, 60, 60, "short delay"), (math.inf, 49, 30, 30, "router queue"),
    (math.inf, 10, 4, 30, "other delay"), (math.inf, 10, 4, 4, "nothing"), (math.inf, 10, math.nan, 30, "not checked"), (math.inf, 60, math.nan, 0, "short delay")])
def test_kinds(to_rise, frame, queue, delay, kind):
    assert F.kind_of(to_rise, frame, queue, delay) == kind


def test_growth_counts_only_upwards():
    assert F.growth(np.array([40, 30, 10, 35, 20.0])) == 25
    assert F.growth(np.array([50, 20, 0.0])) == 0 and F.growth(np.empty(0)) == 0


def client(**more):
    """A packet every 10 ms and a frame every 100 ms; the queue goes from 0 to 30 ms at 5 s and is empty again at 6 s"""
    t = np.arange(0, 20, 0.01)
    wait = np.where((t >= 5) & (t < 6), 30.0, 0.0)
    return {"known": t, "sent": (t * 1e6).astype(int), "wait": wait, "delay": wait + 20, "frame_t": np.arange(0, 20, 0.1), "frame_ms": np.full(200, 5.0),
            "rises": np.array([10.0]), "ends": np.array([12.0]), "keyframes": np.arange(0, 20, 1.0), "unusable": False, "buffer_ms": 550.0} | more


def test_facts_use_only_what_the_sender_knew():
    c = client()
    f = F.facts(5.2, c)
    assert (f["kind"], f["queue_ms"], f["queue_grew_ms"], f["delay_grew_ms"]) == ("router queue", 30, 30, 30)
    assert f["since_keyframe_s"] == pytest.approx(0.2) and f["since_congestion_s"] == ""
    assert F.facts(4.9, c)["kind"] == "nothing"                  # it grows only later
    assert F.facts(5.8, c)["queue_grew_ms"] == 0                 # high, but it grew longer ago than the window
    assert F.facts(9.5, c)["kind"] == "early" and F.facts(8.5, c)["kind"] == "nothing"
    assert F.facts(13.0, c)["since_congestion_s"] == pytest.approx(1.0)
    f = F.facts(5.2, client(unusable=True))
    assert f["kind"] == "not checked" and math.isnan(f["queue_ms"])


def test_the_used_part_of_the_buffer():
    assert F.facts(5.2, client())["buffer_used"] == pytest.approx(5 / 550)
    assert F.facts(5.2, client(frame_ms=np.full(200, math.inf)))["buffer_used"] == 1        # a frame that never arrived
    assert F.facts(5.2, client(frame_ms=np.full(200, -2.0)))["buffer_used"] == 0


def test_random_moments_lie_in_the_clear_time():
    free = [(3.0, 4.0), (10.0, 13.0)]
    t = F.random_moments(free, 4000, np.random.default_rng(1))
    inside = [((t >= a) & (t <= b)).mean() for a, b in free]
    assert sum(inside) == 1 and inside[0] == pytest.approx(0.25, abs=0.03)


def row(run, n, random, clear=3600.0, queue="pfifo"):
    zero = {k: 0 for k in F.RUN}
    return zero | {"run_id": run, "config": run[:-3], "queue": queue, "cc": "mix", "false_alarms": n, "clear_s": clear, "n_router queue": n,
                   "random_router queue": random, "grew_30": n, "random_grew_0": n}


def test_mean_over_configurations():
    s = F.summarize([row("a-r1", 10, 5), row("a-r2", 30, 5), row("b-r1", 10, 0), row("quiet-r1", 0, 0)])
    q = next(x for x in s if x["group"] == "all" and x["kind"] == "router queue")
    assert q["share"] == 1 and q["random_share"] == pytest.approx((10 / 40 + 0) / 2) and (q["false_alarms"], q["configs"]) == (50, 3 - 1)
    assert q["per_clear_hour"] == pytest.approx((20 + 10 + 0) / 3)              # a configuration without false alarms counts here
    d = {x["from_ms"]: x for x in F.distribution([row("a-r1", 10, 5)])}
    assert d[30]["share"] == 1 and d[30]["random_share"] == 0 and d[0]["random_share"] == 1
