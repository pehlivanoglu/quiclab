#!/usr/bin/env python3
"""One simulation run with the real-QUIC transport: simlab/run.py, unchanged and imported read-only, pointed at the
quicsimq binary of the separate ns-3 copy (docs/design/simulation-quic.md). Same plan (plan.py), same checks, same meta.json, plus a
"transport" block.

    nice -n 19 .venv/bin/python3 simulation/quic/qrun.py <testbed run> <sim run> --seed N [run.py options]
        [--cc NAME] [--qack picoquic|fixed|matched]

--cc: picoquic's controller. Default: the one that matches the plan's cc_algo (CC); a plan with another one is refused.

--qack matched (default since 2026-11-20; user decision: the only QUIC mode run for the qualification, the scaling
runs and a QUIC stage C): the recorded ACK patch with the testbed-matched policy, see below.
--qack picoquic: picoquic's own receiver ACK policy (unmodified picoquic; smoke runs only, not run since).
--qack fixed: the patch's fixed policy, every 2 packets / 25 ms (plan profile "spec"; sets run.py --ack spec).
--qack matched: the patch's fixed policy with the plan's mvfst-matched per-client values (10 packets, timer
max(10 ms, ceil(min(25 ms, base RTT / 4)))), the profile of the stage C TCP stand-in (sets run.py --ack matched).
FLAG (every report): picoquic's BBR is not mvfst's BBR.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "simlab"))
import run as R  # noqa: E402

NS3 = HERE / "ns-3.48"
R.BINARY = NS3 / "build" / "scratch" / "quicsimq" / "ns3.48-quicsimq-optimized"
R.LIB_DIR = NS3 / "build" / "lib"
PINS = {"picoquic": HERE / "third_party" / "picoquic", "picoquic-ns3": HERE / "third_party" / "picoquic-ns3"}


# testbed controller -> picoquic's: its "bbr" is a BBRv3, its "bbr1" a BBRv1. It has no BBRv2; Copa is not matched.
CC = {"bbr3": "bbr", "bbr": "bbr1", "cubic": "cubic", "newreno": "newreno"}


def plan_cc(plan: Path) -> str:
    topo = R.load_topology(plan / "topology.yaml")
    names = {p.cc_algo for p in topo.publishers.values()}
    if len(names) != 1 or not names <= CC.keys():
        sys.exit(f"congestion control {sorted(names)} of the plan: the simulator has one per run, of {sorted(CC)}")
    return CC[names.pop()]


def build_id() -> dict:
    src = hashlib.sha256()
    files = sorted((HERE / "quicsimq").glob("*.cc")) + sorted((HERE / "quicsimq").glob("*.h")) \
        + sorted((HERE / "quicsimq" / "qvideo").glob("*.h")) + [R.HERE / "plan.py"] \
        + sorted((HERE.parent / "patches").glob("*.patch")) + sorted((HERE / "patches").glob("*.patch"))
    for f in files:
        src.update(f.name.encode() + b"\0" + f.read_bytes())
    pins = {k: subprocess.run(["git", "-C", str(p), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            for k, p in PINS.items()}
    return {"binary_sha256": hashlib.sha256(R.BINARY.read_bytes()).hexdigest()[:16],
            "lib_internet_sha256": hashlib.sha256((R.LIB_DIR / "libns3.48-internet-optimized.so").read_bytes()).hexdigest()[:16],
            "sources_sha256": src.hexdigest()[:16], "pins": pins}


def main(argv: list[str]) -> None:
    def opt(name: str, default: str) -> str:
        if name in argv:
            i = argv.index(name)
            v = argv[i + 1]
            del argv[i:i + 2]
            return v
        return default
    cc, qack = opt("--cc", ""), opt("--qack", "matched")   # default matched: the only mode run (user 2026-11-20)
    cc = cc or plan_cc(Path([x for x in argv if not x.startswith("--")][0]))
    if qack not in ("picoquic", "fixed", "matched"):
        sys.exit("--qack must be picoquic, fixed or matched")
    if qack != "picoquic":   # the fixed policy takes the plan's per-client delayed-ACK values
        want = {"fixed": "spec", "matched": "matched"}[qack]
        if "--ack" in argv and argv[argv.index("--ack") + 1] != want:
            sys.exit(f"--qack {qack} needs the plan's --ack {want}")
        opt("--ack", want)
        argv += ["--ack", want]
    binary_qack = "picoquic" if qack == "picoquic" else "plan"
    real_run = subprocess.run

    class Shim:   # run.py's subprocess, with the transport options appended to the simulator's command line
        def __getattr__(self, k):
            return getattr(subprocess, k)

        @staticmethod
        def run(cmd, *a, **k):
            if cmd and cmd[0] == str(R.BINARY):
                cmd = list(cmd) + [f"--cc={cc}", f"--qack={binary_qack}"]
                for v in ("QUICSIMQ_NO_TAG", "QUICSIMQ_RAND_TRACE"):   # test only (video_quic.h noTag, qrand trace)
                    if os.environ.get(v):
                        k["env"] = dict(k.get("env") or {}, **{v: "1"})
            return real_run(cmd, *a, **k)

    R.subprocess = Shim()
    R.build_id = build_id
    R.main(argv)
    sim_run = Path([a for a in argv if not a.startswith("--")][1])
    meta = json.loads((sim_run / "sim" / "meta.json").read_text())
    meta["transport"] = {"kind": "quic", "stack": "picoquic via picoquic-ns3", "cc": cc, "qack": qack,
                         "note": "picoquic's BBR is not mvfst's BBR"}
    (sim_run / "sim" / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
