#!/bin/sh
# 2026-11-21 chain (3 cores): step B report with crc32 shift seeds (all rows), appendix S2/S4/S6, addition E,
# then item 8 SBD baselines rows + report. Each step guarded; outputs under reports/, farms outside quiclab.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/scoring-audit-2026-11-19
S=reports/scope-2026-11-20
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') chain2 disk free ${free} GB" >> $D/chain2.log
[ "$free" -lt 20 ] && { echo "under 20 GB: not started" >> $D/chain2.log; exit 3; }
G="python3 reports/batch_guard.py auto --session npr-k5 --cores 3 --expect +1h"
$G --what "step B report, crc32 seeds" -- nice -n 19 .venv/bin/python3 $D/stepb_report.py --jobs 3 > $D/stepb-report.log 2>&1
$G --what "appendix S2/S4/S6 shifted" -- nice -n 19 .venv/bin/python3 $D/appendix_shift.py --jobs 3 > $D/appendix.log 2>&1
$G --what "addition E worked episodes" -- nice -n 19 .venv/bin/python3 $D/e_worked.py > $D/e-worked.log 2>&1
$G --what "item 8 SBD baselines rows" -- nice -n 19 .venv/bin/python3 $S/sbd8.py rows --jobs 3 >> $S/sbd8.log 2>&1
nice -n 19 .venv/bin/python3 $S/sbd8.py report > $S/sbd8-report.log 2>&1
date '+%F %T' > $D/chain2.done
