import json,collections,sys,re
S='/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/5363924b-068f-4123-bf1c-f65ab759cae3/scratchpad/setup'
R=json.load(open(S+'/var/runs.json'))
R=[r for r in R if r['block']!='GATE' and not (r['camp'].endswith('v3') and r['block'] in('G1','G2','G3'))]
def show(name,pred,key):
    sel=[r for r in R if pred(r)]
    g=collections.OrderedDict()
    for r in sel:
        k=str(key(r)); d=g.setdefault(k,dict(n=0,uniq=set(),dev=0,ho=0,aqm=set(),cc=set(),blk=set(),seeds=set(),pt=set()))
        d['n']+=1; d['uniq'].add(r['run']); d['dev']+=r['set']=='dev'; d['ho']+=r['set']=='ho'; d['aqm'].add(r['aqm']); d['cc'].add(r['cc']); d['blk'].add(r['camp'].split('_')[-1]+':'+r['block']+':'+r['type']); d['seeds'].add(r['seed']); d['pt'].add(f"s{r['s']}/U{r['U']}")
    print('##',name,'folders',len(sel),'unique names',len(set(r['run'] for r in sel)),'dev',sum(r['set']=='dev' for r in sel),'ho',sum(r['set']=='ho' for r in sel))
    for k,d in g.items():
        print('  ',k,'| n',d['n'],'uniq',len(d['uniq']),'dev',d['dev'],'ho',d['ho'],'|',','.join(sorted(d['aqm'])),'|',','.join(sorted(d['cc'])),'|',sorted(d['blk']),'| seeds',sorted(d['seeds']),'|',sorted(d['pt']))
V=lambda r:r['variant']
show('rtt',lambda r:r['rtt'] in('wide','x0.5','x4') or 'rtt' in V(r) or 'w16' in V(r) or r['type'] in('fblag','hytb'),lambda r:(r['camp'].split('_')[-1],r['variant'],str(r['acc'])[:80]))
show('jitter',lambda r:r['jf'] or r['jr'],lambda r:(r['camp'].split('_')[-1],r['variant'],'f',r['jf'],'r',r['jr']))
show('loss',lambda r:r['lossv'],lambda r:(r['camp'].split('_')[-1],r['type'],r['lossv']))
show('pfifo depth',lambda r:r['pf'] not in (50.0,None),lambda r:(r['camp'].split('_')[-1],r['variant'],r['pf']))
show('s',lambda r:r['s']!=0.3,lambda r:(r['camp'].split('_')[-1],r['block'],r['type'],r['variant'],r['s'],r['U']))
show('U',lambda r:True,lambda r:(r['camp'].split('_')[-1][:5],r['U']))
show('fps',lambda r:r['fps']!=30,lambda r:(r['camp'].split('_')[-1],r['fps']))
show('ip',lambda r:r['ip']!=4.0,lambda r:(r['camp'].split('_')[-1],r['ip']))
show('phase',lambda r:r['phase']!='sync',lambda r:(r['camp'].split('_')[-1],r['type'],r['phases']))
show('bitrate',lambda r:'bw4' in V(r),lambda r:(r['camp'].split('_')[-1],r['variant'],r['rates']))
show('cc',lambda r:r['cc']!='bbr',lambda r:(r['camp'].split('_')[-1],r['block']))
show('sendbuf',lambda r:r['sb'] not in (None,),lambda r:(r['camp'].split('_')[-1],r['sb'],r['ax']))
show('bg',lambda r:r['bg']!='cbr',lambda r:(r['camp'].split('_')[-1],r['bg'],r['block'],r['type']))
show('nclients',lambda r:r['type'] in('gsize2',) or r['block'] in ('G1','G3') and r['camp'].endswith('K1') or r['type']=='fbscale',lambda r:(r['camp'].split('_')[-1],r['variant'],r['nsub'],r['topo']))
