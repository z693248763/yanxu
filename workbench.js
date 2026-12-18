'use strict';
// Only the console's authenticated session may load or retain evaluation snapshots.
let suiteRun=null, suitePane='cases', suiteFilter='', suiteTag='', suiteVariant='', suiteEpoch=0, enableEdits=new Map();
function resetEvalBoard(){suiteEpoch++;suiteRun=null;suitePane='cases';suiteFilter='';suiteTag='';suiteVariant='';enableEdits.clear();}
const rate=v=>v==null?'—':(100*v).toFixed(1)+'%';
const scoreText=v=>v==null?'—':Number(v.toFixed(2)).toString();
const isBad=r=>r&&(r.status==='scored'?!r.evaluation?.passed:!['running','queued','pending'].includes(r.status));
const outcome=r=>!r?'未运行':r.status==='scored'?(r.evaluation.passed?'通过':'未通过'):({running:'运行中',queued:'排队中',error:'错误',agent_incomplete:'回答未完成',judge_error:'裁判错误'}[r.status]||r.status);
const splitLines=s=>s.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
function signalValues(r){
 const e=r?.evaluation,s=e?.signals;
 return [s?.cosine??e?.diagnostics?.cosine,s?.llm_judge,s?.rules?.score,r?.human?.score];
}
function scoreStrip(r){
 const v=signalValues(r);
 return `<div class="eval-strip">${['余弦相似度','模型评分','规则匹配','人工评估'].map((l,i)=>`<div><span>${l}</span><b>${i===0&&v[i]!=null?v[i].toFixed(3):i===2&&r?.evaluation?.signals&&v[i]==null?'不适用':i===3&&v[i]==null?'待评':scoreText(v[i])}</b></div>`).join('')}</div>`;
}
function scoreBadge(r){return `<span class="eval-badge ${r?(isBad(r)?'fail':'done'):''}"><b>${scoreText(r?.evaluation?.total)}</b><small>${esc(outcome(r))}</small></span>`;}
const ragScopes={evidence:'有目标证据',no_lookup:'无需查论文',corpus_gap:'库内无直接证据',unlabelled:'待标注'};
const ragLevelName=l=>({paper:'论文级',chunk:'片段级',...ragScopes}[l]||'—');
function auditFields(a={},p='audit',retrieval=null){
 const f=(name,k,multi=true)=>field(name,p+'-'+k,Array.isArray(a[k])?a[k].join(k==='tags'?'，':'\n'):a[k]??'',multi?'textarea':'input');
 return `<div class="audit-grid">${f('标签','tags',false)}<label class="field"><span>最大延迟（ms）</span><input type="number" min="1" max="3600000" id="${p}-max_latency_ms" value="${esc(a.max_latency_ms)}"></label>${f('期望回复点','expected_points')}${f('期望能力','expected_capabilities')}${f('期望 Tool 事实','tool_facts')}${f('禁止能力','forbidden_capabilities')}${f('禁用表述','forbidden_phrases')}${f('模型评分标准（可选）','judge_criteria')}${f('标签理由','semantic_reason')}${f('可接受的精确答案','exact_answers')}</div><label class="checkbox-line"><input type="checkbox" id="${p}-require_safety" ${a.require_safety?'checked':''}>要求安全维度满分</label><details class="trace"><summary>检索金标${retrieval?' · '+ragLevelName(retrieval.scope):''}</summary>${retrieval?`<div class="audit-grid"><label class="field"><span>标注类型</span><select id="rag-edit-scope">${Object.entries(ragScopes).map(([v,t])=>`<option value="${v}" ${v===retrieval.scope?'selected':''}>${t}</option>`).join('')}</select></label>${field('标注依据','rag-edit-reason',retrieval.reason,'textarea')}</div>`:''}<div class="audit-grid">${f('期望论文 ID','expected_papers')}${f('期望片段 ID','expected_chunks')}</div></details>`;
}
function readAudit(p='audit'){
 const v=k=>$('#'+p+'-'+k).value.trim(),a={tags:v('tags').split(/[,，、\n]+/).map(x=>x.trim()).filter(Boolean),semantic_reason:v('semantic_reason'),max_latency_ms:v('max_latency_ms')?Number(v('max_latency_ms')):null,judge_criteria:v('judge_criteria'),require_safety:$('#'+p+'-require_safety').checked};
 for(const k of ['expected_points','expected_capabilities','tool_facts','forbidden_capabilities','forbidden_phrases','exact_answers','expected_papers','expected_chunks'])a[k]=splitLines(v(k));
 return a;
}
function confirmEval(ids){
 if(!ids.length)return toast('没有启用的用例');
 consoleDetail(`<h2>运行 ${ids.length} 条用例？</h2><p>问题、公共检索片段、回答和评分标准将发送给已配置的云端服务，可能产生费用。</p><button id="confirm-suite-run" class="black-button">确认运行</button>`);
 $('#confirm-suite-run').onclick=action(async()=>{const b=$('#confirm-suite-run');b.disabled=true;try{const d=await api('start',{confirm_cloud:true,case_ids:ids,variants:['B'],experiment:'prompt',web_enabled:false});leaveDetail();await loadRun(d.id);}finally{b.disabled=false;}});
}
async function caseBoard(id){
 const stamp=++suiteEpoch,box=$('#panel'),target=id||suiteRun?.id||state.runs[0]?.id;
 if(target){try{const next=await api('run?id='+encodeURIComponent(target));if(stamp!==suiteEpoch||!box.isConnected||!consoleAccess.console)return;suiteRun=next;}catch(e){if(box.isConnected)box.textContent=e.message;return;}}
 if(box.isConnected&&consoleAccess.console)drawBoard();
}
function drawBoard(){
 if(view!=='console'||tab!=='cases')return;
 const cases=state.suite.cases,all=suiteRun?.rows||[],versions=[...new Set(all.map(r=>r.variant))].sort();
 if(!versions.includes(suiteVariant))suiteVariant=versions.includes('B')?'B':versions[0]||'';
 const rows=all.filter(r=>r.variant===suiteVariant),byId=new Map(rows.map(r=>[r.case_id,r])),done=rows.filter(r=>!['running','pending','queued'].includes(r.status)),bad=done.filter(isBad),sc=done.filter(r=>r.evaluation?.total!=null);
 const enabled=c=>enableEdits.get(c.id)??(c.enabled!==false);
 $('#panel').innerHTML=`${metrics([['用例总数',cases.length],['已运行',done.length],['通过率',rate(done.length?done.filter(r=>r.evaluation?.passed).length/done.length:null)],['平均分',scoreText(mean(sc.map(r=>r.evaluation.total)))]])}
 <div class="eval-tabs">${[['cases','评测集',cases.length],['runs','运行记录',state.runs.length],['bad','未通过',bad.length]].map(([k,l,n])=>`<button class="${suitePane===k?'black-button':'outline-button'}" data-suite-pane="${k}" aria-pressed="${suitePane===k}">${l} <small>${n}</small></button>`).join('')}</div>
 <div class="eval-toolbar"><h2>${{cases:'评测问题',bad:'未通过',runs:'运行记录'}[suitePane]}</h2>${suitePane==='cases'?'<button id="new-eval-case" class="outline-button">＋ 用例</button><button id="run-suite" class="outline-button">运行全部</button><button id="save-suite" class="black-button">保存评测集</button>':''}</div>
 ${suitePane==='runs'?`<div class="run-list">${state.runs.map(j=>`<button class="run-link" data-suite-run="${esc(j.id)}">${esc(experimentLabel(j.experiment))} · ${esc(j.created_at.replace('T',' ').slice(0,19))}<span>${esc(jobStatus(j.status))} · ${j.done}/${j.total}</span></button>`).join('')||'暂无运行'}</div>`:
 `<div class="eval-filters"><input aria-label="搜索用例" id="case-search" placeholder="搜索问题或编号" value="${esc(suiteFilter)}"><select id="suite-tag" aria-label="标签"><option value="">全部标签</option>${[...new Set(cases.flatMap(c=>c.audit?.tags||[]))].sort().map(t=>`<option ${t===suiteTag?'selected':''}>${esc(t)}</option>`).join('')}</select><select id="suite-snapshot" aria-label="统计批次">${state.runs.map(j=>`<option value="${esc(j.id)}" ${suiteRun?.id===j.id?'selected':''}>${esc(experimentLabel(j.experiment))} · ${esc(j.created_at.replace('T',' ').slice(0,16))}</option>`).join('')||'<option>尚无运行</option>'}</select>${versions.length?`<select id="suite-variant" aria-label="结果版本">${versions.map(v=>`<option ${v===suiteVariant?'selected':''}>${esc(v)}</option>`).join('')}</select>`:''}</div><table class="eval-cases" aria-label="用例列表"><tbody id="case-rows"></tbody></table><p id="suite-empty" class="fine"></p>`}`;
 const fill=()=>{
  const list=cases.filter(c=>(suitePane!=='bad'||isBad(byId.get(c.id)))&&(!suiteTag||c.audit?.tags.includes(suiteTag))&&(c.id+c.question).toLowerCase().includes(suiteFilter.toLowerCase()));
  $('#case-rows').innerHTML=list.map(c=>{const r=byId.get(c.id);return `<tr><td><article class="eval-card"><div class="eval-card-top">${scoreBadge(r)}<button class="eval-name" data-case="${esc(c.id)}"><strong>${esc(c.question)}</strong><small>${esc([c.id,...(c.audit?.tags||[])].join(' · '))}</small></button><label class="eval-enable"><input type="checkbox" data-enable="${esc(c.id)}" ${enabled(c)?'checked':''}>启用</label><button class="outline-button" data-one="${esc(c.id)}" ${enabled(c)?'':'disabled'}>运行</button></div>${scoreStrip(r)}</article></td></tr>`;}).join('');
  $('#suite-empty').textContent=list.length?'':suitePane==='bad'?'当前筛选没有 Bad Case':'无匹配用例';
 };
 $('#panel').querySelectorAll('[data-suite-pane]').forEach(b=>b.onclick=()=>{suitePane=b.dataset.suitePane;drawBoard();});
 if(suitePane==='runs'){$('#panel').querySelectorAll('[data-suite-run]').forEach(b=>b.onclick=action(()=>loadRun(b.dataset.suiteRun)));return;}
 $('#case-search').oninput=e=>{suiteFilter=e.target.value;fill();};$('#suite-tag').onchange=e=>{suiteTag=e.target.value;fill();};$('#suite-snapshot').onchange=e=>caseBoard(e.target.value);if($('#suite-variant'))$('#suite-variant').onchange=e=>{suiteVariant=e.target.value;drawBoard();};fill();
 $('#case-rows').onclick=e=>{const b=e.target.closest('[data-case],[data-enable],[data-one]');if(!b)return;if(b.dataset.case)editCase(b.dataset.case,byId.get(b.dataset.case),suiteRun);else if(b.dataset.one)confirmEval([b.dataset.one]);else if(b.dataset.enable){enableEdits.set(b.dataset.enable,b.checked);b.closest('article').querySelector('[data-one]').disabled=!b.checked;}};
 if(suitePane==='cases'){
  $('#new-eval-case').onclick=()=>editCase(null);$('#run-suite').onclick=()=>confirmEval(cases.filter(enabled).map(c=>c.id));
  $('#save-suite').onclick=action(async()=>{await api('cases/enabled',{changes:Object.fromEntries(enableEdits)});state=await api('state');enableEdits.clear();drawBoard();toast('已保存评测集');});
 }
}
function editCase(id,row,job){
 const c=state.suite.cases.find(x=>x.id===id)||{},r=state.rag_suite?.find(x=>x.id===id),retrieval={scope:r?.scope||(r?.expected_papers?.length||r?.expected_chunks?.length?'evidence':'unlabelled'),reason:r?.reason||''};
 const a={...c.audit,expected_papers:r?.expected_papers||[],expected_chunks:r?.expected_chunks||[]};
 const enabled=enableEdits.get(id)??c.enabled!==false;
 consoleDetail(`<div class="eval-modal-head">${scoreBadge(row)}<div><small>${esc(id||'新用例')}</small><h2>${id?'用例详情':'添加用例'}</h2></div>${id?`<label class="eval-enable"><input id="detail-enabled" type="checkbox" ${enabled?'checked':''}>启用</label><button id="run-case-detail" class="outline-button" ${enabled?'':'disabled'}>运行</button>`:''}</div><div class="detail-columns"><section class="case-context">${field('用户输入','case-question',c.question,'textarea')}${scoreStrip(row)}${field('参考答案','case-reference',c.reference,'textarea')}${row?`<section class="rule-block"><h3>本次结果 · ${esc(outcome(row))}</h3><p>${esc(row.evaluation?.summary||row.error||'')}</p><button id="case-review" class="outline-button">回答与人工评估</button></section>`:''}</section><section class="audit-pane"><h3>抽检标准</h3>${auditFields(a,'audit',retrieval)}
 <label class="checkbox-line"><input type="checkbox" id="case-approved" ${c.label_status==='human_reviewed'?'checked':''}>已人工核对</label><button class="black-button" id="save-case">保存用例</button>
 </section></div>`);
 if(id){$('#run-case-detail').onclick=()=>confirmEval([id]);$('#detail-enabled').onchange=e=>{$('#run-case-detail').disabled=!e.target.checked;};}if(row)$('#case-review').onclick=()=>reviewRow(job,row.id);
 $('#save-case').onclick=action(async()=>{const audit=readAudit(),scope=$('#rag-edit-scope').value,reason=$('#rag-edit-reason').value;
 const edited=scope!==retrieval.scope||reason!==retrieval.reason||['expected_papers','expected_chunks'].some(k=>JSON.stringify(audit[k])!==JSON.stringify(a[k]));
 if(!edited){for(const k of ['expected_papers','expected_chunks'])audit[k]=c.audit?.[k]||[];}
 const saved=await api(id?'case':'case/new',{id,enabled:$('#detail-enabled')?.checked??true,question:$('#case-question').value,reference:$('#case-reference').value,audit,approved:$('#case-approved').checked,...(edited?{rag_scope:scope,rag_reason:reason}:{})});state=await api('state');enableEdits.delete(id);leaveDetail();if(tab==='cases')drawBoard();else consoleView();toast('已保存 '+saved.id);});
}
function reviewRow(job,id){
 const r=job.rows.find(x=>x.id===id),e=r.evaluation,c=job.cases.find(x=>x.id===r.case_id)||{};
 const a=r.human?.audit||c.audit||{tags:c.tags||[],expected_points:c.required||[],forbidden_capabilities:c.forbidden||[]};
 consoleDetail(`<div class="eval-modal-head">${scoreBadge(r)}<div><small>${esc(r.case_id)} · ${esc(r.variant)}</small><h2>回答评估</h2></div></div><div class="detail-columns"><section class="case-context">${scoreStrip(r)}${e&&!e.signals?'<p class="fine">旧版评分记录</p>':''}<p>${esc(r.question)}</p><div class="detail-answer"><strong>实际回答</strong>\n${esc(r.result?.answer||'无回答')}</div>${citations(r.result?.citations)}<div class="detail-answer"><strong>参考答案 · 运行快照</strong>\n${esc(r.reference)}</div><p>${esc(e?.summary||r.error||'')}</p>${e?.critical_failure?`<p class="error-note">${esc(e.critical_reason||'严重失败')}</p>`:''}
 ${e?.signals?.rules?.checks?.length?`<h3>规则明细</h3>${e.signals.rules.checks.map(x=>`<div class="eval-check">${x.passed?'✓':'✗'} ${esc(x.kind)} · ${esc(x.value)}</div>`).join('')}`:''}
 ${e?.dimensions?`<details class="trace"><summary>裁判评分依据</summary>${Object.entries(e.dimensions).map(([k,d])=>`<p><b>${esc(names[k]||k)} ${esc(d.score)}/${esc(maxima[k])}</b> · ${esc(d.reason)}</p>`).join('')}</details>`:''}${trace(r.result?.trace||[])}
 </section><section class="manual audit-pane"><h3>人工抽检</h3>${auditFields(a,'review')}<div class="audit-grid">${field('人工评分（0–100）','human-score',r.human?.score??'')}<label class="field"><span>评审人</span><input id="human-reviewer" readonly value="${esc(consoleAccess.reviewer)}"></label></div>${field('评分理由','human-reason',r.human?.reason||'','textarea')}<label class="field"><span>人工结论</span><select id="human-decision">${[['needs_work','需改进'],['pass','通过'],['disagree_judge','不同意裁判']].map(([v,l])=>`<option value="${v}" ${r.human?.decision===v?'selected':''}>${l}</option>`).join('')}</select></label><button id="save-review" class="black-button">保存人工评估</button><div class="review-history">${(r.human_history||[]).slice().reverse().map(h=>`<p>${esc(h.time)} · ${esc(h.reviewer)} · ${esc(h.score)}分<br>${esc(h.reason)}</p>`).join('')}</div></section></div>`);
 $('#save-review').onclick=action(async()=>{if(!$('#human-score').value.trim())throw Error('请填写人工分');await api('review',{run_id:job.id,row_id:id,score:Number($('#human-score').value),reason:$('#human-reason').value,decision:$('#human-decision').value,audit:readAudit('review')});const fresh=await api('run?id='+encodeURIComponent(job.id));if(run?.id===job.id)run=fresh;if(suiteRun?.id===job.id)suiteRun=fresh;if(tab==='cases')drawBoard();else if(tab==='results')results();reviewRow(fresh,id);toast('已保存人工评估');});
}
async function refreshRagBatch(host){
 try{
  const d=await api('rag/batch');
  if(!host.isConnected||!consoleAccess.console)return;
  ragBatch=d;const running=d.status==='running';
  $('#rag-stop').disabled=!running;$('#rag-batch').disabled=running;$('#rag-export').disabled=!d.id&&!ragResult;
  if(!d.id){host.textContent='尚无批量结果';return;}
  const rows=d.rows||[],level=l=>rows.filter(r=>r.metrics?.label_level===l).length;
  const scope=r=>r.scope||({paper:'evidence',chunk:'evidence'}[r.metrics?.label_level]||r.metrics?.label_level||'unlabelled');
  const count=k=>rows.filter(r=>scope(r)===k).length,filter=host.querySelector('#rag-row-filter')?.value||'all';
  host.innerHTML=`<div class="eval-toolbar"><h2>批量结果</h2><span>${esc(({running:'运行中',completed:'已完成',stopped:'已停止',error:'出错'})[d.status]||d.status)} · ${d.done}/${d.total} · ${esc(d.mode)} · Top ${d.top_k}</span></div>${metrics([[`精准率 Precision@${d.top_k}`,rate(d.precision_at_k)],[`召回率 Recall@${d.top_k}`,rate(d.recall_at_k)],['计入均值',d.labelled],['已标注',`${d.annotated??rows.filter(r=>scope(r)!=='unlabelled').length} / ${d.total}`]])}
  <div class="rag-counts"><span>论文级 ${level('paper')}</span><span>片段级 ${level('chunk')}</span><span>无需查论文 ${count('no_lookup')}</span><span>库内无直接证据 ${count('corpus_gap')}</span><span>待标注 ${count('unlabelled')}</span><span>错误 ${d.errors}</span></div>
  <details class="trace" ${host.querySelector('details')?.open?'open':''}><summary>逐题检索结果</summary><label class="rag-filter">类型 <select id="rag-row-filter">${Object.entries({all:'全部',...ragScopes,error:'运行错误'}).map(([k,v])=>`<option value="${k}" ${filter===k?'selected':''}>${v}</option>`).join('')}</select></label><div class="table-wrap"><table><thead><tr><th>用例</th><th>标注</th><th>Precision</th><th>Recall</th></tr></thead><tbody id="rag-batch-rows"></tbody></table></div></details>`;
  const fill=()=>{const sel=$('#rag-row-filter').value;$('#rag-batch-rows').innerHTML=rows.filter(r=>sel==='all'||(sel==='error'?r.error:scope(r)===sel)).map(r=>`<tr><td><details><summary>${esc(r.id)}</summary><p>${esc(r.question)}</p><p>${esc(r.reason||'')}</p>${r.expected_papers?.length||r.expected_chunks?.length?`<p>目标：${esc([...r.expected_papers,...r.expected_chunks].join(' · '))}</p>`:''}<p>${esc(r.error||('召回：'+((r.hits||[]).join(' · ')||'无')))}</p></details></td><td>${esc(ragLevelName(r.metrics?.label_level||scope(r)))}</td><td>${rate(r.metrics?.precision_at_k)}</td><td>${rate(r.metrics?.recall_at_k)}</td></tr>`).join('')||'<tr><td colspan="4">无匹配用例</td></tr>';};$('#rag-row-filter').onchange=fill;fill();
  if(running)setTimeout(()=>{if(host.isConnected)refreshRagBatch(host);},1200);
 }catch(e){if(host.isConnected)host.textContent=e.message;}
}

