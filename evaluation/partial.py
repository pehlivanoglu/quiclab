"""Evaluate a campaign now without a slow grouping method, and add that method later (user, 29 December 2026).

    .venv/bin/python -m evaluation.partial CAMPAIGN --without rmcat     # everything else, as evaluation/campaign.py
    .venv/bin/python -m evaluation.partial CAMPAIGN --fill              # later: only what is missing

A run without the method has no answer from it, with the reason NOT_YET, and the results say so. The method's numbers are then the mean
over the runs that have it. Runs that are evaluated completely stay as they are. evaluation/campaign.py itself makes the
incomplete runs again from the beginning. This file is not in its CODE: it computes nothing itself, so the finished results stay valid.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evaluation import abr
from evaluation import campaign as E
from evaluation.baselines.sbd import sbd_baselines
from evaluation.scoring import grouping as S

METHODS = {"dcw": "dcw", "rmcat": "rmcat_sbd", "dc-sbd": "dc_sbd"}         # name here -> name in sbd_baselines; the methods of one call
NOT_YET = "not run yet"
complete, all_answers, all_methods = E.cached, E.answers, sbd_baselines.METHODS


def stored(run: Path, out: Path) -> dict:
    try:
        return json.loads((out / "runs" / f"{run.name}.json").read_text())
    except (OSError, ValueError):
        return {}


def key_of(run: Path, code: str) -> list:
    return E.plain([code, E.recording_id(run), E.plan_events(run)])


def left_out(result: dict) -> list[str]:
    return [m for m, why in result.get("methods", {}).items() if why == NOT_YET]


def cached_without(name: str):
    """In place of campaign.cached: a complete result is taken; else everything but one method is computed"""
    method = METHODS[name]

    def cached(run: Path, out: Path, code: str) -> tuple[str, dict]:
        if (old := stored(run, out)).get("key") == key_of(run, code):
            return "kept", old["result"]
        sbd_baselines.METHODS = tuple(m for m in all_methods if m != method)
        E.answers = lambda run: all_answers(run) | {f"{method}-oracle": NOT_YET}
        try:
            how, result = complete(run, out, f"{code} without {name}")
        finally:
            sbd_baselines.METHODS, E.answers = all_methods, all_answers
        return f"{how} without {name}", result
    return cached


def filled(run: Path, out: Path, code: str) -> tuple[str, dict]:
    """In place of campaign.cached: a result that lacks a method gets it, and all methods are scored together again"""
    old = stored(run, out)
    lacks = left_out(old.get("result", {}))
    if not lacks or old["key"] not in [key_of(run, f"{code} without {name}") for name in METHODS]:
        return complete(run, out, code)
    result = old["result"]
    for m in lacks:
        try:
            sbd_baselines.run_methods(run, "oracle", 0.005, 0.8, [m.removesuffix("-oracle")])                # as in campaign.answers
            result["methods"][m] = ""
        except (Exception, SystemExit) as e:  # noqa: BLE001  the method's fault, as in campaign.answers
            result["methods"][m] = f"{type(e).__name__}: {e}"
    moments, groups, rows = S.score_run(run, [m for m in E.METHODS if not result["methods"][m]])
    result |= E.plain({"grouping": rows, "groups": groups, "moments": S._tidy(moments, S.MOMENT)})
    (out / "runs" / f"{run.name}.json").write_text(json.dumps({"key": key_of(run, code), "result": result}))
    return f"added {', '.join(lacks)}", result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("campaign", type=Path)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--without", choices=METHODS)
    what.add_argument("--fill", action="store_true")
    ap.add_argument("--jobs", type=int, default=4, help="as for evaluation.campaign")
    a = ap.parse_args()
    E.cached = _Work(a.without)
    data = E.evaluate(a.campaign, a.jobs)
    abr.main([str(a.campaign)])
    if failed := [h["run_id"] for h in data["health"] if h["fault"].startswith("evaluation failed")]:
        raise SystemExit(f"the evaluation failed for {len(failed)} runs: {', '.join(failed[:10])}")


class _Work:
    """What a worker process does for a run; a function made in main could not be sent to it"""

    def __init__(self, without: str | None):
        self.without = without

    def __call__(self, run: Path, out: Path, code: str) -> tuple[str, dict]:
        return (cached_without(self.without) if self.without else filled)(run, out, code)


if __name__ == "__main__":
    sys.exit(main())
