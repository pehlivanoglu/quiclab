#!/usr/bin/env python3
"""NOTE F6-SIG: signal variants by queue type, from existing rows (nothing recomputed), plus two small reads.

    f6sig.py table          scratchpad f6/rows.jsonl (paper_score.py)        -> F6/signals-by-queue.md (part A)
    f6sig.py loss [--jobs N]  starts before the first sender loss, frozen n = 6 -> scratchpad f6/sig-loss.jsonl
    f6sig.py rtt            base RTT of the client paths, main + B4            -> scratchpad f6/sig-rtt.json
    f6sig.py report         all parts                                          -> F6/signals-by-queue.md

Part B (FLAG, defined here): per GT-L episode (corrected GT-L of the step-B row, gtl_fix; onset >= warm-up) every
alarm start of the frozen detector (F6/rows.jsonl 'n6' spans) inside [a - 1 s, b] (the P rule window). The first
loss the sender sees = the earliest ACK in publishers/<pub>/<sid>-acks.csv with newly_lost > 0 (the input of the
detector's loss term, shadow_v2_step1.py: lost per tick = sum of newly_lost) whose time lies in [a - 1 s, b]. A start
is 'before' when it is earlier than that ACK, or when the episode has no such ACK. Read only on run folders.
Part C: gt1.base_rtts (two-way propagation from the scenario's link delays) per client; a run varies the path RTT
when a scenario event or link sets delay_ms / jitter_ms over time (events with those keys), or a link has jitter.
"""
from __future__ import annotations

import csv
import json
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1 / "D4"), str(P1.parent / "scoring-audit-2026-11-19")]
import f6report as R  # noqa: E402

DETS = [("f6:n6", "frozen, n = 6"), ("f6:noF2", "without slope (F1 + loss)"), ("f6:noloss", "without loss (F1 + F2)"),
        ("f6:const", "loss replaced by a constant (-1 per interval, paper scale)"), ("f6:noF1", "without queueing delay (F2 + loss)")]
QS = (("pfifo", "pfifo"), ("codel", "CoDel"), ("pie", "PIE"), ("fq_codel", "FQ-CoDel"), ("red", "RED"), ("mixab", "mixed-queue topology"))
LOSS_OUT = R.SCR / "sig-loss.jsonl"
RTT_OUT = R.SCR / "sig-rtt.json"


def main_rows():
    import b3
    stepb = set()
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            stepb.add((h["campaign"], h["run"]))
    rows = [r for r in R.jl(R.SCR / "rows.jsonl") if "error" not in r]
    return [r for r in rows if (r["campaign"], r["run"]) in stepb]


HS = ["runs", "P rule C", "P rule O", "GT1 P", "shifted P rule C", "onset R", "alarm-on R", "delay p50 ms", "delay p90 ms",
      "delay GT1 p50 / p90 ms", "FA rule C", "FA rule O", "on at harm GT-L", "lead >= 0.5 / 1 s", "alarms / flow-h", "duration p50 s"]


def cells(y):
    f3, f2, ms = R.f3, R.f2, R.ms
    return [str(y["runs"]), f3(y["P_C"]), f3(y["P_O"]), f3(y["P_G1"]), f3(y["S_C"]), f3(y["R"]), f3(y["AON"]), ms(y["D50"]), ms(y["D90"]),
            f"{ms(y['G50'])} / {ms(y['G90'])}", f2(y["FA_C"]), f2(y["FA_O"]), f3(y["H_L"]), f"{f3(y['lead_L'][2])} / {f3(y['lead_L'][3])}",
            f"{y['al_h']:.1f}", f2(y["dur50"])]


def part_a():
    mainr = main_rows()
    L = [f"## A. Signal variants by queue type (run list: main, {len({(r['campaign'], r['run']) for r in mainr})} runs)", "",
         "Columns of F6/tables.md section 1, with need_path on and GT-H on GT-L episodes only (the need_path-off and GT-Q values "
         "of section 1 are left out here so that brackets mean one thing). Each cell: all flows (without sub-ctrl); one value where "
         "both are equal. From scratchpad f6/rows.jsonl (paper_score.py on the F6/rows.jsonl spans; nothing recomputed). "
         "Shifted random alarms exist for the frozen detector only. FEW = fewer than 3 runs.", "",
         "| queue | detector | " + " | ".join(HS) + " |", "|---|---|" + "---|" * len(HS)]
    for q, qn in QS:
        rs = [r for r in mainr if r["aqm"] == q]
        for det, name in DETS:
            ya, yn = R.m(R.agg(rs, det, R.ALL[1])), R.m(R.agg(rs, det, R.NOC[1]))
            ca, cn = cells(ya), cells(yn)
            cc = [ca[0]] + [a if a == b else f"{a} ({b})" for a, b in zip(ca[1:], cn[1:])]
            L.append(f"| {qn}{R.few(ya['runs'])} | {name} | " + " | ".join(cc) + " |")
    return L


