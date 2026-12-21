#!/bin/bash
# Task item 6 (the user starts it): both two-input candidates through FlowBot's own detection entry (authors_check.py),
# then our driver unchanged with dccnn_fi02_w55 (authors_ours.py + fb_model_pass.py), on the authors' unpacked scenarios.
# Reads /mnt/sbddisk/flowbot-data/unpacked (read only); writes /mnt/sbddisk/flowbot-data/check. One core.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
V=/home/ubuntu/Research/Repos/multirelay/flowbot/.venv/bin/python
M=/home/ubuntu/Research/Repos/multirelay/flowbot-data/model
X=/mnt/sbddisk/flowbot-data/unpacked
O=/mnt/sbddisk/flowbot-data/check
cd "$HERE"
for S in "$@"; do
  P=$X/test_data/$S/prep_pred
  runs=$(ls $P | sed -n 's/^xdf_pred_\([0-9]*\)-[0-9]*\.csv$/\1/p' | sort -n)
  for t in fi02:dccnn_fi02_w55.pt lastml:last_ml.pt; do
    for r in $runs; do
      [ -f $O/$S/${t%%:*}/predict_infos_$r-$((r+1)).pt ] && continue
      $V -I authors_check.py run $M/${t#*:} ${t%%:*} $P $O/$S $r > /dev/null 2>> $O/$S.err || echo "FAIL check $S $t $r"
    done
  done
  $V -I authors_check.py compare $X/detection/${S}_model_th_v9 $O/$S fi02 lastml > $O/$S.check.json
  D=$O/ours-fi02/$S
  mkdir -p $D/in
  for r in $runs; do
    n=$r-$((r+1))
    [ -f $D/$n.json ] && continue
    $V -I authors_ours.py table $P/xdf_pred_$n.csv $D/in/$n.csv.gz &&
    $V -I fb_model_pass.py $M/dccnn_fi02_w55.pt owd,slr 0.4 $D/$n.json $D/$n.npz $D/in/$n.csv.gz > /dev/null 2>> $O/$S.err \
      || echo "FAIL ours $S $r"
  done
  $V -I authors_ours.py score $X/detection/${S}_model_th_v9 $D $S > $O/$S.ours.json
  echo "done $S"
done
