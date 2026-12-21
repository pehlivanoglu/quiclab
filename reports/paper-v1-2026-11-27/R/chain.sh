#!/usr/bin/env bash
# Overnight chain (user 2026-12-01). One job after another; a step starts only if the one before ended without error.
#
#   chain.sh dry    print every step, its command and its start condition as it would be checked now; runs nothing
#   chain.sh run    the chain (the user starts it, in tmux). Rerunning continues: steps marked DONE are skipped.
#
# Steps
#   1 rescore      R/rescore.sh 8 (layer 1 with the current detector, then layer 2 at PRE 1 / POST 2)
#   2 layer2       rescore.py score 1 2 (already done by step 1: resume no-op) and score 0.5 end
#   3 k7           waits until no other heavy job of any session runs, then scripts/run_k7_campaign.sh <folder> in the
#                  foreground (gate block, then 78 runs); the step ends when the campaign process ends
#   4 k7after      K7/after.py <folder>: client-disconnect and health report (K7/AFTER.md)
#   5 k7rescore    waits until the emulation guard says idle; R/inv.py + R/lists.py (K7 runs enter the lists; the lists
#                  before K7 kept as R/*-preK7.*), R/rescore.sh 8, then score 0.5 end
#   6 simpass      simulation detector pass, command taken unchanged from reports/sim-quic/d1201-2026-12-01/README.md:
#                  two lanes if free disk - 71 GB > 20 GB, else one lane if free disk - 56 GB > 20 GB, else not started
#                  (README: one lane largest need 56 GB, line 38; two lanes 60 + 10.6 GB, line 84). Waits for the pass.
# Rules: FAILED -> the chain stops. Exception: K7 stops (non-zero exit: gate failure) -> steps 4-5 skipped, reason
# written, step 6 next. Disk < 20 GB before a step -> chain stops (50 GB warning may be passed). Free disk and used
# memory (total - available) logged on every line. Nothing under /tmp; outputs of the jobs go where each job writes them.
#
# State lines: R/chain.log. Step output: analysis-cache/paper-v1-2026-11-27/chain/<step>.out.
#   grep -E "START|DONE|FAILED|SKIP|STOP|WAIT|WARN" R/chain.log
set -uo pipefail
MODE=${1:-dry}
Q=/home/ubuntu/Research/Repos/multirelay/quiclab
P=$Q/reports/paper-v1-2026-11-27
R=$P/R
PY=$Q/.venv/bin/python3
CR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
W=$CR/chain
LOG=$R/chain.log
README=$Q/reports/sim-quic/d1201-2026-12-01/README.md
SIMLOG=$Q/simulation/runs/joblogs/rescore-d1201.log
TWO_NEED=71; ONE_NEED=56; STOP_GB=20
# heavy jobs of any session (process command lines); the chain's own jobs are never running while this is checked
HEAVY='fb_model_pass|train\.py|rescore_level\.py|gvrun\.py|fb_batch|sbdfix|simlab/|/ns3|ns3\.[0-9]|rescore\.py|cfgscore|w23|fl1\.py|k7_suite|v4_suite|run_k7_campaign'
export PYTHONWARNINGS=ignore
mkdir -p "$W"

free_gb() { df --output=avail -BG / | tail -1 | tr -dc 0-9; }
mem_gb() { awk '/MemTotal/{t=$2}/MemAvailable/{a=$2}END{printf "%.1f", (t-a)/1048576}' /proc/meminfo; }
line() { local s; s="$(date '+%F %T') $1 step=$2 free_disk=$(free_gb)GB used_mem=$(mem_gb)GB ${3:-}"; echo "$s"; [ "$MODE" = run ] && echo "$s" >> "$LOG"; true; }

disk_ok() {  # stop the chain below 20 GB
  local f; f=$(free_gb)
  if [ "$f" -lt $STOP_GB ]; then line STOP "$1" "disk ${f} GB free < ${STOP_GB} GB: chain stopped"; [ "$MODE" = run ] && exit 4; return 1; fi
  [ "$f" -lt 50 ] && line WARN "$1" "disk ${f} GB free < 50 GB (allowed)"
  return 0
}

