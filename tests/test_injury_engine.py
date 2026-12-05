import unittest
from types import SimpleNamespace
from pathlib import Path
import numpy as np,pandas as pd
import carry_engine as base
from injury_engine import scenario_draw,fast_draw,MODELS,fit_participation,participation_probability
class InjuryEngineTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.fit=base.fit_v0351_historical(pd.read_csv(Path(__file__).resolve().parents[1]/'data/HISTORY_2022_2025.csv').query('season<=2023'))
 def setUp(self):
  self.pf=pd.DataFrame(dict(player_id=['Q','A','B','C'],position=['QB','RB','RB','RB'],depth_rank=[1,1,2,3],recent4_weighted_carries_per_game=[3,0,14,3],recent4_weighted_share=np.array([3,0,14,3])/25,return_eligible=[False,True,False,False],prior_appearance_carries=[0,18,0,0],participation_probability=[1,.65,1,1]));self.t=SimpleNamespace(lead_id='B',lead_prior_share=14/25,lead_p4_carries=14,recent4_rush_mu=25.,p4pass_rate=.55,weighted_team_carries=25.);self.vol=np.full(20000,25,dtype=int)
 def test_conservation(self):
  for m in MODELS:
   _,c=scenario_draw(np.random.default_rng(22),self.t,self.pf,self.fit,self.vol,m);self.assertTrue(np.array_equal(c.sum(1),self.vol))
 def test_report_out_zero(self):
  self.pf.loc[self.pf.player_id.eq('A'),'participation_probability']=0;ns,c=scenario_draw(np.random.default_rng(22),self.t,self.pf,self.fit,self.vol,'COMBINED_75');self.assertTrue((c[:,ns.index('A')]==0).all())
 def test_all_rb_unavailable(self):
  self.pf.loc[self.pf.position.eq('RB'),'participation_probability']=0;ns,c=scenario_draw(np.random.default_rng(22),self.t,self.pf,self.fit,self.vol,'COMBINED_75');self.assertTrue((c[:,[ns.index(i) for i in ['A','B','C']]]==0).all());self.assertTrue(np.array_equal(c.sum(1),self.vol))
 def test_invalid_probability(self):
  self.pf.loc[0,'participation_probability']=1.1
  with self.assertRaises(ValueError):scenario_draw(np.random.default_rng(22),self.t,self.pf,self.fit,self.vol,'COMBINED_75')
 def test_confirmed_inactive_must_be_removed(self):
  self.pf['confirmed_inactive']=[False,True,False,False]
  with self.assertRaises(ValueError):scenario_draw(np.random.default_rng(22),self.t,self.pf,self.fit,self.vol,'COMBINED_75')
 def test_no_change_when_no_return_or_questionable(self):
  self.pf['return_eligible']=False;self.pf['participation_probability']=1.
  a=fast_draw(np.random.default_rng(5),self.t,self.pf,self.fit,self.vol)[1];b=scenario_draw(np.random.default_rng(5),self.t,self.pf,self.fit,self.vol,'COMBINED_75')[1];self.assertTrue(np.array_equal(a,b))
 def test_original_distribution_parity(self):
  ns,a=base.draw_one_team(np.random.default_rng(2026),self.t,self.pf,self.fit,self.vol,len(self.vol),'TWO_STAGE_ROLE_V0351');ns2,b=fast_draw(np.random.default_rng(366),self.t,self.pf,self.fit,self.vol);self.assertEqual(ns,ns2);self.assertLess(np.max(abs(a.mean(0)-b.mean(0))),.25);self.assertLess(np.max(abs((a>=15).mean(0)-(b>=15).mean(0))),.025)
 def test_smoothing(self):
  f=fit_participation(pd.DataFrame({'status':['Questionable','Questionable','Out'],'practice':['Full','Limited','DNP'],'played':[True,False,False]}));self.assertEqual(participation_probability('Out','DNP',f),0);self.assertTrue(0<participation_probability('Questionable','Full',f)<1)
if __name__=='__main__':unittest.main()
