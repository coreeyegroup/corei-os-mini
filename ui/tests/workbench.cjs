const {JSDOM}=require('jsdom');
const fs=require('fs');
const path=require('path');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'../..');
const html=fs.readFileSync(path.join(root,'ui/dist/index.html'),'utf8');
const entry=html.match(/src="([^" ]+\.js)"/)[1].replace(/^\//,'');
const js=fs.readFileSync(path.join(root,'ui/dist',entry),'utf8');
const tick=()=>new Promise(r=>setTimeout(r,40));
(async()=>{
 const dom=new JSDOM('<html><body><div id="root"></div></body></html>',{url:'https://corei-os-mini.coreeye.in',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;const errors=[];w.addEventListener('error',e=>errors.push(e.message));
 w.HTMLElement.prototype.scrollIntoView=function(){};
 w.fetch=async()=>({ok:true,json:async()=>({project_id:'corei-os-mini',contract_version:2,release:'test',database_connected:false,demo_enabled:false,capabilities:[]})});
 w.eval(js);await tick();
 const buttons=()=>[...w.document.querySelectorAll('button')];
 const click=(text)=>{const b=buttons().find(b=>b.textContent.trim()===text||b.querySelector(':scope > span:nth-child(2)')?.textContent===text);assert.ok(b,'button '+text);b.click();};
 assert.match(w.document.body.textContent,/Overview/);
 const skip = w.document.querySelector('.skip-workspace');
 skip.focus();
 skip.click();
 assert.equal(w.document.activeElement.id, 'workspace-content');
 assert.ok(w.document.querySelector('.explorer.sidebar'),'side bar open by default');assert.ok(w.document.querySelector('.bottom.toolbox'),'toolbox open by default');
 click('Window');await tick();click('Four groups');await tick();
 assert.equal(w.document.querySelectorAll('.group').length,4);
 assert.equal(JSON.parse(w.localStorage.getItem('corei-os-mini.workstation.layout.v1')).groups.length,4);
 w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'b',ctrlKey:true,bubbles:true}));await tick();assert.equal(w.document.querySelector('.explorer'),null);
 w.document.querySelector('nav.activity button[aria-current=page]').click();await tick();assert.ok(w.document.querySelector('.explorer'),'domain rail reopens the Explorer');
 w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'j',ctrlKey:true,bubbles:true}));await tick();assert.equal(w.document.querySelector('.bottom.toolbox'),null);
 w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'j',ctrlKey:true,bubbles:true}));await tick();assert.ok(w.document.querySelector('.bottom.toolbox'));
 const sep=w.document.querySelector('[aria-label="Resize explorer"]');const before=Number(sep.getAttribute('aria-valuenow'));sep.dispatchEvent(new w.KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));await tick();assert.equal(Number(sep.getAttribute('aria-valuenow')),before+10);
 w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'p',ctrlKey:true,shiftKey:true,bubbles:true}));await tick();assert.ok(w.document.querySelector('[aria-label="Command palette"]'));
 const input=w.document.querySelector('[aria-label="Search commands"]');Object.getOwnPropertyDescriptor(w.HTMLInputElement.prototype,'value').set.call(input,'Two rows');input.dispatchEvent(new w.Event('input',{bubbles:true}));await tick();
 const opts=w.document.querySelectorAll('[role="option"]');assert.equal(opts.length,1);opts[0].click();await tick();assert.equal(w.document.querySelectorAll('.group').length,2);assert.equal(w.document.querySelector('.groups').style.flexDirection,'column');
 assert.equal(w.document.querySelector('[aria-label="Command palette"]'),null);
 // 1.35.1: Access sections are in Go to anything; developer-only ones only for the developer team
 const findCmd=async q=>{w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'p',ctrlKey:true,shiftKey:true,bubbles:true}));await tick();
   const i=w.document.querySelector('[aria-label="Search commands"]');Object.getOwnPropertyDescriptor(w.HTMLInputElement.prototype,'value').set.call(i,q);i.dispatchEvent(new w.Event('input',{bubbles:true}));await tick();
   const n=[...w.document.querySelectorAll('[role="option"]')].map(o=>o.textContent);w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await tick();return n;};
 assert.ok((await findCmd('Team (people)')).some(t=>t.includes('Access › Team (people)')),'Access › Team in Go to anything');
 assert.ok(!(await findCmd('Platform · Organisations')).some(t=>t.includes('Access ›')),'developer-only destinations hidden from a non-developer');
 click('Help');await tick();click('Keyboard shortcuts & workbench guide');await tick();assert.ok(w.document.querySelector('[aria-label="Workbench guide"]'));
 w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await tick();assert.equal(w.document.querySelector('[aria-label="Workbench guide"]'),null);

 for(const theme of ['Black','Dark Blue','White','Standard','COREI Orbit']) {
   click('View');await tick();click('Color theme: '+theme);await tick();
   assert.equal(w.document.documentElement.dataset.theme,theme);
   assert.equal(JSON.parse(w.localStorage.getItem('corei-os-mini.appearance.v1')).theme,theme);
 }
 click('View');await tick();click('Zoom in (text size)');await tick();assert.equal(w.document.documentElement.style.getPropertyValue('--ui-size'),'14px');
 click('View');await tick();click('Status bar');await tick();assert.equal(w.document.querySelector('footer'),null);
 click('View');await tick();click('Status bar');await tick();assert.ok(w.document.querySelector('footer'));
 click('View');await tick();click('Wrapped tabs');await tick();assert.ok(w.document.querySelector('.wrap-tabs'));
 const firstTab=w.document.querySelector('.tab');firstTab.dispatchEvent(new w.MouseEvent('contextmenu',{bubbles:true,clientX:20,clientY:20}));await tick();
 click('Pin tab');await tick();assert.ok(w.document.querySelector('[aria-label="Close Overview in group 1"]').disabled);
 assert.deepEqual(JSON.parse(w.localStorage.getItem('corei-os-mini.pins.v1')),['Overview']);
 firstTab.dispatchEvent(new w.MouseEvent('contextmenu',{bubbles:true}));await tick();click('Unpin tab');await tick();assert.equal(w.document.querySelector('[aria-label="Close Overview in group 1"]').disabled,false);
 click('Go');await tick();click('Open Strategies');await tick();
 click('Window');await tick();click('Close active tab');await tick();assert.equal(w.document.querySelector('[role="tab"][aria-selected="true"]').textContent.trim(),'Home');
 click('Window');await tick();click('Reopen last closed tab');await tick();assert.ok([...w.document.querySelectorAll('[role="tab"]')].some(t=>t.textContent==='Strategies'&&t.getAttribute('aria-selected')==='true'));
 console.log('PASS: five themes persist, font size, status toggle, wrapped tabs, tab context menu, pin protection, unpin and reopen.');

 const opened=[];w.open=(...args)=>{opened.push(args);return null;};
 w.document.querySelector('[aria-label="Open Strategies in new tab"]').click();
 w.document.querySelector('[aria-label="Open Strategies in new window"]').click();
 assert.equal(opened.length,2);assert.equal(new URL(opened[0][0]).searchParams.get('view'),'Strategies');
 assert.match(opened[0][2],/noopener/);assert.match(opened[1][2],/popup=yes/);
 // Plain Ctrl+P remains available to the browser.
 const printEvent=new w.KeyboardEvent('keydown',{key:'p',ctrlKey:true,bubbles:true,cancelable:true});w.dispatchEvent(printEvent);assert.equal(printEvent.defaultPrevented,false);
 // Removed views are gone from navigation; Configuration replaces them.
 click('Go');await tick();const navigate=w.document.body.textContent;assert.ok(!/Open Providers|Open Accounts|Open Instruments/.test(navigate));click('Open Configuration');await tick();
 w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await tick();
 assert.deepEqual(errors,[]);console.log('PASS: production bundle mounts; four groups persist; keyboard toggles; accessible resizing; filtered palette action; two-row layout; help closes; no runtime errors.');w.close();
 const detached=new JSDOM('<div id="root"></div>',{url:'https://corei-os-mini.coreeye.in/?view=Configuration&detached=1',runScripts:'outside-only',pretendToBeVisual:true});
 const dw=detached.window;dw.HTMLElement.prototype.scrollIntoView=function(){};
 dw.localStorage.setItem('corei-os-mini.workstation.layout.v1','main-layout-sentinel');
 dw.fetch=async(url)=>url.includes('operator/session')?{ok:false,status:401,json:async()=>({detail:'Sign in'})}:{ok:true,json:async()=>({project_id:'corei-os-mini',contract_version:2,release:'t',database_connected:false,demo_enabled:false,capabilities:[]})};
 dw.eval(js);await tick();await tick();
 assert.equal(dw.document.querySelectorAll('.group').length,1);
 assert.match(dw.document.querySelector('.view').textContent,/CONFIGURATION/);
 assert.equal(dw.localStorage.getItem('corei-os-mini.workstation.layout.v1'),'main-layout-sentinel');
 assert.equal(dw.document.querySelector('.explorer'),null);
 // A layout saved by an older release that still names removed views falls back to defaults.
 const old=new JSDOM('<div id="root"></div>',{url:'https://corei-os-mini.coreeye.in/',runScripts:'outside-only',pretendToBeVisual:true});const ow=old.window;ow.HTMLElement.prototype.scrollIntoView=function(){};
 ow.localStorage.setItem('corei-os-mini.workstation.layout.v1',JSON.stringify({version:1,workspace:'Research',activity:'Providers',groups:[['Providers']],active:['Providers'],focus:0,left:true,right:false,bottom:false,axis:'row',leftWidth:220,rightWidth:270,bottomHeight:180,maximized:false}));
 // 1.40.1: signed-out windows share one sign-up options / legal request per path (each open workspace has its own form).
 const pub={};const pf=async(url)=>{for(const k of ['signup/options','signup/legal'])if(url.includes(k))pub[k]=(pub[k]||0)+1;return dw.fetch(url);};
 const so=new JSDOM('<div id="root"></div>',{url:'https://corei-os-mini.coreeye.in/',runScripts:'outside-only',pretendToBeVisual:true});const sow=so.window;sow.HTMLElement.prototype.scrollIntoView=function(){};
 sow.localStorage.setItem('corei-os-mini.workstation.layout.v1',JSON.stringify({version:1,workspace:'Research',activity:'Intelligence',groups:[['Overview'],['Intelligence'],['Market data'],['Infrastructure']],active:['Overview','Intelligence','Market data','Infrastructure'],focus:0,left:false,right:false,bottom:false,axis:'row',leftWidth:220,rightWidth:270,bottomHeight:180,maximized:false}));
 sow.fetch=pf;sow.eval(js);for(let i=0;i<6;i++)await tick();
 assert.ok(sow.document.querySelectorAll('.cfg-signin').length>=1,'a sign-in form is shown');
 for(const k of ['signup/options','signup/legal'])assert.ok((pub[k]||0)<=1,`${k} requested ${pub[k]} times`);
 console.log(`PASS: signed out, ${sow.document.querySelectorAll('.cfg-signin').length} sign-in form(s) share one sign-up options and one legal request.`);sow.close();
 // 1.40.2: one GET per path on its way at a time; slow answers no longer pile up (panels share the pending request).
 const live={},peak={},asked={};const slow=async(url,o={})=>{const k=url.split('?')[0];asked[k]=(asked[k]||0)+1;live[k]=(live[k]||0)+1;peak[k]=Math.max(peak[k]||0,live[k]);
   await new Promise(r=>setTimeout(r,300));live[k]--;return dw.fetch(url,o);};
 const sl=new JSDOM('<div id="root"></div>',{url:'https://corei-os-mini.coreeye.in/',runScripts:'outside-only',pretendToBeVisual:true});const slw=sl.window;slw.HTMLElement.prototype.scrollIntoView=function(){};
 slw.localStorage.setItem('corei-os-mini.workstation.layout.v1',JSON.stringify({version:1,workspace:'Research',activity:'Intelligence',groups:[['Overview'],['Intelligence'],['Market data'],['Infrastructure']],active:['Overview','Intelligence','Market data','Infrastructure'],focus:0,left:true,right:false,bottom:false,axis:'row',leftWidth:220,rightWidth:270,bottomHeight:180,maximized:false}));
 slw.fetch=slow;slw.eval(js);for(let i=0;i<40;i++)await tick();
 const crowded=Object.entries(peak).filter(([,n])=>n>1);
 assert.deepEqual(crowded,[],`same GET on its way more than once: ${JSON.stringify(crowded)}`);
 assert.ok((asked['/api/operator/session']||0)>=1);
 console.log(`PASS: slow answers: ${Object.keys(peak).length} paths, never two of the same GET on their way at once.`);slw.close();
 // 1.40.3: tabs in the background load nothing until shown; showing one loads it.
 const bgAsked=[];const bgf=async(url,o={})=>{bgAsked.push(url.split('?')[0]);return sw0fetch(url,o);};
 const sw0fetch=async(url)=>url.includes('operator/session')?{ok:true,status:200,json:async()=>({username:'u',roles:['ADMIN','TRADING_OPS','RISK_APPROVER']})}:{ok:true,status:200,json:async()=>({items:[],project_id:'corei-os-mini',contract_version:2,release:'t',database_connected:false,demo_enabled:false,capabilities:[],kinds:{}})};
 const bg=new JSDOM('<div id="root"></div>',{url:'https://corei-os-mini.coreeye.in/',runScripts:'outside-only',pretendToBeVisual:true});const bgw=bg.window;bgw.HTMLElement.prototype.scrollIntoView=function(){};
 bgw.localStorage.setItem('corei-os-mini.workstation.layout.v1',JSON.stringify({version:1,workspace:'Research',activity:'Overview',groups:[['Overview','Risk','Post-trade','Portfolio']],active:['Overview'],focus:0,left:false,right:false,bottom:false,axis:'row',leftWidth:220,rightWidth:270,bottomHeight:180,maximized:false}));
 bgw.fetch=bgf;bgw.eval(js);for(let i=0;i<10;i++)await tick();
 for(const k of ['/api/trading/risk/cockpit','/api/trading/posttrade/overview','/api/trading/portfolio/accounts'])assert.ok(!bgAsked.includes(k),`background tab loaded ${k}`);
 const riskTab=[...bgw.document.querySelectorAll('[role="tab"]')].find(t=>/^\s*Risk/.test(t.textContent));assert.ok(riskTab,'Risk tab');
 riskTab.dispatchEvent(new bgw.MouseEvent('click',{bubbles:true}));for(let i=0;i<10;i++)await tick();
 assert.ok(bgAsked.includes('/api/trading/risk/cockpit'),'showing Risk loads it');
 console.log(`PASS: background tabs load nothing until shown (${new Set(bgAsked).size} paths after opening Risk).`);bgw.close();
 ow.fetch=dw.fetch;ow.eval(js);await tick();await tick();assert.ok(ow.document.querySelector('nav.activity [aria-label="Overview"][aria-current="page"]'));
 // A panel link opens that panel alone in a detached window.
 const dp=new JSDOM('<div id="root"></div>',{url:'https://corei-os-mini.coreeye.in/?view=Risk&section=limits&detached=1',runScripts:'outside-only',pretendToBeVisual:true});
 const pw=dp.window;pw.HTMLElement.prototype.scrollIntoView=function(){};
 pw.fetch=async(url)=>url.includes('operator/session')?{ok:true,status:200,json:async()=>({username:'u',roles:['ADMIN']})}:{ok:true,status:200,json:async()=>({items:[],project_id:'corei-os-mini',contract_version:2,release:'t',database_connected:false,demo_enabled:false,capabilities:[],kinds:{}})};
 pw.eval(js);for(let i=0;i<8;i++)await tick();
 assert.equal(pw.document.querySelector('.cfg-nav [aria-current="page"]').textContent,'Limits','the linked panel opens alone');
 assert.equal(pw.document.querySelectorAll('.group').length,1);dp.window.close();
 console.log('PASS: window actions, detached Configuration workspace, isolated layout and safe fallback from removed views; a panel link opens that panel alone.');dw.close();ow.close();

 // Shell: live status chips, each screen its own workspace tab (as in VS Code), Ctrl+K reaches a section, attention list links.
 const sh=new JSDOM('<div id="root"></div>',{url:'https://corei-os-mini.coreeye.in/',runScripts:'outside-only',pretendToBeVisual:true});const sw=sh.window;sw.HTMLElement.prototype.scrollIntoView=function(){};
 const shErrors=[];sw.addEventListener('error',e=>shErrors.push(e.message));
 const overview={user:{username:'yatheesh',roles:['ADMIN']},feeds:{active_plans:1,collectors:1,live:0,problems:1,paused:false},order_sending:[{environment:'LIVE',enabled:false}],approvals:2,
   attention:[{severity:'CRITICAL',area:'Market data',title:'Broker refused the connector version',detail:'Update the SDK.',goto:{view:'Market data',section:'live'}}]};
 const prefPuts=[];let loggedOut=0;
 const modeCalls=[];let pmode={mode:'PRODUCTION',operating:'TEAM',allow_live_in_development:false,live_blocked:false,version:4};
 const updPosts=[],reauths=[];let reauthed=false;let upd={installed:true,running:{version:'0.67.0',commit:'b0b0b0b0b0b0'},update_running:false,can_update:false,available:{checked_at:'2026-11-27T17:00:00Z',error:"[Errno 2] No such file or directory: 'runuser'"},
   blockers:["The last GitHub check failed: [Errno 2] No such file or directory: 'runuser'"],acknowledgements:[{code:'RESTART',text:'Restart.'}],history:[],manual_commands:['git fetch origin'],status:null,log:''};
 sw.fetch=async(url,o={})=>{const j=b=>({ok:true,status:200,json:async()=>b});
   if(url.includes('/config/overview'))return j(JSON.parse(JSON.stringify(overview)));
   if(url.endsWith('/trading/desks'))return j({items:[{id:'11111111-2222-3333-4444-555555555555',name:'Gold desk',state:'RUNNING',template:'INSTRUMENT',config:{input:{sources:[],instruments:[],timeframes:[]},processing:{strategies:[]},output:{environment:'DEMO',environments:['PAPER','DEMO'],handoff:'AUTO',accounts:[]}},summary:{open_positions:2},attention:[]}]});
   if(url.includes('/trading/topbar'))return j({kill_switches:{ACCOUNT:1},desks:{RUNNING:2,PAUSED:1},unknown_orders:1,approvals_waiting:0,server_time:'2026-11-26T05:00:00Z'});
   if(url.includes('/operator/prefs')){if(o.method==='PUT')prefPuts.push([url.split('/prefs/')[1],JSON.parse(o.body).value]);return j({});}
   if(url.includes('/operator/logout')){loggedOut++;return j({});}
   if(url.includes('operator/session'))return j({username:'yatheesh',roles:['ADMIN','TRADING_OPS'],must_change_password:false});
   if(url.endsWith('/config/platform-mode/operating')&&o.method==='PUT'){const b=JSON.parse(o.body);modeCalls.push(b);pmode={...pmode,operating:b.operating,version:pmode.version+1};return j(pmode);}
   if(url.includes('/trading/operate'))return j({track:'DEMO',done:6,total:14,complete:false,steps:[],next:{key:'RISK',title:'Risk',detail:'No firm limits yet.',fix:'Risk › Limits',goto:{view:'Risk',section:'limits'}}});
   if(url.endsWith('/config/platform-mode')&&o.method==='PUT'){const b=JSON.parse(o.body);modeCalls.push(b);pmode={...pmode,mode:b.mode,chosen:true,version:pmode.version+1};overview.platform_mode={...pmode};return j(pmode);}
   if(url.endsWith('/config/platform-mode'))return j(JSON.parse(JSON.stringify(pmode)));
   if(url.includes('/api/workstation'))return j({project_id:'corei-os-mini',contract_version:2,release:'t',database_connected:true,demo_enabled:false,capabilities:[]});
   if(url.endsWith('/config/update/check')){updPosts.push('check');upd={...upd,can_update:true,blockers:[],available:{checked_at:'2026-11-27T18:00:00Z',behind:2,latest_version:'0.67.1',latest_sha:'a'.repeat(40),ci:'SUCCESS',migrations:[],commits:[{sha:'a'.repeat(40),subject:'Update in Settings',date:'2026-11-27T18:00:00Z'}]}};return j({requested:true});}
   if(url.endsWith('/operator/reauth')){reauths.push(JSON.parse(o.body));reauthed=true;return j({ok:true});}
   if(url.endsWith('/config/update/apply')&&!reauthed)return {ok:false,status:428,json:async()=>({detail:'Enter your password again to continue.'})};
   if(url.endsWith('/config/update/apply')){updPosts.push(JSON.parse(o.body));upd={...upd,can_update:false,update_running:true,status:{id:'upd-1',kind:'APPLY',state:'RUNNING',from_version:'0.67.0',to_version:'0.67.1',steps:[{name:'Build',state:'RUNNING',detail:''}]}};return j({id:'upd-1',target_version:'0.67.1'});}
   if(url.endsWith('/config/update'))return j(JSON.parse(JSON.stringify(upd)));
   return j({items:[],counts:{},execution_controls:[],connections:[],accounts:[],controls:[],checklist:[],summary:{accounts:0,data_ready:0,trading_ready:0,with_warnings:0},pending_approvals:0,failed_alerts:0,four_eyes_live_changes:true,network:{}});};
 sw.eval(js);for(let i=0;i<6;i++)await tick();
 const shownS=()=>[...sw.document.querySelectorAll('.group.focused .view > div:not([hidden])')][0]||sw.document;
 const shownSI=()=>shownS().querySelector('.sw-pane.focused .sw-item:not([hidden])');
 const sq=s=>(shownSI()&&shownSI().querySelector(s))||shownS().querySelector(s)||sw.document.querySelector(s),sqa=s=>{const i=shownSI();const b=i?[...i.querySelectorAll(s)]:[];if(b.length)return b;const a=[...shownS().querySelectorAll(s)];return a.length?a:[...sw.document.querySelectorAll(s)];};
 assert.ok(sq('.status-chips').textContent.includes('Feeds 0/1 · 1 problem'));assert.ok(sq('.status-chips').textContent.includes('Approvals 2'));
 assert.equal(sq('nav.activity [aria-label="Market data"] .rail-badge').textContent,'1');
 assert.ok(sqa('.dense-table tr').some(r=>r.textContent.includes('Broker refused')),'problems on Overview');
 assert.ok(sqa('.sb-row.sb-problem').some(r=>r.textContent.includes('Broker refused')),'problems in the side bar');
 assert.ok(sq('.tb-tabs').textContent.includes('PROBLEMS1'),'toolbox counts problems');
 assert.ok(sq('.tabs [aria-label="Open Overview in new window"]'),'the workspace tab bar with its actions is always shown');
 sq('nav.activity [aria-label="Configuration"]').click();for(let i=0;i<4;i++)await tick();
 sq('nav.activity [aria-label="Infrastructure"]').click();for(let i=0;i<4;i++)await tick();
 assert.deepEqual(JSON.parse(sw.localStorage.getItem('corei-os-mini.workstation.layout.v1')).groups[0],['Overview','Configuration','Infrastructure'],'every screen opens as its own workspace tab');
 sq('nav.activity [aria-label="Configuration"]').click();for(let i=0;i<4;i++)await tick();
 assert.equal(JSON.parse(sw.localStorage.getItem('corei-os-mini.workstation.layout.v1')).groups[0].length,3,'an open workspace is focused, not opened twice');
 assert.equal(sw.document.querySelector('.tabs [role="tab"][aria-selected="true"]').textContent,'Setup');
 sw.dispatchEvent(new sw.KeyboardEvent('keydown',{key:'k',ctrlKey:true,bubbles:true}));await tick();
 const si=sq('[aria-label="Search commands"]');Object.getOwnPropertyDescriptor(sw.HTMLInputElement.prototype,'value').set.call(si,'collection plans');si.dispatchEvent(new sw.Event('input',{bubbles:true}));await tick();
 const first=sqa('[role="option"]')[0];assert.ok(first.textContent.includes('Market data › Collection plans'));first.click();for(let i=0;i<6;i++)await tick();
 assert.equal(sq('nav.activity [aria-current="page"]').getAttribute('aria-label'),'Market data');
 assert.equal(sq('.cfg-nav [aria-current="page"]').textContent,'Collection plans');
 assert.equal(new URL(sw.location.href).searchParams.get('view'),'Market data');
 assert.equal(new URL(sw.location.href).searchParams.get('section'),'plans');
 const copied=sw.location.href;
 const linked=new JSDOM('<div id="root"></div>',{url:copied,runScripts:'outside-only',pretendToBeVisual:true});
 linked.window.fetch=sw.fetch; linked.window.HTMLElement.prototype.scrollIntoView=function(){};
 linked.window.eval(js);for(let i=0;i<6;i++)await tick();
 assert.equal(linked.window.document.querySelector('.cfg-nav [aria-current="page"]').textContent,'Collection plans');
 assert.equal(new URL(linked.window.location.href).searchParams.get('detached'),null);
 linked.window.close();

 assert.ok(sqa('.sb-row.selected').some(r=>r.textContent==='Collection plans'),'side bar highlights the open section');
 assert.ok(sqa('.sb-pane header').some(h=>h.textContent.includes('Market watch')),'Market watch in the side bar');
 // The trading flow: eight stages on the rail, each a screen with its components and build state.
 const stages=['Market data','Intelligence','Signals','Strategies','Risk','Portfolio','Execution','Post-trade'];
 stages.forEach((v,i)=>assert.match(sq(`nav.activity [aria-label="${v}"]`).title,new RegExp(`^${i+1} · `),"stage number in the tooltip"));
 sq('nav.activity [aria-label="Risk"]').click();for(let i=0;i<4;i++)await tick();
 const riskNav=[...sqa('.cfg-nav button')].map(b=>b.textContent);
 ['Dashboard','Kill switches','Limits','Risk checks','Exposure','Stage map'].forEach(t=>assert.ok(riskNav.includes(t),t));
 assert.deepEqual([...sqa('.cfg-nav .cfg-nav-group')].map(g=>g.textContent),['Overview','Work','Monitor','Configure'],'every stage: the same four groups');
 // With the side bar open (which hides the section bar) the side bar lists the stage's sections.
 assert.ok(sqa('.sb-pane header').some(h=>h.textContent.includes('Risk intelligence')),'the stage\'s own pane in the side bar');
 sqa('.sb-row').find(r=>r.textContent==='Kill switches').click();for(let i=0;i<4;i++)await tick();
 assert.equal(sq('.cfg-nav [aria-current="page"]').textContent,'Kill switches','side bar opens a stage section');
 assert.ok(sqa('.sb-row.selected').some(r=>r.textContent==='Kill switches'));
 sqa('.cfg-nav button').find(b=>b.textContent==='Stage map').click();for(let i=0;i<4;i++)await tick();
 assert.equal(sqa('.pl-flow .pl-node').length,8);assert.ok(sq('.pl-node.on').textContent.includes('Risk')&&sq('.pl-head').textContent.includes('Risk intelligence'));
 assert.ok(sqa('.pl-table tbody tr').some(r=>r.textContent.includes('Constraint engine')&&r.textContent.includes('built')));
 assert.ok(sqa('.sb-row.selected').some(r=>r.textContent==='Stage map'),'the side bar lists the stage\'s own items, the open one selected');
 assert.ok(!sqa('.sb-title').some(x=>/Trading flow/i.test(x.textContent)),'the main workspaces are not repeated in a stage\'s side bar');
 assert.equal(new URL(sw.location.href).searchParams.get('section'),'stage');
 const historySize=sw.history.length;
 sw.history.back();for(let i=0;i<5;i++)await tick();
 assert.equal(sq('.cfg-nav [aria-current="page"]').textContent,'Kill switches');
 sw.history.forward();for(let i=0;i<5;i++)await tick();
 assert.equal(sq('.cfg-nav [aria-current="page"]').textContent,'Stage map');
 assert.equal(sw.history.length,historySize);
 const subTab = sq('.group.focused .sw-tab [aria-selected="true"]');
 subTab.focus();
 subTab.dispatchEvent(new sw.KeyboardEvent('keydown',{key:'ArrowLeft',bubbles:true}));
 await tick();
 assert.equal(sw.document.activeElement.getAttribute('aria-selected'),'true');
 assert.equal(sw.document.activeElement.getAttribute('role'),'tab');
 assert.ok(sw.document.getElementById(sw.document.activeElement.getAttribute('aria-controls')));
 console.log('PASS: address bar records main pages and sections, a pasted page URL restores its section, and Back/Forward restore navigation.');

 // Market data: its side bar lists its own items with the same names and order as its sub-tabs.
 sq('nav.activity [aria-label="Market data"]').click();for(let i=0;i<8;i++)await tick();
 const mdSide=[...sw.document.querySelectorAll('.sb-pane')].find(p=>p.querySelector('.sb-title')?.textContent==='Market data');
 assert.deepEqual([...mdSide.querySelectorAll('.sb-row')].map(b=>b.textContent.trim()),
   [...sw.document.querySelectorAll('.view > div:not([hidden]) .sw-tab button[role=tab]')].map(b=>b.textContent),'side bar = sub-tabs');
 assert.ok(![...sw.document.querySelectorAll('.sb-title')].some(t=>/Trading flow|Problems/.test(t.textContent)));
 // 0.80.0: the My Workspaces explorer lists every desk (state, environments, open positions), research layouts, search and + New.
 sq('nav.activity [aria-label="My Workspaces"]').click();for(let i=0;i<10;i++)await tick();
 {const pane=t=>[...sw.document.querySelectorAll('.sb-pane')].find(p=>p.querySelector('.sb-title')?.textContent===t);
  assert.ok(pane('Deployment desks'),'desks pane');
  assert.match(pane('Deployment desks').textContent,/Gold desk.*PAPER\+DEMO · 2 open/);
  assert.ok(pane('Research workspaces'),'research pane');
  const q=sw.document.querySelector('[aria-label="Search workspaces"]');Object.getOwnPropertyDescriptor(sw.HTMLInputElement.prototype,'value').set.call(q,'zzz');q.dispatchEvent(new sw.Event('input',{bubbles:true}));for(let i=0;i<4;i++)await tick();
  assert.match(pane('Deployment desks').textContent,/No match/);
  assert.ok(sw.document.querySelector('[aria-label="New workspace from the explorer"] option[value="desk:SCANNER"]'),'+ New by template');}
 console.log('PASS: My Workspaces explorer: desks with state and environments, research layouts, search, + New by template.');
 // Every stage: its side bar and its sub-tabs list the same items in the same order.
 for(const v of ['Signals','Strategies','Risk','Portfolio','Execution','Post-trade']){
   sq(`nav.activity [aria-label="${v}"]`).click();for(let i=0;i<8;i++)await tick();
   const side=[...sw.document.querySelectorAll('.sb-pane')][0];
   if(v==='Strategies'){
     assert.deepEqual([...sw.document.querySelectorAll('.view > div:not([hidden]) .sw-tab button[role=tab]')].map(b=>b.textContent),
       ['Strategy book','Strategies & evidence','Strategy library','Research campaigns','Deployments']);
     for(const name of ['Backtest','Optimise','Calculation graphs','Stage map','All panels','Runtime']){
       assert.ok([...side.querySelectorAll('.sb-row')].some(b=>b.textContent.trim()===name));
     }
     continue;
   }
   assert.deepEqual([...side.querySelectorAll('.sb-row')].map(b=>b.textContent.trim()),
     [...sw.document.querySelectorAll('.view > div:not([hidden]) .sw-tab button[role=tab]')].map(b=>b.textContent),`${v}: side bar = sub-tabs`);
 }
 sqa('.tabs-mini button').find(b=>b.textContent.startsWith('Build plan')).click();await tick();
 assert.equal(sqa('.pl-step').length,7);
 sqa('.pl-node').find(n=>n.textContent.includes('Post-trade')).click();for(let i=0;i<4;i++)await tick();
 assert.equal(sq('nav.activity [aria-current="page"]').getAttribute('aria-label'),'Post-trade');
 // Activity bar: every area has its own icon (no shape shared by two areas).
 const iconPaths=[...sw.document.querySelectorAll('nav.activity button svg path')].map(p=>p.getAttribute('d'));
 assert.equal(new Set(iconPaths).size,iconPaths.length,'each activity icon is distinct');
 assert.equal(sw.document.querySelectorAll('nav.activity .rail-n').length,0,'no tiny stage digits under icons');
 // Top bar: kill switches and UNKNOWN orders always shown; VS Code-style layout toggles, customise menu, bell, gear, account menu.
 const chips=sw.document.querySelector('[aria-label="Live status"]').textContent;
 assert.match(chips,/Kill account 1/);assert.match(chips,/Unknown orders 1/);assert.match(chips,/FX.*NSE/,'market clock');
 const tb=sw.document.querySelector('.tb-right');const lb=sw.document.querySelector('[aria-label="Layout"]');
 const sideBtn=lb.querySelector('[aria-label="Toggle side bar (Ctrl+B)"]');const sbBefore=sideBtn.getAttribute('aria-pressed');sideBtn.click();await tick();
 assert.notEqual(lb.querySelector('[aria-label="Toggle side bar (Ctrl+B)"]').getAttribute('aria-pressed'),sbBefore,'side bar toggles from the top bar');
 lb.querySelector('[aria-label="Toggle side bar (Ctrl+B)"]').click();await tick();
 tb.querySelector('[aria-label="Customize layout"]').click();await tick();
 const feedsBox=[...tb.querySelectorAll('[role="menu"] label')].find(l=>l.textContent==='Feeds').querySelector('input');feedsBox.click();await tick();
 assert.doesNotMatch(sw.document.querySelector('[aria-label="Live status"]').textContent,/Feeds/,'feeds chip hidden from the customise menu');
 assert.match(sw.document.querySelector('[aria-label="Live status"]').textContent,/Kill account 1/,'kill switch never hidden');
 [...tb.querySelectorAll('[role="menu"] label')].find(l=>l.textContent==='Feeds').querySelector('input').click();await tick();
 sw.document.dispatchEvent(new sw.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await tick();
 tb.querySelector('[aria-label^="Notifications"]').click();await tick();
 assert.match(tb.querySelector('[role="menu"]').textContent,/Broker refused the connector version/);
 sw.document.dispatchEvent(new sw.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await tick();
 // Settings: VS Code style — search, categories, scope labels, modified marker, reset; account settings saved to the server.
 tb.querySelector('[aria-label="Settings"]').click();for(let i=0;i<4;i++)await tick();
 const st=sw.document.querySelector('[aria-label="Settings"].set');assert.ok(st,'settings view');
 [...st.querySelectorAll('.set-nav button')].find(b=>/^Layout/.test(b.textContent)).click();await tick();
 assert.ok(st.querySelector('#setting-activity .set-check input[type="checkbox"]'),'on/off settings: checkbox on the description line');
 [...st.querySelectorAll('.set-nav button')].find(b=>/^Appearance/.test(b.textContent)).click();await tick();
 assert.deepEqual([...st.querySelectorAll('.set-nav button')].map(b=>b.firstChild.textContent),['Appearance','Layout','Time & region','Trading','Startup','Top bar','Keyboard shortcuts','Firm settings','Platform mode','Software update','Glossary','About']);
 const setv=(el,v)=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value').set.call(el,v);el.dispatchEvent(new sw.Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));};
 const search=st.querySelector('[aria-label="Search settings"]');setv(search,'time zone');await tick();
 const tz=st.querySelector('select[aria-label="Time zone"]');assert.ok(tz,'search finds the time zone');
 setv(tz,'Asia/Kolkata');await tick();
 assert.ok(st.querySelector('#setting-region\\.timezone.modified'),'modified marker');
 await new Promise(r=>setTimeout(r,700));
 assert.equal(prefPuts.at(-1)[0],'settings.v1');assert.equal(prefPuts.at(-1)[1]['region.timezone'],'Asia/Kolkata','saved to the account');
 [...st.querySelectorAll('#setting-region\\.timezone button')].find(b=>b.title==='Reset to the default').click();await tick();
 assert.equal(st.querySelector('select[aria-label="Time zone"]').value,'LOCAL');
 setv(search,'');await tick();
 // Software update is a main setting (0.67.1): a failed check says so; check, acknowledgement and typed UPDATE gate the request.
 [...st.querySelectorAll('.set-nav button')].find(b=>/^About/.test(b.textContent)).click();await tick();
 [...st.querySelectorAll('button')].find(b=>b.textContent==='Check for updates…').click();for(let i=0;i<4;i++)await tick();
 const upPane=()=>st.querySelector('[aria-label="Update"]');assert.ok(upPane(),'About › Check for updates opens Software update');
 assert.match(upPane().textContent,/Last check failed/);assert.doesNotMatch(upPane().textContent,/Up to date/);
 const ubtn=t=>[...st.querySelectorAll('button')].find(b=>b.textContent===t);
 assert.ok(ubtn('Update now…').disabled);
 ubtn('Check now').click();await new Promise(r=>setTimeout(r,4300));for(let i=0;i<4;i++)await tick();
 assert.match(upPane().textContent,/0\.67\.0.*GitHub main0\.67\.1.*2 new commit\(s\)/);
 ubtn('Update now…').click();await tick();
 const uf=st.querySelector('[aria-label="Confirm update"]');
 setv(uf.querySelector('[aria-label="Update reason"]'),'install the fix');setv(uf.querySelector('[aria-label="Type UPDATE"]'),'UPDATE');await tick();
 assert.ok(ubtn('Start update').disabled,'the restart must be acknowledged');
 uf.querySelector('input[type=checkbox]').click();await tick();
 uf.requestSubmit();for(let i=0;i<4;i++)await tick();
 // 0.68.1: the server asks for the password again (428); the one app-level prompt appears on top and the request is retried.
 const dlg=sw.document.querySelector('[aria-label="Confirm with your password"]');
 assert.ok(dlg,'the password prompt is shown in Settings, not only inside Setup');
 assert.ok(!dlg.closest('[hidden]'),'and it is not inside a hidden tab');
 setv(dlg.querySelector('[aria-label="Your password"]'),'operator-password');dlg.querySelector('form').requestSubmit();for(let i=0;i<6;i++)await tick();
 assert.deepEqual(reauths,[{password:'operator-password'}]);
 assert.equal(sw.document.querySelector('[aria-label="Confirm with your password"]'),null,'prompt closes');
 assert.deepEqual(updPosts,['check',{target_sha:'a'.repeat(40),reason:'install the fix',confirm:'UPDATE',acknowledged:['RESTART']}]);
 assert.match(upPane().textContent,/Running….*0\.67\.0 → 0\.67\.1/);
 console.log('PASS: settings › software update (also from About): failed check shown, acknowledgement and typed UPDATE gate the request; the password prompt appears on top and the request is retried.');
 [...st.querySelectorAll('.set-nav button')].find(b=>/Firm settings/.test(b.textContent)).click();await tick();
 assert.match(st.textContent,/Kill switches.*Changed by: Risk approver/);
 [...st.querySelectorAll('.set-nav button')].find(b=>/Keyboard shortcuts/.test(b.textContent)).click();await tick();
 assert.match(st.textContent,/SettingsViewCtrl\+,/);
 // Settings: the side bar is its table of contents.
 const sbSet=[...sw.document.querySelectorAll('.sb-pane')].find(x=>x.querySelector('.sb-title')?.textContent==='Settings');
 assert.ok(sbSet,'settings side bar pane');[...sbSet.querySelectorAll('.sb-row')].find(b=>b.textContent==='Trading').click();for(let i=0;i<3;i++)await tick();
 assert.ok(st.querySelector('select[aria-label="Confirm orders"]'),'side bar opens the Trading category');
 // Menus: View, Go, Window, Help (standard names), with groups and check marks; compact mode folds them into one button.
 assert.deepEqual([...sw.document.querySelectorAll('.menubar > .menu-wrap > button')].map(b=>b.textContent),['View','Go','Window','Help']);
 [...sw.document.querySelectorAll('.menubar > .menu-wrap > button')][0].click();await tick();
 assert.deepEqual([...sw.document.querySelectorAll('.menu-popup .menu-group')].map(g=>g.textContent),['Commands','Show','Appearance','Color theme']);
 assert.equal(sw.document.querySelector('.menu-popup [role="menuitemcheckbox"][aria-checked="true"]')?.textContent.replace(/Ctrl.*$/,''),'✓Side bar');
 sw.document.dispatchEvent(new sw.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));sw.document.querySelector('.menubar').dispatchEvent(new sw.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await tick();
 const menuSel=st.querySelector('select[aria-label="Menu bar"]')||(()=>{[...sbSet.querySelectorAll('.sb-row')].find(b=>b.textContent==='Layout').click();return null;})();
 for(let i=0;i<3;i++)await tick();setv(st.querySelector('select[aria-label="Menu bar"]'),'COMPACT');await tick();
 assert.ok(sw.document.querySelector('.menubar.compact [aria-label="Application menu"]'),'compact menu');
 sw.document.querySelector('[aria-label="Application menu"]').click();await tick();
 [...sw.document.querySelectorAll('.menu-tabs button')].find(b=>b.textContent==='Window').click();await tick();
 assert.ok([...sw.document.querySelectorAll('.menu-compact button')].some(b=>/Two columns/.test(b.textContent)));
 setv(st.querySelector('select[aria-label="Menu bar"]'),'CLASSIC');await tick();
 // Secondary side bar: attention, accounts, open positions, working orders, watchlist.
 if(!sw.document.querySelector('aside.inspector'))lb.querySelector('[aria-label="Toggle secondary side bar (Ctrl+Alt+B)"]').click();await tick();await tick();
 assert.deepEqual([...sw.document.querySelectorAll('aside.inspector .sb-title')].map(t=>t.textContent),['Attention','Accounts','Open positions','Working orders','Watchlist']);
 // Help text: explanations behind ⓘ; "Always shown" puts them inline.
 sq('nav.activity [aria-label="Risk"]').click();for(let i=0;i<6;i++)await tick();
 const ib=sw.document.querySelector('.group.focused .stage-head .info-btn');assert.ok(ib,'stage header has ⓘ');assert.equal(sw.document.querySelector('.group.focused .st-question'),null,'no always-on stage text');
 ib.click();await tick();assert.match(sw.document.querySelector('.info-pop').textContent,/This stage answers:/);
 assert.ok(sw.document.querySelector('.app.help-icon'));
 // UX-04 (1.23.0): the next step of the operate path is always in the top bar and opens where it is done.
 for(let i=0;i<4;i++)await tick();
 const nxt=sw.document.querySelector('.next-chip');assert.ok(nxt,'Next chip in the top bar');
 assert.equal(nxt.textContent,'Next: Risk');
 assert.match(nxt.title,/No firm limits yet.*Risk › Limits.*DEMO, 6\/14 done/);
 let wentTo=null;const onGo=e=>{wentTo=e.detail;};sw.addEventListener('corei-goto',onGo);
 nxt.click();await tick();sw.removeEventListener('corei-goto',onGo);
 assert.deepEqual(wentTo&&[wentTo.view,wentTo.section],['Risk','limits']);
 console.log('PASS: the next step of the operate path is always in the top bar and opens where it is done.');
 // Mode chip (0.69.0): shows how the platform runs and switches it with the same reason and typed word as the page.
 const chip=sw.document.querySelector('.mode-chip');assert.ok(chip,'Mode chip in the top bar');
 assert.equal(chip.textContent,'PROD · TEAM');
 chip.click();await tick();
 const mmenu=sw.document.querySelector('[role="menu"][aria-label="Mode"]');
 assert.match(mmenu.textContent,/Production.*strict gates.*Team.*Switch to Development….*Switch to Single user….*Platform mode settings…/);
 const answers=['SOLO','one trader'];sw.prompt=()=>answers.shift()??null;
 [...mmenu.querySelectorAll('button')].find(b=>/Switch to Single user/.test(b.textContent)).click();for(let i=0;i<6;i++)await tick();
 assert.deepEqual(modeCalls[0],{operating:'SOLO',confirm:'SOLO',reason:'one trader',version:4});
 assert.equal(sw.document.querySelector('.mode-chip').textContent,'PROD · SINGLE');
 console.log('PASS: mode chip shows Production/Development and Team/Single user; its menu switches with the typed word and a reason.');
 // Platform mode (0.66.0): no banner in Production; a TEST banner on every screen in Development, linking to Platform mode.
 assert.equal(sw.document.querySelector('.test-banner'),null,'no banner in Production');
 overview.platform_mode={mode:'DEVELOPMENT',allow_live_in_development:false,live_blocked:true};
 sw.dispatchEvent(new sw.Event('corei-session'));for(let i=0;i<4;i++)await tick();
 const banner=sw.document.querySelector('.test-banner');assert.ok(banner,'TEST banner in Development');
 assert.match(banner.textContent,/TEST.*Development mode.*LIVE order sending off/);
 assert.ok(banner.previousElementSibling.matches('header.top')&&banner.nextElementSibling.matches('.shell'),'the banner sits above every screen');
 overview.platform_mode.allow_live_in_development=true;sw.dispatchEvent(new sw.Event('corei-session'));for(let i=0;i<4;i++)await tick();
 assert.match(sw.document.querySelector('.test-banner').textContent,/LIVE allowed — real money possible/);
 delete overview.platform_mode;sw.dispatchEvent(new sw.Event('corei-session'));for(let i=0;i<4;i++)await tick();
 assert.equal(sw.document.querySelector('.test-banner'),null,'banner gone after switching back to Production');
 // UX-01 (1.22.0): a mode nobody chose runs Production rules; the first-run bar asks once and saves the choice.
 assert.equal(sw.document.querySelector('.first-run'),null,'no first-run bar when the mode was chosen or is unknown');
 overview.platform_mode={mode:'PRODUCTION',chosen:false,allow_live_in_development:false,live_blocked:false};
 sw.dispatchEvent(new sw.Event('corei-session'));for(let i=0;i<4;i++)await tick();
 const fr=sw.document.querySelector('.first-run');assert.ok(fr,'first-run bar');
 assert.match(fr.textContent,/Production rules apply.*at least 6 characters/);
 [...fr.querySelectorAll('button')].find(b=>/Development — build and test/.test(b.textContent)).click();for(let i=0;i<8;i++)await tick();
 assert.deepEqual(modeCalls.at(-1),{mode:'DEVELOPMENT',allow_live_in_development:false,confirm:'DEVELOPMENT',reason:'First-run choice',version:5});
 assert.equal(sw.document.querySelector('.first-run'),null,'asked once');
 assert.ok(sw.document.querySelector('.test-banner'),'now in Development');
 delete overview.platform_mode;pmode={...pmode,mode:'PRODUCTION'};sw.dispatchEvent(new sw.Event('corei-session'));for(let i=0;i<4;i++)await tick();
 console.log('PASS: first run: the mode nobody chose is shown as Production rules and chosen in one click (audited reason).');
 tb.querySelector('[aria-label="Account yatheesh"]').click();await tick();
 [...tb.querySelectorAll('[role="menu"] button')].find(b=>b.textContent==='Sign out').click();await tick();await tick();
 assert.equal(loggedOut,1,'sign out from the account menu');
 assert.deepEqual(shErrors,[]);
 console.log('PASS: TEST banner on every screen in Development (LIVE state shown), none in Production.');
 console.log('PASS: top bar: kill switches and unknown orders always shown, market clock, layout toggles, customise menu, notifications, account menu; Settings: search, categories, scopes, modified, reset, saved to the account, side bar contents; menus View/Go/Window/Help and compact ☰; secondary side bar; ⓘ help.');
 console.log('PASS: shell shows live status chips and badges, each screen opens as its own workspace tab, Ctrl+K goes straight to a section, attention list, trading flow stages with build plan.');sw.close();
})().catch(e=>{console.error(String(e&&e.message||e).slice(0,3000));process.exit(1)});
