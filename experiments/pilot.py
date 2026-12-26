#!/usr/bin/env python3
"""Pilot of the congestion ground truth (docs/design/ground-truth.md): nine short runs, about 20 minutes. The user starts it.

    .venv/bin/python experiments/pilot.py --plan-only          # write and check the plans in a temporary folder, run nothing
    .venv/bin/python experiments/pilot.py --run [CAMPAIGN]     # default .runs/<date>_gt-pilot; the same folder resumes

One small tree, the same events in every run; what differs is the CCA, the queue, the path delay, jitter and loss:

    pub - r0 - r1 - ra - r2 - a1            "core" is r0 -> r1 (60 Mb/s), shared by a* and b*
           |     |    `- a2 a3 a4           "leaf A" is r1 -> ra (40 Mb/s), shared by a*
           |     `- rb - b1 b2              ra -> r2 (40 Mb/s) carries only a1
           `- ctrl                          ctrl shares nothing and must never be congested

Queues and added delay sit on different links: the router trace covers only rate-limited links without netem.

`expect` below says who should be congested. It is only for reading the pilot: the labels come from the recording.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from quiclab import recording  # noqa: E402
from quiclab.config.scenario import load_scenario  # noqa: E402
from quiclab.config.schema import load_topology  # noqa: E402
from quiclab.runtime import remove_partial_run, run_finished  # noqa: E402

RATE = {"a1": 6000, "a2": 2500, "a3": 4000, "a4": 8000, "b1": 2500, "b2": 6000, "ctrl": 4000}      # kb/s
LATER = "b3"                                 # churn runs only: b1 leaves, and this new client with b1's rate and path joins
DELAY = {"a1": 10, "a2": 25, "a3": 45, "a4": 75, "b1": 20, "b2": 45, "ctrl": 15}                   # one way, access link, ms
LONG = {"a1": 60, "a2": 70, "a3": 85, "a4": 95, "b1": 65, "b2": 95, "ctrl": 80}
FIRST_HOP_MS, MAX_OWD_MS = 5, 100
PFIFO_MS = 150
CROSS_RTT_MS = {"core": 30, "a": 40}          # base RTT of the cross traffic, half on each host
DROP_TO = 4.0                                # Mb/s of a1's own link during "access-drop"
CORE, LEAF_A, LEAF_B, ACCESS = 60.0, 40.0, 30.0, 40.0                                              # Mb/s
VIDEO_WIRE, UDP_WIRE = 1.05, 1.035          # bytes on the wire per payload byte
DURATION = 95
A, B = ("a1", "a2", "a3", "a4"), ("b1", "b2")


@dataclass(frozen=True)
class Run:
    name: str
    cc: str
    aqm: str = "pfifo"
    delay: str = "short"
    jitter_ms: float = 0
    loss_pct: float = 0
    churn: bool = False


RUNS = (
    Run("p1-bbr2-pfifo", "bbr2"),
    Run("p2-cubic-pfifo", "cubic"),
    Run("p3-bbr3-codel", "bbr3", "codel"),
    Run("p4-bbr3-pfifo-jitter", "bbr3", jitter_ms=10),
    Run("p5-bbr2-pfifo-long-loss1", "bbr2", delay="long", loss_pct=1),
    Run("p6-bbr2-pie-long-tcp-churn", "bbr2", "pie", delay="long", churn=True),
    Run("p7-copa-pfifo-tcp-churn", "copa", churn=True),
    Run("p8-cubic-red", "cubic", "red"),
    Run("p9-copa-fqcodel", "copa", "fq_codel"),
)


def packets(mbps: float, ms: float) -> int:
    return max(10, round(mbps * 1e6 / 8 * ms / 1000 / 1500))


def queue(run: Run, mbps: float) -> dict:
    if run.aqm == "red":         # thresholds 15 / 45 ms, limit 150 ms, as in experiments/k8/parts.py
        return {"aqm": "red", "queue_limit_packets": packets(mbps, 150), "ecn": False,
                "red_min_bytes": round(mbps * 1e6 / 8 * 0.015), "red_max_bytes": round(mbps * 1e6 / 8 * 0.045)}
    return ({"aqm": "pfifo", "queue_limit_packets": packets(mbps, PFIFO_MS)} if run.aqm == "pfifo"
            else {"aqm": run.aqm, "queue_limit_packets": 1000, "ecn": False})


def cross(clients, capacity: float, load: float) -> float:
    """payload rate of the cross traffic that brings a link to `load` with these clients' video on it"""
    return round((load * capacity - sum(RATE[c] for c in clients) / 1000 * VIDEO_WIRE) / UDP_WIRE, 3)


