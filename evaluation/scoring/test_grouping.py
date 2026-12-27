"""The grouping scorer (evaluation/scoring/grouping.py)"""
import sys
from pathlib import Path

import pytest

QL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(QL))
from evaluation.scoring import grouping as S  # noqa: E402

AB = {"a1": "A", "a2": "A", "b1": "B", "b2": "B"}


def answer(*groups):
    return {c: i for i, g in enumerate(groups) for c in g.split()}


@pytest.mark.parametrize("groups,exact,ari", [
    (("a1 a2", "b1 b2"), 1, 1),
    (("a1 a2", "b1", "b2"), 0.5, 4 / 7),
    (("a1 a2 b1 b2",), 0, 0),
    (("a1", "a2", "b1", "b2"), 0, 0),
    (("a1 b1", "a2 b2"), 0, -0.5),
    (("a1 a2 x", "b1 b2 y"), 1, 1),                   # x and y are not congested: not looked at
    (("a1 a2",), 0.5, 4 / 7),                         # b1 and b2 not in the answer: alone
])
def test_exact_and_ari(groups, exact, ari):
    m = S.measure(AB, answer(*groups))
    assert m["exact"] == exact and m["ari"] == pytest.approx(ari)


def test_ari_agrees_with_a_known_example():
    """Hubert and Arabie's index for 2 + 3 + 1 against 3 + 3 clients, by hand: 2 pairs together, 4 and 6 pairs, 15 in all"""
    truth = [frozenset("ab"), frozenset("cde"), frozenset("f")]
    given = [frozenset("abc"), frozenset("def")]
    assert S.ari(truth, given) == pytest.approx((2 - 4 * 6 / 15) / (5 - 4 * 6 / 15))


def test_flowbot():
    m = S.measure(AB, answer("a1 a2 b1", "b2"))
    assert (m["fb_p"], m["fb_r"]) == (0.75, 0.75)      # 2 of 3 + 1 of 1; 2 of 2 + 1 of 2
    assert m["fbx_p"] == pytest.approx(2 / 3) and m["fbx_r"] == 1     # b2 was left alone
    alone = S.measure(AB, answer("a1", "a2", "b1", "b2"))
    assert (alone["fb_p"], alone["fb_r"], alone["fbx_f1"]) == (1, 0.5, 0)


def test_bcubed():
    """By hand. a1 and a2: 2 of 3 in their group belong there, all of theirs are there; b1: 1 of 3 and 1 of 2; b2: 1 of 1 and 1 of 2"""
    m = S.measure(AB, answer("a1 a2 b1", "b2"))
    assert m["bc_p"] == pytest.approx((2 / 3 + 2 / 3 + 1 / 3 + 1) / 4) and m["bc_r"] == pytest.approx((1 + 1 + 1 / 2 + 1 / 2) / 4)
    assert S.measure(AB, answer("a1 a2", "b1 b2"))["bc_f1"] == 1
    assert S.measure(AB, None)["bc_f1"] == 0


def test_groups_by_size():
    """Two configurations count alike, whatever their number of groups; the border of a class belongs to it"""
    def group(run, size, found, links="several"):
        return {"run_id": run, "method": "m", "size": size, "links": links, "found": found, "right_share": found / 2, "delay_s": 1.0 if found else "", "answers": 1 if found else ""}
    runs = [{"run_id": "a-r1", "config": "a"}, {"run_id": "a-r2", "config": "a"}, {"run_id": "b-r1", "config": "b"}]
    rows = S.by_size(runs, [group("a-r1", 2, 1), group("a-r1", 5, 1), group("a-r2", 5, 1), group("b-r1", 5, 0), group("b-r1", 6, 1), group("b-r1", 61, 0),
                            group("b-r1", 60, 1, "one")])
    assert [(r["size"], r["links"], r["configs"], r["groups"], r["found"], r["right_share"]) for r in rows] == [
        ("2-5", "several", 2, 4, 0.5, 0.25), ("6-20", "several", 1, 1, 1, 0.5), ("21-60", "one", 1, 1, 1, 0.5), ("more than 60", "several", 1, 1, 0, 0)]


def test_one_link_has_no_ari():
    assert S.measure({"a1": "A", "a2": "A"}, answer("a1 a2"))["ari"] is None


