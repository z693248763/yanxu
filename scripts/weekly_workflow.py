"""Durable human-confirmed weekly workflow. No secrets in records or artifacts."""
import json,re,uuid,sqlite3,hashlib,threading,subprocess,tempfile,os,calendar,copy
import requests
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/'.local/weekly.sqlite3'
ART=ROOT/'.local/weekly-artifacts'
GUARD=threading.RLock()
HEADINGS=['本周目标','阅读与学习','研究进展','问题与思考','下周计划','补充记录']
STATUS={'resolved_candidate','partial','planned','unaddressed','needs_evidence'}
TZ=timezone(timedelta(hours=8))

class ExpiredReport(ValueError):pass
REQUEST=threading.local()
def can_read(r):
 owner=getattr(REQUEST,'owner',None)
 return owner is None or r.get('account')==owner or ('account' not in r and getattr(REQUEST,'legacy',False))
def clock_now():return datetime.now(TZ)
def expiry(value):
 d=datetime.fromisoformat(value)
 if d.tzinfo is None:d=d.replace(tzinfo=TZ)
 month=d.month+3;year=d.year+(month-1)//12;month=(month-1)%12+1
 return d.replace(year=year,month=month,day=min(d.day,calendar.monthrange(year,month)[1])).isoformat()
def is_expired(r):
 if not r.get('expires_at'):return False
 return datetime.fromisoformat(r['expires_at'])<=clock_now()
def check_alive(r):
 if r.get('status')=='expired' or is_expired(r):raise ExpiredReport('周报已超过主机三个月保留期，请查看你已下载的副本')
 return r

def list_reports(filters=None):
 filters=filters or {};items=[];group=profile()['group_id']
 source=filters.get('source','submitted')
 if source not in ('mock','submitted'):raise ValueError('请选择历史来源')
 with GUARD,connect() as c:
  for (raw,) in c.execute('SELECT data FROM reports'):
   r=json.loads(raw)
   if not can_read(r) or r.get('status')=='expired' or is_expired(r) or r.get('group_id')!=group or r.get('source')!=source:continue
   if filters.get('student') and r['slots']['student']!=filters['student']:continue
   if filters.get('from') and r['start']<day(filters['from']):continue
   if filters.get('to') and r['start']>day(filters['to']):continue
   items.append({k:r.get(k) for k in ('id','revision','status','start','submitted_at','expires_at')}|{'student':r['slots']['student'],'period':r['slots']['period'],'source':source,'retention_pending':r['status']=='submitted' and not r.get('submitted_at')})
 return {'items':sorted(items,key=lambda x:(x['start'],x['id']),reverse=True)}

def cleanup_reports(dry_run=True):
 # Only managed record IDs and generated artifacts; never arbitrary paths or old records without dates.
 with GUARD,connect() as c:
  records=[json.loads(x[0]) for x in c.execute('SELECT data FROM reports')]
  expired={r['id'] for r in records if r.get('status')!='expired' and is_expired(r)}
  result={'dry_run':dry_run,'expired_ids':sorted(expired),'pending_legacy':sum(r.get('status')=='submitted' and not r.get('submitted_at') for r in records)}
  if dry_run:return result
  for r in records:
   if r['id'] in expired:
    if not re.fullmatch(r'[a-f0-9-]{36}',r['id']):raise ValueError('清理记录编号待核对')
    for ext in ('md','pptx'):
     target=(ART/(r['id']+'.'+ext)).resolve()
     if target.parent!=ART.resolve():raise ValueError('清理路径超出产物目录')
     target.unlink(missing_ok=True)
    put(c,{'id':r['id'],'status':'expired','expires_at':r['expires_at']})
   elif expired:put(c,r)
  return result
