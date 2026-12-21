#!/usr/bin/env python3
"""Grouping on variant onsets (user go 2026-11-21): item 9 (sym-cap alarms) and item 10 (F: oracle, degraded and
systematically late onsets). POST-HOC what-if rows; the frozen readers, candidates and scoring are reused unchanged
through the factor row builder (factor._worker: frozen NPR builder npr0b, SETS-v1.1 engine, per-read groups).

    gvar.py symcap [--jobs N]    -> gvar/symcap-rows.jsonl   (in-scope validation runs of the factor list)
    gvar.py F [--jobs N]         -> gvar/F-rows.jsonl        (the 54-run min-RTT sample)
    gvar.py one RUN VARIANT      (timing / test)

Min-RTT alignment: sym-cap rows GROUPING_MINRTT=whole-run (reference: factor/rows.jsonl, same alignment); F rows the
adapter's default running minimum (reference: minrtt/causal-rows.jsonl, same 54 runs, same alignment).

How a variant enters: the adapter's v2-owd source calls shadow_v2_frozen.episodes(run, ...) -> {flow: [(alarm start,
end, onset)]}; this process replaces that one function, so the NPR readers and the SETS engine (records and onsets)
see the same variant onsets, aligned by the adapter as usual. Variants:
  sym-cap             shadow_v2_step3 with the one cap line changed (cap = 0.75 G_ref; as reports/detpass-2026-11-21)
  F-oracle            the client's GT-L episodes (GT3 source B, the scorer's truth; step-B rows): alarm start = onset =
                      t_on, end = t_end
  F-noise-S-k         frozen onsets, alarm start and onset both shifted by one N(0, S) draw per onset, S = 50 / 150 /
                      400 ms (user-approved levels)
  F-miss-P-k          each frozen onset dropped with probability P = 0.1 / 0.2 / 0.3
  F-fa-L-k            frozen onsets plus added false onsets, Poisson with L = 0.05 / 0.1 / 0.2 per flow-minute, uniform
                      over [warm-up, end - shut-down]; duration = the flow's median alarm duration (1 s if none) and
                      onset lead = its median (alarm start - onset) (P)
  F-late-D            systematic lateness: the lowest-rendition client of each leaf (ties: every client at the
                      lowest rate) gets every onset, start and end D = 50 / 150 / 400 ms later (deterministic)
  k = draw 1..3; numpy seed [20261121, crc32(run), axis, level index, k] (fixed).
Nothing is written in a run folder (factor's link farm moved outside quiclab: /home/ubuntu/a5-farm-tmp/gvar, deleted
per run once all its variants are done).
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import zlib
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# alignment: sym-cap rows use the whole-run minimum, so the frozen reference is factor/rows.jsonl (whole-run, 2026-11-20);
# F rows use the adapter's default (running minimum), reference minrtt/causal-rows.jsonl. Read by grouping_adapter at import.
if len(sys.argv) > 1 and sys.argv[1] == "symcap":
    os.environ["GROUPING_MINRTT"] = "whole-run"
elif len(sys.argv) > 1 and sys.argv[1] == "F":
    os.environ.pop("GROUPING_MINRTT", None)
import factor  # noqa: E402
import minrtt_effect as M  # noqa: E402

ROOT = HERE.parents[1]
OUT = HERE / "gvar"
FARM = Path("/home/ubuntu/a5-farm-tmp/gvar")
STEPB = ROOT / "reports" / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl"
NOISE, MISS, FA, LATE = (0.05, 0.15, 0.40), (0.1, 0.2, 0.3), (0.05, 0.1, 0.2), (0.05, 0.15, 0.40)
DRAWS = (1, 2, 3)
F_VARIANTS = (["F-oracle"] + [f"F-noise-{x}-{k}" for x in NOISE for k in DRAWS]
              + [f"F-miss-{x}-{k}" for x in MISS for k in DRAWS] + [f"F-fa-{x}-{k}" for x in FA for k in DRAWS]
              + [f"F-late-{x}" for x in LATE])
STATE = {"variant": None, "gtl": {}, "sv": None}


def symcap_module():
    if STATE["sv"] is None:
        import importlib.util
        OLD = "    cap = 2 * g_ref if g_ref else math.inf\n"
        NEW = "    cap = 0.75 * g_ref if g_ref else math.inf   # sym-cap\n"
        src = (ROOT / "scripts" / "shadow_v2_step3.py").read_text()
        assert src.count(OLD) == 1
        spec = importlib.util.spec_from_loader("shadow_v2_symcap", loader=None)
        mod = importlib.util.module_from_spec(spec)
        mod.__file__ = str(ROOT / "scripts" / "shadow_v2_step3.py")
        exec(compile(src.replace(OLD, NEW), "shadow_v2_symcap", "exec"), mod.__dict__)
        STATE["sv"] = mod
    return STATE["sv"]


def rng_for(run, axis, li, k):
    return np.random.default_rng([20261121, zlib.crc32(run.encode()), axis, li, k])


def variant_episodes(real):
    def f(run, det="v2", mode="RTT", hold=True):
        import det_eval as d
        import shadow_v2_frozen as fz
        import shadow_v2_step3 as s3
        import shadow_v2_step5 as s5
        v = STATE["variant"]
        name = run.path.name
        if v == "sym-cap":
            assert (det, mode, hold) == ("v2", "OWD", True), (det, mode, hold)
            base = real(run, det, mode, hold)          # fills the frozen fit tables of s3
            sv = symcap_module()
            for t in ("FLOORS", "FIXED_STATS"):
                getattr(sv, t).clear()
                getattr(sv, t).update(getattr(s3, t))
            label = fz.LABEL[det] + " +hold gate:level+cap"
            out = {}
            for s, p in fz.tick_files(run, mode).items():
                out[s] = s5.on_spans(sv.run_cusum(s3.load_flow(p), label, fz.FROZEN[mode]["g_ref"][det], False),
                                     sv.THETA_ON)
            STATE.setdefault("check", {})[name] = sum(len(x) for x in base.values()), sum(len(x) for x in out.values())
            return out
        base = real(run, det, mode, hold)
        if v is None or v == "frozen":
            return base
        dur = run.duration
        lo, hi = d.WARMUP_S, dur - d.SHUTDOWN_S
        if v == "F-oracle":
            g = STATE["gtl"][name]
            return {s: [(a, b, a) for a, b in g.get(s, []) if a >= lo] for s in base}
        parts = v.split("-")
        axis, lvl = parts[1], float(parts[2])
        out = {}
        if axis == "late":
            slow = STATE["slow"][name]
            for s, sp in base.items():
                dl = lvl if s in slow else 0.0
                out[s] = [(a + dl, b + dl, o + dl) for a, b, o in sp]
            return out
        k = int(parts[3])
        li = {"noise": NOISE, "miss": MISS, "fa": FA}[axis].index(lvl)
        ax = {"noise": 1, "miss": 2, "fa": 3}[axis]
        for s in sorted(base):
            sp = list(base[s])
            rng = rng_for(f"{name}:{s}", ax, li, k)
            if axis == "noise":
                e = rng.normal(0.0, lvl, len(sp))
                out[s] = sorted((a + x, max(b, a + x), o + x) for (a, b, o), x in zip(sp, e))
            elif axis == "miss":
                keep = rng.random(len(sp)) >= lvl
                out[s] = [x for x, kk in zip(sp, keep) if kk]
            else:
                durs = [b - a for a, b, o in sp if math.isfinite(b)]
                dd = float(np.median(durs)) if durs else 1.0
                ld = float(np.median([a - o for a, b, o in sp])) if sp else 0.0
                n = rng.poisson(lvl * (hi - lo) / 60.0)
                ts = rng.uniform(lo, hi, n)
                out[s] = sorted(sp + [(t, t + dd, t - ld) for t in ts])
        return out
    return f


def slow_clients(rd):
    import yaml
    import r1
    plan = json.loads((rd / "v3-plan.json").read_text())
    topo = yaml.safe_load((rd / "topology.yaml").read_text())
    rate = {s: float(v["rate_kbps"]) for s, v in topo["subscribers"].items()}
    out = set()
    for _n, (lv, cl) in r1.topo_sets(plan).items():
        if lv != "leaf" or not cl:
            continue
        m = min(rate[c] for c in cl)
        out |= {c for c in cl if rate[c] == m}
    return out


def install():
    import shadow_v2_frozen as fz
    if not getattr(fz.episodes, "_gvar", False):
        g = variant_episodes(fz.episodes)
        g._gvar = True
        fz.episodes = g
    factor.OUT = FARM                       # factor's link farm outside quiclab


def worker(arg, keep_farm=False):
    item, v = arg
    install()
    STATE["variant"] = v
    from runpath import resolve
    rd = resolve(item["path"])
    if v.startswith("F-late"):
        STATE.setdefault("slow", {})[item["run"]] = STATE["slow"][rd.name] = slow_clients(rd)   # ip1.2 / ip1p2
    r = factor.worker(dict(item, check=None))   # events differ from the A.4 hashes by design (what-if)
    r["gvar"] = v
    r["minrtt"] = os.environ.get("GROUPING_MINRTT") or "running (default)"
    if v == "sym-cap":
        r["symcap_alarm_count"] = STATE.get("check", {}).get(item["run"])
    if v.startswith("F-late"):
        r["late_clients"] = sorted(STATE["slow"][item["run"]])
    if not keep_farm:
        drop_farm(rd)
    return r


def drop_farm(rd):
    fd = FARM / "farm" / rd.parent.name / rd.name
    if fd.is_dir() and fd.resolve().is_relative_to(FARM):
        shutil.rmtree(fd)


def worker_many(arg):
    """all variants of one run in one process: the farm (GT-Q truth) is built once and reused"""
    item, vs = arg
    out = []
    for v in vs:
        out.append(worker((item, v), keep_farm=True))
    from runpath import resolve
    drop_farm(resolve(item["path"]))
    return out


def load_gtl(names):
    out = {}
    with STEPB.open() as fh:
        for line in fh:
            n = line[9:line.find('"', 9)]
            if n in names or n.replace("ip1p2", "ip1.2") in names:
                r = json.loads(line)
                out[n] = {s: [(a, b) for a, b in f["gtl"]] for s, f in r["flows"].items()}
                out[n.replace("ip1p2", "ip1.2")] = out[n.replace("ip1.2", "ip1p2")] = out[n]   # folder vs list name
    return out


def symcap_items():
    sc = {json.loads(x)["run"]: json.loads(x) for x in (HERE / "runs.jsonl").read_text().splitlines()}
    st = lambda run: sc.get(run) or sc.get(run.replace("ip1.2", "ip1p2")) or {}  # noqa: E731
    return [it for it in factor.items() if it["table"] in ("main", "robustness") and st(it["run"]).get("status") == "in"]


def run_batch(todo, out, jobs):
    OUT.mkdir(exist_ok=True)
    done = set()
    if out.exists():
        done = {(json.loads(x)["run"], json.loads(x).get("gvar")) for x in out.read_text().splitlines()
                if x.strip() and '"error"' not in x[:400]}
    todo = [t for t in todo if (t[0]["run"], t[1]) not in done]
    print(f"{len(todo)} (run, variant) rows to do ({len(done)} done)", flush=True)
    by = {}
    for it, v in todo:
        by.setdefault(it["run"], (it, []))[1].append(v)
    with out.open("a") as fh, Pool(jobs, maxtasksperchild=1) as pool:
        i = 0
        for rows in pool.imap_unordered(worker_many, list(by.values())):
            for r in rows:
                i += 1
                fh.write(json.dumps(r, default=lambda o: None if isinstance(o, float) and not math.isfinite(o)
                                    else sorted(o) if isinstance(o, (set, frozenset)) else str(o)) + "\n")
                fh.flush()
                print(f"  {i}/{len(todo)} {r['run']} {r.get('gvar')}{' ERROR ' + r['error'] if 'error' in r else ''}",
                      flush=True)


def main(argv):
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 2
    items = {r["run"]: r for r in factor.items()}
    if argv[0] == "symcap":
        run_batch([(it, "sym-cap") for it in symcap_items()], OUT / "symcap-rows.jsonl", jobs)
    elif argv[0] == "F":
        names = M.sample()
        STATE["gtl"] = load_gtl(set(names))
        run_batch([(items[n], v) for n in names for v in F_VARIANTS], OUT / "F-rows.jsonl", jobs)
    elif argv[0] == "one":
        n, v = argv[1], argv[2]
        if v == "F-oracle":
            STATE["gtl"] = load_gtl({n})
        import time
        t = time.time()
        r = worker((items[n], v))
        print(n, v, round(time.time() - t, 1), r.get("error"), r.get("tb", "")[-1500:], r.get("symcap_alarm_count"),
              r.get("late_clients"))
        if len(argv) > 3:
            Path(argv[3]).write_text(json.dumps(r, default=lambda o: None if isinstance(o, float) and not math.isfinite(o)
                                                else sorted(o) if isinstance(o, (set, frozenset)) else str(o)))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
