#!/usr/bin/env python3
"""Stage C driver (user decisions 2026-11-19; plan reports/sim-stageC-plan/README.md). The user starts it.

    python3 simulation/simlab/stagec.py dry-run [--check-plans]   # prints what it would do; runs nothing
    python3 simulation/simlab/stagec.py run [--blocks C1,C2,C3,C4] [--sim-parallel 4] [--fast-score]
    python3 simulation/simlab/stagec.py status
    ... --transport quic   (before the sub-command: the same driver with the QUIC transport; default tcp)

--transport quic (user 2026-11-20, for options (a) / (b)): picoquic through simulation/quic/qrun.py --qack matched --cc bbr1
(QUIC_CC; user 2026-11-21: picoquic's BBRv1, to match the testbed)
(the recorded ACK patch matched to the testbed's mvfst; FLAG: picoquic's BBR is not mvfst's BBR). Everything else is
the TCP path's: same run list, plans (stagec_gen), windows, health-lite (with the disconnect item), scoring steps (fast
path with --fast-score), disk / memory / swap checks, W1 / W2, the C2 uneven hold. Own root simulation/runs/stageC-quic
(state, plans, logs, first-C2-uneven.json and release-C2-uneven there), run folders <root>/quic-<block>/<run> (qrun.py
needs a quic-* parent: the tick-cache key <parent>/<run> never meets a TCP run's), tick cache TICK_CACHE/quic-<block>.
The expected sizes / times / memory (stagec_numbers.py, TCP extrapolation) are multiplied by the measured QUIC
factors (QUIC_FACTOR, scaling runs reports/sim-quic/scale; user 2026-11-21) for the disk and memory checks.

Grid: C1 100 clients and C2 300 clients (L10, L50, L100, uneven x pfifo / CoDel x seeds 1-2, sampled router trace +
GT-Q); C3 1000 clients (4 layouts x pfifo x seeds 1-2) and C4 1000 clients L50 at U 0.70 (EXT) x pfifo x seeds 1-2,
both without router trace and GT-Q. 600 s, ack-matched.

Per run: plan folder (stagec_gen) -> simulation (run.py --trace sample|none --no-health) -> scoring, one step at a
time: health (frozen GT-Q health where traced; health-lite always), detector (frozen v2-owd), [SETS removed 2026-11-22;
--fast-score only after the fast path is accepted), events kept (E0, E1-0.5), scope side file (windows-scope.json,
user 2026-11-21), GT1, GT3, GT-Q (traced) -> outputs
checked complete -> the run's tick cache deleted (W2) -> the run's own files compressed and verified (W1).

Rules enforced here (user 2026-11-19):
- memory: the expected peak of a step plus everything running stays < 45 GB, else the step waits; memory pressure
  (user 2026-11-23) PSI full avg60 >= PSI_FULL_STOP together with MemAvailable < AVAIL_STOP_GB, or MemAvailable <
  AVAIL_HARD_GB alone, stops the batch; PSI full >= PSI_FULL_STOP with memory still available only holds new
  simulations (page-cache stalls from other work gave 11 % with 32 GB available, 2026-11-23 01:11);
- disk: before each simulation, free disk minus the run's expected raw output and cache must stay >= DISK_STOP_GB (20 GB), else
  the batch stops cleanly; < 50 GB is logged as a warning;
- tick cache only in TICK_CACHE (outside quiclab/); a run's cache is deleted only when its scored outputs exist and
  are complete; a failed step keeps the cache and is reported;
- compression only of stage C run folders whose scoring is complete; each file decompressed and compared (sha256)
  before the original is removed; a manifest per run (compress-manifest.json); any failure keeps the originals;
- the first scored C2 uneven run: trace size, GT-Q / health time and peak memory written to ROOT/first-C2-uneven.json;
  the other C2 uneven runs are simulated but not scored until ROOT/release-C2-uneven exists (user 2026-11-20);
- nothing else under quiclab/ is touched; an incomplete run folder is kept and reported, and a re-run goes to a new
  folder <name>.a<k>.
Stop: SIGINT / SIGTERM (Ctrl-C in tmux, or the guard) stops running steps and writes the state; resume = same command.
"""

from __future__ import annotations

import argparse
import re
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
sys.path.insert(0, str(HERE))
import stagec_numbers as num  # noqa: E402

PY = sys.executable
ROOT = QUICLAB / "simulation" / "runs" / "stageC"
TICK_CACHE = Path("/home/ubuntu/simcache-stageC")          # W2 (user 2026-11-19)
CACHE_MARK = ".made-by-sim-session-stageC"
STATE = ROOT / "state.json"
MEM_LIMIT_GB = 45.0                                        # user 2026-11-19
DISK_STOP_GB, DISK_WARN_GB = 20.0, 50.0                    # standing limits (stop 30 -> 20 GB: user 2026-11-20)
BACKLOG_MAX = 3   # (T, 2026-11-22) runs simulated but not scored (+ running simulations) before no new simulation starts:
                  # simulations (3 x ~9 min at 100 clients) outran sequential scoring (~30-40 min) and raw outputs piled up
