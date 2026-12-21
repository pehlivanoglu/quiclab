#!/usr/bin/env python3
"""NOTE R-DET report: R/det-tables.md, R/delays.csv, R/loss-starts.csv, R/fq-false-starts.csv (see rdet.py for sources and
definitions). Run through `rdet.py report`."""
from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict

import numpy as np

import rdet as D

R = D.R
f3, f2, ms, few = R.f3, R.f2, R.ms, R.few
DET = "f6:n6"
CODE = {0: "CLEAR", 1: "AMBIGUOUS", -1: "NO-DATA", 2: "CONGESTED"}
OUT = D.HERE


def pc(v, p):
    return float(np.percentile(v, p)) if len(v) else math.nan


def share(a, b):
    return f"{a / b:.3f}" if b else "-"


def table(L, title, groups, note=""):
    L += [f"### {title}", ""] + ([note, ""] if note else []) + [
        "| group | flows | " + " | ".join(R.H) + " |", "|---|---|" + "---|" * len(R.H)]
    for name, rs in groups:
        for fl, flt in (R.ALL, R.NOC):
            y = R.m(R.agg(rs, DET, flt))
            L.append(f"| {name}{few(y['runs'])} | {fl} | " + " | ".join(R.cells(y)) + " |")
    L.append("")


