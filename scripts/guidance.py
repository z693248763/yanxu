"""Student-controlled project snapshots. Never expose raw chats through mentor routes."""
import json,re
from datetime import date,timedelta
from collections import Counter
import research_memory as db
import paper_workflow as papers

SCHEMA="""
CREATE TABLE IF NOT EXISTS guidance(
 id TEXT PRIMARY KEY, student TEXT, mentor TEXT, project TEXT, status TEXT,
 goal TEXT, keywords TEXT, revision INTEGER);
CREATE TABLE IF NOT EXISTS direction_weeks(
 link TEXT, week TEXT, body TEXT, shared INTEGER, updated TEXT, PRIMARY KEY(link,week));
CREATE TABLE IF NOT EXISTS guidance_posts(
 id TEXT PRIMARY KEY, link TEXT, week TEXT, author TEXT, kind TEXT, body TEXT, created TEXT);
CREATE INDEX IF NOT EXISTS guidance_posts_link ON guidance_posts(link,created);
"""
TYPES=['提问','检索','论文导入','精读','实践','产出']
def week(value=None):
    today=date.fromisoformat(db.now()[:10])
    day=date.fromisoformat(value) if value else today
    if day>today or day<today-timedelta(days=372):raise ValueError('请选择近一年内的日期')
    return (day-timedelta(days=day.weekday())).isoformat()

def keywords(value):
    return list(dict.fromkeys(s.strip() for s in re.split('[，,、;；\n]',value) if s.strip()))[:12]

def suggest(text,keys):
    # Only suggest labels to their owner; never infer reading or completion.
    for k in keys:
        if k.casefold() in text.casefold():return k
    text=re.sub(r'^(选题探索|文献综述|实验设计|数据分析|论文润色)[：:]','',text).strip()
    text=re.sub(r'^(围绕|请帮我|请梳理|请|关于|我想研究|帮我|如何|我想了解|我有一份关于|针对|什么是|为什么|怎么)+','',text.strip())
    text=re.split(r'[，：,。？?:；;\n【】/]|如何|为什么|怎么|的研究|有哪些|有什么',text)[0]
    if re.search(r'[@/\\]|\d{6,}|https?|^请|^我|^帮|^用一个|^先|^关于',text,re.I):return ''
    return text.strip()[:18]

def events(c,owner,pid,w,keys):
    end=(date.fromisoformat(w)+timedelta(days=7)).isoformat()
    out=[]
    def add(key,stamp,kind,text):
        out.append(dict(id=key,date=stamp[:10],kind=kind,title=text[:100],topic=suggest(text,keys)))
    for r in c.execute("""SELECT m.id,m.content,m.created_at FROM messages m JOIN conversations v ON v.id=m.conversation_id
          WHERE v.owner=? AND v.project_id=? AND m.role='user' AND m.created_at>=? AND m.created_at<?
          AND NOT EXISTS(SELECT 1 FROM messages a WHERE a.rowid=m.rowid+1 AND a.conversation_id=m.conversation_id AND a.created_at=m.created_at
          AND a.role='assistant' AND a.result LIKE '%task_checkpoint%') ORDER BY m.created_at DESC""",(owner,pid,w,end)):
        add(r['id'],r['created_at'],'提问',r['content'])
    for row in c.execute('SELECT document FROM literature_tasks WHERE owner=? AND project_id=? AND updated>=?',(owner,pid,w)):
        t=json.loads(row[0]);stamp=t['events'][0]['time']
        if w<=stamp<end:add(t['id'],stamp,'检索',t['plan']['topic'])
    for p in papers.list_papers(owner,w,pid):
        add(p['id'],p['uploaded_at'],'论文导入',p['filename'].rsplit('.',1)[0])
    return sorted(out,key=lambda x:x['date'],reverse=True)

def summarize(rows):
    topics={}
    for r in rows:
        t=topics.setdefault(r['topic'],dict(topic=r['topic'],days=set(),counts=Counter(),n=0))
        t['n']+=1;t['counts'][r['kind']]+=1;t['days'].add(r['date'])
    for t in topics.values():
        t['days']=len(t['days'])
        t['depth']='有实践或产出' if any(t['counts'][k] for k in ['实践','产出']) else '记录了精读' if t['counts']['精读'] else '多日关注' if t['days']>=2 else '单日接触'
    return sorted(topics.values(),key=lambda x:-x['n'])

def link_view(c,r):
    result={k:r[k] for k in ('id','goal','keywords','revision','status','student_name','mentor_name')}
    result['weeks']=[];result['posts']=[]
    if r['status']=='active':
        result['weeks']=[dict(week=x['week'],updated=x['updated'],**json.loads(x['body'])) for x in c.execute(
            'SELECT * FROM direction_weeks WHERE link=? AND shared=1 ORDER BY week DESC',(r['id'],))]
        result['posts']=[dict(week=p['week'],side='导师' if p['author']==r['mentor'] else '学生',kind=p['kind'],text=p['body'],created=p['created']) for p in c.execute(
            'SELECT * FROM guidance_posts WHERE link=? ORDER BY rowid DESC',(r['id'],))]
    return result