CAMP_PROC='_suite\.py .*--run|run_[a-z0-9]*_campaign\.sh'
emu_busy() {  # the guard's run, or none; a run named while no campaign process is alive is taken as idle (as rescore.sh)
  local b; b=$($PY $Q/reports/batch_guard.py busy 2>/dev/null | tail -1)
  if [ "$b" != "none" ] && ! pgrep -f "$CAMP_PROC" > /dev/null; then echo none; else echo "$b"; fi
}
slot_live() {  # live entries of other sessions' batch guards in .batch-slot
  [ -f $Q/.batch-slot ] || return 0
  grep -o 'pid=[0-9]*' $Q/.batch-slot | cut -d= -f2 | while read -r p; do kill -0 "$p" 2>/dev/null && echo "pid=$p"; done
}
heavy_procs() { pgrep -af "$HEAVY" | grep -v -e "pgrep" -e "chain.sh" | cut -c1-160; }
idle_state() {  # empty when idle
  local b s h; b=$(emu_busy); s=$(slot_live); h=$(heavy_procs)
  [ "$b" != "none" ] && echo "emulation busy ($b)"
  [ -n "$s" ] && echo "batch slot held: $(echo $s)"
  [ -n "$h" ] && echo "heavy processes: $(echo "$h" | head -3 | tr '\n' ';')"
  true
}
wait_idle() {  # $1 step name; polls every 60 s, a WAIT line at the start and every 30 min
  local st k=0; st=$(idle_state)
  if [ "$MODE" = dry ]; then echo "    condition now: ${st:-idle (would start at once)}"; return 0; fi
  while [ -n "$st" ]; do
    [ $((k % 30)) -eq 0 ] && line WAIT "$1" "$(echo "$st" | tr '\n' ' ')"
    sleep 60; k=$((k + 1)); st=$(idle_state)
  done
}

done_mark() { [ -f "$W/done.$1" ]; }
run_step() {  # $1 name, rest command; DONE / FAILED line; the command's output -> $W/<name>.out
  local name=$1; shift
  if done_mark "$name"; then line SKIP "$name" "already DONE"; return 0; fi
  disk_ok "$name" || return 1
  if [ "$MODE" = dry ]; then echo "    commands:"; declare -f "$1" | sed '1,2d;$d' | sed 's/^/      /'; return 0; fi
  line START "$name"
  ( "$@" ) >> "$W/$name.out" 2>&1
  local rc=$?
  if [ $rc -eq 0 ]; then touch "$W/done.$name"; line DONE "$name"; else line FAILED "$name" "exit $rc (see $W/$name.out)"; fi
  return $rc
}
fail_stop() { line STOP "$1" "chain stopped after FAILED $1"; exit 1; }

# ------------------------------------------------------------------------------------------------- the steps
s_rescore() { cd "$R" && bash ./rescore.sh 8; }
s_layer2() { cd "$R" && nice -n 10 $PY rescore.py score 1 2 --jobs 8 && nice -n 10 $PY rescore.py score 0.5 end --jobs 8; }
s_k7() { cd "$Q" && bash scripts/run_k7_campaign.sh "$(cat "$W/k7dir")"; }
s_k7after() { cd "$Q" && $PY "$P/K7/after.py" "$(cat "$W/k7dir")"; }
s_k7rescore() {
  cd "$R" || return 1
  for f in inv.csv inv.md lists-final.csv lists-final.md; do [ -f "${f%.*}-preK7.${f##*.}" ] || cp "$f" "${f%.*}-preK7.${f##*.}"; done
  nice $PY inv.py && nice $PY lists.py && grep -c "_v4-K7," lists-final.csv && bash ./rescore.sh 8 \
    && nice -n 10 $PY rescore.py score 0.5 end --jobs 8
}
sim_cmd() {  # $1 one|two: the README's command, unchanged
  if [ "$1" = two ]; then grep -E '^ +cd /home/ubuntu/Research/Repos/multirelay/quiclab && setsid nohup .*--big-lanes 2 ' "$README" | head -1 | sed 's/^ *//'
  else grep -E '^ +cd /home/ubuntu/Research/Repos/multirelay/quiclab && setsid nohup .*--jobs 2 simulation' "$README" | head -1 | sed 's/^ *//'; fi
}
lane_for() {  # $1 free GB -> two | one | none
  if [ $(($1 - TWO_NEED)) -gt $STOP_GB ]; then echo two; elif [ $(($1 - ONE_NEED)) -gt $STOP_GB ]; then echo one; else echo none; fi
}
s_simpass() {
  local f lane cmd; f=$(free_gb); lane=$(lane_for "$f")
  cmd=$(sim_cmd $lane)
  [ -n "$cmd" ] || { echo "README command for $lane lane(s) not found"; return 6; }
  echo "$(date '+%F %T') free ${f} GB -> $lane lane(s): $cmd"
  local n0; n0=$(grep -c "pass d1201 finished" "$SIMLOG" 2>/dev/null || true)
  bash -c "$cmd"
  sleep 120
  while pgrep -f "rescore_level.py --g-ref 72 --tag d1201" > /dev/null; do sleep 120; done
  local last; last=$(grep "pass d1201 finished" "$SIMLOG" 2>/dev/null | tail -1)
  echo "driver: ${last:-no 'finished' line}"
  [ "$(grep -c "pass d1201 finished" "$SIMLOG" 2>/dev/null || true)" -gt "${n0:-0}" ] && echo "$last" | grep -q " 0 failed" && ! echo "$last" | grep -q stopped
}

