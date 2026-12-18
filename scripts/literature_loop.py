"""Durable, bounded literature agent loop for the single-process desktop host.
Only the coordinator commits. Each issue/completion is a transaction, not a model message.
"""
import csv
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import date

import research_memory as store
import literature_sources as sources

ACTIVE=('queued','running'); MAX_ATTEMPTS=3
WORKERS=ThreadPoolExecutor(max_workers=2,thread_name_prefix='bibliography-readonly')
COORDINATORS=ThreadPoolExecutor(max_workers=2,thread_name_prefix='bibliography-loop')
PROVIDERS={'local':sources.local,'crossref':sources.crossref}


def connection():
    return store.connect()


def load(c,key,owner=None):
    row=c.execute('SELECT * FROM literature_tasks WHERE id=? AND (? IS NULL OR owner=?)',(key,owner,owner)).fetchone()
    if not row: raise ValueError('任务不存在或无权访问')
    return json.loads(row['document'])


def persist(c,d,event):
    rev=d['revision']; d['revision']+=1; d['updated']=store.now()
    d['events'].append({'revision':d['revision'],'event':event,'time':d['updated']})
    changed=c.execute('UPDATE literature_tasks SET revision=?,status=?,updated=?,document=? WHERE id=? AND revision=?',
                      (d['revision'],d['status'],d['updated'],json.dumps(d,ensure_ascii=False),d['id'],rev))
    if changed.rowcount!=1: raise ValueError('任务版本已变，请刷新')


def public(d,detail=True):
    keys=['id','revision','status','updated','plan','todo']+(['events','rows','rejected'] if detail else [])
    return {k:d[k] for k in keys}|{'row_count':len(d['rows'])}


def get(owner,key):
    with connection() as c: return public(load(c,key,owner))


def list_tasks(owner,pid):
    with connection() as c:
        store.project(c,owner,pid)
        return [public(json.loads(r[0]),False) for r in c.execute('SELECT document FROM literature_tasks WHERE owner=? AND project_id=? ORDER BY updated DESC LIMIT 30',(owner,pid))]


def start(owner,body,*,today=None,dispatch=True):
    topic=store.txt(body.get('topic'),'论文检索主题（1–128字）',128)
    if not any(ch.isalnum() for ch in topic):raise ValueError('请输入可检索的主题词')
    net=body.get('confirm_crossref') is True
    end=today or date.fromisoformat(store.now()[:10]);year=end.year-5
    try: first=end.replace(year=year)
    except ValueError: first=date(year,2,28)
    tools=['local']+(['crossref'] if net else [])
    with connection() as c:
        c.execute('BEGIN IMMEDIATE'); p=store.project(c,owner,body.get('project_id'))
        if c.execute("SELECT count(*) FROM literature_tasks WHERE status IN ('queued','running')").fetchone()[0]>=4: raise ValueError('后台队列已满，请稍后再建单')
        plan={'kind':'literature_table.v1','topic':topic,'start':str(first),'end':str(end),'sources':tools,'columns':sources.COLUMNS,'max_attempts_per_source':MAX_ATTEMPTS,'max_parallel':2,'source_budget_seconds':45,'criteria':'期刊题录；本地题录或联网题名含全部主题词；日期可判定；每行须有证据位置。不是系统综述。'}
        d={'id':store.uid(),'revision':1,'status':'queued','updated':store.now(),'plan':plan,'todo':[{'step':i,'status':'pending','attempts':0} for i in tools+['verify','export']], 'batches':{},'rows':[],'rejected':[],'events':[]}
        d['events'].append({'event':'plan_frozen','revision':1,'time':d['updated']})
        c.execute('INSERT INTO literature_tasks VALUES (?,?,?,?,?,?,?)',(d['id'],owner,p['id'],1,'queued',d['updated'],json.dumps(d,ensure_ascii=False)))
        if body.get('conversation_id'):
            conv=store.conversation(c,owner,body['conversation_id'])
            if conv['project_id']!=p['id'] or conv['archived'] or conv['revision']!=body.get('conversation_revision'):
                raise ValueError('来源对话已变更、已归档或不属于此项目，未创建任务')
            question=store.txt(body.get('question'),'来源问题',6000)
            note={'answer':'已建立文献任务。请打开任务查看实时进度；建单不代表已完成。','origin':'task_checkpoint','task_id':d['id'],'citations':[]}
            c.executemany('INSERT INTO messages VALUES (?,?,?,?,?,?)',[(store.uid(),conv['id'],'user',question,None,d['updated']),
                (store.uid(),conv['id'],'assistant',note['answer'],json.dumps(note,ensure_ascii=False),d['updated'])])
            c.execute('UPDATE conversations SET revision=revision+1,updated_at=? WHERE id=?',(d['updated'],conv['id']))
            store.layers.save_handoff(c,conv,question,note,d['updated'],[task_brief(d)])
    if dispatch: COORDINATORS.submit(run,d['id'])
    return public(d)