def board(owner,pid,w=None,role='student'):
    w=week(w)
    with db.connect() as c:
        c.executescript(SCHEMA)
        project=db.project(c,owner,pid)
        rows=c.execute("""SELECT g.*,s.username student_name,m.username mentor_name FROM guidance g
            JOIN users s ON s.id=g.student JOIN users m ON m.id=g.mentor
            WHERE g.status IN ('pending','active') AND (g.mentor=? OR (g.student=? AND project=?)) ORDER BY g.rowid DESC""",(owner,owner,pid)).fetchall()
        if role=='mentor':
            return dict(week=w,links=[link_view(c,r) for r in rows if r['mentor']==owner])
        my=next((r for r in rows if r['student']==owner),None)
        return dict(week=w,project=project['title'],link=link_view(c,my) if my else None,
            events=events(c,owner,pid,w,keywords(my['keywords']) if my else []))

def change(owner,b):
    op=b.get('op')
    with db.LOCK,db.connect() as c:
        c.executescript(SCHEMA);c.execute('BEGIN IMMEDIATE')
        if op=='request':
            pid=db.project(c,owner,b.get('project_id'))['id']
            mentor=c.execute('SELECT id FROM users WHERE username=?',(db.txt(b.get('username'),'导师账号',60),)).fetchone()
            if not mentor or mentor[0]==owner:raise ValueError('请填写另一位已注册导师的准确账号')
            if c.execute("SELECT 1 FROM guidance WHERE student=? AND project=? AND status IN ('active','pending')",(owner,pid)).fetchone():raise ValueError('本项目已有指导关系或待确认申请')
            c.execute("INSERT INTO guidance VALUES(?,?,?,?,'pending','','',1)",(db.uid(),owner,mentor[0],pid))
            return {'ok':True}
        r=c.execute("SELECT * FROM guidance WHERE id=? AND status IN ('pending','active')",(b.get('id'),)).fetchone()
        if not r or owner not in (r['student'],r['mentor']):raise ValueError('指导关系不可用')
        if b.get('revision')!=r['revision']:raise ValueError('有新动态，请刷新后再操作')
        mentor=r['mentor']==owner;active=r['status']=='active'
        if op=='close':
            c.execute("UPDATE guidance SET status='closed' WHERE id=?",(r['id'],))
        elif mentor and op=='goal':
            goal=db.txt(b.get('goal'),'本阶段目标',350)
            keys=keywords(db.txt(b.get('keywords'),'方向关键词',220))
            if not keys or any(len(k)>40 for k in keys):raise ValueError('请填写方向关键词，每个最多40字')
            c.execute("UPDATE guidance SET status='active',goal=?,keywords=? WHERE id=?",(goal,'、'.join(keys),r['id']))
            c.execute('INSERT INTO guidance_posts VALUES(?,?,?,?,?,?,?)',(db.uid(),r['id'],week(),owner,'阶段目标',goal+' · '+ '、'.join(keys),db.now()))
        elif not active:raise ValueError('请先由导师确认申请并设定阶段目标')
        elif not mentor and op=='share':
            w=week(b.get('week'))
            if b.get('confirmed') is not True:raise ValueError('请确认分享内容')
            raw=b.get('rows')
            if not isinstance(raw,list) or not 1<=len(raw)<=2000:raise ValueError('请至少选择一条学习记录，最多2000条')
            valid={x['id']:x for x in events(c,owner,r['project'],w,[])}
            rows=[];seen=set()
            for x in raw:
                if not isinstance(x,dict):raise ValueError('学习记录无效')
                topic=db.txt(x.get('topic'),'主题',40);key=x.get('id')
                if key=='manual':
                    kind=x.get('kind')
                    stamp=db.txt(x.get('date'),'日期',10)
                    if kind not in TYPES[3:] or week(stamp)!=w:raise ValueError('请选择本周已发生的学习活动')
                else:
                    if key not in valid or key in seen:raise ValueError('记录已变化，请刷新')
                    seen.add(key);kind=valid[key]['kind'];stamp=valid[key]['date']
                rows.append(dict(kind=kind,date=stamp,topic=topic))
            data=dict(topics=summarize(rows),interest=db.txt(b.get('interest',''),'兴趣与发现',400,True),
                      ask=db.txt(b.get('ask',''),'讨论问题',500,True),keys=r['keywords'],goal=r['goal'])
            c.execute('INSERT OR REPLACE INTO direction_weeks VALUES (?,?,?,1,?)',(r['id'],w,json.dumps(data,ensure_ascii=False),db.now()))
        elif not mentor and op=='withdraw':
            c.execute('UPDATE direction_weeks SET shared=0 WHERE link=? AND week=?',(r['id'],week(b.get('week'))))
        elif op=='post':
            w=week(b.get('week'));kind=b.get('kind')
            if kind not in (['继续深入','调整方向','约谈','补充证据'] if mentor else ['收到并计划','需要澄清','进展反馈']):raise ValueError('请选择反馈方式')
            c.execute('INSERT INTO guidance_posts VALUES(?,?,?,?,?,?,?)',(db.uid(),r['id'],w,owner,kind,db.txt(b.get('text'),'具体内容',1000),db.now()))
        else:raise ValueError('当前身份不能进行此操作')
        c.execute('UPDATE guidance SET revision=revision+1 WHERE id=?',(r['id'],))
        return {'ok':True}
