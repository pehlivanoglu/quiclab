"""Generate and execute Hayes-2020 scenarios with QuicLab's normal runner."""
import argparse
from pathlib import Path
import random
import shutil
import subprocess
import sys
import uuid

import yaml

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from v3_suite import Builder, cbr_event

PREFIX = "Hayes-2020-"
CASES = {
    f"TEACUP-{q}bdp{rev}": (q, bool(rev))
    for q in (0.5, 1, 2) for rev in ("", "-reverse")
}


class Experiment:
    def __init__(self, seed):
        self.b = Builder(seed=seed)
        self.rng = random.Random(seed)
        self.events = []
        self.queues = {}
        self.members = {}
        self.duration = 180

    def queue(self, name, a, b, cap, background, packets, onward=()):
        self.b.link(a, b, {"bandwidth_mbps": cap})
        self.b.endpoints(f"bg-{name}", [f"tx-{name}", a, b, *onward, f"rx-{name}"])
        self.queues.setdefault(a, {"egress": {}})["egress"][b] = {
            "aqm": "pfifo", "queue_limit_packets": packets}
        self.members[name] = {"edge": [a, b], "flows": []}
        if background:
            self.background(name, f"bg-{name}", background)

    def background(self, name, route, mbps):
        self.events.append(cbr_event(name, route, mbps, self.duration, self.rng.randrange(1, 1000000)))

    def burst(self, name, route, peak, on, off):
        # Pareto mean = shape * scale / (shape - 1). Spread initial phases.
        periods = []
        start = self.rng.uniform(0, off)
        while start < self.duration:
            length = min(self.duration - start, on / 3 * self.rng.paretovariate(1.5))
            periods.append([start, length])
            start += length + self.rng.expovariate(1 / off)
        self.events.append({"at_s": 0, "type": "bg", "id": name, "route": route,
                            "duration_s": self.duration, "process": "poisson",
                            "seed": self.rng.randrange(1000000), "rate_mbps": peak,
                            "packet_size_bytes": 1000, "periods": periods})

    def flow(self, path, ident, rate, delay):
        self.b.delays = (delay,)
        self.b.clients(path[-1], {ident: rate})
        self.b.subs[ident]["path"] = path + [ident]
        for item in self.members.values():
            if tuple(item["edge"]) in zip(path, path[1:]):
                item["flows"].append(ident)


def teacup(e, factor, reverse):
    e.b.pub["cc_algo"] = "newreno"
    e.b.router("a", "b", "merge", "end")
    for node in ("a", "b"):
        e.b.link("pub", node)
        e.queue(node, node, "merge", 10, 0, round(125*factor), onward=("end",))
    e.queue("c", "merge", "end", 25, 0, round(312.5*factor))
    # Background from each access link continues over the common forward link.
    for node in ("a", "b"):
        e.background(f"steady-{node}", f"bg-{node}", 6)
        e.events[-1].update(flow_weights=[1]*4, packet_size_bytes=1000)
        e.burst(f"bursty-{node}", f"bg-{node}", 4, 2, 2)
        for k in range(2):
            e.flow(["pub", node, "merge", "end"], f"s-{node}{k}", 1400, 50)
    if reverse:
        next(c for c in e.b.cond if c["from"] == "merge" and c["to"] == "end")["reverse"] = {"bandwidth_mbps": 25}
        e.queues["end"] = {"egress": {"merge": {"aqm": "pfifo", "queue_limit_packets": round(312.5*factor)}}}
        e.b.endpoints("return", ["tx-rev", "end", "merge", "rx-rev"])
        e.members["c-reverse"] = {"edge": ["end", "merge"], "flows": list(e.b.subs),
                                  "direction": "reverse"}
        e.background("ack-load", "return", 22.5)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["list", "validate", "run", "smoke"])
    p.add_argument("name", nargs="?", choices=[PREFIX+s for s in CASES])
    p.add_argument("--seed", type=int, default=1)
    args = p.parse_args()
    if args.action == "list":
        print("\n".join(PREFIX+s for s in CASES))
        return
    if args.action in ("run", "smoke") and not args.name:
        p.error("run requires a scenario name")
    for case, (factor, reverse) in CASES.items():
        name = PREFIX + case
        if args.name and args.name != name:
            continue
        e = Experiment(args.seed)
        teacup(e, factor, reverse)
        if args.action == "smoke":
            name += "-smoke"
            e.duration /= 10
            for event in e.events:
                event["at_s"] /= 10
                if "duration_s" in event:
                    event["duration_s"] /= 10
                if "periods" in event:
                    event["periods"] = [[start/10, length/10] for start, length in event["periods"]]
        folder = BASE / "configs" / name / str(args.seed)
        folder.mkdir(parents=True, exist_ok=True)
        e.b.pub["ladder_kbps"] = sorted({sub["rate_kbps"] for sub in e.b.subs.values()})
        files = {"topology": e.b.topology(), "scenario": {"duration_s": e.duration,
                 "link_defaults": {d: {"bandwidth_mbps": 1000} for d in ("forward", "reverse")},
                 "links": e.b.cond, "routers": e.queues,
                 "events": sorted(e.events, key=lambda x: x["at_s"])}, "membership": e.members}
        for key, data in files.items():
            (folder / f"{key}.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
        cmd = [sys.executable, "-m", "quiclab", "--runs-dir", str(BASE/"runs"), "validate" if args.action == "validate" else "run",
               "-c", str(folder/"topology.yaml"), "-s", str(folder/"scenario.yaml")]
        if args.action == "validate":
            subprocess.run(cmd, cwd=ROOT, check=True)
            continue
        run_id = f"{name}-s{args.seed}-{uuid.uuid4().hex[:8]}"
        try:
            subprocess.run([*cmd, "--run-id", run_id], cwd=ROOT, check=True)
        finally:
            run_dir = BASE / "runs" / run_id
            if run_dir.is_dir():
                shutil.copyfile(folder / "membership.yaml", run_dir / "membership.yaml")


if __name__ == "__main__":
    main()
