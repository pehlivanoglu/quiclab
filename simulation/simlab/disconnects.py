#!/usr/bin/env python3
"""Client-disconnect report of simulation runs (user standing rule 2026-11-20; TCP stand-in and QUIC). Read-only on
the run folders: writes only the --md / --json files it is given.

    nice -n 19 .venv/bin/python3 simulation/simlab/disconnects.py <run dir> [<run dir> ...] [--md out.md] [--json out.json]

Background: on the testbed two validation runs (FB-LOAD, pfifo) lost 9 and 11 of 16 clients in 30 s surges at 2.5x
capacity (connection errors, Stateless Reset) and no health check noticed. This is a REPORTED item, never a gate: no
limit, no run is marked invalid (the user decides).

Per client, from the records every build writes:
  planned window  [join_s, leave_s] of its plan.txt "video" record (leave_s -1: the run's duration_s)
  receives        clients/<sid>-frames.csv recv_us (frames completely received), on the run clock (events.csv epoch)
  sender          publishers/<pub>/<sid>-cc.csv: the sender's stats rows run until its flow finishes
  transport close logs/quicsim.log lines "quicsim close: ..." (the QUIC build since 2026-11-20). The TCP stand-in
                  writes no close record: cause "not recorded"
A client is counted as disconnected when (a) its last frame arrives more than END_TOL_S before its planned end
("stopped receiving", which covers a connection that ended or stalled without recovering), or (b) it never received a
frame, or (c) the transport logged a close before the planned end. Absent share: (planned end - last frame) /
(planned end - join). A receive gap of at least GAP_S that ended (data came back) is listed apart as "recovered
stall", not a disconnect. Neither simulated stack reconnects (README / report text), so "reconnected" is always "no";
data coming back after a gap is the same connection recovering.
Near misses (user 2026-11-20): clients that came within one retransmission timeout of being dropped.
  TCP stand-in  ns-3 drops the connection at the 7th timeout in a row without a new ACK (DataRetries 6), so a near
                miss is a chain of 6. Not logged by the build: estimated from the sender's ACK records (-acks.csv): in
                an ACK gap g, the number of back-to-back timeouts that fit is floor(log2(g / RTO + 1)) with RTO taken as
                its lower bound max(min_rto_ms of the plan, srtt before the gap). The real RTO (srtt + 4 rttvar) is
                larger, so the count is an UPPER bound.
  QUIC          CORRECTED 2026-11-21: picoquic does NOT disconnect at the 10th timeout in a row (loss_recovery.c:466-511
                at the pinned commit only fails the path tuple and logs); the effective close is the 30 s idle timer.
                The chain-of-9 rule below is therefore not "one timeout from a drop"; a new QUIC near-miss definition
                is the user's decision (reports/sim-disconnects/README.md section 6). Until then: a near miss is a chain of
                9; read exactly from the "quicsim rto_chain:" lines the QUIC build writes (since 2026-11-20).
"""
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

END_TOL_S = 2.0    # (P) last frame earlier than planned end - 2 s: stopped receiving (frames in flight at the end < 1 s)
GAP_S = 2.0        # (P) receive gaps listed as "recovered stall" (video frames every 33 ms; normal gaps < 1 s)
TCP_NEAR = 6       # ns-3 TcpSocket DataRetries: the next timeout drops the connection
QUIC_NEAR = 9      # (kept for the TCP-era limits record only; QUIC has no near-miss label since 2026-11-21)
QUIC_IDLE_S = 30.0  # picoquic idle timeout, both ends (README Deviations): the close that remains (correction 2026-11-21)
CLOSE_RE = re.compile(r"^quicsim close: (.*)$")
CHAIN_RE = re.compile(r"^quicsim rto_chain: (.*)$")


def _z(p: Path) -> Path:
    """p, or p.zst when only the compressed form exists (stage C W1 compresses files >= 64 kB after scoring)."""
    z = p.with_name(p.name + ".zst")
    return z if not p.exists() and z.exists() else p


def _exists(p: Path) -> bool:
    return _z(p).exists()


def _bytes(p: Path) -> bytes:
    q = _z(p)
    if q.suffix == ".zst":
        return subprocess.run(["zstd", "-dcq", str(q)], capture_output=True, check=True).stdout
    return q.read_bytes()


