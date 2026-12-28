"""The detector's score by what a congestion did to playback (docs/design/ground-truth.md, 4.10; detector-scoring.md, "By harm").

The levels come with the congestions of evaluation/scoring/detector.py, for a player that shows every frame 600, 400 or 300 ms
after it was made. Nothing is judged again here: found, late and chance are the scorer's. New is the warning time, from the
alarm that found a harmful congestion to the moment its first missed frame should have been shown. `in_time` is the share found
with the alarm before that moment. Congestions after a quality UP are left out, as in the main result.
"""
from __future__ import annotations

import numpy as np

from evaluation.scoring import detector as D
from evaluation.truth import congestion as G

KEY = ("group", "value", "start", "player_ms", "level")
RUN = ("run_id", "config", "cc", "queue", "start", "player_ms", "level", "congestions", "of", "found", "late", "chance", "in_time")
SUMMARY = (*KEY, "configs", "congestions", "share", "found", "chance", "late", "in_time", "warning_median_s", "warning_p10_s")


def warning_s(e: dict, player_ms: int) -> float | None:
    """None when the congestion was not found or not harmful; negative when the alarm came after the first missed frame"""
    return e[f"t_miss_{player_ms}"] - e["first_alarm"] if e["found"] and e[f"level_{player_ms}"] == "harmful" else None


def per_run(runs: list[dict], episodes: list[dict]) -> list[dict]:
    """runs: the scorer's rows, one per run and cause. One row per run, cause, player and level"""
    of: dict[tuple, list[dict]] = {}
    for e in episodes:
        if not e["after_up"]:
            of.setdefault((e["run_id"], e["start"]), []).append(e)
    out = []
    for r in runs:
        mine = of.get((r["run_id"], r["start"]), [])
        for d in G.PLAYER_MS if mine else ():
            for level in G.LEVELS:
                x = [e for e in mine if e[f"level_{d}"] == level]
                out.append({k: r[k] for k in RUN[:5]} | {"player_ms": d, "level": level, "congestions": len(x), "of": len(mine),
                           **{k: sum(e[k] for e in x) for k in ("found", "late", "chance")},
                           "in_time": sum((warning_s(e, d) or 0) > 0 for e in x) if level == "harmful" else 0})
    return out


def summarize(rows: list[dict], episodes: list[dict]) -> list[dict]:
    """The mean over configurations, repeated runs added up; in total and per controller and queue type"""
    out = []
    warned: dict[tuple, list[float]] = {}
    for e in episodes:
        for d in G.PLAYER_MS if not e["after_up"] else ():
            if (w := warning_s(e, d)) is not None:
                warned.setdefault((e["run_id"], e["start"], d), []).append(w)
    for key, value in [("all", "")] + [(k, v) for k in ("cc", "queue") for v in sorted({r[k] for r in rows})]:
        inside = [r for r in rows if key == "all" or r[key] == value]
        for start in D.CAUSES:
            for d in G.PLAYER_MS:
                for level in G.LEVELS:
                    mine = [r for r in inside if (r["start"], r["player_ms"], r["level"]) == (start, d, level)]
                    per: dict[str, np.ndarray] = {}
                    for r in mine:
                        per[r["config"]] = per.get(r["config"], 0) + np.array([r[k] for k in RUN[7:]], float)
                    if not per:
                        continue
                    some = [x for x in per.values() if x[0]]                      # congestions, of, found, late, chance, in_time
                    mean = lambda i: float(np.mean([x[i] / x[0] for x in some])) if some else ""  # noqa: E731
                    w = [v for r in mine for v in warned.get((r["run_id"], start, d), [])] if level == "harmful" else []
                    out.append({"group": key, "value": value, "start": start, "player_ms": d, "level": level, "configs": len(some),
                                "congestions": int(sum(x[0] for x in per.values())), "share": float(np.mean([x[0] / x[1] for x in per.values()])),
                                "found": mean(2), "chance": mean(4), "late": mean(3), "in_time": mean(5) if level == "harmful" else "",
                                "warning_median_s": float(np.median(w)) if w else "", "warning_p10_s": float(np.percentile(w, 10)) if w else ""})
    return out
