"""Per-account host metering; only usage counts and operation metadata are persisted."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import json
import research_memory as store

TZ=timezone(timedelta(hours=8))
CURRENT=ContextVar('meter_actor', default=None)
ROUTES={
    '/api/research/chat':'科研问答', '/api/chat':'通用对话',
    '/api/research/papers/summarize':'论文速览',
    '/api/research/weekly-assistant/chat':'周报助手',
    '/api/weekly/review':'周报审核', '/api/weekly/generate':'周报成稿',
    '/api/meeting/ask':'组会追问', '/api/meeting/summarize':'组会整理',
    '/api/start':'控制台评测'
}
SCHEMA="""
CREATE TABLE IF NOT EXISTS token_policy(
 owner TEXT PRIMARY KEY,daily INTEGER NOT NULL,rpm INTEGER NOT NULL,paused INTEGER NOT NULL,revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS token_events(
 id INTEGER PRIMARY KEY,owner TEXT NOT NULL,stamp TEXT NOT NULL,feature TEXT NOT NULL,model TEXT NOT NULL,
 incoming INTEGER,outgoing INTEGER,total INTEGER NOT NULL DEFAULT 0,estimate INTEGER NOT NULL DEFAULT 0,
 status TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS token_day ON token_events(owner,stamp);
CREATE INDEX IF NOT EXISTS token_period ON token_events(stamp);
"""
class LimitError(ValueError): pass

def now():
    return datetime.now(TZ)

def bind(owner,path):
    CURRENT.set((owner,ROUTES.get(path,'其他生成')))

@contextmanager
def database(write=False):
    with store.connect() as c:
        c.executescript(SCHEMA)
        c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield c

def policy(c,owner):
    row=c.execute('SELECT * FROM token_policy WHERE owner=?',(owner,)).fetchone()
    if row:return dict(row)
    admin=c.execute('SELECT 1 FROM console_owner WHERE user_id=?',(owner,)).fetchone()
    return dict(owner=owner,daily=0 if admin else 100000,rpm=0 if admin else 12,paused=0,revision=0)

def update(admin,body):
    store.console_identity(admin)
    owner=store.txt(body.get('owner'),'账号',80)
    daily,rpm,paused=(body.get(k) for k in ('daily','rpm','paused'))
    if type(daily)!=int or not 0<=daily<=1000000000 or type(rpm)!=int or not 0<=rpm<=600 or type(paused)!=bool:
        raise ValueError('日额度请填 0–10 亿的整数，每分钟次数请填 0–600 的整数')
    with database(True) as c:
        if not c.execute('SELECT 1 FROM users WHERE id=?',(owner,)).fetchone():raise ValueError('账号不存在')
        prev=policy(c,owner)
        if body.get('revision')!=prev['revision']:raise ValueError('限制已变动，请刷新再操作')
        c.execute('INSERT OR REPLACE INTO token_policy VALUES (?,?,?,?,?)',(owner,daily,rpm,paused,prev['revision']+1))
        return policy(c,owner)

def estimate(obj):
    # Used only as a provisional quota debit, never as provider-reported usage.
    return (len(json.dumps(obj,ensure_ascii=False).encode('utf8'))+2)//3

def begin(model,payload):
    actor=CURRENT.get()
    if not actor or not actor[0]:raise LimitError('请登录后再使用模型服务')
    owner,feature=actor
    t=now();start=t.date().isoformat()
    reason=''
    with database(True) as c:
        rule=policy(c,owner)
        used=c.execute('SELECT COALESCE(SUM(total+estimate),0) FROM token_events WHERE owner=? AND stamp>=?',(owner,start)).fetchone()[0]
        calls=c.execute("SELECT COUNT(*) FROM token_events WHERE owner=? AND stamp>? AND status NOT IN ('暂停','日限额','频率限制')",
                       (owner,(t-timedelta(seconds=60)).isoformat())).fetchone()[0]
        if rule['paused']:reason='暂停'
        elif rule['daily'] and used>=rule['daily']:reason='日限额'
        elif rule['rpm'] and calls>=rule['rpm']:reason='频率限制'
        row=c.execute('INSERT INTO token_events(owner,stamp,feature,model,status,estimate) VALUES(?,?,?,?,?,?)',
            (owner,t.isoformat(),feature,model[:200],reason or '进行中',0 if reason else estimate(payload)))
        key=row.lastrowid
    if reason:
        raise LimitError({'暂停':'主机已暂停此账号的模型服务，请联系管理员','日限额':'今日 Token 额度已用完，明日零点恢复，或联系管理员','频率限制':'短时间内调用次数较多，请稍等一分钟再试'}[reason])
    return key

def normalize(usage):
    if not isinstance(usage,dict):usage={}
    def count(*keys):
        for k in keys:
            v=usage.get(k)
            if type(v)==int and 0<=v<=10**12:return v
        return None
    a=count('prompt_tokens','input_tokens')
    b=count('completion_tokens','output_tokens')
    total=count('total_tokens')
    if a is not None and b is not None:
        total=max(total or 0,a+b)
    return a,b,total

@contextmanager
def charge(model,payload):
    key=begin(model,payload)
    response={}
    status='失败'
    try:
        yield response
        status='已返回'
    finally:
        a,b,total=normalize(response.get('usage'))
        missing=total is None or total==0 and status=='已返回'
        provisional=0
        if missing and status=='已返回':
            provisional=max(estimate(payload),a or 0)+max(estimate(response.get('choices',[])),b or 0)
            status='用量待核'
        with database(True) as c:
            c.execute('UPDATE token_events SET incoming=?,outgoing=?,total=?,estimate=?,status=? WHERE id=?',
                     (a,b,total or 0,provisional,status,key))

def report(admin,days=1):
    store.console_identity(admin)
    if days not in (1,7,30):raise ValueError('请选择今天、近7天或近30天')
    t=now();today=t.date().isoformat()
    start=(t.date()-timedelta(days=days-1)).isoformat()
    previous=(t.date()-timedelta(days=7)).isoformat()
    users=[]
    with database() as c:
        for u in c.execute('SELECT id,username FROM users ORDER BY username'):
            uid=u['id'];rule=policy(c,uid)
            stats=c.execute("""SELECT feature,model,COUNT(*) attempts,
              SUM(CASE WHEN status IN ('暂停','日限额','频率限制') THEN 1 ELSE 0 END) blocked,
              SUM(status='频率限制') bursts,SUM(status='失败') failed,SUM(status='用量待核') missing,
              SUM(status='进行中') pending,
              SUM(CASE WHEN total>0 THEN COALESCE(incoming,0) ELSE 0 END) incoming,
              SUM(CASE WHEN total>0 THEN COALESCE(outgoing,0) ELSE 0 END) outgoing,
              SUM(total) total,SUM(estimate) estimate,MAX(stamp) latest
              FROM token_events WHERE owner=? AND stamp>=? GROUP BY feature,model ORDER BY total DESC""",(uid,start)).fetchall()
            row=dict(username=u['username'],admin=uid==admin,policy=rule,features=[dict(s) for s in stats])
            for k in ('attempts','blocked','bursts','failed','missing','pending','incoming','outgoing','total','estimate'):
                row[k]=sum(s[k] for s in stats)
            row['calls']=row['attempts']-row['blocked']
            row['latest']=max((s['latest'] for s in stats),default='')
            daily=c.execute("""SELECT substr(stamp,1,10) day,SUM(total) actual,SUM(estimate) provisional FROM token_events
                              WHERE owner=? AND stamp>=? GROUP BY day""",(uid,previous)).fetchall()
            baseline=[r['actual'] for r in daily if r['day']<today and r['actual']>0]
            row['today']=sum(r['actual'] for r in daily if r['day']==today)
            row['used']=sum(r['actual']+r['provisional'] for r in daily if r['day']==today)
            row['baseline']=round(sum(baseline)/len(baseline)) if len(baseline)>=3 else None
            flags=[]
            if rule['paused']:flags.append('已暂停')
            if rule['daily'] and row['used']>=rule['daily']:flags.append('今日达限')
            elif rule['daily'] and row['used']>=rule['daily']*.8:flags.append('额度预警')
            if row['baseline'] and row['today']>=max(row['baseline']*3,10000):flags.append('今日突增')
            if row['bursts']:flags.append('高频调用')
            if row['missing']:flags.append('用量待核')
            if row['failed']>=3:flags.append('多次失败')
            row['flags']=flags
            users.append(row)
    return dict(as_of=t.isoformat(),start=start,days=days,users=sorted(users,key=lambda r:(not r['flags'],-r['total'])))
