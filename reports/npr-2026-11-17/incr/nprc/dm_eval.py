#!/usr/bin/env python3
"""Delay matrix: distributions, candidate rules, sensitivity, and the readers on it (user 2026-11-22, items 1-2).
Reads dm-feat.jsonl (dmatrix.py) and the npr-step0b rows. The values are NOT chosen here: every table shows a grid.

    dm_eval.py dist                  -> dm-dist.md   (item 1: distributions + sensitivity grid + 2a shares)
    dm_eval.py readers [--jobs N]    -> dm-readers-rows.jsonl (resumable), then dm-readers.md (items 2b, 2c)

Rule and values: see dm-dist.md ("Values the rule uses"); unit-free metrics, baselines in GOPs, self-normalised rise
test (z sd of the reference's own calm baseline; no ms floor). Readers (2b, 2c) on three settings D1 (reference
point), D2 (event-window span), D3 (slope metric), plus the alarm matrix as the reference row; same readers and
metrics as prov.py, first correct leaf as nprc_emu.py (c). Not a recommendation.
"""
import json
import random
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE), str(HERE.parent), str(ROOT / "reports")]
import os
INPUT = os.environ.get("DM_INPUT", "mean")
FEAT = HERE / ("dm-feat3.jsonl" if INPUT == "f1" else "dm-feat2.jsonl")


def out(name):
    """Output file name for the input: 'x.md' -> 'x-f1.md' for the detector's F1 input; unchanged for the mean input."""
    if INPUT != "f1":
        return HERE / name
    stem, dot, ext = name.rpartition(".")
    return HERE / f"{stem}-f1.{ext}"
F_N, F_SLOPE, F_Z, F_CARRY, F_REL, F_SD = range(6)
# the reference point of the rule (NOT a choice: the centre of the one-at-a-time sensitivity table)
REF = {"span": "alarm", "bg": 2, "lag": 0.5, "metric": "carry", "lohi": (0.3, 0.7), "z": 3.0}
AXES = {"span": ("w", "alarm"), "bg": (1, 2, 4), "lag": (0.0, 0.5), "metric": ("carry", "slope"),
        "lohi": ((0.3, 0.7), (0.5, 0.5), (0.2, 0.5), (0.4, 0.6)), "z": (2.0, 3.0, 5.0, 10.0)}
SETTINGS = {"D1": dict(REF), "D2": {**REF, "span": "w"}, "D3": {**REF, "metric": "slope"}}


def mark(fc, st, gop_ticks=30):
    """1 / 0 / None for client feature dict fc under setting st (dict as REF)."""
    f = fc.get(f"{st['span']}|{st['bg']}|{st['lag']:g}")
    if f is None:
        return 1 if fc["x"] == 1 else None          # only alarming client: no reference
    v = f[F_CARRY] if st["metric"] == "carry" else f[F_SLOPE]
    if v is None or f[F_N] < gop_ticks or f[F_Z] is None or f[F_Z] < st["z"]:
        return None
    lo, hi = st["lohi"]
    if v >= hi:
        return 1
    if v <= lo:
        return 0
    return None


def load_feat():
    R = {}
    for x in FEAT.read_text().splitlines():
        if x.strip():
            try:
                j = json.loads(x)
                R[j["run"]] = j
            except Exception:  # noqa: BLE001
                pass
    return R


def rates_of(rows):
    """client -> rate_kbps per run from topology.yaml (read-only)."""
    import yaml
    from runpath import run_dir
    out = {}
    for r in rows:
        try:
            t = yaml.safe_load((run_dir(r["campaign"], r["run"]) / "topology.yaml").read_text())
            out[r["run"]] = {s: v.get("rate_kbps") for s, v in t["subscribers"].items()}
        except Exception:  # noqa: BLE001
            out[r["run"]] = {}
    return out


def q(v, ps=(10, 50, 90)):
    v = [x for x in v if x is not None and np.isfinite(x)]
    return " / ".join(f"{np.percentile(v, p):.2f}" for p in ps) + f" (n {len(v)})" if v else "-"


