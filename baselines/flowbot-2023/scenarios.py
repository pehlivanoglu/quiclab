"""FlowBot 2023 simulation test sets (Table V, Figs. 3-8): plans for papersim (QUIC, sim.py) and the native ns-3 TCP runner."""

import argparse
import math
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import random
import subprocess
import tempfile

BASE = Path(__file__).resolve().parent
PREFIX = "FlowBot-2023-"


@dataclass(frozen=True)
class Case:
    family: str
    left: int      # left middle links
    right: int     # right middle links
    flows: int     # nominal (figure axis); the plan's count is close to it (see simulation)
    value: float   # lag ms / cross Mb/s / capacity Mb/s; 0 for the scalability grid


# Table V test sets, as the authors' generator builds them (flowbot/ns3/script/config_generator.py:
# generate_path_lag_scan, generate_cross_load_scan, generate_overall_load_scan, generate_large_flow_num_for_left).
# Figs. 6-8 are slices of one grid per side: 4 bottleneck counts x 5 flow counts (Section V: 80 runs = 20 x 4).
LAG_MS = (40, 80, 120, 160, 200)
CROSS_RATIO = (0.3, 0.6, 0.9, 1.2, 1.5)        # Fig. 4 x axis: cross / user traffic, users ~100 Mb/s per link
CAPACITY_MBPS = (60, 90, 120, 150, 180)        # Fig. 5
LEFT_BN, LEFT_FLOWS = (1, 2, 3, 4), (50, 100, 150, 200, 250)
RIGHT_BN, RIGHT_FLOWS = (4, 8, 12, 16), (100, 200, 300, 400, 500)


def catalog():
    cases = {}

    def add(name, *params):
        cases[PREFIX + name] = Case(*params)

    for lag in LAG_MS:
        add(f"lag-{lag}ms", "lag", 4, 4, 120, lag)
    for ratio in CROSS_RATIO:
        add(f"cross-{ratio}", "cross", 1, 4, 80, ratio)
    for cap in CAPACITY_MBPS:
        add(f"capacity-{cap}Mbps", "capacity", 1, 4, 40, cap)
    for k in LEFT_BN:
        for n in LEFT_FLOWS:
            add(f"left-{k}bn-{n}flows", "left", k, 4, n, 0)
    for k in RIGHT_BN:
        for n in RIGHT_FLOWS:
            add(f"right-{k}bn-{n}flows", "right", 1, k, n, 0)
    return cases


# User bitrates. lag / cross / capacity: C(2.5 5 8) (authors' generator); scalability: the YouTube played-bitrate
# distribution of the paper's ref. [38] (inflator.py choice_of_ytb_bitrate, mean 2.594 Mb/s).
SIM_RATES = ((2.5, 5, 8), (1, 1, 1))
YOUTUBE = ((0.08, 0.4, 1, 2.5, 5, 8, 10, 40), (4.9, 13.3, 23.7, 33.1, 18.15, 6.75, 0.05, 0.05))
NOT_BN_MBPS = 2000          # authors' default for non-bottleneck links
BURST_MBPS, MEAN_ON_S = 10, 0.547


