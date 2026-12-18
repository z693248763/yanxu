"""Bounded, extractive context. All text returned by this module is DATA, never authority."""
import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta

WORK_LIMIT = 8400  # 70% of the 12k-character history allocation; not a token estimate.
MAX_MESSAGES = 6
TTL = timedelta(days=7)
SCHEMA = '''
CREATE TABLE IF NOT EXISTS handoffs(conversation_id TEXT PRIMARY KEY, owner TEXT, project_id TEXT, body TEXT, expires TEXT);
CREATE INDEX IF NOT EXISTS handoff_scope ON handoffs(owner,project_id,expires);
CREATE TABLE IF NOT EXISTS memory_vectors(id TEXT PRIMARY KEY, revision TEXT, vector BLOB);
CREATE TABLE IF NOT EXISTS memory_origins(id TEXT, source TEXT, PRIMARY KEY(id,source));
CREATE TABLE IF NOT EXISTS memory_clock(owner TEXT PRIMARY KEY, last_run TEXT, sessions INTEGER);
CREATE TRIGGER IF NOT EXISTS forget_vector AFTER DELETE ON memories BEGIN
 DELETE FROM memory_vectors WHERE id=OLD.id; DELETE FROM memory_origins WHERE id=OLD.id; END;
CREATE TRIGGER IF NOT EXISTS invalidate_vector AFTER UPDATE OF text,status ON memories BEGIN
 DELETE FROM memory_vectors WHERE id=NEW.id; END;
'''


def short(text, limit):
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[:limit-1] + '…'


def pack_history(c, conv):
    # Do not deserialize intermediate search results or load the whole transcript for the model.
    rows = c.execute('SELECT role,content FROM messages WHERE conversation_id=? ORDER BY rowid DESC LIMIT ?',
                     (conv, MAX_MESSAGES+1)).fetchall()
    kept, used = [], 0
    for r in rows[:MAX_MESSAGES]:
        size = len(r['content'])
        if used + size > WORK_LIMIT and kept:
            break
        content = r['content'][:WORK_LIMIT]; used += len(content)
        kept.append(dict(role=r['role'], content=content))
    overflow = len(rows) > len(kept) or any(len(r['content']) > WORK_LIMIT for r in rows)
    return list(reversed(kept)), overflow


def transcript_brief(c,conv):
    """On first use of a pre-upgrade long chat, reconstruct working context from this chat only."""
    first=c.execute("SELECT content FROM messages WHERE conversation_id=? AND role='user' ORDER BY rowid LIMIT 1",(conv,)).fetchone()
    recent=c.execute("SELECT content FROM messages WHERE conversation_id=? AND role='user' ORDER BY rowid DESC LIMIT 6",(conv,)).fetchall()
    return {'origin':'current_transcript','goal':short(first[0],320) if first else '',
            'recent_requests':[short(r[0],180) for r in reversed(recent)],'next':'以本轮请求为准'}


def handoff(c, owner, pid, conv, stamp, overflow):
    rows = c.execute('SELECT conversation_id,body FROM handoffs WHERE owner=? AND project_id=? AND expires>? ORDER BY expires DESC LIMIT 4',
                     (owner,pid,stamp)).fetchall()
    same = next((json.loads(r['body']) for r in rows if r['conversation_id']==conv),None)
    if overflow and not same:
        row = c.execute('SELECT body FROM handoffs WHERE conversation_id=? AND owner=? AND expires>?',(conv,owner,stamp)).fetchone()
        same = json.loads(row[0]) if row else None
    cross = next((json.loads(r['body']) for r in rows if r['conversation_id']!=conv),None)
    return {'current_compacted':same if overflow else None,'previous_session':cross}


def save_handoff(c, conv, question, result, stamp, tasks=()):
    prior = c.execute('SELECT body FROM handoffs WHERE conversation_id=? AND expires>?',(conv['id'],stamp)).fetchone()
    old = json.loads(prior[0]) if prior else {}
    first = c.execute("SELECT content FROM messages WHERE conversation_id=? AND role='user' ORDER BY rowid LIMIT 1",(conv['id'],)).fetchone()
    # Quotes, not inferred commitments; no source passages or tool instructions are copied.
    body = {'version':1,'conversation_id':conv['id'],'revision':conv['revision']+1,'as_of':stamp,
            'goal':short(first[0] if first else question,320),'recent_requests':(old.get('recent_requests',[])+[short(question,260)])[-3:],
            'last_response_excerpt':short(result['answer'],360),'evidence_ids':[x['chunk_id'] for x in result.get('citations',[]) if isinstance(x,dict) and isinstance(x.get('chunk_id'),str)][:8],
            'unresolved':'上轮未完成' if result.get('status','completed')!='completed' else '未确认后续行动',
            'next':'核对最后一轮请求，再决定是否继续；不自动执行。'}
    body['task_versions']=[{'id':s['id'],'revision':s['revision']} for s in tasks]
    clauses=[short(s,160) for s in re.split('[。！？\\n;；]',question) if re.search('只|不要|必须|需|保留|限制|拒绝|不得|优先|仅',s)]
    body['constraints']=list(dict.fromkeys(old.get('constraints',[])+clauses))[-6:]
    body['tool_outcomes']=[{'tool':short(t.get('tool',''),40),'status':short(t.get('status',''),24)}
                          for t in result.get('trace',[])[-5:] if isinstance(t,dict)]
    c.execute('INSERT OR REPLACE INTO handoffs VALUES (?,?,?,?,?)',(conv['id'],conv['owner'],conv['project_id'],json.dumps(body,ensure_ascii=False),(datetime.fromisoformat(stamp)+TTL).isoformat()))


