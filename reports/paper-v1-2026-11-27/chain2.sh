#!/bin/bash
# After B chain and C build: B match / rows2 / calm2 / report, then C read / report. Detached; each heavy step guarded.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
P=reports/paper-v1-2026-11-27
G="python3 reports/batch_guard.py auto --session analysis"
until grep -q "chain done" $P/B/chain.log 2>/dev/null && ! pgrep -f "[C]/cbuild.py" >/dev/null; do sleep 30; done
echo "$(date) start" >> $P/chain2.log
(cd $P/B && ../../../.venv/bin/python3 bpass.py match > match.log 2>&1)
echo "$(date) B match: $(grep -o '"mult": [0-9.a-z]*' $P/B/match.json)" >> $P/chain2.log
$G --cores 8 --what "B: matched constant level replay" --expect 00:20 -- .venv/bin/python3 $P/B/bpass.py rows2 --jobs 8 > $P/B/rows2.log 2>&1
$G --cores 8 --what "B: matched constant level calm" --expect 00:10 -- .venv/bin/python3 $P/B/bpass.py calm2 --jobs 8 > $P/B/calm2.log 2>&1
(cd $P/B && ../../../.venv/bin/python3 bpass.py report > report.log 2>&1)
echo "$(date) B report: $(tail -1 $P/B/report.log)" >> $P/chain2.log
$G --cores 8 --what "C: read with R1 / R2 / R3 (+ C6)" --expect 00:20 -- .venv/bin/python3 $P/C/cread.py read --jobs 8 > $P/C/read.log 2>&1
(cd $P/C && ../../../.venv/bin/python3 cread.py report > report.log 2>&1)
echo "$(date) C report: $(tail -1 $P/C/report.log)" >> $P/chain2.log
echo "$(date) chain2 done" >> $P/chain2.log