def profile():return json.loads((ROOT/'config/research-group-profile.json').read_text(encoding='utf-8-sig'))
@contextmanager
def connect():
 DB.parent.mkdir(exist_ok=True)
 c=sqlite3.connect(DB);c.execute('PRAGMA secure_delete=ON');c.execute('CREATE TABLE IF NOT EXISTS reports (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
 try:
  with c:yield c
 finally:c.close()
def prune_history(c,r):
 dead=set()
 for (raw,) in c.execute('SELECT data FROM reports'):
  other=json.loads(raw)
  if other.get('status')=='expired' or is_expired(other):dead.add('submitted:'+other['id'])
 removed=any(h.get('issue_id') in dead for h in r.get('history',[]))
 def scrub(obj):
  if isinstance(obj,list):return [scrub(x) for x in obj if not(isinstance(x,dict) and x.get('issue_id') in dead)]
  if isinstance(obj,dict):return {k:scrub(v) for k,v in obj.items()}
  return obj
 if removed:
  clean=scrub(r);r.clear();r.update(clean);r['guidance']=['部分历史资料已超过保留期，请以当前可用依据重新审核。']
 return r
def put(c,r):
 prune_history(c,r)
 c.execute('INSERT OR REPLACE INTO reports VALUES (?,?)',(r['id'],json.dumps(r,ensure_ascii=False)))
def get(c,key):
 x=c.execute('SELECT data FROM reports WHERE id=?',(key,)).fetchone()
 if not x or not can_read(json.loads(x[0])):raise ValueError('请重新创建周报草稿')
 return prune_history(c,check_alive(json.loads(x[0])))
def day(period):
 m=re.match(r'^(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})',period)
 if not m:raise ValueError('周期请以 YYYY.MM.DD 开始')
 return datetime(*map(int,m.groups())).strftime('%Y-%m-%d')
def valid_slots(slots):
 if not isinstance(slots,dict):raise ValueError('请填写本周材料')
 keys=('student','mentor','period','topic','goals','reading','progress','blockers','plan','notes')
 if any(not isinstance(v,str) for v in slots.values()):raise ValueError('请使用文字填写槽位')
 s={k:slots.get(k,'').strip() for k in keys}
 if any(not s[k] for k in ('student','period','goals','progress','plan')):raise ValueError('请填写姓名、周期、目标、进展和计划')
 if any(len(v)>6000 for v in s.values()) or sum(map(len,s.values()))>24000:raise ValueError('请精简本周材料')
 day(s['period']);return s
def history(slots,source):
 p=profile();start=day(slots['period']);items=[]
 if source=='mock' and slots['student']=='学生甲':
  data=json.loads((ROOT/'data/mock_research/scenario.json').read_text(encoding='utf-8'))
  for w in data['weeks']:
   if w['end']<start:
    items.append({'issue_id':'mock:'+w['id'],'source':'mock','date':w['end'],'problem':w['mentor_feedback'],'previous_report':w['fields'][4]})
 # Submitted reports are isolated from mock records, student names and group ids.
 if source=='submitted':
  with connect() as c:
   for (raw,) in c.execute('SELECT data FROM reports'):
    r=json.loads(raw)
    if can_read(r) and r['status']=='submitted' and not is_expired(r) and r['source']=='submitted' and r['group_id']==p['group_id'] and r['slots']['student']==slots['student'] and r['start']<start:
     problem=section_text(r['report'],'问题与思考')
     if not problem and r.get('imported_original'):
      match=re.search(r'^## 二、.*?\n(.*?)(?=^## |\Z)',r['report'],re.M|re.S)
      problem=match.group(1).strip() if match else '请核对原始周报中的未决问题与后续安排'
     items.append({'issue_id':'submitted:'+r['id'],'source':'submitted','date':r['start'],'problem':problem,'previous_report':r['report']})
 return sorted(items,key=lambda x:x['date'])[-12:]
def cloud_review(payload):
 raise ValueError('请在主机 API 中配置周报模型')

def review(body,model=None):
 rid=body.get('id');edited=body.get('report','')
 if not isinstance(edited,str) or len(edited)>32000:raise ValueError('请将周报控制在32000字以内')
 if rid:
  with GUARD,connect() as c:
   old=get(c,rid)
   if old['status']=='submitted':raise ValueError('本周报已定稿，可新建下一期周报')
   if body.get('revision')!=old['revision']:raise ValueError('草稿版本已更新，请载入最新版本')
  slots=old['slots'];source=old['source'];hist=old['history'];revision=old['revision']
  if not edited.strip():raise ValueError('请填写编辑后的周报')
 else:
  slots=valid_slots(body.get('slots'));source=body.get('source','submitted')
  if source not in ('mock','submitted'):raise ValueError('请选择历史来源')
  hist=history(slots,source);revision=0
 group_profile=old.get('group_profile',profile()) if rid else profile()
 # Confirmed meeting tasks remain a separate domain in storage/UI. The wire adapter
 # uses existing Dify issue review protocol; no cloud draft changes are required.
 import meeting_workflow as meetings
 tasks=old.get('meeting_tasks',[]) if rid else meetings.tasks_for(group_profile['group_id'],slots['student'],day(slots['period']),source)
 task_hist=[{'issue_id':'meeting-task:'+t['id'],'source':'meeting','date':t['target_week_start'],'problem':t['text']+'；预期产出：'+(t.get('deliverable') or '待确认')+'；验收：'+(t.get('acceptance') or '待确认'),'previous_report':'会议确认任务，待本周证据核对；不是已经完成'} for t in tasks]
 # Stale historical report copies must not be resent after expiry.
 if rid:
  valid_ids={x['issue_id'] for x in history(slots,source)}
  hist=[h for h in hist if h['source']!='submitted' or h['issue_id'] in valid_ids]
 payload={'group_profile':group_profile,'slots':slots,'history':hist+task_hist,'edited_report':edited}
 raw=model(payload) if model else cloud_review(payload)
 if isinstance(raw,str):
  raw=re.sub(r'^```(?:json)?\s*|\s*```$','',raw.strip());raw=json.loads(raw)
 if not isinstance(raw,dict):raise ValueError('请重试获取结构化审核')
 report=edited if rid else raw.get('report','')
 if not rid and isinstance(report,str) and not report.startswith('# '):
  report='# '+slots['student']+' · 科研周报\n\n'+slots['period']+'\n导师：'+(slots.get('mentor') or '待填写')+'\n\n'+report
 validate_report(report)
 issues=raw.get('issues',[]);guidance=raw.get('guidance',[])
 if not isinstance(issues,list) or not isinstance(guidance,list) or any(not isinstance(x,str) for x in guidance):raise ValueError('审核建议结构待重试')
 expected={x['issue_id'] for x in hist+task_hist}
 if {x.get('issue_id') for x in issues if isinstance(x,dict)}!=expected or len(issues)!=len(expected):raise ValueError('历史问题审核需要逐条覆盖，请重试')
 for x in issues:
  if x.get('status') not in STATUS or any(not isinstance(x.get(k),str) for k in ('evidence','necessary','sufficient','suggestion')):raise ValueError('审核明细待重试')
  # Evidence must be an exact quote of the current report/slots; unsupported closure is downgraded.
  current=edited if rid else '\n'.join(slots.values())
  if x['status']=='resolved_candidate' and x['evidence'] and x['evidence'] in slots['plan'] and x['evidence'] not in slots['progress'] and not edited:
   x['status']='planned';x['sufficient']='目前证据来自下周计划，完成情况需在后续进展中核对'
  if x['status']=='resolved_candidate' and (not x['evidence'].strip() or x['evidence'] not in current):
   x['status']='needs_evidence';x['sufficient']='请补充可核对的本周完成证据'
 task_reviews=[dict(x,task_id=x['issue_id'].split(':',1)[1]) for x in issues if x['issue_id'].startswith('meeting-task:')]
 issues=[x for x in issues if not x['issue_id'].startswith('meeting-task:')]
 r={'id':rid or str(uuid.uuid4()),'revision':revision+1,'status':'draft','group_id':group_profile['group_id'],'group_profile':group_profile,'source':source,'start':day(slots['period']),'slots':slots,'report':report,'history':hist,'issues':issues,'meeting_tasks':tasks,'task_reviews':task_reviews,'guidance':guidance,'updated_at':clock_now().isoformat(),'versions':(old.get('versions',[]) if rid else [])+[{'revision':revision+1,'report':report,'issues':issues,'task_reviews':task_reviews}]}
 with GUARD,connect() as c:
  if getattr(REQUEST,'owner',None):r['account']=REQUEST.owner
  if rid and get(c,rid)['revision']!=revision:raise ValueError('草稿已在另一窗口更新，请重新载入')
  put(c,r)
 return r
def validate_report(report):
 if not isinstance(report,str) or not report.strip() or len(report)>32000:raise ValueError('请提供完整周报')
 if re.findall(r'^##\s+(.+?)\s*$',report,re.M)!=HEADINGS:raise ValueError('请保留六个周报章节标题，正文可自由修改')
def section_text(report,heading):
 m=re.search(r'^##\s+'+re.escape(heading)+r'\s*\n(.*?)(?=^##\s|\Z)',report,re.M|re.S)
 return m.group(1).strip() if m else ''
def save(body):
 validate_report(body.get('report'))
 with GUARD,connect() as c:
  r=get(c,body.get('id'))
  if r['status']=='submitted':raise ValueError('本周报已定稿')
  if body.get('revision')!=r['revision']:raise ValueError('草稿版本已更新，请重新载入')
  r.update(report=body['report'],revision=r['revision']+1,status='editing',updated_at=clock_now().isoformat())
  r['versions'].append({'revision':r['revision'],'report':r['report'],'event':'student_edit'})
  put(c,r);return r
def submit(body):
 if body.get('confirmed') is not True:raise ValueError('请确认提交当前周报')
 validate_report(body.get('report'))
 with GUARD,connect() as c:
  r=get(c,body.get('id'))
  if r['status']=='submitted':
   if body['report']!=r['report']:raise ValueError('该周报已有定稿，请新建周报')
   return r
  if body.get('revision')!=r['revision']:raise ValueError('草稿版本已更新，请重新载入')
  r.update(report=body['report'],revision=r['revision']+1,status='submitted')
  r['submitted_at']=clock_now().isoformat();r['expires_at']=expiry(r['submitted_at'])
  r['final_sha256']=hashlib.sha256(r['report'].encode()).hexdigest()
  r['versions'].append({'revision':r['revision'],'report':r['report'],'event':'student_confirmed'})
  ART.mkdir(exist_ok=True);ppt=ART/(r['id']+'.pptx');md=ART/(r['id']+'.md')
  # Artifacts rendered from the exact student-confirmed snapshot, with no rewriting model call.
  make_ppt(r,ppt);md.write_text(r['report'],encoding='utf-8')
  r['downloads']={ext:'/api/weekly/artifact?id='+r['id']+'&format='+ext for ext in ('md','pptx')}
  put(c,r);return r
def load(key):
 if not isinstance(key,str) or not re.fullmatch(r'[a-f0-9-]{36}',key):raise ValueError('请选择周报')
 with connect() as c:return get(c,key)
def artifact(key,fmt):
 r=load(key)
 if r['status']!='submitted' or fmt not in ('md','pptx'):raise ValueError('确认提交后即可下载')
 if fmt not in r.get('downloads',{}):raise ValueError('导入原稿未生成此格式；请选择Markdown原文下载')
 return ART/(r['id']+'.'+fmt)
def make_ppt(r,path):
 from pptx import Presentation
 from pptx.util import Inches,Pt
 from pptx.dml.color import RGBColor
 prs=Presentation();prs.slide_width=Inches(13.333);prs.slide_height=Inches(7.5)
 blue=RGBColor(28,88,164);ink=RGBColor(34,46,64)
 def textbox(slide,x,y,w,h,text,size,color):
  box=slide.shapes.add_textbox(Inches(x),Inches(y),Inches(w),Inches(h));tf=box.text_frame;tf.word_wrap=True
  for i,line in enumerate(text.split('\n')):
   p=tf.paragraphs[0] if i==0 else tf.add_paragraph();p.text=line;p.font.name='Microsoft YaHei';p.font.size=Pt(size);p.font.color.rgb=color
  return box
 def page(title,body,notes):
  s=prs.slides.add_slide(prs.slide_layouts[6]);textbox(s,.7,.45,12,.45,'研序 / '+r['slots']['student']+' · '+r['slots']['period'],12,blue)
  textbox(s,.7,1.2,12,.8,title,30,blue);textbox(s,.8,2.3,11.7,4.3,body,22,ink)
  textbox(s,11.8,7,1,.3,str(len(prs.slides)),10,blue);s.notes_slide.notes_text_frame.text=notes
 page('一周研究进展',r['slots'].get('topic') or profile()['name'],r['report']+'\n\n确认快照 SHA256: '+r['final_sha256'])
 for heading in HEADINGS:
  full=section_text(r['report'],heading)
  # Extractive presentation: source text, no invented findings. Full section remains in speaker notes.
  lines=[x.strip(' -*\t') for x in re.split(r'\n+|(?<=[。；！？])',full) if x.strip(' -*\t')]
  pieces=[]
  for line in lines:
   while len(line)>72:pieces.append(line[:72]);line=line[72:]
   if line:pieces.append(line)
  chunks=[pieces[:5]] if len(pieces)<=5 else [pieces[:5],pieces[5:10]]
  for i,chunk in enumerate(chunks):
   suffix=f' · {i+1}/{len(chunks)}' if len(chunks)>1 else ''
   label='\n\n完整原文见演讲者备注。' if len(pieces)>10 and i==1 else ''
   page(heading+suffix,'\n'.join('• '+x for x in chunk)+label,'来源：学生确认周报 / '+heading+'\n'+full)
 prs.save(str(path))

def update_profile(body):
 allowed={'group_id','name','discipline','reviewer_role','focus','evidence_criteria','tone','sections','slides_per_section'}
 if not isinstance(body,dict) or set(body)!=allowed:raise ValueError('请填写全部画像槽位')
 for key in ('group_id','name','discipline','reviewer_role','tone'):
  if not isinstance(body[key],str) or not 1<=len(body[key])<=500:raise ValueError('画像文字请控制在500字以内')
 if not re.fullmatch(r'[a-z0-9-]{3,80}',body['group_id']):raise ValueError('课题组标识使用小写字母、数字与连字符')
 for key in ('focus','evidence_criteria'):
  if not isinstance(body[key],list) or not 1<=len(body[key])<=12 or any(not isinstance(x,str) or not 1<=len(x)<=500 for x in body[key]):raise ValueError('方向与证据标准每项500字以内')
 if body['sections']!=HEADINGS or body['slides_per_section']!=2:raise ValueError('当前演示版采用六章节、每节最多两页')
 path=ROOT/'config/research-group-profile.json'
 with GUARD:
  temp=path.with_suffix('.tmp');temp.write_text(json.dumps(body,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)
 return body
