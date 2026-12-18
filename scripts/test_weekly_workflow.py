import unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
import weekly_workflow as w
class WeeklyFlowTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);base=Path(self.tmp.name)
  self.db=patch.object(w,'DB',base/'weekly.sqlite3');self.db.start();self.addCleanup(self.db.stop)
  self.art=patch.object(w,'ART',base/'artifacts');self.art.start();self.addCleanup(self.art.stop)
  self.slots={'student':'学生甲','period':'2026.11.09—11.15','goals':'研究城市收缩','progress':'完成指标清单','plan':'下周核对数据口径'}
  self.report='# 模拟周报\n\n'+'\n\n'.join('## '+h+'\n\n'+('尚未完成；下周统一口径' if h=='问题与思考' else '模拟研究材料') for h in w.HEADINGS)
 def model(self,p):
  return {'report':self.report,'issues':[{'issue_id':x['issue_id'],'status':'planned','evidence':'下周核对数据口径','necessary':'核对口径','sufficient':'仅有计划，尚未完成','suggestion':'补充核对表'} for x in p['history']],'guidance':['先补证据，再判断完成。']}
 def create(self):return w.review({'slots':self.slots,'source':'mock'},self.model)
 def test_initial_and_re_review_no_overwrite(self):
  r=self.create();edited=self.report+'\n学生修改'
  result=w.review({'id':r['id'],'revision':r['revision'],'report':edited},self.model)
  self.assertEqual(result['report'],edited);self.assertEqual(result['revision'],2);self.assertFalse(w.ART.exists());self.assertEqual(result['issues'][0]['status'],'planned')
 def test_missing_no_model(self):
  with self.assertRaises(ValueError):w.review({'slots':{}},lambda p:self.fail('model called'))
 def test_identity_history_isolation(self):
  self.assertEqual(w.history(self.slots|{'student':'其他学生'},'mock'),[])
  self.assertEqual(w.history(self.slots,'submitted'),[])
  self.assertEqual(w.history(self.slots|{'period':'2020.01.01'},'mock'),[])
 def test_save_revision_and_stale_submit(self):
  r=self.create();saved=w.save({'id':r['id'],'revision':1,'report':self.report+'\n新版本'})
  with self.assertRaises(ValueError):w.submit({'id':r['id'],'revision':1,'report':self.report,'confirmed':True})
  self.assertEqual(saved['status'],'editing')
 def test_confirm_required(self):
  r=self.create()
  with self.assertRaises(ValueError):w.submit({'id':r['id'],'revision':1,'report':self.report})
  self.assertFalse(w.ART.exists())
 def test_final_artifacts_idempotent_and_full_notes(self):
  from pptx import Presentation
  r=self.create();b={'id':r['id'],'revision':1,'report':self.report,'confirmed':True};final=w.submit(b)
  self.assertEqual(w.submit(b)['final_sha256'],final['final_sha256'])
  self.assertEqual(w.artifact(r['id'],'md').read_text(encoding='utf-8'),self.report)
  ppt=Presentation(w.artifact(r['id'],'pptx'));self.assertEqual(len(ppt.slides),7)
  self.assertIn(self.report,ppt.slides[0].notes_slide.notes_text_frame.text)
  self.assertEqual(w.history(self.slots|{'period':'2026.11.16'},'submitted'),[])
 def test_submitted_history_student_and_time(self):
  r=w.review({'slots':self.slots,'source':'submitted'},self.model);w.submit({'id':r['id'],'revision':1,'report':self.report,'confirmed':True})
  self.assertEqual(len(w.history(self.slots|{'period':'2026.11.16'},'submitted')),1)
  self.assertEqual(w.history(self.slots,'submitted'),[])
  self.assertEqual(w.history(self.slots|{'student':'其他学生','period':'2026.11.16'},'submitted'),[])
 def test_unsupported_resolution_downgraded(self):
  def bad(p):
   x=self.model(p)
   for i in x['issues']:i.update(status='resolved_candidate',evidence='我编造的证据')
   return x
  r=w.review({'slots':self.slots,'source':'mock'},bad)
  self.assertTrue(all(i['status']=='needs_evidence' for i in r['issues']))
 def test_headings_required(self):
  r=self.create()
  with self.assertRaises(ValueError):w.submit({'id':r['id'],'revision':1,'report':'短文','confirmed':True})
 def test_ppt_max_two_per_slot_long_text(self):
  from pptx import Presentation
  r=self.create();long=self.report.replace('模拟研究材料','模拟研究材料。'*300)
  w.submit({'id':r['id'],'revision':1,'report':long,'confirmed':True})
  ppt=Presentation(w.artifact(r['id'],'pptx'));self.assertLessEqual(len(ppt.slides),13)
  self.assertIn('模拟研究材料。'*300,ppt.slides[1].notes_slide.notes_text_frame.text)
if __name__=='__main__':unittest.main()
