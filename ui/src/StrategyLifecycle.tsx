/* Strategy lifecycle actions: rename, archive, restore, delete permanently (1.37.0, DEC-189).
 * Why it exists: a strategy made for a test or by mistake could not be removed, and its code could not be changed on screen
 * although the server allowed it. One panel, used by the Studio header and by Strategies & evidence, so both behave alike.
 * Purpose: RenameForm (name; code with a reason), LifecycleActions (archive / restore / delete with the server's own
 * reasons when an action is not allowed), ScopeBadge (Universal or the instruments it is limited to).
 * Must never: offer an action the server refuses without saying why; delete without the reason and the typed code; decide
 * anything itself (the server checks every rule again in the same transaction). */
import { useState, type FormEvent } from 'react';
import { api } from './Configuration';
import type { Row } from './StageShell';

export function ScopeBadge({ strategy, version }: { strategy?: string[] | null; version?: string[] | null }) {
  const s = (strategy ?? []).filter(Boolean), v = (version ?? []).filter(Boolean);
  const list = v.length ? v : s;
  const differs = s.length > 0 && v.length > 0 && s.join(',') !== v.join(',');
  const text = list.length ? `Only: ${list.slice(0, 3).join(', ')}${list.length > 3 ? ` +${list.length - 3}` : ''}` : 'Universal';
  const title = list.length ? `Runs only on ${list.join(', ')}` : 'Runs on any instrument (no instrument list on the strategy or this version)';
  return <span className="sflow-scope" data-scope={list.length ? 'LIMITED' : 'UNIVERSAL'} title={differs ? `${title}. The strategy says ${s.join(', ')}; this version says ${v.join(', ')}.` : title}>
    <span className={`cfg-pill ${list.length ? 'demo' : 'ok'}`}>{text}</span>{differs && <span className="cfg-pill warn" title="Strategy and version lists differ">differs</span>}</span>;
}

