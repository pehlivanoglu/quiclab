"""Pure tc command synthesis for per-direction link shaping.

Replaces Mininet's TCLink/TCIntf machinery: instead of monkey-patching the
commands TCIntf synthesizes, quiclab builds the full egress qdisc chain itself
and runs it inside the owning container. The container's image provides the
tc binary, which is what makes dualpi2 usable at all — the router image ships
an iproute2 new enough for it, while the host and endpoint images do not.

Fixed handle scheme so chains are recognizable in `tc -s qdisc show`:

    5:  htb root (rate limiting), single class 5:1
    10: netem (delay / jitter / loss)
    20: AQM leaf (e.g. dualpi2)

Chain composition by spec contents:

    netem only              root netem
    rate only               htb
    rate + netem            htb -> netem
    rate + aqm              htb -> aqm
    rate + netem + aqm      htb -> netem -> aqm   (netem's single child slot)
    aqm only                root aqm
    netem + aqm             netem -> aqm

Initial setup installs the root with `tc qdisc replace`. Live value edits do
not reuse these construction commands: replacing an existing HTB root can
fail and rebuilding any root would flush queued packets. They instead change
the existing HTB class and netem qdisc in place.
"""

from __future__ import annotations

from quiclab.config.schema import AqmKind, DirectionSpec
from quiclab.orchestrator import netem_dist

# netem's default queue is 1000 packets; at high bandwidth-delay products it
# overflows and drops before the AQM ever sees pressure, silently becoming
# the real bottleneck. Raise it far past any queue we want to emulate.
_NETEM_LIMIT_PKTS = 50000

# An explicit quantum stops htb deriving one from r2q, which logs kernel
# warnings at the rates quiclab uses (the old backend monkey-patched r2q for
# the same reason).
_HTB_QUANTUM_BYTES = 1500

# HTB token bucket: 15 kB (tc "k" = 1024 B), every rate quiclab used before 2026-12. Above ~480 Mb/s the bucket
# grows to 0.25 ms of traffic at the configured rate (cburst the same), so it never falls far below the timer
# slack at ~1 Gb/s. 0.25 ms, not 1 ms (user 2026-12-21): a 1 ms bucket let ~23 packets leave back to back at
# 277 Mb/s and failed the per-packet gap check (smoke cc). Rates <= 491.52 Mb/s keep the old command.
_HTB_BURST_MIN_KB = 15
_HTB_BURST_S = 0.00025


