import { useEffect, useState, type ReactNode } from 'react';
import { NextStep } from './NextStep';
import ExecutePanel from './ExecutePanel';
import { api } from './Configuration';
import { goto, openCatalogueSearch, openScanRun } from './nav';
import { Msg, useData, when, type Row } from './StageShell';

export type ScanConfig = { instrument_symbols: string[]; strategy_codes: string[]; grouping: 'instrument' | 'strategy';
  entry_lookback: number; stop_atr: string; reward_risk: string };
const defaults: ScanConfig = { instrument_symbols: [], strategy_codes: [], grouping: 'instrument', entry_lookback: 1, stop_atr: '1.5', reward_risk: '2' };

function Picker({ label, items, selected, code, change, disabled }: {
  label: string; items: Row[]; selected: string[]; code: string; change: (v: string[]) => void; disabled: boolean;
}) {
  const [query,setQuery]=useState(''), [page,setPage]=useState(0);
  const list=items.filter(i=>(String(i[code])+' '+(i.name??'')).toLowerCase().includes(query.toLowerCase()));
  const keys=new Set(selected), max=Math.max(0,Math.ceil(list.length/40)-1), offset=Math.min(page,max)*40;
  return <details className="mw-picker"><summary>{label} · {selected.length} selected / {items.length}</summary>
    <input aria-label={'Search '+label} value={query} onChange={e=>{setQuery(e.target.value);setPage(0);}} />
    <div className="mw-actions">
      <button disabled={disabled||!list.length} onClick={()=>change([...new Set([...selected,...list.map(i=>String(i[code]))])])}>Select matching</button>
      <button disabled={disabled||!selected.length} onClick={()=>change([])}>Clear selection</button>
    </div>
    <div className="mw-picker-list">{list.slice(offset,offset+40).map(i=>{
      const k=String(i[code]);
      return <label key={k}><input type="checkbox" checked={keys.has(k)} disabled={disabled}
        onChange={e=>change(e.target.checked?[...selected,k]:selected.filter(x=>x!==k))}/>{k}{i.name?' · '+i.name:''}{i.has_source===false?' · No mapped data':''}{i.approved===false?' · no approved version (draft only)':''}</label>;
    })}{!list.length&&<p>No matching registered items.{code==='symbol'&&query.trim()&&<> <button className="link" onClick={()=>openCatalogueSearch(query.trim())}>Search the broker catalogue for “{query.trim()}” ↗</button></>}</p>}</div>
    <div className="mw-actions"><button disabled={!offset} onClick={()=>setPage(Math.max(0,Math.min(page,max)-1))}>Previous</button>
      <small>{list.length?offset+1:0}–{Math.min(offset+40,list.length)} of {list.length}</small>
      <button disabled={offset+40>=list.length} onClick={()=>setPage(Math.min(max,page+1))}>Next</button></div>
  </details>;
}

/** 0.74.0: the screen that unblocks each kind of blocked pair (approval, mapping, history, freshness). */
const REPAIR: [RegExp, string, () => void][] = [
  [/no approved version/i, 'Backtest and approve (Deployment desks › Strategy pipeline)', () => goto('My Workspaces', 'desks')],
  [/no mapped market-data source|no collection plan/i, 'Map a data source (Market data)', () => goto('Market data', 'plans')],
  [/insufficient closed bars/i, 'Backfill history (Market data)', () => goto('Market data', 'plans')],
  [/freshness|not closed yet/i, 'Check the feed (Market data)', () => goto('Market data')],
];
const repairFor = (reason: string) => REPAIR.find(([re]) => re.test(reason));

/** 0.74.0: a compact row above the chart: what the chart shows, what the scan covers, and the next step — the chart focus
 *  and the scan selection stay independent; "Add to scan" carries one into the other on purpose. */
