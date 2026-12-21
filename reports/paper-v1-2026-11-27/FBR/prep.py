#!/usr/bin/env python3
"""FBR step 1 (the user starts it): training data for FlowBot from the 22 simulation training runs (PLAN.md).
Read only on the run folders (folder state checked); all output under WORK (outside quiclab).

    prep.py list                  -> WORK/runs.json (training runs, validation flag, unique run ids)
    prep.py run [--jobs N] [--big-jobs M] [--only a,b]   (M workers for the 1000-client runs, after the others)
        per run: FB/fb_export.py (60 s slices) -> per slice FBR/label_part.py (plan labels) -> FBR/triplets_part.py
        (FlowBot's build_triplets, every 3rd segment; stage-1 statistics of every segment); tables removed after.
        -> WORK/train_<run>/ or WORK/val_<run>/indexed_samples_<run>-pNNN.pt, WORK/stats/<run>-pNNN.csv.gz,
           WORK/prep.jsonl (one line per run), WORK/done/<run>
Validation: per scenario (block + variant, queue type ignored) the last run in name order (6 runs), the rest training.
"""
import json
import shutil
import subprocess
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
Q = HERE.parents[2]
sys.path[:0] = [str(REP), str(REP / "k5-contrib-2026-11-19")]
WORK = Path("/home/ubuntu/Research/Repos/multirelay/fbr-work")
CPU_VENV = "/home/ubuntu/Research/Repos/multirelay/flowbot/.venv/bin/python"
EVERY = 3
ROOTS = [Q / "simulation" / "runs" / "stageC-quic", Path("/mnt/sbddisk/quiclab/simulation/runs/stageC-quic")]
TRAIN = ["sim-C-C2-L100-n300-codel-r1", "sim-C-C2-L100-n300-codel-r2", "sim-C-C2-L100-n300-pfifo-r1", "sim-C-C2-L100-n300-pfifo-r2",
         "sim-C-C2-L50-n300-codel-r1", "sim-C-C2-L50-n300-codel-r2", "sim-C-C2-L50-n300-pfifo-r1.a2", "sim-C-C2-L50-n300-pfifo-r2",
         "sim-C-C2-uneven-n300-codel-r1", "sim-C-C2-uneven-n300-codel-r2", "sim-C-C2-uneven-n300-pfifo-r1",
         "sim-C-C2-uneven-n300-pfifo-r2",
         "sim-C-C6-L10c-n100-pfifo-r1", "sim-C-C6-L10c-n100-pfifo-r2", "sim-C-C6-L10c-n100-pfifo-r3",
         "sim-C-C6-T3L-n100-pfifo-r1", "sim-C-C6-T3L-n100-pfifo-r2", "sim-C-C6-T3L-n100-pfifo-r3",
         "sim-C-C6-T4u-n1000-codel-r1.tb", "sim-C-C6-T4u-n1000-codel-r2.tb", "sim-C-C6-T4u-n1000-pfifo-r1",
         "sim-C-C6-T4u-n1000-pfifo-r2"]
# C2 L50 pfifo r1 replaced by its re-run r1.a2; T4u CoDel: the .tb runs (testbed queue limit, SIM-3 decision) replace the
# short-limit originals. C2 CoDel runs keep the short queue limit noted in S2-B (marked).


def find(name):
    for root in ROOTS:
        for d in sorted(root.glob(f"quic-*/{name}")):
            if d.is_dir():
                return d
    raise FileNotFoundError(name)


def scenario(name):
    import re
    return re.sub(r"-(pfifo|codel)-r\d+(\.\w+)?$", "", name)


def runs():
    by = {}
    for n in TRAIN:
        by.setdefault(scenario(n), []).append(n)
    val = {sorted(v)[-1] for v in by.values()}
    return [{"run": n, "id": i, "val": n in val, "path": str(find(n))} for i, n in enumerate(TRAIN)]


def one(it):
    import k5_contrib as K
    t0 = time.time()
    rd = Path(it["path"])
    before = K.folder_state(rd)
    tmp = WORK / "tmp" / it["run"]
    tmp.mkdir(parents=True, exist_ok=True)
    out_dir = WORK / (("val_" if it["val"] else "train_") + it["run"])
    (WORK / "stats").mkdir(parents=True, exist_ok=True)
    rec = {"run": it["run"], "val": it["val"], "parts": []}
    try:
        r = subprocess.run([sys.executable, str(P1 / "FB" / "fb_export.py"), str(rd), str(tmp / "t"), "--work", str(tmp / "m"),
                            "--slice", "60"], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("export: " + r.stderr[-1500:])
        rec["export_s"] = round(time.time() - t0, 1)
        for k, part in enumerate(sorted(tmp.glob("t.part*.csv.gz"))):
            lab = tmp / f"lab{k:03d}.csv.gz"
            r = subprocess.run([sys.executable, str(HERE / "label_part.py"), str(rd), str(part), str(tmp / "t.clients"), str(lab)],
                               capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"label {k}: " + r.stderr[-1500:])
            tag = f"{it['run']}-p{k:03d}"
            r = subprocess.run([CPU_VENV, "-I", str(HERE / "triplets_part.py"), str(lab), str(out_dir), tag,
                                str(it["id"] * 1000 + k), str(EVERY), str(WORK / "stats" / f"{tag}.csv.gz")],
                               capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"triplets {k}: " + r.stderr[-1500:])
            rec["parts"].append(json.loads(r.stdout.strip().splitlines()[-1]))
            lab.unlink()
            part.unlink()
        (tmp / "t.clients").replace(out_dir / "clients.txt")
    except Exception as ex:  # noqa: BLE001
        rec["error"] = repr(ex)[:2000]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        rec["error"] = f"run folder changed: {rd}"
    rec["wall_s"] = round(time.time() - t0, 1)
    if "error" not in rec:
        (WORK / "done").mkdir(exist_ok=True)
        (WORK / "done" / it["run"]).write_text("ok\n")
    return rec


if __name__ == "__main__":
    a = sys.argv[1:]
    WORK.mkdir(parents=True, exist_ok=True)
    if a[0] == "list":
        rs = runs()
        (WORK / "runs.json").write_text(json.dumps(rs, indent=1))
        print(len(rs), "runs,", sum(r["val"] for r in rs), "validation:", [r["run"] for r in rs if r["val"]])
        sys.exit()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    rs = json.loads((WORK / "runs.json").read_text())
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        rs = [r for r in rs if r["run"] in keep]
    rs = [r for r in rs if not (WORK / "done" / r["run"]).exists()]
    rs.sort(key=lambda r: "n1000" in r["run"])          # small runs first
    print(len(rs), "runs to do", flush=True)
    big_jobs = int(a[a.index("--big-jobs") + 1]) if "--big-jobs" in a else jobs
    # memory (S2 answer item 5): the 1000-client exports peak at about 8 GB each, so they can run with fewer workers
    groups = [([r for r in rs if "n1000" not in r["run"]], jobs), ([r for r in rs if "n1000" in r["run"]], big_jobs)]
    with (WORK / "prep.jsonl").open("a") as fh:
        for grp, nj in groups:
            if not grp:
                continue
            with Pool(nj, maxtasksperchild=1) as p:
                for r in p.imap_unordered(one, grp):
                    fh.write(json.dumps(r) + "\n")
                    fh.flush()
                    print(r["run"], r.get("wall_s"), len(r["parts"]), "parts", r.get("error", "")[:200], flush=True)