def _text(p: Path) -> str:
    return _bytes(p).decode(errors="replace")


def _csv(p: Path, **kw) -> pd.DataFrame:
    q = _z(p)
    return pd.read_csv(io.BytesIO(_bytes(q)), **kw) if q.suffix == ".zst" else pd.read_csv(q, **kw)


def kv(line: str) -> dict:
    return dict(x.split("=", 1) for x in line.split() if "=" in x)


def plan(rd: Path) -> tuple[dict, list[dict]]:
    run, vids = {}, []
    for ln in _text(rd / "sim" / "plan.txt").splitlines():
        if ln.startswith("run "):
            run = kv(ln)
        elif ln.startswith("video "):
            vids.append(kv(ln))
    return run, vids


def tcp_chains(acks: Path, e0_mono_us: float, min_rto_s: float) -> list[dict]:
    """Estimated timeout chains of >= TCP_NEAR in a row (upper bound) from the sender's ACK record gaps."""
    if not _exists(acks):
        return []
    a = _csv(acks, usecols=["mono_us", "srtt_us"])
    if len(a) < 2:
        return []
    t = a["mono_us"].to_numpy(float)
    g = np.diff(t) / 1e6
    rto = np.maximum(min_rto_s, a["srtt_us"].to_numpy(float)[:-1] / 1e6)
    k = np.floor(np.log2(g / rto + 1)).astype(int)
    return [{"from_s": round((t[i] - e0_mono_us) / 1e6, 3), "gap_s": round(float(g[i]), 3), "timeouts": int(k[i])}
            for i in np.flatnonzero(k >= TCP_NEAR)]


def epochs_us(rd: Path) -> tuple[float, float]:
    """(unix, mono) microseconds of run time 0."""
    ev = _csv(rd / "events.csv", nrows=1)
    assert ev["event"][0] == "epoch"
    off = float(ev["applied_s"][0]) * 1e6
    return int(ev["applied_unix_ns"][0]) / 1e3 - off, int(ev["applied_mono_ns"][0]) / 1e3 - off


def logged(rd: Path, e0: float, rx: re.Pattern) -> dict:
    """sid -> list of events of one kind logged by the QUIC build (close, rto_chain; since 2026-11-20)."""
    out = {}
    log = rd / "logs" / "quicsim.log"
    if not _exists(log):
        return out
    for ln in _text(log).splitlines():
        m = rx.match(ln)
        if m:
            d = kv(m.group(1))
            d["t_s"] = round((float(d.pop("unix_us")) - e0) / 1e6, 3) if "unix_us" in d else None
            out.setdefault(d.get("sid", "?"), []).append(d)
    return out


