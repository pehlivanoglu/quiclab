"""What the viewer shows, read from the files of a campaign. It measures nothing itself: labels and scores were written by
evaluation/campaign.py, the charts are the recorded series."""
from __future__ import annotations

import csv
import json
import re
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
import pyarrow.csv as pa_csv

from evaluation.scoring import grouping as S
from evaluation.scoring.detector import queue_type
from evaluation.truth import common as C
from quiclab import campaign as runner
from quiclab.config.scenario import load_scenario
from quiclab.config.schema import load_topology
from quiclab.runtime import edge_interfaces, run_finished

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
POINTS = 600             # a chart keeps the lowest and highest value of so many parts of the window
RATE_S = 0.2             # rates are means over this long
LOG_BYTES = 400_000
_LOADING = threading.Lock()

# key: (title, unit, kind, group, one series per, note)
CHARTS = {
    "latency": ("Frame latency", "ms", "line", "Client", "client", "at the time the server produced the frame; what the congestion labels are made from"),
    "missing": ("Frames that never arrived", "frames/s", "line", "Client", "client", ""),
    "buffer": ("Player buffer (model)", "ms", "line", "Client", "client", "computed in the client from the arrival times; no video is really played. Recordings from before 26 December have no values for clients whose first frame was slow"),
    "goodput": ("Received video", "Mbps", "line", "Client", "client", ""),
    "owd": ("Packet one-way delay", "ms", "line", "Sender", "client", "highest of every 5 ms"),
    "rtt": ("Round-trip time", "ms", "line", "Sender", "client", "latest sample"),
    "rate": ("Sending rate", "Mbps", "line", "Sender", "client", ""),
    "cwnd": ("Congestion window", "KB", "line", "Sender", "client", ""),
    "inflight": ("Bytes in flight", "KB", "line", "Sender", "client", ""),
    "bandwidth": ("Bandwidth estimate", "Mbps", "line", "Sender", "client", "the congestion controller's own"),
    "backlog": ("Sender queue", "KB", "line", "Sender", "client", ""),
    "age": ("Oldest frame in the sender queue", "ms", "line", "Sender", "client", ""),
    "lost": ("Lost packets (total)", "packets", "line", "Sender", "client", ""),
    "queue": ("Router queue", "packets", "line", "Routers", "link", "without the packets that only wait out the link's delay"),
    "link_rate": ("Link throughput", "Mbps", "line", "Routers", "link", ""),
    "drops": ("Router drops (total)", "packets", "line", "Routers", "link", ""),
    "traffic_sent": ("Background traffic sent", "Mbps", "line", "Background", "flow", "UDP sources; TCP flows show in the link throughput"),
    "traffic_owd": ("Background one-way delay", "ms", "line", "Background", "flow", "UDP sources, mean"),
    "cpu": ("Host CPU in use", "%", "line", "Host", "host", ""),
}


class NotFound(Exception):
    pass


def folder(root: Path, *names: str) -> Path:
    if not all(NAME.match(n) and ".." not in n for n in names):
        raise NotFound("no such name")
    path = root.joinpath(*names)
    if not path.is_dir():
        raise NotFound(f"no such folder: {'/'.join(names)}")
    return path


def _json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open() as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- campaigns and their runs

@lru_cache(4096)
def _about(run: Path, changed: tuple) -> dict:
    """Controller, queue, clients and length from the run's own configuration"""
    try:
        topo = load_topology(run / "topology.yaml")
        scen = load_scenario(run / "scenario.yaml", topo)
    except Exception as e:  # noqa: BLE001  an unreadable run is shown as such
        return {"cc": "", "queue": "", "clients": 0, "duration_s": None, "problem": f"{type(e).__name__}: {e}"}
    ccs = {p.cc_algo for p in topo.publishers.values()}
    return {"cc": ccs.pop() if len(ccs) == 1 else "mix", "queue": queue_type(topo, scen), "clients": len(topo.subscribers),
            "duration_s": scen.duration_s}


def _stamp(path: Path) -> tuple:
    return tuple((p.stat().st_mtime_ns, p.stat().st_size) for p in (path / "topology.yaml", path / "scenario.yaml") if p.exists())