def _loss(line):
    import stepb_report as S
    import gtl_fix as FX
    import det_eval as d
    import k5_contrib as K
    import pandas as pd
    from runpath import resolve
    r = json.loads(line)
    S.prep(r)
    import d4score as D
    rd = resolve(str(D.Q / ".runs" / r["campaign"] / r["run"]))
    before = K.folder_state(rd)
    run = d.Run(rd)
    sp_all = SP.get((r["campaign"], r["run"]), {})
    out = {"run": r["run"], "campaign": r["campaign"], "aqm": r.get("aqm"), "flows": {}}
    for s, f in r["flows"].items():
        FX.fix_flow(f, S)
        eps = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
        sp = sp_all.get(s) or []
        st = sorted(a for a, b, *_ in sp if a >= S.WARM)
        a_ = pd.read_csv(run.sender_file(s, "acks"), usecols=["mono_us", "newly_lost"])
        lt = np.sort(np.array([run.t_mono_us(v) for v in a_.mono_us[a_.newly_lost > 0]]))
        c = {"before": 0, "after": 0, "noloss": 0, "eps": len(eps), "eps_loss": 0}
        for a, b in eps:
            j = np.searchsorted(lt, a - S.PRE)
            first = lt[j] if j < len(lt) and lt[j] <= b else None
            c["eps_loss"] += first is not None
        for x in st:
            for a, b in eps:
                if a - S.PRE <= x <= b:
                    j = np.searchsorted(lt, a - S.PRE)
                    first = lt[j] if j < len(lt) and lt[j] <= b else None
                    k = "noloss" if first is None else ("before" if x < first else "after")
                    c[k] += 1
                    break
        out["flows"][s] = {"ctrl": s == "sub-ctrl", **c}
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return out


def loss_w(line):
    try:
        return _loss(line)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": line[9:line.index('"', 9)], "error": repr(ex), "tb": traceback.format_exc()[-1200:]}


SP = {}


def _init():
    global SP
    for x in open(HERE / "rows.jsonl"):
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x)
            SP[(r["campaign"], r["run"])] = r["spans"].get("n6", {})


def loss(jobs):
    import b3
    keep = {(r["campaign"], r["run"]) for r in main_rows()}
    ls = [x for x in open(b3.STEPB) if x.strip() and '"error"' not in x[:300]
          and tuple(json.loads(x[:x.index(', "duration"')] + "}")[k] for k in ("campaign", "run")) in keep]
    print(len(ls), "runs", flush=True)
    with Pool(jobs, initializer=_init, maxtasksperchild=40) as p, LOSS_OUT.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(loss_w, ls), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if "error" in r or k % 50 == 0:
                print(k, r["run"], r.get("error", ""), r.get("tb", "")[-400:], flush=True)