def step(d,name): return next(t for t in d['todo'] if t['step']==name)


def act(owner,body,dispatch=True):
    op=body.get('action'); key=body.get('id')
    with connection() as c:
        c.execute('BEGIN IMMEDIATE'); d=load(c,key,owner)
        if body.get('revision')!=d['revision']: raise ValueError('任务版本已变，请刷新后再操作')
        if op=='cancel' and d['status'] in ACTIVE+('paused',):
            d['status']='cancelled'
            for t in d['todo']:
                if t['status'] in ('pending','running'): t['status']='cancelled'
        elif op=='resume' and d['status']=='paused':
            if c.execute("SELECT count(*) FROM literature_tasks WHERE status IN ('queued','running')").fetchone()[0]>=4: raise ValueError('后台队列已满，请稍后再恢复')
            d['status']='queued'
        else: raise ValueError('当前状态不允许这项操作')
        persist(c,d,op)
    if op=='resume' and dispatch: COORDINATORS.submit(run,key)
    return public(d)


def recover():
    # Called once AFTER binding the service port. Never repeat a finished step or reset its budget.
    with connection() as c:
        c.execute('BEGIN IMMEDIATE')
        for row in c.execute("SELECT document FROM literature_tasks WHERE status IN ('running','queued')").fetchall():
            d=json.loads(row[0]);d['status']='paused'
            for t in d['todo']:
                if t['status']=='running': t['status']='pending' if t['attempts']<MAX_ATTEMPTS else 'failed'
            persist(c,d,'restart_checkpoint')


def invoke(provider,plan):
    try:
        if provider is None:return 'failed','来源未配置'
        data=provider(dict(plan))
        if not isinstance(data,list):raise ValueError('格式错误')
        # No control fields, executable callbacks, arbitrary handles or raw full texts cross this boundary.
        return 'done',[{k:v[:1600] for k,v in x.items() if k in ('title','doi','date','record') and isinstance(v,str)} if isinstance(x,dict) else {} for x in data[:50]]
    except sources.Transient: return 'retry','来源暂时不可用'
    except Exception as exc: return 'failed','来源错误：'+type(exc).__name__


def invoke_if_active(key,name,provider,plan):
    # A coordinator can stop while this read-only call is still queued in the bounded pool.
    with connection() as c:
        d=load(c,key)
        if d['status']!='running' or step(d,name)['status']!='running': return 'failed','任务已停止'
    return invoke(provider,plan)