def campaigns(root: Path) -> list[dict]:
    """Newest first. A run counts as evaluated only when the campaign's results hold it"""
    out = []
    now = runner.running(root / ".campaign-lock")
    for d in root.iterdir() if root.is_dir() else ():
        if not d.is_dir() or not NAME.match(d.name):
            continue
        folders = sorted(x for x in d.iterdir() if (x / "topology.yaml").exists() and NAME.match(x.name))
        if not folders:
            continue
        path = d / "evaluation" / "results.json"
        results = _json(path) or {}
        health = {h["run_id"]: h for h in results.get("health", [])}
        runs = []
        for x in folders:
            h, done = health.get(x.name), run_finished(x)
            made = (x / "events.csv").stat().st_mtime if (x / "events.csv").exists() else x.stat().st_mtime
            runs.append({"run": x.name, "config": re.sub(r"-r\d+$", "", x.name), "made": made, **_about(x, _stamp(x)),
                         "status": "not finished" if not done else h["status"] if h else "not evaluated",
                         "warnings": len(h["warnings"]) if h else 0,
                         "remade": bool(h and path.stat().st_mtime < made)})
        out.append({"campaign": d.name, "made": max(r["made"] for r in runs), "evaluated": results.get("made"), "runs": runs,
                    "status": runner.read_status(d) if (d / "status.json").exists() else {}, "running": bool(now) and d.name in now})
    return sorted(out, key=lambda c: -c["made"])


def results(root: Path, campaign: str) -> dict:
    d = folder(root, campaign)
    r = _json(d / "evaluation" / "results.json")
    if r is None:
        raise NotFound(f"not evaluated yet: .venv/bin/python -m evaluation.campaign {d}")
    r["files"] = sorted(p.name for p in (d / "evaluation").glob("*.csv"))
    return r


# ---------------------------------------------------------------- one run

def _times(run: Path) -> tuple[float, float, float]:
    """(unix us, monotonic us of run time 0, end of the run in s)"""
    ev = rows(run / "events.csv")
    if not ev or ev[0]["event"] != "epoch":
        raise NotFound(f"{run.name}: no recorded events")
    at = float(ev[0]["applied_s"]) * 1e6
    end = next((float(e["applied_s"]) for e in ev if e["event"] == "end"), None)
    if end is None:
        end = max(float(e["applied_s"]) for e in ev if e["applied_s"])
    return int(ev[0]["applied_unix_ns"]) / 1e3 - at, int(ev[0]["applied_mono_ns"]) / 1e3 - at, end


def _mbps(link) -> float | None:
    return link.bandwidth_mbps


def topology(run: Path) -> dict:
    topo = load_topology(run / "topology.yaml")
    scen = load_scenario(run / "scenario.yaml", topo)
    nodes = [{"id": r, "role": "router", "note": q.aqm.value if (q := scen.router_queue(r)).aqm else ""} for r in topo.routers]
    nodes += [{"id": s, "role": "switch", "note": ""} for s in topo.switches]
    nodes += [{"id": p, "role": "publisher", "note": x.cc_algo} for p, x in topo.publishers.items()]
    nodes += [{"id": s, "role": "client", "note": ""} for s in topo.subscribers]
    if topo.traffic is not None:
        nodes += [{"id": e.id, "role": "traffic", "note": ""} for e in (*topo.traffic.senders, *topo.traffic.receivers)]
    links = []
    for link in topo.links:
        fwd, rev = scen.initial_link(link.from_, link.to)
        links.append({"source": link.from_, "target": link.to, **{side: {k: getattr(x, k, None) for k in ("bandwidth_mbps", "delay_ms", "jitter_ms", "loss_pct")}
                                                                 for side, x in (("forward", fwd), ("reverse", rev))}})
    return {"nodes": nodes, "links": links}


def group_spans(run: Path, method: str, end: float) -> list[dict]:
    """A method's answers over time: per client, stretches with the same group. An answer counts from the end of its window"""
    found = S.read_answers(run, method)
    out: list[dict] = []
    last: dict[str, dict] = {}
    for i, (t, label) in enumerate(found):
        until = found[i + 1][0] if i + 1 < len(found) else end
        if t >= end:
            break
        for group in S.clusters(label):
            members = ";".join(sorted(group))
            for c in group:
                p = last.get(c)
                if p and p["group"] == members and p["t_end"] == t:
                    p["t_end"] = until
                else:
                    last[c] = {"client": c, "t_start": t, "t_end": until, "group": members}
                    out.append(last[c])
    return out


