import pandas as pd,numpy as np,json,glob
b=pd.read_pickle('/home/claude/bt/ev0.pkl'); b['day']=b.ent.dt.normalize(); rng=np.random.default_rng(1)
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
v.to_pickle('/home/claude/bt/v20.pkl')

o=v[v.top&(v.tab=='PA')&(v.scan<'2026-11-25')]; print('earlier month',o.scan.min(),o.scan.max(),o.day.nunique())
for n,q in o.groupby('v'): print(n,f(q)); print('   long',f(q[q.d>0]),'\n   short',f(q[q.d<0]),'\n   late',f(q,'late'))
idx=sorted(o.day.unique()); T={n:q.groupby('day').net.agg(['sum','size']).reindex(idx).fillna(0).to_numpy() for n,q in o.groupby('v')}; n0=[n for n in T if n[0]=='H'][0]
for n in T:
    z=[]
    for _ in range(4000):
        i=rng.integers(0,len(idx),len(idx)); a=T[n][i].sum(0); c=T[n0][i].sum(0); z.append(a[0]/a[1]-c[0]/c[1])
    print('vs hourly',n,np.percentile(z,[5,50,95]).round(2))
