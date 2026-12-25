import pandas as pd,numpy as np,json,glob
b=pd.read_pickle('/home/claude/bt/ev.pkl'); b['day']=b.ent.dt.normalize(); rng=np.random.default_rng(1)
def f(x,c='net'):
    x=x[x[c].notna()]
    if not len(x): return '-'
    g=x.groupby('day')[c].agg(['sum','size']).to_numpy(); m=[(lambda q:q[:,0].sum()/q[:,1].sum())(g[rng.integers(0,len(g),len(g))]) for _ in range(2000)]
    w=x[c][x[c]>0].sum(); l=-x[c][x[c]<0].sum()
    return f"n{len(x):5d} win{(x[c]>0).mean():4.0%} avg{x[c].mean():+.2f}% [{np.percentile(m,5):+.2f},{np.percentile(m,95):+.2f}] PF{w/l:.2f}"
v=b[b.v2].sort_values(['v','tab','scan','score','sym'],ascending=[1,1,1,0,1]).copy()
# Top 5 per scan, at most 2 rejection/shakeout
def top(g):
    k=[];q=0
    for i,r in g.iterrows():
        if len(k)==5:break
        if r.kind!='base':
            if q==2: continue
            q+=1
        k.append(i)
    return k
v['top']=False; v.loc[[i for _,g in v.groupby(['v','tab','scan']) for i in top(g)],'top']=True
v.to_pickle('/home/claude/bt/v2.pkl')
print('period',b.scan.min(),b.scan.max(),b.day.nunique(),'days')
for tab in('PA','PO'):
    print('=====',tab)
    for nm,x in v[v.tab==tab].groupby('v'):
        t=x[x.top]; print(nm); print('   v2 all  ',f(x)); print('   Top5    ',f(t),f"R{t.r.mean():+.2f} risk{t.risk.median():.2f}% gross{t.net.mean()+.1:+.2f} open{(t.why=='open').sum()} stop{(t.why=='stop').mean():.0%} tgt{(t.why=='target').mean():.0%}")
        print('   long    ',f(t[t.d>0])); print('   short   ',f(t[t.d<0])); print('   finished',f(t[t.why!='open'])); print('   intraday',f(t,'intra')); print('   1c late ',f(t,'late'),'same trades on time %+.2f'%t[t.late.notna()].net.mean())
        for a,z in(('11-25','12-09'),('12-10','12-24')): print('   ',a,z,f(t[(t.day>='2026-'+a)&(t.day<='2026-'+z)]))
print('no v2 filter'); 
for k,x in b.groupby(['tab','v']): print(k,f(x))
