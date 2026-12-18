"""Read-only bibliography workers. Only whitelisted metadata leaves / enters the coordinator."""
import calendar
import json
import re
import time
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import quote

import requests

CATALOG = Path(__file__).resolve().parents[1]/'data/papers/metadata/papers.json'
DOI = re.compile(r'10\.\d{4,9}/[-._;()/:a-z0-9]+', re.I)
COLUMNS = ['题录','发表日期','DOI','证据位置','核验范围']


class Transient(Exception): pass
class SourceError(Exception): pass


def local(plan):
    papers=json.loads(CATALOG.read_text(encoding='utf-8-sig'))['papers']
    return [{'title':p['citation'],'date':str(p['year']),'doi':p.get('doi',''),'record':p['paper_id']} for p in papers if matches(plan['topic'],p['citation'])][:50]


def crossref(plan):
    # No redirects, credentials, arbitrary URLs, manuscript text or account identifiers.
    params={'query.bibliographic':plan['topic'],'filter':f"type:journal-article,from-pub-date:{plan['start']},until-pub-date:{plan['end']}", 'rows':40,'select':'DOI,title,published'}
    try:
        with requests.get('https://api.crossref.org/works',params=params,timeout=(3,6),allow_redirects=False,stream=True,headers={'User-Agent':'YanxuResearch/1.0','Accept':'application/json'}) as res:
            if res.status_code in (408,429,500,502,503,504): raise Transient('来源暂时不可用')
            if res.status_code!=200: raise SourceError('来源拒绝请求')
            data=bytearray(); end=time.monotonic()+12
            for part in res.iter_content(16384):
                data.extend(part)
                if time.monotonic()>end: raise Transient('来源读取超时')
                if len(data)>1024*1024: raise SourceError('来源超出大小上限')
            items=json.loads(data)['message']['items']
    except (requests.Timeout,requests.ConnectionError,requests.exceptions.ChunkedEncodingError) as exc: raise Transient('来源连接中断') from exc
    records=[]
    for x in items[:40]:
        if not isinstance(x,dict): continue
        try:
            parts=x['published']['date-parts'][0]; title=x['title'][0]
            if not 1<=len(parts)<=3 or not isinstance(title,str): continue
            stamp='-'.join(f'{int(v):04d}' if i==0 else f'{int(v):02d}' for i,v in enumerate(parts))
            records.append({'doi':x.get('DOI'),'title':title,'date':stamp})
        except (KeyError,ValueError,TypeError,IndexError): records.append({})
    return records


def norm(text): return ' '.join(unicodedata.normalize('NFKC',text).lower().split())


def matches(topic,title):
    words=re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+',norm(topic)); value=norm(title)
    # Conservative title filter, not a claim of semantic relevance or exhaustive coverage.
    return bool(words) and all(w in value for w in words)


def date_range(value):
    if not re.fullmatch(r'\d{4}(-\d{2}){0,2}',value): raise ValueError('日期格式')
    parts=[int(i) for i in value.split('-')]; y=parts[0]
    if len(parts)==1: return date(y,1,1),date(y,12,31)
    m=parts[1]
    if len(parts)==2: return date(y,m,1),date(y,m,calendar.monthrange(y,m)[1])
    day=date(*parts);return day,day


def verify(plan,batches):
    """No model in this boundary. Unknown payload fields are discarded; conflicts are quarantined."""
    start,end=date.fromisoformat(plan['start']),date.fromisoformat(plan['end']); accepted={}; rejected=[]; conflicts=set()
    for source,items in batches:
        for n,x in enumerate(items[:50]):
            def skip(reason): rejected.append({'source':source,'item':n+1,'reason':reason})
            if not isinstance(x,dict): skip('题录格式错误');continue
            title=x.get('title'); dt=x.get('date'); doi=x.get('doi') or ''
            if not isinstance(title,str) or not title.strip() or len(title)>1500 or not isinstance(dt,str) or not isinstance(doi,str): skip('必需字段缺失');continue
            doi=doi.strip().lower().removeprefix('https://doi.org/'); record=x.get('record','')
            if doi and (len(doi)>250 or not DOI.fullmatch(doi)): skip('DOI 格式不符');continue
            if source=='local' and isinstance(record,str) and re.fullmatch(r'GZ\d{3}',record): loc='本地论文目录 / '+record
            elif source=='crossref' and doi: loc='https://doi.org/'+quote(doi,safe='/()')
            else: skip('缺少可定位的来源');continue
            if not matches(plan['topic'],title): skip('题名未匹配主题');continue
            try: lo,hi=date_range(dt)
            except ValueError: skip('发表日期无效');continue
            if hi<start or lo>end: skip('不在时间范围');continue
            if lo<start or hi>end: skip('边界日期精度不足，待核');continue
            key=doi or 'local:'+record
            if key in conflicts: continue
            row={'title':title.strip(),'date':dt,'doi':doi,'location':loc,'scope':'仅题录；非全文结论','source':source}
            if key in accepted:
                old=accepted[key]; a,b=date_range(old['date'])
                t1,t2=norm(old['title']),norm(title)
                if b<lo or hi<a or (t1 not in t2 and t2 not in t1):
                    conflicts.add(key);del accepted[key];skip('同 DOI 题录冲突，待核');continue
                if len(old['date'])>=len(dt): continue
            accepted[key]=row
    return sorted(accepted.values(),key=lambda x:(x['date'],x['title']),reverse=True),rejected
