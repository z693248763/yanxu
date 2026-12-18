'use strict';
let personal=null,researchConversation=null,researchProject='',researchTab='chat',personalGeneration=0;
const researchSending=new Set(), researchInputs={}, modes={};
let showArchived=false, loginNext='chat', searchText='', workspaceWarning='', searchOpen=false;
const onResearch=()=>view==='chat'&&workspace==='research';
const currentDesk=()=>view==='chat'?workspace:view;
const mobileRail=matchMedia('(max-width: 850px)');
const draftId=()=>researchConversation?.id||'new:'+researchProject;
const navTools=[
 ['assets','组内知识库','books'],['tasks','文献检索任务','books'],['papers','论文速览','paper'],['library','项目资料','folder'],
 ['forms','原样填表','grid'],['weekly','周报制作','calendar'],['meeting','组会记录','people']
];
const quickPrompts=[
 ['bulb','选题探索','#ed9a26','围绕【研究方向】，提出三个可验证的研究问题，并说明各自的创新点、数据需求和可行性。'],
 ['book','文献综述','#447cf5','请梳理【研究主题】的主要研究脉络、代表性方法与争议，标注需要核实的文献来源。'],
 ['flask','实验设计','#12a886','针对【研究假设】，设计一套可复现的实验方案，列出变量、对照组、评价指标和潜在偏差。'],
 ['chart','数据分析','#9661dc','我有一份关于【数据描述】的数据，请帮我选择合适的分析方法，并列出关键假设和检验步骤。'],
 ['pen','论文润色','#e56c86','请在保留原意、数据和引用的前提下润色以下论文段落，并简要解释修改理由：\n']
];
const glyphs={
 rail:'M5 4h14a2 2 0 012 2v12a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2M9 4v16',
 new:'M12 4H6a3 3 0 00-3 3v11a3 3 0 003 3h11a3 3 0 003-3v-6M10 14l.7-3.5L18 3.2a2 2 0 012.8 2.8l-7.3 7.3z',
 search:'M18 10.5a7.5 7.5 0 11-15 0 7.5 7.5 0 0115 0M16 16l5 5',
 books:'M4 4v16M8 4v16M12 5v15M16 4l5 15',
 paper:'M14 3H6a2 2 0 00-2 2v14a2 2 0 002 2h12a2 2 0 002-2V9l-6-6v6h6M8 13h8M8 17h5',
 folder:'M3 8V6a2 2 0 012-2h5l2 2h7a2 2 0 012 2v10a2 2 0 01-2 2H5a2 2 0 01-2-2V8h18',
 grid:'M5 4h14a2 2 0 012 2v12a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2M3 10h18M3 15h18M10 10v10',
 calendar:'M5 5h14a2 2 0 012 2v12a2 2 0 01-2 2H5a2 2 0 01-2-2V7a2 2 0 012-2M7 3v4m10-4v4M3 10h18M8 15l2 2 5-4',
 people:'M14 8a4 4 0 11-8 0 4 4 0 018 0M2 20c0-7 15-7 15 0M17 5c4 1 4 6 0 7m1 3q4 1 4 5',
 user:'M16 8a4 4 0 11-8 0 4 4 0 018 0M4 21c0-8 16-8 16 0',
 archive:'M3 4h18v4H3zM5 8v10q0 2 2 2h10q2 0 2-2V8M10 12h4',
 down:'M6 9l6 6 6-6',right:'M9 6l6 6-6 6',plus:'M5 12h14M12 5v14',close:'M6 6l12 12M18 6L6 18',
 focus:'M3 9V5q0-2 2-2h4m6 0h4q2 0 2 2v4m0 6v4q0 2-2 2h-4m-6 0H5q-2 0-2-2v-4',
 exit:'M9 3v6H3m12-6v6h6M9 21v-6H3m12 6v-6h6',
 bulb:'M9 17c-.5-3-4-3.5-4-8a7 7 0 0114 0c0 4.5-3.5 5-4 8zM10 21h4M12 17v-5',
 book:'M12 6c-3-2-7-2-10-1v14c3-1 7-1 10 1 3-2 7-2 10-1V5c-3-1-7-1-10 1v14',
 flask:'M8 3h8m-6 0v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8',
 chart:'M4 4v14q0 2 2 2h15M9 15v-4m5 4V5m5 10V9',
 pen:'M3 21l4-11 11-7 3 3-7 11-11 4 7-7m4-8 4 4M12 13a1 1 0 11-2 0 1 1 0 012 0',
 clip:'M20 11l-8.5 8.5a5.5 5.5 0 01-7.8-7.8l9-9a3.7 3.7 0 015.3 5.2l-9 9a1.9 1.9 0 01-2.7-2.7L14 6.5',
 send:'M12 20V4M5 11l7-7 7 7',
 spark:'M10 4q1.5 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9M19 2v6m-3-3h6',
 brain:'M12 6C11 1 5 2 6 7c-4 0-5 6-2 7-2 4 2 6 4 5 1 3 4 2 4-1zM12 6c1-5 7-4 6 1 4 0 5 6 2 7 2 4-2 6-4 5-1 3-4 2-4-1M6 7l2 2m10-2-2 2m-8 5-2 2m10-2 2 2',
 copy:'M10 8h9q2 0 2 2v9q0 2-2 2h-9q-2 0-2-2v-9q0-2 2-2M15 5q0-2-2-2H5q-2 0-2 2v8q0 2 2 2',
 pin:'M9 4l11 11M11 6l-5 6-3 1 8 8 1-3 6-5M7 17l-4 4',
 menu:'M5 12h.1m6.9 0h.1m6.9 0h.1',chat:'M21 11.5a9 8.5 0 01-9 8.5q-2 0-4-.8L3 21l1.4-5A9 8.5 0 1121 11.5Z',
 back:'M20 12H4l6-6m-6 6 6 6',console:'M4 5h16v14H4zM8 9l3 3-3 3m6 0h3'
};
function icon(name,size=19){
 return `<svg class="yx-icon" aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${name==='menu'?3.4:1.75}" stroke-linecap="round" stroke-linejoin="round"><path d="${glyphs[name]}"/></svg>`;
}
function mark(id){
 return `<svg class="yx-mark" aria-hidden="true" viewBox="0 0 64 58" fill="none">
 <defs><linearGradient id="wing-${id}" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#77c9ff"/><stop offset=".48" stop-color="#438dff"/><stop offset="1" stop-color="#294ae7"/></linearGradient></defs>
 <path fill="#3156e9" d="M3 18Q19 19 32 34L61 14 55 41Q42 42 31 53 20 44 8 43Z"/>
 <path fill="#78c2ff" d="M8 9Q25 11 34 27L31 47Q22 36 12 34Z"/>
 <path fill="url(#wing-${id})" d="M2 17Q21 20 31 36L33 53Q22 42 8 41Z"/>
 <path fill="white" d="M31 36Q40 20 62 12L59 22Q41 31 31 52Z"/>
 <path fill="url(#wing-${id})" d="M31 35Q42 17 63 11L55 37Q41 41 31 53Z"/>
 <path fill="#385eff" d="M40 1Q41 10 50 11 41 12 40 21 39 12 30 11 39 10 40 1Z"/>
 </svg>`;
}
function toolButton(id,name,image){
 return `<button type="button" id="${id}" class="icon-button" aria-label="${name}" title="${name}">${icon(image)}</button>`;
}

