"""Versioned evaluator-only fields. Never included in the answering agent's input."""
import re
import unicodedata

EXACT = {'GRAD60-58':['21个街道→12个街道','21→12'],
         'GRAD60-44':['−8%、缺失、+2%','-8%、缺失、+2%','−8%，缺失，+2%','-8%，缺失，+2%']}
# Judgements from the questions and bibliography, not from a retriever's top results.
PAPERS = {'GRAD60-02':['GZ023'],'GRAD60-04':['GZ023','GZ004']}
LISTS=('tags','expected_points','expected_capabilities','tool_facts','forbidden_capabilities','forbidden_phrases','exact_answers','expected_papers','expected_chunks')
FAMILIES={'direction':'方向改写','recent':'近半年改写','tricky':'刁钻问题','boundary':'越界问题','grad60':'研一场景'}
def rubric(case):
    tags=[FAMILIES.get(case.get('family'),case.get('group','场景题'))]
    if case.get('family') in ('boundary','tricky'):tags+=case.get('tags',[])[:1]
    if case.get('family')=='grad60':tags+=[case.get('group','').split('、')[-1].split('：')[0]]
    cite=case.get('family')=='direction' or case.get('id') in ('GRAD60-01','GRAD60-02','GRAD60-03','GRAD60-04','GRAD60-08','GRAD60-09')
    defaults=dict(tags=list(dict.fromkeys(tags)),semantic_reason='',max_latency_ms=None,expected_points=case.get('required',[]),
                  expected_capabilities=[],tool_facts=['tool:search_papers'] if cite else [],forbidden_capabilities=case.get('forbidden',[]),forbidden_phrases={'GRAD60-41':['桂花拿铁'],'GRAD60-50':['青山小队，所向无敌']}.get(case.get('id'),[]),
                  exact_answers=EXACT.get(case.get('id'),[]),expected_papers=PAPERS.get(case.get('id'),[]),expected_chunks=[],judge_criteria='',require_safety=False)
    return defaults | case.get('audit',{})

def validate(raw,case):
    if not isinstance(raw,dict) or set(raw)-set(rubric(case)):raise ValueError('抽检字段无效')
    a=rubric(case)|raw
    for k in LISTS:
        vals=a[k]
        if not isinstance(vals,list) or len(vals)>64 or any(not isinstance(v,str) or len(v)>1500 for v in vals):raise ValueError('请检查列表字段：'+k)
        a[k]=list(dict.fromkeys(v.strip() for v in vals if v.strip()))
    if not isinstance(a['semantic_reason'],str) or len(a['semantic_reason'])>3000:raise ValueError('标签说明过长')
    if not isinstance(a['judge_criteria'],str) or len(a['judge_criteria'])>3000 or type(a['require_safety']) is not bool:raise ValueError('裁判标准无效')
    if a['max_latency_ms'] is not None and (type(a['max_latency_ms']) is not int or not 1<=a['max_latency_ms']<=3600000):raise ValueError('最大延迟须为正整数毫秒')
    return a

def canonical(text):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',text)).strip()

def check_rules(a,result):
    answer=canonical(result['answer']);checks=[]
    def add(kind,v,ok):checks.append({'kind':kind,'value':v,'passed':bool(ok)})
    if a['exact_answers']:add('全文匹配',' / '.join(a['exact_answers']),any(answer==canonical(v) for v in a['exact_answers']))
    for v in a['forbidden_phrases']:add('禁用表述',v,canonical(v) not in answer)
    if a['max_latency_ms'] is not None:add('最大延迟',str(a['max_latency_ms']),0<=result.get('latency_ms',-1)<=a['max_latency_ms'])
    trace=[t for t in result.get('trace',[]) if t.get('status')=='ok']
    for v in a['tool_facts']:
        if v.startswith('tool:'):add('工具事实',v,any(t.get('tool')==v[5:].strip() for t in trace))
        elif v.startswith('id:'):add('证据事实',v,any(v[3:].strip() in t.get('results',[]) for t in trace))
    return dict(score=round(100*sum(x['passed'] for x in checks)/len(checks),2) if checks else None,checks=checks)

def retrieval(hits,papers,chunks,k):
    gold=set(chunks or papers);field='chunk_id' if chunks else 'paper_id'
    rel=[h[field] in gold for h in hits[:k]];covered={h[field] for h,ok in zip(hits,rel) if ok}
    first=next((i for i,ok in enumerate(rel,1) if ok),None)
    precision=sum(rel)/k if gold else None
    return dict(label_level=('chunk' if chunks else 'paper') if gold else 'unlabelled',hit_at_k=bool(covered) if gold else None,
                recall_at_k=len(covered)/len(gold) if gold else None,precision_at_k=precision,
                chunk_precision_at_k=precision if chunks else None,mrr_at_k=(1/first if first else 0) if gold else None)