def run_info(root: Path, campaign: str, name: str) -> dict:
    run = folder(root, campaign, name)
    if not (run / "topology.yaml").exists():
        raise NotFound(f"{name} is not a run")
    if problem := _about(run, _stamp(run)).get("problem"):
        raise NotFound(f"the configuration of this run cannot be read. {problem}")
    stored = (_json(run.parent / "evaluation" / "runs" / f"{name}.json") or {}).get("result", {})
    evaluated = bool(stored.get("detector"))
    truth = run / "truth"
    out = {"campaign": campaign, "run": name, **_about(run, _stamp(run)), "finished": run_finished(run), "evaluated": evaluated,
           "health": stored.get("health"), "topology": topology(run), "folder": str(run)}
    out["clients_list"] = list(load_topology(run / "topology.yaml").subscribers)
    try:
        end = _times(run)[2]
    except NotFound:
        return out | {"end": 0, "charts": [], "events": [], "plan": [], "methods": []}
    plan = (_json(run.parent / "_gen" / f"{name}-plan.json") or {}).get("events", [])
    out |= {"end": end, "charts": [{"key": k, "title": c[0], "unit": c[1], "kind": c[2], "group": c[3], "per": c[4], "note": c[5]} for k, c in CHARTS.items()],
            "events": [{k: e[k] for k in ("event", "at_s", "applied_s", "target", "detail", "label", "status", "error")} for e in rows(run / "events.csv")],
            "plan": plan, "logs": sorted(p.name for p in (run / "logs").glob("*.log")), "methods": []}
    if not evaluated:
        return out

    def spans(name, *keys):
        return [{k: float(r[k]) if k.startswith("t_") else r[k] for k in keys} for r in rows(truth / name)]
    alarm_files, others = sorted((run / "detector").glob("*.csv")), stored.get("other_detectors", {})
    out |= {"detector_name": next((f.stem for f in alarm_files if f.stem not in others), ""), "other_detectors": others,
            "labels": spans("congestion-timeline.csv", "client_id", "t_start", "t_end", "label"),
            "parts": spans("congestion-cause-parts.csv", "client_id", "t_start", "t_end", "cause"),
            "links": spans("congestion-links.csv", "client_id", "t_start", "t_end", "link"),
            "true_groups": spans("congestion-groups.csv", "t_start", "t_end", "link", "clients"),
            "alarms": {f.stem: [{"client": r["client_id"], "t_on": float(r["t_on"]), "t_off": float(r["t_off"])} for r in rows(f)]
                       for f in alarm_files},
            "clients_table": rows(truth / "congestion-clients.csv"), "episodes": stored["episodes"], "detector": stored["detector"],
            "false_alarms": stored.get("false_alarms", []), "false_alarm_run": stored.get("false_alarm_run"),
            "grouping": stored["grouping"], "groups": stored["groups"], "plan_check": stored["events"], "method_faults": stored["methods"],
            "methods": [m for m, why in stored["methods"].items() if not why]}
    return out


def run_groups(root: Path, campaign: str, name: str, method: str) -> list[dict]:
    run = folder(root, campaign, name)
    if not NAME.match(method):
        raise NotFound("no such method")
    try:
        return group_spans(run, method, _times(run)[2])
    except FileNotFoundError as e:
        raise NotFound(str(e)) from None


# ---------------------------------------------------------------- series

def _columns(path: Path, *names: str) -> list[np.ndarray] | None:
    if not path.exists():
        return None
    try:
        t = pa_csv.read_csv(path, convert_options=pa_csv.ConvertOptions(include_columns=list(names), column_types=dict.fromkeys(names, "float64")))
    except Exception:  # noqa: BLE001  empty file, or a file still being written
        return None
    return [t[n].to_numpy(zero_copy_only=False) for n in names]


