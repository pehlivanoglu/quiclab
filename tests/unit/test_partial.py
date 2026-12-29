"""Leaving a slow grouping method out of the evaluation and adding it later (evaluation/partial.py)"""
import json

import pytest

from evaluation import campaign as E
from evaluation import partial as P


@pytest.fixture
def run(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(E, "recording_id", lambda run: ["id"])
    monkeypatch.setattr(E, "plan_events", lambda run: [])
    monkeypatch.setattr(P.sbd_baselines, "run_methods", lambda run, owd, t, th, methods: ran.append(tuple(methods)))
    monkeypatch.setattr(P, "all_answers", lambda run: ran.append(P.sbd_baselines.METHODS) or dict.fromkeys(E.METHODS, ""))
    monkeypatch.setattr(E, "evaluate_run", lambda run: {"methods": E.answers(run), "detector": 7, "grouping": []})
    monkeypatch.setattr(P.S, "score_run", lambda run, methods: ([], [], [{"method": m} for m in methods]))
    return tmp_path / "x-r1", tmp_path / "evaluation", ran


def test_left_out_and_added_later(run):
    path, out, ran = run
    how, r = P.cached_without("rmcat")(path, out, "code")
    assert how == "computed without rmcat" and ran == [("dcw", "dc_sbd")] and P.left_out(r) == ["rmcat_sbd-oracle"]
    assert P.sbd_baselines.METHODS == P.all_methods and E.answers is not None
    assert P.cached_without("rmcat")(path, out, "code")[0] == "kept without rmcat"
    how, r = P.filled(path, out, "code")
    assert how == "added rmcat_sbd-oracle" and ran[1:] == [("rmcat_sbd",)] and not P.left_out(r) and r["detector"] == 7
    assert [g["method"] for g in r["grouping"]] == list(E.METHODS)
    assert P.filled(path, out, "code")[0] == P.cached_without("rmcat")(path, out, "code")[0] == E.cached(path, out, "code")[0] == "kept"


def test_a_complete_result_is_not_touched(run):
    path, out, ran = run
    E.cached(path, out, "code")
    before = (out / "runs" / "x-r1.json").read_text()
    assert P.cached_without("rmcat")(path, out, "code")[0] == "kept" and (out / "runs" / "x-r1.json").read_text() == before


def test_a_result_of_older_code_is_made_again(run):
    path, out, ran = run
    P.cached_without("rmcat")(path, out, "old")
    assert P.filled(path, out, "code")[0] == "computed" and json.loads((out / "runs" / "x-r1.json").read_text())["key"][0] == "code"