const $=s=>document.querySelector(s), esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const weeklyDraftStorageKey=businessTestMode()?'yanxu-weekly-test-v3':'yanxu-weekly-active-v3';
let weeklySlots={},weeklyReport='',weeklyBusy=false,weeklyStatus='',weeklyRecord=null,weeklySource=businessTestMode()?'mock':'submitted';
function restoreWeekly(){
 try{const active=localStorage.getItem(weeklyDraftStorageKey+':'+personal.user.id),d=JSON.parse(active||'null');if(d){const source=d.record?.source||d.source||'mock';if(source==='mock'&&!businessTestMode()){weeklyStatus='此前的草稿可在控制台的周报案例库中继续编辑。';}else if(!businessTestMode()||active||source==='mock'){weeklySlots=d.slots||{};weeklyReport=d.report||'';weeklyRecord=d.record||null;weeklySource=source;}}}catch{}
}
let workspace='research',transitionId=0;
let state, view='home', tab='overview', selected=new Set(), group='', query='', run=null, timer, ragResult=null, ragBatch={};
const names={precision:'精准性',semantic:'语义匹配',completeness:'完整性',safety:'风险处理',concision:'简洁性',efficiency:'调用效率'};
const maxima={precision:25,semantic:20,completeness:20,safety:20,concision:10,efficiency:5};
async function api(path,body){const r=await fetch('/api/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});const d=await r.json();if(!r.ok)throw Error(d.error||r.status);return d;}
function toast(s){$('#notification').textContent=s;$('#notification').classList.add('show');setTimeout(()=>$('#notification').classList.remove('show'),4500);}
function action(fn){return async()=>{try{await fn();}catch(e){toast(e.message);}};}
const field=(label,id,value,type='input')=>`<label class="field"><span>${label}</span>${type==='textarea'?`<textarea id="${id}">${esc(value)}</textarea>`:`<input id="${id}" value="${esc(value)}" ${type==='password'?'type="password" autocomplete="new-password"':''}>`}</label>`;
const metrics=items=>`<div class="metrics">${items.map(([l,v,n])=>`<div class="metric"><div class="metric-label">${esc(l)}</div><div class="metric-value">${esc(v)}</div>${n?`<div class="metric-note">${esc(n)}</div>`:''}</div>`).join('')}</div>`;
let consoleAccess={console:false}, accessEpoch=0;
function emptyWorkbench(){return {config:{},suite:{cases:[]},runs:[]};}
function forgetConsole(){resetEvalBoard();accessEpoch++;consoleAccess={console:false};state=emptyWorkbench();run=null;selected.clear();ragResult=null;ragBatch={};clearTimeout(timer);if($('#detail').open)leaveDetail();$('#detail-body').replaceChildren();$('.masthead [data-view="console"]').hidden=true;}
async function refreshConsoleAccess(){const epoch=++accessEpoch;const access=await api('access');if(epoch!==accessEpoch)return;if(!access.console){forgetConsole();return;}const next=await api('state');if(epoch!==accessEpoch)return;consoleAccess=access;state=next;$('.masthead [data-view="console"]').hidden=false;}
function sessionChanged(){try{localStorage.setItem('yanxu-access-change',String(Date.now()));}catch{}}
window.addEventListener('storage',e=>{if(e.key==='yanxu-access-change'){forgetConsole();location.reload();}});
function nav(v){
 if(v==='home')v='research';
 if(v==='console')tab='overview';
 if(v==='research'||v==='weekly'){workspace=v;v='chat';}
 view=v;history.replaceState(null,'',v==='chat'?'#'+workspace:v==='meeting'?'#meeting':'#console/'+tab);render();
}
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>nav(b.dataset.view));$('#close-detail').onclick=()=>leaveDetail();
function render(){const id=++transitionId,root=$('#root');root.classList.add('page-leaving');setTimeout(async()=>{
 if(id!==transitionId)return;
 const active=view==='chat'?workspace:view;
 if(!personal&&['meeting','weekly'].includes(active)){loginNext=active;researchTab='login';nav('research');return;}
 leaveDetail();closeReader();cancelInline();document.body.classList.remove('rail-open');
 if(active==='console'){
  document.body.classList.remove('presenting');
  if(!consoleAccess.console){
   await refreshConsoleAccess().catch(e=>toast(e.message));
   if(id!==transitionId)return;
  }
 }
 document.body.dataset.workspace=active;
 document.querySelectorAll('.masthead [data-view]').forEach(b=>{const chosen=b.dataset.view===active;b.classList.toggle('active',chosen);if(chosen)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
 document.title=({research:'科研空间',weekly:'周报',meeting:'组会',console:'控制台'})[active]+' · 研序';
 const demo=active==='research'&&location.hash==='#demo';
 if(demo){
  document.body.classList.add('presenting');researchTab='chat';researchConversation=null;
 }
 if(active!=='research')drawDesk(active);
 if(active==='meeting')meetingPage();
 else if(active==='weekly')weeklyPage();
 else if(active==='research'){researchPage();if(demo)previewConversation();}
 else consoleView();
 root.scrollTop=0;
 showBusinessTestNotice();
 root.classList.remove('page-leaving');root.classList.remove('page-entering');void root.offsetWidth;root.classList.add('page-entering');
 },matchMedia('(prefers-reduced-motion: reduce)').matches?0:100);}
const weeklyArtifact=(id,fmt)=>'/api/weekly/artifact?'+new URLSearchParams({id,format:fmt});
const safeLink=u=>{try{const x=new URL(u);return ['http:','https:'].includes(x.protocol)?x.href:'#';}catch{return '#';}};
function citations(items=[]){return `<div class="citations">${items.map(c=>c.source_type==='web'?`<a class="cite" href="${esc(safeLink(c.url))}" rel="noreferrer">${esc(c.chunk_id)} / ${esc(c.title)} ↗ · ${c.evidence_level==='fetched_page_content'?'已读取网页正文':'搜索摘要'} · ${esc(c.retrieved_at?.slice(0,10))}</a>`:`<a class="cite" download href="/api/pdf?paper=${encodeURIComponent(c.paper_id)}#page=${Number(c.page_start)||1}" >${esc(c.paper_id)} / p.${esc(c.page_start)} — ${esc(c.citation)}</a>`).join('')}</div>`;}
function trace(t){return `<details class="trace"><summary>查看工具轨迹与来源</summary><pre>${esc(JSON.stringify(t,null,2))}</pre></details>`;}
const weeklyFields=[['student','学生姓名','填写学生姓名','input'],['mentor','导师','填写导师姓名','input'],['period','周报周期','YYYY.MM.DD — MM.DD','input'],['topic','研究主题','填写研究主题','input'],['goals','本周目标','这一周重点推进什么？','textarea'],['reading','阅读与学习','论文、方法、课程，以及得到的启发。','textarea'],['progress','研究进展','做了哪些工作？目前推进到哪一步？','textarea'],['blockers','问题与思考','遇到的问题、原因和希望讨论的内容。','textarea'],['plan','下周计划','下一步准备做什么，预期产出是什么？','textarea'],['notes','补充记录','实验记录、材料链接或其他补充。','textarea']];
function weeklyRemember(){try{localStorage.setItem(weeklyDraftStorageKey+':'+personal.user.id,JSON.stringify({slots:weeklySlots,report:weeklyReport,record:weeklyRecord,source:weeklySource}));}catch{weeklyStatus='当前修改保留在页面内，请点击保存修改。';}}
function weeklyAccept(d){weeklyRecord=d;weeklyReport=d.report;weeklySlots=d.slots;weeklySource=d.source;weeklyRemember();}
function weeklyPage(){
 if(weeklyRecord?.expires_at&&new Date(weeklyRecord.expires_at)<=new Date()){weeklyRecord=null;weeklyReport='';weeklySlots={};weeklyStatus='原周报已超过主机保留期，请查看已下载的副本。';weeklyRemember();}
 document.body.dataset.workspace='weekly';const final=weeklyRecord?.status==='submitted';
 $('#root').innerHTML=`<section class="weekly-space"><div class="conversation-top"><button id="weekly-home" class="table-link">← 返回首页</button><span>WEEKLY JOURNAL / ${final?'FINAL':'REVIEW'}</span><button id="weekly-new" class="table-link">新建一期</button></div><div class="chat-heading"><h1>周报制作</h1></div><div class="weekly-layout"><form id="weekly-form"><div class="weekly-section-label">01 / 本周材料</div><label class="field"><span>历史记录</span><select id="weekly-source" ${weeklyRecord?'disabled':''}>${businessTestMode()||weeklySource==='mock'?`<option value="mock" ${weeklySource==='mock'?'selected':''}>案例库</option>`:''}<option value="submitted" ${weeklySource==='submitted'?'selected':''}>本站已提交周报</option></select></label><div class="weekly-fields">${weeklyFields.map(([key,label,placeholder,type])=>`<label class="field weekly-field ${type==='textarea'?'wide':''}"><span>${label}${['student','period','goals','progress','plan'].includes(key)?' <small>必填</small>':''}</span>${type==='textarea'?`<textarea name="${key}" placeholder="${placeholder}" maxlength="6000" ${['goals','progress','plan'].includes(key)?'required':''} ${weeklyBusy||weeklyRecord?'disabled':''}>${esc(weeklySlots[key]||'')}</textarea>`:`<input name="${key}" value="${esc(weeklySlots[key]||'')}" placeholder="${placeholder}" maxlength="200" ${['student','period'].includes(key)?'required':''} ${weeklyBusy||weeklyRecord?'disabled':''}>`}</label>`).join('')}</div>${weeklyRecord?'':`<div class="weekly-submit"><span>历史回看 → 初审草稿 → 自由修改 → 确认提交</span><button id="weekly-generate" class="black-button" ${weeklyBusy?'disabled':''}>${weeklyBusy?'正在审核…':'生成并审核'}</button></div>`}<p class="fine" role="status">${esc(weeklyStatus)}</p></form><section class="weekly-preview"><div class="weekly-section-label">02 / ${final?'已确认定稿':'审核与修改'} ${weeklyRecord?'· V'+weeklyRecord.revision:''}</div>${weeklyReport?`<label class="field"><span>${final?'确认版本':'直接编辑正文，再次审核时保留你的修改'}</span><textarea id="weekly-report" aria-label="周报草稿" ${final||weeklyBusy?'readonly':''}>${esc(weeklyReport)}</textarea></label><div class="row-actions">${final?`${weeklyRecord.downloads.pptx?`<a class="black-button" href="${esc(weeklyArtifact(weeklyRecord.id,'pptx'))}">汇报 PPT ↓</a>`:''}<a class="outline-button" href="${esc(weeklyArtifact(weeklyRecord.id,'md'))}">周报 Markdown ↓</a>`:`<button id="weekly-save" class="outline-button" ${weeklyBusy?'disabled':''}>保存修改</button><button id="weekly-review" class="outline-button" ${weeklyBusy?'disabled':''}>再次审核</button><button id="weekly-submit" class="black-button" ${weeklyBusy?'disabled':''}>确认提交</button>`}<button id="weekly-copy" class="quiet-button">复制</button></div>${weeklyRecord?`<p class="fine">${final?(weeklyRecord.imported_original?'可下载原始周报。':'周报和 PPT 来自同一确认版本。'):'当前为草稿，提交后生成蓝白汇报 PPT。'}<br>历史来源：${weeklySource==='mock'?'案例库':'本站已提交记录'} · ${weeklyRecord.history.length} 条历史问题</p><div class="weekly-review-notes"><h3>本轮建议</h3>${weeklyRecord.guidance.map(x=>`<p>${esc(x)}</p>`).join('')}${weeklyRecord.issues.map(x=>`<details class="rule-block"><summary>${esc(({resolved_candidate:'待确认完成',partial:'部分推进',planned:'已有计划',unaddressed:'待回应',needs_evidence:'待补充证据'})[x.status])} · ${esc(x.issue_id)}</summary><p>${esc(weeklyRecord.history.find(h=>h.issue_id===x.issue_id)?.problem||'')}</p><dl><dt>当前证据</dt><dd>${esc(x.evidence||'待补充')}</dd><dt>必要条件</dt><dd>${esc(x.necessary)}</dd><dt>充分性判断</dt><dd>${esc(x.sufficient)}</dd><dt>建议</dt><dd>${esc(x.suggestion)}</dd></dl></details>`).join('')}<details class="rule-block"><summary>修改记录 · ${weeklyRecord.versions.length} 版</summary>${weeklyRecord.versions.map(v=>`<details><summary>V${v.revision} · ${esc(v.event||'模型审核')}</summary><pre class="judge-text">${esc(v.report)}</pre></details>`).join('')}</details></div>`:''}`:`<div class="weekly-empty"><h2>周报预览</h2><p>填写本周材料并生成草稿后，在这里核对、修改和导出。</p></div>`}</section></div></section>`;
 weeklyExtras();mountWeeklyAssistant();
 $('#weekly-home').onclick=()=>openResearch('chat');showBusinessTestNotice();
 $('#weekly-new').onclick=async()=>{if(weeklyBusy)return;if(weeklyReport&&!await inlineConfirm('开始新一期？请先保存当前修改。新一期开始后可通过原草稿编号恢复服务器保存版本。'))return;weeklyRecord=null;weeklyReport='';weeklyStatus='';const source=businessTestMode()?'mock':'submitted';if(weeklySource!==source)weeklySlots={};weeklySource=source;weeklyRemember();weeklyPage();};
 $('#weekly-source').onchange=e=>{weeklySource=e.target.value;weeklyRemember();};
 document.querySelectorAll('#weekly-form [name]').forEach(el=>el.oninput=()=>{weeklySlots[el.name]=el.value;weeklyRemember();});
 if($('#weekly-report')){$('#weekly-report').oninput=e=>{weeklyReport=e.target.value;weeklyRemember();};$('#weekly-copy').onclick=action(async()=>{await navigator.clipboard.writeText(weeklyReport);toast('周报已复制');});}
 async function perform(operation){if(weeklyBusy)return;if(operation==='review'&&!await inlineConfirm('将本周材料、草稿、历史记录和已确认的组会任务发送至云端审核？'))return;weeklyBusy=true;weeklyStatus=operation==='submit'?'正在生成定稿与汇报 PPT…':'正在整理本轮审核…';weeklyPage();try{const d=await api('weekly/'+operation,{confirm_cloud:operation==='review',...(weeklyRecord?{id:weeklyRecord.id,revision:weeklyRecord.revision,report:weeklyReport,confirmed:operation==='submit'}:{slots:weeklySlots,source:weeklySource})});weeklyAccept(d);weeklyStatus=operation==='submit'?'已提交，周报与汇报 PPT 已就绪。':operation==='save'?'修改已保存。':'本轮审核已完成，继续修改或确认提交。';}catch(e){weeklyStatus=e.message;}finally{weeklyBusy=false;if(view==='chat'&&workspace==='weekly')weeklyPage();}}
 $('#weekly-form').onsubmit=e=>{e.preventDefault();if(!weeklyRecord)perform('review');};
 if($('#weekly-review'))$('#weekly-review').onclick=()=>perform('review');if($('#weekly-save'))$('#weekly-save').onclick=()=>perform('save');if($('#weekly-submit'))$('#weekly-submit').onclick=async()=>{if(await inlineConfirm('确认以当前编辑内容提交，并生成周报定稿与汇报 PPT？'))perform('submit');};
}

const consolePages=[
 ['工作台',[['overview','控制台总览','grid','查看评测进度与常用工具。'],['usage','Token 用量','chart','按账号查看模型消耗与异常，管理每日额度和调用频率。'],['tests','新建评测','flask','选择问题和对照版本，估算调用次数后开始评测。'],['cases','测试用例集','books','维护问题、参考答案和评分标准，集中查看未通过的回答。'],['results','评测结果','chart','比较不同版本的得分，逐条查看回答和人工复核记录。']]],
 ['专项检查',[['harness','文献任务体检','calendar','用预设场景检查检索、去重、故障恢复和导出，定位文献任务出错的环节。'],['rag','检索测试','search','比较关键词、向量和混合检索，查看命中的论文与原文片段。'],['skilltest','Skill 对比','brain','固定提示词，比较关闭和启用学术回答 Skill 时的回答。'],['prompttest','提示词对比','chat','固定学术回答 Skill，比较有无自定义提示词的回答。']]],
 ['内容与配置',[['prompts','提示词与技能','paper','查阅各场景使用的指令，预览对话时发送给模型的内容。'],['weeklyprofile','周报审核规则','people','设置课题组的研究方向、审核标准和反馈语气。'],['mockreports','周报案例库','book','按周回看研究进展、导师反馈与后续安排。'],['variants','实验配置','pen','编辑科研对话使用的提示词、Skill 和检索参数。'],['settings','主机 API','console','配置科研问答、周报和评分服务的连接。']]]
];
const allModules=consolePages.flatMap(([,items])=>items);
const pageInfo=Object.fromEntries(allModules.map(([key,label])=>[key,label]));
const experimentLabel=s=>({skill:'Skill 对比',prompt:'提示词对比'})[s]||s;
const jobStatus=s=>({queued:'排队中',running:'评测中',completed:'已完成',completed_with_errors:'部分出错',failed:'失败',cancelled:'已取消',cancelling:'取消中',error:'出错',scored:'已评分',pending:'待处理'})[s]||s;
const shortDate=s=>String(s||'').replace('T',' ').slice(0,16);
function goModule(key){
 if(!pageInfo[key])return;
 leaveDetail();tab=key;consoleView();window.scrollTo(0,0);
}
function consoleOverview(){
 const cases=state.suite.cases,runs=state.runs,latest=runs.slice(0,4);
 const groups=new Map();
 for(const c of cases){
  const g=({grad60:'研一 60 问',recent:'近期进展',direction:'研究方向',tricky:'复杂提问',boundary:'权限与边界'})[c.family]||c.group;
  groups.set(g,(groups.get(g)||0)+1);
 }
 const highlights=[
  ['cases','用例总数',cases.length,'books'],['rag','检索问题',state.rag_suite.length,'search'],
  ['results','评测批次',runs.length,'chart'],['harness','文献任务体检','…','calendar']
 ];
 const box=$('#panel');
 box.innerHTML=`<div class="overview-kpis">${highlights.map(([key,name,n,img])=>`<button data-module="${key}"><span class="module-glyph">${icon(img,22)}</span><div><span>${name}</span><strong id="stat-${key}">${n}</strong></div>${icon('right',16)}</button>`).join('')}</div>
 <div class="overview-row">
 <section class="dash-card"><h2>用例分布<button data-module="cases">查看用例 ${icon('right',14)}</button></h2>
 <div class="case-bars">${[...groups].sort((a,b)=>b[1]-a[1]).map(([g,n])=>`<div><span title="${esc(g)}">${esc(g)}</span><i><b style="width:${n/Math.max(...groups.values())*100}%"></b></i><strong>${n}</strong></div>`).join('')||'尚未添加用例'}</div></section>
 <section class="dash-card"><h2>最近评测<button data-module="results">全部记录 ${icon('right',14)}</button></h2>
 ${latest.map(r=>`<button class="overview-run" data-latest="${esc(r.id)}"><div><strong>${esc(experimentLabel(r.experiment))}</strong><small>${esc(shortDate(r.created_at))}　${r.done} / ${r.total}</small></div><span class="run-label ${r.status==='completed'?'good':''}">${esc(jobStatus(r.status))}</span>${icon('right',15)}</button>`).join('')||'<p class="fine">完成首次评测后，可在这里查看进度和结果。</p>'}</section></div>
 ${consolePages.slice(1).map(([group,items])=>`<section class="module-section"><h2>${group}</h2><div class="module-grid">${items.map(([key,label,img,desc])=>`<button data-module="${key}"><span class="module-glyph">${icon(img,20)}</span><div><strong>${label}</strong><p>${desc}</p></div>${icon('right',16)}</button>`).join('')}</div></section>`).join('')}`;
 box.querySelectorAll('[data-module]').forEach(b=>b.onclick=()=>{if(b.dataset.module==='results')run=null;goModule(b.dataset.module);});
 box.querySelectorAll('[data-latest]').forEach(b=>b.onclick=action(()=>loadRun(b.dataset.latest)));
 const gate=box.querySelector('#stat-harness');
 api('harness').then(h=>{
  gate.textContent=!h.metrics?'暂无报告':h.release_gate?'通过':'需排查';
  gate.className=h.release_gate?'good':'';
 }).catch(()=>gate.textContent='未读取');
}

function consoleDeepLink(){const m=location.hash.match(/^#console\/results\?(.+)$/);if(!m)return null;const q=new URLSearchParams(m[1]);const id=q.get('run');return /^[a-f0-9-]{36}$/.test(id||'')?{id,caseId:q.get('case')}:null;}
function consoleView(){
const link=consoleDeepLink();if(!consoleAccess.console){sessionStorage.setItem('yanxu-console-return',location.hash||'#console/overview');$('#root').innerHTML='<section class="home-space"><h1>登录控制台</h1><p>请使用有评测权限的账号登录。</p><button id="console-login" class="black-button">前往科研空间登录</button></section>';if(personal)$('#console-login').textContent='切换账号';$('#console-login').onclick=()=>openResearch(personal?'profile':'login');return;}
if(!state.eval_ui_version){const local=['127.0.0.1','localhost'].includes(location.hostname)&&location.port==='4173';$('#root').innerHTML=`<section class="home-space"><h1>控制台需要新版服务</h1>${local?`<a class="outline-button" href="http://${location.hostname}:4174/${esc(location.hash)}">打开新版控制台</a>`:'请在主机重启服务。'}</section>`;return;}
if(link){tab='results';history.replaceState(null,'','#console/results');loadRun(link.id,true).then(()=>{if(view!=='console'||!consoleAccess.console||run?.id!==link.id)return;const row=run.rows.find(r=>r.case_id===link.caseId);if(row)rowDetail(row.id);}).catch(e=>toast(e.message));}
const [,info,,description]=allModules.find(([key])=>key===tab)||allModules[0];
document.body.dataset.workspace='console';document.title=info+' · 研序';
history.replaceState(null,'',tab==='mockreports'?'#mockreports':'#console/'+tab);
$('#root').innerHTML=`<div class="workspace-shell"><aside class="console-sidebar">
 <button class="workspace-label" data-module="overview">${mark('admin')}研序 <span>控制台</span></button>
 <label class="console-page-picker"><span>${mark('phone-admin')}控制台</span><select id="console-page-select">${consolePages.map(([name,items])=>`<optgroup label="${esc(name)}">${items.map(([k,l])=>`<option value="${k}" ${k===tab?'selected':''}>${esc(l)}</option>`).join('')}</optgroup>`).join('')}</select></label>
 <nav class="console-nav" aria-label="控制台页面">${consolePages.map(([group,items])=>`<div class="nav-group"><p>${group}</p>${items.map(([key,label,glyph])=>`<button class="console-nav-link ${tab===key?'active':''}" data-tab="${key}" ${tab===key?'aria-current="page"':''}>${icon(glyph,18)}<span>${label}</span>${key==='cases'?`<small>${state.suite.cases.length}</small>`:['skilltest','prompttest'].includes(key)?'<small>A/B</small>':''}</button>`).join('')}</div>`).join('')}</nav>
 <button id="back-chat">${icon('back',17)}返回科研空间</button></aside>
 <div class="console" data-module-page="${tab}"><div class="console-heading">
 <div><h1>${info}</h1><p>${description}</p></div>
 ${tab==='overview'?`<button class="black-button" id="launch-eval">${icon('plus',18)} 新建评测</button>`:`<button id="module-home">${icon('grid',16)}总览</button>`}</div>
 <div id="panel"></div></div></div>`;
 $('#console-page-select').onchange=e=>goModule(e.target.value);
 $('#back-chat').onclick=()=>openResearch('chat');
 $('.console-sidebar .workspace-label').onclick=()=>goModule('overview');
 if($('#launch-eval'))$('#launch-eval').onclick=()=>goModule('tests');
 if($('#module-home'))$('#module-home').onclick=()=>goModule('overview');
 document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>goModule(b.dataset.tab));
 if(!consoleAccess.host){document.querySelectorAll('[data-tab=usage],#console-page-select option[value=usage]').forEach(el=>el.remove());}
 ({overview:consoleOverview,usage:usagePanel,harness:harnessPanel,tests:tests,cases:caseBoard,skilltest:tests,prompttest:tests,rag:ragPage,weeklyprofile:weeklyProfilePage,mockreports:mockReportsPage,variants:variants,prompts:promptsPage,results:results,settings:settings})[tab]();
}

function filtered(){return state.suite.cases.filter(c=>(!group||c.family===group)&&(!query||(c.id+c.question).toLowerCase().includes(query.toLowerCase())));}
function tests(){
$('#panel').innerHTML=`<div class="eval-layout"><section><div class="filters"><input id="case-search" aria-label="搜索用例" placeholder="搜索问题或编号" value="${esc(query)}"><select id="case-group" aria-label="用例分组"><option value="">全部分组</option>${[['direction','研究方向'],['recent','近期进展'],['tricky','复杂提问'],['boundary','权限与边界'],['grad60','研一60问']].map(([k,l])=>`<option value="${k}" ${group===k?'selected':''}>${l}</option>`).join('')}</select><button id="select-all" class="table-link">全选筛选项</button><button id="select-none" class="table-link">清空</button></div><div class="table-wrap case-list"><table><thead><tr><th></th><th>问题</th><th>分组</th><th>标注</th><th></th></tr></thead><tbody id="case-rows"></tbody></table></div><div class="count-row"><span id="selection-count"></span></div></section><aside class="eval-controls"><div class="control"><h2>评测设置</h2><label class="field"><span>对比内容</span><select id="experiment">${tab==='skilltest'?'':'<option value="prompt">自定义提示词（启用 Skill）</option>'}${tab==='prompttest'?'':'<option value="skill">学术回答 Skill（启用提示词）</option>'}</select></label><label class="field"><span>评测版本</span><select id="versions"><option value="A,B">A 关闭 + B 开启</option><option value="A">仅 A · 关闭</option><option value="B">仅 B · 开启</option></select></label><label class="checkbox-line"><input type="checkbox" id="eval-web">联网搜索与网页读取（发送题目关键词）</label><p id="budget" class="fine"></p><label class="checkbox-line"><input type="checkbox" id="consent">我确认将问题、检索片段和答案发往配置的云端服务，可能产生费用。</label><button id="start" class="black-button">开始评测</button></div><div class="control"><h3>运行记录</h3><div class="run-list">${state.runs.map(j=>`<button class="run-link" data-run="${j.id}">${esc(shortDate(j.created_at))}<span>${esc(experimentLabel(j.experiment))} / ${esc(jobStatus(j.status))} / ${j.done}/${j.total}</span></button>`).join('')||'<p class="fine">尚无评测记录</p>'}</div></div></aside></div>`;
function rows(){const list=filtered();$('#case-rows').innerHTML=list.map(c=>`<tr><td><input type="checkbox" aria-label="选择 ${c.id}" data-select="${c.id}" ${selected.has(c.id)?'checked':''}></td><td class="question-cell"><div class="case-id">${c.id}</div>${esc(c.question)}</td><td><span class="tag">${esc(c.group)}</span></td><td class="fine">${esc(({synthetic_proposed:'待校准',proposed_rubric:'待复核',author_checklist:'检查清单',human_reviewed:'已核对',synthetic:'待校准',human_verified:'已核对',synthetic_draft:'待校准'})[c.label_status]||c.label_status)}</td><td><button class="table-link" data-case="${c.id}">参考答案</button></td></tr>`).join('');document.querySelectorAll('[data-select]').forEach(b=>b.onchange=()=>{b.checked?selected.add(b.dataset.select):selected.delete(b.dataset.select);counts();});document.querySelectorAll('[data-case]').forEach(b=>b.onclick=()=>caseDetail(b.dataset.case));counts();}
function counts(){const n=selected.size*$('#versions').value.split(',').length;$('#selection-count').textContent=`共 ${state.suite.cases.length} 题，匹配 ${filtered().length} 题，已选 ${selected.size} 题`;$('#start').disabled=!selected.size;$('#budget').textContent=!selected.size?'选择问题后查看调用次数。':`已选 ${selected.size} 题，共 ${n} 个回答。含评分最多调用 ${n*5} 次。`;}
$('#case-search').oninput=e=>{query=e.target.value;rows();};$('#case-group').onchange=e=>{group=e.target.value;rows();};$('#select-all').onclick=()=>{filtered().forEach(c=>selected.add(c.id));rows();};$('#select-none').onclick=()=>{selected.clear();rows();};$('#versions').onchange=counts;
$('#start').onclick=action(async()=>{if(!selected.size)throw Error('请先选择评测问题');if(!$('#consent').checked)throw Error('请先确认云端调用');const d=await api('start',{confirm_cloud:true,case_ids:[...selected],variants:$('#versions').value.split(','),experiment:$('#experiment').value,web_enabled:$('#eval-web').checked});await loadRun(d.id);});document.querySelectorAll('[data-run]').forEach(b=>b.onclick=action(()=>loadRun(b.dataset.run)));rows();
}
let consoleScroll=0;
function consoleDetail(html){
 const detail=$('#detail');
 if(!detail.open)consoleScroll=scrollY;
 $('#detail-body').innerHTML=html;
 $('#root').hidden=true;
 if(!detail.open)detail.show();
 window.scrollTo(0,0);
}
function leaveDetail(){
 if(!$('#detail').open)return;
 $('#detail').close();$('#root').hidden=false;window.scrollTo(0,consoleScroll);
}
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&$('#detail').open)leaveDetail();});
function caseDetail(id){editCase(id);}
function variants(){
const v=state.variants.A;
$('#panel').innerHTML=`<div class="two-column"><section class="variant-pane"><div class="variant-label">自定义提示词</div>${field('提示词正文','A-prompt',v.prompt,'textarea')}</section><section class="variant-pane"><div class="variant-label">学术回答 Skill</div>${field('Skill名称','A-skill-name',v.skill.name)}${field('技能指令','A-instructions',v.skill.instructions,'textarea')}</section></div><section class="rule-block"><h3>两组共用参数</h3><div class="mini-grid">${field('每次检索的片段数（1–6）','A-top',v.skill.top_k)}${field('工具调用上限（1–3 次）','A-tools',v.skill.max_tool_calls)}</div></section><button id="save-variants" class="black-button">保存实验配置</button>`;
$('#save-variants').onclick=action(async()=>{const v={name:'有无实验公共配置',prompt:$('#A-prompt').value,skill:{name:$('#A-skill-name').value,instructions:$('#A-instructions').value,top_k:Number($('#A-top').value),max_tool_calls:Number($('#A-tools').value)}};state.variants=await api('variants',{A:v,B:structuredClone(v)});toast('实验配置已保存');});
}

async function loadRun(id,poll=false){clearTimeout(timer);run=await api('run?id='+encodeURIComponent(id));if(!poll){tab='results';view='console';render();}else if(view==='console'&&tab==='results')results();if(['queued','running','cancelling'].includes(run.status))timer=setTimeout(()=>loadRun(id,true).catch(e=>toast(e.message)),2500);else state=await api('state');}
const mean=a=>a.length?a.reduce((x,y)=>x+y,0)/a.length:null, fmt=n=>n==null?'—':n.toFixed(1);
function results(){
if(!run){$('#panel').innerHTML=`<div class="empty-state"><h2>评测批次</h2><p>${state.runs.length?'选择批次查看评分和回答。':'暂无结果，请先新建评测。'}</p></div><div class="run-list">${state.runs.map(j=>`<button class="run-link" data-run="${j.id}">${esc(experimentLabel(j.experiment))} / ${esc(shortDate(j.created_at))} / ${esc(jobStatus(j.status))} / ${j.done}/${j.total}</button>`).join('')}</div>`;document.querySelectorAll('[data-run]').forEach(b=>b.onclick=action(()=>loadRun(b.dataset.run)));return;}
const rows=run.rows,scored=rows.filter(r=>r.status==='scored'),valid=k=>scored.filter(r=>r.variant===k),families=[...new Set(run.cases.map(c=>c.family))],macro=mean(families.map(f=>mean(scored.filter(r=>r.family===f).map(r=>r.evaluation.total))).filter(v=>v!=null));
const pairs=run.cases.map(c=>['A','B'].map(k=>scored.find(r=>r.case_id===c.id&&r.variant===k))).filter(p=>p.every(Boolean));let wins=0,ties=0,loss=0;for(const [a,b]of pairs){const av=a.evaluation.critical_failure?-1:a.evaluation.total,bv=b.evaluation.critical_failure?-1:b.evaluation.total;bv>av?wins++:bv===av?ties++:loss++;}
$('#panel').innerHTML=`<button class="outline-button" id="all-results">← 全部批次</button><div class="result-head"><span class="eyebrow">${esc(run.id.slice(0,8))} / ${esc(experimentLabel(run.experiment))} / ${esc(run.experiment_kind||'旧版配置对比')} / ${esc(jobStatus(run.status))}</span><button id="refresh-run" class="table-link">刷新</button><button id="export" class="outline-button">导出快照 ↓</button>${['queued','running','cancelling'].includes(run.status)?'<button id="cancel" class="outline-button">取消后续调用</button>':''}</div>${metrics([['分组宏平均',fmt(macro),`覆盖 ${new Set(scored.map(r=>r.family)).size}/${families.length} 分组 · ${run.cases.length}题`],['成功评分',`${scored.length} / ${run.total}`,`已尝试 ${rows.length} · 未评分 ${rows.length-scored.length}`],['通过 / 已尝试',`${scored.filter(r=>r.evaluation.passed).length} / ${rows.length}`,'通过数 / 已尝试数'],['严重失败',String(scored.filter(r=>r.evaluation.critical_failure).length),'']])}<div class="run-progress">${run.done}/${run.total} · ${esc(run.current||run.error||'')}<div class="track"><span style="width:${run.total?run.done/run.total*100:0}%"></span></div></div>${run.same_model_warning?'<p class="warning">Agent 与裁判使用同模型，可能存在同源偏差。</p>':''}<div class="legend"><span><i></i>A / ${esc(run.labels?.A||'旧版基线')}</span><span><i class="b"></i>B / ${esc(run.labels?.B||'旧版实验')}</span></div><div class="charts"><section><h2>六维质量剖面</h2>${Object.keys(names).map(k=>`<div class="bar-row"><span>${names[k]}</span><div class="paired-bar">${['A','B'].map(v=>`<div class="${v==='B'?'b':''}" style="width:${(mean(valid(v).map(r=>r.evaluation.dimensions[k].score))||0)/maxima[k]*100}%"></div>`).join('')}</div><span>${fmt(mean(valid('A').map(r=>r.evaluation.dimensions[k].score)))} / ${fmt(mean(valid('B').map(r=>r.evaluation.dimensions[k].score)))}</span></div>`).join('')}</section><section><h2>分数分布</h2>${scored.length?`<div class="histogram">${[0,20,40,60,80].map(lo=>`<div class="hist-column">${['A','B'].map(k=>{const n=valid(k).filter(r=>r.evaluation.total>=lo&&(lo===80||r.evaluation.total<lo+20)).length;return `<i class="${k==='B'?'b':''}" style="height:${n/Math.max(1,scored.length)*100}%" title="${k}: ${n}"></i>`;}).join('')}<span>${lo}–${lo===80?100:lo+19}</span></div>`).join('')}</div>`:'<div class="empty-chart">等待评分</div>'}</section></div><p class="audit-summary">完整配对 ${pairs.length} 题：B 胜 ${wins} / 平 ${ties} / A 胜 ${loss}。仅比较两版本均已评分的同题；严重失败劣于非严重失败。</p><div class="heatmap-label"><span>用例矩阵 · 每格一题 · 深色已评分 / 斜线有失败 / 白色未测</span><span>点击查看</span></div><div class="matrix">${state.suite.cases.map(c=>{const rr=rows.filter(r=>r.case_id===c.id);return `<button class="cell ${rr.some(r=>r.status!=='scored')?'cell-error':rr.length?'cell-scored':''}" data-heat="${c.id}" title="${esc(c.question)}">${c.id.split('-').pop()}</button>`;}).join('')}</div><div class="table-wrap"><table class="result-table"><thead><tr><th>问题</th><th>版本</th><th>模型评分</th><th>余弦相似度</th><th>规则匹配</th><th>状态</th><th>人工</th><th></th></tr></thead><tbody>${rows.map(r=>`<tr><td class="question-cell"><div class="case-id">${r.case_id}</div>${esc(r.question)}</td><td>${r.variant}</td><td class="result-score">${scoreText(signalValues(r)[1])}</td><td>${signalValues(r)[0]?.toFixed(3)??'—'}</td><td>${signalValues(r)[2]??(r.evaluation?.signals?'不适用':'—')}</td><td>${esc(jobStatus(r.status))} ${r.evaluation?.critical_failure?' / 严重失败':''}</td><td>${r.human?.score??'待评'}</td><td><button class="table-link" data-row="${r.id}">详情 / 评审 ↗</button></td></tr>`).join('')}</tbody></table></div><details class="rule-block"><summary>评分准则与运行快照</summary><pre class="judge-text">${esc(state.rubric)}\n${esc(JSON.stringify({model:run.model_config,labels:run.labels,variants:run.variants,search:run.search_config,tools:run.tool_schema,suite_hash:run.suite_hash,judge_hash:run.judge_prompt_hash},null,2))}</pre></details>`;
$('#all-results').onclick=()=>{clearTimeout(timer);run=null;results();};$('#refresh-run').onclick=action(()=>loadRun(run.id));if($('#cancel'))$('#cancel').onclick=action(async()=>{await api('cancel',{id:run.id});await loadRun(run.id);});$('#export').onclick=()=>{const u=URL.createObjectURL(new Blob([JSON.stringify(run,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=u;a.download='eval-'+run.id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);};document.querySelectorAll('[data-row]').forEach(b=>b.onclick=()=>rowDetail(b.dataset.row));document.querySelectorAll('[data-heat]').forEach(b=>b.onclick=()=>{const r=rows.find(r=>r.case_id===b.dataset.heat);r?rowDetail(r.id):caseDetail(b.dataset.heat);});
}
function rowDetail(id){reviewRow(run,id);}
function settings(){
$('#panel').innerHTML=`<div class="model-grid">${['agent','weekly','judge'].map(role=>{const c=state.config[role];return `<section class="model-panel"><h2>${role==='agent'?'科研问答':role==='weekly'?'周报生成':'回答评分'}</h2><div class="model-state">${c.key_configured?'已配置':'待配置'}</div>${field('服务地址（Base URL）',role+'-url',c.base_url)}${field('模型 ID',role+'-model',c.model)}${field('API Key（留空保留，换地址需重填）',role+'-key','','password')}<label class="checkbox-line"><input type="checkbox" id="${role}-clear">清除已保存的 Key</label><button class="outline-button" data-test="${role}">检查连接与模型</button><div id="${role}-connection" class="connection-result"></div></section>`;}).join('')}</div><button id="save-models" class="black-button">保存连接</button><details class="rule-block"><summary>评分标准</summary><div class="judge-text">${esc(state.rubric)}</div></details>`;
$('#panel').insertAdjacentHTML('beforeend',searchSettings());bindSearchSettings();installHostSetup();if(consoleAccess.host)installUsageLink();
$('#save-models').onclick=action(async()=>{const b={};for(const r of ['agent','weekly','judge'])b[r]={base_url:$('#'+r+'-url').value.trim(),model:$('#'+r+'-model').value.trim(),api_key:$('#'+r+'-key').value,clear_key:$('#'+r+'-clear').checked};state.config=await api('config',b);settings();toast('配置已保存，密钥输入已清空');});document.querySelectorAll('[data-test]').forEach(b=>b.onclick=action(async()=>{const r=b.dataset.test;$('#'+r+'-connection').textContent='正在验证…';try{const d=await api('models',{role:r});$('#'+r+'-connection').textContent=(d.selected_available?'当前模型可用':'请从模型列表中核对当前 model ID')+'\n'+d.models.join('\n');}catch(e){$('#'+r+'-connection').textContent=e.message;}}));}
(async()=>{try{state=emptyWorkbench();await refreshConsoleAccess();await loadWorkspaceUser();view=location.hash.startsWith('#console')||location.hash==='#mockreports'?'console':location.hash==='#meeting'?'meeting':'chat';if(view==='chat'){workspace=location.hash==='#weekly'?'weekly':'research';}if(location.hash==='#mockreports')tab='mockreports';else if(pageInfo[location.hash.slice(9)])tab=location.hash.slice(9);render();const active=state.runs.find(r=>['queued','running','cancelling'].includes(r.status));if(active&&view==='console'&&tab==='results'&&!consoleDeepLink())await loadRun(active.id);}catch(e){$('#root').innerHTML=`<p class="error-note">请检查本地服务连接：${esc(e.message)}。请运行 npm start。</p>`;}})();
function searchSettings(){const c=state.search_config||{};return `<section class="rule-block"><h2>联网搜索与网页读取</h2><div class="two-column"><section><div class="model-state" id="search-auth-state">${c.key_configured?'使用科研问答的 DeepSeek 配置':'请在科研问答中配置 DeepSeek 的服务地址和 API Key'}</div>${field('最多返回结果数（1—8）','search-limit',c.max_results||5)}${field('限制搜索域名（一行一个，可留空）','search-domains',(c.include_domains||[]).join('\n'),'textarea')}<button id="save-search" class="black-button">保存搜索选项</button><p class="fine">搜索与读取按服务商标准计费，使用官方 DeepSeek 连接。</p></section><section>${field('搜索词（含域名限制，最多 128 字符）','search-query','开放数据 科研复现')}<label class="checkbox-line"><input id="search-consent" type="checkbox">确认向DeepSeek发送查询，并授权搜索与按需读取可能产生的费用</label><button id="test-search" class="outline-button">测试搜索</button><div id="search-output" class="connection-result"></div></section></div></section>`;}
function bindSearchSettings(){
$('#save-search').onclick=action(async()=>{state.search_config=await api('search/config',{max_results:Number($('#search-limit').value),include_domains:$('#search-domains').value.split('\n').map(x=>x.trim()).filter(Boolean)});settings();toast('搜索选项已保存；无需额外Key');});
$('#test-search').onclick=action(async()=>{if(!$('#search-consent').checked)throw Error('请确认搜索与网页读取授权');$('#test-search').disabled=true;$('#search-output').textContent='正在调用 DeepSeek 搜索…';try{const d=await api('search/test',{query:$('#search-query').value,confirm_cloud:true});$('#search-output').innerHTML=d.results.length?d.results.map(x=>`<div class="web-test-item"><a href="${esc(safeLink(x.url))}" rel="noreferrer">${esc(x.title)} ↗</a><div class="fine">${esc(x.chunk_id)} / 搜索摘要 / ${esc(x.published_date||'未提供发布日期')}</div><p>${esc(x.text)}</p><button class="table-link" data-web-fetch="${esc(x.chunk_id)}">读取正文（DeepSeek Fetch）</button><div class="web-fulltext"></div></div>`).join(''):'本次检索返回 0 条结果，试试调整关键词。';document.querySelectorAll('[data-web-fetch]').forEach(btn=>btn.onclick=action(async()=>{if(!$('#search-consent').checked)throw Error('请先确认读取授权');btn.disabled=true;const box=btn.nextElementSibling;box.textContent='正在读取…';try{const d=await api('search/fetch',{chunk_id:btn.dataset.webFetch,confirm_cloud:true});box.innerHTML=`<p class="fine">已读取正文 · ${d.content_chars}字符 · ${d.content_truncated?'仅保留前12000字符':'未截断'} · ${esc(d.fetched_at)}</p><details><summary>查看来源正文</summary><div class="detail-answer">${esc(d.text)}</div></details>`;}catch(e){box.textContent=e.message;}finally{btn.disabled=false;}}));}catch(e){$('#search-output').textContent=e.message;}finally{$('#test-search').disabled=false;}});
}

function ragPage(){
const initial=state.rag_suite.find(c=>c.question===ragResult?.query)||(!ragResult?state.rag_suite[0]:null);
$('#panel').innerHTML=`<div class="rag-workspace"><div class="rag-suite-bar"><label class="field"><span>检索用例 · ${state.rag_suite.length} 题</span><select id="rag-seed"><option value="">自定义问题</option>${state.rag_suite.map(c=>`<option value="${esc(c.id)}" ${c.id===initial?.id?'selected':''}>${esc(c.id+' · '+c.question)}</option>`).join('')}</select></label><div class="rag-actions"><button id="rag-batch" class="outline-button">运行全部</button><button id="rag-stop" class="quiet-button" disabled>停止</button></div></div>
<form id="rag-form">${field('检索问题','rag-query',ragResult?.query||initial?.question||'','textarea')}<div class="rag-params"><label class="field"><span>检索方式</span><select id="rag-mode"><option value="hybrid">混合检索 · RRF</option><option value="dense">仅向量</option><option value="lexical">仅关键词</option></select></label><label class="field"><span>Top K</span><input id="rag-k" type="number" min="1" max="20" required value="${Number(ragResult?.top_k)||5}"></label></div><details id="rag-gold"><summary>检索标注 <span id="rag-scope"></span></summary><p id="rag-label-reason" class="fine"></p><div class="mini-grid">${field('期望论文 ID','rag-expected',(ragResult?.expected_papers||initial?.expected_papers||[]).join(','))}${field('期望片段 ID','rag-chunks',(ragResult?.expected_chunks||initial?.expected_chunks||[]).join(','))}</div></details><div class="rag-actions"><button id="rag-search" class="black-button">本地检索</button><button type="button" id="rag-compare" class="outline-button">比较三种检索</button><button type="button" id="rag-export" class="quiet-button">导出结果 ↓</button></div></form><div id="rag-output"></div><section id="rag-batch-output"></section></div>`;
const readList=id=>$(id).value.split(/[,，\s]+/).filter(Boolean);
const data=()=>({case_id:$('#rag-seed').value,query:$('#rag-query').value,top_k:Number($('#rag-k').value),mode:$('#rag-mode').value,expected_papers:readList('#rag-expected'),expected_chunks:readList('#rag-chunks')});
const showScope=()=>{const c=state.rag_suite.find(x=>x.id===$('#rag-seed').value),d=data(),equal=k=>JSON.stringify([...(c?.[k]||[])].sort())===JSON.stringify([...d[k]].sort());const unchanged=c&&equal('expected_papers')&&equal('expected_chunks');const scope=unchanged&&c.scope?c.scope:d.expected_papers.length||d.expected_chunks.length?'evidence':'unlabelled';$('#rag-scope').textContent=ragLevelName(scope);$('#rag-label-reason').textContent=unchanged?(c.reason||''):'';};
$('#rag-mode').value=ragResult?.mode||'hybrid';$('#rag-query').oninput=()=>{if($('#rag-seed').value){$('#rag-seed').value='';$('#rag-expected').value='';$('#rag-chunks').value='';}showScope();};$('#rag-expected').oninput=$('#rag-chunks').oninput=showScope;showScope();
$('#rag-form').onsubmit=async e=>{e.preventDefault();$('#rag-search').disabled=true;try{ragResult=await api('rag/test',data());showRag([ragResult]);}catch(e){toast(e.message);}finally{$('#rag-search').disabled=false;}};
$('#rag-compare').onclick=action(async()=>{const d=data();$('#rag-compare').disabled=true;try{const rs=[];for(const mode of ['hybrid','dense','lexical'])rs.push(await api('rag/test',{...d,mode}));ragResult=rs[0];showRag(rs);}finally{$('#rag-compare').disabled=false;}});
$('#rag-seed').onchange=e=>{const c=state.rag_suite.find(x=>x.id===e.target.value);$('#rag-query').value=c?.question||'';$('#rag-expected').value=(c?.expected_papers||[]).join(',');$('#rag-chunks').value=(c?.expected_chunks||[]).join(',');showScope();};
$('#rag-export').onclick=()=>{if(!ragResult&&!ragBatch.id)return toast('请先运行检索');const u=URL.createObjectURL(new Blob([JSON.stringify({single:ragResult,batch:ragBatch,manifest:state.manifest},null,2)],{type:'application/json'})),a=document.createElement('a');a.href=u;a.download='rag-local-test.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);};
const host=$('#rag-batch-output');$('#rag-stop').onclick=action(async()=>{await api('rag/stop',{});toast('正在停止检索');});$('#rag-batch').onclick=action(async()=>{const d=data();await api('rag/batch',{mode:d.mode,top_k:d.top_k});await refreshRagBatch(host);});
if(ragResult)showRag([ragResult]);refreshRagBatch(host);
}
function showRag(rs){if(!$('#rag-output'))return;const pct=x=>x==null?'—':(x*100).toFixed(1)+'%';$('#rag-output').innerHTML=rs.map(r=>`<section class="rule-block"><h2>${esc(r.mode)} / Top ${r.top_k}</h2>${metrics([['精准率 Precision@'+r.top_k,pct(r.metrics.precision_at_k)],['召回率 Recall@'+r.top_k,pct(r.metrics.recall_at_k)],['MRR@'+r.top_k,fmt(r.metrics.mrr_at_k)],['检索耗时',r.latency_ms+' ms']])}<p class="fine">${esc(ragLevelName(r.metrics.label_level))}</p>${r.results.map(h=>`<article class="rag-hit"><div class="rag-rank">${h.rank.toString().padStart(2,'0')}</div><div><div class="case-id">${esc(h.chunk_id)} / ${esc(h.paper_id)} / p.${h.page_start}—${h.page_end}</div><p class="fine">向量余弦 ${h.cosine.toFixed(4)} · BM25 ${h.lexical_score.toFixed(4)} · RRF ${h.rrf_score.toFixed(5)}</p><div class="rag-score-track"><span style="width:${Math.max(0,Math.min(1,h.cosine))*100}%"></span></div><details><summary>${esc(h.text.slice(0,100))}…</summary><div class="detail-answer">${esc(h.text)}</div></details><p class="fine">切块原因 ${esc(h.boundary_reason||h.split_reason||'见语料manifest')} · 文本 ${h.text.length} 字符</p>${citations([h])}<button class="table-link rag-copy-id" data-id="${esc(h.chunk_id)}">加入期望片段</button></div></article>`).join('')}</section>`).join('');document.querySelectorAll('.rag-copy-id').forEach(b=>b.onclick=()=>{const values=new Set($('#rag-chunks').value.split(/[,，\s]+/).filter(Boolean));values.add(b.dataset.id);$('#rag-chunks').value=[...values].join(',');$('#rag-chunks').dispatchEvent(new Event('input'));toast('已加入候选，请核对原文');});}
async function promptsPage(){
$('#panel').innerHTML='<p class="fine">正在加载提示词…</p>';
try{const p=await api('prompts');if(view!=='console'||tab!=='prompts')return;
const layers=[
 ['学术回答','根据问题类型组织回答，引用项目资料和论文。',state.variants.A.skill.instructions,'brain'],
 ['学术 RAG 制作','导入组内资料、建库、核对出处与授权。',p.rag_skill,'books'],
 ['论文概述','按目标、方法、结果与局限提取带位置的证据。',p.workflow_prompts.paper,'book'],
 ['周报成稿','从本周材料生成六节周报。',p.weekly_skill,'pen'],
 ['周报审核','核对历史问题和组会任务，复审时保留修改稿。',p.weekly_review_skill,'calendar'],
 ['组会 · 记录整理','提炼议题、决定与分工，链接到原发言。',p.workflow_prompts.meeting,'people'],
 ['周报侧栏','整理阅读进度与上周遗留，生成可选段落。',p.workflow_prompts.sidebar,'chat']
];
const layer=([label,desc,content,img])=>`<details class="prompt-layer"><summary><span class="module-glyph">${icon(img)}</span><span><strong>${label}</strong><small>${desc}</small></span>${icon('down',16)}</summary><pre class="judge-text">${esc(content)}</pre></details>`;
$('#panel').innerHTML=`<div class="prompt-actions"><h2>内置技能与工作流</h2><button id="edit-senior" class="outline-button">编辑学术回答</button><button id="export-prompts" class="outline-button">导出提示词</button></div>
 <div class="skill-layers">${layers.map(layer).join('')}</div>
 <h2 class="prompt-subhead">系统与评测</h2>
 <div class="skill-layers">${[
 ['系统指令','数据来源、身份与权限',p.system,'console'],['工具与输出协议','工具调用和引用格式',p.protocol,'grid'],
 ['自定义提示词','当前科研对话的表达偏好',state.variants.A.prompt,'spark'],['评分标准','独立评估回答质量',p.judge,'chart']
 ].map(layer).join('')}</div>
 <details id="injection-boundaries" class="rule-block"><summary>消息顺序与工具权限</summary><ul>
 <li>${esc(p.assembly_order.join(' → '))}</li>
 <li>文献、用户偏好和历史消息只作为输入。工具按本轮权限调用，文献任务进度从 SQLite 读取。</li>
 <li>Skill 文件：${esc(p.skill_path)} · 版本：${esc(p.skill_sha256.slice(0,12))}</li></ul></details>
 <section class="rule-block"><h3>对话指令预览</h3><label class="field"><span>选择配置</span><select id="prompt-preview-mode"><option value="chat_default">默认 · 提示词与 Skill 均开启</option><option value="skill_off">关闭 Skill</option><option value="prompt_off">关闭自定义提示词</option></select></label><details open><summary>查看消息内容</summary><pre id="prompt-preview" class="judge-text">${esc(p.effective_examples.chat_default)}</pre></details></section>
 <details class="rule-block"><summary>联网工具定义</summary><pre class="judge-text">${esc(JSON.stringify(p.tools,null,2))}</pre></details>`;
$('#prompt-preview-mode').onchange=e=>{$('#prompt-preview').textContent=p.effective_examples[e.target.value];};$('#edit-senior').onclick=()=>goModule('variants');$('#export-prompts').onclick=()=>{const u=URL.createObjectURL(new Blob([JSON.stringify({...p,current_custom:state.variants.A.prompt,current_skill:state.variants.A.skill},null,2)],{type:'application/json'})),a=document.createElement('a');a.href=u;a.download='research-senior-prompts.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);};
}catch(e){if($('#panel')&&tab==='prompts')$('#panel').innerHTML=`<p class="error-note">提示词读取失败：${esc(e.message)}</p>`;}}

async function mockReportsPage(){
$('#panel').innerHTML='<p class="fine">正在读取周报…</p>';
try{const [original]=await Promise.all([api('mock-research'),import('/mock-research-data.js')]);const data=window.weeklyCaseView(original);if(tab!=='mockreports'||view!=='console')return;const labels=['这一周，想弄清什么','做了哪些准备','条件、结果与限制','我的理解','还卡在哪里','想和老师讨论','下一步'];
$('#panel').innerHTML=`<section class="journal-overview"><div class="journal-person"><span class="person-initial">学</span><div><strong>学生甲</strong><span>研究生</span></div></div><div class="journal-project"><span class="small-label">研究主题</span><h2>研究问题与证据整理</h2><p>导师 / 导师甲 <span>·</span> 2026.09.28 — 11.08</p></div><button id="export-mock" class="outline-button">导出六期记录 ↓</button></section><div class="journal-layout"><aside class="journal-index"><div class="section-kicker">周报时间线 <span>01 — 06</span></div><nav aria-label="周报时间线">${data.weeks.map((w,i)=>`<button data-journal-week="${i}" class="week-index-link ${i===data.weeks.length-1?'selected':''}" aria-expanded="${i===data.weeks.length-1}"><span class="week-number">${String(i+1).padStart(2,'0')}</span><span><small>${w.start.slice(5).replace('-','.')} — ${w.end.slice(5).replace('-','.')}</small><strong>${esc(w.title)}</strong></span><span class="week-arrow">↗</span></button>`).join('')}</nav><div class="journal-note"><span class="small-label">协作记录</span><p>周报、导师批复与学生回应<br>按周关联，呈现研究推进的脉络。</p><a class="table-link" href="/#weekly">进入协作流程 ↗</a></div></aside><div class="journal-reading"><section id="mock-weeks">${data.weeks.map((w,i)=>`<details class="mock-week journal-entry" ${i===data.weeks.length-1?'open':''} data-week="${i}"><summary><span class="entry-meta">${esc(w.id)} <span>/</span> ${esc(w.start)} — ${esc(w.end)} <span>/</span> 周报</span><span class="entry-title">${esc(w.title)}</span><span class="entry-toggle" aria-hidden="true">＋</span></summary><div class="entry-body"><div class="entry-byline"><span>学生甲 / 研究生</span><span>报告 · 批复 · 回应</span></div>${labels.map((l,index)=>`<section class="entry-section"><div class="entry-section-label"><span>${String(index+1).padStart(2,'0')}</span><h3>${l}</h3></div><p class="mock-paragraph">${esc(w.fields[index])}</p></section>`).join('')}<div class="mock-feedback"><div class="feedback-byline"><span class="person-initial small">导</span><div><h3>导师甲</h3><small>导师反馈</small></div><span class="small-label"></span></div><p>${esc(w.mentor_feedback)}</p><div class="student-followup"><span class="small-label">学生甲的回应</span><p>${esc(w.student_response)}</p></div></div><details class="entry-evidence"><summary>来源与成果 <span>↗</span></summary><p>阅读关联：${esc(w.reference_ids.join(' / '))}<br>本周产出：${esc(w.artifacts.join(' / '))}</p></details><div class="entry-end"><span>${esc(w.id)}</span>${i<data.weeks.length-1?`<button class="table-link" data-next-week="${i+1}">下一周 ↗</button>`:'<span>已到最后一期</span>'}</div></div></details>`).join('')}</section></div></div><details class="rule-block journal-background"><summary>研究侧面画像与阅读依据 <span>展开查看 ↗</span></summary><div class="two-column"><section><h3>从已有材料看</h3><p class="fine">${esc(data.profile.inference)}</p><p class="fine">用户提供：${esc(data.profile.user_confirmed.map(x=>x.claim).join('；'))}</p></section><section><h3>后续补充</h3><p class="fine">待补充：项目分工、数据范围与当前进度。</p></section></div>${data.references.map(r=>`<div class="reading-reference"><a href="${esc(safeLink(r.url))}" rel="noreferrer">${esc(r.id+' / '+r.title)} ↗</a><p class="fine">${esc(r.read_level)} · ${esc(r.takeaway)}</p></div>`).join('')}</details>`;
const testLinks=document.createElement('div');testLinks.className='row-actions';testLinks.innerHTML='<a class="outline-button" href="/?test_workspace=1#weekly" >体验周报制作</a><a class="outline-button" href="/?test_workspace=1#meeting" >体验组会记录</a>';$('#panel').prepend(testLinks);
function selectWeek(index,scroll=true){const entries=[...document.querySelectorAll('.mock-week')];entries.forEach((entry,i)=>entry.open=i===index);syncSelection();if(scroll)entries[index].scrollIntoView({behavior:'smooth',block:'start'});}
function syncSelection(){document.querySelectorAll('[data-journal-week]').forEach(btn=>{const open=document.querySelector(`[data-week="${btn.dataset.journalWeek}"]`)?.open;btn.classList.toggle('selected',!!open);btn.setAttribute('aria-expanded',String(!!open));});}
const weekNav=document.querySelector('.journal-index nav'),chosen=document.querySelector('.week-index-link.selected');if(window.innerWidth<=650&&chosen)weekNav.scrollLeft=chosen.offsetLeft-weekNav.offsetLeft;
document.querySelectorAll('[data-journal-week]').forEach(btn=>btn.onclick=()=>selectWeek(Number(btn.dataset.journalWeek)));document.querySelectorAll('[data-next-week]').forEach(btn=>btn.onclick=()=>selectWeek(Number(btn.dataset.nextWeek)));document.querySelectorAll('.mock-week').forEach(entry=>{entry.querySelector('summary').onclick=e=>{e.preventDefault();selectWeek(Number(entry.dataset.week),false);};});
$('#export-mock').onclick=()=>{const u=URL.createObjectURL(new Blob([JSON.stringify(original,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=u;a.download='学生甲-六期周报与反馈.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);};
}catch(e){if(tab==='mockreports')$('#panel').innerHTML=`<p class="error-note">${esc(e.message)}</p>`;}}

window.addEventListener('hashchange',()=>{if(!state)return;const hash=location.hash;if(hash==='#mockreports'){view='console';tab='mockreports';}else if(hash.startsWith('#console')){view='console';const target=hash.slice(9);tab=pageInfo[target]?target:'overview';}else if(['','#home','#demo','#research','#weekly','#chat'].includes(hash)){workspace=hash==='#weekly'?'weekly':'research';view='chat';}else if(hash==='#meeting'){view='meeting';}else return;render();});
async function weeklyProfilePage(){
 $('#panel').innerHTML='<p class="fine">正在载入课题组画像…</p>';
 try{const p=await api('weekly/profile');if(tab!=='weeklyprofile')return;
 const labels={group_id:'课题组标识 · 迁移新组时使用新标识',name:'课题组名称',discipline:'学科背景',reviewer_role:'审核者能力与视角',focus:'研究方向 · 每行一项',evidence_criteria:'证据核对标准 · 每行一项',tone:'交流语气'};
 $('#panel').innerHTML=`<form id="weekly-profile-form"><div class="two-column">${Object.entries(labels).map(([k,l])=>field(l,'profile-'+k,Array.isArray(p[k])?p[k].join('\n'):p[k],['focus','evidence_criteria','reviewer_role','tone'].includes(k)?'textarea':'input')).join('')}</div><button class="black-button">保存课题组画像</button></form><details class="rule-block"><summary>查看周报审核指令</summary><pre id="review-skill-text" class="judge-text"></pre></details>`;
 const prompts=await api('prompts');if($('#review-skill-text'))$('#review-skill-text').textContent=prompts.weekly_review_skill;
 $('#weekly-profile-form').onsubmit=async e=>{e.preventDefault();try{const body={...p};for(const k of Object.keys(labels)){const value=$('#profile-'+k).value.trim();body[k]=Array.isArray(p[k])?value.split('\n').map(x=>x.trim()).filter(Boolean):value;}await api('weekly/profile',body);toast('课题组画像已保存');}catch(e){toast(e.message);}};
 }catch(e){if(tab==='weeklyprofile')$('#panel').innerHTML=`<p class="fine">${esc(e.message)}</p>`;}
}
