#!/usr/bin/env python3
"""NPR-A, NPR-B and SETS on a simulation run's stored events (user 2026-11-22, item 4; approved in advance).
Read-only: sim/events-E1-0.5.json (plain or .zst), topology.yaml, v3-plan.json of the run.

    sim_groups.py run <run dir> npr-b|npr-a|sets   -> sim-groups/<run>-<reader>.jsonl (one line per event: CPU s,
                                                    number of groups, the groups themselves)
    sim_groups.py report <run dir>                 -> sim-groups/<run>.md

Limit: 1 hour of CPU per reader and run; the reader stops at the first event after the limit and the curve up to there
is kept. Truth: the plan's leaf egresses (r1.topo_sets: level "leaf"); clients = the topology's subscribers without
sub-ctrl, sorted (as the frozen NPR builder). Readers as synth_groups.py (incremental NPR-B = frozen NPR-B output;
frozen NPR-A m0.20 f0.05; frozen SETS rule on these E1-0.5 events, k = 2), alpha 0.05, one read per event.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import npr_b_incr as I  # noqa: E402  (frozen copies first)
import candidates  # noqa: E402
import npr_var  # noqa: E402
import step12  # noqa: E402

NPRD = HERE.parent
ROOT = NPRD.parents[1]
sys.path += [str(NPRD / "a4-diag"), str(ROOT / "reports" / "scope-2026-11-20"),
             str(ROOT / "reports" / "sets-low-threshold-2026-11-16"), str(ROOT / "scripts"), str(ROOT)]
OUT = HERE / "sim-groups"
LIMIT_S = 3600.0


def read_json(p):
    p = Path(p)
    if p.exists():
        return json.loads(p.read_text())
    z = p.with_name(p.name + ".zst")
    return json.loads(subprocess.run(["zstd", "-dc", str(z)], capture_output=True, check=True).stdout)


def setup(rd):
    import yaml
    topo = yaml.safe_load(read_text(rd / "topology.yaml"))
    clients = sorted(s for s in topo["subscribers"] if s != "sub-ctrl")
    events = read_json(rd / "sim" / "events-E1-0.5.json")
    plan = json.loads(read_text(rd / "v3-plan.json"))
    import r1
    leaves = {n: set(c) for n, (lv, c) in r1.topo_sets(plan).items() if lv == "leaf" and len(c) >= 1}
    return clients, events, leaves


def read_text(p):
    p = Path(p)
    if p.exists():
        return p.read_text()
    return subprocess.run(["zstd", "-dc", str(p.with_name(p.name + ".zst"))], capture_output=True, check=True).stdout.decode()


def run(rd, which):
    rd = Path(rd)
    clients, events, leaves = setup(rd)
    OUT.mkdir(exist_ok=True)
    out = OUT / f"{rd.name}-{which}.jsonl"
    with out.open("w") as fh:
        if which == "sets":
            t = time.process_time()
            G = candidates.run("SETS@E1-0.5", events, clients)
            cpu = time.process_time() - t
            for i, g in enumerate(G, 1):
                fh.write(json.dumps({"event": i, "groups": len(g), "members": [sorted(x) for x in g],
                                     "cpu_total_s": cpu if i == len(G) else None}) + "\n")
            return
        rdr = I.ReaderBIncr(clients) if which == "npr-b" else npr_var.make("A-m0.20-f0.05", clients)
        tot = 0.0
        for i, e in enumerate(events, 1):
            t = time.process_time()
            rdr.add(step12.matrix_col(e, clients))
            g = rdr.read((0.05,))["groups"][0.05]
            cpu = time.process_time() - t
            tot += cpu
            fh.write(json.dumps({"event": i, "cpu_s": cpu, "groups": len(g), "members": [sorted(x) for x in g]}) + "\n")
            fh.flush()
            if tot > LIMIT_S:
                fh.write(json.dumps({"stopped_at_limit": i, "cpu_total_s": tot}) + "\n")
                break


def report(rd):
    import diag
    import factor_report as F
    import numpy as np
    rd = Path(rd)
    clients, events, leaves = setup(rd)
    L = [f"# {rd.name}: NPR-A, NPR-B, SETS on the stored E1-0.5 events (2026-11-22)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n",
         f"Clients {len(clients)}; true leaves {len(leaves)} (sizes {sorted((len(v) for v in leaves.values()), reverse=True)}); "
         f"events {len(events)}.\n",
         "| reader | events read | groups at the last event | pair precision | pair recall | leaf F1 | fragments per true leaf "
         "(sizes, largest first; 'none' = in no group) | CPU per event p50 / max s; total s | stopped at the 1 h limit |",
         "|---" * 9 + "|"]
    for which in ("npr-a", "npr-b", "sets"):
        f = OUT / f"{rd.name}-{which}.jsonl"
        if not f.exists():
            L.append(f"| {which} | not run | | | | | | | |")
            continue
        R = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
        stop = next((r for r in R if "stopped_at_limit" in r), None)
        R = [r for r in R if "event" in r]
        last = R[-1]
        G = [frozenset(x) for x in last["members"]]
        P, _, small, _ = diag.pair_loop(clients, leaves, G, set())
        prec = P[0] / (P[0] + P[1]) if P[0] + P[1] else float("nan")
        rec = P[0] / (P[0] + P[2]) if P[0] + P[2] else float("nan")
        lf1 = F.leaf_f1_groups(G, leaves) if leaves else None
        frag = []
        for n, mem in sorted(leaves.items(), key=lambda z: -len(z[1])):
            parts = {}
            for c in mem:
                parts.setdefault(small.get(c, ("none",)), []).append(c)
            sz = sorted((len(v) for k, v in parts.items() if k != ("none",)), reverse=True)
            frag.append(f"{n} ({len(mem)}): {sz[:10]}{' ...' if len(sz) > 10 else ''} none {len(parts.get(('none',), []))}")
        cpu = [r["cpu_s"] for r in R if r.get("cpu_s") is not None]
        tot = sum(cpu) if cpu else (last.get("cpu_total_s") or 0)
        L.append(f"| {which} | {len(R)} | {last['groups']} | {prec:.3f} | {rec:.3f} | "
                 f"{'-' if lf1 is None else f'{lf1:.3f}'} | {'; '.join(frag)} | "
                 + (f"{np.median(cpu):.2f} / {max(cpu):.1f}; {tot:.0f}" if cpu else f"- ; {tot:.0f}") +
                 f" | {'yes, at event ' + str(stop['stopped_at_limit']) if stop else 'no'} |")
    L.append("")
    L.append("Number of groups after each event: the jsonl files in sim-groups/ (field 'groups').\n")
    (OUT / f"{rd.name}.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["run"]:
        run(a[1], a[2])
    elif a[:1] == ["report"]:
        report(a[1])
    else:
        print(__doc__)
