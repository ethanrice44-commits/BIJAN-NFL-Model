"""Research-only experimental wrapper of the unchanged BIJAN carry model."""
from types import SimpleNamespace
import numpy as np
import carry_engine as base
MODELS={'BASELINE':(0.,False),'RETURN_75':(.75,False),'RETURN_PRIOR':(1.,False),'PARTICIPATION':(0.,True),'COMBINED_75':(.75,True)}
def fit_participation(rows):
    y=rows.played.astype(int); gp=(y.sum()+1)/(len(y)+2)
    s=rows.groupby('status').played.agg(['sum','count']); sp=rows.groupby(['status','practice']).played.agg(['sum','count']); ps=((s['sum']+1)/(s['count']+2)).to_dict()
    return {'global':float(gp),'status':ps,'practice':{(a,b):float((x['sum']+10*ps[a])/(x['count']+10)) for (a,b),x in sp.iterrows()}}
def participation_probability(status,practice,fit):
    if status is None:return 1. # unknown; retain provisional candidate, not official active status
    if status=='Out':return 0. # reported out scenario, not official inactive certification
    return float(fit['practice'].get((status,practice),fit['status'].get(status,fit['global'])))
def draw_multinomial(rng,n,p):
    p=np.asarray(p,float);n=np.asarray(n,int);p=np.broadcast_to(p,(len(n),p.shape[-1]));k=p.shape[1];out=np.zeros((len(n),k),np.int16);rem=n.copy();denom=p.sum(axis=1)
    for j in range(k-1):
        prob=np.divide(p[:,j],denom,out=np.zeros(len(n)),where=denom>1e-15);out[:,j]=rng.binomial(rem,np.clip(prob,0,1));rem-=out[:,j];denom-=p[:,j]
    out[:,-1]=rem;return out

def fast_draw(rng,t,pf,fit,vol):
    """Same allocation distributions as V0351; vectorized multinomial sampling."""
    pf=pf.sort_values(['position','player_id']).reset_index(drop=True);names=pf.player_id.tolist()+['RESIDUAL_NON_ROSTER_OR_NON_RB'];rb=np.flatnonzero(pf.position.eq('RB').to_numpy());n=len(vol)
    share=pf.recent4_weighted_share.to_numpy(float)+np.where(pf.position.eq('RB'),.003,.001)
    if share.sum()>.98:share*=.98/share.sum()
    share=np.r_[share,max(.005,1-share.sum())];share/=share.sum();counts=draw_multinomial(rng,vol,rng.dirichlet(np.maximum(share*60,.08),size=n))
    if len(rb)>=2:
        li=names.index(t.lead_id);X=np.array([[np.clip(t.lead_prior_share,.01,.95),np.clip(t.recent4_rush_mu,1,70),np.clip(t.lead_p4_carries,0,70),t.p4pass_rate]])
        z=float(np.clip(fit['zero'].predict_proba(X)[0,1],0,.9));m=float(np.clip(fit['positive'].predict(X)[0],.01,.98));m=float(np.clip(m/max(share[rb].sum(),.10),.02,.97));k=fit['kappa'];q=rng.beta(max(.01,m*k),max(.01,(1-m)*k),size=n);q=np.where(rng.random(n)<z,0,q);nrbs=counts[:,rb].sum(axis=1).astype(int);lead=rng.binomial(nrbs,q);others=rb[rb!=li];other=draw_multinomial(rng,nrbs-lead,share[others]/share[others].sum());counts[:,rb]=0;counts[:,li]=lead;counts[:,others]=other
    assert np.array_equal(counts.sum(axis=1),vol)
    return names,counts

def scenario_draw(rng,t,pf,fit,volume,model):
    alpha,availability=MODELS[model];pf=pf.sort_values(['position','player_id']).reset_index(drop=True).copy();names=pf.player_id.tolist()+['RESIDUAL_NON_ROSTER_OR_NON_RB'];n=len(volume)
    if n<20000:raise ValueError('At least 20,000 draws required')
    if not np.isfinite(pf.participation_probability).all() or not pf.participation_probability.between(0,1).all():raise ValueError('Invalid probabilities')
    if pf.player_id.duplicated().any():raise ValueError('Duplicate identity')
    if 'confirmed_inactive' in pf and pf.confirmed_inactive.astype(bool).any():raise ValueError('Exclude confirmed inactive players from every model pool')
    rb=pf.position.eq('RB').to_numpy();orig=pf.recent4_weighted_carries_per_game.to_numpy(float);share=pf.recent4_weighted_share.to_numpy(float);mass=share[rb].sum();weights=orig.copy();mask=rb&pf.return_eligible.to_numpy(bool);weights[mask]=(1-alpha)*orig[mask]+alpha*pf.prior_appearance_carries.to_numpy(float)[mask]
    pp=np.where(rb,pf.participation_probability,1.) if availability else np.ones(len(pf))
    if not ((alpha and mask.any()) or (availability and (pp<1).any())):return fast_draw(rng,t,pf,fit,volume)
    active=rng.random((n,len(pf)))<pp;states,inverse=np.unique(active,axis=0,return_inverse=True);out=np.zeros((n,len(names)),np.int16)
    for i,state in enumerate(states):
        rows=np.flatnonzero(inverse==i);sub=pf.loc[state].copy();sub['recent4_weighted_carries_per_game']=sub.recent4_weighted_carries_per_game.astype(float);active_rb=rb&state;tr=SimpleNamespace(**vars(t))
        if active_rb.any():
            if (alpha and mask.any()) or (availability and not state.all()):
                w=weights[active_rb]+.01;w=w/w.sum();sub.loc[sub.position.eq('RB'),'recent4_weighted_share']=mass*w;sub.loc[sub.position.eq('RB'),'recent4_weighted_carries_per_game']=mass*w*t.weighted_team_carries
            lead=sub[sub.position.eq('RB')].sort_values(['recent4_weighted_carries_per_game','depth_rank','player_id'],ascending=[False,True,True]).iloc[0];tr.lead_id=lead.player_id;tr.lead_prior_share=float(lead.recent4_weighted_share);tr.lead_p4_carries=float(lead.recent4_weighted_carries_per_game)
        newnames,counts=fast_draw(rng,tr,sub,fit,volume[rows]);out[np.ix_(rows,[names.index(x) for x in newnames])]=counts
    assert np.array_equal(out.sum(axis=1),volume) and not np.any(out[:,:len(pf)][~active]);return names,out
