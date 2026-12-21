#!/usr/bin/env python3
"""FBR test pass (the user starts it): FlowBot models on every test set, with the exports done once and kept.
Read only on the run folders (folder state checked).

    testpass.py list                                    -> WORK/testpass/items.json (emulation 77 + 107 + K6 24 + 'together' 6,
                                                           simulation 34; the S2 sets; no fb* / CAKE run)
    testpass.py export [--jobs N] [--big-jobs M] [--skip-big] [--only a,b]
        FB/fb_export.py per run -> EXP/<run>/t*.csv.gz + t.clients (EXP on the external disk, outside quiclab; kept so
        that every model can be run later without exporting again). 1000-client runs with M workers, after the others.
    testpass.py list-detect                             -> adds the detection-list runs (R/lists-final.csv, D == True) not
                                                           yet listed; set 'detection list' (user note 2026-12-01)
    testpass.py stage1 [--jobs N] [--only a,b]          stage 1 alone (fb_model_pass.py --stage1-only), released and
                                                           retrained classifier, for listed runs with an export and no
                                                           stage-1 output yet -> WORK/fi02-s1/, WORK/fbr-s1/ (<run>.json,
                                                           .clients)
    testpass.py models --models tag=path:fields[,classifier=pkl] ... [--jobs N] [--only a,b]
        FBR/fb_model_pass.py per run and model (radius 0.4, 9 voters, as the FlowBot paper) -> WORK/testpass/<tag>/<run>.json,
        .npz (output vectors + stage-1 labels per window), .clients
Model tags used: fi02 = flowbot-data/model/dccnn_fi02_w55.pt, lastml = flowbot-data/model/last_ml.pt (both owd, slr; the two
2-input candidates until item 3a decides), fbr = the retrained model (owd, slr; with the retrained stage-1 classifier).
"""
import json
import subprocess
import sys
import time
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
sys.path[:0] = [str(REP), str(REP / "k5-contrib-2026-11-19"), str(P1 / "S2B")]
WORK = Path("/home/ubuntu/Research/Repos/multirelay/fbr-work/testpass")
EXP = Path("/mnt/sbddisk/flowbot-data/exports")
CPU_VENV = "/home/ubuntu/Research/Repos/multirelay/flowbot/.venv/bin/python"
RADIUS = 0.4
S1 = (("fi02-s1", "fi02", None), ("fbr-s1", "fbr", "/home/ubuntu/Research/Repos/multirelay/fbr-work/bin_cls/random_forest.pkl"))


def items():
    import s2b
    out = []
    for kind, (sset, det, run, cache, path) in s2b.items():
        out.append({"run": run, "set": sset, "kind": kind, "path": path, "big": "n1000" in run})
    return out


