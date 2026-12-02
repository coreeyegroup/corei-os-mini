/**
 * Desk end-to-end flow (0.83.0): the eight stages a trade passes through, for this desk's instruments, accounts and runs.
 *
 * Why it exists: every stage has its own screen in depth, but the desk is where they are joined and execution is
 * controlled; a trader must see at a glance where the chain is broken (no price, range market, flat signals, held
 * decision, risk rejection, UNKNOWN order, open break) and open that stage in one click.
 * Purpose: useDeskFlow (POST /desks/{id}/flow with the settings on screen; 0.87.0: pushed live as server-sent events,
 * every 1 / 5 s, on each bar close, or paused — polling the same rate when a stream cannot open), Spark (trend line), FlowStrip (the chain,
 * one node per stage with its status and headline), FlowWindow (instrument × stage matrix with the detail).
 * Must never: change anything (read model only), or show another desk's runs.
 * Dependencies: Configuration.api, Pickers, nav, StageShell. Consumers: DeskControl, DeskDecision (Intelligence step).
 * Architectural position: UI, My Workspaces › desk.
 */
import { useCallback, useEffect, useState } from 'react';
import { api } from './Configuration';
import { Icon } from './icons';
import { goto } from './nav';
import { FloatWin } from './Pickers';
import { when, type Row } from './StageShell';

/** 0.87.0 how the desk's Processing updates: pushed by the server (Live ≈2 s, 1 s, 5 s), on each bar close of the decision
 *  timeframe, or paused. Pushed updates come as server-sent events; if the stream cannot open (a proxy, an old server) the
 *  same flow is polled at the same rate, and the screen says which. */
export type LiveMode = 'live' | '1' | '5' | 'bar' | 'paused';
const TF_MS: Record<string, number> = { M1: 60e3, M5: 300e3, M15: 900e3, M30: 1800e3, H1: 3600e3, H4: 14400e3, D1: 86400e3 };

