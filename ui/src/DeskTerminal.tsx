/**
 * Desk terminal panes (0.84.0): Market Watch (left) and the Decision panel (right) around the desk's chart, MT5-style.
 *
 * Why it exists: the desk was one long scrolling form (settings, chart, pipeline, results stacked ~3,000 px). A trader
 * watching markets 10–12 hours a day needs one fixed screen: instruments on the left, the chart in the middle, what the
 * decision layer says about the selected instrument on the right, the Toolbox below; settings in a window.
 * Purpose: MarketWatch — the desk's instruments with price, feed state, market regime, signal score and the last
 * decision, one click selects the instrument for the chart and the panel. DecisionPanel — for the selected instrument:
 * market intelligence (regime per timeframe), signal intelligence (every live score), strategies, the engine's decision
 * (groups, gates, program steps), plan and odds, the AI analyst's answer, whether a BUY / SELL entry passes now, and
 * Buy… / Sell… that open the confirming order ticket.
 * Must never: send an order without the ticket's confirmation, or change desk settings.
 * Dependencies: Configuration.api, StageShell, icons, ExecutePanel, Pickers. Consumers: DeskControl.
 * Architectural position: UI, My Workspaces › desk.
 */
import { useEffect, useState } from 'react';
import { api } from './Configuration';
import ExecutePanel from './ExecutePanel';
import { Icon } from './icons';
import { FloatWin } from './Pickers';
import { when, type Row } from './StageShell';

const REG: Record<string, string> = { TREND_UP: '▲', TREND_DOWN: '▼', RANGE: '↔', TRANSITION: '~', WARMING_UP: '…' };
const tone = (v?: number | null) => v == null ? '' : v >= 20 ? 'ok' : v <= -20 ? 'bad' : '';
const regTone = (g?: string) => g === 'TREND_UP' ? 'ok' : g === 'TREND_DOWN' ? 'bad' : '';

export function MarketWatch({ flow, selected, onSelect, onSettings }: { flow: Row | null; selected: string | null; onSelect: (r: Row) => void; onSettings: () => void }) {
  const rows: Row[] = flow?.rows ?? [];
  return <aside className="tm-watch" aria-label="Market Watch">
    <header className="tm-h"><b>Market Watch</b><small>{rows.length} · {flow?.timeframe ?? ''}</small><span className="push" />
      <button type="button" className="icon-btn" title="Instruments and price sources (Desk settings → Input)" aria-label="Edit instruments" onClick={onSettings}><Icon name="plus" /></button></header>
    <table className="tm-table"><thead><tr><th>Symbol</th><th className="num">Bid</th><th className="num">Ask</th><th title="Market regime on the decision timeframe">Mkt</th><th className="num" title="Mean live signal score">Sig</th></tr></thead>
      <tbody>{rows.map(r => <tr key={r.instrument_id} className={selected === r.instrument_id ? 'sel' : ''} aria-selected={selected === r.instrument_id}
        onClick={() => onSelect(r)} title={`${r.symbol} · ${r.source ?? 'no source'}${r.pinned ? ' (pinned)' : ''} · feed ${String(r.md.state).toLowerCase()}`}>
        <td><span className={`sb-dot ${r.md.state === 'LIVE' ? 'ok' : r.md.state === 'CLOSED' ? '' : 'bad'}`} /> <b>{r.symbol}</b>{r.post?.open ? <small className="tm-pos" title="open position"> ●</small> : null}</td>
        <td className="num">{r.md.bid ?? '—'}</td><td className="num">{r.md.ask ?? '—'}</td>
        <td className={regTone(r.mi.now?.regime)} title={r.mi.now ? `${String(r.mi.now.regime).toLowerCase()} · ${Math.round(r.mi.now.confidence)}%` : 'not computed'}>{REG[r.mi.now?.regime] ?? '—'}</td>
        <td className={`num ${tone(r.si.mean)}`}>{r.si.mean ?? '—'}</td></tr>)}</tbody></table>
    {!rows.length && <p className="tm-empty">{flow ? 'No instruments yet.' : 'Loading…'} <button type="button" className="link" onClick={onSettings}>Choose instruments</button></p>}
  </aside>;
}

