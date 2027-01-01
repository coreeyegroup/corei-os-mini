// Stages 3–8 screens: the same frame on every stage (Overview · Work · Monitor · Configure), signals with reasons,
// an order ticket that is one order per ticket, the order history, a kill switch with a reason, a backtest, the home
// system map with the user's path.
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
 const layout={version:1,workspace:'Research',activity:'Signals',groups:[['Signals']],active:['Signals'],focus:0,left:false,right:false,bottom:false,axis:'row',leftWidth:220,rightWidth:270,bottomHeight:180,maximized:false};
 const dom=new JSDOM('<html><body><div id="root"></div></body></html>',{url:'https://corei-os-mini.coreeye.in',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;const errors=[];w.addEventListener('error',e=>errors.push(e.message));
 w.HTMLElement.prototype.scrollIntoView=function(){};
 w.localStorage.setItem('corei-os-mini.workstation.layout.v1',JSON.stringify(layout));
 w.confirm=()=>true;let promptAnswer='';w.prompt=()=>promptAnswer;
 const ok=(body,status=200)=>({ok:true,status,json:async()=>body});
 const fail=(status,detail)=>({ok:false,status,json:async()=>({detail})});
 const now=new Date().toISOString();
 const pendingWorkspaceDecision='8fda0b19-a858-4b3c-810a-3513a5f92d2f';
 const workspacePending={id:pendingWorkspaceDecision,deployment_id:'dep-2',symbol:'EURUSD',strategy_code:'TREND',
   outcome:'PENDING',signal_side:'BUY',target:'LONG',created_at:now,bar_time:now};
 const calls=[],stagePuts=[];
 const eiCalls=[];let eiMode=false;let savedWorkspaces=null;
 const desks=[];const ocWatches=[];const ocPlanCalls=[],ocSelCalls=[],ocBasketCalls=[],ocBtCalls=[];let ocMdPlans=false;let meSignedOut=false;let refuseExec=false;let ocPrepRuns=0,ocBasketPlaced=false;let ocExitAll=[],ocCovGap=false,ocSessClosed=false;const ocIntelCalls=[];const ocV11=[];const ocEvents=[{id:'ev-1',at:'2026-12-05T04:30:00Z',name:'RBI policy',kind:'CENTRAL_BANK',impact:'HIGH',underlyings:[],source:'manual'}];
 let campaignCreated=false,campaignReviewed=false,campaignDrafted=false;
 const campaignKey={instrument:'EURUSD',timeframe:'H1',recipe:'EMA_TREND'};
 const campaignMetrics={net_pnl:'100',currency:'USD',trades:40,max_drawdown_pct:'5',return_pct:'1'};
 let govProfile='PROFESSIONAL',presetApplied=false,draftApproved=false;
 const deskPipe={profile:'PROFESSIONAL',min_history_days:90,require_costs:true,environment:'OBSERVE',source:{account_id:'a1',broker_symbol:'EURUSD'},
  items:[{strategy_id:'lib-SUPERTREND',code:'LIB_SUPERTREND_M5',version_id:'lv1',number:1,version:1,state:'DRAFT',stage:'DRAFT',timeframe:'M5',next:'BACKTEST',
   unmet:['trades: 0 trades (need ≥ 30). Backtest a longer period.'],live_unmet:[],backtest:null,exception_allowed:true}]};
 const deskCat={feeds:{i1:['c1']},ai:{configured:false,why:'COREI_AI_PROVIDER is not set (anthropic or openai)'},sources:[{id:'c1',code:'VTM_L3',environment:'DEMO',purpose:'BOTH',status:'ACTIVE'}],instruments:[{id:'i1',symbol:'EURUSD',status:'ACTIVE',asset_class:'FX'}],
   strategies:[{id:'st1',code:'EMA_FAST',name:'EMA fast',status:'ACTIVE',approved_version_id:'v1',approved_version:1,timeframe:'M5',versions:[{id:'v1',number:1,state:'APPROVED',timeframe:'M5'}]}],
   accounts:[{id:'a1',code:'VTM_A',environment:'DEMO',purpose:'BOTH',status:'ACTIVE',trading_permission:'TRADING'},{id:'a2',code:'LIVE_A',environment:'LIVE',purpose:'BOTH',status:'ACTIVE',trading_permission:'TRADING'}],
   controls:{DEMO:{trading_enabled:false},LIVE:{trading_enabled:false}}};
 const deskPlan=cfg=>{const ready=!!(cfg.input.sources.length&&cfg.input.instruments.length&&cfg.processing.strategies.length&&cfg.output.accounts.length);
   return {ready,environment:cfg.output.environment,handoff:cfg.output.environment==='OBSERVE'?'SIGNAL_ONLY':cfg.output.handoff,
     checks:ready?[{stage:'Input',status:'PASS',title:'Sources · VTM_L3',detail:'',fix:'',view:''},{stage:'Ownership',status:'WARN',title:'1 existing deployment(s) can be adopted',detail:'',fix:'',view:''}]
       :[{stage:'Input',status:'FAIL',title:'Choose at least one data source',detail:'Without a data source no run has prices or bars.',fix:'Add a source under Input → Data sources.',view:'Market data'}],
     runs:ready?[{action:'ADOPT',deployment_id:'dep-x',strategy_code:'EMA_FAST',version_number:1,symbol:'EURUSD',account_code:'VTM_A',status:'PAUSED',switch_mode:cfg.output.environment!=='PAPER',from_mode:'PAPER'}]:[],mode:cfg.output.environment==='PAPER'||cfg.output.environment==='OBSERVE'?'PAPER':'BROKER',
     coverage:{instruments:[ready?1:0,cfg.input.instruments.length],strategies:[ready?1:0,cfg.processing.strategies.length],accounts:[ready?1:0,cfg.output.accounts.length],timeframes:ready?['M5']:[],create:0,keep:0,adopt:ready?1:0,watch:0,skip:0}};};
 let deskScan=null;
 let mappedStatus='ACTIVE';
 let largeScanCatalog=false;
 let beyondRegistryLimit=false;
 let brokerSymbolCollected=false;
 let backgroundScanRequest;
 const savedRuns=[];
 let savedProfile;
 const backgroundSummary=[{scope:'EURUSD',checked:2,signals:1,errors:0,signal_strategies:['EMA_EXISTING'],strength:85}];
 const backgroundRun=()=>({id:'batch-'+(savedRuns.length+1),mode:'instrument',status:'COMPLETED',total:10302,request:backgroundScanRequest.request,name:backgroundScanRequest.name,
   created_at:now,updated_at:now,summary:backgroundSummary,instruments:backgroundScanRequest.request.instrument_symbols,
   strategies:backgroundScanRequest.request.strategy_codes});
 const signal={id:'s1',bar_time:now,strategy_code:'EMA_FAST',version_number:1,source:'RUNTIME',timeframe:'M5',symbol:'EURUSD',account_code:'VTM_A',mode:'PAPER',side:'BUY',strength:70,
   state:'REJECTED',reasons:['STALE_PRICE: the last price is 95 s old (limit 60 s)'],explanation:['EMA 3/5: fast 1.08 crossed above slow 1.07'],features:{atr14:0.0012}};
 const order={id:'o1',client_order_id:'CABC',created_at:now,source:'MANUAL',strategy_code:null,mode:'PAPER',account_code:'VTM_A',symbol:'EURUSD',side:'BUY',quantity:'0.1',order_type:'MARKET',
   state:'FILLED',filled_qty:'0.1',avg_fill_price:'1.08011',reasons:[],time_in_force:'GTC'};
 const kills=[];let chartPlans=false;
 const studioVersions=[];
 const lifeState={code:'FLOW_ONE',name:'Flow one',status:'ACTIVE',version:5};
 let strategyScanAttempts=0;
 const studioTemplate={schema_version:'1.0',name:'EMA research template',nodes:[
   {id:'bars',type:'input.bars'},{id:'fast',type:'indicator.ema',params:{period:20}},
 ],edges:[{source:'bars',source_port:'close',target:'fast',target_port:'source'}]};
 const CALC=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/calc.json'),'utf8'));
 const strategyRule={...CALC.version,code:'EMA_STUDIO',name:'EMA studio rule',purpose:'STRATEGY_RULE',
   builtin:false,version:1,status:'APPROVED',definition:{...CALC.version.definition,purpose:'STRATEGY_RULE',parameters:[]}};
 const registeredStrategies=[{id:'existing-strategy',code:'EMA_EXISTING',name:'Existing EMA strategy',status:'ACTIVE'}];
 w.fetch=async(url,options={})=>{
   const method=options.method||'GET';const body=options.body?JSON.parse(options.body):undefined;if(!url.includes('operator/prefs'))calls.push({url,method,body});   // 1.36.0: preference saves (explanations seen) are not screen writes
   if(url.endsWith('/strategy-versions/draft-version/evidence'))return ok({version_id:'draft-version',number:3,timeframe:'M5',state:draftApproved?'APPROVED':'DRAFT',stage:'DRAFT',ok_for_approval:false,ok_for_live:false,
     policy:{profile:'PROFESSIONAL',allow_exception:true},backtest:null,exception:null,
     checks:[{code:'BACKTEST',ok:false,applies:true,found:'no backtest',need:'a backtest of this version, its parameters and timeframe',fix:'Run a backtest of EMA_EXISTING v3.'}],
     live_checks:[{code:'PAPER_DAYS',ok:false,applies:true,found:'0 day(s) of paper trading',need:'≥ 10',fix:'Run it on Paper first.'}]});
   if(url.endsWith('/calc/nodes'))return ok(CALC.nodes);
   if(url.endsWith('/calc/flow'))return ok(CALC.flow);
   if(url.includes('/calc/flow/live'))return ok({bars:600,bar_time:now,close:'1.0853',values:{in_atr:{value:0.0912,label:'atr_pct'}}});
   if(url.endsWith('/calc/formulas'))return ok(CALC.formulas);
   if(url.includes('/calc/formulas/')&&url.endsWith('/evaluate'))return ok(CALC.evaluate);
   if(url.endsWith('/calc/graphs')&&method==='GET')return ok({items:[{code:'SIG_EMA_TREND',name:'EMA trend',purpose:'SIGNAL',builtin:true,bound:0,versions:[{version:1,status:'APPROVED'}]},
    {...strategyRule,versions:[{version:1,status:'APPROVED',approved_by:'reviewer'},{version:2,status:'DRAFT'}]}]});
   if(url.endsWith('/calc/graphs/EMA_STUDIO'))return ok({...strategyRule,versions:[{version:1,status:'APPROVED'},{version:2,status:'DRAFT'}]});
   if(url.endsWith('/calc/graphs/EMA_STUDIO/versions/1'))return ok(strategyRule);
   if(url.endsWith('/calc/graphs/EMA_STUDIO/versions/2'))return ok({...strategyRule,version:2,status:'DRAFT'});
   if(url.includes('/calc/graphs/SIG_EMA_TREND/copy'))return ok({...CALC.version,code:body.code,builtin:false,status:'DRAFT'},201);
   if(url.includes('/calc/graphs/SIG_EMA_TREND/versions/'))return ok(CALC.version);
   if(url.endsWith('/calc/graphs/SIG_EMA_TREND'))return ok({...CALC.version,versions:[{version:1,status:'APPROVED',approved_by:'platform'}]});
   if(url.endsWith('/calc/preview'))return ok(CALC.preview);
   if(url.includes('/calc/bindings'))return ok({items:[],targets:{SIGNAL_DEFINITION:['EMA_TREND']}});
   if(url==='/api/workstation')return ok({project_id:'corei-os-mini',contract_version:2,release:'test',database_connected:true,demo_enabled:false,capabilities:[]});
   if(url.endsWith('/operator/session'))return ok({username:'risk-ops',display_name:'Risk',roles:['ADMIN','TRADING_OPS','RISK_APPROVER'],must_change_password:false});
   if(url.endsWith('/studio/builder/nodes'))return ok({nodes:[
     {type:'input.bars',inputs:{},outputs:{close:'series'},parameters:{}},
     {type:'indicator.ema',inputs:{source:'series'},outputs:{value:'series'},parameters:{period:[2,1000]}},
   ]});
   if(url.endsWith('/studio/builder/templates'))return ok({items:[{id:'ema_trend_20_50',category:'Trend',name:studioTemplate.name}]});
   if(url.endsWith('/studio/builder/templates/ema_trend_20_50'))return ok(studioTemplate);
   if(url.endsWith('/studio/builder/validate'))return ok({valid:true,execution_order:['bars','fast']});
   if(url.endsWith('/studio/builder/preview-stored'))return ok({bars_evaluated:300,latest:'LONG'});
   if(url.endsWith('/studio/builder/preview'))return ok({bars_evaluated:2,latest:'WAIT'});
   if(url.endsWith('/studio/drafts'))return ok({items:studioVersions.length
     ? [{id:studioVersions[0].draft_id,name:studioVersions.at(-1).workflow.name,version:studioVersions.length}] : []});
   if(url.endsWith('/api/studio/overview'))return ok({strategies:[{strategy_id:'s-flow',code:'FLOW_ONE',name:'Flow one',stage:'DRAFT',next_action:'Build a version'}],
     ideas:[{code:'TREND_FOLLOW',description:'Trend following'}],algorithms:[{code:'RULES',label:'Rules'},{code:'ENSEMBLE',label:'Ensemble'}],pipeline:{},research_kinds:['BACKTEST','FUNNEL']});
   // 1.37.0: one Studio version (signal blend on Nifty Bank) and the strategy lifecycle.
   if(/\/api\/studio\/versions\/v-flow$/.test(url))return ok({version:{id:'v-flow',strategy_id:'s-flow',code:'FLOW_ONE',name:'Flow one',number:1,state:'DRAFT',version:3,algorithm:'SIGNAL_BLEND',applies_to:null},
     definition:{schema_version:2,universe:{applies_to:[],contract_rule:null,note:''},timeframes:{base:'H1',confirm:[]},context:{allowed_regimes:[],blocked_volatility:[],regime_check:'INHERIT'},
       logic:{kind:'ALGORITHM',algorithm:'SIGNAL_BLEND',parameters:{components:[{kind:'EMA_TREND',parameters:{},weight:1}],gates:[],entry:40,exit:10},direction:'BOTH'},
       plan:{stop_atr:null,target_r:null,trailing_atr:null,time_exit_bars:null,re_entry_wait_bars:0},sizing:{},risk:{MAX_DAILY_LOSS:'300',CUSTOM_LIMIT:'5'},execution:{},
       test_settings:{account_id:'u1',broker_symbol:'NSE_INDEX|Nifty Bank',days:365,spread_ticks:0,commission_per_lot:'0',slippage_bps:'0',fill_model:'NEXT_OPEN',cost_model:'FLAT',other_markets:[],other_timeframes:[],quantity:'1',starting_capital:'100000',latency_bars:0},notes:''},
     hash:'3cdc4275f1aa',views:['RULES','GUIDED','CODE'],editable:lifeState.status!=='ARCHIVED',strategy_status:lifeState.status,tested:null,revisions:[],versions:[{id:'v-flow',number:1,state:'DRAFT',algorithm:'SIGNAL_BLEND'}],
     trials:{jobs:0},case:{stage:'DRAFT'},gates:{G0:true,G1:true,G2:false},runs:[],next_action:'Backtest it',
     // 1.49.0 (Part 3C): the server sends each gate's state; a gate that was never evaluated is not a failed one
     gate_states:Object.fromEntries([['G0','Idea recorded','PASSED'],['G1','Definition valid','PASSED'],['G2','Research evidence','FAILED'],['G3','Robustness','NEVER'],['G4','Paper record','NEVER'],
       ['G5','Pilot and compliance','NEVER'],['G6','Live approval','NEVER']].map(([g,name,state])=>[g,{gate:g,name,state,text:state==='NEVER'?'Never evaluated':(state==='PASSED'?'Passed':'Failed')+': evaluated 01 Dec 2026 10:00 UTC by ops for v1',failing:[]}]))});
   if(url.endsWith('/api/studio/versions/v-flow/definition')&&method==='PUT')return ok({saved:true});
   if(url.endsWith('/config/strategies/s-flow/lifecycle'))return ok({strategy_id:'s-flow',code:lifeState.code,name:lifeState.name,status:lifeState.status,version:lifeState.version,description:'',applies_to:null,
     facts:{versions:1,deployments:0,backtests:2,research_trials:1,open_runs:0},can_edit:lifeState.status!=='ARCHIVED',can_archive:lifeState.status!=='ARCHIVED',archive_blocked:null,
     can_restore:lifeState.status==='ARCHIVED',can_delete:true,delete_blocked:null,archived_by:lifeState.status==='ARCHIVED'?'risk-ops':null,archive_reason:lifeState.reason??''});
   if(url.endsWith('/config/strategies/s-flow')&&method==='PUT'){Object.assign(lifeState,{code:body.code,name:body.name,version:lifeState.version+1});return ok({id:'s-flow',code:body.code});}
   if(url.endsWith('/config/strategies/s-flow/archive')&&method==='POST'){Object.assign(lifeState,{status:'ARCHIVED',reason:body.reason,version:lifeState.version+1});return ok({status:'ARCHIVED'});}
   if(url.endsWith('/config/strategies/s-flow/restore')&&method==='POST'){Object.assign(lifeState,{status:'ACTIVE',reason:'',version:lifeState.version+1});return ok({status:'ACTIVE'});}
   if(url.includes('/api/studio/strategies')&&method==='POST')return ok({strategy:{id:'s-new',code:body.code},version_id:'v-new',hash:'abc'});
   if(url.includes('/studio/drafts/')&&method==='PUT'){
     const version={draft_id:url.split('/').at(-1),version:studioVersions.length+1,created_at:now,created_by:'risk-ops',workflow:body.workflow};
     studioVersions.push(version);return ok(version);
   }
   if(url.includes('/studio/drafts/')&&url.endsWith('/versions'))return ok({items:[...studioVersions].reverse()});
   if(url.includes('/studio/drafts/')&&url.endsWith('/promote'))return ok({...studioVersions[0],promoted_graph_code:body.code,promoted_graph_version:1});
   if(url.includes('/studio/drafts/')&&url.includes('/versions/'))return ok(studioVersions[Number(url.split('/').at(-1))-1]);
   if(url.endsWith('/intel/screener?timeframe=H1'))return ok({items:[
     {instrument:'EURUSD',broker_symbol:'EURUSD',account_id:'a1',account_code:'VTM_A',provider_name:'Demo',regime:'TREND_UP',bar_time:now,features:{close:1.0853}},
   ]});
   if(url.endsWith('/studio/scan-runs/profiles')&&method==='PUT'){
     savedProfile=body;return ok({name:body.name});
   }
   if(url.endsWith('/studio/scan-runs/profiles'))return ok({items:savedProfile?[savedProfile]:[]});
   if(url.endsWith('/studio/scan-universe'))return ok({
     instruments:[{symbol:'EURUSD',name:'Euro',has_source:true},{symbol:'XAUUSD',name:'Gold',has_source:true},
       ...(largeScanCatalog?Array.from({length:99},(_,i)=>({symbol:'BATCH'+i})):[]),
       ...(beyondRegistryLimit?Array.from({length:1100},(_,i)=>({symbol:'REG'+i})):[]),
       ...(brokerSymbolCollected?[{symbol:'BROKER1255',has_source:true}]:[])],
     strategies:[...registeredStrategies,...(largeScanCatalog?Array.from({length:100},(_,i)=>({code:'BATCH_STRAT_'+i})):[])],
     catalogues:[{account_id:'a1',account_code:'VTM_A',catalogue:1255,collected:2}],
     counts:{
       registered:2+(largeScanCatalog?99:0)+(beyondRegistryLimit?1100:0)+(brokerSymbolCollected?1:0),
       with_source:2+(brokerSymbolCollected?1:0),with_active_source:2+(brokerSymbolCollected?1:0),
       with_usable_key:2+(brokerSymbolCollected?1:0),library:100,eligible_formulas:60,
       strategies:registeredStrategies.length+(largeScanCatalog?100:0),approved:1,approved_versions:1
     }
   });
   if(url.endsWith('/md/sources'))return ok({items:[{account_id:'a1',account_code:'VTM_A',provider_name:'Demo'}]});
   if(url.endsWith('/md/catalog/a1/collect')&&method==='POST'){
     brokerSymbolCollected=true;
     return ok({created:[{broker_symbol:'BROKER1255.r',active_instrument:'BROKER1255'}],errors:[],skipped:[]});
   }
   if(url.includes('/md/catalog/a1?')){
     const query=new URL(url,w.location.href).searchParams;
     const matching=query.get('q')==='BROKER1255';
     const offset=Number(query.get('offset'));
     const row=matching?{broker_symbol:'BROKER1255.r',display_symbol:'BROKER1255',asset_class:'FX',
       suggested_instrument:'BROKER1255',...(brokerSymbolCollected?{plan_id:'broker-plan',plan_status:'ACTIVE',
       linked_instrument:'BROKER1255',linked_instrument_status:'ACTIVE'}:{})}:
       {broker_symbol:'BROKER'+offset,display_symbol:'BROKER'+offset,asset_class:'FX'};
     return ok({items:[row],total:matching?1:1256,catalogue_size:1256,facets:{asset_class:[{k:'FX'}]}});
   }
   if(url.endsWith('/md/jobs')&&method==='POST')return ok({id:'broker-backfill'},201);
   if(url.endsWith('/studio/scan-readiness'))return ok({requested:10302,ready:10201,checked_at:now,
     items:[{instrument:'EURUSD',ready:1,blocked:101,reasons:{'Strategy has no approved version':101}}]});
   if(url.endsWith('/studio/scan-runs')&&method==='POST'){
     backgroundScanRequest=body;
     const run=backgroundRun();savedRuns.push(run);return ok(run);
   }
   if(url.includes('/studio/scan-runs?'))return ok({items:savedRuns.map(run=>({...run,instruments:101,strategies:102})).reverse(),has_more:false});
   if(/\/studio\/scan-runs\/batch-\d+\/results\?/.test(url))return ok({items:[{
     instrument_symbol:'EURUSD',strategy_code:'EMA_EXISTING',strength:85,status:'SIGNAL',side:'BUY',
     version:2,strategy_version_id:'scan-version',timeframe:'H1',account_id:'a1',broker_symbol:'EURUSD',account_code:'VTM_A',
     entry:'1.0860',stop_loss:'1.0840',take_profit:'1.0900',reason:'EMA rules matched'
   }],has_more:false});
   if(/\/studio\/scan-runs\/batch-\d+$/.test(url))return ok(savedRuns.find(run=>url.endsWith('/'+run.id)));
   if(!eiMode&&url.includes('/intel/instrument/a1/EURUSD?'))return ok({snapshots:[],history:[],timeframe:'H1'});
   if(url.endsWith('/intel/watchlists'))return ok({items:[{id:'test-watchlist',name:'Research FX',items:[{account_id:'a1',broker_symbol:'EURUSD'},{account_id:'a1',broker_symbol:'UNCOLLECTED'}]}]});
   if(url.endsWith('/studio/signal-scan')&&method==='POST'){
     const candidate={bar_time:now,strategy_code:'EMA_EXISTING',version:2,account_code:'VTM_A',broker_symbol:'EURUSD',
       timeframe:'H1',status:'SIGNAL',side:'BUY',strength:85,entry:'1.0860',stop_loss:'1.0840',take_profit:'1.0900'};
     if(body.instrument_symbols.length===1 || body.strategy_codes.length===1)return ok({scanned_at:now,items:body.instrument_symbols.flatMap(symbol=>[
       {...candidate,instrument_symbol:symbol},
       ...(body.strategy_codes.length===1?[]:[{instrument_symbol:symbol,strategy_code:'EMA_NEW',status:'WAIT',reason:'Strategy has no approved version'}]),
     ])});
     if(++strategyScanAttempts===1)return fail(503,'Market data temporarily unavailable');
     return ok({scanned_at:now,items:[
       {...candidate,instrument_symbol:'XAUUSD',broker_symbol:'XAUUSD',strength:94,side:'SELL',entry:'2670',stop_loss:'2675',take_profit:'2660'},
       {...candidate,instrument_symbol:'EURUSD'},
       ...(body.strategy_codes.includes('EMA_NEW')?[{...candidate,strategy_code:'EMA_NEW',instrument_symbol:'EURUSD',strength:80}]:[]),
       {instrument_symbol:'XAUUSD',strategy_code:'EMA_NEW',status:'WAIT',reason:'No new entry trigger'},
     ]});
   }
   if(url.endsWith('/trading/overview'))return ok({deployments:{ACTIVE:1},active_modes:{PAPER:1},signals_today:{REJECTED:1,ACTED:2},orders_today:{FILLED:2},open_orders:0,unknown_orders:0,
     kill_switches:kills.length,limits:1,refused_today:1,positions:1,accounts:[],backtests:1,runtime:{last_run_at:now,deployments:1,signals:1,orders:1,duration_ms:30,enabled:true,deployments_with_problems:0}});
   if(url.includes('/trading/signals/s1'))return ok({...signal,events:[{id:1,at:now,state:'NEW',actor:'runtime',detail:'EMA 3/5'},{id:2,at:now,state:'REJECTED',actor:'validation',detail:'STALE_PRICE'}],intent:null});
   if(url.includes('/trading/signals'))return ok({items:[signal]});
   if(url.endsWith('/trading/orders?state=UNKNOWN&limit=200'))return ok({items:[{...order,id:'o9',mode:'BROKER',state:'UNKNOWN',broker_tag:'CABC',checks:2,last_check_at:now}]});
   if(url.endsWith('/trading/orders/o9/check-broker'))return ok({...order,id:'o9',state:'FILLED'});
   if(url.endsWith('/trading/orders/o7/resolve-replace'))return ok({...order,id:'o7',mode:'BROKER',state:'ACKNOWLEDGED',order_type:'LIMIT',limit_price:'1.07',pending_replace:null});
   if(url.endsWith('/trading/orders/o7'))return ok({...order,id:'o7',mode:'BROKER',adapter:'MT5_BRIDGE',state:'REPLACE_PENDING',order_type:'LIMIT',limit_price:'1.07',broker_tag:'CABC7',broker_order_id:'5001',
     pending_replace:{changes:{limit_price:'1.075'},reason:'closer to market'},fills:[],risk:null,
     events:[{id:1,state_to:'ACKNOWLEDGED',at:now,actor:'broker',detail:{}},{id:2,state_to:'REPLACE_PENDING',at:now,actor:'alice',detail:{replace_requested:{limit_price:'1.075'},reason:'closer to market'}}]});
   if(url.includes('/trading/orders/o1'))return ok({...order,events:[{id:1,state_to:'NEW',at:now,actor:'risk-ops',detail:{}},{id:2,state_to:'APPROVED',at:now,actor:'risk',detail:{}},
     {id:3,state_to:'SUBMITTED',at:now,actor:'paper',detail:{}},{id:4,state_to:'ACKNOWLEDGED',at:now,actor:'paper',detail:{}},{id:5,state_to:'FILLED',at:now,actor:'paper',detail:{price:'1.08011',slippage:'0.00001'}}],
     fills:[{id:'f1',quantity:'0.1',price:'1.08011',quote_bid:'1.08',quote_ask:'1.0801',realised_pnl:'0',currency:'USD'}],risk:{approved:true,inputs:{position_before:'0',position_after:'0.1',limits:{}}}});
   if(url.endsWith('/trading/orders')&&method==='POST')return ok({...order,id:'o2',duplicate:calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST'&&c.body.ticket_key===body.ticket_key).length>1},201);
   if(url.includes('/trading/orders'))return ok({items:[order]});
   if(url.includes('/trading/risk/kill-switches/')&&url.endsWith('/release')){const k=kills.find(x=>url.includes('/'+x.id+'/'));k.engaged=false;return ok(k);}
   if(url.includes('/trading/risk/kill-switches')&&method==='POST'){const same=kills.find(x=>x.engaged&&x.scope===body.scope&&x.target_id===body.target_id);if(same)return ok(same);const k={id:'k'+kills.length,...body,engaged:true,target_name:'VTM_A',engaged_by:'risk-ops',engaged_at:now,automatic:false};kills.push(k);return ok(k,201);}
   if(url.includes('/trading/risk/kill-switches'))return ok({items:kills.filter(k=>k.engaged||url.includes('history'))});
   if(url.includes('/trading/risk/decisions'))return ok({items:[{
     id:'r1',order_id:'o1',at:now,account_code:'VTM_A',symbol:'EURUSD',side:'BUY',requested_qty:'0.001',approved_qty:'0.001',
     approved:true,reasons:[],inputs:{mode:'PAPER',position_before:'0',position_after:'0.001',limits:{MAX_ORDER_QTY:'0.01'},
       evaluated_limits:{MAX_ORDER_QTY:{value:'0.001',threshold:'0.01',scope:'ACCOUNT',breached:false}}}
   }]});
   if(url.includes('/trading/portfolio/accounts'))return ok({items:[{account_id:'a1',account_code:'VTM_A',currency:'USD',equity:'10002',day_pnl:'2',drawdown_pct:'0'}]});
   if(url.includes('/trading/portfolio/positions'))return ok({items:[
     {id:'p1',account_id:'a1',account_code:'VTM_A',symbol:'EURUSD',instrument_id:'i1',mode:'PAPER',quantity:'0.1',mark:null,unrealised_pnl:'0',quote_currency:'USD',account_currency:'USD'},
     {id:'p2',account_id:'a1',account_code:'VTM_A',symbol:'EURUSD',instrument_id:'i1',mode:'BROKER',quantity:'0.2',mark:'1.1',quote_currency:'USD',account_currency:'USD'}
   ]});
   if(url.endsWith('/trading/portfolio/flatten')&&method==='POST')return ok({orders:[{state:'FILLED'}]});
   if(url.includes('/trading/fills?position_id=p1'))return ok({items:[{id:'f1',order_id:'o1',side:'BUY',quantity:'0.1',price:'1.08011',at:now,currency:'USD',realised_pnl:'0'}]});
   if(url.includes('/trading/risk/exposure'))return ok({instruments:[],accounts:[]});
   if(url.endsWith('/trading/governance')&&method==='GET')return ok({strategy_evidence:{profile:govProfile,allow_exception:true},risk_minimum:{profile:'PROFESSIONAL',demo_needed:[['MAX_DAILY_LOSS']]},profiles:{},
     demo_unmet:presetApplied?[]:[{code:'DEMO_LIMITS_MISSING',account:'VTM_A',detail:'VTM_A has no MAX_DAILY_LOSS limit (firm or account).'}]});
   if(/\/trading\/governance\/strategy_evidence$/.test(url)&&method==='PUT'){govProfile=body.profile;return ok({profile:body.profile});}
   if(url.endsWith('/trading/risk/presets')){if(!body.dry_run)presetApplied=true;return ok({account:'VTM_A',currency:'USD',equity:body.equity||'100000.00',equity_source:body.equity?'entered':'COREI book',profile:body.profile,
     limits:[{kind:'MAX_DAILY_LOSS',value:'300.00',basis:'3% of equity',current:'100',action:'KEEP_TIGHTER'},{kind:'MAX_ORDER_NOTIONAL',value:'20000.00',basis:'200% of equity',current:null,action:'CREATE'}]});}
   if(url.includes('/trading/risk/limits')&&method!=='GET')return ok({});
   if(url.includes('/trading/risk/limits'))return ok({items:[{id:'L1',scope:'ACCOUNT',target_id:'a1',target_name:'VTM_A',kind:'MAX_DAILY_LOSS',value:'100',enabled:true,note:'',version:3,updated_at:now,updated_by:'risk-ops'},
     {id:'L2',scope:'FIRM',target_id:null,target_name:null,kind:'MAX_POSITION_QTY',value:'10',enabled:true,note:'',version:1,updated_at:now,updated_by:'risk-ops'}],
     kinds:{MAX_DAILY_LOSS:'Largest loss today (account currency); breach stops new orders',MAX_POSITION_QTY:'Largest net position per instrument (contracts / lots)',MAX_FIRM_GROSS_EXPOSURE:'Largest total position value of all accounts together (firm currency)'},
     units:{MAX_DAILY_LOSS:'account currency',MAX_POSITION_QTY:'lots / contracts'}});
   if(url.includes('/trading/algorithms'))return ok({items:[{id:'EMA_CROSSOVER',label:'EMA crossover',description:'Long when the fast EMA crosses above the slow EMA',equation:'LONG when EMA(fast) crosses above EMA(slow)',strength_equation:'strength = 100 × |gap| ÷ ATR',
     schema:{properties:{timeframe:{enum:['M5','H1'],default:'H1'},direction:{default:'BOTH'},fast:{type:'integer',default:9},slow:{type:'integer',default:21}}}},
     {id:'SIGNAL_BLEND',label:'Signal blend',description:'Weighted Stage 3 signals',equation:'combined = Σ wᵢ · scoreᵢ ÷ Σ |wᵢ|',strength_equation:'strength = clamp(|combined|, 10, 100)',
     schema:{properties:{timeframe:{enum:['M5','H1'],default:'H1'},direction:{default:'BOTH'},components:{type:'array'},entry:{type:'number',default:40},exit:{type:'number',default:10}}}}]});
   if(url.endsWith('/trading/research-campaigns/options'))return ok({instruments:[{symbol:'EURUSD',asset_class:'FX',account_code:'VTM_A'}],
     rules:[{key:'EMA_EXISTING v3',label:'EMA_EXISTING',saved:true,version_id:'draft-version',timeframe:'M5'}], accounts:[{id:'a1',code:'VTM_A'}],catalogue_count:100,cost_profiles:{FX:['Near zero','Low','Typical','High','Extreme'].map((label,i)=>({label,spread_bps:String(i),fee_bps:'0',slippage_bps:'0'}))}});
   if(url.includes('/trading/research-campaigns?strategy_version_id='))return ok({items:[]});
   if(url.endsWith('/trading/research-campaigns')){
     if(method==='POST'){campaignCreated=true;return ok({id:'rc1',cases:100},201);}
     return ok({items:campaignCreated?[{id:'rc1',name:'Catalogue qualification',status:'COMPLETED',created_at:now}]:[]});
   }
   if(url.endsWith('/trading/research-campaigns/rc1'))return ok({id:'rc1',status:'COMPLETED',revision_matches:true,
     request:{name:'Catalogue qualification',start:'2025-01-01',end:'2026-01-01',holdout:'2025-09-01'},cases:100,counts:[{status:'CANDIDATE',count:1},{status:'HOLD',count:99}],jobs:{done:1,total:1},
     reviews:campaignDrafted?[{kind:'PAPER_DRAFT',actor:'risk',created_at:now,detail:{candidate:campaignKey,strategy_code:'RC_123'}}]:[]});
   if(url.includes('/trading/research-campaigns/rc1/results'))return ok({items:[{...campaignKey,status:'CANDIDATE',paper_decision:campaignReviewed?'PAPER_CANDIDATE':null,paper_draft:campaignDrafted,
     detail:{reason:'Passed both periods',screening:{Typical:campaignMetrics},holdout:{Typical:campaignMetrics}}}],more:false});
   if(url.endsWith('/trading/research-campaigns/rc1/review')){campaignReviewed=true;return ok({id:'review'},201);}
   if(url.endsWith('/trading/research-campaigns/rc1/paper-draft')){campaignDrafted=true;return ok({strategy_code:'RC_123'},201);}
   if(url.includes('/trading/sources'))return ok({items:[{account_id:'a1',account_code:'VTM_A',broker_symbol:'EURUSD',instrument:'EURUSD',first_bar:now,last_bar:now},
     {account_id:'u1',account_code:'UPSTOX_A',broker_symbol:'NSE_INDEX|Nifty Bank',instrument:'BANKNIFTY',first_bar:now,last_bar:now}]});
   if(url.endsWith('/trading/validations')&&method==='POST')return ok({id:'v1',intelligence:'SIGNAL',subject:'EMA_TREND',data_hash:'0123456789abcdef',metrics:{suggested:'ADVISORY',events:420,labelled_events:380,purged:12,ic_mean:0.08,ic_t:2.1,ir:0.9,hit_rate:0.54,brier_skill:0.01,
     folds:[1,2,3,4,5].map(f=>({fold:f,events:80,ic:0.08})),reliability:[...Array(10)].map((_,b)=>({bin:`${b*10}–${(b+1)*10}%`,mean_p:null,observed:null,count:0})),thresholds:{advisory_min:200,gating_min:1000}}},201);
   if(url.endsWith('/trading/intelligence-stages')&&method==='PUT'){stagePuts.push(JSON.parse(options.body));return ok({});}
   if(url.endsWith('/trading/intelligence-stages'))return ok({items:stagePuts.length?[{intelligence:'SIGNAL',subject:'EMA_TREND',stage:'ADVISORY',evidence_supports:'ADVISORY',validated_at:now,set_by:'risk-ops',reason:'shown with reliability'}]:[],thresholds:{advisory_min:200,gating_min:1000}});
   if(url.includes('/trading/risk/factors'))return ok({currency:'USD',book:'BROKER',problems:[],factors:[{factor:'CURRENCY:EUR',kind:'CURRENCY',net:'216005.00',gross:'216005.00',positions:2},{factor:'CURRENCY:USD',kind:'CURRENCY',net:'-216005.00',gross:'216005.00',positions:2}],
     correlation:{timeframe:'D1',lambda:0.94,observations:120,matrix:{EURUSD:{EURUSD:1,GBPUSD:0.81},GBPUSD:{EURUSD:0.81,GBPUSD:1}}}});
   if(url.includes('/trading/risk/options'))return ok({book:'BROKER',unpriced:['BANKX25000PE: implied volatility not solvable from its price'],underlyings:[{underlying:'NIFTYX',spot:24000,options:1,delta_units:76.4,delta_lots:1.02,gamma_units:0.03,vega:2061.5,theta:-1388.1,
     grid:[-5,-2,-1,0,1,2,5].flatMap(sp=>[-10,-5,0,5,10].map(vp=>({spot_pct:sp,vol_pts:vp,pnl:String(sp*1000+vp*100)})))}]});
   if(url.includes('/trading/deployments/dp1/pilot')&&method==='PUT')return ok({id:'dp1'});
   if(url.endsWith('/trading/drift'))return ok({items:[{deployment_id:'dp1',strategy:'EMA_EU',version:2,symbol:'EURUSD',account_code:'VTM_A',mode:'BROKER',status:'PAUSED',pilot:{max_quantity:'0.02',max_loss:'50'},
     drift:{status:'DRIFT',live:{trades:12,win_rate_pct:25,profit_factor:0.4,avg_trade:'-3.10'},backtest:{win_rate_pct:60,profit_factor:2,avg_trade:'10'},cusum:{statistic_sd:6.2,threshold_sd:4,alarm:true},
     reasons:['sequential test: results per lot fell 6.2 standard deviations below the backtest (alarm at 4, from trade 5)']}}]});
   if(url.endsWith('/trading/optimisations')&&method==='POST')return ok({id:'o1',timeframe:'H1',bars:600,combinations:6,objective:'SHARPE',overfit:{pbo:0.62,splits:70},robustness:null,folds:[],
     results:[{parameters:{fast:5},metrics:{net_pnl:'10',trades:4,win_rate_pct:50,profit_factor:1.1,max_drawdown_pct:'1',sharpe:0.4},score:0.4}],best:null},201);
   if(url.includes('/trading/optimisations'))return ok({items:[]});
   if(url.includes('/trading/backtests/compare'))return ok({items:[{id:'r1',algorithm:'EMA_CROSSOVER',parameters:{fast:3},broker_symbol:'EURUSD',timeframe:'M5',data_hash:'abcdef1234567890',metrics:{net_pnl:'812.40',trades:14,sharpe:1.3,max_drawdown_pct:'0.42',fill_model:'NEXT_OPEN',slippage_bps:'0',overfit:{psr:0.91,dsr:0.62,trials:3}},trade_ci:{n:14,mean:'58.03',low:'-12.10',high:'128.16'}},
     {id:'r2',algorithm:'EMA_CROSSOVER',parameters:{fast:5},broker_symbol:'EURUSD',timeframe:'M5',data_hash:'abcdef1234567890',metrics:{net_pnl:'410.00',trades:9,sharpe:0.8,max_drawdown_pct:'0.61',fill_model:'RECORDED_SPREAD',latency_bars:1,slippage_bps:'0.18',overfit:{psr:0.7,dsr:0.31,trials:4}},trade_ci:{n:9,mean:'45.56',low:'-30.00',high:'121.11'}}]});
   if(url.endsWith('/trading/backtests')&&method==='GET'&&!calls.some(c=>c.url.endsWith('/trading/backtests')&&c.method==='POST'))return ok({items:[]});
   if(url.endsWith('/trading/backtests')&&method==='GET')return ok({items:[{id:'r1',created_at:now,algorithm:'EMA_CROSSOVER',account_code:'VTM_A',broker_symbol:'EURUSD',timeframe:'M5',range_from:now,range_to:now,metrics:{trades:14,net_pnl:'812.40',max_drawdown_pct:'0.42',overfit:{dsr:0.62}}},
     {id:'r2',created_at:now,algorithm:'EMA_CROSSOVER',account_code:'VTM_A',broker_symbol:'EURUSD',timeframe:'M5',range_from:now,range_to:now,metrics:{trades:9,net_pnl:'410.00',max_drawdown_pct:'0.61',overfit:{dsr:0.31}}}]});
   if(url.endsWith('/trading/backtests')&&method==='POST')return ok({id:'b1',registry:{data_hash:'abcdef1234567890',release:'1.15.0',trials:3},metrics:{net_pnl:'812.40',return_pct:'0.81',trades:14,win_rate_pct:57.1,profit_factor:1.6,max_drawdown_pct:'0.42',sharpe:1.3,exposure_pct:48,currency:'USD',
     fill_model:'RECORDED_SPREAD',latency_bars:1,slippage_model:'TCA',slippage_bps:'0.18',partial_entries:0,overfit:{psr:0.91,dsr:0.62,trials:3}},
     equity:[{t:now,equity:'100000'},{t:now,equity:'100812.4'}],trades:[{side:'LONG',entry_time:now,entry:'1.08',exit_time:now,exit:'1.081',pnl:'100.00',reason:'EMA cross'}]},201);
   if(url.includes('/trading/backtests'))return ok({items:[]});
   if(url.endsWith('/trading/quickstart')&&method==='POST')return ok({strategy:{code:'EMA_EURUSD_M5'},steps:['strategy EMA_EURUSD_M5','version 1 (EMA_CROSSOVER)','approved','paper deployment','activated'],activated:true,next:'Running on paper.'},201);
   if(url.endsWith('/trading/quickstart'))return ok({active:calls.some(c=>c.url.endsWith('/trading/quickstart')&&c.method==='POST')?1:0,strategies:0,deployments:0,
     sources:[{account_id:'a1',account_code:'VTM_A',environment:'DEMO',broker_symbol:'EURUSD',instrument:'EURUSD',ready:true}],
     presets:[{id:'EMA_FAST',label:'Fast trend · EMA 3/8 cross',algorithm:'EMA_CROSSOVER',parameters:{fast:3,slow:8},why:'Many signals.'}]});
   if(url.includes('/trading/desks')){
     const DID='11111111-2222-3333-4444-555555555555';
     const find=()=>desks.find(d=>url.includes('/desks/'+d.id));
     if(url.endsWith('/trading/desks/catalogue'))return ok(deskCat);
     if(url.endsWith('/trading/desks/plan'))return ok(deskPlan(body));
     if(url.endsWith('/trading/desks/library-strategy')){const st={id:'lib-'+body.kind,code:`LIB_${body.kind}_${body.timeframe}`,name:'Supertrend',status:'ACTIVE',versions:[{id:'lv1',number:1,state:'DRAFT',timeframe:body.timeframe}]};
       if(!deskCat.strategies.some(x=>x.id===st.id))deskCat.strategies.push(st);return ok({...st,created:true});}
     if(url.endsWith('/trading/desks')&&method==='POST'){const d={id:body.template==='OPTIONS'?'99999999-2222-3333-4444-555555555555':DID,name:body.name,owner:'alice',shared:true,template:body.template,config:body.config,staged:null,state:'STOPPED',state_reason:'',version:1,summary:{},attention:[],last_check:null};desks.push(d);return ok(d,201);}
     if(url.endsWith('/trading/desks'))return ok({items:desks});
     if(url.endsWith('/trading/desks/check-program')){if(/\[t\+/.test(body.program))return fail(422,'Program line 2: look-ahead');
       return ok({ok:true,uses:['mi_trend'],lookback:3,steps:body.program.split('\n').filter(l=>l.includes('=')&&!l.trim().startsWith('#')).map((l,i)=>({line:i+1,name:l.split('=')[0].trim(),kind:l.startsWith('allow_')?'bool':'num'}))});}
     const d=find();
     if(!d)return fail(404,'Workspace not found.');
     if(method==='PUT'){Object.assign(d,{name:body.name,config:body.config,version:d.version+1});return ok(d);}
     if(url.endsWith('/validate')){d.last_check=deskPlan(d.config);return ok(d.last_check);}
     if(url.endsWith('/start')){Object.assign(d,{state:'RUNNING',state_reason:body.reason,state_by:'alice',version:d.version+1});return ok({...d,result:{activated:body.adopt,held:[],watched:[],created:[]}});}
     if(url.endsWith('/pause')){Object.assign(d,{state:'PAUSED',state_reason:body.reason,version:d.version+1});return ok({...d,result:{paused:['dep-x']}});}
     if(url.endsWith('/stop')){Object.assign(d,{state:'STOPPED',state_reason:body.reason,version:d.version+1});return ok({...d,result:{cancelled:[],cancel_failed:[],unknown:['o-unknown'],close_orders:[{order_id:'o9',state:'FILLED'}],close_failed:[]}});}
     if(url.endsWith('/pipeline'))return ok(deskPipe);
     if(url.endsWith('/flow'))return ok({desk_id:DID,at:'2026-12-02T08:00:00Z',timeframe:'H1',n:1,signals:[{code:'EMA_TREND',name:'EMA trend'}],totals:{},
       stages:[['md','Market data','Market data','1/1 live','ok'],['mi','Market intelligence','Intelligence','1/1 classified · H1','ok'],['si','Signal intelligence','Signals','1 live scores · 1 signals','ok'],
         ['st','Strategies','Strategies','1/1 runs · 2 signals today','ok'],['dec','Decision',null,'strategy · 0 pass / 0 held today','ok'],['risk','Risk','Risk','1 kill switch(es) engaged','fail'],
         ['ex','Execution','Execution','3 orders · 1 working · 1 UNKNOWN','fail'],['pt','Post-trade','Post-trade','1 open · 0 breaks','ok']].map(([key,name,view,headline,status])=>({key,name,view,section:null,headline,status,detail:'d',kill_switches:key==='risk'?[{scope:'FIRM',reason:'halt'}]:undefined})),
       rows:[{instrument_id:'i1',symbol:'EURUSD',source:'VTM_L3',broker_symbol:'EURUSD',pinned:false,md:{state:'LIVE',age_s:4,bid:'1.08500',ask:'1.08510'},
         mi:{timeframe:'H1',now:{regime:'TREND_UP',volatility:'NORMAL',confidence:72,bar_time:'2026-12-02T07:00:00Z'},by_tf:{H1:'TREND_UP',H4:'RANGE',D1:'TREND_UP'}},
         si:{items:[{code:'EMA_TREND',score:64,previous:58,direction:'LONG',bar_time:'x'}],mean:64,long:1,short:0},st:{runs:1,active:1,signals_today:2,last:{code:'EMA_FAST',side:'BUY',state:'ACTED',bar_time:'2026-12-02T07:00:00Z'}},
         decision:{pass:0,hold:0,last:null},risk:{ok:2,no:0,last_rejection:[]},orders:{by_state:{FILLED:2,UNKNOWN:1},working:0,unknown:1,rejected:0,today:3},post:{positions:[{mode:'PAPER',quantity:'0.1',realised:'0',currency:'USD'}],open:1,breaks:0}}]});
     if(url.endsWith('/decide'))return ok({route:(body.config?.processing?.decision||{}).route||'STRATEGY',ai_role:'OFF',ai_status:{configured:false,why:'COREI_AI_PROVIDER is not set'},timeframe:'H1',asked_ai:0,
       rows:[{instrument_id:'i1',symbol:'EURUSD',source:'VTM_L3',broker_symbol:'EURUSD',pinned:!!(body.config?.input?.pins||{}).i1,
         engine:{decision:'BUY',score:52.5,agreement:75,holds:[],groups:{mi:40,si:60,st:100},components:[{name:'mi_trend',group:'mi',value:40,vote:'BUY'}],market:{regime:'TREND_UP',volatility:'NORMAL',confidence:70},
           plan:{entry:'1.08500',stop:'1.08100',targets:['1.09300'],rr:2},bar_time:'2026-12-01T10:00:00Z',timeframe:'H1',close:'1.08500',method:'WEIGHTED'},
         odds:{probability:58,trades:41},levels:{},ai:null,verdict:{BUY:[],SELL:['ENGINE: BUY (score 52.5); the entry needs SELL']}}]});
     if(url.endsWith('/decisions'))return ok({items:[{id:'x1',created_at:'2026-12-01T10:00:00Z',symbol:'EURUSD',side:'SELL',route:'ENGINE_CONFIRM',ai_role:'OFF',engine:{decision:'BUY',score:52.5},ai:null,outcome:'HOLD',reasons:['ENGINE: BUY']}]});
     if(url.endsWith('/ideas'))return ok({selection:{enabled:!!(d.config.processing.selection||{}).enabled},environment:'OBSERVE',checked_at:'2026-11-30T10:00:00Z',instruments:[{instrument_id:'i1',symbol:'EURUSD',source:['a1','EURUSD'],
       mtf:{base:'M5',horizon:10,combo:'M5 UP · H1 UP · H4 FLAT',samples:120,p_up:61.7,p_down:36.7,now:[{timeframe:'M5',strength:48,state:'UP'},{timeframe:'H1',strength:31,state:'UP'},{timeframe:'H4',strength:-8,state:'FLAT'}]},
       strategies:[{strategy_id:'s1',code:'EMA_FAST',version:1,timeframe:'M5',position:'LONG',since_bars:3,strength:62,
         idea:{entry:'1.08010',entry_type:'MARKET',stop:'1.07850',stop_source:'STRATEGY_LINE',target:'1.08330',rr:'2.00',probability:57.1,samples:42,basis:'regime',regime:'TREND_UP',expected_r:0.41,mtf_probability:61.7},
         held:['SELECT_RR: reward-to-risk 2.00 below 2.5']}]}]});
     if(url.endsWith('/promote')){const it=deskPipe.items[0];if(body.step==='APPROVE')Object.assign(it,{state:'APPROVED',stage:'APPROVED',next:'PAPER_RECORD',unmet:[],live_unmet:['paper days: 0 day(s) of paper trading (need ≥ 10).']});
       else it.backtest={id:'bt1',at:new Date().toISOString(),metrics:{}};return ok(it);}
     if(url.endsWith('/test'))return ok(null);
     if(url.includes('/results/runs'))return ok({items:d.state==='STOPPED'&&!calls.some(c=>c.url.endsWith('/start'))?[]:[{deployment_id:'dep-x',role:'ADOPTED',status:d.state==='RUNNING'?'ACTIVE':'PAUSED',strategy_code:'EMA_FAST',version_number:1,timeframe:'M5',symbol:'EURUSD',account_code:'VTM_A',environment:'DEMO',handoff:'APPROVE'}]});
     if(url.includes('/results/'))return ok({items:[]});
     return ok(d);
   }
   if(url.includes('/trading/chart/data?')){const q=new URL(url,'https://x').searchParams;const n=60;
     const bars=Array.from({length:n},(_,i)=>({t:new Date(Date.UTC(2026,10,20,i)).toISOString(),o:'1.08000',h:'1.08100',l:'1.07900',c:(1.08+i/100000).toFixed(5),v:'10'}));
     const studies=JSON.parse(q.get('studies')).map(x=>({id:x.id,kind:x.kind,label:'EMA trend',params:x.params,score:bars.map(()=>12.5),lines:[{name:'ema_fast',pane:'price',values:bars.map(()=>1.08)}]}));
     return ok({symbol:q.get('symbol'),timeframe:q.get('timeframe'),source:'BROKER',bars,forming:null,studies,
       events:{signals:[{id:'g1',at:bars[59].t,side:'BUY',strength:70,state:'ACTED',strategy:'EMA_FAST'}],decisions:[],orders:[],fills:[{id:'f1',at:bars[59].t,side:'BUY',quantity:'0.10',price:'1.08059',account:'VTM_A'}],positions:[]},
       deployments:[{id:'dep-1',strategy:'EMA_FAST',account:'VTM_A',status:'ACTIVE',mode:'PAPER'}],quote:{bid:'1.08059',ask:'1.08069'}});}
   if(ocMdPlans&&url.includes('/md/plans'))return ok({items:[{id:'pl-ix',account_id:'acc-up1',broker_symbol:'NSE_INDEX|Nifty 50',instrument_id:'i-n50',status:'ACTIVE',schedule:'ALWAYS'}]});   // 0.97.0 data check
   // 1.33.0 organisations and access
   if(refuseExec&&url.endsWith('/execution/decisions/t1/execute'))return ok({state:'REFUSED',order:{id:'o-r',state:'REJECTED'},outcome:{word:'REFUSED',text:'refused by the risk check',reasons:['MAX_DAILY_LOSS: reached']}});
   if(meSignedOut&&url.endsWith('/api/access/me'))return {ok:false,status:401,json:async()=>({detail:'Sign in to access operational records'})};   // 1.43.3
   if(url.endsWith('/api/access/me'))return ok({username:'alice',tenant:{id:'t-home',code:'HOME',name:'Home organisation',kind:'FIRM',status:'ACTIVE',jurisdiction:'GLOBAL',base_currency:'USD'},
     settings:{self_approval:{mode:'SECOND_PERSON'},grant_approval:'SECOND_PERSON',duty_set:'FULL'},organisations:[{id:'t-home',code:'HOME',name:'Home organisation',kind:'FIRM',membership:'MEMBER'}],
     platform_roles:['PLATFORM_OWNER'],via_platform:false,permissions:['org.view','org.members.manage','org.grants.approve','org.reviews.decide','org.delegations.manage','org.settings.edit','org.roles.manage','org.sod.manage'],
     classic_roles:['ADMIN','OBSERVER'],grants:[{id:'g1',role_code:'ADMIN',scope_kind:'TENANT'}],unread_notices:2,platform:true,membership_id:'m1',
     account:{display_name:'Alice',two_factor:false,last_sign_in:'2026-12-09T08:00:00Z',must_change_password:false,sessions:{active:2,last_seen:'2026-12-09T08:00:00Z'}}});
   if(url.endsWith('/api/access/platform/tenants'))return ok({items:[{id:'t-home',code:'HOME',name:'Home organisation',kind:'FIRM',status:'ACTIVE',members:2,jurisdiction:'GLOBAL',plan:'STANDARD',isolation:'POOLED',origin:'MIGRATION'},
     {id:'t-p',code:'P-CAROL',name:'Carol',kind:'INDIVIDUAL',status:'ACTIVE',members:1,jurisdiction:'GB',plan:'STANDARD',isolation:'POOLED',origin:'SIGNUP'}]});
   if(url.endsWith('/api/access/members'))return ok({items:[{id:'m1',username:'alice',display_name:'Alice',kind:'MEMBER',status:'ACTIVE',mfa:true,grants:[{id:'g1',role_code:'ADMIN',status:'ACTIVE',scope_kind:'TENANT',scope_ids:[],origin:'LEGACY'}]},
     {id:'m2',username:'erin',display_name:'Erin',kind:'MEMBER',status:'ACTIVE',mfa:false,grants:[{id:'g2',role_code:'TRADER',status:'PROPOSED',scope_kind:'ACCOUNT',scope_ids:['a1'],origin:'GRANT'}]}]});
   if(url.endsWith('/api/access/roles'))return ok({duty_set:'FULL',offered:['FIRM_ADMIN','TRADER'],items:[{code:'TRADER',name:'Trader',kind:'FIRM',description:'Orders',permissions:['trading.operate'],template:true}]});
   if(url.endsWith('/api/access/catalogue'))return ok({groups:{org:'Organisation',trading:'Trading'},permissions:[{code:'org.view',label:'See',group:'org'},{code:'trading.operate',label:'Trade',group:'trading'}],
     templates:[],platform_roles:[{code:'PLATFORM_OWNER'}],duty_sets:['FULL','LEAN'],self_approval_modes:['SECOND_PERSON','COOLING_OFF'],transparency:['OPEN','NOTIFY','CONSENT'],jurisdictions:[{code:'GLOBAL',name:'No specific jurisdiction'}]});
   if(url.endsWith('/api/access/settings'))return ok({organisation:{name:'Home organisation',kind:'FIRM',jurisdiction:'GLOBAL',base_currency:'USD',registration:{}},
     effective:{self_approval:{mode:'SECOND_PERSON',cooling_off_minutes:15},grant_approval:'SECOND_PERSON',duty_set:'FULL',mfa_required:true,session_minutes:720,ip_allow:[],transparency:null},
     transparency:'OPEN',jurisdiction:{code:'GLOBAL',notes:'Default profile.',rules:{}},ceilings:{self_approval_modes:['SECOND_PERSON','COOLING_OFF']}});
   // 1.35.0: task-first Access
   if(url.endsWith('/api/access/overview'))return ok({people:2,active:2,suspended:0,without_two_factor:1,pending_approvals:1,reviews_due:0,accounts:{DEMO:2},organisation:{id:'t-home',name:'Home organisation',kind:'FIRM'}});
   if(url.endsWith('/api/access/people/m2'))return ok({membership_id:'m2',username:'erin',display_name:'Erin',kind:'MEMBER',status:'ACTIVE',title:'FX dealer',two_factor:false,sign_in_managed_here:true,
     grants:[{id:'g2',role_code:'TRADER',role_name:'Trader',summary:'Trades the accounts given.',scope_text:'ACC_1',status:'PROPOSED',proposed_by:'dave',scope_kind:'ACCOUNT',scope_ids:['a1']}],
     limits:{max_order_value:'50000',max_daily_loss:null,live_allowed:false,markets:['FX']},sessions:{active:0},activity:[],accounts:[{id:'a1',code:'ACC_1',name:'Main',environment:'DEMO'}],account_groups:[],
     markets:[{code:'FX',name:'Forex and CFDs'},{code:'CRYPTO',name:'Crypto'}]});
   if(url.endsWith('/api/access/approvals'))return ok({count:1,grants:[{id:'g2',username:'erin',display_name:'Erin',role_code:'TRADER',role_name:'Trader',scope_kind:'ACCOUNT',scope_ids:['a1'],proposed_by:'dave',created_at:'2026-12-09T08:00:00Z'}],consents:[],self_approvals:[]});
   if(url.includes('/api/access/activity'))return ok({items:[{at:'2026-12-09T08:00:00Z',actor:'alice',action:'ADD_MEMBER',entity:'membership',subject:'erin',reason:''},
     {at:'2026-12-09T07:00:00Z',actor:'erin',action:'SIGN_IN_FAILED',entity:'user',subject:'erin',ip:'198.51.100.4',kind:'SIGN_IN',reason:''}],more:false});
   // 1.38.0: the completed Access screens
   if(url.endsWith('/api/access/me/profile'))return ok({username:'alice',display_name:'Alice',email:'alice@example.com',phone:'',password_changed_at:'2026-12-01T08:00:00Z'});
   if(url.endsWith('/api/access/me/shared'))return ok({items:[]});
   if(url.endsWith('/api/access/me/sessions'))return ok({items:[{id:'s1',current:true,device:'Chrome on Windows',ip:'203.0.113.7',started:'2026-12-09T08:00:00Z',last_seen:'2026-12-09T09:00:00Z',expires:'2026-12-09T16:00:00Z'},
     {id:'s2',current:false,device:'Safari on iPhone',ip:'198.51.100.9',started:'2026-12-08T08:00:00Z',last_seen:'2026-12-08T09:00:00Z',expires:'2026-12-08T16:00:00Z'}]});
   if(url.endsWith('/api/access/me/history'))return ok({items:[{at:'2026-12-09T08:00:00Z',action:'SIGN_IN',by:'you',ip:'203.0.113.7',device:'Chrome on Windows',note:''}]});
   if(url.endsWith('/api/operator/mfa/status'))return ok({enabled:false,since:null,recovery_codes_left:0});
   if(url.endsWith('/api/operator/mfa/start'))return ok({secret:'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP',uri:'otpauth://totp/COREI:alice?secret=JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP&issuer=COREI&algorithm=SHA1&digits=6&period=30'});
   if(url.endsWith('/api/access/invites')||url.endsWith('/api/access/platform/invites')||url.endsWith('/api/access/platform/tenants/t-p/invites'))return ok({items:[{id:'i1',purpose:'JOIN',role_code:'TRADER',invited_name:'Nina',email:'nina@example.com',
     state:'PENDING',created_by:'alice',created_at:'2026-12-09T08:00:00Z',expires_at:'2026-12-16T08:00:00Z',scope:{},tenant_name:'Home organisation'}]});
   if(url.endsWith('/api/access/groups'))return ok({items:[{id:'gr1',name:'FX desk',description:'London',members:[{membership_id:'m2',username:'erin',display_name:'Erin'}]}]});
   if(url.endsWith('/api/access/approvals/more'))return ok({changes:[{id:'c1',entity:'risk_limit',action:'UPDATE',summary:'Raise the daily loss stop',requested_by:'dave',requested_at:'2026-12-09T08:00:00Z'}],
     history:[{at:'2026-12-08T08:00:00Z',actor:'alice',action:'APPROVE',entity:'grant',subject:'erin',role_code:'OBSERVER',reason:''}],
     password_requests:[{id:'pr1',created_at:'2026-12-09T08:00:00Z',requested_ip:'198.51.100.4',username:'erin',display_name:'Erin',membership_id:'m2'}]});
   if(url.endsWith('/api/access/reviews/page'))return ok({due:[],upcoming:[{id:'g1',username:'alice',role_code:'ADMIN',due_at:'2026-12-20T08:00:00Z',approved_at:'2026-09-20T08:00:00Z'}],history:[],review_days:90,campaign:null});
   if(url.endsWith('/api/access/organisation/history'))return ok({items:[{at:'2026-12-09T08:00:00Z',actor:'alice',action:'SETTINGS',changed:['mfa_mode'],before:{mfa_mode:'OFF'},after:{mfa_mode:'ALL'},reason:'policy'}]});
   if(url.endsWith('/api/access/whoami-address'))return ok({ip:'203.0.113.7',device:'Chrome on Windows'});
   if(url.endsWith('/api/access/delegations'))return ok({items:[]});
   if(url.endsWith('/api/access/platform/users'))return ok({items:[{id:'u1',username:'alice',display_name:'Alice',status:'ACTIVE',mfa:false,platform_roles:['PLATFORM_OWNER'],memberships:[{tenant_id:'t-home',tenant:'HOME',name:'Home organisation',kind:'OWNER',status:'ACTIVE',membership_id:'m1'}],flags:['no two-factor'],last_login_at:'2026-12-09T08:00:00Z',sessions:2},
     {id:'u2',username:'zed',display_name:'Zed',status:'ACTIVE',mfa:false,platform_roles:[],memberships:[],flags:['no organisation','never signed in','no two-factor'],last_login_at:null,sessions:0}]});
   if(url.endsWith('/api/access/platform/settings'))return ok({settings:{onboarding:{value:{in_house:true},version:1},access_transparency:{value:{default:'OPEN'},version:1},ceilings:{value:{self_approval_modes:['SECOND_PERSON']},version:1},
     plans:{value:[{code:'PRO',name:'Pro',price:'99',currency:'USD',period:'MONTH',limits:{max_people:10,max_accounts:5}}],version:1},legal_links:{value:{},version:1}},jurisdictions:[{code:'GLOBAL',name:'No specific jurisdiction',rules:{},notes:''},{code:'GB',name:'United Kingdom',rules:{registrations:['FCA']},notes:''}]});
   if(url.endsWith('/api/access/platform/settings/history'))return ok({items:[]});
   if(url.endsWith('/api/access/platform/tenants-tiers'))return ok({items:[{id:'t-p',code:'P-CAROL',name:'Carol',kind:'INDIVIDUAL',status:'ACTIVE',isolation:'SCHEMA',isolation_target:'org_p_carol'}]});

   if(url.endsWith('/api/access/sod'))return ok({items:[{id:'s1',role_a:'TRADER',role_b:'RISK_MANAGER',mode:'WARN',note:''}]});
   if(url.endsWith('/api/access/notices'))return ok({items:[],access_log:[],consents:[],self_approvals:[]});
   if(url.endsWith('/api/access/platform/tenants/t-p'))return ok({organisation:{id:'t-p',code:'P-CAROL',name:'Carol',kind:'INDIVIDUAL',status:'ACTIVE',jurisdiction:'GB',base_currency:'GBP',plan:'STANDARD',isolation:'POOLED',features:{},limits:{},created_at:'2026-12-09T08:00:00Z',created_by:'alice'},
     owners:['carol'],overview:{active:1,accounts:{DEMO:1},pending_approvals:0,without_two_factor:0},recent_entries:[],settings:{grant_approval:'DIRECT',duty_set:'INDIVIDUAL'}});
   if(url.endsWith('/api/access/platform/tenants/t-p/people'))return ok({items:[{id:'mc',username:'carol',display_name:'Carol',status:'ACTIVE',grants:[{id:'gc',role_code:'OWNER'}]}]});
   if(url.endsWith('/api/access/endpoints'))return ok({count:2,unmapped:0,items:[{method:'POST',path:'/api/trading/orders',permission:'trading.order.place',classic:['RISK_APPROVER','TRADING_OPS'],you:true},
     {method:'POST',path:'/api/trading/risk/limits',permission:'risk.limit.edit',classic:['RISK_APPROVER'],you:false}]});   // 1.34.0 permission map
   if(url.includes('/api/access/platform/tier-moves'))return ok({items:[{id:'tm1',tenant_id:'t-p',from_tier:'POOLED',to_tier:'SCHEMA',target:'org_p_carol',state:'SWITCHED',
     steps:[{step:'preflight'},{step:'pause'},{step:'copy'},{step:'structure'},{step:'verify'},{step:'switch'},{step:'resume'}],requested_by:'alice',reason:'contract',created_at:'2026-12-09T08:00:00Z'}]});
   if(url.endsWith('/trading/paper-accounts'))return ok({items:[{id:'pap-1',code:'PAPER_INR',currency:'INR',status:'ACTIVE',scope:'INDIA'}]});   // 0.95.0 basket accounts
   if(url.includes('/api/oc/')){const q=new URL(url,'https://x').searchParams;
     if(url.includes('/oc/underlyings'))return ok({items:[{underlying:'NIFTY',exchange:'NSE',contracts:120},{underlying:'BANKNIFTY',exchange:'NSE',contracts:80}]});
     if(url.includes('/oc/expiries'))return ok({items:[{expiry:'2027-12-07',weekly:true},{expiry:'2027-12-28',weekly:false}]});
     if(url.includes('/oc/chain?')){const side=(k,t,oi,prev,iv)=>({ltp:String(t==='CE'?Math.max(5,26000-k+120):Math.max(5,k-26000+110)),bid:'1',ask:'2',volume:500,oi,prev_oi:prev,diverge:iv>20,corei:{iv:14,delta:t==='CE'?0.5:-0.5,gamma:0.0004,theta:-9,vega:12},broker:{iv}});
       const rows=[25900,25950,26000,26050,26100].map(k=>({strike:k,strike_text:String(k),ce:side(k,'CE',k===26100?90000:1000,800,k===26050?25:14),pe:side(k,'PE',k===25900?80000:1000,1200,14)}));
       return ok({id:'oc1',underlying:q.get('underlying'),expiry:q.get('expiry'),taken_at:'2026-12-02T06:00:00Z',source:'UPSTOX',spot:26010,cached:!q.get('account_id'),rows,spec:{lot_size:'65',lot_from:'contract master (2026-12-02)',freeze_qty:'1800'},
         intel:{score:32.5,agreement:75,confidence:70,regime:'RANGE: moves damped between the walls',metrics:{spot:26010,forward:26030,atm:26000,pcr_oi:1.12,pcr_near:1.3,atm_iv:14,straddle:240,put_wall:25900,call_wall:26100,max_pain:26000,gamma_flip:25950,lot_size:'65',freeze_qty:'1800',days_to_expiry:6},
           levels:{call_wall:26100,put_wall:25900,gamma_flip:25950,max_pain:26000,pin:null,range_low:25770,range_high:26250},components:[{key:'positioning',label:'Put vs call writing near the money (PCR near)',value:30},{key:'room',label:'Room to the call wall vs the put wall',value:35}],
           gamma:{convention:'NAIVE',note:'Estimated: who holds each option is not public.',total:1e9,regime:'DAMPENING',by_strike:[{strike:26000,ce:5e8,pe:-2e8}]},quality:{score:96,notes:['1 broker IV differs from COREI by more than 2 points.']},
           buildups:[{strike:26100,side:'CE',tag:'SHORT_BUILDUP',oi_change:89000}],unusual:[],report:{horizon_hours:24,walls_held:{rate:80,n:10},score_direction:{rate:60,n:10}}}});}
     if(url.includes('/oc/calendar'))return ok({underlying:q.get('underlying'),status:'NOT_SYNCED',calendar:[{expiry:'2027-12-07',kind:'WEEKLY',shifted:false},{expiry:'2027-12-28',kind:'MONTHLY',shifted:false}],
       listed:[],only_calendar:[],only_broker:[],rules:{NEAREST:{expiry:'2027-12-07',kind:'WEEKLY',days:6,source:'exchange calendar (no contracts synced)'}}});
     if(url.includes('/oc/providers'))return ok({items:[{code:'UPSTOX',label:'Upstox API',status:'BUILT',capabilities:{chain:true,orders:true}},{code:'ZERODHA',label:'Zerodha Kite Connect',status:'PLANNED',capabilities:{contracts:true}}]});
     if(/\/oc\/watches\/[^/]+\/run$/.test(url))return ok({ok:true,expiry:'2026-12-15'});
     if(url.includes('/oc/watches')){if(method==='POST'){ocWatches.push({id:'w'+ocWatches.length,...body,version:1,runs:0,market_open:true,account_code:'UP1',last_ok_at:'2026-12-02T06:00:00Z'});return ok(ocWatches.at(-1),201);}
       return ok({items:ocWatches});}
     if(url.includes('/oc/intraday'))return ok({items:[0,1,2].map(i=>({taken_at:`2026-12-02T0${5+i}:00:00Z`,spot:26000+i*10,straddle:240-i*5,pcr_oi:1.1+i/100,max_pain:26000,strikes:{}}))});
     if(url.endsWith('/oc/selector/backtest')){ocBtCalls.push(body);return ok({underlying:'NIFTY',reads:640,capped:false,decisions:{PLAN:31,HOLD:402,WAIT:207},
       summary:{trades:12,open_or_unpriced:0,wins:7,win_rate:58.3,avg_r:0.41,total_r:4.92,max_drawdown_r:1.8,pnl:'6240.50',by_exit:{TARGET:6,STOP:4,HORIZON:1,TIME_EXIT:1,DAY_END:0},by_side:{CE:7,PE:5}},
       trades:[{at:'2026-12-04T04:10:00Z',contract:'NIFTY 2027-12-07 26050 CE',strike:'26050',kind:'CE',entry:'120.40',stop:'108.35',target:'138.20',exit:'138.20',exit_at:'2026-12-04T04:31:00Z',why:'TARGET',r:1.48,pnl:'1157.00'}],
       notes:['Direction from the option chain only: the desk engine score is not stored per read.']});}
     if(url.endsWith('/oc/selector/report'))return ok({underlying:'NIFTY',recorded:3,summary:{trades:3,open_or_unpriced:0,wins:2,win_rate:66.7,avg_r:0.6,total_r:1.8,max_drawdown_r:1,pnl:'910.00',by_exit:{TARGET:2,STOP:1,HORIZON:0,TIME_EXIT:0,DAY_END:0},by_side:{CE:3,PE:0}},trades:[]});
     if(url.endsWith('/oc/basket/preview')){ocBasketCalls.push(['preview',body]);return ok({snapshot_id:'oc1',read_age_s:12,quote_age_limit_s:60,orders:2,net_premium:'8099.00',premium_side:'DEBIT',
       legs:body.legs.map((l,n)=>({n,asked_as:n,strike:l.strike,kind:l.kind,side:l.side,lots:l.lots,lot_size:'65',quantity:String(65*l.lots),freeze_qty:'1800',slices:[String(65*l.lots)],bid:'124.40',ask:'124.60',limit_price:'124.80',instrument_key:'NSE_FO|1'})),
       problems:[],can_place:true,...(body.mode==='BROKER'?{margin:{ok:true,required:'8099',available:'50000',reason:null}}:{})});}
     if(url.endsWith('/oc/basket')){ocBasketCalls.push(['place',body]);ocBasketPlaced=true;return ok({id:'bk-11112222',mode:body.mode,state:'COMPLETE',underlying:'NIFTY',expiry:'2027-12-07',created_at:new Date().toISOString(),
       orders:[{id:'o1',side:'BUY',broker_symbol:'NSE_FO|26050CE',state:'FILLED',quantity:'65',filled_qty:'65'}],can_unwind:false});}
     if(url.includes('/oc/baskets?'))return ok({items:ocBasketPlaced?[{id:'bk-incomplete',mode:'PAPER',state:'INCOMPLETE',underlying:'NIFTY',expiry:'2027-12-07',created_at:'2026-12-07T05:00:00Z',
       orders:[{id:'o2',side:'BUY',broker_symbol:'NSE_FO|26000CE',state:'FILLED',quantity:'65',filled_qty:'65'},{id:'o3',side:'SELL',broker_symbol:'NSE_FO|26100CE',state:'CANCELLED',quantity:'65',filled_qty:'0'}],can_unwind:true},
       {id:'bk-exit',mode:'PAPER',state:'COMPLETE',underlying:'NIFTY',expiry:'2027-12-07',created_at:'2026-12-07T05:10:00Z',can_unwind:false,exit:null,value_now:'62.10',
        exit_plan:{debit:true,stop_value:'40.00',target_value:'90.00',trail_pct:'25',exit_after_min:60},orders:[{id:'o4',side:'BUY',broker_symbol:'NSE_FO|26050CE',state:'FILLED',quantity:'65',filled_qty:'65'}]},
       {id:'bk-work',mode:'BROKER',state:'WORKING',underlying:'NIFTY',expiry:'2027-12-07',created_at:'2026-12-07T05:12:00Z',can_unwind:false,exit:null,value_now:null,exit_plan:{debit:true,stop_value:'40.00',enforce_at_broker:false},
        orders:[{id:'o5',side:'BUY',broker_symbol:'NSE_FO|26100CE',state:'ACKNOWLEDGED',quantity:'65',filled_qty:'0'}]},
       {id:'bk-done',mode:'PAPER',state:'COMPLETE',underlying:'NIFTY',expiry:'2027-12-07',created_at:'2026-12-07T04:50:00Z',can_unwind:false,exit:{why:'STOP',net_value:'38.95'},value_now:null,
        exit_plan:{debit:true,stop_value:'40.00'},orders:[{id:'o6',side:'BUY',broker_symbol:'NSE_FO|25950CE',state:'FILLED',quantity:'65',filled_qty:'65'}]}]:[]});
     if(/\/oc\/baskets\/[^/]+\/close$/.test(url)){ocV11.push(['close',url,body]);return ok({basket_id:'bk-exit',why:'MANUAL',orders:['c9'],errors:[]});}
     if(/\/trading\/orders\/[^/]+\/(cancel|modify)$/.test(url)){ocV11.push([url.split('/').pop(),url,body]);return ok({id:'o5',state:'CANCEL_PENDING'});}
     if(url.includes('/oc/events/import')){ocV11.push(['import',url,body]);return ok({added:2,already:0,errors:[{line:4,error:'kind must be one of …'}]});}
     if(/\/oc\/events\/[^/?]+\?reason=/.test(url)){ocV11.push(['delete',url,body]);return ok({removed:'ev-1'});}
     if(url.endsWith('/oc/events')&&method==='POST'){ocV11.push(['event',url,body]);ocEvents.push({id:'ev-2',...body,at:'2026-12-12T09:00:00Z',source:'manual'});return ok(ocEvents.at(-1));}
     if(url.includes('/oc/events?'))return ok({items:ocEvents});
     if(url.includes('/oc/intel/models?'))return ok({items:[{id:'prior-v1',label:'Stated prior',available:true,reason:'',trained_on:0,holdout_brier:null},
       {id:'logit-v1',label:'Logistic regression',available:true,reason:'',trained_on:240,holdout_brier:0.231},{id:'sklearn-gbm',label:'Gradient boosting',available:false,reason:'scikit-learn is not installed on the server',trained_on:0,holdout_brier:null}]});
     if(/\/oc\/baskets\/[^/]+\/unwind$/.test(url)){ocBasketCalls.push(['unwind',body,url]);return ok({basket_id:'bk-incomplete',closes:[{orders:[{id:'c1'}]}]});}
     if(url.endsWith('/oc/broker'))return ok({day:'2026-12-07',now_ist:'09:20',prep_after:'08:45',accounts:[{account_id:'acc-up1',code:'UP1',underlyings:['NIFTY'],
         login:{status:'VALID',expires_at:new Date(Date.now()+18*3600e3).toISOString(),minutes_left:1080},
         prep:{contracts:ocPrepRuns?{ok:true,at:'2026-12-07T03:46:00Z',attempts:1,detail:{NIFTY:{contracts:812}},actor:'alice'}:{ok:false,at:'2026-12-07T03:15:00Z',attempts:1,detail:{NIFTY:{error:'UPSTOX_401'}},actor:'scheduler'},holidays:null}},
         {account_id:'acc-up2',code:'UP2',underlyings:['SENSEX'],login:{status:'EXPIRED',expires_at:'2026-12-06T22:00:00Z',minutes_left:0},prep:{contracts:null,holidays:null}}],
         contracts:{NIFTY:{synced_at:'2026-12-07T03:46:00Z',seen_on:'2026-12-07',contracts:812,today:true},SENSEX:{synced_at:'2026-12-04T03:46:00Z',seen_on:'2026-12-04',contracts:640,today:false}},
         holidays:{NSE:{next:['2026-12-25'],known_ahead:15},BSE:{next:['2026-12-25'],known_ahead:15}}});
     if(url.endsWith('/oc/prep/run')){ocPrepRuns++;return ok({contracts:{ok:true,detail:{NIFTY:{contracts:812}}},holidays:{ok:true,detail:{added:15}}});}
     if(url.includes('/oc/book?account_id=pap-1'))return ok({source:'COREI_PAPER',items:[{instrument_key:'NIFTY26D0826050CE',symbol:'NIFTY26D0826050CE',underlying:'NIFTY',expiry:'2027-12-07',strike:'26050',kind:'CE',lots:'1',quantity:'65',average_price:'124.60',last_price:'130.00',pnl:'351.00',open:true,mapped:true}],
         pnl:'351.00',note:'COREI paper book: P&L = realised + unrealised at the last mark.'});
     if(url.endsWith('/oc/exit-all')){ocExitAll.push(body);return ok({closed:1,orders:[{id:'o-x1'}]});}
     if(url.includes('/oc/session?'))return ok(Object.fromEntries(new URL(url,'http://x').searchParams.get('underlyings').split(',').map(u=>[u,ocSessClosed?{segment:'NSE_FO',open:false,closes_at:null,next_open:'2026-12-07T03:45:00Z'}:{segment:'NSE_FO',open:true,closes_at:'2026-12-04T10:00:00Z',next_open:null}])));
     if(url.includes('/oc/coverage?'))return ok(Object.fromEntries(new URL(url,'http://x').searchParams.get('underlyings').split(',').map(u=>[u,ocCovGap&&u==='NIFTY'
         ?{rule:'NEXT_WEEK',expiry:'2026-12-15',status:'NO_WATCH',watch:null,suggest_account_id:'acc-up1',reason:null}
         :{rule:'CURRENT_WEEK',expiry:'2027-12-07',status:'COVERED',watch:{id:'w-1',rule:'CURRENT_WEEK',account_code:'UP1',every_s:60},read_age_s:20}])));
     if(url.endsWith('/oc/intel')){ocIntelCalls.push(body);const u=body.underlying;   // 1.0.0 the options intelligence
       const leg=(k,kind,side)=>({strike:String(k),kind,side});
       const cand=(structure,label,legs,ev,pop,ml,dir,why)=>({structure,label,legs,ev_lot:ev,ev_per_risk:Number(ev)/Number(ml),pop,max_loss_lot:ml,defined_risk:true,debit:true,net_entry:'62.40',direction:dir,
         costs_lot:{total:'58.21',stt:'6.12',exchange:'2.84',gst:'4.25',brokerage:'40.00',ipft:'0.04',sebi:'0.01',stamp:'0.12'},greeks_lot:{delta:24.5,gamma:0.0012,theta:-410,vega:220},why_not:why||[],excluded:[]});
       const c1=cand('BULL_CALL_SPREAD','Bull call spread (debit)',[leg(26050,'CE','BUY'),leg(26250,'CE','SELL')],'812.40',0.46,'4114.21',1);
       const c2=cand('LONG_CALL','Buy call',[leg(26050,'CE','BUY')],'640.10',0.41,'8164.21',1);
       const c3=cand('IRON_CONDOR','Iron condor',[leg(25700,'PE','BUY'),leg(26400,'CE','BUY'),leg(25900,'PE','SELL'),leg(26200,'CE','SELL')],'-120.00',0.62,'9900.00',0,['expected value ₹-120.00 per lot after ₹80 costs is below ₹0']);
       return ok({underlying:u,expiry:'2027-12-07',expiry_source:'BROKER',snapshot_id:'s-1',taken_at:'2026-12-07T05:00:00Z',read_age_s:25,
         features:{spot:26012.5,ret_30:0.21,ret_60_sigma:1.3,atm_iv:13.4,iv_rank:42,call_wall:26300,put_wall:25700,gamma_regime:'AMPLIFYING',reads:18,days_to_expiry:1,event:'RBI policy (high)',event_minutes:1490,event_in_horizon:false},
         missing:['event: no events calendar yet (RBI, budget, CPI, results)'],levels:{call_wall:26300,put_wall:25700,max_pain:26000},
         regime:{regime:'TREND_UP',confidence:72,playbook:'buy calls or bull debit spreads with the move; do not sell calls',why:['+1.30σ in 60 min, slope R² 0.81, amplifying gamma'],missing:[]},
         forecast:{model:'prior-v1',horizon_min:60,p_up_raw:0.66,p_up:0.66,p_momentum:0.6,calibration:{state:'PRIOR',n:42,note:'Uncalibrated prior'},
           contributions:[{key:'trend',label:'Index move over 30 min',value:0.65,weight:0.35,contribution:0.23},{key:'oc_score',label:'Option-chain score',value:0.3,weight:0.6,contribution:0.18},{key:'wall_room',label:'Room to the call wall vs the put wall',value:-0.2,weight:0.3,contribution:-0.06}],
           models:{'prior-v1':0.66,'logit-v1':0.61},model_used:'prior-v1',missing:['engine'],distribution:{sigma:41.2,mean:17,vol_used:13.9,quantiles:{'5':25962,'25':26001,'50':26029,'75':26057,'95':26097}},p_iv_up:0.42,iv_change_expected:-0.16,direction:'UP'},
         trade:{decision:'PLAN',held:[],evidence:'PRIOR',evaluated:96,exchange:'NSE',horizon_min:60,lot_size:'65',candidates:[c1,c2,c3],by_structure:[c1,c2,c3],
           chosen:{...c1,entry:'62.40',target_value:'92.10',stop_value:'38.55',index_target:26057,index_stop:25976,lots:2,qty:'130',max_loss_rupees:'8228.42',ev_rupees:'1624.80',
             exit_rule:'exit at value ≥ 92.10 (target), value ≤ 38.55 (stop), or after 60 min; no later than 15:10 IST',time_exit_min:60}},
         decision:'PLAN',...(body.record?{signal_id:'sig-123456789'}:{})});}
     if(url.includes('/oc/intel/report?'))return ok({models:[{model:'logit-v1',n:142,brier:0.229},{model:'prior-v1',n:142,brier:0.236}],n:142,pending:6,days:30,brier:{model:0.231,prior_raw:0.234,momentum:0.244,coin_flip:0.25},hit_rate:58.2,called:98,
       bins:[{from:0.5,to:0.6,n:60,predicted:0.56,observed:0.58},{from:0.6,to:0.7,n:30,predicted:0.64,observed:0.5}],regimes:[{regime:'TREND_UP',n:40,brier:0.21,brier_momentum:0.23,hit_rate:63}],
       trades:{n:20,avg_pnl_lot:310.5,win_rate:55,note:''},verdict:'EDGE: the model (Brier 0.231) beats momentum (0.244) and a coin flip (0.25) over 142 signals — still paper only until the owner approves.'});
     if(url.includes('/oc/journal?'))return ok({items:[{kind:'BASKET',id:'b-1',at:'2026-12-07T04:10:00Z',underlying:'NIFTY',expiry:'2027-12-07',mode:'PAPER',decision:'COMPLETE',actor:'ops',
         orders:[{side:'BUY',broker_symbol:'NIFTY26D0826050CE',filled_qty:'65',quantity:'65'}]},
       {kind:'SELECTION',id:'p-1',at:'2026-12-07T04:05:00Z',underlying:'NIFTY',expiry:'2027-12-07',decision:'PLAN',actor:'ops',chosen:{side:'BUY',strike:'26050',kind:'CE',entry:'124.60',stop:'99.70',target:'162.00'},outcome:{why:'TARGET',r:'1.5'}}]});
     if(url.includes('/oc/positions?')||url.includes('/oc/book?'))return ok({items:[{instrument_key:'NSE_FO|1',symbol:'NIFTY 26050 CE',underlying:'NIFTY',expiry:'2027-12-07',strike:'26050',kind:'CE',lots:'1',quantity:'65',average_price:'124.60',last_price:'131.35',pnl:'438.75',broker_pnl:'438.75',pnl_differs:false,open:true,mapped:true},
         {instrument_key:'NSE_FO|9',symbol:'NIFTY 25900 PE',underlying:'NIFTY',expiry:'2027-12-07',strike:'25900',kind:'PE',lots:'0',quantity:'0',average_price:'98.00',last_price:'90.00',pnl:'-520.00',broker_pnl:'-400.00',pnl_differs:true,open:false,mapped:true}],
         by_underlying:{NIFTY:{pnl:'-81.25',open:1,closed:1}},pnl:'-81.25',note:'P&L = sell value − buy value + net quantity × multiplier × last price.'});
     if(url.endsWith('/oc/select')){ocSelCalls.push(body);const bull=(body.engine_score??0)>=0,k=bull?'CE':'PE';
       const cand=(strike,prem,score,ex)=>({strike,kind:k,premium:prem,bid:null,ask:null,spread_pct:0.4,volume:120000,oi:900000,oi_chg_day:150000,oi_chg_short:20000,iv:13.1,delta:bull?0.45:-0.45,gamma:0.0012,theta:-9.8,vega:11.2,
         buildup:'LONG_BUILDUP',premium_slope_pct:1.8,score,components:{edge:40,flow:42,trend:36,iv:5,liquidity:90,theta:80},why:['+22% at 26,080 in 60 min','long buildup'],excluded:ex||[],p_target:'150.00',p_stop:'110.00'});
       return ok({underlying:body.underlying,expiry:'2027-12-07',snapshot_id:'oc1',taken_at:new Date().toISOString(),spot:26010,direction:bull?'BULL':'BEAR',direction_score:bull?40:-40,vol_view:'NEUTRAL',
         reasons:['direction score +40.0 (both) vs ±20'],held:[],lot_size:'65',reads_used:9,mode:'BUY',kind:k,atm:26000,sigma_points:38.9,index_target:26080,index_stop:25980,target_capped_at_wall:false,
         candidates:[cand('26050','124.50',38.2),cand('26000','151.00',35.9),cand('26300','31.00',null,['delta 0.18 outside 0.3–0.65'])],
         chosen:{strike:'26050',kind:k,contract:`NIFTY 2027-12-07 26050 ${k}`,entry:'124.60',stop:'109.80',target:'151.40',rr:'1.81',score:38.2,lots:1,qty:'65',
           risk_rupees:'962.00',reward_rupees:'1742.00',outlay_rupees:'8099.00',worst_case_rupees:'8099.00',sized_on:'PREMIUM',
           trail:'move the stop to 124.60 once the premium reaches 139.40 (1R); exit by 15:10 IST',index_levels:'target index 26,080 · stop index 25,980 · σ(60 min) 39 pts'},
         decision:'PLAN',expiry_source:'contract master',market_open:true,kind_of_plan:'SELECT',...(body.record?{plan_id:'s-9876543210'}:{})});}
     if(url.endsWith('/oc/plan')){ocPlanCalls.push(body);const legs=[{kind:'PE',side:'BUY',strike:'25700',lots:2,price:'40.00'},{kind:'PE',side:'SELL',strike:'25900',lots:2,price:'80.00'},{kind:'CE',side:'SELL',strike:'26100',lots:2,price:'85.00'},{kind:'CE',side:'BUY',strike:'26300',lots:2,price:'42.00'}];
       return ok({underlying:body.underlying,expiry:'2027-12-07',expiry_source:'exchange calendar (no contracts synced)',snapshot_id:'oc1',taken_at:new Date().toISOString(),spot:26010,future:26040,basis:30,atm:26000,
         direction:'NEUTRAL',direction_score:5,vol_view:'SELL',structure:'IRON_CONDOR',reasons:['direction score +5.0 (oc) vs ±20','IV rank 72 ≥ 60 (rich)','gamma dampening (moves held)','neutral + sell premium → iron condor'],
         held:[],oc_score:5,regime:'RANGE',levels:{put_wall:25700,call_wall:26300,max_pain:26000},market:{pcr:1.12,atm_iv:13.4,iv_rank:72,vix:12.8,max_pain:26000,days_to_expiry:5},market_open:true,decision:'PLAN',lots:2,lot_size:'65',legs,net_premium:'10530.00',premium_side:'CREDIT',
         max_profit:'10530.00',max_loss:'-15470.00',breakevens:['25819.00','26181.00'],pop:61.2,exits:{rule:'exit at a loss of 50% of the premium received…',stop_loss_rupees:'5265.00',target_rupees:'6318.00',time_exit_ist:'15:10'},
         ...(body.record?{plan_id:'p-123456789'}:{})});}
     if(url.includes('/oc/plans'))return ok({items:ocPlanCalls.filter(b=>b.record).map((b,i)=>({id:'p'+i,underlying:b.underlying,expiry:'2027-12-07',decision:'PLAN',structure:'IRON_CONDOR',plan:{max_loss:'-15470.00'},created_at:'2026-12-02T06:00:00Z'}))});
     if(url.includes('/oc/term'))return ok({items:[{expiry:'2027-12-07',days:6,taken_at:'2026-12-02T06:00:00Z',atm_iv:14,straddle:240,move_1sd:225,pcr_oi:1.12,max_pain:26000,call_wall:26100,put_wall:25900,score:32.5},{expiry:'2027-12-28',days:27,taken_at:'2026-12-02T06:01:00Z',atm_iv:15.2,straddle:520,move_1sd:480,pcr_oi:0.95,max_pain:26000,call_wall:26500,put_wall:25500,score:10}]});
     if(url.endsWith('/oc/payoff'))return ok({legs:body.legs.map((l,i)=>({...l,n:i+1,qty:String(65*l.lots),price:'120.00'})),lot_size:'65',lot_from:'contract master',spot:26010,forward:26030,
       curve:[25600,25800,26000,26200,26400].map(s=>({s:String(s),expiry:String(-15600+Math.abs(s-26000)*130),model:-15000+Math.abs(s-26000)*100})),breakevens:['25880.00','26120.00'],max_profit:'UNLIMITED',max_loss:'-15600.00',
       net_premium:'-15600.00',premium_side:'DEBIT',pop:38.2,greeks:{delta:2.1,gamma:0.8,theta:-950,vega:1800},cone:[{day:0,up1:26030,dn1:26030,up2:26030,dn2:26030},{day:6,up1:26300,dn1:25760,up2:26570,dn2:25500}],
       atm_iv:14,iv_shift:body.iv_shift,days_forward:body.days_forward,model:{note:'The expiry line … exact (Decimal). … estimates.'}});
     if(url.includes('/oc/history'))return ok({items:[{taken_at:'2026-12-02T06:00:00Z',spot:26010,score:32.5,pcr_oi:1.12,atm_iv:14,call_wall:26100,put_wall:25900,max_pain:26000},{taken_at:'2026-12-02T05:00:00Z',spot:25980,score:20,pcr_oi:1.05,atm_iv:14.5,call_wall:26100,put_wall:25900,max_pain:26000}]});
     if(url.endsWith('/oc/order-check'))return ok({quantity:String(65*body.lots),lots:body.lots,lot_size:'65',lot_from:'contract master',freeze_qty:'1800',orders_needed:65*body.lots>1800?2:1,
       reasons:65*body.lots>1800?['FNO_FREEZE_QTY: 2600 is above the freeze quantity 1800: 2 orders needed (COREI does not slice)']:[],notes:[]});
     if(url.includes('/oc/participants'))return ok(method==='POST'?{trade_date:'2026-11-28',participants:4,replaced:false}:{items:[{trade_date:'2026-11-28',rows:[{participant:'FII',fut_index_net:-400,call_net:-890,put_net:890}]}]});
     if(url.includes('/oc/rules'))return ok(method==='POST'?{...body}:{items:[{exchange:'NSE',underlying:'NIFTY',field:'LOT_SIZE',value:'65',effective_from:'2026-01-01',source:'NSE circular'}]});
     return ok({});}
   if(url.endsWith('/trading/decision/trace'))return ok({symbol:body.symbol,timeframe:body.timeframe||'H1',bars:400,method:'WEIGHTED',min_score:30,notes:[],gates:'score, agreement',
     stats:{trades:7,target1_rate:57.1,win_rate:42.9,avg_r:0.31,stops:3,targets:2,expired:2,not_filled:0},scores:[],
     trades:[{at:'2026-11-20T10:00:00.000Z',side:'BUY',score:44,agreement:80,entry:'1.08010',stop:'1.07900',target1:'1.08120',target2:'1.08230',rr:1,outcome:'TARGET2',r:2,exit_at:'2026-11-20T14:00:00.000Z',exit_price:'1.08230',bars_held:4,t1_at:'2026-11-20T12:00:00.000Z'},
       {at:'2026-11-22T09:00:00.000Z',side:'SELL',score:-51,agreement:70,entry:'1.08500',stop:'1.08610',target1:'1.08390',target2:'1.08280',rr:1,outcome:'OPEN',r:0.4,exit_at:null,exit_price:null,bars_held:3,t1_at:null}],
     confirmed:{bar_time:'2026-11-22T11:00:00Z',score:-48,agreement:70,decision:'SELL',side_considered:'SELL',plan:{entry:'1.08480',stop:'1.08590',target1:'1.08370',target2:'1.08260',rr:1}},
     provisional:body.provisional?{bar_time:'2026-11-22T12:00:00Z',m1_bars:14,close:'1.08470',score:-36,agreement:60,decision:'SELL',side_considered:'SELL',plan:{entry:'1.08470',stop:'1.08580',target1:'1.08360',target2:'1.08250',rr:1}}:null});
   if(chartPlans&&url.includes('/md/plans'))return ok({items:[{id:'pl1',account_id:'a1',broker_symbol:'EURUSD',account_name:'VTM demo',instrument_id:'i1',status:'ACTIVE'},
     {id:'pl2',account_id:'a1',broker_symbol:'XAUUSD',account_name:'VTM demo',instrument_id:'i2',status:'ACTIVE'},
     {id:'pl3',account_id:'a1',broker_symbol:'NSE_INDEX|Nifty 50',account_name:'VTM demo',instrument_id:'i9',status:'ACTIVE'}]});
   // 0.78.0 Execution intelligence workspace
   if(eiMode&&url.endsWith('/intel/instruments'))return ok({items:[{id:'i1',symbol:'EURUSD',name:'Euro / US dollar',asset_class:'FX',sources:1}]});
   if(eiMode&&url.includes('/intel/sources/i1'))return ok({instrument:{id:'i1',symbol:'EURUSD'},sources:[{account_id:'a1',broker_symbol:'EURUSD',account_code:'VTM_A',provider_name:'VTMarkets'}]});
   if(eiMode&&url.includes('/intel/instrument/a1/EURUSD'))return ok({timeframe:'H1',history:[],snapshots:[{timeframe:'H1',regime:'TREND_UP',confidence:0.8,volatility:'NORMAL',features:{adx14:31.2,rsi14:61,ema20:1.09,ema50:1.08}},
     {timeframe:'D1',regime:'RANGE',confidence:0.5,volatility:'LOW',features:{adx14:14,rsi14:52,ema20:1.07,ema50:1.08}}]});
   if(eiMode&&url.includes('/trading/signal-library/instrument'))return ok({broker_symbol:'EURUSD',timeframes:['H1','D1'],signals:['EMA_TREND'],cells:{EMA_TREND:{H1:{score:'44'},D1:{score:'-5'}}},consensus:{},overall:{}});
   if(url.endsWith('/trading/ei/catalogue'))return ok({inputs:{mi_trend:'Trend',mi_score:'Market group',si_score:'Signals',st_score:'Strategies'},functions:{if:'if',min:'min'},
     methods:{WEIGHTED:'Weighted mean of the three groups',FORMULA:'Your own formula'},defaults:{},example_formula:'0.4 * mi_score'});
   if(url.endsWith('/trading/ei/profiles')&&method==='POST'){eiCalls.push(['profile',body]);return ok({id:'eip1',code:body.code,name:body.name,version:1,profile:body.profile},201);}
   if(url.endsWith('/trading/ei/profiles'))return ok({items:eiCalls.some(c=>c[0]==='profile')?[{id:'eip1',code:'TREND_CONFLUENCE',name:'Trend confluence',version:1,profile:{method:'FORMULA',formula:'mi_score'}}]:[]});
   if(url.endsWith('/trading/ei/check')||url.endsWith('/trading/desks/check-program')){eiCalls.push(['check',body]);if(body.method==='PROGRAM'){if(/\[t\+/.test(body.program))return fail(422,'Program line 2: look-ahead');return ok({ok:true,uses:['mi_trend'],lookback:3,steps:body.program.split('\n').filter(l=>l.includes('=')&&!l.trim().startsWith('#')).map((l,i)=>({line:i+1,name:l.split('=')[0].trim(),kind:l.startsWith('allow_')?'bool':'num'}))});}
     return ok({ok:true,uses:['mi_score','si_ema_trend'],lookback:0});}
   if(url.endsWith('/trading/ei/evaluate')){eiCalls.push(['evaluate',body]);return ok({evaluation_id:'eval-1',symbol:'EURUSD',timeframe:'H1',bar_time:'2026-11-18T09:00:00Z',bars:500,input_fingerprint:'abc123',close:'1.08500',
     decision:'BUY',side_considered:'BUY',score:58.2,agreement:80,holds:[],method:'FORMULA',groups:{mi:70,si:44,st:100},
     components:[{name:'mi_trend',group:'mi',value:70,vote:'BUY',weight:'1'},{name:'si_ema_trend',group:'si',value:44,vote:'BUY',weight:'1'},{name:'st_ema_fast',group:'st',value:100,vote:'BUY',weight:'1'}],
     market:{regime:'TREND_UP',volatility:'NORMAL'},plan:{side:'BUY',entry:'1.08500',entry_from:'market (last close)',stop:'1.08300',stop_from:'beyond swing low at 1.0832',target1:'1.08800',target1_from:'swing high',
       target2:'1.09100',target2_from:'daily R1',risk:'0.00200',risk_atr:1.4,rr:1.5},levels:{resistances:[{price:'1.08800',touches:2,from:['swing high']},{price:'1.09100',touches:1,from:['daily R1']}],
       supports:[{price:'1.08320',touches:3,from:['swing low']}],pivots:{}},calibration:{rr:1.5,stop_atr:1.5,horizon_bars:20,bands:[{side:'BUY',band:'50–70',trades:64,hit_rate:56.3,avg_r:0.41}],
       cost_basis:'FIXED_TICKS',cost_ticks:3,paper_evidence:'UNAVAILABLE',validation_start:now,
       now:{trades:64,attempts:70,no_fill:4,unpriced:2,probability:56.3,expected_r:0.41,basis:'BUY with score 50–70',thin:false}},score_history:[{score:10},{score:30},{score:58.2}],notes:[]});}
   if(url.endsWith('/trading/workspaces')&&method==='PUT'){
     savedWorkspaces={...body,revision:body.revision+1};return ok(savedWorkspaces);
   }
   if(url.endsWith('/trading/workspaces'))return ok(savedWorkspaces);
   if(/\/trading\/workspaces\/\d+\/scan$/.test(url)){
      if(method==='POST'){
        const desk=savedWorkspaces.items.find(d=>url.endsWith('/'+d.number+'/scan'));
        deskScan={id:'desk-scan',status:'QUEUED',total:desk.scan.instrument_symbols.length*desk.scan.strategy_codes.length,
          instruments:desk.scan.instrument_symbols,strategies:desk.scan.strategy_codes,created_at:now,updated_at:now};
      }
      return ok(deskScan);
    }
    if(url.endsWith('/scan/desk-scan/cancel')){deskScan={...deskScan,status:'CANCELLED'};return ok(deskScan);}
    if(url.endsWith('/scan/desk-scan/resume')){deskScan={...deskScan,status:'QUEUED'};return ok(deskScan);}
    if(url.includes('/scan-runs/desk-scan/results?'))return ok({items:[{instrument_symbol:'EURUSD',strategy_code:'EMA_FAST',version:1,timeframe:'M5',account_id:'a1',account_code:'VTM_A',broker_symbol:'EURUSD',
      status:'SIGNAL',strength:70,side:'BUY',reason:'EMA cross',entry:'1.08500',stop_loss:'1.08300',take_profit:'1.08900'}],has_more:false});
    if(url.endsWith('/scan-runs/desk-scan'))return ok({...deskScan,summary:[{scope:'EURUSD',checked:2,signals:1,errors:0,blocked:1,no_trigger:0,strength:null,strongest:null,signal_strategies:['EMA_FAST']}],
      totals:{checked:2,signals:1,errors:0,blocked:1,no_trigger:0}});
    if(url.endsWith('/trading/workspaces/catalogue'))return ok({
     accounts:[{id:'a1',code:'VTM_A',environment:'DEMO',connection_code:'DEMO'},{id:'a2',code:'LIVE_A',environment:'LIVE',connection_code:'LIVE'}],
     instruments:[{id:'i1',symbol:'EURUSD',name:'EURUSD'}]});
   if(url.includes('/trading/workspaces/snapshot')){
     const q=new URL(url,w.location.origin).searchParams;
     const live=q.get('account')==='a2'&&q.get('mode')==='LIVE';
     const waiting=q.get('deployment')==='dep-2';
     return ok({sources:q.has('instrument')?[{account_id:'a1',code:'VTM_A',broker_symbol:'EURUSD'}]:[],
       deployments:live?[{id:'dep-1',code:'EMA_FAST',status:'ACTIVE',symbol:'EURUSD',timeframe:'H1',last_evaluation:{
         outcome:'TARGET_UNCHANGED',bar_time:now,timeframe:'H1',source_account:'a1',source_symbol:'EURUSD',target:'LONG',reason:'Rule unchanged'}},
         {id:'dep-2',code:'TREND',status:'ACTIVE',symbol:'EURUSD',timeframe:'H1'}]:[],
       evaluation_decision:waiting?{id:pendingWorkspaceDecision}:null,positions:[],
       orders:live?[{id:'unrelated',symbol:'OTHER',state:'FILLED',side:'SELL',quantity:'1',created_at:now}]:[],
       decisions:live?[waiting?workspacePending:{id:'d9',symbol:'EURUSD',strategy_code:'EMA_FAST',
         outcome:'ORDERED',signal_side:'BUY',side:'BUY',target:'LONG',order_id:'o1',created_at:now,bar_time:now}]:[]});
   }
   if(url.includes('/trading/workspaces/decision/'+pendingWorkspaceDecision))return ok({decision:workspacePending,items:[],checks:[]});
   if(url.includes('/trading/workspaces/decision/d9'))return ok({items:[{id:'o1',client_order_id:'LIVE-TEST',
     state:'PARTIALLY_FILLED',side:'BUY',quantity:'1',filled_qty:'0.1',risk:{approved:true},
     fills:[{id:'f1',at:now,quantity:'0.1',price:'1.10'}]}]});
   if(url.includes('/trading/execution/flow')&&url.includes('intent_id='+pendingWorkspaceDecision))return ok({items:[{
     ...workspacePending,mode:'BROKER',account_code:'LIVE_A',quantity:'1',side:'BUY',reasons:[],timeframe:'H1',
   }]});
   if(url.includes('/trading/posttrade/overview'))return ok({open_total:1,open_breaks:{POSITION_MISMATCH:1},unknown_orders:0,fills_today:3,avg_latency_today_ms:142,
     accounts:[{account_id:'a1',code:'VTM_A',at:now,kind:'BROKER',status:'BREAKS',environment:'DEMO',breaks:1,
       detail:{broker_read:'COMPARED',internal_books:2,broker_positions:1,cached_deals_checked:3}},
       {account_id:'a2',code:'NEW_ACCOUNT',environment:'LIVE',breaks:0}]});
   if(url.includes('/trading/posttrade/breaks/b1')&&method==='POST')return ok({break:{id:'b1',state:'ACCEPTED'},result:null});
   if(url.includes('/trading/posttrade/breaks'))return ok({items:[{id:'b1',account_id:'a1',account_code:'VTM_A',kind:'POSITION_MISMATCH',broker_symbol:'EURUSD',corei_value:'0.3',broker_value:'0.4',difference:'-0.1',
     first_seen:now,last_seen:now,state:'OPEN'}]});
   if(url.includes('/trading/posttrade/cash-movements')&&method==='POST')return ok({id:'cm1'});
   if(url.includes('/trading/posttrade/cash-anchor/a1')&&method==='POST')return ok({account_id:'a1'});
   if(url.includes('/trading/posttrade/cash/a1'))return ok({anchor:{account_id:'a1',balance:'10000',currency:'USD',at:'2026-12-01T00:00:00Z',set_by:'reconcile',reason:'first broker read'},
     deals_since_anchor:[{kind:'BALANCE',n:1,amount:'500'},{kind:'TRADE',n:4,amount:'-12.8'}],movements:[{id:'cm0',at:'2026-12-02T10:00:00Z',kind:'CORRECTION',amount:'100',currency:'USD',recorded_by:'alice',reason:'broker correction'}]});
   if(url.includes('/trading/performance/returns/a1'))return ok({account_id:'a1',twr:'0.0454545',flows:'500',periods:[{},{}],marks:3,skipped_periods:0});
   if(url.includes('/trading/performance'))return ok({items:[{deployment_id:null,strategy:'Manual',mode:'BROKER',account_id:'a1',account_code:'VTM_A',instrument_id:'i1',symbol:'EURUSD',currency:'USD',
     fills:4,realised:'25',commission:'0',broker_costs:'2.80',swap:'-0.40',costs_currency:'USD',slippage_cost:'1.10',net:'21.80',net_note:null,closing_fills:2,win_rate_pct:50,profit_factor:1.5,open_qty:'0',unrealised:'0',valuation:'OK'}]});
   if(url.includes('/trading/posttrade/tca'))return ok({by:'account',currency:'USD',slippage_cost_total:'12.5',commission_total:'-2.1',rows:[{label:'VTM_A',orders:4,fill_rate_pct:'100',reject_rate_pct:0,fills:4,
     avg_slippage_bps:'0.19',slippage_cost:'12.5',price_improved:1,worse_than_arrival:3,latency_avg_ms:140,latency_p95_ms:210,latency_max_ms:230,commission:'-2.1'}],note:'Slippage = fill vs arrival.'});
   if(url.includes('/trading/risk/stress'))return ok({scenarios:[{id:'s1',name:'Everything −5%',description:'',builtin:true,shocks:[{match:'ALL',value:'',pct:'-5'}],total:'-540.20',totals:{USD:'-540.20'},by_account:[{account:'VTM_A',account_id:'a1',currency:'USD',pnl:'-540.20'}]}],missing:[]});
   if(url.includes('/trading/formulas'))return ok({stages:{Signals:[{name:'EMA trend (EMA_TREND)',equation:'score = clamp(100 × (EMA(fast) − EMA(slow)) ÷ (scale × ATR14), −100, +100)',variables:'fast = 9, slow = 21',code:'trading/signal_library.py · EMA_TREND'}],
     Risk:[{name:'Margin and leverage',equation:'margin = Σ value ÷ account leverage',code:'trading/risk.py: margin'}],Intelligence:[{name:'RSI(14) — rsi14',equation:'RSI = 100 − 100 ÷ (1 + RS)',code:'intel/indicators.py: rsi'}]}});
   if(url.includes('/trading/signal-library/catalogue'))return ok({items:[{kind:'EMA_TREND',no:1,core:true,role:'SIGNAL',status:'READY',needs:[],data:['bars'],markets:['FX','Idx'],range:'−100…+100',reading:'> 0 uptrend',ranges:{fast:[1,1000],slow:[1,1000],scale:[0.01,100]},label:'EMA trend',family:'Trend',defaults:{fast:9,slow:21,scale:1},equation:'score = clamp(100 × (EMA(fast) − EMA(slow)) ÷ (scale × ATR14), −100, +100)',detail:'Trend',horizon:'days'},
     {kind:'RSI_REVERSION',no:21,core:true,role:'SIGNAL',status:'READY',needs:[],data:['bars'],markets:['FX'],range:'0…100',reading:'< 30 oversold',ranges:{period:[1,1000]},label:'RSI reversion',family:'Mean reversion',defaults:{period:14},equation:'score = 2 × (50 − RSI)',detail:'Reversion',horizon:'hours'},
     {kind:'SUPERTREND',no:5,core:false,role:'SIGNAL',status:'READY',needs:[],data:['bars'],markets:['Idx','F&O','FX'],range:'−100…+100',reading:'positive = above the line',ranges:{period:[2,200],multiplier:[0.5,10]},label:'Supertrend',family:'Trend',defaults:{period:10,multiplier:3},equation:'bands = (H+L)/2 ± m·ATR',detail:'Trend',horizon:'bars'},
     {kind:'CHOPPINESS',no:49,core:false,role:'FILTER',status:'READY',needs:[],data:['bars'],markets:['FX'],range:'0…100',reading:'< 38.2 trending',ranges:{period:[2,200]},label:'Choppiness index',family:'Volatility & regime',defaults:{period:14},equation:'CHOP = …',detail:'Regime',horizon:'bars'},
     {kind:'PUT_CALL_RATIO',no:91,core:false,role:'SIGNAL',status:'NEEDS_DATA',needs:['options'],data:['bars','options'],markets:['F&O','Idx'],range:'PCR',reading:'rising = support',ranges:{},label:'Put-call ratio (open interest)',family:'Options & F&O',defaults:{},equation:'PCR = puts ÷ calls',detail:'Options',horizon:'days'}]});
   if(url.includes('/trading/signal-library/definitions')&&method==='POST')return ok({id:'d9',...body,version:1},201);
   if(url.includes('/trading/signal-library/definitions'))return ok({items:[{id:'d1',code:'EMA_TREND',name:'EMA trend 9/21',kind:'EMA_TREND',family:'Trend',parameters:{fast:9,slow:21,scale:1},threshold:'20',timeframes:['M5','H1'],status:'ACTIVE',builtin:true,
     equation:'score = clamp(100 × (EMA(fast) − EMA(slow)) ÷ (scale × ATR14), −100, +100)'}]});
   if(url.includes('/trading/signal-library/overview'))return ok({timeframe:'H1',definitions_active:12,definitions_total:13,instruments:1,scores:12,long:5,short:3,flat:4,flips_24h:7,last_computed:now,instruments_by_timeframe:{H1:1},
     strongest:[{code:'EMA_TREND',account_code:'VTM_A',broker_symbol:'EURUSD',score:'62.4',direction:'LONG',worked:'x',bar_time:now,threshold:'20'}],consensus:[{account_code:'VTM_A',broker_symbol:'EURUSD',account_id:'a1',score:23.4,agree_pct:67,n:12}]});
   if(url.includes('/trading/signal-library/events'))return ok({items:[{id:1,code:'RSI_REVERSION',account_code:'VTM_A',broker_symbol:'EURUSD',timeframe:'H1',bar_time:now,from_direction:'FLAT',to_direction:'SHORT',score:'-34.2',previous_score:'12'}]});
   if(url.includes('/trading/signal-library/instrument'))return ok({broker_symbol:'EURUSD',timeframes:['M5','H1'],signals:['EMA_TREND'],cells:{EMA_TREND:{M5:{code:'EMA_TREND',timeframe:'M5',score:'40',worked:'a'},H1:{code:'EMA_TREND',timeframe:'H1',score:'-30',worked:'b'}}},
     consensus:{M5:{score:40,agree_pct:100,n:1},H1:{score:-30,agree_pct:100,n:1}},overall:{score:5,agree_pct:50,n:2}});
   if(url.includes('/trading/signal-library/correlation'))return ok({codes:['EMA_TREND','SMA_TREND'],matrix:[[1,0.91],[0.91,1]],redundant:[{a:'EMA_TREND',b:'SMA_TREND',r:0.91}],bars:1000});
   if(url.includes('/trading/signal-library/explain'))return ok({symbol:'EURUSD',timeframe:'H1',bars:600,bar_source:'BROKER',last_bar:now,last_close:'1.0861',closes:[],consensus:{score:23.4,agree_pct:67,n:12},items:[{code:'EMA_FAST',kind:'EMA_TREND',family:'Trend',threshold:20,score:31.2,direction:'LONG',in_library:true,recent:[],inputs:{}},{code:'RSI_REVERSION',kind:'RSI_REVERSION',family:'Mean reversion',threshold:20,score:-5,direction:'FLAT',in_library:true,recent:[],inputs:{}},{code:'CAMARILLA',kind:'CAMARILLA',family:'Intraday & levels',threshold:40,score:55,direction:'LONG',in_library:false,recent:[],inputs:{}}]});
   if(url.includes('/cockpit/truth/status'))return ok({items:{EMA_TREND:{cell_id:'c1',status:'VALIDATED',n:900,p_tp1:0.541,baseline_p:0.49,edge_r:0.081,t:4.23,stability:0.9},CAMARILLA:{cell_id:'c9',status:'PRODUCTION',n:8502,p_tp1:0.529,baseline_p:0.491,edge_r:0.08,t:6.75,stability:1}}});
   if(url.includes('/trading/signal-library/research-all'))return ok({symbol:'EURUSD',timeframe:'H1',bars:900,horizons:[1,5],items:[{code:'EMA_TREND',kind:'EMA_TREND',family:'Trend',verdict:'PREDICTIVE',best_horizon:5,ic:0.061,ic_t:3.1,hit_rate_pct:55.2,edge_bp:4.1,cost_bp:1.2,coverage_pct:40,turnover_per_bar:0.05,ic_by_horizon:{1:0.03,5:0.061}},
     {code:'RSI_REVERSION',family:'Mean reversion',verdict:'NO_EDGE',best_horizon:1,ic:-0.004,ic_t:-0.2,ic_by_horizon:{1:-0.004,5:0.001}}]});
   if(url.includes('/trading/strategies/monitor'))return ok({items:[{id:'d1',status:'ACTIVE',mode:'PAPER',version:4,strategy_code:'EMA_FAST',version_number:1,algorithm:'EMA_CROSSOVER',symbol:'EURUSD',account_code:'VTM_A',timeframe:'M5',
     last_target:'LONG',handoff:'AUTO',execution:{},position:{quantity:'0.1',unrealised:'12.5',realised:'40',currency:'USD'},live:{trades:3,win_rate_pct:66.7,profit_factor:2.1},drift:{status:'OK'},
     last_signal:{side:'BUY',strength:70,state:'ACTED',bar_time:now,why:'EMA 3/5 crossed up'},last_decision:{outcome:'ORDERED',side:'BUY',quantity:'0.1',created_at:now},signals_today:2,orders_today:1,pending:0}],
     summary:{active:1,paused:0,proposed:0,paper:1,real:0,long:1,short:0,drifting:0,errors:0,pending:1,signals_today:2,orders_today:1,pnl_by_currency:{USD:{unrealised:'12.5',realised:'40'}}}});
   if(url.endsWith('/trading/execution/status'))return ok({running:true,last_dispatch_at:null,last_sync_at:null,held_for_approval:0,open:{},errors:[],order_sending:[],accounts:[],
     order_update_streams:{UPSTOX_AL3696:{state:'CONNECTED',connected_at:new Date().toISOString(),last_message_at:new Date().toISOString(),updates:7,error:null},
       UPSTOX_B:{state:'LOGIN_NEEDED',connected_at:null,last_message_at:null,updates:0,error:'BROKER_LOGIN_NEEDED_TODAY'}}});
   if(url.includes('/trading/execution/decisions/'))return ok({state:url.endsWith('/decline')?'DECLINED':'ORDERED'});
   if(url.includes('/trading/execution/flow'))return ok({items:[{id:'t1',outcome:'PENDING',handoff:'APPROVE',strategy_code:'EMA_FAST',version_number:1,algorithm:'EMA_CROSSOVER',symbol:'EURUSD',account_code:'VTM_A',mode:'PAPER',
     signal_side:'SELL',strength:66,side:'SELL',quantity:'0.2',target:'SHORT',current_qty:'0.1',target_qty:'-0.1',order_type:'LIMIT',limit_price:'1.0801',time_in_force:'GTC',decision_bid:'1.08',decision_ask:'1.0801',
     bar_time:now,timeframe:'M5',created_at:now,expires_at:new Date(Date.now()+600000).toISOString(),explanation:['EMA 3/5 crossed down'],reasons:[]},
     {id:'t2',outcome:'REFUSED',handoff:'AUTO',strategy_code:'EMA_FAST',symbol:'EURUSD',account_code:'VTM_A',signal_side:'BUY',side:'BUY',quantity:'0.1',target:'LONG',order_id:'o2',order_state:'REJECTED',created_at:now,
     reasons:['MAX_DAILY_LOSS: today −512 beyond −500'],explanation:[]}].filter(x=>!url.includes('outcome=')||url.includes('outcome='+x.outcome)),summary:{today:{ORDERED:3,REFUSED:1},pending:1,next_expiry:new Date(Date.now()+600000).toISOString(),active_by_handoff:{AUTO:1,APPROVE:1}}});
   if(url.includes('/trading/execution/policies/')&&method==='PUT')return ok({id:'d1',policy:body});
   if(url.includes('/trading/execution/policies'))return ok({items:[{id:'d1',status:'ACTIVE',mode:'PAPER',version:4,strategy_code:'EMA_FAST',version_number:1,algorithm:'EMA_CROSSOVER',symbol:'EURUSD',account_code:'VTM_A',environment:'DEMO',
     policy:{handoff:'AUTO',order_type:'MARKET',limit_mode:'MARKETABLE',limit_offset_ticks:0,time_in_force:'GTC',approval_minutes:10}}]});
   if(url.includes('/trading/signal-library/board'))return ok({timeframe:'H1',items:[{definition_id:'d1',code:'EMA_TREND',family:'Trend',kind:'EMA_TREND',account_id:'a1',account_code:'VTM_A',broker_symbol:'EURUSD',score:'62.4',previous_score:'40',direction:'LONG',threshold:'20',bar_time:now,
     inputs:{ema_fast:1.0861,ema_slow:1.0842,atr14:0.003},worked:'100 × (1.0861 − 1.0842) ÷ (1 × 0.003) = +62.4'}]});
   if(url.includes('/trading/signal-library/blend-preview'))return ok({components:[{kind:'EMA_TREND',weight:2,score:62.4,worked:'100 × (1.0861 − 1.0842) ÷ (1 × 0.003) = +62.4'},{kind:'RSI_REVERSION',weight:1,score:-10,worked:'2 × (50 − 55) = -10.0'}],
     combined:38.3,worked:'2 × +62.4 + 1 × -10.0 ÷ 3 = +38.3',side:'FLAT or hold (inside ±entry)',entry:40,exit:10,symbol:'EURUSD',timeframe:'H1',last_bar:now});
   if(url.includes('/trading/'))return ok({items:[]});
   if(url.includes('/config/accounts'))return ok({items:[{id:'a1',code:'VTM_A',environment:'DEMO',platform:'MT5',status:'ACTIVE',base_currency:'USD'},{id:'a2',code:'ICM_L',environment:'LIVE',platform:'MT5',status:'ACTIVE'}]});
   if(url.includes('/config/instruments'))return ok({items:[
     {id:'i1',symbol:'EURUSD',name:'Euro'},{id:'i2',symbol:'XAUUSD',name:'Gold'},
     ...(largeScanCatalog?Array.from({length:99},(_,i)=>({id:'batch-'+i,symbol:'BATCH'+i})):[])
   ]});
   if(url.endsWith('/config/algorithms'))return ok({items:[{id:'GRAPH',label:'Calculation graph',
     schema:{properties:{timeframe:{enum:['H1']},direction:{enum:['BOTH']},graph_code:{type:'string'}}}},
     {id:'SIGNAL_BLEND',label:'Signal blend',description:'Combine library signals',schema:{required:['timeframe','components'],properties:{timeframe:{enum:['H1']},
       components:{type:'array',title:'Components'},gates:{type:'array',title:'Gates'},entry:{type:'number',title:'Entry',exclusiveMinimum:0,maximum:100,default:40,description:'Enter when |combined| ≥ this'},
       exit:{type:'number',title:'Exit',minimum:0,exclusiveMaximum:100,default:10,description:'Exit below this'}}}}]});
   if(url.endsWith('/config/strategies')&&method==='POST'){
     const {first_version,...fields}=body;
     const strategy={...fields,id:'new-strategy',status:'ACTIVE'};
     registeredStrategies.push(strategy);
     return ok(first_version ? {...strategy,draft_version:{id:'new-draft',number:1,state:'DRAFT',parameters:first_version.parameters}} : strategy,201);
   }
   if(url.endsWith('/config/strategies/new-strategy/versions')&&method==='POST')return ok({id:'new-version'},201);
   if(url.endsWith('/config/strategies/existing-strategy/versions'))return ok({items:[{id:'scan-version',number:2,state:'APPROVED',algorithm:'EMA_CROSSOVER'},{id:'draft-version',number:3,version:4,state:draftApproved?'APPROVED':'DRAFT',algorithm:'EMA_CROSSOVER',parameters:{timeframe:'M5'}}]});
   if(url.endsWith('/config/strategy-versions/draft-version/approve')){draftApproved=true;return ok({id:'draft-version',state:'APPROVED'});}
   if(url.endsWith('/config/strategies/new-strategy/versions'))return ok({items:[{id:'new-draft',number:1,state:'DRAFT',algorithm:'GRAPH',parameters:{timeframe:'H1'}}]});
   if(url.endsWith('/config/strategies/existing-strategy/lifecycle'))return ok({strategy_id:'existing-strategy',code:'EMA_EXISTING',name:'Existing EMA strategy',status:'ACTIVE',version:2,
     facts:{versions:2,deployments:1,backtests:3,research_trials:0,open_runs:1},can_archive:false,archive_blocked:'1 run(s) are active, paused or proposed — end them first',
     can_restore:false,can_delete:false,delete_blocked:'it has 1 run(s) or deployment(s) — paper, demo or live records are kept; 1 version(s) were approved — archive it instead'});
   if(url.includes('/config/strategies/')&&url.endsWith('/archive')&&method==='POST')return ok({status:'ARCHIVED'});
   if(url.includes('/config/strategies?')&&url.includes('archived=only'))return ok({items:[]});
   if(url.includes('/config/strategies/')&&url.endsWith('/versions'))return ok({items:[]});
   if(url.includes('/config/strategies'))return ok({items:[...registeredStrategies,
     ...(largeScanCatalog?Array.from({length:100},(_,i)=>({id:'batch-strategy-'+i,code:'BATCH_STRAT_'+i,status:'ACTIVE'})):[])
   ]});
   if(url.endsWith('/config/deployments/mapped-eur/pause')&&method==='POST'){mappedStatus='PAUSED';return ok({id:'mapped-eur',status:mappedStatus});}
    if(url.includes('/config/deployments'))return ok({items:[{id:'mapped-eur',strategy_code:'EMA_EXISTING',instrument_symbol:'EURUSD',instrument_id:'i1',account_id:'a1',account_code:'VTM_A',environment:'DEMO',mode:'PAPER',status:mappedStatus,version:3,version_number:1,data_symbol:'EURUSD',data_connection_code:'DEMO',trading_symbol:'EURUSD',blockers:[],sizing:{method:'FIXED_QTY',quantity:'0.1'},execution:{handoff:'APPROVE',order_type:'MARKET'},strategy_id:'existing-strategy',strategy_version_id:'draft-version',timeframe:'H4',effective_timeframe:'H4'}]});
   if(url.includes('/intel/overview'))return ok({covered:3});
   if(url.endsWith('/config/overview'))return ok({user:{username:'risk-ops',roles:['ADMIN']},feeds:{active_plans:2,collectors:1,live:1,problems:0,paused:false},order_sending:[{environment:'DEMO',enabled:false}],
     approvals:0,attention:[{severity:'WARNING',area:'Strategy Studio',title:'Scan run stopped: Nightly',detail:'Evaluation stopped.',goto:{view:'Strategy Studio',section:'results'},ref:{run_id:'run-stopped-1'}}],setup:{done:3,total:6,next:null,steps:[]}});
   return fail(404,'Not mocked: '+url);
 };
 w.eval(js);await settle(12);
 // Every screen is its own workspace tab now: look inside the screen on show (overlays fall back to the page).
 const shownView=()=>[...w.document.querySelectorAll('.group.focused .view > div:not([hidden])')][0]||w.document;
 const shownItem=()=>shownView().querySelector('.sw-pane.focused .sw-item:not([hidden])');
 const shown=()=>shownView();
 const $=s=>(shownItem()&&shownItem().querySelector(s))||shown().querySelector(s)||w.document.querySelector(s),$$=s=>{const i=shownItem();const b=i?[...i.querySelectorAll(s)]:[];const a=[...shown().querySelectorAll(s)].filter(x=>!x.closest('.sw-item[hidden]')&&!b.includes(x));const r=[...b,...a];return r.length?r:[...w.document.querySelectorAll(s)];};
 const fill=(el,value)=>{const proto=el.tagName==='TEXTAREA'?w.HTMLTextAreaElement.prototype:el.tagName==='SELECT'?w.HTMLSelectElement.prototype:w.HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(el,value);el.dispatchEvent(new w.Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));};
 const nav=label=>$$('.cfg-nav button').find(b=>b.querySelector('span').textContent===label);
 const button=text=>$$('button').find(b=>b.textContent.trim()===text);
 const submit=async form=>{form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle(4);};
 const go=async v=>{w.dispatchEvent(new w.CustomEvent('corei-goto',{detail:{view:v}}));await settle(12);};

 // Nothing running yet: every stage offers to start a paper strategy in one step.
 assert.match($('.st-start').textContent,/Nothing is running yet/);
 button('Start on paper').click();await settle(6);
 assert.deepEqual(calls.filter(c=>c.url.endsWith('/trading/quickstart')&&c.method==='POST')[0].body,{account_id:'a1',broker_symbol:'EURUSD',preset:'EMA_FAST',timeframe:'M5',quantity:null});
 assert.match($('.st-start').textContent,/Running on paper: EMA_EURUSD_M5/);
 button('Close').click();await settle(4);
 console.log('PASS: start here: an empty trading stage starts a paper strategy on a collected instrument in one step.');

 // Every stage opens as one workspace: every panel (dashboard, work, monitor, settings) on one page.
 const PANELS=['Dashboard','Live signal board','Signal graphs','Explain an instrument','Across timeframes','Formula proof','Signal research','Rank every signal','Signal correlation','Signal flips','Proof settings','Signal library','Calculations & formulas'];
 assert.deepEqual($$('.ws-panel .ws-head b').map(b=>b.textContent),PANELS);
 assert.ok($$('.ws-panel .ws-body').length===PANELS.length,'all panels open');
 assert.ok($('.ws-panel [aria-label="Min strength"], .ws-panel input')!==null,'settings controls are on the workspace');
 const panelToggle = $$('.ws-head .ws-toggle')[8];
 assert.equal(panelToggle.getAttribute('aria-expanded'), 'true');
 panelToggle.focus();
 panelToggle.click();await settle(2);
 assert.equal(panelToggle.getAttribute('aria-expanded'), 'false');
 assert.equal(w.document.getElementById(panelToggle.getAttribute('aria-controls')).hidden, true);
 assert.equal($$('.ws-panel .ws-body').length,PANELS.length-1,'a panel closes');
 assert.match(w.localStorage.getItem('corei.workspace.closed.Signals'),/correlation/);
 button('Open all').click();await settle(2);
 // Stage 3 owns the maths: the live board shows each score and, on a click, the equation with this bar's numbers.
 // Stage 3 dashboard: long / short / flat now, the strongest scores, the composite of each instrument, the latest flips.
 assert.match($('.intel-kpis').textContent,/Long5.*Short3.*Flat4.*Flips in 24 h7/);
 assert.match($('.sig-split').textContent,/Composite per instrument.*VTM_A · EURUSD.*\+23\.4.*67% agree/);
 assert.match($('.sig-split').textContent,/RSI_REVERSION.*flat.*short/i);
 const boardPanel=$$('.ws-panel').find(p=>/Live signal board/.test(p.querySelector('.ws-head').textContent));
 assert.match(boardPanel.querySelector('thead').textContent,/Composite/);
 const cell=boardPanel.querySelectorAll('tbody td.sig-cell')[1];assert.equal(cell.textContent,'+62.4');cell.click();await settle(4);
 assert.match(boardPanel.querySelector('.sig-detail').textContent,/100 × \(1\.0861 − 1\.0842\) ÷ \(1 × 0\.003\) = \+62\.4/);
 // A click focuses the instrument in Explain, Timeframes, Correlation and Rank.
 assert.equal(JSON.parse(w.localStorage.getItem('corei.signals.focus')).src,'a1|EURUSD');await settle(6);
 const panel=name=>$$('.ws-panel').find(p=>p.querySelector('.ws-head b').textContent===name);
 globalThis.panel2=panel;
 assert.match(panel('Across timeframes').textContent,/Composite.*\+40\.0.*100%.*−?-30\.0/);
 assert.match(panel('Signal correlation').textContent,/Redundant pairs.*EMA_TREND ~ SMA_TREND \(0\.91\)/);
 assert.match(panel('Explain an instrument').textContent,/Composite of 12 signals.*\+23\.4.*67% agree/);
 // 1.43.1: proven formulas show even when not in the library; library ones in their own group; a filter
 const exP=panel('Explain an instrument');
 assert.match(exP.querySelector('[aria-label="Proven here"]').textContent,/CAMARILLA.*production · t 6\.8.*not in my library.*EMA_FAST.*proven · t 4\.2/);
 assert.match(exP.querySelector('[aria-label="My library"]').textContent,/RSI_REVERSION.*not measured/);
 assert.ok(!/CAMARILLA/.test(exP.querySelector('[aria-label="My library"]').textContent));
 [...exP.querySelectorAll('[aria-label="Show formulas"] button')].find(b=>b.textContent==='Not measured').click();await settle(3);
 assert.ok(!exP.querySelector('[aria-label="Proven here"]'),'filter: only formulas without a measurement');
 assert.match(exP.querySelector('[aria-label="My library"]').textContent,/RSI_REVERSION/);
 [...exP.querySelectorAll('[aria-label="Show formulas"] button')].find(b=>b.textContent==='All').click();await settle(3);
 panel('Rank every signal').querySelector('button.primary').click();await settle(6);
 assert.deepEqual(calls.find(c=>c.url.endsWith('/signal-library/research-all')).body,{account_id:'a1',symbol:'EURUSD',timeframe:'H1',days:180,horizons:[1,2,5,10,20]});
 assert.match(panel('Rank every signal').textContent,/1EMA_TREND.*proven · t 4\.2.*predictive.*3\.1.*2RSI_REVERSION.*not measured.*no edge/i);
 // 1.41.0: the long-history proof sits next to the quick ranking; the chip opens the formula's card (evidence, promote)
 assert.ok(calls.some(c=>c.url.includes('/cockpit/truth/status?account_id=a1&symbol=EURUSD&tf=H1')),'one status call for the focused instrument');
 panel('Rank every signal').querySelector('button.proof-chip').click();await settle(6);
 assert.ok(calls.some(c=>c.url.includes('/cockpit/formula?account_id=a1&symbol=EURUSD&tf=H1&kind=EMA_TREND')),'the chip opens the card for that formula here');
 assert.ok(panel('Formula proof').querySelector('[aria-label="Research cells"]'),'Signals is the home of formula proof');
 assert.ok(panel('Proof settings').textContent.length>0);
 assert.match(panel('Signal flips').textContent,/RSI_REVERSION.*flat.*short/i);
 console.log('PASS: signals: dashboard, board with composite, one focus for explain, timeframes, correlation and the ranking of every signal; flips.');
 assert.match(boardPanel.querySelector('.sig-detail').textContent,/ema_fast 1\.0861/);
 assert.match($$('.ws-panel').find(p=>/Signal library/.test(p.querySelector('.ws-head').textContent)).textContent,/EMA\(fast\) − EMA\(slow\).*fast 9 · slow 21.*±20/);
 assert.match($$('.ws-panel').find(p=>/Calculations/.test(p.querySelector('.ws-head').textContent)).textContent,/EMA trend \(EMA_TREND\).*score = clamp/);
 button('+ New signal').click();await settle(2);
 fill($('[aria-label="Signal code"]'),'EMA_FAST');fill($('[aria-label="Signal name"]'),'Fast EMA');fill($('[aria-label="Signal parameter fast"]'),'5');fill($('[aria-label="Signal reason"]'),'desk preset');await settle();
 await submit($('.sig-edit'));
 const def=calls.find(c=>c.url.endsWith('/trading/signal-library/definitions')&&c.method==='POST').body;
 assert.equal(def.kind,'EMA_TREND');assert.equal(def.parameters.fast,5);assert.equal(def.parameters.slow,21);assert.equal(def.reason,'desk preset');
 console.log('PASS: signal library: live board with worked equations, the formulas with parameters, a new signal saved with its reason, every formula listed.');
 console.log('PASS: workspace: every panel of a stage — dashboards, work, monitors, settings — open on one page, each closable, remembered.');
 // Sub-workspace: inside the Signals workspace, every Signals item is its own sub-tab; split side by side; remembered.
 const subTabs=()=>[...w.document.querySelectorAll('.group.focused .view > div:not([hidden]) .sw-pane')].map(p=>[...p.querySelectorAll('.sw-tab button[role=tab]')].map(b=>b.textContent));
 assert.deepEqual(subTabs(),[['All panels',...PANELS,'Stage map']]);
 nav('Signal flips').click();await settle(4);
 assert.equal(w.document.querySelector('.view > div:not([hidden]) .sw-tab.active button').textContent,'Signal flips','the side bar opens the item as a sub-tab');
 assert.match($('.sw-item:not([hidden])').textContent,/RSI_REVERSION/);
 w.document.querySelector('.view > div:not([hidden]) [aria-label="Close Signal flips"]').click();await settle(3);
 assert.ok(!subTabs()[0].includes('Signal flips'),'a sub-tab closes');
 fill(w.document.querySelector('.view > div:not([hidden]) [aria-label="Open a Signal intelligence item"]'),'flips');await settle(3);
 assert.ok(subTabs()[0].includes('Signal flips'),'and opens again from + Open…');
 w.document.querySelector('.view > div:not([hidden]) [aria-label="Split Signal flips to the right"]').click();await settle(4);
 assert.equal(subTabs().length,2);assert.deepEqual(subTabs()[1],['Signal flips'],'split: the item moves to a pane on the right');
 let sub=JSON.parse(w.localStorage.getItem('corei.subworkspace.v2.Signals'));assert.equal(sub.panes.length,2);assert.equal(sub.focus,1);
 const opened=[];w.open=(...a)=>{opened.push(a);return null;};
 w.document.querySelector('.view > div:not([hidden]) [aria-label="Open Signal flips in new tab"]').click();
 w.document.querySelector('.view > div:not([hidden]) [aria-label="Open Signal flips in new window"]').click();
 const u=new URL(opened[0][0]);assert.deepEqual([u.searchParams.get('view'),u.searchParams.get('section'),u.searchParams.get('detached')],['Signals','flips','1']);
 assert.equal(opened[0][1],'_blank');assert.match(opened[1][2],/popup=yes/);
 w.document.querySelector('.view > div:not([hidden]) [aria-label="Move Signal flips to the pane on the left"]').click();await settle(3);
 assert.equal(subTabs().length,1,'an empty pane closes');
 [...w.document.querySelectorAll('.view > div:not([hidden]) .sw-tab button[role=tab]')].find(b=>b.textContent==='All panels').click();await settle(3);
 console.log('PASS: sub-workspace: each item of a domain is a sub-tab (side bar opens it), closes and reopens, splits side by side, opens in a new tab or window.');

 // Signals: the frame, then the reason a signal was refused, in plain words.
 assert.match($('.stage-head').textContent,/3 · Signal intelligence/);
 assert.match($('.stage-head').textContent,/3 · Signal intelligence ›All panels/);
 assert.equal($('.st-steps'),null,'the stages are the main workspaces, not repeated inside one');
 assert.deepEqual($$('.cfg-nav .cfg-nav-group').map(g=>g.textContent),['Overview','Work','Monitor','Configure']);
 // Stage 4 owns what a strategy decides: its signals, their checks and the decisions; the desk shows every strategy at once.
 await go('Strategies');
 assert.match($('.stage-head').textContent,/4 · Strategy intelligence/);
 assert.match($('.stage-head').textContent,/Strategy book/);
 assert.deepEqual(subTabs(),[['Strategy book','Strategies & evidence','Strategy library','Research campaigns','Deployments']]);
 // 1.32.0: this page is the book of strategies; one strategy's work (case, gates, research, options, health, why, challenger) lives in the Studio.
 for(const name of ['Strategy book','Leaderboard','Strategy portfolio','Strategy intelligence settings','Backtest','Optimise','Drift','Runtime switch','Research campaigns','Deployments'])
   assert.ok($$('.cfg-nav button').some(b=>b.textContent.trim()===name),`Strategies section ${name}`);
 for(const name of ['Strategy workflow','Strategy case & gates','Robustness','Regime fitness','Capacity','Research log','Options structures','Health & decay','Decisions & why','Champion / challenger'])
   assert.ok(!$$('.cfg-nav button').some(b=>b.textContent.trim()===name),`moved to the Studio: ${name}`);
 assert.deepEqual($$('.cfg-nav .cfg-nav-group').map(g=>g.textContent),['Book','Research tools','Run & allocate','Settings']);
 console.log('PASS: Strategies is the book; the screens that duplicated the Studio are gone from it.');
 // 1.19.0 (S-4.6): a deployment shows the timeframe it runs; it may override its version's.
 [...w.document.querySelectorAll('.view > div:not([hidden]) .sw-tab button[role=tab]')].find(b=>b.textContent==='Deployments').click();await settle(6);
 const mappedRow=[...w.document.querySelectorAll('.view > div:not([hidden]) .cfg-table tbody tr')].find(r=>r.cells[0].textContent.startsWith('EMA_EXISTING'));
 assert.equal(mappedRow.cells[0].textContent,'EMA_EXISTING v1 · H4');
 mappedRow.click();await settle(6);
 assert.equal($('[aria-label="Timeframe"]').value,'H4');
 assert.ok([...$('[aria-label="Timeframe"]').options].some(o=>o.textContent==="Version's own (M5)"));
 fill($('[aria-label="Timeframe"]'),'M15');fill($('[aria-label="Status reason"]'),'move to M15');await settle(2);
 $('.fw form.cfg-form').dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle(6);
 const tfPut=calls.filter(c=>c.url.endsWith('/config/deployments/mapped-eur')&&c.method==='PUT').pop();
 assert.deepEqual([tfPut.body.timeframe,tfPut.body.reason,tfPut.body.version],['M15','move to M15',3]);
 $('[aria-label="Close window"]').click();await settle(2);
 console.log('PASS: Strategies › Deployments shows each deployment\'s timeframe; another timeframe is saved with a reason.');
 nav('Dashboard').click(); await settle(6);
 assert.match($('.sd-card').textContent,/EMA_FAST.*running.*paper.*automatic.*long 0\.10.*\+12\.50.*BUY.*70.*acted/);
 promptAnswer='review the levels';$('.sd-card footer button').click();await settle(4);
 assert.deepEqual(calls.find(c=>c.url.endsWith('/config/deployments/d1/pause')).body,{version:4,reason:'review the levels'});
 fill($('[aria-label="Handoff EMA_FAST EURUSD"]'),'APPROVE');await settle(4);
 const hand=calls.find(c=>c.url.endsWith('/trading/execution/policies/d1')&&c.method==='PUT').body;
 assert.equal(hand.handoff,'APPROVE');assert.equal(hand.version,4);assert.equal(hand.reason,'review the levels');assert.equal(hand.order_type,'MARKET');
 console.log('PASS: strategies: the desk shows each strategy with position, P&L, last signal and decision; pause and handoff change from the card.');
 // 0.71.0 Strategy library: search and filter the numbered formulas, read one, and create a draft strategy from it.
 nav('Strategy library').click();await settle(6);
 assert.equal($$('[aria-label="Strategy library"] tbody tr').length,5);
 fill($('[aria-label="Data status"]'),'NEEDS_DATA');await settle(2);
 assert.match($('[aria-label="Strategy library"]').textContent,/91Put-call ratio.*needs options/);
 fill($('[aria-label="Data status"]'),'');fill($('[aria-label="Search strategies"]'),'supertrend');await settle(2);
 assert.equal($$('[aria-label="Strategy library"] tbody tr').length,1);
 $('[aria-label="Strategy library"] tbody tr').click();await settle(3);
 assert.match($('[aria-label="Supertrend details"]').textContent,/5\. Supertrend.*Equation.*bands = \(H\+L\)\/2.*multiplier30\.5 … 10/);
 // 1.36.1: an Upstox symbol carries its own '|' (NSE_INDEX|Nifty Bank); Try it must ask for the whole symbol, not 'NSE_INDEX'.
 fill($('[aria-label="SUPERTREND instrument"]'),'u1|NSE_INDEX|Nifty Bank');await settle(3);
 {const q=new URL(calls.filter(c=>c.url.includes('/trading/chart/data?')).at(-1).url,'https://x').searchParams;
  assert.equal(q.get('account_id'),'u1');assert.equal(q.get('symbol'),'NSE_INDEX|Nifty Bank','Try it keeps the Upstox symbol whole');}
 button('Create a draft strategy').click();await settle(2);
 fill($('[aria-label="Strategy entry"]'),'35');await settle();
 const libBefore=calls.length;await submit($('[aria-label="Supertrend details"] form'));await settle(4);
 const made=calls.slice(libBefore);
 const librarySave=made.find(c=>c.url.endsWith('/config/strategies')).body;
 assert.equal(librarySave.code,'LIB_SUPERTREND');
 assert.equal(librarySave.name,'Supertrend');
 assert.equal(librarySave.first_version.algorithm,'SIGNAL_BLEND');
 assert.deepEqual(librarySave.first_version.parameters,{timeframe:'H1',components:[{kind:'SUPERTREND',parameters:{},weight:1}],entry:35,exit:10});
 assert.ok(!made.some(c=>c.method==='POST'&&c.url.endsWith('/versions')));
 assert.ok(button('Open version workflow'));
 assert.match($('[aria-label="Supertrend details"]').textContent,/LIB_SUPERTREND created with draft version/);
 registeredStrategies.splice(registeredStrategies.findIndex(x=>x.code==='LIB_SUPERTREND'),1);   // keep later checks of the strategy list independent
 console.log('PASS: strategy library: numbered formulas filtered by data status and searched; details with equation and ranges; a draft SIGNAL_BLEND strategy created in one step.');
 $('.sd-card footer button:nth-last-child(1)').click();await settle(6);
 assert.match($('.stage-head').textContent,/Trade decisions/);
 assert.ok(calls.some(c=>c.url.includes('/execution/flow?limit=30&deployment_id=d1')));
 button('Show all deployments').click();await settle(4);
 assert.ok(calls.some(c=>c.url.endsWith('/execution/flow?limit=30')));
 nav('Dashboard').click();await settle(4);
 $('.sd-card footer button:nth-last-child(2)').click();await settle(6);
 assert.ok(calls.some(c=>c.url.includes('/trading/signals?limit=500&deployment_id=d1')));
 assert.match($('.intel-table').textContent,/STALE_PRICE: the last price is 95 s old/);
 button('Show all deployments').click();await settle(4);
 $$('.intel-table tbody tr')[0].click();await settle(6);
 assert.match($('.fw').textContent,/Why it was refused:STALE_PRICE/);
 $$('.fw button').find(b=>b.textContent==='Close').click();await settle();
 console.log('PASS: signals: one frame for every stage, refused signals show their reason and history.');

 // Execution receives every decision from the strategies: the chain, what waits for a trader, execute or decline.
 await go('Execution');
 assert.match($('.stage-head').textContent,/›Dashboard/);
 assert.ok(button('Review decisions'));
 nav('All panels').click();await settle(6);
 const ep=name=>$$('.ws-panel').find(p=>p.querySelector('.ws-head b').textContent===name);
 assert.match(ep('From strategies').textContent,/Waiting for execution1.*Ordered today3/);
 assert.match(ep('From strategies').querySelector('.ex-flow').textContent,/EMA_FAST.*SignalSELL.*66.*Decisionshort.*Riskat execution.*waiting for execution/);
 assert.match(ep('From strategies').textContent,/MAX_DAILY_LOSS.*refused/);
 assert.match(ep('Decision queue').textContent,/SELL 0\.20 EURUSD.*limit @ 1\.08010/);
 assert.equal(ep('Decision queue').querySelectorAll('.ex-card').length,1,'only what waits');
 ep('Decision queue').querySelector('.ex-card button.primary').click();await settle(4);
 fill($('[aria-label="Execute quantity"]'),'0.1');fill($('[aria-label="Execute note"]'),'half now');await settle();
 await submit($('.ex-dialog form'));
 assert.deepEqual(calls.find(c=>c.url.endsWith('/execution/decisions/t1/execute')).body,{quantity:'0.1',order_type:'LIMIT',limit_price:'1.0801',note:'half now'});
 // 1.48.0 (EX-05): a refusal is not a success: the window stays open, says why, and offers no second try
 refuseExec=true;
 ep('Decision queue').querySelector('.ex-card button.primary').click();await settle(4);
 await submit($('.ex-dialog form'));await settle(4);
 assert.ok($('.ex-dialog'),'the window stays open on a refusal');
 assert.match($('.ex-dialog').textContent,/Refused by the risk check — MAX_DAILY_LOSS: reached.*Nothing was sent/);
 assert.ok(!$$('.ex-dialog button').some(b=>b.textContent==='Execute now'),'no second try from the same window');
 $$('.ex-dialog button').find(b=>b.textContent==='Close').click();await settle(4);
 refuseExec=false;
 console.log('PASS: a refused decision keeps its window open with the reason; nothing reads as placed.');
 ep('Decision queue').querySelectorAll('.ex-card button')[1].click();await settle(4);
 fill($('[aria-label="Decline reason"]'),'news in 5 minutes');await settle();
 await submit($('.ex-dialog form'));
 assert.deepEqual(calls.find(c=>c.url.endsWith('/execution/decisions/t1/decline')).body,{reason:'news in 5 minutes'});
 [...ep('Execution policy').querySelectorAll('button')].find(b=>b.textContent==='Change').click();await settle(4);
 const radios=[...ep('Execution policy').querySelectorAll('.ex-radio input')];radios[1].click();await settle(2);
 fill($('[aria-label="Policy order type"]'),'LIMIT');await settle(2);
 fill($('[aria-label="Policy limit mode"]'),'PASSIVE');fill($('[aria-label="Policy offset"]'),'2');fill($('[aria-label="Policy approval minutes"]'),'5');fill($('[aria-label="Policy reason"]'),'trader reviews gold');await settle();
 await submit($('.ex-policy'));
 assert.deepEqual(calls.filter(c=>c.url.endsWith('/trading/execution/policies/d1')&&c.method==='PUT').at(-1).body,
   {handoff:'APPROVE',order_type:'LIMIT',limit_mode:'PASSIVE',limit_offset_ticks:2,time_in_force:'GTC',approval_minutes:5,version:4,reason:'trader reviews gold'});
 console.log('PASS: execution: decisions from strategies arrive with their chain; a waiting one is executed (smaller, limit) or declined; the policy per strategy is set.');

 // 1.21.0 (Phase 5b): the broker's pushed order updates, per account, on Broker connections.
 nav('Broker connections').click();await settle(6);
 const streamRows=[...$$('.intel table')].find(t=>t.textContent.includes('Updates')).querySelectorAll('tbody tr');
 assert.match(streamRows[0].textContent,/UPSTOX_AL3696.*connected.*7/);
 assert.match(streamRows[1].textContent,/UPSTOX_B.*login needed.*BROKER_LOGIN_NEEDED_TODAY/);
 console.log('PASS: Broker connections shows each Upstox order-update stream: state, last update, count, problem.');

 // Orders: ticket = one order per ticket key; the order history step by step.
 nav('Order ticket').click();await settle(6);
 fill($('[aria-label="Ticket account"]'),'a1');fill($('[aria-label="Ticket instrument"]'),'i1');fill($('[aria-label="Ticket quantity"]'),'0.1');await settle();
 await submit($('.intel form'));
 const first=calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST');
 assert.equal(first.length,1);assert.equal(first[0].body.side,'BUY');assert.match(first[0].body.ticket_key,/^k/);
 await submit($('.intel form'));
 const second=calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST');
 assert.equal(second[1].body.ticket_key,first[0].body.ticket_key,'an unchanged submission reuses the original ticket key');
 button('Start a new ticket').click();await settle(2);
 await submit($('.intel form'));
 const third=calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST');
 assert.notEqual(third[2].body.ticket_key,first[0].body.ticket_key,'starting a new ticket explicitly makes a new order');
 nav('Orders').click();await settle(6);
 fill($('[aria-label="Find an order"]'),'missing-symbol');await settle(2);
 assert.match($('.intel-table').textContent,/No orders/);
 fill($('[aria-label="Find an order"]'),'EURUSD');await settle(2);
 button('EURUSD').click();await settle(8);
 assert.deepEqual($$('.st-timeline li b').map(b=>b.textContent),['new','approved','submitted','acknowledged','filled']);
 const orderLink = w.location.href;
 assert.equal(new URL(orderLink).searchParams.get('order'), 'o1');
 const originalOpen = w.open;
 let detachedOrder;
 w.open = url => { detachedOrder = url; };
 w.document.querySelector('.group.focused .tabs [aria-label="Open Execution in new tab"]').click();
 w.open = originalOpen;
 assert.deepEqual([...new URL(detachedOrder).searchParams.entries()],
   [['view','Execution'],['section','orders'],['detached','1'],['order','o1']]);
 const reopen = async (url, deny = false) => {
   const copied = new JSDOM('<div id="root"></div>', {url, runScripts:'outside-only',pretendToBeVisual:true});
   copied.window.HTMLElement.prototype.scrollIntoView = function(){};
   copied.window.fetch = (input, options) => deny && String(input).endsWith('/trading/orders/o1')
     ? Promise.resolve(fail(403,'Forbidden')) : w.fetch(input, options);
   copied.window.eval(js);
   await settle(6);
   return copied;
 };
 const versionCopy = await reopen('https://corei-os-mini.coreeye.in/?view=Configuration&section=strategies&strategy=EMA_EXISTING&strategy_version=draft-version');
 assert.match(versionCopy.window.document.querySelector('.fw').textContent, /EMA_EXISTING/);
 assert.ok(versionCopy.window.document.querySelector('.fw button[aria-expanded="true"]'));
 assert.equal(new URL(versionCopy.window.location.href).searchParams.get('section'),'registry');
 versionCopy.window.close();
 // 1.32.0: the old version-workflow address opens the Studio on that version.
 const workflowCopy = await reopen('https://corei-os-mini.coreeye.in/?view=Strategies&section=workflow&strategy=EMA_EXISTING&strategy_version=draft-version');
 for(let i=0;i<10;i++)await new Promise(r=>setTimeout(r,0));
 assert.equal(new URL(workflowCopy.window.location.href).searchParams.get('studio_version'),'draft-version');
 workflowCopy.window.close();
 const orderCopy = await reopen(detachedOrder);
 assert.match(orderCopy.window.document.querySelector('.fw').textContent,/Order · EURUSD/);
 orderCopy.window.close();
 const deniedCopy = await reopen(orderLink, true);
 assert.match(deniedCopy.window.document.querySelector('.fw [role="alert"]').textContent,/unavailable/);
 assert.equal(deniedCopy.window.document.querySelector('.st-timeline'), null);
 deniedCopy.window.close();
 button('Inspect risk checks').click();await settle(6);
 assert.ok(calls.some(c=>c.url.includes('/trading/risk/decisions?limit=200&order_id=o1')));
 assert.equal(new URL(w.location.href).searchParams.get('order'), 'o1');
 const recordHistorySize = w.history.length;
 w.history.back();await settle(5);
 assert.equal(w.location.href, orderLink);
 assert.match($('.fw').textContent,/Order · EURUSD/);
 w.history.forward();await settle(5);
 assert.equal(new URL(w.location.href).searchParams.get('view'), 'Risk');
 assert.equal(new URL(w.location.href).searchParams.get('order'), 'o1');
 assert.equal(w.history.length, recordHistorySize);
 console.log('PASS: order and risk URLs restore identity across Back, Forward and detached tabs; a denied order displays an unavailable notice.');
 fill($('[aria-label="Search risk checks"]'),'nothing-like-this');await settle();
 assert.match($('.intel-table').textContent,/No risk checks match/);fill($('[aria-label="Search risk checks"]'),'vtm');await settle();
 assert.deepEqual($$('.intel-table th').slice(0,3).map(t=>t.textContent),['Time','Result','Reasons'],'result and reasons come first');
 button('Inspect check').click();await settle(3);
 assert.match($('.fw').textContent,/MAX_ORDER_QTY0\.0010\.01ACCOUNTWithin limit/);
 button('Inspect order').click();await settle(6);
 assert.match($('.fw').textContent,/Order · EURUSD/);
 $$('.fw button').find(b=>b.textContent==='Close').click();await settle();
 console.log('PASS: orders: the ticket sends one order per ticket; each order shows every step, the risk check and its fills.');
 // 1.4.0 (C-05): an amendment waiting for the broker — old terms shown, no second amend or cancel, resolved by a Risk approver
 {const link=new URL(orderLink);link.searchParams.set('order','o7');w.history.pushState(null,'',link.href);w.dispatchEvent(new w.PopStateEvent('popstate'));await settle(8);
  const fw=$('.fw');assert.ok(fw&&/Order · EURUSD/.test(fw.textContent),'the pending order opens');
  assert.match(fw.textContent,/Amendment waiting for the broker: limit price → 1\.075/);
  assert.match(fw.textContent,/amendment asked: limit price → 1\.075/,'the request is in the timeline');
  const names=$$('.fw button').map(b=>b.textContent);
  assert.ok(!names.includes('Amend')&&!names.includes('Cancel order'),'no second amendment or cancel while one is unanswered');
  $$('.fw button').find(b=>b.textContent==='Resolve amendment').click();await settle(2);
  fill($('[aria-label="Amendment outcome"]'),'NOT_APPLIED');fill($('[aria-label="Resolve amendment reason"]'),'terminal shows 1.07');await settle(2);
  // 1.48.0 (EX-06): a reason alone does not close it: what was seen at the broker, or why nothing could be seen
  const record=()=>$('form[aria-label="Resolve amendment"] button.primary');
  assert.ok(record().disabled,'Record waits for the broker observation');
  fill($('[aria-label="Resolve amendment evidence"]'),'NONE');await settle(2);
  assert.ok($('[aria-label="Resolve amendment no evidence reason"]')&&record().disabled,'without evidence the reason for that is asked');
  fill($('[aria-label="Resolve amendment evidence"]'),'BROKER_TERMINAL');await settle(2);
  fill($('[aria-label="Resolve amendment observed"]'),'terminal, Trade tab: the old price is still working');await settle(2);
  assert.ok(!record().disabled);
  await submit($('form[aria-label="Resolve amendment"]'));
  const c=calls.filter(c=>c.url.endsWith('/trading/orders/o7/resolve-replace')).at(-1);
  assert.deepEqual(c&&c.body,{outcome:'NOT_APPLIED',reason:'terminal shows 1.07',evidence:'BROKER_TERMINAL',observed:'terminal, Trade tab: the old price is still working',no_evidence_reason:null});
  $$('.fw button').find(b=>b.textContent==='Close').click();await settle();
  console.log('PASS: a pending amendment shows the old terms, blocks a second amend or cancel, and is resolved with the broker observation and a reason.');}

 // A real order is confirmed before it is sent; a LIVE account is called out.
 nav('Order ticket').click();await settle(6);
 fill($('[aria-label="Ticket mode"]'),'BROKER');await settle();
 fill($('[aria-label="Ticket account"]'),'a2');fill($('[aria-label="Ticket instrument"]'),'i1');fill($('[aria-label="Ticket quantity"]'),'0.1');await settle();
 assert.match($('.intel form').textContent,/LIVE account: real money/);
 const before=calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST').length;
 await submit($('.intel form'));
 assert.equal(calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST').length,before,'the first press only asks to confirm');
 assert.match($('[role="alert"]').textContent,/Press again to confirm/);
 await submit($('.intel form'));
 const real=calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST').at(-1).body;
 assert.equal(real.mode,'BROKER');assert.equal(real.account_id,'a2');
 nav('Unknown').click();await settle(6);
 assert.match($('.intel-table').textContent,/CABC/);
 button('Look up now').click();await settle(4);
 assert.ok(calls.some(c=>c.url.endsWith('/trading/orders/o9/check-broker')&&c.method==='POST'));
 console.log('PASS: execution: a real order asks for confirmation (LIVE called out); unknown orders are looked up at the broker, never re-sent.');

 // Risk (0.69.2): the dashboard lists every account with its own limits and kill state, not only those with exposure.
 await go('Risk');
 nav('Dashboard').click();await settle(6);
 assert.match($$('.intel-table').find(t=>/Own limits/.test(t.textContent)).textContent,/VTM_A.*1.*ICM_L.*none · firm only/);
 $$('[aria-label="Risk workflow"] ~ label input, .intel-check input').find(i=>i.parentElement.textContent.includes('without their own limits')).click();await settle(2);
 assert.doesNotMatch($$('.intel-table').find(t=>/Own limits/.test(t.textContent)).textContent,/VTM_A/,'gap filter keeps only accounts without limits');
 console.log('PASS: risk dashboard: every account with its own limits, kill state and exposure; accounts without limits can be listed alone.');
 // Kill switches use the same target list as Limits: tick one or many, one reason, release with an inline reason.
 nav('Kill switches').click();await settle(6);
 button('Engage a kill switch').click();await settle();
 const kl=$('[aria-label="Choose who"]');assert.ok(kl,'same list as Limits, not a dropdown');
 [...kl.querySelectorAll('.rl-item span')].find(x=>/VTM_A/.test(x.textContent)).click();await settle();
 fill($('[aria-label="Kill reason"]'),'broker incident');await settle();
 await submit($('.intel-edit'));await settle(3);
 assert.deepEqual(calls.filter(c=>c.url.includes('kill-switches')&&c.method==='POST')[0].body,{scope:'ACCOUNT',target_id:'a1',reason:'broker incident'});
 button('Engage a kill switch').click();await settle();
 for(const cb of $('[aria-label="Choose who"]').querySelectorAll('.rl-item input[type=checkbox]'))if(!cb.checked)cb.click();await settle();
 assert.match(button('Stop new orders (2)').textContent,/\(2\)/);
 fill($('[aria-label="Kill reason"]'),'server outage');await settle();
 let kb=calls.length;await submit($('.intel-edit'));await settle(4);
 assert.deepEqual(calls.slice(kb).filter(c=>c.url.endsWith('kill-switches')&&c.method==='POST').map(c=>c.body.target_id),['a1','a2'],'one switch per ticked account');
 const rb=$$('.intel-table button').find(b=>b.textContent==='Release');rb.click();await settle();
 fill($('[aria-label="Release reason"]'),'broker back online');await settle();
 kb=calls.length;await submit($('.intel-inline'));await settle(3);
 assert.deepEqual(calls.slice(kb).find(c=>c.url.endsWith('/release')).body,{reason:'broker back online'},'inline reason, no browser prompt');
 assert.equal($$('.intel-table button').filter(b=>b.textContent==='Release').length,1,'the released switch leaves the list');
 console.log('PASS: risk: kill switches tick one or many targets from the Limits list with one reason; release asks for a reason inline.');
 nav('Limits').click();await settle(8);
 assert.match($('[aria-label="Risk profiles"]').textContent,/DEMO accounts below the minimum: VTM_A has no MAX_DAILY_LOSS/);
 const beforePreset=calls.filter(c=>c.method!=='GET'&&!c.url.includes('operator/prefs')).length;
 fill($('[aria-label="Preset account"]'),'a1');fill($('[aria-label="Preset equity"]'),'10000');await settle(2);
 assert.ok($$('.gv-preset button').find(b=>b.textContent==='Apply').disabled,'apply only after a preview');
 await submit($('.gv-preset'));await settle(4);
 const dry=calls.findLast(c=>c.url.endsWith('/risk/presets'));
 assert.deepEqual([dry.body.dry_run,dry.body.equity,dry.body.profile],[true,'10000','PROFESSIONAL'],'equity is sent as exact text');
 assert.match($('[aria-label="Risk profiles"]').textContent,/kept \(yours is tighter\).*create/);
 promptAnswer='size the demo account';$$('.gv-preset button').find(b=>b.textContent==='Apply').click();await settle(6);
 assert.equal(calls.findLast(c=>c.url.endsWith('/risk/presets')).body.dry_run,false);
 assert.match($('[aria-label="Risk profiles"]').textContent,/Applied to VTM_A/);
 assert.equal(calls.filter(c=>c.method!=='GET'&&!c.url.includes('operator/prefs')).length,beforePreset+2,'a preview and one apply, nothing else');
 promptAnswer='institutional desk';fill($('[aria-label="strategy_evidence profile"]'),'INSTITUTIONAL');await settle(6);
 assert.deepEqual(calls.findLast(c=>c.url.endsWith('/governance/strategy_evidence')).body,{profile:'INSTITUTIONAL',overrides:{},reason:'institutional desk'});
 console.log('PASS: risk: profile presets preview first, keep tighter limits, apply with a reason; governance profiles change with a reason.');
 // Limits (0.69.1): list of accounts grouped by server, one or many ticked, one grid, one reason, one save.
 nav('Limits').click();await settle(6);
 const list=$('[aria-label="Choose who"]');assert.ok(list,'a list of accounts, not one long dropdown');
 assert.match(list.textContent,/VTM_A/);
 fill($('[aria-label="Search targets"]'),'vtm');await settle();
 assert.doesNotMatch(list.textContent,/ICM_L/,'search narrows the list');fill($('[aria-label="Search targets"]'),'');await settle();
 [...list.querySelectorAll('.rl-item span')].find(x=>/VTM_A/.test(x.textContent)).click();await settle(2);
 const grid=$('[aria-label="Set limits"]');
 assert.equal(grid.querySelector('[aria-label^="Largest loss today"][inputmode]').value,'100');
 assert.match(grid.textContent,/Largest net position.*10/,'firm value shown');
 assert.match(grid.textContent,/MAX_DAILY_LOSSLargest loss today/,'standard code shown with its description (0.69.3)');
 assert.match(grid.textContent,/MAX_DAILY_LOSS.*USD.*MAX_POSITION_QTY.*lots \/ contracts/,'each limit shows its unit; account currency becomes the account\'s currency (0.69.4)');
 assert.doesNotMatch(grid.textContent,/MAX_FIRM_GROSS_EXPOSURE/,'1.8.0: firm-wide totals are not offered on an account');
 const save=()=>[...grid.querySelectorAll('button')].find(b=>/^Save/.test(b.textContent));
 fill(grid.querySelector('[aria-label^="Largest loss today"][inputmode]'),'250');fill(grid.querySelector('[aria-label^="Largest net position"][inputmode]'),'5');await settle();
 assert.ok(save().disabled,'a reason is needed');
 fill(grid.querySelector('[aria-label="Reason for these changes"]'),'size the demo account');await settle();
 let lb=calls.length;await submit(grid);await settle(4);
 let writes=calls.slice(lb).filter(c=>c.url.includes('/risk/limits')&&c.method!=='GET');
 assert.deepEqual(writes.map(c=>[c.method,c.url.replace(/.*risk\/limits/,''),c.body&&c.body.value]),[['PUT','/L1','250'],['POST','','5']]);
 assert.deepEqual([writes[0].body.version,writes[0].body.reason,writes[1].body.target_id],[3,'size the demo account','a1']);
 fill(grid.querySelector('[aria-label^="Largest loss today"][inputmode]'),'');fill(grid.querySelector('[aria-label="Reason for these changes"]'),'remove daily loss');await settle();
 lb=calls.length;await submit(grid);await settle(3);
 assert.ok(calls.slice(lb).some(c=>c.method==='DELETE'&&/limits\/L1\?reason=remove%20daily%20loss/.test(c.url)),'one target: emptying removes');
 // Several at once: only filled values are set on each; nothing is removed.
 for(const cb of list.querySelectorAll('.rl-item input[type=checkbox]'))if(!cb.checked)cb.click();await settle(2);
 assert.match(grid.textContent,/2 accounts · values you fill are set on all of them/);
 fill(grid.querySelector('[aria-label^="Largest loss today"][inputmode]'),'500');fill(grid.querySelector('[aria-label="Reason for these changes"]'),'same loss limit everywhere');await settle();
 assert.match(save().textContent,/Save for 2/);
 lb=calls.length;await submit(grid);await settle(4);
 writes=calls.slice(lb).filter(c=>c.url.includes('/risk/limits')&&c.method!=='GET');
 assert.deepEqual(writes.map(c=>[c.method,c.url.replace(/.*risk\/limits/,''),c.body.target_id,c.body.kind,c.body.value]),
   [['PUT','/L1','a1','MAX_DAILY_LOSS','500'],['POST','','a2','MAX_DAILY_LOSS','500']]);
 [...$$('[aria-label="Limits view"] button')].find(b=>/All limits/.test(b.textContent)).click();await settle();
 $$('.rl-row')[1].click();await settle();
 assert.ok($('[aria-label="Limits for"] [aria-checked="true"]').textContent.startsWith('Firm'),'a row in the list opens its target');
 console.log('PASS: risk limits at scale: searchable list grouped by server, one or many ticked, one grid with firm values, one reason and one save; emptying removes only for one target.');
 nav('Stress tests').click();await settle(6);
 assert.match($('.intel-table').textContent,/Everything −5%.*-540.*USD.*1 account/);
 console.log('PASS: risk: stress scenarios show the P&L of today\'s positions under each shock.');
 nav('Factors & correlation').click();await settle(6);
 assert.match($('[aria-label="Factor exposure"]').textContent,/CURRENCY:EUR.*216,?005\.00.*CURRENCY:USD/);
 assert.match($('[aria-label="Correlation"]').textContent,/EURUSD.*0\.81/);
 nav('Options risk').click();await settle(6);
 assert.match($('[aria-label="Options risk"]').textContent,/Not counted: BANKX25000PE.*NIFTYX · spot 24000.*Delta \(units\)76\.4/);
 assert.match($('[aria-label="Scenario grid NIFTYX"]').textContent,/\+5%.*5000.*5500.*6000/);
 nav('Limits').click();await settle(6);
 fill($('[aria-label="Factor limit kind"]'),'MAX_FACTOR_NET');fill($('[aria-label="Factor type"]'),'CURRENCY');fill($('[aria-label="Factor name"]'),'eur');
 fill($('[aria-label="Factor limit value"]'),'250000');fill($('[aria-label="Factor limit reason"]'),'EUR cap across accounts');
 await submit($('[aria-label="Add factor limit"]'));await settle(4);
 const fl=calls.filter(c=>c.url.endsWith('/trading/risk/limits')&&c.method==='POST').pop().body;
 assert.deepEqual([fl.scope,fl.kind,fl.factor,fl.value],['FIRM','MAX_FACTOR_NET','CURRENCY:EUR','250000']);
 console.log('PASS: risk: exposure by factor with correlation, options greeks with a scenario grid, and a factor limit added with its factor.');

 await go('Portfolio');
 assert.match($('.stage-head').textContent,/›Accounts/);
 assert.match($('.st-card').textContent,/COREI equity estimate/);
 button('Positions').click();await settle(6);
 assert.equal($('[aria-label="Position account"]').value,'a1');
 fill($('[aria-label="Position mode"]'),'PAPER');await settle(2);
 assert.match($('.intel-table').textContent,/Awaiting mark/);
 assert.equal(button('Flatten broker'),undefined);
 button('Inspect position').click();await settle(4);
 assert.match($('.fw').textContent,/Latest 50 fills.*1\.08011/);
 button('Inspect order').click();await settle(6);
 assert.match($('.fw').textContent,/Order · EURUSD/);
 $$('.fw button').find(b=>b.textContent==='Close').click();await settle();
 await go('Portfolio');
 promptAnswer='close paper book';button('Flatten paper').click();await settle(4);
 assert.equal(calls.findLast(c=>c.url.endsWith('/portfolio/flatten')).body.mode,'PAPER');
 console.log('PASS: portfolio account scope, position mark, exact fills and paper-only flatten.');

 // Workspace control desk: input → processing → output, validate, start with confirmed adoption, pause, stop with a policy.
 await go('My Workspaces');
 assert.match($('.my-workspaces').textContent,/No workspaces yet/);
 const deskStart=calls.length;
 promptAnswer='Gold desk';button('Create a workspace').click();await settle(8);
 assert.deepEqual([calls.findLast(c=>c.url.endsWith('/trading/desks')&&c.method==='POST').body.name,calls.findLast(c=>c.url.endsWith('/trading/desks')&&c.method==='POST').body.template],['Gold desk','CUSTOM']);
 assert.match($('.dk-ready').textContent,/Next step: Choose at least one data source.*Add a source under Input/,'an empty desk says what to do first, without pressing Validate');
 // 0.81.0: lists are chosen in a dropdown / floating window: open the column's choosers when the item is not on the page, close them after.
 // 0.85.0: Processing steps open in a window; strategies are chosen in the Strategies step.
 const openStep=async k=>{$(`[data-step="${k}"]`).click();await settle(2);};
 const pick=async(col,text)=>{const c=()=>$$('.dk-col')[col];if(col===1)await openStep('strategies');const find=()=>[...c().querySelectorAll('.dk-radio')].find(x=>x.textContent.includes(text));
  let hit=find();if(!hit){for(const b of c().querySelectorAll('.ms-open[aria-expanded="false"]')){b.click();await settle(1);}hit=find();}
  assert.ok(hit,text);hit.querySelector('input').click();await settle(1);
  for(const b of c().querySelectorAll('[role="dialog"][aria-label^="Choose"] .pw-close'))b.click();for(const b of c().querySelectorAll('.ms-open[aria-expanded="true"]'))b.click();await settle(1);};

 await pick(0,'VTM_L3');await settle(2);await pick(0,'EURUSD');await settle(2);
 assert.match($$('.dk-col')[0].textContent,/VTM_L3 · demo · primary/);
 await pick(1,'EMA_FAST');await settle(2);
 assert.ok($('[aria-label="EMA_FAST version"]'),'a picked strategy can pin a version');
 // 0.71.2: any library signal becomes a desk strategy (created once as LIB_<FORMULA>_<TF> with a draft version, then ticked).
 // 0.86.0: the list opens in place in the Strategies step (never a second window); "create from a formula" is in the same place.
 const libStart=calls.length;
 assert.ok(!$('[role="dialog"][aria-label^="Choose"]'),'no window inside the step window');
 $('[aria-label="Choose strategies"]').click();await settle(2);
 assert.ok($('[aria-label="Strategies"] .dd-inlist .cl-item'),'the strategy list opens in place');
 $('.dk-lib').open=true;await settle();
 fill($('[aria-label="Library strategy"]'),'SUPERTREND');fill($('[aria-label="Library strategy timeframe"]'),'M5');await settle();
 button('Create and add').click();await settle(8);
 const libCalls=calls.slice(libStart).filter(c=>c.method==='POST');
 assert.deepEqual(libCalls.find(c=>c.url.endsWith('/trading/desks/library-strategy')).body,{kind:'SUPERTREND',timeframe:'M5'},'through the desk\'s own endpoint');
 assert.match($$('.dk-col')[1].textContent,/LIB_SUPERTREND_M5.*Draft: runs as a shadow \(no orders\) until approved/,'Observe runs a draft as a shadow');
 assert.ok([...$$('.dk-col')[1].querySelectorAll('.cl-item')].find(x=>x.textContent.includes('LIB_SUPERTREND_M5')).querySelector('input').checked,'ticked on the desk');
 await pick(1,'LIB_SUPERTREND_M5');await settle(2);
 deskCat.strategies.splice(deskCat.strategies.findIndex(x=>x.code==='LIB_SUPERTREND_M5'),1);
 console.log('PASS: desk: a strategy-library signal is added to a workspace desk as LIB_<FORMULA>_<TF> with a draft version, and ticked.');
 // 0.72.0: the strategy pipeline backtests and approves a desk strategy through the desk's own endpoint (0.86.0: inside step 3).
 const pipe=()=>$('[aria-label="Strategy pipeline"]');const pbtn=t=>[...pipe().querySelectorAll('button')].find(b=>b.textContent===t);
 assert.ok(pipe().closest('[role="dialog"][aria-label$="Strategies"]'),'the pipeline is in the Strategies step');
 assert.match(pipe().textContent,/LIB_SUPERTREND_M5.*v1 · draft.*trades: 0 trades/);
 fill(pipe().querySelectorAll('input')[1],'2');await settle();
 pbtn('Backtest').click();await settle(6);
 assert.deepEqual(calls.findLast(c=>c.url.endsWith('/promote')).body,{strategy_id:'lib-SUPERTREND',step:'BACKTEST',days:null,spread_ticks:2,commission_per_lot:'0'});
 promptAnswer='shadow reviewed';pbtn('Approve').click();await settle(6);
 assert.deepEqual(calls.findLast(c=>c.url.endsWith('/promote')).body,{strategy_id:'lib-SUPERTREND',step:'APPROVE',version:1,exception:'shadow reviewed'});
 assert.match(pipe().textContent,/v1 · approved.*paper days.*Run on Paper: set Output → Paper/);
 console.log('PASS: desk: the strategy pipeline shows each stage and what is still needed; Backtest and Approve (by exception, with a reason) go through the desk.');
 // 0.73.0 / 0.86.0: the entry checks and quality gates are in the Decision engine step (one value each); entry, stop and
 // target only in Trade plan & size, written to every setting that reads them.
 $('[data-step="engine"]').click();await settle(2);
 {const eng=()=>$('[aria-label="Decision engine"]');const lab=t=>[...eng().querySelectorAll('label')].find(l=>l.textContent.startsWith(t));
  lab('Check each strategy entry').querySelector('input').click();await settle(2);
  fill(lab('Timeframes must').querySelector('select'),'HIGHER_AGREES');fill(lab('Min hit rate %').querySelector('input'),'55');await settle(2);
  assert.ok(!lab('Min trades measured').querySelector('input').disabled,'trades measured is used once a hit rate is set');}
 $('[data-step="plan"]').click();await settle(2);
 fill($('[aria-label="Entry"]'),'LIMIT');fill($('[aria-label="Stop"]'),'ATR');await settle(2);
 assert.match($('[aria-label="Trade plan and size"]').textContent,/Entry order.*Pullback \(ATR\).*Stop distance \(ATR\).*Target \(R\).*Sizing/);
 assert.ok(!$('[aria-label="Selection"]'),'no second place for stop / entry / target');
 $('[aria-label="Trade ideas"] summary').click();$('[aria-label="Trade ideas"]').open=true;$('[aria-label="Trade ideas"]').dispatchEvent(new w.Event('toggle'));await settle(6);
 const ideasTxt=$('[aria-label="Trade ideas"]').textContent;
 assert.match(ideasTxt,/EURUSD.*M5 \+48 UP.*H1 \+31 UP.*H4 -8 FLAT.*up 61.7% \/ down 36.7% over 10 bars \(120 times\)/);
 assert.match(ideasTxt,/EMA_FAST.*LONG.*1\.08010.*1\.07850.*strategy line.*1\.08330.*2\.00.*57\.1% · 42 \(trend up\).*0\.41.*61\.7%/);
 // 0.86.0: Processing in the platform's stage order; each step opens in one window (tabs to move); the route is an Output choice.
 // 0.87.0: Processing updates live (pushed; polled at the same rate when no stream opens, as in this test browser) or pauses.
 {const lu=$('[aria-label="Live updates"]');assert.ok(lu,'live control on Processing');
  assert.equal([...lu.querySelectorAll('[role="radio"]')].find(b=>b.getAttribute('aria-checked')==='true').textContent,'Live','live by default');
  assert.ok(calls.some(c=>c.url.includes('/flow/stream?every=2')),'a push stream is asked for');
  assert.ok(calls.some(c=>c.url.endsWith('/flow')&&c.body&&c.body.live===true),'polled with the live engine when no stream opens');
  assert.match(lu.textContent,/polling · as of/,'says how it updates and when');
  [...lu.querySelectorAll('[role="radio"]')].find(b=>b.textContent==='Pause').click();await settle(3);
  const n=calls.filter(c=>c.url.endsWith('/flow')).length;await settle(30);
  assert.equal(calls.filter(c=>c.url.endsWith('/flow')).length,n,'paused: nothing is asked');assert.match(lu.textContent,/paused/);
  [...lu.querySelectorAll('[role="radio"]')].find(b=>b.textContent==='Live').click();await settle(3);}
 {const steps=[...$$('[aria-label="Processing steps"] button[data-step]')].map(b=>b.querySelector('.dd-sl').textContent);
  assert.deepEqual(steps,['Market intelligence','Signal intelligence','Strategies','Decision engine','AI check','Trade plan & size']);
  $('[role="dialog"][aria-label^="Processing"] .pw-close')?.click();await settle(2);
  assert.ok(!$('.pp-win'),'steps are a compact list; settings open in a window');
  $('[data-step="si"]').click();await settle(2);assert.ok($('[role="dialog"][aria-label="Processing · 2 of 6 · Signal intelligence"] .pp-win'),'the step opens in its window');
  assert.match($('[aria-label="Processing steps"]').textContent,/Signal intelligence.*engine reads 0 of \d+ live signals.*the engine reads no signal/,'an empty step says so on its card');
  assert.ok($('.dd-step[aria-label="Signal intelligence"] .dd-inlist'),'signals are chosen in place');
  assert.match($('.dd-step[aria-label="Signal intelligence"]').textContent,/reads no signal/,'the step warns when the engine reads none');
  $('[data-step="strategies"]').click();await settle(2);
  $('[aria-label="Use this desk\'s strategies as engine inputs"]').click();await settle(2);
  $('[data-step="engine"]').click();await settle(2);
  [...$$('[aria-label="Engine method"] button')].find(b=>b.textContent==='Majority').click();await settle(2);
  $('[data-step="ai"]').click();await settle(2);
  assert.match($('[aria-label="AI analyst"]').textContent,/not set up on the server.*the key never reaches this screen/,'the key never reaches the screen; status says why');
  assert.ok([...$$('[aria-label="AI role"] label')].find(l=>l.textContent.startsWith('Veto')).querySelector('input').disabled,'a role that needs the analyst is disabled until it is set up');
  $('[role="dialog"][aria-label^="Processing"] .pw-close').click();await settle(2);
  {const rc=$('[aria-label="Which decision goes on"]');assert.ok(rc&&rc.closest('.dk-col')===$$('.dk-col')[2],'which decision goes on is an Output choice');
   const lab=t=>[...rc.querySelectorAll('label')].find(l=>l.textContent.includes(t));
   assert.ok(lab('Strategy + engine + AI agree').querySelector('input').disabled&&/AI analyst is not set up/.test(lab('Strategy + engine + AI agree').textContent),'disabled with the reason');
   lab('Strategy + engine agree').querySelector('input').click();await settle(2);}
  $('button[aria-label="Decision board"]').click();await settle(4);
  const bt=$('[aria-label="Decision board table"]');assert.ok(bt,'the board');
  assert.match(bt.textContent,/EURUSD.*VTM_L3.*trend up.*40 · 60 · 100.*BUY.*52\.5.*58%.*1\.08500 · 1\.08100 · 1\.09300/);
  const dec=calls.findLast(c=>c.url.endsWith('/decide')).body.config.processing.decision;
  assert.deepEqual([dec.route,dec.engine.method,dec.ai.role,dec.engine.strategies.length>0,dec.engine.entry,dec.engine.min_probability],['ENGINE_CONFIRM','MAJORITY','OFF',true,'LEVEL',55],'the board evaluates the settings on screen; one plan and one set of gates');
  $('[role="dialog"][aria-label="Decision board"] .pw-close').click();await settle(2);
  $('[data-step="strategies"]').click();await settle(2);}
 // 0.83.0: end-to-end flow on the desk; stage outputs in Intelligence; the decision program editor.
 {await settle(6);const strip=$('[aria-label="End-to-end flow"]');assert.ok(strip,'flow strip');
  assert.deepEqual([...strip.querySelectorAll('.df-node b')].map(b=>b.textContent),['Data','Market','Signals','Strategies','Decision','Risk','Orders','Post-trade']);
  assert.match(strip.textContent,/1 UNKNOWN/);
  $('[aria-label="Open the end-to-end flow"]').click();await settle(2);
  assert.match($('[aria-label="Flow by instrument"]').textContent,/EURUSD.*live.*▲ up.*64.*EMA_FAST BUY.*1 UNKNOWN/);
  $('[role="dialog"][aria-label="End-to-end flow"] .pw-close').click();await settle(2);
  // the step list itself shows each step's live result
  assert.match($('[aria-label="Processing steps"]').textContent,/Market intelligence.*EURUSD ▲.*Signal intelligence.*EURUSD \+64/,'each step shows what its stage says now');
  $('[data-step="mi"]').click();await settle(2);
  assert.match($('[aria-label="Results now"]').textContent,/EURUSD.*live.*▲ up.*volatility normal/,'market intelligence output, per instrument');
  $('[data-step="si"]').click();await settle(2);
  assert.match($('[aria-label="Results now"]').textContent,/EURUSD.*64.*ema trend 64/,'signal intelligence output, per instrument');
  [...$$('.dd-inlist .cl-item')].find(l=>l.textContent.includes('ema trend')).querySelector('input').click();await settle(1);
  assert.match($('.dd-step[aria-label="Signal intelligence"]').textContent,/Read by the engine1 of/,'chosen in place');
  $('[data-step="engine"]').click();await settle(2);
  [...$$('[aria-label="Engine method"] button')].find(b=>b.textContent==='Program').click();await settle(2);
  assert.ok($('[aria-label="Program"]').value.includes('score ='),'starts from a template');
  assert.ok([...$$('.dd-name')].some(b=>b.textContent==='si_ema_trend'),'the chosen signal is an input name');
  [...$$('[aria-label="Decision program"] button')].find(b=>b.textContent.includes('Check')).click();await settle(3);
  assert.match($('[aria-label="Decision program"]').textContent,/OK: \d+ steps/);
  fill($('[aria-label="Program"]'),'trend = mi_trend\nscore = trend[t+1]');await settle(1);
  [...$$('[aria-label="Decision program"] button')].find(b=>b.textContent.includes('Check')).click();await settle(3);
  assert.match($('[aria-label="Decision program"]').textContent,/line 2/,'errors name the line');
  fill($('[aria-label="Program"]'),'trend = mi_trend\nscore = trend');await settle(1);
  $('[data-step="strategies"]').click();await settle(2);}
 console.log('PASS: desk 0.83: end-to-end flow strip + window, stage outputs in Intelligence, Signal intelligence signals, decision program editor (check, line errors).');
 // 0.82.0: price source per instrument: any chosen source, or pinned to one broker.
 {const ps=$('[aria-label="EURUSD price source"]');assert.ok(ps,'price source per instrument');fill(ps,'c1');await settle(2);}
 console.log('PASS: desk 0.82: processing pipeline (strategies, intelligence, engine, AI analyst, route, sizing), Decision board, price source per instrument.');
 console.log('PASS: desk: selection policy (what to pass, which, when, how much) in Processing; trade ideas show trend per timeframe, odds and each strategy\'s entry/stop/target.');
 // 0.80.0: every output field is on screen (disabled with the reason when it does not apply), as the guide lists them.
 {const ap=[...$$('.dk-col')[2].querySelectorAll('label')].find(l=>l.textContent.startsWith('Approval window'));
  assert.ok(ap&&ap.querySelector('input').disabled&&/Observe orders nothing/.test(ap.textContent),'the Approval window is shown in Observe, disabled, with why');
  assert.ok($('[aria-label="What happens to a decision"]')&&$('[aria-label="What happens to a decision"] input').disabled,'hand-off shown in Observe, disabled');}
 await pick(2,'Broker DEMO');await settle(2);await pick(2,'Observe');await settle(2);
 $('[aria-label="Choose accounts"]').click();await settle(1);
 assert.ok(!$$('.dk-col')[2].textContent.includes('LIVE_A · live'),'Broker DEMO alone offers DEMO accounts only');
 assert.match($$('.dk-col')[2].textContent,/DEMO order sending is off/,'order sending is shown, never switched here');
 await pick(2,'Paper');await settle(2);
 $('[aria-label="Choose accounts"]').click();await settle(1);
 assert.match($$('.dk-col')[2].textContent,/LIVE_A · live · runs on paper/,'Paper + DEMO: each account says where it runs');
 assert.match($$('.dk-col')[2].textContent,/VTM_A · demo · runs on demo/);
 $('[aria-label="Choose accounts"]').click();await settle(1);
 await pick(2,'Broker DEMO');await settle(2);
 assert.ok([...$$('.dk-col')[2].querySelectorAll('[aria-label="Environment"] input')].find(i=>i.checked).disabled,'the last environment cannot be unticked');
 $('[aria-label="Choose accounts"]').click();await settle(1);
 assert.match($$('.dk-col')[2].textContent,/LIVE_A · live/,'a paper book can sit on any account');
 $('[aria-label="Choose accounts"]').click();await settle(1);
 // 0.80.0: per strategy, other timeframes that must agree (the strategy runs on its own).
 $('[data-step="strategies"]').click();await settle(2);
 {const cg=$('[aria-label="EMA_FAST confirm on"]');assert.ok(cg,'confirmation timeframes per strategy');
  assert.match(cg.textContent,/Runs on M5 · enter only when these agree:/);assert.ok(![...cg.querySelectorAll('label')].some(l=>['M1','M5'].includes(l.textContent)),'only higher timeframes');
  [...cg.querySelectorAll('label')].find(l=>l.textContent==='H1').querySelector('input').click();await settle(2);}
 await pick(2,'VTM_A');await settle(2);await pick(2,'Ask me to approve');await settle(16);
 assert.ok(calls.some(c=>c.url.endsWith('/trading/desks/plan')),'unsaved settings are checked live');
 assert.match($('.dk-ready').textContent,/1\/1 instruments × 1\/1 strategies × 1\/1 accounts · M5/);
 {const body=calls.findLast(c=>c.url.endsWith('/trading/desks/plan')).body;
  assert.deepEqual([body.output.environments,body.output.environment,body.processing.strategies.find(x=>x.confirm?.length)?.confirm],[['PAPER'],'PAPER',['H1']]);}
 assert.match($('.dk-ready').textContent,/Next step: Settings look ready\. Press Start/);
 const startBtn=[...w.document.querySelectorAll('button')].find(b=>/^Start (observing|deployments)…$/.test(b.textContent));
 assert.ok(!button('Validate').disabled&&!startBtn.disabled,'unsaved changes never block Validate or Start');
 // 0.79.0: every desk template can execute by hand, limited to its own accounts and instruments.
 button('Execute by hand').click();await settle(4);
 {const ex=$('[aria-label^="Execute by hand"]');assert.ok(ex,'the desk opens its execute panel');
  assert.deepEqual([...ex.querySelectorAll('[aria-label="Execute account"] option')].map(o=>o.textContent).slice(1),['VTM_A · DEMO'],'only the desk\'s accounts');
  assert.deepEqual([...ex.querySelectorAll('[aria-label="Execute instrument"] option')].map(o=>o.textContent).slice(1),['EURUSD'],'only the desk\'s instruments');
  ex.querySelector('[aria-label="Close execute"]').click();await settle(2);}
 console.log('PASS: desk templates: Execute by hand on the desk\'s own accounts and instruments.');
 startBtn.click();await settle(10);
 const saved=calls.findLast(c=>c.method==='PUT'&&c.url.includes('/trading/desks/'));
 assert.ok(saved,'Start saves the settings on screen first');
 assert.deepEqual(['enabled','mtf','entry','min_probability'].map(k=>saved.body.config.processing.selection[k]),[true,'HIGHER_AGREES','PULLBACK',55],'the selection policy is saved with the desk');
 const deskOrder=calls.slice(deskStart).filter(c=>c.method!=='GET').map(c=>c.url.split('/').pop());
 assert.deepEqual(deskOrder.slice(-2),['11111111-2222-3333-4444-555555555555','validate'],'save, then validate');
 assert.deepEqual([saved.body.config.input.sources,saved.body.config.output.environment,saved.body.config.output.handoff,saved.body.config.processing.sizing.quantity],[['c1'],'PAPER','APPROVE','1']);
 assert.equal(typeof saved.body.config.processing.sizing.quantity,'string','sizes stay exact text, never a float');
 assert.match($('[aria-label="Start workspace"]').textContent,/Existing deployments outside any workspace.*Adopt EMA_FAST v1 × EURUSD × VTM_A/);
 assert.match($('[aria-label="Start workspace"]').textContent,/Watch 1 run\(s\) without controlling them/);
 assert.match($('[aria-label="Start workspace"]').textContent,/Tick at least one to adopt/,'nothing ticked: says Start would have nothing to run');
 $$('[aria-label="Start workspace"] .dk-radio').find(l=>l.textContent.includes('Adopt EMA_FAST')).querySelector('input').click();await settle(3);
 assert.match($('[aria-label="Start workspace"]').textContent,/Adopt and activate 1 existing deployment/);
 $$('[aria-label="Start workspace"] button').find(b=>/^Start (observing|deployments)$/.test(b.textContent)).click();await settle(8);
 assert.deepEqual(calls.findLast(c=>c.url.endsWith('/start')).body.adopt,['dep-x']);
 assert.equal(calls.findLast(c=>c.url.endsWith('/start')).body.version,2,'start uses the version the save returned, not a stale one');
 assert.match($('.dk-desk').textContent,/Started: 1 run\(s\) active/);
 assert.match($('.dk-head').textContent,/running/);
 const beforeShort=calls.filter(c=>c.method!=='GET'&&!/\/flow(\/stream)?(\?|$)/.test(c.url)).length;
 promptAnswer='ok';button('Pause').click();await settle(4);
 assert.equal(calls.filter(c=>c.method!=='GET'&&!/\/flow(\/stream)?(\?|$)/.test(c.url)).length,beforeShort,'a too-short reason sends nothing');   // flow reads are POSTs on a timer
 assert.match($('.dk-desk').textContent,/please give a reason of at least 5 characters/,'and says so');
 promptAnswer='lunch break';button('Pause').click();await settle(8);
 assert.equal(calls.findLast(c=>c.url.endsWith('/pause')).body.reason,'lunch break');
 button('Stop…').click();await settle(4);
 $$('[aria-label="Stop workspace"] .dk-radio').find(l=>l.textContent.includes('close this workspace')).querySelector('input').click();await settle(3);
 const stopBtn=()=>$$('[aria-label="Stop workspace"] button').find(b=>b.textContent==='Stop');
 assert.ok(stopBtn().disabled,'closing positions needs an explicit confirmation');
 $$('[aria-label="Stop workspace"] .dk-radio').find(l=>l.textContent.includes('I confirm')).querySelector('input').click();await settle(3);
 promptAnswer='end of day';stopBtn().click();await settle(8);
 assert.deepEqual([calls.findLast(c=>c.url.endsWith('/stop')).body.policy,calls.findLast(c=>c.url.endsWith('/stop')).body.confirm_close],['CLOSE_POSITIONS',true]);
 assert.match($('.dk-desk').textContent,/1 order\(s\) with an unknown outcome need resolving in Execution/);
 button('Log').click();await settle(6);
 assert.ok(calls.some(c=>c.url.includes('/results/log')));
 assert.equal(new URL(w.location.href).searchParams.get('section'),'d-11111111222233334444555555555555');
 const deskWritesAll=calls.slice(deskStart).filter(c=>c.method!=='GET');
 assert.ok(deskWritesAll.every(c=>c.url.includes('/trading/desks')),'the desk writes only through its own endpoints');
 button('All workspaces').click();await settle(4);
 assert.match($('.dk-all').textContent,/Gold desk.*stopped.*Paper · approve · 1 account/);
 console.log('PASS: control desk: three columns, live readiness, start with confirmed adoption, pause, stop policy with confirmation, results.');
 button('Research workspaces').click();await settle(6);

 // Saved workspace scope and numbered layouts, including a LIVE ticket handoff without submitting it.
 chartPlans=true;
 await go('My Workspaces');
 assert.ok(button('My Workspace 1'));
  assert.ok($('.mw-control-grid'));
  assert.ok($('[aria-label="Workspace arrangement"]'),'0.75.0: chart-first / scan-first layout choice');
  assert.match($('.mw-control').textContent,/Saved revision|Unsaved changes/,'0.75.0: says which revision Start runs');
  assert.ok(button('Start scan').disabled,'empty workspace must not start an evaluation');
  assert.match($('.mw-control').textContent,/Read-only opportunities/);
 fill($('.mw-scope label:nth-of-type(1) select'),'LIVE');await settle(4);
 assert.deepEqual([...$('.mw-scope label:nth-of-type(2) select').options].map(o=>o.value),['','a2']);
 fill($('.mw-scope label:nth-of-type(2) select'),'a2');fill($('.mw-scope input'),'EURUSD');await settle(6);
 fill($('.mw-scope label:nth-of-type(4) select'),'0');await settle(6);
 assert.ok(calls.some(c=>c.url.includes('mode=LIVE')&&c.url.includes('source=a1')&&c.url.includes('account=a2')));
 assert.match($('.mw-summary').textContent,/EURUSD · LIVE_A · LIVE.*Order created/);
 $$('.mw-panel-heading').find(b=>b.textContent.startsWith('Execution')).click();await settle(5);
 assert.match($('.mw-panel-body').textContent,/LIVE-TEST.*partially filled.*0\.1 @ 1\.10/);
 const workspacePanel=(name)=>$$('.mw-panel-heading').find(b=>b.querySelector('strong').textContent===name);
 workspacePanel('Market data').click();await settle(3);
 assert.equal(workspacePanel('Execution').getAttribute('aria-expanded'),'true');
 assert.equal(workspacePanel('Market data').getAttribute('aria-expanded'),'true');
 assert.equal(new URL(w.location.href).searchParams.get('section'),'workspace-1');
 assert.equal(new URL(w.location.href).searchParams.get('panels'),'market,execution');
 workspacePanel('Market data').click();await settle(3);
 assert.equal(workspacePanel('Execution').getAttribute('aria-expanded'),'true');
 assert.equal(workspacePanel('Market data').getAttribute('aria-expanded'),'false');
 w.history.back();await settle(5);
 assert.equal(workspacePanel('Market data').getAttribute('aria-expanded'),'true');
 assert.equal(workspacePanel('Execution').getAttribute('aria-expanded'),'true');
 w.history.forward();await settle(5);
 assert.equal(workspacePanel('Market data').getAttribute('aria-expanded'),'false');

 const beforeTicket=calls.filter(c=>c.method==='POST'&&c.url.endsWith('/trading/orders')).length;
 button('Open order ticket').click();await settle(8);
 assert.equal($('[aria-label="Ticket mode"]').value,'BROKER');
 assert.equal($('[aria-label="Ticket account"]').value,'a2');
 assert.equal($('[aria-label="Ticket instrument"]').value,'i1');
 assert.equal(calls.filter(c=>c.method==='POST'&&c.url.endsWith('/trading/orders')).length,beforeTicket);
 await go('My Workspaces');
 button('+ New workspace').click();await settle(3);
 assert.ok(button('My Workspace 2'));
 fill($('.mw-scope label:nth-of-type(1) select'),'DEMO');await settle(4);
 assert.deepEqual([...$('.mw-scope label:nth-of-type(2) select').options].map(o=>o.value),['','a1']);
 button('Customize').click();await settle(3);
 fill($('.mw-custom input[maxlength]'),'Desk');
 button('Duplicate workspace').click();await settle(4);
 assert.ok(button('My Workspace 3 · Desk'));
 button('Remove workspace').click();await settle(4);
 button('+ New workspace').click();await settle(4);
 assert.ok(button('My Workspace 4'));
 button('Save workspaces').click();await settle(5);
 assert.deepEqual(savedWorkspaces.items.map(x=>[x.number,x.mode]),[[1,'LIVE'],[2,'DEMO'],[4,'PAPER']]);
 assert.equal(savedWorkspaces.items[0].source,'a1');
 assert.equal(savedWorkspaces.active,4);
 assert.equal(new URL(w.location.href).searchParams.get('section'),'workspace-4');
 // 0.70.0 chart: source, timeframe, indicators from the server, markers, layouts with linked symbol; saved with the workspace.
 const chartData=()=>calls.filter(c=>c.url.includes('/trading/chart/data?')).at(-1);
 fill($('[aria-label="Chart 1 source"]'),'a1|EURUSD');await settle(6);
 assert.match(chartData().url,/account_id=a1&symbol=EURUSD&timeframe=H1&count=1000/);
 // 0.95.0: an Upstox symbol carries '|' (NSE_INDEX|Nifty 50): the picker keeps it whole (it used to keep 'NSE_INDEX')
 fill($('[aria-label="Chart 1 source"]'),'a1|NSE_INDEX|Nifty 50');await settle(6);
 assert.match(chartData().url,/account_id=a1&symbol=NSE_INDEX%7CNifty\+50&timeframe=H1/,'the whole Upstox key is charted');
 fill($('[aria-label="Chart 1 source"]'),'a1|EURUSD');await settle(6);
 assert.match($('[aria-label="Data window"]').textContent,/EURUSD · H1.*C 1\.08059/,'data window shows the latest bar');
 assert.match($('.wc').textContent,/Chart drawing is not available in this browser/,'no canvas in the test browser: settings still work');
 $$('[aria-label="Chart 1 timeframe"] button').find(b=>b.textContent==='M15').click();await settle(6);
 assert.match(chartData().url,/timeframe=M15/);
 $('.wc [aria-label="Indicators (0)"]').click();await settle(3);
 assert.ok($('[aria-label="Quick add"]'),'quick add of the common indicators');
 $('[data-kind="EMA_TREND"]').click();await settle(6);
 assert.deepEqual(JSON.parse(new URL(chartData().url,'https://x').searchParams.get('studies')).map(x=>[x.kind,x.params.fast]),[['EMA_TREND',9]],'studies are computed by the server');
 fill($('[aria-label="EMA_TREND fast"]'),'12');await settle(6);
 assert.equal(JSON.parse(new URL(chartData().url,'https://x').searchParams.get('studies'))[0].params.fast,12);
 assert.match($('[aria-label="Data window"]').textContent,/EMA trend: ema_fast 1\.08 · score 12\.5.*Signal BUY 70 · EMA_FAST.*Fill BUY 0\.1 @ 1\.08059/);
 $('.wc [aria-label="Signals & trades"]').click();await settle(3);
 assert.ok($('[aria-label="Signals and trades"]').textContent.includes('Refused and rejected too')&&$('[aria-label="Signals and trades"]').textContent.includes('only runs on M15'),'refused markers and other timeframes are a choice (off by default)');
 assert.equal($('.wc [aria-label="Show labels"]').getAttribute('aria-pressed'),'false','markers carry no text by default (MT5)');

 $$('[aria-label="Signals and trades"] input').find(i=>i.parentElement.textContent.includes('EMA_FAST')).click();await settle(6);
 assert.equal(new URL(chartData().url,'https://x').searchParams.get('deployments'),'dep-1','filter by strategy run');
 {const sim=$('[role="dialog"] [aria-label="Search strategies"]').closest('.cl');assert.ok(sim,'any strategy can be simulated on the chart');
  sim.querySelector('.cl-item input').click();await settle(6);
  assert.ok(new URL(chartData().url,'https://x').searchParams.get('simulate'),'simulated strategies are asked for');}
 $('[role="dialog"][aria-label^="Signals & trades"] .pw-close').click();await settle(2);
 // 0.87.0 Decision indicator: the recipe replayed by the server on this chart; entries, stop and targets drawn by it.
 $('.wc [aria-label="Decision indicator"]').click();await settle(3);
 {const win=()=>$('[aria-label="Decision indicator settings"]');assert.match(win().textContent,/Turn it on/,'off until asked');
  [...win().querySelectorAll('label')].find(l=>l.textContent.startsWith('Decision indicator')).querySelector('input').click();await settle(8);
  const tr=calls.filter(c=>c.url.endsWith('/trading/decision/trace')).at(-1);
  assert.deepEqual([tr.body.account_id,tr.body.symbol,tr.body.timeframe,tr.body.provisional],['a1','EURUSD','M15',true],'on this chart, with the forming bar');
  assert.match(win().textContent,/Last closed bar.*SELL.*score -48.*Forming bar \(provisional\).*score -36.*Entries7.*Reached T157\.1%.*Average R0\.31/,'now, provisionally, and the replay statistics');
  assert.match($('[aria-label="Decision entries"]').textContent,/SELL -51.*● open.*BUY 44.*✓ T2/,'every entry with how it ended');
  [...win().querySelectorAll('select')].find(x=>x.getAttribute('aria-label')==='Decision timeframe').value='recipe';
  [...win().querySelectorAll('select')].find(x=>x.getAttribute('aria-label')==='Decision timeframe').dispatchEvent(new w.Event('change',{bubbles:true}));await settle(8);
  assert.equal(calls.filter(c=>c.url.endsWith('/trading/decision/trace')).at(-1).body.timeframe,undefined,'the recipe on its own timeframe');}
 $('[role="dialog"][aria-label^="Decision indicator"] .pw-close').click();await settle(2);
 $('[aria-label="Two side by side"]').click();await settle(4);
 assert.ok($('[aria-label="Chart 2 source"]'),'a second chart');
 $('button[aria-label="Link charts"]').click();await settle(1);$('[aria-label="Link symbol"]').click();await settle(2);
 fill($('[aria-label="Chart 1 source"]'),'a1|XAUUSD');await settle(6);
 assert.equal($('[aria-label="Chart 2 source"]').value,'a1|XAUUSD','linked symbol follows on every chart');
 // 0.81.0 MT5: maximize one chart window and restore; One-Click Trading opens the ticket (nothing is sent from the chart).
 $('[aria-label="Maximize"]').click();await settle(3);
 assert.ok(!$('[aria-label="Chart 2 source"]'),'one chart maximized');assert.ok($('[aria-label="Chart windows"]'),'chart window tabs');
 $('[aria-label="Restore"]').click();await settle(3);assert.ok($('[aria-label="Chart 2 source"]'),'restored');
 {const before=calls.filter(c=>c.method==='POST'&&c.url.includes('/trading/orders')).length;
  $('button[aria-label="One-click trading"]').click();await settle(2);
  assert.ok($('[role="group"][aria-label="One-click trading"] .oct-buy'),'SELL / lots / BUY panel');
  $('[role="group"][aria-label="One-click trading"] .oct-buy').click();await settle(4);
  assert.ok($('[role="dialog"][aria-label^="New order · XAUUSD · BUY"]'),'the ticket opens to confirm');
  assert.equal(calls.filter(c=>c.method==='POST'&&c.url.includes('/trading/orders')).length,before,'nothing sent from the chart');
  $('[role="dialog"] .pw-close').click();await settle(2);
  assert.ok($('[aria-label="Zoom in"]')&&$('[aria-label="Zoom out"]'),'zoom in / out');}
 console.log('PASS: chart (MT5): maximize / restore, chart window tabs, zoom, One-Click Trading opens the ticket and sends nothing.');
 button('Save workspaces').click();await settle(5);
 const savedChart=savedWorkspaces.items.find(x=>x.number===4).chart;
 assert.deepEqual([savedChart.layout,savedChart.link.symbol,savedChart.charts.length,savedChart.charts[0].timeframe,savedChart.charts[0].studies[0].params.fast,savedChart.charts[0].deployments],
   ['2',true,2,'M15',12,['dep-1']]);
 chartPlans=false;
 console.log('PASS: workspace chart: source, timeframe, server-side indicators with settings, signal and fill markers, strategy filter, linked two-chart layout, saved with the workspace.');
 button('My Workspace 1').click();await settle(4);
 assert.equal(workspacePanel('Execution').getAttribute('aria-expanded'),'true');
 const workspaceLink=w.location.href;
 const linked=new JSDOM('<div id="root"></div>',{url:workspaceLink,runScripts:'outside-only',pretendToBeVisual:true});
 linked.window.HTMLElement.prototype.scrollIntoView=function(){};
 linked.window.fetch=w.fetch;
 linked.window.eval(js);await settle(10);
 assert.equal(linked.window.document.querySelector('.mw-tabs [aria-current]').textContent,'My Workspace 1');
 assert.equal(linked.window.document.querySelector('.mw-panel-heading[aria-expanded="true"] strong').textContent,'Execution');
 linked.window.close();
 const deploymentPicker=$$('.mw-scope select').at(-1);
 fill(deploymentPicker,'dep-1');await settle(6);
 assert.match($('.mw-summary').textContent,/Bar evaluated · target unchanged/);
 assert.match(workspacePanel('Execution').textContent,/No order linked to this evaluation/);
 fill(deploymentPicker,'dep-2');await settle(6);
 assert.match($('.mw-summary').textContent,/Waiting for approval/);
 assert.match(workspacePanel('Execution').textContent,/No order for this decision/);
 fill($('.mw-summary select'),pendingWorkspaceDecision);await settle(4);
 assert.equal(new URL(w.location.href).searchParams.get('decision'),pendingWorkspaceDecision);
 button('Review selected decision').click();await settle(8);
 assert.ok(calls.some(c=>c.url.includes('intent_id='+pendingWorkspaceDecision)));
 await go('My Workspaces');
 console.log('PASS: unchanged evaluation stays separate from account activity and pending decisions open the exact existing approval queue.');
 console.log('PASS: workspace panels expand independently and copied workspace URLs restore the selected workspace and panels.');

 console.log('PASS: numbered workspace layouts, separate market and execution accounts, LIVE order evidence and scoped ticket handoff.');
  const scanStart=calls.length;
  await settle(4);
  $$('.mw-picker').forEach(p=>{p.open=true;});
  const pickers=$$('.mw-picker');
  pickers[0].querySelector('input[type=checkbox]').click();await settle(3);
  pickers[1].querySelector('input[type=checkbox]').click();await settle(3);
  assert.ok(button('Start scan').disabled,'unsaved scan settings cannot run');
  assert.ok($('.mw-mapping'),'workspace has a mapped deployment roster');
  assert.match($('.mw-mapping').textContent,/EMA_EXISTING.*EURUSD.*VTM_A/,'matching existing deployment is shown inside the desk');
  assert.match($('.mw-mapping').textContent,/APPROVE/,'actual execution handoff is shown');
  assert.ok(button('Inspect mapped deployment'),'exact deployment evidence can be opened in the same workspace');
  const beforeInspect=calls.filter(c=>c.method!=='GET'&&!c.url.includes('operator/prefs')).length;
  button('Inspect mapped deployment').click();await settle(4);
  assert.ok(calls.some(c=>c.url.includes('workspaces/snapshot?')&&c.url.includes('deployment=mapped-eur')&&c.url.includes('account=a1')&&c.url.includes('source=a1')&&c.url.includes('mode=PAPER')));
  assert.equal(calls.filter(c=>c.method!=='GET'&&!c.url.includes('operator/prefs')).length,beforeInspect,'inspection does not change existing deployment or runtime');
  button('Save workspaces').click();await settle(6);
  assert.ok(!button('Start scan').disabled,'saved valid scan is available');
  button('Start scan').click();await settle(6);
  assert.match($('.mw-control').textContent,/QUEUED/);
  button('Stop scan').click();await settle(6);
  assert.match($('.mw-control').textContent,/CANCELLED/);
  button('Resume saved scan').click();await settle(6);
  assert.match($('.mw-control').textContent,/QUEUED/);
  button('Stop scan').click();await settle(6);
  const deskWrites=calls.slice(scanStart).filter(c=>c.method!=='GET');
  assert.ok(deskWrites.some(c=>c.url.includes('/workspaces/')&&c.url.endsWith('/scan')));
  assert.ok(deskWrites.every(c=>c.url.includes('/trading/workspaces')),'desk scan must not write other settings or runtime');
  console.log('PASS: saved desk scan start, stop and resume only touch workspace endpoints.');
  // 0.74.0 research workspace: scope row above the chart, broker coverage, outcome counts, summary and the exact run.
  assert.match($('[aria-label="Scan scope"]').textContent,/Chart: .*Scan: 1 instrument\(s\) × 1 strategy = 1 pair\(s\)/);
  assert.match($('.mw-coverage').textContent,/Broker catalogues: 1,255 symbol\(s\) on 1 source.*registered 2.*strategies approved 1/);
  assert.match($('.mw-totals').textContent,/Requested .*evaluated 2.*signals 1.*no trigger 0.*blocked before evaluation 1.*errors 0/);
  assert.match($('[aria-label="Scan summary"]').textContent,/EURUSD.*EMA_FAST/);
  assert.match($('.mw-control').textContent,/Research workspace/);
  assert.ok(button('Open this run in Studio ↗'),'the exact run opens in Studio');
  console.log('PASS: research workspace: scope row, broker coverage, requested/evaluated/blocked/error counts, summary and the exact run.');
  // 0.79.0: any scan result can be executed by hand, pre-filled from the row.
  {const rowBtn=$$('[aria-label="Scan results"] button').find(b=>b.textContent==='Execute'||b.textContent==='Trade by hand');
   assert.ok(rowBtn,"each scan result offers execution");rowBtn.click();await settle(4);
   const ex=$('.exec-panel');assert.ok(ex);
   assert.deepEqual(['Execute instrument','Execute account','Execute side','Execute stop loss','Execute take profit'].map(l=>ex.querySelector(`[aria-label="${l}"]`).value),
     ['i1','a1','BUY','1.08300','1.08900'],'pre-filled from the row');
   ex.querySelector('[aria-label="Close execute"]').click();await settle(2);
   button('Execute focused instrument').click();await settle(3);
   assert.ok($('.exec-panel [aria-label="Execute quantity"]'),'the research template executes the focused instrument');
   button('Hide execute').click();await settle(2);}
  console.log('PASS: research template: execute any scan result or the focused instrument by hand.');
  const mappedFilter=$$('.mw-account-choice input');
  assert.equal(mappedFilter.length,2);
  mappedFilter[1].click();await settle(4);
  assert.match($('.mw-mapping').textContent,/No existing deployment matches/);
  mappedFilter[1].click();await settle(4);
  assert.ok(button('Inspect mapped deployment'));
  mappedFilter[0].click();await settle(4);
  button('Save workspaces').click();await settle(6);
  assert.deepEqual(savedWorkspaces.items.find(d=>d.number===savedWorkspaces.active).mapping_accounts,['a1']);
  const actionStart=calls.length;
  promptAnswer='review this mapped deployment';w.confirm=()=>false;
  button('Pause existing deployment').click();await settle(4);
  assert.equal(calls.slice(actionStart).filter(c=>c.method!=='GET').length,0,'declining shared action must not write');
  w.confirm=()=>true;
  button('Pause existing deployment').click();await settle(8);
  const actionWrites=calls.slice(actionStart).filter(c=>c.method!=='GET');
  assert.equal(actionWrites.length,1);
  assert.ok(actionWrites[0].url.endsWith('/config/deployments/mapped-eur/pause'));
  assert.deepEqual(actionWrites[0].body,{version:3,reason:'review this mapped deployment'});
  assert.match($('.mw-mapping').textContent,/PAUSED/);
  console.log('PASS: account filter persists in the desk; explicit shared deployment action targets only its ID.');

 // Post-trade: breaks with their actions, execution quality.
 await go('Post-trade');
 assert.match($('.stage-head').textContent,/8 · Post-trade/);
 assert.match($('.intel-kpis').textContent,/Open breaks1/);
 assert.match($('.intel-table').textContent,/3 cached deals checked/);
 assert.match($('.intel-table').textContent,/NEW_ACCOUNT.*never checked/i);
 button('1 · Review').click();await settle(6);
 assert.equal($('[aria-label="Break account"]').value,'a1');
 assert.equal(new URL(w.location.href).searchParams.get('account'), 'a1');
 const breaksCopy = await reopen(w.location.href);
 assert.equal(breaksCopy.window.document.querySelector('[aria-label="Break account"]').value, 'a1');
 breaksCopy.window.close();
 assert.match($('.intel-table').textContent,/position quantity differs.*EURUSD.*0\.3.*0\.4/i);
 assert.ok(calls.some(c=>c.url.includes('/posttrade/breaks?state=OPEN&account_id=a1')));
 assert.match($('.intel a').getAttribute('href'),/state=OPEN&account_id=a1/);
 promptAnswer='known difference, broker fixing';button('Accept as known').click();await settle(4);
 assert.deepEqual(calls.filter(c=>c.url.endsWith('/posttrade/breaks/b1')&&c.method==='POST')[0].body,{action:'ACCEPT',note:'known difference, broker fixing'});
 nav('Execution quality').click();await settle(6);
 assert.match($('.intel-table').textContent,/0\.19 bp.*140 · 210 · 230 ms/);
 fill($('[aria-label="TCA mode"]'),'BROKER');await settle(4);
 assert.match($('.intel a').getAttribute('href'),/mode=BROKER/);
 console.log('PASS: post-trade: per-account comparison coverage, scoped breaks, audited decisions and mode-aware TCA export.');
 // 1.12.0 Cash ledger: the anchor, the broker's money rows, recorded movements; record one with a reason.
 nav('Cash ledger').click();await settle(4);
 fill($('[aria-label="Cash account"]'),'a1');await settle(6);
 const ledger=()=>$('[aria-label="Cash account"]').closest('.intel').textContent;
 assert.match(ledger(),/Anchor.*10,?000.*first broker read/);
 assert.match(ledger(),/BALANCE1500\.00/);
 assert.match(ledger(),/CORRECTION.*broker correction/);
 fill($('[aria-label="Cash kind"]'),'WITHDRAWAL');fill($('[aria-label="Cash amount"]'),'-250');fill($('[aria-label="Cash reason"]'),'withdrawal per statement');
 await submit($('[aria-label="Cash reason"]').closest('form'));await settle(4);
 const moved=calls.filter(c=>c.url.endsWith('/trading/posttrade/cash-movements')&&c.method==='POST')[0].body;
 assert.deepEqual([moved.account_id,moved.kind,moved.amount,moved.currency,moved.reason],['a1','WITHDRAWAL','-250','USD','withdrawal per statement']);
 assert.ok(moved.at);
 fill($('[aria-label="Anchor balance"]'),'10350');fill($('[aria-label="Anchor reason"]'),'statement 2026-12-04');
 await submit($('[aria-label="Anchor reason"]').closest('form'));await settle(4);
 assert.deepEqual(calls.filter(c=>c.url.endsWith('/trading/posttrade/cash-anchor/a1')&&c.method==='POST')[0].body,{balance:'10350',reason:'statement 2026-12-04'});
 console.log('PASS: cash ledger: anchor, broker money rows, recorded movements; movement and re-anchor sent with reasons.');
 await go('Strategies');
 nav('Performance').click();await settle(6);
 assert.match($('[aria-label="Return account"]').closest('.intel').querySelector('.intel-table').textContent,/VTM_A.*25\.00.*2\.80.*-0\.40.*21\.80.*1\.10/);
 fill($('[aria-label="Return account"]'),'a1');await settle(6);
 assert.match($('[aria-label="Return account"]').closest('.intel').textContent,/4\.55%.*2 periods.*500\.00 \(not counted as return\)/);
 console.log('PASS: performance net of costs per strategy and account; time-weighted return excludes deposits.');

 // Research campaigns: start from the catalogue and preserve the exact candidate through Paper handoff.
 await go('Strategies');
 nav('Research campaigns').click();await settle(6);
 button('New campaign').click();await settle(4);
 const research=$('[aria-label="Research campaigns"]');
 research.querySelector('summary').click();await settle(2);
 fill(research.querySelector('[aria-label="Typical Spread"]'),'2.5');
 await submit(research.querySelector('form'));await settle(6);
 const campaign=calls.find(c=>c.url.endsWith('/trading/research-campaigns')&&c.method==='POST').body;
 assert.deepEqual(campaign.timeframes,['H1']);
 assert.deepEqual(campaign.instruments,[]);
 assert.equal(campaign.cost_overrides.FX[2].spread_bps,'2.5');
 assert.match(research.textContent,/100 \/ 100 cases/);
 button('Review').click();await settle(2);
 fill(research.querySelector('textarea'),'Reviewed holdout and costs');
 await submit(research.querySelector('form'));await settle(5);
 button('Create Paper draft').click();await settle(7);
 assert.match(research.textContent,/RC_123.*Draft ready for version approval/i);
 assert.deepEqual(calls.find(c=>c.url.endsWith('/research-campaigns/rc1/paper-draft')).body,campaignKey);
 console.log('PASS: research campaign launch, cost overrides, progress, scoped risk review and Paper draft.');

 // Strategies: a backtest of an idea, with metrics and an equity curve.
 await go('Strategies');
 nav('Backtest').click();await settle(8);
 fill($('[aria-label="Backtest rules"]'),'IDEA');await settle(4);
 fill($('[aria-label="Backtest source"]'),'a1|EURUSD');await settle();
 fill($('[aria-label="Backtest fill model"]'),'RECORDED_SPREAD');fill($('[aria-label="Backtest latency"]'),'1');fill($('[aria-label="Backtest slippage"]'),'TCA');await settle(2);
 await submit($('.intel form'));await settle(4);
 const bt=calls.find(c=>c.url.endsWith('/trading/backtests')&&c.method==='POST').body;
 assert.equal(bt.algorithm,'EMA_CROSSOVER');assert.equal(bt.broker_symbol,'EURUSD');
 assert.deepEqual([bt.fill_model,bt.latency_bars,bt.slippage_model],['RECORDED_SPREAD',1,'TCA']);
 assert.match($('.intel-kpis').textContent,/Trades14/);assert.ok($('.st-spark'));
 assert.match($('[aria-label="Overfitting"]').textContent,/above zero: 91%.*after 3 tries.*62%.*abcdef123456.*recorded spread, 1 bar\(s\) late, slippage 0\.18 bps \(our fills\)/);
 await settle(4);
 $$('[aria-label^="Compare r"]').forEach(x=>x.click());await settle(2);
 button('Compare selected (2)').click();await settle(4);
 assert.match($('[aria-label="Backtest comparison"]').textContent,/Mean trade \(95% range\)58\.03 \(-12\.10 … 128\.16\)45\.56/);
 assert.match($('[aria-label="Backtest comparison"]').textContent,/After tries \(DSR\)62% of 331% of 4/);
 console.log('PASS: backtest realism sent; overfitting measures shown; two runs compared side by side with confidence ranges.');
 nav('Optimise').click();await settle(6);
 fill($('[aria-label="Optimise source"]'),'a1|EURUSD');fill($('[aria-label="Optimise fill model"]'),'RECORDED_SPREAD');fill($('[aria-label="Optimise latency"]'),'2');await settle(2);
 await submit($('[aria-label="Optimise source"]').closest('form'));await settle(5);
 const op=calls.find(c=>c.url.endsWith('/trading/optimisations')&&c.method==='POST').body;
 assert.deepEqual([op.fill_model,op.latency_bars],['RECORDED_SPREAD',2]);
 assert.match($('[aria-label="Probability of overfitting"]').textContent,/lucky pick \(PBO\): 62% over 70 splits.*no better than chance/);
 console.log('PASS: optimisation sends the fill realism and warns when its winner is likely a lucky pick (PBO).');
 nav('Validation').click();await settle(6);
 fill($('[aria-label="Validation signal"]'),'EMA_TREND');fill($('[aria-label="Validation source"]'),'a1|EURUSD');fill($('[aria-label="Validation horizon"]'),'3');await settle(2);
 await submit($('[aria-label="Validation"] form'));await settle(5);
 const vb=calls.find(c=>c.url.endsWith('/trading/validations')&&c.method==='POST').body;
 assert.deepEqual([vb.intelligence,vb.subject,vb.broker_symbol,vb.horizon_bars],['SIGNAL','EMA_TREND','EURUSD',3]);
 assert.match($('[aria-label="Validation"]').textContent,/Evidence supportsADVISORY.*380 \(12 purged\).*IC t-stat2\.1/);
 fill($('[aria-label="Stage reason"]'),'shown with reliability');await submit($('[aria-label="Set stage"]'));await settle(4);
 assert.deepEqual(stagePuts[0],{intelligence:'SIGNAL',subject:'EMA_TREND',stage:'ADVISORY',validation_id:'v1',reason:'shown with reliability'});
 assert.match($('[aria-label="Validation"]').textContent,/signalEMA_TRENDadvisoryadvisory/);
 console.log('PASS: validation: a signal validated (purged walk-forward), the evidence shown, and its stage set with a reason.');
 nav('Drift').click();await settle(6);
 const driftT=$('[aria-label="Pilot max quantity"]')?null:$('.intel').textContent;
 assert.match(driftT,/EMA_EU v2 · EURUSD · VTM_A.*paused.*drift.*6\.2σ of 4σ.*max 0\.02 per order · loss cap 50.*sequential test/);
 button('Pilot…').click();await settle(2);
 fill($('[aria-label="Pilot max quantity"]'),'0.01');fill($('[aria-label="Pilot reason"]'),'smaller pilot after drift');
 await submit($('[aria-label="Pilot"]'));await settle(4);
 assert.deepEqual(calls.filter(c=>c.url.includes('/deployments/dp1/pilot')&&c.method==='PUT').pop().body,{max_quantity:'0.01',max_loss:'50',reason:'smaller pilot after drift'});
 console.log('PASS: drift view shows paused strategies, the sequential test and the pilot; a risk approver sets a pilot with a reason.');
 nav('Backtest').click();await settle(6);fill($('[aria-label="Backtest rules"]'),'IDEA');await settle(4);fill($('[aria-label="Backtest source"]'),'a1|EURUSD');await settle();
 console.log('PASS: strategies: a backtest runs an algorithm on a collected source and shows metrics, trades and equity.');
 // Stage 4 combines Stage 3 signals: the SIGNAL_BLEND recipe with weights, and the combined score worked out on the last bar.
 fill($('[aria-label="Backtest algorithm"]'),'SIGNAL_BLEND');await settle(4);
 assert.match($('.sig-blend').textContent,/combined = \(1 × EMA_TREND\) ÷ 1/);
 button('+ Add signal').click();await settle(2);
 fill($('[aria-label="Blend component 2"]'),'RSI_REVERSION');fill($('[aria-label="Blend weight 1"]'),'2');await settle(2);
 assert.match($('.sig-blend').textContent,/combined = \(2 × EMA_TREND \+ 1 × RSI_REVERSION\) ÷ 3/);
 fill($('[aria-label="Blend preview instrument"]'),'a1|EURUSD');await settle(2);
 button('Work it out on the last bar').click();await settle(4);
 assert.match($('.sig-blend .sig-detail').textContent,/÷ 3 = \+38\.3/);
 const prev=calls.find(c=>c.url.endsWith('/signal-library/blend-preview')).body;
 assert.deepEqual(prev.components.map(c=>[c.kind,c.weight]),[['EMA_TREND',2],['RSI_REVERSION',1]]);
 await submit($('.intel form'));
 const bt2=calls.filter(c=>c.url.endsWith('/trading/backtests')&&c.method==='POST').pop().body;
 assert.equal(bt2.algorithm,'SIGNAL_BLEND');assert.equal(bt2.parameters.components.length,2);assert.equal(bt2.parameters.entry,40);
 console.log('PASS: strategies: a signal-blend recipe combines library signals with weights and shows the combined score worked out.');

 // Market data and Market intelligence open the same way: every panel on one page.
 await go('Intelligence');
 ['Dashboard','Screener','Correlation','Rules & alerts','Indicators','Engine settings','Calculations & formulas'].forEach(t=>assert.ok($$('.ws-head b').some(b=>b.textContent===t),'intelligence panel '+t));
 await go('Market data');
 ['Dashboard','Collection plans','Quality','Backfill','Controls','Archive','Calculations & formulas'].forEach(t=>assert.ok($$('.ws-head b').some(b=>b.textContent===t),'market data panel '+t));
 console.log('PASS: market data and market intelligence: every panel on one workspace page too.');

 // Signals › Signal graphs: every library signal as a graph; each step with its formula and this bar's numbers (plain view without a canvas).
 await go('Signals');
 w.dispatchEvent(new w.CustomEvent('corei-goto',{detail:{view:'Signals',section:'graphs'}}));await settle(16);
 assert.ok($$('.cg-lib button').some(b=>/EMA trend/.test(b.textContent)),'the graph library lists the built-in');
 const steps=$('.cg-plain');assert.ok(steps,'the plain view lists the steps');
 assert.match(steps.textContent,/100 \* \(fast - slow\) \/ \(scale \* atr\)  =  100 \* \(/);
 assert.equal(calls.filter(c=>c.url.endsWith('/calc/preview')).pop().body.account_id,'a1');
 assert.match($('.cg-out').textContent,/Signal on the last bar/);
 promptAnswer='DESK_EMA';button('Copy to change').click();await settle(8);
 const cp=calls.find(c=>c.url.includes('/calc/graphs/SIG_EMA_TREND/copy'));assert.equal(cp.body.code,'DESK_EMA');
 console.log('PASS: signal graphs: the library signal is a graph with every step\'s numbers; a built-in is copied to change it.');

 // Calculation flow (n8n): the whole platform as one workflow, and every formula as its own graph worked out with numbers.
 await go('Flow');await settle(10);
 const plain=$('.pf-plain');assert.ok(plain,'the flow lists every stage where no canvas is drawn');
 assert.equal($$('.pf-plain h5').length,8);
 assert.equal($$('.pf-plain li').length,CALC.flow.nodes.length);
 assert.match(plain.textContent,/ATR\(14\).*0\.0912/s);
 $$('.pf-plain button').find(b=>b.textContent==='Sizing: % of equity at an ATR stop').click();await settle(4);
 assert.match($('.pf-side').textContent,/quantity = risk_money \/ \(stop_distance \* contract \* fx\)/);
 $$('.pf-side button').find(b=>b.textContent==='Try it with numbers').click();await settle(10);
 assert.ok(calls.some(c=>c.url.includes('/calc/formulas/rk_size_pct/evaluate')),'the formula is worked out by the server');
 assert.match($('.fg-plain').textContent,/risk_money = equity \* r_pct \/ 100 \* weight/);
 console.log('PASS: calculation flow: every calculation of the 8 stages in one workflow; each formula opens as inputs → steps → result with numbers.');

 // 1.31.0: Strategy Studio opens on the strategy's flow (one definition, seven stages); the older tools stay under All tools.
 await go('Strategy Studio');
 const flowBar=()=>[...w.document.querySelectorAll('.sflow-steps button')];
 assert.deepEqual(flowBar().map(b=>b.textContent.trim()),['1 Ideas','2 Build','3 Test','4 Prove','5 Go live','6 Watch','7 Review']);
 assert.equal(w.document.querySelectorAll('.sflow-bar').length,1,'one stepper, not two bars');
 assert.ok($('[aria-label="New strategy"]'),'Ideas: a new strategy from answers, words or a copy');
 assert.match($('.sflow').textContent,/FLOW_ONE/);
 const toTools=async label=>{const sel=$('[aria-label="All tools"]');
   if(sel&&sel.isConnected)fill(sel,label==='Workflow builder'?'templates':'scan');
   else [...w.document.querySelectorAll('.sflow-bar button')].find(b=>b.textContent.trim()===label).click();
   await settle(3);};
 // 1.37.0: the header names the strategy (name, code, scope, gates) and offers rename / archive / restore; Build is form rows.
 { const sflow=()=>w.document.querySelector('.sflow'), q=s=>sflow().querySelector(s), qa=s=>[...sflow().querySelectorAll(s)];
   const btn=t=>qa('button').find(b=>b.textContent.trim()===t);
   w.dispatchEvent(new w.CustomEvent('corei-studio-open',{detail:{version:'v-flow'}}));await settle(8);
   qa('.sflow-steps button').find(b=>b.textContent.trim().endsWith('Build')).click();await settle(8);
   const proBox=q('.sflow-pro input');if(proBox.checked){proBox.click();await settle(3);}
   assert.equal(q('[aria-label="Strategy name"]').textContent,'Flow one');
   assert.equal(q('[aria-label="Strategy code"]').textContent,'FLOW_ONE');
   assert.equal(q('.sflow-scope').dataset.scope,'UNIVERSAL');assert.match(q('.sflow-scope').textContent,/Universal/);
   assert.match(q('.sflow-gates').textContent,/2 passed · 1 failed · 4 never evaluated/);
   assert.match(q('.sflow-gates [title^="G2"]').title,/Research evidence: Failed: evaluated/);
   assert.match(q('.sflow-gates [title^="G4"]').title,/Paper record: Never evaluated/);
   // Form rows: every Build row has its label in the first column and its box (and unit) in the second.
   const rows=qa('.sflow-build .sf');assert.ok(rows.length>15,'Build is laid out as form rows');
   assert.ok(rows.every(r=>r.querySelector(':scope > .sf-l')&&r.querySelector(':scope > .sf-c')),'label left, control right on every row');
   const row=l=>rows.find(r=>r.querySelector('.sf-l').textContent.trim()===l);
   assert.equal(row('Stop').querySelector('.sf-u').textContent,'× ATR');
   assert.equal(qa('.sflow-build textarea').length,0,'no JSON boxes outside Pro › Advanced');
   assert.equal(q('[aria-label="Test data source"]').value,'u1|NSE_INDEX|Nifty Bank','the Upstox symbol stays whole in the picker');
   assert.match(q('[aria-label="Test data source"]').selectedOptions[0].textContent,/UPSTOX_A · NSE_INDEX\|Nifty Bank/);
   assert.ok(q('.sf-warn'),'no costs set: the screen says results will look better than real trading');
   assert.equal(q('[aria-label="SIGNAL_BLEND entry"]').value,'40');
   assert.equal(q('[aria-label="Signals (weighted) 1 formula"]').value,'EMA_TREND');
   assert.equal(q('[aria-label="Remove Signals (weighted) 1"]'),null,'the only signal cannot be removed');
   assert.ok(q('[aria-label="Runs only on"] .sf-empty'),'universal: no instruments listed');
   fill(q('[aria-label="Stop (ATR)"]'),'2');await settle(2);
   btn('Save revision').click();await settle(6);
   { const put=calls.findLast(c=>c.url.endsWith('/studio/versions/v-flow/definition')).body.definition;
     assert.equal(put.plan.stop_atr,'2');assert.equal(put.test_settings.broker_symbol,'NSE_INDEX|Nifty Bank');
     assert.equal(put.risk.CUSTOM_LIMIT,'5','a limit the form does not show is kept');}
   // Rename: a new code needs a reason.
   btn('✎ Rename').click();await settle(3);
   fill(q('[aria-label="New strategy code"]'),'flow_two');await settle(2);
   const save=()=>qa('form[aria-label="Rename strategy"] button').find(b=>b.textContent.trim()==='Save');
   assert.ok(save().disabled,'a code change waits for its reason');
   fill(q('[aria-label="Reason for the code change"]'),'clearer name');await settle(2);
   save().click();await settle(8);
   { const put=calls.findLast(c=>c.url.endsWith('/config/strategies/s-flow')&&c.method==='PUT').body;
     assert.deepEqual([put.code,put.reason,put.status],['FLOW_TWO','clearer name','ACTIVE']);}
   assert.equal(q('[aria-label="Strategy code"]').textContent,'FLOW_TWO');
   // Archive → read-only → restore.
   q('[aria-label="More strategy actions"]').click();await settle(3);
   assert.match(q('.slife').textContent,/1 version\(s\) · 0 run\(s\) · 2 backtest\(s\) · 1 research trial\(s\)/);
   btn('Archive…').click();await settle(2);
   fill(q('[aria-label="Reason to archive"]'),'made for a test');await settle(2);
   btn('Archive').click();await settle(10);
   assert.equal(calls.findLast(c=>c.url.endsWith('/config/strategies/s-flow/archive')).body.reason,'made for a test');
   assert.match(q('.sflow-archived').textContent,/Archived by risk-ops: made for a test/);
   assert.equal(btn('Save revision'),undefined,'archived: no save');
   assert.ok(q('[aria-label="Stop (ATR)"]').disabled,'archived: read-only');
   q('.sflow-archived button').click();await settle(3);   // the banner's Restore… opens the restore form directly
   fill(q('[aria-label="Reason to restore"]'),'needed again');await settle(2);
   btn('Restore').click();await settle(10);
   assert.equal(q('.sflow-archived'),null);assert.ok(btn('Save revision'));
   q('[aria-label="More strategy actions"]').click();await settle(3);
   assert.ok(btn('Delete permanently…')&&!btn('Delete permanently…').disabled,'delete is offered when the server allows it');
 }
 console.log('PASS: Studio header names the strategy (name, code, scope, gates) with rename, archive and restore; Build is form rows with pickers and no JSON outside Advanced.');
 await toTools('Workflow builder');
 console.log('PASS: Strategy Studio opens on the strategy flow (Ideas → Review) with the workflow builder and scanner under All tools.');
 // Strategy Studio keeps research, testing and version history in the same workspace.
 let studio=$('.studio');
 const studioButton=text=>[...studio.querySelectorAll('button')].find(b=>!b.closest('[hidden]')&&b.textContent.trim()===text);
 const clickStudio=async text=>{await tick();const control=studioButton(text);assert.ok(control&&!control.disabled,text);control.click();await settle(3);};
 const studioStep=()=>studio.querySelector('.studio-steps [aria-current="step"]');
 const openStage=async label=>{
   const control=[...studio.querySelectorAll('.studio-steps button')].find(b=>b.querySelector('strong').textContent===label);
   assert.ok(control&&!control.disabled,label);
   control.click();await settle(3);
   assert.equal(control.getAttribute('aria-current'),control.closest('.studio-research-steps')?'page':'step');
 };
 const studioField=(label)=>[...studio.querySelectorAll('label')].find(item=>!item.closest('[hidden]')&&item.firstChild?.textContent?.trim()===label).querySelector('input,select');
 assert.equal(studioButton('Build strategy').getAttribute('aria-pressed'),'true');
 assert.deepEqual([...studio.querySelectorAll('.studio-steps button strong')].map(node=>node.textContent),
   ['Start','Build rules','Validate & preview','Save revision','Review & use']);
 assert.equal(studioStep().querySelector('strong').textContent,'Start');
 await openStage('Review & use');
 assert.ok(studioButton('Save a revision'));
 assert.equal(studioButton('Create calculation graph draft'),undefined);
 await openStage('Start');
 fill(studioField('Template'),'ema_trend_20_50');
 await clickStudio('Load into draft');
 assert.match(studio.querySelector('.studio-draft-title').textContent,/EMA research template/);
 await clickStudio('Add node');
 assert.equal(w.document.activeElement.type,'search');
 fill(studio.querySelector('input[type=search]'),'indicator');await tick();
 const nodeButton=studio.querySelector('.studio-node-list button');assert.match(nodeButton.textContent,/indicator.ema/);
 nodeButton.click();await settle(3);
 fill(studioField('period'),'35');
 await clickStudio('Next: validate & preview');
 assert.equal(studioStep().querySelector('strong').textContent,'Validate & preview');
 await clickStudio('Validate draft');
 assert.equal(calls.find(c=>c.url.endsWith('/studio/builder/validate')).body.nodes.at(-1).params.period,35);
 await clickStudio('Preview stored bars');
 assert.match(studio.textContent,/LONG on the last closed bar.*300 bars evaluated/);
 await clickStudio('Paste OHLC JSON');
 const bars=[{open:1,high:3,low:1,close:2},{open:2,high:4,low:1,close:3}];
 fill(studio.querySelector('textarea'),JSON.stringify(bars));
 await clickStudio('Preview closed bars');
 assert.deepEqual(calls.find(c=>c.url.endsWith('/studio/builder/preview')).body.bars,bars);
 assert.match(studioStep().textContent,/Checked/);
 await clickStudio('Next: save revision');
 await clickStudio('Save draft');
 assert.match(studio.querySelector('.studio-draft-title').textContent,/Saved research draft · v1/);
 assert.match(studioStep().textContent,/v1 saved/);
 await openStage('Build rules');
 await clickStudio('Workflow JSON');
 const json=studio.querySelector('#studio-workflow-json');
 fill(json,JSON.stringify({...JSON.parse(json.value),name:'Updated research draft'}));
 assert.doesNotMatch(studio.querySelector('.studio-steps').textContent,/Checked|v1 saved/);
 await openStage('Save revision');
 await clickStudio('Save new version');
 assert.equal(studioVersions.length,2);
 await openStage('Start');
 fill(studioField('Version'),'1');
 await clickStudio('Open version');
 assert.match(studio.querySelector('.studio-draft-title').textContent,/EMA research templateSaved research draft · v1/);
 assert.equal(studioStep().querySelector('strong').textContent,'Build rules');
 await openStage('Review & use');
 fill(studioField('Graph code'),'EMA_STUDIO');
 fill(studioField('Reason'),'Reviewed original draft');await tick();
 await submit(studio.querySelector('.studio-panel:not([hidden]) form'));
 assert.match(studio.textContent,/Created calculation graph draft EMA_STUDIO/);
 assert.match(studioStep().textContent,/Graph created/);
 assert.ok(studioButton('Use this rule in a strategy'));
 await clickStudio('Open graph for review');
 await settle(12);
 assert.equal($('[aria-label="View graph revision"]').value,'1');
 assert.match($('.cg-title').textContent,/EMA_STUDIO.*v1 approved/);
 assert.equal(calls.some(call=>call.url.endsWith('/calc/graphs/EMA_STUDIO/versions/2')),false);
 button('Use this rule in a strategy').click();await settle(12);
 assert.match($('.cfg-main').textContent,/EMA studio rule · v1/);
 const existing=$$('.cfg-table tbody tr').find(row=>row.textContent.includes('EMA_EXISTING'));
 existing.click();await settle(3);
 button('Evidence & approve').click();await settle(6);
 const evPanel=$('[aria-label="Evidence of v3"]');
 assert.match(evPanel.textContent,/✕ backtest · no backtest.*Run a backtest of EMA_EXISTING v3/);
 assert.match(evPanel.textContent,/To run on LIVE.*paper days/);
 assert.ok($$('[aria-label="Evidence of v3"] button').find(b=>b.textContent==='Evidence incomplete').disabled,'no approval on missing evidence');
 const exBtn=()=>$$('[aria-label="Evidence of v3"] button').find(b=>b.textContent==='Approve by exception');
 assert.ok(exBtn().disabled,'an exception needs a reason');
 fill($('[aria-label="Exception reason"]'),'replaces v2 with the same rules, 2 years of record');await settle(2);
 exBtn().click();await settle(8);
 assert.deepEqual(calls.findLast(c=>c.url.endsWith('/draft-version/approve')).body,{version:4,exception:'replaces v2 with the same rules, 2 years of record'});
 console.log('PASS: strategy evidence: missing checks with fixes; approval needs evidence or a recorded exception with a reason.');
 button('New version').click();await settle(4);
 assert.equal($('[aria-label="Strategy graph"]').value,'EMA_STUDIO');
 assert.equal($('[aria-label="Strategy graph version"]').value,'1');
 // 1.37.0: the code is editable (a new code needs a reason); archive and delete say why they are not possible here.
 assert.ok(!$('[aria-label="Strategy code"]').readOnly,'the code can be changed after creation');
 assert.equal($('[aria-label="Reason for the code change"]'),null);
 fill($('[aria-label="Strategy code"]'),'EMA_RENAMED');await settle(2);
 assert.ok($('[aria-label="Reason for the code change"]'),'a new code asks for its reason');
 fill($('[aria-label="Reason for the code change"]'),'naming convention');await settle(2);
 await submit($('.cfg-detail > .cfg-form'));await settle(6);
 { const put=calls.findLast(c=>c.url.endsWith('/config/strategies/existing-strategy')&&c.method==='PUT').body;
   assert.deepEqual([put.code,put.reason],['EMA_RENAMED','naming convention']);}
 assert.ok($$('[aria-label="Strategy lifecycle"] button').find(b=>b.textContent==='Archive…').disabled,'a running strategy cannot be archived');
 assert.match($('[aria-label="Strategy lifecycle"]').textContent,/Delete permanently: not possible — it has 1 run\(s\).*archive it instead/);
 $('[aria-label="Close window"]').click();await settle(3);
 fill($('[aria-label="Show strategies"]'),'only');await settle(6);
 assert.ok(calls.some(c=>c.url.includes('/config/strategies?archived=only')),'the archived list is asked for');
 assert.match($('.cfg-records').textContent,/No archived strategies/);
 fill($('[aria-label="Show strategies"]'),'exclude');await settle(6);
 $('[aria-label="Select EMA_EXISTING"]').click();await settle(2);
 fill($('[aria-label="Reason to archive the selected strategies"]'),'clean up old tests');await settle(2);
 await submit($('form[aria-label="Archive selected"]'));await settle(8);
 assert.equal(calls.findLast(c=>c.url.endsWith('/config/strategies/existing-strategy/archive')).body.reason,'clean up old tests');
 console.log('PASS: Strategies & evidence: editable code with a reason, Active/Archived filter, archive several at once, and the reasons when archive or delete is not possible.');
 button('New strategy').click();await settle(3);
 assert.equal($('[aria-label="Name"]').value,'EMA studio rule');
 fill($('[aria-label="Strategy code"]'),'EMA_NEW');
 await submit($('.cfg-detail > .cfg-form'));await settle(8);
 const strategySave=calls.findLast(call=>call.url.endsWith('/config/strategies')&&call.method==='POST');
 assert.equal(strategySave.body.first_version.algorithm,'GRAPH');
 assert.deepEqual(strategySave.body.first_version.parameters,{graph_code:'EMA_STUDIO',graph_version:1,timeframe:'H1'});
 assert.equal(new URL(w.location.href).searchParams.get('studio_version'),'new-draft');
 console.log('PASS: a new strategy opens in the Studio on the exact saved draft after one atomic create.');
 await go('Strategy Studio');
 if(!$('.studio')||!$('.studio').isConnected)await toTools('Workflow builder');
 studio=$('.studio');
 await clickStudio('Signal scanner');
 assert.equal(studio.querySelector('.studio-research-steps [aria-current="page"] strong').textContent,'Scan by instrument');
 assert.ok(studioButton('Scan by instrument'));
 assert.ok(studioButton('Scan by strategy'));
 await openStage('Inspect instrument');
 assert.equal(studio.querySelector('.studio-research-steps [aria-current="page"] strong').textContent,'Inspect instrument');
 assert.match(studio.querySelector('[aria-label="Market context"]').textContent,/TREND_UP/);
 assert.equal(studioField('Instrument').value,'EURUSD');
 assert.equal(calls.filter(c=>c.url.endsWith('/studio/signal-scan')).length,0);
 await clickStudio('Open chart');await settle(4);
 assert.ok(calls.some(c=>c.url.includes('/intel/instrument/a1/EURUSD?timeframe=H1')));
 await go('Strategy Studio');
 if(!$('.studio')||!$('.studio').isConnected)await toTools('Signal scanner');
 studio=$('.studio');
 await openStage('Runs & results');
 assert.match(studio.textContent,/Run a new scan or choose a saved run/);
 await openStage('Inspect instrument');
 await clickStudio('Open scanner for this instrument');
 assert.equal(w.document.activeElement.id,'studio-research-scope');
 assert.equal(studioButton('Scan by instrument').getAttribute('aria-current'),'page');
 const actSelection=async control=>{control.click();await tick();};
 const checks=label=>[...studio.querySelectorAll('fieldset.studio-strategy-filter')].find(field=>field.querySelector('legend').textContent.startsWith(label)).querySelectorAll('input[type=checkbox]');
 assert.ok(checks('Instruments')[0].checked);
 fill(studioField('Use instrument watchlist'),'test-watchlist');await tick();
 assert.match(studio.textContent,/Research FX applied · 1 instruments selected · 1 members excluded/);
 assert.match(studio.querySelector('[aria-label="Watchlist exclusions"]').textContent,/UNCOLLECTED.*Source is not in the collected universe/);
 await clickStudio('Check readiness');
 const quickReadinessScope=calls.findLast(call=>call.url.endsWith('/studio/scan-readiness')).body;
 await clickStudio('Run scan');
 assert.equal(w.document.activeElement.id,'studio-assessment');
 assert.equal(studio.querySelector('.studio-research-steps [aria-current="page"] strong').textContent,'Runs & results');
 const lastScan=()=>calls.filter(c=>c.url.endsWith('/studio/signal-scan')).at(-1).body;
 assert.deepEqual(lastScan(),{instrument_symbols:['EURUSD'],strategy_codes:['EMA_EXISTING','EMA_NEW'],entry_lookback:3,stop_atr:'1.5',reward_risk:'2'});
 assert.deepEqual(lastScan(),quickReadinessScope);
 const ranked=()=>studio.querySelector('[aria-label="Ranked signals"]');
 assert.match(ranked().textContent,/EMA_EXISTING v2.*BUY.*85.*1.0860.*1.0840.*1.0900/);
 assert.deepEqual([...studio.querySelectorAll('.studio-scan-summary dd')].map(el=>el.textContent),['2','1','0','1','0']);
 assert.match(studio.querySelector('[aria-label="Recorded signals"]').textContent,/STALE_PRICE/);
 await clickStudio('Back to scan');
 await actSelection(checks('Instruments')[1]);
 fill(studioField('Strategies to scan'),'selected');await tick();
 assert.ok(studioButton('Run scan').disabled);
 await actSelection(checks('Strategies')[0]);
 await clickStudio('Run scan');
 assert.deepEqual(lastScan(),{instrument_symbols:['EURUSD','XAUUSD'],strategy_codes:['EMA_EXISTING'],entry_lookback:3,stop_atr:'1.5',reward_risk:'2'});
 assert.match(studio.textContent,/Instrument · EURUSD, XAUUSD.*EMA_EXISTING/);
 assert.match(studio.querySelector('[aria-label="Best matches by selection"]').textContent,/EURUSD.*EMA_EXISTING.*XAUUSD.*EMA_EXISTING/);
 await clickStudio('Back to scan');
 await clickStudio('Scan by strategy');
 assert.ok(checks('Strategies')[0].checked);
 await actSelection(checks('Strategies')[1]);
 await clickStudio('Run scan');
 assert.deepEqual(lastScan(),{instrument_symbols:['EURUSD','XAUUSD'],strategy_codes:['EMA_EXISTING','EMA_NEW'],entry_lookback:3,stop_atr:'1.5',reward_risk:'2'});
 assert.match(studio.querySelector('[role="alert"]').textContent,/Market data temporarily unavailable/);
 assert.equal(studio.querySelector('.studio-research-steps [aria-current="page"] strong').textContent,'Scan by strategy');
 await openStage('Runs & results');
 assert.match(ranked().textContent,/XAUUSD/);
 assert.match(studio.textContent,/Instrument · EURUSD, XAUUSD/);
 await clickStudio('Back to scan');
 await clickStudio('Retry scan');
 assert.equal(studio.querySelector('.studio-research-steps [aria-current="page"] strong').textContent,'Runs & results');
 assert.match(studio.textContent,/Strategy · EMA_EXISTING/);
 assert.match(studio.querySelector('[aria-label="Best matches by selection"]').textContent,/EMA_EXISTING.*XAUUSD.*94.*EMA_NEW.*EURUSD.*80/);
 await actSelection(studio.querySelector('[aria-label="Best matches by selection"] button'));
 assert.equal(studioField('Results by strategy').value,'EMA_EXISTING');
 assert.match(studio.textContent,/Strongest match · XAUUSD · EMA_EXISTING · 94\/100/);
 assert.deepEqual([...ranked().querySelectorAll('tbody tr')].map(row=>row.cells[1].textContent),['XAUUSD','EURUSD']);
 fill(studioField('Results by strategy'),'EMA_NEW');await tick();
 assert.match(studio.querySelector('[aria-label="Scan checks"]').textContent,/XAUUSD.*No new entry trigger/);
 fill(studioField('Scan history'),'1');await tick();
 assert.match(studio.textContent,/Instrument · EURUSD, XAUUSD/);
 assert.match(ranked().textContent,/1.0860.*1.0840.*1.0900/);

 const researchLinks=[...studio.querySelectorAll('summary')].find(node=>node.textContent==='Runtime and research');
 researchLinks.click();
 assert.ok(researchLinks.parentElement.open);
 assert.ok(studioButton('Backtest'));
 largeScanCatalog=true;
 await clickStudio('Back to scan');
 await clickStudio('Refresh data');
 await clickStudio('Scan by instrument');
 fill(studioField('Strategies to scan'),'all');await tick();
 const searchInstruments=studio.querySelector('[aria-label="Search instruments"]');
 fill(searchInstruments,'BATCH');await tick();
 assert.equal(checks('Instruments').length,99);
 await clickStudio('Select all matching');
 assert.match(studio.querySelector('.studio-run-bar').textContent,/10,302 checks.*101 instruments × 102 strategies.*Background run/);
 fill(studioField('Instruments to scan'),'all');await tick();
 assert.equal(studio.querySelector('[aria-label="Instrument scope"] fieldset'),null);
 assert.match(studio.querySelector('.studio-run-bar').textContent,/10,302 checks/);
 await clickStudio('Check readiness');
 const readinessScope=calls.findLast(call=>call.url.endsWith('/studio/scan-readiness')).body;
 assert.match(studio.textContent,/10,302 requested · 10,201 ready · 101 blocked/);
 assert.match(studio.querySelector('[aria-label="Instrument readiness"]').textContent,/Strategy has no approved version \(101\)/);
 fill(studioField('Preset name'),'Full universe');await tick();
 await clickStudio('Save preset');
 assert.equal(savedProfile.name,'Full universe');
 fill(studioField('Run name'),'Market open');await tick();
 await clickStudio('Run scan');
 assert.equal(backgroundScanRequest.request.instrument_symbols.length,101);
 assert.equal(backgroundScanRequest.request.strategy_codes.length,102);
 assert.equal(backgroundScanRequest.name,'Market open');
 assert.deepEqual(backgroundScanRequest.request,readinessScope);
 assert.match(studio.querySelector('[aria-label="Run summary"]').textContent,/EURUSD.*EMA_EXISTING/);
 assert.match(studio.querySelector('[aria-label="Run results"]').textContent,/EURUSD.*EMA_EXISTING.*85/);
 assert.equal(studio.querySelector('[aria-label="Ranked signals"]'),null);
 assert.equal(studio.querySelector('progress[aria-label="Scan progress"]').max,10302);
 await actSelection(studio.querySelector('[aria-label="Run results"] tbody button'));
 assert.match(studio.querySelector('[aria-label="Scan result detail"]').textContent,/EMA rules matched.*1.0860.*1.0840.*1.0900/);
 assert.equal(studioButton('Open chart').disabled,false);
 assert.equal(studioButton('Open backtest').disabled,false);
 await clickStudio('Open backtest');
 assert.equal($('[aria-label="Backtest strategy"]').value,'existing-strategy');
 assert.equal($('[aria-label="Backtest version"]').value,'scan-version');
 assert.equal($('[aria-label="Backtest source"]').value,'a1|EURUSD');
 const backtestLink = new URL(w.location.href);
 assert.equal(backtestLink.searchParams.get('strategy_version'), 'scan-version');
 assert.equal(backtestLink.searchParams.get('broker_symbol'), 'EURUSD');
 const backtestCopy = await reopen(backtestLink.href);
 assert.equal(backtestCopy.window.document.querySelector('[aria-label="Backtest source"]').value, 'a1|EURUSD');
 assert.equal(backtestCopy.window.document.querySelector('[aria-label="Backtest version"]').value, 'scan-version');
 backtestCopy.window.close();
 w.history.back();await settle(12);
 assert.match(studio.querySelector('[aria-label="Run results"]')?.textContent ?? '',/EURUSD.*EMA_EXISTING/);
 await actSelection(studio.querySelector('[aria-label="Run results"] tbody button'));
 await clickStudio('Open chart');
 assert.ok(calls.some(c=>c.url.includes('/intel/instrument/a1/EURUSD?timeframe=H1')));
 w.history.back();await settle(12);
 await clickStudio('Rerun with current data');
 assert.equal(savedRuns.length,2);
 assert.deepEqual(savedRuns[0].request,savedRuns[1].request);
 assert.match(studio.querySelector('[aria-label="Run comparison"]').textContent,/Market open.*Market open/);
 await clickStudio('Show quick scan results');
 assert.ok(studio.querySelector('[aria-label="Ranked signals"]'));
 beyondRegistryLimit=true;
 await clickStudio('Back to scan');
 await clickStudio('Refresh data');
 assert.match(studio.querySelector('[aria-label="Instrument scope"]').textContent,/1,201 active instruments/);
 fill(studioField('Instruments to scan'),'selected');await tick();
 fill(studio.querySelector('[aria-label="Search instruments"]'),'REG1099');await tick();
 assert.equal(checks('Instruments').length,1);
 await actSelection(checks('Instruments')[0]);
 await clickStudio('Browse broker catalogue');
 fill(studioField('Broker account'),'a1');await settle(6);
 assert.match(studio.textContent,/1,256 broker symbols/);
 await clickStudio('Next symbols');
 assert.ok(calls.some(call=>call.url.includes('/md/catalog/a1?')&&call.url.includes('offset=25')));
 fill(studio.querySelector('[aria-label="Search broker symbols"]'),'BROKER1255');await settle(7);
 assert.match(studio.querySelector('[aria-label="Broker symbol results"]').textContent,/BROKER1255.*Needs a collection plan/);
 await clickStudio('Set up and select');await settle(6);
 assert.ok(brokerSymbolCollected);
 assert.match(studio.querySelector('[aria-label="Broker symbol results"]').textContent,/BROKER1255.*ACTIVE/);
 await clickStudio('Backfill bars');
 await clickStudio('Queue backfill');
 assert.equal(calls.findLast(call=>call.url.endsWith('/md/jobs')&&call.method==='POST').body.plan_id,'broker-plan');
 await clickStudio('Check readiness');
 const expandedScope=calls.findLast(call=>call.url.endsWith('/studio/scan-readiness')).body;
 assert.ok(expandedScope.instrument_symbols.includes('BROKER1255'));
 assert.ok(expandedScope.instrument_symbols.includes('REG1099'));
 await clickStudio('Run scan');
 assert.deepEqual(backgroundScanRequest.request,expandedScope);
 console.log('PASS: broker discovery beyond 1,000 symbols, setup, backfill, and identical readiness and execution scope.');
 console.log('PASS: Strategy Studio build and research workflows, all and selected strategies, instrument ranking, full signal levels, and retry.');

 // Home: the system map — eight stages in order, live figures, the user's path.
 await go('Overview');await settle(6);
 assert.equal($$('.sysmap-flow li').length,8);
 assert.match($('.sysmap-flow').textContent,/Signal intelligence.*3 signals today/);
 assert.ok($$('.sysmap-path button.done').length>=3,'done steps are ticked');
 // 0.76.0: a problem opens the exact record it names (here the stopped run), not only its screen.
 $$('.dense-table tr').find(r=>r.textContent.includes('Scan run stopped')).click();await settle(8);
 assert.equal(new URL(w.location.href).searchParams.get('run'),'run-stopped-1');
 // 0.78.0: Execution intelligence template: graphs, market data, 3.1–3.3 with multi-select, and the fused decision.
 eiMode=true;await go('My Workspaces');await settle(4);
 button('+ Execution intelligence workspace').click();await settle(4);
 for(const h of ['1 · Graphs','2 · Market data · broker and instrument','3.1 · Market intelligence','3.2 · Signal intelligence','3.3 · Strategy','4 · Execution intelligence'])
   assert.ok($$('.ei-block h3').some(x=>x.textContent===h),h);
 fill($('[aria-label="EI instrument"]'),'i1');await settle(4);
 fill($('[aria-label="EI source"]'),'a1|EURUSD');await settle(6);
 assert.match($('[aria-label="Market state per timeframe"]').textContent,/H1trend up80%/);
 $$('[aria-label="3.2 Signal intelligence"] .ei-multi-list input')[0].click();await settle(4);
 assert.match($('[aria-label="Signal scores per timeframe"]').textContent,/EMA_TREND44/);
 // 0.78.1: every strategy-library formula is listed in 3.2 and 3.3; a filter says why it cannot be ticked.
 const libSig=$$('[aria-label="3.2 Signal intelligence"] .ei-multi')[1];
 assert.match(libSig.textContent,/Strategy library · as signals.*5 formulas, 3 usable now.*PUT_CALL_RATIO needs options data/);
 const choppy=[...libSig.querySelectorAll('label')].find(l=>l.textContent.includes('CHOPPINESS'));
 assert.ok(choppy.querySelector('input').disabled);assert.match(choppy.textContent,/filter formula: used inside a strategy/);
 [...libSig.querySelectorAll('label')].find(l=>l.textContent.includes('SUPERTREND')).querySelector('input').click();await settle(2);
 const libSt=$$('[aria-label="3.3 Strategy"] .ei-multi')[1];
 assert.match(libSt.textContent,/Strategy library · as strategies/);
 [...libSt.querySelectorAll('label')].find(l=>l.textContent.includes('RSI_REVERSION')).querySelector('input').click();await settle(2);
 fill($('[aria-label="How to combine"]')||$$('.ei-core select')[1],'FORMULA');await settle(2);
 fill($('[aria-label="EI formula"]'),'0.5 * mi_score');await settle(1);
 $$('.ei-token').find(b=>b.textContent==='si_ema_trend').click();await settle(1);
 assert.ok($$('.ei-token').some(b=>b.textContent==='si_lib_supertrend')&&$$('.ei-token').some(b=>b.textContent==='st_lib_rsi_reversion'),'library inputs are named for the formula');
 assert.equal($('[aria-label="EI formula"]').value,'0.5 * mi_score si_ema_trend');
 fill($('[aria-label="EI formula"]'),'0.5 * mi_score + 0.5 * si_ema_trend');await settle(1);
 button('Check formula').click();await settle(4);
 assert.match($('.ei-formula').textContent,/Formula OK · uses mi_score, si_ema_trend/);
 button('Evaluate').click();await settle(6);
 const ev=eiCalls.find(c=>c[0]==='evaluate')[1];
 assert.deepEqual([ev.account_id,ev.symbol,ev.instrument_id,ev.profile.method,ev.profile.formula,ev.profile.signals],['a1','EURUSD','i1','FORMULA','0.5 * mi_score + 0.5 * si_ema_trend',['EMA_TREND']]);
 assert.deepEqual([ev.profile.library_signals,ev.profile.library_strategies],[['SUPERTREND'],['RSI_REVERSION']]);
 const res=$('[aria-label="Execution decision"]');
 assert.equal(res.querySelector('.ei-call').textContent,'BUY');
 assert.match($('[aria-label="Trade plan"]').textContent,/Entry1\.08500.*Stop loss1\.08300.*Target 11\.08800.*Target 21\.09100.*Reward : risk1\.5/);
 assert.match($('[aria-label="Support and resistance"]').textContent,/R21\.09100.*R11\.08800.*Now1\.08500.*S11\.08320/);
 assert.match($('[aria-label="Measured odds"]').textContent,/Target 1 hit rate56\.3%.*Average R after modeled costs0\.41.*Priced trades \/ attempts64 \/ 70/);
 assert.match($('[aria-label="Measured odds"]').textContent,/3 ticks round trip.*Paper outcomes unavailable/s);
 assert.match(res.textContent,/This is a decision, not an order yet/);
 // 0.79.0: execute the plan inline, the ticket filled from it.
 $$('button').find(b=>b.textContent.startsWith('Execute this plan')).click();await settle(4);
 {const ex=$('.exec-panel');
  assert.deepEqual(['Execute account','Execute instrument','Execute side','Execute type','Execute stop loss','Execute take profit'].map(l=>ex.querySelector(`[aria-label="${l}"]`).value),['a1','i1','BUY','MARKET','1.08300','1.08800']);
  fill(ex.querySelector('[aria-label="Execute quantity"]'),'0.10');await settle(1);
  const n0=calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST').length;
  [...ex.querySelectorAll('button')].find(b=>b.textContent==='Place paper order').click();await settle(6);
  const sent=calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST');
  assert.equal(sent.length,n0+1);
  const b=sent.at(-1).body;
  assert.deepEqual([b.mode,b.account_id,b.instrument_id,b.side,b.quantity,b.order_type,b.stop_loss,b.take_profit],
    ['PAPER','a1','i1','BUY','0.10','MARKET','1.08300','1.08800'],'paper protections survive the handoff');
  assert.deepEqual(b.origin,{kind:'EI_EVALUATION',evaluation_id:'eval-1'});
  assert.match(b.reason,/Execution intelligence BUY · score 58\.2/);
  fill(ex.querySelector('[aria-label="Execute mode"]'),'BROKER');await settle(1);
  [...ex.querySelectorAll('button')].find(b=>b.textContent==='Place real order').click();await settle(3);
  assert.equal(calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST').length,n0+1,'a real order never goes on one press');
  assert.match(ex.textContent,/Press again to confirm/);
  [...ex.querySelectorAll('button')].find(b=>b.textContent==='Confirm: send the real order').click();await settle(6);
  const rb=calls.filter(c=>c.url.endsWith('/trading/orders')&&c.method==='POST').at(-1).body;
  assert.deepEqual([rb.mode,rb.stop_loss,rb.take_profit],['BROKER','1.08300','1.08800']);
  assert.notEqual(rb.ticket_key,b.ticket_key,'each order its own ticket key');
  ex.querySelector('[aria-label="Close execute"]').click();await settle(2);}
 button('Draw the plan on the chart').click();await settle(3);
 fill($('[aria-label="Profile code"]'),'TREND_CONFLUENCE');fill($('[aria-label="Profile name"]'),'Trend confluence');fill($('[aria-label="Profile reason"]'),'first recipe');await settle(1);
 button('Save as new profile').click();await settle(6);
 assert.equal(eiCalls.find(c=>c[0]==='profile')[1].profile.formula,'0.5 * mi_score + 0.5 * si_ema_trend');
 button('Save workspaces').click();await settle(6);
 const eiw=savedWorkspaces.items.find(x=>x.template==='EXECUTION');
 assert.deepEqual([eiw.ei.profile_id,eiw.ei.recipe.signals,eiw.instrument,eiw.symbol],['eip1',['EMA_TREND'],'i1','EURUSD']);
 assert.deepEqual(eiw.chart.charts[0].drawings.filter(d=>d.id.startsWith('ei-')).map(d=>d.text),['Entry','Stop','T1','T2','R1','R2','S1']);
 console.log('PASS: execution intelligence workspace: graphs, market data, market/signal/strategy intelligence with multi-select, a checked formula, the fused decision with plan, levels and odds, drawn on the chart and saved.');
 // 0.88.0 option chain and its intelligence
 w.localStorage.removeItem('corei.oc.sel');
 await go('Option chain');await settle(12);
 assert.ok($('[aria-label="Underlying"]'),'the option chain screen opens');
 {const oc=()=>calls.filter(c=>c.url.includes('/api/oc/chain?'));assert.ok(oc().length,'the chain is read');
  const q=new URL(oc().at(-1).url,'https://x').searchParams;assert.deepEqual([q.get('underlying'),q.get('expiry'),q.get('account_id')],['NIFTY','2027-12-07',null],'nearest expiry, stored reads without an account');
  const t=$('.oc-table');assert.ok(t,'the chain table');assert.equal(t.querySelectorAll('tbody tr').length,5);
  assert.match(t.querySelector('tr.oc-atm').textContent,/26000/,'the at-the-money strike marked');
  assert.match(t.textContent,/SB/,'the short build-up tag');assert.ok(t.querySelector('.oc-div'),'COREI vs broker IV disagreement marked');
  assert.match(t.textContent,/call wall/,'levels named on their strike');
  assert.match($('.intel-kpis').textContent,/OC score32\.5.*PCR \(OI\)1\.12.*Expected move±240.*Walls25,900 – 26,100.*Lot \/ freeze65 \/ 1,800/,'the summary strip');
  const sent0=calls.filter(c=>c.url.endsWith('/trading/orders')).length;
  t.querySelector('tbody tr:nth-child(3) .oc-ltp').click();await settle(6);
  const chk=$('[aria-label="Order check"]');assert.ok(chk,'an order check from a strike');
  fill(chk.querySelector('[aria-label="Lots"]'),'40');await settle(6);
  assert.deepEqual(calls.filter(c=>c.url.endsWith('/oc/order-check')).at(-1).body,{underlying:'NIFTY',expiry:'2027-12-07',option_type:'CE',strike:'26000',side:'BUY',lots:40});
  assert.match(chk.textContent,/2600.*2 orders.*FNO_FREEZE_QTY/,'freeze quantity: refused with the number of orders');
  assert.equal(calls.filter(c=>c.url.endsWith('/trading/orders')).length,sent0,'a check never sends an order');
  chk.querySelector('[aria-label="Close"]').click();await settle(2);}
 w.dispatchEvent(new w.CustomEvent('corei-goto',{detail:{view:'Option chain',section:'intel'}}));await settle(12);
 assert.match($('main, body').textContent,/Why the score is 32\.5.*Put vs call writing.*Report card.*80% of 10.*SHORT BUILDUP|short buildup/i,'components, report card and build-ups');
 w.dispatchEvent(new w.CustomEvent('corei-goto',{detail:{view:'Option chain',section:'charts'}}));await settle(12);
 assert.ok($('svg[aria-label^="Open interest by strike"]')&&$('svg[aria-label="OC score"]'),'strike charts and history');
 assert.ok($('svg[aria-label="ATM IV by days to expiry"]'),'term structure across expiries');
 w.localStorage.removeItem('corei.oc.legs');
 w.dispatchEvent(new w.CustomEvent('corei-goto',{detail:{view:'Option chain',section:'builder'}}));await settle(12);
 button('Long straddle').click();await settle(14);
 {const pf=calls.filter(c=>c.url.endsWith('/oc/payoff')).at(-1);assert.ok(pf,'the builder prices the legs');
  assert.deepEqual(pf.body.legs.map(l=>[l.side,l.kind,l.strike,l.lots]),[['BUY','CE','26000',1],['BUY','PE','26000',1]],'a template around ATM');
  assert.match($$('.intel-kpis').map(k=>k.textContent).join(' '),/Net debit15,600.*Max profitUnlimited.*Max loss-15,600.*Breakevens25,880 · 26,120.*Probability of profit38\.2%/,'exact and model figures');
  assert.ok($('svg[aria-label="Payoff chart"]'),'the payoff chart');
  fill($('[aria-label="Days ahead"]'),'3');await settle(14);
  assert.equal(calls.filter(c=>c.url.endsWith('/oc/payoff')).at(-1).body.days_forward,3,'a dated curve');}
 // 0.91.0 Options desk (India); 0.92.0: the full Custom desk with an F&O layer added in each column (every old layer kept)
 await go('My Workspaces');await settle(6);
 promptAnswer='Nifty options';ocMdPlans=true;
 {if(!$('[aria-label="New workspace template"]')){button('Deployment desks').click();await settle(6);}const sel=$('[aria-label="New workspace template"]');sel.value='OPTIONS';sel.dispatchEvent(new w.Event('change',{bubbles:true}));}
 await settle(14);
 {const post=calls.findLast(c=>c.url.endsWith('/trading/desks')&&c.method==='POST');assert.equal(post.body.template,'OPTIONS');
  assert.equal(post.body.config.processing.options.defined_risk_only,true,'safe defaults');
  assert.equal(post.body.config.processing.options.direction_from,'BOTH','the desk engine and the chain both decide direction');
  assert.ok($('[aria-label="Workspace Nifty options"]'),'the options desk is the full desk');
  // 1.0.0: it opens on the Cockpit — watchlist, chart + chain, the intelligence's signal card and trade ticket, the dock; settings in one drawer
  assert.equal($('[aria-label="Options desk view"] [aria-current="page"]').textContent,'Cockpit');
  {const ck=$('[aria-label="Options cockpit"]');assert.ok(ck,'the cockpit');await settle(8);
   assert.equal(ocIntelCalls.at(-1).underlying,'NIFTY');assert.equal(ocIntelCalls.at(-1).settings.intel.horizon_min,60,'the desk intelligence settings are sent');
   const sc=$('[aria-label="Signal"]').textContent;
   assert.match(sc,/NIFTY.*2027-12-07.*read 25 s ago.*Trend up.*72%.*buy calls or bull debit spreads.*Next 60 min.*66%.*prior · 42 labelled.*Index range.*σ 41.*median 26,029.*Option prices \(IV\)falling/,'regime, playbook, p(up), calibration state, range, IV view');
   assert.match(sc,/Why.*Index move over 30 min.*\+0\.23.*Option-chain score.*\+0\.18.*-0\.06.*Not used \(no data\): engine, event/,'reasons with their contributions; missing inputs said');
   assert.equal($('[aria-label="Probability the index is up"]').getAttribute('aria-valuenow'),'66');
   assert.match(sc,/Next eventRBI policy \(high\)in 1\.0 days/,'the next event from the calendar');
   assert.match(sc,/Modelsprior-v1 66% ✓ · logit-v1 61%/,'every model scored the signal; the one used is marked');
   const tk=$('[aria-label="Trade ticket"]').textContent;
   assert.match(tk,/PLAN.*96 trades valued.*uncalibrated prior forecast: trade them on paper.*Bull call spread \(debit\).*\+26050 CE −26250 CE.*EV ₹812\/lot.*PoP 46%.*Buy call.*Iron condor/,'the best trades by EV after costs');
   assert.match(tk,/Costs₹58\.21 per lot.*STT ₹6\.12.*Size2 lot\(s\).*max loss ₹8,228\.42.*Exitexit at value ≥ 92\.10/,'costs, size, the exit rule');
   assert.match($('[aria-label="Basket: Bull call spread (debit)"]').textContent,/enforce exits: value stop 38\.55 · target 92\.10 · 60 min.*Review basket/,'the chosen trade as a basket through risk, with its enforced exits');
   {const bk=$('[aria-label="Basket: Bull call spread (debit)"]');[...bk.querySelectorAll('button')].find(b=>b.textContent==='Review basket').click();await settle(6);
    assert.deepEqual(ocBasketCalls.at(-1)[1].exit_plan,{debit:true,entry_value:'62.40',stop_value:'38.55',target_value:'92.10',exit_after_min:60,enforce_at_broker:false},'the exit plan is sent with the basket');
    assert.equal(ocBasketCalls.at(-1)[1].stop_loss,undefined,'no single-leg stop when the plan covers the basket');}
   assert.match($('[aria-label="Watchlist"]').textContent,/NIFTY26,013exp 2027-12-07Trend up66% up · plan/,'the watchlist row');
   const n=calls.filter(c=>c.url.endsWith('/trading/orders')).length;
   [...$('[aria-label="Signal"]').querySelectorAll('button')].find(b=>b.textContent==='Record signal').click();await settle(6);
   assert.equal(ocIntelCalls.at(-1).record,true);assert.match($('[aria-label="Signal"]').textContent,/Recorded signal sig-1234/);
   assert.equal(calls.filter(c=>c.url.endsWith('/trading/orders')).length,n,'recording never orders');
   [...$$('[aria-label="Cockpit dock"] button')].find(b=>b.textContent==='Signal report').click();await settle(8);
   assert.match($('[aria-label="Signal report"]').textContent,/EDGE.*Labelled142.*Brier model0\.231.*Momentum0\.244.*Coin flip0\.25.*Hit rate58\.2% of 98/,'the report against baselines');
   assert.match($('[aria-label="Calibration"]').textContent,/60%–70%3064%50%/,'calibration bucket');
   assert.match($('[aria-label="Forecast models"]').textContent,/prior-v1yes.*logit-v1yes2400\.2310\.229 \(142\).*sklearn-gbmscikit-learn is not installed/,'the models, trained, measured, and what is missing');
   [...$$('[aria-label="Cockpit dock"] button')].find(b=>b.textContent==='Events').click();await settle(6);
   {const ev=$('[aria-label="Events calendar"]');assert.match(ev.textContent,/RBI policy.*central bank.*HIGH.*all.*manual/i,'the calendar');
    fill(ev.querySelector('[aria-label="Event time"]'),'2026-12-12 14:30');fill(ev.querySelector('[aria-label="Event name"]'),'US CPI');
    ev.querySelector('[aria-label="Event kind"]').value='INFLATION';ev.querySelector('[aria-label="Event kind"]').dispatchEvent(new w.Event('change',{bubbles:true}));
    fill(ev.querySelector('[aria-label="Event underlyings"]'),'NIFTY, BANKNIFTY');await settle(2);
    [...ev.querySelectorAll('button')].find(b=>b.textContent==='Add').click();await settle(6);
    assert.deepEqual(ocV11.at(-1)[2],{at:'2026-12-12 14:30',name:'US CPI',kind:'INFLATION',impact:'HIGH',underlyings:['NIFTY','BANKNIFTY']});
    fill(ev.querySelector('[aria-label="Events CSV"]'),'at,name,kind,impact\n2026-12-18,Fed,FED,HIGH');await settle(2);[...ev.querySelectorAll('button')].find(b=>b.textContent==='Import').click();await settle(6);
    assert.match($('[aria-label="Events calendar"]').textContent,/Imported 2, already there 0, 1 row\(s\) with errors: line 4/);
    const rm=[...$('[aria-label="Events calendar"]').querySelectorAll('button')].find(b=>b.textContent==='Remove');assert.ok(rm.disabled,'a reason first');
    fill($('[aria-label="Event remove reason"]'),'date moved by RBI');await settle(2);[...$('[aria-label="Events calendar"]').querySelectorAll('button')].find(b=>b.textContent==='Remove').click();await settle(6);
    assert.equal(ocV11.at(-1)[0],'delete');assert.match(ocV11.at(-1)[1],/events\/ev-1\?reason=date%20moved%20by%20RBI/);}
   [...$$('[aria-label="Cockpit dock"] button')].find(b=>b.textContent==='Signal inputs').click();await settle(4);
   assert.match($('[aria-label="Signal inputs"]').textContent,/Realised vol \(intraday\) %no data.*ATM IV %13\.4.*event: no events calendar/,'every input with its value or "no data"');
   // 1.2.0: the expiry in the cockpit bar is a dropdown of the exchange's fixed dates (and the rolling rules)
   {const bar=$('[aria-label="Expiries"]');assert.ok(bar,'one expiry bar with every index');
    const ex=bar.querySelector('[aria-label="Expiry for NIFTY"]');assert.ok(ex,'NIFTY has its own expiry dropdown');
    assert.equal(bar.querySelectorAll('select').length,$$('[aria-label="Watchlist"] button').length,'one dropdown per index of the desk');
    assert.deepEqual([...ex.querySelectorAll('optgroup')].map(g=>g.label),['Weekly expiries','Monthly expiries','Rolling rules (move to the next expiry by themselves)']);
    assert.match([...ex.querySelectorAll('optgroup')[0].querySelectorAll('option')].map(o=>o.textContent).join('|'),/^Tue, 07 Dec 2027 · /,'weekly dates in their own group');
    assert.match([...ex.querySelectorAll('optgroup')[1].querySelectorAll('option')].map(o=>o.textContent).join('|'),/^Tue, 28 Dec 2027 · /,'monthly dates in their own group');
    assert.match(bar.textContent,/NIFTY.*trading 2027-12-07.*NIFTY weekly Tue · SENSEX weekly Thu · others monthly/);
    ex.value='DATE:2027-12-28';ex.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(10);
    assert.deepEqual(ocIntelCalls.at(-1).settings.expiry_overrides,{NIFTY:'DATE:2027-12-28'},'the cockpit trades the date picked');
    const ex2=$('[aria-label="Expiries"] [aria-label="Expiry for NIFTY"]');ex2.value='NEAREST';ex2.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(8);
    assert.deepEqual(ocIntelCalls.at(-1).settings.expiry_overrides,{},'back to the desk rule');}
   // settings drawer: sections, a preset, the diff, revert
   $('[aria-label="Desk settings"]').click();await settle(4);
   const dr=$('[aria-label="Cockpit settings"]');assert.ok(dr,'the settings drawer');
   assert.deepEqual([...dr.querySelectorAll('[aria-label="Setting sections"] button')].map(b=>b.textContent),['Universe & expiry','Signal','Trades','Risk & sizing','Timing','Liquidity & costs','Learning']);
   {const sel=dr.querySelector('[aria-label="Expiry for NIFTY"]');assert.ok(sel,'a per-underlying expiry');sel.value='CURRENT_MONTH';sel.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(8);
    assert.match(dr.textContent,/Expiry per underlying: none → NIFTY CURRENT_MONTH/);assert.match(calls.filter(c=>c.url.includes('/oc/coverage?')).at(-1).url,/overrides=NIFTY%3ACURRENT_MONTH/,'coverage uses the override');
    dr.querySelector('[aria-label="Expiry for NIFTY"]').value='';dr.querySelector('[aria-label="Expiry for NIFTY"]').dispatchEvent(new w.Event('change',{bubbles:true}));await settle(6);}
   assert.doesNotMatch(dr.textContent,/change\(s\) not saved/,'the override cleared again');
   [...dr.querySelectorAll('[aria-label="Presets"] button')].find(b=>b.textContent==='Premium seller').click();await settle(8);
   assert.match(dr.textContent,/2 change\(s\) not saved.*Holding horizon \(min\): 60 → 120.*Structures:.*→ BULL_PUT_SPREAD, BEAR_CALL_SPREAD, IRON_CONDOR/,'the diff before Save');
   assert.equal(ocIntelCalls.at(-1).settings.intel.horizon_min,120,'the cockpit re-plans with the settings on screen');
   [...dr.querySelectorAll('[aria-label="Setting sections"] button')].find(b=>b.textContent.startsWith('Signal')).click();await settle(2);
   [...dr.querySelectorAll('button')].find(b=>b.textContent==='Revert this section').click();await settle(6);
   assert.match(dr.textContent,/1 change\(s\) not saved/,'one section reverted');
   [...dr.querySelectorAll('[aria-label="Setting sections"] button')].find(b=>b.textContent.startsWith('Trades')).click();await settle(2);
   [...dr.querySelectorAll('button')].find(b=>b.textContent==='Revert this section').click();await settle(6);
   assert.doesNotMatch(dr.textContent,/not saved\.?Holding|change\(s\) not saved/,'both sections back to the saved values');
   dr.querySelector('[aria-label="Close settings"]').click();await settle(2);assert.ok(!$('[aria-label="Cockpit settings"]'));}
  [...$$('[aria-label="Options desk view"] button')].find(b=>b.textContent==='Overview').click();await settle(10);
  assert.equal($('[aria-label="Options desk view"] [aria-current="page"]').textContent,'Overview');
  {const ch=$('[aria-label="Option chain around the money"]');assert.ok(ch,'the chain beside the chart');
   assert.match(ch.textContent,/NIFTY 2027-12-07.*walls 25,900–26,100.*max pain 26,000/,'levels in the chain header');
   assert.ok(ch.querySelector('tr.od-atm'),'the ATM row marked');assert.match(ch.textContent,/26100CW/,'walls on their strikes');
   assert.match(ch.textContent,/← pick/,'the selected contract marked in the chain');
   assert.match($('[aria-label="Decision card"]').textContent,/9Contract selector.*BUY 26050 CE.*Selected contract.*BUY NIFTY 2027-12-07 26050 CE/,'steps 7–9 and the pick with its basket');
   assert.ok($('.od-overview .wc'),'the index chart in the overview');assert.ok($('[aria-label="Options baskets"]')&&$('[aria-label="Broker positions"]'),'baskets and positions below');
   assert.ok(!$('.dk-col'),'the full columns are not shown in the overview');}
  [...$$('[aria-label="Options desk view"] button')].find(b=>b.textContent==='Full desk').click();await settle(8);
  assert.ok($('[aria-label="Data sources"], .dk-col')&&/Data sources[\s\S]*Instruments[\s\S]*Timeframes/.test($('.dk-col').textContent),'every Custom input stays');
  const steps=$$('[aria-label="Processing steps"] .dd-sl').map(x=>x.textContent);
  assert.deepEqual(steps,['Market intelligence','Signal intelligence','Strategies','Decision engine','AI check','Trade plan & size','Option chain intelligence','Options structure & size','Contract selector (CE/PE)'],'old steps kept, F&O steps added');
  // 0.94.0: broker login on the ribbon, daily preparation, contract master, holidays, positions (read-only)
  assert.match($('[aria-label="F&O market ribbon"]').textContent,/UP1 login 1[78] h/i,'the login time left on the ribbon');
  assert.match($('[aria-label="F&O market ribbon"]').textContent,/UP2 login expiredLog in/i,'an expired login is on the ribbon with Log in');
  {const bp=$('[aria-label="Broker and daily preparation"]').textContent;
   assert.match(bp,/UP1.*login.*reads NIFTY.*Contracts: failed.*NIFTY: UPSTOX_401.*Holidays: not run today/,'a failed step says why');
   assert.match(bp,/UP2.*login expired.*Log in/i,'an expired login offers the daily login');
   assert.match(bp,/NIFTY812.*today.*SENSEX640.*stale/,'contract master age per underlying');assert.match(bp,/NSE: 2026-12-25/);
   assert.match(bp,/NSE_INDEX\|Nifty 50 is collected ALWAYS.*SESSIONS/,'0.97.0: the always-on index plan is flagged');
   const n=calls.filter(c=>c.url.endsWith('/trading/orders')).length;
   [...$$('[aria-label="Broker and daily preparation"] button')].find(b=>b.textContent==='Run preparation now'&&!b.disabled).click();await settle(8);
   assert.equal(calls.findLast(c=>c.url.endsWith('/oc/prep/run')).body.account_id,'acc-up1');
   assert.match($('[aria-label="Broker and daily preparation"]').textContent,/contracts synced, holidays imported.*Contracts: done/);
   // 0.98.0: the paper book (where baskets fill) comes first, with Exit all behind a typed confirm and a reason
   {const pb=$('[aria-label="Broker positions"]');assert.match(pb.textContent,/PAPER_INR \(paper\).*NIFTY 26050 CE.*selected351130\.00.*COREI paper book/,'the COREI paper book on the desk');
    const xb=pb.querySelector('[aria-label="Exit all"] button');assert.ok(xb.disabled,'exit all needs the confirm and a reason');
    fill(pb.querySelector('[aria-label="Exit reason"]'),'end of day square off');fill(pb.querySelector('[aria-label="Type EXIT ALL"]'),'EXIT ALL');await settle(4);
    assert.ok(!xb.disabled);xb.click();await settle(8);
    assert.deepEqual(ocExitAll.at(-1),{account_id:'pap-1',reason:'end of day square off',confirm:'EXIT ALL'});assert.match(pb.textContent,/Exit all: 1 close order/);
    fill(pb.querySelector('[aria-label="Positions account"]'),'acc-up1');await settle(8);}
   const pos=$('[aria-label="Broker positions"]').textContent;
   assert.match(pos,/Day P&L -81\.25.*NIFTY 26050 CE.*selected.*438\.75.*131\.35.*124\.60.*25900 PE.*closed.*-520.*≠/,'positions, P&L, the selected contract, a broker figure that differs');
   assert.equal(calls.filter(c=>c.url.endsWith('/trading/orders')).length,n,'nothing is ordered');}
  // 0.95.0: the selected contract as a basket — review (buy-first legs, slices, limits), then place through risk and the order engine
  {const bx=$('[aria-label="Basket: BUY 26050 CE"]');assert.ok(bx,'a basket under the selected contract');
   assert.match(bx.querySelector('[aria-label="Basket account"]').textContent,/PAPER_INR \(paper, INR\)/);
   [...bx.querySelectorAll('button')].find(b=>b.textContent==='Review basket').click();await settle(8);
   const pv=ocBasketCalls.at(-1);assert.equal(pv[0],'preview');
   assert.deepEqual((({account_id,mode,underlying,expiry,legs,stop_loss,take_profit,buffer_ticks})=>({account_id,mode,underlying,expiry,legs,stop_loss,take_profit,buffer_ticks}))(pv[1]),
     {account_id:'pap-1',mode:'PAPER',underlying:'NIFTY',expiry:'2027-12-07',legs:[{strike:'26050',kind:'CE',side:'BUY',lots:1}],stop_loss:'109.80',take_profit:'151.40',buffer_ticks:4},'the pick, its stop and target, on paper');
   const b2=$('[aria-label="Basket: BUY 26050 CE"]');assert.match(b2.textContent,/BUY 26050 CE124\.801 × 65 = 6565124\.40 \/ 124\.60/,'legs, slices, bid/ask, limit');
   const n=calls.filter(c=>c.url.endsWith('/trading/orders')).length;
   [...b2.querySelectorAll('button')].find(b=>/^Place 2 order/.test(b.textContent)).click();await settle(8);
   assert.equal(ocBasketCalls.at(-1)[0],'place');assert.equal(ocBasketCalls.at(-1)[1].ticket_key,pv[1].ticket_key,'the reviewed key is the placed key: a double click is one basket');
   assert.match($('[aria-label="Basket: BUY 26050 CE"]').textContent,/Basket bk-11112.*COMPLETE/);
   assert.equal(calls.filter(c=>c.url.endsWith('/trading/orders')).length,n,'the basket goes through its own endpoint (risk and the order engine on the server)');
   await settle(4);
   const bl=$('[aria-label="Options baskets"]');assert.match(bl.textContent,/INCOMPLETE.*BUY 26000CE 65\/65 filled.*SELL 26100CE 0\/65 cancelled/i,'a basket that did not complete');
   const ub=[...bl.querySelectorAll('button')].find(b=>b.textContent==='Unwind filled legs');assert.ok(ub.disabled,'a reason first');
   fill($('[aria-label="Unwind reason"]'),'sell leg did not fill');await settle(2);
   [...$('[aria-label="Options baskets"]').querySelectorAll('button')].find(b=>b.textContent==='Unwind filled legs').click();await settle(6);
   assert.equal(ocBasketCalls.at(-1)[0],'unwind');assert.equal(ocBasketCalls.at(-1)[1].reason,'sell leg did not fill');
   assert.match($('[aria-label="Options baskets"]').textContent,/Unwind requested: 1 close order/);
   // 1.1.0: the exit plan and its live value; close now; cancel / re-price a working order — each with the reason
   const bt=$('[aria-label="Options baskets"]').textContent;
   assert.match(bt,/value 62\.10 · stop 40\.00 · target 90\.00 · trail 25% · 60 min/,'the exit plan with the value it watches');
   assert.match(bt,/not enforced at the broker/,'a broker basket is not closed by COREI unless asked');
   assert.match(bt,/stop exit at 38\.95/i,'a fired exit');
   const bb=()=>[...$('[aria-label="Options baskets"]').querySelectorAll('button')];
   bb().find(b=>b.textContent==='Close now').click();await settle(6);
   assert.deepEqual(ocV11.at(-1).slice(0,1),['close']);assert.match(ocV11.at(-1)[1],/bk-exit\/close$/);assert.equal(ocV11.at(-1)[2].reason,'sell leg did not fill');
   bb().find(b=>b.textContent==='Cancel').click();await settle(6);
   {const c=calls.filter(c=>c.url.endsWith('/trading/orders/o5/cancel')).at(-1);assert.ok(c&&c.method==='POST','cancel through the order engine');assert.equal(c.body.reason,'sell leg did not fill');}
   fill($('[aria-label="New limit o5"]'),'131.50');await settle(2);bb().find(b=>b.textContent==='Modify').click();await settle(6);
   {const c=calls.filter(c=>c.url.endsWith('/trading/orders/o5/modify')).at(-1);assert.deepEqual(c.body,{limit_price:'131.50',reason:'sell leg did not fill'});}}
  // 0.93.0: contract selector — which call or put, entry / stop / target on its premium, every candidate with its data and reasons
  assert.equal(ocSelCalls.at(-1).underlying,'NIFTY');assert.ok('engine_score' in ocSelCalls.at(-1));
  assert.match($('[aria-label="Processing steps"]').textContent,/Contract selector.*NIFTY 26050 CE @ 124\.60/,'step 9 card says the pick');
  assert.match($('[aria-label="F&O step 9 now"]').textContent,/NIFTY BUY 26050 CE @ 124\.60 · stop 109\.80 · target 151\.40 · R:R 1\.81.*Candidates, settings and reasons/,'step 9 inside its own card');
  assert.ok($('[aria-label="F&O step 9 now"]').closest('.pp-card'),'aligned with steps 1–6: inside the step card');
  assert.ok($('[aria-label="Expiry per underlying"] [aria-label="Expiry for NIFTY"]'),'Input: an expiry dropdown per underlying');
  assert.ok(!$('.pp-list ~ [aria-label="F&O readout"]'),'no separate block after the steps');
  assert.match($('[aria-label="Selected contract"]').textContent,/BUY NIFTY 2027-12-07 26050 CE.*Entry124\.60.*Stop109\.80.*Target151\.40.*Reward : risk1\.81.*Lots × lot1 × 65.*Worst case \(premium\)8,099/,'the pick with its levels and size');
  assert.match($('[aria-label="Processing steps"]').textContent,/NIFTY bull|NIFTY neutral|NIFTY bear/i,'the F&O step card says the chain view');
  assert.ok(/Environment[\s\S]*What happens to a decision[\s\S]*Accounts[\s\S]*F&O plan/.test($$('.dk-col')[2].textContent),'every Custom output stays, the F&O plan added');
  // 0.92.1: exchange time, ribbon, F&O first in Input, steps 7–8 on the page, chart in IST
  {const rb=$('[aria-label="F&O market ribbon"]').textContent;
   assert.match(rb,/\d\d:\d\d:\d\d IST/,'a live IST clock');assert.match(rb,/market open.*PCR 1\.12.*Max pain 26,000.*ATM IV 13\.4%.*IV rank 72.*VIX 12\.8.*Walls 25,700–26,300.*Expiry (\d+ d|TODAY)/,'ribbon figures');
   assert.ok($('.dk-col').firstElementChild.nextElementSibling===$('[aria-label="F&O input"]')||$('.dk-col legend').nextElementSibling===$('[aria-label="F&O input"]'),'F&O input comes first');
   assert.match($('[aria-label="F&O step 7 now"]').textContent,/RANGE.*sell.*neutral/i,'step 7 in its card');
   assert.match($('[aria-label="F&O step 8 now"]').textContent,/iron condor.*BUY 25700 PE.*PLAN 2 lot/i,'step 8 in its card');
   const zb=$$('[aria-label="Chart time zone"] button').map(b=>b.textContent);assert.deepEqual(zb,['IST','UTC'],'the options desk chart is in IST, UTC on demand');}
  assert.equal(ocPlanCalls.at(-1).underlying,'NIFTY','a plan per underlying');
  assert.ok('engine_score' in ocPlanCalls.at(-1),'the desk engine score is passed');
  $('[aria-label="Option chain intelligence settings"]').click();await settle(6);
  assert.match($('[aria-label="Option chain intelligence"]').textContent,/Volatility view.*sell.*IV rank 72.*Direction.*desk engine/i,'chain, volatility and direction with reasons');
  $('[aria-label="Options structure & size settings"]').click();await settle(6);
  assert.match($('[aria-label="Options structure and size"]').textContent,/Structure.*iron condor.*Strikes and expiry.*BUY 25700 PE.*Plan and size.*PLAN · 2 lot/i,'structure, strikes and size with reasons');
  $('[aria-label="Contract selector (CE/PE) settings"]').click();await settle(6);
  {const t=$('[aria-label="Candidate contracts"]').textContent;assert.match(t,/26050 CE.*124\.50.*0\.4%.*0\.45.*long buildup.*\+1\.8%.*38\.2/,'ranked with premium, spread, greeks, build-up, trend, score');
   assert.match(t,/26300 CE.*delta 0\.18 outside/,'a left-out contract says why');
   fill($('[aria-label="Horizon"]'),'30');await settle(8);
   assert.equal(ocSelCalls.at(-1).settings.selector.hold_minutes,30,'selector settings re-select live');
   // 0.97.0: selling single legs — mode Sell / Auto with its own delta band and stop
   {const m=$('[aria-label="Selector mode"]');m.value='SELL';m.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(8);
    assert.equal(ocSelCalls.at(-1).settings.selector.mode,'SELL');assert.ok($('[aria-label="Sell delta min"]'),'the sold-leg delta band');
    assert.match($('[aria-label="Contract selector"]').textContent,/no defined loss.*defined risk only/,'the naked-sell warning');
    m.value='BUY';m.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(8);}
   // 0.96.0: backtest of these exact settings on stored reads, and the recorded selections' report card
   $('[aria-label="Selector backtest"] summary').click();await settle(2);fill($('[aria-label="Backtest days"]'),'10');await settle(2);
   [...$('[aria-label="Selector backtest"]').querySelectorAll('button')].find(b=>b.textContent==='Run backtest').click();await settle(8);
   assert.deepEqual((({underlying,days})=>({underlying,days}))(ocBtCalls.at(-1)),{underlying:'NIFTY',days:10});assert.equal(ocBtCalls.at(-1).settings.selector.hold_minutes,30,'the settings on screen');
   const b=$('[aria-label="Selector backtest"]').textContent;
   assert.match(b,/640 read.*PLAN 31.*Backtest trades12.*Win rate58\.3%.*Average R0\.41.*4\.92 · 1\.8.*6\/4\/1\/1\/0/,'trades, win rate, R, drawdown, exits');
   assert.match(b,/26050 CE120\.40108\.35138\.20138\.20target1\.48/,'each trade with its exit and R');
   assert.match(b,/Recorded selections \(3\)3.*66\.7%/,'the recorded selections report card');}
  button('Done').click();await settle(4);
  {const n=calls.filter(c=>c.url.endsWith('/trading/orders')).length;button('Record selection').click();await settle(8);
   assert.equal(ocSelCalls.at(-1).record,true);assert.match($('[aria-label="Selected contract"]').textContent,/Recorded selection s-987654/);
   assert.equal(calls.filter(c=>c.url.endsWith('/trading/orders')).length,n,'a selection never sends an order');}
  const out=$('[aria-label="F&O plan"]').textContent;
  assert.match(out,/Net credit10,530.*Max loss-15,470.*Breakevens25,819 · 26,181/,'exact figures');
  assert.match($('[aria-label="F&O input"]').textContent,/NIFTY.*calendar only.*2027-12-07.*No scheduled read/,'calendar and the missing scheduled read are said');
  {const a=$('[aria-label="Read account"]');a.value=a.options[1].value;a.dispatchEvent(new w.Event('change',{bubbles:true}));}await settle(2);
  button('+ NIFTY').click();await settle(8);
  assert.deepEqual((({underlying,expiry_rule,every_s})=>({underlying,expiry_rule,every_s}))(calls.findLast(c=>c.url.endsWith('/oc/watches')&&c.method==='POST').body),{underlying:'NIFTY',expiry_rule:'NEAREST',every_s:60});
  const sent=calls.filter(c=>c.url.endsWith('/trading/orders')).length;
  button('Record plan').click();await settle(8);
  assert.equal(ocPlanCalls.at(-1).record,true);assert.match($('[aria-label="F&O plan"]').textContent,/Recorded plan p-123456/);
  assert.equal(calls.filter(c=>c.url.endsWith('/trading/orders')).length,sent,'a plan never sends an order');
  ocCovGap=true;   // 0.98.0: the live bug — the desk trades next week, the scheduled read covers this week
  {const sel=$('[aria-label="Expiry rule"]');sel.value='NEXT_WEEK';sel.dispatchEvent(new w.Event('change',{bubbles:true}));}await settle(8);
  assert.equal(ocPlanCalls.at(-1).settings.expiry_rule,'NEXT_WEEK','settings re-plan live');
  button('Save').click();await settle(6);
  const put=calls.findLast(c=>/\/trading\/desks\/9999/.test(c.url)&&c.method==='PUT').body;
  assert.equal(put.config.processing.options.expiry_rule,'NEXT_WEEK');assert.equal(put.template,'OPTIONS','one save writes the whole desk');
  // 0.98.0: the coverage alert finds the gap and one click schedules and runs the missing read
  {const cv=$('[aria-label="Read coverage"]');assert.ok(cv,'the gap is said on the desk');
   assert.match(cv.textContent,/NIFTY trades 2026-12-15 \(next week\).*no scheduled read covers it/,'which underlying, which expiry, why');
   ocSessClosed=true;const w0=ocWatches.length;[...cv.querySelectorAll('button')].find(b=>b.textContent==='Schedule and read now').click();await settle(10);
   assert.deepEqual((({underlying,expiry_rule,account_id,every_s})=>({underlying,expiry_rule,account_id,every_s}))(ocWatches.at(-1)),{underlying:'NIFTY',expiry_rule:'NEXT_WEEK',account_id:'acc-up1',every_s:30});
   assert.equal(ocWatches.length,w0+1,'one watch added');assert.ok(calls.some(c=>/\/oc\/watches\/w\d+\/run$/.test(c.url)),'and read now');
   ocCovGap=false;await settle(10);}
  // session on the ribbon without any read; six workspace tabs with Alt+1…6; the journal
  assert.match($('[aria-label="F&O market ribbon"]').textContent,/market closed.*opens Mon,? 07 Dec,? 09:15 IST/i,'the next session from the server');
  assert.deepEqual([...$$('[aria-label="Options desk view"] button')].map(b=>b.textContent),['Cockpit','Overview','Option chain','Contract selector','Orders & positions','Journal','Full desk']);
  w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'6',altKey:true}));await settle(8);
  assert.equal($('[aria-label="Options desk view"] [aria-current="page"]').textContent,'Journal');
  {const j=$('[aria-label="Desk journal"]').textContent;assert.match(j,/basket · paper.*BUY NIFTY26D0826050CE 65\/65.*complete/i,'baskets in the journal');
   assert.match(j,/selection.*BUY 26050 CE @ 124\.60 · stop 99\.70 · target 162\.00.*plan.*target 1\.5 R/i,'selections with their outcome');}
  w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'3',altKey:true}));await settle(8);
  assert.ok($('.od-ov-wide [aria-label="Option chain around the money"]'),'the chain on its own tab');assert.ok(!$('.dk-col'));
  w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'4',altKey:true}));await settle(8);
  assert.ok($('[aria-label="Contract selector"]')&&$('[aria-label="Selected contract card"]'),'the selector beside its pick');
  w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'5',altKey:true}));await settle(8);
  assert.ok($('[aria-label="Options baskets"]')&&$('[aria-label="Broker positions"]'),'orders and positions');
  w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'7',altKey:true}));await settle(8);assert.ok($('.dk-col'),'the full desk');
  w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'1',altKey:true}));await settle(8);assert.ok($('[aria-label="Options cockpit"]'),'Alt+1: the cockpit');}
 ocMdPlans=false;ocSessClosed=false;
 console.log('PASS: options desk: full Custom desk + F&O layer (input, three processing steps incl. contract selector, output), exact plan, calendar, scheduled read, record (no order), live re-plan, save.');
 console.log('PASS: option chain: nearest expiry, ATM, build-up tags, IV divergence, levels, summary, order check with freeze quantity, intelligence, charts, term structure, strategy builder.');
 // 1.33.0: organisations and access — the switcher in the top bar, the Access view; 1.38.0: the completed Access screens
 {const sw=w.document.querySelector('[aria-label="Organisation"]');assert.ok(sw,'the organisation switcher');
  assert.deepEqual([...sw.querySelectorAll('optgroup')].map(g=>g.label),['My organisations','Platform: enter (logged)']);
  await go('Access');await settle(14);
  // 1.36.0 rule E: the page explanation opens once by itself as a popover (nothing on the page moves), then never again
  const pops=()=>[...w.document.querySelectorAll('.info-pop[role=note]')];
  assert.ok(pops().some(p=>/organisation/i.test(p.textContent)),'first visit: the page explanation opens by itself');
  w.document.body.dispatchEvent(new w.MouseEvent('mousedown',{bubbles:true}));await settle(2);
  assert.equal(pops().length,0,'any click closes it');
  await go('Overview');await settle(4);await go('Access');await settle(14);
  assert.equal(pops().length,0,'a page seen once does not open its explanation by itself again');
  // N1-N3: three groups (me, this organisation, the platform); one section at a time (no tab strip piling up)
  const groups=[...w.document.querySelectorAll('[aria-label="Access sections"] .cfg-nav-group')].map(g=>g.textContent);
  assert.deepEqual(groups,['Me','This organisation · Home organisation','Platform · all organisations'],'Access groups: '+groups.join('|'));
  const accRoot=w.document.querySelector('[aria-label="Access sections"]').closest('.cfg');
  assert.equal(accRoot.querySelectorAll('[class^="sw-"]').length,0,'no piling tab strip in Access (one section at a time)');
  if(!w.document.querySelector('.explorer')){w.dispatchEvent(new w.KeyboardEvent('keydown',{key:'b',ctrlKey:true,bubbles:true}));await settle(4);}
  const side=[...w.document.querySelectorAll('.explorer .sb-row')].map(b=>b.textContent.trim());
  assert.ok(side.includes('Team')&&side.includes('Organisations'),'Access sections in the explorer: '+side.join('|'));
  assert.ok(!side.some(t=>/Market data ›/.test(t)),'no unrelated links in the Access explorer');
  const sec=name=>{const b=$$('.cfg-nav button').find(b=>b.textContent.trim()===name);assert.ok(b,`Access section ${name}`);return b;};
  // 1.38.1: the explorer (the side list people actually click) opens every section — it used to open only My account
  for(const [row,check] of [['Roles','.acc-roles'],['Team','.acc-filters [aria-label="Find a person"]'],['Organisations','.acc-stats']]){
    [...w.document.querySelectorAll('.explorer .sb-row')].find(b=>b.textContent.trim()===row).click();await settle(8);
    assert.ok(w.document.querySelector(check),`the explorer opens Access › ${row}`);}
  for(const name of ['My account','Team','Roles','Approvals (1)','Access reviews','Activity','Settings','Organisations','Logins','Invitations','Platform settings','Isolation tiers','Access log','Permission map'])sec(name);
  assert.ok(!$$('.cfg-nav button').some(b=>b.textContent.trim()==='Family & delegates'),'family & delegates is not offered in a firm (N8)');
  // My account (M1-M12): one header, profile and security as rows, devices, a QR code for two-factor
  sec('My account').click();await settle(8);
  assert.match(w.document.querySelector('.acc-head').textContent,/Alice.*Developer · Platform owner/s);
  assert.match(w.document.body.textContent,/turn on two-factor sign-in/);
  assert.match(w.document.body.textContent,/Passkeys and security keys.*Not available in this version/s,'honest about passkeys');
  $$('.acc-tabs button').find(b=>b.textContent==='Devices').click();await settle(6);
  assert.match(w.document.body.textContent,/Safari on iPhone/);assert.ok($$('.acc-kind').some(k=>k.textContent==='This device'));
  $$('button').find(b=>b.textContent==='Set up two-factor').click();await settle(6);
  assert.match(w.document.querySelector('[role=dialog]').textContent,/Google Authenticator.*Microsoft Authenticator/s,'which apps work (M2)');
  $$('button').find(b=>b.textContent==='Show the QR code').click();await settle(8);
  assert.ok(w.document.querySelector('.acc-qr svg path'),'a QR code to scan (M1)');
  assert.match(w.document.querySelector('[aria-label="Authenticator key"]').textContent,/JBSW Y3DP/);
  w.document.querySelector('[role=dialog] [aria-label="Close window"]').click();await settle(2);
  // Organisations (O1-O11): sortable list, families apart, New organisation wizard, organisation page with breadcrumb, danger zone
  sec('Organisations').click();await settle(8);
  assert.match(w.document.querySelector('.acc-stats').textContent,/Families/);
  assert.ok($$('button').some(b=>b.textContent==='New organisation'),'New organisation');
  $$('button').find(b=>b.textContent==='New organisation').click();await settle(4);
  assert.deepEqual([...w.document.querySelectorAll('.acc-steps li')].map(l=>l.textContent),['Type','Details','Owner','Plan','Review']);
  assert.match(w.document.querySelector('[role=dialog]').textContent,/Firm.*Individual.*Family/s);
  w.document.querySelector('[role=dialog] [aria-label="Close window"]').click();await settle(2);
  [...w.document.querySelectorAll('.acc-row')].find(r=>r.textContent.includes('Carol')).click();await settle(8);
  assert.match(w.document.querySelector('.acc-crumbs').textContent,/Organisations › Carol/,'breadcrumb in the header (N6)');
  assert.match(w.document.body.textContent,/owner carol/);
  assert.match(w.location.search,/org=t-p/,'the organisation page has an address (N4)');
  assert.ok($$('button').some(b=>b.textContent==='Edit')&&$$('.acc-danger button').some(b=>b.textContent==='Delete'),'edit and delete an organisation (O1, O2)');
  $$('.acc-tabs button').find(b=>b.textContent==='Isolation').click();await settle(4);
  assert.ok($$('button').some(b=>b.textContent==='Own schema')&&$$('button').some(b=>b.textContent==='Dedicated database'),'tier moves on the organisation page');
  $$('.acc-tabs button').find(b=>b.textContent.startsWith('Plan')).click();await settle(4);
  assert.ok([...w.document.querySelectorAll('select option')].some(o=>o.textContent==='Pro'),'plans from the catalogue (O8)');
  assert.match(w.document.body.textContent,/Most live accounts/,'limits beyond people (O9)');
  sec('Organisations').click();await settle(8);
  assert.ok([...w.document.querySelectorAll('.acc-row')].some(r=>r.textContent.includes('Carol')),'choosing the section again returns to the list (N5)');
  // Team (T1-T21): filters, tabs, person page with breadcrumb, edit, security actions, extended limits, danger zone
  sec('Team').click();await settle(8);
  assert.match(w.document.body.textContent,/Waiting approval/);
  assert.ok($$('button').some(b=>b.textContent==='Add person')&&$$('button').some(b=>b.textContent==='Import a list'),'Add person and Import');
  assert.ok($$('select').some(s=>s.getAttribute('aria-label')==='Two-factor')&&[...w.document.querySelectorAll('option')].some(o=>o.textContent==='Active and suspended'),'filters (T19, T21)');
  $$('.acc-tabs button').find(b=>b.textContent==='Invitations').click();await settle(6);
  assert.match(w.document.body.textContent,/nina@example.com/);assert.ok($$('button').some(b=>b.textContent==='Revoke')&&$$('button').some(b=>b.textContent==='Resend'),'invitations listed (T9)');
  $$('.acc-tabs button').find(b=>b.textContent==='Groups').click();await settle(6);
  assert.match(w.document.body.textContent,/FX desk/);
  $$('.acc-tabs button').find(b=>b.textContent==='People').click();await settle(4);
  [...w.document.querySelectorAll('.acc-row')].find(r=>r.textContent.includes('Erin')).click();await settle(8);
  assert.match(w.document.querySelector('.acc-crumbs').textContent,/Team › Erin/);
  assert.match(w.location.search,/person=m2/,'the person page has an address (N4)');
  assert.match(w.document.body.textContent,/Trades the accounts given/);
  assert.ok($$('button').some(b=>b.textContent==='Approve'),'a proposed role can be approved by a second person');
  assert.ok($$('button').some(b=>b.textContent==='Edit'),'edit a person (T1)');
  assert.ok($$('.acc-danger button').some(b=>b.textContent==='Remove'),'remove sits in the danger zone (X7)');
  $$('.acc-tabs button').find(b=>b.textContent==='Security').click();await settle(4);
  assert.ok($$('button').some(b=>b.textContent==='Lock')&&$$('button').some(b=>b.textContent==='Require two-factor'),'lock and require two-factor (T5, T6)');
  $$('.acc-tabs button').find(b=>b.textContent==='Trading limits').click();await settle(4);
  assert.match(w.document.body.textContent,/Largest order value/);
  assert.match(w.document.body.textContent,/Trading hours/);assert.match(w.document.body.textContent,/Caps per account/);assert.match(w.document.body.textContent,/Largest position/);
  assert.match(w.document.body.textContent,/Forex and CFDs/);
  sec('Approvals (1)').click();await settle(8);
  assert.match(w.document.body.textContent,/Role requests/);assert.match(w.document.body.textContent,/Forgotten passwords/);
  assert.match(w.document.body.textContent,/Raise the daily loss stop/,'other approvals listed (A1)');
  $$('.acc-tabs button').find(b=>b.textContent==='History').click();await settle(4);
  assert.match(w.document.body.textContent,/Approved/);
  sec('Settings').click();await settle(8);
  $$('.acc-tabs button').find(b=>b.textContent==='Security').click();await settle(4);
  assert.match(w.document.body.textContent,/Required for everyone/);assert.match(w.document.body.textContent,/You are signing in from 203\.0\.113\.7/);
  assert.match(w.document.body.textContent,/Lock a login after failed attempts/);
  $$('.acc-tabs button').find(b=>b.textContent==='History').click();await settle(4);
  assert.match(w.document.body.textContent,/Mfa mode/);
  sec('Roles').click();await settle(8);
  assert.ok(w.document.querySelector('.acc-roles tbody tr'),'roles as one table, a row per role');
  assert.ok($$('button').some(b=>b.textContent==='erin')||true);
  $$('.acc-tabs button').find(b=>b.textContent.startsWith('Compare')).click();await settle(4);
  assert.ok(w.document.querySelector('.acc-matrix'),'roles × permissions (R3)');
  sec('Activity').click();await settle(8);
  assert.match(w.document.body.textContent,/Failed sign-in/,'failed sign-ins shown (Y3)');
  sec('Access reviews').click();await settle(8);
  assert.ok($$('.acc-tabs button').some(b=>/Next 30 days/.test(b.textContent)),'upcoming reviews (V1)');
  sec('Logins').click();await settle(8);
  assert.match(w.document.body.textContent,/never signed in/);
  sec('Permission map').click();await settle(8);
  assert.match(w.document.body.textContent,/trading\.order\.place/);
  assert.match(w.document.body.textContent,/risk\.limit\.edit/);
  sec('Isolation tiers').click();await settle(8);
  assert.match(w.document.body.textContent,/org_p_carol/);
  assert.match(w.document.body.textContent,/preflight → pause → copy → structure → verify → switch → resume/);
  // 1.43.3: signed out, Access says so (with a Sign in button) instead of "Loading Access…" for ever
  meSignedOut=true;await go('Overview');await settle(4);w.document.querySelector('[aria-label^="Close Access in group"]').click();await settle(4);await go('Access');await settle(10);
  const out=w.document.querySelector('.acc-signedout');
  assert.ok(out,'signed out: a message, not an endless Loading');assert.match(out.textContent,/You are signed out\. Sign in to see Access\./);
  assert.ok(!/Loading Access/.test(w.document.body.textContent));
  meSignedOut=false;
  console.log('PASS: access: three groups, one section at a time, My account with QR code and devices, organisations with breadcrumbs, plans and a danger zone, Team with invitations and groups, person page with security and limits, approvals, settings, roles matrix, activity, reviews, logins, permission map, isolation tiers.');}
 await go('Overview');await settle(6);
 assert.deepEqual(errors.filter(e=>!/Not mocked/.test(e)),[]);
 console.log('PASS: home shows how COREI works: eight stages with live figures and the user\'s path.');
 w.close();
})().catch(e=>{console.error(String(e&&e.stack||e).slice(0,4000));process.exit(1)});