def part_b():
    rows = [json.loads(x) for x in open(LOSS_OUT) if x.strip()]
    bad = [r["run"] for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    L = [f"## B. Frozen detector (n = 6): alarm starts before the first loss the sender sees in the episode (run list: main, "
         f"{len(rows)} runs, errors {len(bad)})", "",
         "Starts inside [a - 1 s, b] of a corrected GT-L episode (onset >= 5 s). 'before' = earlier than the first ACK with "
         "newly_lost > 0 in [a - 1 s, b], or no such ACK. Each cell 'all flows (without sub-ctrl)'.", "",
         "| queue | runs | episodes | episodes with a sender loss | starts in episodes | before the first loss (share) | of which in episodes without loss | after the first loss |",
         "|---|---|---|---|---|---|---|---|"]
    for q, qn in QS:
        rs = [r for r in rows if r["aqm"] == q]
        vals = []
        for noc in (False, True):
            fs = [f for r in rs for f in r["flows"].values() if not (noc and f["ctrl"])]
            e, el = sum(f["eps"] for f in fs), sum(f["eps_loss"] for f in fs)
            b, a, n = sum(f["before"] for f in fs), sum(f["after"] for f in fs), sum(f["noloss"] for f in fs)
            tot = b + a + n
            vals.append((e, el, tot, (b + n) / tot if tot else float("nan"), n, a))
        (e, el, tot, sh, n, a), (e2, el2, tot2, sh2, n2, a2) = vals
        fmt = lambda u, v, f="{}": f.format(u) if u == v else f"{f.format(u)} ({f.format(v)})"  # noqa: E731
        L.append(f"| {qn}{R.few(len(rs))} | {len(rs)} | {fmt(e, e2)} | {fmt(el, el2)} | {fmt(tot, tot2)} | {fmt(sh, sh2, '{:.3f}')} | "
                 f"{fmt(n, n2)} | {fmt(a, a2)} |")
    return L


def rtt():
    import d4score as D  # sets the script paths
    import det_eval as d
    import gt1 as GT1
    import k5_contrib as K
    from runpath import resolve
    keep = {(r["campaign"], r["run"]) for r in main_rows()}
    its = [("main", D.Q / ".runs" / c / n) for c, n in sorted(keep)]
    b4keep = {(r["campaign"], r["run"]) for r in R.jl(R.SCR / "rows.jsonl") if "error" not in r}
    for it in json.load(open(P1.parent / "paper-v1-2026-11-26" / "B4" / "runs.json")):
        c, n = it["path"].rstrip("/").split("/")[-2:]
        if (c, n) in b4keep:
            its.append(("B4", Path(it["path"])))
    out = []
    for lst, p in its:
        rd = resolve(str(p))
        before = K.folder_state(rd)
        run = d.Run(rd)
        b = GT1.base_rtts(run)
        sc = run.scenario
        ev = [e for e in sc.get("events", []) if any(k in e for k in ("delay_ms", "jitter_ms"))
              or any(isinstance(v, dict) and any(k in v for k in ("delay_ms", "jitter_ms")) for v in e.values())]
        jit = [l for l in sc.get("links", []) if any((l.get(dd) or {}).get("jitter_ms") for dd in ("forward", "reverse"))]
        if K.folder_state(rd) != before:
            raise RuntimeError("run folder changed")
        out.append({"list": lst, "run": rd.name, "campaign": rd.parent.name,
                    "rtt_ms": {s: round(v * 1000, 3) for s, v in b.items() if s != "sub-ctrl"},
                    "rtt_ctrl_ms": round(b.get("sub-ctrl", float("nan")) * 1000, 3) if "sub-ctrl" in b else None,
                    "delay_events": [{k: e.get(k) for k in ("at_s", "type", "id", "link", "delay_ms", "jitter_ms") if k in e} for e in ev],
                    "jitter_links": [(l["from"], l["to"]) for l in jit]})
    RTT_OUT.write_text(json.dumps(out))
    print(len(out), "runs")


def part_c():
    rows = json.loads(RTT_OUT.read_text())
    L = ["## C. Base RTT of the client paths (two-way propagation from the scenario link delays, gt1.base_rtts)", "",
         "| run list | runs | video clients | base RTT min / p50 / max ms | distinct base RTTs ms | runs with more than one base RTT among clients | "
         "runs with a delay / jitter event | runs with a jitter link |", "|---|---|---|---|---|---|---|---|"]
    for lst in ("main", "B4"):
        rs = [r for r in rows if r["list"] == lst]
        v = [x for r in rs for x in r["rtt_ms"].values()]
        dist = sorted({round(x, 1) for x in v})
        multi = sum(len({round(x, 1) for x in r["rtt_ms"].values()}) > 1 for r in rs)
        ev = [r for r in rs if r["delay_events"]]
        jl = [r for r in rs if r["jitter_links"]]
        L.append(f"| {lst} | {len(rs)} | {len(v)} | {min(v):.1f} / {np.median(v):.1f} / {max(v):.1f} | {', '.join(f'{x:g}' for x in dist)} | "
                 f"{multi} | {len(ev)} | {len(jl)} |")
    for lst in ("main", "B4"):
        for r in [r for r in rows if r["list"] == lst and (r["delay_events"] or r["jitter_links"])]:
            L.append(f"- {lst}: {r['campaign']}/{r['run']}: events {r['delay_events']}; jitter links {r['jitter_links']}")
    return L


CODE = ["## D. Two answers from the code", "",
        "1. Loss rate per interval (x3, the loss term L): lost_k = sum of newly_lost over the ACKs that arrive in tick k (packets the "
        "sender declares lost) [shadow_v2_step1.py:85]; sent_k = bytes sent / 1200, binned at send time + base RTT [:51, :153]; "
        "L_k = min(sum lost, sum sent) / sum sent over the trailing round(0.1 s / T) = 3 ticks, empty when fewer than 1 packet was "
        "sent [shadow_v2_step3.py:148-153].",
        "2. Yes. The hold rule still uses z(F4) >= 1 with F4 = P / R - base RTT, P = bytes in flight + QUIC stream buffer, "
        "R = bytes delivered in the last 1 s (needs >= 12 000 B), in seconds: the time to drain what the sender has outstanding "
        "at the delivered rate [shadow_v2_step1.py:50, :129, :148; shadow_v2_step3.py:262-265]. P counts bytes in flight too, not "
        "only the unsent backlog; F4 is not in the sum."]


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "loss":
        loss(jobs)
    elif a[0] == "rtt":
        rtt()
    else:
        L = ["# F6-SIG. Signal variants by queue type; starts before the first sender loss; base RTT", ""] + part_a()
        if a[0] == "report":
            L += [""] + part_b() + [""] + part_c() + [""] + CODE
        (HERE / "signals-by-queue.md").write_text("\n".join(L) + "\n")
        print("\n".join(L))
