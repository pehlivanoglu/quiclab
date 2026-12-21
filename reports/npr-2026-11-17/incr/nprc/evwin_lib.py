"""Event list rebuilt at any event window W (user 2026-11-23 item 2): same rule as the frozen E1-0.5 (npr0b.form_window,
NA by the STEP 0 rules), time only, from the stored frozen onsets. Simulation: sim/events-E0.json members carry every
onset's aligned time and arrival; sim/episodes-v2-owd.json gives its end ([arrival, end, t_onset])."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent.parent / "frozen-2026-11-18")]
import npr0b  # noqa: E402
import sim_groups as SG  # noqa: E402


EPISODES = {"frozen": "episodes-v2-owd.json", "v3": "episodes-v3-owd.json"}


def sim_onsets(rd, sim_dir=None, det="frozen"):
    """sim_dir: the folder holding the detector's files (default <run>/sim); det picks the episodes file name
    (frozen: episodes-v2-owd.json, v3: episodes-v3-owd.json); events-E0.json is read from the same folder."""
    rd = Path(rd)
    sd = Path(sim_dir) if sim_dir is not None else rd / "sim"
    E = json.loads(SG.read_text(sd / EPISODES[det]))
    E0 = json.loads(SG.read_text(sd / "events-E0.json"))
    ep = {(f, round(a, 6)): (b, t) for f, v in E.items() for a, b, t in v}
    # Both writer forms (2026-11-26): a carried-over t_onset is null in runs written with frozen.episodes_clean and
    # holds the carried value in the older runs. t_onset enters only through the alignment shift t_al - t_onset, which
    # is constant per client up to the 1 us rounding of the stored times (measured on the 46 stage C runs, 20 400
    # clients, carried members included: largest end difference 0.5 us), so a null onset takes its client's shift from
    # the client's other members; event lists equal the older form's (check: paper-v1-2026-11-26/D2/check.py).
    shift = {}
    for e in E0:
        for f, t_al, arr in e["members"]:
            t_on = ep[(f, round(arr, 6))][1]
            if t_on is not None:
                shift.setdefault(f, t_al - t_on)
    ons = []
    for e in E0:
        for f, t_al, arr in e["members"]:
            b, t_on = ep[(f, round(arr, 6))]
            ons.append({"flow": f, "t": t_al, "e": b + (shift[f] if t_on is None else t_al - t_on), "arr": arr})
    return sorted(ons, key=lambda o: (o["t"], o["flow"]))


def sim_events(rd, W, clients, ons=None):
    ons = ons if ons is not None else sim_onsets(rd)
    cs = set(clients)
    ons = [o for o in ons if o["flow"] in cs]
    eps = {}
    for o in ons:
        eps.setdefault(o["flow"], []).append((o["t"], o["e"]))
    out = []
    for e in npr0b.form_window(ons, W):
        t0 = e["t0"]
        na = {c: "in-alarm" for c in clients if c not in e["m"] and any(x < t0 <= y for x, y in eps.get(c, []))}
        out.append({"t0": t0, "close": e["close"], "ones": sorted(e["m"]), "na": na})
    return out
