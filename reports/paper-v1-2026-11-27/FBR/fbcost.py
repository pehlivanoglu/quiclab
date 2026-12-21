#!/usr/bin/env python3
"""FBR item 11: FlowBot cost per 1.5 s window with the paper's model (dccnn_fi02_w55.pt, owd + slr, radius 0.4), one
core, split into stage 1 / model / clustering / prep. S2D/fb_gpu.py unchanged, with fb_driver's MODEL, FIELDS and MODEL_TH
set to the paper's model; the same run sample as S2-D (S2D/fb_gpu_run.py SMALL + BIG), read from the test-pass exports
(EXP, no new export). Timing only (the user starts it).

    <quiclab venv> fbcost.py [--sets small|sim1000|all]  -> WORK/cost-fi02/<run>.cpu.json, batch.jsonl
    S2D/fbsplit.py WORK/cost-fi02                         -> the split table
"""
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "S2D"))
import fb_gpu_run as S  # noqa: E402  (SMALL, BIG, CPU_VENV)

EXP = Path("/mnt/sbddisk/flowbot-data/exports")
OUT = Path("/home/ubuntu/Research/Repos/multirelay/fbr-work/cost-fi02")
MODEL = "/home/ubuntu/Research/Repos/multirelay/flowbot-data/model/dccnn_fi02_w55.pt"
WRAP = ("import sys; sys.path.insert(0, %r); import fb_driver as F; F.MODEL = %r; F.FIELDS = ['owd', 'slr']; "
        "F.MODEL_TH = 0.4; sys.path.insert(0, %r); import fb_gpu; fb_gpu.main(sys.argv[1], 'cpu', sys.argv[2:])")


def main():
    a = sys.argv[1:]
    sets = a[a.index("--sets") + 1] if "--sets" in a else "small"
    names = S.SMALL if sets == "small" else S.BIG if sets == "sim1000" else S.SMALL + S.BIG
    OUT.mkdir(parents=True, exist_ok=True)
    code = WRAP % (str(HERE.parent / "FB"), MODEL, str(HERE.parent / "S2D"))
    with (OUT / "batch.jsonl").open("a") as log:
        for n in names:
            dst = OUT / f"{n}.cpu.json"
            if dst.exists():
                continue
            parts = sorted(str(p) for p in (EXP / n).glob("t*.csv.gz"))
            rec = {"run": n}
            if not (EXP / n / "done").exists():
                rec["error"] = "no finished export"
            else:
                t0 = time.time()
                r = subprocess.run([S.CPU_VENV, "-I", "-c", code, str(dst), *parts], capture_output=True, text=True)
                if r.returncode:
                    rec["error"] = r.stderr[-1500:]
                else:
                    d = json.loads(dst.read_text())
                    d.pop("latent", None)
                    dst.write_text(json.dumps(d))
                rec["cpu_s"] = round(time.time() - t0, 1)
            log.write(json.dumps(rec) + "\n")
            log.flush()
            print(rec, flush=True)


if __name__ == "__main__":
    main()
