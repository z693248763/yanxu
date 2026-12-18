"""Account-scoped research workspaces. No implicit profile updates from model output."""
import sqlite3,json,secrets,hashlib,hmac,time,uuid,threading,re
import context_layers as layers
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/'.local/research.sqlite3'
LOCK=threading.RLock()
class AuthError(ValueError):pass
class ConsoleDenied(PermissionError):pass
def now():return datetime.now(timezone(timedelta(hours=8))).isoformat()
def uid():return str(uuid.uuid4())
@contextmanager
def connect():
 DB.parent.mkdir(parents=True,exist_ok=True)
 c=sqlite3.connect(DB,timeout=20);c.row_factory=sqlite3.Row;c.execute('PRAGMA secure_delete=ON')
 c.executescript('''
 CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, username TEXT UNIQUE, salt TEXT, password TEXT, profile TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id TEXT, expires REAL);
 CREATE TABLE IF NOT EXISTS console_owner(singleton INTEGER PRIMARY KEY CHECK(singleton=1), user_id TEXT NOT NULL UNIQUE);
 CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, owner TEXT, title TEXT, description TEXT, library_scope TEXT);
 CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY, owner TEXT, project_id TEXT, title TEXT, revision INTEGER, archived INTEGER DEFAULT 0, pinned INTEGER DEFAULT 0, updated_at TEXT);
 CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, conversation_id TEXT, role TEXT, content TEXT, result TEXT, created_at TEXT);
 CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY, owner TEXT, project_id TEXT, text TEXT, status TEXT, source_message TEXT, created_at TEXT, updated_at TEXT);
 CREATE TABLE IF NOT EXISTS library(id TEXT PRIMARY KEY, scope TEXT, kind TEXT, title TEXT, occurred_at TEXT, person TEXT, body TEXT, source_path TEXT, sha256 TEXT, imported_at TEXT, expires_at TEXT, metadata TEXT);
 CREATE TABLE IF NOT EXISTS import_receipts(id TEXT PRIMARY KEY, sha256 TEXT, imported_at TEXT, expires_at TEXT);
 CREATE TABLE IF NOT EXISTS literature_tasks(id TEXT PRIMARY KEY, owner TEXT NOT NULL, project_id TEXT NOT NULL,
 revision INTEGER NOT NULL, status TEXT NOT NULL, updated TEXT NOT NULL, document TEXT NOT NULL);
 CREATE INDEX IF NOT EXISTS literature_scope ON literature_tasks(owner,project_id,updated);
 ''' + layers.SCHEMA)
 try:
  with c:yield c
 finally:c.close()
def txt(v,label,limit=2000,empty=False):
 if not isinstance(v,str) or len(v)>limit or (not empty and not v.strip()):raise ValueError('请核对'+label)
 return v.strip()
def hash_password(password,salt):return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def account_create(body,*,allow_six_digit=False,private_only=False):
 username=txt(body.get('username'),'用户名',60);password=txt(body.get('password'),'密码',200)
 # Explicit host-side provisioning only. Never read this exception from HTTP body.
 short_allowed=allow_six_digit is True and re.fullmatch(r'[0-9]{6}',password)
 if len(password)<10 and not short_allowed:raise ValueError('密码至少10个字符，请勿使用其他网站的常用密码')
 with LOCK,connect() as c:
  count=c.execute('SELECT count(*) FROM users').fetchone()[0]
  if count>=100:raise ValueError('本机演示账号数量已达上限')
  salt=secrets.token_hex(16);user=uid()
  try:c.execute('INSERT INTO users VALUES (?,?,?,?,?)',(user,username,salt,hash_password(password,salt),json.dumps({'display_name':username,'discipline':'','interests':'','preferences':''})))
  except sqlite3.IntegrityError:raise ValueError('用户名已存在') from None
  for scope,title,description in [('', '我的课题', '在这里开始第一个研究项目')]:
   c.execute('INSERT INTO projects VALUES (?,?,?,?,?)',(uid(),user,title,description,scope))
 return {'created':True,'username':username}
