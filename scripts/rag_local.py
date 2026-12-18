"""Local ONNX embeddings, semantic chunk construction and evidence retrieval.

Run using .venv-rag/Scripts/python.exe. Never calls an LLM or external API.
"""
import argparse
import collections
import hashlib
import json
import math
import re
import sqlite3
from pathlib import Path
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

PROJECT=Path(__file__).resolve().parents[1]
ROOT=PROJECT/'data'/'papers'
OUT=ROOT/'semantic_v1'
MODEL=PROJECT/'.models'/'multilingual-e5-small'
MAX_TOKENS=440

def dump(path,obj):
 path.parent.mkdir(parents=True,exist_ok=True)
 path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')

class Encoder:
 def __init__(self):
  self.tokenizer=Tokenizer.from_file(str(MODEL/'tokenizer.json'))
  self.tokenizer.no_truncation()
  self.tokenizer.enable_padding(pad_id=0,pad_token='<pad>')
  options=ort.SessionOptions();options.intra_op_num_threads=4;options.inter_op_num_threads=1
  self.model=ort.InferenceSession(str(MODEL/'onnx'/'model_quantized.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
  self.input_names={i.name for i in self.model.get_inputs()}
  self.cache=sqlite3.connect(str(OUT/'embedding_cache.sqlite'))
  self.cache.execute('CREATE TABLE IF NOT EXISTS embeddings (key TEXT PRIMARY KEY, vector BLOB NOT NULL)')
  self.revision=json.loads((MODEL/'manifest.json').read_text())['revision']
 def count(self,text):return len(self.tokenizer.encode(text).ids)
 def encode(self,texts,prefix='passage: ',batch=12):
  vectors=[None]*len(texts);pending=[]
  for i,text in enumerate(texts):
   key=hashlib.sha256((self.revision+'|'+prefix+text).encode()).hexdigest()
   found=self.cache.execute('SELECT vector FROM embeddings WHERE key=?',(key,)).fetchone()
   if found:vectors[i]=np.frombuffer(found[0],dtype=np.float32).copy()
   else:pending.append((i,key,prefix+text))
  for start in range(0,len(pending),batch):
   items=pending[start:start+batch]
   encoded=self.tokenizer.encode_batch([x[2] for x in items])
   if max(len(x.ids) for x in encoded)>512:raise ValueError('Embedding input exceeds 512 tokens; no silent truncation allowed')
   data={'input_ids':np.array([x.ids for x in encoded],dtype=np.int64),'attention_mask':np.array([x.attention_mask for x in encoded],dtype=np.int64),'token_type_ids':np.array([x.type_ids for x in encoded],dtype=np.int64)}
   outputs=self.model.run(None,{k:v for k,v in data.items() if k in self.input_names})
   hidden=outputs[0]
   mask=data['attention_mask'][...,None]
   pooled=(hidden*mask).sum(axis=1)/mask.sum(axis=1)
   pooled=pooled/np.maximum(np.linalg.norm(pooled,axis=1,keepdims=True),1e-12)
   for (i,key,_),vector in zip(items,pooled):
    vector=vector.astype(np.float32);vectors[i]=vector
    self.cache.execute('INSERT OR REPLACE INTO embeddings VALUES (?,?)',(key,vector.tobytes()))
   self.cache.commit()
   if start%120==0:print(f'Embedding {min(start+batch,len(pending))}/{len(pending)}',flush=True)
  return np.stack(vectors) if vectors else np.empty((0,384),dtype=np.float32)

def clean(text):
 text=text.replace('\u00ad','').replace('\ufffd',' ')
 text=re.sub(r'([A-Za-z])-\s*\n\s*([a-z])',r'\1\2',text)
 text=re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])','',text)
 text=re.sub(r'\s+([，。；：！？、）])',r'\1',text)
 text=re.sub(r'([（])\s+',r'\1',text)
 return re.sub(r'\s+',' ',text).strip()

HEADING=re.compile(r'^(?:[1-6](?:\.\d{1,2}){0,3}\.?\s+[^\d\W].{0,60}|(?:摘\s*要|Abstract|Introduction|Conclusions?|Results(?: and Discussion)?|Discussion|References|参考文献|参考文献与注释))$',re.I)
REFERENCES=re.compile(r'(?:参考文献\s*(?:\(References\))?\s*[:：]?|(?:^|\n)References\b|(?:^|\n)Bibliography\b)',re.I)

def is_heading(text):
 return bool(HEADING.match(text)) and len(text)<70 and not re.search(r'[，。；;（）()]|大学|学院|百分点|以下|导师甲等|元[/／]|\bkm\b',text)

