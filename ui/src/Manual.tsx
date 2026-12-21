/* Manual: the platform's documentation inside the app (1.44.0, DEC-208).
 *
 * Why it exists: operators (traders, administrators, developers) need one place that explains every item of the left bar
 * — architecture, structure, features, options, controls, settings, configuration, flows and step-by-step workflows —
 * from basic to advanced, shown for their own role, and never behind the platform.
 * Purpose: a list of the pages this person may read (Start, Guides, Pages, Reference), search, one page at a time
 * (ManualText), its freshness ("Up to date" / "Review pending" with the changes since / "Generated from the code"),
 * "Report wrong or missing", and for the developer the documentation health (pages behind the code, left-bar items
 * without a page, readers' reports to close). openManual(view, section) is what the 📖 button of the top bar calls.
 * Must never: show a page or part of a page the server did not send (the server filters by role); write to the files.
 * Dependencies: /api/manual, ManualText, nav. Consumers: App (the Manual item and the 📖 button).
 * Architectural position: UI, help.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import './manual.css';
import { api } from './Configuration';
import { useData } from './StageShell';
import { blocks } from './ManualText';
import { current, goto } from './nav';
import type { View } from './layout';

type Item = { id: string; title: string; group: string; view: View | null; order: number; status: string; changes: string[]; generated: boolean; anchors: string[]; summary: string; updated: string | null };
type Page = Item & { body: string };

let pending: { view?: string; page?: string; anchor?: string } | null = null;
const EVENT = 'corei-manual-open';

/** Open the manual at the page for a screen (and its section), or at a page id. */
export function openManual(target: { view?: string; section?: string; page?: string; anchor?: string }) {
  pending = { view: target.view, page: target.page, anchor: target.anchor ?? target.section };
  goto('Manual' as View);
  window.dispatchEvent(new Event(EVENT));
}
export const openManualFor = (view: View) => openManual({ view, section: current[view] });

const GROUP_ORDER = ['Start', 'Guides', 'Pages', 'Reference'];
const STATUS: Record<string, [string, string]> = {
  current: ['Up to date', 'Checked against the code it describes.'],
  review: ['Review pending', 'The screen changed after this page was last updated; the changes are listed below the title.'],
  thin: ['Needs detail', 'A first edition: some sections only repeat the hint on the screen. The detailed edition is still to be written.'],
  generated: ['Generated from the code', 'Written by the platform from its own code on every release.'],
};

