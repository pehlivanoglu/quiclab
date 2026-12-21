#!/bin/sh
# evid report once the factor batch has finished (no third core during K5).
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/scope-2026-11-20
while [ ! -f factor.done ]; do sleep 30; done
nice -n 19 ../../.venv/bin/python3 evid_report.py > evid-report.log 2>&1; date '+%F %T' > evid-report.done
nice -n 19 ../../.venv/bin/python3 c_check.py > c-check.log 2>&1; date '+%F %T' > c-check.done
