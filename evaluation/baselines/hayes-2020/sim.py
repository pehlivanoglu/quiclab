"""Hayes et al. 2020, Section VI-B (NS-2 simulation, Figs. 3-8), in the project's QUIC simulation via papersim.

    .venv/bin/python evaluation/baselines/hayes-2020/sim.py list
    .venv/bin/python evaluation/baselines/hayes-2020/sim.py prepare [CASE ...] [--seed N]     # plan folders, no simulation
    .venv/bin/python evaluation/baselines/hayes-2020/sim.py commands [CASE ...] [--seed N]    # one papersim run per line

Fig. 3: four test sources; links A {1,2}, D {3,4}, then B {1,3}, E {2,4}, then C {2,3}, F {1,4}, then G {1,2,3,4};
flow paths 1: A B F G, 2: A E C G, 3: D B C G, 4: D E F G (forced paths). Every source is its own video server.
Table III: link rates A-F 110 Mb/s when not a bottleneck, 30-50 Mb/s as a bottleneck (G 220 / 75), links to the Tmix
generators 100 Mb/s, all other links 110 Mb/s; link delays N(6 ms, 2 ms) drawn per run; bottleneck buffers uniform
133-266 packets (G 200), drop-tail; test sources 1, 2 at 1.6 Mb/s and 3, 4 at 0.8 Mb/s.
Background: Tmix TCP NewReno (paper) from the paper's traces, ~25 Mb/s average per Tmix source; one source per test
source, on the test source's path up to G (so A carries 2 x 25, G 4 x 25 Mb/s against 30-50 / 75 Mb/s bottlenecks) and
leaving after G (the 110 Mb/s sink link would otherwise carry all of it: an unplanned bottleneck); acceptors on the
source side so the responses (89 % of the trace bytes) flow towards the sink.
Bottlenecks: capacity reductions. The schedule is read from Fig. 4 (one run, 1050 s): A, B, C, D, E, F, G one at a time
for 80 s each from t = 50 s with 20 s gaps, then A+D, B+E, C+F together.
Sweeps: lag LD in {0,10,20,50,100,200,500,1000} ms after the bottlenecks (flows of sources 1-4 get 0, LD/3, 2LD/3, LD;
Fig. 6), 4..24 test flows (Fig. 7; equal numbers per source, Tmix reduced by the added test load), 2..10 parallel
instances of the whole setup (Fig. 8; same schedule, own traffic). The paper repeats each setting 50 times.
Measured flows: QuicLab video (system defaults), CCA chosen at run time (the paper's test flows are UDP without CC).
"""
import argparse
import gzip
import random
import shlex
import shutil
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[2]
sys.path.insert(0, str(HERE))
import tmix  # noqa: E402

PREFIX = "Hayes-2020-sim-"
DURATION_S = 1050
LINKS = "ABCDEFG"
PATHS = {1: "ABFG", 2: "AECG", 3: "DBCG", 4: "DEFG"}          # Fig. 3 memberships, in path order
STAGES = ("AD", "BE", "CF", "G")
SRC_KBPS = {1: 1600, 2: 1600, 3: 800, 4: 800}                  # 400 / 200 pps (Table III)
NOT_BN, BN = 110.0, (30.0, 50.0)
G_NOT_BN, G_BN = 220.0, 75.0
BG_MBPS, OTHER_MBPS = 100.0, 110.0
DELAY_MU, DELAY_SIGMA = 6.0, 2.0
BUF = (133, 266)
G_BUF = 200
TMIX_MBPS = 25.0
EPISODES = [("A", 50), ("B", 150), ("C", 250), ("D", 350), ("E", 450), ("F", 550), ("G", 650),
            ("AD", 750), ("BE", 850), ("CF", 950)]                # start s; each lasts EPISODE_S (last to the end)
EPISODE_S = 80
LAGS = (0, 10, 20, 50, 100, 200, 500, 1000)
FLOWS = (4, 8, 12, 16, 20, 24)
PARALLEL = (2, 4, 6, 8, 10)