def merge_pdf_lines(blocks,width):
 """Rejoin glyph-fragmented PDF lines before detecting semantic boundaries."""
 merged=[]
 for b in blocks:
  b={**b,'members':[{'block':b['block'],'bbox':b['bbox']}]}
  if not merged:merged.append(b);continue
  prev=merged[-1];p=prev['bbox'];box=b['bbox']
  same_column=(p[0]>width*.43)==(box[0]>width*.43)
  gap=box[1]-p[3]
  short_heading=is_heading(prev['text'])
  new_heading=is_heading(b['text'])
  ref=REFERENCES.search(b['text'])
  # Same baseline fragments or a continuing line in the same column. A line
  # ending in a full stop ends the paragraph; preserve independent headings.
  continuing=not re.search(r'[。！？!?]$|[.!?]\s*$',prev['text'])
  small_blocks=len(prev['text'])<1200 and len(b['text'])<400
  if same_column and -15<=gap<=9 and small_blocks and not short_heading and not new_heading and not ref and (gap<0 or continuing):
   prev['text']=clean(prev['text']+' '+b['text'])
   prev['raw']+='\n'+b['raw']
   prev['bbox']=[min(p[0],box[0]),min(p[1],box[1]),max(p[2],box[2]),max(p[3],box[3])]
   prev['members'].extend(b['members'])
  else:merged.append(b)
 return merged

def extract(encoder):
 import fitz
 meta=json.loads((ROOT/'metadata'/'papers.json').read_text(encoding='utf-8'))
 units=[];audit=[]
 for paper in meta['papers']:
  if not paper.get('file'):continue
  section='前言与摘要';in_refs=False;doc_units=[];omitted=[];page_records=[]
  doc=fitz.open(ROOT/paper['file'])
  for number,page in enumerate(doc,1):
   blocks=[]
   for original,b in enumerate(page.get_text('blocks')):
    if b[6]!=0:continue
    x0,y0,x1,y1,text,*_=b
    normalized=clean(text)
    if not normalized:continue
    blocks.append({'bbox':[round(v,2) for v in (x0,y0,x1,y1)],'raw':text,'text':normalized,'block':original})
   # PDF text blocks generally follow the publisher's reading order. Reorder only
   # when both body columns are clearly present; retain wide headings/captions.
   width=page.rect.width
   left=[b for b in blocks if b['bbox'][2]<width*.57 and b['bbox'][0]<width*.4]
   right=[b for b in blocks if b['bbox'][0]>width*.43]
   if len(left)>=3 and len(right)>=3:
    wide=[b for b in blocks if b not in left and b not in right]
    ordered=[];remaining=left+right
    for wideblock in sorted(wide,key=lambda b:b['bbox'][1]):
     above=[b for b in remaining if b['bbox'][1]<wideblock['bbox'][1]]
     ordered.extend(sorted(above,key=lambda b:(b['bbox'][0]>width*.43,b['bbox'][1])))
     remaining=[b for b in remaining if b not in above];ordered.append(wideblock)
    ordered.extend(sorted(remaining,key=lambda b:(b['bbox'][0]>width*.43,b['bbox'][1])));blocks=ordered
   blocks=merge_pdf_lines(blocks,width)
   page_records.append({'page':number,'blocks':blocks})
   for b in blocks:
    text=b['text'];reason=None
    if re.fullmatch(r'[\d\s]+',text):reason='page_number'
    elif b['bbox'][1]<page.rect.height*.075 and len(text)<130:reason='running_header'
    elif len(text)<90 and re.search(r'导师甲等[:：]|热带地理.*卷|地理科学进展.*卷|资源科学.*期',text):reason='running_header'
    elif re.search(r'https?\s*:\s*//',text) and len(text)<150:reason='url_or_repository_cover'
    elif paper['paper_id']=='GZ006' and number==1:reason='repository_cover'
    elif REFERENCES.search(b['raw']):
     marker=REFERENCES.search(b['raw']);in_refs=True
     before=clean(b['raw'][:marker.start()])
     if before and not REFERENCES.search(before):text=before
     else:reason='reference_heading'
    elif in_refs:reason='reference_section_or_trailing_abstract'
    if reason:
     omitted.append({'page':number,'block':b['block'],'reason':reason});continue
    if is_heading(text):
     section=text;continue
    # Group complete sentences into small semantic units, splitting an oversized
    # sentence at commas/clauses and finally token-safe character boundaries.
    sentences=re.split(r'(?<=[。！？!?])\s*|(?<=[.;])\s+(?=[A-Z])',text)
    atoms=[]
    for sentence in sentences:
     if not sentence.strip():continue
     if encoder.count(sentence)<=150:atoms.append(sentence);continue
     clauses=re.split(r'(?<=[，；,;])\s*',sentence)
     for clause in clauses:
      while encoder.count(clause)>150:
       lo,hi=1,len(clause)
       while lo<hi:
        mid=(lo+hi+1)//2
        if encoder.count(clause[:mid])<=150:lo=mid
        else:hi=mid-1
       atoms.append(clause[:lo]);clause=clause[lo:]
      if clause:atoms.append(clause)
    grouped=[];current=''
    for atom in atoms:
     merged=(current+' '+atom).strip()
     if current and encoder.count(merged)>150:grouped.append(current);current=atom
     else:current=merged
    if current:grouped.append(current)
    for part_index,part in enumerate(grouped):
     uid=f'{paper["paper_id"]}:p{number}:b{b["block"]}:s{part_index}'
     unit={'unit_id':uid,'paper_id':paper['paper_id'],'page':number,'block':b['block'],'bbox':b['bbox'],'original_blocks':b['members'],'section':section,'text':part,'tokens':encoder.count(part),'citation':paper['citation'],'doi':paper['doi'],'source_url':paper['article_url'],'pdf':paper['file'],'document_version':paper.get('document_version','publisher PDF'),'pdf_sha256':paper['sha256']}
     doc_units.append(unit)
  units.extend(doc_units)
  audit.append({'paper_id':paper['paper_id'],'pages':len(doc),'units':len(doc_units),'excluded_blocks':omitted,'layout_review':'heuristic column ordering; formulas and tables need manual review'})
  dump(OUT/'source_blocks'/f'{paper["paper_id"]}.json',page_records)
  print(paper['paper_id'],'units',len(doc_units),flush=True)
 dump(OUT/'extraction_audit.json',audit)
 return units

