# read-only: calm-run tick files -> z>2 shares, F1 percentiles, empty-backlog shares (frozen v2-owd settings)
import sys, json, math
from pathlib import Path
import numpy as np, pandas as pd
Q = Path("/home/ubuntu/Research/Repos/multirelay/quiclab")
sys.path.insert(0, str(Q / "scripts"))
import shadow_v2_step3 as s3, shadow_v2_frozen as fr
fit = fr.FROZEN["OWD"]
s3.FLOORS.clear(); s3.FLOORS.update(fit["floors"]); s3.FIXED_STATS.clear(); s3.FIXED_STATS.update(fit["stats"])
LABEL = fr.LABEL["v2"] + " +hold gate:level+cap"; GREF = fit["g_ref"]["v2"]
C = Q / ".runs/2026-11-14_1818_v3"
RUNS = sys.argv[1:]
out = []
for rn in RUNS:
    rd = C / rn
    plan = json.loads((rd / "v3-plan.json").read_text())
    Ce = plan["egress"]["main"]["C_e_mbps"]
    import yaml
    topo = yaml.safe_load((rd / "topology.yaml").read_text())
    for f in sorted((rd / "shadow-v2/ticks-frozen-owd").glob("*.csv")):
        sub = f.stem
        rate = topo["subscribers"][sub]["rate_kbps"]
        df = s3.load_flow(f)
        r = s3.run_cusum(df, LABEL, GREF, False)
        n = len(df); k0 = r["armed"]
        if k0 is None: continue
        sc = r["score"]; lag = int(round(1.0 / s3.tick_of(df)))
        ok = (~df.masked.to_numpy()) & (~df.no_data.to_numpy())
        idx = np.arange(n); ok &= idx > k0
        mx = pd.Series(sc).rolling(lag, min_periods=1).max().shift(1).fillna(0).to_numpy()
        calm = ok & (mx < 0.125)
        lost, sent = df.l.to_numpy(), df.n.to_numpy()
        w = 3; cl = np.concatenate(([0.], np.cumsum(lost))); cs = np.concatenate(([0.], np.cumsum(sent)))
        i1 = np.arange(1, n + 1); lo = np.maximum(0, i1 - w); ws = cs[i1] - cs[lo]
        fin = {"F1": np.isfinite(df.F1.to_numpy()), "F2": np.isfinite(df.F2.to_numpy()), "F3": idx >= 30, "L": ws >= 1}
        row = {"run": rn, "sub": sub, "rate_kbps": rate, "s": plan["s"], "U": plan["U"], "aqm": plan["aqm"],
               "share_of_C": rate * 1.03 / 1000 / Ce, "ticks_ok": int(ok.sum()), "ticks_calm": int(calm.sum())}
        for sig in ("F1", "F2", "F3", "L"):
            m = calm & fin[sig]; z = r["s_f"][sig][m] / 2 + 1
            row[f"{sig}_n"] = int(m.sum()); row[f"{sig}_z2"] = float((z > 2).mean()) if m.any() else math.nan
            row[f"{sig}_z3"] = float((z > 3).mean()) if m.any() else math.nan
            # runs of z>2 lasting exactly one tick
            b = np.zeros(n, bool); b[m] = (r["s_f"][sig][m] / 2 + 1) > 2
            starts = np.flatnonzero(b & ~np.roll(b, 1)); ends = np.flatnonzero(b & ~np.roll(b, -1))
            L = ends - starts + 1 if len(starts) == len(ends) else np.array([])
            row[f"{sig}_runs"] = int(len(L)); row[f"{sig}_run1"] = float((L == 1).mean()) if len(L) else math.nan
        f1 = df.F1.to_numpy()[calm & fin["F1"]]
        row["F1_p50"], row["F1_p90"], row["F1_p99"] = [float(np.percentile(f1, q)) for q in (50, 90, 99)]
        P, Pm = df.P.to_numpy()[calm], df.P_min.to_numpy()[calm]
        row["P_zero"] = float((P <= 0).mean()); row["Pmin_zero"] = float((Pm <= 0).mean())
        row["P_lt1200"] = float((P < 1200).mean()); row["P_p50"] = float(np.median(P)); row["Pmin_p50"] = float(np.median(Pm))
        row["max_score"] = float(sc[ok].max()) if ok.any() else math.nan
        out.append(row)
pd.DataFrame(out).to_csv(sys.stdout, index=False)