def login(body):
 username=txt(body.get('username'),'用户名',60);password=txt(body.get('password'),'密码',200)
 with LOCK,connect() as c:
  r=c.execute('SELECT * FROM users WHERE username=?',(username,)).fetchone()
  # Same work for nonexistent usernames; no account enumeration.
  candidate=hash_password(password,r['salt'] if r else '00'*16)
  if not r or not hmac.compare_digest(candidate,r['password']):raise AuthError('用户名或密码不正确')
  token=secrets.token_urlsafe(32)
  c.execute('DELETE FROM sessions WHERE expires<?',(time.time(),))
  c.execute('INSERT INTO sessions VALUES (?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),r['id'],time.time()+86400))
  return token,{'id':r['id'],'username':r['username'],'profile':json.loads(r['profile'])}
def authenticate(token):
 if not isinstance(token,str) or len(token)>200:raise AuthError('请登录科研空间')
 with connect() as c:
  row=c.execute('SELECT user_id FROM sessions WHERE token=? AND expires>?',(hashlib.sha256(token.encode()).hexdigest(),time.time())).fetchone()
  if not row:raise AuthError('登录已过期，请重新登录')
  return row['user_id']
def logout(token):
 with LOCK,connect() as c:c.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(token.encode()).hexdigest(),))
def console_identity(owner):
 with connect() as c:
  r=c.execute('SELECT u.username FROM users u JOIN console_owner a ON a.user_id=u.id WHERE u.id=?',(owner,)).fetchone()
  if not r:raise ConsoleDenied('控制台需要主机管理员授权')
  return r['username']
def project(c,owner,key):
 p=c.execute('SELECT * FROM projects WHERE id=? AND owner=?',(key,owner)).fetchone()
 if not p:raise ValueError('项目不存在或无权访问')
 return dict(p)
def conversation(c,owner,key):
 r=c.execute('SELECT * FROM conversations WHERE id=? AND owner=?',(key,owner)).fetchone()
 if not r:raise ValueError('对话不存在或无权访问')
 return dict(r)
def get_state(owner):
 with connect() as c:
  u=c.execute('SELECT id,username,profile FROM users WHERE id=?',(owner,)).fetchone()
  return {'user':{'id':u['id'],'username':u['username'],'profile':json.loads(u['profile'])},'projects':[dict(x) for x in c.execute('SELECT * FROM projects WHERE owner=?',(owner,))],'conversations':[dict(x) for x in c.execute('SELECT * FROM conversations WHERE owner=? ORDER BY pinned DESC,updated_at DESC',(owner,))],'memories':[dict(x) for x in c.execute('SELECT * FROM memories WHERE owner=? ORDER BY updated_at DESC',(owner,))]}
def project_create(owner,body):
 title=txt(body.get('title'),'项目标题',150);description=txt(body.get('description',''),'项目说明',2000,True)
 scope=body.get('library_scope','')
 if scope!='':raise ValueError('资料关联范围无效')
 with LOCK,connect() as c:
  if scope and not c.execute('SELECT 1 FROM projects WHERE owner=? AND library_scope=?',(owner,scope)).fetchone():raise ValueError('项目未开通该资料范围')
  key=uid();c.execute('INSERT INTO projects VALUES (?,?,?,?,?)',(key,owner,title,description,scope))
 return {'id':key}
def conversation_create(owner,body):
 with LOCK,connect() as c:
  p=project(c,owner,body.get('project_id'));key=uid()
  c.execute('INSERT INTO conversations(id,owner,project_id,title,revision,updated_at) VALUES (?,?,?,?,?,?)',(key,owner,p['id'],txt(body.get('title'),'对话标题',150),1,now()))
  layers.consolidate(c,owner,now(),new_session=True)
 return load_conversation(owner,key)