VALUES = [
    ("tick", "33 ms = one frame interval (1 / fps of the publisher)", "derived from the stream", "-"),
    ("event window", "0.5 s, the frozen event rule (t0 .. close)", "frozen, not part of this rule", "-"),
    ("span end ('alarm')", "latest end of an alarm span of the event's alarming clients open at close", "derived from the alarms",
     "'w' = the event window (frozen) is the alternative; row 'span'"),
    ("span end cap", "10 s after t0", "FIXED BY HAND", "replaceable by 'until the next event of the run' (derived; costs "
     "nothing to compute, makes long episodes longer); not varied here"),
    ("baseline length", "bg GOPs before the baseline end", "count fixed by hand, unit from the stream (GOP)", "row 'bg'"),
    ("baseline lag", "baseline ends lag GOPs before t0 (the delay rises before the alarm)", "fraction fixed by hand, unit "
     "from the stream", "replaceable by the detector's own alarm lag (its confirmation time; derived from the frozen "
     "detector); row 'lag'"),
    ("reference", "median over the event's other alarming clients, tick needs >= half of them", "unit-free rule", "-"),
    ("rise test z", "reference rise / sd of the reference over the baseline (self-normalised; no ms floor)",
     "threshold fixed by hand, unit-free (as the detector's 3 sd)", "row 'z'; qdelay.md's 2 ms floor dropped: see R_sd"),
    ("metric", "carry = own rise (p90 over the span - baseline median) / reference rise; or slope of own on reference",
     "unit-free", "row 'metric'"),
    ("LO / HI", "1 if metric >= HI, 0 if <= LO, NA between", "fixed by hand, unit-free", "row 'lohi'"),
    ("minimum ticks", "own and reference both present in >= one GOP of ticks", "derived from the stream", "-"),
    ("queueing delay", "owd - causal running minimum since the start of the recording", "parameter-free", "-"),
]


def iter_pairs(F):
    for run, j in F.items():
        for e in j["events"]:
            for c, fc in e["c"].items():
                yield run, j.get("aqm"), c, fc


def shares(fcs_m, fcs_n, st):
    mm = [mark(fc, st) for fc in fcs_m]
    mn = [mark(fc, st) for fc in fcs_n]
    return (np.mean([m == 0 for m in mm]), np.mean([m is None for m in mm]),
            np.mean([m == 1 for m in mn]), np.mean([m is None for m in mn]))