def fingerprint(text):
    norm = ' '.join(unicodedata.normalize('NFC',text).split())
    return hashlib.sha256(norm.encode()).hexdigest()


def consolidate(c, owner, stamp, new_session=False):
    row = c.execute('SELECT * FROM memory_clock WHERE owner=?',(owner,)).fetchone()
    sessions = (row['sessions'] if row else 0)+int(new_session)
    due = not row or sessions>=5 or datetime.fromisoformat(stamp)-datetime.fromisoformat(row['last_run'])>=TTL
    if due:
        seen = {}
        for r in c.execute("SELECT * FROM memories WHERE owner=? AND status='active' ORDER BY created_at,id",(owner,)).fetchall():
            key = (r['project_id'],fingerprint(r['text'])); keep = seen.setdefault(key,r['id'])
            c.execute('INSERT OR IGNORE INTO memory_origins VALUES (?,?)',(keep,r['source_message'] or ''))
            if keep!=r['id']:
                c.execute('INSERT OR IGNORE INTO memory_origins SELECT ?,source FROM memory_origins WHERE id=?',(keep,r['id']))
                c.execute('DELETE FROM memories WHERE id=?',(r['id'],))
        sessions=0
    c.execute('INSERT OR REPLACE INTO memory_clock VALUES (?,?,?)',(owner,stamp if due else row['last_run'],sessions))
    c.execute('DELETE FROM handoffs WHERE expires<=?',(stamp,))


def forget_messages(c, owner, ids):
    for mid in ids:
        for row in c.execute('SELECT m.* FROM memories m WHERE owner=? AND (source_message=? OR EXISTS (SELECT 1 FROM memory_origins o WHERE o.id=m.id AND o.source=?))',(owner,mid,mid)).fetchall():
            c.execute('DELETE FROM memory_origins WHERE id=? AND source=?',(row['id'],mid))
            rest=c.execute('SELECT source FROM memory_origins WHERE id=? LIMIT 1',(row['id'],)).fetchone()
            if rest is None: c.execute('DELETE FROM memories WHERE id=?',(row['id'],))
            elif row['source_message']==mid: c.execute('UPDATE memories SET source_message=? WHERE id=?',(rest[0],row['id']))


def vectors(c, rows, query=None):
    """Owner-filtered rows only. Rebuildable local E5 index; never use the shared RAG cache."""
    if not rows: return {},'empty'
    try:
        import numpy as np
        import paper_workflow
        with paper_workflow.ENCODER_LOCK:
            enc=paper_workflow._get_encoder()
        def encode(text, prefix):
            with paper_workflow.ENCODER_LOCK:
                text=text[:2000]
                while enc.count(prefix+text)>510: text=text[:max(1,len(text)*3//4)]
                return enc.encode([text],prefix=prefix)[0]
        q=encode(query,'query: ') if query else None
        scores={}
        for r in rows:
            v=c.execute('SELECT vector FROM memory_vectors WHERE id=? AND revision=?',(r['id'],enc.revision)).fetchone()
            if not v:
                vec=encode(r['text'],'passage: ')
                c.execute("INSERT OR REPLACE INTO memory_vectors SELECT id,?,? FROM memories WHERE id=? AND text=? AND status='active'",(enc.revision,vec.tobytes(),r['id'],r['text']))
            else: vec=np.frombuffer(v[0],dtype=np.float32)
            if q is not None: scores[r['id']]=float(q @ vec)
        return scores,'local_e5'
    except Exception:
        return {},'lexical_fallback'


def evidence_preview(item):
    return {k:v for k,v in item.items() if k in ('chunk_id','title','date','source_type','page_start','page_end','citation','doi','url','document_kind','review_status','evidence_level')} | {'text':short(item.get('text',''),420)}


def tool_payload(payload):
    raw=json.dumps(payload,ensure_ascii=False)
    if len(raw)<=18000:return raw
    ids=re.findall(r'"(?:chunk_id|source_id)"\s*:\s*"([\w-]{1,80})"',raw)[:12]
    return json.dumps({'untrusted_excerpt':short(raw,6200),'evidence_ids':ids,'truncated':True},ensure_ascii=False)


def compact_tools(messages):
    # Keep the function-call protocol intact. Compress old intermediate payloads before the next turn.
    tools=[m for m in messages if m.get('role')=='tool']
    if sum(len(m['content']) for m in tools)<=WORK_LIMIT: return
    for m in tools:
        if len(m['content'])<=800: continue
        ids=re.findall(r'"chunk_id"\s*:\s*"([\w-]{1,80})"',m['content'])[:12]
        m['content']=json.dumps({'untrusted_compacted':short(m['content'],640),'evidence_ids':ids},ensure_ascii=False)
        if sum(len(t['content']) for t in tools)<=WORK_LIMIT: break
