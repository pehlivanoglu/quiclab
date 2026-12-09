#!/usr/bin/env python3
"""K7 campaign: coverage of the core cells (user 2026-12-01; R/k7-plan-final.md, R/k7prep.py).

    .venv/bin/python3 scripts/k7_suite.py --plan-only --set K7 --campaign <scratch dir>
    bash scripts/run_k7_campaign.sh                              # the user starts it
    bash scripts/run_k7_campaign.sh .runs/<ts>_v4-K7             # resume

Runs on suite v4's planner and runner unchanged (scripts/v4_suite.py is not edited; K1-K6 plans stay as they are).
Every core cell (calm, S-BURST, S-RAMP, S-TCP, S-MILD at three levels; H-HIERL, H-INDEPL, H-UNEVENL, H-SHIFT,
H-CONC f050; five queues with BBR, pfifo / codel with Copa) that has fewer than two runs in the final lists gets two:
seeds 1 and 2, the seeds of the sibling cells (the same seed across queues, as in the suite). Existing runs are used:
39 cells, 78 runs. Cell names in the existing scheme with the sibling cell's block (v4-<block>-<type>-<variant>-<aqm>-rN).
Point DEF everywhere. Copa: opts cc = copa (as K3 C1); S-MILD with Copa is labelled copa-u105 / copa-u110 / copa-u115
(the planner reads the level from the label; the copa- prefix is removed before it reaches v4's plan_type4).
First-time queue / topology pairs (accepted by the user): RED on split4l, unevenl, par; PIE on unevenl, par.
Gate first (v4_suite.gate_cells, automatic stop on failure): one CALM per topology of the campaign (base, split4l,
unevenl, par k 2), pfifo, one seed. Order: all seed 1 in block order, then all seed 2 (v4_suite.plan_all).
Seed offset 0 (v4_suite applies its offset to K6 only), so seeds 1 and 2 are the real seeds.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v4_suite as v4   # noqa: E402

SEEDS = (1, 2)


def k7() -> list:
    return [
        v4.Cell("A1", "calm", "base", "base", ("pie", "red", "fq_codel"), seeds=SEEDS, opts={}),
        v4.Cell("A3", "sramp", "def", "base", ("pie", "red", "fq_codel"), seeds=SEEDS, opts={}),
        v4.Cell("A3", "stcp", "def", "base", ("pie", "red", "fq_codel"), seeds=SEEDS, opts={}),
        v4.Cell("T3", "smild", "u105", "base", ("pie", "red", "fq_codel"), seeds=SEEDS, opts={}),
        v4.Cell("T3", "smild", "u110", "base", ("pie", "red", "fq_codel"), seeds=SEEDS, opts={}),
        v4.Cell("T3", "smild", "u115", "base", ("pie", "red", "fq_codel"), seeds=SEEDS, opts={}),
        v4.Cell("A4", "hhier", "def", "split4l", ("red",), seeds=SEEDS, opts={}),
        v4.Cell("A5", "hindep", "def", "split4l", ("pie", "red"), seeds=SEEDS, opts={}),
        v4.Cell("A6", "huneven", "def", "unevenl", ("pie", "red"), seeds=SEEDS, opts={}),
        v4.Cell("N1", "hshift", "def", "split4l", ("pie", "red", "fq_codel"), seeds=SEEDS, opts={}),
        v4.Cell("N4", "hconc", "f050", "par", ("pie", "red"), seeds=SEEDS, opts={"k": 2}),
        v4.Cell("C1", "calm", "copa-def", "base", ("codel",), seeds=SEEDS, opts={"cc": "copa"}),
        v4.Cell("C1", "sramp", "copa", "base", ("pfifo", "codel"), seeds=SEEDS, opts={"cc": "copa"}),
        v4.Cell("C1", "stcp", "copa", "base", ("codel",), seeds=SEEDS, opts={"cc": "copa"}),
        v4.Cell("C1", "smild", "copa-u105", "base", ("pfifo", "codel"), seeds=SEEDS, opts={"cc": "copa"}),
        v4.Cell("C1", "smild", "copa-u110", "base", ("pfifo", "codel"), seeds=SEEDS, opts={"cc": "copa"}),
        v4.Cell("C1", "smild", "copa-u115", "base", ("pfifo", "codel"), seeds=SEEDS, opts={"cc": "copa"}),
        v4.Cell("C1", "hindep", "copa", "split4l", ("codel",), seeds=SEEDS, opts={"cc": "copa"}),
    ]


_plan_type4 = v4.plan_type4


def plan_type4_k7(rtype, t, seed, variant, stim):
    if rtype == "smild" and variant.startswith("copa-"):
        variant = variant[len("copa-"):]
    return _plan_type4(rtype, t, seed, variant, stim)


def main(argv: list[str]) -> int:
    v4.plan_type4 = plan_type4_k7
    v4.CAMPAIGNS["K7"] = k7
    if hasattr(v4, "SPEC_HOURS"):
        v4.SPEC_HOURS["K7"] = 9
    return v4.main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
