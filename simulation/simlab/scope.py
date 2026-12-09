"""Effective stimulus level and duration per egress, and the scope label (user decision 2026-11-20).

Scope of the main results: short recurring episodes, effective d <= 10 s and effective u <= 1.3. A window's nominal
(d, u) in grouping/windows.json is what the plan drew for that one surge. The effective values are what its egress
actually carries: windows on the same egress (same `hop`) that overlap in time are merged into one episode; the
episode's effective u is the peak of U + sum(extra_mbps of the windows active at that moment) / C_e over the episode,
its effective d is the merged span. Every member window gets its episode's effective values and its scope label.

Read-only on the plan / run folder: reads grouping/windows.json and v3-plan.json, never writes them. The result is a
side file (default <run>/sim/windows-scope.json, or --out DIR/<run name>.json), one row per window in windows.json
order, so frozen scoring tools stay untouched: a scoring wrapper joins their per-window rows to this file by window
index (or by (hop, start, end)) and calls split() for the main table (in scope) and the separate stacked row.

Overlap is strict (start < other end): windows that only touch are separate episodes, as the egress never carries
both extras at once.

  python3 simulation/simlab/scope.py <run or plan dir>... [--out DIR] [--md]
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

U_MAX = 1.3
D_MAX = 10.0
EPS = 1e-6


def _egress(rd: Path) -> tuple[dict[str, float], dict[str, float]]:
    """({hop: U_e}, {hop: C_e_mbps}) from v3-plan.json. U_e is the egress's own standing load where the plan gives one
    (2026-11-28: the TREE / T4u up egress is sized at U 0.30, not the run's U), else the run's U."""
    p = json.loads((rd / "v3-plan.json").read_text())
    e = p["egress"]
    e = ast.literal_eval(e) if isinstance(e, str) else e
    return ({v["hop"]: float(v.get("U", p["U"])) for v in e.values()},
            {v["hop"]: float(v["C_e_mbps"]) for v in e.values()})


def annotate(rd: Path) -> list[dict]:
    """One row per window of grouping/windows.json, in file order."""
    windows = json.loads((rd / "grouping" / "windows.json").read_text())
    U, cap = _egress(rd)
    rows = [{"i": i, "hop": w["hop"], "target": w["target"], "start": w["start"], "end": w["end"],
             "u_nominal": w["u"], "d_nominal": w["d"]} for i, w in enumerate(windows)]
    episode = 0
    for hop in sorted({r["hop"] for r in rows}):
        L = sorted((r for r in rows if r["hop"] == hop), key=lambda r: (r["start"], r["end"]))
        groups, cur_end = [], None
        for r in L:
            if groups and r["start"] < cur_end - EPS:
                groups[-1].append(r)
                cur_end = max(cur_end, r["end"])
            else:
                groups.append([r])
                cur_end = r["end"]
        for g in groups:
            ev = sorted({x for r in g for x in (r["start"], r["end"])})
            u_eff = max(U[hop] + sum(windows[r["i"]]["extra_mbps"] for r in g if r["start"] <= a + EPS and r["end"] >= z - EPS)
                        / cap[hop] for a, z in zip(ev, ev[1:]))
            d_eff = max(r["end"] for r in g) - min(r["start"] for r in g)
            for r in g:
                r.update(episode=episode, episode_windows=len(g), stacked=len(g) > 1,
                         u_eff=round(u_eff, 4), d_eff=round(d_eff, 3),
                         in_scope=u_eff <= U_MAX + EPS and d_eff <= D_MAX + EPS)
            episode += 1
    return rows


def split(score_rows: list[dict], scope: list[dict], key: str = "i") -> tuple[list[dict], list[dict]]:
    """Per-window score rows -> (main: in scope, separate: out of scope), joined on window index `key`."""
    ok = {r["i"]: r["in_scope"] for r in scope}
    main = [s for s in score_rows if ok[s[key]]]
    return main, [s for s in score_rows if not ok[s[key]]]


def summary(scope: list[dict]) -> dict:
    out = [r for r in scope if not r["in_scope"]]
    eps = {r["episode"] for r in out}
    return {"windows": len(scope), "episodes": len({r["episode"] for r in scope}),
            "stacked_episodes": len({r["episode"] for r in scope if r["stacked"]}),
            "out_of_scope_episodes": len(eps), "out_of_scope_windows": len(out),
            "out_u": len({r["episode"] for r in out if r["u_eff"] > U_MAX + EPS}),
            "out_d": len({r["episode"] for r in out if r["d_eff"] > D_MAX + EPS}),
            "u_eff_max": max((r["u_eff"] for r in scope), default=None),
            "d_eff_max": max((r["d_eff"] for r in scope), default=None)}


def main(argv: list[str]) -> int:
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else None
    dirs = [Path(a) for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--out")]
    for rd in dirs:
        scope = annotate(rd)
        dest = (out / f"{rd.name}.json") if out else rd / "sim" / "windows-scope.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(scope, indent=1))
        s = summary(scope)
        print(f"{rd.name}: " + ", ".join(f"{k} {v}" for k, v in s.items()) if "--md" not in argv else
              f"| {rd.name} | " + " | ".join(str(v) for v in s.values()) + " |")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