class Plan:
    def __init__(self, seed, duration):
        self.seed = seed
        self.rng = random.Random(seed)
        self.duration = duration
        self.nodes = []
        self.links = []
        self.traffic = []
        self.members = []
        self.groups = {}

    def node(self, label):
        self.nodes.append(label)
        return len(self.nodes) - 1

    def link(self, a, b, cap, delay, name="-"):
        # bottleneck queue: PIE or CoDel, 100..500 packets in steps of 100 (generator: C(100:100:501), C(pie codel))
        aqm = self.rng.choice(["Pie", "CoDel"])
        limit = self.rng.choice(range(100, 501, 100))
        self.links.append((a, b, cap, delay, name, aqm, limit))

    def ppbp(self, a, b, mean, label):
        if mean == 0:
            return
        # Own generator per link: topology, users and start times stay paired across load sweeps.
        rng = random.Random(f"{self.seed}/{label}/ppbp")
        h = rng.uniform(0.500001, 0.9)
        shape = 3 - 2 * h
        arrival = mean / (BURST_MBPS * MEAN_ON_S)
        t = rng.expovariate(arrival)
        self.groups[label]["hurst"] = h
        while t < self.duration:   # explicit bursts for the native TCP runner (papersim draws its own)
            length = MEAN_ON_S * (shape - 1) / shape * rng.paretovariate(shape)
            self.traffic.append((a, b, 9999, BURST_MBPS, t, min(self.duration, t + length)))
            t += rng.expovariate(arrival)

    def user(self, a, b, rate, left, right):
        port = 10000 + len(self.members)
        window = self.duration * 0.1
        start = self.rng.uniform(0.001, window)
        stop = self.duration - self.rng.uniform(0, window)
        self.members.append((port, left, right, rate, start, stop))
        self.traffic.append((a, b, port, rate, start, stop))


def simulation(c, p):
    rand = p.rng
    left_active = c.family in ("left", "lag")
    active = c.left if left_active else c.right
    youtube = c.family in ("left", "right")
    values, weights = YOUTUBE if youtube else SIM_RATES
    mean_rate = sum(v * w for v, w in zip(values, weights)) / sum(weights)
    # users per bottleneck as the authors' generator: lag 30, cross 20, link load 10, scalability int(flows / k)
    upb = {"lag": 30, "cross": 20, "capacity": 10}.get(c.family) or c.flows // active
    count = [upb] * active
    caps, cross = {}, {}
    for g in range(active):
        noise = random.Random(f"{p.seed}/{g}/cap")       # capacity draw outside the main stream (pairing)
        if c.family == "lag":                          # 4 x N(200, 5) Mb/s, cross U(0.3, 0.4) of capacity
            cap = noise.gauss(200, 5)
            bg = cap * noise.uniform(0.3, 0.4)
        elif c.family == "cross":                      # cross 30..150 Mb/s, capacity (cross + users) x 0.9
            bg = c.value * 100.0                        # generator: cross_bw = 30, 60, ..., 150 Mb/s
            cap = noise.gauss((bg + count[g] * mean_rate) * 0.9, 2)
        elif c.family == "capacity":                   # 10 users, 100 Mb/s cross, capacity N(60..180, 2)
            bg, cap = 100.0, noise.gauss(c.value, 2)
        else:                                          # u x 2.6 / 0.7 x 0.8, cross 0.3 of capacity (load ~1.2)
            cap = count[g] * 2.6 / 0.7 * 0.8
            bg = 0.3 * cap
        caps[g], cross[g] = cap, bg

    # leaves per gateway: lag 1 (n_leaf=1); other test sets max_leaf [2, 3] with the generator's exclusive bound:
    # 1 left leaf, 1-2 right leaves
    mids, leaves = [], []
    for side, n in enumerate((c.left, c.right)):
        mids.append([])
        leaves.append([])
        for j in range(n):
            name = ("L", "R")[side] + str(j)
            gw, mid = p.node(name + "gw"), p.node(name + "mid")
            mids[side].append(mid)
            a, b = (gw, mid) if side == 0 else (mid, gw)
            chosen = (side == 0) == left_active
            cap, bg = (caps[j], cross[j]) if chosen else (NOT_BN_MBPS, 0)
            p.link(a, b, cap, max(0.01, rand.gauss(0.5, 0.1)), name)
            p.groups[name] = dict(capacity_mbps=cap, cross_mbps=bg)
            p.ppbp(a, b, bg, name)
            nleaf = 1 if c.family == "lag" or side == 0 else rand.randint(1, 2)
            leafs = []
            for k in range(nleaf):
                leaf = p.node(name + "leaf" + str(k))
                delay = max(0.01, rand.gauss(0.5, 0.1))
                if side == 1 and c.family == "lag":    # right leaf delay 10 ms, or N(10 + lag, 1)
                    delay = 10.0 if j < 2 else max(0.01, rand.gauss(10 + c.value, 1))
                p.link(gw, leaf, NOT_BN_MBPS, delay)
                leafs.append(leaf)
            leaves[side].append(leafs)
    for a in mids[0]:
        for b in mids[1]:
            p.link(a, b, NOT_BN_MBPS, rand.lognormvariate(2.5, 1))
    # Users per (sender leaf, receiver leaf) pair, as the authors' generate_flow: for each pair of a left and a right
    # gateway, every leaf pair gets users_per_bottleneck / (leaves of the bottleneck-side gateway x all leaves on
    # the other side); scalability: that number rounded up (deterministic_user_num), other test sets: drawn from
    # N(n, 0.15 n) and rounded up (inflator.py). So the total flow count is close to, not exactly, the nominal one.
    deterministic = c.family in ("left", "right")
    btnk_side = 0 if left_active else 1
    n_far = sum(len(x) for x in leaves[1 - btnk_side])
    for lg in range(c.left):
        for rg in range(c.right):
            g = lg if left_active else rg
            n_close = len(leaves[btnk_side][g])
            per_path = count[g] / (n_close * n_far)
            for src in leaves[0][lg]:
                for dst in leaves[1][rg]:
                    if deterministic:
                        n = max(1, math.ceil(per_path))
                    else:
                        x = rand.gauss(per_path, 0.15 * per_path)
                        while x <= 0:
                            x = rand.gauss(per_path, 0.15 * per_path)
                        n = math.ceil(x)
                    for _ in range(n):
                        rate = rand.choices(values, weights)[0]
                        p.user(src, dst, rate, f"L{lg}", f"R{rg}")