export function ScanScopeBar({ config, focus, onChange, disabled, arrangement, onArrangement }: {
  config?: ScanConfig | null; focus: string; onChange: (v: ScanConfig) => void; disabled: boolean;
  arrangement?: 'CHART_FIRST' | 'SCAN_FIRST'; onArrangement?: (v: 'CHART_FIRST' | 'SCAN_FIRST') => void;
}) {
  const c = config ?? defaults;
  const [universe] = useData<Row>('trading/studio/scan-universe', 0);
  const registered = (universe?.instruments ?? []).find((i: Row) => i.symbol === focus || (i.aliases ?? []).includes?.(focus));
  const inScan = !!registered && c.instrument_symbols.includes(registered.symbol);
  const pairs = c.instrument_symbols.length * c.strategy_codes.length;
  const next = !c.instrument_symbols.length ? 'choose instruments to scan' : !c.strategy_codes.length ? 'choose strategies'
    : 'validate, save, then Start scan';
  return <div className="mw-scope" role="region" aria-label="Scan scope">
    <span>Chart: <b>{focus || '—'}</b></span>
    <span>Scan: <b>{c.instrument_symbols.length}</b> instrument(s) × <b>{c.strategy_codes.length}</b> strateg{c.strategy_codes.length === 1 ? 'y' : 'ies'} = <b>{pairs}</b> pair(s)</span>
    <span className="mw-next">Next: {next}</span>
    {focus && registered && !inScan && <button disabled={disabled} onClick={() => onChange({ ...c, instrument_symbols: [...c.instrument_symbols, registered.symbol] })}>
      Use {registered.symbol} for the scan</button>}
    {focus && universe && !registered && <button onClick={() => goto('Market data')} title="The chart's symbol is not a registered instrument">
      Register {focus} (Market data) ↗</button>}
    <button onClick={event => {
      const target = event.currentTarget.closest('.my-workspaces')?.querySelector<HTMLElement>('[aria-label="Workspace control"]');
      target?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: 'start' });
    }}>Scan controls ↓</button>
    {onArrangement && <span className="mw-arrange">Layout <select aria-label="Workspace arrangement" disabled={disabled} value={arrangement ?? 'CHART_FIRST'}
      onChange={e => onArrangement(e.target.value as 'CHART_FIRST' | 'SCAN_FIRST')}>
      <option value="CHART_FIRST">Chart first</option><option value="SCAN_FIRST">Scan first</option></select></span>}
  </div>;
}