def scan(rd: Path) -> dict:
    run, vids = plan(rd)
    duration = float(run["duration_s"])
    min_rto = float(run.get("min_rto_ms", 200)) / 1e3
    e0, m0 = epochs_us(rd)
    pubs = rd / "publishers"
    pub = next(pubs.iterdir()) if pubs.exists() else None
    transport = "quic" if (rd / "sim" / "meta.json").exists() and \
        json.loads((rd / "sim" / "meta.json").read_text()).get("transport", {}).get("kind") == "quic" else "tcp"
    closed = logged(rd, e0, CLOSE_RE)
    chains = logged(rd, e0, CHAIN_RE)
    has_log = _exists(rd / "logs" / "quicsim.log")
    clients, disc, stalls, near = [], [], [], []
    for v in vids:
        sid = v["sid"]
        join = float(v.get("join_s", 0))
        leave = float(v.get("leave_s", -1))
        end = leave if leave >= 0 else duration
        f = rd / "clients" / f"{sid}-frames.csv"
        t = (_csv(f, usecols=["recv_us"])["recv_us"].to_numpy(float) - e0) / 1e6 if _exists(f) else np.array([])
        t.sort()
        sender_end = None
        if pub is not None and _exists(pub / f"{sid}-cc.csv"):
            cc = _csv(pub / f"{sid}-cc.csv", usecols=["t_us"])
            if len(cc):
                sender_end = round((float(cc["t_us"].iloc[-1]) - e0) / 1e6, 3)
        cl = [c for c in closed.get(sid, []) if c.get("t_s") is None or c["t_s"] < end - END_TOL_S]
        rec = {"sid": sid, "join_s": join, "planned_end_s": end, "frames": int(len(t)),
               "first_s": round(float(t[0]), 3) if len(t) else None, "last_s": round(float(t[-1]), 3) if len(t) else None,
               "sender_end_s": sender_end, "closes": closed.get(sid, [])}
        if len(t) > 1:
            g = np.diff(t)
            big = np.flatnonzero(g >= GAP_S)
            rec["max_gap_s"] = round(float(g.max()), 3)
            for k in big:
                stalls.append({"sid": sid, "from_s": round(float(t[k]), 3), "to_s": round(float(t[k + 1]), 3),
                               "gap_s": round(float(g[k]), 3)})
        if transport == "tcp":
            ch = tcp_chains(pub / f"{sid}-acks.csv", m0, min_rto) if pub is not None else []
            if ch:
                near.append({"sid": sid, "how": "estimated (upper bound)", "max_timeouts": max(c["timeouts"] for c in ch),
                             "chains": ch})
        else:   # user 2026-11-21, option (a): no near-miss label for QUIC; chain = severity count + longest silence
            ch = chains.get(sid, [])
            sil_srv = 0.0
            if pub is not None and _exists(pub / f"{sid}-acks.csv"):
                ta = np.sort(_csv(pub / f"{sid}-acks.csv", usecols=["mono_us"])["mono_us"].to_numpy(float) - m0) / 1e6
                ta = ta[(ta >= join) & (ta <= end)]
                sil_srv = float(np.diff(ta).max()) if len(ta) > 1 else 0.0
            sil = max(sil_srv, rec.get("max_gap_s", 0.0))
            rec.update(rto_chain_max=max((int(c["timeouts"]) for c in ch), default=0), silence_s=round(sil, 3),
                       silence_sender_s=round(sil_srv, 3), silence_share_idle=round(sil / QUIC_IDLE_S, 4))
            if ch:
                near.append({"sid": sid, "how": "logged (severity, no near-miss label)",
                             "max_timeouts": rec["rto_chain_max"], "silence_s": rec["silence_s"],
                             "silence_share_idle": rec["silence_share_idle"],
                             "chains": [{"from_s": c["t_s"], "timeouts": int(c["timeouts"])} for c in ch]})
        clients.append(rec)
        why = None
        if not len(t):
            why = "no frame received"
        elif end - t[-1] > END_TOL_S:
            why = "stopped receiving"
        elif cl:
            why = "transport close before planned end"
        if why:
            last = float(t[-1]) if len(t) else join
            if cl:
                cause = "; ".join(f"{c.get('side', '?')} {c.get('event', '?')} local_error={c.get('local_error', '?')} "
                                  f"remote_error={c.get('remote_error', '?')} at {c.get('t_s')} s" for c in cl)
            elif transport == "tcp":
                cause = "not recorded (the TCP stand-in writes no close record)"
            else:
                cause = "no transport close logged" if _exists(rd / "logs" / "quicsim.log") else "no log"
            disc.append({"sid": sid, "what": why, "last_frame_s": round(last, 3) if len(t) else None,
                         "sender_end_s": sender_end, "cause": cause, "reconnected": "no (the stack has no reconnect)",
                         "absent_share": round((end - last) / (end - join), 4) if end > join else None})
    quic = transport == "quic"
    sil = max((c.get("silence_s", 0.0) for c in clients), default=0.0) if quic else None
    return {"run": str(rd), "transport": transport, "duration_s": duration, "clients": len(vids),
            "disconnected": len(disc), "disconnects": disc, "recovered_stalls": stalls,
            "near_misses": None if quic else len(near), "near": near,
            **({"rto_chains": len(near), "silence_max_s": sil, "silence_max_share_idle": round(sil / QUIC_IDLE_S, 4)}
               if quic else {}),
            "near_source": ("estimated from ACK gaps, upper bound" if transport == "tcp"
                            else "logged" if has_log else "no log"),
            "limits": {"end_tol_s": END_TOL_S, "gap_s": GAP_S, "near_tcp_timeouts": TCP_NEAR, "near_quic_timeouts": QUIC_NEAR},
            "max_gap_s": max((c.get("max_gap_s", 0) for c in clients), default=0), "per_client": clients}


