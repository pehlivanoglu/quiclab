"""The detector scorer's rules on hand-made labels and alarms"""
import sys
from pathlib import Path

import pytest

QL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(QL))
from evaluation.scoring import detector as S  # noqa: E402

# clear from 3 to 100 s, but for one congestion: rise 10.0, label 10.3-15.0
ONE = [{"t_rise": 10.0, "t_onset": 10.3, "t_end": 15.0, "start": "network"}]
LINE = [(3.0, 10.2, "clear"), (10.2, 10.3, "ambiguous"), (10.3, 15.0, "congested"), (15.0, 60.0, "clear"), (60.0, 61.0, "ambiguous"),
        (61.0, 100.0, "clear")]


def score(*on, episodes=ONE, line=LINE):
    return S.score_client(episodes, line, [(t, t + 0.2) for t in on])


@pytest.mark.parametrize("on,found,late,false", [
    ([], 0, 0, 0),
    ([9.0], 0, 0, 1),                    # before the latency rises
    ([10.2], 1, 0, 0),                   # early: before the label
    ([10.8], 1, 0, 0),
    ([11.0], 1, 0, 0),
    ([11.1], 0, 1, 0),                   # too late to be found, but not false (user)
    ([13.0, 14.0], 0, 1, 0),
    ([10.8, 13.0], 1, 0, 0),
    ([15.3], 0, 0, 0),                   # just after the end
    ([15.6], 0, 0, 1),
    ([60.5], 0, 0, 0),                   # ambiguous
    ([2.0, 100.5], 0, 0, 0),             # outside the labelled time
    ([20.0, 30.0, 10.5], 1, 0, 2),
])
def test_one_alarm(on, found, late, false):
    r = score(*on)
    c, = r["congestions"]
    assert (c["found"], c["late"], r["false"]) == (found, late, false)


def test_an_alarm_that_was_already_on_is_not_new():
    r = S.score_client(ONE, LINE, [(9.0, 16.0)])
    assert r["congestions"][0]["found"] == 0 and r["false"] == 1 and r["congestions"][0]["covered_s"] == pytest.approx(4.7)


def test_delays_clear_time_and_cover():
    r = score(10.5)
    c, = r["congestions"]
    assert c["delay_s"] == pytest.approx(0.5) and c["delay_after_label_s"] == pytest.approx(0.2)
    assert c["covered_s"] == pytest.approx(0.2) and c["congested_s"] == pytest.approx(4.7)
    assert r["clear_s"] == pytest.approx((10 - 3) + (60 - 15.5) + (100 - 61))


@pytest.mark.parametrize("gap,congestions", [(0.9, 1), (1.0, 2), (3.0, 2)])
def test_close_episodes_are_one_congestion(gap, congestions):
    second = {"t_rise": 15 + gap - 0.1, "t_onset": 15 + gap, "t_end": 20.0, "start": "slow sender"}
    line = [(3.0, 10.3, "clear"), (10.3, 15.0, "congested"), (15.0, 15 + gap, "clear"), (15 + gap, 20.0, "congested"), (20.0, 100.0, "clear")]
    r = score(15.7, episodes=[*ONE, second], line=line)
    assert len(r["congestions"]) == congestions and r["congestions"][0]["start"] == "network"
    assert r["false"] == (0 if gap == 0.9 else 1)              # in a short gap it belongs to the congestion


def test_chance_grows_with_the_number_of_alarms():
    assert score(50.0)["congestions"][0]["chance"] < 0.1
    assert score(*range(3, 100))["congestions"][0]["chance"] == 1.0


def test_summary_adds_repetitions_and_averages_configurations():
    def row(run, config, congestions, found, false):
        return dict(run_id=run, config=config, cc="bbr2", queue="pfifo", start="network", congestions=congestions, found=found, late=0,
                    chance=0.0, covered_s=0.0, congested_s=1.0, false_alarms=false, clear_s=3600.0, ctrl_false_alarms=0, ctrl_clear_s=0.0)
    out = S.summarize([row("a-r1", "a", 1, 1, 0), row("a-r2", "a", 3, 1, 4), row("b-r1", "b", 1, 1, 0)], [])
    assert [r["group"] for r in out] == ["all", "cc", "queue"]
    assert out[0]["found"] == pytest.approx((2 / 4 + 1) / 2) and out[0]["false_per_clear_hour"] == pytest.approx((2 + 0) / 2)
    assert out[0]["congestions"] == 5 and out[0]["configs"] == 2 and out[0]["ctrl_false_per_clear_hour"] == ""
