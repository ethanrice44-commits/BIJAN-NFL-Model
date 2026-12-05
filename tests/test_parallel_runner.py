import unittest,json,tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np,pandas as pd
import parallel_runner as r
import postgame_audit as audit
import test_pipeline as fixture
NOW,KICK,GAME=fixture.NOW,fixture.KICK,fixture.GAME

class ParallelTests(unittest.TestCase):
    def setUp(self):
        f=fixture.Integration();f.setUp();self.addCleanup(f.doCleanups);self.f=f;self.root=f.root
        stats=[]
        for row in f.rows:
            for week in range(7,12):stats.append(dict(season=2026,week=week,team=row['team'],opponent_team='BBB' if row['team']=='AAA' else 'AAA',player_id=row['player_id'],player_name=row['player_name'],position=row['position'],carries=12 if row['status']=='INACTIVE' else (5 if row['position']=='RB' else 1),attempts=30 if row['role']=='QB1' else 0))
        stats.append(dict(stats[0],week=12,carries=9999));self.stats=self.root/'stats.csv';pd.DataFrame(stats).to_csv(self.stats,index=False)
    def context(self,status='Questionable',published='2026-11-26T16:20:00Z'):
        c=self.root/'context';c.mkdir();src=c/'fixture.txt';src.write_text('SYNTHETIC TEST ONLY');pd.DataFrame([dict(game_id=GAME,team='AAA',player_id='00-0000004',report_status=status,practice_status='Limited Participation in Practice',return_eligible='YES',prior_appearance_carries=18,missed_team_games=2,prior_appearance_count=4,prior_injury_out="YES",pre_absence_lead="YES",same_team_history="YES",source_file=src.name,source_sha256=r.sha(src),source_url='https://www.nfl.com/test-fixture',published_utc=published,captured_utc='2026-11-26T16:40:00Z',reviewed_by='synthetic fixture')]).to_csv(c/'INJURY_CONTEXT.csv',index=False);return c
    def run_freeze(self,context=None,stage='reviewed',review=True):
        out=self.root/'freeze';
        with patch.object(r,'now',return_value=NOW):ok=r.run(self.f.cap,out,stage,self.f.review if review else None,context,self.stats)
        return ok,out
    def test_reviewed_three_models_shared_draws_and_inactive(self):
        ok,out=self.run_freeze(self.context());self.assertTrue(ok);m,g=audit.verify(out);self.assertEqual(m['context_rows'],1);self.assertEqual(m['stage'],'reviewed');p=pd.read_csv(out/'PLAYER_FORECASTS.csv');c=pd.read_csv(out/'DRAW_CHECKS.csv');self.assertEqual(len(c),6);self.assertEqual(c.conservation_failures.sum(),0);self.assertTrue((c.draws==20000).all());self.assertEqual(c.groupby('team').volume_sha256.nunique().max(),1);self.assertNotIn('00-0000003',set(p.player_id));self.assertEqual(pd.read_csv(out/'PREGAME_STATS_USED.csv').week.max(),11);self.assertFalse(p.bet_ready.any());self.assertEqual(p.groupby(['team','model']).size().nunique(),1);self.assertFalse(c.participation_effect.any());self.assertTrue(c.return_effect.any());
        with np.load(out/'RAW_CARRY_DRAWS.npz') as z:self.assertTrue(np.array_equal(z[f'{GAME}__AAA__A_ORIGINAL'],z[f'{GAME}__AAA__B_PARTICIPATION']))
    def test_no_context_exact_same_draws(self):
        ok,out=self.run_freeze();self.assertTrue(ok)
        with np.load(out/'RAW_CARRY_DRAWS.npz') as z:
            for t in ['AAA','BBB']:self.assertTrue(np.array_equal(z[f'{GAME}__{t}__A_ORIGINAL'],z[f'{GAME}__{t}__C_COMBINED_75']))
    def test_reviewed_missing_evidence_blocks(self):
        self.f.rows.pop(2);self.f.write_review();ok,out=self.run_freeze();self.assertFalse(ok);self.assertFalse((out/'IMMUTABLE_MANIFEST.json').exists())
    def test_early_is_unverified(self):
        ok,out=self.run_freeze(stage='early',review=False);self.assertTrue(ok);m,g=audit.verify(out);self.assertEqual(m['classification'],'UNVERIFIED_EARLY_SHADOW_RESEARCH');self.assertFalse(m['bet_ready'])
    def test_early_questionable_effect(self):
        ok,out=self.run_freeze(self.context(),stage='early',review=False);self.assertTrue(ok);c=pd.read_csv(out/'DRAW_CHECKS.csv');self.assertTrue(c.participation_effect.any());self.assertTrue(c.return_effect.any());self.assertFalse(c.bet_ready.any())
        with np.load(out/'RAW_CARRY_DRAWS.npz') as z:self.assertFalse(np.array_equal(z[f'{GAME}__AAA__A_ORIGINAL'],z[f'{GAME}__AAA__B_PARTICIPATION']))
    def test_template_only_no_freeze(self):
        out=self.root/'template'
        with patch.object(r,'now',return_value=NOW):self.assertFalse(r.run(self.f.cap,out,'early',template_only=True))
        self.assertTrue((out/'INJURY_CONTEXT_TEMPLATE.csv').exists());self.assertFalse((out/'IMMUTABLE_MANIFEST.json').exists())
    def test_late_context_rejected(self):
        with self.assertRaisesRegex(ValueError,'timestamp'):self.run_freeze(self.context(published='2026-11-26T18:10:00Z'))
    def test_conflicting_out_reviewed_rejected(self):
        with self.assertRaisesRegex(ValueError,'conflicts'):self.run_freeze(self.context(status='Out'))
    def test_manifest_tamper_detection(self):
        ok,out=self.run_freeze();(out/'PLAYER_FORECASTS.csv').write_text('tampered')
        with self.assertRaisesRegex(ValueError,'hash mismatch'):audit.verify(out)
    def test_postgame_audit_exact_line_and_missing(self):
        ok,out=self.run_freeze(self.context());act=self.root/'actual.csv';pd.DataFrame([dict(game_id=GAME,team='AAA',player_id='00-0000004',carries=10,source_url='https://www.nfl.com/test-fixture',captured_utc='2026-11-26T22:00:00Z',result_status='FINAL'),dict(game_id=GAME,team='AAA',player_id='00-9999999',carries=2,source_url='https://www.nfl.com/test-fixture',captured_utc='2026-11-26T22:00:00Z',result_status='FINAL')]).to_csv(act,index=False)
        od=self.root/'odds.csv';pd.DataFrame([dict(game_id=GAME,team='AAA',player_id='00-0000004',book='SYNTHETIC',market='RUSH_ATTEMPTS',line=line,side='OVER',american_odds=-110,quote_utc='2026-11-26T16:30:00Z',source_url='https://example.com/test',quote_type=typ) for line,typ in [(10,'ARCHIVED'),(9.5,'HYPOTHETICAL')]]).to_csv(od,index=False)
        h=r.sha(out/'IMMUTABLE_MANIFEST.json');tables=audit.audit(out,act,self.root/'audit',od);self.assertEqual(len(tables['Archived quotes']),3);self.assertEqual(set(tables['Archived quotes'].result),{'PUSH'});self.assertEqual(set(tables['Hypothetical quotes'].result),{'WIN'});self.assertEqual(len(tables['Unpredicted positive']),1);self.assertGreater(len(tables['Missing actuals']),0);self.assertEqual(r.sha(out/'IMMUTABLE_MANIFEST.json'),h);self.assertTrue((self.root/'audit/BIJAN_Postgame_Research.xlsx').exists())
if __name__=='__main__':unittest.main()