export function DecisionPanel({ deskId, config, row, aiOn, onBoard, accountIds }: {
  deskId: string; config: unknown; row: Row | null; aiOn: boolean; onBoard: () => void; accountIds: string[];
}) {
  const [res, setRes] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(''), [ticket, setTicket] = useState<'BUY' | 'SELL' | null>(null);
  const iid = row?.instrument_id ?? null;
  const key = JSON.stringify(config);
  const load = async (ask = false) => {
    if (!iid) return;
    setBusy(ask ? 'ai' : 'engine'); setErr('');
    try { const r: Row = await api(`trading/desks/${deskId}/decide`, 'POST', { config, ask_ai: ask, instruments: [iid] }); setRes(r.rows?.[0] ? { ...r.rows[0], status: r.ai_status, route: r.route } : null); }
    catch (e) { setErr(String((e as Error).message)); } finally { setBusy(''); }
  };
  useEffect(() => { setRes(null); const t0 = window.setTimeout(() => void load(), 300); const t = window.setInterval(() => { if (document.visibilityState !== 'hidden') void load(); }, 60_000);
    return () => { window.clearTimeout(t0); window.clearInterval(t); }; }, [iid, key]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!row) return <aside className="tm-dec" aria-label="Decision panel"><header className="tm-h"><b>Decision</b></header><p className="tm-empty">Select an instrument in Market Watch.</p></aside>;
  const e = res?.engine, vb: string[] = res?.verdict?.BUY ?? [], vs: string[] = res?.verdict?.SELL ?? [];
  return <aside className="tm-dec" aria-label="Decision panel">
    <header className="tm-h"><b>{row.symbol}</b><small>{row.source}{row.pinned ? ' · pinned' : ''} · {e?.timeframe ?? ''}</small><span className="push" />
      <button type="button" className="icon-btn" title="Evaluate now" aria-label="Evaluate now" disabled={!!busy} onClick={() => void load()}><Icon name="now" /></button>
      <button type="button" className="icon-btn" title="Decision board: every instrument" aria-label="Open the decision board" onClick={onBoard}><Icon name="layout4" /></button></header>
    {err && <p className="cfg-error">{err}</p>}
    <div className="tm-body">
      <section className="tm-sec"><h6><span className="dd-tag mi">MI</span> Market</h6>
        <div className="tm-row"><span className={`pill ${regTone(row.mi.now?.regime)}`}>{row.mi.now ? String(row.mi.now.regime).toLowerCase().replace('_', ' ') : 'not computed'}</span>
          {row.mi.now && <small>vol {String(row.mi.now.volatility).toLowerCase()} · {Math.round(row.mi.now.confidence)}%</small>}</div>
        <div className="dd-tfs">{Object.entries(row.mi.by_tf ?? {}).map(([t, g]) => <span key={t} className={`dd-tf ${regTone(String(g))}`} title={`${t}: ${String(g).toLowerCase()}`}>{t} {REG[String(g)] ?? ''}</span>)}</div></section>
      <section className="tm-sec"><h6><span className="dd-tag si">SI</span> Signals <small>mean {row.si.mean ?? '—'} · ▲{row.si.long} ▼{row.si.short}</small></h6>
        {(row.si.items ?? []).map((x: Row) => <div key={x.code} className="tm-bar" title={`${x.code}: ${x.score} (was ${x.previous})`}><span>{x.code.replace(/_/g, ' ').toLowerCase()}</span>
          <i className={`tm-meter ${tone(x.score)}`}><b style={{ width: `${Math.min(50, Math.abs(Number(x.score ?? 0)) / 2)}%`, [Number(x.score ?? 0) >= 0 ? 'left' : 'right']: '50%' }} /></i><span className={`num ${tone(x.score)}`}>{x.score == null ? '—' : Math.round(x.score)}</span></div>)}
        {!(row.si.items ?? []).length && <small className="cfg-note">No live signal score for this symbol on {row.mi.timeframe}.</small>}</section>
      <section className="tm-sec"><h6><span className="dd-tag st">ST</span> Strategies <small>{row.st.active}/{row.st.runs} active · {row.st.signals_today} today</small></h6>
        {row.st.last ? <small className={row.st.last.side === 'BUY' ? 'ok' : row.st.last.side === 'SELL' ? 'bad' : ''}>{row.st.last.code}: {row.st.last.side} · {String(row.st.last.state).toLowerCase()} · {when(row.st.last.bar_time)}</small> : <small className="cfg-note">No signal yet.</small>}</section>
      <section className="tm-sec tm-engine"><h6>Engine <small>{e ? `${String(e.method).toLowerCase()} · ${e.agreement}% agree` : busy ? 'evaluating…' : ''}</small></h6>
        {e ? <><div className="tm-verdict"><span className={`pill big ${e.decision === 'BUY' ? 'ok' : e.decision === 'SELL' ? 'bad' : ''}`}>{e.decision}</span><b className="num">{e.score ?? '—'}</b>
          {res?.odds?.probability != null && <small>hit rate {res.odds.probability}% · {res.odds.trades} trades</small>}</div>
          <div className="tm-groups">{(['mi', 'si', 'st'] as const).map(g => <span key={g} className={tone(e.groups?.[g])}>{g} {e.groups?.[g] ?? '—'}</span>)}</div>
          {(e.holds ?? []).slice(0, 3).map((h: string, i: number) => <small key={i} className="tm-hold">• {h}</small>)}
          {(e.program ?? []).length > 0 && <details className="tm-prog"><summary>Program steps</summary>{e.program.map((p: Row) => <div key={p.name} className="dd-kv"><span>{p.name}</span><span className="num">{String(p.value)}</span><small>L{p.line}</small></div>)}</details>}
          {e.plan && <div className="tm-plan"><span>Entry <b className="num">{e.plan.entry}</b></span><span>Stop <b className="num bad">{e.plan.stop}</b></span>
            <span>Target <b className="num ok">{(e.plan.targets ?? [])[0] ?? '—'}</b></span><span>R:R <b className="num">{e.plan.rr}</b></span></div>}</>
          : <small className="cfg-note">{busy ? 'Evaluating…' : res ? res.note ?? 'No result.' : 'Loading…'}</small>}</section>
      <section className="tm-sec"><h6>AI analyst</h6>
        {res?.ai && !res.ai.error ? <><div className="tm-row"><span className={`pill ${res.ai.decision === 'BUY' ? 'ok' : res.ai.decision === 'SELL' ? 'bad' : ''}`}>{res.ai.decision}</span><b className="num">{res.ai.confidence}%</b></div>
          <small>{res.ai.rationale}</small>{(res.ai.risks ?? []).map((x: string, i: number) => <small key={i}>• {x}</small>)}</>
          : res?.ai?.error ? <small className="dk-warn">{res.ai.error}</small>
          : <button type="button" disabled={!aiOn || !res?.status?.configured || !!busy} title={!res?.status?.configured ? res?.status?.why : !aiOn ? 'Choose an AI role in Desk settings → AI analyst' : 'Ask once; the answer is recorded'}
              onClick={() => void load(true)}>{busy === 'ai' ? 'Asking…' : 'Ask the AI analyst'}</button>}</section>
      <section className="tm-sec"><h6>Entry now <small>route {String(res?.route ?? '').toLowerCase().replaceAll('_', ' ')}</small></h6>
        <div className="tm-entry"><span className={vb.length ? 'dk-warn' : 'ok'} title={vb.join('\n')}>BUY {vb.length ? 'held' : 'passes'}</span><span className={vs.length ? 'dk-warn' : 'ok'} title={vs.join('\n')}>SELL {vs.length ? 'held' : 'passes'}</span></div></section>
    </div>
    <footer className="tm-trade"><button type="button" className="oct-sell" onClick={() => setTicket('SELL')}>Sell…<small className="num">{row.md.bid ?? ''}</small></button>
      <button type="button" className="oct-buy" onClick={() => setTicket('BUY')}>Buy…<small className="num">{row.md.ask ?? ''}</small></button></footer>
    {ticket && <FloatWin title={`New order · ${row.symbol} · ${ticket}`} width={620} onClose={() => setTicket(null)}>
      <ExecutePanel preset={{ instrument_id: row.instrument_id, symbol: row.symbol, side: ticket, account_id: accountIds[0] ?? null, reason: `From the ${row.symbol} decision panel` }}
        accountIds={accountIds} instrumentIds={[row.instrument_id]} title={`Execute · ${row.symbol}`} onClose={() => setTicket(null)} /></FloatWin>}
  </aside>;
}
