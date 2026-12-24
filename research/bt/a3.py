exec(open('ana.py').read().split("if __name__=='__main__'")[0])
import itertools
v=b[b.v2].copy()
print('--- combos v2'); 
for nm,x in {'ER>=.5':v[v.er>=.5],'ER<.5':v[v.er<.5],'ER>=.4':v[v.er>=.4],'long ER>=.5':v[(v.er>=.5)&(v.d>0)],'short ER>=.5':v[(v.er>=.5)&(v.d<0)],'long ER<.5':v[(v.er<.5)&(v.d>0)],'short ER<.5':v[(v.er<.5)&(v.d<0)]}.items(): show(nm,x)
z=v.copy(); z[['net','r']]=run(z,mode='trail',T=None,hold=10); z=z[z.net.notna()]; show('trail, long',z[z.d>0]); show('trail, ER>=.5',z[z.er>=.5]); show('trail, long ER>=.5',z[(z.d>0)&(z.er>=.5)])
print('--- quarters'); 
for nm,x in {'v2 all':v,'v2 long':v[v.d>0],'v2 short':v[v.d<0],'ER>=.5':v[v.er>=.5],'ER<.5':v[v.er<.5]}.items(): print(nm.ljust(10),x.groupby('q').net.mean().round(2).to_dict())
print('gross of cost v2',(v.net+.1).groupby(v.per).mean().round(3).to_dict())
# search: all pairs of simple half-splits, chosen on A, judged on B
cs=['er','er20','al','nd5','nd20','sld','rs','score','rk','rv','adr','size','vol','cpct','tight','n','emad','vsd','slo','gap20','crosses']
for lab,D in (('v2',v),('all setups',b)):
    A=D[D.per=='A'];B=D[D.per=='B']; F={}
    for c in cs:
        m=A[c].median(); F[c+' high']=(A[c]>m,B[c]>m); F[c+' low']=(A[c]<=m,B[c]<=m)
    F['long']=(A.d>0,B.d>0);F['short']=(A.d<0,B.d<0);F['base1']=(A.base_no==1,B.base_no==1);F['not 09:15']=(A.hr!='09:15',B.hr!='09:15')
    R=[]
    for k in itertools.combinations(F,2):
        a_=F[k[0]][0]&F[k[1]][0]; b_=F[k[0]][1]&F[k[1]][1]
        if a_.sum()<400 or b_.sum()<250: continue
        R.append((k,a_.sum(),A.net[a_].mean(),b_.sum(),B.net[b_].mean()))
    R=pd.DataFrame(R,columns=['k','na','a','nb','b']).sort_values('a',ascending=False)
    print('---',lab,'pairs',len(R),'rank corr A/B',R.a.corr(R.b,method='spearman').round(2),'top20 A avg',R.a[:20].mean().round(2),'-> B',R.b[:20].mean().round(2),'| all pairs B',R.b.mean().round(2),'both>0:',((R.a>0)&(R.b>0)).sum())
    print(R.head(10).round(2).to_string(index=False))
    print(R[(R.a>0)&(R.b>0)].assign(m=lambda q:q[['a','b']].min(axis=1)).sort_values('m',ascending=False).head(6).round(2).to_string(index=False))
