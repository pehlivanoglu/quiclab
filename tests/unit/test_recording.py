"""Sound recordings (quiclab/recording.py) and what the campaign does with bad ones (k8_suite.record / main)."""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "experiments" / "k8")]
import k8_suite as k8  # noqa: E402
from quiclab import recording as R  # noqa: E402


def make(run, holes=(), lost=0, reasons=""):
    (run / "publishers" / "pub").mkdir(parents=True)
    (run / "events.csv").write_text("event,applied_mono_ns\nepoch,1000000000\nend,61000000000\n")
    t = np.arange(0, 60, .02)
    for a, b in holes:
        t = t[(t < a) | (t > b)]
    for i, s in enumerate(("a1", "a2")):   # the clients take turns: one client alone is silent for longer
        (run / "publishers" / "pub" / f"{s}-pkts.csv").write_text("send_mono_us,pn,size\n" + "".join(f"{int(1e6 + x * 1e6)},1,1200\n" for x in t[i::2]))
    (run / "gtq-health.csv").write_text(f'key,value\ntracer_started,1\ntracer_stopped_clean,1\nlost_events,{lost}\ngt_q_invalid,0\ninvalid_reasons,"{reasons}"\n')


@pytest.mark.parametrize("kw,text", [({}, ""), ({"holes": [(2, 3)]}, ""), ({"holes": [(20, 20.1)]}, ""), ({"holes": [(20, 20.5)]}, "1 sending pause"),
                                     ({"lost": 7}, "7 tracer events lost"), ({"reasons": "the run's files filled the 20 GB memory area"}, "memory area")])
def test_fault(tmp_path, kw, text):
    make(tmp_path / "r", **kw)
    f = R.fault(tmp_path / "r")
    assert (text in f) if text else f == ""


def test_an_unreadable_run_is_a_fault(tmp_path):
    assert "check failed" in R.fault(tmp_path / "none")


def fake(monkeypatch, script):
    """script: per attempt "ok" / "bad" / "crash" """
    todo, calls = list(script), []

    def run_one(p, kdir):
        calls.append(p.name)
        what = todo.pop(0)
        if what != "crash":
            make(kdir / p.name, holes=[(20, 21)] if what == "bad" else ())
        return what != "crash"
    monkeypatch.setattr(k8.P, "run_one", run_one)
    return calls


def test_a_bad_recording_moves_out_and_is_recorded_once_more(tmp_path, monkeypatch):
    kdir = tmp_path / "camp"
    kdir.mkdir()
    fake(monkeypatch, ["bad", "ok"])
    f = k8.record(SimpleNamespace(name="r1"), kdir)
    assert "pause" in f[0] and f[1] == "" and R.fault(kdir / "r1") == ""
    old, = (tmp_path / "camp-failed_runs").iterdir()
    assert old.name == "r1__bad1" and "pause" in R.fault(old)


def campaign(tmp_path, monkeypatch, script, only="k8-m00"):
    calls = fake(monkeypatch, script)
    monkeypatch.setattr(k8, "wait_for_memory", lambda: True)
    monkeypatch.setattr(k8.shutil, "disk_usage", lambda p: SimpleNamespace(free=500e9))
    monkeypatch.setattr("quiclab.router_trace.compact_traces", lambda d: {"converted": 0, "bytes_csv": 0, "bytes_parquet": 0, "errors": []})
    return k8.main(["--run", "--only", only, "--rep", "1", "--campaign", str(tmp_path / "camp"), "--max-runs", "4"]), calls


def test_three_bad_recordings_in_a_row_stop_the_campaign(tmp_path, monkeypatch, capsys):
    code, calls = campaign(tmp_path, monkeypatch, ["bad", "bad", "bad", "ok", "ok", "ok"])
    assert code == 0 and len(calls) == 6 and len(set(calls)) == 4       # the second run's retry was sound: the count started again
    code, calls = campaign(tmp_path / "b", monkeypatch, ["bad", "crash", "crash", "bad", "ok"])
    assert code == 6 and len(calls) == 4 and not list((tmp_path / "b" / "camp").glob("k8-m*"))


def test_a_resume_records_the_failed_run_again(tmp_path, monkeypatch):
    code, first = campaign(tmp_path, monkeypatch, ["bad", "bad", "ok", "ok", "ok"])
    code, again = campaign(tmp_path, monkeypatch, ["ok"] * 5)
    assert again[0] == first[0] and len(set(again) & set(first)) == 1
