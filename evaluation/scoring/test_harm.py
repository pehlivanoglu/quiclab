"""The detector's score by level of harm: what is counted, the warning time and the means over configurations"""
import pytest

from evaluation.scoring import harm as H


def congestion(run, level, alarm="", miss="", after_up=0, start="network"):
    return {"run_id": run, "start": start, "after_up": after_up, "found": int(alarm != ""), "late": 0, "chance": 0.1, "first_alarm": alarm,
            **{f"level_{d}": level for d in (600, 400, 300)}, **{f"t_miss_{d}": miss for d in (600, 400, 300)}}


def run(name, config):
    return {"run_id": name, "config": config, "cc": "bbr2", "queue": "pfifo", "start": "network"}


RUNS = [run("a-r1", "a"), run("a-r2", "a"), run("b-r1", "b"), run("c-r1", "c")]                       # c has no congestion
EPISODES = [congestion("a-r1", "harmful", 10.0, 10.8), congestion("a-r1", "mild"), congestion("a-r2", "harmful", 10.0, 9.9), congestion("a-r2", "harmful", "", 9.9),
            congestion("b-r1", "harmful", 5.0, 5.4), congestion("b-r1", "harmful", "", 5.4, after_up=1)]


def rows():
    out = H.summarize(H.per_run(RUNS, EPISODES), EPISODES)
    return {r["level"]: r for r in out if r["group"] == "all" and r["player_ms"] == 600}


def test_shares_are_means_over_configurations_without_those_after_an_up():
    r = rows()
    assert (r["harmful"]["congestions"], r["harmful"]["configs"]) == (4, 2)
    assert r["harmful"]["share"] == pytest.approx((3 / 4 + 1) / 2) and r["harmful"]["found"] == pytest.approx((2 / 3 + 1) / 2)
    assert (r["mild"]["congestions"], r["mild"]["found"], r["mild"]["configs"]) == (1, 0, 1)
    assert (r["serious"]["congestions"], r["serious"]["found"]) == (0, "")


def test_warning_is_from_the_alarm_to_the_first_missed_frame():
    r = rows()
    assert r["harmful"]["warning_median_s"] == pytest.approx(0.4)                                    # 0.8, -0.1 and 0.4
    assert r["harmful"]["in_time"] == pytest.approx((1 / 3 + 1) / 2)                                 # found too late to warn: not in time
    assert r["mild"]["warning_median_s"] == "" and r["mild"]["in_time"] == ""


def test_nothing_to_score():
    assert H.per_run(RUNS, []) == [] and H.summarize([], []) == []
