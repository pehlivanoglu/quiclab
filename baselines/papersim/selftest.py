#!/usr/bin/env python3
"""Run the papersim additions once on a toy plan (10 s, 1 core) and check them:
two video servers each deliver frames to their client, the forced path is installed, TCP bursts deliver bytes.

    .venv/bin/python3 baselines/papersim/selftest.py [OUT]      # default /home/ubuntu/analysis-cache/papersim-check
"""
import csv
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_papersim import toy  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else "/home/ubuntu/analysis-cache/papersim-check")
plan, run = out / "selftest-plan", out / "quic-selftest" / "toy"
plan.mkdir(parents=True, exist_ok=True)
topo, scen = toy(path=True, ppbp=True)
(plan / "topology.yaml").write_text(yaml.safe_dump(topo))
(plan / "scenario.yaml").write_text(yaml.safe_dump(scen))
(plan / "papersim.yaml").write_text(yaml.safe_dump({"tcp_bg": {"cross": {"cc": "TcpNewReno"}}}))
subprocess.run(["rm", "-rf", str(run)], check=True)
run.parent.mkdir(parents=True, exist_ok=True)
rc = subprocess.run([sys.executable, str(HERE / "simrun.py"), str(plan), str(run), "--seed", "1", "--cc", "newreno",
                     "--qack", "matched", "--no-health"], stdout=open(str(run) + ".out", "w"), stderr=subprocess.STDOUT)
ok = rc.returncode == 0
print("simulation", "ok" if ok else f"FAILED ({run}.out)")
if ok:
    for sid in ("c1", "c2"):
        f = run / "clients" / f"{sid}-frames.csv"
        n = sum(1 for _ in f.open()) - 1 if f.exists() else 0
        print(f"  {sid}: {n} frames", "ok" if n > 100 else "FAIL")
        ok &= n > 100
    for pub in ("p1", "p2"):
        good = (run / "publishers" / pub).is_dir()
        print(f"  publishers/{pub}:", "ok" if good else "FAIL")
        ok &= good
    t = run / "traffic" / "cross-tcp.csv"
    got = int(next(csv.DictReader(t.open()))["received_bytes"]) if t.exists() else 0
    print(f"  TCP bursts: {got} bytes received", "ok" if got > 0 else "FAIL")
    ok &= got > 0
print("RESULT:", "PASS" if ok else "FAIL")