def run(key,providers=None,backoff=0.25,*,time_limit=None):
    providers=PROVIDERS if providers is None else providers
    pending={}; ready={}
    try:
        with connection() as c:
            c.execute('BEGIN IMMEDIATE'); d=load(c,key)
            if d['status']!='queued':return
            d['status']='running';persist(c,d,'started')
            deadline=time.monotonic()+(d['plan'].get('source_budget_seconds',45) if time_limit is None else time_limit)
        while True:
            with connection() as c:
                c.execute('BEGIN IMMEDIATE');d=load(c,key)
                if d['status']!='running': return
                for f in list(pending):
                    if not f.done():continue
                    name=pending.pop(f);t=step(d,name);status,value=f.result()
                    if status=='done': d['batches'][name]=value;t['status']='done';t['candidates']=len(value)
                    else:
                        t['error']=value;t['status']='pending' if status=='retry' and t['attempts']<MAX_ATTEMPTS else 'failed'
                        if status=='retry' and t['status']=='failed':t['error']+='；已达到尝试上限'
                        ready[name]=time.monotonic()+backoff*2**(t['attempts']-1)
                    persist(c,d,name+':'+t['status'])
                if time.monotonic()>=deadline:
                    for name in d['plan']['sources']:
                        t=step(d,name)
                        if t['status'] in ('running','pending'):
                            t.update(status='failed',error='来源阶段超时，停止接收结果');persist(c,d,name+':timeout')
                    for f in pending:f.cancel()
                    pending.clear()
                issued=[]
                for name in d['plan']['sources']:
                    t=step(d,name)
                    if t['status']=='pending' and ready.get(name,0)<=time.monotonic():
                        t['attempts']+=1;t['status']='running';persist(c,d,name+':issued');issued.append(name)
                if all(step(d,n)['status'] in ('done','failed') for n in d['plan']['sources']):
                    if step(d,'verify')['status']!='done':
                        d['rows'],d['rejected']=sources.verify(d['plan'],[(s,d['batches'].get(s,[])) for s in d['plan']['sources']]);step(d,'verify').update(status='done',attempts=1);persist(c,d,'verified')
                    else:
                        failures=any(step(d,n)['status']=='failed' for n in d['plan']['sources']);all_failed=all(step(d,n)['status']=='failed' for n in d['plan']['sources'])
                        needs_review=any('待核' in r['reason'] for r in d['rejected'])
                        d['status']='failed' if all_failed else 'partial' if failures or needs_review or not d['rows'] else 'completed'
                        step(d,'export').update(status='failed' if all_failed else 'done',attempts=1);persist(c,d,'closed:'+d['status']);return
            for name in issued:
                pending[WORKERS.submit(invoke_if_active,key,name,providers.get(name),d['plan'])]=name
            if pending:wait(pending,timeout=.12,return_when=FIRST_COMPLETED)
            elif ready:time.sleep(min(.12,backoff))
    except Exception as exc:
        with connection() as c:
            c.execute('BEGIN IMMEDIATE');d=load(c,key)
            if d['status']=='running':
                d['status']='failed';persist(c,d,'coordinator_error:'+type(exc).__name__)
    finally:
        for f in pending:f.cancel()


def csv_export(owner,key):
    d=get(owner,key)
    if d['status'] not in ('completed','partial'):raise ValueError('表格尚未通过核验')
    buf=io.StringIO(newline='');w=csv.writer(buf);w.writerow(sources.COLUMNS)
    for row in d['rows']:
        values=[row[k] for k in ('title','date','doi','location','scope')]
        w.writerow(["'"+v if v.lstrip().startswith(('=','+','-','@')) or v.startswith(('\t','\r','\n')) else v for v in values])
    return '\ufeff'+buf.getvalue()


def task_brief(d):
    return {'id':d['id'],'revision':d['revision'],'status':d['status'],'goal':d['plan']['topic'],
            'remaining':[t['step'] for t in d['todo'] if t['status'] in ('pending','running')], 'updated':d['updated']}


def resolve_brief(saved,live):
    # Old notes may reference deleted/out-of-scope tasks. Never take a plan or commands from notes.
    by_id={d['id']:d for d in live}; current=[task_brief(d) for d in live[:3]]
    stale=[s['id'] for s in (saved or []) if s['id'] not in by_id or s['revision']!=by_id[s['id']]['revision']]
    return {'current':current,'stale_handoff_ids':stale,'authority':'sqlite'}
