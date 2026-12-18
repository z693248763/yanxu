"""Isolated, offline collaboration and local retrieval checks."""
import unittest,json,io,uuid
from unittest.mock import patch
from pathlib import Path
import tempfile
from datetime import date,timedelta
import guidance as g
import group_assets as assets
import research_memory as db
import weekly_workflow as weekly

class GuidanceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for module,name in ((db,'research'),(g.papers,'papers'),(weekly,'weekly')):
            p=patch.object(module,'DB',Path(tmp.name)/(name+'.db'))
            p.start();self.addCleanup(p.stop)
        with db.connect() as c:
            for key in ('student','mentor','stranger'):
                c.execute('INSERT INTO users VALUES (?,?,?,?,?)',(key,key,'','','{}'))
                c.execute('INSERT INTO projects VALUES (?,?,?,?,?)',(key,key,key,'',''))
            c.execute("INSERT INTO console_owner VALUES(1,'mentor')")
        g.change('student',dict(op='request',project_id='student',username='mentor'))
        self.link_id=self.link()['id']

    def link(self):
        return g.board('mentor','mentor',role='mentor')['links'][0]

    def do(self,user,op,**kw):
        return g.change(user,dict(id=self.link_id,revision=self.link()['revision'],op=op,**kw))

    def accept(self):
        self.do('mentor','goal',goal='完成研究设计',keywords='研究设计，样本')

    def test_pair_and_revision(self):
        self.assertEqual(self.link()['status'],'pending')
        with self.assertRaises(ValueError):self.do('stranger','close')
        with self.assertRaises(ValueError):self.do('student','goal',goal='自定',keywords='自定')
        self.accept()
        with self.assertRaises(ValueError):g.change('mentor',dict(id=self.link_id,revision=1,op='close'))
        self.do('mentor','post',kind='约谈',text='周四讨论')
        self.do('student','post',kind='进展反馈',text='已整理问题')
        self.assertEqual(self.link()['posts'][0]['text'],'已整理问题')
        self.do('student','close')
        self.assertFalse(g.board('mentor','mentor',role='mentor')['links'])

    def test_scope_and_consent(self):
        self.accept()
        with self.assertRaises(ValueError):g.board('stranger','student')
        self.assertFalse(g.board('stranger','stranger',role='mentor')['links'])
        row=dict(id='manual',kind='精读',date=g.week(),topic='样本')
        with self.assertRaises(ValueError):self.do('student','share',rows=[row])
        with self.assertRaises(ValueError):self.do('student','share',confirmed=True,rows=[dict(row,id='wrong')])
        self.do('student','share',confirmed=True,rows=[row])
        self.assertEqual(self.link()['weeks'][0]['topics'][0]['depth'],'记录了精读')
        self.do('student','withdraw')
        self.assertFalse(self.link()['weeks'])

    def test_no_raw_text_in_snapshot(self):
        self.accept()
        conv=db.conversation_create('student',dict(project_id='student',title='个人资料'))
        db.chat('student',dict(question='样本量计算：私人问题',confirm_cloud=True,conversation_id=conv['id'],revision=1),lambda *a:{'answer':'私人回答'})
        events=g.board('student','student')['events']
        self.assertEqual(len(events),1)
        self.assertFalse(self.link()['weeks'])
        self.do('student','share',confirmed=True,rows=events)
        result=self.link()
        self.assertNotIn('私人',json.dumps(result,ensure_ascii=False))
        self.assertEqual(result['weeks'][0]['topics'][0]['topic'],'样本')

    def test_index_and_access(self):
        text='样本量的初步估计。\n对问卷质量进行检查。'.encode()
        with self.assertRaises(db.ConsoleDenied):assets.ingest('student','x.md',text)
        self.assertEqual(assets.ingest('mentor','x.md',text)['chunks'],1)
        self.assertTrue(assets.ingest('mentor','y.txt',text)['duplicate'])
        with self.assertRaises(ValueError):assets.search('student','样本')
        assets.manage('mentor',dict(username='student',active=True))
        hit=assets.search('student','样本')[0]
        self.assertIn('问卷',hit['text'])
        self.assertEqual(assets.search('student',code=hit['chunk_id']),[hit])
        digest=assets.overview('mentor',True)['docs'][0]['digest']
        assets.manage('mentor',dict(digest=digest,active=False))
        self.assertFalse(assets.search('student',code=hit['chunk_id']))
        assets.manage('mentor',dict(username='student',active=False))
        with self.assertRaises(ValueError):assets.search('student','样本')

    def test_pdf_and_slides(self):
        import fitz
        from pptx import Presentation
        text='Observations on shade distribution and daily temperature profiles.'
        with fitz.open() as doc:
            page=doc.new_page();page.insert_text((60,60),text)
            assets.ingest('mentor','paper.pdf',doc.tobytes())
        prs=Presentation();slide=prs.slides.add_slide(prs.slide_layouts[0])
        slide.shapes.title.text=text
        file=io.BytesIO();prs.save(file)
        assets.ingest('mentor','slides.pptx',file.getvalue())
        self.assertEqual({x['citation'] for x in assets.search('mentor','shade')},{'paper.pdf · p1','slides.pptx · slide1'})

    def test_weekly_account_scope(self):
        key=str(uuid.uuid4())
        with weekly.connect() as c:
            weekly.put(c,dict(id=key,account='student',status='draft'))
        with patch.object(weekly.REQUEST,'owner','stranger',create=True):
            with self.assertRaises(ValueError):weekly.load(key)
        with patch.object(weekly.REQUEST,'owner','student',create=True):
            self.assertEqual(weekly.load(key)['status'],'draft')

if __name__=='__main__':unittest.main()