# (T, 2026-11-22) memory pressure that stops the batch: tasks fully stalled on memory >= 10 % of the last 60 s (Linux
# PSI "full avg60") or MemAvailable < 2 GB. Replaces "swap grew by 512 MB" (stopped stage C at 13:44 with 52 GB still
# available: idle pages swapped out while other sessions ran, no real pressure).
PSI_FULL_STOP, AVAIL_STOP_GB, AVAIL_HARD_GB = 10.0, 8.0, 2.0
COMPRESS_MIN_BYTES = 64 * 1024                             # (T) smaller files (metadata, scores) stay plain
DUR = 600
LAYOUTS = ("L10", "L50", "L100", "uneven")
HOLD = ("C2", "uneven")        # user 2026-11-20: the 200-client leaf was never traced; after the first C2 uneven run is
HOLD_REPORT = "first-C2-uneven.json"   # scored its measured numbers are written here and the other C2 uneven runs
HOLD_RELEASE = "release-C2-uneven"     # wait for scoring until this file exists in ROOT (the user creates it)
TRANSPORT = "tcp"                      # --transport (user 2026-11-20): tcp = run.py (TCP stand-in); quic = qrun.py
QRUN = QUICLAB / "simulation" / "quic" / "qrun.py"
FIRST_RUN = "sim-C-C3-uneven-n1000-pfifo-r1"   # moved to the front of the run order (user 2026-11-22); its
# simulation starts without waiting for the backlog limit (user 2026-11-22, after the qdelay change)
PRIORITY_SCORE = ("sim-C-C1-L100-n100-pfifo-r1", "sim-C-C1-uneven-n100-pfifo-r1")   # scored first (user 2026-11-22)
# Block C5 (user 2026-11-23): 1,000 clients behind 3-4 shared leaves, one leaf congested at a time (stagec_gen.TREE),
# pfifo, no router trace / GT-Q (GT1 + GT3 kept), qdelay kept. Runs first, in this order; their simulations start
# without waiting for the backlog limit and they are scored before every other run. The sparse run (T3u-sparse) is
# listed but queued only when C5_SPARSE is True (user: its costs are reported before it is queued).
C5_ORDER = (("T4", 1), ("T3u", 1), ("T4", 2), ("T3u", 2), ("T3u-sparse", 1), ("T3u-sparse", 2))   # user 2026-11-23:
C5_SPARSE = True   # the sparse run (1,200 s, 2 seeds) after the four main runs, before the rest of stage C
# S1 (analysis note 2026-11-26, prepared; started only by the user): CoDel at 1,000 clients on the main C5 layout,
# 2 seeds. CoDel cannot use port reuse (plan.py, U2: pfifo only), so these runs use 'route' ports (plan check
# 2026-11-26: highest block on one route 6,031 of 35,536).
C5_CODEL = ()   # user 2026-11-28: S1 replaced by the C6 T4u runs below (was (("T4", 1), ("T4", 2)); never run)
# Block C6 (user 2026-11-27, reports/sim-quic/clean-proposal-2026-11-27): clean events, one queue for the whole tree
# (stagec_gen.CLEAN / plan_clean), 3,600 s, 100 clients, pfifo, no router trace (GT1 + GT3 kept), seeds 1-3. Not in the
# default --blocks: started with --blocks C6. --test --blocks C6 runs the two 120 s smoke forms in the test root.
C6_LAYOUTS, C6_SEEDS = ("L10c", "T3L"), (1, 2, 3)
# C6 at 1,000 clients (user 2026-11-28, options b + i + x, replaces S1): layout T4u (stagec_gen.CLEAN), CoDel and pfifo
# on the same plans, seeds 1-2, no router trace, detector v3. CoDel first.
C6_1000 = tuple(("T4u", aqm, seed) for aqm in ("codel", "pfifo") for seed in (1, 2))
# The two C6 T4u CoDel runs again, with the testbed's limit as a time (user 2026-11-28, note SIM-3 A; stagec_gen.TB_RULE,
# alternative A): names <run>.tb, simulated only with --no-score (health-lite, then W1 at once: approved for these two
# runs because of disk), scored later with the new detector level only. The 1000-packet runs stay as they are (invalid).
C6_TB = (("T4u", "codel", 1), ("T4u", "codel", 2))
# Detector v3 (scripts/shadow_v3.py, user 2026-11-27) for every new run: C6 and S1 (the C5 CoDel runs). The episodes
# file is sim/episodes-v3-owd.json (carried onsets set to None, as the v2 step); qdelay reads it; the event step builds
# from the uncleaned v3 onsets (frozen.use_v3, as the analysis session's C/cbuild.py). Runs already done keep v2.
V3_RUNS = lambda r: r["block"] in ("C6", "T6") or (r["block"] == "C5" and r["aqm"] == "codel")   # noqa: E731
DROPPED = ("sim-C-C3-L10-n1000-pfifo-r1", "sim-C-C3-L10-n1000-pfifo-r2")   # taken out of the plan (user 2026-11-23)
QUIC_CC = "bbr1"   # user 2026-11-21: picoquic's BBRv1 (bbr1), to match the testbed's mvfst BBRv1; the default bbr is not used
# QUIC / TCP factors on the expected numbers (user 2026-11-21), measured on the same G1 plans at 50 / 100 / 300 / 1000
# clients (reports/sim-quic/scale, reports/sim-quic/postk5): simulation wall x1.16-1.21 (largest taken), output bytes
# x1.04-1.07 (largest), simulator peak memory x1.34 up to 300 clients and x1.67 at 1000; scoring steps scale with
# their input (bytes factor). Applied only with --transport quic; the TCP numbers are unchanged.
# Updated 2026-11-22 from the bbr1 scaling runs (reports/sim-quic/scale/quic-bbr1-n*.json, QUIC bbr1 vs the TCP rows of
# the first set; bbr1 measured under load average 9-17, TCP on a quieter machine): wall x1.47-1.58 (x2.66 at 300 under
# load 17, outlier) -> 1.6; bytes x1.07-1.10 -> 1.10; simulator memory x1.04-1.33 up to 300 -> 1.33, x1.83 at 1000.
QUIC_FACTOR = {"wall": 1.6, "bytes": 1.10, "sim_mem_le300": 1.33, "sim_mem_1000": 1.83}


def quic_exp(exp: dict, n: int) -> dict:
    b = QUIC_FACTOR["bytes"]
    out = {k: (v * b if k.endswith("_gb") else v) for k, v in exp.items()}
    out["mem"] = {k: v * (QUIC_FACTOR["sim_mem_le300" if n <= 300 else "sim_mem_1000"] if k == "sim" else b)
                  for k, v in exp["mem"].items()}
    out["time"] = {k: v * (QUIC_FACTOR["wall"] if k.startswith("sim") else b) for k, v in exp["time"].items()}
    return out


# ── run list ────────────────────────────────────────────────────────────────