def export_one(it):
    import k5_contrib as K
    from runpath import resolve
    t0 = time.time()
    rd = resolve(it["path"])
    before = K.folder_state(rd)
    out = EXP / it["run"]
    rec = {"run": it["run"]}
    try:
        if (out / "done").exists():
            return {**rec, "skipped": True}
        out.mkdir(parents=True, exist_ok=True)
        sl = ["--slice", "60"] if it["kind"] == "sim" else []
        r = subprocess.run([sys.executable, str(P1 / "FB" / "fb_export.py"), str(rd), str(out / "t"), "--work", str(out / "m"), *sl],
                           capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(r.stderr[-1500:])
        (out / "done").write_text("ok\n")
    except Exception as ex:  # noqa: BLE001
        rec["error"] = repr(ex)[:1500]
    if K.folder_state(rd) != before:
        rec["error"] = f"run folder changed: {rd}"
    rec["export_s"] = round(time.time() - t0, 1)
    return rec


def model_one(arg):
    it, tag, model, fields, clf = arg
    t0 = time.time()
    src = EXP / it["run"]
    od = WORK / tag
    od.mkdir(parents=True, exist_ok=True)
    rec = {"run": it["run"], "tag": tag}
    if (od / f"{it['run']}.json").exists():
        return {**rec, "skipped": True}
    parts = sorted(str(p) for p in src.glob("t*.csv.gz"))
    cmd = [CPU_VENV, "-I", str(HERE / "fb_model_pass.py"), model, fields, str(RADIUS), str(od / f"{it['run']}.json"),
           str(od / f"{it['run']}.npz")] + (["--classifier", clf] if clf else []) + parts
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        rec["error"] = r.stderr[-1500:]
    else:
        (od / f"{it['run']}.clients").write_text((src / "t.clients").read_text())
    rec["wall_s"] = round(time.time() - t0, 1)
    return rec


def stage1_one(arg):
    it, tag, full, clf = arg
    t0 = time.time()
    src = EXP / it["run"]
    od = WORK / tag
    od.mkdir(parents=True, exist_ok=True)
    rec = {"run": it["run"], "tag": tag}
    if (od / f"{it['run']}.json").exists() or (WORK / full / f"{it['run']}.json").exists():
        return {**rec, "skipped": True}
    parts = sorted(str(p) for p in src.glob("t*.csv.gz"))
    cmd = [CPU_VENV, "-I", str(HERE / "fb_model_pass.py"), "--stage1-only", str(od / f"{it['run']}.json")] + \
        (["--classifier", clf] if clf else []) + parts
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        rec["error"] = r.stderr[-1500:]
    else:
        (od / f"{it['run']}.clients").write_text((src / "t.clients").read_text())
    rec["wall_s"] = round(time.time() - t0, 1)
    return rec


def run_pool(fn, args, jobs, log):
    # concurrent.futures, not multiprocessing.Pool: a worker that dies raises BrokenProcessPool here instead of
    # leaving the pool waiting forever (the 2026-11-30 03:31 export hang).
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(jobs, mp_context=ctx, max_tasks_per_child=1) as ex, log.open("a") as fh:
        for f in as_completed([ex.submit(fn, a) for a in args]):
            r = f.result()
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(json.dumps(r)[:240], flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    WORK.mkdir(parents=True, exist_ok=True)
    if a[0] == "list":
        its = items()
        (WORK / "items.json").write_text(json.dumps(its, indent=1))
        from collections import Counter
        print(len(its), Counter(x["set"] for x in its))
        sys.exit()
    if a[0] == "list-main":   # FBR item 9: append the detector main list (539 step-B runs) not yet listed; set 'main list'
        sys.path[:0] = [str(P1 / "F6"), str(P1 / "D4"), str(HERE)]
        import fbdet
        import d4score as D4
        its = json.loads((WORK / "items.json").read_text())
        have = {x["run"] for x in its}
        add = []
        for x in fbdet.main_lines():
            h = json.loads(x[:x.index(', "duration"')] + "}")
            if h["run"] not in have:
                add.append({"run": h["run"], "set": "main list", "kind": "emu",
                            "path": str(D4.Q / ".runs" / h["campaign"] / h["run"]), "big": False})
        (WORK / "items.json").write_text(json.dumps(its + add, indent=1))
        print(len(add), "main-list runs added;", len(its) + len(add), "items")
        sys.exit()
    if a[0] == "list-detect":   # user note 2026-12-01: the detection list (946 runs) for the stage-1 detector rows
        import csv
        its = json.loads((WORK / "items.json").read_text())
        have = {x["run"] for x in its}
        Q = REP.parent
        add = [{"run": r["run"], "set": "detection list", "kind": "emu", "path": str(Q / ".runs" / r["campaign"] / r["run"]),
                "big": False} for r in csv.DictReader(open(P1 / "R" / "lists-final.csv")) if r["D"] == "True" and r["run"] not in have]
        (WORK / "items.json").write_text(json.dumps(its + add, indent=1))
        print(len(add), "detection-list runs added;", len(its) + len(add), "items")
        sys.exit()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    big = int(a[a.index("--big-jobs") + 1]) if "--big-jobs" in a else jobs
    its = json.loads((WORK / "items.json").read_text())
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        its = [i for i in its if i["run"] in keep]
    if a[0] == "export":
        EXP.mkdir(parents=True, exist_ok=True)
        run_pool(export_one, [i for i in its if not i["big"]], jobs, WORK / "export.jsonl")
        if "--skip-big" not in a:
            run_pool(export_one, [i for i in its if i["big"]], big, WORK / "export.jsonl")
    elif a[0] == "stage1":
        args = [(i, tag, full, clf) for i in its if (EXP / i["run"] / "done").exists() for tag, full, clf in S1]
        run_pool(stage1_one, args, jobs, WORK / "stage1.jsonl")
    elif a[0] == "models":
        specs = a[a.index("--models") + 1:]
        specs = [s for s in specs if not s.startswith("--")]
        ms = []
        for s in specs:
            tag, rest = s.split("=", 1)
            parts = rest.split(",classifier=")
            path, fields = parts[0].rsplit(":", 1)
            ms.append((tag, path, fields, parts[1] if len(parts) > 1 else None))
        args = [(i, t, p, f, c) for i in its if (EXP / i["run"] / "done").exists() for t, p, f, c in ms]
        run_pool(model_one, args, jobs, WORK / "models.jsonl")
