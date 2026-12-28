"""The congestion ground truth against its spec (docs/design/ground-truth.md)."""
import csv
import math
import sys
from pathlib import Path

import numpy as np
import pytest

QL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(QL))
from evaluation.truth import congestion as G  # noqa: E402

P, DT = G.Params(), 1 / 30
INF = math.inf


def video(seconds=30.0, normal=0.050, changes=()):
    """Session at 30 fps; changes: (from s, to s, latency s) by send time"""
    send = np.arange(round(seconds * 30)) * DT
    lat = np.full(len(send), normal)
    for a, b, x in changes:
        lat[(send >= a - 1e-9) & (send < b - 1e-9)] = x
    return G.Session(send, send + lat, seconds, [])


def episodes(s, p=P):
    return G.label(s, G.normal_of(s, p), p)[0]


def test_the_example_of_the_spec():
    e, = episodes(video(changes=[(10, 12, 0.180), (12, 30, 0.070)]))
    assert e["normal_ms"] == pytest.approx(50) and e["max_increase_ms"] == pytest.approx(130)
    assert e["t_onset"] == pytest.approx(10.150) and e["t_rise"] == pytest.approx(10.100)
    assert e["t_end"] == pytest.approx(12 - DT + 0.150)      # the last late frame is decided after the first clear one arrives
    assert (e["late_frames"], e["missing_frames"], e["miss"], e["open_at_end"]) == (60, 0, 0, 0)


@pytest.mark.parametrize("frames,found", [(5, 0), (6, 1)])
def test_six_late_frames_are_enough_whatever_the_timer_does(frames, found):
    for seed in range(20):
        s = video(changes=[(10, 10 + frames * DT, 0.180)])
        s.send = s.send + np.random.default_rng(seed).uniform(0, 0.0003, len(s.send))
        assert len(episodes(s)) == found


def test_one_clear_frame_neither_starts_nor_ends_an_episode():
    broken = video(changes=[(10, 10 + 5 * DT, 0.180), (10 + 6 * DT, 10 + 11 * DT, 0.180)])
    assert episodes(broken) == []
    e, = episodes(video(changes=[(10, 11, 0.180), (11 + DT, 12, 0.180)]))
    assert e["t_end"] == pytest.approx(12 - DT + 0.150) and e["late_frames"] == 59


def test_between_the_two_limits_an_episode_goes_on():
    e, = episodes(video(changes=[(10, 11, 0.180), (11, 15, 0.120)]))
    assert e["t_end"] == pytest.approx(15 - DT + 0.120) and e["late_frames"] == 30


def test_the_rise_starts_with_the_first_frame_that_is_not_clear():
    e, = episodes(video(changes=[(9, 9 + DT, 0.180), (9.5, 10, 0.120), (10, 11, 0.180)]))        # the late frame at 9 s stands alone
    assert e["t_rise"] == pytest.approx(9.6) and e["t_onset"] == pytest.approx(10.150)
    a, b = episodes(video(changes=[(10, 11, 0.180), (11, 11 + 6 * DT, 0.050), (11 + 6 * DT, 12, 0.180)]))
    assert a["t_end"] <= b["t_rise"] < b["t_onset"]


def test_limits_are_100_and_50_ms():
    assert len(episodes(video(changes=[(10, 11, 0.1501)]))) == 1 and episodes(video(changes=[(10, 11, 0.1499)])) == []


def test_missing_frames_and_the_deadline():
    e, = episodes(video(changes=[(10, 11, INF)]))
    assert (e["late_frames"], e["missing_frames"], e["miss"]) == (30, 30, 1) and math.isnan(e["max_increase_ms"])
    assert e["t_onset"] == pytest.approx(10.150)
    assert episodes(video(changes=[(10, 11, 0.601)]))[0]["miss"] == 1
    assert episodes(video(changes=[(10, 11, 0.599)]))[0]["miss"] == 0


@pytest.mark.parametrize("latency, player, level, miss", [
    (0.324, 600, "mild", ""), (0.326, 600, "serious", ""), (0.599, 600, "serious", ""), (0.601, 600, "harmful", 10.6), (INF, 600, "harmful", 10.6),
    (0.180, 300, "serious", ""), (0.170, 300, "mild", ""), (0.324, 300, "harmful", 10.3), (0.350, 400, "serious", ""), (0.401, 400, "harmful", 10.4)])
