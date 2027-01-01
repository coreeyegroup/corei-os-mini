// Market data workspace: live prices and collectors, plan creation with size estimate,
// LIVE trading-feed approval, collection switch with reason, quality comparison, archive.
const {JSDOM}=require('jsdom');
const fs=require('fs');
const path=require('path');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'../..');
const html=fs.readFileSync(path.join(root,'ui/dist/index.html'),'utf8');
const entry=html.match(/src="([^" ]+\.js)"/)[1].replace(/^\//,'');
const js=fs.readFileSync(path.join(root,'ui/dist',entry),'utf8');
const tick=()=>new Promise(r=>setTimeout(r,40));
const settle=async(n=8)=>{for(let i=0;i<n;i++)await tick();};

(async()=>{
 const layout={version:1,workspace:'Research',activity:'Market data',groups:[['Market data']],active:['Market data'],focus:0,left:false,right:false,bottom:false,axis:'row',leftWidth:220,rightWidth:270,bottomHeight:180,maximized:false};
 const dom=new JSDOM('<html><body><div id="root"></div></body></html>',{url:'https://corei-os-mini.coreeye.in',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;const errors=[];w.addEventListener('error',e=>errors.push(e.message));
 w.HTMLElement.prototype.scrollIntoView=function(){};
 w.localStorage.setItem('corei-os-mini.workstation.layout.v1',JSON.stringify(layout));
 w.confirm=()=>true;
 const ok=(body,status=200)=>({ok:true,status,json:async()=>body});
 const fail=(status,detail)=>({ok:false,status,json:async()=>({detail})});
 const now=new Date().toISOString();
 const accounts=[{id:'a1',code:'VTM_A',provider_code:'VTM',environment:'LIVE',platform:'MT5'},{id:'a2',code:'ICM_B',provider_code:'ICM',environment:'LIVE',platform:'MT5'}];
 const instruments=[{id:'i1',symbol:'XAUUSD'}];
 const plans=[{id:'p1',code:'GOLD_A',account_id:'a1',account_code:'VTM_A',broker_symbol:'XAUUSD.r',instrument_id:'i1',instrument_symbol:'XAUUSD',purpose:'TRADING_FEED',feed_role:'PRIMARY',
   data_types:['QUOTES','BARS'],bar_timeframes:['M1'],schedule:'ALWAYS',window_days:[1,2,3,4,5],hot_days:14,bars_hot_days:365,archive:true,status:'ACTIVE',status_reason:'Start',version:3,
   environment:'LIVE',active_feed:true,score:96,stale_seconds:10,max_latency_ms:1500,max_gap_seconds:60,conflate_ms:0,depth_levels:0,backfill_per_minute:30,on_breach:'SWITCH',pending_changes:0}];
 const controls=[{scope:'ALL',paused:false,reason:'Initial state',version:1,updated_by:'system',updated_at:now}];
 const created=[],statusCalls=[],switches=[],estimates=[],tickCalls=[],prefPuts=[],p1Status=[],jobs=[],imports=[],catalogCalls=[],intelCalls=[];
 let diskPaused={items:[],disk:{used_pct:60,free_gb:70,warn_pct:85,pause_pct:92},can_resume:false,why_not:null};const diskResume=[];
 w.fetch=async(url,options={})=>{
   const method=options.method||'GET';const body=options.body?JSON.parse(options.body):undefined;
   if(url==='/api/workstation')return ok({project_id:'corei-os-mini',contract_version:2,release:'test',database_connected:true,demo_enabled:false,capabilities:[]});
   if(url.endsWith('/operator/session'))return ok({username:'risk-ops',display_name:'Risk',roles:['ADMIN','TRADING_OPS'],must_change_password:false});
   if(url.endsWith('/md/latest'))return ok({items:[{account_id:'a1',account_code:'VTM_A',broker_symbol:'XAUUSD.r',bid:2401.15,ask:2401.4,digits:2,age_seconds:0.4,score:96},
     {account_id:'a2',account_code:'ICM_B',broker_symbol:'XAUUSD',bid:2401.0,ask:2401.3,digits:2,age_seconds:'42.5',score:31}]});
   if(url.endsWith('/md/collectors'))return ok({items:[{account_id:'a1',account_code:'VTM_A',account_name:'VT Markets gold',state:'CONNECTED',host:'198.51.100.10',port:443,lag_ms:12,subscribed:1,ticks_total:12345,backlog:0,heartbeat_age_seconds:'2.31',problem:null,feed:'UPSTOX_V3_STREAM'},
     {account_id:'a2',account_code:'ICM_B',account_name:'IC Markets B',state:'FAILED',host:null,port:null,lag_ms:null,subscribed:0,ticks_total:0,backlog:0,heartbeat_age_seconds:3,last_error:'ServerException: OLD_VERSION',
      problem:{title:'Broker refused the connector version',detail:'The broker requires a newer MT5 version.',permanent:true,raw:'ServerException: OLD_VERSION'}}]});
   if(url.includes('/md/catalog/a1/instrument')){catalogCalls.push(body);return ok({id:'i9',symbol:'XAGUSD',name:'Silver vs US Dollar',asset_class:'METAL',market:'FX',aliases:[]});}
   if(url.includes('/md/catalog/a1/refresh')){catalogCalls.push('refresh');return ok({source:'MT5_LOGIN',symbols:3,refreshed_at:now});}
   if(url.includes('/md/catalog/a1/collect')){catalogCalls.push(body);return ok({created:body.items.map(i=>({broker_symbol:i.broker_symbol,plan_id:'px',code:'X',instrument:i.instrument})),started:body.items.length,awaiting_approval:[],skipped:[],errors:[]},201);}
   if(url.includes('/md/catalog/a1')){catalogCalls.push(url);const q=new URL('https://x'+url.slice(url.indexOf('/api'))).searchParams;
     const all=[{broker_symbol:'XAUUSD.r',display_symbol:'XAUUSD.r',description:'Gold vs US Dollar',asset_class:'METAL',digits:2,tick_size:'0.01',volume_min:'0.01',volume_step:'0.01',contract_size:'100',suggested_instrument:'XAUUSD',instrument_id:'i1',plan_id:'p1',plan_status:'ACTIVE'},
       {broker_symbol:'XAGUSD.r',display_symbol:'XAGUSD.r',description:'Silver vs US Dollar',asset_class:'METAL',digits:3,suggested_instrument:'XAGUSD'},
       {broker_symbol:'US30.cash',display_symbol:'US30.cash',description:'Dow Jones 30',asset_class:'INDEX',digits:1,suggested_instrument:'US30'}];
     const items=all.filter(r=>(!q.get('asset_class')||r.asset_class===q.get('asset_class'))&&(!q.get('q')||JSON.stringify(r).toLowerCase().includes(q.get('q').toLowerCase())));
     return ok({items,total:items.length,catalogue_size:3,source:'MT5_LOGIN',refreshed_at:now,last_run:{ok:true},facets:{asset_class:[{k:'METAL',n:2},{k:'INDEX',n:1}],exchange:[],segment:[{k:'Metals › Spot',n:2}]}});}
   if(url.endsWith('/md/sources'))return ok({items:[{account_id:'a1',account_code:'VTM_A',account_name:'VT Markets gold',provider_name:'VT Markets',platform:'MT5',environment:'LIVE',purpose:'BOTH',collector_state:'CONNECTED',active_plans:1,symbols_with_prices:1,catalogue_symbols:3},
     {account_id:'a2',account_code:'ICM_B',account_name:'IC Markets B',provider_name:'IC Markets',platform:'MT5',environment:'LIVE',purpose:'BOTH',collector_state:'FAILED',active_plans:1,symbols_with_prices:1}]});
   if(url.endsWith('/md/instruments'))return ok({items:[{symbol:'XAUUSD',asset_class:'METAL',sources:2,priced:true,broker_symbols:['XAUUSD','XAUUSD.r']},{symbol:'NIFTY',asset_class:null,sources:0,priced:false,broker_symbols:[]}]});
   if(url.includes('/md/bars/'))return ok({items:Array.from({length:30},(_,i)=>({bar_time:new Date(Date.parse(now)-i*60000).toISOString(),open:2400+i%5,high:2403+i%5,low:2398+i%5,close:2401+(i%3),ticks:40,source:'BUILT'}))});
   if(url.includes('/md/ticks/')){tickCalls.push(url);return ok({items:[{received_at:now,source_time:now,bid:2401.15,ask:2401.4},{received_at:now,source_time:now,bid:2401.2,ask:2401.45}]});}
   if(url.endsWith('/operator/prefs')&&method==='GET')return ok({});
   if(url.includes('/operator/prefs/')){prefPuts.push({key:decodeURIComponent(url.split('/prefs/')[1]),...body});return ok({saved:true});}
   if(url.endsWith('/md/plans/p1/status')){p1Status.push(body);return ok({...plans[0],status:body.status});}
   if(url.endsWith('/md/jobs')&&method==='POST'){jobs.push(body);return ok({id:'j'+jobs.length},201);}
   // 1.50.0 (L-01): plans the disk guard paused; resumed together by a person once the disk is below the pause level
   if(url.endsWith('/md/plans/disk-paused/resume')&&method==='POST'){diskResume.push(body);const codes=diskPaused.items.map(p=>p.code);diskPaused={...diskPaused,items:[],can_resume:false};return ok({resumed:codes,skipped:[],disk:diskPaused.disk});}
   if(url.endsWith('/md/plans/disk-paused'))return ok(diskPaused);
   if(url.startsWith('/api/md/plans')&&method==='GET')return ok({items:plans});
   if(url.endsWith('/md/plans')&&method==='POST'){created.push(body);const p={...body,id:'p2',status:'DRAFT',version:1,account_code:'ICM_B',environment:'LIVE',instrument_symbol:'XAUUSD',status_reason:''};plans.push(p);return ok(p,201);}
   if(url.endsWith('/md/plans/p2/status')){statusCalls.push(body);return ok({change_request:{id:'r1',summary:'Start LIVE trading feed GOLD_B (XAUUSD)'}},202);}
   if(url.endsWith('/md/estimate')){estimates.push(body);return ok({ticks_per_second:2,rate_source:'TYPICAL',rows_per_day:173000,database_gb_steady:0.29,archive_gb_per_year:0.88,account_active_symbols:0,account_symbol_limit:300,notes:[]});}
   if(url.endsWith('/config/accounts'))return ok({items:accounts});
   if(url.endsWith('/config/instruments'))return ok({items:instruments});
   if(url.endsWith('/md/controls'))return ok({items:controls});
   if(url.includes('/md/controls/')&&!url.endsWith('/ALL')){switches.push({url,body});const scope=decodeURIComponent(url.split('/md/controls/')[1]);return ok({scope,paused:body.paused,reason:body.reason,version:1});}
   if(url.includes('/md/controls/')){switches.push({url,body});controls[0]={...controls[0],paused:body.paused,reason:body.reason,version:2};return ok(controls[0]);}
   if(url.includes('/md/quality?'))return ok({items:[{account_id:'a1',account_code:'VTM_A',connection_code:'VTM_L3',broker_symbol:'XAUUSD.r',instrument_symbol:'XAUUSD',score:96.2,ticks:120000,latency_p50_ms:38,latency_p95_ms:90,spread_avg:22,spread_max:41,max_gap_seconds:3,spikes:0,deviation_bp:0.4,empty_minutes:0},
     {account_id:'a2',account_code:'ICM_B',connection_code:'ICM_1',broker_symbol:'XAUUSD',instrument_symbol:'XAUUSD',score:71.5,ticks:90000,latency_p50_ms:80,latency_p95_ms:400,spread_avg:30,spread_max:90,max_gap_seconds:45,spikes:2,deviation_bp:3.1,empty_minutes:12}]});
   if(url.includes('/md/quality/'))return ok({items:[{minute:now,score:90,ticks:100}]});
   if(url.endsWith('/md/gaps'))return ok({items:[{plan_id:'p1',day:'2026-12-02',code:'GOLD_A',broker_symbol:'XAUUSD',expected_minutes:1380,stored_minutes:1360,missing:[['2026-12-02T10:00:00+00:00','2026-12-02T10:19:00+00:00']],backfill_queued:true}]});
   if(url.endsWith('/md/leases'))return ok({items:[{name:'collector',holder:'ubuntu-ws1',renewed_at:now,live:true}]});
   if(url.includes('/md/events'))return ok({items:[{id:1,at:now,severity:'CRITICAL',kind:'FEED_SWITCH',account_code:null,broker_symbol:null,detail:{from:'GOLD_A',to:'GOLD_B'}}]});
   if(url.endsWith('/md/jobs'))return ok({items:[]});
   if(url.endsWith('/md/imports')&&method==='POST'){imports.push(body);return ok({id:'im1',rows_added:3,rows_skipped:1},201);}
   if(url.endsWith('/md/imports'))return ok({items:imports.length?[{id:'im1',created_at:new Date().toISOString(),account_code:'GOLD_A',broker_symbol:'XAUUSD',timeframe:'H1',vendor:'Dukascopy',licence:'personal research use',rows_added:3,rows_skipped:1,first_bar:new Date().toISOString(),last_bar:new Date().toISOString(),file_sha256:'abcdef0123456789',created_by:'risk-ops'}]:[]});
   if(url.endsWith('/md/files'))return ok({items:[{id:1,day:'2026-10-20',kind:'TICKS',account_code:'VTM_A',broker_symbol:'XAUUSD.r',rows:180000,bytes:2400000,sha256:'a'.repeat(64),verify_status:'OK',verified_at:now}]});
   if(url.endsWith('/md/backups'))return ok({items:[{id:1,kind:'DATABASE',ok:true,started_at:now,path:'/backup/db/corei.dump',bytes:5e6,files:1}]});
   if(url.includes('/intel/overview'))return ok({timeframe:'H1',collected:2,covered:2,stale:0,history_rows:1200,history_since:now,
     by_timeframe:{H1:{total:2,regime:{TREND_UP:1,WARMING_UP:1},volatility:{HIGH:1}}},warming_up:[{account_id:'a2',account_code:'ICM_B',provider_name:'IC Markets',broker_symbol:'XAUUSD',plan_id:'p1',bars:40,reasons:[]}],
     top:[{account_id:'a1',broker_symbol:'XAUUSD.r',regime:'TREND_UP',adx14:31,attention:71}],movers:[],engine:{last_run_at:now,instruments:2,duration_ms:40,errors:[]},
     settings:{enabled:true,interval_seconds:60,timeframes:['M1','M5','M15','H1','H4','D1'],excluded:[],version:1,updated_by:'system',updated_at:now},session:{label:'London + New York'}});
   if(url.endsWith('/intel/history')){intelCalls.push(body);return ok({jobs:[{timeframe:'M1'},{timeframe:'H4'},{timeframe:'D1'}],plans:1,skipped:[]});}
   if(url.endsWith('/intel/indicators')&&method==='POST'){intelCalls.push(body);return ok({id:'n1',key:'ema_9',...body});}
   if(url.includes('/intel/indicators'))return ok({items:[],standard:['rsi14'],kinds:{EMA:{params:{period:9},outputs:['']},BOLLINGER:{params:{period:20,deviations:2.5},outputs:['_mid','_upper','_lower']}}});
   if(url.endsWith('/intel/settings')){intelCalls.push(body);return ok({...body,version:2});}
   if(url.includes('/intel/watchlists'))return ok({items:[{id:'w1',name:'Gold',items:[{account_id:'a1',broker_symbol:'XAUUSD.r'}],notes:'',version:1,updated_at:now,updated_by:'ops'}]});
   if(url.endsWith('/intel/rules')&&method==='POST'){intelCalls.push(body);return ok({id:'r9',...body});}
   if(url.includes('/intel/rules'))return ok({items:[],fields:['rsi14','adx14','regime','volatility','close']});
   if(url.includes('/intel/fires'))return ok({items:[]});
   if(url.includes('/intel/events'))return ok({items:[{id:'e1',at:new Date(Date.now()+3600e3).toISOString(),currency:'USD',impact:'HIGH',title:'CPI y/y',forecast:'3.1%',previous:'3.0%',actual:'',source:'CSV'}]});
   if(url.includes('/intel/instruments'))return ok({items:[{id:'i1',symbol:'XAUUSD',name:'Gold',asset_class:'METAL',sources:2}]});
   if(url.includes('/intel/sources/'))return ok({instrument:{id:'i1',symbol:'XAUUSD'},reference_mid:2401.2,best:{cheapest:'VTM_A',fastest:'ICM_B',cleanest:'VTM_A'},items:[
     {account_id:'a1',broker_symbol:'XAUUSD.r',account_code:'VTM_A',provider_name:'VT Markets',environment:'LIVE',bid:2401.1,ask:2401.3,spread:0.2,deviation_bp:-0.4,quality:97,latency_p50_ms:80,latency_p95_ms:140,ticks:900,received_at:now,regime:'TREND_UP'},
     {account_id:'a2',broker_symbol:'XAUUSD',account_code:'ICM_B',provider_name:'IC Markets',environment:'DEMO',bid:2401.2,ask:2401.6,spread:0.4,deviation_bp:0.4,quality:90,latency_p50_ms:60,latency_p95_ms:120,ticks:800,received_at:now,regime:'TREND_UP'}]});
   if(url.includes('/intel/screener'))return ok({timeframe:'H1',engine:{last_run_at:now,instruments:2,duration_ms:40,errors:[]},session:{label:'London + New York'},items:[
     {rank:1,account_id:'a1',broker_symbol:'XAUUSD.r',instrument:'XAUUSD',account_code:'VTM_A',provider_name:'VT Markets',timeframe:'H1',bar_time:now,bars:300,bars_source:'M1',regime:'TREND_UP',volatility:'HIGH',confidence:0.8,reasons:['ADX 31.0'],
      features:{close:2401.2,ema20:2400,ema50:2390,ema200:2350,rsi14:62.3,atr14:4.1,atr_pct:0.17,adx14:31,er20:0.4,ret_20_pct:0.8,range_pos20:88},bid:2401.1,ask:2401.3,spread:0.2,spread_atr_pct:4.9,quality:96,attention:71.2,attention_parts:{quality:0.96}},
     {rank:2,account_id:'a2',broker_symbol:'XAUUSD',instrument:'XAUUSD',account_code:'ICM_B',provider_name:'IC Markets',timeframe:'H1',bar_time:now,bars:40,bars_source:'M1',regime:'WARMING_UP',volatility:null,confidence:0,reasons:['40 of 60 bars needed'],
      features:{close:2401},bid:null,ask:null,spread:null,quality:null,attention:null,attention_parts:{}}]});
   if(url.includes('/intel/instrument/'))return ok({timeframe:'H1',snapshots:['M1','H1'].map(tf=>({timeframe:tf,regime:'TREND_UP',volatility:'HIGH',confidence:0.8,bars:300,bars_source:'M1',bar_time:now,session:'London',reasons:['ADX 31.0'],features:{adx14:31,rsi14:62,atr_pct:0.17,ema20:2400,ema50:2390,close:2401}})),
     history:Array.from({length:40},(_,i)=>({bar_time:new Date(Date.parse(now)-(40-i)*3600000).toISOString(),regime:i<20?'RANGE':'TREND_UP',features:{close:2390+i,ema20:2389+i,ema50:2385+i,bb_upper:2395+i,bb_lower:2385+i,rsi14:40+i}}))});
   if(url.includes('/intel/sessions'))return ok({now:{label:'London + New York',market_open:true,sessions:['London','New York'],rollover:false},next:[{at:now,label:'New York'}],table:[{name:'London',zone:'Europe/London',local:'08:00–17:00',utc_today:'08:00–17:00'}]});
   return fail(404,'Not mocked: '+url);
 };
 w.eval(js);await settle();
 // Every screen is its own workspace tab now: look inside the screen on show (overlays fall back to the page).
 const shownView=()=>[...w.document.querySelectorAll('.group.focused .view > div:not([hidden])')][0]||w.document;
 const shownItem=()=>shownView().querySelector('.sw-pane.focused .sw-item:not([hidden])');
 const shown=()=>shownView();
 const $=s=>(shownItem()&&shownItem().querySelector(s))||shown().querySelector(s)||w.document.querySelector(s),$$=s=>{const i=shownItem();const b=i?[...i.querySelectorAll(s)]:[];const a=[...shown().querySelectorAll(s)].filter(x=>!x.closest('.sw-item[hidden]')&&!b.includes(x));const r=[...b,...a];return r.length?r:[...w.document.querySelectorAll(s)];};
 const fill=(el,value)=>{const proto=el.tagName==='TEXTAREA'?w.HTMLTextAreaElement.prototype:el.tagName==='SELECT'?w.HTMLSelectElement.prototype:w.HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(el,value);el.dispatchEvent(new w.Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));};
 const nav=label=>$$('.cfg-nav button').find(b=>b.querySelector('span').textContent===label);
 const button=text=>$$('button').find(b=>b.textContent.trim()===text);
 const submit=async form=>{form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle(3);};

 // Stage 1 dashboard (default): workspaces › sources › instruments.
 const sections=()=>$$('.sb-source');
 const sec=name=>sections().find(x=>x.querySelector('.sb-name').textContent===name);
 assert.deepEqual(sections().map(x=>x.querySelector('.sb-name').textContent),['VT Markets gold','IC Markets B']);
 assert.match(sec('VT Markets gold').querySelector('.sb-head').textContent,/VT Markets · MT5.*LIVE.*connected.*198\.51\.100\.10:443.*lag 12 ms/);
 [...sec('VT Markets gold').querySelectorAll('button')].find(b=>b.textContent==='Details').click();await settle();
 assert.match(sec('VT Markets gold').querySelector('.sb-details').textContent,/FeedUpstox V3 stream \(live push\)/,'1.20.0: how the source delivers');
 [...sec('VT Markets gold').querySelectorAll('button')].find(b=>b.textContent==='Details').click();await settle();
 assert.match(sec('VT Markets gold').querySelector('tbody').textContent,/XAUUSD\.r.*collecting/);
 assert.match(sec('IC Markets B').querySelector('.mb-problem').textContent,/Broker refused the connector version/);
 assert.match(sec('IC Markets B').querySelector('tbody').textContent,/XAUUSD.*no plan/,'a priced symbol without a plan is still listed');
 assert.match($('.sb .mb-kpis').textContent,/Sources live1\/2/);
 // Source actions: pause the source; pause one instrument; chart + time & sales; backfill; + Instrument opens every plan option.
 [...sec('VT Markets gold').querySelectorAll('.sb-actions button')].find(b=>b.textContent.includes('Pause source')).click();await settle();
 assert.ok(switches.some(x=>x.url.includes('account%3Aa1')&&x.body.paused===true),'source paused');
 sec('VT Markets gold').querySelector('[aria-label="Pause XAUUSD.r"]').click();await settle();
 assert.equal(p1Status.at(-1).status,'PAUSED');
 sec('VT Markets gold').querySelector('[aria-label="Chart XAUUSD.r"]').click();await settle();
 assert.equal($$('.sb-drill .mb-svg g.up, .sb-drill .mb-svg g.down').length,30,'drill-down chart');
 assert.ok($('.sb-drill').textContent.includes('Time & sales'));
 [...sec('VT Markets gold').querySelectorAll('.sb-actions button')].find(b=>b.textContent==='Backfill').click();await settle();
 await submit($('.sb-backfill'));
 assert.equal(jobs.at(-1).plan_id,'p1');assert.equal(jobs.at(-1).timeframe,'M1');
 // Available: every symbol the provider offers; filter by class, search, pick, rename the instrument, collect.
 [...sec('VT Markets gold').querySelectorAll('.sb-views button')].find(b=>b.textContent.startsWith('Available')).click();await settle();
 assert.match(sec('VT Markets gold').querySelector('.sb-avail-head').textContent,/3 symbols from the MT5 server \(read at each login\)/);
 assert.deepEqual([...sec('VT Markets gold').querySelectorAll('.sb-chips[aria-label="Asset class"] button')].map(b=>b.textContent),['All','Metals 2','Indices 1']);
 assert.ok([...sec('VT Markets gold').querySelectorAll('.sb-avail-table tbody tr')][0].querySelector('input[type=checkbox]').disabled,'a collected symbol cannot be picked again');
 [...sec('VT Markets gold').querySelectorAll('.sb-chips[aria-label="Asset class"] button')].find(b=>b.textContent.startsWith('Indices')).click();await settle();
 assert.ok(catalogCalls.some(u=>typeof u==='string'&&u.includes('asset_class=INDEX')));
 assert.equal(sec('VT Markets gold').querySelectorAll('.sb-avail-table tbody tr').length,1);
 sec('VT Markets gold').querySelector('[aria-label="Select US30.cash"]').click();await settle();
 fill(sec('VT Markets gold').querySelector('[aria-label="Instrument for US30.cash"]'),'DJ30');
 fill(sec('VT Markets gold').querySelector('[aria-label="Purpose for selected"]'),'MONITORING');
 [...sec('VT Markets gold').querySelectorAll('.sb-collect .sb-chips button')].find(b=>b.textContent==='H1').click();await settle();
 [...sec('VT Markets gold').querySelectorAll('.sb-collect button')].find(b=>b.textContent==='Collect 1').click();await settle();
 const picked=catalogCalls.filter(x=>typeof x==='object').at(-1);
 assert.deepEqual(picked.items,[{broker_symbol:'US30.cash',instrument:'DJ30'}]);
 assert.equal(picked.purpose,'MONITORING');assert.deepEqual(picked.bar_timeframes,['M1','H1']);assert.equal(picked.start,true);assert.equal(picked.link_instruments,true);
 assert.match(sec('VT Markets gold').querySelector('.sb-avail [role=status]').textContent,/1 added · 1 collecting now/);
 [...sec('VT Markets gold').querySelectorAll('.sb-avail-head button')].find(b=>b.textContent==='Refresh symbols').click();await settle();
 assert.ok(catalogCalls.includes('refresh'));
 [...sec('VT Markets gold').querySelectorAll('.sb-views button')].find(b=>b.textContent.startsWith('Collected')).click();await settle();
 console.log('PASS: Available: provider symbol list with class filters and search; pick, rename instrument, collect with options; refresh from the provider.');
 [...sec('VT Markets gold').querySelectorAll('.sb-actions button')].find(b=>b.textContent==='+ Instrument').click();await settle();
 assert.match($('.fw').textContent,/New collection plan/);
 assert.equal($('.fw [aria-label="Account"]')?.value ?? $$('.fw select').find(x=>[...x.options].some(o=>o.value==='a1'))?.value,'a1','the plan form opens on this source');
 $('[aria-label="Close window"]').click();await settle();
 // Workspaces: a new one starts empty; add one source to it.
 button('+ New').click();await settle();
 assert.match($('.sb-empty').textContent,/no sources yet/);
 $$('.mb-pickbtn').find(b=>b.textContent.startsWith('Sources in workspace')).click();await settle();
 $$('.mb-popitem').find(l=>l.textContent.includes('IC Markets B')).querySelector('input').click();await settle();
 w.document.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape'}));await settle();
 assert.deepEqual(sections().map(x=>x.querySelector('.sb-name').textContent),['IC Markets B']);
 await new Promise(r=>setTimeout(r,900));
 assert.equal(prefPuts.filter(p=>p.key==='md.sources.v1').at(-1).value.length,2,'source workspaces saved for the user');
 console.log('PASS: stage 1 dashboard: workspaces › sources › instruments; pause source and instrument, chart drill-down, backfill, add instrument, new workspace.');

 // Stage 2 · Market intelligence: the screener (default), an instrument across timeframes, sessions.
 w.dispatchEvent(new w.CustomEvent('corei-goto',{detail:{view:'Intelligence'}}));await settle(12);
 assert.match($('.intel-kpis').textContent,/Instruments covered2\/2.*Trend up1.*Warming up1/);
 button('Get history').click();await settle(4);
 assert.deepEqual(intelCalls.at(-1),{plan_id:'p1'},'one click, no reason to type (the server records a default reason)');
 button('Get history for all').click();await settle(4);
 assert.deepEqual(intelCalls.at(-1),{});
 assert.match($('[role=status]').textContent,/3 jobs for 1 instruments/);
 nav('Engine settings').click();await settle(6);
 $$('.cfg-form input[type=checkbox]').find(x=>x.parentElement.textContent.trim()==='D1').click();await settle();
 assert.ok(button('Save engine settings').disabled,'a reason is needed');
 fill($('[aria-label="Reason for the change"]'),'drop D1 for now');await settle();
 button('Save engine settings').click();await settle(4);
 assert.deepEqual(intelCalls.at(-1).timeframes,['M1','M5','M15','H1','H4'],'engine timeframes saved with a reason');
 assert.equal(intelCalls.at(-1).reason,'drop D1 for now');
 nav('Indicators').click();await settle(4);
 assert.match($('.intel').textContent,/Do all strategies need the same EMA\?/);
 button('EMA 9').click();await settle();
 $$('.intel-edit input[type=checkbox]').find(x=>x.parentElement.textContent.trim()==='M1').click();await settle();
 await submit($('.intel-edit'));
 assert.deepEqual(intelCalls.at(-1),{kind:'EMA',params:{period:9},timeframes:['M5','M15','H1','H4','D1'],label:'EMA 9',enabled:true});
 nav('Screener').click();await settle(6);
 const intelRows=()=>$$('.intel-table tbody tr');
 assert.equal(intelRows().length,2,'every collected instrument is listed');
 assert.match(intelRows()[0].textContent,/XAUUSD\.r.*Trend up.*80%/);
 assert.match(intelRows()[1].textContent,/Warming up/);
 button('Volume').click();await settle();
 assert.match($('.intel-table thead').textContent,/Tick vol\..*Rel\. vol\..*vs VWAP %.*OBV/,'column preset: volume');
 button('Standard').click();await settle();
 button('Columns (18)').click();await settle();
 $$('.intel-colpick label').find(l=>l.textContent.trim()==='MACD hist').querySelector('input').click();await settle();
 assert.match($('.intel-table thead').textContent,/MACD hist/,'column chooser adds a column');
 fill($('.intel-bar [aria-label="Regime"]'),'TREND_UP');await settle();
 assert.equal(intelRows().length,1,'regime filter');
 intelRows()[0].click();await settle(6);
 assert.match($('.intel-table').textContent,/H1.*Trend up/);
 assert.equal($$('.intel-chart rect').length,80,'regime strip and volume, one mark each per bar');
 assert.match($('.intel').textContent,/Every feature on H1/);
 nav('Sessions').click();await settle(4);
 assert.match($('.intel-now').textContent,/London \+ New York/);
 nav('Screener').click();await settle(6);
 fill($('.intel-bar [aria-label="Regime"]'),'');fill($('.intel-bar [aria-label="Watchlist"]'),'w1');await settle();
 assert.equal(intelRows().length,1,'watchlist filter');
 assert.match(intelRows()[0].textContent,/XAUUSD\.r/);
 nav('Sources').click();await settle(6);
 assert.match($('.intel-table').textContent,/VT Markets.*VTM_A.*IC Markets.*ICM_B/);
 nav('Rules & alerts').click();await settle(4);
 button('New rule').click();await settle();
 fill($('[aria-label="Rule name"]'),'RSI oversold');await settle();
 button('Save rule').click();await settle(4);
 assert.equal(intelCalls.at(-1).name,'RSI oversold');
 assert.equal(intelCalls.at(-1).op,'CROSSES_BELOW');
 nav('Calendar').click();await settle(4);
 assert.match($('.intel-table').textContent,/USD.*high.*CPI y\/y/);
 console.log('PASS: stage 2 dashboard (KPIs, get history, engine controls), screener (rank, regime filter), instrument across timeframes with chart, sessions.');
 // Select & compare: the comparison board.
 nav('Select & compare').click();await settle(12);
 // Dashboard (default): one workspace with every source and instrument; pickers, filters, grouping, columns, panes.
 const tabs=()=>$$('.mb-tabs [role=tab]').map(b=>b.textContent);
 const pickBtn=l=>$$('.mb-pickbtn').find(b=>b.textContent.startsWith(l));
 const boardRows=()=>$$('.mb-board tbody tr:not(.mb-group)');
 assert.deepEqual(tabs(),['All sources']);
 assert.equal(boardRows().length,2);
 assert.match(pickBtn('Sources').textContent,/All \(2\)/);
 assert.match($('.mb-kpis').textContent,/Feeds live1\/2/);
 assert.match($('.mb-problem').textContent,/IC Markets B: Broker refused the connector version/);
 assert.equal($$('.mb-svg g.up, .mb-svg g.down').length,30,'candles drawn for the first row');
 assert.ok(tickCalls.some(u=>u.includes('seconds=120')),'time & sales loads recent ticks');
 assert.match($('[aria-label=Sources]').textContent,/XAUUSD · 2 sources/,'same instrument from both sources');
 // Sources picker: grouped by provider, searchable; "only" keeps one source.
 pickBtn('Sources').click();await settle();
 assert.deepEqual($$('.mb-popgroup').map(g=>g.textContent),['VT Markets · MT51','IC Markets · MT51']);
 fill($('[aria-label="Search sources"]'),'gold');await settle();
 assert.equal($$('.mb-popitem').length,1);
 $('.mb-popitem .mb-only').click();await settle();
 assert.equal(boardRows().length,1);assert.match(pickBtn('Sources').textContent,/1 of 2/);
 const esc=async()=>{w.document.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape'}));await settle();};
 await esc();assert.equal($('.mb-pop'),null,'Escape closes the picker');
 // Instrument picker lists the register too, by asset class; not-collected ones are marked.
 pickBtn('Instruments').click();await settle();
 assert.match($('.mb-pop').textContent,/Metals.*XAUUSD.*2 sources.*Indices.*NIFTY.*not collected/);
 await esc();
 // Back to all sources; filters, grouping, columns and sort.
 pickBtn('Sources').click();await settle();$$('.mb-poptools button').find(b=>b.textContent==='Reset').click();await settle();await esc();
 assert.equal(boardRows().length,2);
 $$('.mb-seg[aria-label=Status] button').find(b=>b.textContent==='Stale').click();await settle();
 assert.equal(boardRows().length,1,'stale filter');
 $$('.mb-seg[aria-label=Status] button').find(b=>b.textContent==='All').click();await settle();
 fill($('[aria-label="Group rows by"]'),'source');await settle();
 assert.deepEqual($$('.mb-group b').map(b=>b.textContent),['IC Markets B','VT Markets gold']);
 fill($('[aria-label="Group rows by"]'),'none');await settle();
 pickBtn('Columns').click();await settle();
 $$('.mb-popitem').find(l=>l.textContent.startsWith('Provider')).querySelector('input').click();await settle();await esc();
 assert.ok($$('.mb-board th').some(th=>th.textContent.startsWith('Provider')),'column added');
 $$('.mb-board th').find(th=>th.textContent.startsWith('Q')).click();await settle();
 assert.match(boardRows()[0].textContent,/VT Markets gold/,'sorted by quality, best first');
 $$('.mb-seg[aria-label=Charts] button').find(b=>b.textContent==='2').click();await settle();
 assert.equal($$('.mb-charts > section').length,2);
 // Workspaces: one per source; they are saved for the user.
 button('One per source').click();await settle();
 assert.deepEqual(tabs(),['All sources','VT Markets gold','IC Markets B']);
 await new Promise(r=>setTimeout(r,900));
 assert.equal(prefPuts.filter(p=>p.key==='md.workspaces.v2').at(-1).value.length,3,'workspaces saved as a preference');
 assert.equal(boardRows().length,1,'the new workspace shows its source only');
 console.log('PASS: dashboard: source and instrument pickers (grouped, searchable, only), filters, grouping, columns, sort, chart panes, workspaces saved.');
 w.dispatchEvent(new w.CustomEvent('corei-goto',{detail:{view:'Market data'}}));await settle(12);
 nav('Table').click();await settle();

 // Live: collector card and prices; a 42 s old price is flagged.
 assert.ok($('.md-collector').textContent.includes('VT Markets gold'));assert.ok($('.md-collector').textContent.includes('live'));
 // A refused login is explained in plain words, with the broker's own message and the next step.
 const problem=$('.md-problem');assert.ok(problem.textContent.includes('IC Markets B: Broker refused the connector version'));
 assert.ok(problem.textContent.includes('OLD_VERSION'));assert.ok(problem.textContent.includes('retrying every 5 minutes'));
 const rows=$$('.md-live tbody tr');assert.equal(rows.length,2);
 assert.ok(rows[0].textContent.includes('2401.15'));assert.equal(rows[0].querySelectorAll('td')[5].textContent,'25');
 assert.ok(rows[1].querySelector('.md-bad'));
 console.log('PASS: live prices with spread, age and score; collector status; refused login explained in plain words.');

 // Plans paused by the disk guard: listed with the disk level; no resume while the disk is at the pause level; then one audited step.
 diskPaused={items:[{id:'p8',code:'NIFTY_RES',broker_symbol:'NIFTY',account_code:'UPX_1',purpose:'RESEARCH',status_reason:'Paused automatically: disk 92.4% used (limit 92.0%)'},
   {id:'p9',code:'BANKNIFTY_RES',broker_symbol:'BANKNIFTY',account_code:'UPX_1',purpose:'RESEARCH',status_reason:'Paused automatically: disk 92.4% used (limit 92.0%)'}],
  disk:{used_pct:94,free_gb:13,warn_pct:85,pause_pct:92},can_resume:false,why_not:'The disk is 94% full, at or above the pause level of 92%: the guard would pause the plans again at once. Free space first.'};
 nav('Collection plans').click();await settle();
 { const box=()=>$('[aria-label="Paused by the disk guard"]');
   assert.ok(box(),'the plans the disk guard paused are listed on the plans screen');
   assert.match(box().textContent,/2 plan\(s\) collect nothing: NIFTY_RES \(NIFTY, UPX_1\), BANKNIFTY_RES \(BANKNIFTY, UPX_1\)/);
   assert.match(box().textContent,/Disk now 94% full, 13 GB free \(the guard pauses at 92%\)\. The disk is 94% full.*Free space first/);
   const resumeBtn=()=>[...box().querySelectorAll('button')].find(b=>/Resume all 2/.test(b.textContent));
   assert.ok(resumeBtn().disabled,'no resume while the disk is at or above the pause level');
   diskPaused={...diskPaused,disk:{...diskPaused.disk,used_pct:81,free_gb:37},can_resume:true,why_not:null};
   [...box().querySelectorAll('button')].find(b=>b.textContent==='Check again').click();await settle(4);
   assert.ok(!resumeBtn().disabled);assert.match(box().textContent,/Disk now 81% full, 37 GB free/);
   w.prompt=()=>'space was freed on 1 Jan';
   resumeBtn().click();await settle(4);
   assert.deepEqual(diskResume,[{reason:'space was freed on 1 Jan'}]);
   assert.match(box().textContent,/Resumed: NIFTY_RES, BANKNIFTY_RES\./);
   w.prompt=()=>'';
   console.log('PASS: collection plans: the plans the disk guard paused with the disk level; resume held back at the pause level, then one step with a reason.'); }
 // Plans: matrix, then a new plan with a live size estimate; starting a LIVE trading feed goes for approval.
 assert.ok($$('.cfg-table tbody tr').some(r=>r.textContent.includes('GOLD_A')),'plans list by default');
 button('Matrix').click();await settle(2);assert.ok($('.md-matrix').textContent.includes('XAUUSD'));assert.ok($('.md-cell-line').textContent.includes('active'));
 button('New collection plan').click();await settle(2);
 fill($('[aria-label="Plan code"]'),'gold_b');fill($('[aria-label="Plan account"]'),'a2');fill($('[aria-label="Broker symbol"]'),'XAUUSD');
 fill($('[aria-label="Plan instrument"]'),'i1');fill($('[aria-label="Plan role"]'),'BACKUP');await settle(2);
 await new Promise(r=>setTimeout(r,500));await settle(2);
 assert.ok(estimates.length>0);assert.equal(estimates.at(-1).code,'GOLD_B');
 assert.ok($('.md-estimate').textContent.includes('173,000'));
 await submit($('#md-plan-form'));
 assert.equal(created[0].feed_role,'BACKUP');assert.equal(created[0].instrument_id,'i1');assert.equal(created[0].max_spread_points,null);
 button('Start collecting…').click();await settle(2);
 fill($('[aria-label="Status reason"]'),'Second source for gold');await submit($('[aria-label="Change plan status"] form'));
 assert.deepEqual(statusCalls[0],{status:'ACTIVE',version:1,reason:'Second source for gold'});
 assert.ok($('[role="status"]').textContent.includes('Sent for approval'));
 $('[aria-label="Close window"]').click();await settle(2);
 console.log('PASS: plans matrix, new plan with size estimate, LIVE trading feed sent for approval.');

 // The plan form searches the source's own list: type a name, pick it; a missing instrument is created from the source's details.
 button('New collection plan').click();await settle(2);
 fill($('[aria-label="Plan account"]'),'a1');fill($('[aria-label="Broker symbol"]'),'silver');await new Promise(r=>setTimeout(r,400));await settle(2);
 const hit=[...w.document.querySelectorAll('.md-suggest li')].find(li=>li.textContent.includes('XAGUSD.r'));
 assert.ok(hit,'matching symbols from the source list');
 hit.dispatchEvent(new w.MouseEvent('mousedown',{bubbles:true}));await settle(2);
 assert.equal($('[aria-label="Broker symbol"]').value,'XAGUSD.r');
 assert.equal($('[aria-label="Plan code"]').value,'VTM_A_XAGUSD');
 // One step (0.68.0): saving creates the instrument and its mapping from the source's details, then the plan.
 assert.ok($('[aria-label="Create the instrument automatically"]').checked,'on by default');
 fill($('[aria-label="Plan name"]'),'Silver · VTM A');
 const before=created.length;
 await submit($('#md-plan-form'));await settle(3);
 assert.deepEqual(catalogCalls.at(-1),{broker_symbol:'XAGUSD.r'});
 const sent=created.at(-1);assert.equal(created.length,before+1);
 assert.equal(sent.instrument_id,'i9');assert.equal(sent.name,'Silver · VTM A');assert.equal(sent.purpose,'TRADING_FEED');
 for(const k of ['collector_error','health','health_detail','status','id','version','account_code'])assert.ok(!(k in sent),`no read-only field ${k} is sent`);
 assert.match($('[role="status"]').textContent,/Saved, with its instrument and symbol mapping/);
 $('[aria-label="Close window"]').click();await settle(2);
 console.log('PASS: plan form finds the broker symbol in the source list; saving creates the instrument, its mapping and the plan in one step; only plan fields are sent.');

 nav('Controls').click();await settle();
 button('Pause everything…').click();await settle(2);
 fill($('[aria-label="Switch reason"]'),'Broker maintenance');await submit($('[aria-label="Collection switch"] form'));
 assert.deepEqual(switches.filter(x=>x.url.endsWith('/ALL'))[0].body,{paused:true,version:1,reason:'Broker maintenance'});
 assert.ok($('.md-switch').textContent.includes('PAUSED'));
 nav('Quality').click();await settle();
 const q=$$('.md-quality tbody tr');assert.equal(q.length,2);assert.ok(q[0].textContent.includes('XAUUSD'));assert.equal(q[1].querySelector('td').textContent,'');assert.ok(q[1].textContent.includes('3.1 bp'));
 q[0].click();await settle();assert.ok($('.md-spark .md-bar'));
 nav('Gaps & collector').click();await settle();
 assert.match($('[aria-label="Collector lease"]').textContent,/Collecting: ubuntu-ws1.*live/);
 assert.match($('[aria-label="Gaps"]').textContent,/2026-12-02GOLD_A · XAUUSD1380136010:00–10:19queued/);
 console.log('PASS: market data: the nightly gap scan per plan and day, and the collector holding the lease.');
 nav('Backfill').click();await settle(3);
 fill($('[aria-label="Import source"]'),$('[aria-label="Import source"]').options[1].value);fill($('[aria-label="Import timeframe"]'),'H1');
 fill($('[aria-label="Import vendor"]'),'Dukascopy');fill($('[aria-label="Import licence"]'),'personal research use');
 fill($('[aria-label="Import CSV"]'),'time,open,high,low,close\n2026-01-01T00:00:00Z,2000,2001,1999,2000');fill($('[aria-label="Import reason"]'),'deep history');
 await submit($('[aria-label="Import bars"]'));await settle(4);
 assert.deepEqual([imports[0].timeframe,imports[0].vendor,imports[0].licence],['H1','Dukascopy','personal research use']);
 assert.match($('[aria-label="Import bars"]').textContent,/Imported 3 bars; 1 already there were kept/);
 assert.match($('[aria-label="Imports"]').textContent,/Dukascopypersonal research use3 added · 1 kept.*abcdef012345/);
 console.log('PASS: market data: bars imported from a vendor file with licence and fingerprint; existing bars kept.');
 nav('Events').click();await settle();assert.ok($('.md-sev-CRITICAL').textContent.includes('feed switch'));
 nav('Archive').click();await settle();assert.ok($$('code').some(c=>c.textContent.startsWith('aaaaaaaaaaaa')));
 console.log('PASS: collection switch with reason, broker comparison, events, archive and backups.');
 assert.deepEqual(errors,[]);
 w.close();
})().catch(e=>{console.error(String(e&&e.stack||e).slice(0,4000));process.exit(1)});
