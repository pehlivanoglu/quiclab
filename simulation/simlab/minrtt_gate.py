#!/usr/bin/env python3
"""Before / after gate of the min-RTT look-ahead fix in scripts/grouping_adapter.py (user decision 2026-11-19, fix
approved 2026-11-20). Read-only on every run folder (testbed folders checked by size + mtime before and after).

    nice -n 19 .venv/bin/python3 simulation/simlab/minrtt_gate.py one <adapter .py> <out.jsonl>   # one variant
    nice -n 19 .venv/bin/python3 simulation/simlab/minrtt_gate.py compare <old.jsonl> <new.jsonl> <out.md>

Targets: the 44 B2 reference runs (stageB2-streams, matched + spec), their 22 K1 testbed counterparts, the corrected
300-client run (scale300/...-fast, ECG config from plan-n300). Per target, through the path the B2 / stage C tables use
(stageb_compare.sets_scores -> r1 T100 -> grouping_adapter.build, source v2-owd):
  onsets   flow, t_arrival, t_onset and the min RTT in effect for that onset (the last meta record of its flow before
           it, as Engine.on_meta applies them); aligned onset = t_onset - mrtt / 2 (Config align_mode half_mrtt)
  sets     the SETS k = 2 / 3 scores (the grouping-score table values)
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
sys.path.insert(0, str(HERE))
import paths  # noqa: E402  (quiclab first, else the external disk; user 2026-11-21)
B2 = paths.resolve(QUICLAB / "simulation" / "runs" / "stageB2-streams")
R300 = paths.resolve(QUICLAB / "simulation" / "runs" / "scale300" / "sim-Cs-G1-sburst-n300-pfifo-r1-fast")
P300 = paths.resolve(QUICLAB / "simulation" / "runs" / "scale300" / "plan-n300")


def targets() -> list[tuple[str, Path, Path]]:
    out, tbs = [], {}
    for ack in ("matched", "spec"):
        for rd in sorted((B2 / f"streams-{ack}").iterdir()):
            tb = Path(json.loads((rd / "sim" / "meta.json").read_text())["testbed_run"])
            out.append((f"sim/{ack}/{rd.name}", rd, tb))
            tbs[tb.name] = tb
    out += [(f"testbed/{n}", tb, tb) for n, tb in sorted(tbs.items())]
    out.append(("sim/300/" + R300.name, R300, P300))
    return out


def snapshot(p: Path) -> dict:
    return {str(f.relative_to(p)): (f.stat().st_size, f.stat().st_mtime_ns) for f in p.rglob("*") if f.is_file()}


def one(adapter: Path, dest: Path) -> None:
    sys.path.insert(0, str(QUICLAB / "scripts"))
    import stageb_compare  # noqa: F401  (patches the tick cache, sets sys.path)
    assert "grouping_adapter" not in sys.modules, "grouping_adapter imported before the swap"
    spec = importlib.util.spec_from_file_location("grouping_adapter", adapter)
    ga = importlib.util.module_from_spec(spec)
    sys.modules["grouping_adapter"] = ga
    spec.loader.exec_module(ga)
    seen = {}
    orig = ga.build

    def build(*a, **k):
        records, truth, onsets = orig(*a, **k)
        cur, rows = {}, []
        for kind, t, o in records:
            if kind == "meta":
                cur[o.flow] = o.mrtt
            elif kind == "onset":
                rows.append([o.flow, round(o.t_arrival, 6), round(o.t_onset, 6), cur.get(o.flow)])
        seen["onsets"] = rows
        return records, truth, onsets
    ga.build = build
    done = {json.loads(ln)["name"] for ln in dest.read_text().splitlines()} if dest.exists() else set()
    with dest.open("a") as fh:
        for name, rd, cfg_from in targets():
            if name in done:
                continue
            before = snapshot(rd) if name.startswith("testbed/") else None
            seen.clear()
            try:
                sets = stageb_compare.sets_scores(rd, cfg_from)
                row = {"name": name, "sets": sets, "onsets": seen.get("onsets")}
            except Exception as e:  # noqa: BLE001
                row = {"name": name, "error": repr(e)}
            if before is not None:
                row["testbed_unchanged"] = snapshot(rd) == before
            fh.write(json.dumps(row, default=float) + "\n")
            fh.flush()
            print(name, "error" if "error" in row else f"{len(row['onsets'] or [])} onsets", flush=True)


def flat(x, pre=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from flat(v, f"{pre}.{k}" if pre else str(k))
    else:
        yield pre, x


def compare(old: Path, new: Path, out: Path) -> None:
    O = {r["name"]: r for r in map(json.loads, old.read_text().splitlines())}
    N = {r["name"]: r for r in map(json.loads, new.read_text().splitlines())}
    lines = ["| target | onsets | min RTT changed (onsets) | max |delta min RTT| ms | max |delta aligned onset| ms | SETS values changed | testbed folder unchanged |",
             "|---|---|---|---|---|---|---|"]
    tot = {"targets": 0, "onsets": 0, "mrtt_changed": 0, "sets_changed": 0, "errors": 0}
    changes = []
    for name in O:
        o, n = O[name], N.get(name, {"error": "missing"})
        tot["targets"] += 1
        if "error" in o or "error" in n:
            tot["errors"] += 1
            lines.append(f"| {name} | error | {o.get('error', '')[:60]} / {n.get('error', '')[:60]} | | | | |")
            continue
        oo, nn = o["onsets"], n["onsets"]
        same_onsets = [x[:3] for x in oo] == [x[:3] for x in nn]
        dm = [abs(a[3] - b[3]) * 1e3 for a, b in zip(oo, nn)] if same_onsets else []
        ch = sum(v > 1e-9 for v in dm)
        nf = dict(flat(n["sets"]))
        same = lambda a, b: a == b or (isinstance(a, float) and isinstance(b, float) and a != a and b != b)  # noqa: E731
        sv = [(k, a, nf.get(k)) for k, a in flat(o["sets"]) if not same(a, nf.get(k))]
        changes += [(name, k, a, b) for k, a, b in sv]
        tot["onsets"] += len(oo)
        tot["mrtt_changed"] += ch
        tot["sets_changed"] += bool(sv)
        lines.append(f"| {name} | {len(oo)}{'' if same_onsets else ' (onset list differs!)'} | {ch} | "
                     f"{max(dm, default=0):.3f} | {max(dm, default=0) / 2:.3f} | {len(sv)} | {n.get('testbed_unchanged', '-')} |")
    head = [f"# Min-RTT fix gate: {tot}", ""]
    tail = ["", "## Every changed SETS value", "", "| target | key | before | after |", "|---|---|---|---|"]
    tail += [f"| {a} | {k} | {b} | {c} |" for a, k, b, c in changes] or ["| none | | | |"]
    out.write_text("\n".join(head + lines + tail) + "\n")
    print(json.dumps(tot))


if __name__ == "__main__":
    if sys.argv[1] == "one":
        one(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        compare(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
