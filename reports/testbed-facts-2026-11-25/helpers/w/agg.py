import json,sys,statistics as st,collections as C,os
S=sys.argv[1]
for grp in ['dev','heldout']:
    runs=[l.strip() for l in open(f'{S}/{grp}-runs.txt') if l.strip()]
    keys=C.defaultdict(C.Counter); caps=[];capsU=[];bgs=[];Ds=[];acc=set();dur=[];missing=[]
    pts=C.Counter(); nshaped=C.Counter(); bgflows=[]
    for r in runs:
        p=os.path.join(r,'v3-plan.json')
        if not os.path.exists(p): missing.append(r);continue
        d=json.load(open(p))
        for k in ['campaign','type','topology','aqm','bg_mode','rtt_set','pfifo_limit_ms','stimulus','phase','point']:
            keys[k][str(d.get(k))]+=1
        pts[(d.get('s'),d.get('U'))]+=1
        dur.append(d.get('duration_s'))
        sh=0
        for e,v in d.get('egress',{}).items():
            if v.get('shaped'):
                sh+=1;caps.append(v['C_e_mbps']);bgs.append(v['BG_e_mbps']);Ds.append(v['D_e_mbps'])
        nshaped[sh]+=1
        for c,x in (d.get('access_delay_ms') or {}).items(): acc.add(x)
    print('=====',grp,len(runs),'missing',len(missing))
    for k,v in keys.items(): print(k,dict(v))
    print('s,U',dict(pts)); print('shaped egress per run',dict(nshaped))
    f=lambda a:(min(a),st.median(a),max(a),len(a))
    print('C_e',f(caps));print('BG_e',f(bgs));print('D_e',f(Ds));print('dur',f(dur));print('acc',sorted(acc))
    print('topkeys',sorted(d.keys()))