export function useDeskFlow(deskId: string, config: unknown, mode: LiveMode | number = 20_000, tf = 'H1') {
  const [flow, setFlow] = useState<Row | null>(null), [error, setError] = useState('');
  const [transport, setTransport] = useState<'stream' | 'poll' | 'paused'>('poll');
  const [received, setReceived] = useState<number | null>(null);
  const key = JSON.stringify(config);
  const live = typeof mode === 'string' && mode !== 'paused';
  const got = (d: Row) => { if (d?.error) setError(String(d.error)); else { setFlow(d); setError(''); setReceived(Date.now()); } };
  const load = useCallback(async () => {
    try { got(await api(`trading/desks/${deskId}/flow`, 'POST', { config, live })); } catch (e) { setError(String((e as Error).message)); }
  }, [deskId, key, live]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (typeof mode === 'number') {   // the old fixed polling (other screens)
      setTransport('poll');
      const t0 = window.setTimeout(load, 400);
      const t = window.setInterval(() => { if (document.visibilityState !== 'hidden') void load(); }, mode);
      return () => { window.clearTimeout(t0); window.clearInterval(t); };
    }
    if (mode === 'paused') { setTransport('paused'); return; }
    let alive = true;
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    const sleep = (ms: number) => new Promise(r => window.setTimeout(r, ms));
    if (mode === 'bar') {   // once just after each close of the decision timeframe's bar
      setTransport('poll');
      const step = TF_MS[tf] ?? 3600e3;
      let t = 0;
      const next = () => { t = window.setTimeout(() => { void load(); next(); }, step - (Date.now() % step) + 2000); };
      void load(); next();
      return () => { alive = false; window.clearTimeout(t); };
    }
    const every = mode === 'live' ? 2 : Number(mode);
    let failures = 0;   // a stream that will not open, or opens but delivers nothing (a buffering proxy): poll instead
    void (async () => {
      await sleep(300);   // settle typing before asking
      while (alive) {
        let quiet = 0;
        const local = typeof AbortController === 'function' ? new AbortController() : null;
        ctrl?.signal.addEventListener('abort', () => local?.abort());
        try {
          if (failures >= 2) throw new Error('stream not usable here');
          const r = await fetch(`/api/trading/desks/${deskId}/flow/stream?every=${every}`, { method: 'POST', credentials: 'same-origin', cache: 'no-store', signal: local?.signal,
            headers: { 'x-corei-request': 'workstation', 'content-type': 'application/json' }, body: JSON.stringify({ config, live: true }) });
          if (!r?.ok || !r.body || typeof r.body.getReader !== 'function' || !String(r.headers?.get?.('content-type') ?? '').includes('text/event-stream')) throw new Error(`stream ${r?.status ?? ''}`);
          const reader = r.body.getReader(), dec = new TextDecoder();
          const arm = () => { window.clearTimeout(quiet); quiet = window.setTimeout(() => local?.abort(), Math.max(10_000, every * 3000)); };
          arm();
          let buf = '', events = 0;
          for (;;) {
            const { value, done } = await reader.read();
            if (done || !alive) break;
            arm();
            buf += dec.decode(value, { stream: true });
            let k;
            while ((k = buf.indexOf('\n\n')) >= 0) {
              const chunk = buf.slice(0, k); buf = buf.slice(k + 2);
              const line = chunk.split('\n').find(l => l.startsWith('data: '));
              if (line && !chunk.startsWith('event: end')) { try { got(JSON.parse(line.slice(6))); events++; setTransport('stream'); failures = 0; } catch { /* a partial event: the next one replaces it */ } }
            }
          }
          window.clearTimeout(quiet);
          if (!events) throw new Error('stream ended without data');
        } catch {
          window.clearTimeout(quiet);
          if (!alive) return;
          failures++;
          setTransport('poll');     // no stream: poll at the same rate
          await load();
          await sleep(every * 1000);
        }
      }
    })();
    return () => { alive = false; ctrl?.abort(); };
  }, [load, mode, tf]); // eslint-disable-line react-hooks/exhaustive-deps
  return { flow, error, reload: load, transport, received };
}

