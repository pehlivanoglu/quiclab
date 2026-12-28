"""Evaluate a campaign: ground truth, detector, grouping methods and their scores for every run. The one way to get results.

    .venv/bin/python -m evaluation.campaign .runs/<campaign> [--jobs 4]

Per run it writes <run>/truth/, <run>/detector/ and <run>/baselines/ (the recording itself is not touched), then
<campaign>/evaluation/
  results.json   everything the viewer shows (evaluation/viewer)
  *.csv          the same tables, for the paper
It measures nothing itself: labels and scores come from evaluation/truth and evaluation/scoring. A run is computed again only
when its recording or the evaluation code has changed. Runs that are no sound recording are listed and left out.
Rules (user, 2026-12-26): every number says how many runs it comes from; from MIN_CONFIGS configurations on it has a 95 %
interval, from drawing configurations again, not single congestions; chance and answers that know nothing stand beside.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import io
import json
import re
import sys
import time
import warnings as python_warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from evaluation import abr
from evaluation.scoring import detector as D
from evaluation.scoring import false_alarms as F
from evaluation.scoring import grouping as S
from evaluation.scoring import harm as H
from evaluation.truth import cause as K
from evaluation.truth import common as C
from evaluation.truth import congestion as G
from evaluation.truth import groups as T
from quiclab import recording
from quiclab.config.scenario import load_scenario
from quiclab.config.schema import load_topology
from quiclab.runtime import code_version, run_finished

ROOT = Path(__file__).resolve().parents[1]
CODE = ("evaluation/campaign.py", "evaluation/abr.py", "evaluation/truth", "evaluation/scoring", "evaluation/detector", "evaluation/baselines/sbd",
        "evaluation/baselines/flowmate", "evaluation/baselines/run_reader.py")
DETECTORS = ("gcc", "gcc_30ms")                                  # files of evaluation/detector; the first one is the main detector
BY_DETECTOR = ("detector", "episodes", "false_alarms", "false_alarm_run")          # of a run, for every detector
METHODS = ("dcw-oracle", "rmcat_sbd-oracle", "dc_sbd-oracle", "rfc8382", "hayes", "flowmate")
MIN_CONFIGS = 8          # below that an interval from the configurations themselves would say too little
DRAWS = 2000
GB_PER_CLIENT_S = 1.1e-4  # memory for one run: 1.9 GB with 100 clients and 180 s, 3.5 GB with 1000 clients and 36 s (2026-12-26)
MEMORY_SHARE = 0.8       # of the free memory
OLD = "older recording: network settings and code version were not written down"
CONGESTION = ("run_id", "config", "cc", "queue", "start", "congestions", "congested_s", "median_s", "watched_s")
HEALTH = ("run_id", "status", "fault", "warnings", "commit", "changed_files")
EVENTS = ("run_id", "event", "what", "start_s", "end_s", "expected", "congested", "missing", "unexpected")


def code_hash() -> str:
    h = hashlib.sha256()
    for name in CODE:
        path = ROOT / name
        for f in sorted(path.rglob("*.py")) if path.is_dir() else [path]:
            if not f.name.startswith("test_"):
                h.update(f.read_bytes())
    return h.hexdigest()[:16]


def recording_id(run: Path) -> list:
    """Changes when the run was made again"""
    return [(f, (run / f).stat().st_mtime_ns, (run / f).stat().st_size) for f in ("events.csv", "scenario.yaml", "topology.yaml")]


def plan_events(run: Path) -> list[dict]:
    path = run.parent / "_gen" / f"{run.name}-plan.json"
    return json.loads(path.read_text())["events"] if path.exists() else []


def answers(run: Path) -> dict[str, str]:
    """Run every grouping method; {method: why it has no answer, or ""}"""
    from evaluation.baselines.flowmate import flowmate
    from evaluation.baselines.sbd import sbd_baselines, sbdfix
    out = {}
    for names, work in ((METHODS[:3], lambda: sbd_baselines.run_methods(run, "oracle", 0.005, 0.8, list(sbd_baselines.METHODS))),
                        (METHODS[3:5], lambda: sbdfix.write(run)), (METHODS[5:], lambda: flowmate.write(run))):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                work()
            out |= dict.fromkeys(names, "")
        except (Exception, SystemExit) as e:  # noqa: BLE001  a method that cannot handle a run must not end the evaluation
            out |= dict.fromkeys(names, f"{type(e).__name__}: {e}")
    return out


def congestion_rows(run: Path, base: dict, detector_rows: list[dict], episodes: list[dict]) -> list[dict]:
    """Congestions of the shared clients by what started them. ctrl shares nothing and is left out"""
    mine = [e for e in episodes if not e["client_id"].endswith("ctrl")]
    _, clients, _ = G.compute(run)
    watched = sum(float(c[k]) for c in clients if c["status"] == "labelled" and not c["client_id"].endswith("ctrl")
                  for k in ("congested_s", "ambiguous_s", "clear_s"))
    out = []
    for start in D.CAUSES:
        x = [e for e in mine if e["start"] == start]
        out.append(base | {"start": start, "congestions": len(x), "congested_s": sum(e["congested_s"] for e in x),
                           "median_s": float(np.median([e["congested_s"] for e in x])) if x else "", "watched_s": watched})
    return out


def event_rows(run: Path, events: list[dict], episodes: list[dict]) -> list[dict]:
    """The plan against the labels: who was congested from the start of an event to 1 s after it"""
    out = []
    for e in events:
        on = {x["client_id"] for x in episodes if x["t_onset"] < e["end_s"] + 1 and x["t_end"] > e["start_s"]}
        want = set(e["expect"])
        out.append({"run_id": run.name, "event": e["event"], "what": e["what"], "start_s": e["start_s"], "end_s": e["end_s"],
                    **{k: ";".join(sorted(v)) for k, v in (("expected", want), ("congested", on), ("missing", want - on), ("unexpected", on - want))}})
    return out


def fault_of(run: Path) -> tuple[str, bool]:
    """(what is wrong, older recording). Before 26 December 2026 the network settings and the code version were not written down.
    Such a run is not faulty for that, but what was not written down cannot be checked"""
    fault = recording.fault(run)
    if (run / "code.json").exists():
        return fault, False
    return "; ".join(x for x in fault.split("; ") if not re.search(r"settings not recorded|is None, planned|code version is not recorded", x)), True


def evaluate_run(run: Path) -> dict:
    """Everything of one run; {"fault"} alone when it is no sound recording"""
    run = Path(run)
    python_warnings.simplefilter("ignore")
    fault, old = fault_of(run)
    code = json.loads((run / "code.json").read_text()) if (run / "code.json").exists() else {}
    health = {"run_id": run.name, "status": "faulty" if fault else "sound", "fault": fault, "warnings": [],
              "commit": code.get("commit", ""), "changed_files": len(code.get("changed", []))}
    topo = load_topology(run / "topology.yaml")
    scen = load_scenario(run / "scenario.yaml", topo)
    ccs = {p.cc_algo for p in topo.publishers.values()}
    base = {"run_id": run.name, "config": re.sub(r"-r\d+$", "", run.name), "cc": ccs.pop() if len(ccs) == 1 else "mix",
            "queue": D.queue_type(topo, scen)}
    about = base | {"clients": len(topo.subscribers), "duration_s": scen.duration_s}
    if health["status"] == "faulty":
        return {"health": health, "about": about}
    events = plan_events(run)
    G.write(run)
    health["warnings"] = recording.warnings(run, [(e["start_s"], e["end_s"], e["expect"]) for e in events])
    causes, parts = K.compute(run)
    C.write_csv(run / "truth" / "congestion-cause.csv", causes, K.FIELDS)
    C.write_csv(run / "truth" / "congestion-cause-parts.csv", parts, K.PART_FIELDS)
    links, groups = T.compute(run)
    C.write_csv(run / "truth" / "congestion-links.csv", links, T.LINK_FIELDS)
    C.write_csv(run / "truth" / "congestion-groups.csv", groups, T.GROUP_FIELDS)
    from evaluation.baselines.run_reader import Run
    reader = Run(run)
    scores = {}
    for name in DETECTORS:
        found = importlib.import_module(f"evaluation.detector.{name}").alarms
        C.write_csv(run / "detector" / f"{name}.csv", [{"run_id": run.name, "client_id": s, "t_on": on, "t_off": off}
                                                       for s in reader.subs for on, off in found(reader, s)], ("run_id", "client_id", "t_on", "t_off"))
        episodes, rows, checked = D.score_run(run, name, causes)
        scores[name] = dict(zip(BY_DETECTOR, (rows, episodes, *F.explain(run, checked))))
    method_faults = answers(run)
    episodes, detector = scores[DETECTORS[0]]["episodes"], scores[DETECTORS[0]]["detector"]           # the congestions are the same for all
    moments, true_groups, grouping = S.score_run(run, [m for m in METHODS if not method_faults[m]])
    return {"health": health, "about": about, "methods": method_faults, **scores[DETECTORS[0]], "other_detectors": {n: scores[n] for n in DETECTORS[1:]},
            "grouping": grouping, "groups": true_groups, "moments": S._tidy(moments, S.MOMENT),
            "congestion": congestion_rows(run, base, detector, episodes), "events": event_rows(run, events, episodes)}


def plain(x):
    """numpy numbers and None/NaN for JSON"""
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [plain(v) for v in x]
    if isinstance(x, np.generic):
        x = x.item()
    return round(x, 6) if isinstance(x, float) and np.isfinite(x) else None if isinstance(x, float) else x


def cached(run: Path, out: Path, code: str) -> tuple[str, dict]:
    path = out / "runs" / f"{run.name}.json"
    key = [code, recording_id(run), plan_events(run)]
    try:
        old = json.loads(path.read_text())
        if old["key"] == plain(key):
            return "kept", old["result"]
    except (OSError, ValueError, KeyError):
        pass
    result = plain(evaluate_run(run))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"key": plain(key), "result": result}))
    return "computed", result


def interval(values: list[float]) -> list[float] | None:
    """95 % interval of the mean, from drawing the configurations again"""
    x = np.array([v for v in values if v not in ("", None)], float)
    if len(x) < MIN_CONFIGS:
        return None
    means = np.random.default_rng(1).choice(x, (DRAWS, len(x))).mean(axis=1)
    return [round(float(v), 4) for v in np.percentile(means, (2.5, 97.5))]


def with_intervals(summary: list[dict], of_config: list[list[dict]], key: tuple[str, ...], measures: tuple[str, ...]) -> list[dict]:
    """Every summary row is a mean over configurations; `of_config` has the same summary of each configuration alone"""
    index: dict[tuple, list[dict]] = {}
    for rows in of_config:
        for r in rows:
            index.setdefault(tuple(r[k] for k in key), []).append(r)
    return [r | {"interval": {m: interval([x[m] for x in index.get(tuple(r[k] for k in key), [])]) for m in measures}} for r in summary]


def by_config(rows: list[dict], details: list[dict]) -> list[tuple[list[dict], list[dict]]]:
    """The rows of each configuration, with the congestions or groups of its runs"""
    out = []
    for c in sorted({r["config"] for r in rows}):
        mine = [r for r in rows if r["config"] == c]
        names = {r["run_id"] for r in mine}
        out.append((mine, [d for d in details if d["run_id"] in names]))
    return out


def false_alarm_intervals(summary: list[dict], rows: list[dict]) -> None:
    """False alarms do not depend on what started a congestion, so configurations without such a congestion count as well,
    as they do in the mean"""
    for r in summary:
        per: dict[str, list[float]] = {}
        for x in {x["run_id"]: x for x in rows if r["group"] == "all" or x[r["group"]] == r["value"]}.values():
            t = per.setdefault(x["config"], [0.0, 0.0])
            t[0] += x["false_alarms"]
            t[1] += x["clear_s"]
        r["interval"]["false_per_clear_hour"] = interval([n / s * 3600 for n, s in per.values() if s])


def summarize_congestion(rows: list[dict], episodes: list[dict]) -> list[dict]:
    """Sums over runs: how much there is to find. Not a mean over configurations"""
    group_of = {r["run_id"]: r for r in rows}
    out = []
    for key, value in [("all", "")] + [(k, v) for k in ("cc", "queue") for v in sorted({r[k] for r in rows})]:
        mine = [r for r in rows if key == "all" or r[key] == value]
        watched = sum({r["run_id"]: r["watched_s"] for r in mine}.values())
        for start in D.CAUSES:
            x = [r for r in mine if r["start"] == start]
            long = [e["congested_s"] for e in episodes if e["start"] == start and not e["client_id"].endswith("ctrl")
                    and (key == "all" or group_of[e["run_id"]][key] == value)]
            if long:
                out.append({"group": key, "value": value, "start": start, "runs": len({r["run_id"] for r in x if r["congestions"]}),
                            "congestions": len(long), "congested_s": sum(r["congested_s"] for r in x), "median_s": float(np.median(long)),
                            "p90_s": float(np.percentile(long, 90)), "share_of_time": sum(r["congested_s"] for r in x) / watched if watched else ""})
    return out


def cautions(runs: list[dict], health: list[dict], grouping: list[dict]) -> list[str]:
    """What the reader must know before believing a number"""
    out = []
    configs = {r["about"]["config"] for r in runs}
    if runs and len(configs) < MIN_CONFIGS:
        out.append(f"Only {len(configs)} different configurations: the numbers are a first indication and have no intervals.")
    if runs and len(configs) == len(runs):
        out.append("Every configuration ran once. How much a result changes by chance is not known.")
    if bad := [h for h in health if h["status"] == "faulty"]:
        out.append(f"{len(bad)} of {len(health)} runs are no sound recording and are left out.")
    if grouping and not any(r["links"] == "several" for r in grouping):
        out.append("Grouping: no moment has two congested links. \"All in one group\" is always right here, so the grouping numbers say "
                   "nothing about how good a method is.")
    if any(r["queue"] in ("fq_codel", "mix") for r in grouping):
        out.append("Grouping: the scoring rule for fq_codel is still open. Read its rows apart.")
    if broken := sorted({f"{m} ({r['about']['run_id']})" for r in runs for m, why in r.get("methods", {}).items() if why}):
        out.append(f"No answer from: {', '.join(broken[:12])}{' ...' if len(broken) > 12 else ''}.")
    if n := sum(1 for h in health if any(w == OLD for w in h["warnings"])):
        out.append(f"{n} older recordings: the network settings and the code version were not written down, so they are not checked.")
    if n := sum(1 for h in health if h["changed_files"]):
        out.append(f"{n} runs were made with uncommitted code.")
    if len({h["commit"] for h in health if h["commit"]}) > 1:
        out.append("The runs were made with different versions of the code.")
    return out


def summarize_detector(runs: list[dict]) -> dict:
    """The tables of one detector. runs: BY_DETECTOR of every sound run"""
    detector, episodes = ([x for r in runs for x in r[k]] for k in ("detector", "episodes"))
    d_sum = with_intervals(D.summarize(detector, episodes), [D.summarize(*x) for x in by_config(detector, episodes)], ("group", "value", "start"),
                           ("found", "chance", "late", "covered")) if detector else []
    false_alarm_intervals(d_sum, detector)
    h_rows = H.per_run(detector, episodes)
    h_sum = with_intervals(H.summarize(h_rows, episodes), [H.summarize(*x) for x in by_config(h_rows, episodes)], H.KEY, ("share", "found", "chance", "in_time"))
    alarm_runs = [r["false_alarm_run"] for r in runs]
    return {"detector": d_sum, "harm": h_sum, "harm_runs": h_rows, "false_alarms": F.summarize(alarm_runs), "false_alarm_runs": alarm_runs,
            "false_alarm_growth": F.distribution(alarm_runs), "episodes": episodes, "detector_runs": detector}


def fitting_jobs(runs: list[Path], jobs: int, free_gb: float) -> int:
    """So many runs at once that the largest ones fit into the free memory together; at least one"""
    need = []
    for run in runs:
        topo = load_topology(run / "topology.yaml")
        need.append(0.3 + GB_PER_CLIENT_S * len(topo.subscribers) * load_scenario(run / "scenario.yaml", topo).duration_s)
    need = np.cumsum(sorted(need, reverse=True)[:jobs])
    return max(1, int(np.sum(need <= MEMORY_SHARE * free_gb)))


def free_memory_gb() -> float:
    return next(int(x.split()[1]) for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable")) / 1e6


def evaluate(campaign: Path, jobs: int = 4, say=print) -> dict:
    campaign = Path(campaign)
    runs = sorted(d for d in campaign.iterdir() if (d / "topology.yaml").exists() and run_finished(d)) if campaign.is_dir() else []
    if not runs:
        raise SystemExit(f"{campaign}: no finished run")
    out, code, t0 = campaign / "evaluation", code_hash(), time.monotonic()
    results = []
    with ProcessPoolExecutor(fitting_jobs(runs, jobs, free_memory_gb())) as pool:
        work = [(run, pool.submit(cached, run, out, code)) for run in runs]
        for i, (run, job) in enumerate(work, 1):
            try:
                how, r = job.result()
            except Exception as e:  # noqa: BLE001  reported in the results, not hidden
                how, r = "FAILED", {"health": {"run_id": run.name, "status": "faulty", "fault": f"evaluation failed: {type(e).__name__}: {e}", "warnings": [],
                                               "commit": "", "changed_files": 0}, "about": {"run_id": run.name, "config": run.name}}
            say(f"{i}/{len(runs)} {run.name}: {how}" + (f" ({r['health']['fault']})" if r["health"]["fault"] else ""))
            results.append(r)
    good = [r for r in results if r["health"]["status"] == "sound"]
    grouping, groups, congestion, events = ([x for r in good for x in r[k]] for k in ("grouping", "groups", "congestion", "events"))
    detectors = {n: summarize_detector([r if n == DETECTORS[0] else r["other_detectors"][n] for r in good]) for n in DETECTORS}
    main = detectors[DETECTORS[0]]
    # the scorers write "" where there is no value; JSON gave it back as it was, numbers unchanged
    grouping = [{k: "" if v is None else v for k, v in r.items()} for r in grouping]
    g_key = ("group", "value", "links", "method")
    g_sum = with_intervals(S.summarize(grouping, groups), [S.summarize(*x) for x in by_config(grouping, groups)], g_key,
                           (*S.MEASURES, "found", "right_share")) if grouping else []
    sizes = S.by_size(grouping, groups) if grouping else []
    c_sum = summarize_congestion(congestion, main["episodes"])
    health = [r["health"] for r in results]
    data = {"campaign": campaign.name, "made": time.strftime("%Y-%m-%d %H:%M"), "evaluation_code": code, "commit": code_version()["commit"],
            "detector_name": DETECTORS[0], "methods": list(METHODS), "min_configs": MIN_CONFIGS, "cautions": cautions(good, health, grouping),
            "runs": [r["about"] | {"status": r["health"]["status"]} for r in results], "health": health, "congestion": c_sum,
            **main, "other_detectors": {n: detectors[n] for n in DETECTORS[1:]},
            "grouping": g_sum, "grouping_sizes": sizes, "events": events, "groups": groups, "grouping_runs": grouping}
    out.mkdir(exist_ok=True)
    (out / "results.json").write_text(json.dumps(plain(data)))

    def flat(rows):
        return [{k: v for k, v in r.items() if k != "interval"} | {f"{m}_{end}": (i[n] if i else "") for m, i in r.get("interval", {}).items()
                                                                   for n, end in enumerate(("low", "high"))} for r in rows]

    def each(key, fields=None):
        """The rows of all detectors in one table, with the detector's name in front"""
        rows = [{"detector_name": n, **r} for n, t in detectors.items() for r in flat(t[key])]
        return rows, ("detector_name", *fields) if fields else None
    alarms = [{"detector_name": n, **x} for n in DETECTORS for r in good for x in (r if n == DETECTORS[0] else r["other_detectors"][n])["false_alarms"]]
    for name, rows, fields in (("health", [h | {"warnings": " | ".join(h["warnings"])} for h in health], HEALTH), ("events", events, EVENTS),
                               ("congestion", c_sum, None), ("congestion-runs", congestion, CONGESTION), ("detector", *each("detector")),
                               ("detector-runs", *each("detector_runs", D.RUN)), ("harm", *each("harm")), ("harm-runs", *each("harm_runs", H.RUN)),
                               ("detector-congestions", *each("episodes", D.EPISODE)), ("false-alarms", alarms, ("detector_name", *F.ALARM)),
                               ("false-alarms-runs", *each("false_alarm_runs", F.RUN)), ("false-alarms-summary", *each("false_alarms", F.SUMMARY)), ("grouping", flat(g_sum), None),
                               ("grouping-sizes", sizes, S.SIZE), ("grouping-runs", grouping, S.RUN), ("grouping-groups", groups, S.GROUP)):
        if fields or rows:
            fields = fields or tuple(rows[0])
            C.write_csv(out / f"{name}.csv", S._tidy(rows, fields), fields)
    say(f"{len(good)} of {len(runs)} runs evaluated in {time.monotonic() - t0:.0f} s: {out}")
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("campaign", type=Path)
    ap.add_argument("--jobs", type=int, default=4, help="runs at the same time; fewer when the memory does not hold them")
    a = ap.parse_args()
    data = evaluate(a.campaign, a.jobs)
    abr.main([str(a.campaign)])
    if failed := [h["run_id"] for h in data["health"] if h["fault"].startswith("evaluation failed")]:
        raise SystemExit(f"the evaluation failed for {len(failed)} runs: {', '.join(failed[:10])}")


if __name__ == "__main__":
    sys.exit(main())