def test_levels_of_harm(latency, player, level, miss):
    """Normal is 50 ms, so the player's buffer is 550 ms with 600 ms, 250 ms with 300 ms"""
    e, = episodes(video(changes=[(10, 11, latency)]))
    assert G.level(e["normal_ms"], e["max_increase_ms"], e[f"t_miss_{player}"], player) == level
    assert e[f"t_miss_{player}"] == (miss if miss == "" else pytest.approx(miss))


def test_the_first_missed_frame_counts():
    e, = episodes(video(changes=[(10, 11, 0.400), (11, 12, 0.700), (12, 13, INF)]))
    assert e["t_miss_600"] == pytest.approx(11.6) and e["t_miss_300"] == pytest.approx(10.3)


def test_an_episode_still_open_at_the_end():
    e, = episodes(video(changes=[(25, 30, 0.180)]))
    assert e["open_at_end"] == 1 and e["t_end"] == 30


def test_normal_needs_thirty_frames_that_arrived():
    assert G.normal_of(video(seconds=29 * DT), P) is None
    assert G.normal_of(video(seconds=1.0), P) == pytest.approx(0.050)
    assert G.normal_of(video(changes=[(3, 30, INF)]), P) == pytest.approx(0.050)


def test_timeline_covers_the_session_once():
    s = video(changes=[(5, 5 + DT, 0.120), (10, 12, 0.180)])
    s.pauses = [(20.0, 20.2)]
    _, t = G.label(s, 0.050, P)
    assert t[0][0] == 0 and t[-1][1] == 30 and all(a[1] == b[0] and a[2] != b[2] for a, b in zip(t, t[1:]))
    # the frame at 5 s arrives at 5.120, the next one is decided at 5.120 too (4.5): no time in between
    assert [x[2] for x in t] == ["clear", "congested", "clear", "ambiguous", "clear"]
    assert t[3][:2] == (20.0, 20.2)
    s = video(changes=[(5, 5 + 3 * DT, 0.120)])
    _, t = G.label(s, 0.050, P)
    assert [x[2] for x in t] == ["clear", "ambiguous", "clear"] and t[1][0] == pytest.approx(5.120)


def test_a_pause_inside_an_episode_only_marks_it():
    s = video(changes=[(10, 12, 0.180)])
    s.pauses = [(11.0, 11.5)]
    e, = episodes(s)
    assert e["server_pause"] == 1 and G.label(s, 0.050, P)[1][1][2] == "congested"


# ---------------------------------------------------------------- a run folder

START = 1_700_000_000_000_000       # unix us of run time 0


def make(run, frames, drops=(), recv=None, events=(), end=20.0):
    """frames: {client: [(index, send s)]}; recv: {client: {index: recv s}}"""
    us = lambda t: START + round(t * 1e6)  # noqa: E731
    (run / "publishers" / "pub").mkdir(parents=True)
    (run / "clients").mkdir()
    (run / "topology.yaml").write_text("""publishers: {pub: {ladder_kbps: [1000]}}
subscribers: {a: {connects_to: pub, rate_kbps: 1000}}
routers: {r: {}}
links: [{from: pub, to: r}, {from: r, to: a}]
""")
    rows = [("epoch", 0, f"stream_start_unix_us={START}")] + [(*e, "") for e in events] + [("end", end, "")]
    (run / "events.csv").write_text("event,applied_s,applied_unix_ns,target,detail,status\n" + "".join(
        f"{n},{t},{us(t) * 1000},{'a' if n in ('leave', 'join') else ''},{d},applied\n" for n, t, d in rows))
    for stem, fs in frames.items():
        (run / "publishers" / "pub" / f"{stem}-frames.csv").write_text(
            "index,keyframe,size,send_us,write_us,stream\n" + "".join(f"{i},0,9,{us(t)},{us(t)},3\n" for i, t in fs))
        (run / "publishers" / "pub" / f"{stem}-drops.csv").write_text(
            "t_us,index,gop,keyframe,size,age_us,reason\n" + "".join(f"{us(t) + 500000},{i},0,0,9,500000,expired\n" for i, t in drops))
        (run / "clients" / f"{stem}-frames.csv").write_text(
            "index,keyframe,size,send_us,recv_us,owd_us,late_us\n" + "".join(
                f"{i},0,9,{us(t)},{us(recv[stem][i])},0,0\n" for i, t in fs if i in recv[stem]))


