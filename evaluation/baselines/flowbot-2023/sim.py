"""FlowBot-2023 simulation test sets (Table V) in the project's QUIC simulation via ../papersim.

    .venv/bin/python evaluation/baselines/flowbot-2023/sim.py list
    .venv/bin/python evaluation/baselines/flowbot-2023/sim.py prepare [CASE ...] [--seed N]     # plan folders, no simulation
    .venv/bin/python evaluation/baselines/flowbot-2023/sim.py commands [CASE ...] [--seed N]    # one papersim run per line
    .venv/bin/python evaluation/baselines/flowbot-2023/sim.py check CASE [--seed N]             # after a run

Plans come from scenarios.py (extended dumbbell, Table V settings) through the Mininet export in its simulation form.
Every left leaf (sender) is its own video server. Measured flows: QuicLab video (system defaults), one per user,
joining in the first and leaving in the last 3 s; CC chosen at run time (paper: TCP, CCA not stated -> the system's
BBRv1). Cross traffic: PPBP on each bottleneck, every burst one TCP connection at 10 Mb/s (paper: "each burst is a TCP
flow with constant bitrate r"); burst CCA not stated, TCP NewReno assumed (stock ns-3 default of the authors' ns-3.27).
"""
import argparse
import csv
import json
import shlex
import statistics
import sys
from collections import deque
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[2]
sys.path.insert(0, str(HERE))
from mininet import export  # noqa: E402
from scenarios import catalog, generate  # noqa: E402

sys.path.insert(0, str(HERE.parent / "papersim"))
import simrun  # noqa: E402  (simulator's plan builder with the papersim edits)

from quiclab.config.scenario import load_scenario  # noqa: E402
from quiclab.config.schema import load_topology  # noqa: E402

BURST_CC, BURST_MSS = "TcpNewReno", 1448
THRESHOLD_PKT = 50          # the paper's significant-bottleneck threshold (Section IV-F)
EVENT_FIELDS = ("event", "at_s", "applied_s", "applied_mono_ns", "applied_unix_ns", "target", "detail", "label",
                "status", "error")


class Refused(Exception):
    pass


def check_routes(topo) -> None:
    """Every subscriber and background route must be the unique shortest path (ns-3 nix-vector breaks ties)."""
    adj = {}
    for link in topo.links:
        adj.setdefault(link.from_, set()).add(link.to)
        adj.setdefault(link.to, set()).add(link.from_)

    def bfs(src):
        dist, count = {src: 0}, {src: 1}
        todo = deque([src])
        while todo:
            n = todo.popleft()
            for m in adj[n]:
                if m not in dist:
                    dist[m], count[m] = dist[n] + 1, count[n]
                    todo.append(m)
                elif dist[m] == dist[n] + 1:
                    count[m] += count[n]
        return dist, count

    cache = {}
    pairs = [(s.connects_to, sid, None) for sid, s in topo.subscribers.items()]
    if topo.traffic is not None:
        pairs += [(r.path[0], r.path[-1], len(r.path) - 1) for r in topo.traffic.routes.values()]
    for a, b, hops in pairs:
        dist, count = cache.setdefault(a, bfs(a))
        if count.get(b) != 1 or (hops is not None and dist[b] != hops):
            raise Refused(f"route {a} -> {b} is not a unique shortest path")


def events_csv(folder: Path, scen) -> None:
    rows = [dict(event="epoch", at_s="0", detail=f"duration_s={scen.duration_s:g} stream_start_unix_us=0")]
    for e in scen.events:
        if e.type == "ppbp":
            rows.append(dict(event="ppbp", at_s=f"{e.at_s:g}", target=e.id,
                             detail=f"mean_mbps={e.mean_mbps:g} burst_mbps={e.burst_mbps:g} "
                                    f"mean_burst_s={e.mean_burst_s:g} hurst={e.hurst:g} seed={e.seed}"))
        elif e.type in ("join", "leave"):
            rows.append(dict(event=e.type, at_s=f"{e.at_s:g}", target=e.subscriber,
                             detail=f"id={e.subscriber}" if e.type == "join" else "terminated"))
        else:
            raise Refused(f"no events.csv row for event type {e.type}")
    rows += [dict(event="end", at_s=f"{scen.duration_s:g}"), dict(event="teardown")]
    with (folder / "events.csv").open("w", newline="") as out:
        w = csv.DictWriter(out, fieldnames=EVENT_FIELDS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "applied" if k == "status" else "") for k in EVENT_FIELDS})


def folder_of(name: str, seed: int) -> Path:
    return HERE / "configs" / "sim" / name / f"s{seed}"


