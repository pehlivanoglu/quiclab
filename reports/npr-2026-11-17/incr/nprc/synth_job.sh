#!/bin/sh
# one synthetic reader run; skipped if its json exists
D=reports/npr-2026-11-17/incr/nprc
case $4 in npr*) O=synth4;; *) O=synth3;; esac
[ -f $D/refine/$O/$1-$2-$3-$4.json ] || nice -n 19 .venv/bin/python3 $D/synth_refine.py run $1 $2 $3 $4
echo "$(date '+%F %T') done $1 $2 $3 $4"