# ------------------------------------------------------------------------------------------------- the chain
[ "$MODE" = run ] || [ "$MODE" = dry ] || { echo "usage: chain.sh dry|run"; exit 2; }
[ "$MODE" = dry ] && echo "DRY RUN: nothing is started; conditions as they are now ($(date '+%F %T'))"
line BEGIN chain "mode=$MODE"

echo "[1] rescore: emulation re-scoring (layer 1 + layer 2 at 1 / 2); condition: disk >= ${STOP_GB} GB (rescore.sh also stops if an emulation runs)"
run_step rescore s_rescore || fail_stop rescore

echo "[2] layer2: score 1 2 (resume) and score 0.5 end; condition: step 1 DONE"
run_step layer2 s_layer2 || fail_stop layer2

echo "[3] k7: wait until no heavy job of any session runs, then the K7 campaign in the foreground"
K7OK=1
if ! done_mark k7; then
  wait_idle k7
  if [ "$MODE" = run ] && [ ! -s "$W/k7dir" ]; then echo ".runs/$(date +%Y-%m-%d_%H%M)_v4-K7" > "$W/k7dir"; fi
  [ "$MODE" = dry ] && echo "    campaign folder: $(cat "$W/k7dir" 2>/dev/null || echo ".runs/<start time>_v4-K7 (fixed at the start, kept for a rerun)")"
fi
if ! run_step k7 s_k7; then
  K7OK=0
  D=$Q/$(cat "$W/k7dir")
  { echo "# K7 stopped ($(date '+%F %T')): steps 4-5 skipped, step 6 next"; echo
    echo "Campaign folder: $D"; echo
    echo "Manifest 'stopped': $(grep -E '^stopped:' "$D/manifest.yaml" 2>/dev/null || echo '-')"; echo
    echo "Gate report, first lines:"; echo; head -20 "$D/gate-report.md" 2>/dev/null; echo
    echo "Last lines of the step output ($W/k7.out):"; echo; tail -20 "$W/k7.out"; } > "$R/chain-k7-stop.md"
  line SKIP k7after "K7 stopped: reason in R/chain-k7-stop.md"
  line SKIP k7rescore "K7 stopped"
fi

if [ $K7OK = 1 ]; then
  echo "[4] k7after: client-disconnect and health report; condition: step 3 DONE"
  run_step k7after s_k7after || fail_stop k7after
  echo "[5] k7rescore: wait until the emulation guard is idle; K7 runs into the lists; rescore.sh 8; score 0.5 end"
  done_mark k7rescore || wait_idle k7rescore
  run_step k7rescore s_k7rescore || fail_stop k7rescore
fi

echo "[6] simpass: wait until no heavy job runs; lanes by free disk (two if free - ${TWO_NEED} > ${STOP_GB}, one if free - ${ONE_NEED} > ${STOP_GB}, else not started)"
done_mark simpass || wait_idle simpass
f=$(free_gb)
if [ "$MODE" = dry ]; then
  echo "    lanes with the disk now (${f} GB): $(lane_for "$f"); if K7 takes its planned ~35 GB first: $((f - 35)) GB -> $(lane_for $((f - 35)))"
  echo "    one-lane command (README): $(sim_cmd one | cut -c1-140)..."
  echo "    two-lane command (README): $(sim_cmd two | cut -c1-140)..."
fi
if ! done_mark simpass && [ "$(lane_for "$f")" = none ]; then
  msg="not started: ${f} GB free; one lane needs ${ONE_NEED} GB (README line 38) and must leave more than ${STOP_GB} GB, i.e. more than $((ONE_NEED + STOP_GB)) GB free"
  [ "$MODE" = run ] && echo "# Simulation detector pass $(date '+%F %T'): $msg" > "$R/chain-simpass-not-started.md"
  line SKIP simpass "$msg (R/chain-simpass-not-started.md)"
else
  run_step simpass s_simpass || fail_stop simpass
fi
line END chain "all steps handled"
