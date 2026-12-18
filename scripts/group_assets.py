"""Host-local, access-controlled lexical RAG. No model required for indexing."""
import hashlib,re,unicodedata
from pathlib import Path
import research_memory as db
import paper_workflow as papers

SKILL=Path(__file__).resolve().parents[1]/'skills'/'academic-rag'/'SKILL.md'
SCHEMA="""
CREATE TABLE IF NOT EXISTS asset_grants(owner TEXT PRIMARY KEY, active INTEGER);
CREATE TABLE IF NOT EXISTS assets(digest TEXT PRIMARY KEY,name TEXT,created TEXT,active INTEGER,n INTEGER);
CREATE VIRTUAL TABLE IF NOT EXISTS asset_chunks USING fts5(tokens,title_tokens,digest UNINDEXED,loc UNINDEXED,body UNINDEXED,code UNINDEXED);
"""
def tokens(text):
    for word in re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+',unicodedata.normalize('NFKC',text).lower()):
        if word.isascii() or len(word)<2:yield word
        else:
            for j in range(len(word)-1):yield word[j:j+2]

def allowed(c,user):
    return bool(c.execute('SELECT 1 FROM console_owner WHERE user_id=? UNION SELECT 1 FROM asset_grants WHERE owner=? AND active=1',(user,user)).fetchone())

def overview(owner,admin):
    with db.connect() as c:
        c.executescript(SCHEMA)
        if not allowed(c,owner):return dict(allowed=False)
        info=dict(allowed=True,admin=admin,docs=[dict(r) for r in c.execute('SELECT * FROM assets '+('' if admin else 'WHERE active=1 ')+'ORDER BY created DESC')])
        if admin:
            info['members']=[r[0] for r in c.execute('SELECT username FROM users JOIN asset_grants ON users.id=owner WHERE active=1')]
            info['guide']=SKILL.read_text(encoding='utf8').split('---')[-1].strip()
        return info

def manage(owner,b):
    db.console_identity(owner)
    with db.connect() as c:
        c.executescript(SCHEMA)
        active=int(b.get('active') is True)
        if b.get('username'):
            row=c.execute('SELECT id FROM users WHERE username=?',(db.txt(b['username'],'用户名',60),)).fetchone()
            if not row or row[0]==owner:raise ValueError('请填写其他已注册成员的账号')
            c.execute('INSERT OR REPLACE INTO asset_grants VALUES (?,?)',(row[0],active))
        elif not c.execute('UPDATE assets SET active=? WHERE digest=?',(active,b.get('digest'))).rowcount:raise ValueError('请选择有效资料')
        return dict(ok=True)

def ingest(owner,name,data):
    db.console_identity(owner)
    name=db.txt(name,'文件名',220)
    ext=Path(name).suffix.lower()
    if '/' in name or '\\' in name or ext not in ('.pdf','.docx','.pptx','.txt','.md','.csv','.html','.htm'):raise ValueError('请选 PDF、DOCX、PPTX、TXT、MD、CSV 或 HTML')
    digest=hashlib.sha256(data).hexdigest()
    with db.connect() as c:
        c.executescript(SCHEMA)
        if c.execute('SELECT 1 FROM assets WHERE digest=?',(digest,)).fetchone():return {'duplicate':True}
    if ext in ('.txt','.csv','.md'):
        text=papers._plain_text(data).strip()
        if not text or len(text)>1000000:raise ValueError('请提供非空文本，超过100万字请拆分')
        units=[('line'+str(j),line) for j,line in enumerate(text.splitlines(),1) if line.strip()]
    else:
        text,info=papers._extract(data,ext)
        units=[];offset=0
        for loc in info['locations']:
            start=text.index('['+loc+']\n',offset)
            if units:units[-1][1]=text[offset:start].strip()
            offset=start+len(loc)+3;units.append([loc,''])
        units[-1][1]=text[offset:].strip()
    chunks=[];buf='';loc='';last=''
    def emit():
        where=loc if loc==last else loc+'–'+last
        code='GROUP-'+hashlib.sha256((digest+':'+str(len(chunks))).encode()).hexdigest()[:20]
        chunks.append((' '.join(tokens(buf)),' '.join(tokens(name)),digest,where,buf,code))
    for at,body in units:
        for j in range(0,len(body),800):
            part=body[max(0,j-80):j+800]
            if buf and (len(buf)+len(part)>920 or re.match(r'(p|slide)\d',at)):
                emit();buf=''
            if not buf:loc=at
            last=at;buf=(buf+'\n'+part).strip()
    if buf:emit()
    if not chunks or not any(x[0] for x in chunks):raise ValueError('没有识别到可检索文字')
    with db.connect() as c:
        if not c.execute('INSERT OR IGNORE INTO assets VALUES(?,?,?,1,?)',(digest,name,db.now(),len(chunks))).rowcount:return {'duplicate':True}
        c.executemany('INSERT INTO asset_chunks VALUES(?,?,?,?,?,?)',chunks)
    return dict(chunks=len(chunks))

def search(owner,query='',code=None):
    with db.connect() as c:
        c.executescript(SCHEMA)
        if not allowed(c,owner):raise ValueError('请联系主机管理员开通组内资料权限')
        sql='SELECT name,loc,body,code FROM asset_chunks f JOIN assets a ON f.digest=a.digest WHERE a.active=1 AND '
        if code:
            rows=c.execute(sql+'code=? LIMIT 1',(code,))
        else:
            terms=list(dict.fromkeys(tokens(db.txt(query,'检索词',6000))))[:64]
            if not terms:return []
            rows=c.execute(sql+'asset_chunks MATCH ? ORDER BY bm25(asset_chunks,1,2) LIMIT 8',(' OR '.join('"'+t+'"' for t in terms),))
        return [dict(title=r[0],citation=r[0]+' · '+r[1],text=r[2],chunk_id=r[3],source_type='group') for r in rows]
