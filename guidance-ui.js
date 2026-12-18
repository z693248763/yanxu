'use strict';
function guidanceSignals(link,w){
 const s=link.weeks.find(x=>x.week===w),p=link.weeks.find(x=>x.week===stepDay(w,-7));
 if(!s)return [];
 const notes=[],cur=weekStats(s),prev=weekStats(p);
 if(s.ask&&!link.posts.some(post=>post.week===w&&post.side==='导师'&&post.kind!=='阶段目标'&&post.created>=s.updated))notes.push('有问题待答');
 if(cur.ts.some(t=>!cur.matches(t)&&t.days>1))notes.push('新方向多日出现');
 if(p&&s.keys===p.keys&&cur.n>=3&&prev.n>=3&&prev.pct-cur.pct>=25)notes.push('重心有变化');
 return notes;
}
function trendPanel(link,w){
 const weeks=Array.from({length:4},(_,i)=>stepDay(w,(i-3)*7));
 const snapshots=weeks.map(v=>link.weeks.find(t=>t.week===v));
 const counts=new Map();
 snapshots.forEach(s=>s?.topics.forEach(t=>counts.set(t.topic,(counts.get(t.topic)||0)+1)));
 if(snapshots.filter(Boolean).length<2)return '';
 const repeated=[...counts].filter(([,n])=>n>=2).map(([t,n])=>esc(t)+' · '+n+'周');
 return `<section class="gx-card"><h2>近四周研究重心</h2>
 <div class="gx-trend">${snapshots.map((s,j)=>`<button type="button" data-week="${weeks[j]}" ${s?'':'disabled'}><small>${weeks[j].slice(5)}</small><strong>${s?weekStats(s).pct+'%':'—'}</strong><span>${s?esc(s.topics[0].topic):'未分享'}</span></button>`).join('')}</div>
 <p class="gx-muted">各周方向词覆盖率与记录最多的主题。重复出现：${repeated.join('，')||'暂无'}。</p></section>`;
}
const dateCN=()=>new Date(Date.now()+28800000).toISOString().slice(0,10);
const stepDay=(w,n)=>new Date(Date.parse(w+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
function weekStats(w){
 const ts=w?.topics||[],n=ts.reduce((s,t)=>s+t.n,0);
 const keys=(w?.keys||'').split('、').filter(Boolean);
 const matches=t=>keys.some(k=>t.topic.toLowerCase().includes(k.toLowerCase()));
 const aligned=ts.filter(matches).reduce((s,t)=>s+t.n,0);
 return {ts,n,matches,aligned,pct:n&&keys.length?Math.round(aligned*100/n):null};
}
function directionChart(w,prev){
 if(!w)return '<div class="gx-empty">本周还没有分享。可回看已分享的周次，或直接留言约谈。</div>';
 const {ts,n,matches,aligned,pct}=weekStats(w),old=weekStats(prev);
 const compare=prev&&prev.keys===w.keys?`上周 ${old.pct}% · ${pct-old.pct>=0?'+':''}${pct-old.pct} 个百分点`:prev?'方向词有调整，分周查看':'暂无同口径上周记录';
 const off=ts.filter(t=>!matches(t)&&t.days>1);
 return `<div class="gx-score"><div><strong>${n}</strong>条学习记录</div><div><strong>${ts.length}</strong>个主题</div><div><strong>${pct===null?'—':pct+'%'}</strong>方向词覆盖 · ${aligned}/${n}</div></div>
 <div class="gx-muted">${esc(w.week)}　${esc(compare)} · 当周方向词：${esc(w.keys||'尚未设置')}</div>
 ${ts.map(t=>`<div class="gx-topic"><div><b>${esc(t.topic)}</b><em class="${matches(t)?'':'side'}">${esc(t.depth)}</em><span>${t.n} 次 · ${t.days} 天</span></div><div class="gx-track"><i style="width:${100*t.n/n}%;background:${matches(t)?'#4776ed':'#da9939'}"></i></div>
 <small>${Object.entries(t.counts).map(([k,v])=>esc(k)+' '+v).join('　')}</small></div>`).join('')}
 <p class="gx-muted">蓝色为主题名含方向词，金色为其他探索。记录次数不代表投入时长，论文导入不计精读。</p>
 ${off.length?`<p class="gx-cue">建议讨论：${esc(off.map(t=>t.topic).join('、'))} 已跨日出现，它与当前课题有什么关联？</p>`:''}
 ${w.goal?'<p class="gx-muted">分享时的目标：'+esc(w.goal)+'</p>':''}
 ${w.interest?`<p><b>学生感兴趣的内容</b><br>${esc(w.interest)}</p>`:''}${w.ask?`<p class="gx-cue"><b>想请导师判断</b><br>${esc(w.ask)}</p>`:''}`;
}
const gxButton=(id,text,main=false)=>`<button type="button" id="${id}" class="${main?'black-button':'outline-button'}">${text}</button>`;
function guidanceThread(link,mentor,week){
 return `<section class="gx-card"><h2>${mentor?'给学生反馈':'与导师讨论'} · ${esc(week)}</h2>
 <form id="gx-post"><select aria-label="沟通类型">${(mentor?['继续深入','调整方向','约谈','补充证据']:['收到并计划','需要澄清','进展反馈']).map(k=>`<option>${k}</option>`).join('')}</select>
 <textarea required maxlength="1000" aria-label="留言" placeholder="${mentor?'写明建议、下周应交付什么，以及如何判断完成。':'我对建议的理解、下一步和预计完成时间…'}"></textarea><button class="black-button">${mentor?'发送指导意见':'回复导师'}</button></form>
 ${link.posts.map(p=>`<div class="gx-post"><small>${esc(p.side)} · ${esc(p.kind)} · ${esc(shortDate(p.created))}　关联 ${esc(p.week)} 当周</small><div>${esc(p.text)}</div></div>`).join('')}</section>`;
}
async function guidancePanel(mentor=false,chosen='',week=''){
 const box=$('#personal-main'),pid=researchProject;
 box.classList.add('gx');box.innerHTML='<p>正在整理本周学习记录…</p>';
 let d;
 try{d=await personalApi('guidance?'+new URLSearchParams({project_id:pid,week,role:mentor?'mentor':'student'}));}
 catch(e){if(box.isConnected)box.textContent=e.message;return;}
 if(!box.isConnected||pid!==researchProject)return;
 const links=d.links||[],link=mentor?links.find(x=>x.id===chosen)||links[0]:d.link;
 const w=d.week,snap=link?.weeks.find(x=>x.week===w),prev=link?.weeks.find(x=>x.week===stepDay(w,-7));
 const active=link?.status==='active',refresh=(id=link?.id,date=w)=>{if(box.isConnected)openResearch(mentor?'mentor':'direction',{chosen:id,week:date});};
 const send=async(op,extra={})=>{
  if(!box.isConnected||box.inert)return;
  box.inert=true;
  try{await personalApi('guidance',{op,id:link?.id,revision:link?.revision,project_id:pid,week:w,...extra});toast(op==='share'?'已分享本周画像':'已更新');refresh();}
  catch(e){box.inert=false;toast(e.message);}
 };
 const on=(s,fn)=>{const b=box.querySelector(s);if(b)b.onclick=action(fn);};
 const noLinks=`<section class="gx-card"><h2>邀请第一位学生</h2><p>让学生在自己的研究项目中打开「我的研究方向」，输入你的账号 <b>${esc(personal.user.username)}</b>。你确认后，双方就能围绕每周的方向画像讨论。</p>${gxButton('gx-copy','复制邀请说明')}</section>`;
 const head=`<div class="gx-header"><div><small>${mentor?'指导工作台':'学生工作台'}</small><h1>${mentor?'导师页':'我的研究方向'}</h1></div><div class="row-actions">${gxButton('gx-refresh','刷新')}<label>查看周 <input type="date" id="gx-week" max="${dateCN()}" value="${w}"></label></div></div>`;
 const disconnect=link?`<details class="gx-manage"><summary>指导关系管理</summary><p>结束后双方不再通过此关系查看画像和消息。</p>${gxButton('gx-close',active?'结束指导关系':mentor?'谢绝申请':'撤回申请')}</details>`:'';
 const history=active&&link.weeks.length?`<div class="gx-history">${link.weeks.map(v=>`<button type="button" data-week="${v.week}" class="${w===v.week?'current':''}">${v.week.slice(5)} · ${weekStats(v).pct}%</button>`).join('')}</div>`:'';
 const goal=link?`<section class="gx-card gx-intro"><small>${mentor?'学生 · '+esc(link.student_name):'导师 · '+esc(link.mentor_name)}</small>
 ${active?`<h2>${esc(link.goal)}</h2><p>方向词：${esc(link.keywords)}</p>`:'<h2>待导师确认</h2>'}
 ${mentor?`<details ${active?'':'open'}><summary>${active?'调整阶段目标':'确认指导并设置方向'}</summary><form id="gx-goal"><label>阶段目标<textarea required maxlength="350" placeholder="例如：本月完成研究区域划分，用两种指标验证结果。">${esc(link.goal)}</textarea></label><label>方向关键词 · 用逗号分开<input required maxlength="220" placeholder="如：热舒适，绿道，现场测量" value="${esc(link.keywords)}"></label><button class="black-button">${active?'更新目标':'接受申请并发送目标'}</button></form></details>`:''}</section>`:'';
 if(mentor){
  const waiting=links.filter(l=>l.status==='pending').length,shared=links.filter(l=>l.weeks.some(t=>t.week===w)).length;
  box.innerHTML=head+`<div class="gx-strip">指导项目 ${links.length-waiting}　 /　本周已分享 ${shared}　 /　待确认 ${waiting}　 /　建议沟通 ${links.filter(l=>guidanceSignals(l,w).length).length}</div>`+
   (!link?noLinks:`<div class="gx-layout"><div><div class="gx-card gx-roster"><h2>学生与项目</h2><label><input type="checkbox" id="gx-needs"> 只看建议沟通</label><input id="gx-find" type="search" placeholder="搜索学生或目标" aria-label="搜索学生或目标">
   ${links.map(l=>{const v=l.weeks.find(x=>x.week===w);return `<button data-link="${l.id}" class="${l===link?'current':''}"><b>${esc(l.student_name)}</b><small>${l.status==='pending'?'待确认申请':v?`本周 ${v.topics.length} 个主题 · ${weekStats(v).pct}% 覆盖`:'本周未分享'}${l.posts[0]?.side==='学生'?' · 有回复':''}</small><span>${esc(l.goal.slice(0,32))}</span><small class="gx-alert">${guidanceSignals(l,w).join(' · ')}</small></button>`;}).join('')}</div>${gxButton('gx-copy','复制邀请说明')}</div>
   <div>${goal}${active?`<section class="gx-card"><h2>每周研究画像</h2><details><summary>为什么建议沟通？</summary><p>学生有问题待答、方向词外的主题一周内出现两天以上，或连续两周各有至少三条记录且同口径覆盖率下降至少 25 个百分点。作为讨论线索，不用于判断进度或能力。</p></details>${history}${directionChart(snap,prev)}</section>${trendPanel(link,w)}${guidanceThread(link,true,w)}`:''}${disconnect}</div></div>`);
  on('#gx-copy',async()=>{await navigator.clipboard.writeText(`请在研序选择你的研究项目，打开「我的研究方向」，输入导师账号 ${personal.user.username} 发起申请。`);toast('邀请说明已复制');});
  if(link){
   const buttons=[...box.querySelectorAll('[data-link]')];
   buttons.forEach(b=>b.onclick=()=>refresh(b.dataset.link));
   $('#gx-find').oninput=$('#gx-needs').onchange=()=>buttons.forEach((b,i)=>b.hidden=($('#gx-needs').checked&&!guidanceSignals(links[i],w).length)||!b.textContent.toLowerCase().includes($('#gx-find').value.trim().toLowerCase()));
   $('#gx-goal').onsubmit=e=>{e.preventDefault();send('goal',{goal:e.target.querySelector('textarea').value,keywords:e.target.querySelector('input').value});};
  }
 }else{
  box.innerHTML=head+(!link?`<section class="gx-card gx-intro"><h2>与导师建立联系</h2><p>选择当前项目的导师。申请只显示你的账号，确认后由你决定每周分享哪些内容。</p><form class="gx-line" id="gx-request"><input required placeholder="导师的研序账号" aria-label="导师账号" maxlength="60"><button class="black-button">发起申请</button></form></section>`:goal)+`
  ${active?`<section class="gx-card"><h2>已分享的画像</h2>${history}${snap?directionChart(snap,prev)+gxButton('gx-withdraw','撤回这周的分享'):'<p>本周未分享，可在下方整理预览。</p>'}</section>${trendPanel(link,w)}${guidanceThread(link,false,w)}`:''}
  <section class="gx-card"><h2>整理本周记录 · ${esc(d.project)}</h2>
  <p>已找到 ${d.events.length} 条学习记录。修改主题名可以把同一方向的记录归为一组。左侧原文只供你核对。</p>
  <div class="gx-line"><label><input type="checkbox" ${d.events.every(t=>t.topic)?'checked':''} id="gx-all" > 全选</label><input id="gx-merge" placeholder="统一主题，例如：绿道热舒适" maxlength="40">${gxButton('gx-apply','合并选中主题')}</div>
  <div class="gx-rows">${d.events.map((r,j)=>`<div class="gx-row" data-key="${r.id}"><label><input type="checkbox" ${r.topic?'checked':''} aria-label="纳入记录 ${j+1}"><span>${esc(r.kind)} · ${esc(r.date.slice(5))}<small>${esc(r.title)}</small></span></label><input aria-label="主题 ${j+1}" placeholder="请补充主题" maxlength="40" value="${esc(r.topic)}"></div>`).join('')||'<p>还没有记录？可先补一条线下精读或实践。</p>'}</div>
  ${gxButton('gx-add','＋ 记录精读、实践或产出')}
  <label>最感兴趣的发现<textarea maxlength="400" id="gx-interest" placeholder="例如：对绿道遮阴与午间热感受的关系有兴趣。">${esc(snap?.interest||'')}</textarea></label>
  <label>想请导师判断<textarea id="gx-ask" maxlength="500" placeholder="例如：是否需要增加对照路段？">${esc(snap?.ask||'')}</textarea></label>
  ${gxButton('gx-preview','预览本周画像',true)}<div id="gx-result"></div></section>${disconnect}`;
  if(active){
   const thread=$('#gx-post');
   thread.insertAdjacentHTML('beforebegin',gxButton('gx-plan','把导师建议整理成行动计划'));
   on('#gx-plan',()=>{
    const messages=link.posts.filter(p=>p.side==='导师'&&p.kind!=='阶段目标'&&p.week===w);
    const key='new:'+researchProject;
    if(researchInputs[key]||gxAssets[key])return toast('新对话已有未发送的内容，请先处理草稿');
    researchInputs[key]='阶段目标：'+link.goal+'\n'+(messages.length?'导师建议：'+messages[0].text+'\n':'')+'请将目标拆成适合本周完成的任务，写明材料、操作方法、交付物和检查标准。';
    modes[key]='chat';freshChat();
   });
  }
  if(!link)$('#gx-request').onsubmit=e=>{e.preventDefault();send('request',{username:e.target.querySelector('input').value});};
  const rows=()=>[...box.querySelectorAll('.gx-row')];
  const clear=()=>$('#gx-result').replaceChildren();
  $('.gx-rows').parentNode.addEventListener('input',e=>{if(!e.target.closest('#gx-result'))clear();});
  $('#gx-all').onchange=e=>rows().forEach(r=>r.querySelector('input').checked=e.target.checked);
  on('#gx-apply',()=>{const topic=$('#gx-merge').value.trim();if(!topic)return toast('请先填写统一主题');rows().filter(r=>r.querySelector('input').checked).forEach(r=>r.lastElementChild.value=topic);clear();});
  on('#gx-add',()=>{
   const end=stepDay(w,6)<dateCN()?stepDay(w,6):dateCN();
   $('.gx-rows').insertAdjacentHTML('beforeend',`<div class="gx-row" data-key="manual"><label><input type="checkbox" checked aria-label="纳入补充活动"><select aria-label="活动类型"><option>精读</option><option>实践</option><option>产出</option></select><input type="date" aria-label="活动日期" min="${w}" max="${end}" value="${end}"></label><input placeholder="填写主题" aria-label="活动主题" maxlength="40"></div>`);
   $('.gx-rows').lastElementChild.lastElementChild.focus();clear();
  });
  on('#gx-preview',()=>{
   const topics=new Map(),items=[];
   for(const [j,row] of rows().entries()){
    if(!row.querySelector('input').checked)continue;
    const id=row.dataset.key,topic=row.lastElementChild.value.trim(),kind=d.events[j]?.kind||row.querySelector('select').value,date=d.events[j]?.date||row.querySelector('[type=date]').value;
    if(!topic||!date)return toast('请补全勾选的活动日期和主题');
    items.push({id,topic,kind,date});
    const t=topics.get(topic)||{topic,n:0,counts:{},dates:new Set()};t.n++;t.dates.add(date);t.counts[kind]=(t.counts[kind]||0)+1;topics.set(topic,t);
   }
   if(!items.length)return toast('请先选择一条记录');
   const data={interest:$('#gx-interest').value,ask:$('#gx-ask').value};
   const list=[...topics.values()].map(t=>({...t,days:t.dates.size,depth:t.counts.实践||t.counts.产出?'有实践或产出':t.counts.精读?'记录了精读':t.dates.size>=2?'多日关注':'单日接触'})).sort((a,b)=>b.n-a.n);
   const result=$('#gx-result');
   result.innerHTML=`<h2>分享预览</h2>${directionChart({...data,topics:list,keys:link?.keywords||'',week:w},prev)}`+(active?`<p>仅分享上方的主题、统计和你写的两段话，不附原始对话与文件。${snap?'将替换当周已分享的版本。':''}</p>${gxButton('gx-share','确认分享给 '+esc(link.mentor_name),true)}`:'<p>导师确认后即可分享。</p>');
   result.scrollIntoView({block:'nearest'});on('#gx-share',()=>send('share',{...data,rows:items,confirmed:true}));
  });
  on('#gx-withdraw',()=>send('withdraw'));
 }
 on('#gx-refresh',()=>refresh());
 on('#gx-close',async()=>{if(await inlineConfirm('确认结束这段指导关系？'))send('close');});
 $('#gx-week').onchange=e=>refresh(link?.id,e.target.value);
 box.querySelectorAll('[data-week]').forEach(el=>el.onclick=()=>refresh(link.id,el.dataset.week));
 if($('#gx-post'))$('#gx-post').onsubmit=e=>{e.preventDefault();send('post',{kind:e.target.querySelector('select').value,text:e.target.querySelector('textarea').value});};
}
const gxAssets={};
function installHostSetup(){
 const panel=$('#panel');
 if(!consoleAccess.host){panel.innerHTML='<div class="gx gx-card"><h2>主机 API</h2><p>请在主机上登录管理员账号配置模型，其他设备直接使用已保存的连接。</p></div>';return;}
 panel.insertAdjacentHTML('afterbegin',`<section class="gx gx-card gx-intro"><h2>主机 API · 快速配置</h2><p>在下方「科研问答」中填写自选的模型服务地址、模型 ID 和 API Key。统一保存后，组员即可在对话、论文研读、组会、周报和评分中使用。</p><div class="row-actions">${gxButton('gx-shared','统一保存到三个服务',true)}${gxButton('gx-lib','管理组内知识库')}</div><p class="fine">将替换三个服务的现有连接。需要分别配置时，使用下方「保存连接」。检查连接读取已保存的配置。</p></section>`);
 $('#gx-shared').onclick=action(async()=>{
  const agent={base_url:$('#agent-url').value.trim(),model:$('#agent-model').value.trim(),api_key:$('#agent-key').value};
  if(!agent.model||!agent.base_url||$('#agent-clear').checked)throw Error('请填写科研问答的服务地址和模型 ID，并取消清除 Key');
  state.config=await api('config',{agent,shared:true});settings();toast('主机连接已更新，可逐项检查连接');
 });
 $('#gx-lib').onclick=()=>openResearch('assets');
}
async function assetsPanel(){
 const box=$('#personal-main');box.classList.add('gx');box.innerHTML='<p>正在读取本机索引…</p>';
 let d;try{d=await personalApi('assets');}catch(e){box.textContent=e.message;return;}
 if(!box.isConnected)return;
 if(!d.allowed){box.innerHTML='<h1>组内知识库</h1><section class="gx-card"><h2>开通资料检索</h2><p>请让主机管理员在「组内知识库 → 成员权限」填写你的研序账号：'+esc(personal.user.username)+'</p></section>';return;}
 const live=d.docs.filter(x=>x.active);
 box.innerHTML=`<div class="gx-header"><div><small>组内资料 · 检索与引用</small><h1>组内知识库</h1></div><span>${live.length} 份资料　${live.reduce((n,x)=>n+x.n,0)} 个片段</span></div>
 ${d.admin?`<section class="gx-card gx-intro"><h2>把文件夹变成能提问的资料库</h2><p>选择本组可共享的 PDF、DOCX、PPTX、TXT、MD、CSV 或 HTML。每份最多 20 MB，重复文件自动跳过。</p>
 <input hidden type="file" multiple id="gx-files" accept=".txt,.csv,.md,.docx,.pdf,.pptx,.htm,.html"><input hidden type="file" webkitdirectory multiple id="gx-folder">
 <div class="row-actions">${gxButton('gx-pick','选择文件')}${gxButton('gx-dir','选择文件夹')}<button type="button" class="black-button" disabled id="gx-import">一键建库</button></div>
 <div id="gx-queue"></div><div id="gx-log" role="status"></div>
 <details><summary>学术 RAG 制作 · 操作与验收</summary><div class="gx-pre">${esc(d.guide)}</div></details></section>`:''}
 <section class="gx-card"><h2>查找原文</h2><form class="gx-line" id="gx-search"><input type="search" required maxlength="300" placeholder="输入一个主题或专有名词" aria-label="组内关键词"><button class="black-button">本地检索</button></form><div id="gx-hits"></div></section>
 ${d.admin?`<details class="gx-card"><summary>成员权限 · ${d.members.length} 人</summary><p>开通后可检索全库启用的资料，并可选取片段用于模型问答。</p><form class="gx-line" id="gx-grant"><input required maxlength="60" placeholder="已注册的研序账号"><button class="outline-button">开通权限</button></form>${d.members.map((m,j)=>`<div class="gx-doc">${esc(m)}<button class="outline-button" data-member="${j}">停止访问</button></div>`).join('')}</details>`:''}
 <section class="gx-card"><h2>资料清单</h2>${d.docs.map(x=>`<div class="gx-doc"><div>${esc(x.name)}<small>${esc(shortDate(x.created))} · ${x.n} 个片段 · ${x.active?'已启用':'已停用'}</small></div>${d.admin?`<button class="outline-button" data-doc="${x.digest}">${x.active?'停用':'启用'}</button>`:''}</div>`).join('')||'<p>还没有资料。主机导入后即可试搜。</p>'}</section>`;
 $('#gx-search').onsubmit=async e=>{
  e.preventDefault();const query=e.target.querySelector('input').value.trim(),out=$('#gx-hits');
  out.textContent='检索中…';
  try{
   const r=await personalApi('assets/search',{query});if(!box.isConnected)return;
   out.innerHTML=r.items.map((x,j)=>`<article class="gx-post"><b>${esc(x.citation)}</b><div>${esc(x.text)}</div><button class="outline-button" data-hit="${j}">引用这段提问</button></article>`).join('')||'<p>没有匹配的片段。试试更短的关键词，或检查文件是否已启用。</p>';
   out.querySelectorAll('[data-hit]').forEach(b=>b.onclick=()=>{
    const x=r.items[b.dataset.hit],key='new:'+researchProject;
    if(gxAssets[key]||researchInputs[key])return toast('新对话已有草稿。请先处理草稿，再选取资料。');
    gxAssets[key]=x;
    if(!researchInputs[key])researchInputs[key]=`请根据选中的组内资料解释「${query}」，指出能支持的结论、原文依据和下一步要核对的内容。`;
    modes[key]='chat';freshChat();
   });
  }catch(err){out.textContent=err.message;}
 };
 if(!d.admin)return;
 const update=async b=>{await api('assets/manage',b);if(box.isConnected)openResearch('assets');};
 $('#gx-grant').onsubmit=e=>{e.preventDefault();update({username:e.target.querySelector('input').value.trim(),active:true}).catch(err=>toast(err.message));};
 box.querySelectorAll('[data-member]').forEach(b=>b.onclick=action(()=>update({username:d.members[b.dataset.member],active:false})));
 box.querySelectorAll('[data-doc]').forEach(b=>b.onclick=action(()=>update({digest:b.dataset.doc,active:!d.docs.find(x=>x.digest===b.dataset.doc).active})));
 const run=$('#gx-import'),log=$('#gx-log');let files=[];
 for(const [btn,pick] of [['gx-pick','gx-files'],['gx-dir','gx-folder']]){
  const picker=$('#'+pick);$('#'+btn).onclick=()=>picker.click();
  picker.onchange=()=>{
   const all=Array.from(picker.files);
   files=all.filter(f=>/\.(txt|md|csv|html?|docx|pptx|pdf)$/i.test(f.name)&&f.size>0&&f.size<=20*1024*1024&&!f.name.startsWith('~$')&&!/(^|\/)\./.test(f.webkitRelativePath||f.name));
   run.disabled=!files.length;log.textContent='';
   $('#gx-queue').innerHTML=`<details open><summary>将导入 ${files.length} 份，跳过 ${all.length-files.length} 份空白、隐藏、超限或不支持的文件</summary><div class="gx-list">${files.map(f=>esc(f.webkitRelativePath||f.name)).join('<br>')}</div></details>`;
  };
 }
 run.onclick=async()=>{
  run.disabled=$('#gx-pick').disabled=$('#gx-dir').disabled=true;
  let ok=0,skip=0;const failed=[];
  for(const [j,f] of files.entries()){
   if(!box.isConnected)return;
   log.textContent=`正在解析 ${j+1}/${files.length} · ${f.name}`;
   try{const body=await filePayload(f);if(!box.isConnected)return;const r=await api('assets/import',body);if(r.duplicate)skip++;else ok++;}
   catch(err){failed.push(f.name+'：'+err.message);}
  }
  if(!box.isConnected)return;
  openResearch('assets');
  const next=$('#personal-main'),status=document.createElement('section');
  status.className='gx-card gx-intro';status.id='gx-import-status';
  status.innerHTML=`<b>已入库 ${ok} 份 · 重复 ${skip} 份 · 失败 ${failed.length} 份</b><p>在下方输入正文关键词，检查能否找到正确出处。</p><div class="gx-list">${failed.map(esc).join('<br>')}</div>`;
  next.before(status);
 };
}
function guidedChat(box,c,id,input,setMode){
 const options=[
  ['研究对象或感兴趣的方向','已有材料、时间或数据条件','例：公共空间，可用问卷和访谈，时间六周','给出三个能验证的问题，对比数据门槛和创新点，推荐一个能先做的小任务。'],
  ['要综述的主题','限定范围、年份或争议','例：步行环境与健康，近五年实证研究','先给中英文检索词和纳排标准，再给对照表结构。标出证据缺口，不编造出处。'],
  ['准备验证什么判断','可用样本、变量或资源','例：树荫与午间体感，已有两处测点','列出变量、对照、采样、评价指标和可能的偏差，给出可执行的第一步。'],
  ['数据字段或待回答的问题','单位、样本量、缺失情况','例：每月客流与温度，有两个月缺测','先判断适合的方法及不满足的假设，再给清洗、分析、检验和解释步骤。'],
  ['粘贴需要润色的原文','投稿语言、风格或字数','例：中文摘要，压缩到 300 字','先给修订稿，保留原意、数字、因果强度与引用，再解释关键改动。']
 ];
 box.querySelectorAll('[data-prompt]').forEach(b=>b.onclick=()=>{
  const j=Number(b.dataset.prompt),t=options[j],host=$('#gx-help');if(!host)return;
  host.innerHTML=`<form id="gx-wizard" class="gx gx-card"><h2>${quickPrompts[j][1]} · 先说两件事</h2><label>${t[0]}<textarea maxlength="5300" required placeholder="不必写专业提示词，用自己的话描述就可以"></textarea></label><label>${t[1]}（选填）<input maxlength="300" placeholder="${t[2]}"></label><div class="row-actions"><button class="black-button">整理到输入框</button>${gxButton('gx-back','收起')}</div></form>`;
  $('#gx-back').onclick=()=>host.replaceChildren();
  const f=$('#gx-wizard');f.querySelector('textarea').focus();
  f.onsubmit=e=>{
   e.preventDefault();const text=f.querySelector('textarea').value.trim(),extra=f.querySelector('input').value.trim();
   if(!text)return;
   const next=`${quickPrompts[j][1]}：${text}\n${extra?'补充条件：'+extra+'\n':''}${t[3]}`;
   if(input.value.length+next.length+1>6000)return toast('合并内容超过 6000 字，请精简一下');
   input.value+=(input.value?'\n':'')+next;setMode('chat');input.oninput();host.replaceChildren();input.focus();
  };
 });
 box.querySelectorAll('[data-follow]').forEach(b=>b.onclick=()=>{
  const next=['请用一个简单的例子，按准备什么、怎么做、怎样检查结果，讲清这一步。','请逐条核对上面结论的原始依据，区分已知事实、推断和缺失证据。','请把刚才的方案拆成一周计划，列出每天的小任务、预期产物和验收标准。'][b.dataset.follow];
  if(input.value.length+next.length+1>6000)return toast('请先精简草稿');
  setMode('chat');input.value+=(input.value?'\n':'')+next;input.oninput();input.focus();
 });
 if($('#gx-detach'))$('#gx-detach').onclick=()=>{delete gxAssets[id];researchPage();};
}