def generate(c, seed, smoke=False):
    p = Plan(seed, 3 if smoke else 30)
    simulation(c, p)
    return p


def save(p, path, cca, case):
    with (path / "network.tsv").open("w") as out:
        print(
            len(p.nodes),
            p.duration,
            p.seed,
            cca,
            0,
            file=out,
        )
        for kind, rows in (("link", p.links), ("flow", p.traffic)):
            for row in rows:
                print(kind, *row, sep="\t", file=out)
    with (path / "membership.csv").open("w") as out:
        w = csv.writer(out)
        w.writerow(("port", "left", "right", "target_mbps", "start_s", "stop_s"))
        w.writerows(p.members)
    (path / "topology.json").write_text(
        json.dumps(dict(nodes=p.nodes, groups=p.groups), indent=2)
    )


def main():
    cases = catalog()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "validate", "run", "smoke"))
    parser.add_argument("case", nargs="?", choices=cases)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument(
        "--cca", choices=("TcpCubic", "TcpNewReno", "TcpBbr"), default="TcpCubic"
    )
    args = parser.parse_args()
    if args.action == "list":
        print("\n".join(cases))
        return
    if args.seed < 1:
        parser.error("seed must be positive")
    if args.action in ("run", "smoke") and not args.case:
        parser.error("select one scenario to run")
    for name in ([args.case] if args.case else cases):
        plan = generate(cases[name], args.seed, args.action == "smoke")
        if args.action == "validate":
            path = BASE / "configs" / name / f"s{args.seed}-{args.cca}"
            path.mkdir(exist_ok=True, parents=True)
            save(plan, path, args.cca, cases[name])
            continue
        binary = BASE / "build/network"
        if (
            not binary.exists()
            or binary.stat().st_mtime < (BASE / "network.cc").stat().st_mtime
        ):
            subprocess.run(["bash", BASE / "build.sh"], check=True)
        (BASE / "runs").mkdir(exist_ok=True)
        path = Path(
            tempfile.mkdtemp(
                prefix=f"{name}-{args.action}-s{args.seed}-", dir=BASE / "runs"
            )
        )
        save(plan, path, args.cca, cases[name])
        subprocess.run([binary, path], check=True)
        print(path)
    if args.action == "validate":
        print("Generated and checked", 1 if args.case else len(cases), "scenario plans")


if __name__ == "__main__":
    main()