def _rate(t: np.ndarray, amount: np.ndarray, end: float) -> tuple[np.ndarray, np.ndarray]:
    """Amounts at times -> per second, over RATE_S"""
    n = max(1, int(np.ceil(end / RATE_S)))
    keep = (t >= 0) & (t < n * RATE_S)
    total = np.bincount((t[keep] / RATE_S).astype(int), amount[keep], n)
    return (np.arange(n) + 0.5) * RATE_S, total / RATE_S


def _counter(t: np.ndarray, total: np.ndarray, end: float) -> tuple[np.ndarray, np.ndarray]:
    grid = np.arange(0, end + RATE_S, RATE_S)
    grid = grid[(grid >= t[0]) & (grid <= t[-1])] if len(t) else grid[:0]
    return (grid[1:] + grid[:-1]) / 2, np.diff(np.interp(grid, t, total)) / RATE_S


def _client(run: Path, key: str, sid: str, unix: float, end: float):
    pub = next(iter((run / "publishers").glob(f"*/{sid}-frames.csv")), None)
    if pub is None:
        return None
    side = lambda x: pub.with_name(f"{sid}-{x}.csv")  # noqa: E731
    if key in ("latency", "missing"):
        sent, got = _columns(pub, "index", "send_us"), _columns(run / "clients" / f"{sid}-frames.csv", "index", "recv_us")
        if sent is None or got is None:
            return None
        order = np.argsort(sent[0])
        index, send = sent[0][order], sent[1][order]
        at = dict(zip(got[0], got[1]))
        recv = np.array([at.get(i, np.nan) for i in index])
        t = (send - unix) / 1e6
        if key == "latency":
            return t, (recv - send) / 1e3
        gone = t[np.isnan(recv)]
        dropped = _columns(side("drops"), "index", "t_us", "age_us")
        if dropped is not None:                                  # a cancelled frame can be missing in the list of the produced ones
            other = ~np.isin(dropped[0], index)
            gone = np.concatenate([gone, ((dropped[1] - dropped[2] - unix) / 1e6)[other]])
        return _rate(gone, np.ones(len(gone)), end)
    if key in ("buffer", "goodput"):
        x = _columns(run / "clients" / f"{sid}-playback.csv", "t_us", "buffer_ms", "bytes")
        if x is None:
            return None
        t = (x[0] - unix) / 1e6
        if key == "buffer" and len(t) and not x[1][len(t) // 10:].any():
            return None                                          # stuck: a fault of the client before 2026-12-26 (docs/repo-clean-fix.md, step 11)
        return (t, x[1]) if key == "buffer" else _scaled(_counter(t, x[2], end), 8e-6)
    if key == "owd":
        x = _columns(side("owd"), "t_us", "owd_max_us")
        return None if x is None else ((x[0] - unix) / 1e6, x[1] / 1e3)
    column, scale = {"rtt": ("latest_rtt_us", 1e-3), "rate": ("bytes_sent", 8e-6), "cwnd": ("cwnd_bytes", 1e-3), "inflight": ("inflight_bytes", 1e-3),
                     "bandwidth": ("bw_est_bps", 1e-6), "backlog": ("backlog_bytes", 1e-3), "age": ("oldest_frame_age_us", 1e-3),
                     "lost": ("lost_packets", 1)}[key]
    x = _columns(side("cc"), "t_us", column)
    if x is None:
        return None
    t = (x[0] - unix) / 1e6
    return _scaled(_counter(t, x[1], end) if key == "rate" else (t, x[1]), scale)


def _scaled(series, scale: float):
    return series[0], series[1] * scale


def _links(run: Path, key: str, mono: float, end: float) -> dict:
    if key == "queue":
        return {C.hop_name(h): (q.t, q.q) for h, q in C.load(run).queues.items()}
    topo = load_topology(run / "topology.yaml")
    on_paths = {h for hops in C.load(run).flows.values() for h in hops}
    out = {}
    for e in edge_interfaces(topo):
        for a, b, iface in ((e.a, e.b, e.a_iface), (e.b, e.a, e.b_iface)):
            x = _columns(run / "router-metrics" / a / f"{iface}.csv", "timestamp_mono_ns", "transmitted_bytes", "drops") if (a, b) in on_paths else None
            if x is not None:
                t = (x[0] / 1e3 - mono) / 1e6
                keep = (t >= 0) & (t <= end)
                out[C.hop_name((a, b))] = _scaled(_rate(t[keep], x[1][keep], end), 8e-6) if key == "link_rate" else (t[keep], np.cumsum(x[2][keep]))
    return out


def _load(run: Path, key: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    unix, mono, end = _times(run)
    per = CHARTS[key][4]
    if per == "client":
        out = {sid: _client(run, key, sid, unix, end) for sid in load_topology(run / "topology.yaml").subscribers}
    elif per == "link":
        out = _links(run, key, mono, end)
    elif key == "cpu":
        x = _columns(run / "host-cpu.csv", "mono_ns", "idle")
        out = {"host": None if x is None else ((x[0] / 1e3 - mono) / 1e6, 100 * (1 - x[1]))}
    else:
        out = {}
        suffix = "-sent5" if key == "traffic_sent" else "-recv"
        for f in sorted((run / "traffic").glob(f"*{suffix}.csv")):
            x = _columns(f, "t_us", *(("sent_bytes",) if key == "traffic_sent" else ("owd_mean_us", "packets")))
            if x is None:
                continue
            t = (x[0] - unix) / 1e6
            out[f.stem.removesuffix(suffix)] = _scaled(_rate(t, x[1], end), 8e-6) if key == "traffic_sent" else (t, np.where(x[2] > 0, x[1] / 1e3, np.nan))
    return {k: v for k, v in out.items() if v is not None}


@lru_cache(64)
def _kept(run: Path, key: str, changed: int) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    return _load(run, key)


def _series(run: Path, key: str, changed: int) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    with _LOADING:                                               # two requests must not read the same files at the same time
        return _kept(run, key, changed)


def thin(t: np.ndarray, x: np.ndarray, start: float, end: float) -> list[list]:
    """The points of a window with one neighbour on each side. Of too many, the lowest and highest of every part are kept, so no peak
    is lost. None: no value there"""
    if not len(t):
        return []
    a, b = max(0, int(np.searchsorted(t, start)) - 1), int(np.searchsorted(t, end, side="right")) + 1
    t, x = t[a:b], x[a:b]
    if len(t) > 2 * POINTS:
        keep = {0, len(t) - 1}
        for part in np.array_split(np.arange(len(t)), POINTS):
            v = x[part]
            good = np.isfinite(v)
            if good.any():
                keep |= {int(part[np.nanargmin(np.where(good, v, np.nan))]), int(part[np.nanargmax(np.where(good, v, np.nan))])}
            if not good.all():
                keep.add(int(part[np.argmin(good)]))
        i = np.array(sorted(keep))
        t, x = t[i], x[i]
    return [[round(float(p), 4), round(float(v), 4) if np.isfinite(v) else None] for p, v in zip(t, x)]


def charts(root: Path, campaign: str, name: str, keys: list[str], start: float, end: float, clients: set[str] | None = None) -> dict:
    run = folder(root, campaign, name)
    changed = (run / "events.csv").stat().st_mtime_ns if (run / "events.csv").exists() else 0
    out = {}
    for key in keys:
        if key not in CHARTS:
            raise NotFound(f"no chart {key}")
        series = _series(run, key, changed)
        out[key] = [{"name": n, "points": thin(t, x, start, end)} for n, (t, x) in series.items()
                    if CHARTS[key][4] != "client" or clients is None or n in clients]
    return out


def log(root: Path, campaign: str, name: str, file: str) -> str:
    run = folder(root, campaign, name)
    path = run / "logs" / file
    if not NAME.match(file) or not path.is_file():
        raise NotFound("no such log")
    data = path.read_bytes()
    cut = f"[only the last {LOG_BYTES // 1000} kB of {len(data) // 1000} kB]\n" if len(data) > LOG_BYTES else ""
    return cut + data[-LOG_BYTES:].decode(errors="replace")


def result_file(root: Path, campaign: str, file: str) -> bytes:
    path = folder(root, campaign) / "evaluation" / file
    if not NAME.match(file) or path.suffix != ".csv" or not path.is_file():
        raise NotFound("no such file")
    return path.read_bytes()