/** A small trend line of the last values (oldest left); empty until two values exist. */
export function Spark({ values, label }: { values: (number | null)[]; label: string }) {
  const v = values.filter((x): x is number => x != null);
  if (v.length < 2) return null;
  const lo = Math.min(...v, -1), hi = Math.max(...v, 1), w = 64, h = 16;
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * w},${h - ((x - lo) / (hi - lo)) * h}`).join(' ');
  const zero = h - ((0 - lo) / (hi - lo)) * h;
  return <svg className="pp-spark" width={w} height={h} role="img" aria-label={`${label}: ${v.slice(-1)[0]}`}><line x1={0} x2={w} y1={zero} y2={zero} className="z" /><polyline points={pts} /></svg>;
}

const DOT: Record<string, string> = { ok: 'ok', warn: 'warn', fail: 'bad', idle: '' };
const SHORT: Record<string, string> = { md: 'Data', mi: 'Market', si: 'Signals', st: 'Strategies', dec: 'Decision', risk: 'Risk', ex: 'Orders', pt: 'Post-trade' };

export function FlowStrip({ flow, error, onStage, onOpen }: { flow: Row | null; error: string; onStage: (key: string) => void; onOpen: () => void }) {
  return <nav className="df-strip" aria-label="End-to-end flow">
    {(flow?.stages ?? []).map((s: Row, i: number) => <button key={s.key} type="button" className={`df-node ${DOT[s.status] ?? ''}`} data-stage={s.key}
      title={`${s.name}: ${s.headline}. ${s.detail}${s.view ? ` Click to open ${s.view}.` : ''}`} onClick={() => onStage(s.key)}>
      <span className="df-i">{i + 1}</span><span className="df-t"><b>{SHORT[s.key] ?? s.name}</b><small>{s.headline}</small></span><span className={`sb-dot ${DOT[s.status] ?? ''}`} aria-label={s.status} /></button>)}
    {!flow && <span className="df-wait">{error ? <span className="cfg-error">{error}</span> : 'Reading every stage…'}</span>}
    <button type="button" className="tb-btn df-open" aria-label="Open the end-to-end flow" onClick={onOpen}><Icon name="layout4" /> Flow</button>
  </nav>;
}

const REG: Record<string, string> = { TREND_UP: '▲ up', TREND_DOWN: '▼ down', RANGE: '↔ range', TRANSITION: '~ trans.', WARMING_UP: '…' };
const tone = (v?: number | null) => v == null ? 'muted' : v >= 20 ? 'ok' : v <= -20 ? 'bad' : 'muted';

/** Instrument × stage: every stage's output per instrument; a row opens its detail. */
export function FlowTable({ flow }: { flow: Row }) {
  const [open, setOpen] = useState<string | null>(null);
  return <table className="cfg-table df-table" aria-label="Flow by instrument"><thead><tr><th>Instrument</th><th>1 Feed</th><th>2 Market</th><th>3 Signals</th><th>4 Strategies</th>
      <th>5 Decision</th><th>6 Risk today</th><th>7 Orders</th><th>8 Position · breaks</th></tr></thead>
      <tbody>{flow.rows.map((r: Row) => [<tr key={r.instrument_id} className={open === r.instrument_id ? 'sel' : ''} onClick={() => setOpen(open === r.instrument_id ? null : r.instrument_id)}>
        <td><b>{r.symbol}</b><br /><small>{r.source ?? 'no source'}{r.pinned ? ' · pinned' : ''}</small></td>
        <td><span className={`pill ${r.md.state === 'LIVE' ? 'ok' : r.md.state === 'CLOSED' ? 'muted' : 'bad'}`}>{String(r.md.state).toLowerCase().replace('_', ' ')}</span>
          <br /><small className="num">{r.md.bid ?? '—'} / {r.md.ask ?? '—'}</small></td>
        <td>{r.mi.now ? <><span className={`pill ${r.mi.now.regime === 'TREND_UP' ? 'ok' : r.mi.now.regime === 'TREND_DOWN' ? 'bad' : 'muted'}`}>{REG[r.mi.now.regime] ?? r.mi.now.regime}</span>
          <br /><small>{Object.entries(r.mi.by_tf ?? {}).map(([t, g]) => `${t}${String(g) === 'TREND_UP' ? '▲' : String(g) === 'TREND_DOWN' ? '▼' : '·'}`).join(' ')}</small></> : <small className="cfg-note">not computed</small>}</td>
        <td>{r.si.mean == null ? <small className="cfg-note">no live score</small> : <><span className={`pill num ${tone(r.si.mean)}`}>{r.si.mean}</span><br /><small>▲{r.si.long} ▼{r.si.short} of {r.si.items.length}</small></>}</td>
        <td>{r.st.active}/{r.st.runs} controlled runs active{r.st.held > 0 && <><br /><small className="bad">{r.st.held} held</small></>}
          {r.st.watched > 0 && <><br /><small>{r.st.watched} watched</small></>}
          <br /><small>{r.st.signals_today} signals today{r.st.last && ` · ${r.st.last.code} ${r.st.last.side} · ${String(r.st.last.state).toLowerCase()}`}</small></td>
        <td>{r.decision.last ? <><span className={`pill ${r.decision.last.outcome === 'PASS' ? 'ok' : r.decision.last.outcome === 'HOLD' ? 'bad' : 'muted'}`}>{r.decision.last.outcome}</span>
          {' '}<small>{r.decision.last.engine ?? ''} {r.decision.last.score ?? ''}{r.decision.last.ai ? ` · AI ${r.decision.last.ai}` : ''}</small></> : <small className="cfg-note">none yet</small>}
          <br /><small>{r.decision.pass} pass · {r.decision.hold} held today</small></td>
        <td><span className="ok">{r.risk.ok}</span> ok · <span className={r.risk.no ? 'bad' : ''}>{r.risk.no}</span> rejected</td>
        <td>{r.orders.today} · {r.orders.working} working{r.orders.unknown ? <><br /><b className="bad">{r.orders.unknown} UNKNOWN</b></> : null}{r.orders.rejected ? <><br /><small className="bad">{r.orders.rejected} rejected</small></> : null}</td>
        <td>{r.post.positions.map((p: Row) => <div key={p.mode}><small>{String(p.mode).toLowerCase()} {p.quantity} · P&L {p.realised} {p.currency}</small></div>)}
          {!r.post.positions.length && <small className="cfg-note">flat</small>}{r.post.breaks ? <div><b className="bad">{r.post.breaks} break(s)</b></div> : null}</td>
      </tr>, open === r.instrument_id && <tr key={`${r.instrument_id}-d`} className="dd-detail"><td colSpan={9}><div className="dd-detail-grid">
        <div><b>Signal scores ({flow.timeframe})</b>{(r.si.items ?? []).map((x: Row) => <div key={x.code} className="dd-kv"><span>{x.code}</span><span className={`num ${tone(x.score)}`}>{x.score ?? '—'}</span><small>{String(x.direction).toLowerCase()}</small></div>)}
          {!r.si.items.length && <small className="cfg-note">No live scores: the Signal intelligence stage has not scored this symbol on {flow.timeframe}.</small>}</div>
        <div><b>Decision</b>{r.decision.last ? <>{(r.decision.last.reasons ?? []).map((x: string, i: number) => <div key={i}><small>{x}</small></div>)}<div><small>{when(r.decision.last.at)}</small></div></> : <div><small>No decision recorded.</small></div>}
          <b>Risk</b>{(r.risk.last_rejection ?? []).map((x: string, i: number) => <div key={i}><small>{x}</small></div>)}{!r.risk.no && <div><small>No rejection today.</small></div>}</div>
        <div><b>Orders by state</b>{Object.entries(r.orders.by_state ?? {}).map(([k, n]) => <div key={k} className="dd-kv"><span>{k.toLowerCase().replace('_', ' ')}</span><span className="num">{String(n)}</span><small /></div>)}
          {!Object.keys(r.orders.by_state ?? {}).length && <small className="cfg-note">No orders today.</small>}</div>
      </div></td></tr>])}</tbody></table>;
}

export function FlowWindow({ flow, onClose, onReload, onStage }: { flow: Row | null; onClose: () => void; onReload: () => void; onStage?: (key: string) => void }) {
  const stages: Row[] = flow?.stages ?? [];
  return <FloatWin title="End-to-end flow" width={1480} onClose={onClose}
    footer={<><small>{flow ? `${flow.rows.length} instrument(s) · decision timeframe ${flow.timeframe} · read ${when(flow.at)} · today = since 00:00 UTC` : ''}</small><span className="push" />
      <button type="button" onClick={onReload}><Icon name="now" /> Refresh</button></>}>
    <div className="df-head">{stages.map((s: Row, i: number) => <button key={s.key} type="button" className={`df-card ${DOT[s.status] ?? ''}`}
      onClick={() => { if (onStage) { onClose(); onStage(s.key); } else if (s.view) goto(s.view, s.section ?? undefined); }} title={s.view ? `Open ${s.view}` : 'Open the decision board'}>
      <small>{i + 1} · {s.name}</small><b>{s.headline}</b><small className="df-d">{s.detail}</small>
      {s.kill_switches?.length ? <small className="cfg-error">{s.kill_switches.map((k: Row) => `${k.scope}: ${k.reason}`).join('; ')}</small> : null}</button>)}</div>
    {flow && <FlowTable flow={flow} />}
  </FloatWin>;
}
