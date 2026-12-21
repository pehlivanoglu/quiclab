"""Check of Hayes/Ferlin/Welzl (LCN 2014) shape summary statistics on our AQMs.

Subset: v4-A2-sburst-def-{pfifo,red,codel,pie,fq_codel,cake}-r1..r5 (one scenario, six
bottleneck qdiscs, same surges u 1.05/1.15/1.3 on router->switch, 75.53 Mbit/s).

Per 350 ms window (paper Table I: T = 350 ms) and per run:
  load   = bytes arriving at the bottleneck qdisc (sent + dropped) / (C * T)
  loss   = dropped / arrived packets
  stats on two samples:
    q_all  per-packet sojourn of every packet at router-eth2 (the queue's response time,
           what the M/M/1/K argument is about)
    q_vid  same, video packets only (10.99.0.4-7 = sub-a..d)
    owd_*  sender-side forward OWD of each video flow (5 ms bins, owd_mean), what an
           end-host SBD would see; sub-ctrl does not cross the bottleneck (reference)
  m2 (variance), m3 (third central moment), skew (m3 / m2^1.5),
  ghat (eq. 9, against the previous window's mean, as the paper proposes),
  ghat_same (eq. 9 against the same window's mean),
  PDV1 = mean-min, PDV2 = max-mean, PDV3 = max-min (eqs. 10-12).

Theory: M/M/1/50 response-time moments versus load (paper eqs. 6-8, Fig. 1).

Reads run folders only (quiclab first, then /mnt/sbddisk/quiclab). Writes the window
cache under /home/ubuntu/analysis-cache/paper-v1-2026-11-27/sss/ and figures / tables
under R/sss-aqm/.
Usage: sss_aqm.py [--jobs 4] [--reps 1-5]
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sst

HERE = Path(__file__).resolve().parent
OUT = HERE / "sss-aqm"
CACHE = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/sss")
CAMP = "2026-11-16_0105_v4-K1"
ROOTS = [Path("/home/ubuntu/Research/Repos/multirelay/quiclab/.runs"),
         Path("/mnt/sbddisk/quiclab/.runs")]
AQMS = ["pfifo", "red", "codel", "pie", "fq_codel", "cake"]
T_NS = 350_000_000
CAP_BPS = 75.53e6
VID = {"10.99.0.4": "sub-a", "10.99.0.5": "sub-b", "10.99.0.6": "sub-c", "10.99.0.7": "sub-d"}
FLOWS = ["sub-a", "sub-b", "sub-c", "sub-d", "sub-ctrl"]
MIN_N = {"q": 20, "owd": 8}  # samples per window before stats are kept (owd: 5 ms bins)


def run_dir(name: str) -> Path:
    for r in ROOTS:
        p = r / CAMP / name
        if p.is_dir():
            return p
    raise FileNotFoundError(name)


def win_stats(x: np.ndarray, prev_mean: float, min_n: int) -> dict:
    n = len(x)
    if n < min_n:
        return {"n": n}
    mu = x.mean()
    d = x - mu
    m2 = float((d * d).mean())
    m3 = float((d ** 3).mean())
    sk = m3 / m2 ** 1.5 if m2 > 1e-12 else np.nan
    ref = prev_mean if np.isfinite(prev_mean) else mu
    gh = (np.sum(x < ref) - np.sum(x > ref)) / n
    ghs = (np.sum(x < mu) - np.sum(x > mu)) / n
    p5, p95 = np.percentile(x, [5, 95])
    return {"n": n, "mean": mu, "m2": m2, "m3": m3, "skew": sk, "ghat": gh, "ghat_same": ghs,
            "pdv1": mu - x.min(), "pdv2": x.max() - mu, "pdv3": x.max() - x.min(),
            "pdv1p": mu - p5, "pdv2p": p95 - mu, "pdv3p": p95 - p5}


def per_window(w: np.ndarray, x: np.ndarray, nwin: int, min_n: int) -> list[dict]:
    order = np.argsort(w, kind="stable")
    w, x = w[order], x[order]
    cuts = np.searchsorted(w, np.arange(nwin + 1))
    out, prev = [], np.nan
    for i in range(nwin):
        s = win_stats(x[cuts[i]:cuts[i + 1]], prev, min_n)
        out.append(s)
        if "mean" in s:
            prev = s["mean"]
    return out


def one_run(name: str) -> pd.DataFrame:
    rd = run_dir(name)
    tr = pd.read_csv(rd / "router-trace/router-eth2-packets.csv",
                     usecols=["kind", "t_enq_ns", "t_deq_ns", "t_drop_ns", "daddr", "len"],
                     dtype={"kind": "category", "daddr": "category"})
    tr = tr[tr.kind.isin(["dequeue", "drop"])]
    t_in = np.where(tr.t_enq_ns.to_numpy() > 0, tr.t_enq_ns.to_numpy(), tr.t_drop_ns.to_numpy())
    t0 = int(t_in.min())
    nwin = int((t_in.max() - t0) // T_NS)
    wi = (t_in - t0) // T_NS
    keep = wi < nwin
    tr, t_in, wi = tr[keep], t_in[keep], wi[keep]
    drop = (tr.kind == "drop").to_numpy()
    ln = tr.len.to_numpy(dtype=float)
    arr_b = np.bincount(wi, weights=ln, minlength=nwin)
    n_arr = np.bincount(wi, minlength=nwin)
    n_drop = np.bincount(wi[drop], minlength=nwin)
    base = pd.DataFrame({"run": name, "aqm": name.split("-def-")[1].rsplit("-r", 1)[0],
                         "win": np.arange(nwin), "t_s": np.arange(nwin) * T_NS / 1e9,
                         "load": arr_b * 8 / (CAP_BPS * T_NS / 1e9),
                         "loss": np.divide(n_drop, n_arr, out=np.zeros(nwin), where=n_arr > 0)})
    dq = ~drop
    soj = (tr.t_deq_ns.to_numpy() - tr.t_enq_ns.to_numpy())[dq] / 1e6
    wdq = wi[dq]
    vid = tr.daddr.astype(str).isin(VID).to_numpy()[dq]
    frames = []
    for label, m in (("q_all", np.ones_like(vid)), ("q_vid", vid)):
        st = pd.DataFrame(per_window(wdq[m], soj[m], nwin, MIN_N["q"]))
        frames.append(pd.concat([base, st], axis=1).assign(sample=label))
    pub = next((rd / "publishers").iterdir())
    for f in FLOWS:
        o = pd.read_csv(pub / f"{f}-owd.csv", usecols=["bin_mono_us", "owd_mean_us"]).dropna()
        tn = o.bin_mono_us.to_numpy(dtype=np.int64) * 1000
        w = (tn - t0) // T_NS
        k = (w >= 0) & (w < nwin)
        st = pd.DataFrame(per_window(w[k], o.owd_mean_us.to_numpy()[k] / 1000, nwin, MIN_N["owd"]))
        frames.append(pd.concat([base, st], axis=1).assign(sample=f"owd_{f}"))
    return pd.concat(frames, ignore_index=True)


# ---------------- M/M/1/K theory (paper eqs. 6-8) ----------------
def mm1k(rho: float, K: int = 50, mu: float = 1.0) -> dict:
    k = np.arange(K + 1)
    p = rho ** k
    p /= p.sum()
    w = p[:K] / (1 - p[K])                 # accepted arrival sees k in system
    a = k[:K] + 1.0                         # Erlang(k+1, mu)
    e1 = (w * a / mu).sum()
    e2 = (w * a * (a + 1) / mu ** 2).sum()
    e3 = (w * a * (a + 1) * (a + 2) / mu ** 3).sum()
    m2 = e2 - e1 ** 2
    m3 = e3 - 3 * e1 * e2 + 2 * e1 ** 3
    cdf = lambda t: (w * sst.gamma.cdf(t, a, scale=1 / mu)).sum()
    gh = cdf(e1) - (1 - cdf(e1))
    grid = np.linspace(0, 3 * K / mu, 6000)
    c = np.array([cdf(t) for t in grid])
    p5, p95 = grid[np.searchsorted(c, 0.05)], grid[np.searchsorted(c, 0.95)]
    return {"load": rho, "m2": m2, "m3": m3, "skew": m3 / m2 ** 1.5, "ghat": gh,
            "pdv1": e1 - p5, "pdv2": p95 - e1, "pdv3": p95 - p5, "loss": p[K]}


def theory() -> pd.DataFrame:
    return pd.DataFrame([mm1k(r) for r in np.round(np.arange(0.05, 2.001, 0.025), 3)])


# ---------------- figures and tables ----------------
BINS = np.round(np.arange(0.0, 1.85, 0.05), 2)


def binned(df: pd.DataFrame, col: str) -> pd.DataFrame:
    d = df.dropna(subset=[col])
    d = d.assign(lb=pd.cut(d.load, BINS, labels=BINS[:-1] + 0.025))
    g = d.groupby(["aqm", "lb"], observed=True)[col]
    r = g.agg(["median", "count"]).reset_index()
    r["q25"] = g.quantile(0.25).values
    r["q75"] = g.quantile(0.75).values
    r.loc[r["count"] < 15, ["median", "q25", "q75"]] = np.nan  # sparse bins break the line
    return r


def norm(v: pd.Series) -> pd.Series:
    m = np.nanmax(np.abs(v.to_numpy()))
    return v / m if m > 0 else v


def figures(win: pd.DataFrame, th: pd.DataFrame) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # F1: theory, paper Fig. 1 a-c
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.6))
    ax[0].plot(th.load, norm(th.m2), label="m2"); ax[0].plot(th.load, norm(th.m3), label="m3")
    ax[1].plot(th.load, norm(th.m3), label="m3"); ax[1].plot(th.load, th.ghat, label="γ̂")
    ax[2].plot(th.load, norm(th.m2), "k", label="m2")
    for c in ("pdv1", "pdv2", "pdv3"):
        ax[2].plot(th.load, norm(th[c]), label=c.upper())
    for a, t in zip(ax, ["(a) m2, m3", "(b) m3 vs γ̂", "(c) m2 vs PDV1-3 (5/95 pct)"]):
        a.axhline(0, c="grey", lw=.5); a.axvline(1, c="grey", lw=.5, ls=":")
        a.set_xlabel("load"); a.set_title(t, fontsize=9); a.legend(fontsize=7)
    ax[0].set_ylabel("normalised moment")
    fig.suptitle("M/M/1/50 response time (our recomputation of paper Fig. 1)", fontsize=10)
    fig.tight_layout(); fig.savefig(OUT / "f1-theory-mm1-50.png", dpi=130); plt.close(fig)

    # F2/F3: measured, one row per AQM, same three panels; q_all and owd (shared flows)
    for samp, fname, title in (("q_all", "f2-queue-sojourn.png", "bottleneck sojourn, all packets"),
                               ("q_vid", "f3-queue-sojourn-video.png", "bottleneck sojourn, video packets"),
                               ("owd_shared", "f4-owd-video-flows.png",
                                "sender-side OWD of the 4 shared video flows")):
        d = win[win["sample"] == samp] if samp != "owd_shared" else \
            win[win["sample"].isin([f"owd_{f}" for f in FLOWS[:4]])]
        fig, ax = plt.subplots(len(AQMS), 3, figsize=(13, 2.3 * len(AQMS)), sharex=True)
        for i, q in enumerate(AQMS):
            dq = d[d.aqm == q]
            b = {c: binned(dq, c) for c in ("m2", "m3", "ghat", "pdv1", "pdv2", "pdv3")}
            x = lambda c: b[c].lb.astype(float)
            ax[i, 0].plot(x("m2"), norm(b["m2"]["median"]), ".-", label="m2")
            ax[i, 0].plot(x("m3"), norm(b["m3"]["median"]), ".-", label="m3")
            ax[i, 1].plot(x("m3"), norm(b["m3"]["median"]), ".-", label="m3")
            ax[i, 1].plot(x("ghat"), b["ghat"]["median"], ".-", label="γ̂")
            ax[i, 1].fill_between(x("ghat"), b["ghat"]["q25"], b["ghat"]["q75"], alpha=.2, color="C1")
            ax[i, 2].plot(x("m2"), norm(b["m2"]["median"]), "k.-", label="m2")
            for c in ("pdv1", "pdv2", "pdv3"):
                ax[i, 2].plot(x(c), norm(b[c]["median"]), ".-", label=c.upper())
            ax2 = ax[i, 0].twinx()
            cnt = binned(dq, "m2")
            ax2.bar(cnt.lb.astype(float), cnt["count"], width=.045, color="grey", alpha=.15)
            ax2.set_yticks([])
            ax[i, 0].set_ylabel(q, fontsize=10)
            for a in ax[i]:
                a.axhline(0, c="grey", lw=.5); a.axvline(1, c="grey", lw=.5, ls=":")
                a.set_ylim(-1.1, 1.1)
            if i == 0:
                for a, t in zip(ax[0], ["(a) m2, m3", "(b) m3 vs γ̂ (IQR band)", "(c) m2 vs PDV1-3"]):
                    a.set_title(t, fontsize=9); a.legend(fontsize=7, loc="lower left")
        for a in ax[-1]:
            a.set_xlabel("measured load per 350 ms window")
        fig.suptitle(f"Measured, {title}; median per load bin, normalised per AQM; "
                     "grey bars = windows per bin", fontsize=10)
        fig.tight_layout(); fig.savefig(OUT / fname, dpi=120); plt.close(fig)

    # F5: time excerpt per AQM (r1), like paper Fig. 5 lower parts
    fig, ax = plt.subplots(len(AQMS), 1, figsize=(12, 1.9 * len(AQMS)), sharex=True)
    for i, q in enumerate(AQMS):
        r = win[(win.run == f"v4-A2-sburst-def-{q}-r1")]
        a = r[r["sample"] == "q_all"]
        on = a.load.to_numpy() >= 1
        ax[i].fill_between(a.t_s, 0, 1, where=on, transform=ax[i].get_xaxis_transform(),
                           color="C2", alpha=.15, lw=0, label="load ≥ 1")
        ax[i].plot(a.t_s, a["mean"], "k", lw=.9, label="mean sojourn (ms)")
        ax[i].set_ylabel(f"{q}\nsojourn ms", fontsize=8)
        b = ax[i].twinx()
        for f, c in (("owd_sub-a", "C0"), ("owd_sub-ctrl", "C3")):
            g = r[r["sample"] == f].set_index("win").ghat
            b.plot(r[r["sample"] == f].t_s, g.rolling(10, min_periods=5).mean().to_numpy(), c,
                   lw=.9, label=f"γ̂ {f[4:]} (mean of 10 windows)")
        b.axhline(0, c="grey", lw=.5); b.set_ylim(-1.05, 1.05); b.set_ylabel("γ̂", fontsize=8)
        if i == 0:
            ax[i].legend(loc="upper left", fontsize=7); b.legend(loc="upper right", fontsize=7)
    ax[-1].set_xlim(0, 120); ax[-1].set_xlabel("time from first bottleneck packet (s), r1")
    fig.suptitle("Bottleneck mean sojourn (black), surge windows (green), γ̂ of shared flow "
                 "sub-a (blue) and non-shared sub-ctrl (red), first 120 s", fontsize=10)
    fig.tight_layout(); fig.savefig(OUT / "f5-time-excerpt.png", dpi=120); plt.close(fig)

    # F6: share of windows with negative skewness per load band
    fig, ax = plt.subplots(1, 3, figsize=(14, 3.6), sharey=True)
    for k, (samp, title) in enumerate((("q_all", "bottleneck sojourn, all packets"),
                                       ("owd_shared", "OWD, 4 shared video flows"),
                                       ("owd_sub-ctrl", "OWD, sub-ctrl (not shared)"))):
        d = win[win["sample"] == samp] if samp != "owd_shared" else \
            win[win["sample"].isin([f"owd_{f}" for f in FLOWS[:4]])]
        d = d.dropna(subset=["skew"])
        for j, (lo, hi, lab) in enumerate(LB):
            v = [((d.aqm == q) & (d.load >= lo) & (d.load < hi)) for q in AQMS]
            y = [(d[m]["skew"] < 0).mean() if m.sum() >= 10 else np.nan for m in v]
            ax[k].bar(np.arange(len(AQMS)) + (j - 2) * .16, y, .16, label=f"load {lab}")
        ax[k].set_xticks(range(len(AQMS)), AQMS); ax[k].axhline(.5, c="grey", lw=.5, ls=":")
        ax[k].set_title(title, fontsize=9)
    ax[0].set_ylabel("share of 350 ms windows\nwith skewness < 0"); ax[0].legend(fontsize=7)
    fig.suptitle("Paper claim: skewness > 0 below load 1, < 0 near and above 1 "
                 "(positive again only at > 1.25 with > 25 % loss)", fontsize=10)
    fig.tight_layout(); fig.savefig(OUT / "f6-skew-sign-share.png", dpi=120); plt.close(fig)


LB = [(0, .8, "<0.8"), (.8, .95, "0.8-0.95"), (.95, 1.05, "0.95-1.05"), (1.05, 1.25, "1.05-1.25"),
      (1.25, 9, ">1.25")]


def tables(win: pd.DataFrame) -> dict:
    rows = []
    for samp in ("q_all", "q_vid", "owd_shared", "owd_sub-ctrl"):
        d = win[win["sample"] == samp] if samp != "owd_shared" else \
            win[win["sample"].isin([f"owd_{f}" for f in FLOWS[:4]])]
        d = d.dropna(subset=["m2"])
        for q in AQMS:
            for lo, hi, lab in LB:
                x = d[(d.aqm == q) & (d.load >= lo) & (d.load < hi)]
                if len(x) < 10:
                    continue
                rows.append({"sample": samp, "aqm": q, "load": lab, "windows": len(x),
                             "loss_med": x.loss.median(), "mean_ms": x["mean"].median(),
                             "sd_ms": np.sqrt(x.m2).median(), "skew_med": x["skew"].median(),
                             "share_skew_neg": (x["skew"] < 0).mean(),
                             "ghat_med": x.ghat.median(), "share_ghat_neg": (x.ghat < 0).mean(),
                             "sign_agree": (np.sign(x.ghat_same) == np.sign(x.m3)).mean(),
                             "pdv1_ms": x.pdv1.median(), "pdv2_ms": x.pdv2.median(),
                             "pdv3_ms": x.pdv3.median()})
    t = pd.DataFrame(rows)
    t.to_csv(OUT / "by-load.csv", index=False, float_format="%.4g")
    # estimator fidelity: Spearman of PDVx with m2 in windows with load >= 1
    fid = []
    for samp in ("q_all", "owd_shared"):
        d = win[win["sample"] == samp] if samp != "owd_shared" else \
            win[win["sample"].isin([f"owd_{f}" for f in FLOWS[:4]])]
        for q in AQMS:
            x = d[(d.aqm == q) & (d.load >= 1.0)].dropna(subset=["m2"])
            if len(x) < 20:
                continue
            r = {"sample": samp, "aqm": q, "windows": len(x)}
            for c in ("pdv1", "pdv2", "pdv3", "pdv2p"):
                r[f"rho_{c}_m2"] = sst.spearmanr(x[c], x.m2).statistic
            r["rho_ghat_skew"] = sst.spearmanr(x.ghat_same, x["skew"]).statistic
            fid.append(r)
    pd.DataFrame(fid).to_csv(OUT / "estimator-fidelity.csv", index=False, float_format="%.3f")
    # Fcong rule (ghat < 0) per flow-window vs load >= 1 and vs standing queue (q_all mean >= 5 ms)
    rule = []
    qa = win[win["sample"] == "q_all"][["run", "win", "mean"]].rename(columns={"mean": "qmean"})
    for f in FLOWS:
        d = win[win["sample"] == f"owd_{f}"].sort_values(["run", "win"])
        for nn in (1, 10, 50):
            d[f"g{nn}"] = d.groupby("run").ghat.transform(
                lambda v: v.rolling(nn, min_periods=max(1, nn // 2)).mean())
        d = d.dropna(subset=["g1", "g10", "g50"]).merge(qa, on=["run", "win"])
        for q, nn in [(q, nn) for q in AQMS for nn in (1, 10, 50)]:
            x = d[d.aqm == q]
            for truth, tv in (("load>=1", x.load >= 1), ("queue>=5ms", x.qmean >= 5)):
                pred = x[f"g{nn}"] < 0
                rule.append({"flow": f, "aqm": q, "N": nn, "truth": truth, "windows": len(x),
                             "truth_share": tv.mean(), "pred_share": pred.mean(),
                             "recall": (pred & tv).sum() / max(tv.sum(), 1),
                             "precision": (pred & tv).sum() / max(pred.sum(), 1)})
    pd.DataFrame(rule).to_csv(OUT / "fcong-rule.csv", index=False, float_format="%.3f")
    return {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--reps", default="1-5")
    ap.add_argument("--plots-only", action="store_true")
    a = ap.parse_args()
    lo, hi = map(int, a.reps.split("-"))
    OUT.mkdir(exist_ok=True); CACHE.mkdir(parents=True, exist_ok=True)
    cache = CACHE / "windows.pkl.gz"
    if not a.plots_only:
        names = [f"v4-A2-sburst-def-{q}-r{r}" for q in AQMS for r in range(lo, hi + 1)]
        with ProcessPoolExecutor(a.jobs) as ex:
            parts = list(ex.map(one_run, names))
        pd.concat(parts, ignore_index=True).to_pickle(cache)
    win = pd.read_pickle(cache)
    th = theory()
    th.to_csv(OUT / "theory-mm1-50.csv", index=False, float_format="%.5g")
    figures(win, th)
    tables(win)
    (OUT / "meta.json").write_text(json.dumps({"runs": sorted(win.run.unique().tolist()),
                                               "T_ms": T_NS / 1e6, "cap_bps": CAP_BPS}, indent=1))


if __name__ == "__main__":
    main()