def load_conversation(owner,key):
 with connect() as c:
  r=conversation(c,owner,key)
  r['messages']=[dict(x)|{'result':json.loads(x['result']) if x['result'] else None} for x in c.execute('SELECT * FROM messages WHERE conversation_id=? ORDER BY rowid',(key,))]
  return r
def conversation_update(owner,body):
 with LOCK,connect() as c:
  r=conversation(c,owner,body.get('id'))
  if body.get('revision')!=r['revision']:raise ValueError('对话版本已更新，请重新载入')
  title=txt(body.get('title',r['title']),'对话标题',150)
  c.execute('UPDATE conversations SET title=?,archived=?,pinned=?,revision=revision+1,updated_at=? WHERE id=?',(title,int(bool(body.get('archived',r['archived']))),int(bool(body.get('pinned',r['pinned']))),now(),r['id']))
 return load_conversation(owner,r['id'])
def conversation_delete(owner,body):
 if body.get('confirmed') is not True:raise ValueError('请明确确认删除对话')
 with LOCK,connect() as c:
  r=conversation(c,owner,body.get('id'))
  if body.get('revision')!=r['revision']:raise ValueError('对话版本已更新，请重新载入')
  mids=[x[0] for x in c.execute('SELECT id FROM messages WHERE conversation_id=?',(r['id'],))]
  layers.forget_messages(c,owner,mids)
  c.execute('DELETE FROM handoffs WHERE conversation_id=?',(r['id'],))
  c.execute('DELETE FROM messages WHERE conversation_id=?',(r['id'],));c.execute('DELETE FROM conversations WHERE id=?',(r['id'],))
 return {'deleted':True}
def profile_save(owner,body):
 if body.get('confirmed') is not True:raise ValueError('请确认个人画像修改')
 profile={k:txt(body.get(k,''),'个人画像',2000,True) for k in ('display_name','discipline','interests','preferences')}
 with LOCK,connect() as c:c.execute('UPDATE users SET profile=? WHERE id=?',(json.dumps(profile,ensure_ascii=False),owner))
 return profile
def memory_propose(owner,body):
 with LOCK,connect() as c:
  pid=body.get('project_id','')
  if pid:project(c,owner,pid)
  source=body.get('source_message','')
  if source:
   found=c.execute('SELECT m.id FROM messages m JOIN conversations c ON c.id=m.conversation_id WHERE m.id=? AND c.owner=? AND c.project_id=?',(source,owner,pid)).fetchone()
   if not found:raise ValueError('记忆来源不属于当前项目/用户')
  key=uid();stamp=now()
  c.execute('INSERT INTO memories VALUES (?,?,?,?,?,?,?,?)',(key,owner,pid,txt(body.get('text'),'记忆内容'), 'candidate',source,stamp,stamp))
 return {'id':key,'status':'candidate'}
def memory_action(owner,body):
 if body.get('confirmed') is not True:raise ValueError('请明确确认此记忆操作')
 with LOCK,connect() as c:
  row=c.execute('SELECT * FROM memories WHERE id=? AND owner=?',(body.get('id'),owner)).fetchone()
  if not row:raise ValueError('记忆不存在或无权访问')
  if body.get('action')=='delete':c.execute('DELETE FROM memories WHERE id=?',(row['id'],));return {'deleted':True}
  if body.get('action') not in ('confirm','edit'):raise ValueError('未知记忆操作')
  content=txt(body.get('text',row['text']),'记忆内容')
  c.execute('UPDATE memories SET text=?,status=?,updated_at=? WHERE id=?',(content,'active' if body['action']=='confirm' else 'candidate',now(),row['id']))
  if body['action']=='confirm':
   layers.vectors(c,[{'id':row['id'],'text':content}])
 return {'saved':True}
def export_user(owner):
 result=get_state(owner);result['conversations']=[load_conversation(owner,r['id']) for r in result['conversations']]
 return result