export default function Manual() {
  const [idx, idxError] = useData<{ items: Item[]; platform: boolean; version: string }>('manual', 0);
  const [sel, setSel] = useState<string>('start-here');
  const [anchor, setAnchor] = useState<string | undefined>();
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState('');
  const [q, setQ] = useState('');
  const [hits, setHits] = useState<{ id: string; title: string; snippet: string; anchor: string | null }[] | null>(null);
  const body = useRef<HTMLDivElement>(null);

  // A request from the 📖 button (or a link) — also the one made before this screen was mounted.
  useEffect(() => {
    const take = () => {
      if (!pending || !idx) return;
      const p = pending; pending = null;
      const byView = p.view ? idx.items.find(i => i.view === p.view && !i.generated) : undefined;
      setSel(p.page || byView?.id || 'start-here');
      setAnchor(p.anchor);
    };
    take();
    window.addEventListener(EVENT, take);
    return () => window.removeEventListener(EVENT, take);
  }, [idx]);

  useEffect(() => {
    let live = true;
    setError('');
    api(`manual/page/${encodeURIComponent(sel)}`).then(p => { if (live) setPage(p); })
      .catch(e => { if (live) { setPage(null); setError((e as Error).message); } });
    return () => { live = false; };
  }, [sel]);

  useEffect(() => {   // scroll to the section asked for, or to the top
    if (!page) return;
    const el = anchor ? body.current?.querySelector(`#man-${CSS.escape(anchor)}`) : null;
    if (el && 'scrollIntoView' in el) (el as HTMLElement).scrollIntoView({ block: 'start' });
    else body.current?.scrollTo?.({ top: 0 });
  }, [page, anchor]);

  useEffect(() => {
    if (q.trim().length < 2) { setHits(null); return; }
    const t = window.setTimeout(() => void api(`manual/search?q=${encodeURIComponent(q.trim())}`).then(r => setHits(r.items)).catch(() => setHits([])), 250);
    return () => window.clearTimeout(t);
  }, [q]);

  const groups = useMemo(() => {
    const g: Record<string, Item[]> = {};
    for (const it of idx?.items ?? []) (g[it.group] ??= []).push(it);
    return Object.entries(g).sort((a, b) => (GROUP_ORDER.indexOf(a[0]) + 1 || 99) - (GROUP_ORDER.indexOf(b[0]) + 1 || 99));
  }, [idx]);

  const open = (id: string, a?: string) => { if (id) setSel(id); setAnchor(a); if (!id && a) body.current?.querySelector(`#man-${CSS.escape(a)}`)?.scrollIntoView?.({ block: 'start' }); };
  const ctx = { view: page?.view ?? null, anchors: page?.anchors ?? [], open };

  return <div className="content man">
    <nav className="man-index" aria-label="Manual pages">
      <input type="search" placeholder="Search the manual…" aria-label="Search the manual" value={q} onChange={e => setQ(e.target.value)} />
      {idxError && <p role="alert" className="cfg-error">{/sign in/i.test(idxError) ? 'Sign in to read the manual.' : idxError}</p>}
      {hits ? <ul className="man-hits" aria-label="Search results">
        {hits.length === 0 && <li className="cfg-note">Nothing found. Try other words, or report what is missing.</li>}
        {hits.map(h => <li key={`${h.id}-${h.anchor}`}><button type="button" onClick={() => { open(h.id, h.anchor ?? undefined); setQ(''); }}>
          <b>{h.title}</b><small>{h.snippet}</small></button></li>)}
      </ul> : groups.map(([g, items]) => <section key={g} aria-label={g}><h3>{g}</h3>
        {items.map(it => <button type="button" key={it.id} className={it.id === sel ? 'on' : ''} aria-current={it.id === sel ? 'page' : undefined}
          onClick={() => open(it.id)}>{it.title}{it.status === 'review' && <span className="man-dot" title="Review pending" aria-label="review pending">●</span>}</button>)}
      </section>)}
      {idx?.platform && <button type="button" className={sel === '__health' ? 'on man-health-btn' : 'man-health-btn'} onClick={() => setSel('__health')}>Documentation health</button>}
    </nav>
    <article className="man-page" ref={body} aria-label="Manual page">
      {sel === '__health' ? <Health open={open} /> : error ? <p role="alert" className="cfg-error">{error}</p> : !page ? <p className="acc-loading">Loading the manual…</p> : <>
        <header className="man-head">
          <span className="man-crumb">{page.group}{page.view ? <> · <button type="button" className="linkish" onClick={() => goto(page.view!)}>Open {page.view} ↗</button></> : null}</span>
          {STATUS[page.status] && <span className={`man-status man-${page.status}`} title={STATUS[page.status][1]}>{STATUS[page.status][0]}</span>}
        </header>
        {page.status === 'review' && page.changes.length > 0 && <aside className="man-callout man-warn" role="note"><b>Changed since this page was written</b>
          <ul className="man-list">{page.changes.map(c => <li key={c}>{c}</li>)}</ul>
          <p>The screen is right; this page is being updated. The CHANGELOG entry of each release explains the change.</p></aside>}
        {blocks(page.body, ctx)}
        <Feedback page={page.id} section={anchor} />
      </>}
    </article>
  </div>;
}