def plan(run: Run) -> tuple[dict, dict, list[dict]]:
    """(topology, scenario, events with the clients expected to be congested)"""
    delay = LONG if run.delay == "long" else DELAY
    rate = RATE | ({LATER: RATE["b1"]} if run.churn else {})
    delay = delay | {LATER: delay["b1"]}
    router = {c: "r2" if c == "a1" else "ra" if c in A else "rb" if c in (*B, LATER) else "r0" for c in rate}
    metrics = {"queue_metrics": {"enabled": True, "interval_ms": 25}}
    topology = {
        "publishers": {"pub": {"cc_algo": run.cc, "send_buffer_ms": 500, "ladder_kbps": sorted(set(RATE.values()))}},
        "subscribers": {c: {"connects_to": "pub", "rate_kbps": r} for c, r in rate.items()},
        "routers": {r: metrics for r in ("r0", "r1", "ra", "rb", "r2")},
        "traffic": {"senders": [{"id": "tx-core"}, {"id": "tx-a"}], "receivers": [{"id": "rx-core"}, {"id": "rx-a"}],
                    "routes": {"core": {"path": ["tx-core", "r0", "r1", "rx-core"]},
                               "leaf-a": {"path": ["tx-a", "r1", "ra", "rx-a"]}}},
        "links": [{"from": x, "to": y} for x, y in [("pub", "r0"), ("r0", "r1"), ("r1", "ra"), ("r1", "rb"), ("ra", "r2"), ("tx-core", "r0"),
                                                    ("r1", "rx-core"), ("tx-a", "r1"), ("ra", "rx-a"),
                                                    *((router[c], c) for c in rate)]]}

    def access(c: str) -> dict:
        out = {"delay_ms": delay[c]}
        if run.jitter_ms:
            out |= {"jitter_ms": run.jitter_ms, "jitter_distribution": "truncnormal", "jitter_keep_order": True}
        if run.loss_pct:
            out["loss_pct"] = run.loss_pct
        return out

    links = [{"from": "pub", "to": "r0", "forward": {"delay_ms": FIRST_HOP_MS}, "reverse": {"delay_ms": FIRST_HOP_MS}},
             {"from": "r0", "to": "r1", "forward": {"bandwidth_mbps": CORE}},
             {"from": "r1", "to": "ra", "forward": {"bandwidth_mbps": LEAF_A}},
             {"from": "r1", "to": "rb", "forward": {"bandwidth_mbps": LEAF_B}},
             {"from": "ra", "to": "r2", "forward": {"bandwidth_mbps": ACCESS}},
             *({"from": f"tx-{x}", "to": r, "forward": {"delay_ms": rtt / 2}} for (x, rtt), r in zip(CROSS_RTT_MS.items(), ("r0", "r1"))),
             *({"from": r, "to": f"rx-{x}", "reverse": {"delay_ms": rtt / 2}} for (x, rtt), r in zip(CROSS_RTT_MS.items(), ("r1", "ra"))),
             *({"from": router[c], "to": c, "forward": access(c), "reverse": access(c)} for c in rate)]
    egress = {"r0": {"r1": CORE}, "r1": {"ra": LEAF_A, "rb": LEAF_B}, "ra": {"r2": ACCESS}}
    routers = {r: {"aqm": "pfifo", "egress": {n: queue(run, c) for n, c in e.items()}} for r, e in egress.items()}
    routers["ra"]["egress"]["r2"] = queue(run, DROP_TO)      # a limit is in packets: 150 ms at 40 Mb/s would be 1.5 s after the drop

    def burst(at: float, eid: str, route: str, clients, capacity: float, load: float, seconds: float) -> dict:
        rate = cross(clients, capacity, load)
        return {"at_s": at, "type": "bursts", "id": eid, "route": route, "process": "poisson", "flow_weights": [1.0] * 10,
                "seed": 1, "bursts": [{"start_s": 0, "duration_s": seconds, "rate_mbps": rate}]}

    both = (*A, *B)
    events = [burst(12, "mild", "leaf-a", A, LEAF_A, 0.9, 5),
              {"at_s": 25, "type": "flow", "kind": "tcp", "id": "leaf-over", "route": "leaf-a", "duration_s": 6, "cc": "cubic",
               "parallel": 8} if run.churn else burst(25, "leaf-over", "leaf-a", A, LEAF_A, 1.3, 6),
              burst(43, "core-over", "core", both, CORE, 1.3, 6),
              {"at_s": 61, "type": "link", "from": "ra", "to": "r2", "bandwidth_mbps": DROP_TO, "label": "access-drop"},
              {"at_s": 66, "type": "link", "from": "ra", "to": "r2", "bandwidth_mbps": ACCESS, "label": "access-back"},
              burst(78, "short", "leaf-a", A, LEAF_A, 3.0, 0.15)]
    if run.churn:
        events += [{"at_s": 46, "type": "leave", "subscriber": "b1"}, {"at_s": 55, "type": "join", "subscriber": LATER},
                   {"at_s": 84, "type": "pause", "subscriber": "b2", "duration_s": 3}]
    expect = [{"event": "mild", "what": "leaf A at 90 %", "start_s": 12, "end_s": 17, "expect": []},
              {"event": "leaf-over", "what": "8 TCP flows on leaf A" if run.churn else "leaf A at 130 %", "start_s": 25,
               "end_s": 31, "expect": list(A)},
              {"event": "core-over", "what": "core at 130 %", "start_s": 43, "end_s": 49, "expect": list(both)},
              {"event": "access-drop", "what": "a1's own link 40 -> 4 Mb/s (video 6)", "start_s": 61, "end_s": 66, "expect": ["a1"]},
              {"event": "short", "what": "leaf A at 300 % for 150 ms", "start_s": 78, "end_s": 78.15, "expect": []}]
    scenario = {"duration_s": DURATION, "links": links, "routers": routers, "events": sorted(events, key=lambda e: e["at_s"])}
    assert max(delay.values()) + FIRST_HOP_MS <= MAX_OWD_MS
    return topology, scenario, expect