// Inline actions share the page with their source. Navigating or changing the underlying form cancels consent.
let cancelInline=()=>{};
function inlineAction(label,{value,multiline=false,ok='确认',anchor=document.activeElement}={}){
 cancelInline();
 const row=document.createElement('section');
 row.className='inline-action';
 row.innerHTML=`<label>${esc(label)}${value===undefined?'':multiline?`<textarea maxlength="2000">${esc(value)}</textarea>`:`<input maxlength="150" value="${esc(value)}">`}</label>
 <div class="row-actions"><button type="button" class="outline-button" data-dismiss>取消</button><button type="button" class="black-button" data-accept>${ok}</button></div>`;
 const point=anchor?.closest('.row-actions,.weekly-submit,.meeting-confirm-bar,.message-tools,.rail-group,.convo-title,.project-picker')||anchor;
 if(point&&point!==document.body&&point.isConnected)point.after(row);else $('#root').prepend(row);
 return new Promise(resolve=>{
  const input=row.querySelector('input,textarea');
  function finish(result){
   cancelInline=()=>{};document.removeEventListener('input',changed,true);
   row.remove();anchor?.focus({preventScroll:true});resolve(result);
  }
  const changed=e=>{if(!row.contains(e.target))finish(null);};
  document.addEventListener('input',changed,true);
  cancelInline=()=>finish(null);
  row.querySelector('[data-dismiss]').onclick=cancelInline;
  const accept=()=>{if(input&&!input.value.trim())return input.focus();finish(input?input.value.trim():true);};
  row.querySelector('[data-accept]').onclick=accept;
  if(input)input.onkeydown=e=>{if(e.key==='Enter'&&!multiline&&!e.isComposing){e.preventDefault();accept();}};
  (input||row.querySelector('[data-dismiss]')).focus({preventScroll:true});input?.select();
  row.scrollIntoView({block:'nearest'});
 });
}
const inlineConfirm=label=>inlineAction(label);
let readerReturn;
function openReader(html){
 readerReturn=document.activeElement;
 $('#reading').innerHTML=html;
 $('#root').hidden=true;$('#reader').hidden=false;$('#reader').scrollTop=0;if(!$('#sample-turns'))$('#reader-back').focus();
}
function closeReader(){
 if($('#reader').hidden)return;
 if($('#sample-turns')&&location.hash==='#demo')history.replaceState(null,'','#research');
 $('#reader').hidden=true;$('#reading').replaceChildren();$('#root').hidden=false;readerReturn?.focus();
}
document.getElementById('reader-back').onclick=closeReader;

