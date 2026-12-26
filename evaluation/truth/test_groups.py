"""Which clients are congested on the same link (evaluation/truth/groups.py)"""
import sys
from pathlib import Path

QL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(QL))
from evaluation.truth import groups as T  # noqa: E402

A, CORE = "r1->ra", "r0->r1"


def test_one_link_for_a_congestion():
    frames = [(10 + i / 10, x) for i, x in enumerate([A] * 5 + [CORE] * 3)]      # small queues at the end, while it drains
    assert T.link_of(10, 11, frames) == A
    assert T.link_of(10.5, 11, frames) == CORE                                   # only the frames of that part


def row(client, a, b, link):
    return {"client_id": client, "t_start": a, "t_end": b, "link": link}


def groups(*rows):
    return [(g["t_start"], g["t_end"], g["link"], g["clients"]) for g in T.groups_of([row(*r) for r in rows])]


def test_members_come_and_go():
    assert groups(("a1", 1, 5, "A"), ("a2", 2, 4, "A")) == [(1, 2, "A", "a1"), (2, 4, "A", "a1;a2"), (4, 5, "A", "a1")]


def test_two_links_at_once():
    assert groups(("a1", 1, 5, "A"), ("a2", 1, 5, "A"), ("b1", 2, 4, "B")) == [
        (1, 5, "A", "a1;a2"), (2, 4, "B", "b1")]


def test_the_same_group_twice_with_a_pause():
    assert groups(("a1", 1, 2, "A"), ("a1", 3, 4, "A")) == [(1, 2, "A", "a1"), (3, 4, "A", "a1")]