def write_plans(folder: Path) -> dict[str, tuple[Path, Path]]:
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for run in RUNS:
        topology, scenario, expect = plan(run)
        t, s = folder / f"{run.name}-topology.yaml", folder / f"{run.name}.yaml"
        t.write_text(yaml.safe_dump(topology, sort_keys=False))
        s.write_text(yaml.safe_dump(scenario, sort_keys=False))
        (folder / f"{run.name}-plan.json").write_text(json.dumps({"run": vars(run), "events": expect}, indent=1) + "\n")
        load_scenario(s, load_topology(t))
        out[run.name] = (t, s)
        print(f"  {run.name:28s} {run.cc:6s} {run.aqm:6s} delay {run.delay:5s} jitter {run.jitter_ms:g} ms  loss {run.loss_pct:g} %"
              + ("  TCP, leave / join, video pause" if run.churn else ""))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    how = ap.add_mutually_exclusive_group(required=True)
    how.add_argument("--plan-only", action="store_true")
    how.add_argument("--run", action="store_true")
    ap.add_argument("campaign", nargs="?", type=Path)
    a = ap.parse_args()
    if a.plan_only:
        with tempfile.TemporaryDirectory() as tmp:
            write_plans(a.campaign or Path(tmp))
        print(f"{len(RUNS)} plans are valid")
        return 0
    campaign = (a.campaign or ROOT / ".runs" / time.strftime("%Y-%m-%d_%H%M_gt-pilot")).resolve()
    print(f"campaign {campaign}")
    plans, bad = write_plans(campaign / "_gen"), []
    for i, (name, (topology, scenario)) in enumerate(plans.items(), 1):
        run_dir = campaign / name
        if run_finished(run_dir):
            why = recording.fault(run_dir)
            if why:
                bad.append(name)
            print(f"== {name}: finished before, kept; {why or 'recording ok'}")
            continue
        if shutil.disk_usage(ROOT).free < 20e9:
            print("STOP: less than 20 GB free")
            return 1
        remove_partial_run(run_dir)
        print(f"== {i}/{len(plans)} {name}", flush=True)
        t0 = time.monotonic()
        code = subprocess.run([sys.executable, "-m", "quiclab", "--runs-dir", str(campaign), "run", "-c", str(topology),
                               "-s", str(scenario), "--run-id", name], cwd=ROOT).returncode
        why = f"exit code {code}" if code else recording.fault(run_dir)
        if why:
            bad.append(name)
        print(f"== {name}: {why or 'recording ok'} ({time.monotonic() - t0:.0f} s)", flush=True)
        if not why:
            events = json.loads((campaign / "_gen" / f"{name}-plan.json").read_text())["events"]
            for w in recording.warnings(run_dir, [(e["start_s"], e["end_s"], e["expect"]) for e in events]):
                print(f"   look at: {w}", flush=True)
        if code and i == 1:
            print("STOP: the first run failed")
            return 1
    print(f"PILOT DONE: {len(plans) - len(bad)}/{len(plans)} ok" + (f", check {', '.join(bad)}" if bad else ""), flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