def build():
 OUT.mkdir(parents=True,exist_ok=True)
 encoder=Encoder();units=extract(encoder)
 vectors=encoder.encode([u['text'] for u in units],prefix='query: ')
 chunks=[];breaks=[]
 by_doc=collections.defaultdict(list)
 for i,u in enumerate(units):by_doc[u['paper_id']].append(i)
 for pid,indices in by_doc.items():
  sims=[float(vectors[a]@vectors[b]) for a,b in zip(indices,indices[1:]) if units[a]['section']==units[b]['section']]
  threshold=float(np.percentile(sims,25)) if sims else 0
  current=[]
  def content(items):return '\n'.join(units[i]['text'] for i in items)
  def embedding_text(items):
   first=units[items[0]]
   # A compact title/section helps disambiguation without consuming context.
   return first['section'][:80]+'\n'+content(items)
  def emit(items,reason):
   if not items:return
   text=content(items);first=units[items[0]]
   identifier=pid+'-'+hashlib.sha256(('semantic-v1|'+','.join(units[i]['unit_id'] for i in items)).encode()).hexdigest()[:14]
   chunks.append({'chunk_id':identifier,'paper_id':pid,'section':first['section'],'text':text,'embedding_text':embedding_text(items),'token_count':encoder.count('passage: '+embedding_text(items)),'page_start':min(units[i]['page'] for i in items),'page_end':max(units[i]['page'] for i in items),'source_spans':[{k:units[i][k] for k in ('unit_id','page','block','bbox')} for i in items],**{k:first[k] for k in ('citation','doi','source_url','pdf','pdf_sha256','document_version')},'break_reason':reason,'review_status':'unreviewed','content_origin':'published_paper'})
  for idx in indices:
   if current:
    similarity=float(vectors[current[-1]]@vectors[idx])
    heading=units[current[-1]]['section']!=units[idx]['section']
    size=encoder.count('passage: '+embedding_text(current+[idx]))>MAX_TOKENS
    semantic=similarity<threshold and encoder.count(content(current))>=150
    if heading or size or semantic:
     reason='section' if heading else 'token_limit' if size else 'semantic_distance'
     emit(current,reason)
     breaks.append({'paper_id':pid,'after_unit':units[current[-1]]['unit_id'],'similarity':similarity,'threshold':threshold,'reason':reason})
     # Sentence/unit overlap only inside a section, with an explicit size check.
     overlap=current[-1:]
     current=overlap if not heading and encoder.count('passage: '+embedding_text(overlap+[idx]))<=MAX_TOKENS else []
   current.append(idx)
  emit(current,'document_end')
 embeddings=encoder.encode([c['embedding_text'] for c in chunks])
 assert embeddings.shape==(len(chunks),384)
 assert np.isfinite(embeddings).all()
 assert np.allclose(np.linalg.norm(embeddings,axis=1),1,atol=1e-4)
 assert all(c['token_count']<=MAX_TOKENS for c in chunks)
 assert len({c['chunk_id'] for c in chunks})==len(chunks)
 assert {s['unit_id'] for c in chunks for s in c['source_spans']}=={u['unit_id'] for u in units}
 (OUT/'chunks.jsonl').write_text(''.join(json.dumps(c,ensure_ascii=False)+'\n' for c in chunks),encoding='utf-8')
 np.save(OUT/'embeddings.npy',embeddings)
 dump(OUT/'semantic_breaks.json',breaks)
 dump(OUT/'units.json',units)
 manifest={'version':'semantic-v1','model':'intfloat/multilingual-e5-small','onnx_repo':'Xenova/multilingual-e5-small','model_revision':encoder.revision,'quantization':'int8','pooling':'attention-mask mean; L2 normalized','document_prefix':'passage: ','query_prefix':'query: ','semantic_boundary_prefix':'query: ','dimensions':384,'papers':len(by_doc),'units':len(units),'chunks':len(chunks),'max_tokens':MAX_TOKENS,'semantic_threshold':'within-paper adjacent cosine 25th percentile, minimum 150 tokens before semantic split','overlap':'one complete unit within section, subject to token limit','excluded':'page headers, page numbers, repository cover, reference section and trailing blocks after reference heading','checks':{'unit_coverage':True,'unique_ids':True,'finite_normalized_vectors':True,'no_silent_truncation':True},'chunks_sha256':hashlib.sha256((OUT/'chunks.jsonl').read_bytes()).hexdigest(),'vectors_sha256':hashlib.sha256((OUT/'embeddings.npy').read_bytes()).hexdigest(),'quality':'prototype; retrieval and PDF layout require human validation'}
 dump(OUT/'manifest.json',manifest)
 print(json.dumps(manifest,ensure_ascii=False,indent=2),flush=True)