export function RenameForm({ s, onDone, onCancel }: { s: Row; onDone: (m: string) => void; onCancel: () => void }) {
  const [name, setName] = useState(String(s.name ?? '')), [code, setCode] = useState(String(s.code ?? '')), [reason, setReason] = useState('');
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const codeChanged = code.trim().toUpperCase() !== s.code;
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setBusy(true);
    try {
      await api(`config/strategies/${s.strategy_id ?? s.id}`, 'PUT', { code: code.trim().toUpperCase(), name: name.trim(), description: s.description ?? '',
        status: s.status, version: s.version, ...(codeChanged ? { reason } : {}) });
      onDone(codeChanged ? `Renamed to ${code.trim().toUpperCase()}; runs, orders and history stay linked.` : 'Name saved.');
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  return <form className="slife-form" aria-label="Rename strategy" onSubmit={e => void submit(e)}>
    <label className="sf"><span className="sf-l">Name</span><span className="sf-c"><input aria-label="Strategy name" required maxLength={120} value={name} onChange={e => setName(e.target.value)} /></span></label>
    <label className="sf"><span className="sf-l">Code</span><span className="sf-c"><input aria-label="New strategy code" required maxLength={32} pattern="[A-Za-z][A-Za-z0-9_]{1,31}" value={code} onChange={e => setCode(e.target.value)} /></span>
      <small className="sf-h">Letters, digits, underscore. Everything links by an internal id, so a new code keeps runs, orders and history.</small></label>
    {codeChanged && <label className="sf"><span className="sf-l">Reason</span><span className="sf-c"><input aria-label="Reason for the code change" required minLength={5} maxLength={500} value={reason} onChange={e => setReason(e.target.value)} /></span>
      <small className="sf-h">Kept in the audit log with the old and new code.</small></label>}
    {err && <p role="alert" className="cfg-error">{err}</p>}
    <div className="intel-bar"><button className="primary" disabled={busy || (codeChanged && reason.trim().length < 5)}>Save</button><button type="button" onClick={onCancel}>Cancel</button></div>
  </form>;
}

/* life = GET config/strategies/{id}/lifecycle */
export function LifecycleActions({ life, onDone, onDeleted, start = '' }: { life: Row; onDone: (m: string) => void; onDeleted: (code: string) => void; start?: '' | 'archive' | 'restore' | 'delete' }) {
  const [mode, setMode] = useState<'' | 'archive' | 'restore' | 'delete'>(start), [reason, setReason] = useState(''), [typed, setTyped] = useState('');
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const f: Row = life.facts ?? {};
  const go = async () => {
    setErr(''); setBusy(true);
    try {
      if (mode === 'delete') {
        await api(`config/strategies/${life.strategy_id}`, 'DELETE', { version: life.version, reason, confirm_code: typed });
        onDeleted(life.code); return;
      }
      await api(`config/strategies/${life.strategy_id}/${mode}`, 'POST', { version: life.version, reason });
      setMode(''); setReason(''); onDone(mode === 'archive' ? `${life.code} archived: hidden from lists and read-only until restored.` : `${life.code} restored.`);
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  const ready = reason.trim().length >= 5 && (mode !== 'delete' || typed.trim().toUpperCase() === life.code);
  return <div className="slife" aria-label="Strategy lifecycle">
    <p className="cfg-note">{f.versions ?? 0} version(s) · {f.deployments ?? 0} run(s) · {f.backtests ?? 0} backtest(s) · {f.research_trials ?? 0} research trial(s)</p>
    <div className="intel-bar">
      {life.status !== 'ARCHIVED' && <button type="button" disabled={!life.can_archive} title={life.archive_blocked ?? 'Hide it from lists and make it read-only; restorable'}
        onClick={() => { setMode('archive'); setErr(''); }}>Archive…</button>}
      {life.can_restore && <button type="button" onClick={() => { setMode('restore'); setErr(''); }}>Restore…</button>}
      <button type="button" className="danger" disabled={!life.can_delete} title={life.delete_blocked ?? 'Remove it for good (it never traded)'}
        onClick={() => { setMode('delete'); setErr(''); }}>Delete permanently…</button>
    </div>
    {life.status !== 'ARCHIVED' && life.archive_blocked && <small className="cfg-note">Archive: {life.archive_blocked}.</small>}
    {life.delete_blocked && <small className="cfg-note">Delete permanently: not possible — {life.delete_blocked}.</small>}
    {mode && <form className="slife-form" aria-label={`${mode} strategy`} onSubmit={e => { e.preventDefault(); void go(); }}>
      <p className={mode === 'delete' ? 'cfg-error' : 'cfg-note'}>{mode === 'archive' ? 'Archived strategies leave every list and cannot be changed or run until restored. Nothing is deleted.'
        : mode === 'restore' ? 'Restore returns it to its previous status (active or retired).'
        : 'Deletes the strategy, its versions and its research jobs for good. Its backtests stay counted as research trials, and a record of who deleted it and why is kept. This cannot be undone.'}</p>
      <label className="sf"><span className="sf-l">Reason</span><span className="sf-c"><input aria-label={`Reason to ${mode}`} required minLength={5} maxLength={500} value={reason} onChange={e => setReason(e.target.value)} /></span></label>
      {mode === 'delete' && <label className="sf"><span className="sf-l">Type {life.code}</span><span className="sf-c"><input aria-label="Type the strategy code to confirm" value={typed} onChange={e => setTyped(e.target.value)} /></span></label>}
      {err && <p role="alert" className="cfg-error">{err}</p>}
      <div className="intel-bar"><button className={mode === 'delete' ? 'danger' : 'primary'} disabled={busy || !ready}>
        {mode === 'archive' ? 'Archive' : mode === 'restore' ? 'Restore' : 'Delete permanently'}</button><button type="button" onClick={() => setMode('')}>Cancel</button></div>
    </form>}
  </div>;
}
