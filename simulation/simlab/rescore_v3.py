#!/usr/bin/env python3
"""Re-scoring of a finished stage C run with detector v3 (user decision 2026-11-27, item 4; reports/sim-quic/
clean-proposal-2026-11-27 section E). The user starts it.

    rescore_v3.py <out root> <run dir> [<run dir> ...]

Per run, one at a time:
  1. the compressed run is restored byte-exactly (sha256 from compress-manifest.json; router-trace/ is not needed and is
     skipped) into a work folder under /home/ubuntu/simcache-stageC/rescore-v3 (outside quiclab);
  2. check: the frozen v2 episodes rebuilt there (tick files through frozen.py, as the stage C detector step) must equal
     the run's kept sim/episodes-v2-owd.json, raw or with carried onsets set to None (both forms exist);
  3. detector v3 (frozen.episodes_v3) on the same tick files; sim/episodes-v3-owd.json = carried onsets set to None
     (the stage C rule), sim/episodes-v3-owd-raw.json = the detector's onsets as given;
  4. qdelay.py with those v3 episodes -> sim/qdelay-ticks.npz;
  5. the E0 / E1 event files from the uncleaned v3 onsets (frozen.use_v3, as the analysis session's C/cbuild.py)
     -> sim/events-E0.json, sim/events-E1-0.5.json;
  6. sim/rescore.json: the run folder read, the checks, counts, wall time and peak memory per step.
Outputs go to <out root>/<run folder name>/sim/. The run folder is only read (also on the external disk); nothing in
it changes. The work folder and its tick cache are removed afterwards, also after a failure.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
TMP = Path("/home/ubuntu/simcache-stageC/rescore-v3")
sys.path.insert(0, str(HERE))
from qdelay_backfill import restore  # noqa: E402

PRE = f"import sys, json; sys.path.insert(0, {str(HERE)!r}); import scale_ext; from pathlib import Path; "
DUMP = "json.dump({k: [list(x) for x in v] for k, v in e.items()}, open(%r, 'w'))"


def zjson(p: Path):
    if p.exists():
        return json.loads(p.read_text())
    return json.loads(subprocess.run(["zstd", "-dc", str(p) + ".zst"], capture_output=True, check=True).stdout)


def step(name: str, argv: list[str], env: dict, logd: Path, times: dict) -> None:
    tf = logd / f"{name}.time"
    with (logd / f"{name}.log").open("w") as out:
        rc = subprocess.run(["nice", "-n", "19", "/usr/bin/time", "-f", "wall_s=%e maxrss_kb=%M", "-o", str(tf), *argv],
                            env=env, stdout=out, stderr=subprocess.STDOUT).returncode
    kv = dict(x.split("=") for x in tf.read_text().split()) if tf.exists() else {}
    times[name] = {"wall_s": float(kv.get("wall_s", "nan")), "peak_gb": round(int(kv.get("maxrss_kb", 0)) / 1024 ** 2, 2)}
    if rc:
        raise RuntimeError(f"step {name} failed (rc {rc}): {(logd / f'{name}.log').read_text()[-600:]}")


def one(rd: Path, out_root: Path) -> str:
    rd = rd.resolve()
    if out_root.resolve().is_relative_to(rd):
        raise RuntimeError("the output root must not be inside the run folder")
    out = out_root / rd.name / "sim"
    if (out / "rescore.json").exists():
        return f"{rd.name}: already re-scored ({out})"
    out.mkdir(parents=True, exist_ok=True)
    work = TMP / rd.parent.name / rd.name
    cache = TMP / "cache"
    shutil.rmtree(work, ignore_errors=True)
    env = dict(os.environ, QUICLAB_SIM_TICK_CACHE=str(cache), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               PYTHONDONTWRITEBYTECODE="1")
    times: dict = {}
    t0 = time.time()
    try:
        restore(rd, work, skip=("router-trace",))
        times["restore"] = {"wall_s": round(time.time() - t0, 1)}
        logd = work / "rescore-logs"
        logd.mkdir()
        w = repr(str(work))
        v2 = work / "sim" / "episodes-v2-rebuilt.json"
        step("v2-check", [sys.executable, "-c", PRE + f"import frozen; e = frozen.episodes(Path({w})); " + DUMP % str(v2)],
             env, logd, times)
        import frozen
        kept = zjson(rd / "sim" / "episodes-v2-owd.json")
        rebuilt = json.loads(v2.read_text())
        clean = {k: [list(x) for x in v] for k, v in frozen.drop_carried_onsets(
            {k: [tuple(x) for x in v] for k, v in rebuilt.items()})[0].items()}
        v2_form = "raw" if rebuilt == kept else "carried set to None" if clean == kept else None
        if v2_form is None:
            raise RuntimeError("rebuilt v2 episodes differ from the kept sim/episodes-v2-owd.json")
        raw = out / "episodes-v3-owd-raw.json"
        step("detector-v3", [sys.executable, "-c", PRE + f"import frozen; e = frozen.episodes_v3(Path({w})); "
                             + DUMP % str(raw)], env, logd, times)
        v3raw = {k: [tuple(x) for x in v] for k, v in json.loads(raw.read_text()).items()}
        v3clean, n_carried = frozen.drop_carried_onsets(v3raw)
        (out / "episodes-v3-owd.json").write_text(json.dumps({k: [list(x) for x in v] for k, v in v3clean.items()}))
        step("qdelay", [sys.executable, str(HERE / "qdelay.py"), str(work), "--episodes", str(out / "episodes-v3-owd.json"),
                        "--out", str(out / "qdelay-ticks.npz")], env, logd, times)
        step("events", [sys.executable, "-c", PRE + f"rd = Path({w}); import frozen; frozen.use_v3(); "
                        "import stagec_events as ev; ev.write(rd)"], env, logd, times)
        for f in ("events-E0.json", "events-E1-0.5.json"):
            shutil.copy2(work / "sim" / f, out / f)
        e0 = json.loads((out / "events-E0.json").read_text())
        e1 = json.loads((out / "events-E1-0.5.json").read_text())
        rep = {"run_folder": str(rd), "detector": "v3 (scripts/shadow_v3.py: frozen OWD detector without F3, G 67.7)",
               "made": time.strftime("%Y-%m-%d %H:%M:%S"),
               "v2_check": f"rebuilt frozen v2 episodes equal the kept sim/episodes-v2-owd.json ({v2_form} form)",
               "clients": len(v3raw), "v3_episodes": sum(map(len, v3raw.values())),
               "v2_episodes": sum(map(len, rebuilt.values())), "v3_carried_onsets_set_to_none": n_carried,
               "events_E0": len(e0), "events_E1": len(e1),
               "files": {"episodes-v3-owd.json": "carried onsets set to None (stage C rule; read by qdelay)",
                         "episodes-v3-owd-raw.json": "onsets as detector v3 gives them (the event files use these)",
                         "events-E0.json / events-E1-0.5.json": "from the uncleaned v3 onsets (frozen.use_v3)",
                         "qdelay-ticks.npz": "F1 tick series (detector-independent) + the v3 alarms"},
               "steps": times, "wall_s_total": round(time.time() - t0, 1)}
        (out / "rescore.json").write_text(json.dumps(rep, indent=1) + "\n")
        return f"{rd.name}: ok, v3 {rep['v3_episodes']} episodes ({n_carried} carried onsets), E0 {len(e0)}, " \
               f"E1 {len(e1)}, {rep['wall_s_total'] / 60:.1f} min; v2 check: {v2_form} form -> {out}"
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(cache / rd.parent.name / rd.name, ignore_errors=True)


if __name__ == "__main__":
    out_root = Path(sys.argv[1])
    bad = 0
    for a in sys.argv[2:]:
        try:
            print(one(Path(a), out_root), flush=True)
        except Exception as e:   # noqa: BLE001 - reported per run, the others continue
            bad += 1
            print(f"{Path(a).name}: FAILED {e}", flush=True)
    sys.exit(1 if bad else 0)
