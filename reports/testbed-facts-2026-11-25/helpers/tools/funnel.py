import json,collections,glob,re
from pathlib import Path
Q=Path('/home/ubuntu/Research/Repos/multirelay/quiclab')
K=['1_load_share','2_ecn','3_mtu','4_health','5_surge','6_phase']
for c in ['2026-11-14_1818_v3','2026-11-16_0105_v4-K1','2026-11-16_0105_v4-K2','2026-11-16_0105_v4-K3']:
    n=0; f=collections.Counter(); anyf=0; gate=0
    for p in glob.glob(str(Q/'.runs'/c/'*'/'v3-checks.json')):
        d=json.load(open(p)); n+=1
        if '-GATE-' in p: gate+=1
        bad=[k for k in K if (d[k].get('ok') if isinstance(d.get(k),dict) else d.get(k)) is False]
        for k in bad: f[k]+=1
        anyf+=bool(bad)
    m=(Q/'.runs'/c/'manifest.yaml').read_text()
    hu=re.search(r"^health_unverified:\n  runs:\n((?:  - .*\n)+)", m, re.M)
    print(c,'runs with checks',n,'(gate runs',gate,') any-fail',anyf,dict(f),'health_unverified',len(hu.group(1).splitlines()) if hu else 0)
# step0b rows
R=[json.loads(x) for x in open(Q/'reports/npr-step0b-2026-11-17/rows.jsonl') if x.strip()]
S={json.loads(x)['run']:json.loads(x) for x in open(Q/'reports/scope-2026-11-20/runs.jsonl') if x.strip()}
print('step0b rows',len(R),collections.Counter(r.get('campaign') for r in R))
ok=[r for r in R if 'error' not in r and r['truth']]
print(' no error + truth',len(ok))
st=collections.Counter((r.get('campaign'),S.get(r['run'],{}).get('status')) for r in ok); print(' scope',st)
inn=[r for r in ok if S.get(r['run'],{}).get('status')=='in']
print(' in',len(inn),'leaves>=2',sum(1 for r in inn if sum(1 for v in r['truth'].values() if v['level']=='leaf')>=2))
V=[json.loads(x) for x in open(Q/'reports/npr-2026-11-17/a4/valset/rows.jsonl') if x.strip()]
print('valset rows',len(V),collections.Counter(r.get('table') for r in V), 'errors',sum('error' in r for r in V))
v=[r for r in V if r.get('table') in ('main','robustness') and r.get('truth')]
print(' main/rob+truth',len(v))
v2=[r for r in v if sum(1 for x in r['truth'].values() if x['level']=='leaf')>=2]; print(' >=2 leaves',len(v2))
print(' scope',collections.Counter(S.get(r['run'],{}).get('status') for r in v2))
v3=[r for r in v2 if S.get(r['run'],{}).get('status')=='in']; print(' in',len(v3),collections.Counter((r['campaign'],r['table']) for r in v3))
