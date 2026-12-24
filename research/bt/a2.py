exec(open('ana.py').read().split("if __name__=='__main__'")[0])
import json
sys.path.insert(0,'/home/claude/work'); r=pd.read_pickle('/home/claude/work/s.pkl'); r=r[(r.i_rules=='pa')&r.net_pct.notna()].copy()
r['t']=pd.to_datetime(r.signal_time.str[:16]); r['d']=np.where(r.side=='Long',1,-1); m=r.merge(b,left_on=['symbol','t','d'],right_on=['sym','t','d'],how='left',suffixes=('_l',''))
k=m[m.net.notna()]; print('live finished PA',len(r),'matched',len(k),'live avg',k.net_pct.mean().round(3),'bt avg',k.net.mean().round(3),'same within .15:',((k.net-k.net_pct).abs()<.15).mean().round(3),'v2 pass',k.v2.mean().round(2))
print('unmatched kinds',m[m.net.isna()].i_setup.value_counts().head(6).to_dict())
v=b[b.v2].copy(); L=v[v.d>0]; 
for c in ['hr','base_no','state']:
    for x in sorted(v[c].unique()): show(f'{c}={x}',v[v[c]==x])
al=b[b.state!='zz']
sets={'v2':v,'all setups':b,'longs, all':b[b.d>0],'v2 long':L}
X=[('base 2R 5d',{}),('T1',dict(T=1)),('T1.5',dict(T=1.5)),('T3',dict(T=3)),('T3 hold10',dict(T=3,hold=10)),('no target 5d',dict(T=None)),('no target 10d',dict(T=None,hold=10)),('no target 20d',dict(T=None,hold=20)),('hold3',dict(hold=3)),('BE at 1R',dict(mode='be')),('trail after 1R',dict(mode='trail',T=None,hold=10)),('stop 1 ADR',dict(stopx=1.)),('stop 1.5ADR T2 10d',dict(stopx=1.5,hold=10)),('confirm candle',dict(ent='confirm')),('pullback entry',dict(ent='pull')),('pullback, T3 10d',dict(ent='pull',T=3,hold=10))]
for nm in ['v2','v2 long','all setups']:
    print('---',nm)
    for a_,kw in X:
        z=sets[nm].copy(); z[['net','r']]=run(z,**kw); show(a_,z[z.net.notna()])
print('--- v2 parts, one rule at a time (all setups)')
for nm,c in [('choppy>=4',b.crosses>=4),('against daily trend',((b.d>0)&(b.trend=='down'))|((b.d<0)&(b.trend=='up'))),('flat EMA',b.state=='flat'),('against Nifty 20d',(b.nc>b.s20)!=(b.d>0)),('long & Nifty>50d',(b.d>0)&(b.nc>b.s50)),('short & Nifty<50d',(b.d<0)&(b.nc<b.s50)),('ALL shorts',b.d<0),('ALL longs',b.d>0)]: show(nm,b[c])
print('--- same-day drift: random benchmark'); 
