import json,yaml,glob,os,collections
S='/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad/setup'
R=json.load(open(S+'/var/runs.json'))
dev=set(x for x in open(S+'/dev-runs.txt').read().split()); ho=set(x for x in open(S+'/heldout-runs.txt').read().split())
C=['/home/ubuntu/Research/Repos/multirelay/quiclab/.runs/'+c for c in ['2026-11-14_1818_v3','2026-11-16_0105_v4-K1','2026-11-16_0105_v4-K2','2026-11-16_0105_v4-K3','2026-11-19_2030_v4-rerun']]+['/mnt/sbddisk/quiclab/.runs/2026-11-19_2213_v4-K5']
rows=[]
for c in C:
  for r in glob.glob(c+'/v*-r[0-9]*'):
    p=json.load(open(r+'/v3-plan.json'))
    if p['block']=='GATE': continue
    t=yaml.safe_load(open(r+'/topology.yaml'))
    rate={k:v.get('rate_kbps') for k,v in t['subscribers'].items()}
    mx=0;eg=None
    for e,d in (p.get('egress') or {}).items():
      if not d.get('shaped') or not d.get('C_e_mbps'): continue
      cl=[x for x in d.get('clients',[]) if x!='sub-ctrl']
      if not cl: continue
      sh=max(rate[x] for x in cl)*1.03/1000/d['C_e_mbps']
      if sh>mx: mx,eg=sh,e
    rows.append((os.path.basename(r),round(mx,3),r in dev,r in ho))
b=collections.Counter()
for n,m,d,h in rows:
  k=round(m*100//2*2)
  b[k]+=1
print(sorted(b.items()))
print('dev',sorted(collections.Counter(round(m*100//2*2) for n,m,d,h in rows if d).items()))
print('ho',sorted(collections.Counter(round(m*100//2*2) for n,m,d,h in rows if h).items()))
for n,m,d,h in sorted(rows,key=lambda x:-x[1])[:12]: print(n,m)
