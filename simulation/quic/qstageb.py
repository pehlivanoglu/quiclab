#!/usr/bin/env python3
"""QUIC B2 sets (acceptance Q2-Q7, reports/sim-quic/acceptance-proposal.md): the 22 stage B cells x 2 seeds of
simulation/simlab/stageb.py (CELLS, seeds, K1 testbed counterparts, frozen scoring; imported read-only), with the
simulation run by qrun.py (picoquic) instead of run.py.

    nice -n 19 .venv/bin/python3 simulation/quic/qstageb.py --qack matched [--plan-only] [--only a,b]

User decision 2026-11-20: only --qack matched is run (picoquic / fixed stay selectable but are not run).

Output: simulation/quic/runs/quic-b2-<qack>/<run> (folder name quic-*: tick-cache key, qrun.py). The plan's ACK
profile: matched for --qack picoquic and matched (the TCP B2 reference column, streams-matched), spec for fixed
(qrun.py sets it). Resumable: runs with sim/scored.json are skipped; a run folder without sim/meta.json is an
incomplete earlier attempt and is removed (simulation output of this script only). Disk stop line 20 GB (run.py).
FLAG: picoquic's BBR is not mvfst's BBR.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "simlab"))
import run as R  # noqa: E402
import stageb  # noqa: E402

RUNS = HERE / "runs"
PY = sys.executable


def folder(qack: str, cc: str = "bbr") -> Path:
    """quic-b2-<qack>; a congestion-controller variant (user 2026-11-21 BBR comparison) gets its own folder (and so its
    own tick-cache key): bbr1 -> quic-b2-<qack>-bbr1, bbr:H -> quic-b2-<qack>-bbrH."""
    import paths   # quiclab first, else the external disk (user 2026-11-21)
    return paths.resolve(RUNS / (f"quic-b2-{qack}" if cc == "bbr" else f"quic-b2-{qack}-{cc.replace(':', '')}"))


def runs(qack: str, cc: str = "bbr") -> list[tuple[str, Path, Path, int]]:
    out = folder(qack, cc)
    return [(name, tb, out / name, seed) for name, tb, _, seed in stageb.runs("matched", "streams")]


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--qack", choices=("picoquic", "matched", "fixed"), required=True)
    ap.add_argument("--cc", default="bbr", help="picoquic controller[:options] (bbr, bbr1, bbr:H); default bbr")
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    todo = runs(a.qack, a.cc)
    if a.only:
        todo = [x for x in todo if x[0] in a.only.split(",")]
    for name, tb, sim, seed in todo:
        print(f"{name:42s} tb={tb.name:34s} {'done' if (sim / 'sim' / 'scored.json').exists() else ''}")
    print(f"{len(todo)} runs -> {folder(a.qack, a.cc)} (cc {a.cc})", flush=True)
    if a.plan_only:
        return
    ack = {"picoquic": ["--ack", "matched"], "matched": [], "fixed": []}[a.qack]
    for name, tb, sim, seed in todo:
        if (sim / "sim" / "scored.json").exists():
            continue
        free = shutil.disk_usage("/").free / 1e9
        if free < R.MIN_FREE_GB:
            sys.exit(f"free disk {free:.0f} GB < {R.MIN_FREE_GB} GB: stopping before {name}")
        if sim.exists() and not (sim / "sim" / "meta.json").exists():
            shutil.rmtree(sim)
        t0 = time.time()
        if not (sim / "sim" / "meta.json").exists():
            sim.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([PY, str(HERE / "qrun.py"), str(tb), str(sim), "--seed", str(seed), "--qack", a.qack, "--cc", a.cc, *ack])
            if p.returncode != 0:
                print(f"{name}: FAILED (qrun.py exit {p.returncode})", flush=True)
                continue
        res = stageb.score(sim)
        res["score_wall_s"] = round(time.time() - t0, 1)
        (sim / "sim" / "scored.json").write_text(json.dumps(res, indent=1) + "\n")
        print(f"{name}: {json.dumps(res)}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
