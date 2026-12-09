"""Frozen detector access that never writes into a run folder.

shadow_v2_frozen.tick_files builds <run>/shadow-v2/ when it is missing; on a testbed run under
.runs/ that is forbidden (simulation spec section 0). Same mechanism as
reports/npr-step0-2026-11-17/npr0.py: tick_files is replaced by a version that looks for
existing tick files (the run folder, then the NPR session's cache, read-only) and builds
missing ones only under CACHE. Simulation runs are treated the same way, so every run's
tick files come from one code path.

    from frozen import episodes
    episodes(Path(run_dir))  -> {client: [(t_alarm, t_end, t_onset), ...]}   (v2, OWD, hold)
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

QUICLAB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(QUICLAB))
sys.path.insert(0, str(QUICLAB / "scripts"))

import det_eval as d  # noqa: E402
import owd_mode  # noqa: E402
import shadow_v2_frozen as fz  # noqa: E402
import shadow_v2_step1 as s1  # noqa: E402

import os  # noqa: E402

# Tick-file cache. Stage C (user 2026-11-19, W2) points it outside quiclab/ with QUICLAB_SIM_TICK_CACHE;
# every other use keeps reports/sim-cache.
CACHE = Path(os.environ["QUICLAB_SIM_TICK_CACHE"]) if os.environ.get("QUICLAB_SIM_TICK_CACHE") \
    else QUICLAB / "reports" / "sim-cache"
READ_ONLY = [QUICLAB / "reports" / "npr-step0-2026-11-17" / "cache"]


def _tick_files(run: d.Run, mode: str) -> dict[str, Path]:
    owd = mode == "OWD"
    sub = "ticks-frozen-owd" if owd else "ticks-frozen"
    key = Path(run.path.parent.name) / run.path.name / "shadow-v2"
    import paths   # external disk (user 2026-11-21): the same relative cache path there, read after the local ones
    ext = paths.external(CACHE / key)
    for base in [run.path / "shadow-v2", *[r / key for r in READ_ONLY], CACHE / key, *([ext] if ext else [])]:
        files = {s: base / sub / f"{s}.csv" for s in run.subs}
        if all(f.exists() for f in files.values()):
            return files
    base = CACHE / key
    if base.resolve().is_relative_to(run.path.resolve()):
        raise RuntimeError(f"refusing to build tick files inside {run.path}")
    dump = base / ("v1-samples-owd" if owd else "v1-samples")
    if not all((dump / f"{s}.csv").exists() for s in run.subs):
        with tempfile.TemporaryDirectory() as tmp:
            acks = {s: owd_mode.owd_acks(run, s, Path(tmp)) for s in run.subs} if owd else None
            d.replay(run, d.TUNED, samples_to=dump, acks=acks, grouping="none")
    out = base / sub
    out.mkdir(parents=True, exist_ok=True)
    files = {s: out / f"{s}.csv" for s in run.subs}
    no_truth = np.zeros(1, dtype=int)
    for s, f in files.items():
        rate = run.topology["subscribers"][s]["rate_kbps"] * 1000
        s1.ticks_for(run, s, dump, no_truth, rate, s1.tick_s(run)).to_csv(f, index=False)
    return files


fz.tick_files = _tick_files

# Sent packets for the loss rate (F5, shadow_v2_step1 since 2026-12-01: counted from <sub>-pkts.csv where it exists).
# User decision 2026-12-01: in the simulation every flow of every run uses sent bytes / 1200, also where a packet log
# exists (the runs log packets for a subset of clients only; no mixed sources inside a run). The tick column n_src
# then reads "bytes/1200" for every flow.
PACKET_SOURCE = "bytes/1200"
s1.packet_send_times = lambda run, sid: None


def episodes(run_dir: Path, mode: str = "OWD") -> dict[str, list[tuple]]:
    """The frozen v2 detector's alarm episodes per client (hold on), as the grouping pipelines use."""
    return fz.episodes(d.Run(run_dir), "v2", mode=mode, hold=True)


def drop_carried_onsets(eps: dict[str, list]) -> tuple[dict[str, list], int]:
    """What the code does: episode i > 0 of a client whose t_onset (= the last tick with G = 0 before the alarm) lies
    before the end of episode i - 1 gets t_onset = None (alarm time and end unchanged). Analysis session request via
    the user, 2026-11-24.
    Two cases meet the rule (analysis session, SIMQ-carried-onsets-v3-check.md, 2026-11-27; earlier wording here named
    only the first): (a) G never returned to 0 between the episodes, so the onset equals the previous episode's onset
    (dev 2 of 55, held-out 25 of 166 under v3); (b) most often, a fresh G = 0 tick inside the previous episode's clearing
    tail (score below THETA_ON / 2, T_clear not yet over), i.e. before that episode's end. The event step does not use
    this rule: it reads the onsets uncleaned (user decision 2026-11-27: both sides stay as they are)."""
    out, n = {}, 0
    for s, v in eps.items():
        w = []
        for i, (a, b, o) in enumerate(v):
            if i and o is not None and o < v[i - 1][1]:
                o, n = None, n + 1
            w.append((a, b, o))
        out[s] = w
    return out, n


def episodes_clean(run_dir: Path, mode: str = "OWD") -> dict[str, list[tuple]]:
    """episodes() with carried-over onsets set to None (stage C detector step from 2026-11-24)."""
    return drop_carried_onsets(episodes(run_dir, mode))[0]


# ── detector v3 (scripts/shadow_v3.py, adopted by the user 2026-11-27) ──────────────────────────────────────────────
# shadow_v3 = the frozen OWD detector without F3, G 67.7; it reads its tick files through fz.tick_files at call time,
# so the replacement above (caches outside the run folder) applies to it too.

def episodes_v3(run_dir: Path) -> dict[str, list[tuple]]:
    """Detector v3's alarm episodes per client, (alarm, end, onset) as episodes(); onsets as the detector gives them."""
    import shadow_v3
    return shadow_v3.episodes(d.Run(run_dir))


def episodes_v3_clean(run_dir: Path) -> dict[str, list[tuple]]:
    """episodes_v3() through drop_carried_onsets (the stage C episodes-file rule, as episodes_clean for v2)."""
    return drop_carried_onsets(episodes_v3(run_dir))[0]


def use_v3() -> None:
    """In this process only, shadow_v2_frozen.episodes(run, "v2", "OWD", hold=True) returns detector v3's episodes, so
    every consumer of the frozen onsets (grouping_adapter.build "v2-owd" -> the E0 / E1 event step) reads v3 with the
    onsets uncleaned. The same replacement as the analysis session's reports/paper-v1-2026-11-27/C/cbuild.py."""
    import shadow_v3
    if getattr(fz, "_v3_patched", False):
        return

    def _v3(run, det="v2", mode="RTT", hold=True):
        assert (det, mode, hold) == ("v2", "OWD", True), (det, mode, hold)
        return shadow_v3.episodes(run)
    fz.episodes = _v3
    fz._v3_patched = True