def prepare(name: str, seed: int) -> dict:
    plan = generate(catalog()[name], seed)
    folder = folder_of(name, seed)
    folder.mkdir(parents=True, exist_ok=True)
    export(plan, folder, "bbr", sim=True)       # cc_algo is the Mininet field; papersim takes --cc at run time
    topo = load_topology(folder / "topology.yaml")
    scen = load_scenario(folder / "scenario.yaml", topo)
    check_routes(topo)
    events_csv(folder, scen)
    (folder / "v3-plan.json").write_text('{"egress": {}}\n')        # --trace none: no traced egress
    ppbp = [e.id for e in scen.events if e.type == "ppbp"]
    (folder / "papersim.yaml").write_text(yaml.safe_dump(
        {"tcp_bg": {i: {"cc": BURST_CC, "mss": BURST_MSS} for i in ppbp}}, sort_keys=False))
    with (folder / "membership.csv").open("w") as out:
        out.write("subscriber,left,right,rate_mbps\n")
        for port, left, right, rate, *_ in plan.members:
            out.write(f"s{port},{left},{right},{rate:g}\n")
    (folder / "groups.json").write_text(json.dumps(plan.groups, indent=1) + "\n")
    (folder / "flows.json").write_text(json.dumps({"nominal": catalog()[name].flows, "actual": len(plan.members)}) + "\n")
    build, _ = simrun.paper_build()
    lines = simrun.with_tcp_bg(build)(folder, folder / "_unused", seed, ack="matched", trace="none")
    kinds = {}
    for ln in lines:
        kinds[ln.split()[0]] = kinds.get(ln.split()[0], 0) + 1
    (folder / "plan-check.txt").write_text(" ".join(f"{k}={v}" for k, v in sorted(kinds.items())) + "\n")
    return kinds


def run_dir(name: str, seed: int, cc: str) -> Path:
    return QUICLAB / ".sim-runs" / "flowbot-2023" / f"{name}-s{seed}-{cc}"


def command(name: str, seed: int, cc: str) -> str:
    return " ".join(shlex.quote(str(x)) for x in (
        "nice", "-n", "19", QUICLAB / ".venv" / "bin" / "python3", HERE.parent / "papersim" / "simrun.py",
        folder_of(name, seed), run_dir(name, seed, cc), "--seed", seed, "--cc", cc, "--qack", "matched",
        "--trace", "none", "--no-health"))


def check(run: Path) -> None:
    """Frames per client (min / median), TCP burst bytes, and per bottleneck the share of 5 ms samples with a queue of
    at least 50 packets (the paper's label threshold) during the middle 24 s."""
    if not (run / "sim" / "meta.json").exists():
        print(run.name, "not finished")
        return
    plan_dir = Path((run / "sim" / "source.txt").read_text().split("testbed_run=")[1].split()[0])
    frames = sorted(sum(1 for _ in f.open()) - 1 for f in (run / "clients").glob("*-frames.csv"))
    print(f"  clients {len(frames)}: frames min {frames[0]}, median {frames[len(frames) // 2]}, "
          f"zero {sum(n <= 0 for n in frames)}")
    for f in sorted((run / "traffic").glob("*-tcp.csv")):
        print(f"  {f.name[:-8]}: {int(next(csv.DictReader(f.open()))['received_bytes']) / 1e6:.0f} MB TCP bursts")
    iface = {}
    for ln in (run / "sim" / "plan.txt").read_text().splitlines():
        if ln.startswith("monitor "):
            kv = dict(w.split("=", 1) for w in ln.split()[1:])
            iface[(kv["node"], kv["peer"])] = (kv["iface"], kv["node"])
    queues = yaml.safe_load((plan_dir / "scenario.yaml").read_text())["routers"]
    for node, q in queues.items():
        for peer, spec in q["egress"].items():
            name, router = iface.get((node, peer), ("?", node))
            f = run / "router-metrics" / router / f"{name}-queue.csv"
            if not f.exists():
                print(f"  {node}->{peer}: no queue samples")
                continue
            rows = list(csv.DictReader(f.open()))
            t0 = int(rows[0]["timestamp_mono_ns"])
            qs = [int(r["queue_packets"]) for r in rows if 3 <= (int(r["timestamp_mono_ns"]) - t0) / 1e9 < 27]
            print(f"  {node}->{peer} {spec['aqm']} limit {spec['queue_limit_packets']}: median {statistics.median(qs):.0f} pkt,"
                  f" >= {THRESHOLD_PKT} pkt {sum(x >= THRESHOLD_PKT for x in qs) / len(qs):.0%}")


def main() -> None:
    cases = catalog()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=("list", "prepare", "commands", "check"))
    ap.add_argument("case", nargs="*")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--cc", default="bbr1", help="picoquic CC of the measured flows (default: the system's BBRv1)")
    a = ap.parse_intermixed_args()
    names = a.case or list(cases)
    if bad := [x for x in names if x not in cases]:
        ap.error(f"unknown case(s): {bad}")
    for name in names:
        if a.action == "list":
            print(name)
        elif a.action == "prepare":
            try:
                k = prepare(name, a.seed)
                print(name, f"servers={k.get('videoparams', 0)} clients={k.get('video', 0)} (nominal {cases[name].flows}) "
                      f"bursts={k.get('bg', 0)}")
            except (Refused, simrun.P.Unsupported) as err:
                print(name, "REFUSED", err)
        elif a.action == "check":
            print(name)
            check(run_dir(name, a.seed, a.cc))
        elif (folder_of(name, a.seed) / "plan-check.txt").exists():
            print(command(name, a.seed, a.cc))


if __name__ == "__main__":
    main()