export default function WorkspaceControl({number,name,config,revision,dirty,saving,saved,onChange,onSave,mapping,children}: {
  number:number; name:string; config?:ScanConfig|null; revision:number; dirty:boolean; saving:boolean; saved:boolean;
  onChange:(v:ScanConfig)=>void; onSave?:()=>void; mapping:ReactNode; children:ReactNode;
}) {
  const c=config??defaults, path='trading/workspaces/'+number+'/scan';
  const [universe,universeError,reloadUniverse]=useData<Row>('trading/studio/scan-universe',0);
  const [run,runError,reloadRun]=useData<Row>(saved?path:null,3000);
  const [job,setJob]=useState<Row|null>(null);
  useEffect(()=>{if(run)setJob(run);},[run]);
  const current=job, running=current?.status==='QUEUED'||current?.status==='RUNNING';
  const [busy,setBusy]=useState(false), [error,setError]=useState('');
  const [readiness,setReadiness]=useState<{key:string;data:Row}|null>(null);
  const [page,setPage]=useState(0), [filter,setFilter]=useState(''), [execRow,setExecRow]=useState<Row|null>(null);
  const [results,resultError,reloadResults]=useData<Row>(current?.id?'trading/studio/scan-runs/'+current.id+'/results?offset='+page*50+(filter?'&status='+filter:''):null,running?3000:0);
  const [summary,,reloadSummary]=useData<Row>(current?.id?'trading/studio/scan-runs/'+current.id:null,running?3000:0);
  const totals=summary?.totals, groups:Row[]=summary?.summary??[], retryable=current?.status==='COMPLETED'&&(totals?.errors??0)>0;
  const instruments:Row[]=universe?.instruments??[], strategies:Row[]=universe?.strategies??[];
  const request={instrument_symbols:c.instrument_symbols,strategy_codes:c.strategy_codes,entry_lookback:c.entry_lookback,stop_atr:c.stop_atr,reward_risk:c.reward_risk};
  const key=JSON.stringify(request), check=readiness?.key===key?readiness.data:null;
  const eligible=!!universe&&c.instrument_symbols.length>0&&c.strategy_codes.length>0&&
    c.instrument_symbols.every(x=>instruments.some(i=>i.symbol===x))&&c.strategy_codes.every(x=>strategies.some(i=>i.code===x))&&
    Number.isInteger(c.entry_lookback)&&c.entry_lookback>=1&&c.entry_lookback<=20&&
    Number(c.stop_atr)>=.1&&Number(c.stop_atr)<=20&&Number(c.reward_risk)>=.1&&Number(c.reward_risk)<=20;
  const locked=busy||saving||running;
  const patch=(v:Partial<ScanConfig>)=>{setReadiness(null);setError('');onChange({...c,...v});};
  async function action(kind:'validate'|'start'|'cancel'|'resume'){
    if(busy)return;
    setBusy(true);setError('');
    try{
      if(kind==='validate')setReadiness({key,data:await api('trading/studio/scan-readiness','POST',request)});
      else {
        const next=kind==='start'?await api(path,'POST',{revision}):await api(path+'/'+current?.id+'/'+kind,'POST');
        setJob(next);setPage(0);reloadRun();reloadResults();reloadSummary();
      }
    }catch(e){setError(e instanceof Error?e.message:String(e));reloadRun();}
    finally{setBusy(false);}
  }
  return <section className="mw-control" aria-label="Workspace control" tabIndex={-1}>
    <header className="mw-header"><div><strong>{name||'Workspace '+number} · Research workspace</strong> <span className="cfg-pill">{current?.status??'Not started'}</span>
      <small> · Start scan queues read-only research; deployments run on <button className="link" onClick={()=>goto('My Workspaces','desks')}>Deployment desks ↗</button></small></div>
      <div className="mw-actions">
        {/* 0.75.0: what Start would use, beside it: unsaved edits are validated but only a saved revision runs */}
        <small className={dirty?'dk-warn':'cfg-note'} aria-live="polite">{dirty?'Unsaved changes — Start runs the saved revision':'Saved revision '+revision}</small>
        {dirty&&onSave&&<button disabled={saving} onClick={onSave}>{saving?'Saving…':'Save'}</button>}
        <button disabled={locked||!eligible} onClick={()=>void action('validate')}>Validate scan</button>
        <button className={dirty ? undefined : 'primary'} disabled={locked||dirty||!saved||!eligible||!!runError} onClick={()=>void action('start')}>Start scan</button>
        <button disabled={busy||!running} onClick={()=>void action('cancel')}>Stop scan</button>
        <button disabled={busy||dirty||!current||!(['FAILED','CANCELLED'].includes(current.status)||retryable)} onClick={()=>void action('resume')}>{retryable?'Retry failed pairs':'Resume saved scan'}</button>
      </div></header>
    {(()=>{ // 0.77.0: one line that says what to do now, with the button for it
      const missing=!c.instrument_symbols.length?'Choose instruments in 01 · Inputs.':!c.strategy_codes.length?'Choose strategies in 02 · Processing.':!eligible?'Some chosen instruments or strategies are not available here, or a setting is out of range: check 01–03.':'';
      if(missing) return <NextStep text={missing}/>;
      if((dirty||!saved)&&onSave) return <NextStep text="Save your changes; Start runs the saved revision." action="Save" onAction={onSave}/>;
      if(running) return <NextStep tone="wait" label="Running" text={`${current?.processed_instruments??0}/${current?.instruments?.length??0} instruments checked. Results appear below as they arrive.`}/>;
      if(current&&retryable) return <NextStep text="Some pairs failed. Retry only those." action="Retry failed pairs" onAction={()=>void action('resume')}/>;
      if(current&&['FAILED','CANCELLED'].includes(current.status)) return <NextStep text="The scan stopped. Resume continues from the last saved instrument." action="Resume" onAction={()=>void action('resume')}/>;
      if(current?.status==='COMPLETED') return <NextStep tone="done" label="Done" text="Read the summary below, or open this run in Studio for every result." action="Open in Studio" onAction={()=>openScanRun(current.id)}/>;
      return <NextStep text="Ready. Start the scan (read-only research: no orders)." action="Start scan" onAction={()=>void action('start')}/>;
    })()}
    <div className="mw-control-grid">
      <fieldset disabled={locked}><legend>01 · Inputs</legend>
        <Picker label="Instruments" items={instruments} selected={c.instrument_symbols} code="symbol" disabled={locked} change={v=>patch({instrument_symbols:v})}/>
        <label>Scan data source <strong>Auto · mapped collection plans</strong></label>
        <label>Scan timeframe <strong>Latest approved strategy version</strong></label>
        {universe?.counts&&<p className="cfg-note mw-coverage">
          {(universe.catalogues??[]).length?<>Broker catalogues: <b>{(universe.catalogues as Row[]).reduce((n,x)=>n+Number(x.catalogue),0).toLocaleString()}</b> symbol(s) on {(universe.catalogues??[]).length} source(s) · </>:null}
          registered <b>{universe.counts.registered}</b> · with collected data <b>{universe.counts.with_source}</b> · strategies approved <b>{universe.counts.approved}</b> of {universe.counts.strategies}.
          {' '}A scan reads registered instruments only. <button className="link" onClick={()=>goto('Market data')}>Find and register more ↗</button></p>}
        <div className="mw-actions"><button onClick={()=>goto('Market data','plans')}>Collection plans ↗</button><button onClick={reloadUniverse}>Refresh universe</button></div>
      </fieldset>
      <fieldset disabled={locked}><legend>02 · Processing</legend>
        <Picker label="Strategies" items={strategies} selected={c.strategy_codes} code="code" disabled={locked} change={v=>patch({strategy_codes:v})}/>
        <label>Group results <select value={c.grouping} onChange={e=>patch({grouping:e.target.value as ScanConfig['grouping']})}><option value="instrument">By instrument</option><option value="strategy">By strategy</option></select></label>
        <details><summary>Scan protection settings</summary>
          <label>Entry lookback<input type="number" min={1} max={20} value={c.entry_lookback} onChange={e=>patch({entry_lookback:Number(e.target.value)})}/></label>
          <label>Stop ATR<input type="number" min=".1" max="20" step=".01" value={c.stop_atr} onChange={e=>patch({stop_atr:e.target.value})}/></label>
          <label>Reward / risk<input type="number" min=".1" max="20" step=".01" value={c.reward_risk} onChange={e=>patch({reward_risk:e.target.value})}/></label>
        </details><button onClick={()=>goto('Strategies')}>Inspect strategies ↗</button>
      </fieldset>
      <fieldset><legend>03 · Outputs</legend>
        <label>Scan output <strong>Read-only opportunities</strong></label>
        <label>Trade execution <strong>Mapped existing deployments</strong></label>
        <label>Potential checks <strong>{c.instrument_symbols.length*c.strategy_codes.length}</strong></label>
        <p className="cfg-note">Start queues a durable research scan. Stop cancels this scan only; Resume continues its saved request. No orders, deployments or global controls change.</p>
        <p className="cfg-note">Execution settings below are inherited from the exact existing deployment. Research scans never submit trades.</p>
      </fieldset>
    </div>
    <Msg error={error||universeError||runError||resultError}/>
    {dirty&&<p className="cfg-note">Save workspace changes before starting.</p>}
    {universe&&!eligible&&<p className="cfg-note">Select available instruments and strategies, and valid protection settings. Clear unavailable saved selections if the registry changed.</p>}
    {check&&<div className="mw-readiness" role="status"><strong>Readiness: {check.ready} / {check.requested} · {when(check.checked_at)}</strong>
      <BlockedSummary items={check.items??[]}/>
      <details><summary>Sources and blocked checks</summary>{(check.items??[]).map((i:Row)=><p key={i.instrument}>{i.instrument} · {i.ready} ready · {i.blocked} blocked · {(i.sources??[]).join(', ')} · {Object.entries(i.reasons??{}).map(([r,n])=>r+': '+n).join('; ')}</p>)}</details></div>}
    {mapping}
    {current&&<section className="mw-scan-results">
      <div className="mw-header"><strong>Latest workspace scan · {current.status}</strong><small>{current.processed_instruments??0}/{current.instruments?.length??0} instruments · {current.total} checks · {when(current.created_at)}</small>
      <button onClick={()=>{reloadRun();reloadResults();}}>Refresh scan</button></div>
      <p className="cfg-note">Frozen selection: {(current.instruments??[]).length} instruments · {(current.strategies??[]).length} strategies. Research results are not executable trade signals.
        {' '}<button className="link" onClick={()=>openScanRun(current.id)}>Open this run in Studio ↗</button></p>
      {totals&&<p className="mw-totals" role="status">Requested <b>{current.total}</b> · evaluated <b>{totals.checked}</b> · signals <b>{totals.signals}</b> · no trigger <b>{totals.no_trigger}</b> · blocked before evaluation <b>{totals.blocked}</b> · errors <b>{totals.errors}</b>
        {current.status==='COMPLETED'&&totals.checked<current.total?<span className="dk-warn"> · {current.total-totals.checked} pair(s) without a result</span>:null}</p>}
      {groups.length>0&&current.mode==='strategy'&&<p className="cfg-note">Ranking basis: best signal strength (0–100) within each strategy. Strength is measured differently by each strategy and is not a probability; trade ideas rank by expected R instead.</p>}
      {groups.length>0&&<div className="mw-results-scroll"><table aria-label="Scan summary"><thead><tr><th>{current.mode==='strategy'?'Strategy':'Instrument'}</th><th>Checked</th><th>Signals</th><th>No trigger</th><th>Blocked</th><th>Errors</th>
        {current.mode==='strategy'&&<><th>Best strength</th><th>Strongest instrument(s)</th></>}{current.mode!=='strategy'&&<th>Strategies signalling</th>}</tr></thead>
        <tbody>{groups.map((g:Row)=><tr key={g.scope}><td><button className="link" onClick={()=>{setFilter('');setPage(0);}}>{g.scope}</button></td><td>{g.checked}</td><td>{g.signals}</td><td>{g.no_trigger}</td><td>{g.blocked}</td><td>{g.errors}</td>
          {current.mode==='strategy'&&<><td>{g.strength??'—'}</td><td>{(g.strongest??[]).join(', ')||'—'}{(g.strongest??[]).length>1?' (tie)':''}</td></>}
          {current.mode!=='strategy'&&<td>{(g.signal_strategies??[]).join(', ')||'—'}</td>}</tr>)}</tbody></table></div>}
      <Msg error={current.failure}/>
      <div className="mw-actions"><label>Filter <select value={filter} onChange={e=>{setFilter(e.target.value);setPage(0);}}><option value="">All</option><option>SIGNAL</option><option>WAIT</option><option>ERROR</option></select></label>
        <button disabled={!page} onClick={()=>setPage(p=>p-1)}>Previous results</button><small>Page {page+1}</small><button disabled={!results?.has_more} onClick={()=>setPage(p=>p+1)}>Next results</button></div>
      <div className="mw-results-scroll"><table aria-label="Scan results"><thead><tr>{['Instrument','Strategy','Version','TF','Source','Bar','Status','Strength','Side','Reason','Entry','Stop','Target',''].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{(results?.items??[]).map((i:Row)=><tr key={i.instrument_symbol+':'+i.strategy_code}>{[i.instrument_symbol,i.strategy_code,
          i.version!=null?`v${i.version}${i.version_state&&i.version_state!=='APPROVED'?' (shadow draft)':''}`:null,i.timeframe,i.account_code?`${i.account_code} · ${i.broker_symbol??''}`:null,
          i.bar_time?when(i.bar_time):null,i.blocked?'BLOCKED':i.status,i.strength,i.side,i.reason,i.entry,i.stop_loss,i.take_profit].map((v,k)=><td key={k}>{String(v??'—')}</td>)}
          <td>{/* 0.79.0: any result can be executed by hand, pre-filled */}<button type="button" onClick={()=>setExecRow({...i,run_id:current.id})}>{i.status==='SIGNAL'&&i.side?'Execute':'Trade by hand'}</button></td></tr>)}</tbody></table>
        {!results?.items?.length&&<p className="cfg-note">No results on this page yet.</p>}</div>
      {execRow&&<ExecutePanel title={`Execute · ${execRow.instrument_symbol} · ${execRow.strategy_code}${execRow.side?` · ${execRow.side}`:''}`} onClose={()=>setExecRow(null)}
        preset={{symbol:execRow.instrument_symbol,account_id:execRow.account_id,side:execRow.side==='SELL'||execRow.side==='SHORT'?'SELL':'BUY',
          origin:{kind:'RESEARCH_SCAN',run_id:execRow.run_id,instrument:execRow.instrument_symbol,strategy:execRow.strategy_code,result_fingerprint:execRow.result_fingerprint},
          order_type:'MARKET',stop_loss:execRow.stop_loss??null,take_profit:execRow.take_profit??null,reason:`Research scan ${execRow.strategy_code} ${execRow.status} ${execRow.timeframe??''}`.trim()}}/>}
    </section>}
    <details className="mw-evidence" open><summary>Trading evidence · focused record</summary>{children}</details>
  </section>;
}

/** Blocked pairs grouped by reason, each with the screen that unblocks it (0.74.0). */
function BlockedSummary({ items }: { items: Row[] }) {
  const by: Record<string, number> = {};
  for (const i of items) for (const [r, n] of Object.entries(i.reasons ?? {})) by[r] = (by[r] ?? 0) + Number(n);
  const rows = Object.entries(by).sort((a, b) => b[1] - a[1]);
  if (!rows.length) return null;
  return <ul className="mw-blocked" aria-label="Blocked pairs">{rows.map(([r, n]) => { const fix = repairFor(r);
    return <li key={r}><b>{n}</b> {r}{fix ? <> · <button className="link" onClick={fix[2]}>{fix[1]} ↗</button></> : null}</li>; })}</ul>;
}
