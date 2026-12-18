'use strict';
function installUsageLink(){
 const host=$('#gx-shared');
 if(!host)return;
 host.parentNode.insertAdjacentHTML('beforeend','<button class="outline-button" id="usage-link">用量与限额</button>');
 $('#usage-link').onclick=()=>goModule('usage');
}
function usagePanel(){
 const panel=$('#panel');
 if(!consoleAccess.host){panel.innerHTML='<p>请在主机上登录管理员账号查看用量。</p>';return;}
 const num=n=>Number(n).toLocaleString('zh-CN');
 let days=1,data=null,serial=0,opened='',search='',filter='all';
 panel.innerHTML=`<section class="tm">
  <div class="tm-bar"><div id="tm-range" role="group" aria-label="统计时间">${[[1,'今天'],[7,'近 7 天'],[30,'近 30 天']].map(([k,v])=>`<button data-days="${k}" aria-pressed="${days===k}">${v}</button>`).join('')}</div>
  <div class="tm-refresh"><small id="tm-updated"></small><button id="tm-reload" class="outline-button">刷新用量</button></div></div>
  <div id="tm-notice" role="status">正在汇总主机记录…</div>
  <div id="tm-summary"></div>
  <div class="tm-panel"><div class="tm-bar"><h2>账号明细</h2><div class="tm-tools"><input id="tm-search" type="search" placeholder="搜索账号" aria-label="搜索账号"><select id="tm-filter" aria-label="用量状态"><option value="all">全部账号</option><option value="flags">需要关注</option><option value="paused">已暂停</option><option value="active">有调用</option></select></div></div>
  <div id="tm-rows"></div></div>
  <details class="tm-info"><summary>如何计算用量、提醒和限制？</summary>
  <p>按北京时间统计，从启用此版本开始记账。每次向生成模型发出请求算一次，连续工具调用后的多轮请求逐次计入。数据归到实际登录账号，包括管理员评测；本地查找、文件解析、模型列表和独立网页检索不计入生成用量。</p>
  <p>总量取服务商返回的总 Token，或输入与输出之和。没有分项时不推算分项。服务商未回传用量的成功调用按请求、响应各自的 UTF-8 字节数除以 3 向上取整，仅用于暂计额度，不并入已报总量。失败且缺用量的调用只计次数。</p>
  <p>非管理员初始日额度 100,000 Token、每分钟 12 次。今日使用达到 80% 提醒，达到或超过上限后拦截下一次请求；已发出的请求可能使当日用量超额。日额度在北京时间零点重置，频率按滚动 60 秒计算。暂停一直有效，直到管理员恢复。</p>
  <p>今日已报用量至少 10,000 且达到过去 7 天有用量日均值的 3 倍（至少 3 个活跃日），标为突增。统计期内触发频率限制、有用量待核或至少 3 次失败，也会提示。用量异常是核对线索，不代表违规。</p></details>
 </section>`;
 const status=$('#tm-notice'),summary=$('#tm-summary'),rows=$('#tm-rows'),updated=$('#tm-updated');
 const alerts=r=>r.flags.length?r.flags.map(f=>`<span class="tm-chip ${f==='已暂停'||f==='今日达限'?'tm-red':''}">${esc(f)}</span>`).join(''):'<span class="tm-normal">正常</span>';
 const heading=['账号 / 最近活动','总 Token','输入 / 输出','模型调用','今日额度','状态',''];
 function tiles(){
  const sum=k=>data.users.reduce((a,u)=>a+u[k],0);
  const cards=[['已报 Token',num(sum('total')),`输入 ${num(sum('incoming'))} · 输出 ${num(sum('outgoing'))}`],
   ['模型调用',num(sum('calls')),`${num(sum('blocked'))} 次已拦截 · ${num(sum('failed'))} 次失败`],
   ['需要关注',num(data.users.filter(r=>r.flags.length).length),`共 ${data.users.length} 个账号 · 含管理员`],
   ['用量待核',num(sum('missing')),`暂计 ${num(sum('estimate'))} Token · 含进行中`]];
  summary.innerHTML=`<div class="tm-cards">${cards.map(([label,n,detail])=>`<div><span>${label}</span><strong>${n}</strong><small>${detail}</small></div>`).join('')}</div>`;
 }
 function detail(r){
  const p=r.policy;
  return `<div class="tm-detail"><div class="tm-subtitle">功能与模型 <small>最近活动包含失败和拦截</small></div>
   ${r.features.map(f=>`<div class="tm-source"><div><b>${esc(f.feature)}</b><small>${esc(f.model)} · ${esc(shortDate(f.latest))}</small></div><div>${num(f.total)} Token<small>输入 ${num(f.incoming)} · 输出 ${num(f.outgoing)}</small></div><div>${num(f.attempts-f.blocked)} 次调用<small>拦截 ${f.blocked} · 失败 ${f.failed} · 待核 ${f.missing} · 进行中 ${f.pending}</small></div></div>`).join('')||'<p>所选时段暂无调用，可先设置额度。</p>'}
   <p>今日已报 ${num(r.today)}，暂计 ${num(r.used-r.today)}。${r.baseline!==null?'此前 7 天的活跃日均值为 '+num(r.baseline)+'。':'积累 3 个活跃日后开始判断突增。'} ${r.bursts?'本期触发频率限制 '+num(r.bursts)+' 次。':''}</p>
   <form class="tm-policy">
    <label>每日 Token 上限<input type="number" required min="0" max="1000000000" step="1" name="daily" value="${p.daily}"></label>
    <label>每分钟调用上限<input type="number" required min="0" max="600" step="1" name="rpm" value="${p.rpm}"></label>
    <button type="submit" class="black-button">保存限额</button>
    <button type="button" class="outline-button tm-pause">${p.paused?'恢复模型调用':'暂停模型调用'}</button>
   </form>
   <small>填 0 表示不限。暂停只影响这个账号后续的模型请求，不影响查看资料、师生交流和本地检索。</small>
   <div class="tm-feedback" role="status"></div></div>`;
 }
 function paint(){
  if(!data)return;
  const list=data.users.filter(r=>r.username.toLowerCase().includes(search)&&({all:true,flags:r.flags.length,paused:r.policy.paused,active:r.calls}[filter]));
  rows.innerHTML=`<div class="tm-grid tm-head">${heading.map(x=>`<div>${x}</div>`).join('')}</div>`+list.map((r,i)=>{
   const p=r.policy,ratio=p.daily?r.used/p.daily:0;
   return `<details class="tm-account" ${opened===p.owner?'open':''} data-i="${i}"><summary class="tm-grid">
    <div class="tm-user"><b>${esc(r.username)}</b>${r.admin?' <small>管理员</small>':''}<small>${esc(shortDate(r.latest))||'暂无活动'}</small></div>
    <div class="tm-total"><strong>${num(r.total)}</strong>${r.estimate?`<small>另暂计 ${num(r.estimate)}</small>`:''}</div>
    <div class="tm-pair"><small>输入 ${num(r.incoming)}</small><small>输出 ${num(r.outgoing)}</small></div>
    <div>${num(r.calls)} 次<small>拦截 ${num(r.blocked)}</small></div>
    <div class="tm-cap">${num(r.used)} / ${p.daily?num(p.daily):'不限'}<div class="tm-meter"><i style="width:${Math.min(100,ratio*100)}%;background:${ratio>=1?'#d45749':ratio>=.8?'#e6a33d':'#376ee8'}"></i></div></div>
    <div class="tm-flags">${alerts(r)}</div><div class="tm-arrow">⌄</div>
    </summary>${detail(r)}</details>`;
  }).join('')+(list.length?'':'<p class="tm-empty">没有符合条件的账号。</p>');
  rows.querySelectorAll('.tm-account').forEach(el=>{
   const r=list[el.dataset.i],p=r.policy,form=el.querySelector('form'),feedback=el.querySelector('.tm-feedback');
   el.ontoggle=()=>{
    if(el.open){opened=p.owner;rows.querySelectorAll('details[open]').forEach(other=>{if(other!==el)other.open=false;});}
    else if(opened===p.owner)opened='';
   };
   async function save(changes){
    if(form.inert)return;
    form.inert=true;feedback.textContent='正在保存…';
    try{
     await api('token-policy',{...p,paused:!!p.paused,...changes});
     if(!panel.isConnected)return;
     toast('已更新 '+r.username+' 的模型使用规则');await load();
    }catch(e){feedback.textContent=e.message;}
    finally{form.inert=false;}
   }
   form.onsubmit=e=>{e.preventDefault();save({daily:Number(form.elements.daily.value),rpm:Number(form.elements.rpm.value)});};
   el.querySelector('.tm-pause').onclick=()=>save({paused:!p.paused});
  });
 }
 async function load(){
  const generation=++serial;
  status.textContent='正在刷新…';
  const restore=panel.querySelector('.tm-account[open]')?.getBoundingClientRect().top;
  try{
   const d=await api('token-usage?days='+days);
   if(!panel.isConnected||generation!==serial)return;
   data=d;status.textContent='';updated.textContent=shortDate(data.as_of)+' 更新 · 北京时间';
   tiles();paint();
   const pos=panel.querySelector('.tm-account[open]')?.getBoundingClientRect().top;
   if(restore!=null&&pos!=null)window.scrollBy(0,pos-restore);
  }catch(e){if(generation===serial){data=null;summary.replaceChildren();rows.replaceChildren();status.textContent=e.message;}}
 }
 $('#tm-reload').onclick=load;
 $('#tm-search').oninput=e=>{search=e.target.value.trim().toLowerCase();paint();};
 $('#tm-filter').onchange=e=>{filter=e.target.value;paint();};
 panel.querySelectorAll('[data-days]').forEach(b=>b.onclick=()=>{
  days=Number(b.dataset.days);panel.querySelectorAll('[data-days]').forEach(x=>x.setAttribute('aria-pressed',x===b));load();
 });
 load();
}