def library_list(owner,pid):
 with connect() as c:
  p=project(c,owner,pid)
  rows=c.execute('SELECT id,kind,title,occurred_at,person,imported_at,expires_at,metadata FROM library WHERE scope=? AND expires_at>? ORDER BY occurred_at',(p['library_scope'],now())).fetchall() if p['library_scope'] else []
  return [dict(r)|{'metadata':json.loads(r['metadata'])} for r in rows]
def library_read(owner,pid,key):
 with connect() as c:
  p=project(c,owner,pid)
  row=c.execute('SELECT * FROM library WHERE id=? AND scope=? AND expires_at>?',(key,p['library_scope'],now())).fetchone()
  if not row:raise ValueError('资料不存在、已过期或不属于该项目')
  return dict(row)|{'metadata':json.loads(row['metadata'])}
def relevance(query,value):
 q=set(re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]{2}',query.lower()))
 return sum(1 for token in q if token in value.lower())
def inspect_layers(owner,pid):
 """Opt-in disclosure for a logged-in human; never injected into the model as policy."""
 with connect() as c:
  project(c,owner,pid)
  summaries=[{'title':r['title'],'expires':r['expires'],'summary':json.loads(r['body'])} for r in c.execute('SELECT h.body,h.expires,s.title FROM handoffs h JOIN conversations s ON s.id=h.conversation_id WHERE h.owner=? AND h.project_id=? AND h.expires>? ORDER BY h.expires DESC LIMIT 8',(owner,pid,now()))]
  rows=c.execute("SELECT m.id,m.text,m.project_id,v.revision,v.vector FROM memories m JOIN memory_vectors v ON v.id=m.id WHERE m.owner=? AND m.status='active' AND (m.project_id=? OR m.project_id='') ORDER BY m.updated_at DESC LIMIT 64",(owner,pid)).fetchall()
  similar=[]
  if len(rows)>1:
   import numpy as np
   for i,a in enumerate(rows):
    for b in rows[i+1:]:
     if (a['project_id'],a['revision'],len(a['vector']))!=(b['project_id'],b['revision'],len(b['vector'])):continue
     score=float(np.frombuffer(a['vector'],dtype=np.float32)@np.frombuffer(b['vector'],dtype=np.float32))
     if score>=.95:similar.append((score,a['id'],b['id']))
  return {'working_limit':layers.WORK_LIMIT,'short_term':summaries,'similar_pairs':[{'first':a,'second':b,'similarity':round(s,3)} for s,a,b in sorted(similar,reverse=True)[:6]]}
def context(owner,pid,query):
 with connect() as c:
  p=project(c,owner,pid);u=c.execute('SELECT profile FROM users WHERE id=?',(owner,)).fetchone()
  rows=[dict(x) for x in c.execute("SELECT * FROM memories WHERE owner=? AND status='active' AND (project_id=? OR project_id='')",(owner,pid))]
  similarity,index_mode=layers.vectors(c,rows,query)
  relevant=[r for r in rows if not query or relevance(query,r['text']) or similarity.get(r['id'],0)>=.80]
  memory=sorted(relevant,key=lambda x:similarity.get(x['id'],0)+min(relevance(query,x['text']),3)*0.1,reverse=True)[:3]
  library=[dict(x) for x in c.execute('SELECT * FROM library WHERE scope=? AND expires_at>?',(p['library_scope'],now()))] if p['library_scope'] else []
 chunks=[]
 for record in library:
  # Section-level retrieval, not a model-authored summary; original text remains readable.
  sections=re.split(r'(?=^## )',record['body'],flags=re.M)
  for index,section in enumerate(sections):
   if not section.strip():continue
   # Preserve paragraphs within the 5000-character chunk limit rather than silently cutting.
   for offset in range(0,len(section),5000):
    part=section[offset:offset+5000];chunks.append((relevance(query,record['title']+' '+part),record,index,offset,part))
 chunks.sort(key=lambda x:(x[0],x[1]['occurred_at']),reverse=True)
 evidence=[]
 for score,r,index,offset,part in chunks[:5]:
  evidence.append({'chunk_id':'ACT-'+hashlib.sha256((r['id']+str(index)+str(offset)).encode()).hexdigest()[:12],'source_type':'activity','record_id':r['id'],'title':r['title'],'date':r['occurred_at'],'text':part,'person':r['person'],'project_id':pid,'document_kind':r['kind'],'origin':'用户确认的实际历史资料；未独立核实；组会为整理稿而非逐字转写'})
 return {'profile':{k:layers.short(v,500) for k,v in json.loads(u['profile']).items()},'project':p,'memory_retrieval':index_mode,'memories':[{'id':x['id'],'text':layers.short(x['text'],500),'updated_at':x['updated_at'],'source_message':x['source_message']} for x in memory],'activity_evidence':evidence}