def dist():
    F = load_feat()
    rows = {json.loads(x)["run"]: json.loads(x) for x in
            (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines() if x.strip()}
    rk = rates_of([rows[n] for n in F if n in rows])
    L = ["# Delay matrix: rule, values, distributions, sensitivity (2026-11-22)\n",
         "Features: dmatrix.py (v2, dm-feat2.jsonl). Rule (FLAG, every value below): a client is 1 if its rise follows "
         "the reference's rise (metric >= HI), 0 if it stays flat (<= LO), NA if it cannot be told (no reference, too "
         "few ticks, the reference does not rise by z sd of its own calm baseline, or the metric between LO and HI). "
         "Plan / GT are used only to score.\n",
         f"Runs with features: {len(F)}.\n",
         "## Values the rule uses\n",
         "| value | meaning | kind | how it is varied / replacement |", "|---|---|---|---|"]
    L += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in VALUES]
    L.append("")
    nonfq = [(a, fc) for _, a, _, fc in iter_pairs(F) if a not in ("fq_codel", "cake")]
    mem = [fc for _, fc in nonfq if fc["member"]]
    non = [fc for _, fc in nonfq if not fc["member"]]
    xm = [fc for fc in mem if fc["x"] is not None]
    xn = [fc for fc in non if fc["x"] is not None]
    key = f"{REF['span']}|{REF['bg']}|{REF['lag']:g}"
    # distributions at the reference point
    L.append(f"## Distributions at the reference point ({key}), by class (p10 / p50 / p90, n)\n")
    L.append("| AQM group | class | carry | slope | z of the reference | rel. residual | reference calm sd ms |")
    L.append("|---|---|---|---|---|---|---|")
    cls = {"alarmed member": lambda f: f["member"] and f["x"] == 1,
           "non-alarmed member": lambda f: f["member"] and f["x"] == 0,
           "non-member": lambda f: not f["member"]}
    for grp, ok in (("non-FQ", lambda a: a not in ("fq_codel", "cake")), ("fq_codel / cake", lambda a: a in ("fq_codel", "cake"))):
        for cn, fn in cls.items():
            v = defaultdict(list)
            for _, a, _, fc in iter_pairs(F):
                if ok(a) and fc["x"] is not None and fn(fc) and key in fc:
                    f = fc[key]
                    for k, ix in (("carry", F_CARRY), ("slope", F_SLOPE), ("z", F_Z), ("rel", F_REL), ("sd", F_SD)):
                        v[k].append(f[ix])
            L.append(f"| {grp} | {cn} | {q(v['carry'])} | {q(v['slope'])} | {q(v['z'])} | {q(v['rel'])} | {q(v['sd'])} |")
    L.append("")
    sds = [fc[key][F_SD] for fc in mem + non if key in fc and fc[key][F_SD] is not None]
    if sds:
        L.append(f"Reference calm sd at the reference point: share < 0.1 ms {np.mean(np.array(sds) < 0.1):.3f}, "
                 f"< 0.5 ms {np.mean(np.array(sds) < 0.5):.3f}, < 2 ms {np.mean(np.array(sds) < 2):.3f} (the 2 ms "
                 "floor of qdelay.md would bind this often).\n")
    # one-at-a-time sensitivity
    L.append("## Sensitivity, one value varied at a time from the reference point (non-FQ AQMs, all (event, client) pairs)\n")
    L.append("member->0 = true members marked 0 / true members; nonmember->1 = non-members marked 1 / non-members; NA "
             "shares apart. Alarm matrix row: x = 0 for members, x = 1 for non-members, NA = the event's NA.\n")
    L.append("| varied | value | member->0 | member NA | nonmember->1 | nonmember NA |")
    L.append("|---|---|---|---|---|---|")
    L.append(f"| alarm matrix | - | {np.mean([fc['x'] == 0 for fc in xm]):.3f} | {1 - len(xm) / len(mem):.3f} | "
             f"{np.mean([fc['x'] == 1 for fc in xn]):.3f} | {1 - len(xn) / len(non):.3f} |")
    for ax, vals in AXES.items():
        for v in vals:
            st = {**REF, ax: v}
            a, b, c, d = shares(mem, non, st)
            tag = " (reference)" if v == REF[ax] else ""
            L.append(f"| {ax} | {v}{tag} | {a:.3f} | {b:.3f} | {c:.3f} | {d:.3f} |")
    L.append("")
    # 2a
    L.append("## Item 2a: per client bitrate and AQM (member->0 / nonmember->1, member NA in brackets)\n")
    L.append("D1 = the reference point; D2 = D1 with the event-window span; D3 = D1 with the slope metric.\n")
    L.append("| bitrate kb/s | AQM | pairs (members / non-members) | alarm matrix | D1 | D2 | D3 |")
    L.append("|---|---|---|---|---|---|---|")
    cell = defaultdict(lambda: {"m": [], "n": []})
    for run, a, c, fc in iter_pairs(F):
        cell[(rk.get(run, {}).get(c), a)]["m" if fc["member"] else "n"].append(fc)
    for k in sorted(cell, key=lambda z: (str(z[0]), str(z[1]))):
        m, n = cell[k]["m"], cell[k]["n"]
        if len(m) < 20:
            continue

        def sh(get):
            mm = [get(fc) for fc in m]
            nn = [get(fc) for fc in n]
            mo = [x for x in mm if x is not None]
            no = [x for x in nn if x is not None]
            if not mo:
                return "-"
            return (f"{np.mean([x == 0 for x in mo]):.2f} / " + (f"{np.mean([x == 1 for x in no]):.2f}" if no else "-")
                    + f" ({1 - len(mo) / len(mm):.2f})")
        cells = [sh(lambda fc: fc["x"])] + [sh(lambda fc, s_=s_: mark(fc, SETTINGS[s_])) for s_ in ("D1", "D2", "D3")]
        L.append(f"| {k[0]} | {k[1]} | {len(m)} / {len(n)} | " + " | ".join(cells) + " |")
    L.append("")
    out("dm-dist.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:12]))


def dm_events(r, j, setting):
    """The run's E1-0.5 events with ones / na from the delay matrix of a setting."""
    out = []
    feats = {e["i"]: e for e in j["events"]}
    for i, e in enumerate(r["cands"]["E1-0.5"]):
        fe = feats.get(i)
        ones, na = [], {}
        for c in r["clients"]:
            fc = fe["c"].get(c) if fe else None
            m = None if fc is None else mark(fc, SETTINGS[setting])
            if m == 1:
                ones.append(c)
            elif m is None:
                na[c] = "dm-na"
        out.append({**e, "ones": ones, "na": na})
    return out


def readers_part(args):
    line, jline = args
    import prov as P
    import nprc_emu as NE
    import emu_split
    r = json.loads(line)
    j = json.loads(jline)
    res = []
    multi = sum(1 for v in r["truth"].values() if v["level"] == "leaf") >= 2
    for setting in ("alarm",) + tuple(SETTINGS):
        ev = r["cands"]["E1-0.5"] if setting == "alarm" else dm_events(r, j, setting)
        rr = {**r, "cands": {"E1-0.5": ev}}
        if multi and r["run"] in IN_SCOPE:
            clients = list(r["clients"])
            leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
            tn = len({frozenset(v["members"]) for v in r["truth"].values() if len(v["members"]) >= 2})
            out, n = P.outputs(ev, clients)
            sc = P.score(out, clients, leaves, tn)
            fc = NE.c_part((json.dumps(rr),))["readers"]
            res.append({"kind": "M", "run": r["run"], "setting": setting, "score": sc,
                        "first": {k: (v["first_ev"], v["first_s"]) for k, v in fc.items()}})
        for n_, mem, single, sub in emu_split.leaf_seqs(rr):
            for order in range(21):
                seq = list(sub)
                if order:
                    random.Random(order - 1).shuffle(seq)
                out, _ = P.outputs(seq, mem, upto=max(P.KS))
                res.append({"kind": "L", "run": r["run"], "setting": setting, "size": len(mem), "single": single,
                            "perm": order, "split": {k: {nm: len(G) > 1 for nm, G in d.items()} for k, d in out.items()
                                                     if k in P.KS}})
    return res


def readers_report():
    import prov as P
    R = []
    for x in (out("dm-readers-rows.jsonl")).read_text().splitlines():
        if x.strip():
            j = json.loads(x)
            if j.get("kind") in ("M", "L"):
                R.append(j)
    sets = ("alarm",) + tuple(SETTINGS)
    L = ["# Readers on the delay matrix (items 2b, 2c; 2026-11-22)\n",
         "Settings: 'alarm' = the frozen alarm matrix; D1 = reference point of dm-dist.md; D2 = D1 with the event-window "
         "span; D3 = D1 with the slope metric. Not a recommendation: the user decides the values.\n"]
    M = [r for r in R if r["kind"] == "M"]
    for st in sets:
        Ms = [r for r in M if r["setting"] == st]
        if not Ms:
            continue
        L.append(f"## 2b. {st}: 77 multi-leaf runs (pair precision / pair recall / leaf F1 / groups : true nodes)\n")
        L.append("| K events | " + " | ".join(P.OUTS) + " |")
        L.append("|---" * (1 + len(P.OUTS)) + "|")
        for k in P.KS + ("last",):
            cells = []
            for nm in P.OUTS:
                v = []
                for r in Ms:
                    ks = sorted(int(x) for x in r["score"])
                    kk = ks[-1] if k == "last" else max([x for x in ks if x <= k] or [ks[0]])
                    v.append(r["score"][str(kk)][nm])
                pr = [x["prec"] for x in v if x["prec"] is not None]
                rc = [x["rec"] for x in v if x["rec"] is not None]
                cells.append(f"{np.mean(pr):.3f} / {np.mean(rc):.3f} / {np.mean([x['lf1'] or 0 for x in v]):.3f} / "
                             f"{sum(x['groups'] for x in v)}:{sum(x['true'] for x in v)}")
            L.append(f"| {k} | " + " | ".join(cells) + " |")
        L.append("")
        L.append("First correct leaf (events p50 / p90; s p50 / p90; runs without): " + "; ".join(
            f"{nm} {np.percentile([r['first'][nm][0] for r in Ms if r['first'].get(nm, [None])[0]], 50):.0f} / "
            f"{np.percentile([r['first'][nm][0] for r in Ms if r['first'].get(nm, [None])[0]], 90):.0f}; "
            f"{np.percentile([r['first'][nm][1] for r in Ms if r['first'].get(nm, [None])[0]], 50):.0f} / "
            f"{np.percentile([r['first'][nm][1] for r in Ms if r['first'].get(nm, [None])[0]], 90):.0f} s; "
            f"{sum(1 for r in Ms if not r['first'].get(nm, [None])[0])}"
            for nm in ("NPR-C", "NPR-C fixed", "NPR-B", "NPR-A") if any(r['first'].get(nm, [None])[0] for r in Ms)) + "\n")
    Lr = [r for r in R if r["kind"] == "L"]
    L.append("## 2c. False split of a true leaf taken alone (own order + 20 orders pooled), after 5 / 18 events\n")
    L.append("Cell = share after K = 5 / K = 18.\n")
    agg = defaultdict(list)
    for r in Lr:
        key = (r["setting"], r["size"], "single" if r["single"] else "multi")
        agg[key].append(r["split"])
    sizes = sorted({(k[1], k[2]) for k in agg}, key=lambda z: (z[1], z[0]))
    for nm in ("NPR-C prov", "NPR-C conf", "NPR-C fixed conf", "NPR-B", "NPR-A"):
        L.append(f"### {nm}\n")
        L.append("| leaf size | " + " | ".join(sets) + " |")
        L.append("|---" * (1 + len(sets)) + "|")
        for sz in sizes:
            if sz[0] < 4:
                continue
            cells = []
            for st in sets:
                v = agg.get((st, sz[0], sz[1]), [])
                a5 = [d["5"][nm] for d in v if "5" in d]
                a18 = [d[str(max(int(k) for k in d))][nm] for d in v if d]
                cells.append(f"{np.mean(a5):.2f} / {np.mean(a18):.2f}" if a5 else "-")
            L.append(f"| {sz[0]} ({sz[1]}-leaf) | " + " | ".join(cells) + " |")
        L.append("")
    out("dm-readers.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:30]))


IN_SCOPE = set()


def readers(jobs):
    global IN_SCOPE
    import nprc_emu as NE
    IN_SCOPE = {json.loads(x)["run"] for x in NE.in_scope_multi()}
    F = {}
    for x in FEAT.read_text().splitlines():
        if x.strip():
            try:
                F[json.loads(x)["run"]] = x
            except Exception:  # noqa: BLE001
                pass
    outp = out("dm-readers-rows.jsonl")
    done = set()
    if outp.exists():
        for x in outp.read_text().splitlines():
            try:
                done.add(json.loads(x)["run"])
            except Exception:  # noqa: BLE001
                pass
    todo = []
    for x in (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        if "error" in r or not r["truth"] or r["run"] in done or r["run"] not in F:
            continue
        todo.append((x, F[r["run"]]))
    print(f"{len(done)} done, {len(todo)} to do", flush=True)
    with Pool(jobs, initializer=_init, initargs=(IN_SCOPE,)) as p, outp.open("a") as fh:
        for res in p.imap_unordered(readers_part, todo):
            for x in res:
                fh.write(json.dumps(x) + "\n")
            if not res:
                fh.write(json.dumps({"kind": "none", "run": json.loads(todo[0][0])["run"]}) + "\n")
            fh.flush()


def _init(s):
    global IN_SCOPE
    IN_SCOPE = s


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["dist"]:
        dist()
    elif a[:1] == ["readers"]:
        readers(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
        readers_report()
    elif a[:1] == ["readers-report"]:
        readers_report()
    else:
        print(__doc__)
