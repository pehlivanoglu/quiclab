#!/usr/bin/env bash
# Build the separate real-QUIC copy (picoquic-ns3 on ns-3.48; docs/design/simulation-quic.md). Touches only simulation/quic/: the stage C
# tree (simulation/third_party/ns-3.48), its patches, simlab and their binaries are never read for writing.
# Launch through the batch guard, from quiclab/:
#
#   python3 simulation/batch_guard.py --what "picoquic-ns3 build" \
#       --cores 1 -- nice -n 19 bash simulation/quic/build_quic.sh
#
# JOBS (default 1) is the number of compiler jobs; it must match --cores. TARGET (default quicsimq; "picoquic" =
# the module only).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SIM="$(cd "$HERE/.." && pwd)"
NS3="$HERE/ns-3.48"
PQ="$HERE/third_party/picoquic"
JOBS="${JOBS:-1}"
TARGET="${TARGET:-quicsimq}"

free_gb=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
if (( free_gb < 30 )); then
  echo "free disk ${free_gb} GB < 30 GB: not building" >&2
  exit 1
fi

# Pins (docs/design/simulation-quic.md); the build refuses other commits.
[[ "$(git -C "$PQ" rev-parse HEAD)" == 77fa50201a2897a1aa90f9d0ff43e8d2fd39d182 ]] || { echo "picoquic not at pin" >&2; exit 1; }
[[ "$(git -C "$HERE/third_party/picoquic-ns3" rev-parse HEAD)" == 5811c5b4e952439eec22584ee85ae3e477f63f8b ]] \
  || { echo "picoquic-ns3 not at pin" >&2; exit 1; }

# The same ns-3 change as the stage C tree (read only from simulation/patches; user 2026-11-19: keep it, so the
# tree is identical to stage C's and the transport is the only difference).
for P in "$SIM"/patches/*.patch; do
  if patch -d "$NS3" -p1 -N --dry-run -s < "$P" > /dev/null 2>&1; then patch -d "$NS3" -p1 -N -s < "$P"; fi
done
grep -q "quiclab simulation patch: check application-limited BEFORE" "$NS3/src/internet/model/tcp-socket-base.cc" \
  || { echo "ns-3 app-limited patch not applied" >&2; exit 1; }

# picoquic patch (fixed receiver ACK policy, off by default) and the module port + hooks: applied once, idempotent.
if git -C "$PQ" apply --check "$HERE/patches/picoquic-fixed-ack-policy.patch" 2> /dev/null; then
  git -C "$PQ" apply "$HERE/patches/picoquic-fixed-ack-policy.patch"
fi
grep -q "quiclab simulation patch: fixed receiver ACK policy" "$PQ/picoquic/frames.c" \
  || { echo "picoquic ACK patch not applied" >&2; exit 1; }
# Initial path MTU = the testbed packet size (README Deviations; smoke 2026-11-20: picoquic's hard-coded 1252 B start
# made every data packet 20 B larger than the testbed's, and the path MTU never goes below its start).
if git -C "$PQ" apply --check "$HERE/patches/picoquic-initial-mtu.patch" 2> /dev/null; then
  git -C "$PQ" apply "$HERE/patches/picoquic-initial-mtu.patch"
fi
grep -q "quiclab simulation patch: initial path MTU" "$PQ/picoquic/picoquic.h" \
  || { echo "picoquic initial-MTU patch not applied" >&2; exit 1; }
MOD="$NS3/contrib/picoquic"
grep -q "quiclab simulation patch: observation hooks" "$MOD/model/picoquic-transport.h" \
  || { echo "contrib/picoquic is not the patched module (patches/picoquic-ns3-port-and-hooks.patch)" >&2; exit 1; }

# picoquic + picotls (fetched by picoquic's own build at its default pin), static, position-independent.
# Configured once; built incrementally every time (a patched header or source is recompiled; no-op otherwise).
if [[ ! -f "$PQ/build/CMakeCache.txt" ]]; then
  cmake -S "$PQ" -B "$PQ/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
    -DPICOQUIC_FETCH_PTLS=ON -Dpicoquic_BUILD_TESTS=OFF -DBUILD_DEMO=OFF -DBUILD_PQBENCH=OFF -DBUILD_LOGREADER=OFF \
    -DBUILD_PICO_SIM=OFF -DDISABLE_DEBUG_PRINTF=ON
fi
cmake --build "$PQ/build" -j "$JOBS" --target picoquic-core picoquic-log picohttp-core

# Our program (quicsimq/) as a scratch subdirectory of the copy.
[[ ! -d "$HERE/quicsimq" ]] || ln -sfn ../../quicsimq "$NS3/scratch/quicsimq"

cd "$NS3"
MODULES="internet;point-to-point;traffic-control;nix-vector-routing;picoquic"
if [[ ! -f cmake-cache/CMakeCache.txt ]] || ! grep -qx "NS3_ENABLED_MODULES:STRING=$MODULES" cmake-cache/CMakeCache.txt; then
  ./ns3 configure --build-profile=optimized --disable-examples --disable-tests --disable-python \
    --enable-modules="$MODULES"
fi
grep -qx "NS3_PICOQUIC:INTERNAL=ON" cmake-cache/CMakeCache.txt || { echo "picoquic module not configured" >&2; exit 1; }
./ns3 build -j "$JOBS" "$TARGET"
[[ "$TARGET" != quicsimq ]] || ls -l build/scratch/quicsimq/ns3.48-quicsimq-optimized