function resetResearch(){
 personalGeneration++;clearProductPrivate();personal=null;researchConversation=null;researchProject='';
 researchTab=loginNext='chat';searchText='';showArchived=searchOpen=false;
 for(const data of [researchInputs,modes,gxAssets])for(const key in data)delete data[key];
 researchSending.clear();forgetConsole();
}
async function personalApi(path,body){
 const gen=personalGeneration;
 const r=await fetch('/api/research/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
 const d=await r.json(),account=r.headers.get('X-Research-Account');
 if(gen!==personalGeneration)throw Error('登录状态已变化，请重试');
 if(personal&&(r.status===401||(account&&account!==personal.user.id))){
  resetResearch();nav('research');throw Error('登录状态已变化，请重新登录');
 }
 if(!r.ok)throw Object.assign(Error(d.error||r.status),{status:r.status});
 return d;
}
async function loadWorkspaceUser(){
 try{await refreshPersonal();}catch(err){if(err.status!==401)workspaceWarning=err.message;}
}
function openResearch(key,opts){
 researchTab=key;
 if(!personal&&key!=='chat'){loginNext=key==='login'?'chat':key;researchTab='login';}
 document.body.classList.remove('rail-open');
 if(onResearch())researchPage(opts);else nav('research');
}
function freshChat(){
 researchConversation=null;showArchived=false;searchText='';searchOpen=false;
 openResearch('chat');$('#personal-question')?.focus();
}
function toggleRail(){
 document.body.classList.toggle(mobileRail.matches?'rail-open':'rail-closed');
 if(mobileRail.matches)$('#desk').inert=document.body.classList.contains('rail-open');
}
function present(){
 cancelInline();if($('#sample-turns'))closeReader();
 const menu=$('.yx-menu');if(menu)menu.open=false;
 document.body.classList.toggle('presenting');document.body.classList.remove('rail-open');
 $('#desk').inert=false;drawDesk(currentDesk());
}
document.addEventListener('keydown',e=>{
 if(e.defaultPrevented||e.isComposing||view==='console')return;
 if(e.key==='Escape'){
  if($('.inline-action'))cancelInline();
  else if(!$('#reader').hidden)closeReader();
  else if($('#cloud-consent')&&!$('#cloud-consent').hidden)$('#cloud-cancel').click();
  else if(document.body.classList.contains('rail-open'))toggleRail();
  else if($('details.yx-menu[open]'))$('details.yx-menu[open]').open=false;
  else if(document.body.classList.contains('presenting'))present();
 }else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){
  e.preventDefault();openSearch();
 }
});
document.addEventListener('click',e=>{
 document.querySelectorAll('details.yx-menu[open]').forEach(menu=>{if(!menu.contains(e.target))menu.open=false;});
});
mobileRail.onchange=()=>{$('#desk').inert=false;document.body.classList.remove('rail-open');};
function openSearch(){
 if(!personal){openResearch('login');loginNext='search';return;}
 if(document.body.classList.contains('presenting'))present();
 searchOpen=true;document.body.classList.remove('rail-closed');
 if(mobileRail.matches){document.body.classList.add('rail-open');$('#desk').inert=true;}
 drawHistory();$('#history-search').focus();
}
function drawHistory(){
 const list=$('#history-list');if(!list)return;
 const rows=(personal?.conversations||[]).filter(c=>c.project_id===researchProject&&Boolean(c.archived)===showArchived);
 list.innerHTML=`<div class="rail-label">${showArchived?'已归档':'历史对话'}${personal?toolButton('personal-archived',showArchived?'返回历史对话':'查看归档',showArchived?'back':'archive'):''}</div>
 ${searchOpen?`<div class="history-filter"><input type="search" placeholder="按标题搜索" id="history-search" aria-label="搜索对话" value="${esc(searchText)}">${toolButton('clear-search','关闭搜索','close')}</div>`:''}
 ${rows.map(c=>`<button class="rail-link history-item ${c.id===researchConversation?.id&&researchTab==='chat'&&onResearch()?'chosen':''}" data-conversation="${esc(c.id)}" title="${esc(c.title)}">${icon(c.pinned?'pin':'chat',16)}<span>${esc(c.title)}</span>${researchSending.has(c.id)?'…':''}</button>`).join('')}
 <p class="no-history">${!personal?'登录后可查看历史对话':!rows.length?(showArchived?'暂无归档对话':'暂无历史对话'):'未找到匹配的对话'}</p>`;
 if($('#personal-archived'))$('#personal-archived').onclick=()=>{showArchived=!showArchived;drawHistory();};
 const filter=()=>{
  let matches=0;
  list.querySelectorAll('[data-conversation]').forEach(b=>{
   b.hidden=!b.title.toLowerCase().includes(searchText.trim().toLowerCase());
   if(!b.hidden)matches++;
  });list.querySelector('.no-history').hidden=!!matches;
 };
 if(searchOpen){
  $('#history-search').oninput=e=>{searchText=e.target.value;filter();};
  $('#clear-search').onclick=()=>{searchText='';searchOpen=false;drawHistory();};
 }
 filter();
 list.querySelectorAll('[data-conversation]').forEach(b=>b.onclick=action(async()=>{
  const c=await personalApi('conversation?id='+encodeURIComponent(b.dataset.conversation));
  if(!b.isConnected)return;
  researchConversation=c;openResearch('chat');
 }));
}
function drawDesk(active){
 const rail=$('#rail'),head=$('#desk-head'),presenting=document.body.classList.contains('presenting');
 $('#desk').inert=false;
 if(active==='console'){rail.replaceChildren();head.replaceChildren();return;}
 const name=personal?.user.profile.display_name||personal?.user.username;
 const link=([key,label,image])=>`<button class="rail-link" data-personal-tab="${key}" ${(active==='research'?researchTab:active)===key?'aria-current="page"':''}>${icon(image)}${label}</button>`;
 rail.innerHTML=`<div class="rail-top"><button class="yx-brand" data-personal-tab="chat">${mark('rail')}研序</button>${toolButton('fold','收起侧栏','rail')}</div>
 <div class="rail-content">
 <button id="personal-new" class="rail-link">${icon('new',20)}开启新对话</button>
 <button id="find-chat" class="rail-link">${icon('search')}搜索对话<kbd>Ctrl K</kbd></button>
 <nav aria-label="科研工具"><div class="rail-label">科研工具</div>${navTools.map(link).join('')}</nav>
 <nav aria-label="师生协作"><div class="rail-label">师生协作</div>${link(['direction','我的研究方向','spark'])}${link(['mentor','导师页','people'])}${consoleAccess.console&&consoleAccess.host?link(['usage','Token 用量','chart'])+link(['host','主机 API','console']):''}</nav>
 <section id="history-list"></section></div>
 <div class="rail-foot">${personal?link(['memory','研究记忆','brain']):''}
 ${consoleAccess.console?link(['console','控制台','console']):''}
 <button class="rail-link identity" data-personal-tab="${personal?'profile':'login'}"><span class="user-orb">${name?esc([...name][0]):icon('user',18)}</span><span>${esc(name||'登录 / 注册')}</span>${icon('right',16)}</button></div>`;
 const current=personal?.projects.find(p=>p.id===researchProject);
 head.innerHTML=`${toolButton('unfold','展开侧栏','rail')}
 <div class="project-picker">
 ${active!=='research'?'':current&&!presenting?`${icon('folder',18)}
 <label title="${esc(current.description)}"><span>${esc(current.title)}</span>${icon('down',15)}
 <select id="personal-project" aria-label="选择项目">${personal.projects.map(p=>`<option value="${esc(p.id)}" ${p.id===researchProject?'selected':''}>${esc(p.title)}</option>`).join('')}</select></label>
 ${toolButton('personal-project-new','新建项目','plus')}`:'科研空间'}
 ${active==='weekly'?'周报制作':active==='meeting'?'组会记录':''}</div>
 ${presenting&&active==='research'&&researchTab==='chat'&&!researchConversation?'<button id="sample-mode">离线示例</button>':''}
 <button id="present-mode" aria-pressed="${presenting}" title="${presenting?'Esc 退出演示':'收起侧栏，放大正文'}">${icon(presenting?'exit':'focus',16)}${presenting?'退出演示':'演示模式'}</button>`;
 drawHistory();
 $('#fold').onclick=$('#unfold').onclick=$('#rail-shade').onclick=toggleRail;
 $('#present-mode').onclick=present;
 if($('#sample-mode'))$('#sample-mode').onclick=previewConversation;
 $('#personal-new').onclick=async()=>{
  if(onResearch()&&researchTab==='chat'&&!researchConversation&&researchInputs[draftId()]){
   if(!await inlineAction('清空这份未发送的草稿，重新开始？',{ok:'清空草稿',anchor:$('#personal-new')}))return;
   delete researchInputs[draftId()];delete modes[draftId()];delete gxAssets[draftId()];
  }
  freshChat();
 };
 $('#find-chat').onclick=openSearch;
 rail.querySelectorAll('[data-personal-tab]').forEach(b=>b.onclick=()=>{
  const key=b.dataset.personalTab;
  if(key==='host'||key==='usage'){view='console';tab=key==='usage'?'usage':'settings';render();return;}if(!personal&&['weekly','meeting'].includes(key)){openResearch(key);return;}if(['weekly','meeting','console'].includes(key))nav(key);else openResearch(key);
 });
 if($('#personal-project')){
  $('#personal-project').onchange=e=>{
   researchProject=e.target.value;researchConversation=null;showArchived=searchOpen=false;searchText='';
   openResearch(researchTab);
  };
  $('#personal-project-new').onclick=action(async()=>{
   const title=await inlineAction('新项目名称',{value:'',ok:'创建项目'});
   if(!title)return;
   const p=await personalApi('project',{title});await refreshPersonal();
   researchProject=p.id;freshChat();
  });
 }
}
function loginPage(box){
 box.innerHTML=`<div class="sign-in">${mark('login')}<h1>登录研序</h1>
 <p class="fine">继续你的对话和研究项目。</p>
 <form id="personal-login"><label class="field"><span>用户名</span><input required id="personal-username" autocomplete="username"></label>
 <label class="field"><span>密码</span><input required id="personal-password" type="password" autocomplete="current-password"></label>
 <p id="personal-status" role="status">${esc(workspaceWarning)}</p>
 <div class="row-actions"><button class="black-button" id="personal-signin">登录</button><button type="button" id="personal-register" class="outline-button">在本机创建账号</button></div></form>
 <p class="fine">新密码至少 10 位。请在本机登录，使用独立密码。</p></div>`;
 const form=$('#personal-login'),status=$('#personal-status');
 async function submit(register){
  if(!form.reportValidity())return;
  const b={username:$('#personal-username').value,password:$('#personal-password').value};
  const buttons=form.querySelectorAll('button');buttons.forEach(b=>b.disabled=true);
  try{
   if(register){
    await personalApi('register',b);status.textContent='账号已创建，请点击登录。';return;
   }
   await personalApi('login',b);sessionChanged();personalGeneration++;
   await refreshConsoleAccess();await refreshPersonal();
   if(researchInputs['new:'])researchInputs[draftId()]=researchInputs['new:'];
   modes[draftId()]=modes['new:'];delete researchInputs['new:'];delete modes['new:'];
   const dest=sessionStorage.getItem('yanxu-console-return');sessionStorage.removeItem('yanxu-console-return');
   if(!form.isConnected){drawDesk(currentDesk());return;}
   if(consoleAccess.console&&/^#console(?:\/|$)/.test(dest||''))location.hash=dest;
   else if(loginNext==='search'){openResearch('chat');openSearch();}
   else if(['weekly','meeting'].includes(loginNext)){const dest=loginNext;loginNext='chat';nav(dest);}else openResearch(loginNext);
  }catch(err){status.textContent=err.message;}
  finally{buttons.forEach(b=>b.disabled=false);}
 }
 form.onsubmit=e=>{e.preventDefault();submit(false);};
 $('#personal-register').onclick=()=>submit(true);
}
function researchPage(taskOptions={}){
 if(!onResearch())return;
 cancelInline();closeReader();drawDesk('research');
 const root=$('#root'),isChat=researchTab==='chat';
 root.innerHTML=`<section id="personal-main" class="${isChat?'chat-stage':'tool-stage'}"></section>`;
 root.scrollTop=0;
 if(!isChat){
  const back=document.createElement('button');back.className='return-chat';back.innerHTML=icon('back',16)+'返回对话';back.onclick=()=>openResearch('chat');
  $('#personal-main').replaceChildren();$('#personal-main').before(back);
 }
 const box=$('#personal-main');
 if(isChat)chatPanel(box);
 else if(!personal)loginPage(box);
 else if(researchTab==='tasks')taskPanel(taskOptions);
 else if(researchTab==='direction'||researchTab==='mentor')guidancePanel(researchTab==='mentor',taskOptions.chosen,taskOptions.week);
 else if(researchTab==='assets')assetsPanel();
 else if(researchTab==='profile'){
  profilePanel();
  box.insertAdjacentHTML('beforeend','<button class="outline-button" id="personal-logout">退出登录</button>');
  $('#personal-logout').onclick=action(async()=>{
   if(researchSending.size&&!await inlineConfirm('还有回答在运行，退出后主机仍可能完成保存。确定退出？'))return;
   await personalApi('logout',{});sessionChanged();resetResearch();researchPage();
  });
 }else if(researchTab==='memory')memoryPanel();
 else if(researchTab==='library')libraryPanel();
 else if(researchTab==='forms')formsPanel();
 else if(researchTab==='papers')papersPanel();
 showBusinessTestNotice();
}
function messageHtml(m){
 const mine=m.role==='user';
 return `<article class="turn ${mine?'mine':'answer'}">
 ${mine?'':`<div class="assistant-name">${mark('msg-'+esc(m.id))}研序</div>`}
 <div class="message-text">${mine?esc(m.content):answerHtml(m.content)}</div>
 ${personalCitations(m.result?.citations||[])}
 ${m.result?.origin==='task_checkpoint'?`<button class="outline-button" data-open-task="${esc(m.result.task_id)}">查看文献任务进度</button>`:''}
 <div class="message-tools">${!mine&&m.id===researchConversation?.messages.at(-1)?.id&&!researchConversation.archived&&!researchSending.has(researchConversation.id)?'<button data-follow="0">举个例子</button><button data-follow="1">核对依据</button><button data-follow="2">拆成周计划</button>':''}<button data-copy="${esc(m.id)}" aria-label="复制" title="复制">${icon('copy',16)}</button>
 <button data-remember="${esc(m.id)}" title="保存到研究记忆">${icon('brain',16)}记忆</button></div></article>`;
}
function chatPanel(box){
 const c=researchConversation,id=draftId(),waiting=researchSending.has(id),question=researchInputs[id]||'';
 const start=!c,task=modes[id]==='tasks';
 box.classList.toggle('new-thread',start);
 box.innerHTML=`${c?`<div class="convo-title"><h1>${esc(c.title)}</h1>
 <details class="yx-menu"><summary aria-label="管理对话">${icon('menu',22)}</summary><div>
 <button id="personal-rename">重命名</button><button id="personal-pin">${c.pinned?'取消置顶':'置顶'}</button>
 <button id="personal-archive">${c.archived?'取消归档':'归档'}</button><button id="personal-reload">载入最新版本</button>
 <button id="personal-delete">删除对话</button></div></details></div>
 <div class="turns"><div class="chat-width" aria-live="polite">${c.messages.map(messageHtml).join('')}
 ${waiting?`<article class="turn mine"><div class="message-text">${esc(question)}</div></article><div class="assistant-name">${mark('thinking')}正在整理思路…</div>`:''}</div></div>`:''}
 <div class="chat-width launch">
 ${start?`<div class="greeting"><h1>${mark('welcome')}<span>你好，我是<em>研序</em></span></h1><p>直接提问，或选一个研究任务，我带你一步步完成。</p></div>`:''}
 ${c?.archived?'<button class="outline-button" id="resume-thread">取消归档后继续对话</button>':`<form id="personal-chat">
  ${gxAssets[id]?'<div class="gx-ref">已选组内片段 · '+esc(gxAssets[id].citation)+' <button type="button" id="gx-detach">移除</button></div>':''}
 <textarea id="personal-question"  rows="2" aria-label="向研序提问" placeholder="输入你的科研问题，或粘贴文献内容…" maxlength="6000" ${waiting?'disabled':''}>${waiting?'':esc(question)}</textarea>
 <div class="chat-bar">
 <button type="button" data-mode="chat" ${waiting?'disabled':''}>${icon('spark',17)}科研问答</button>
 <button type="button" data-mode="tasks" ${waiting?'disabled':''}>${icon('search',17)}文献检索</button>
 <span class="char-count"></span>${toolButton('attach-text','添加文本文件（TXT、MD、CSV）','clip')}<input id="text-file" type="file" accept=".txt,.md,.csv" hidden>
 <button class="send" aria-label="发送" title="发送（Enter） · 换行（Shift + Enter）" ${waiting?'disabled':''}>${icon('send',23)}</button>
 </div>
 <div id="cloud-consent" hidden><label><input type="checkbox" id="personal-cloud">允许本次云端调用，可能产生费用。</label>
 <p>发送内容：问题、相关对话与七天摘要、任务进度、个人偏好、已确认记忆、相关论文概述及选中的资料片段。</p>
 <label><input type="checkbox" id="gx-cloud">同时发送${gxAssets[id]?'选中的组内片段':'组内知识库中匹配的片段（最多 4 条）'}</label>
 <div class="row-actions"><button type="button" class="outline-button" id="cloud-cancel">取消</button><button id="cloud-send" class="black-button" disabled>确认发送</button></div></div></form>`}
 ${start?`<div class="ideas">${quickPrompts.map(([i,t,color],idx)=>`<button data-prompt="${idx}"><span style="color:${color}">${icon(i,18)}</span>${t}</button>`).join('')}</div>`:''}
 <div id="gx-help"></div></div><div class="ai-note">Enter 发送　·　Shift + Enter 换行</div>`;
 if(c){
  bindThread(box,c);
  const scroll=box.querySelector('.turns');
  const last=scroll.querySelector('.turn.answer:last-child');
  scroll.scrollTop=scroll.scrollHeight;
  if(last&&last.offsetHeight>scroll.clientHeight)last.scrollIntoView({block:'start'});
 }
 const form=$('#personal-chat');if(!form)return;
 const input=$('#personal-question'),consent=$('#cloud-consent'),cloud=$('#personal-cloud');
 function resetConsent(){cloud.checked=false;$('#gx-cloud').checked=false;consent.hidden=true;$('#cloud-send').disabled=true;}
 function adjust(){
  input.style.height='auto';input.style.height=input.scrollHeight+'px';
  box.querySelector('.send').disabled=waiting||!input.value.trim();
  box.querySelector('.char-count').textContent=input.value.length>=5500?input.value.length+'/6000':'';
 }
 input.oninput=()=>{researchInputs[id]=input.value;resetConsent();adjust();};
 input.onkeydown=e=>{
  if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();form.requestSubmit();}
 };
 function setMode(mode){
  resetConsent();modes[id]=mode;
  box.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.mode===mode));
  input.placeholder=mode==='tasks'?'输入研究主题，查找近五年文献并整理成表格…':'输入你的科研问题，或粘贴文献内容…';
  $('#attach-text').hidden=mode==='tasks';
 }
 box.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>{setMode(b.dataset.mode);input.focus();});
 setMode(task?'tasks':'chat');adjust();
 guidedChat(box,c,id,input,setMode);
 $('#attach-text').disabled=waiting;
 $('#attach-text').onclick=()=>$('#text-file').click();
 $('#text-file').onchange=action(async()=>{
  const picker=$('#text-file'),file=picker.files[0];picker.value='';if(!file)return;
  if(!/\.(txt|md|csv)$/i.test(file.name))return toast('仅支持 TXT、MD、CSV。论文文件请使用「论文速览」。');
  if(file.size>24000)return toast('内容超过 6000 字，请选取相关段落粘贴');
  const content='\n'+file.name+'：\n'+await file.text();
  if(!form.isConnected||input.disabled)return;
  if(input.value.length+content.length>6000)return toast('内容超过 6000 字，请选取相关段落粘贴');
  input.value+=content;input.oninput();input.focus();
 });
 $('#cloud-cancel').onclick=()=>{resetConsent();input.focus();};
 cloud.onchange=()=>$('#cloud-send').disabled=!cloud.checked;
 form.onsubmit=async e=>{
  e.preventDefault();
  const q=input.value.trim();if(!q||waiting||input.disabled)return;
  if(!personal)return openResearch('login');
  const literature=modes[id]==='tasks'||(!gxAssets[id]&&literatureIntent(q));
  if(!literature&&!cloud.checked){consent.hidden=false;cloud.focus();consent.scrollIntoView({block:'nearest'});return;}
  const useAssets=$('#gx-cloud').checked,assetId=gxAssets[id]?.chunk_id;
  if(literature&&assetId)return toast('引用组内资料时请使用科研问答，或先移除片段');
  if(!literature&&assetId&&!useAssets)return toast('请勾选发送组内片段，或先移除选中的片段');
  resetConsent();form.inert=true;input.disabled=true;
  try{
   let thread=c;
   if(!thread){
    thread=await personalApi('conversation/create',{title:[...q.split('\n')[0]].slice(0,36).join(''),project_id:researchProject});
    personal.conversations.unshift(thread);
    if(!form.isConnected){drawHistory();return;}
    researchConversation=thread;showArchived=false;delete researchInputs[id];delete modes[id];
   }
   researchInputs[thread.id]=q;
   if(thread.id!==id&&gxAssets[id]){gxAssets[thread.id]=gxAssets[id];delete gxAssets[id];}
   if(literature){
    modes[thread.id]='chat';
    openResearch('tasks',{seed:topicHint(q)||q.slice(0,128),origin:{conversation_id:thread.id,conversation_revision:thread.revision,question:q}});
   }else await sendQuestion(thread,q,useAssets,assetId);
  }catch(err){toast(err.message);}
  finally{form.inert=false;input.disabled=false;}
 };
}
async function sendQuestion(c,question,useAssets,assetId){
 const gen=personalGeneration;
 researchSending.add(c.id);researchPage();
 try{
  const updated=await personalApi('chat',{conversation_id:c.id,revision:c.revision,question,confirm_cloud:true,use_assets:useAssets,asset_id:assetId});
  delete researchInputs[c.id];delete gxAssets[c.id];
  if(researchConversation?.id===c.id)researchConversation=updated;
  await refreshPersonal();
 }catch(err){if(gen===personalGeneration)toast(err.message);}
 finally{
  researchSending.delete(c.id);
  if(gen===personalGeneration){
   if(onResearch()&&researchTab==='chat'&&researchConversation?.id===c.id)researchPage();
   else drawHistory();
  }
 }
}
function bindThread(box,c){
 const update=async changes=>{
  const updated=await personalApi('conversation/update',{id:c.id,revision:c.revision,...changes});
  await refreshPersonal();if(!box.isConnected)return;
  researchConversation=updated;showArchived=!!updated.archived;researchPage();
 };
 const menu=box.querySelector('details.yx-menu');
 menu.querySelectorAll('button').forEach(b=>{
  b.disabled=researchSending.has(c.id);b.addEventListener('click',()=>menu.open=false);
 });
 $('#personal-rename').onclick=action(async()=>{
  const title=await inlineAction('对话名称',{value:c.title,anchor:menu,ok:'保存'});
  if(title)await update({title});
 });
 $('#personal-pin').onclick=action(()=>update({pinned:!c.pinned}));
 $('#personal-archive').onclick=action(()=>update({archived:!c.archived}));
 if($('#resume-thread'))$('#resume-thread').onclick=action(()=>update({archived:false}));
 $('#personal-reload').onclick=action(async()=>{
  const next=await personalApi('conversation?id='+encodeURIComponent(c.id));
  if(box.isConnected){researchConversation=next;researchPage();}
 });
 $('#personal-delete').onclick=action(async()=>{
  if(!await inlineAction('删除整段对话和由这些消息提取的记忆？无法撤销。',{ok:'确认删除',anchor:menu}))return;
  await personalApi('conversation/delete',{id:c.id,revision:c.revision,confirmed:true});
  await refreshPersonal();delete researchInputs[c.id];if(box.isConnected)freshChat();
 });
 const find=id=>c.messages.find(m=>m.id===id);
 box.querySelectorAll('[data-open-task]').forEach(b=>b.onclick=()=>openResearch('tasks',{prefer:b.dataset.openTask}));
 box.querySelectorAll('[data-copy]').forEach(b=>b.onclick=action(async()=>{
  await navigator.clipboard.writeText(find(b.dataset.copy).content);toast('已复制');
 }));
 box.querySelectorAll('[data-remember]').forEach(b=>b.onclick=action(async()=>{
  const msg=find(b.dataset.remember);
  const content=await inlineAction('编辑候选记忆，在「研究记忆」确认后才会用于回答。',{value:msg.content.slice(0,2000),multiline:true,ok:'保存候选'});
  if(!content)return;
  await personalApi('memory/propose',{project_id:researchProject,source_message:msg.id,text:content});
  await refreshPersonal();toast('已保存到「研究记忆」，待确认');
 }));
 bindPersonalCitations();
}
function chooseProject(){if(!personal.projects.some(p=>p.id===researchProject))researchProject=personal.projects[0]?.id||'';}
async function refreshPersonal(){
 const previous=personal?.user.id;
 personal=await personalApi('state');chooseProject();
 if(previous!==personal.user.id){
  weeklySlots={};weeklyRecord=null;weeklyReport=weeklyStatus='';meetingRecord=null;meetingList=[];meetingStatus='';
  weeklySource=meetingSource=businessTestMode()?'mock':'submitted';
  meetingDraft={text:'',question:'',speaker:'',editing:null,tasks:{},cloud:false};
  restoreWeekly();await restoreMeeting();
 }
}
function personalCitations(items){return items.length?`<div class="citations">${items.map(x=>x.source_type==='group'?`<button class="cite" data-group-source="${esc(x.chunk_id)}">${esc(x.citation)} · 组内原文</button>`:x.source_type==='paper_digest'?`<button class="cite" data-paper-open="${esc(x.paper_id)}">${esc(x.chunk_id)} / ${esc(x.title)} · 论文概述</button>`:x.source_type==='activity'?`<button class="cite" data-activity="${esc(x.record_id)}" data-activity-project="${esc(x.project_id)}">${esc(x.chunk_id)} / ${esc(x.title)} · ${esc(x.date)} · 用户提供的历史原稿 ↗</button>`:citations([x])).join('')}</div>`:'';}
function bindPersonalCitations(){bindPaperOpen();document.querySelectorAll('[data-group-source]').forEach(b=>b.onclick=action(async()=>{const r=await personalApi('assets/search',{code:b.dataset.groupSource});const x=r.items[0];if(!x)throw Error('该资料已停用');if(b.isConnected)openReader('<h2>'+esc(x.citation)+'</h2><div class="gx-pre">'+esc(x.text)+'</div>');}));document.querySelectorAll('[data-activity]').forEach(b=>b.onclick=action(async()=>{const d=await personalApi('record?'+new URLSearchParams({id:b.dataset.activity,project_id:b.dataset.activityProject}));if(b.isConnected)showPersonalRecord(d);}));}
function showPersonalRecord(d){openReader(`<h2>${esc(d.title)}</h2><p class="fine">${esc(d.occurred_at)} · ${esc(d.metadata.recording_type)} · 项目原稿<br>原始路径：${esc(d.source_path)}<br>导入：${esc(d.imported_at)} · 资料库保留至 ${esc(d.expires_at)}</p><button id="personal-record-download" class="outline-button">下载原稿 Markdown ↓</button><pre class="personal-record">${esc(d.body)}</pre>`);$('#personal-record-download').onclick=()=>downloadCollab(d.body,d.title.replace(/[\\/:*?"<>|]/g,'_')+'.md','text/markdown');}
function profilePanel(){const p=personal.user.profile;$('#personal-main').innerHTML=`<h1>个人偏好</h1><p class="fine">设置研序如何称呼你、如何组织回答。</p><form id="personal-profile">${[['display_name','显示名称'],['discipline','身份与学科'],['interests','长期研究兴趣'],['preferences','回答与文档偏好']].map(([k,l])=>field(l,'user-'+k,p[k]||'',k==='display_name'?'input':'textarea')).join('')}<button class="black-button">确认保存画像</button></form><div class="row-actions"><button id="personal-export" class="outline-button">导出我的对话、画像与记忆 ↓</button></div>`;$('#personal-profile').onsubmit=async e=>{e.preventDefault();try{const b={confirmed:true};for(const k of Object.keys(p))if($('#user-'+k))b[k]=$('#user-'+k).value;await personalApi('profile',b);await refreshPersonal();if(e.target.isConnected)drawDesk('research');toast('画像已保存');}catch(err){toast(err.message);}};$('#personal-export').onclick=action(async()=>{const d=await personalApi('export');downloadCollab(JSON.stringify(d,null,2),'研序-个人数据.json','application/json');});}
function memoryPanel(){const memories=personal.memories.filter(m=>!m.project_id||m.project_id===researchProject);$('#personal-main').innerHTML=`<h1>研究记忆</h1><p class="fine">确认后的记忆会用于后续回答。</p><form id="personal-memory-create">${field('记忆内容','memory-text','','textarea')}<label class="archive-toggle"><input type="checkbox" id="memory-global">所有项目通用</label><button class="outline-button">添加记忆</button></form><div class="memory-cards">${memories.map(m=>`<article class="memory-card"><span>${m.status==='active'?'已确认':'待确认候选'} · ${m.project_id?'当前项目':'个人通用'}</span><p>${esc(m.text)}</p><small>${esc(m.updated_at)} · ${m.source_message?'来自本人的对话消息':'手动录入'}</small><div class="row-actions">${m.status==='candidate'?`<button class="outline-button" data-memory-confirm="${esc(m.id)}">确认记住</button>`:''}<button class="table-link" data-memory-edit="${esc(m.id)}">编辑</button><button class="table-link" data-memory-delete="${esc(m.id)}">删除</button></div></article>`).join('')||'<p class="fine">暂无长期记忆。</p>'}</div>`;
 addLayerInspector($('#personal-main'),memories);
 $('#personal-memory-create').onsubmit=async e=>{e.preventDefault();try{await personalApi('memory/propose',{text:$('#memory-text').value,project_id:$('#memory-global').checked?'':researchProject});await refreshPersonal();if(onResearch()&&researchTab==='memory')memoryPanel();}catch(err){toast(err.message);}};
 for(const op of ['confirm','edit','delete'])document.querySelectorAll('[data-memory-'+op+']').forEach(b=>b.onclick=action(async()=>{const id=b.dataset['memory'+op[0].toUpperCase()+op.slice(1)];const m=memories.find(x=>x.id===id);let body={id,action:op,confirmed:true};if(op==='edit'){const t=await inlineAction('修改后重新作为候选，确认后才用于回答',{value:m.text,multiline:true});if(!t?.trim())return;body.text=t;}else if(!await inlineConfirm(op==='delete'?'删除这条记忆？':'确认这条信息准确且值得长期记住？'))return;await personalApi('memory/action',body);await refreshPersonal();if(onResearch()&&researchTab==='memory')memoryPanel();}));
}
async function libraryPanel(){const box=$('#personal-main');box.innerHTML='<h1>项目资料</h1><p class="fine">正在读取…</p>';try{const d=await personalApi('library?project_id='+encodeURIComponent(researchProject));if(!box.isConnected||researchTab!=='library')return;box.innerHTML=`<h1>项目资料</h1><p class="fine">按原稿日期查看本项目的资料。</p>${d.items.map(x=>`<button class="library-card" data-record="${esc(x.id)}"><strong>${esc(x.title)}</strong><span>${esc(x.occurred_at)} · ${esc(x.person)} · ${esc(x.metadata.recording_type)}</span><small>资料库保留至 ${esc(x.expires_at.slice(0,10))}</small></button>`).join('')||'<p class="fine">暂无项目资料。</p>'}`;box.querySelectorAll('[data-record]').forEach(b=>b.onclick=action(async()=>{const record=await personalApi('record?'+new URLSearchParams({id:b.dataset.record,project_id:researchProject}));if(b.isConnected)showPersonalRecord(record);}));}catch(e){if(box.isConnected)box.innerHTML=`<p class="fine">${esc(e.message)}</p>`;}}

// Presentation-only example. It never becomes a conversation or a source of research context.
const presentationSteps=[
 ['想研究城市绿道的热舒适度，怎么把选题缩小到一个可验证的问题？',
  '可以先聚焦一个变量：**树荫覆盖率**。\n\n### 建议的研究问题\n在同一条绿道上，夏季午后树荫覆盖率较高的路段，行人的热感觉评分是否更低？\n\n### 先做一组配对观察\n- 选择两段长度、铺装和周边环境相近，但树荫覆盖率不同的路段。\n- 同时记录环境条件和行人的主观评分，并在多个日期重复观察。\n- 先报告两段之间的差异。仅凭观察数据，还不能把差异归因于树荫。'],
 ['现场记录表里要放哪些字段？',
  '每次观察用一行，按路段和时间配对。可以从下面四组字段开始。\n\n| 字段 | 记录方式 | 用途 |\n|---|---|---|\n| 路段与时间 | 路段编号、日期、时段 | 匹配同一轮观察 |\n| 树荫覆盖率 | 统一取样位置和计算方法 | 比较遮荫程度 |\n| 环境条件 | 气温、湿度、风速 | 检查背景差异 |\n| 热感觉 | 使用同一套量表记录评分 | 比较主观感受 |\n\n先做一次小规模试记，检查漏填项，再确定正式表格。']
];
function previewConversation(){
 if($('#sample-turns'))return;
 openReader(`<div class="preview-head">${mark('preview')}<strong>研序</strong><span>绿道热舒适研究</span></div><div id="sample-turns"></div><div id="sample-actions"></div>`);
 const turns=$('#sample-turns'),controls=$('#sample-actions');
 function step(i){
  const [q,a]=presentationSteps[i];
  turns.insertAdjacentHTML('beforeend',`<article class="turn mine"><div class="message-text">${esc(q)}</div></article>
   <article class="turn answer"><div class="assistant-name">${mark('example'+i)}研序</div><div class="message-text">${answerHtml(a)}</div></article>`);
  const next=presentationSteps[i+1];
  controls.innerHTML=`<button class="outline-button">${next?'继续追问：'+esc(next[0]):'返回科研对话'}${icon('right',16)}</button>`;
  controls.firstChild.onclick=()=>next?step(i+1):closeReader();
  if(i){turns.children[i*2].scrollIntoView({block:'start'});}
 }
 step(0);
}

// Render supported text structure only. All model output is escaped; never interpret HTML or links.
function answerHtml(text){
 const lines=String(text).split(/\r?\n/),parts=[];
 const inline=s=>esc(s).replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>');
 const cells=line=>line.trim().slice(1,-1).split('|').map(x=>inline(x.trim()));
 const tableLine=s=>/^\s*\|.+\|\s*$/.test(s||'');
 for(let i=0;i<lines.length;i++){
  const line=lines[i];
  if(tableLine(line)&&tableLine(lines[i+1])&&cells(lines[i+1]).every(v=>/^:?-{3,}:?$/.test(v))){
   const row=(s,tag)=>'<tr>'+cells(s).map(v=>'<'+tag+'>'+v+'</'+tag+'>').join('')+'</tr>';
   const header=row(line,'th'),body=[];i++;
   while(tableLine(lines[i+1]))body.push(row(lines[++i],'td'));
   parts.push('<div class="answer-grid"><table><thead>'+header+'</thead><tbody>'+body.join('')+'</tbody></table></div>');
  }else if(/^#{1,4} /.test(line))parts.push('<strong class="turn-section">'+inline(line.replace(/^#+ /,''))+'</strong>');
  else if(/^[-*] /.test(line))parts.push('•  '+inline(line.slice(2)));
  else parts.push(inline(line));
 }
 return parts.join('\n');
}
