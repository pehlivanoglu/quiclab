#!/usr/bin/env python3
"""B4 (user note 2026-11-26): the frozen detector on every usable microbenchmark run outside the 546-run list.

    b4.py rows [--jobs N]   -> B4/rows.jsonl (step-B row format, resume-safe)
    b4.py score             -> B4/tables.md, B4/scores.json

Per run (list: B4/runs.json from runlist.py): the run folder is COPIED to a temporary work folder outside quiclab (no
symlink); on the copy the frozen detector's tick files are built and its spans computed (shadow_v2_frozen code as the
detector pass), then the step-B row is built by scoring-audit-2026-11-19/stepb_rows._worker unchanged (its farm call
returns the copy; GT-L GT3 source B at d_enter 10 / d_stay 5 ms, GT-Q / GT-H 600 by scripts/gtq.py, which writes only
into the copy). The copy is deleted after the row; the original folder state is compared before / after.
Score: reports/dettab.py unchanged, one table per family, the default value on comparable 546-list runs beside it
(their existing step-B rows + detector-pass spans). FA per flow-hour = dettab FA per minute of CLEAR time x 60.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
sys.path[:0] = [str(REP), str(REP / "k5-contrib-2026-11-19"), str(REP / "detpass-2026-11-21"),
                str(REP / "scoring-audit-2026-11-19")]
from runpath import resolve  # noqa: E402
import k5_contrib as K  # noqa: E402

SCRATCH = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad")
WORK = SCRATCH / "b4-work"
OUT = HERE / "rows.jsonl"


def _worker(it):
    import det_eval as d
    import detpass as DP
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import stepb_rows as SB
    t0 = time.time()
    rd = resolve(it["path"])
    before = K.folder_state(rd)
    WORK.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="b4-", dir=WORK))
    cp = tmp / rd.parent.name / rd.name
    try:
        shutil.copytree(rd, cp, symlinks=False)
        r2._setup()
        run = d.Run(cp)
        g = fz.FROZEN["OWD"]["g_ref"]["v2"]
        spans = {s: DP.spans_of(s3.run_cusum(df, r2.FROZEN_LABEL, g, False), run.duration) for s, df in r2.flows(run).items()}
        SB.K.farm = lambda _rd, _farm: cp           # stepb_rows' farm = the copy (this process only)
        row = SB._worker({"path": str(rd), "spans": spans})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    row.update(family=it["family"], cpu_s=round(time.time() - t0, 1))
    return row


def worker(it):
    try:
        return _worker(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "family": it["family"], "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def cmd_rows(argv):
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 1
    its = json.loads((HERE / "runs.json").read_text())
    if "--only" in argv:
        keep = set(argv[argv.index("--only") + 1].split(","))
        its = [i for i in its if i["run"] in keep]
    done = set()
    if OUT.exists():
        good = [x for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        done = {(json.loads(x)["campaign"], json.loads(x)["run"]) for x in good}
        OUT.write_text("".join(x + "\n" for x in good))
    todo = [i for i in its if (i["campaign"], i["run"]) not in done]
    print(f"{len(todo)} runs to do ({len(done)} done)", flush=True)
    with OUT.open("a") as fh, Pool(jobs, maxtasksperchild=2) as p:
        for k, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {k}/{len(todo)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)


# ------------------------------------------------------------------------------------------------ score
STEPB = REP / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl"
DETPASS = REP / "detpass-2026-11-21" / "rows" / "rows.jsonl"
INV = REP / "inventory-2026-11-26" / "runs-emulation.csv"


def _meta():
    import csv
    return {(r["campaign"], r["name"]): r for r in csv.DictReader(open(INV))}


def _q(r):
    return r["sender_queue_ms"].split()[0]


def families(meta):
    """family -> (rows: [(label, pred on inventory row)], comparator rows from the 546 list, note)."""
    k5 = []
    for t in ("sburst", "hhier", "spersist"):
        for cc in ("bbr", "copa"):
            for q, ad in (("0", "off"), ("600", "off"), ("3000", "off"), ("1000", "on"), ("3000", "on"), ("1000", "off")):
                k5.append((f"{t} {cc}: sender queue {q} ms, adaptation {ad}",
                           lambda r, t=t, cc=cc, q=q, ad=ad: r["type"] == t and r["cc"] == cc and _q(r) == q and r["adaptation"] == ad
                           and r["aqm"] != "red"))
    k5c = [(f"546: {t} {cc}, sender queue 1000 ms, adaptation off (cell def / copa at DEF, pfifo / CoDel / PIE)",
            lambda r, t=t, cc=cc: r["type"] == t and r["cc"] == cc and r["point"] == "DEF" and r["aqm"] in ("pfifo", "codel", "pie")
            and r["variant"] in ("def", "copa"))
           for t in ("sburst", "hhier", "spersist") for cc in ("bbr", "copa")]
    red = [(f"RED, {t} {cc}: sender queue {q} ms, adaptation {ad}",
            lambda r, t=t, cc=cc, q=q, ad=ad: r["aqm"] == "red" and r["type"] == t and r["cc"] == cc and _q(r) == q and r["adaptation"] == ad)
           for t in ("sburst", "hhier") for cc in ("bbr", "copa")
           for q, ad in (("0", "off"), ("600", "off"), ("1000", "off"), ("3000", "off"), ("1000", "on"), ("3000", "on"))]
    redc = [("546: RED, sburst bbr (K1 A2 def + v3 C2)", lambda r: r["aqm"] == "red")]
    share = [(f"s {s}", lambda r, v=v: r["type"] == "fbcross" and r["variant"] == v)
             for v, s in (("x20", "0.8"), ("x40", "0.6"), ("x60", "0.4"), ("x80", "0.2"))]
    sharec = [("546: s 0.30, U 0.50, sburst DEF, CoDel / PIE (not the fbcross scenario)",
               lambda r: r["type"] == "sburst" and r["point"] == "DEF" and r["variant"] == "def" and r["aqm"] in ("codel", "pie"))]
    u85 = [(f"calm, s {s}, U 0.85", lambda r, s=s: r["type"] == "calm" and r["U"] == "0.85" and r["s"] == s) for s in ("0.1", "0.3", "0.65")]
    u85c = [(f"546: calm, U {u}", lambda r, u=u: r["type"] in ("calm", "negcalm") and r["U"] == u) for u in ("0.5", "0.7")]
    ip = [(f"I/P 1.2, {t}", lambda r, t=t: r["ip_ratio"].startswith("1.2") and r["type"] == t) for t in ("calm", "sburst", "hhier")]
    ipc = [(f"546: I/P {v}, {t}", lambda r, t=t, v=v: r["ip_ratio"].startswith(v) and r["type"] == t and r["point"] == "DEF"
            and r["cc"] == "bbr" and r["aqm"] in ("pfifo", "codel") and r["variant"] in ("def", f"ip{v.rstrip('0').rstrip('.')}"))
           for v in ("4.0", "6.0") for t in ("sburst", "hhier")]
    loss = [(f"random loss, {t} {v}", lambda r, t=t, v=v: r["type"] == t and r["variant"] == v)
            for t, v in (("nloss", "def"), ("nloss", "s030u070"), ("neglossh", "def"))]
    lossc = [("546: no random loss, sburst DEF pfifo / CoDel", lambda r: r["type"] == "sburst" and r["variant"] == "def"
              and r["point"] == "DEF" and r["aqm"] in ("pfifo", "codel"))]
    copa = [(f"Copa, {t} {v}", lambda r, t=t, v=v: r["cc"].startswith("copa") and r["type"] == t and r["variant"] == v)
            for t, v in (("calm", "copa-def"), ("calm", "copa-ext"), ("sjoin", "copa"))]
    copac = [("546: Copa, all K3 C1 + v3 M13", lambda r: r["cc"].startswith("copa")),
             ("546: BBR, sjoin DEF", lambda r: r["cc"] == "bbr" and r["type"] == "sjoin")]
    surge = [(f"{t} {v}", lambda r, t=t, v=v: r["type"] == t and r["variant"] == v)
             for t, v in (("sstress", "s030u070"), ("sstress", "m9-s030u070"), ("fbload", "def"), ("fblag", "def"), ("fbscale", "par2"),
                          ("fbscale", "par6"), ("fbscale", "par4x8"), ("fbcold", "def"), ("sbnsb", "nsb"))]
    surgec = [("546: sburst DEF (u 1.05 / 1.15 / 1.3, d 2 / 5 / 10 s)", lambda r: r["type"] == "sburst" and r["variant"] == "def"
               and r["point"] == "DEF" and r["cc"] == "bbr" and r["aqm"] in ("pfifo", "codel", "pie")),
              ("546: spersist DEF (persistent, u 1.1 / 1.3, d 30 / 60 / 120 s)", lambda r: r["type"] == "spersist"),
              ("546: bursty / mixed / on-off background", lambda r: r["bg_mode"] in ("bursty", "mix", "onoff"))]
    return {
        "K5 sender queue / adaptation": (k5, k5c, "RED rows are in the RED table; CAKE excluded."),
        "RED (K5)": (red, redc, "queue-type table; CAKE stays out."),
        "share s (fbcross)": (share, sharec, "fbcross: par k 4, bursty background, u 1.1, d 30 s; every run failed checks 1_load_share and 5_surge."),
        "load U 0.85": (u85, u85c, "calm runs (no stimulus): only false alarms are meaningful; precision counts alarms in GT-Q collars."),
        "I/P 1.2": (ip, ipc, ""),
        "random loss": (loss, lossc, "no loss run is in the 546 list."),
        "Copa": (copa, copac, "only the Copa runs outside the 546 list and outside K5."),
        "surge level / duration / persistent / bursty-mixed background": (surge, surgec,
            "fb* runs failed check 5_surge (their planned windows are unreliable; GT-L / GT-Q do not use them). Per-stimulus split below."),
    }


def stim_split(r, spans, acc):
    """Per stimulus (u, d) class: client-stimuli with >= 1 GT-L episode starting in [start, end + 1 s] (dettab rule),
    detected (an alarm start within S.PRE before .. S.POST after such an episode onset, dettab rule), delay of the first
    detected one = first alarm start - episode onset."""
    import dettab as T
    S = T.S
    for lo, hi, tgt, u, dd, kind in r["stimuli"]:
        for s, f in r["flows"].items():
            E = [(a, b) for a, b in f["gtl"] if lo <= a <= hi + 1.0 and a >= S.WARM]
            if not E:
                continue
            st = sorted(a for a, _ in spans.get(s, []) if a >= S.WARM)
            k = (str(u), str(dd))
            x = acc.setdefault(k, [0, 0, []])
            x[0] += 1
            hit = [(z - a) for a, b in E for z in st if a - S.PRE <= z <= min(b, a + S.POST)]
            if hit:
                x[1] += 1
                x[2].append(min(hit, key=abs))


def cmd_score():
    import math
    import dettab as T
    import numpy as np
    meta = _meta()
    new = [json.loads(x) for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
    errs = [json.loads(x)["run"] for x in OUT.read_text().splitlines() if x.strip() and '"error"' in x[:300]]
    old = [json.loads(x) for x in STEPB.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
    sp_old = {}
    with DETPASS.open() as fh:
        for line in fh:
            if line.strip() and '"error"' not in line[:300]:
                z = json.loads(line)
                sp_old[z["run"]] = z["spans"]["v2-owd"]
    for r in old:
        for s, f in r["flows"].items():
            f["spans"] = sp_old.get(r["run"], {}).get(s, [])

    def score(rows):
        acc = {}
        for r in rows:
            sp = {s: [tuple(v) for v in f["spans"]] for s, f in r["flows"].items()}
            T.merge(acc, T.score_run(r, lambda det, s: sp.get(s), ["v2-owd"], ["g"]))
        return T.summary(acc[("v2-owd", "g")]) if acc else None

    def cell(label, rows):
        m = score(rows)
        if m is None:
            return None
        few = " **(FEW RUNS)**" if m["runs"] < 3 else ""
        f = lambda v, d=3: "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{d}f}"  # noqa: E731
        ms = lambda v: "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{1000 * v:.0f}"  # noqa: E731
        return (f"| {label}{few} | {m['runs']} | {f(m['P_Q'])} | {f(m['R'])} / {f(m['AON'])} / {f(m['stimR'])} | "
                f"{ms(m['LOBS50'])} / {ms(m['LOBS90'])} | {f(60 * m['FA'], 2) if m['FA'] == m['FA'] else '-'} | "
                f"{f(m['HARM'])} ({int(m['hn'] or 0)}) |", m)

    head = ["| value | runs | precision (GT-Q) | recall: GT-L onset R / alarm-on R / stimulus R | detection delay L_obs p50 / p90 ms | "
            "false alarms per flow-hour (CLEAR) | on at harm 600 (n) |", "|---|---|---|---|---|---|---|"]
    L = [f"Rows: {len(new)} runs scored, {len(errs)} errors {errs[:6]}", ""]
    res = {}
    for fam, (rows, comp, note) in families(meta).items():
        mine = [r for r in new if r["family"] == fam or (fam == "RED (K5)" and r["family"].startswith("K5"))]
        L += [f"## {fam}", "", note, ""] + head
        for lab, pred in rows:
            sel = [r for r in mine if pred(meta[(r["campaign"], r["run"])])]
            c = cell(lab, sel)
            if c:
                L.append(c[0])
                res[f"{fam}|{lab}"] = c[1]
        for lab, pred in comp:
            sel = [r for r in old if (r["campaign"], r["run"]) in meta and pred(meta[(r["campaign"], r["run"])])]
            c = cell(lab, sel)
            if c:
                L.append(c[0])
                res[f"{fam}|{lab}"] = c[1]
        if fam.startswith("surge"):
            acc = {}
            for r in mine:
                stim_split(r, {s: f["spans"] for s, f in r["flows"].items()}, acc)
            L += ["", "Per stimulus class (u, d s): client-stimuli with a GT-L episode | detected | delay p50 / p90 ms "
                  "(first alarm - GT-L onset, dettab window)", "", "| u | d s | client-stimuli | detected | delay p50 / p90 ms |",
                  "|---|---|---|---|---|"]
            for (u, dd), (n, k, dl) in sorted(acc.items(), key=lambda z: (float(z[0][0] or 0), float(z[0][1] or 0))):
                q = f"{1000 * np.percentile(dl, 50):.0f} / {1000 * np.percentile(dl, 90):.0f}" if dl else "-"
                L.append(f"| {u} | {dd} | {n} | {k / n:.3f} | {q} |")
        L.append("")
    (HERE / "scores.json").write_text(json.dumps(res, indent=0, default=lambda v: None if v != v else float(v)))
    (HERE / "tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["rows"]:
        cmd_rows(a)
    elif a[:1] == ["score"]:
        cmd_score()
    else:
        print(__doc__)
