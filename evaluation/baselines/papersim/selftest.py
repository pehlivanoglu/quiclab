#!/usr/bin/env python3
"""Check papersim with short simulations (toy plans of 10 s, 1 core, about a minute). Run it after a change to papersim
or to the simulator.

1. Without the additions papersim is the simulator: one plan (one server, no forced path, UDP bursts) through qrun.py and
   through simrun.py gives the same files, byte for byte.
2. The additions work: two servers each deliver frames to their client, TCP bursts deliver bytes.

    .venv/bin/python evaluation/baselines/papersim/selftest.py [OUT]      # default .sim-runs/papersim-selftest
"""
import csv
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[2]
sys.path.insert(0, str(HERE))
from test_papersim import toy, write_plan  # noqa: E402

OWN = ("sim/meta.json", "sim/source.txt", "logs/", "gt-flowbot/", "gt-hayes/")      # names and times of the run itself


def simulate(script: Path, plan: Path, run: Path) -> bool:
    shutil.rmtree(run, ignore_errors=True)
    run.parent.mkdir(parents=True, exist_ok=True)
    log = Path(f"{run}.out")
    with log.open("w") as f:
        ok = subprocess.run([sys.executable, str(script), str(plan), str(run), "--seed", "1", "--cc", "newreno", "--qack",
                             "matched", "--no-health"], stdout=f, stderr=subprocess.STDOUT).returncode == 0
    print(f"{run.name}: simulation", "ok" if ok else f"FAILED ({log})")
    return ok


def same_files(a: Path, b: Path) -> bool:
    def digests(d):
        return {n: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.rglob("*")
                if p.is_file() and not (n := p.relative_to(d).as_posix()).startswith(OWN)}
    x, y = digests(a), digests(b)
    bad = sorted(n for n in x.keys() | y.keys() if x.get(n) != y.get(n))
    print(f"  {len(x)} files compared, {len(bad)} differ", *bad[:20])
    return len(x) > 5 and not bad


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else QUICLAB / ".sim-runs" / "papersim-selftest").resolve()
    for name in ("plan-one", "plan-two"):
        (out / name).mkdir(parents=True, exist_ok=True)
    one = write_plan(out / "plan-one", *toy(ppbp=True, servers=1))
    two = write_plan(out / "plan-two", *toy(path=True, ppbp=True), {"tcp_bg": {"cross": {"cc": "TcpNewReno"}}})
    ok = simulate(QUICLAB / "simulation" / "quic" / "qrun.py", one, out / "simulator") \
        and simulate(HERE / "simrun.py", one, out / "papersim") and same_files(out / "simulator", out / "papersim")
    run = out / "additions"
    if simulate(HERE / "simrun.py", two, run):
        for server, client in (("p1", "c1"), ("p2", "c2")):
            f = run / "clients" / f"{client}-frames.csv"
            n = sum(1 for _ in f.open()) - 1 if f.exists() else 0
            good = n > 100 and (run / "publishers" / server / f"{client}-frames.csv").exists()
            print(f"  {server} -> {client}: {n} frames", "ok" if good else "FAIL")
            ok &= good
        t = run / "traffic" / "cross-tcp.csv"
        got = int(next(csv.DictReader(t.open()))["received_bytes"]) if t.exists() else 0
        print(f"  TCP bursts: {got} bytes received", "ok" if got > 0 else "FAIL")
        ok &= got > 0
    else:
        ok = False
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
