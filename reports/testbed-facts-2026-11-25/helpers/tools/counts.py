import json,pickle,collections,csv,sys
from pathlib import Path
S=Path('/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad/setup')
Q=Path('/home/ubuntu/Research/Repos/multirelay/quiclab')
B={}
for l in open(Q/'reports/npr-2026-11-17/incr/nprc/refine/corr/build-rows.jsonl'):
    r=json.loads(l)
    if r['cfg']=='a':
        k=r['run']
        if k.startswith('HO-'): k=k.split('-',2)[2]
        B.setdefault(k,[]).append(r)
print('build rows cfg a sets',collections.Counter(x['set'] for v in B.values() for x in v))
def endt(rd):
    for row in csv.DictReader(open(rd/'events.csv')):
        if row['event']=='end': return float(row['applied_s'])
for name in ['dev-runs.txt','heldout-runs.txt']:
    runs=[Path(l.strip()) for l in open(S/name) if l.strip()]
    agg=collections.defaultdict(lambda: collections.Counter()); ncl={}; miss=[]
    tot=collections.Counter(); cls=[]; leaves=collections.Counter(); dup=0
    for rd in runs:
        p=json.load(open(rd/'v3-plan.json'))
        camp=rd.parent.name.split('_')[-1]
        rows=B.get(rd.name,[])
        if len(rows)>1: dup+=1
        rows=[x for x in rows if ((x['set']=='emulation, held-out') if name.startswith('held') else x['set']=='emulation')] or rows
        if not rows: miss.append(rd.name); st={}; c=None
        else:
            x=rows[0]; st=x['stats']
            try:
                pk=pickle.load(open(x['cache'],'rb')); c=len(pk['clients']); nl=len(pk['leaves'])
            except Exception as ex: c=None; nl=None
        dur=p['duration_s']; e=endt(rd)
        for key in [('ALL',),('camp',camp),('topo',p['topology']),('aqm',p['aqm']),('topo x aqm',p['topology']+' / '+p['aqm'])]:
            a=agg[key]; a['runs']+=1; a['dur']+=dur; a['end']+=e or 0
            a['planned']+=st.get('planned',0); a['events']+=st.get('events',0)
            if c is not None:
                a['cmin']=min(a.get('cmin',999),c); a['cmax']=max(a.get('cmax',0),c)
        cls.append(c); leaves[nl]+=1
    print('==',name,'missing build rows:',miss,'dup',dup,'leaves',dict(leaves))
    for k,a in sorted(agg.items()): print(' | '.join(map(str,k)),'| runs',a['runs'],'| dur_s',a['dur'],'| h %.2f'%(a['dur']/3600),'| end_s %.0f'%a['end'],'| planned',a['planned'],'| events',a['events'],'| clients',a.get('cmin'),a.get('cmax'))