def run_list() -> list[dict]:
    out = []
    for block, n in (("C1", 100), ("C2", 300)):
        for lay in LAYOUTS:
            for aqm in ("pfifo", "codel"):
                for seed in (1, 2):
                    out.append(dict(block=block, n=n, layout=lay, aqm=aqm, seed=seed, point="DEF", trace="sample"))
    for lay in LAYOUTS:
        for seed in (1, 2):
            out.append(dict(block="C3", n=1000, layout=lay, aqm="pfifo", seed=seed, point="DEF", trace="none"))
    for seed in (1, 2):
        out.append(dict(block="C4", n=1000, layout="L50", aqm="pfifo", seed=seed, point="EXT", trace="none"))
    c5 = [dict(block="C5", n=1000, layout=lay, aqm="pfifo", seed=seed, point="DEF", trace="none")
          for lay, seed in C5_ORDER if C5_SPARSE or lay != "T3u-sparse"]
    c5 += [dict(block="C5", n=1000, layout=lay, aqm="codel", seed=seed, point="DEF", trace="none")
           for lay, seed in C5_CODEL]
    out = c5 + out + [dict(block="C6", n=100, layout=lay, aqm="pfifo", seed=seed, point="DEF", trace="none")
                      for lay in C6_LAYOUTS for seed in C6_SEEDS] \
        + [dict(block="C6", n=1000, layout=lay, aqm=aqm, seed=seed, point="DEF", trace="none")
           for lay, aqm, seed in C6_1000] \
        + [dict(block="C6", n=1000, layout=lay, aqm=aqm, seed=seed, point="DEF", trace="none", tb=True,
                compress_unscored=True) for lay, aqm, seed in C6_TB]
    import stagec_gen
    for r in out:
        r["ports"] = "route" if r["trace"] != "none" or r["aqm"] != "pfifo" else "reuse"   # U2 (user 2026-11-19)
        r["name"] = f"sim-C-{r['block']}-{r['layout']}-n{r['n']}-{r['aqm']}-r{r['seed']}" + (".tb" if r.get("tb") else "")
        r["dur"] = stagec_gen.duration_of(r["layout"])
        r["det"] = "v3" if V3_RUNS(r) else "v2"
        e = num.run(r["n"], r["layout"], r["aqm"], r["seed"], "U0.70" if r["point"] == "EXT" else "U0.50", r["dur"],
                    r["trace"] != "none")
        r["exp"] = {"raw_gb": sum(v[0] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                    "zst_gb": sum(v[1] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                    "cache_gb": e["disk"]["tick cache"][0] / 1e9, "trace_gb": e["disk"]["router-trace"][0] / 1e9,
                    "mem": e["mem"], "time": e["t"]}
        if TRANSPORT == "quic":
            r["exp"] = quic_exp(r["exp"], r["n"])
        if r["n"] == 1000:   # measured on C3 uneven r1 (2026-11-22, 600 s): events 13.4 GB, detector 12.5 GB, gt3
            k = r["dur"] / 600   # 10.4 GB; simulator 1.9 GB (the extrapolation gave 15 / 9.3 / 9.3 / 1.6), scaled by length
            r["exp"]["mem"].update(sets=13.4 * k * 1.1, det=12.5 * k * 1.1, sim=max(r["exp"]["mem"]["sim"], 1.9 * k * 1.1))
        if r.get("tb"):
            r["exp"]["cache_gb"] = 0.0   # simulated only: no tick cache is built
    out = [r for r in out if r["name"] not in DROPPED]
    # user 2026-11-22: one 1000-client uneven run first, so that its event files exist early for the grouping check
    # at scale (analysis session); the rest of the order is unchanged
    out.sort(key=lambda r: (r["block"] != "C5", r["name"] != FIRST_RUN))   # stable: C5 in C5_ORDER first
    return out


def test_run(blocks: list[str] | None = None) -> list[dict]:
    """--test: one small run through every step (user 2026-11-19: end-to-end pass before stage C), in its own root.
    With --blocks C6: the two C6 layouts in their 240 s smoke forms (block T6, detector v3; the 120 s forms ran first,
    2026-11-27 19:21, and had no up / X episode)."""
    if blocks and "C6" in blocks:
        import stagec_gen
        out = []
        for lay in C6_LAYOUTS:
            r = dict(block="T6", n=100, layout=f"{lay}-smoke240", aqm="pfifo", seed=1, point="DEF", trace="none",
                     ports="reuse", name=f"sim-C-T6-{lay}-smoke240-n100-pfifo-r1")
            r["dur"] = stagec_gen.duration_of(r["layout"])
            r["det"] = "v3"
            e = num.run(100, lay, "pfifo", 1, "U0.50", r["dur"], False)
            r["exp"] = {"raw_gb": sum(v[0] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                        "zst_gb": sum(v[1] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                        "cache_gb": e["disk"]["tick cache"][0] / 1e9, "mem": e["mem"], "time": e["t"]}
            if TRANSPORT == "quic":
                r["exp"] = quic_exp(r["exp"], r["n"])
            out.append(r)
        # T4u smoke (2026-11-28): 100 clients, CoDel (so 'route' ports, U2), up sized video only, 240 s
        r = dict(block="T6", n=100, layout="T4u-smoke", aqm="codel", seed=1, point="DEF", trace="none",
                 ports="route", name="sim-C-T6-T4u-smoke-n100-codel-r1", det="v3")
        r["dur"] = stagec_gen.duration_of(r["layout"])
        e = num.run(100, "T4u-smoke", "codel", 1, "U0.50", r["dur"], False)
        r["exp"] = {"raw_gb": sum(v[0] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                    "zst_gb": sum(v[1] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                    "cache_gb": e["disk"]["tick cache"][0] / 1e9, "mem": e["mem"], "time": e["t"]}
        if TRANSPORT == "quic":
            r["exp"] = quic_exp(r["exp"], r["n"])
        out.append(r)
        # T4u smoke at 1,000 clients with the testbed limit (user 2026-11-28, note SIM-3 A.3): CoDel, 240 s, --no-score
        # (simulation + health-lite only; not compressed). Expected numbers: the 1,000-client T4u run scaled by length.
        r = dict(block="T6", n=1000, layout="T4u-smoke1000", aqm="codel", seed=1, point="DEF", trace="none",
                 ports="route", name="sim-C-T6-T4u-smoke-n1000-codel-r1.tb", det="v3", tb=True)
        r["dur"] = stagec_gen.duration_of(r["layout"])
        e = num.run(1000, "T4u", "codel", 1, "U0.50", r["dur"], False)   # T4u's numbers at 240 s
        r["exp"] = {"raw_gb": sum(v[0] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                    "zst_gb": sum(v[1] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                    "cache_gb": 0.0, "mem": e["mem"], "time": e["t"]}
        if TRANSPORT == "quic":
            r["exp"] = quic_exp(r["exp"], r["n"])
        r["exp"]["mem"]["sim"] = max(r["exp"]["mem"]["sim"], 1.9 * r["dur"] / 600 * 1.1)
        out.append(r)
        return out
    r = dict(block="T", n=20, layout="L10", aqm="pfifo", seed=1, point="DEF", trace="sample", ports="route",
             name="sim-C-T-L10-n20-pfifo-r1")
    e = num.run(20, "L10", "pfifo", 1, "U0.50", DUR, True)
    r["exp"] = {"raw_gb": sum(v[0] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                "zst_gb": sum(v[1] for k, v in e["disk"].items() if k != "tick cache") / 1e9,
                "cache_gb": e["disk"]["tick cache"][0] / 1e9, "mem": e["mem"], "time": e["t"]}
    if TRANSPORT == "quic":
        r["exp"] = quic_exp(r["exp"], r["n"])
    return [r]


def plan_dir(r): return ROOT / "plans" / r["name"]
def fblock(r): return ("quic-" if TRANSPORT == "quic" else "") + r["block"]   # run folder parent (= tick-cache key)
def cache_dir(r): return TICK_CACHE / fblock(r) / r["name"]


def set_transport(t: str, test: bool = False) -> None:
    global TRANSPORT, ROOT, STATE
    TRANSPORT = t
    ROOT = QUICLAB / "simulation" / "runs" / ("stageC" + ("-test" if test else "") + ("-quic" if t == "quic" else ""))
    STATE = ROOT / "state.json"


def sim_cmd(r: dict, pd: Path, rd: Path) -> list[str]:
    common = ["--seed", str(r["seed"]), "--ack", "matched", "--trace", r["trace"], "--ports", r["ports"], "--fast-links",
              "--no-health"]
    if TRANSPORT == "quic":
        return ["nice", "-n", "19", PY, str(QRUN), str(pd), str(rd), "--qack", "matched", "--cc", QUIC_CC, *common]
    return ["nice", "-n", "19", PY, str(HERE / "run.py"), str(pd), str(rd), *common]


# ── state ───────────────────────────────────────────────────────────────────

def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(st: dict) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1, default=str))
    tmp.replace(STATE)


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}", flush=True)


def run_dir(r: dict, st: dict) -> Path:
    return ROOT / fblock(r) / st.get(r["name"], {}).get("folder", r["name"])


# ── checks ──────────────────────────────────────────────────────────────────

def free_gb() -> float:
    return shutil.disk_usage("/").free / 1e9


def mem_pressure() -> tuple[str, str] | None:
    """("stop" | "hold", message), or None when there is no memory pressure."""
    full = float(Path("/proc/pressure/memory").read_text().split("full ")[1].split()[1].split("=")[1])
    m = dict(ln.split(":", 1) for ln in Path("/proc/meminfo").read_text().splitlines())
    avail = int(m["MemAvailable"].split()[0]) / 1024 ** 2
    msg = f"memory pressure: PSI full avg60 {full:.1f} %, MemAvailable {avail:.1f} GB"
    if avail < AVAIL_HARD_GB or (full >= PSI_FULL_STOP and avail < AVAIL_STOP_GB):
        return "stop", msg
    if full >= PSI_FULL_STOP:
        return "hold", msg
    return None


def swap_used_mb() -> float:
    m = dict(ln.split(":", 1) for ln in Path("/proc/meminfo").read_text().splitlines())
    return (int(m["SwapTotal"].split()[0]) - int(m["SwapFree"].split()[0])) / 1024


def ep_file(r: dict) -> str:
    return f"episodes-{r.get('det', 'v2')}-owd.json"


def complete(rd: Path, traced: bool, ep: str = "episodes-v2-owd.json") -> tuple[bool, list[str]]:
    need = ["sim/meta.json", "sim/scored.json", f"sim/{ep}", "sim/events-E0.json",
            "sim/events-E1-0.5.json", "sim/windows-scope.json", "sim/qdelay-ticks.npz", "health-lite.csv",
            "truth/gt1.csv", "truth/gt3.csv"]
    if traced:
        need += ["gtq-health.csv", "truth/gtq.csv"]
    missing = [p for p in need if not (rd / p).exists() or (rd / p).stat().st_size == 0]
    sc = rd / "sim" / "scored.json"
    if sc.exists():   # only the scoring results count; health-lite has its own verdict (invalid / flag) in the state
        cur = json.loads(sc.read_text())
        bad = [k for k in ("detector", "gt1", "gt3", "gtq") if "FAILED" in str(cur.get(k, ""))]
        if bad:
            missing.append(f"sim/scored.json has FAILED: {bad}")
    return not missing, missing


# ── W2: the tick cache ─────────────────────────────────────────────────────

def ensure_cache_root() -> None:
    TICK_CACHE.mkdir(parents=True, exist_ok=True)
    (TICK_CACHE / CACHE_MARK).write_text("tick cache of stage C; files here are deleted per run after scoring\n")


def delete_cache(r: dict, rd: Path) -> str:
    # the scoring steps key the cache by the run folder (frozen.py: <block>/<folder>), which is <name>.aK for a re-run
    # (2026-11-23: keyed by the name, the .a2 cache of C3 uneven r1 was kept, 9.6 GB, although logged as deleted)
    d = (TICK_CACHE / fblock(r) / rd.name).resolve()
    ok, missing = complete(rd, r["trace"] != "none", ep_file(r))
    if not ok:
        return f"cache kept (scoring incomplete: {missing})"
    if TICK_CACHE.resolve() not in d.parents or not (TICK_CACHE / CACHE_MARK).exists():
        return f"cache kept ({d} is not under the marked cache root)"
    if not d.exists():
        return f"cache not found ({d}); nothing deleted"
    shutil.rmtree(d)
    return "cache deleted"


# ── W1: compression ────────────────────────────────────────────────────────

def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def compress_run(r: dict, rd: Path, scored: bool = True) -> str:
    """scored False: the --no-score runs approved for W1 before scoring (r['compress_unscored'], user 2026-11-28 SIM-3
    A.4); the simulation and health-lite outputs must exist instead of the scoring outputs."""
    if scored:
        ok, missing = complete(rd, r["trace"] != "none", ep_file(r))
    else:
        missing = [p for p in ("sim/meta.json", "health-lite.csv") if not (rd / p).exists()]
        ok = not missing and bool(r.get("compress_unscored"))
    if not ok:
        return f"not compressed ({'scoring' if scored else 'simulation / health-lite'} incomplete: {missing})"
    if rd.resolve().parent.parent != ROOT.resolve():
        return f"not compressed ({rd} is not a stage C run folder)"
    files = [p for p in sorted(rd.rglob("*")) if p.is_file() and not p.name.endswith((".zst", ".npz"))   # .npz:
             and p.name != "compress-manifest.json" and p.stat().st_size >= COMPRESS_MIN_BYTES]   # already compressed
    manifest, bad = [], []
    for p in files:
        z = p.with_name(p.name + ".zst")
        orig = sha256_file(p)
        subprocess.run(["zstd", "-3", "-T1", "-q", "-f", str(p), "-o", str(z)], check=True)
        dec = subprocess.run(["zstd", "-dc", str(z)], capture_output=True, check=True).stdout
        if hashlib.sha256(dec).hexdigest() != orig:
            bad.append(str(p.relative_to(rd)))
        manifest.append({"file": str(p.relative_to(rd)), "bytes": p.stat().st_size, "sha256": orig,
                         "zst_bytes": z.stat().st_size})
    (rd / "compress-manifest.json").write_text(json.dumps({"verified": not bad, "failures": bad, "files": manifest},
                                                          indent=1))
    if bad:
        return f"compression verification FAILED for {len(bad)} file(s); originals kept"
    for p in files:
        p.unlink()
    return f"compressed {len(files)} files, {sum(m['bytes'] for m in manifest) / 1e9:.2f} -> " \
           f"{sum(m['zst_bytes'] for m in manifest) / 1e9:.2f} GB"


# ── steps (each its own process, so its memory is released) ───────────────

def step_cmds(r: dict, rd: Path, fast: bool) -> list[tuple[str, list[str], float]]:
    """(step, argv, expected peak GB) of the scoring chain."""
    pd, traced, e = plan_dir(r), r["trace"] != "none", r["exp"]["mem"]
    pre = f"import sys, json; sys.path.insert(0, {str(HERE)!r}); import scale_ext; from pathlib import Path; " \
          f"rd = Path({str(rd)!r}); "
    sc = rd / "sim" / "scored.json"
    steps = []
    if traced:
        steps.append(("health", [PY, "-c", pre + "import run; print(run.gtq_health(rd))"], e["health"]))
    steps.append(("health-lite", [PY, str(HERE / "health_lite.py"), str(rd)], 1.0))
    v3 = r.get("det") == "v3"
    ep = ep_file(r)
    steps.append(("detector", [PY, "-c", pre + f"import frozen; e = frozen.episodes_{'v3_' if v3 else ''}clean(rd); "
                               "json.dump({k: [list(x) for x in v] for k, v in e.items()}, "
                               f"open(rd / 'sim' / {ep!r}, 'w'))"], e["det"]))
    # per-client, per-tick queueing delay (F1) + send-time tick index + alarms, from the tick cache before W2 deletes
    # it (analysis session request, user decision 2026-11-22): sim/qdelay-ticks.npz (qdelay.py)
    steps.append(("qdelay", [PY, str(HERE / "qdelay.py"), str(rd), "--episodes", str(rd / "sim" / ep)], 1.0))
    # SETS scoring step REMOVED (user 2026-11-22: "SETS yok artik"): no sim/sets.json; the events step below keeps the
    # event lists (E0, E1-0.5) that NPR is scored from later. v3: built from the uncleaned v3 onsets (frozen.use_v3)
    steps.append(("events", [PY, "-c", pre + ("import frozen; frozen.use_v3(); " if v3 else "")
                             + "import stagec_events as ev; ev.write(rd)"], e["sets"]))
    # effective level / duration per egress and the scope label per window (user 2026-11-20 scope rule; step decided
    # 2026-11-21, P2): sim/windows-scope.json, read-only on the plan files (scope.py)
    steps.append(("scope", [PY, str(HERE / "scope.py"), str(rd)], 0.5))
    for s in ("gt1", "gt3") + (("gtq",) if traced else ()):
        steps.append((s, [PY, str(HERE / "scale_ext.py"), str(QUICLAB / "scripts" / f"{s}.py"), "score", str(rd)],
                      e["gtq"] if s == "gtq" else 1.0 if s == "gt1" else e["det"]))
    return steps


# ── run ─────────────────────────────────────────────────────────────────────

class Stop(Exception):
    pass


class Adopted:
    """A simulation left running by an earlier driver (killed with SIGKILL, so its simulations were not stopped):
    watched through /proc; success is judged by sim/meta.json as for a child."""
    def __init__(self, pid: int):
        self.pid, self.returncode = pid, None

    def poll(self):
        if self.returncode is None and not Path(f"/proc/{self.pid}").exists():
            self.returncode = 0
        return self.returncode


def live_sim_pid(rd: Path) -> int | None:
    """pid of a running qrun.py / run.py whose command line names this run folder."""
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            args = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(x.endswith((b"qrun.py", b"run.py")) for x in args) and str(rd).encode() in args:
            return int(d.name)
    return None


def dir_gb(rd: Path) -> float:
    return sum(f.stat().st_size for f in rd.rglob("*") if f.is_file()) / 1e9


def cmd_run(a) -> int:
    if a.test:
        set_transport(TRANSPORT, test=True)
        runs = test_run(a.blocks)
    else:
        runs = [r for r in run_list() if r["block"] in a.blocks]
    # --no-score (user 2026-11-28, SIM-3 A.2) runs only the .tb runs and a normal run never touches them: they are
    # scored later with the new detector level only (SIM-3 C.4)
    runs = [r for r in runs if bool(r.get("tb")) == a.no_score]
    st = load_state()
    ensure_cache_root()
    env = dict(os.environ, QUICLAB_SIM_TICK_CACHE=str(TICK_CACHE), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               PYTHONDONTWRITEBYTECODE="1")   # nothing written into the frozen NPR folder it imports from
    sims: dict[str, subprocess.Popen] = {}
    scoring: dict = {}          # name -> {"steps": [...], "i": k, "proc": Popen, "lines": {}}
    stopping = {"sig": None}

    def on_sig(sig, _f):
        stopping["sig"] = sig
    signal.signal(signal.SIGINT, on_sig)
    signal.signal(signal.SIGTERM, on_sig)

    def mem_running() -> float:
        g = sum(next(r for r in runs if r["name"] == n)["exp"]["mem"]["sim"] for n in sims)
        for n, s in scoring.items():
            if s.get("proc"):
                g += s["steps"][s["i"]][2]
        return g

    def todo(state):
        return [r for r in runs if st.get(r["name"], {}).get("state") == state]

    hold_logged = {"done": False}
    wait_logged = {"why": None}

    def held(r) -> bool:
        return ((r["block"], r["layout"]) == HOLD and not (ROOT / HOLD_RELEASE).exists()
                and any((x["block"], x["layout"]) == HOLD and st.get(x["name"], {}).get("state") == "done" for x in runs))

    def hold_report(r, rd) -> None:
        """Measured numbers of the first scored C2 uneven run (before compression), next to the extrapolation."""
        def step(name):
            f = rd / "logs" / f"score-{name}.time"
            kv = dict(x.split("=") for x in f.read_text().split()) if f.exists() else {}
            return {"wall_min": round(float(kv["wall_s"]) / 60, 1) if kv else None,
                    "peak_gb": round(int(kv["maxrss_kb"]) / 1024 ** 2, 2) if kv else None}
        tr = sum(f.stat().st_size for f in (rd / "router-trace").rglob("*") if f.is_file())
        rep = {"run": r["name"], "router_trace_raw_gb": round(tr / 1e9, 3),
               "gtq": step("gtq"), "health": step("health"),
               "expected": {"router_trace_raw_gb": round(r["exp"]["trace_gb"], 2), "gtq_min": round(r["exp"]["time"]["gtq"] / 60, 1),
                            "gtq_peak_gb": round(r["exp"]["mem"]["gtq"], 1),
                            "health_min": round(r["exp"]["time"]["health"] / 60, 1),
                            "health_peak_gb": round(r["exp"]["mem"]["health"], 1)},
               "release": f"create {ROOT / HOLD_RELEASE} to score the other C2 uneven runs"}
        (ROOT / HOLD_REPORT).write_text(json.dumps(rep, indent=1) + "\n")
        log(f"{r['name']}: FIRST C2 UNEVEN measured: trace {rep['router_trace_raw_gb']} GB raw, GT-Q {rep['gtq']}, "
            f"health {rep['health']} -> {ROOT / HOLD_REPORT}; other C2 uneven runs held until {ROOT / HOLD_RELEASE} exists")

    for r in runs:   # resume: incomplete simulations get a new folder, the old one is kept and reported
        s = st.setdefault(r["name"], {"state": "planned"})
        if s["state"] == "simulating" and (pid := live_sim_pid(run_dir(r, st))):
            sims[r["name"]] = Adopted(pid)   # still running from the earlier driver: watched, not re-run
            log(f"{r['name']}: simulation still running (pid {pid}), adopted")
        elif s["state"] in ("simulating",):
            old = run_dir(r, st)
            k = 2
            while (ROOT / fblock(r) / f"{r['name']}.a{k}").exists():
                k += 1
            s.update(state="planned", folder=f"{r['name']}.a{k}", note=f"incomplete earlier attempt kept: {old}")
            log(f"{r['name']}: incomplete simulation kept in {old}; re-run goes to {s['folder']}")
        if s["state"] == "scoring" or (a.retry_failed and s["state"] == "failed"
                                       and (run_dir(r, st) / "sim" / "meta.json").exists()):
            s["state"] = "simulated"   # scoring restarts from its first step (outputs are rewritten)
            s.pop("failed_step", None)
    save_state(st)
    try:
        while True:
            if stopping["sig"]:
                raise Stop(f"signal {stopping['sig']}")
            press = mem_pressure()
            if press and press[0] == "stop":
                raise Stop(press[1])
            # finished simulations
            for n, p in list(sims.items()):
                if p.poll() is not None:
                    r = next(x for x in runs if x["name"] == n)
                    ok = p.returncode == 0 and (run_dir(r, st) / "sim" / "meta.json").exists()
                    st[n]["state"] = "simulated" if ok else "failed"
                    st[n]["sim_rc"] = p.returncode
                    if ok:
                        st[n]["raw_gb"] = round(dir_gb(run_dir(r, st)), 2)   # measured, for the disk estimate
                    log(f"{n}: simulation {'done' if ok else f'FAILED (rc {p.returncode})'}")
                    del sims[n]
                    save_state(st)
            # scoring: one run at a time, its steps in order
            if scoring:
                n, s = next(iter(scoring.items()))
                r = next(x for x in runs if x["name"] == n)
                p = s.get("proc")
                if p is not None and p.poll() is not None:
                    step = s["steps"][s["i"]][0]
                    out = (s["out"].read_text() if s["out"].exists() else "").strip().splitlines()
                    s["lines"][step] = (out[-1] if out else "ok") if p.returncode == 0 else f"FAILED rc {p.returncode}: {out[-3:]}"
                    if step in ("gt1", "gt3", "gtq"):
                        sc = run_dir(r, st) / "sim" / "scored.json"
                        cur = json.loads(sc.read_text()) if sc.exists() else {}
                        cur[step] = s["lines"][step]
                        sc.write_text(json.dumps(cur, indent=1) + "\n")
                    log(f"{n}: {step}: {s['lines'][step][:160]}")
                    s["proc"] = None
                    if step == "health-lite" and p.returncode != 0:   # user 2026-11-19: a run failing it is invalid
                        fails = re.search(r"failing: ([^;]+)", s["lines"][step])
                        fails = [x.strip() for x in fails.group(1).split(",")] if fails else []
                        if TRANSPORT == "quic" and fails == ["8_stimulus_load"]:
                            # user 2026-11-20 (Q2): stimulus load outside +-10 % is a FLAG for QUIC, not a failure
                            # (the extra offered load is QUIC retransmissions, reports/sim-quic/postk5)
                            s["lines"][step] = "FLAG item 8 only (QUIC, user rule): " + s["lines"][step]
                            st[n]["flag_item8"] = s["lines"][step][:300]
                            log(f"{n}: health-lite FLAG (item 8 only, QUIC: a flag, not a failure); scoring continues")
                        else:
                            st[n]["invalid"] = s["lines"][step][:300]
                            log(f"{n}: INVALID (light health check failed); scoring continues, the run is reported as invalid")
                    if p.returncode != 0 and step != "health-lite":
                        st[n].update(state="failed", failed_step=step, note="cache kept")
                        log(f"{n}: scoring step {step} FAILED; tick cache kept; batch continues with other runs")
                        del scoring[n]
                        save_state(st)
                        continue
                    s["i"] += 1
                if n in scoring and s.get("proc") is None:
                    if s["i"] >= len(s["steps"]) and a.no_score:   # simulated + health-lite only: no tick cache
                        rd = run_dir(r, st)
                        sc = rd / "sim" / "scored.json"
                        sc.write_text(json.dumps({"health_lite": s["lines"].get("health-lite"),
                                                  "unscored": "--no-score: simulation + health-lite only; scored "
                                                              "later with the new detector level"}, indent=1) + "\n")
                        st[n]["compress"] = (compress_run(r, rd, scored=False) if r.get("compress_unscored")
                                             else "not compressed (no-score run without W1 approval)")
                        st[n]["state"] = "unscored" if "FAILED" not in st[n]["compress"] else "failed"
                        log(f"{n}: unscored (--no-score); {st[n]['compress']}")
                        del scoring[n]
                        save_state(st)
                    elif s["i"] >= len(s["steps"]):
                        rd = run_dir(r, st)
                        sc = rd / "sim" / "scored.json"
                        cur = json.loads(sc.read_text()) if sc.exists() else {}
                        cur["detector"] = ("ok" if (rd / "sim" / ep_file(r)).exists() else "FAILED") + \
                            (" (v3)" if r.get("det") == "v3" else "")
                        cur["health_lite"] = s["lines"].get("health-lite")
                        sc.write_text(json.dumps(cur, indent=1) + "\n")
                        first = ((r["block"], r["layout"]) == HOLD and not (ROOT / HOLD_REPORT).exists())
                        if first:
                            hold_report(r, rd)
                        st[n]["cache"] = delete_cache(r, rd)
                        st[n]["compress"] = compress_run(r, rd)
                        st[n]["state"] = "done" if "FAILED" not in st[n]["compress"] else "failed"
                        log(f"{n}: {st[n]['cache']}; {st[n]['compress']}")
                        del scoring[n]
                        save_state(st)
                    else:
                        step, argv, need = s["steps"][s["i"]]
                        if mem_running() + need < MEM_LIMIT_GB:
                            s["out"] = run_dir(r, st) / "logs" / f"score-{step}.log"
                            tf = run_dir(r, st) / "logs" / f"score-{step}.time"   # wall time + peak RSS of the step
                            s["proc"] = subprocess.Popen(["nice", "-n", "19", "/usr/bin/time", "-f",
                                                          "wall_s=%e maxrss_kb=%M", "-o", str(tf), *argv], env=env,
                                                         stdout=s["out"].open("w"), stderr=subprocess.STDOUT,
                                                         start_new_session=True)
            if free_gb() < DISK_STOP_GB:   # measured, whatever the estimates said
                raise Stop(f"disk: {free_gb():.0f} GB free < {DISK_STOP_GB:.0f} GB")
            if not scoring:
                nxt = sorted([x for x in todo("simulated") if not held(x)],
                             key=lambda x: (x["block"] != "C5", x["name"] not in PRIORITY_SCORE))
                if not nxt and todo("simulated") and not hold_logged["done"]:
                    log(f"waiting: {len(todo('simulated'))} C2 uneven runs simulated, scoring held until "
                        f"{ROOT / HOLD_RELEASE} exists")
                    hold_logged["done"] = True
                if nxt:
                    r = nxt[0]
                    st[r["name"]]["state"] = "scoring"
                    steps = step_cmds(r, run_dir(r, st), a.fast_score)
                    if a.no_score:
                        steps = [x for x in steps if x[0] == "health-lite"]
                    scoring[r["name"]] = {"steps": steps, "i": 0, "lines": {}}
                    save_state(st)
                    continue
            # new simulations
            waiting = todo("planned")
            backlog = len(sims) + len([x for x in todo("simulated") if not held(x)])
            if waiting and len(sims) < a.sim_parallel and press:   # "hold": no new simulation while PSI is high
                if wait_logged.get("why") != "pressure":
                    log(f"waiting ({press[1]}, above {AVAIL_STOP_GB:.0f} GB available): no new simulation until it drops")
                    wait_logged["why"] = "pressure"
            elif waiting and len(sims) < a.sim_parallel and backlog >= BACKLOG_MAX and waiting[0]["name"] != FIRST_RUN \
                    and waiting[0]["block"] != "C5":
                if wait_logged.get("why") != "backlog":
                    log(f"waiting: {backlog} runs simulated or simulating and not scored (max {BACKLOG_MAX}); "
                        f"no new simulation until scoring catches up")
                    wait_logged["why"] = "backlog"
            elif waiting and len(sims) < a.sim_parallel:
                r = waiting[0]
                # measured raw output / expected (largest so far), per class (user 2026-11-23): runs with a router
                # trace (x2.1 at 300 clients) and runs without (x1.04 at 1000); a class with no measured run yet takes
                # the largest factor of all
                ratio = {x["name"]: st[x["name"]]["raw_gb"] / x["exp"]["raw_gb"] for x in runs
                         if st.get(x["name"], {}).get("raw_gb") and x["exp"]["raw_gb"] > 0}
                f_all = max(list(ratio.values()) + [1.0])
                f_cls = {c: max([v for n_, v in ratio.items()
                                 if (next(x for x in runs if x["name"] == n_)["trace"] != "none") == c] or [f_all])
                         for c in (True, False)}
                fac = lambda x: max(1.0, f_cls[x["trace"] != "none"])   # noqa: E731
                f = fac(r)
                need_disk = sum(fac(x) * x["exp"]["raw_gb"] for x in [r] + [x for x in runs if x["name"] in sims]) \
                    + r["exp"]["cache_gb"] + max([x["exp"]["cache_gb"] for x in runs if x["name"] in scoring] + [0.0])
                left = free_gb() - need_disk
                if left < DISK_STOP_GB:
                    if not sims and not scoring and not [x for x in todo("simulated") if not held(x)]:
                        raise Stop(f"disk: {free_gb():.0f} GB free, {need_disk:.0f} GB expected for {r['name']} "
                                   f"(raw x{f:.2f} measured) -> {left:.0f} GB < {DISK_STOP_GB:.0f} GB, nothing left to score")
                    if wait_logged.get("why") != "disk":
                        log(f"waiting (disk): {free_gb():.0f} GB free, {need_disk:.0f} GB expected for {r['name']} "
                            f"(raw x{f:.2f} measured) -> {left:.0f} GB < {DISK_STOP_GB:.0f} GB; scoring frees space first")
                        wait_logged["why"] = "disk"
                    time.sleep(5)
                    continue
                wait_logged["why"] = None
                if left < DISK_WARN_GB:
                    log(f"WARNING disk: {left:.0f} GB expected free after {r['name']} (< {DISK_WARN_GB:.0f})")
                if mem_running() + r["exp"]["mem"]["sim"] < MEM_LIMIT_GB:
                    pd = plan_dir(r)
                    if not (pd / "v3-plan.json").exists():
                        import stagec_gen
                        stagec_gen.make(pd, r["n"], r["layout"], r["aqm"], r["seed"], r["point"], r["block"],
                                        tb_limit=bool(r.get("tb")))
                    rd = run_dir(r, st)
                    rd.parent.mkdir(parents=True, exist_ok=True)
                    (ROOT / "logs").mkdir(exist_ok=True)
                    st[r["name"]]["state"] = "simulating"
                    save_state(st)
                    sims[r["name"]] = subprocess.Popen(
                        sim_cmd(r, pd, rd), env=env,
                        stdout=(ROOT / "logs" / f"{r['name']}.log").open("w"), stderr=subprocess.STDOUT,
                        start_new_session=True)
                    log(f"{r['name']}: simulation started ({len(sims)} running; free disk {free_gb():.0f} GB)")
                    continue
            if not sims and not scoring and not todo("planned") and not todo("simulated"):  # held runs: keeps waiting
                done = sum(st[r["name"]]["state"] in ("done", "unscored") for r in runs)
                log(f"batch finished: {done} / {len(runs)} done, "
                    f"{sum(st[r['name']]['state'] == 'failed' for r in runs)} failed")
                return 0 if done == len(runs) else 1
            time.sleep(5)
    except Stop as e:
        log(f"STOP: {e}")
        for p in list(sims.values()) + [s["proc"] for s in scoring.values() if s.get("proc")]:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        save_state(st)
        log("stopped cleanly; finished runs kept; resume with the same command")
        return 2


# ── dry run / status ───────────────────────────────────────────────────────

def cmd_dry(a) -> int:
    import stagec_gen as g
    runs = run_list()
    print(f"# Stage C dry run ({time.strftime('%Y-%m-%d %H:%M')}): nothing is simulated, scored, deleted or compressed\n")
    if TRANSPORT == "quic":
        print("Transport: QUIC (picoquic via simulation/quic/qrun.py --qack matched --cc " + QUIC_CC + "; FLAG: picoquic's BBR is not mvfst's "
              "BBR; ACK policy = recorded patch matched to the testbed). Expected numbers below are the TCP "
              f"extrapolation times the measured QUIC factors {QUIC_FACTOR}.\n")
        print(f"Runs: {len(runs)}; run folders {ROOT}/quic-<block>/<run>; plans {ROOT}/plans/<run>; tick cache "
              f"{TICK_CACHE}/quic-<block>/<run> (one run at a time); state {STATE}\n")
    else:
        print(f"Runs: {len(runs)}; run folders {ROOT}/<block>/<run>; plans {ROOT}/plans/<run>; tick cache {TICK_CACHE}/<block>/<run> "
              f"(one run at a time); state {STATE}\n")
    print("## Leaves per layout (leaf name: clients; sampled = traced leaves under 'sample')\n")
    import plan as P
    for n in (100, 300, 1000):
        for lay in LAYOUTS:
            sizes = g.leaf_sizes(n, lay)
            w = max(2, len(str(len(sizes))))
            names = [f"l{i + 1:0{w}d}" for i in range(len(sizes))]
            samp = P.sampled_leaves({"type": "stagec", "variant": lay, "egress": {"up": {}, **{x: {"clients": [None] * k} for x, k in zip(names, sizes)}}})
            if lay == "uneven" or len(names) <= 10:
                desc = ", ".join(f"{x}: {k}" for x, k in zip(names, sizes))
            else:
                desc = f"{len(names)} leaves of {sizes[0]}"
            print(f"- {n} clients, {lay}: {desc}; sampled ({'C1/C2' if n < 1000 else 'none: no trace at 1000'}): "
                  f"{', '.join(samp) if n < 1000 else '-'}")
    print("\n## Run list (expected per run, extrapolated: stagec_numbers.py)\n")
    print("| # | run | trace | raw GB | zstd GB | cache GB | sim min | scoring min | largest step GB |")
    print("|---|---|---|---|---|---|---|---|---|")
    for i, r in enumerate(runs, 1):
        t, m = r["exp"]["time"], r["exp"]["mem"]
        sc = (t["health"] + t["gtq"] + t["det"] + t["gt3"]) / 60
        print(f"| {i} | {r['name']} | {r['trace']} | {r['exp']['raw_gb']:.1f} | {r['exp']['zst_gb']:.1f} | "
              f"{r['exp']['cache_gb']:.1f} | {min(t['sim'], t['sim_hi']) / 60:.0f}-{max(t['sim'], t['sim_hi']) / 60:.0f} | "
              f"{sc:.0f} | {max(v for k, v in m.items()):.1f} |")
    print("\n## Steps per run, in this order\n")
    r = runs[0]
    for s, argv, need in step_cmds(r, ROOT / fblock(r) / r["name"], False):
        print(f"- {s} (expected peak {need:.1f} GB for {r['name']})")
    print("- check outputs complete -> delete the run's tick cache (W2) -> compress and verify (W1, manifest)")
    if TRANSPORT == "quic":
        print(f"\nSimulation command ({r['name']}): " + " ".join(sim_cmd(r, plan_dir(r), ROOT / fblock(r) / r["name"])))
    if a.check_plans:
        print("\n## Plan check (each run's plan built in a temporary folder outside quiclab/, then removed)\n")
        tmp = Path(tempfile.mkdtemp(prefix="stagec-dry-"))
        try:
            for r in runs:
                pd = tmp / r["name"]
                try:
                    g.make(pd, r["n"], r["layout"], r["aqm"], r["seed"], r["point"], r["block"], tb_limit=bool(r.get("tb")))
                    lines = P.build(pd, tmp / "sim" / r["name"], r["seed"], "matched", r["trace"], r["ports"],
                                    fast_links=True)
                    used = {}
                    for ln in lines:
                        if ln.startswith("bg "):
                            kv = dict(x.split("=", 1) for x in ln.split()[1:] if "=" in x)
                            n = len(kv.get("weights", "1").split(","))
                            used[kv["src"]] = max(used.get(kv["src"], 0), int(kv["sport"]) + n - P.BG_SPORT_BASE)
                    print(f"- {r['name']}: ok, {len(lines)} plan records; ports '{r['ports']}': highest port block end "
                          f"on one route {max(used.values())} of {P.PORT_SPAN} available")
                except Exception as e:  # noqa: BLE001
                    print(f"- {r['name']}: **FAILS**: {type(e).__name__}: {e}")
        finally:
            shutil.rmtree(tmp)
    tot_raw = sum(r["exp"]["zst_gb"] for r in runs)
    print(f"\n## Disk check\n\nfree now {free_gb():.0f} GB; outputs kept (compressed) {tot_raw:.0f} GB; "
          f"peak extra while running (largest raw run + its cache) "
          f"{max(r['exp']['raw_gb'] + r['exp']['cache_gb'] for r in runs):.0f} GB per running 1000-client run; "
          f"expected free at the end {free_gb() - tot_raw:.0f} GB (from today's free space)")
    return 0


def cmd_status(_a) -> int:
    st = load_state()
    runs = run_list()
    print(f"free disk {free_gb():.0f} GB; swap used {swap_used_mb():.0f} MB")
    for r in runs:
        s = st.get(r["name"], {"state": "not started"})
        print(f"{r['name']:45s} {s['state']:12s} {'INVALID ' if s.get('invalid') else ''}{s.get('failed_step', '')} "
              f"{s.get('cache', '')} {s.get('compress', '')}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--transport", choices=("tcp", "quic"), default="tcp",
                    help="tcp: TCP stand-in (run.py); quic: picoquic, qrun.py --qack matched (own root stageC-quic)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dry-run")
    d.add_argument("--check-plans", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("--blocks", default="C1,C2,C3,C4,C5", type=lambda s: s.split(","))
    r.add_argument("--sim-parallel", type=int, default=4)
    r.add_argument("--fast-score", action="store_true", help="only after the fast path is accepted (W5)")
    r.add_argument("--retry-failed", action="store_true", help="re-score failed runs whose simulation finished")
    r.add_argument("--test", action="store_true", help="one small run (20 clients) through every step, own root")
    r.add_argument("--no-score", action="store_true",
                   help="only the .tb runs (C6 T4u CoDel, testbed limit): simulation + health-lite, no scoring; "
                        "W1 at once where approved (user 2026-11-28, SIM-3 A)")
    sub.add_parser("status")
    a = ap.parse_args(argv)
    if a.transport != "tcp":
        set_transport(a.transport)
    return {"dry-run": cmd_dry, "run": cmd_run, "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