def summary(r: dict) -> dict:
    """The health-lite item: reported, never a failure (ok None)."""
    return {"ok": None, "reported_only": True, "clients": r["clients"], "disconnected": r["disconnected"],
            "which": [f"{d['sid']} {d['what']} last frame {d['last_frame_s']} s, absent {d['absent_share']}, "
                      f"cause: {d['cause']}" for d in r["disconnects"]][:20],
            "recovered_stalls": len(r["recovered_stalls"]), "max_gap_s": r["max_gap_s"],
            "near_misses": r["near_misses"], "near_source": r["near_source"],
            "near_which": [f"{n['sid']} {n['max_timeouts']} timeouts" for n in r["near"]][:20], "limits": r["limits"],
            **({k: r[k] for k in ("rto_chains", "silence_max_s", "silence_max_share_idle")} if r["transport"] == "quic" else {})}


def markdown(rows: list[dict]) -> str:
    out = [f"Rule: user 2026-11-20 (reported, never a gate). Reporting limits (accepted by the user 2026-11-20, "
           f"reporting only): disconnected = last frame more than {END_TOL_S:g} s before the planned end, or no frame, or "
           f"a transport close before it; recovered stall = a receive gap of at least {GAP_S:g} s after which data came "
           f"back (same connection). Near miss (TCP only) = one retransmission timeout from being dropped: {TCP_NEAR} timeouts "
           f"in a row (estimated from ACK gaps, upper bound). QUIC (user 2026-11-21, option (a)): no near-miss label; the "
           f"longest logged timeout chain (>= 5) as a severity count, and the longest silence per client (sender: no ACK "
           f"from the client; client: no complete frame) and its share of the {QUIC_IDLE_S:g} s idle timeout, which is the "
           f"close picoquic applies (it does not disconnect on a timeout count). Neither stack reconnects.", "",
           "| run | transport | clients | disconnected | which (last frame s, absent share, cause) | near misses (which: timeouts in a row) | recovered stalls | max receive gap s |",
           "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        which = "; ".join(f"{d['sid']} ({d['last_frame_s']}, {d['absent_share']}, {d['cause']})" for d in r["disconnects"]) or "-"
        st = "; ".join(f"{s['sid']} {s['from_s']}-{s['to_s']}" for s in r["recovered_stalls"][:6]) or "-"
        if len(r["recovered_stalls"]) > 6:
            st += f" (+{len(r['recovered_stalls']) - 6})"
        name = "/".join(Path(r["run"]).parts[-2:])
        if r["transport"] == "quic":   # option (a), user 2026-11-21: severity count + longest silence, no label
            nm = (f"no label; timeout chains >= 5: {r['rto_chains']}"
                  + (" (" + ", ".join(f"{n['sid']} {n['max_timeouts']}" for n in r["near"][:8]) + ")" if r["near"] else "")
                  + f"; longest silence {r['silence_max_s']} s = {100 * r['silence_max_share_idle']:.1f} % of {QUIC_IDLE_S:g} s idle")
        else:
            nm = f"{r['near_misses']}" + (": " + ", ".join(f"{n['sid']} {n['max_timeouts']}" for n in r["near"][:8])
                                           + (f" (+{len(r['near']) - 8})" if len(r["near"]) > 8 else "") if r["near"] else "")
        if r["near_source"] == "no log":
            nm += " (no log)"
        out.append(f"| {name} | {r['transport']} | {r['clients']} | {r['disconnected']} | {which} | {nm} | {st} | {r['max_gap_s']} |")
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    md = argv[argv.index("--md") + 1] if "--md" in argv else None
    js = argv[argv.index("--json") + 1] if "--json" in argv else None
    runs = [Path(a) for a in argv if not a.startswith("--") and a not in (md, js)]
    rows = [scan(rd) for rd in runs]
    text = markdown(rows)
    if md:
        Path(md).write_text(text)
    if js:
        Path(js).write_text(json.dumps([{k: v for k, v in r.items() if k != "per_client"} for r in rows], indent=1) + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