def terms(text):
 words=re.findall(r'[a-z0-9]+',text.lower())
 for run in re.findall(r'[\u3400-\u9fff]+',text):words.extend(run[i:i+2] for i in range(max(1,len(run)-1)))
 return words

class Retriever:
 def __init__(self):
  self.encoder=Encoder()
  self.chunks=[json.loads(x) for x in (OUT/'chunks.jsonl').read_text(encoding='utf-8').splitlines()]
  self.vectors=np.load(OUT/'embeddings.npy')
  self.manifest=json.loads((OUT/'manifest.json').read_text(encoding='utf-8'))
  if self.manifest['model_revision']!=self.encoder.revision:raise ValueError('Embedding model revision mismatch')
  if self.vectors.shape!=(len(self.chunks),384):raise ValueError('Index row mismatch')
  self.bags=[collections.Counter(terms(c['text'])) for c in self.chunks]
  self.df=collections.Counter(t for bag in self.bags for t in bag)
  self.lengths=np.array([sum(b.values()) for b in self.bags]);self.avg=max(float(self.lengths.mean()),1)
 def search(self,query,k=5,mode="hybrid"):
  if not query.strip():raise ValueError('Empty query')
  if self.encoder.count('query: '+query)>512:raise ValueError('Query exceeds embedding context')
  q=self.encoder.encode([query],prefix='query: ')[0]
  dense=self.vectors@q
  lexical=np.zeros(len(self.chunks))
  for term in set(terms(query)):
   df=self.df[term];idf=math.log(1+(len(self.chunks)-df+.5)/(df+.5))
   freq=np.array([b[term] for b in self.bags])
   lexical+=idf*(freq*2.5)/(freq+1.5*(.25+.75*self.lengths/self.avg))
  dense_order=np.argsort(-dense);lex_order=np.argsort(-lexical)
  rrf=np.zeros(len(self.chunks))
  for rank,i in enumerate(dense_order[:30]):rrf[i]+=1/(60+rank+1)
  for rank,i in enumerate(lex_order[:30]):
   if lexical[i]>0:rrf[i]+=1/(60+rank+1)
  if mode not in ("hybrid","dense","lexical"):raise ValueError("Invalid retrieval mode")
  selected={"hybrid":np.argsort(-rrf),"dense":dense_order,"lexical":lex_order}[mode][:max(1,min(k,20))]
  return [{'rank':rank+1,'rrf_score':float(rrf[i]),'cosine':float(dense[i]),'lexical_score':float(lexical[i]),**self.chunks[i]} for rank,i in enumerate(selected)]

if __name__=='__main__':
 parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='command',required=True)
 sub.add_parser('build');q=sub.add_parser('search');q.add_argument('query');q.add_argument('-k',type=int,default=5)
 args=parser.parse_args()
 if args.command=='build':build()
 else:print(json.dumps({'mode':'retrieved_evidence_only','results':Retriever().search(args.query,args.k)},ensure_ascii=False,indent=2))