def main():
    keep, b4 = D.lists()
    rows = [r for r in R.jl(D.SCR / "rows.jsonl") if "error" not in r]
    key = lambda r: (r["campaign"], r["run"])  # noqa: E731
    mainr = [r for r in rows if keep.get(key(r)) == "main"]
    b4r = [r for r in rows if keep.get(key(r)) == "B4"]
    EP = {}
    ep_err = []
    for x in open(D.EP_OUT):
        r = json.loads(x)
        if "error" in r:
            ep_err.append(r["run"])
        else:
            EP[key(r)] = r
    L = ["# R-DET tables (frozen detector v3, n = 6; from existing rows)", "",
         f"Rows: scored {len(rows)} (main {len(mainr)}, B4 {len(b4r)}); per-episode pass {len(EP)} runs, errors {len(ep_err)}. "
         "Columns of F6/tables.md section 1 where a table says so. FEW = fewer than 3 runs. Definitions: R/rdet.py docstring.", ""]

    # ---------------------------------------------------------------- 1. totals
    L += ["## 1. Totals, main list", ""]
    L += ["| flows | runs | flows (n) | flow-hours | CLEAR flow-hours | GT-L episodes | harmful (GT-H 600) | share | episode length p50 / p90 s "
          "| GT-Q episodes (forward) | without a GT-L episode of the client | share | harmful GT-Q | harmful GT-Q without GT-L | share |",
          "|---|" + "---|" * 16]
    for fl, flt in (("all flows", lambda f: True), ("video flows (without sub-ctrl)", lambda f: not f["sub_ctrl"]),
                    ("sub-ctrl only", lambda f: f["sub_ctrl"])):
        n = th = tc = ep = hl = 0
        dur, runs = [], set()
        gq = gqn = gh = ghn = 0
        for r in mainr:
            e = EP.get(key(r), {"flows": {}})
            for s, f in r["flows"].items():
                if not flt(f):
                    continue
                runs.add(key(r))
                n += 1
                th += f["t_all"]
                tc += f["det"][DET]["clear_s"]
                ep += f["ep_new"]
                hl += f["hl_n"]
                dur += f["dur_new"]
                g = e["flows"].get(s)
                if g:
                    gq += g["gtq_n"]
                    gqn += g["gtq_nogtl"]
                    gh += g["gtq_harm"]
                    ghn += g["gtq_harm_nogtl"]
        L.append(f"| {fl} | {len(runs)} | {n} | {th / 3600:.1f} | {tc / 3600:.1f} | {ep} | {hl} | {share(hl, ep)} | {pc(dur, 50):.2f} / {pc(dur, 90):.2f} "
                 f"| {gq} | {gqn} | {share(gqn, gq)} | {gh} | {ghn} | {share(ghn, gh)} |")
    L.append("")

    # ---------------------------------------------------------------- 2. RTT
    rtt = {(x["campaign"], x["run"]): x for x in json.load(open(D.SCR / "sig-rtt.json"))}
    bands = (("10-25 ms", 10, 25), ("25-50 ms", 25, 50), ("50-100 ms", 50, 100), ("100-200 ms", 100, 200.001))
    for r in mainr:
        x = rtt.get(key(r))
        for s, f in r["flows"].items():
            v = None if x is None else (x["rtt_ctrl_ms"] if s == "sub-ctrl" else x["rtt_ms"].get(s))
            f["_rtt"] = v
            f["_band"] = next((b for b, lo, hi in bands if v is not None and lo <= v < hi), None)
    cell = R.cell
    m4 = [("M4 rttx05 (RTT 10 / 12.5 / 17.5 / 25 ms)", "v3-M4-sburst-rttx05-pfifo"),
          ("default: v3-C2 s030u070 pfifo, the cell M4 changes (RTT 20 / 25 / 35 / 50 ms)", "v3-C2-sburst-s030u070-pfifo"),
          ("M4 rttwide (RTT 20 / 40 / 70 / 100 ms)", "v3-M4-sburst-rttwide-pfifo"), ("M4 rttx4 (RTT 80 / 100 / 140 / 200 ms)", "v3-M4-sburst-rttx4-pfifo")]
    L += ["## 2. Path RTT", ""]
    table(L, "2a. M4 cells and the default cell they change (main list)", [(n, [r for r in mainr if cell(r["run"]) == c]) for n, c in m4],
          "RTT = two-way propagation per client (gt1.base_rtts). The default cell is v3-C2-sburst-s030u070-pfifo (S1: M4 is 'one change "
          "relative to C2').")
    L += ["### 2b. By base RTT band, all video flows of the main list (sub-ctrl out)", "",
          "| band | runs | flows | GT-L episodes | detected | delay p50 / p90 ms | FA rule C | onset R | P rule C |", "|---|---|---|---|---|---|---|---|---|"]
    for b, _lo, _hi in bands:
        y = R.m(R.agg(mainr, DET, lambda f, b=b: (not f["sub_ctrl"]) and f.get("_band") == b))
        a = R.agg(mainr, DET, lambda f, b=b: (not f["sub_ctrl"]) and f.get("_band") == b)
        nf = sum(1 for r in mainr for f in r["flows"].values() if (not f["sub_ctrl"]) and f.get("_band") == b)
        L.append(f"| {b}{few(y['runs'])} | {y['runs']} | {nf} | {int(a['ep'])} | {int(a['det'])} | {ms(y['D50'])} / {ms(y['D90'])} | {f2(y['FA_C'])} | "
                 f"{f3(y['R'])} | {f3(y['P_C'])} |")
    nob = sum(1 for r in mainr for f in r["flows"].values() if (not f["sub_ctrl"]) and f.get("_band") is None)
    L += ["", f"Video flows without a band: {nob}. Bands are half-open [lo, hi), the last one closed at 200 ms.", ""]
    L += ["### 2c. Same bands, M4 cells only (pfifo, BBR, one design)", "",
          "| band | runs | flows | GT-L episodes | detected | delay p50 / p90 ms | FA rule C |", "|---|---|---|---|---|---|---|"]
    m4r = [r for r in mainr if cell(r["run"]).startswith("v3-M4-")]
    for b, _lo, _hi in bands:
        flt = lambda f, b=b: (not f["sub_ctrl"]) and f.get("_band") == b  # noqa: E731
        a = R.agg(m4r, DET, flt)
        y = R.m(a)
        nf = sum(1 for r in m4r for f in r["flows"].values() if flt(f))
        L.append(f"| {b}{few(y['runs'])} | {y['runs']} | {nf} | {int(a['ep'])} | {int(a['det'])} | {ms(y['D50'])} / {ms(y['D90'])} | {f2(y['FA_C'])} |")
    L.append("")

    # ---------------------------------------------------------------- 3. jitter
    sel = lambda pre: [r for r in mainr if r["run"].startswith(pre)]  # noqa: E731
    jit = [("T2 jitter 2 ms forward (pfifo + CoDel)", sel("v4-T2-sburst-jit2-")), ("T2 jitter 5 ms forward (pfifo + CoDel)", sel("v4-T2-sburst-jit5-")),
           ("T2 jitter 10 ms forward (pfifo + CoDel)", sel("v4-T2-sburst-jit10-")),
           ("sibling without jitter: v4-A2 sburst def pfifo + CoDel", [r for r in mainr if cell(r["run"]) in ("v4-A2-sburst-def-pfifo", "v4-A2-sburst-def-codel")]),
           ("v3-M12 jitter 10 ms forward (pfifo)", sel("v3-M12-sburst-jitfwd-")), ("v3-M12 jitter 10 ms reverse (pfifo)", sel("v3-M12-sburst-jitrev-")),
           ("sibling without jitter: v3-C2 s030u070 pfifo", [r for r in mainr if cell(r["run"]) == "v3-C2-sburst-s030u070-pfifo"]),
           ("v4-M m12 jitter 10 ms forward (pfifo)", sel("v4-M-sburst-m12-jitfwd-")), ("v4-M m12 jitter 10 ms reverse (pfifo)", sel("v4-M-sburst-m12-jitrev-")),
           ("sibling without jitter: v4-A2 sburst def pfifo", [r for r in mainr if cell(r["run"]) == "v4-A2-sburst-def-pfifo"])]
    L += ["## 3. Jitter (netem on the access links, normal distribution, order kept)", ""]
    table(L, "3a. Jitter cells next to their siblings (main list)", jit,
          f"{sum(len(g) for n, g in jit if not n.startswith('sibling'))} jitter runs. Levels from scenario.yaml jitter_ms.")
    L += ["### 3b. T2 by jitter level and queue", ""]
    table(L, "3b", [(f"T2 jit{j} {q}", sel(f"v4-T2-sburst-jit{j}-{q}-")) for j in (2, 5, 10) for q in ("pfifo", "codel")]
          + [(f"sibling v4-A2 def {q}", [r for r in mainr if cell(r["run"]) == f"v4-A2-sburst-def-{q}"]) for q in ("pfifo", "codel")])

    # ---------------------------------------------------------------- 4 / 5a. episode classes and stimuli
    def classes(rs, title, note=""):
        L.extend([f"### {title}", ""] + ([note, ""] if note else []) + [
            "| cell | flows | runs | GT-L episodes | onset (start in window) | on before (started < a - 1 s) | later | none | already on at a: started < a - 1 s "
            "| already on at a: started in [a - 1 s, a) | stimulus windows with >= 1 episode (flow x window) | episodes per window mean / p50 / p90 / max |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|"])
        for name, grp in rs:
            for fl, ctrl_ok in (("with sub-ctrl", lambda c: True), ("without sub-ctrl", lambda c: not c)):
                c = Counter()
                per = []
                runs = set()
                for r in grp:
                    e = EP.get(key(r))
                    if not e:
                        continue
                    runs.add(key(r))
                    for s, f in e["flows"].items():
                        if not ctrl_ok(f["ctrl"]):
                            continue
                        for a, b, cls, pre, _lat in f["eps"]:
                            c["ep"] += 1
                            c[cls] += 1
                            c[pre] += 1
                        for s0, s1, _tg in e["stim"]:
                            k = sum(1 for a, *_ in f["eps"] if s0 <= a <= s1)
                            if k:
                                per.append(k)
                n = c["ep"]
                L.append(f"| {name}{few(len(runs))} | {fl} | {len(runs)} | {n} | {share(c['onset'], n)} | {share(c['on before'], n)} | {share(c['later'], n)} | "
                         f"{share(c['none'], n)} | {share(c['before a-1'], n)} | {share(c['in [a-1,a)'], n)} | {len(per)} | "
                         + (f"{np.mean(per):.2f} / {pc(per, 50):.0f} / {pc(per, 90):.0f} / {max(per)}" if per else "-") + " |")
        L.append("")

    k5 = defaultdict(list)
    for r in b4r:
        it = b4[key(r)]
        if it["family"] == "K5 sender queue / adaptation":
            k5[it["variant"]].append(r)
    L += ["## 4. Sender queue and adaptation (K5 cells, B4 list)", ""]
    classes(sorted(k5.items()), "4a. GT-L episodes by how the alarm meets them",
            "Classes are exclusive and sum to 1 (stepb_report.flow_score order: onset, on before, later, none); onset share = onset R of "
            "F6/tables.md section 6. 'Already on at a' columns are a second split of the same episodes (not exclusive with onset).")
    pers = [r for r in mainr if r["type"] in ("spersist", "g-persist")]
    L += ["## 5. Weak spots", ""]
    classes([("persistent overload (spersist + g-persist)", pers)] + [(c, [r for r in pers if cell(r["run"]) == c]) for c in sorted({cell(r["run"]) for r in pers})],
            "5a. Persistent overload (main list): episode classes and episodes per stimulus window")

    def false_tab(rs, title, by):
        L.extend([f"#### {title}", "", "| " + by[0] + " | false starts rule O | rule C (CLEAR) | AMBIGUOUS | NO-DATA | CONGESTED "
                  "| inside an own GT-Q episode (expected at random times) | of them harmful GT-Q | own GT-Q within 1 s "
                  "| another flow of the run in a GT-L episode (expected) | inside a stimulus window (expected) | time since the last GT-L episode p50 s | time to the next p50 s |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|"])
        acc = defaultdict(list)
        for r in rs:
            e = EP.get(key(r))
            if not e:
                continue
            for s, f in e["flows"].items():
                for x in f["false"]:
                    acc[by[1](r, s, f)].append({**x, "_cq": f["gtq_cover"], "_co": f["others_cover"], "_cs": f["stim_cover"]})
        for g in sorted(acc, key=lambda k: (-len(acc[k]), str(k))):
            v = acc[g]
            cc = Counter(CODE[x["code"]] for x in v)
            si = [x["since_ep"] for x in v if x["since_ep"] is not None]
            to = [x["to_ep"] for x in v if x["to_ep"] is not None]
            ex = lambda k: sum(x[k] for x in v)  # noqa: E731
            L.append(f"| {g} | {len(v)} | {cc['CLEAR']} | {cc['AMBIGUOUS']} | {cc['NO-DATA']} | {cc['CONGESTED']} | {sum(x['own_q'] for x in v)} ({ex('_cq'):.0f}) | "
                     f"{sum(x['own_q_harm'] for x in v)} | {sum(x['own_q_1s'] for x in v)} | {sum(bool(x['others_in_ep']) for x in v)} ({ex('_co'):.0f}) | "
                     f"{sum(x['in_stim'] for x in v)} ({ex('_cs'):.0f}) | {pc(si, 50):.2f} | {pc(to, 50):.2f} |")
        L.append("")
        return acc

    L += ["### 5a. Persistent overload: false starts", ""]
    false_tab(pers, "by flow kind", ("flow", lambda r, s, f: "sub-ctrl" if f["ctrl"] else "video"))
    false_tab(pers, "by run", ("run", lambda r, s, f: r["run"]))

    # 5b random loss
    LS = [json.loads(x) for x in open(D.LOSS_OUT)]
    lerr = [r["run"] for r in LS if "error" in r]
    LS = [r for r in LS if "error" not in r]
    L += ["### 5b. Random loss (B4 nloss + neglossh, 9 runs): frozen detector replayed, state at every alarm start", "",
          f"Runs {len(LS)} (errors {len(lerr)}); replayed starts equal the F6 n6 spans on "
          f"{sum(f['same_as_frozen'] for r in LS for f in r['flows'].values())} of {sum(len(r['flows']) for r in LS)} flows. "
          "x1 = F1 (queueing delay, ms) at the start tick; z1 = its z score; the excursion = ticks since g last was 0; sums = the CUSUM "
          "positive parts of the terms over the excursion (F1, F2; loss term: gated positive part, capped at G / 4 = 18 as in the code); "
          "negative ticks = ticks whose summed increment is < 0, held = of them the share where g did not fall (hold rule); gate share = share of excursion "
          "ticks with the level gate open (z1 >= 1 in the last 3 ticks); lost = packets declared lost in the excursion.", "",
          "| run | flows | GT-L episodes | forward GT-Q episodes (all flows) | lost packets (all flows) | alarm starts (>= warm-up) | of them on sub-ctrl |",
          "|---|---|---|---|---|---|---|"]
    srows = []
    for r in sorted(LS, key=lambda r: r["run"]):
        st = [(s, x) for s, f in r["flows"].items() for x in f["starts"]]
        L.append(f"| {r['run']} | {len(r['flows'])} | {sum(f['eps'] for f in r['flows'].values())} | {sum(f['gtq_fwd'] for f in r['flows'].values())} | "
                 f"{sum(f['lost_total'] for f in r['flows'].values()):.0f} | {len(st)} | {sum(1 for s, _ in st if s == 'sub-ctrl')} |")
        for s, x in st:
            srows.append({"run": r["run"], "flow": s, **{k: (";".join(v) if isinstance(v, list) else v) for k, v in x.items()}})
    L.append("")
    if srows:
        def agg_s(sel, name):
            v = [x for x in srows if sel(x)]
            if not v:
                return
            g = lambda k: [x[k] for x in v if x[k] is not None]  # noqa: E731
            tot = [x["sum_F1"] + x["sum_F2"] + x["sum_Lpos"] for x in v]
            L.append(f"| {name} | {len(v)} | {pc(g('x1_ms'), 50):.2f} | {pc(g('z1'), 50):.2f} | {pc(g('z1_max_exc'), 50):.2f} | {pc(g('exc_s'), 50):.2f} | "
                     f"{pc(g('sum_F1'), 50):.1f} | {pc(g('sum_F2'), 50):.1f} | {pc(g('sum_Lpos'), 50):.1f} | "
                     f"{share(sum(1 for x in v if x['sum_Lpos'] > 0), len(v))} | {pc(g('held_share'), 50):.2f} | {pc(g('gate_share'), 50):.2f} | {pc(g('lost_exc'), 50):.0f} | "
                     f"{sum(bool(x['own_q']) for x in v)} | {sum(bool(x['own_q_1s']) for x in v)} | {sum(bool(x['in_ep']) for x in v)} | {sum(bool(x['in_stim']) for x in v)} |")
        L += ["| starts | n | x1 p50 ms | z1 p50 | z1 max in excursion p50 | excursion p50 s | F1 positive sum p50 | F2 positive sum p50 | loss positive sum p50 | share with loss > 0 "
              "| held share of negative ticks p50 | gate share p50 | lost p50 | inside an own GT-Q episode | own GT-Q within 1 s | inside a GT-L window | inside a stimulus window |", "|---|" + "---|" * 16]
        agg_s(lambda x: True, "all")
        agg_s(lambda x: x["flow"] != "sub-ctrl", "video flows")
        agg_s(lambda x: x["flow"] == "sub-ctrl", "sub-ctrl")
        agg_s(lambda x: bool(x["in_stim"]), "inside a stimulus window")
        agg_s(lambda x: not x["in_stim"], "outside")
        L += ["", "Every start: R/loss-starts.csv.", ""]
        with open(OUT / "loss-starts.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(srows[0]))
            w.writeheader()
            w.writerows(srows)
    L += ["Sojourn / GT-Q status of these runs (step-B row header):", ""]
    for r in sorted(LS, key=lambda r: r["run"]):
        L.append(f"- {r['run']}: sojourn {json.dumps(r.get('sojourn'))[:300]}")
    L.append("")

    # 5c FQ-CoDel
    fq = [r for r in mainr if r["aqm"] == "fq_codel"]
    L += ["### 5c. FQ-CoDel (main list): false starts outside GT-L episodes (rule O)", ""]
    acc = false_tab(fq, "by flow kind", ("flow", lambda r, s, f: "sub-ctrl" if f["ctrl"] else "video"))
    false_tab(fq, "by GT-L code at the start", ("code", lambda r, s, f: "all"))
    false_tab(fq, "by cell", ("cell", lambda r, s, f: cell(r["run"])))
    false_tab(fq, "by client", ("client", lambda r, s, f: s))
    false_tab([r for r in mainr if r["aqm"] == "pfifo"], "reference: pfifo (main list), by flow kind", ("flow", lambda r, s, f: "sub-ctrl" if f["ctrl"] else "video"))
    false_tab([r for r in mainr if r["aqm"] == "codel"], "reference: CoDel (main list), by flow kind", ("flow", lambda r, s, f: "sub-ctrl" if f["ctrl"] else "video"))
    rows_fq = [{"run": r["run"], "cell": cell(r["run"]), "flow": s, "t": x["t"], "code": CODE[x["code"]], "own_q": x["own_q"], "own_q_harm": x["own_q_harm"], "own_q_1s": x["own_q_1s"],
                "others_in_ep": ";".join(x["others_in_ep"]), "in_stim": x["in_stim"], "since_ep": x["since_ep"], "to_ep": x["to_ep"]}
               for r in fq for s, f in EP.get(key(r), {"flows": {}})["flows"].items() for x in f["false"]]
    with open(OUT / "fq-false-starts.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["run", "cell", "flow", "t", "code", "own_q", "own_q_harm", "own_q_1s", "others_in_ep", "in_stim", "since_ep", "to_ep"])
        w.writeheader()
        w.writerows(rows_fq)
    L += ["Every FQ-CoDel false start: R/fq-false-starts.csv.", ""]

    # 5d Copa / copa
    L += ["### 5d. B4 cell 'Copa / copa'", ""]
    for k, it in b4.items():
        if it["family"] == "Copa" and it["variant"] == "copa":
            L.append("B4 item: " + json.dumps({x: it[x] for x in it if x != "path"}))
            e = EP.get(k)
            rr = next((r for r in b4r if key(r) == k), None)
            if e:
                L += ["", f"Stimuli: {e['stim']}", "", "| flow | GT-L episodes | classes | alarm starts | false starts (code) | own GT-Q at false start | GT-Q forward |",
                      "|---|---|---|---|---|---|---|"]
                for s, f in sorted(e["flows"].items()):
                    L.append(f"| {s} | {len(f['eps'])} | {dict(Counter(x[2] for x in f['eps']))} | {f['n_starts']} | "
                             f"{dict(Counter(CODE[x['code']] for x in f['false']))} | {sum(x['own_q'] for x in f['false'])} | {f['gtq_n']} |")
                L.append("")
                for s, f in sorted(e["flows"].items()):
                    if f["eps"] or f["false"]:
                        L.append(f"- {s}: episodes {[(a, b, c) for a, b, c, *_ in f['eps']]}; false starts {[(x['t'], CODE[x['code']]) for x in f['false']]}")
            if rr:
                L.append("")
                L.append("Scored row flows: " + ", ".join(f"{s}: ep {f['ep_new']}, n {f['det'][DET]['n']}, in {f['det'][DET]['in']}, fp {f['det'][DET]['fp']}, "
                                                         f"fp_all {f['det'][DET]['fp_all']}, aon {f['det'][DET]['aon']}" for s, f in rr["flows"].items()))
    L.append("")

    # 6 delays CSV
    dets = (("f6:n6", "detector v3 n = 6 (frozen)"), ("D2-gcc", "GCC overuse detector"), ("D1-bw", "BBR bandwidth drop"), ("D4-rfc8382", "RFC 8382 bottleneck test"))
    out = []
    for r in mainr:
        for s, f in r["flows"].items():
            for d, name in dets:
                x = f["det"].get(d)
                if x:
                    for v in x["lat"]:
                        out.append({"run": r["run"], "campaign": r["campaign"], "aqm": r["aqm"], "cc": "copa" if "copa" in r["run"] else "bbr",
                                    "flow": s, "sub_ctrl": f["sub_ctrl"], "detector": d, "delay_ms": round(1000 * v, 1)})
    with open(OUT / "delays.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    L += ["## 6. Detection delay per detected GT-L episode (R/delays.csv)", "",
          "Main list; one line per detected GT-L episode (start in [a - 1 s, min(b, a + 2 s)], delay = max(0, start - a)); BBR bandwidth "
          "drop has BBR runs only.", "", "| detector | flows | runs | detected episodes | p10 / p50 / p90 ms |", "|---|---|---|---|---|"]
    for d, name in dets:
        for fl, c in (("with sub-ctrl", lambda x: True), ("without sub-ctrl", lambda x: not x["sub_ctrl"])):
            v = [x["delay_ms"] for x in out if x["detector"] == d and c(x)]
            nr = len({x["run"] for x in out if x["detector"] == d and c(x)})
            L.append(f"| {name} | {fl} | {nr} | {len(v)} | {pc(v, 10):.0f} / {pc(v, 50):.0f} / {pc(v, 90):.0f} |")
    L.append("")
    (OUT / "det-tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