def link(client, a, b, x):
    return {"client_id": client, "t_start": a, "t_end": b, "link": x}


# the user's example: a b c congested from 10 s, f g h from 20 s, both until 30 s
LINKS = [link(c, 10.0, 30.0, "A") for c in "abc"] + [link(c, 20.0, 30.0, "F") for c in "fgh"]


def test_the_users_example():
    answers = [(9.0, answer("a b c", "f", "g", "h")), (21.5, answer("a b c", "f", "g", "h")), (23.0, answer("a b c", "f g h"))]
    rows = S.moments(LINKS, answers, "m")
    assert [(r["t_start"], r["t_end"], r["links"], r["answer_no"], r["exact"]) for r in rows] == [
        (10, 20, "one", 1, 1), (20, 21.5, "several", 1, 0.5), (21.5, 23, "several", 2, 0.5), (23, 30, "several", 3, 1)]
    assert rows[0]["ari"] is None and rows[1]["ari"] == pytest.approx(1.8 / 3.3) and rows[3]["ari"] == 1
    first, second = S.true_groups(rows, answers)
    assert (first["link"], first["delay_s"], first["answers"], first["right_share"], first["links"]) == ("A", 0, 0, 1, "several")
    assert (second["link"], second["delay_s"], second["answers"], second["right_share"]) == ("F", 3, 2, 0.7)     # the second answer after it


def test_no_answer_yet_and_never_right():
    rows = S.moments(LINKS, [(25.0, answer("a b c f g h"))], "m")
    assert [(r["t_start"], r["t_end"], r["answer_no"], r["exact"]) for r in rows] == [(10, 20, "", 0), (20, 25, "", 0), (25, 30, 1, 0)]
    assert all(g["found"] == 0 and g["delay_s"] == "" and g["right_share"] == 0 for g in S.true_groups(rows, []))


def test_right_by_chance_for_a_moment_is_not_found():
    late = [link("a", 10.0, 20.0, "A"), link("b", 10.0, 20.0, "A"), link("c", 10.1, 20.0, "A")]
    answers = [(5.0, answer("a b", "c")), (14.0, answer("a b c")), (14.5, answer("a", "b", "c")), (16.0, answer("a b c"))]
    g, = S.true_groups(S.moments(late, answers, "m"), answers)
    assert (g["found"], g["delay_s"], g["answers"]) == (1, 6, 3)               # not at 10 s, not for the 0.5 s from 14 s on
    g, = S.true_groups(S.moments(late, answers[:3], "m"), answers[:3])
    assert g["found"] == 0


def test_one_congested_client_is_not_scored():
    assert S.moments([link("a", 1.0, 5.0, "A")], [(0.5, answer("a b"))], "m") == []


def test_groups_with_nothing_known():
    assert S.trivial(AB, S.ONE_GROUP)["exact"] == 0 and S.trivial(AB, S.ALONE)["ari"] == 0
    assert S.trivial({"a1": "A", "a2": "A"}, S.ONE_GROUP)["exact"] == 1
    many = {f"{x}{i}": x for x in "abcd" for i in range(8)}
    assert abs(S.trivial(many, S.RANDOM)["ari"]) < 0.05


def test_an_answer_is_known_at_the_end_of_its_window(tmp_path):
    (tmp_path / "baselines").mkdir()
    (tmp_path / "baselines" / "m.csv").write_text("t_s,window_s,client,label\n6.0,6.0,a,1\n6.0,6.0,b,1\n0.0,6.0,a,1\n")
    assert S.read_answers(tmp_path, "m") == [(6, {"a": "1"}), (12, {"a": "1", "b": "1"})]


def test_summary_is_the_mean_over_configurations():
    def run(name, config, exact, seconds):
        return {"run_id": name, "config": config, "cc": "bbr2", "queue": "pfifo", "method": "m", "links": "one", "scored_s": seconds,
                "no_answer": 0.0} | {k: exact for k in S.MEASURES} | {"ari": ""}
    runs = [run("x-r1", "x", 1.0, 30), run("x-r2", "x", 0.0, 10), run("y", "y", 0.25, 1)]
    s = next(r for r in S.summarize(runs, []) if r["group"] == "all")
    assert s["exact"] == 0.5 and s["configs"] == 2 and s["ari"] == ""          # (0.75 + 0.25) / 2
