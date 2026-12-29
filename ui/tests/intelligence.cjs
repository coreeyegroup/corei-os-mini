// 1.39.0 (DEC-191): the Signal cockpit (instrument view: every formula with strength and measured probability, the Brain's
// decision and why, the plan with the odds of each level, the chart fallback, a formula's truth card with promotion; held
// decisions approved; watches; the research factory; research settings; evidence grades) and the Command view (attention
// queue first, the five lenses, the account drawer, saved views).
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
 const layout={version:1,workspace:'Research',activity:'Cockpit',groups:[['Cockpit']],active:['Cockpit'],focus:0,left:false,right:false,bottom:false,axis:'row',leftWidth:220,rightWidth:270,bottomHeight:180,maximized:false};
 const dom=new JSDOM('<html><body><div id="root"></div></body></html>',{url:'https://corei-os-mini.coreeye.in',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;const errors=[];w.addEventListener('error',e=>errors.push(e.message));
 w.HTMLElement.prototype.scrollIntoView=function(){};
 w.localStorage.setItem('corei-os-mini.workstation.layout.v1',JSON.stringify(layout));
 w.confirm=()=>true;w.prompt=()=>'';
 const ok=(body,status=200)=>({ok:true,status,json:async()=>body});
 const fail=(status,detail)=>({ok:false,status,json:async()=>({detail})});
 const calls=[];
 const now=new Date().toISOString();
 const bars=Array.from({length:300},(_,i)=>({t:new Date(Date.UTC(2026,10,1,i)).toISOString(),o:1.08+i*1e-5,h:1.0805+i*1e-5,l:1.0795+i*1e-5,c:1.0801+i*1e-5}));
 const formulas=[
  {kind:'EMA_TREND',no:1,label:'EMA trend',family:'Trend',grade:'B',source:'practitioner',score:72,side:'BUY',computable:true,needs:[],status:'PRODUCTION',id:'c1',
   p_tp1:0.58,p_tp2:0.31,p_sl:0.40,edge_r:0.21,exp_r:0.18,t_stat:3.4,q_value:0.02,n_events:214,n_eff:180,ece:0.03,stability:0.8,suggest:{sl_atr:0.8,tp1_atr:1.1,tp2_atr:2.2},
   now:{tp1:{p:0.62,own_n:96,borrowed:0.17},tp2:{p:0.33},sl:{p:0.37}},stats_brief:{best_session:{value:'LDN_NY'}}},
  {kind:'TSMOM',no:71,label:'Time-series momentum',family:'Institutional quant',grade:'A',source:'Moskowitz, Ooi, Pedersen 2012',score:40,side:'BUY',computable:true,needs:[],status:'CANDIDATE',id:'c2',
   p_tp1:0.53,edge_r:0.04,t_stat:1.2,n_events:60,n_eff:40,why_not:['t 1.2 below 3.0']},
  {kind:'PAIRS_DISTANCE',no:81,label:'Pairs (distance)',family:'Relative value',grade:'A',source:'GGR 2006',score:null,side:null,computable:false,needs:['second'],status:'NEEDS_DATA'},
 ];
 const brain={decision:'TAKE',side:'BUY',p:0.61,baseline_p:0.5,edge_p:0.11,size_multiplier:0.8,confidence:0.83,independent_views:7,formulas:62,eligible:1,research_only:false,
  why:[],views:[{kind:'EMA_TREND',family:'Trend',members:['EMA_TREND','TRIPLE_MA'],status:'PRODUCTION',side:'BUY',p:0.62,own_n:96,borrowed:0.17,weight:1,active:true}],
  contributions:[{view:'EMA_TREND',side:'BUY',pp:11}],counterfactual:['if market state stops being trend with: 52 % → SKIP'],meta:{used:false,why:'12 past events (need 30) — the table average is used'},
  selection:{variants:[{k:1,trades:40,mean_r:0.2,sr:0.3,dsr:0.7}],best_k:1,pbo:0.2},portfolio:{notes:[]}};
 const plan={side:'BUY',entry:'1.08300',entry_basis:'market',order_type:'MARKET',sl:'1.08210',sl_basis:'recent swing',tp1:'1.08420',tp1_basis:'learned target',tp2:'1.08540',tp2_basis:'learned target',
  invalidation:'1.08210',sl_atr:0.9,tp1_atr:1.2,tp2_atr:2.4,r_tp1:1.33,r_tp2:2.67,odds:{n:180,p_tp1:0.6,p_tp2:0.3,p_sl:0.39,exp_r:0.17},partial:0.5,valid_bars:3,valid_until:now,expected_r:0.17,
  learned:{sl_atr:0.8},size:{account:'VTM_A',currency:'USD',equity:'10000',risk_pct:0.5,multiplier:0.8,risk_money:'40.00',quantity:'0.44',legs:[{quantity:'0.22',take_profit:'1.08420'},{quantity:'0.22',take_profit:'1.08540'}],notional:'47652.00',notes:[]}};
 const view={instrument:{symbol:'EURUSD'},account_id:'a1',symbol:'EURUSD',timeframe:'H1',bars:1500,last_bar:now,close:1.083,atr:0.001,
  context:{BUY:{regime:'TREND_WITH',vol:'LOW',session:'LONDON'},SELL:{regime:'TREND_AGAINST',vol:'LOW',session:'LONDON'}},context_labels:{regime:'Market state',vol:'Volatility',session:'Session'},
  formulas,filters:[{kind:'CHOPPINESS',label:'Choppiness index',score:35}],brain,plan,chart:{bars,lines:{'EMA_TREND · ema':bars.map(b=>b.c)},events:[{t:bars[10].t,side:'BUY',first:'TP1',r:0.5}]},
  counts:{formulas:81,computable:62,measured:60,production:1,validated:3,watch:0},last_run:{status:'DONE',started_at:now,finished_at:now},watch:null};
 const card={kind:'EMA_TREND',label:'EMA trend',status:'VALIDATED',id:'c1',grade:'B',source:'practitioner',equation:'score = …',n_events:214,n_eff:180,p_tp1:0.58,baseline_p:0.5,edge_r:0.21,t_stat:3.4,
  q_value:0.02,ece:0.03,stability:0.8,why_not:[],stats:{labels:{tp1:{p:0.58,raw:0.59,band:[0.52,0.65],prior:0.55,borrowed:0.1}},oos:{n:150,calibration:{bins:[{lo:0.5,pred:0.55,obs:0.57,n:80}],brier:0.23,brier_base:0.25},edge_r:0.15,t:2.6},
   suggest:{sl_atr:0.8,tp1_atr:1.1,tp2_atr:2.2,winners_mae_q:0.7},works_when:[{feature:'session',value:'LDN_NY',p:0.66,n:40}],fails_when:[{feature:'regime',value:'RANGE',p:0.45,n:30}],
   lifts:{session:[{value:'LDN_NY',p:0.66,lift:0.08,n:40,enough:true}]},years:{groups:[{group:'2025',n:100,hit:0.6,edge_r:0.2}]}},
  events:[{t:now,side:'BUY',kind:'ENTRY',score:72,first:'TP2',r:1.5,mfe:2.4,mae:0.3,ctx:{regime:'TREND_WITH',session:'LONDON'}}],log:[{id:1,at:now,status_from:'CANDIDATE',status_to:'VALIDATED',actor:'factory',reason:'passed'}],live:{n:0}};
 let protection=[{id:'s1',broker_symbol:'EURUSD',timeframe:'H1',mode:'BROKER',quantity:'0.05',remaining:'0.05',client_order_id:'c-2',from_stop:'1.078',to_stop:'1.0801',basis:'ENTRY',stop_now:'1.078',state:'MANUAL_REQUIRED',reason:'the broker holds the stop of a filled position: move it at the broker, then confirm it here'}];
let decisions=[{id:'d1',bar_time:now,broker_symbol:'EURUSD',timeframe:'H1',decision:'TAKE',side:'BUY',p_final:0.61,plan,state:'PENDING',state_reason:'',why:{research_only:false},trade_account_code:'VTM_A'}];
 let watches=[];let views=[];
 const accounts=[{id:'a1',code:'VTM_A',name:'Main',holder:'Yatheesh',relationship:'OWN',provider:'VT Markets',connection:'VTM_L3',environment:'DEMO',currency:'USD',login_state:'EXPIRING',login_expires_at:now,
   equity:'10000',day_pnl:'-12.5',positions:1,gross_exposure:'108000',open_orders:1,unknown_orders:1,held_orders:0,rejected_24h:0,last_fill:now,breaks:2,strategies:['EMA_FAST'],watches:1,kill_switches:[],
   risk:[{kind:'MAX_DAILY_LOSS',scope:'ACCOUNT',limit:'100',used:'85',pct:85,level:'AMBER'}],risk_worst_pct:85},
  {id:'a2',code:'UPX_1',name:'Upstox',holder:'Yatheesh',relationship:'OWN',provider:'Upstox',connection:'UPX',environment:'LIVE',currency:'INR',login_state:'OK',equity:'100000',day_pnl:'250',positions:0,
   open_orders:0,unknown_orders:0,held_orders:0,breaks:0,strategies:[],watches:0,kill_switches:[],risk:[],risk_worst_pct:null}];
 const kpis={accounts:2,live:1,equity:{USD:'10000',INR:'100000'},day_pnl:{USD:'-12.5',INR:'250'},positions:1,open_orders:1,unknown_orders:1,breaks:2,kill_switches:0,risk_amber:1,risk_red:0};
 let proofRuns=[];
 w.fetch=async(url,options={})=>{
  const method=options.method||'GET';const body=options.body?JSON.parse(options.body):undefined;calls.push({url,method,body});
  if(url.endsWith('/operator/session'))return ok({username:'ops',display_name:'Ops',roles:['ADMIN','TRADING_OPS','RISK_APPROVER'],must_change_password:false});
  if(url.includes('/cockpit/targets'))return ok({items:[{account_id:'a1',broker_symbol:'EURUSD',account_code:'VTM_A',proven:3,measured:62},{account_id:'a0',broker_symbol:'EURUSD-VIP',account_code:'VTM_B',proven:0,measured:0}],watches});
  if(url.includes('/config/accounts'))return ok({items:[{id:'a1',code:'VTM_A'},{id:'a2',code:'UPX_1'}]});
  if(url.includes('/cockpit/view?'))return ok(view);
  if(url.includes('/cockpit/formula?'))return ok(card);
  if(url.includes('/cockpit/truth/cells/c1/library')&&method==='POST')return ok({id:'sd1',code:'EMA_TREND',kind:'EMA_TREND',threshold:'40'},200);
  if(url.includes('/cockpit/truth/cells/c1/status')&&method==='POST'){card.status=body.status;card.log.unshift({id:2,at:now,status_from:'VALIDATED',status_to:body.status,actor:'ops',reason:body.reason});return ok({status:body.status});}
  if(url.includes('/cockpit/truth/cells'))return ok({items:[{id:'c1',kind:'EMA_TREND',account_id:'a1',broker_symbol:'EURUSD',account_code:'VTM_A',timeframe:'H1',status:'PRODUCTION',n_events:214,p_tp1:0.58,baseline_p:0.5,edge_r:0.21,t_stat:3.4,q_value:0.02,ece:0.03,stability:0.8,why_not:[]}],counts:{PRODUCTION:1,CANDIDATE:58,NEEDS_DATA:19}});
  if(url.includes('/cockpit/history?'))return ok({items:{H1:{bars:55617,first:'2018-01-01T00:00:00+00:00',last:now},D1:{bars:4403,first:'2010-01-01T00:00:00+00:00',last:now},M15:{bars:300,first:'2026-12-01T00:00:00+00:00',last:now}},min_bars:1000});
  if(url.includes('/cockpit/truth/runs'))return ok({items:[...proofRuns,{id:'r1',trigger:'NIGHTLY',started_by:'factory',status:'DONE',started_at:now,stats:{cells:78,validated:4,needs_data:19,errors:[]}}]});
  if(url.includes('/cockpit/truth/run')&&method==='POST'){proofRuns=[{id:'r2',trigger:'MANUAL',started_by:'ops',status:'RUNNING',started_at:now,scope:{instruments:body.instruments,timeframes:body.timeframes},
    stats:{targets:['EURUSD'],timeframes:body.timeframes,formulas:81,progress:{done:1,total:2,now:'EURUSD H1'}}}];return ok({id:'r2',status:'RUNNING'},202);}
  if(url.includes('/cockpit/decisions/d1/history'))return ok({items:[{id:1,at:now,event:'GENERATED',state:'PENDING',actor:'cockpit loop',reason:'two proven views agree',orders:[]},{id:2,at:now,event:'REFUSED',state:'PENDING',actor:'ops',reason:'MARKET_CLOSED: FX is closed',orders:[]}]});
  if(url.includes('/cockpit/tick')&&method==='POST')return ok({decisions:1,expired:0,resolved:0,placed:false,why_not_placed:['"Run the loop now" evaluates only: it never places an order; AUTO plans are held for approval']});
  if(url.includes('/cockpit/decisions/d1/approve')){decisions=decisions.map(d=>({...d,state:'PLACED'}));return ok({id:'d1',state:'PLACED',placed:[{state:'FILLED'},{state:'FILLED'}],
    result:{orders:[{word:'FILLED'},{word:'FILLED'}],text:'2 filled',all_refused:false}});}
  if(url.includes('/cockpit/protection/s1/resolve')){protection=[];return ok({id:'s1',state:'MANUAL_DONE'});}
  if(url.includes('/cockpit/protection'))return ok({items:protection});
  if(url.includes('/cockpit/decisions'))return ok({items:decisions.filter(d=>!url.includes('state=')||url.includes('state='+d.state))});
  if(url.includes('/cockpit/watches')&&method==='POST'){const x={id:'w1',account_id:'a1',broker_symbol:body.broker_symbol,timeframe:body.timeframe,mode:body.mode,pick:body.pick??'AUTO',kinds:[],status:'ACTIVE',order_mode:'PAPER',risk_pct:body.risk_pct,version:1,account_code:'VTM_A',live:{n:0}};watches=[x];return ok(x,201);}
  if(url.includes('/cockpit/watches'))return ok({items:watches});
  if(url.includes('/cockpit/settings')&&method==='PUT')return ok({...body.value,_version:2});
  if(url.includes('/cockpit/settings'))return ok({value:{take_p:0.55,sl_atr:1,enabled:true,timeframes:['H1'],horizon:{H1:24}},version:1,defaults:{take_p:0.55,sl_atr:1,enabled:true,timeframes:['M15'],horizon:{H1:24}}});
  if(url.includes('/cockpit/grades'))return ok({items:[{kind:'TSMOM',label:'Time-series momentum',family:'Institutional quant',role:'SIGNAL',grade:'A',source:'Moskowitz, Ooi, Pedersen 2012'}]});
  if(url.includes('/command/attention'))return ok({items:[{severity:'CRITICAL',area:'Execution',title:'VTM_A: 1 order(s) with an unknown outcome',detail:'Resolve by asking the broker.',goto:{view:'Execution',section:'orders'}},
   {severity:'WARNING',area:'Risk',title:'VTM_A: max daily loss 85 % used',detail:'used 85 of 100',goto:{view:'Risk',section:'limits'}}]});
  if(url.includes('/command/accounts/a1'))return ok({account:accounts[0],limits:[{id:'l1',kind:'MAX_DAILY_LOSS',scope:'ACCOUNT',value:'100',enabled:true}],positions:[{id:'p1',symbol:'EURUSD',mode:'PAPER',quantity:'0.1',avg_price:'1.08'}],
   orders:[{id:'o1',created_at:now,symbol:'EURUSD',side:'BUY',quantity:'0.1',filled_qty:'0',source:'COCKPIT',state:'UNKNOWN'}],fills:[],strategies:[],breaks:[],activity:[]});
  if(url.includes('/command/views')&&method==='POST'){const v={id:'v1',name:body.name,lens:body.lens,config:body.config,shared:body.shared,pinned:false,owner:'ops',mine:true,version:1};views=[v];return ok(v,201);}
  if(url.includes('/command/views'))return ok({items:views});
  if(url.includes('/command?')){const lens=new URL(url,'https://x').searchParams.get('lens');const base={lens,kpis,accounts};
   if(lens==='PERSON')return ok({...base,groups:[{key:'Yatheesh',title:'Yatheesh',accounts,kpis,logins:['ops']}]});
   if(lens==='BROKER')return ok({...base,groups:[{key:'VT Markets',title:'VT Markets',accounts:[accounts[0]],kpis,connections:['VTM_L3'],login_expiring:1,rejected_24h:0,breaks:2}],feeds:[]});
   if(lens==='STRATEGY')return ok({...base,strategies:[{id:'dep1',strategy_code:'EMA_FAST',name:'EMA fast',version:1,symbol:'EURUSD',account_code:'VTM_A',mode:'PAPER',status:'ACTIVE',drift:{drift:{status:'DRIFT'}}}],watches:[]});
   if(lens==='RISK')return ok({...base,matrix:{kinds:['MAX_DAILY_LOSS'],rows:[{account:'VTM_A',id:'a1',holder:'Yatheesh',environment:'DEMO',cells:{MAX_DAILY_LOSS:accounts[0].risk[0]},kill_switches:[]}]}});
   return ok({...base,blotter:[{id:'o1',created_at:now,account_code:'VTM_A',symbol:'EURUSD',side:'BUY',quantity:'0.1',filled_qty:'0',source:'COCKPIT',mode:'PAPER',state:'UNKNOWN',reasons:[]}],pending_plans:[]});}
  return fail(404,'Not mocked: '+url);
 };
 w.eval(js);await settle(14);
 const shownView=()=>[...w.document.querySelectorAll('.group.focused .view > div:not([hidden])')][0]||w.document;
 const $$=s=>{const r=[...shownView().querySelectorAll(s)];return r.length?r:[...w.document.querySelectorAll(s)];};
 const $=s=>$$(s)[0];
 const text=()=>shownView().textContent;
 const fill=(el,value)=>{const proto=el.tagName==='SELECT'?w.HTMLSelectElement.prototype:w.HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(el,value);el.dispatchEvent(new w.Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));};
 const nav=label=>$$('.cfg-nav button').find(b=>b.querySelector('span')&&b.querySelector('span').textContent===label);
 const button=t=>$$('button').find(b=>b.textContent.trim()===t);
 const go=async v=>{w.dispatchEvent(new w.CustomEvent('corei-goto',{detail:{view:v}}));await settle(12);};

 // --- the instrument cockpit
 await settle(10);
 assert.ok(text().includes('EMA_TREND'),'every formula is listed');
 assert.match(text(),/probability\s*61\.0 %/,'the Brain decision with its probability');
 assert.match(text(),/7 independent views of 62 formulas/);
 assert.ok($('[aria-label="Trade plan"]'),'the plan');
 assert.match($('[aria-label="Trade plan"]').textContent,/1\.08210/);
 assert.match($('[aria-label="Trade plan"]').textContent,/reached before the stop 60 %/,'odds of each level at these distances');
 assert.match(text(),/Chart drawing is not available in this browser/,'no canvas here: plan levels as text');
 assert.match(text(),/0\.22 → 1\.08420 \+ 0\.22 → 1\.08540/,'two legs: TP1 part and TP2 part');
 // 1.40.6: the researched instrument first, each labelled; links to every home; the Brain's views open their card
 assert.match($('select[aria-label="Cockpit instrument"]').selectedOptions[0].textContent,/EURUSD · VTM_A · 3 proven/,'opens on the researched instrument');
 assert.match([...$('select[aria-label="Cockpit instrument"]').options].map(o=>o.textContent).join('|'),/EURUSD-VIP · VTM_B · not researched/);
 assert.equal($$('[aria-label="Open in its home"] button').length,7,'links to data, signals, research, deployments, decision queue, limits, kill switches');
 const viewRow=$$('[aria-label="Brain decision"] tbody tr').find(r=>r.classList.contains('sck-click'));
 assert.ok(viewRow,'the Brain views are clickable');
 viewRow.dispatchEvent(new w.MouseEvent('click',{bubbles:true}));await settle(8);
 assert.ok($('.sck-card[role="region"]'),'a Brain view opens its formula card');
 button('close').click();await settle(4);
 const rows=$$('[aria-label="Formulas"] tbody tr');
 assert.equal(rows.length,3);
 fill($('select[aria-label="Grade"]'),'A');await settle(4);
 assert.equal($$('[aria-label="Formulas"] tbody tr').length,2,'filter by evidence grade');
 fill($('select[aria-label="Grade"]'),'');await settle(4);
 $$('[aria-label="Formulas"] tbody tr').find(r=>r.textContent.includes('EMA_TREND')).dispatchEvent(new w.MouseEvent('click',{bubbles:true}));await settle(8);
 assert.ok($('[aria-label="EMA_TREND truth"]'),'the formula card opens');
 assert.match($('[aria-label="EMA_TREND truth"]').textContent,/Out-of-sample calibration/);
 fill($('input[aria-label="Status reason"]'),'reviewed the out-of-sample evidence');await settle(2);
 button('Promote to Production').click();await settle(8);
 assert.ok(calls.some(c=>c.url.includes('/cockpit/truth/cells/c1/status')&&c.body.status==='PRODUCTION'),'promotion asked with a reason');
 button('Watch (ask me)').click();await settle(8);
 assert.ok(calls.some(c=>c.url.endsWith('/cockpit/watches')&&c.method==='POST'&&c.body.mode==='ASK'),'watch from the cockpit');
 console.log('PASS: cockpit instrument view: every formula with strength and measured probability, the Brain with its views and why, the plan with the odds of each level and two legs, chart fallback, filters, the truth card and promotion, watch.');

 // --- decisions
 nav('Decisions').click();await settle(10);
 assert.ok($('[aria-label="Cockpit decisions"]'));
 assert.match($('[aria-label="Cockpit decisions"]').textContent,/1\.08420/);
 // 1.47.0: the plan's history, and a loop run by hand that says it placed nothing
 $('[aria-label="History d1"]').click();await settle(8);
 assert.match($('[aria-label="Plan history"]').textContent,/Generated[\s\S]*cockpit loop[\s\S]*Refused[\s\S]*MARKET_CLOSED/i);
 assert.match(text(),/its orders end/);
 button('Run the loop now').click();await settle(8);
 assert.match(text(),/evaluates only: it never places an order/);
 assert.ok([...$('select[aria-label="Decision state"]').options].some(o=>o.value==='SUPERSEDED'),'superseded plans can be listed');
 button('Approve').click();await settle(8);
 assert.ok(calls.some(c=>c.url.includes('/cockpit/decisions/d1/approve')&&c.method==='POST'));
 // 1.48.0 (EX-05, EX-02): the message says what became of the orders; a protection step that needs a person is listed and confirmed
 assert.match(text(),/2 order\(s\): 2 filled/);
 const steps=$('[aria-label="Protection steps"]');
 assert.match(steps.textContent,/EURUSD H1.*broker.*1\.078.*1\.0801.*to do by hand.*move it at the broker/i);
 [...steps.querySelectorAll('button')].find(b=>b.textContent==='I moved the stop…').click();await settle(4);
 fill($('[aria-label="Observed stop"]'),'1.08012');fill($('[aria-label="Protection reason"]'),'moved in the terminal');await settle(2);
 [...$('[aria-label="Confirm protection step"]').querySelectorAll('button')].find(b=>b.textContent==='Record').click();await settle(8);
 assert.deepEqual(calls.find(c=>c.url.includes('/cockpit/protection/s1/resolve')).body,{outcome:'MOVED',reason:'moved in the terminal',observed_stop:'1.08012'});
 assert.match(text(),/Protection after TP1: no step needs you/);
 console.log('PASS: cockpit: the approve message tells what became of the orders; a stop to move by hand after TP1 is listed and confirmed with the stop seen at the broker.');
 assert.ok(calls.some(c=>c.url.includes('/cockpit/view?')&&c.url.includes('order_mode=PAPER')),'the size is asked for one book');
 console.log('PASS: cockpit decisions: plan history, a hand-run loop places nothing, a held plan approved, two orders placed; size asked per book.');

 // --- research, watches, settings, grades
 nav('Research factory').click();await settle(10);
 assert.ok($('[aria-label="Research runs"]'));
 assert.match($('[aria-label="Research cells"]').textContent,/EMA_TREND/);
 $$('[aria-label="Research cells"] tbody tr')[0].dispatchEvent(new w.MouseEvent('click',{bubbles:true}));await settle(8);
 assert.ok($('[aria-label="EMA_TREND truth"]'),'a research cell opens its formula card (status, evidence, promote)');
 assert.ok(calls.some(c=>c.url.includes('/cockpit/formula?')&&c.url.includes('account_id=a1')&&c.url.includes('tf=H1')&&c.url.includes('kind=EMA_TREND')),'the card is for that cell');
 button('Run now').click();await settle(6);
 assert.ok(calls.some(c=>c.url.endsWith('/cockpit/truth/run')&&c.method==='POST'));
 // 1.43.1: Formula proof — pick (no typing), run with progress, result banner, grouped cards
 assert.match($('select[aria-label="Proof instrument"]').selectedOptions[0].textContent,/EURUSD · VTM_A · 3 proven/);
 const tfBox=$('[aria-label="Proof timeframes"]');
 assert.match(tfBox.textContent,/H1 55,617 bars since 2018.*D1 4,403 bars since 2010/);
 const m15=[...tfBox.querySelectorAll('label')].find(l=>/M15/.test(l.textContent)).querySelector('input');
 assert.ok(m15.disabled,'too little history: greyed out');
 assert.ok(button('Load history…'),'a way to load more history');
 assert.ok([...tfBox.querySelectorAll('label')].find(l=>/H1/.test(l.textContent)).querySelector('input').checked,'timeframes with enough history are ticked');
 assert.ok($('[aria-label="Proven, waiting for approval"]')&&$('[aria-label="In use (Production)"]'),'results grouped by what to do');
 assert.match($('[aria-label="In use (Production)"]').textContent,/EMA_TREND.*H1.*t 3\.4/);
 const before=calls.length;
 button('Run research').click();await settle(6);
 const post=calls.slice(before).find(c=>c.url.endsWith('/cockpit/truth/run')&&c.method==='POST');
 assert.deepEqual(post.body,{instruments:['a1|EURUSD'],timeframes:['H1','D1']});
 assert.match(text(),/Started: EURUSD, H1, D1, all formulas/);
 assert.match($('.proof-banner').textContent,/Running.*EURUSD.*81 formulas.*now: EURUSD H1.*step 1 of 2/);
 assert.ok($$('button').find(b=>b.textContent==='Research running…').disabled,'a second run cannot start');
 proofRuns=[{...proofRuns[0],status:'DONE',finished_at:new Date(Date.parse(now)+72000).toISOString(),stats:{...proofRuns[0].stats,progress:{done:2,total:2,now:''},needs_data:19,validated:1,
   proven:[{kind:'CAMARILLA',symbol:'EURUSD',tf:'H1',status:'VALIDATED',t:6.75}],close:[{kind:'CPR',tf:'H1',t:2.9,why:['t 2.9 below 3.0']}]}}];
 await new Promise(r=>setTimeout(r,2200));await settle(6);
 assert.match($('.proof-banner').textContent,/Done in 72 s.*1 proven \(CAMARILLA H1, t 6\.8\).*1 close.*19 need data/);
 $('[aria-label="In use (Production)"] .proof-card').click();await settle(8);
 assert.ok($('[aria-label="EMA_TREND truth"]'),'a result card opens the formula card');
 fill($('input[aria-label="Status reason"]'),'proven on EURUSD H1');await settle(2);
 button('Add to my library').click();await settle(6);
 assert.deepEqual(calls.find(c=>c.url.endsWith('/cockpit/truth/cells/c1/library')).body,{reason:'proven on EURUSD H1'});
 assert.match(text(),/Added to your signal library as EMA_TREND \(threshold 40\)/);
 console.log('PASS: formula proof: pick without typing, history per timeframe, run with progress and a guard, result banner, grouped cards, add to library.');
 nav('Watches').click();await settle(10);
 assert.match($('[aria-label="Watches"]').textContent,/EURUSD H1/);
 nav('Research settings').click();await settle(10);
 assert.ok($('input[aria-label="take_p"]'),'every setting is a field');
 fill($('input[aria-label="take_p"]'),'0.6');fill($('input[aria-label="Settings reason"]'),'stricter take level');await settle(2);
 button('Save settings').click();await settle(6);
 const put=calls.find(c=>c.url.endsWith('/cockpit/settings')&&c.method==='PUT');
 assert.equal(put.body.value.take_p,0.6);assert.deepEqual(put.body.value.horizon,{H1:24},'tables stay tables');
 nav('Evidence grades').click();await settle(8);
 assert.match($('[aria-label="Evidence grades"]').textContent,/Moskowitz/);
 console.log('PASS: cockpit research factory, watches, research settings and evidence grades.');

 // --- the Command view
 await go('Command');await settle(10);
 assert.match(text(),/unknown outcome/,'needs attention first');
 nav('By person').click();await settle(10);
 assert.ok($('[aria-label="Holder Yatheesh"]'),'grouped by person');
 assert.match($('[aria-label="Holder Yatheesh"]').textContent,/LIVE/);
 $$('[aria-label="Accounts"] tbody tr')[0].dispatchEvent(new w.MouseEvent('click',{bubbles:true}));await settle(8);
 assert.ok($('[aria-label="Account VTM_A"]'),'the account drawer');
 fill($('input[aria-label="View name"]'),'Yatheesh only');await settle(2);
 button('Save view').click();await settle(6);
 assert.ok(calls.some(c=>c.url.endsWith('/command/views')&&c.method==='POST'&&c.body.lens==='PERSON'));
 nav('By risk').click();await settle(10);
 assert.ok($('[aria-label="Risk heat map"]'));
 assert.match($('[aria-label="Risk heat map"]').textContent,/85 %/);
 nav('By execution').click();await settle(10);
 assert.match($('[aria-label="Order blotter"]').textContent,/unknown/);
 nav('By strategy').click();await settle(10);
 assert.match($('[aria-label="Strategy runs"]').textContent,/drift/);
 nav('By broker').click();await settle(10);
 assert.ok($('[aria-label="Broker VT Markets"]'));
 nav('Saved views').click();await settle(8);
 assert.match($('[aria-label="Saved views"]').textContent,/Yatheesh only/);
 console.log('PASS: command view: needs attention, by person with the drawer, saved views, by risk, execution, strategy and broker.');
 assert.deepEqual(errors.filter(e=>!/Not mocked/.test(e)),[]);
 w.close();
})().catch(e=>{console.error(String(e&&e.stack||e).slice(0,4000));process.exit(1)});
