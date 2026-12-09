#!/usr/bin/env python3
"""Measured episode timing of a stage C run, for the run reports (user 2026-11-27, C6). Read only on the run folder.

    clean_measure.py <run dir> [<run dir> ...] [--plans DIR] [--json out.json]

Per run, from the GT1 router-queue episodes (truth/gt1.csv[.zst]) and, side by side, the planned stimulus windows
(<plans>/<run>/grouping/windows.json, default simulation/runs/stageC-quic/plans): each GT1 hop is mapped to its egress
name through v3-plan.json (up, X, l01, ...). Window: WARMUP (15 s) to the run end minus TAIL (10 s).
  episodes per link       count per egress (mean, minimum, the list)
  stimuli                 episodes of different links whose starts lie within JOINT_TOL_S of the first one are one
                          stimulus (a joint episode: in GT1 its two leaves start up to ~0.1 s apart; the plan has
                          the same start); count and joint count
  quiet time              start of a stimulus minus the latest end of any earlier stimulus (< 0: overlap); minimum,
                          median, share < Q (5 s)
  links congested at once mean over the window on a 0.05 s grid
  start while congested   share of stimuli that start while an earlier stimulus's link is still congested
  clients per kind        (GT1 side only) stimuli by kind: one leaf / X / up / joint (two or more links); per kind the
                          clients behind the stimulus's egress(es) in the plan, and the clients with a GT3 episode whose
                          path_queue_episodes names one of the stimulus's GT1 episodes (inside / outside that set)
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import statistics as st
import subprocess
from pathlib import Path

QUICLAB = Path(__file__).resolve().parents[2]
PLANS = QUICLAB / "simulation" / "runs" / "stageC-quic" / "plans"
WARMUP_S, TAIL_S, Q_S, DT = 15.0, 10.0, 5.0, 0.05
JOINT_TOL_S = 0.5   # (T, measurement only) = the event rule's quiet time


def zread(p: Path) -> str:
    if p.exists():
        return p.read_text()
    return subprocess.run(["zstd", "-dc", str(p) + ".zst"], capture_output=True, text=True, check=True).stdout


def stimuli(eps: list[tuple]) -> list[list]:
    """[start, end, links, episodes]: episodes of different links starting within JOINT_TOL_S of the first one."""
    stim = []
    for e in eps:
        lk, s, en = e[0], e[1], e[2]
        if stim and s - stim[-1][0] <= JOINT_TOL_S and lk not in stim[-1][2]:
            stim[-1][1] = max(stim[-1][1], en)
            stim[-1][2].append(lk)
            stim[-1][3].append(e)
        else:
            stim.append([s, en, [lk], [e]])
    return stim


def kind(links: list[str]) -> str:
    return "joint" if len(links) > 1 else links[0] if links[0] in ("up", "X") else "leaf"


def exposure(eps: list[tuple], egress: dict, gt3: list[dict], t0: float, t1: float) -> dict:
    """eps: (link, start, end, gt1 key); gt3 rows; egress: name -> client list (plan)."""
    saw = {}
    for r in gt3:
        for ref in (r.get("path_queue_episodes") or "").split(";"):
            if ref.startswith("GT1:"):
                saw.setdefault(ref[4:], set()).add(r["flow"])
    eps = sorted((e for e in eps if t0 <= e[1] < t1), key=lambda e: (e[1], e[0]))
    per = {}
    for _, _, lks, es in stimuli(eps):
        want = set().union(*(egress[lk] for lk in lks))
        got = set().union(*(saw.get(e[3], set()) for e in es))
        per.setdefault(kind(lks), []).append((len(want), len(got & want), len(got - want)))
    mean = lambda xs: round(st.mean(xs), 1)   # noqa: E731
    return {k: {"stimuli": len(v), "clients_behind": mean([x[0] for x in v]), "gt3_clients_inside": mean([x[1] for x in v]),
                "gt3_inside_min": min(x[1] for x in v), "gt3_clients_outside": mean([x[2] for x in v]),
                "gt3_outside_max": max(x[2] for x in v)} for k, v in sorted(per.items())}


def stats(eps: list[tuple[str, float, float]], links: list[str], t0: float, t1: float) -> dict:
    eps = sorted((e[:3] for e in eps if t0 <= e[1] < t1), key=lambda e: (e[1], e[0]))
    n = int((t1 - t0) / DT)
    cnt = [0] * n
    for _, s, e in eps:
        for i in range(max(0, int((s - t0) / DT)), min(n, int((e - t0) / DT))):
            cnt[i] += 1
    stim = stimuli(eps)
    quiet, during = [], 0
    for i, (s, e, lks, _) in enumerate(stim):
        if i:
            quiet.append(s - max(x[1] for x in stim[:i]))
            if any(x[1] > s for x in stim[:i]):
                during += 1
    per = {lk: sum(e[0] == lk for e in eps) for lk in links}
    return {"episodes": len(eps), "per_link_mean": round(st.mean(per.values()), 1), "per_link_min": min(per.values()),
            "per_link": per, "duration_median_s": round(st.median([e[2] - e[1] for e in eps]), 2) if eps else None,
            "quiet_min_s": round(min(quiet), 2) if quiet else None,
            "quiet_median_s": round(st.median(quiet), 2) if quiet else None,
            "quiet_share_below_Q": round(sum(q < Q_S for q in quiet) / len(quiet), 3) if quiet else None,
            "quiet_share_overlap": round(sum(q < 0 for q in quiet) / len(quiet), 3) if quiet else None,
            "mean_links_congested": round(sum(cnt) / n, 3), "busy_share": round(sum(c > 0 for c in cnt) / n, 3),
            "stimuli": len(stim), "joint_stimuli": sum(len(x[2]) >= 2 for x in stim),
            "share_start_while_other_congested": round(during / len(stim), 3) if stim else None}


def measure(rd: Path, plans: Path) -> dict:
    pd = plans / rd.name.split(".a")[0]
    plan = json.loads((pd / "v3-plan.json").read_text())
    hop_name = {e["hop"]: k for k, e in plan["egress"].items() if e.get("shaped", True)}
    links = sorted(hop_name.values())
    t0, t1 = WARMUP_S, float(plan["duration_s"]) - TAIL_S
    win = [(w["target"], w["start"], w["end"]) for w in json.loads((pd / "grouping" / "windows.json").read_text())
           if w.get("kind") == "surge"]
    g = list(csv.DictReader(io.StringIO(zread(rd / "truth" / "gt1.csv"))))
    unknown = sorted({r["hop"] for r in g} - set(hop_name))
    gw = [(hop_name[r["hop"]], float(r["start_s"]), float(r["end_s"]), f"{r['hop']}@{float(r['start_s']):.3f}")
          for r in g if r["hop"] in hop_name]
    gt3 = list(csv.DictReader(io.StringIO(zread(rd / "truth" / "gt3.csv"))))
    egress = {k: set(e["clients"]) for k, e in plan["egress"].items()}
    by_kind = {k: sum(kind([e[0]]) == k for e in gw if t0 <= e[1] < t1) for k in ("leaf", "X", "up")}
    return {"run": rd.name, "window_s": [t0, t1], "gt1": stats(gw, links, t0, t1), "plan": stats(win, links, t0, t1),
            "gt1_episodes_by_link_kind": by_kind, "clients_per_kind": exposure(gw, egress, gt3, t0, t1),
            "gt1_hops_not_in_plan": unknown}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--plans", type=Path, default=PLANS)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    out = [measure(rd, a.plans) for rd in a.runs]
    for r in out:
        print(json.dumps({"run": r["run"], **{k: v for k, v in r["gt1"].items() if k != "per_link"}}))
        print(json.dumps({"up": r["gt1"]["per_link"].get("up"), "X": r["gt1"]["per_link"].get("X"),
                          "by_kind": r["gt1_episodes_by_link_kind"], "clients_per_kind": r["clients_per_kind"]}))
    if a.json:
        a.json.write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
