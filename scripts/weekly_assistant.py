"""Private, explicitly confirmed carry-over. Never reads the shared weekly DB."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone, date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / '.local/weekly-assistant.sqlite3'
LOCK = threading.RLock()
TZ = timezone(timedelta(hours=8))
SLOTS = {'goals', 'reading', 'progress', 'blockers', 'plan', 'notes'}


def week(value=''):
    if value and not isinstance(value, str):
        raise ValueError('请选择自然周日期')
    d = date.fromisoformat(value) if value else datetime.now(TZ).date()
    return (d - timedelta(days=d.weekday())).isoformat()


@contextmanager
def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA secure_delete=ON')
    c.execute('''CREATE TABLE IF NOT EXISTS carryover (
        owner TEXT NOT NULL, project_id TEXT NOT NULL, week_start TEXT NOT NULL,
        text TEXT NOT NULL, updated_at TEXT NOT NULL, expires_at TEXT NOT NULL,
        PRIMARY KEY (owner, project_id, week_start))''')
    try:
        with c:
            yield c
    finally:
        c.close()


def save_carryover(owner, body):
    if body.get('confirmed') is not True:
        raise ValueError('请确认这是本人愿意关联的遗留内容')
    text = body.get('text', '')
    if not isinstance(text, str) or len(text) > 10000:
        raise ValueError('遗留内容须为不超过10000字的文字')
    start = week(body.get('week_start', ''))
    stamp = datetime.now(TZ)
    with LOCK, connect() as c:
        c.execute('DELETE FROM carryover WHERE expires_at<=?', (stamp.isoformat(),))
        if text.strip():
            c.execute('INSERT OR REPLACE INTO carryover VALUES (?,?,?,?,?,?)',
                      (owner, body['project_id'], start, text.strip(), stamp.isoformat(),
                       (stamp + timedelta(days=90)).isoformat()))
        else:
            c.execute('DELETE FROM carryover WHERE owner=? AND project_id=? AND week_start=?',
                      (owner, body['project_id'], start))
    return {'saved': bool(text.strip()), 'week_start': start}


def cleanup():
    with LOCK, connect() as c:
        removed = c.execute('DELETE FROM carryover WHERE expires_at<=?',
                            (datetime.now(TZ).isoformat(),)).rowcount
    return {'removed': removed}


def context(owner, project_id, week_start, papers):
    start = week(week_start)
    previous = (date.fromisoformat(start) - timedelta(days=7)).isoformat()
    with LOCK, connect() as c:
        c.execute('DELETE FROM carryover WHERE expires_at<=?', (datetime.now(TZ).isoformat(),))
        row = c.execute('SELECT text,week_start FROM carryover WHERE owner=? AND project_id=? AND week_start=?',
                        (owner, project_id, previous)).fetchone()
    prior = dict(row) if row else None
    completed = [p for p in papers if p.get('summary')]
    opening = f'这一自然周上传并完成概述的论文有 {len(completed)} 篇（上传解析不等于已读完）。'
    if prior:
        opening += '\n上期你确认的遗留内容：\n' + prior['text']
    else:
        opening += '\n暂无与你账号绑定的上期遗留。可在下方明确关联本人的上期内容；不会按姓名自动读取共享周报。'
    opening += '\n我们先确认：这些材料中，你实际读到了哪里？有哪些自己的进展和待解决问题？'
    return {'week_start': start, 'previous_week_start': previous, 'prior': prior,
            'papers': papers, 'opening': opening, 'opening_origin': 'local_grounded_template'}


def chat(body, ctx, callback):
    if body.get('confirm_cloud') is not True:
        raise ValueError('请确认向现有模型发送本周摘要、本人遗留与本次对话')
    question = body.get('question', '')
    if not isinstance(question, str) or not question.strip() or len(question) > 6000:
        raise ValueError('问题须为1—6000字')
    history = body.get('history', [])
    if not isinstance(history, list) or len(history) > 12:
        raise ValueError('侧栏对话历史过长，请新开一轮')
    clean = []
    for item in history:
        if not isinstance(item, dict) or item.get('role') not in ('user', 'assistant') or not isinstance(item.get('content'), str) or len(item['content']) > 6000:
            raise ValueError('侧栏对话历史格式无效')
        clean.append({'role': item['role'], 'content': item['content']})
    payload = {'context': ctx, 'history': clean, 'question': question.strip()}
    result = callback(payload)
    if not isinstance(result, dict) or not isinstance(result.get('answer'), str) or not result['answer'].strip() or len(result['answer']) > 12000:
        raise ValueError('周报助手未返回有效回答')
    candidates = result.get('candidate_slots', {})
    if not isinstance(candidates, dict) or not set(candidates) <= SLOTS or any(not isinstance(v, str) or len(v) > 6000 for v in candidates.values()):
        raise ValueError('周报候选槽位无效，未改写周报')
    return {'answer': result['answer'], 'candidate_slots': candidates,
            'requires_user_apply': True, 'week_start': ctx['week_start']}
