"""The viewer's server: the points of a chart, the groups over time, and what it must refuse."""
import sys
import threading
import time
import urllib.error
import urllib.request

import numpy as np
import pytest

from evaluation.viewer import data
from evaluation.viewer import job as J
from evaluation.viewer.__main__ import answer, server


def test_few_points_stay_as_they_are():
    t = np.arange(0, 10, 1.0)
    assert data.thin(t, t * 2, 3, 5) == [[2, 4], [3, 6], [4, 8], [5, 10], [6, 12]]      # one neighbour on each side
    assert data.thin(t[:0], t[:0], 0, 1) == []


def test_thinning_keeps_every_peak_and_gap():
    t = np.linspace(0, 100, 100_000)
    x = np.zeros_like(t)
    x[33_333], x[70_001], x[50_000] = 500, -7, np.nan
    p = data.thin(t, x, 0, 100)
    v = [y for _, y in p]
    assert len(p) <= 3 * data.POINTS + 2 and 500 in v and -7 in v and None in v
    assert [a for a, _ in p] == sorted(a for a, _ in p)


def test_groups_over_time(tmp_path):
    (tmp_path / "baselines").mkdir()
    rows = [(0, "a", 1), (0, "b", 1), (1, "a", 5), (1, "b", 5), (2, "a", 1), (2, "b", 2)]
    (tmp_path / "baselines" / "m.csv").write_text("t_s,window_s,client,label\n" + "".join(f"{t},1,{c},{g}\n" for t, c, g in rows))
    a = [(s["t_start"], s["t_end"], s["group"]) for s in data.group_spans(tmp_path, "m", 9) if s["client"] == "a"]
    assert a == [(1, 3, "a;b"), (3, 9, "a")]                     # another label number is the same group


def test_rates():
    t, x = data._rate(np.array([0.05, 0.1, 0.25, 7.0]), np.array([1, 1, 4, 9.0]), 0.6)
    assert np.allclose(t, [0.1, 0.3, 0.5]) and np.allclose(x, [10, 20, 0])
    t, x = data._counter(np.array([0.0, 1.0]), np.array([0.0, 100.0]), 1.0)
    assert np.allclose(x, 100)


@pytest.mark.parametrize("path, q", [
    ("/api/run", {"campaign": "..", "run": "x"}), ("/api/run", {"campaign": "c", "run": "../secret"}), ("/api/run", {"campaign": "c"}),
    ("/api/log", {"campaign": "c", "run": "r", "file": "../events.csv"}), ("/api/csv", {"campaign": "c", "file": "results.json"}),
    ("/api/csv", {"campaign": "c", "file": "../r/events.csv"}), ("/api/results", {"campaign": "c"}), ("/../data.py", {}),
    ("/api/charts", {"campaign": "c", "run": "r", "keys": "rtt", "from": "nan", "to": "1"})])
def test_refused(tmp_path, path, q):
    (tmp_path / "c" / "r" / "logs").mkdir(parents=True)
    (tmp_path / "secret").mkdir()
    (tmp_path / "c" / "r" / "events.csv").write_text("x")
    with pytest.raises(data.NotFound):
        answer(tmp_path, path, q)


def test_pages_and_empty_folder(tmp_path):
    assert answer(tmp_path, "/", {})[1].startswith(b"<!doctype html>")
    assert answer(tmp_path / "missing", "/api/campaigns", {})[1]["campaigns"] == []


def test_a_cancelled_frame_is_missing_once(tmp_path):
    """Frame 1 never arrived; 2 was cancelled and is in both sender lists; 3 was cancelled and is only in the drop list"""
    pub, client = tmp_path / "publishers" / "pub", tmp_path / "clients"
    pub.mkdir(parents=True)
    client.mkdir()
    (pub / "a-frames.csv").write_text("index,send_us\n0,0\n1,33000\n2,66000\n4,133000\n")
    (pub / "a-drops.csv").write_text("t_us,index,age_us,sent\n566000,2,500000,0\n600000,3,500000,0\n")
    (client / "a-frames.csv").write_text("index,recv_us\n0,20000\n4,150000\n")
    _, x = data._client(tmp_path, "missing", "a", 0.0, 1.0)
    assert x.sum() * data.RATE_S == pytest.approx(3)
    _, x = data._client(tmp_path, "latency", "a", 0.0, 1.0)
    assert x[0] == 20 and np.isnan(x[1]) and np.isnan(x[2]) and x[3] == 17


def _end(job):
    end = time.monotonic() + 10
    while job.status()["state"] == "running" and time.monotonic() < end:
        time.sleep(0.02)
    return job.status()


def test_score_job(tmp_path, monkeypatch):
    monkeypatch.setattr(J.runner, "running", lambda lock=None: "")
    (tmp_path / "c").mkdir()
    job = J.Job([sys.executable, "-u", "-c", "import time; print('1/2 a: computed'); print('2/2 b: computed'); time.sleep(0.5)"])
    assert job.status()["state"] == "none"
    assert job.start(tmp_path, "c")["state"] == "running"
    with pytest.raises(J.Busy):
        job.start(tmp_path, "c")                                 # one at a time
    s = _end(job)
    assert (s["state"], s["campaign"], s["done"], s["total"]) == ("done", "c", 2, 2)
    with pytest.raises(data.NotFound):
        job.start(tmp_path, "../c")


def test_score_job_reports_a_failure_and_ends_with_the_viewer(tmp_path, monkeypatch):
    monkeypatch.setattr(J.runner, "running", lambda lock=None: "")
    (tmp_path / "c").mkdir()
    job = J.Job([sys.executable, "-c", "raise SystemExit('no finished run')"])
    job.start(tmp_path, "c")
    s = _end(job)
    assert s["state"] == "failed" and "no finished run" in s["text"]
    job = J.Job([sys.executable, "-c", "import time; time.sleep(60)"])
    job.start(tmp_path, "c")
    job.stop()
    assert _end(job)["state"] == "failed"


def test_no_scoring_while_runs_are_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(J.runner, "running", lambda lock=None: "/x/.runs/night")
    (tmp_path / "c").mkdir()
    with pytest.raises(J.Busy, match="night"):
        J.Job(["false"]).start(tmp_path, "c")


def test_only_the_own_page_can_press_the_button(tmp_path, monkeypatch):
    (tmp_path / "c").mkdir()
    s = server(tmp_path, port=0)
    started = []
    monkeypatch.setattr(s.RequestHandlerClass.job, "start", lambda root, c: started.append(c) or {"state": "running"})
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_address[1]}/api/score?campaign=c"
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(url, method="POST"))
        assert e.value.code == 404 and not started
        urllib.request.urlopen(urllib.request.Request(url, method="POST", headers={"X-Quiclab": "score"}))
        assert started == ["c"]
    finally:
        s.shutdown()
        s.server_close()