def test_a_run_folder(tmp_path):
    all_ = [(i, i / 30) for i in range(600)]
    frames = [f for f in all_ if not 300 <= f[0] < 330]                 # one second discarded by the server
    recv = {i: t + 0.05 for i, t in frames if i < 590}                  # the last ten never arrived: in flight
    make(tmp_path / "r", {"a": frames}, [f for f in all_ if 300 <= f[0] < 330], {"a": recv})
    out = G.write(tmp_path / "r")
    e, = csv.DictReader((out / "congestion.csv").open())
    assert (e["client_id"], e["missing_frames"], e["miss"], e["server_pause"], e["open_at_end"]) == ("a", "30", "1", "0", "0")
    assert float(e["t_onset"]) == pytest.approx(10.15, abs=1e-4)
    c, = csv.DictReader((out / "congestion-clients.csv").open())
    assert c["status"] == "labelled" and float(c["normal_ms"]) == pytest.approx(50, abs=0.01) and c["frames"] == "500"
    assert float(c["congested_s"]) + float(c["ambiguous_s"]) + float(c["clear_s"]) == pytest.approx(17, abs=0.01)      # 20 s without the first 3


def test_a_client_that_leaves(tmp_path):
    fs = [(i, i / 30) for i in range(303)]                          # the last 7 were still in flight when it left
    make(tmp_path / "r", {"a": fs}, (), {"a": {i: t + 0.05 for i, t in fs if i < 296}}, [("leave", 10.0)])
    s = G.load(tmp_path / "r", P)["a"]
    assert s.end == 10 and s.send[-1] == pytest.approx(295 / 30, abs=1e-5)
    episodes_, clients, _ = G.compute(tmp_path / "r")
    assert episodes_ == [] and clients[0]["missing_frames"] == 0


def test_the_first_three_seconds_of_a_connection_are_left_out(tmp_path):
    fs = [(i, i / 30) for i in range(360, 600)]                     # joins at 12 s
    make(tmp_path / "r", {"a": fs}, (), {"a": {i: t + (0.4 if t < 13.5 else 0.05) for i, t in fs}}, [("join", 12.0)])
    assert G.load(tmp_path / "r", P)["a"].send[0] == pytest.approx(15, abs=1e-4)
    assert G.compute(tmp_path / "r")[0] == []
    assert len(G.compute(tmp_path / "r", G.Params(startup_s=0))[0]) == 1


def test_congestion_that_lasts_beyond_the_start_is_labelled_from_there(tmp_path):
    fs = [(i, i / 30) for i in range(600)]
    make(tmp_path / "r", {"a": fs}, (), {"a": {i: t + (0.4 if t < 5 else 0.05) for i, t in fs}})
    e, = G.compute(tmp_path / "r")[0]
    assert e["t_onset"] == pytest.approx(3.15, abs=1e-3) and e["late_frames"] == 60


def test_a_connection_shorter_than_the_start_has_no_labels(tmp_path):
    fs = [(i, i / 30) for i in range(540, 600)]
    make(tmp_path / "r", {"a": fs}, (), {"a": {i: t + 0.4 for i, t in fs}}, [("join", 18.0)])
    episodes_, clients, timeline = G.compute(tmp_path / "r")
    assert episodes_ == timeline == [] and (clients[0]["status"], clients[0]["frames"]) == ("normal unknown", 0)


def test_late_production_is_a_server_pause(tmp_path):
    fs = [(i, max(i / 30, 10.2 if 300 <= i <= 306 else 0)) for i in range(600)]      # frames 300-306 all made at 10.2 s
    make(tmp_path / "r", {"a": fs}, (), {"a": {i: t + 0.05 for i, t in fs}})
    s = G.load(tmp_path / "r", P)["a"]
    assert [(round(a, 3), round(b, 3)) for a, b in s.pauses] == [(10.0, 10.2)]
    spans = [r for r in G.compute(tmp_path / "r")[2] if r["label"] == "ambiguous"]
    assert [(r["t_start"], r["t_end"]) for r in spans] == [(pytest.approx(10.0, abs=1e-3), pytest.approx(10.2, abs=1e-3))]
