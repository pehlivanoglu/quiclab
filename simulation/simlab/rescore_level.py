#!/usr/bin/env python3
"""Re-scoring of finished simulation runs with detector v3 at another alarm level (user decision 2026-11-28, note
SIM-3 C: n = 6 intervals, g_ref = 72 instead of 67.7; nothing else in the detector changes). The user starts it.

    rescore_level.py --g-ref 72 <out root> <run dir> [<run dir> ...]

Per run, one at a time (rescore_v3.py's procedure, with the level as the only change):
  1. the run folder is restored into a work folder under /home/ubuntu/simcache-stageC/rescore-level (outside quiclab):
     byte-exact from compress-manifest.json (sha256 checked) for a W1-compressed run, a plain copy otherwise;
     router-trace/ is skipped;
  2. check at the kept level: the episodes the run already has are rebuilt from the same tick files and must be equal
     (raw, or with carried onsets set to None): detector v3 at 67.7 where a v3 file is kept (the run's
     sim/episodes-v3-owd[-raw].json, or the v3 re-score next to it under simulation/runs/stageC-quic/rescore-v3), the
     frozen v2 detector otherwise; a run without kept episodes (the --no-score .tb runs) has no check (reported);
  3. detector v3 at g_ref -> sim/episodes-v3-G<g>-owd-raw.json (onsets as given) and sim/episodes-v3-G<g>-owd.json
     (carried onsets set to None, the stage C rule);
  4. qdelay.py with the episodes at g_ref -> sim/qdelay-ticks-G<g>.npz (user 2026-11-29, SIM-4 item 1);
  5. the E0 / E1 event files from the uncleaned v3 onsets at g_ref (as frozen.use_v3, with the level) ->
     sim/events-E0-G<g>.json, sim/events-E1-0.5-G<g>.json;
  6. sim/rescore-G<g>.json: the run folder read, the check, counts, wall time and peak memory per step.
Outputs go to <out root>/<run folder's parent>/<run folder>/sim/ (B2 sets share run names), never into a run folder.

Options for a pass after a detector change (d1201: request reports/paper-v1-2026-11-27/R/sim-request.md, 2026-12-01):
  --tag T          file tag instead of G<g> (episodes-v3-T-owd.json, events-E0-T.json, rescore-T.json, ...);
  --work DIR       work folder root instead of /home/ubuntu/simcache-stageC/rescore-level; TMPDIR is set inside it;
  --no-kept-check  skip step 2 (the kept files were made with other detector code; reported as not run);
  --jobs N         N runs at a time: the 1000-client runs one after the other in one lane (their work folder and tick
                   cache take 2x the restored size, 30-56 GB), the other runs in N - 1 lanes beside it;
  --big-lanes 2    a second lane for the 1000-client runs (counted in N): the runs keep the given order, a run whose
                   restored size exceeds 18 GB (the C5 runs, 19.7-28 GB; C3 / C4 are 14.9-15.2 GB) runs alone, the
                   others two at a time; disk reservation as above.
Every run records the sha256 (first 16 hex) of the six detector files; a run whose files differ from those at the
start of the pass fails and the pass stops. <out root>/manifest-<tag>.json (per run: status, wall time, peak memory,
client disconnects) and <out root>/disconnects-<tag>.md are rewritten after every run.
The run folder is only read (also on the external disk). The work folder and its tick cache are removed afterwards,
also after a failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
TMP = Path("/home/ubuntu/simcache-stageC/rescore-level")
DET_FILES = ("shadow_v3_n6.py", "shadow_v3.py", "shadow_v2_step3.py", "shadow_v2_step1.py", "shadow_v2_frozen.py",
             "shadow_v2_step5.py")
RESCORE_V3 = QUICLAB / "simulation" / "runs" / "stageC-quic" / "rescore-v3"
sys.path.insert(0, str(HERE))
from qdelay_backfill import restore  # noqa: E402
from rescore_v3 import step, zjson  # noqa: E402

PRE = f"import sys, json; sys.path.insert(0, {str(HERE)!r}); import scale_ext; from pathlib import Path; import frozen; "
DUMP = "json.dump({k: [list(x) for x in v] for k, v in e.items()}, open(%r, 'w'))"


def v3_at(g: float) -> str:
    """Code for a step: shadow_v2_frozen.episodes replaced by detector v3 at level g (this process only), as
    frozen.use_v3 with g_ref."""
    return ("import shadow_v2_frozen as fz, shadow_v3; "
            f"fz.episodes = lambda run, det='v2', mode='RTT', hold=True: shadow_v3.episodes(run, g_ref={g!r}); ")


def kept_episodes(rd: Path) -> tuple[str, dict | None]:
    """(detector of the kept file, its episodes) for the level check."""
    for f in (rd / "sim" / "episodes-v3-owd-raw.json", rd / "sim" / "episodes-v3-owd.json",
              RESCORE_V3 / rd.name / "sim" / "episodes-v3-owd-raw.json"):
        if f.exists() or Path(str(f) + ".zst").exists():
            return "v3", zjson(f)
    f = rd / "sim" / "episodes-v2-owd.json"
    if f.exists() or Path(str(f) + ".zst").exists():
        return "v2", zjson(f)
    return "none", None


def copy_plain(rd: Path, dst: Path, skip: tuple[str, ...]) -> None:
    for p in rd.rglob("*"):
        if p.is_file() and p.relative_to(rd).parts[0] not in skip:
            out = dst / p.relative_to(rd)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, out)


def det_sha() -> dict:
    """sha256 (first 16 hex) of the detector files in scripts/."""
    return {f: hashlib.sha256((QUICLAB / "scripts" / f).read_bytes()).hexdigest()[:16] for f in DET_FILES}


def one(rd: Path, out_root: Path, g: float, tag: str | None = None, root: Path = TMP, kept_check: bool = True,
        sha0: dict | None = None) -> str:
    rd = rd.resolve()
    if out_root.resolve().is_relative_to(rd):
        raise RuntimeError("the output root must not be inside the run folder")
    tag = tag or f"G{g:g}"
    out = out_root / rd.parent.name / rd.name / "sim"
    if (out / f"rescore-{tag}.json").exists():
        return f"{rd.name}: already re-scored at {tag} ({out})"
    out.mkdir(parents=True, exist_ok=True)
    work = root / rd.parent.name / rd.name
    cache = root / "cache"
    (root / "tmp").mkdir(parents=True, exist_ok=True)
    sha = det_sha()
    if sha0 is not None and sha != sha0:
        raise RuntimeError(f"detector code changed during the pass: {sha} (start {sha0})")
    shutil.rmtree(work, ignore_errors=True)
    env = dict(os.environ, QUICLAB_SIM_TICK_CACHE=str(cache), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(root / "tmp"))
    times: dict = {}
    t0 = time.time()
    try:
        if (rd / "compress-manifest.json").exists():
            restore(rd, work, skip=("router-trace",))
        else:
            copy_plain(rd, work, skip=("router-trace",))
        times["restore"] = {"wall_s": round(time.time() - t0, 1)}
        logd = work / "rescore-logs"
        logd.mkdir()
        w = repr(str(work))
        import frozen
        kdet, kept = kept_episodes(rd)
        check = "no kept episodes (not checked)"
        if not kept_check:
            kept, check = None, "not run (--no-kept-check: the kept files were made with other detector code)"
        if kept is not None:
            reb = work / "sim" / f"episodes-{kdet}-rebuilt.json"
            call = "frozen.episodes_v3(Path(%s))" % w if kdet == "v3" else "frozen.episodes(Path(%s))" % w
            step(f"check-{kdet}", [sys.executable, "-c", PRE + f"e = {call}; " + DUMP % str(reb)], env, logd, times)
            rebuilt = json.loads(reb.read_text())
            clean = {k: [list(x) for x in v] for k, v in frozen.drop_carried_onsets(
                {k: [tuple(x) for x in v] for k, v in rebuilt.items()})[0].items()}
            form = "raw" if rebuilt == kept else "carried set to None" if clean == kept else None
            if form is None:
                raise RuntimeError(f"rebuilt {kdet} episodes at the kept level differ from the kept file")
            check = f"rebuilt {kdet} episodes at the kept level equal the kept file ({form} form)"
        raw = out / f"episodes-v3-{tag}-owd-raw.json"
        step(f"detector-v3-{tag}", [sys.executable, "-c", PRE + "import shadow_v3; "
                                    f"e = shadow_v3.episodes(frozen.d.Run(Path({w})), g_ref={g!r}); " + DUMP % str(raw)],
             env, logd, times)
        v3raw = {k: [tuple(x) for x in v] for k, v in json.loads(raw.read_text()).items()}
        # sent packets for the loss rate (shadow_v2_step1, 2026-12-01): counted from <sub>-pkts.csv where the run logged
        # it, bytes / 1200 otherwise; the tick column n_src says which, per flow
        n_src: dict = {}
        for f in sorted((cache / rd.parent.name / rd.name / "shadow-v2" / "ticks-frozen-owd").glob("*.csv")):
            with f.open() as fh:
                head = fh.readline().strip().split(",")
                row = fh.readline().strip().split(",")
            v = row[head.index("n_src")] if "n_src" in head and len(row) == len(head) else "no n_src column"
            n_src.setdefault(v, []).append(f.stem)
        if set(n_src) != {frozen.PACKET_SOURCE}:
            raise RuntimeError(f"tick files with another packet source than {frozen.PACKET_SOURCE}: "
                               f"{ {k: len(v) for k, v in n_src.items()} }")
        v3clean, n_carried = frozen.drop_carried_onsets(v3raw)
        (out / f"episodes-v3-{tag}-owd.json").write_text(json.dumps({k: [list(x) for x in v] for k, v in v3clean.items()}))
        # qdelay at the level too (user 2026-11-29, note SIM-4 item 1: every file of a run at the new level)
        step(f"qdelay-{tag}", [sys.executable, str(HERE / "qdelay.py"), str(work), "--episodes",
                               str(out / f"episodes-v3-{tag}-owd.json"), "--out", str(out / f"qdelay-ticks-{tag}.npz")],
             env, logd, times)
        step(f"events-{tag}", [sys.executable, "-c", PRE + v3_at(g) + f"rd = Path({w}); "
                               "import stagec_events as ev; ev.write(rd)"], env, logd, times)
        for f in ("events-E0.json", "events-E1-0.5.json"):
            shutil.copy2(work / "sim" / f, out / f.replace(".json", f"-{tag}.json"))
        e0 = json.loads((out / f"events-E0-{tag}.json").read_text())
        e1 = json.loads((out / f"events-E1-0.5-{tag}.json").read_text())
        rep = {"run_folder": str(rd), "detector": f"v3 (scripts/shadow_v3.py: frozen OWD detector without F3), "
                                                  f"g_ref {g:g} (user 2026-11-28, SIM-3 C: n = 6 intervals)",
               "made": time.strftime("%Y-%m-%d %H:%M:%S"), "check": check, "tag": tag,
               "packet_source_rule": frozen.PACKET_SOURCE + " for every flow (user 2026-12-01; frozen.py)",
               "loss_packet_count_source": {k: {"flows": len(v), "which": v if len(v) <= 50 else v[:50] + ["..."]}
                                            for k, v in n_src.items()},
               "detector_sha256_16": sha,
               "clients": len(v3raw), "v3_episodes": sum(map(len, v3raw.values())),
               "v3_carried_onsets_set_to_none": n_carried, "events_E0": len(e0), "events_E1": len(e1),
               "files": {f"episodes-v3-{tag}-owd.json": "carried onsets set to None (stage C rule)",
                         f"episodes-v3-{tag}-owd-raw.json": "onsets as detector v3 gives them (the event files use these)",
                         f"events-E0-{tag}.json / events-E1-0.5-{tag}.json": "from the uncleaned v3 onsets at this level",
                         f"qdelay-ticks-{tag}.npz": "F1 tick series (detector-independent) + the v3 alarms at this level"},
               "steps": times, "wall_s_total": round(time.time() - t0, 1),
               "peak_gb": max((v.get("peak_gb", 0) for v in times.values()), default=0)}
        (out / f"rescore-{tag}.json").write_text(json.dumps(rep, indent=1) + "\n")
        return f"{rd.name}: ok, v3 {tag} {rep['v3_episodes']} episodes ({n_carried} carried onsets), E0 {len(e0)}, " \
               f"E1 {len(e1)}, {rep['wall_s_total'] / 60:.1f} min; {check} -> {out}"
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(cache / rd.parent.name / rd.name, ignore_errors=True)


def raw_bytes(rd: Path) -> int:
    """Restored size without router-trace/ (the work folder; its tick cache is taken as large again)."""
    man = rd / "compress-manifest.json"
    return (sum(m["bytes"] for m in json.loads(man.read_text())["files"] if not m["file"].startswith("router-trace"))
            if man.exists() else sum(p.stat().st_size for p in rd.rglob("*") if p.is_file()
                                     and p.relative_to(rd).parts[0] != "router-trace"))


def say(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--g-ref", type=float, required=True)
    ap.add_argument("--tag")
    ap.add_argument("--work", type=Path, default=TMP)
    ap.add_argument("--no-kept-check", action="store_true")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--big-lanes", type=int, default=1, choices=(1, 2))
    ap.add_argument("out_root", type=Path)
    ap.add_argument("runs", type=Path, nargs="+")
    a = ap.parse_args()
    tag = a.tag or f"G{a.g_ref:g}"
    sha0 = det_sha()
    say(f"pass {tag}: {len(a.runs)} runs, jobs {a.jobs}, work {a.work}, detector sha256 {sha0}")
    stop = threading.Event()
    lock = threading.Lock()
    status: dict = {}
    disc: dict = {}
    reserved: dict = {}

    def manifest() -> None:
        a.out_root.mkdir(parents=True, exist_ok=True)
        (a.out_root / f"manifest-{tag}.json").write_text(json.dumps(
            {"tag": tag, "g_ref": a.g_ref, "detector_sha256_16_at_start": sha0,
             "packet_source_rule": "bytes/1200 for every flow of every run (user 2026-12-01; simulation/simlab/frozen.py)",
             "runs": status}, indent=1) + "\n")
        import disconnects
        (a.out_root / f"disconnects-{tag}.md").write_text(disconnects.markdown([disc[k] for k in sorted(disc)]))

    def run_one(rd: Path) -> None:
        if stop.is_set():
            return
        # disk (standing rule: stop at 20 GB, warning at 50 GB): the work folder (restored run without router-trace)
        # and its tick cache (taken as large as the restored run) must leave >= 20 GB; otherwise stop the pass
        # With several lanes the runs in progress keep their full need reserved (counted again although part of it
        # is already on disk: on the safe side); a run that does not fit waits for them, and the pass stops only
        # when it does not fit with nothing else in progress.
        need = 2 * raw_bytes(rd)
        waited = False
        while True:
            with lock:
                free = shutil.disk_usage("/").free
                others = sum(reserved.values())
                if free - others - need >= 20e9:
                    reserved[rd] = need
                    break
                if not reserved:
                    say(f"STOP before {rd.name}: {free / 1e9:.0f} GB free, about {need / 1e9:.0f} GB needed "
                        "(restore + tick cache) -> below 20 GB")
                    stop.set()
                    return
            if not waited:
                say(f"{rd.name}: waiting for disk ({free / 1e9:.0f} GB free, {others / 1e9:.0f} GB reserved by runs in "
                    f"progress, {need / 1e9:.0f} GB needed)")
                waited = True
            time.sleep(60)
            if stop.is_set():
                return
        if free - others - need < 50e9:
            say(f"WARNING disk: about {(free - others - need) / 1e9:.0f} GB free during {rd.name} (< 50)")
        key = f"{rd.parent.name}/{rd.name}"
        try:
            msg = one(rd, a.out_root, a.g_ref, tag, a.work, not a.no_kept_check, sha0)
            say(msg)
            rj = a.out_root / rd.parent.name / rd.name / "sim" / f"rescore-{tag}.json"
            r = json.loads(rj.read_text())
            st = {"status": "done", "run_folder": str(rd), "wall_s": r.get("wall_s_total"), "peak_gb": r.get("peak_gb"),
                  "loss_packet_count_flows": {k: v["flows"] for k, v in r.get("loss_packet_count_source", {}).items()},
                  "note": msg.split(": ", 1)[1]}
        except Exception as e:   # noqa: BLE001 - reported per run, the others continue
            say(f"{rd.name}: FAILED {e}")
            st = {"status": "failed", "run_folder": str(rd), "error": str(e)[:800]}
            if "detector code changed" in str(e):
                stop.set()
        try:
            import disconnects
            d = disconnects.scan(rd)
            st["disconnects"] = disconnects.summary(d)
        except Exception as e:   # noqa: BLE001 - reported, never a gate
            d, st["disconnects"] = None, {"error": str(e)[:300]}
        with lock:
            reserved.pop(rd, None)
            status[key] = st
            if d is not None:
                disc[key] = d
            manifest()

    big = [rd for rd in a.runs if "-n1000-" in rd.name]
    small = [rd for rd in a.runs if rd not in big]
    if a.jobs <= 1:
        for rd in a.runs:
            run_one(rd)
    else:
        queue, active, cv = list(big), [0, False], threading.Condition()   # active: [running big runs, a solo one runs]

        def big_lane() -> None:
            while True:
                with cv:
                    while True:
                        if not queue or stop.is_set():
                            return
                        solo = raw_bytes(queue[0]) > 18e9
                        if (active[0] == 0) or (not solo and not active[1]):
                            rd = queue.pop(0)
                            active[0] += 1
                            active[1] = active[1] or solo
                            break
                        cv.wait(60)
                try:
                    run_one(rd)
                finally:
                    with cv:
                        active[0] -= 1
                        if solo:
                            active[1] = False
                        cv.notify_all()

        nb = a.big_lanes if big else 0
        with ThreadPoolExecutor(a.jobs) as ex:
            lanes = [ex.submit(big_lane) for _ in range(nb)]
            n = max(1, a.jobs - nb)
            for i in range(n):
                lanes.append(ex.submit(lambda i=i: [run_one(rd) for rd in small[i::n]]))
            for f in lanes:
                f.result()
    bad = sum(1 for v in status.values() if v["status"] != "done")
    say(f"pass {tag} finished: {len(status)} of {len(a.runs)} runs handled, {bad} failed" + (" (stopped)" if stop.is_set() else ""))
    sys.exit(2 if stop.is_set() else 1 if bad else 0)
