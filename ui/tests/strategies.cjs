// 1.49.0 (DEC-214, Part 3C): one readiness answer on every strategy screen. The Strategy book, Strategies & evidence and the
// Strategy Studio show the server's label and next step word for word; the seven gates show five different states (never
// evaluated is not "failed"); the Paper record shows the result after costs with what it is counted over and health with
// the time it was measured; "Records differ" says what differs; the candidate and its Paper record are named with a
// reason; the two Retail / Professional / Institutional policies are shown with their own names.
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
 const layout={version:1,workspace:'Research',activity:'Strategies',groups:[['Strategies']],active:['Strategies'],focus:0,left:false,right:false,bottom:false,axis:'row',leftWidth:220,rightWidth:270,bottomHeight:180,maximized:false};
 const dom=new JSDOM('<html><body><div id="root"></div></body></html>',{url:'https://corei-os-mini.coreeye.in',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window;const errors=[];w.addEventListener('error',e=>errors.push(e.message));
 w.HTMLElement.prototype.scrollIntoView=function(){};
 w.localStorage.setItem('corei-os-mini.workstation.layout.v1',JSON.stringify(layout));
 w.confirm=()=>true;w.prompt=()=>'';
 const ok=(body,status=200)=>({ok:true,status,json:async()=>body});
 const calls=[];
 const now=new Date().toISOString();
 const NEXT='Review the paper results (result after costs: net -511.20 USD after 12.40 costs on 42 closed trade(s)). Then resume the run to extend the record, send the case back to Research, or retire it.';
 const gate=(g,name,state,text,extra={})=>({gate:g,name,state,text,passed:state==='PASSED'?true:state==='FAILED'?false:null,at:state==='NEVER'?null:now,by:state==='NEVER'?null:'ops',failing:[],waiver:null,...extra});
 const gates={G0:gate('G0','Idea recorded','PASSED','Passed: evaluated 09 Dec 2026 04:00 UTC by ops'),G1:gate('G1','Definition valid','PASSED','Passed: evaluated 09 Dec 2026 04:00 UTC by ops for v1'),
  G2:gate('G2','Research evidence','NEVER','Never evaluated'),G3:gate('G3','Robustness','EXPIRED','Expired: evaluated 01 Nov 2026 10:00 UTC by ops for v1, 61 days ago (a result is current for 30 days)'),
  G4:gate('G4','Paper record','FAILED','Failed: evaluated 09 Dec 2026 04:11 UTC by ops for v1',{failing:['result after costs: net -511.20 USD after 12.40 costs on 42 closed trade(s)']}),
  G5:gate('G5','Pilot and compliance','WAIVED','Waived by risk until 20 Jan 2027 00:00 UTC for this version: owner accepts (never evaluated)',{waiver:{by:'risk',scope:'this version'}}),
  G6:gate('G6','Live approval','NEVER','Never evaluated')};
 const ready={strategy_id:'s1',code:'EMA_EURUSD_M5',stage:'PAPER',observed_stage:'PAUSED',mode:'PROFESSIONAL',state:'REVIEW_PAPER',label:'Paper paused · Review paper results',next_step:NEXT,
  verdict:'REVIEW_PAPER',run:{state:'PAUSED',kind:'PAPER',of_candidate:true},reasons:['result after costs: net -511.20 USD after 12.40 costs on 42 closed trade(s)','active paper days: 2 active day(s) with an evaluated bar'],
  candidate:{version_id:'v1',number:1,state:'APPROVED',basis:'LATEST_APPROVED',basis_text:'the latest approved version',logic_hash:'abcdef1234567890',approved_by:'risk',approved_at:'2026-11-17T19:42:00+00:00',evidence_snapshot:false},
  record:{deployment_id:'d1',account:'PAPER_01',book:'PAPER',symbol:'EURUSD',timeframe:'M5',status:'PAUSED',chosen:'the only Paper run of v1',active_days:{days:2,bars:480},
   performance:{fills:88,closed_trades:42,signals:130,net_after_costs:'-511.20',costs:'12.40',currency:'USD',not_measured:null},health:81,decay:'NO_DATA',measured_at:'2026-12-09T04:11:00+00:00',
   needs:{paper_days:20,paper_trades:10}},
  gates,records_differ:{case:'PAPER',records:'PAUSED',text:'Case stage Paper; no run is active: 1 run(s) paused (last change 09 Dec 2026 03:40 UTC)'},limited:false,
  also:['A real-money activation keeps its own checks (account, instrument, order sending, kill switch).','A broker activation before Pilot or Live only records a warning in professional mode.']};
 const fresh={...ready,strategy_id:'s2',code:'NEW_IDEA',stage:'DRAFT',observed_stage:'DRAFT',state:'DRAFT',label:'Draft',next_step:'Build a version and run a backtest with costs (gate G1, then G2).',reasons:[],record:null,
  candidate:null,records_differ:null,run:null,gates:Object.fromEntries(Object.keys(gates).map(g=>[g,gate(g,gates[g].name,'NEVER','Never evaluated')]))};
 const runs={active:0,paused:20,proposed:0,last_signal:'2026-12-09T03:40:00+00:00',text:'0 run(s) active, 20 paused, 0 proposed. Last strategy signal: 09 Dec 2026 03:40 UTC. Nothing is evaluated while every run is paused: resume a run in Strategies › Runtime.'};
 const caseRow=(r,extra={})=>({strategy_id:r.strategy_id,code:r.code,name:r.code,stage:r.stage,observed_stage:r.observed_stage,stage_mismatch:!!r.records_differ,records_differ:r.records_differ,readiness:r,gate_states:r.gates,
  gates:{},health:r.record?r.record.health:null,health_at:r.record?r.record.measured_at:null,decay:null,pnl_today:'0',mode_effective:'PROFESSIONAL',next_action:r.next_step,updated_at:now,...extra});
 const versions=[{id:'v1',number:1,state:'APPROVED',algorithm:'EMA_CROSSOVER',definition_kind:'RULES',definition_hash:'abcdef1234567890',approved_by:'risk',approved_at:'2026-11-17T19:42:00+00:00',
   approval_record:'no evidence snapshot was stored with this approval',evidence:null,approval_exception:null,version:3,strategy_id:'s1',parameters:{timeframe:'M5'},created_by:'ops'},
  {id:'v2',number:2,state:'DRAFT',algorithm:'EMA_CROSSOVER',definition_kind:'RULES',definition_hash:'ffff000011112222',approved_by:null,approval_record:null,version:1,strategy_id:'s1',parameters:{timeframe:'M5'},created_by:'ops'}];
 const detail={...caseRow(ready),hypothesis:'trend after London open',expected_regime:'',failure_condition:'',versions,deployments:[],runs:[],backtests:[],history:[],candidate_version_id:null,paper_deployment_id:null,
  gates:[{gate:'G4',name:'Paper record',passed:false,mode:'PROFESSIONAL',at:now,checks:[{name:'result after costs',passed:false,detail:'net -511.20 USD after 12.40 costs on 42 closed trade(s)',value:'-511.20',threshold:'> 0',kind:'RESULT',measured:true},
    {name:'no edge decay',passed:true,detail:'not measured (not required in professional mode)',value:null,threshold:'OK or WATCH',kind:'INFO',measured:false}]}],
  paper_runs:[{deployment_id:'d1',version_id:'v1',version_number:1,name:'PAPER_01 · EURUSD M5',status:'PAUSED'}]};
 w.fetch=async(url,options={})=>{
  const method=options.method||'GET';const body=options.body?JSON.parse(options.body):undefined;calls.push({url,method,body});
  if(url.endsWith('/operator/session'))return ok({username:'ops',display_name:'Ops',roles:['ADMIN','TRADING_OPS','RISK_APPROVER'],must_change_password:false});
  if(url.includes('/strategy-intel/readiness'))return ok({items:{s1:ready,s2:fresh},runs});
  if(url.includes('/strategy-intel/runs-line'))return ok(runs);
  if(url.includes('/strategy-intel/cases/s1/candidate')&&method==='POST')return ok(ready);
  if(url.includes('/strategy-intel/cases/s1'))return ok(detail);
  if(url.includes('/strategy-intel/cases'))return ok({items:[caseRow(ready),caseRow(fresh)],stages:[],gates:{},runs});
  if(url.includes('/strategy-intel/settings'))return ok({values:{mode:'PROFESSIONAL',thresholds:{RETAIL:{paper_days:10,paper_trades:5,paper_require_decay:false},PROFESSIONAL:{paper_days:20,paper_trades:10,paper_require_decay:true},
    INSTITUTIONAL:{paper_days:20,paper_trades:30,paper_require_decay:true}}},defaults:{},modes:['RETAIL','PROFESSIONAL','INSTITUTIONAL'],policy_name:'Strategy gates (stage moves G0–G6)',
    other_policy:{name:'Strategy evidence profile (version approval)',value:'RETAIL',where:'Risk › Limits'}});
  if(url.includes('/config/strategies/s1/versions'))return ok({items:versions});
  if(url.includes('/config/strategies/s1/lifecycle'))return ok({id:'s1',code:'EMA_EURUSD_M5',name:'EMA EURUSD M5',status:'ACTIVE',applies_to:[]});
  if(url.includes('/config/strategies'))return ok({items:[{id:'s1',code:'EMA_EURUSD_M5',name:'EMA EURUSD M5',status:'ACTIVE',version:1,version_count:2,latest_approved:1,active_deployments:0,applies_to:[]},
    {id:'s2',code:'NEW_IDEA',name:'New idea',status:'ACTIVE',version:1,version_count:1,latest_approved:null,active_deployments:0,applies_to:[]}]});
  if(url.includes('/studio/overview'))return ok({items:[{strategy_id:'s1',code:'EMA_EURUSD_M5',name:'EMA EURUSD M5',stage:'PAPER',next_action:NEXT,health:81}]});
  if(url.includes('/studio/versions/v1'))return ok({version:{id:'v1',strategy_id:'s1',code:'EMA_EURUSD_M5',name:'EMA EURUSD M5',number:1,state:'APPROVED',applies_to:[]},definition:{universe:{}},hash:'abcdef1234567890',views:['RULES'],
    editable:false,strategy_status:'ACTIVE',tested:null,revisions:[],versions,trials:{jobs:0},case:{stage:'PAPER'},gates:{},runs:[{id:'d1',version:2,mode:'PAPER',status:'PAUSED',symbol:'EURUSD',account_code:'PAPER_01'}],
    next_action:NEXT,readiness:ready,gate_states:gates,protect:{}});
  return ok({items:[]});
 };
 w.eval(js);await settle(14);
 const shownView=()=>[...w.document.querySelectorAll('.group.focused .view > div:not([hidden])')][0]||w.document;
 const $$=s=>{const r=[...shownView().querySelectorAll(s)];return r.length?r:[...w.document.querySelectorAll(s)];};
 const $=s=>$$(s)[0];
 const text=()=>shownView().textContent;
 const fill=(el,value)=>{const proto=el.tagName==='SELECT'?w.HTMLSelectElement.prototype:w.HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(el,value);el.dispatchEvent(new w.Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));};
 const go=async(v,section)=>{w.dispatchEvent(new w.CustomEvent('corei-goto',{detail:{view:v,section}}));await settle(12);};

 // --- the Strategy book
 await go('Strategies','si-cockpit');
 const row=()=>$$('table.intel-table tbody tr').find(r=>/EMA_EURUSD_M5/.test(r.textContent));
 assert.ok(row(),text().slice(0,400));
 assert.match(row().textContent,/Paper paused · Review paper results/i);
 assert.ok(row().textContent.includes(NEXT),'the next step is the server\'s sentence');
 assert.doesNotMatch(row().textContent,/Promote to pilot/);
 const pills=[...row().querySelectorAll('.sflow-gates .cfg-pill')].map(p=>p.textContent.trim());
 assert.deepEqual(pills,['G0 ✓','G1 ✓','G2 –','G3 ⌛','G4 ✗','G5 w','G6 –'],'five states, never evaluated is not failed');
 assert.match(row().querySelector('.sflow-gates').getAttribute('aria-label'),/2 passed · 1 failed · 1 waived · 1 expired · 2 never evaluated/);
 assert.match(row().textContent,/81/);
 assert.match($('[aria-label="Runs"]').textContent,/0 run\(s\) active, 20 paused.*Nothing is evaluated while every run is paused/);
 const draft=$$('table.intel-table tbody tr').find(r=>/NEW_IDEA/.test(r.textContent));
 assert.deepEqual([...draft.querySelectorAll('.sflow-gates .cfg-pill')].map(p=>p.textContent.trim()),['G0 –','G1 –','G2 –','G3 –','G4 –','G5 –','G6 –']);
 console.log('PASS: Strategy book: the readiness label and the server\'s next step, gates in five states, health beside its date, one line about what is running.');

 // --- Strategies & evidence: the same label and the same sentence
 await go('Strategies','registry');
 const reg=()=>{const c=$$('td.next-cell').find(td=>/EMA_EURUSD_M5/.test(td.parentElement.textContent));return c&&c.parentElement;};
 assert.ok(reg(),text().slice(0,400));
 assert.match(reg().textContent,/Paper paused · Review paper results/i);
 assert.ok(reg().querySelector('.next-cell').textContent===NEXT,'Strategies & evidence shows the same next step as the Strategy book');
 assert.doesNotMatch(reg().textContent,/Put it to work/);
 assert.match($('[aria-label="Next step"]').textContent,/EMA_EURUSD_M5: Review the paper results/);
 console.log('PASS: Strategies & evidence: the same readiness label and next step as the Strategy book.');

 // --- Strategy Studio: the same answer, the record with its denominators, what differs, the case with its gate states
 w.history.replaceState(null,'','/?studio_version=v1');
 await go('Strategy Studio','flow-live');await settle(10);
 const panel=()=>$('[aria-label="Readiness"]');
 assert.ok(panel(),text().slice(0,600));
 assert.ok(panel().textContent.includes(NEXT),'the Studio shows the same next step');
 assert.match(panel().textContent,/Paper paused · Review paper results/i);
 const rec=$('[aria-label="Paper record"]').textContent;
 assert.match(rec,/PAPER_01 · EURUSD M5 · paused/);
 assert.match(rec,/2 of 20 active days · 42 of 10 closed trades/);
 assert.match(rec,/result after costs: -511\.20 USD over 42 closed trades, 88 fills, 130 evaluated signals \(costs 12\.40\)/);
 assert.match(rec,/operational health: 81, measured /);
 assert.match(rec,/decay: no data/);
 assert.match($('[aria-label="Candidate"]').textContent,/v1 \(approved\) · the latest approved version · logic #abcdef1234.*no evidence snapshot was stored with this approval/);
 assert.match(panel().textContent,/Records differ: Case stage Paper; no run is active: 1 run\(s\) paused/);
 assert.match($('.sflow-meta .sflow-gates').textContent,/2 passed · 1 failed · 1 waived · 1 expired · 2 never evaluated/);
 assert.doesNotMatch(text(),/of 7 gates passed/);
 const step=$$('.sflow-steps button').find(b=>/Go live/.test(b.textContent));
 assert.ok(step&&!step.classList.contains('done'),'a paused, losing Paper run does not tick "Go live"');
 console.log('PASS: Strategy Studio: the same answer, the Paper record with what it is counted over, health with its time, what differs, "Go live" not ticked.');

 step.click();await settle(10);
 const stored=$('[aria-label="Gate states"]');
 assert.ok(stored,'Go live › Gates lists the stored state of all seven gates before anything is evaluated');
 assert.match(stored.textContent,/G2 Research evidencenever evaluatedNever evaluated/);
 assert.match(stored.textContent,/G4 Paper recordfailed.*✗ result after costs: net -511\.20 USD/);
 const tab=$$('button').find(b=>b.textContent.trim()==='Case & compliance');
 assert.ok(tab,'Go live › Case & compliance');
 tab.click();await settle(10);
 const gateRows=[...$$('table.cfg-table tbody tr')].filter(r=>/^G[0-6]\b/.test(r.textContent.trim()));
 assert.equal(gateRows.length,7,'all seven gates are listed');
 const byGate=g=>gateRows.find(r=>r.textContent.trim().startsWith(g)).textContent;
 assert.match(byGate('G2'),/never evaluated/i);
 assert.match(byGate('G4'),/failed.*result after costs: -511\.20/i);
 assert.match(byGate('G3'),/expired.*61 days ago/i);
 assert.match(byGate('G5'),/waived.*Waived by risk/i);
 const form=$('form[aria-label="Candidate"]');
 assert.ok(form);
 fill(form.querySelector('[aria-label="Candidate version"]'),'v1');await settle(2);
 fill(form.querySelector('[aria-label="Paper record"]'),'d1');await settle(2);
 fill(form.querySelector('[aria-label="Reason for the candidate"]'),'v1 is the one going to pilot');await settle(2);
 form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle(8);
 const sent=calls.find(c=>c.method==='POST'&&/cases\/s1\/candidate/.test(c.url));
 assert.deepEqual(sent&&sent.body,{version_id:'v1',paper_deployment_id:'d1',reason:'v1 is the one going to pilot'});
 console.log('PASS: the case: seven gates with their states and reasons; the candidate version and its Paper record named with a reason.');

 // --- the two policies with their own names
 await go('Strategies','si-settings');
 const two=$('[aria-label="Two policies"]');
 assert.ok(two,text().slice(0,300));
 assert.match(two.textContent,/Strategy gates \(stage moves G0–G6\): professional · a separate policy, Strategy evidence profile \(version approval\): retail \(Risk › Limits\)/);
 assert.ok($('[aria-label="PROFESSIONAL paper_trades"]').value==='10');
 assert.ok($('[aria-label="PROFESSIONAL paper_require_decay"]').checked);
 console.log('PASS: Strategy intelligence settings: both policies named with their own value; closed trades and the decay rule are editable.');
 assert.deepEqual(errors,[]);
 w.close();
})().catch(e=>{console.error(String(e&&e.stack||e).slice(0,4000));process.exit(1)});
