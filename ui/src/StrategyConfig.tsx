/* Strategy configuration (split out of Configuration.tsx in 1.26.0, CR-30): the strategy registry (strategies,
 * versions, parameters, evidence) and strategy deployments (instrument, account, data feed and backup feed, sizing,
 * exits). Behaviour is unchanged; Configuration re-exports both, so every importer keeps working.
 * 1.37.0 (DEC-189): Active / Archived / All filter, archive several at once, the code is editable (with a reason),
 * Archive / Restore / Delete permanently in the strategy window (StrategyLifecycle.tsx), and a never-approved draft
 * version can be deleted.
 * Must never: change a version after approval, send an order, or hide a readiness blocker.
 * Dependencies: Configuration (api, Field, Choice, Status, Env, Ready, BLOCKERS, blank, detailLabel), Governance,
 * SignalLibrary, nav. Consumers: TradingViews (Strategies › Strategies & evidence, Deployments), Configuration.
 */
import { GoLive, NextStep } from './NextStep';
import { VersionEvidence, copyToTimeframe } from './Governance';
import { Fragment, useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import type { View } from './layout';
import { goto, openSetupItem, SETUP_GROUPS, setupRowOf, takeStrategyRule, useSection, type StrategyRule } from './nav';
import { SetupGates, SetupHome } from './SetupHome';
import { OperatePath } from './OperatePath';
import { FxRates } from './PaperAccounts';
import Integrations from './Integrations';
import PlatformMode from './PlatformMode';
import DatabaseEditor from './DatabaseEditor';
import FloatingWindow from './FloatingWindow';
import { BridgeNodes } from './BridgeNodes';
import ConnectTree from './ConnectTree';
import { AccountRoutes, Alerts, Approvals, BrokerLogin, BrokerRead, Capabilities, CredentialUse, Evidence, ReferenceData, HealthBoard, ImportAccounts, Policies, SymbolSpecs } from './ConfigControls';
import { BlendEditor } from './SignalLibrary';
import { SubWorkspace } from './SubWorkspace';
import { openWorkflow } from './StrategyWorkflow';
import { useRecordField, writeRecordContext } from './workspaceLinks';
import { homeOf, openStrategyVersion } from './nav';
import { useViewVisible } from './visibility';
import { Info } from './Info';
import { api, BLOCKERS, blank, Choice, detailLabel, Env, Field, Ready, Status, type Row } from './Configuration';
import { LifecycleActions } from './StrategyLifecycle';
import { ReadyPill, useReadiness } from './Readiness';

function GraphRulePicker({ value, change, disabled }: { value: Row; change: (v: Row) => void; disabled?: boolean }) {
  const [lib, setLib] = useState<Row[]>([]), [ver, setVer] = useState<Row | null>(null);
  useEffect(() => { void api('calc/graphs').then(d => setLib((d.items ?? []).filter((g: Row) => g.purpose === 'STRATEGY_RULE'))).catch(() => undefined); }, []);
  useEffect(() => { if (value.graph_code && value.graph_version) void api(`calc/graphs/${value.graph_code}/versions/${value.graph_version}`).then(setVer).catch(() => setVer(null)); else setVer(null); }, [value.graph_code, value.graph_version]);
  const g = lib.find(x => x.code === value.graph_code);
  const approved: Row[] = (g?.versions ?? []).filter((v: Row) => v.status === 'APPROVED');
  const gp: Row = value.graph_parameters ?? {};
  return <>
    <Field label="Calculation graph" hint="An approved strategy-rule graph (Strategies › Calculation graphs); the version is pinned in this strategy version">
      <select aria-label="Strategy graph" required disabled={disabled} value={value.graph_code ?? ''} onChange={e => { const n = lib.find(x => x.code === e.target.value);
        const last = (n?.versions ?? []).filter((v: Row) => v.status === 'APPROVED').pop(); change({ ...value, graph_code: e.target.value, graph_version: last?.version ?? '', graph_parameters: {} }); }}>
        <option value="">Choose…</option>{lib.map(x => <option key={x.code} value={x.code}>{x.name} · {x.code}</option>)}</select></Field>
    {g && <Field label="Approved rule revision" hint={approved.length ? 'The strategy saves this exact rule revision.' : 'Approve a revision in Calculation graphs before continuing.'}><select aria-label="Strategy graph version" required disabled={disabled} value={value.graph_version ?? ''} onChange={e => change({ ...value, graph_version: Number(e.target.value) })}>
      <option value="">Choose…</option>{approved.map((v: Row) => <option key={v.version} value={v.version}>v{v.version} · approved by {v.approved_by}</option>)}</select></Field>}
    {(ver?.definition?.parameters ?? []).map((p: Row) => <Field key={p.name} label={p.name} hint={`${p.doc ?? ''} (default ${p.default})`}>
      <input aria-label={`Graph parameter ${p.name}`} type="number" step="any" disabled={disabled} placeholder={String(p.default)} value={gp[p.name] ?? ''}
        onChange={e => { const n = { ...gp }; if (e.target.value === '') delete n[p.name]; else n[p.name] = Number(e.target.value); change({ ...value, graph_parameters: n }); }} /></Field>)}
    {ver && <p className="cfg-note">{ver.definition?.notes}</p>}
  </>;
}

function ParameterFields({ schema, value, change, disabled }: { schema: Row; value: Row; change: (v: Row) => void; disabled?: boolean }) {
  const all: Row = schema?.properties ?? {}, blend = 'components' in all, graph = 'graph_code' in all;
  const shown = Object.entries<Row>(all).filter(([k]) => !(blend && ['components', 'entry', 'exit', 'gates'].includes(k))
    && !(graph && ['graph_code', 'graph_version', 'graph_parameters', 'graph_hash', 'definition'].includes(k)));
  return <>{shown.map(([key, prop]) => {
    const label = detailLabel(key);
    const choices: string[] | undefined = prop.type === 'array' ? prop.items?.enum : undefined;
    if (choices) {
      const selected: string[] = Array.isArray(value[key]) ? value[key] : [];
      return <Field key={key} label={label} hint={prop.description}><span className="st-choices">{choices.map(choice =>
        <label key={choice}><input type="checkbox" disabled={disabled} aria-label={`${label} ${choice}`} checked={selected.includes(choice)}
          onChange={e => change({ ...value, [key]: e.target.checked ? [...selected, choice] : selected.filter(v => v !== choice) })} />
          {choice.toLowerCase().replaceAll('_', ' ')}</label>)}</span></Field>;
    }
    return <Field key={key} label={label} hint={prop.description}>{prop.enum
      ? <Choice label={label} value={value[key] ?? ''} disabled={disabled} options={['', ...prop.enum].map(v => [v, v || 'Select…'] as [string, string])} onChange={v => change({ ...value, [key]: v })} />
      : <input aria-label={label} required disabled={disabled} type={prop.type === 'integer' || prop.type === 'number' ? 'number' : 'text'} min={prop.minimum} max={prop.maximum}
          value={value[key] ?? ''} onChange={e => change({ ...value, [key]: prop.type === 'integer' ? (e.target.value === '' ? '' : Number(e.target.value)) : e.target.value })} />}</Field>;
  })}{blend && !disabled && <BlendEditor value={value} change={change} />}{graph && <GraphRulePicker value={value} change={change} disabled={disabled} />}</>;
}

function paramSummary(p: Row) { return Object.entries(p ?? {}).filter(([k]) => !['definition', 'graph_hash'].includes(k))
  .map(([k, v]) => `${detailLabel(k)} ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · '); }

/** 0.77.0: what a strategy needs next, in one phrase. 1.49.0 (Part 3C): the server's one readiness answer (the same
 *  sentence as the Strategy book, Studio and the desks); the local phrase is only the fallback while it loads. */
const localNext = (r: Row) => r.status === 'RETIRED' ? '—' : !Number(r.version_count) ? 'Add a version (open it)'
  : !r.latest_approved ? 'Backtest, then approve a version' : !Number(r.active_deployments) ? 'Put it to work: My Workspaces › desk, or Deployments'
  : 'Running · watch Strategies › Performance';
const strategyNext = (r: Row, ready?: Record<string, Row>) => r.status === 'RETIRED' ? '—' : !Number(r.version_count) ? localNext(r) : ready?.[r.id]?.next_step ?? localNext(r);
const needsWork = (r: Row, ready?: Record<string, Row>) => r.status !== 'RETIRED' && (ready?.[r.id] ? !['LIVE', 'READY_FOR_PILOT', 'RETIRED'].includes(ready[r.id].state)
  : !localNext(r).startsWith('Running'));

export function StrategyRegistry({ roles }: { roles: string[] }) {
  const canEdit = roles.includes('TRADING_OPS'), canApprove = roles.includes('RISK_APPROVER');
  const [rows, setRows] = useState<Row[] | null>(null), [algos, setAlgos] = useState<Row[]>([]), [q, setQ] = useState('');
  const [draft, setDraft] = useState<Row | null>(null), [versions, setVersions] = useState<Row[]>([]), [form, setForm] = useState<Row | null>(null);
  const [rule, setRule] = useState<StrategyRule | null>(null);
  const [ready] = useReadiness(60_000);
  const [evidenceFor, setEvidenceFor] = useState<string | null>(null);
  const [scope, setScope] = useState<'exclude' | 'only' | 'include'>('exclude'), [picked, setPicked] = useState<string[]>([]), [bulkReason, setBulkReason] = useState('');
  const [life, setLife] = useState<Row | null>(null), [codeReason, setCodeReason] = useState('');
  const loadLife = async (id?: string) => { if (!id) { setLife(null); return; } try { setLife(await api(`config/strategies/${id}/lifecycle`)); } catch { setLife(null); } };
  const visible = useViewVisible();
  const linkedCode = useRecordField('Strategies', 'registry', 'strategy');
  const linkedVersion = useRecordField('Strategies', 'registry', 'strategy_version');
  useEffect(() => {
    if (!linkedCode) return;
    let active = true;
    async function review() {
      try {
        const matches = await api('config/strategies?q=' + encodeURIComponent(linkedCode));
        const row = matches.items.find((item: Row) => item.code === linkedCode);
        if (!row) throw new Error('Linked strategy is unavailable.');
        const list = await api('config/strategies/' + row.id + '/versions');
        if (linkedVersion && !list.items.some((item: Row) => item.id === linkedVersion)) throw new Error('Linked version is unavailable.');
        if (active) {
          setDraft({ ...row, applies_text: (row.applies_to ?? []).join(', ') });
          setVersions(list.items); setEvidenceFor(linkedVersion || null); setForm(null); setError('');
        }
      } catch (err) { if (active) setError((err as Error).message); }
    }
    void review();
    return () => { active = false; };
  }, [linkedCode, linkedVersion]);
  useEffect(() => {
    if (!visible || !canEdit) return;
    const receive = () => {
      const incoming = takeStrategyRule();
      if (incoming) setRule(incoming);
    };
    receive();
    window.addEventListener('corei-strategy-rule', receive);
    return () => window.removeEventListener('corei-strategy-rule', receive);
  }, [visible, canEdit]);
  const [error, setError] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  const load = async (keep?: string) => {
    try {
      const params = new URLSearchParams(); if (q) params.set('q', q); if (scope !== 'exclude') params.set('archived', scope);
      const items = (await api(`config/strategies${params.toString() ? '?' + params.toString() : ''}`)).items; setRows(items);
      setPicked(p => p.filter(id => items.some((x: Row) => x.id === id)));
      if (keep) { const r = items.find((x: Row) => x.id === keep); if (r) { setDraft({ ...r, applies_text: (r.applies_to ?? []).join(', ') }); setVersions((await api(`config/strategies/${keep}/versions`)).items); void loadLife(keep); } }
    } catch (e) { setError((e as Error).message); }
  };
  useEffect(() => { void load(); }, [q, scope]);
  useEffect(() => { void (async () => { try { setAlgos((await api('config/algorithms')).items); } catch { /* shown on use */ } })(); }, []);
  async function run(task: () => Promise<any>, message: string, keep?: string) {
    setBusy(true); setError(''); setNotice('');
    try { const result = await task(); setNotice(message); await load(keep ?? result?.id ?? result?.strategy_id); return result; }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  function open(row: Row | null) {
    setError(''); setNotice(''); setForm(null);
    setDraft(row ? { ...row, applies_text: (row.applies_to ?? []).join(', ') } : { code: '', name: rule?.name ?? '', description: '', status: 'ACTIVE', applies_text: '', rule_timeframe: 'H1' });
    setVersions([]); setCodeReason(''); void loadLife(row?.id); if (row) void (async () => setVersions((await api(`config/strategies/${row.id}/versions`)).items))();
  }
  function newVersion() {
    setForm(rule ? { algorithm: 'GRAPH', parameters: { graph_code: rule.code, graph_version: rule.version } }
      : { algorithm: algos[0]?.id ?? '', parameters: {} });
  }
  async function saveStrategy(e: FormEvent) {
    e.preventDefault();
    if (!draft) return;
    const { id, code, name, description, status, version } = draft;
    const applies_to = String(draft.applies_text ?? '').split(/[\s,]+/).map(x => x.trim().toUpperCase()).filter(Boolean);
    const first = !id && rule ? {
      algorithm: 'GRAPH',
      parameters: { graph_code: rule.code, graph_version: rule.version, timeframe: draft.rule_timeframe },
      notes: `From approved graph ${rule.code} v${rule.version}.`,
    } : undefined;
    const codeChanged = !!id && String(code).trim().toUpperCase() !== rows?.find(r => r.id === id)?.code;
    const saved = await run(() => id
      ? api(`config/strategies/${id}`, 'PUT', { code, name, description, status, version, applies_to: applies_to.length ? applies_to : null, ...(codeChanged ? { reason: codeReason } : {}) })
      : api('config/strategies', 'POST', { code, name, description, applies_to: applies_to.length ? applies_to : null, first_version: first }),
    id ? 'Strategy saved.' : first ? 'Strategy and its first draft saved.' : 'Strategy created. Add a version with its rules next.');
    if (saved?.draft_version && first) {
      setRule(null);
      setDraft(null);
      openWorkflow(saved.code, saved.draft_version.id);
    }
  }
  const algo = algos.find(a => a.id === form?.algorithm);
  async function saveVersion(e: FormEvent) {
    e.preventDefault(); if (!form || !draft) return;
    const body = { algorithm: form.algorithm, parameters: form.parameters, notes: form.notes ?? '' };
    const saved = await run(() => form.id ? api(`config/strategy-versions/${form.id}`, 'PUT', { ...body, version: form.version })
      : api(`config/strategies/${draft.id}/versions`, 'POST', body), form.id ? 'Draft version saved.' : 'Draft version created. A risk approver must approve it before it can trade.', draft.id);
    if (saved) { setForm(null); setRule(null); }
  }
  return <div className="cfg-records">
    <div className="cfg-list">
      <div className="cfg-toolbar"><input aria-label="Search" placeholder="Search strategies…" value={q} onChange={e => setQ(e.target.value)} />
        <select aria-label="Show strategies" value={scope} onChange={e => setScope(e.target.value as typeof scope)}>
          <option value="exclude">Active and retired</option><option value="only">Archived</option><option value="include">All</option></select>
        {canEdit ? <button className="primary" onClick={() => open(null)}>New strategy</button> : <span className="cfg-note">Read only</span>}</div>
      {rule && <p className="cfg-note"><strong>{rule.name} · v{rule.version}</strong> is ready to use. Choose New strategy or open an existing strategy and select New version.
        {' '}<button className="link" onClick={() => setRule(null)}>Clear selection</button></p>}
      {error && !draft && <p role="alert" className="cfg-error">{error}</p>}
      {rows && (() => { const todo = rows.find(r => needsWork(r, ready));
        return !rows.length ? <NextStep text="Create your first strategy, or add one from Strategies › Signal library." />
          : todo ? <NextStep text={`${todo.code}: ${strategyNext(todo, ready)}`} action="Open" onAction={() => open(todo)} />
          : <NextStep tone="done" label="All set" text="Every strategy has an approved version at work." />; })()}
      {canEdit && picked.length > 0 && <form className="cfg-toolbar" aria-label="Archive selected" onSubmit={e => { e.preventDefault();
        void run(async () => { const failed: string[] = [];
          for (const id of picked) { const r = rows?.find(x => x.id === id); if (!r || r.status === 'ARCHIVED') continue;
            try { await api(`config/strategies/${id}/archive`, 'POST', { version: r.version, reason: bulkReason }); } catch (x) { failed.push(`${r.code}: ${(x as Error).message}`); } }
          setPicked([]); setBulkReason(''); if (failed.length) throw new Error(`Not archived — ${failed.join('; ')}`); }, `${picked.length} archived: hidden from lists and read-only until restored.`); }}>
        <span>{picked.length} selected</span><input aria-label="Reason to archive the selected strategies" placeholder="Reason (at least 5 characters)" minLength={5} required value={bulkReason} onChange={e => setBulkReason(e.target.value)} />
        <button disabled={busy || bulkReason.trim().length < 5}>Archive selected</button><button type="button" onClick={() => setPicked([])}>Clear</button></form>}
      {!rows ? <p className="cfg-note">Loading…</p> : rows.length === 0 ? <p className="cfg-empty">{scope === 'only' ? 'No archived strategies.' : 'No strategies yet.'}</p> :
        <div className="cfg-scroll"><table className="cfg-table"><thead><tr>{canEdit && <th aria-label="Select" />}<th>Code</th><th>Name</th><th>Runs on</th><th>Versions</th><th>Approved version</th><th>Active deployments</th><th>Status</th><th>Readiness</th><th>Next step</th></tr></thead><tbody>
          {rows.map(r => <tr key={r.id} tabIndex={0} className={draft?.id === r.id ? 'selected' : ''} onClick={() => open(r)} onKeyDown={e => { if (e.key === 'Enter') open(r); }}>
            {canEdit && <td onClick={e => e.stopPropagation()}><input type="checkbox" aria-label={`Select ${r.code}`} disabled={r.status === 'ARCHIVED'} checked={picked.includes(r.id)}
              onChange={e => setPicked(e.target.checked ? [...picked, r.id] : picked.filter(x => x !== r.id))} /></td>}
            <td>{r.code}</td><td>{r.name}</td><td>{r.applies_to?.length ? r.applies_to.join(', ') : 'Any'}</td><td>{r.version_count}</td><td>{r.latest_approved ? `v${r.latest_approved}` : '—'}</td><td>{r.active_deployments}</td><td><Status value={r.status} /></td><td><ReadyPill r={ready[r.id]} /></td>
            <td className="next-cell">{strategyNext(r, ready)}</td></tr>)}
        </tbody></table></div>}
    </div>
    {draft && <FloatingWindow storageKey="corei-os-mini.config-window.v1" title={draft.id ? `Strategy · ${draft.code}` : 'New strategy'}
      subtitle={draft.id ? `Version ${draft.version} · updated ${new Date(draft.updated_at).toLocaleString()}` : undefined} onClose={() => { setDraft(null); if (linkedCode) writeRecordContext('Strategies', 'registry', {}); }}>
      <div className="cfg-detail">
      <form className="cfg-form" onSubmit={saveStrategy}>
        <fieldset className="cfg-plain" disabled={!canEdit}>
          <Field label="Strategy code" hint={draft.id ? 'Letters, digits, underscore. Runs, orders and history link by an internal id, so a new code keeps them.' : 'Letters, digits, underscore'}><input aria-label="Strategy code" required maxLength={32} value={draft.code} onChange={e => setDraft({ ...draft, code: e.target.value })} /></Field>
          {draft.id && String(draft.code).trim().toUpperCase() !== rows?.find(r => r.id === draft.id)?.code &&
            <Field label="Reason for the new code" hint="At least 5 characters; kept in the audit log."><input aria-label="Reason for the code change" required minLength={5} maxLength={500} value={codeReason} onChange={e => setCodeReason(e.target.value)} /></Field>}
          <Field label="Name"><input aria-label="Name" required maxLength={120} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} /></Field>
          <Field label="Description"><textarea aria-label="Description" maxLength={2000} rows={3} value={draft.description} onChange={e => setDraft({ ...draft, description: e.target.value })} /></Field>
          <Field label="Runs only on" hint="Registered instrument symbols, comma-separated. Blank: any instrument. Enforced: scans mark others not applicable, desks leave them out, deployments elsewhere are held.">
            <input aria-label="Runs only on" placeholder="Any instrument" value={draft.applies_text ?? ''} onChange={e => setDraft({ ...draft, applies_text: e.target.value })} /></Field>
          {!draft.id && rule && <>
            <p className="cfg-note">First draft uses {rule.name} · graph v{rule.version}. The strategy version needs its own evidence and approval.</p>
            <Field label="Timeframe"><Choice label="Draft timeframe" value={draft.rule_timeframe}
              options={['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'].map(tf => [tf, tf])}
              onChange={tf => setDraft({ ...draft, rule_timeframe: tf })} /></Field>
          </>}
          {draft.id && draft.status !== 'ARCHIVED' && <Field label="Status"><Choice label="Status" value={draft.status} options={[['ACTIVE', 'Active'], ['RETIRED', 'Retired']]} onChange={v => setDraft({ ...draft, status: v })} /></Field>}
          {draft.status === 'ARCHIVED' && <p className="cfg-note">Archived{life?.archived_by ? ` by ${life.archived_by}` : ''}{life?.archive_reason ? `: ${life.archive_reason}` : ''}. Read-only until restored below.</p>}
        </fieldset>
        {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}
        {canEdit && draft.status !== 'ARCHIVED' && <div className="cfg-actions"><button className="primary" disabled={busy}>{draft.id ? 'Save strategy' : rule ? 'Create strategy and draft' : 'Create strategy'}</button></div>}
      </form>
      {draft.id && canEdit && life && <section aria-label="Archive or delete"><strong>Archive or delete</strong>
        <LifecycleActions life={life} onDone={m => void run(async () => ({ id: draft.id }), m, draft.id)}
          onDeleted={c => { setDraft(null); setLife(null); void run(async () => ({}), `${c} deleted permanently. A record of who deleted it and why is kept.`); }} /></section>}
      {draft.id && <section className="cfg-versions" aria-label="Versions">
        <div className="cfg-points-head"><strong>Versions</strong>{canEdit && draft.status === 'ACTIVE' && !form && <button type="button" onClick={newVersion}>New version</button>}</div>
        {form && <form className="cfg-subform" onSubmit={saveVersion} aria-label="Version form">
          <strong>{form.id ? `Edit draft v${form.number}` : 'New strategy version'}</strong>
          <Field label="Algorithm" hint={algo?.description}><Choice label="Algorithm" value={form.algorithm} options={algos.map(a => [a.id, a.label] as [string, string])} onChange={v => setForm({ ...form, algorithm: v, parameters: {} })} /></Field>
          {algo && <ParameterFields schema={algo.schema} value={form.parameters} change={v => setForm({ ...form, parameters: v })} />}
          <Field label="Notes"><input aria-label="Notes" maxLength={2000} value={form.notes} onChange={e => setForm({ ...form, notes: e.target.value })} /></Field>
          <div className="cfg-actions"><button className="primary" disabled={busy}>{form.id ? 'Save strategy draft' : 'Create strategy draft'}</button><button type="button" onClick={() => setForm(null)}>Cancel</button></div>
        </form>}
        {versions.length === 0 ? <p className="cfg-note">No versions yet.</p> : <table className="cfg-table compact"><thead><tr><th>Version</th><th>Rules</th><th>State</th><th>By</th><th /></tr></thead><tbody>
          {versions.map(v => <tr key={v.id}><td>v{v.number}</td><td><strong>{algos.find(a => a.id === v.algorithm)?.label ?? v.algorithm}</strong><br /><small>{paramSummary(v.parameters)}</small>{v.notes && <><br /><small className="cfg-note">{v.notes}</small></>}</td>
            <td><span className={`cfg-pill ${v.state === 'APPROVED' ? 'ok' : v.state === 'RETIRED' ? 'off' : 'warn'}`}>{v.state}</span></td>
            <td><small>created {v.created_by}{v.approved_by ? <><br />approved {v.approved_by}{v.approved_at ? ` · ${new Date(v.approved_at).toLocaleDateString()}` : ''}
              {v.state === 'APPROVED' && !v.approval_exception && !(v.evidence && Object.keys(v.evidence).length) ? <><br /><span className="warn">no evidence snapshot stored with this approval</span></> : null}</> : null}</small></td>
            <td className="cfg-row-actions">
              <button type="button" onClick={() => openWorkflow(draft.code, v.id)}>Open workflow</button>
              <button type="button" onClick={() => openStrategyVersion('backtest', draft.code, v.id)}>Test version</button>
              {canEdit && v.state === 'APPROVED' && <button type="button" onClick={() => openStrategyVersion('deploy', draft.id, v.id, draft.applies_to?.length === 1 ? draft.applies_to[0] : undefined)}>Propose Paper deployment</button>}
              {v.state === 'DRAFT' && canEdit && <button type="button" onClick={() => setForm({ ...v })}>Edit</button>}
              <button type="button" aria-expanded={evidenceFor === v.id} onClick={() => setEvidenceFor(evidenceFor === v.id ? null : v.id)}>{v.state === 'DRAFT' && canApprove ? 'Evidence & approve' : 'Evidence'}</button>
              {canEdit && v.state !== 'RETIRED' && <button type="button" disabled={busy} onClick={() => void run(async () => { const m = await copyToTimeframe(v.id, v.parameters?.timeframe ?? 'H1'); if (!m) throw new Error('No copy made.'); return { id: draft.id }; }, 'Timeframe copy made: find it in the list as a draft.', draft.id)}>Copy to timeframe…</button>}
              {v.state !== 'RETIRED' && (canEdit || canApprove) && <button type="button" disabled={busy} onClick={() => { if (window.confirm(`Retire v${v.number}? It cannot be used again.`)) void run(() => api(`config/strategy-versions/${v.id}/retire`, 'POST', { version: v.version }), `v${v.number} retired.`, draft.id); }}>Retire</button>}
              {v.state === 'DRAFT' && !v.approved_at && canEdit && draft.status !== 'ARCHIVED' && <button type="button" className="danger" disabled={busy} onClick={() => {
                const reason = window.prompt(`Delete draft v${v.number}? It was never approved. Reason (at least 5 characters):`);
                if (reason && reason.trim().length >= 5) void run(() => api(`config/strategy-versions/${v.id}`, 'DELETE', { version: v.version, reason: reason.trim() }), `Draft v${v.number} deleted.`, draft.id); }}>Delete draft</button>}
            </td></tr>).flatMap((tr, i) => evidenceFor === versions[i].id ? [tr, <tr key={versions[i].id + '-ev'}><td colSpan={5}>
              <VersionEvidence versionId={versions[i].id} version={versions[i].version} canApprove={canApprove}
                onDone={m => { setEvidenceFor(null); void run(async () => ({ id: draft.id }), m, draft.id); }} /></td></tr>] : [tr])}
        </tbody></table>}
        <small>Approved versions cannot be changed; create a new version to change rules or parameters. Approval needs the evidence of the strategy-evidence profile (Risk › Limits).</small>
      </section>}
      </div>
    </FloatingWindow>}
  </div>;
}

/* ---------- deployments ---------- */

function sizingBody(s: Row | undefined): Row {
  const m = s?.method ?? 'FIXED_QTY';
  return m === 'RISK_PCT' ? { method: m, risk_pct: String(s?.risk_pct ?? '0.5'), atr_multiple: String(s?.atr_multiple ?? '2'), quantity: null }
    : m === 'FIXED_NOTIONAL' ? { method: m, notional: String(s?.notional ?? '10000'), quantity: null } : { method: m, quantity: String(s?.quantity ?? '1') };
}

export function StrategyDeployments({ roles }: { roles: string[] }) {
  const canEdit = roles.includes('TRADING_OPS'), canApprove = roles.includes('RISK_APPROVER'), canStop = canEdit || canApprove;
  const [rows, setRows] = useState<Row[] | null>(null), [filters, setFilters] = useState<Row>({});
  const [accounts, setAccounts] = useState<Row[]>([]), [mappings, setMappings] = useState<Row[]>([]), [instruments, setInstruments] = useState<Row[]>([]), [providers, setProviders] = useState<Row[]>([]), [strategies, setStrategies] = useState<Row[]>([]), [versions, setVersions] = useState<Row[]>([]);
  const [draft, setDraft] = useState<Row | null>(null), [reason, setReason] = useState('');
  const [error, setError] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  const load = async (keep?: string) => {
    try {
      const params = new URLSearchParams(Object.entries(filters).filter(([, v]) => v) as [string, string][]);
      const items = (await api(`config/deployments?${params}`)).items; setRows(items);
      if (keep) { const r = items.find((x: Row) => x.id === keep); if (r) setDraft({ ...r }); }
    } catch (e) { setError((e as Error).message); }
  };
  useEffect(() => { void load(); }, [JSON.stringify(filters)]);
  useEffect(() => { void (async () => {
    try { const [a, m, s, i, p] = await Promise.all(['config/accounts', 'config/mappings', 'config/strategies', 'config/instruments', 'config/providers'].map(x => api(x))); setAccounts(a.items); setMappings(m.items); setStrategies(s.items); setInstruments(i.items); setProviders(p.items); }
    catch (e) { setError((e as Error).message); }
  })(); }, []);
  useEffect(() => { if (draft?.strategy_id) void (async () => setVersions((await api(`config/strategies/${draft.strategy_id}/versions`)).items))(); else setVersions([]); }, [draft?.strategy_id]);
  const linkedStrategy = useRecordField('Strategies', 'deployments', 'strategy');
  const linkedVersion = useRecordField('Strategies', 'deployments', 'strategy_version');
  const linkedSymbol = useRecordField('Strategies', 'deployments', 'instrument');
  const linkedRun = useRecordField('Strategies', 'deployments', 'run');   // 1.25.0 (G-06): the backtest the proposal is based on
  const linkedInstrument = instruments.find(r => r.symbol === linkedSymbol)?.id ?? '';
  useEffect(() => {
    if (canEdit && linkedStrategy && linkedVersion) {
      const base = { strategy_id: linkedStrategy, strategy_version_id: linkedVersion, instrument_id: linkedInstrument,
        account_id: '', data_mapping_id: '', allocation_weight_bps: 10000, note: '', mode: 'PAPER',
        signal_expiry_bars: 2, sizing: { method: 'FIXED_QTY', quantity: '1' }, _size_default: true, evidence_backtest_id: linkedRun || null };
      setDraft(base);
      if (linkedRun) void (async () => {   // the tested instrument and timeframe come with the run
        try {
          const bt = await api(`trading/backtests/${linkedRun}`);
          setDraft((d: Row | null) => d && d.evidence_backtest_id === linkedRun ? { ...d, instrument_id: d.instrument_id || bt.instrument_id || '',
            timeframe: bt.timeframe && bt.timeframe !== bt.parameters?.timeframe ? bt.timeframe : d.timeframe } : d);
        } catch { /* the proposal still works; the server matches a run */ }
      })();
    }
  }, [canEdit, linkedStrategy, linkedVersion, linkedInstrument, linkedRun]);
  const body = (d: Row) => ({ strategy_id: d.strategy_id, strategy_version_id: d.strategy_version_id, instrument_id: d.instrument_id, account_id: d.account_id,
    data_mapping_id: d.data_mapping_id, allocation_weight_bps: Number(d.allocation_weight_bps), note: d.note ?? '', mode: d.mode ?? 'PAPER',
    signal_expiry_bars: Number(d.signal_expiry_bars ?? 2),
    // 1.26.0 (CR-15): an untouched size is sent as "default" (no sizing key) so COREI records that nobody chose it.
    ...(d._size_default && !d.id ? {} : { sizing: sizingBody(d.sizing) }), realign: d.realign !== false,
    timeframe: d.timeframe || null, backup_data_mapping_id: d.backup_data_mapping_id || null,
    failover_after_seconds: d.backup_data_mapping_id && d.failover_after_seconds ? Number(d.failover_after_seconds) : null, evidence_backtest_id: d.evidence?.source === 'CHOSEN' ? d.evidence.backtest_id : (d.evidence_backtest_id || null),
    protect: Object.fromEntries(Object.entries(d.protect ?? {}).filter(([, v]) => v !== '' && v != null)) });
  async function run(task: () => Promise<any>, message: string) {
    setBusy(true); setError(''); setNotice('');
    try { const r = await task(); setNotice(message); setReason(''); await load(r?.id ?? draft?.id); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  const dataSources = mappings.filter(m => m.instrument_id === draft?.instrument_id && m.usage !== 'TRADING');
  const filter = (key: string, label: string, options: [string, string][]) => <select aria-label={label} value={filters[key] ?? ''} onChange={e => setFilters({ ...filters, [key]: e.target.value })}>
    <option value="">All {label.toLowerCase()}</option>{options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>;
  const transition = (action: string, label: string, cls = '') => <button type="button" className={cls} disabled={busy || reason.trim().length < 5}
    onClick={() => void run(() => api(`config/deployments/${draft!.id}/${action}`, 'POST', { version: draft!.version, reason }), `Deployment ${label.toLowerCase()}d.`.replace('dd.', 'd.'))}>{label}</button>;
  return <div className="cfg-records">
    <div className="cfg-list">
      <div className="cfg-toolbar">
        {linkedStrategy && linkedVersion && strategies.some(item => item.id === linkedStrategy) &&
          <button onClick={() => openWorkflow(strategies.find(item => item.id === linkedStrategy)!.code, linkedVersion)}>Return to version workflow</button>}
        {filter('provider_id', 'Providers', providers.map(r => [r.id, r.code]))}
        {filter('account_id', 'Accounts', accounts.map(r => [r.id, `${r.provider_code} · ${r.code}`]))}
        {filter('instrument_id', 'Instruments', instruments.map(r => [r.id, r.symbol]))}
        {filter('strategy_id', 'Strategies', strategies.map(r => [r.id, r.code]))}
        {filter('status', 'Statuses', [['PROPOSED', 'Proposed'], ['ACTIVE', 'Active'], ['PAUSED', 'Paused'], ['ENDED', 'Ended']])}
        {canEdit ? <button className="primary" onClick={() => { setError(''); setNotice(''); setDraft({ strategy_id: filters.strategy_id ?? '', strategy_version_id: '', instrument_id: filters.instrument_id ?? '', account_id: filters.account_id ?? '', data_mapping_id: '', allocation_weight_bps: 10000, note: '',
          mode: 'PAPER', signal_expiry_bars: 2, sizing: { method: 'FIXED_QTY', quantity: '1' }, _size_default: true }); }}>New deployment</button>
          : <span className="cfg-note">Read only</span>}
      </div>
      {error && !draft && <p role="alert" className="cfg-error">{error}</p>}
      {!rows ? <p className="cfg-note">Loading…</p> : rows.length === 0 ? <p className="cfg-empty">No deployments match. A strategy trades only where a deployment row exists and is active.</p> :
        <div className="cfg-scroll"><table className="cfg-table"><thead><tr><th>Strategy</th><th>Instrument</th><th>Account</th><th>Env</th><th>Market data from</th><th>Weight</th><th>Mode</th><th>Status</th><th>Ready</th></tr></thead><tbody>
          {rows.map(r => <tr key={r.id} tabIndex={0} className={draft?.id === r.id ? 'selected' : ''} onClick={() => { setError(''); setNotice(''); setReason(''); setDraft({ ...r }); }}>
            <td>{r.strategy_code} v{r.version_number} · {r.effective_timeframe}</td><td>{r.instrument_symbol}</td><td>{r.provider_code} · {r.account_code}</td><td><Env value={r.environment} /></td>
            <td>{r.data_provider_code} · {r.data_connection_code} · {r.data_symbol}</td><td>{(r.allocation_weight_bps / 100).toFixed(2)}%</td><td>{r.mode === 'BROKER' ? 'Broker' : 'Paper'}</td>
            <td><span className={`cfg-pill ${r.status === 'ACTIVE' ? 'ok' : r.status === 'ENDED' ? 'off' : 'warn'}`}>{r.status}</span></td><td><Ready blockers={r.blockers} /></td></tr>)}
        </tbody></table></div>}
    </div>
    {draft && <FloatingWindow storageKey="corei-os-mini.config-window.v1" title={draft.id ? `Deployment · ${draft.strategy_code} · ${draft.instrument_symbol} · ${draft.account_code}` : 'New deployment'}
      subtitle={draft.id ? `${draft.status} · proposed by ${draft.proposed_by}${draft.activated_by ? ` · activated by ${draft.activated_by}` : ''}` : undefined} onClose={() => { setDraft(null); if (linkedStrategy) writeRecordContext('Strategies', 'deployments', {}); }}>
      <div className="cfg-detail">
      {draft.id && <div className="cfg-blockers"><h3>Readiness</h3>{draft.blockers.length ? <ul>{draft.blockers.map((b: string) => <li key={b}>{BLOCKERS[b] ?? b}</li>)}</ul> : <p className="cfg-ok">Ready to trade</p>}</div>}
      {draft.id && draft.advisories?.includes('DATA_ON_BACKUP') && <p className="cfg-error" role="status">Reading the backup price feed now: the primary feed has no fresh price. It returns to the primary by itself.</p>}
      {draft.id && draft.advisories?.includes('SIZE_DEFAULT') && <p className="cfg-error" role="status">Size left at the default ({draft.sizing?.method} {draft.sizing?.quantity ?? ''}).
        Choose the size for this instrument and account; an institutional evidence profile will not activate it until you do.</p>}
      {!draft.id && draft._size_default && <p className="cfg-note">Size: the default (1 lot / contract) until you change it. Check what one lot means for this instrument before activating.</p>}
      {draft.id && draft.evidence && <div className="cfg-blockers" aria-label="Evidence run"><h3>Evidence run</h3>
        {draft.evidence.backtest_id ? <p className={draft.evidence.deviations.length ? 'cfg-error' : 'cfg-ok'}>
          {draft.evidence.broker_symbol} · {draft.evidence.timeframe} · {String(draft.evidence.range?.[0] ?? '').slice(0, 10)} → {String(draft.evidence.range?.[1] ?? '').slice(0, 10)}
          {' · '}{draft.evidence.source === 'CHOSEN' ? 'chosen' : draft.evidence.source === 'BACKFILLED' ? 'linked at upgrade' : 'matched by COREI'} · {draft.evidence.detail}{' '}
          <button type="button" className="link" onClick={() => openStrategyVersion('backtest', draft.strategy_code, draft.strategy_version_id, undefined, draft.evidence.backtest_id)}>Open run</button></p>
          : <p className="cfg-error">{draft.evidence.detail}</p>}</div>}
      {!draft.id && draft.evidence_backtest_id && <p className="cfg-note">Based on backtest run {String(draft.evidence_backtest_id).slice(0, 8)}: it is stored with the deployment, and drift compares live results with it.</p>}
      <form className="cfg-form" onSubmit={e => { e.preventDefault(); void run(() => draft.id ? api(`config/deployments/${draft.id}`, 'PUT', { ...body(draft), version: draft.version, reason }) : api('config/deployments', 'POST', body(draft)),
        draft.id ? 'Saved. The deployment returns to Proposed and needs activating again.' : 'Deployment proposed. A risk approver must activate it.'); }}>
        <fieldset className="cfg-plain" disabled={!canEdit || draft.status === 'ENDED'}>
          <Field label="Strategy" hint={draft.id ? 'Fixed after creation' : undefined}><select aria-label="Strategy" required disabled={!!draft.id} value={draft.strategy_id} onChange={e => setDraft({ ...draft, strategy_id: e.target.value, strategy_version_id: '' })}>
            <option value="" disabled>Select…</option>{strategies.filter(s => s.status === 'ACTIVE' || s.id === draft.strategy_id).map(s => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</select></Field>
          <Field label="Strategy version" hint="Only approved versions can be activated"><select aria-label="Strategy version" required value={draft.strategy_version_id} onChange={e => setDraft({ ...draft, strategy_version_id: e.target.value })}>
            <option value="" disabled>Select…</option>{versions.filter(v => v.state !== 'RETIRED' || v.id === draft.strategy_version_id).map(v => <option key={v.id} value={v.id}>v{v.number} · {v.state} · {paramSummary(v.parameters)}</option>)}</select></Field>
          <Field label="Timeframe" hint="Run this version on another timeframe as its own deployment (own signals, position and record); account and instrument limits are shared. Changing it on a running deployment needs a pause and a reason below.">
            <select aria-label="Timeframe" value={draft.timeframe ?? ''} onChange={e => setDraft({ ...draft, timeframe: e.target.value || null })}>
              <option value="">Version's own ({versions.find(v => v.id === draft.strategy_version_id)?.parameters?.timeframe ?? '—'})</option>
              {['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'].map(t => <option key={t} value={t}>{t}</option>)}</select>
            {draft.timeframe && <small className="cfg-note">Two ways to use another timeframe (1.27.0, CR-16): <b>override</b> runs the same approved version
              on {draft.timeframe} (backtest it on {draft.timeframe} and choose that run; institutional profiles require it), or
              <button type="button" className="linkish" onClick={() => void copyToTimeframe(draft.strategy_version_id, versions.find(v => v.id === draft.strategy_version_id)?.parameters?.timeframe ?? 'H1')}>
                copy the version to a strategy of its own</button> when its parameters should differ (it earns its own evidence and approval).</small>}</Field>
          <Field label="Instrument" hint={draft.id ? 'Fixed after creation' : undefined}><select aria-label="Instrument" required disabled={!!draft.id} value={draft.instrument_id} onChange={e => setDraft({ ...draft, instrument_id: e.target.value, data_mapping_id: '' })}>
            <option value="" disabled>Select…</option>{instruments.map(i => <option key={i.id} value={i.id}>{i.symbol} · {i.name}</option>)}</select></Field>
          <Field label="Account (orders go here)" hint={draft.id ? 'Fixed after creation' : undefined}><select aria-label="Account" required disabled={!!draft.id} value={draft.account_id} onChange={e => setDraft({ ...draft, account_id: e.target.value })}>
            <option value="" disabled>Select…</option>{accounts.filter(a => a.purpose !== 'MARKET_DATA').map(a => <option key={a.id} value={a.id}>{a.provider_code} · {a.connection_code} · {a.code} · {a.environment}</option>)}</select></Field>
          <Field label="Market data from" hint="Any connection that maps this instrument for market data; it need not be the account's connection"><select aria-label="Market data from" required value={draft.data_mapping_id} onChange={e => setDraft({ ...draft, data_mapping_id: e.target.value })}>
            <option value="" disabled>{draft.instrument_id ? (dataSources.length ? 'Select…' : 'No market-data mapping for this instrument') : 'Choose the instrument first'}</option>
            {dataSources.map(m => <option key={m.id} value={m.id}>{m.provider_code} · {m.connection_code} · {m.broker_symbol} · {m.environment}</option>)}</select></Field>
          <Field label="Backup feed (optional)" hint="1.26.0: used only while the primary's latest price is older than the switch time and the backup's is fresher; back to the primary as soon as it is fresh. Orders still go to this deployment's account."><select aria-label="Backup feed" value={draft.backup_data_mapping_id ?? ''} onChange={e => setDraft({ ...draft, backup_data_mapping_id: e.target.value || null })}>
            <option value="">None</option>
            {dataSources.filter(m => m.id !== draft.data_mapping_id).map(m => <option key={m.id} value={m.id}>{m.provider_code} · {m.connection_code} · {m.broker_symbol} · {m.environment}</option>)}</select></Field>
          {draft.backup_data_mapping_id && <Field label="Switch after (seconds without a fresh price)" hint="30 – 86400; blank = 180"><input aria-label="Failover seconds" inputMode="numeric" value={draft.failover_after_seconds ?? ''}
            onChange={e => setDraft({ ...draft, failover_after_seconds: e.target.value.replace(/\D/g, '') })} /></Field>}
          <Field label="Allocation weight (%)" hint="Share of the strategy's target for this account when it is allocated across accounts"><input aria-label="Allocation weight" required type="number" min={0.01} max={100} step={0.01}
            value={Number(draft.allocation_weight_bps) / 100} onChange={e => setDraft({ ...draft, allocation_weight_bps: Math.round(Number(e.target.value) * 100) })} /></Field>
          <Field label="How it trades" hint="Paper: COREI simulates fills at live prices (no broker order). Broker: real orders to this account (demo or live) — needs the order adapter and order sending on.">
            <Choice label="Trading mode" value={draft.mode ?? 'PAPER'} options={[['PAPER', 'Paper (simulated by COREI)'], ['BROKER', 'Broker (real orders)']]} onChange={v => setDraft({ ...draft, mode: v })} /></Field>
          <Field label="Order size" hint="Risk rounds it down to the lot step and checks it against every limit">
            <Choice label="Sizing method" value={draft.sizing?.method ?? 'FIXED_QTY'} options={[['FIXED_QTY', 'Fixed quantity'], ['RISK_PCT', '% of equity at risk (ATR stop)'], ['FIXED_NOTIONAL', 'Fixed value']]}
              onChange={v => setDraft({ ...draft, _size_default: false, sizing: { ...(draft.sizing ?? {}), method: v } })} /></Field>
          {(draft.sizing?.method ?? 'FIXED_QTY') === 'FIXED_QTY' && <Field label="Quantity (lots / contracts)"><input aria-label="Sizing quantity" inputMode="decimal" value={draft.sizing?.quantity ?? '1'}
            onChange={e => setDraft({ ...draft, _size_default: false, sizing: { ...draft.sizing, quantity: e.target.value } })} /></Field>}
          {draft.sizing?.method === 'RISK_PCT' && <div className="cfg-pair"><Field label="Risk per trade (% of equity)"><input aria-label="Sizing risk percent" inputMode="decimal" value={draft.sizing?.risk_pct ?? '0.5'}
            onChange={e => setDraft({ ...draft, _size_default: false, sizing: { ...draft.sizing, risk_pct: e.target.value } })} /></Field>
            <Field label="Stop distance (× ATR)"><input aria-label="Sizing ATR multiple" inputMode="decimal" value={draft.sizing?.atr_multiple ?? '2'}
              onChange={e => setDraft({ ...draft, _size_default: false, sizing: { ...draft.sizing, atr_multiple: e.target.value } })} /></Field></div>}
          {draft.sizing?.method === 'FIXED_NOTIONAL' && <Field label="Value per order (account currency)"><input aria-label="Sizing notional" inputMode="decimal" value={draft.sizing?.notional ?? '10000'}
            onChange={e => setDraft({ ...draft, _size_default: false, sizing: { ...draft.sizing, notional: e.target.value } })} /></Field>}
          <Field label="Signal valid for (bars)" hint="A signal not acted on within this many bars of its timeframe expires"><input aria-label="Signal expiry bars" type="number" min={1} max={500}
            value={draft.signal_expiry_bars ?? 2} onChange={e => setDraft({ ...draft, signal_expiry_bars: e.target.value })} /></Field>
          <div className="cfg-pair">
            <Field label="Stop-loss (× ATR)" hint={draft.sizing?.method === 'RISK_PCT' ? 'Blank: the sizing stop distance is used' : 'Blank: no stop-loss'}><input aria-label="Protect stop ATR" inputMode="decimal"
              value={draft.protect?.stop_atr ?? ''} onChange={e => setDraft({ ...draft, protect: { ...(draft.protect ?? {}), stop_atr: e.target.value } })} /></Field>
            <Field label="Take-profit (× ATR)" hint="Blank: none"><input aria-label="Protect take ATR" inputMode="decimal"
              value={draft.protect?.take_atr ?? ''} onChange={e => setDraft({ ...draft, protect: { ...(draft.protect ?? {}), take_atr: e.target.value } })} /></Field>
          </div>
          <p className="cfg-note">Real MT5 orders carry the stop and target to the broker; on paper and Upstox COREI watches them and closes the position.</p>
          <label className="intel-check"><input type="checkbox" aria-label="Realign" checked={draft.realign !== false} onChange={e => setDraft({ ...draft, realign: e.target.checked })} />
            Retry a decision that was not executed (refused, rejected or expired) on the next bar — at most the attempts set in Execution settings, never after a stop-out</label>
          <Field label="Note"><input aria-label="Note" maxLength={1000} value={draft.note ?? ''} onChange={e => setDraft({ ...draft, note: e.target.value })} /></Field>
        </fieldset>
        {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}
        {canEdit && draft.status !== 'ENDED' && <div className="cfg-actions"><button className="primary" disabled={busy}>{draft.id ? 'Save changes' : 'Propose deployment'}</button>
          {draft.id && draft.status === 'PROPOSED' && <button type="button" className="danger" disabled={busy} onClick={() => { if (window.confirm('Delete this proposed deployment?')) void run(async () => { await api(`config/deployments/${draft.id}?version=${draft.version}`, 'DELETE'); setDraft(null); }, 'Deleted.'); }}>Delete</button>}</div>}
      </form>
      {draft.id && draft.status !== 'ENDED' && canStop && <div className="cfg-credential" aria-label="Deployment status">
        <h3>Change status</h3>
        <Field label="Reason (recorded in audit log)"><input aria-label="Status reason" minLength={5} maxLength={500} value={reason} onChange={e => setReason(e.target.value)} /></Field>
        <div className="cfg-actions">
          {canApprove && ['PROPOSED', 'PAUSED'].includes(draft.status) && transition('activate', 'Activate', 'primary')}
          {draft.status === 'ACTIVE' && transition('pause', 'Pause')}
          {transition('end', 'End', 'danger')}
        </div>
        {!canApprove && ['PROPOSED', 'PAUSED'].includes(draft.status) && <small>Activation needs the Risk approver role{draft.environment === 'LIVE' ? ', and on LIVE a different person from the proposer' : ''}.</small>}
      </div>}
      </div>
    </FloatingWindow>}
  </div>;
}

/* ---------- users and passwords ---------- */

/** A session from an older backend (no roles) is treated as signed out. */
