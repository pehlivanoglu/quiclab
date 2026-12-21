#!/usr/bin/env python3
"""Smoke test of R/cfgscore.py: every stage's worker on one run; results under ROOT/smoke (nothing in the real outputs)."""
import json
import sys
import time
from pathlib import Path

sys.argv = ["x"]
import cfgscore as C  # noqa: E402

OUT = C.ROOT / "smoke"
OUT.mkdir(parents=True, exist_ok=True)


def t(name, fn, it):
    t0 = time.time()
    r = fn(it)
    ok = "error" not in r
    print(f"{time.strftime('%T')} {name}: {'ok' if ok else 'ERROR ' + r['error']} ({time.time() - t0:.1f} s)", flush=True)
    if not ok:
        print(r.get("tb", "")[-1500:], flush=True)
    (OUT / f"{name}.json").write_text(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o))[:2_000_000])
    return r


dp = {r["run"] for r in C.jl(C.REP / "detpass-2026-11-21" / "rows" / "rows.jsonl")}
ev = [it for it in C.event_runs() if it["run"] not in dp]
t("detbase", C.detbase_w, next(it for it in ev if "K5" in it["campaign"]))
nb = C.no_stepb()
print("no step-B:", [it["run"] for it in nb], flush=True)
sb = t("stepb9", C.stepb9_w, nb[0])
t("f6spans9", C.f6spans_w, nb[0])
g = C.grp_new()
it = next(x for x in g if "hhier" in x["run"])
b = t("build_emu", C.build_emu_w, it)
print("cache:", b.get("cache"), flush=True)
t("sbd8", C.sbd_w, it)
t("fix_emu", C.fix_emu_w, it)
t("fb_emu", C.fb_w, {**it, "kind": "emu"})
s = t("build_sim", C.build_sim_w, C.sim_new()[0])
if "error" not in s:
    import pickle
    s["clients"] = len(pickle.loads(Path(s["cache"]).read_bytes())["clients"])
    t("fix_sim_300", C.fix_sim_w, s)
print("done", flush=True)
