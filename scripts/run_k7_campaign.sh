#!/usr/bin/env bash
# Campaign K7 (scripts/k7_suite.py): gate block first (one CALM per topology; stops with exit 3 and gate-report.md on a
# failed check), then the campaign, all seed 1 in block order, then seed 2. Run in tmux. The user starts it.
#
#   bash scripts/run_k7_campaign.sh                       # new campaign folder .runs/<ts>_v4-K7
#   bash scripts/run_k7_campaign.sh .runs/<ts>_v4-K7      # resume: finished runs kept, a passed gate not rerun
# After the campaign: .venv/bin/python3 reports/paper-v1-2026-11-27/K7/after.py <campaign folder>
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PY:-.venv/bin/python3}"
"$PY" -c 'import sys; assert sys.version_info >= (3, 12), sys.version' || { echo "need Python >= 3.12 at $PY"; exit 1; }
CAMPAIGN="${1:-.runs/$(date +%Y-%m-%d_%H%M)_v4-K7}"
mkdir -p "$CAMPAIGN"
echo "campaign K7: $CAMPAIGN"
"$PY" scripts/k7_suite.py --set K7 --run --campaign "$CAMPAIGN" 2>&1 | tee -a "$CAMPAIGN/run.log"