def catalog() -> dict:
    c = {f"lag-{ld}ms": dict(lag=ld, flows=4, parallel=1) for ld in LAGS}
    c.update({f"flows-{n}": dict(lag=0, flows=n, parallel=1) for n in FLOWS if n != 4})
    c.update({f"parallel-{p}": dict(lag=0, flows=4, parallel=p) for p in PARALLEL})
    return {PREFIX + k: v for k, v in c.items()}


def plan(case: dict, seed: int, folder: Path, duration: float = DURATION_S) -> dict:
    rng = random.Random(seed)
    phase_rng = random.Random(f"{seed}/phase")
    delay = lambda: round(max(0.5, rng.gauss(DELAY_MU, DELAY_SIGMA)), 3)  # noqa: E731
    per_src = case["flows"] // 4
    pubs, subs, routers, links, cond, queues, events = {}, {}, {}, [], [], {}, []
    senders, receivers, routes, tmixes, members = [], [], {}, [], {}
    pool = tmix.pools_for(seed)
    shutil.rmtree(folder / "tmix", ignore_errors=True)   # files of an earlier plan in this folder
    (folder / "tmix").mkdir(parents=True)

    def link(a, b, mbps, d=None, fwd_mbps=None):
        links.append({"from": a, "to": b})
        d = delay() if d is None else d
        cond.append({"from": a, "to": b, "forward": {"bandwidth_mbps": fwd_mbps or mbps, "delay_ms": d},
                     "reverse": {"bandwidth_mbps": mbps, "delay_ms": d}})

    for k in range(1, case["parallel"] + 1):
        n = lambda x: f"k{k}{x}"  # noqa: E731
        for x in LINKS:
            routers[n(x + "0")] = routers[n(x + "1")] = None
            g = x == "G"
            link(n(x + "0"), n(x + "1"), G_NOT_BN if g else NOT_BN)
            queues.setdefault(n(x + "0"), {"egress": {}})["egress"][n(x + "1")] = {
                "aqm": "pfifo", "queue_limit_packets": G_BUF if g else rng.randint(*BUF)}
        for s1, s2 in zip(STAGES, STAGES[1:]):
            for a in s1:
                for b in s2:
                    link(n(a + "1"), n(b + "0"), OTHER_MBPS)
        sink = n("sink")
        routers[sink] = None
        link(n("G1"), sink, OTHER_MBPS)
        # bottleneck rates of this run (Table III: 30-50 Mb/s; G 75)
        bn = {x: G_BN if x == "G" else round(rng.uniform(*BN), 3) for x in LINKS}
        for x0 in LINKS:
            x = n(x0)
            for name, start in EPISODES:
                if x0 in name:
                    stop = min(duration, start + EPISODE_S) if (name, start) != EPISODES[-1] else duration
                    if start >= duration:
                        continue
                    events.append({"at_s": start, "type": "link", "from": x + "0", "to": x + "1",
                                   "bandwidth_mbps": bn[x0]})
                    if stop < duration:
                        events.append({"at_s": stop, "type": "link", "from": x + "0", "to": x + "1",
                                       "bandwidth_mbps": G_NOT_BN if x0 == "G" else NOT_BN})
        # test sources
        load = {x: 0.0 for x in LINKS}
        for src, letters in PATHS.items():
            pub = n(f"src{src}")
            pubs[pub] = {"seed": seed * 100 + k * 10 + src, "ladder_kbps": [SRC_KBPS[src]]}
            first = n(letters[0] + "0")
            link(pub, first, OTHER_MBPS)
            route = [pub] + [n(x + e) for x in letters for e in "01"] + [sink]
            for j in range(per_src):
                sid = n(f"c{src}-{j + 1}")
                lag = case["lag"] * (src - 1) / 3
                link(sink, sid, OTHER_MBPS, d=round(delay() + lag, 3))
                subs[sid] = {"connects_to": pub, "rate_kbps": SRC_KBPS[src],
                             "phase_ms": phase_rng.randrange(0, 1000, 10), "path": route + [sid]}
                for x in letters:
                    members.setdefault(n(x), []).append(sid)
                    load[x] += SRC_KBPS[src] / 1000
        # Tmix: one generator pair per test source, entering where the source enters and following the source's
        # path to the sink side ("bottlenecks are instantiated by reducing the capacity of the nominated link,
        # depending on the traffic sources traversing that link"). Acceptors (servers) on the source side, so the
        # responses (89 % of the trace bytes) flow towards the sink like the test flows. Rate 25 Mb/s per source,
        # lowered by the test load added over the 4-flow setup (Fig. 7: similar offered load).
        for src, letters in PATHS.items():
            acc, ini = n(f"tmx{src}-a"), n(f"tmx{src}-i")
            senders += [acc]
            receivers += [ini]
            link(acc, n(letters[0] + "0"), BG_MBPS)
            link(n("G1"), ini, BG_MBPS)     # Tmix leaves after G: the sink link carries only the test flows
            path = [acc] + [n(x + e) for x in letters for e in "01"] + [ini]
            routes[f"tmx{src}"] = {"path": path}
            rate = TMIX_MBPS - (per_src - 1) * SRC_KBPS[src] / 1000
            if rate <= 0:
                raise ValueError(f"source {src}: test load leaves no Tmix load")
            f = folder / "tmix" / f"{n(f'tmx{src}')}.cv.gz"
            with gzip.open(f, "wt", compresslevel=6) as g:
                g.write("".join(pool.sample(rate, duration)))
            tmixes.append({"id": n(f"tmx{src}"), "init": ini, "acc": acc, "port": 6000 + src, "cc": "TcpNewReno",
                           "file": f"tmix/{f.name}", "path": path, "mbps": round(rate, 3)})
    topo = {"publishers": pubs, "subscribers": subs,
            "routers": {r: {"queue_metrics": {"enabled": True, "interval_ms": 25, "queue_interval_ms": 5}}
                        for r in routers},
            "links": links,
            "traffic": {"senders": [{"id": s} for s in senders], "receivers": [{"id": r} for r in receivers],
                        "routes": routes}}
    scen = {"duration_s": duration, "links": cond, "routers": queues,
            "events": sorted(events, key=lambda e: e["at_s"])}
    episodes = [{"links": list(name), "start_s": s, "end_s": min(duration, s + EPISODE_S) if (name, s) != EPISODES[-1]
                 else duration} for name, s in EPISODES if s < duration]
    return {"topology": topo, "scenario": scen, "papersim": {"tmix": tmixes},
            "membership": {"links": members, "episodes": episodes, "case": case, "seed": seed,
                           "tmix_traces": pool.used}}


