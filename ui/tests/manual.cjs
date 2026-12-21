// Manual (1.44.0, DEC-208): every real page of docs/manual renders (flows, trees, tables, call-outs, links), the 📖 button
// opens the page of the screen you are on at its section, "On screen now" marks sections described, search, reports,
// documentation health for the developer. The mock serves the real files (the server's role filter is tested in pytest).
const {JSDOM}=require('jsdom');
const fs=require('fs');
const path=require('path');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'../..');
const html=fs.readFileSync(path.join(root,'ui/dist/index.html'),'utf8');
const entry=html.match(/src="([^" ]+\.js)"/)[1].replace(/^\//,'');
const js=fs.readFileSync(path.join(root,'ui/dist',entry),'utf8');
const tick=()=>new Promise(r=>setTimeout(r,40));
const settle=async n=>{for(let i=0;i<n;i++)await tick();};

// The real manual, read like the server does (header between --- lines).
const pages={};
(function walk(dir){for(const f of fs.readdirSync(dir)){const p=path.join(dir,f);if(fs.statSync(p).isDirectory())walk(p);else if(f.endsWith('.md')){
  const t=fs.readFileSync(p,'utf8');if(!t.startsWith('---\n'))continue;const end=t.indexOf('\n---',4);const head={};
  for(const l of t.slice(4,end).split('\n')){const i=l.indexOf(':');if(i>0)head[l.slice(0,i).trim()]=l.slice(i+1).trim();}
  if(!head.id)continue;const body=t.slice(end+4).replace(/^\n+/,'');
  pages[head.id]={id:head.id,title:head.title,group:head.group||'Pages',view:head.view||null,order:+head.order||100,status:head.generated==='true'?'generated':'current',
    changes:[],generated:head.generated==='true',anchors:[...body.matchAll(/^#{2,4} .*?\{#([\w-]+)\}\s*$/gm)].map(m=>m[1]),summary:head.summary||'',updated:head.updated||null,body};}}})(path.join(root,'docs/manual'));
pages['page-risk'].status='thin';
pages['page-signals'].status='review';pages['page-signals'].changes=['1.44.1: Formula proof shows costs'];

(async()=>{
 const layout={version:1,workspace:'Research',activity:'Signals',groups:[['Signals','Manual']],active:['Signals'],focus:0,left:false,right:false,bottom:false,axis:'row',leftWidth:220,rightWidth:270,bottomHeight:180};
 const dom=new JSDOM('<html><body><div id="root"></div></body></html>',{url:'https://corei-os-mini.coreeye.in/?view=Signals&section=proof',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;const errors=[];w.addEventListener('error',e=>errors.push(e.message));
 w.HTMLElement.prototype.scrollIntoView=function(){scrolled.push(this.id);};const scrolled=[];
 w.CSS={escape:s=>s};
 w.localStorage.setItem('corei-os-mini.workstation.layout.v1',JSON.stringify(layout));
 const ok=(body,status=200)=>({ok:true,status,json:async()=>body});
 const fail=(status,detail)=>({ok:false,status,json:async()=>({detail})});
 const reports=[],closed=[];
 w.fetch=async(url,options={})=>{
   const method=options.method||'GET';const body=options.body?JSON.parse(options.body):undefined;
   if(url==='/api/workstation')return ok({project_id:'corei-os-mini',contract_version:2,release:'test',database_connected:true,demo_enabled:false,capabilities:[]});
   const me={username:'dev',display_name:'Dev',roles:['ADMIN','TRADING_OPS','RISK_APPROVER'],must_change_password:false};
   if(url.endsWith('/operator/session'))return ok(me);
   if(url.endsWith('/api/access/me'))return ok({username:'dev',platform:true,platform_roles:['PLATFORM_OWNER'],tenant:{id:'t',code:'HOME',name:'Home',kind:'FIRM'},permissions:[],organisations:[],settings:{}});
   if(url.endsWith('/api/manual'))return ok({items:Object.values(pages).map(({body,...x})=>x),platform:true,version:'1.44.0'});
   if(url.includes('/api/manual/page/')){const id=decodeURIComponent(url.split('/api/manual/page/')[1]);return pages[id]?ok(pages[id]):fail(404,'There is no such page of the manual for you.');}
   if(url.includes('/api/manual/search?')){const q=new URL('https://x'+url.slice(4)).searchParams.get('q').toLowerCase();
     return ok({items:Object.values(pages).filter(p=>(p.title+p.body).toLowerCase().includes(q)).slice(0,5).map(p=>({id:p.id,title:p.title,snippet:p.summary,anchor:null}))});}
   if(url.endsWith('/api/manual/feedback')&&method==='POST'){reports.push(body);return ok({id:'f1',message:'Thank you. The developer sees your report in the documentation backlog.'},201);}
   if(url.endsWith('/api/manual/health'))return ok({pages:Object.keys(pages).length,counts:{current:30,review:1,generated:7},review:['page-signals'],thin:[{id:'page-risk',thin:31,sections:32}],missing_views:[],version:'1.44.0',
     feedback:closed.length?[]:[{id:'f0',page_id:'page-risk',section:'limits',kind:'UNCLEAR',body:'Which limit wins?',username:'olga',created_at:'2026-12-18T10:00:00Z'}]});
   if(url.includes('/api/manual/feedback/')&&method==='POST'){closed.push(url);return ok({status:body.status});}
   return fail(404,'Not mocked: '+url);
 };
 w.eval(js);await settle(12);
 const $=s=>w.document.querySelector(s),$$=s=>[...w.document.querySelectorAll(s)];
 const fill=(el,value)=>{const proto=el.tagName==='TEXTAREA'?w.HTMLTextAreaElement.prototype:el.tagName==='SELECT'?w.HTMLSelectElement.prototype:w.HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(el,value);el.dispatchEvent(new w.Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));};
 const button=t=>$$('button').find(b=>b.textContent.trim()===t);

 // The left bar has the Manual; 📖 opens the page of the screen you are on, at its section.
 assert.ok($$('nav.activity button').some(b=>b.getAttribute('aria-label')==='Manual'),'Manual in the left bar');
 $('[aria-label="Manual for this page"]').click();await settle(14);
 const article=$('[aria-label="Manual page"]');
 assert.ok(article,'the manual opened');
 assert.match(article.querySelector('h2').textContent,/^Signals$/);
 assert.ok(scrolled.includes('man-proof'),'scrolled to the section on screen: '+scrolled.join(','));
 assert.match($('.man-status').textContent,/Review pending/);
 assert.match(article.textContent,/Changed since this page was written.*1\.44\.1: Formula proof shows costs/);
 // "On screen now": the live sections of Signals, each marked described.
 const live=article.querySelector('[aria-label="Sections on screen now"]');
 assert.ok(live,'sections as on screen now');assert.match(live.textContent,/Formula proof ↗.*✓ described/);
 // A flow diagram drawn as boxes and arrows.
 const flow=article.querySelector('.man-flow');assert.ok(flow&&flow.querySelectorAll('.man-box').length>=4&&flow.querySelector('.man-arrow'),'a flow diagram');
 console.log('PASS: manual: in the left bar; 📖 opens the page of the screen at its section; review pending with the changes; sections on screen now; flow diagram.');

 // Every page of the manual renders without an error, with its headings; links to pages work.
 const index=$('[aria-label="Manual pages"]');
 const groups=[...index.querySelectorAll('section')].map(s=>s.getAttribute('aria-label'));
 assert.deepEqual(groups,['Start','Guides','Pages','Reference'],'groups: '+groups.join(','));
 let rendered=0;
 for(const p of Object.values(pages)){
   const b=[...index.querySelectorAll('button')].find(x=>x.textContent.replace('●','')===p.title);assert.ok(b,'listed: '+p.title);
   b.click();await settle(4);
   const a=$('[aria-label="Manual page"]');assert.ok(a.querySelector('h2'),'rendered: '+p.id);
   assert.ok(!/<script|dangerously/i.test(a.innerHTML));
   const raw=[...a.querySelectorAll('p,li,td,th,h2,h3,h4,h5,blockquote')].map(e=>{const c=e.cloneNode(true);c.querySelectorAll('code').forEach(x=>x.remove());return c.textContent;}).join('\n');
   for(const bad of ['**',':::','{#','```'])assert.ok(!raw.includes(bad),`unrendered ${bad} in ${p.id}: `+raw.split('\n').find(l=>l.includes(bad)));
   if(p.body.includes('```flow'))assert.ok(a.querySelector('.man-flow .man-box'),'flow drawn: '+p.id);
   if(p.body.includes('```tree'))assert.ok(a.querySelector('.man-tree li'),'tree drawn: '+p.id);
   if(p.body.includes('```chart'))assert.ok(a.querySelector('.man-chart .man-bar i'),'chart drawn: '+p.id);
   if(p.body.includes('```levels'))assert.ok(a.querySelectorAll('.man-level').length>=4,'price ladder drawn: '+p.id);
   if(p.id==='page-risk')assert.match(a.querySelector('.man-status').textContent,/Needs detail/);
   if(/^\|.*\|\s*$/m.test(p.body))assert.ok(a.querySelector('.man-table td'),'table drawn: '+p.id);
   rendered++;
 }
 assert.ok(rendered>=30,'pages: '+rendered);
 [...index.querySelectorAll('button')].find(x=>x.textContent==='Start here').click();await settle(4);
 assert.match($('.man-callout.man-warn').textContent,/Careful/);
 $$('.man-link').find(b=>b.textContent==='One trade, end to end').click();await settle(4);
 assert.match($('[aria-label="Manual page"] h2').textContent,/One trade, end to end/);
 console.log(`PASS: manual: all ${rendered} pages render (headings, flows, trees, tables, call-outs, links), grouped Start · Guides · Pages · Reference.`);

 // Search, and reports from readers.
 fill($('[aria-label="Search the manual"]'),'kill switch');await settle(10);
 const hits=$('[aria-label="Search results"]');assert.ok(hits&&hits.querySelectorAll('button').length>0,'search finds pages');
 hits.querySelector('button').click();await settle(6);
 button('Report wrong or missing').click();await settle(2);
 fill($('[aria-label="Report kind"]'),'UNCLEAR');fill($('[aria-label="Report text"]'),'Say which limit wins.');await settle(2);
 button('Send').click();await settle(6);
 assert.equal(reports.length,1);assert.equal(reports[0].kind,'UNCLEAR');assert.equal(reports[0].body,'Say which limit wins.');
 assert.match($('.man-feedback').textContent,/Thank you/);
 // Documentation health for the developer.
 button('Documentation health').click();await settle(8);
 const hb=$('[aria-label="Documentation health"]');
 assert.match(hb.textContent,/review pending.*page-signals/s);assert.match(hb.textContent,/Which limit wins\?/);assert.match(hb.textContent,/page-risk — 31 of 32 sections are too short/);
 hb.querySelector('[aria-label="Reports from readers"] button[type=button]:not(.linkish)')||0;
 [...hb.querySelectorAll('button')].find(b=>b.textContent==='Done').click();await settle(8);
 assert.equal(closed.length,1);assert.match(closed[0],/\/api\/manual\/feedback\/f0$/);
 console.log('PASS: manual: search, report wrong or missing, documentation health with readers\' reports to close.');
 assert.deepEqual(errors,[],'no page errors');
 process.exit(0);
})().catch(e=>{console.error(e);process.exit(1);});