RUNNING=set()
def chat(owner,body,runner):
 if body.get('confirm_cloud') is not True:raise ValueError('请确认将本轮相关资料、画像与记忆发送到现有云端模型')
 question=txt(body.get('question'),'问题',6000);key=body.get('conversation_id')
 with LOCK:
  if key in RUNNING:raise ValueError('本对话正在回答，请稍候；其他对话仍可使用')
  with connect() as c:
   conv=conversation(c,owner,key)
   if conv['archived']:raise ValueError('请先取消归档再继续对话')
   if body.get('revision')!=conv['revision']:raise ValueError('对话版本已更新，请载入最新内容')
  RUNNING.add(key)
 try:
  import literature_loop
  current=conv;ctx=context(owner,current['project_id'],question)
  with connect() as c:
   history,overflow=layers.pack_history(c,key)
   ctx['handoff']=layers.handoff(c,owner,current['project_id'],key,now(),overflow)
   if overflow and not ctx['handoff']['current_compacted']:
    ctx['handoff']['current_compacted']=layers.transcript_brief(c,key)
  prior=ctx['handoff']['current_compacted'] or ctx['handoff']['previous_session'] or {}
  ctx['tasks']=literature_loop.resolve_brief(prior.get('task_versions'),literature_loop.list_tasks(owner,current['project_id']))
  result=runner(question,history,ctx)
  with LOCK,connect() as c:
   latest=conversation(c,owner,key)
   if latest['revision']!=current['revision']:raise ValueError('回答期间对话已变化，未覆盖新版本；请重新载入')
   stamp=now();pair=[(uid(),key,'user',question,None,stamp),(uid(),key,'assistant',result['answer'],json.dumps(result,ensure_ascii=False),stamp)]
   c.executemany('INSERT INTO messages VALUES (?,?,?,?,?,?)',pair)
   layers.save_handoff(c,current,question,result,stamp,ctx['tasks']['current'])
   c.execute('UPDATE conversations SET revision=revision+1,updated_at=? WHERE id=?',(stamp,key))
  return load_conversation(owner,key)
 finally:
  with LOCK:RUNNING.discard(key)

def cleanup_library():
 with LOCK,connect() as c:
  for u in c.execute('SELECT id FROM users').fetchall():layers.consolidate(c,u[0],now())
  expired=[r[0] for r in c.execute('SELECT id FROM library WHERE expires_at<=?',(now(),))]
  if not expired:return {'removed':0}
  # Remove source excerpts held inside stored model results, not user-written dialogue.
  for row in c.execute('SELECT id,result FROM messages WHERE result IS NOT NULL').fetchall():
   result=json.loads(row['result']);changed=False
   for field in ('evidence','citations'):
    before=result.get(field,[]);after=[x for x in before if x.get('record_id') not in expired]
    if before!=after:result[field]=after;changed=True
   if changed:c.execute('UPDATE messages SET result=? WHERE id=?',(json.dumps(result,ensure_ascii=False),row['id']))
  c.execute('DELETE FROM library WHERE expires_at<=?',(now(),))
 return {'removed':len(expired)}
