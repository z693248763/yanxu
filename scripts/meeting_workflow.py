"""Text meeting copilot. Models suggest; only explicit human confirmation creates tasks."""
import copy,json,uuid,hashlib,re
from datetime import date,timedelta
import weekly_workflow as w

def uid():return str(uuid.uuid4())
def text(value,label,limit=6000,required=True):
 if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):raise ValueError('请核对'+label)
 return value.strip()
def tables(c):
 c.execute('CREATE TABLE IF NOT EXISTS meetings (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
 c.execute('CREATE TABLE IF NOT EXISTS meeting_tasks (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
def store(c,m):c.execute('INSERT OR REPLACE INTO meetings VALUES (?,?)',(m['id'],json.dumps(m,ensure_ascii=False)))
def load_in(c,key):
 tables(c);row=c.execute('SELECT data FROM meetings WHERE id=?',(key,)).fetchone()
 if not row:raise ValueError('请选择已保存的会议')
 m=json.loads(row[0])
 if m['group_id']!=w.profile()['group_id']:raise ValueError('会议不属于当前课题组')
 return m
def load(key):
 with w.GUARD,w.connect() as c:return load_in(c,key)
def listing(source='submitted'):
 if source not in ('mock','submitted'):raise ValueError('请选择记录来源')
 with w.GUARD,w.connect() as c:
  tables(c);items=[json.loads(r[0]) for r in c.execute('SELECT data FROM meetings')]
 return {'items':[{k:m[k] for k in ('id','title','date','source','status','revision')} for m in sorted(items,key=lambda m:(m['date'],m['updated_at']),reverse=True) if m['group_id']==w.profile()['group_id'] and m['source']==source]}
def create(body):
 source=body.get('source','submitted')
 if source not in ('mock','submitted'):raise ValueError('请选择记录来源')
 d=date.fromisoformat(text(body.get('date'),'会议日期',10))
 people=body.get('participants',[])
 if not isinstance(people,list) or not 1<=len(people)<=50:raise ValueError('请填写1—50位参会人，未知可填待确认')
 people=list(dict.fromkeys(text(p,'参会人',100) for p in people))
 m={'id':uid(),'group_id':w.profile()['group_id'],'title':text(body.get('title'),'会议名称',200),'date':d.isoformat(),'source':source,'participants':people,'revision':1,'content_revision':0,'status':'recording','utterances':[],'assistant':[],'summary':None,'candidates':[],'updated_at':w.clock_now().isoformat()}
 with w.GUARD,w.connect() as c:tables(c);store(c,m)
 return m
def check_version(m,body):
 if body.get('revision')!=m['revision']:raise ValueError('会议版本已更新，请重新载入；当前输入仍可复制保留')
def bump(m):m.update(revision=m['revision']+1,updated_at=w.clock_now().isoformat())
def utterance(body):
 speaker=text(body.get('speaker'),'发言人',100);content=text(body.get('text'),'发言内容')
 with w.GUARD,w.connect() as c:
  m=load_in(c,body.get('id'));check_version(m,body)
  if speaker not in m['participants']:raise ValueError('请从参会人中选择发言人')
  if body.get('utterance_id'):
   item=next((u for u in m['utterances'] if u['id']==body['utterance_id']),None)
   if not item:raise ValueError('原发言不存在')
   if len(item.get('versions',[]))>=20:raise ValueError('单条发言修改已达20次，请追加更正说明')
   if sum(len(u['text']) for u in m['utterances'])-len(item['text'])+len(content)>60000:raise ValueError('本场文字记录超过60000字，请分场保存')
   item.setdefault('versions',[]).append({k:item[k] for k in ('speaker','text','revision')})
   item.update(speaker=speaker,text=content,revision=item['revision']+1)
  else:
   if len(m['utterances'])>=300 or sum(len(u['text']) for u in m['utterances'])+len(content)>60000:raise ValueError('本场记录已达上限，请分场保存；不会截断原文')
   m['utterances'].append({'id':uid(),'sequence':len(m['utterances'])+1,'speaker':speaker,'text':content,'recorded_at':w.clock_now().isoformat(),'revision':1,'versions':[]})
  m['content_revision']+=1;m['status']='recording';bump(m);store(c,m)
 return m
def refs(value,m):
 if not isinstance(value,list) or not 1<=len(value)<=20:raise ValueError('总结与任务需要原始发言依据')
 byid={u['id']:u for u in m['utterances']};result=[]
 for ref in value:
  if not isinstance(ref,dict):raise ValueError('来源格式待核对')
  item=byid.get(ref.get('utterance_id'));quote=ref.get('quote')
  if not item or not isinstance(quote,str) or not quote.strip() or quote not in item['text']:raise ValueError('来源必须引用本场已保存的发言原文')
  result.append({'utterance_id':item['id'],'quote':quote})
 return result
def parse_summary(raw,m):
 if isinstance(raw,str):raw=json.loads(raw)
 if not isinstance(raw,dict):raise ValueError('请重试获取结构化总结')
 result={}
 for key in ('topics','decisions','open_questions'):
  values=raw.get(key)
  if not isinstance(values,list) or len(values)>40:raise ValueError('总结条目结构待核对')
  result[key]=[{'text':text(x.get('text'),'总结条目',2000),'source_refs':refs(x.get('source_refs'),m)} for x in values if isinstance(x,dict)]
  if len(result[key])!=len(values):raise ValueError('总结条目格式待核对')
 values=raw.get('tasks')
 if not isinstance(values,list) or len(values)>40:raise ValueError('候选任务结构待核对')
 tasks=[]
 for x in values:
  if not isinstance(x,dict):raise ValueError('候选任务格式待核对')
  owner=text(x.get('owner',''),'任务执行人',100,False)
  if owner and (owner not in m['participants'] or owner=='报告整理'):raise ValueError('候选执行人必须来自参会人；未知请留空')
  tasks.append({'id':uid(),'text':text(x.get('text'),'任务标题',2000),'owner':owner,'deliverable':text(x.get('deliverable',''),'交付物',1000,False),'acceptance':text(x.get('acceptance',''),'验收条件',1000,False),'target_week_start':'','source_refs':refs(x.get('source_refs'),m),'status':'candidate'})
 return result,tasks

def task_key(task):
 # Only exact normalized duplicates collapse; distinct work by one person stays separate.
 return task['owner'],re.sub(r'[\s，。；、,.;！!？?]+','',task['text'])

def reconcile_tasks(previous,generated):
 """Refresh suggestions without deleting, rewriting or re-creating human commitments."""
 retained=[copy.deepcopy(t) for t in previous if t['status']=='confirmed']
 confirmed={task_key(t) for t in retained};old={task_key(t):t for t in previous if t['status']=='candidate'}
 pending={}
 for task in generated:
  key=task_key(task)
  if key in confirmed:continue
  if key in pending:
   target=pending[key]
   for ref in task['source_refs']:
    if ref not in target['source_refs'] and len(target['source_refs'])<20:target['source_refs'].append(ref)
   for field in ('deliverable','acceptance'):
    if not target[field]:target[field]=task[field]
   continue
  if key in old:task['id']=old[key]['id']
  pending[key]=task
 # Withdrawn commitments remain in meeting_tasks for audit, not in the refreshed candidates.
 return retained+list(pending.values())
def run_model(body,model,operation):
 if body.get('confirm_cloud') is not True:raise ValueError('请确认将本场文字记录发送到已配置模型，可能产生费用')
 m=load(body.get('id'));check_version(m,body)
 if not m['utterances']:raise ValueError('请先保存发言内容')
 question=text(body.get('question','梳理当前讨论与未决问题'),'提问',2000) if operation=='ask' else ''
 if operation=='ask' and len(m['assistant'])>=50:raise ValueError('助手对话已达50轮，请新建会议')
 # No write tools, credentials, or unrelated records are exposed to the model.
 current={k:m[k] for k in ('title','date','participants')}
 current['utterances']=[{k:u[k] for k in ('id','sequence','speaker','text','recorded_at')} for u in m['utterances']]
 raw=model({'operation':operation,'meeting':current,'question':question,'assistant_history':m['assistant'][-8:],'confirmed_tasks':[{k:t[k] for k in ('text','owner','deliverable','acceptance','target_week_start')} for t in m['candidates'] if t['status']=='confirmed']})
 if operation=='summarize':
  summary,candidates=parse_summary(raw,m);candidates=reconcile_tasks(m['candidates'],candidates)
 else:
  if isinstance(raw,str):raw=json.loads(raw)
  if not isinstance(raw,dict):raise ValueError('助手返回结构待核对')
  answer=text(raw.get('answer'),'助手回答',8000)
 with w.GUARD,w.connect() as c:
  latest=load_in(c,m['id']);check_version(latest,body)
  if operation=='summarize':latest.update(summary=summary|{'input_revision':m['content_revision']},candidates=candidates,status='summarized')
  else:
   if len(latest['assistant'])>=50:raise ValueError('助手对话已达50轮，请新建会议')
   latest['assistant'].append({'question':question,'answer':answer,'content_revision':m['content_revision']})
  bump(latest);store(c,latest)
 return latest
def confirm(body):
 if body.get('confirmed') is not True:raise ValueError('请明确确认选中的任务')
 selection=body.get('tasks')
 if not isinstance(selection,list) or not 1<=len(selection)<=40 or any(not isinstance(x,dict) for x in selection):raise ValueError('请至少选择一项任务')
 fingerprint=hashlib.sha256(json.dumps(selection,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
 with w.GUARD,w.connect() as c:
  m=load_in(c,body.get('id'))
  if m.get('last_confirmation')==fingerprint:return m
  check_version(m,body)
  if not m['summary'] or m['summary']['input_revision']!=m['content_revision']:raise ValueError('原始发言已变化，请先重新整理会议')
  if len({x.get('id') for x in selection})!=len(selection):raise ValueError('不能重复选择任务')
  for x in selection:
   task=next((t for t in m['candidates'] if t['id']==x.get('id')),None)
   if not task or task['status']!='candidate':raise ValueError('请选择尚未确认的本场候选任务')
   owner=text(x.get('owner'),'执行人',100)
   if owner not in m['participants'] or owner in ('待确认','报告整理'):raise ValueError('请确认任务执行人')
   target=date.fromisoformat(text(x.get('target_week_start'),'目标周开始日',10))
   if target.weekday()!=0 or target<=date.fromisoformat(m['date']):raise ValueError('目标周请选会议之后的周一')
   task.update(text=text(x.get('text'),'任务标题',2000),owner=owner,deliverable=text(x.get('deliverable',''),'交付物',1000,False),acceptance=text(x.get('acceptance',''),'验收条件',1000,False),target_week_start=target.isoformat(),status='confirmed')
   saved=copy.deepcopy(task)|{'meeting_id':m['id'],'meeting_title':m['title'],'group_id':m['group_id'],'source':m['source'],'confirmed_at':w.clock_now().isoformat(),'revision':1,'source_utterances':[copy.deepcopy(u) for u in m['utterances'] if u['id'] in {r['utterance_id'] for r in task['source_refs']}]}
   c.execute('INSERT INTO meeting_tasks VALUES (?,?)',(task['id'],json.dumps(saved,ensure_ascii=False)))
  m['last_confirmation']=fingerprint;bump(m);store(c,m)
 return m
def withdraw(body):
 if body.get('confirmed') is not True:raise ValueError('请确认撤回此任务；已提交周报的快照不会变化')
 with w.GUARD,w.connect() as c:
  m=load_in(c,body.get('id'));check_version(m,body)
  t=next((t for t in m['candidates'] if t['id']==body.get('task_id')),None)
  if not t or t['status']!='confirmed':raise ValueError('请选择已确认任务')
  row=c.execute('SELECT data FROM meeting_tasks WHERE id=?',(t['id'],)).fetchone()
  saved=json.loads(row[0]);saved.update(status='withdrawn',revision=saved['revision']+1,withdrawn_at=w.clock_now().isoformat())
  c.execute('UPDATE meeting_tasks SET data=? WHERE id=?',(json.dumps(saved,ensure_ascii=False),t['id']))
  t['status']='withdrawn';m.pop('last_confirmation',None);bump(m);store(c,m)
 return m
def tasks_for(group,student,start,source):
 # Match the target calendar week, not the next-week-plan field of that report.
 d=date.fromisoformat(start);monday=(d-timedelta(days=d.weekday())).isoformat()
 with w.GUARD,w.connect() as c:
  tables(c);tasks=[json.loads(r[0]) for r in c.execute('SELECT data FROM meeting_tasks')]
 return [t for t in tasks if t['status']=='confirmed' and t['group_id']==group and t['owner']==student and t['target_week_start']==monday and t['source']==source]
