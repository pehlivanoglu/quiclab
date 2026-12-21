"""Join configuration-level outcomes to inventoried experimental settings."""
import csv
import math
import re
from collections import defaultdict
from pathlib import Path
from statistics import mean

out = Path(__file__).resolve().parent
root = out.parent
def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))
def write(name,rows):
    with (out/name).open("w") as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        w.writeheader()
        w.writerows(rows)
s1={r["cell"]:r for r in read(root.parent/"S1/s1-cells.csv") if int(r["usable_runs"] or 0)}
paper={r["name"]:r for r in read(root/"pcfg.csv")}
lag={r["name"]:r for r in read(out/"v8-lag-sma.csv") if r["level"]=="configuration"}
fields="family topology levels routers_on_path leaves clients clients_per_leaf shaped_links unshaped_links access_links access_delay_ms base_rtt_ms stim_kinds stim_u stim_d_s stim_windows stim_per_min hops_hit timing_planned share_windows_overlapping_other_link share_windows_starting_with_other_link gap_to_other_link_p50_s churn background fps gop_ms ip_ratio keyframe_phases_ms bitrates_kbps client_buffer_ms sender_queue_ms adaptation jitter random_loss reverse_path queue_limits".split()
metrics="d_new_alarm d_alarm_on d_P_C d_FA_C d_ton50 d_ton90 d_on_harm ARI_nstd F1_nstd exact_nstd ex1_nstd set_held_nstd".split()
configs=[]
for n in sorted(s1.keys()|paper.keys()|lag.keys()):
    s=s1.get(n,{})
    p=paper.get(n,{})
    g=lag.get(n,{})
    sim=n.startswith("sim-")
    row=dict(name=n,environment="simulation" if sim else "emulation",group_dataset=g.get("dataset",""),detector=p.get("detector",""),paper_runs=p.get("runs",""),group_runs=g.get("runs",""),inventory_runs=s.get("usable_runs",""))
    for k in fields:
        row[k]=s.get(k) or p.get(k,"")
    row["AQM"]=p.get("queue") or s.get("queues","")
    row["AQM"]={"drop-tail":"pfifo","FQ-CoDel":"fq_codel"}.get(row["AQM"],row["AQM"].lower())
    row["CCA"]=(p.get("controller") or s.get("cc","")).lower()
    row["BDP"]={"bdp05":"0.5","bdp1":"1","bdp2":"2","rev":"1"}.get(n.split("-")[-2],"") if "-hytb-" in n else ""
    row["video_share_s"]=p.get("video_share_s","")
    row["load_U"]=p.get("load_U","")
    row["variant"]=s.get("variant","")
    row["scenario_type"]=s.get("type","")
    if sim:row["clients"]=re.search(r'-n(\d+)-',n)[1] if re.search(r'-n(\d+)-',n) else row['clients']
    for k in metrics:row[k]=p.get(k) or g.get(k,"")
    configs.append(row)
write("config-effects-cells.csv",configs)
results=[]
for k in fields+["AQM","CCA","BDP","video_share_s","load_U","variant","scenario_type"]:
    buckets=defaultdict(list)
    for r in configs:
        if r[k] and r[k]!="-": buckets[r["environment"],r[k]].append(r)
    for (env,value),rs in sorted(buckets.items()):
        r=dict(environment=env,setting=k,value=value,configs=len(rs))
        for m in metrics:
            v=[float(x[m]) for x in rs if x[m] and math.isfinite(float(x[m]))]
            r[m+"_configs"]=len(v)
            r[m]=round(mean(v),6) if v else ""
        results.append(r)
write("config-effects-values.csv",results)
print(len(configs),len(results),[(m,sum(bool(r[m]) for r in configs)) for m in metrics])

# Match explicit experiment names by changing one named factor at a time.
from itertools import combinations
patterns = {
    "AQM": r"-(pfifo|codel|fq_codel|pie|red)$",
    "CCA": r"-(bbr|copa)-",
    "sender buffer (ms, name token)": r"-b(0|600|1000|3000)-",
    "adaptation": r"-(on|off)-",
    "RTT profile": r"-(rttwide|rttx05|rttx4)-",
    "jitter (ms)": r"-jit(2|5|10)-",
    "frame rate": r"-fps(15|30|60)-",
    "GOP (ms)": r"-gop(500|1000|2000)-",
    "BDP (TEACUP)": r"-bdp(05|1|2)-",
    "background mode": r"-bg(bursty|mix)-",
    "nominal load": r"-u(105|110|115)-",
    "planned concurrence (%)": r"-f(000|025|050|075|100)-",
    "cross traffic (%)": r"-fbcross-x(20|40|60|80)-",
    "queue limit variant": r"-q(100|300)-",
    "IP ratio": r"-ip(1p2|2|4|6|8)-",
}
pairs=[]
for factor,pattern in patterns.items():
    cohorts=defaultdict(list)
    for row in configs:
        name=row["name"]
        match=re.search(pattern,name)
        if match: cohorts[name[:match.start(1)]+"{}"+name[match.end(1):]].append((match[1],row))
    for cohort,entries in cohorts.items():
        for (va,a),(vb,b) in combinations(entries,2):
            record=dict(factor=factor,cohort=cohort,value_a=va,value_b=vb,config_a=a["name"],config_b=b["name"])
            for metric in metrics:
                if a[metric] and b[metric]:
                    record[metric+"_a"]=a[metric]
                    record[metric+"_b"]=b[metric]
                    record[metric+"_delta_b_minus_a"]=round(float(b[metric])-float(a[metric]),7)
            if len(record)>6:pairs.append(record)
write("config-effects-matched.csv",pairs)
print("matched comparisons:",len(pairs))