SMOKE_S = 150   # smoke: covers the first episode (A, 50-130 s)


def folder_of(name: str, seed: int, smoke: bool = False) -> Path:
    return HERE / "configs" / "sim" / (name + ("-smoke" if smoke else "")) / f"s{seed}"


def prepare(name: str, seed: int, smoke: bool = False) -> Path:
    folder = folder_of(name, seed, smoke)
    folder.mkdir(parents=True, exist_ok=True)
    files = plan(catalog()[name], seed, folder, SMOKE_S if smoke else DURATION_S)
    for key, data in files.items():
        (folder / f"{key}.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    # what the simulator's plan.py reads besides the configs: v3-plan.json (no traced egress: --trace none) and
    # events.csv (the testbed's event log; plan.py replaces the applied times by the plan times)
    (folder / "v3-plan.json").write_text('{"egress": {}}\n')
    rows = ["event,at_s,applied_s,applied_mono_ns,applied_unix_ns,target,detail,label,status,error",
            f"epoch,0,,,,,duration_s={files['scenario']['duration_s']:g} stream_start_unix_us=0,,applied,"]
    for e in files["scenario"]["events"]:
        rows.append(f"link,{e['at_s']:g},,,,{e['from']}->{e['to']},bandwidth_mbps={e['bandwidth_mbps']:g},,applied,")
    rows += [f"end,{files['scenario']['duration_s']:g},,,,,,,applied,", "teardown,,,,,,,,applied,"]
    (folder / "events.csv").write_text("\n".join(rows) + "\n")
    sys.path.insert(0, str(HERE.parent / "papersim"))
    import simrun  # validates through the simulator's plan builder (raises on anything it cannot model)
    build, _ = simrun.paper_build()
    lines = simrun.with_tcp_bg(build)(folder, folder / "_unused", seed, ack="matched", trace="none")
    kinds = {}
    for ln in lines:
        kinds[ln.split()[0]] = kinds.get(ln.split()[0], 0) + 1
    (folder / "plan-check.txt").write_text(" ".join(f"{k}={v}" for k, v in sorted(kinds.items())) + "\n")
    return folder


def run_dir(name: str, seed: int, cc: str, smoke: bool = False) -> Path:
    return QUICLAB / ".sim-runs" / "hayes-2020" / f"{name}{'-smoke' if smoke else ''}-s{seed}-{cc}"


def command(name: str, seed: int, cc: str, smoke: bool = False) -> str:
    run = run_dir(name, seed, cc, smoke)
    return " ".join(shlex.quote(str(x)) for x in (
        "nice", "-n", "19", QUICLAB / ".venv" / "bin" / "python3", HERE.parent / "papersim" / "simrun.py",
        folder_of(name, seed, smoke), run, "--seed", seed, "--cc", cc, "--qack", "matched", "--trace", "none",
        "--no-health"))


def check(run: Path) -> None:
    """After a run: frames per client, Tmix connections, and queue of every bottleneck link inside / outside its
    episodes (median packets, share of samples with a queue >= 10 packets)."""
    import csv
    import statistics
    if not (run / "sim" / "meta.json").exists():
        print(run.name, "not finished")
        return
    m = yaml.safe_load((Path((run / "sim" / "source.txt").read_text().split("testbed_run=")[1].split()[0]) /
                        "membership.yaml").read_text())
    for f in sorted((run / "clients").glob("*-frames.csv")):
        print(f"  {f.name[:-11]}: {sum(1 for _ in f.open()) - 1} frames")
    for f in sorted((run / "traffic").glob("*-tmix.csv")):
        r = next(csv.DictReader(f.open()))
        print(f"  {f.name[:-9]}: started {r['started']} completed {r['completed']} "
              f"fwd {int(r['bytes_acc_to_init']) / 1e6:.0f} MB")
    iface = {}
    for ln in (run / "sim" / "plan.txt").read_text().splitlines():
        if ln.startswith("monitor "):
            kv = dict(w.split("=", 1) for w in ln.split()[1:])
            iface[(kv["node"], kv["peer"])] = kv["iface"]
    for link in sorted(m["links"]):
        f = run / "router-metrics" / (link + "0") / f"{iface.get((link + '0', link + '1'), '?')}-queue.csv"
        if not f.exists():
            print(f"  {link}: no queue samples ({f.name})")
            continue
        eps = [(e["start_s"], e["end_s"]) for e in m["episodes"] if link[-1] in e["links"]]
        rows = list(csv.DictReader(f.open()))
        t0 = int(rows[0]["timestamp_mono_ns"])
        inside, outside = [], []
        for r in rows:
            t = (int(r["timestamp_mono_ns"]) - t0) / 1e9
            (inside if any(a <= t < b for a, b in eps) else outside).append(int(r["queue_packets"]))
        fmt = lambda q: f"median {statistics.median(q):.0f} pkt, >=10 pkt {sum(x >= 10 for x in q) / len(q):.0%}" if q else "-"  # noqa: E731
        print(f"  {link}: in episodes {fmt(inside)} | outside {fmt(outside)}")


def main() -> None:
    cases = catalog()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=("list", "prepare", "commands", "check"))
    ap.add_argument("--smoke", action="store_true", help=f"{SMOKE_S} s plans (first episode only)")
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
            f = prepare(name, a.seed, a.smoke)
            print(name, (f / "plan-check.txt").read_text().strip())
        elif a.action == "check":
            check(run_dir(name, a.seed, a.cc, a.smoke))
        elif (folder_of(name, a.seed, a.smoke) / "plan-check.txt").exists():
            print(command(name, a.seed, a.cc, a.smoke))


if __name__ == "__main__":
    main()
