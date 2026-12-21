#!/usr/bin/env python3
"""S2-D Task 2 batch (the user starts it): FlowBot timing per window on one CPU core (the existing CPU-build venv), split
into its parts (fb_gpu.py on cpu). The GPU measurement was cancelled by the user (answer to S2-D). Timing only.

    fb_gpu_run.py [--sets small|sim1000|all]   -> S2D/cpu-split/<run>.cpu.json, S2D/cpu-split/batch.jsonl

Sample (proposal, not a choice of any threshold): emulation 9 clients x 2, 17 x 2, 25 x 1 (FlowBot table size, sub-ctrl
included); simulation 100 x 2, 300 x 2; 1000 x 2 (only with --sets sim1000 / all, after the FlowBot chain).
Per run: fb_export.py into the scratchpad (read only on the run folder, folder state checked), fb_gpu.py on cpu, tables
removed. Latent vectors are kept only for the equality-check run (CHECK).
"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FB = HERE.parent / "FB"
REP = HERE.parents[1]
sys.path[:0] = [str(REP), str(REP / "k5-contrib-2026-11-19")]
SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2d/cpusplit")
OUT = HERE / "cpu-split"
CPU_VENV = "/home/ubuntu/Research/Repos/multirelay/flowbot/.venv/bin/python"
CHECK = "v4-A4-hhier-def-pfifo-r1"
SMALL = ["v4-A4-hhier-def-pfifo-r1", "v4-A4-hhier-def-codel-r1", "v3-C11-huneven-uneven-codel-r2", "v3-C11-huneven-uneven-pfifo-r1",
         "v4-G2-gsize2-n12-pfifo-r1", "sim-C-C1-L10-n100-codel-r1", "sim-C-C1-L10-n100-pfifo-r1",
         "sim-C-C2-L10-n300-codel-r1", "sim-C-C2-L10-n300-pfifo-r1"]
BIG = ["sim-C-C3-L50-n1000-pfifo-r1", "sim-C-C5-T4-n1000-pfifo-r1"]


def main():
    import k5_contrib as K
    from runpath import resolve
    a = sys.argv[1:]
    sets = a[a.index("--sets") + 1] if "--sets" in a else "small"
    names = SMALL if sets == "small" else BIG if sets == "sim1000" else SMALL + BIG
    items = {x["name"]: x for x in json.loads((FB / "items.json").read_text())}
    OUT.mkdir(exist_ok=True)
    log = (OUT / "batch.jsonl").open("a")
    for n in names:
        it = items[n]
        rd = resolve(it["path"])
        before = K.folder_state(rd)
        work = SCR / n
        work.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        try:
            sl = ["--slice", "60"] if it["kind"].startswith("sim") else []
            r = subprocess.run([sys.executable, str(FB / "fb_export.py"), str(rd), str(work / "t"), "--work", str(work / "m"), *sl],
                               capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError("export: " + r.stderr[-1000:])
            parts = sorted(str(p) for p in work.glob("t*.csv.gz"))
            rec = {"run": n, "kind": it["kind"], "export_s": round(time.time() - t0, 1)}
            for dev, py in (("cpu", CPU_VENV),):
                t1 = time.time()
                dst = OUT / f"{n}.{dev}.json"
                r = subprocess.run([py, "-I", str(HERE / "fb_gpu.py"), str(dst), dev, *parts], capture_output=True, text=True)
                if r.returncode:
                    raise RuntimeError(f"{dev}: " + r.stderr[-1000:])
                if n != CHECK:
                    d = json.loads(dst.read_text())
                    d.pop("latent", None)
                    dst.write_text(json.dumps(d))
                rec[f"{dev}_s"] = round(time.time() - t1, 1)
        except Exception as ex:  # noqa: BLE001
            rec = {"run": n, "error": repr(ex)[:1500]}
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if K.folder_state(rd) != before:
            rec["error"] = f"run folder changed: {rd}"
        log.write(json.dumps(rec) + "\n")
        log.flush()
        print(rec, flush=True)


if __name__ == "__main__":
    main()