function Feedback({ page, section }: { page: string; section?: string }) {
  const [kind, setKind] = useState('MISSING');
  const [text, setText] = useState('');
  const [done, setDone] = useState('');
  const [error, setError] = useState('');
  const [openForm, setOpenForm] = useState(false);
  useEffect(() => { setDone(''); setError(''); setText(''); setOpenForm(false); }, [page]);
  const send = () => api('manual/feedback', 'POST', { page_id: page, section: section ?? null, kind, body: text })
    .then(r => { setDone(r.message); setText(''); setOpenForm(false); }).catch(e => setError((e as Error).message));
  return <footer className="man-feedback">
    {done && <p role="status" className="cfg-ok">{done}</p>}
    {!openForm ? <button type="button" onClick={() => setOpenForm(true)}>Report wrong or missing</button> : <div className="man-fb-form">
      <label>What is it?<select aria-label="Report kind" value={kind} onChange={e => setKind(e.target.value)}>
        <option value="MISSING">Something is missing</option><option value="WRONG">Something is wrong</option>
        <option value="UNCLEAR">Something is unclear</option><option value="IDEA">An idea</option></select></label>
      <textarea aria-label="Report text" rows={3} placeholder="What should this page say? (never a password or key)" value={text} onChange={e => setText(e.target.value)} />
      <span><button type="button" className="primary" disabled={text.trim().length < 3} onClick={() => void send()}>Send</button>
        <button type="button" onClick={() => setOpenForm(false)}>Cancel</button></span>
      {error && <p role="alert" className="cfg-error">{error}</p>}
    </div>}
  </footer>;
}

function Health({ open }: { open: (id: string, a?: string) => void }) {
  const [h, error, reload] = useData<{ pages: number; counts: Record<string, number>; review: string[]; thin?: { id: string; thin: number; sections: number }[]; missing_views: string[]; version: string;
    feedback: { id: string; page_id: string; section: string | null; kind: string; body: string; username: string; created_at: string }[] }>('manual/health', 60_000);
  if (error) return <p role="alert" className="cfg-error">{error}</p>;
  if (!h) return <p className="acc-loading">Loading documentation health…</p>;
  const close = (id: string, status: string) => void api(`manual/feedback/${id}`, 'POST', { status }).then(reload);
  return <section aria-label="Documentation health" className="man-healthbox">
    <h2>Documentation health</h2>
    <p>{h.pages} pages · {h.counts.current ?? 0} up to date · <b>{h.counts.thin ?? 0} need detail</b> · <b>{h.counts.review ?? 0} review pending</b> · {h.counts.generated ?? 0} generated from the code
      {h.version ? ` · status from ${h.version}` : ''}.</p>
    <aside className="man-callout man-note" role="note"><b>How the manual stays current</b>
      <p>Nothing blocks a release. Each page names the code it describes; when that code changes, the page is marked
        "Review pending" here and on the page, with the changes since. Reference pages are rewritten from the code on every release.
        Update the pages below (or let the nightly documentation run do it), then run <code>python3 scripts/docs_status.py</code>.</p></aside>
    <h3>Review pending</h3>
    {h.review.length ? <ul className="man-list">{h.review.map(r => <li key={r}><button type="button" className="linkish" onClick={() => open(r)}>{r}</button></li>)}</ul> : <p>None.</p>}
    <h3>Needs detail</h3>
    {h.thin?.length ? <ul className="man-list">{h.thin.map(r => <li key={r.id}><button type="button" className="linkish" onClick={() => open(r.id)}>{r.id}</button> — {r.thin} of {r.sections} sections are too short</li>)}</ul> : <p>None.</p>}
    <h3>Left-bar items without a page</h3><p>{h.missing_views.join(', ') || 'None.'}</p>
    <h3>Reports from readers</h3>
    {h.feedback.length ? <table className="man-table" aria-label="Reports from readers"><thead><tr><th>Page</th><th>Kind</th><th>Report</th><th>From</th><th /></tr></thead>
      <tbody>{h.feedback.map(f => <tr key={f.id}><td><button type="button" className="linkish" onClick={() => open(f.page_id, f.section ?? undefined)}>{f.page_id}{f.section ? ` › ${f.section}` : ''}</button></td>
        <td>{f.kind}</td><td>{f.body}</td><td>{f.username}</td>
        <td><button type="button" onClick={() => close(f.id, 'DONE')}>Done</button> <button type="button" onClick={() => close(f.id, 'DECLINED')}>Decline</button></td></tr>)}</tbody></table>
      : <p>None open.</p>}
  </section>;
}