def _htb_burst_kb(bandwidth_mbps: float) -> int:
    return max(_HTB_BURST_MIN_KB, -(-int(bandwidth_mbps * 1e6 / 8 * _HTB_BURST_S) // 1024))


def htb_burst_bytes(bandwidth_mbps: float) -> int:
    """The HTB token bucket (bytes) quiclab installs at this rate: packets of up to this many bytes can leave
    back to back when a busy period starts after idle (router_trace.service_stats leaves them out of check 4b)."""
    return _htb_burst_kb(bandwidth_mbps) * 1024


def _htb_burst(bandwidth_mbps: float) -> str:
    kb = _htb_burst_kb(bandwidth_mbps)
    return f"burst {kb}k" if kb == _HTB_BURST_MIN_KB else f"burst {kb}k cburst {kb}k"


# netem `rate` that only keeps packet order under jitter (DirectionSpec.jitter_keep_order):
# far above any emulated link, so its serialisation time is negligible.
_ORDER_RATE = "10gbit"

_RED_MIN_BYTES, _RED_MAX_BYTES = 20_000, 60_000
_RED_AVPKT = 1200
# Drop probability at the upper threshold (user, 2026-12-26; it was 0.02). The simulation uses the same value.
RED_PROBABILITY = 0.1
# RED's hard limit is in bytes; a packet limit is converted at full-size packets.
_MTU_BYTES = 1500


def _red_wlog(qmin: int, burst: int, avpkt: int) -> int:
    """The EWMA weight exponent tc derives from burst (iproute2 tc/tc_red.c, tc_red_eval_ewma); -1 if none."""
    a = burst + 1 - qmin / avpkt
    if a < 1.0:
        return -1
    w = 0.5
    for wlog in range(1, 32):
        if a <= (1 - (1 - w) ** burst) / w:
            return wlog
        w /= 2
    return -1


def _red_burst(lo: int, hi: int) -> int:
    """tc-red(8)'s burst ~ (2 min + max) / (3 avpkt), lowered only where the kernel would refuse it: it requires
    fls(max) + Wlog < 32 (red_check_params), which the default burst breaks above ~450 Mb/s at 15 / 45 ms
    thresholds. The largest burst the kernel accepts is used there (a shorter EWMA, same thresholds)."""
    burst = max(1, round((2 * lo + hi) / (3 * _RED_AVPKT)))
    cap = 31 - max(lo.bit_length(), hi.bit_length())
    floor = -(-lo // _RED_AVPKT)                    # smallest burst tc accepts (a >= 1)
    while burst > floor and _red_wlog(lo, burst, _RED_AVPKT) > cap:
        burst -= 1
    return burst


def _red_profile(min_bytes: int | None, max_bytes: int | None, limit_packets: int | None = None) -> str:
    """RED thresholds; burst follows them (_red_burst). The byte limit is 4x max unless a packet limit is given."""
    lo, hi = min_bytes or _RED_MIN_BYTES, max_bytes or _RED_MAX_BYTES
    burst = _red_burst(lo, hi)
    limit = limit_packets * _MTU_BYTES if limit_packets else 4 * hi
    return f"limit {limit} min {lo} max {hi} avpkt {_RED_AVPKT} burst {burst} probability {RED_PROBABILITY:g}"


def _with_dist_dir(cmd: str) -> str:
    """A netem command using a table quiclab ships runs with TC_LIB_DIR pointing at it (tc reads
    <TC_LIB_DIR>/<name>.dist); every other command is unchanged."""
    if any(f" distribution {name}" in cmd for name in netem_dist.SHIPPED):
        return f"TC_LIB_DIR={netem_dist.DIR} {cmd}"
    return cmd


def _netem_args(spec: DirectionSpec) -> str:
    parts: list[str] = []
    if spec.delay_ms is not None:
        delay = f"delay {spec.delay_ms:g}ms"
        if spec.jitter_ms is not None:
            delay += f" {spec.jitter_ms:g}ms"
            if spec.jitter_distribution is not None:
                delay += f" distribution {spec.jitter_distribution}"
        parts.append(delay)
        if spec.jitter_ms is not None and spec.jitter_keep_order:
            parts.append(f"rate {_ORDER_RATE}")
    if spec.loss_pct is not None:
        parts.append(f"loss {spec.loss_pct:g}%")
    parts.append(f"limit {_NETEM_LIMIT_PKTS}")
    return " ".join(parts)


def shaping_commands(
    iface: str,
    spec: DirectionSpec,
    aqm: AqmKind | None = None,
    dualpi2_target_ms: float | None = None,
    queue_limit_packets: int | None = None,
    red_bytes: tuple[int | None, int | None] = (None, None),
    ecn: bool | None = None,
) -> list[str]:
    """Ordered tc commands building the egress qdisc chain for one direction.

    Run them inside the node that owns `iface`. An all-None spec yields [].
    """
    has_rate = spec.bandwidth_mbps is not None
    has_netem = spec.delay_ms is not None or spec.loss_pct is not None
    cmds: list[str] = []
    parent: str | None = None  # None → the next qdisc becomes the root

    if has_rate:
        rate = f"{spec.bandwidth_mbps:g}mbit"
        cmds.append(f"tc qdisc replace dev {iface} root handle 5: htb default 1")
        cmds.append(
            f"tc class add dev {iface} parent 5: classid 5:1 htb "
            f"rate {rate} ceil {rate} {_htb_burst(spec.bandwidth_mbps)} quantum {_HTB_QUANTUM_BYTES}"
        )
        parent = "5:1"

    if has_netem:
        netem = f"netem {_netem_args(spec)}"
        if parent is None:
            cmds.append(f"tc qdisc replace dev {iface} root handle 10: {netem}")
        else:
            cmds.append(f"tc qdisc add dev {iface} parent {parent} handle 10: {netem}")
        parent = "10:1"

    if aqm is not None:
        aqm_name = _aqm_name(aqm, spec, dualpi2_target_ms, queue_limit_packets, red_bytes, ecn)
        if parent is None:
            cmds.append(f"tc qdisc replace dev {iface} root handle 20: {aqm_name}")
        else:
            cmds.append(f"tc qdisc add dev {iface} parent {parent} handle 20: {aqm_name}")

    return [_with_dist_dir(c) for c in cmds]


def _aqm_name(
    aqm: AqmKind,
    spec: DirectionSpec,
    dualpi2_target_ms: float | None,
    queue_limit_packets: int | None = None,
    red_bytes: tuple[int | None, int | None] = (None, None),
    ecn: bool | None = None,
) -> str:
    """The AQM leaf's tc arguments. `ecn` None = on (RouterQueue.ecn); False = off, written out
    as `noecn` where tc has the keyword (codel, pie, fq_codel; fq_codel's kernel default is ecn
    on), left out for red (off unless asked)."""
    limit = f" limit {queue_limit_packets}" if queue_limit_packets else ""
    mark = " ecn" if ecn is not False else " noecn" if aqm in (AqmKind.codel, AqmKind.pie, AqmKind.fq_codel) else ""
    if aqm == AqmKind.pfifo:
        # No ECN: a FIFO only drops at its tail.
        return f"pfifo{limit}"
    if aqm == AqmKind.dualpi2:
        target = (
            f" target {dualpi2_target_ms:g}ms"
            if dualpi2_target_ms is not None
            else ""
        )
        return f"dualpi2{limit}{target}"
    if aqm == AqmKind.red:
        bandwidth = (
            f" bandwidth {spec.bandwidth_mbps:g}mbit"
            if spec.bandwidth_mbps is not None
            else ""
        )
        return f"red {_red_profile(*red_bytes, queue_limit_packets)}{bandwidth}{mark}"
    if aqm == AqmKind.cake:
        # The HTB class above shapes; cake only queues (flow isolation + COBALT, ECN on by default).
        return "cake unlimited besteffort"
    return f"{aqm.value}{limit}{mark}"


# Per-client flow pinning on multi-queue AQMs (docs/design/per-flow-queue-counters.md):
# each subscriber gets a fixed fq_codel / cake flow, so router-metrics can read
# its own queue from the class dump. Ids 0x301.. stay within fq_codel's 1024
# flows; tc reads class minors as hex, so they are always rendered with :x.
FLOW_ID_BASE = 0x300
FLOW_ID_MAX = 0x400
PIN_PREF_BASE = 100     # clsact egress prefs 100.. run before router-metrics' matchall (49152)
PINNED_AQMS = (AqmKind.fq_codel, AqmKind.cake)


def client_flow_ids(subscribers) -> dict[str, int]:
    """Subscriber -> pinned flow id (sorted ids, 0x301 upward)."""
    ids = {sid: FLOW_ID_BASE + 1 + i for i, sid in enumerate(sorted(subscribers))}
    if ids and max(ids.values()) > FLOW_ID_MAX:
        raise ValueError(f"{len(ids)} subscribers exceed the {FLOW_ID_MAX - FLOW_ID_BASE} pinned flow ids")
    return ids


def flow_pin_commands(iface: str, aqm: AqmKind | None, client_ips: dict[str, str],
                      flow_ids: dict[str, int]) -> list[str]:
    """Pin every client (by destination address) to its flow id on one egress.

    fq_codel: clsact egress sets skb->priority = 20:<id>, which fq_codel takes
    as the flow, and `continue` lets router-metrics' matchall still count the
    packet. Unmarked traffic goes through one catch-all flow-hash filter on the
    qdisc onto sub-queues below FLOW_ID_BASE (until 2026-11-15 it kept
    fq_codel's own hash over all 1024 sub-queues, so ~1 % of the background
    landed in a client's sub-queue). A qdisc filter drops what it does not
    classify, so the catch-all takes every protocol (ARP included).
    cake: reads skb->priority only for the tin, so a flower filter on the qdisc
    sets the flow; packets no filter matches fall back to cake's hash.
    Idempotent (`replace` with fixed pref / handle): safe to repeat after a live
    AQM change. Other AQMs: nothing."""
    if aqm not in PINNED_AQMS:
        return []
    out = [f"tc qdisc replace dev {iface} clsact"] if aqm == AqmKind.fq_codel else []
    if aqm == AqmKind.fq_codel:
        # Unpinned traffic must never share a client's sub-queue. fq_codel uses skb->priority first
        # (the pins below); everything else goes through this catch-all flow-hash filter onto classes
        # 20:1 .. 20:FLOW_ID_BASE (sub-queues 0 .. FLOW_ID_BASE - 1), below every pinned id. It
        # classifies every packet (protocol all), so nothing is dropped as unclassified.
        out.append(f"tc filter replace dev {iface} parent 20: pref {PIN_PREF_BASE + FLOW_ID_MAX} handle 1 protocol all "
                   f"flow hash keys src,dst,proto,proto-src,proto-dst divisor {FLOW_ID_BASE} baseclass 20:1")
    for i, sid in enumerate(sorted(client_ips)):
        pref, ip, fid = PIN_PREF_BASE + i, client_ips[sid], flow_ids[sid]
        if aqm == AqmKind.fq_codel:
            out.append(f"tc filter replace dev {iface} egress pref {pref} handle 1 protocol ip flower "
                       f"dst_ip {ip} action skbedit priority 20:{fid:x} continue")
        else:
            out.append(f"tc filter replace dev {iface} parent 20: pref {pref} handle 1 protocol ip flower "
                       f"dst_ip {ip} classid 20:{fid:x}")
    return out


def live_aqm_commands(
    iface: str,
    spec: DirectionSpec,
    updated: AqmKind | None,
    previous: AqmKind | None,
    dualpi2_target_ms: float | None = None,
    queue_limit_packets: int | None = None,
    red_bytes: tuple[int | None, int | None] = (None, None),
    ecn: bool | None = None,
) -> list[str]:
    """Replace only the AQM leaf, preserving any HTB/netem ancestors."""
    has_rate = spec.bandwidth_mbps is not None
    has_netem = spec.delay_ms is not None or spec.loss_pct is not None
    parent = "10:1" if has_netem else "5:1" if has_rate else None
    commands: list[str] = []
    if previous is not None:
        location = f"parent {parent} handle 20:" if parent else "root handle 20:"
        commands.append(f"tc qdisc del dev {iface} {location}")
    if updated is not None:
        aqm_name = _aqm_name(updated, spec, dualpi2_target_ms, queue_limit_packets, red_bytes, ecn)
        if parent:
            commands.append(
                f"tc qdisc add dev {iface} parent {parent} handle 20: {aqm_name}"
            )
        else:
            commands.append(
                f"tc qdisc replace dev {iface} root handle 20: {aqm_name}"
            )
    return commands


MIN_PFIFO_PACKETS = 10


def pfifo_limit(limit: int, planned_mbps: float, mbps: float) -> int:
    """The limit of a pfifo after a change of the link rate: the same time as `limit` at the planned rate, never under 10 packets.
    The simulator uses it too."""
    return limit if mbps == planned_mbps else max(MIN_PFIFO_PACKETS, round(limit * mbps / planned_mbps))


def pfifo_limit_command(iface: str, spec: DirectionSpec, limit: int) -> str:
    """Change the limit in place: the packets that wait stay in the queue"""
    parent = "10:1" if spec.delay_ms is not None or spec.loss_pct is not None else "5:1"
    return f"tc qdisc change dev {iface} parent {parent} handle 20: pfifo limit {limit}"


def live_shaping_commands(
    iface: str, previous: DirectionSpec, updated: DirectionSpec
) -> list[str]:
    """Change shaping values without replacing qdiscs or flushing queues.

    Adding/removing HTB or netem changes the qdisc tree. That cannot preserve
    queued packets, so callers must reject such structural edits. Configure a
    bandwidth and a zero-valued netem field in YAML when those values need to
    remain editable throughout an experiment.
    """
    previous_has_rate = previous.bandwidth_mbps is not None
    updated_has_rate = updated.bandwidth_mbps is not None
    previous_has_netem = (
        previous.delay_ms is not None or previous.loss_pct is not None
    )
    updated_has_netem = updated.delay_ms is not None or updated.loss_pct is not None

    if (previous_has_rate, previous_has_netem) != (
        updated_has_rate,
        updated_has_netem,
    ):
        raise ValueError(
            "live edit would change the qdisc structure and flush queued packets; "
            "preconfigure bandwidth_mbps and loss_pct: 0 in YAML"
        )

    cmds: list[str] = []
    if previous.bandwidth_mbps != updated.bandwidth_mbps:
        rate = f"{updated.bandwidth_mbps:g}mbit"
        cmds.append(
            f"tc class change dev {iface} parent 5: classid 5:1 htb "
            f"rate {rate} ceil {rate} {_htb_burst(updated.bandwidth_mbps)} quantum {_HTB_QUANTUM_BYTES}"
        )

    previous_netem = (
        previous.delay_ms,
        previous.jitter_ms,
        previous.jitter_distribution,
        previous.jitter_keep_order,
        previous.loss_pct,
    )
    updated_netem = (
        updated.delay_ms,
        updated.jitter_ms,
        updated.jitter_distribution,
        updated.jitter_keep_order,
        updated.loss_pct,
    )
    if previous_netem != updated_netem:
        parent = "parent 5:1" if updated_has_rate else "root"
        cmds.append(
            f"tc qdisc change dev {iface} {parent} handle 10: "
            f"netem {_netem_args(updated)}"
        )

    return [_with_dist_dir(c) for c in cmds]


def offload_disable_commands(iface: str) -> list[str]:
    """Disable segmentation/receive offloads that distort shaping.

    With GSO/TSO/GRO on, the qdiscs see up-to-64KB superpackets instead of
    wire-sized ones, so rate limits, netem loss, and AQM marking all operate
    on the wrong units.

    UDP GSO (QUIC senders such as mvfst batch up to dozens of packets into
    one skb) is a separate feature: veth forwards such skbs unsegmented, and
    the kernel splits them only after the next qdisc. Turning it off makes
    the sender's own interface segment them, so routers see wire-sized
    packets while the sender keeps its real GSO bursts. Separate command:
    older kernels may not expose the feature.
    """
    return [f"ethtool -K {iface} gso off tso off gro off",
            f"ethtool -K {iface} tx-udp-segmentation off"]
