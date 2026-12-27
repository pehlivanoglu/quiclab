"""The sender's bitrate logs of one client (docs/design/abr.md, section 7) and the checks that hold for every run.

    <client>-abr.csv         one row per GOP boundary: state, row of the rule, action, renditions, R, D, waits
    <client>-abrframes.csv  one row per frame, when it is settled: rendition, ready, first byte sent, last byte acknowledged, dropped
    <client>-abrticks.csv   one row per frame, before it is given to QUIC: late, on time, D, Q and what the transport reported
"""
from __future__ import annotations

from pathlib import Path

SEND_LATE_US = 20_000            # the sender looks for old frames every 5 ms; the rest is a busy machine
RESEND_MS = 600             # lost bytes of a frame that has left are sent again until it is this old (kResendUs in Abr.h)
RATE_SHARE = 0.1                 # the video may differ this much from the bitrate of its renditions (frame sizes are random) [0.04]


def boundaries(pub: Path, sid: str):
    import pandas as pd
    return pd.read_csv(pub / f"{sid}-abr.csv")


def frames(pub: Path, sid: str):
    """by frame number"""
    import pandas as pd
    return pd.read_csv(pub / f"{sid}-abrframes.csv", keep_default_na=True).sort_values("index").set_index("index")


def faults(pub: Path, sid: str, server, client) -> list[str]:
    """What contradicts the rule in these logs. server, client: PublisherConfig and SubscriberConfig of the run"""
    f, b, why = frames(pub, sid), boundaries(pub, sid), []
    if not len(f):
        return [f"{sid}: no frame in the bitrate log"]
    gop = max(1, server.gop_ms * server.fps // 1000)
    ladder = sorted(x for x in server.ladder_kbps if x <= client.rate_kbps)
    start = client.start_kbps or client.rate_kbps
    first, changed = f.index[0], f.index[f.rate_kbps.ne(f.rate_kbps.shift()) & (f.index != f.index[0])]
    if (changed % gop != 0).any():
        why.append(f"{sid}: the bitrate changed inside a GOP, at frame {changed[changed % gop != 0][0]}")
    if f.rate_kbps[first] != start or not f.rate_kbps.isin(ladder).all():
        why.append(f"{sid}: bitrates {sorted(set(f.rate_kbps))}, first {f.rate_kbps[first]}; planned from {start} within {ladder}")
    if server.abr.mode == "fixed" and f.rate_kbps.nunique() > 1:
        why.append(f"{sid}: the bitrate changed although it is fixed")
    kbps = f["size"].sum() * 8 * server.fps / 1000 / len(f)
    if abs(kbps / f.rate_kbps.mean() - 1) > RATE_SHARE:
        why.append(f"{sid}: video of {kbps:.0f} kb/s, its renditions make {f.rate_kbps.mean():.0f}")
    late = f.first_sent_us - f.ready_us > server.send_buffer_ms * 1000 + SEND_LATE_US
    if server.send_buffer_ms and late.any():
        why.append(f"{sid}: frame {late.index[late][0]} left after more than {server.send_buffer_ms} ms")
    if (f.dropped_us.notna() != f.reason.notna()).any():
        why.append(f"{sid}: a frame was dropped without a reason, or has a reason and was not dropped")
    skipped, lost = f[f.reason == "expired"], f[f.reason == "lost"]
    if skipped.first_sent_us.notna().any() or lost.first_sent_us.isna().any():
        why.append(f"{sid}: a frame was skipped after a byte of it had left, or is called lost and never left")
    for some, ms in ((skipped, server.send_buffer_ms), (lost, max(server.send_buffer_ms, RESEND_MS))):
        if (some.dropped_us - some.ready_us < ms * 1000).any():
            why.append(f"{sid}: a frame was dropped as {some.reason.iloc[0]} before it was {ms} ms old")
    up = b[b.action == "UP"]
    step = {a: c for a, c in zip(ladder, ladder[1:])}
    if any(step.get(r.old_kbps) != r.new_kbps for r in up.itertuples()):
        why.append(f"{sid}: went up by more than one step")
    # the rows with a clean GOP directly before the UP, counted again
    run, count = [], 0
    for r in b.itertuples():
        count = count + 1 if r.state == "clean" else 0
        run.append(count)
        if r.action == "UP":
            count = 0
    if any(run[i] < b.wait_gops[i] for i in up.index):
        why.append(f"{sid}: went up before {b.wait_gops[up.index[0]]} clean GOPs")
    return why
