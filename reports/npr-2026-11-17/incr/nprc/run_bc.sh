#!/bin/sh
# NPR-C tests (b) and (c) on the emulation development runs: 2 jobs each.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
$G --what "NPR-C test c (multi-leaf dev runs)" --cores 2 --expect "+30m" -- sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/nprc_emu.py c --jobs 2 > $D/c.log 2>&1" 2>> $D/guard-bc.log &
$G --what "NPR-C test b (leaf-alone, 21 orders)" --cores 2 --expect "+1h" -- sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/nprc_emu.py b --jobs 2 > $D/b.log 2>&1" 2>> $D/guard-bc.log &
wait
.venv/bin/python3 $D/nprc_emu.py report > /dev/null 2>> $D/guard-bc.log
date '+%F %T' > $D/bc.done
