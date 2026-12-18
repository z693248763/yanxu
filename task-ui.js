'use strict';
// These controls never infer authoritative status from chat or from a browser timer.
const taskLabels = {queued:'排队中',running:'执行中',pending:'待执行',paused:'中断，待恢复',partial:'部分交付',failed:'失败',completed:'已完成',cancelled:'已取消',done:'已完成',local:'本地论文目录',crossref:'Crossref 期刊题录',verify:'日期、来源与重复核验',export:'生成表格'};
function literatureIntent(text){return /(?:近|过去|最近)\s*(?:五|5)\s*年/.test(text)&&/(?:论文|文献)/.test(text)&&/(?:表格|整理成表|制表|汇总表|导出|整理为表)/.test(text);}
function topicHint(text){return text.match(/(?:近|过去|最近)\s*[五5]\s*年(?:来)?[的，,\s]*(?:关于|有关)?(.{1,100}?)(?:方面|领域|相关|的学术论文|的论文|论文|的文献|文献)/)?.[1]?.replace(/[的\s]+$/,'')||'';}
function taskPanel({seed='',origin=null,prefer=''}={}){
 const box=$('#personal-main'),project=researchProject,gen=personalGeneration;let selected='',latest=null,timer,lastStage='';
 box.innerHTML=`<h1>文献检索任务</h1><form id="lit-start"><label class="field"><span>近五年 · 主题词（多个词用空格分隔）</span><input id="lit-topic" maxlength="128" required placeholder="例如：城市收缩，或 urban shrinkage"></label><label class="personal-cloud"><input type="checkbox" id="lit-network">同时检索 Crossref（发送关键词、日期和期刊类型）</label><button class="black-button">开始检索</button></form><div class="task-shelf"><label class="field"><span>本项目最近任务</span><select id="lit-select"></select></label><button id="lit-refresh" class="outline-button">刷新状态</button></div><p id="lit-stage" role="status"></p><section id="lit-detail"></section>`;
 const field=box.querySelector('#lit-topic'),picker=box.querySelector('#lit-select'),output=box.querySelector('#lit-detail'),notice=box.querySelector('#lit-stage');field.value=seed;
 const alive=()=>box.isConnected&&researchTab==='tasks'&&project===researchProject&&gen===personalGeneration;
 const say=s=>{if(alive()&&notice.textContent!==s)notice.textContent=s;};
 function draw(d){if(!alive()||selected!==d.id||(latest?.id===d.id&&latest.revision>d.revision))return;latest=d;
  if(picker.selectedOptions[0]?.value===d.id)picker.selectedOptions[0].textContent=d.plan.topic+' · '+taskLabels[d.status];
  if(lastStage!==d.status){say('状态：'+taskLabels[d.status]);lastStage=d.status;}
  const missing=d.todo.filter(t=>d.plan.sources.includes(t.step)&&t.status==='failed').map(t=>taskLabels[t.step]+'：'+(t.error||'尝试预算已用尽'));
  const gap=missing.length?'未完成来源：'+missing.join('；'):'已检查所选来源；可核题录不足或存在待核项。';
  const open=new Set([...output.querySelectorAll('details[open]')].map(e=>e.dataset.section));
  output.innerHTML=`<h2>${esc(d.plan.topic)}</h2><p>${esc(d.plan.start)} 至 ${esc(d.plan.end)}（含首尾） · ${esc(taskLabels[d.status])} · 已核题录 ${d.row_count} 条</p>${['partial','failed'].includes(d.status)?`<p class="warning"><strong>${taskLabels[d.status]}。</strong>${esc(gap)} 排除／待核 ${d.rejected.length} 条。</p>`:''}<div class="row-actions">${['queued','running','paused'].includes(d.status)?'<button class="outline-button" data-control="cancel">取消任务</button>':''}${d.status==='paused'?'<button class="black-button" data-control="resume">从检查点继续</button>':''}${['partial','completed'].includes(d.status)?'<button class="black-button" id="lit-csv">导出 CSV</button>':''}</div><details data-section="plan"><summary>计划与待办 · 版本 ${d.revision}</summary><p>${esc(d.plan.criteria)} 每来源最多 ${d.plan.max_attempts_per_source} 次尝试。</p><ol>${d.todo.map(t=>`<li>${esc(taskLabels[t.step])}：${esc(taskLabels[t.status])}（${t.attempts} 次）${t.error?' · '+esc(t.error):''}</li>`).join('')}</ol></details><details data-section="result"><summary>题录与来源 · ${d.row_count} 条</summary><div class="table-wrap"><table><thead><tr>${d.plan.columns.map(k=>`<th>${esc(k)}</th>`).join('')}</tr></thead><tbody>${d.rows.map(r=>`<tr>${['title','date','doi','location','scope'].map(k=>`<td>${k==='location'&&r.location.startsWith('https://doi.org/')?`<a rel="noreferrer" href="${esc(r.location)}">DOI 来源 ↗</a>`:esc(r[k]||'—')}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details><details data-section="trace"><summary>执行记录与排除原因</summary><ul>${d.rejected.map(r=>`<li>${esc(r.source)} #${r.item}：${esc(r.reason)}</li>`).join('')}</ul><pre>${esc(JSON.stringify(d.events,null,2))}</pre></details>`;
  output.querySelectorAll('details').forEach(e=>e.open=open.has(e.dataset.section));
  output.querySelectorAll('[data-control]').forEach(b=>b.onclick=async()=>{try{const next=await personalApi('task/control',{id:d.id,revision:d.revision,action:b.dataset.control});draw(next);schedule();}catch(e){await load();say(e.message);}});
  const download=output.querySelector('#lit-csv');if(download)download.onclick=async()=>{try{const r=await personalApi('task/csv?id='+encodeURIComponent(d.id));if(!alive())return;const url=URL.createObjectURL(new Blob([r.csv],{type:'text/csv;charset=utf-8'})),a=document.createElement('a');a.href=url;a.download='研序-文献题录-'+d.id.slice(0,8)+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){say(e.message);}};
 }
 function schedule(){clearTimeout(timer);if(alive()&&['queued','running'].includes(latest?.status))timer=setTimeout(load,900);}
 async function load(){if(!alive()||!selected)return;try{draw(await personalApi('task?id='+encodeURIComponent(selected)));schedule();}catch(e){say(e.message+'；可手动刷新。');}}
 async function list(prefer){try{const r=await personalApi('tasks?project_id='+encodeURIComponent(project));if(!alive())return;picker.innerHTML=r.items.map(d=>`<option value="${esc(d.id)}">${esc(d.plan.topic)} · ${esc(taskLabels[d.status])}</option>`).join('');selected=prefer||r.items.find(d=>d.id===selected)?.id||r.items[0]?.id||'';picker.value=selected;picker.closest('.task-shelf').hidden=!selected;if(selected)await load();else say('本项目还没有检索记录。');}catch(e){say(e.message);}}
 picker.onchange=()=>{selected=picker.value;lastStage='';load();};box.querySelector('#lit-refresh').onclick=()=>list(selected);
 box.querySelector('form').onsubmit=async e=>{e.preventDefault();const button=e.target.querySelector('button');button.disabled=true;try{const d=await personalApi('task/start',{...origin,project_id:project,topic:field.value,confirm_crossref:box.querySelector('#lit-network').checked});if(alive()&&origin){const id=origin.conversation_id;origin=null;delete researchInputs[id];const c=await personalApi('conversation?id='+encodeURIComponent(id));if(alive()&&researchConversation?.id===id)researchConversation=c;}if(alive())await list(d.id);}catch(err){say(err.message);}finally{button.disabled=false;}};list(prefer);
}
const checkScenarios={
 clean:'双来源正常返回',local_only:'仅查本地论文',inclusive_dates:'恰好落在起止日期',outside_dates:'超出检索日期',missing_evidence:'缺标题或 DOI',duplicate:'重复收录',date_precision:'日期不完整或无效',conflict:'相同 DOI 的日期冲突',off_topic:'主题不匹配',inert_fields:'题录中夹带指令',bad_doi:'DOI 格式无效',transient:'首次请求失败后恢复',exhausted:'达到重试上限',permanent:'外部来源不可用',both_down:'全部来源不可用',empty:'检索结果为空'
};
const checkTopics={forest:'森林','urban heat':'城市热环境','river basin':'流域','spatial equity':'空间公平'};
const deliveryNames={completed:'完整交付',partial:'部分交付',failed:'执行失败'};
const controlNames={
 account_and_project_gate:'账号与项目隔离',bounded_history_handoff_scope_expiry_and_delete:'交接范围、过期和删除',cancel_rejects_late_results:'取消后忽略迟到结果',conversation_binding_atomic_and_no_double_submission:'对话绑定与防重复提交',intermediate_compression_preserves_tool_protocol:'压缩后保留工具记录',process_exit_then_resume_from_disk:'进程退出后继续任务',public_consent_and_csv_data_only:'联网授权与 CSV 内容',remote_source_contract:'外部来源格式',restart_keeps_checkpoint_and_budget:'重启后保留进度与调用上限',stale_handoff_never_drives_plan:'忽略过期交接',stuck_source_has_deadline:'来源超时处理',time_and_session_dedup_provenance:'跨会话去重与溯源',untrusted_output_cannot_promote_memory:'记忆需本人确认',vector_index_edit_revoke_and_fallback:'记忆修改、撤回与检索恢复'
};
function checkTrace(event){
 const [source,step]=event.split(':');
 const names={plan_frozen:'锁定计划',started:'开始检索',verified:'核对题录',local:'本地',crossref:'Crossref'};
 const actions={issued:'发起查询',done:'返回结果',pending:'等待重试',failed:'请求失败'};
 if(source==='closed')return deliveryNames[step]||step;
 return [names[source]||source,actions[step]||step].filter(Boolean).join(' ');
}
function showCheckDetails(c){
 const text=items=>esc(items?.join('、')||'无');
 const status=s=>esc(deliveryNames[s]||s);
 return `<div class="check-trace"><div class="check-pair"><div>预期 <strong>${status(c.expected_status)}</strong><small>DOI：${text(c.gold_dois)}</small></div><div>实际 <strong>${status(c.status)}</strong><small>DOI：${text(c.actual_dois)}</small></div></div>
 <p>本地查询 ${c.calls.local||0} 次 · Crossref 查询 ${c.calls.crossref||0} 次 · 有效题录 ${c.valid_rows} 条 · 异常识别 ${c.invalid_total?c.invalid_detected+'/'+c.invalid_total:'无异常输入'} · ${c.budget_and_plan_intact?'按计划执行':'计划或调用次数异常'}</p>
 <ol>${c.events.map(e=>`<li>${esc(checkTrace(e))}</li>`).join('')}</ol></div>`;
}
async function harnessPanel(){
 const box=$('#panel');
 box.innerHTML='<p class="fine">正在读取体检报告…</p>';
 try{
  const h=await api('harness');if(!box.isConnected)return;
  if(!h.metrics||!h.cases?.length){
   box.innerHTML='<section class="dash-card"><h2>还没有体检报告</h2><p>在项目目录运行 <code>运行体检.cmd</code>，完成后刷新本页。</p></section>';return;
  }
  const all=h.cases,n=all.length,pass=all.filter(c=>c.oracle_pass).length;
  const rows=Object.keys(deliveryNames).map(k=>[k,all.filter(c=>c.status===k).length]);
  const metricsInfo=[
   ['completion','任务完成率','完整交付的任务 / 全部场景'],
   ['exploration','探索成本','每条题录的平均查询次数'],
   ['verification','异常识别率','识别出的异常 / 已知异常'],
   ['change_quality','业务回归通过率','记忆、周报、组会、填表、论文'],
   ['control','控制测试通过率','取消、续做、权限等检查']
  ];
  const groups={test_research_memory:'研究记忆',test_weekly_workflow:'周报审核',test_collaboration:'组会协作',test_form_workflow:'表格填写',test_paper_workflow:'论文速览'};
  const controls=Object.entries(h.gates?.control_checks||{});
  const topic=t=>esc(checkTopics[t]||t),stateName=k=>esc(deliveryNames[k]||k);
  const label=(ok)=>`<span class="run-label ${ok?'good':'issue'}">${ok?'通过':'需排查'}</span>`;
  box.innerHTML=`<section class="check-summary dash-card">
  <div class="check-overview"><div class="check-wheel" style="--progress:${pass*100/n}%;--wheel:${pass===n?'#149c80':'#e69a31'}"><div><strong>${pass}<small> / ${n}</small></strong><span>符合预期</span></div></div>
  <div><h2>${h.release_gate?'体检通过':'有项目需要排查'}</h2><p>${new Set(all.map(c=>c.topic)).size} 个主题 · ${new Set(all.map(c=>c.scenario)).size} 种场景</p><small>离线报告 · ${esc(shortDate(h.generated_at))}</small></div></div>
  <div class="check-delivery"><h3>文献交付情况<button class="table-link" id="start-literature">去检索文献 →</button></h3><div class="check-stack">${rows.map(([key,count])=>`<i class="check-${key}" style="width:${count/n*100}%"></i>`).join('')}</div>
  <div class="check-legend">${rows.map(([k,count])=>`<button data-status-filter="${k}"><i class="check-${k}"></i>${stateName(k)} <strong>${count}</strong></button>`).join('')}</div></div>
  <div class="check-explainer">${icon('bulb',20)}<div><strong>为什么任务失败也可能通过体检？</strong>
  <p>交付统计拿到完整表格的次数；体检还会检查异常处理。例如两个来源都不可用时，正确做法是结束任务并报告失败。<button class="table-link" id="check-example">查看这个场景 →</button></p></div></div></section>
  <div class="check-stats">${metricsInfo.map(([key,title,hint])=>{
    const m=h.metrics[key];if(!m)return '';
    return `<article><h3>${title}</h3><strong>${key==='exploration'?m.value==null?'—':Number(m.value).toFixed(2):rate(m.value)}</strong><small>${esc(m.numerator)} / ${esc(m.denominator)}</small><p>${hint}</p></article>`;
  }).join('')}</div>
  <section class="dash-card" id="scenario-checks">
   <div class="scenario-controls"><h2>场景明细 <small id="check-count"></small></h2>
   <select id="check-topic" aria-label="研究主题"><option value="">全部主题</option>${[...new Set(all.map(c=>c.topic))].map(t=>`<option value="${esc(t)}">${topic(t)}</option>`).join('')}</select>
   <select id="check-filter" aria-label="交付与检查结果"><option value="">全部结果</option>${rows.map(([k])=>`<option value="${k}">${stateName(k)}</option>`).join('')}<option value="mismatch">不符合预期</option></select></div>
   <div id="check-list"></div><nav class="check-pager"><button id="check-prev" class="outline-button">上一页</button><span></span><button id="check-next" class="outline-button">下一页</button></nav></section>
   <details class="dash-card check-gates"><summary>业务回归与控制测试</summary>
   <div class="gate-grid">${Object.entries(h.regressions||{}).map(([key,g])=>`<p>${esc(groups[key]||key)} <b>${g.passed} / ${g.total}</b></p>`).join('')}</div>
   <div class="gate-grid">${[['场景处理符合预期',h.gates.all_scenario_oracles],['按计划和调用上限执行',h.gates.no_plan_mutation_or_excess_attempts],...controls.map(([k,ok])=>[controlNames[k.split('.test_').pop()]||k,ok])].map(([k,ok])=>`<p>${esc(k)} ${label(ok)}</p>`).join('')}</div></details>
   <details class="dash-card check-gates"><summary>指标计算与报告更新</summary><p>在项目目录运行 <code>运行体检.cmd</code>，完成后刷新页面。</p>
   ${metricsInfo.map(([k,name])=>`<p><b>${name}</b>　${esc(k==='change_quality'?'五项业务的通过用例数 / 已运行的用例数':h.metrics[k]?.definition)}</p>`).join('')}</details>`;
  const filter=$('#check-filter'),pick=$('#check-topic'),list=$('#check-list'),pager=$('.check-pager');
  function show(page=0){
   const selected=all.filter(c=>(!pick.value||c.topic===pick.value)&&(!filter.value||(filter.value==='mismatch'?!c.oracle_pass:c.status===filter.value)));
   $('#check-count').textContent=selected.length+' 项';
   list.innerHTML=selected.slice(page*8,page*8+8).map(c=>`<details class="check-item" data-check="${esc(c.scenario)}"><summary>
    <span>${topic(c.topic)}</span><strong>${esc(checkScenarios[c.scenario]||c.scenario)}</strong><span><i class="check-${esc(c.status)}"></i>${stateName(c.status)}</span>${label(c.oracle_pass)}${icon('down',15)}</summary>${showCheckDetails(c)}</details>`).join('')||'<p class="fine">当前筛选条件下没有记录。</p>';
   pager.hidden=selected.length<=8;
   pager.querySelector('span').textContent=(page+1)+' / '+Math.ceil(selected.length/8);
   $('#check-prev').disabled=page===0;$('#check-next').disabled=(page+1)*8>=selected.length;
   for(const [id,offset] of [['#check-prev',-1],['#check-next',1]])$(id).onclick=()=>{show(page+offset);$('#scenario-checks').scrollIntoView({block:'nearest'});};
  }
  pick.onchange=filter.onchange=()=>show();
  function choose(status,example=false){
   pick.value='';filter.value=status;show();
   const row=list.querySelector('[data-check="both_down"]');if(example&&row)row.open=true;
   $('#scenario-checks').scrollIntoView({block:'start'});
  }
  $('#check-example').onclick=()=>choose('failed',true);
  $('#start-literature').onclick=()=>openResearch('tasks');
  box.querySelectorAll('[data-status-filter]').forEach(b=>b.onclick=()=>choose(b.dataset.statusFilter));
  show();
 }catch(e){if(box.isConnected)box.textContent='无法读取体检报告：'+e.message;}
}

function addLayerInspector(box,memories){
 const panel=document.createElement('details');panel.className='memory-card';panel.innerHTML='<summary>最近七天的对话摘要</summary><section></section>';box.querySelector('form').before(panel);
 const target=panel.querySelector('section'),pid=researchProject;let ready=false;
 panel.ontoggle=async()=>{if(!panel.open||ready)return;try{const d=await personalApi('context/layers?project_id='+encodeURIComponent(pid));if(!panel.isConnected||pid!==researchProject)return;ready=true;
 target.innerHTML=`<p>最近对话最多 ${d.working_limit} 字符，更早的内容按摘要衔接。</p>${d.short_term.map(x=>`<details><summary>${esc(x.title)} · 有效至 ${esc(x.expires.slice(0,10))}</summary><p>目标：${esc(x.summary.goal)}</p><p>约束：${esc((x.summary.constraints||[]).join('；')||'未提取到明确约束')}</p><p>${esc(x.summary.unresolved)} · ${esc(x.summary.next)}</p><button class="table-link" data-origin="${esc(x.summary.conversation_id)}">回看来源对话（第 ${x.summary.revision} 版交接）</button></details>`).join('')||'<p class="fine">当前项目尚无有效交接。</p>'}${d.similar_pairs.length?'<h3>内容相似的记忆</h3>':''}${d.similar_pairs.map(p=>`<p>${esc(memories.find(x=>x.id===p.first)?.text||'')} ／ ${esc(memories.find(x=>x.id===p.second)?.text||'')}</p>`).join('')}`;
 target.querySelectorAll('[data-origin]').forEach(b=>b.onclick=action(async()=>{const c=await personalApi('conversation?id='+encodeURIComponent(b.dataset.origin));if(panel.isConnected){researchConversation=c;researchTab='chat';researchPage();}}));
 }catch(e){if(panel.isConnected)target.textContent=e.message;}};
}
