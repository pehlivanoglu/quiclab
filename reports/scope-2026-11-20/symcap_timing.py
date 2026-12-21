#!/usr/bin/env python3
"""sym-cap two-run timing (user note 2026-11-20). The variant is built from the frozen scripts/shadow_v2_step3.py
source with ONE line changed (cap = 2 * g_ref -> cap = 0.75 * g_ref, i.e. alarm-on level 0.25 x 2 G_ref + alarm-off
level 0.125 x 2 G_ref) and loaded as a separate module; the frozen file is not touched. Per run: frozen and variant
spans, onset identity check (every alarm start tick for tick), then the 5a scoring path (GT-L 2 s, GT-Q, harm) for the
variant. Prints CPU seconds per step. Farm outside quiclab (/home/ubuntu/a5-farm-tmp/symcap, deleted).
"""
import importlib.util
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports" / "k5-contrib-2026-11-19"))
import k5_contrib as K  # noqa: E402

FARM = Path("/home/ubuntu/a5-farm-tmp/symcap")
OLD, NEW = "    cap = 2 * g_ref if g_ref else math.inf\n", "    cap = 0.75 * g_ref if g_ref else math.inf   # sym-cap\n"


def variant():
    src = (ROOT / "scripts" / "shadow_v2_step3.py").read_text()
    assert src.count(OLD) == 1
    spec = importlib.util.spec_from_loader("shadow_v2_symcap", loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(ROOT / "scripts" / "shadow_v2_step3.py")
    exec(compile(src.replace(OLD, NEW), "shadow_v2_symcap", "exec"), mod.__dict__)
    return mod


def one(rd):
    import det_eval as d
    import gt3
    import gt_score_v2 as v2
    import gtq
    import gtq_score
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    sv = variant()
    t0 = time.time()
    fd = K.farm(rd, FARM)
    r2._setup()
    run = d.Run(fd)
    g = fz.FROZEN["OWD"]["g_ref"]["v2"]
    sp, diff = {}, 0
    for s, df in r2.flows(run).items():
        a = s5.on_spans(s3.run_cusum(df, r2.FROZEN_LABEL, g, False), s3.THETA_ON)
        b = s5.on_spans(sv.run_cusum(df, r2.FROZEN_LABEL, g, False), sv.THETA_ON)
        diff += len({x[0] for x in a} ^ {x[0] for x in b})
        sp[("sym-cap", s)] = [(x[0], x[1]) for x in b]
    t1 = time.time()
    starts = {k: [a for a, _ in v] for k, v in sp.items()}
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    view = gt3.view_of(run, eb, lb, need_path=True)
    v2.score(run, view, starts, ("sym-cap",))
    t2 = time.time()
    if not (fd / "truth" / "gtq.csv").exists() and not (fd / "truth" / "gtq-status.csv").exists():
        gtq.score(fd)
    if (fd / "truth" / "gtq.csv").exists():
        gtq_score.DETECTORS = ("sym-cap",)
        keep = gtq.write
        gtq.write = lambda *a, **k: None
        try:
            gtq_score.score_run(fd, starts)
        finally:
            gtq.write = keep
    r2.on_at_harm(run, fd, sp, ("sym-cap",))
    t3 = time.time()
    shutil.rmtree(fd, ignore_errors=True)
    print(f"{rd.name}: detectors (frozen + variant) {t1 - t0:.1f} s, GT-L {t2 - t1:.1f} s, GT-Q + harm {t3 - t2:.1f} s; "
          f"alarm starts differing frozen vs variant: {diff}", flush=True)


if __name__ == "__main__":
    for n in sys.argv[1:]:
        one(next(p for p in (ROOT / ".runs").glob(f"*/{n}") if p.is_dir()))
