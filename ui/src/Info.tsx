/* Info: explanatory text behind an ⓘ button instead of always on screen.
 *
 * Why it exists: every stage, setup page and panel repeated its own explanation (what the page is, what it answers,
 * what it hands on) on every visit, costing two to four lines of a screen used for 10+ hours a day. Experienced users
 * need the space; new users still need the text. As in VS Code (hover / ⓘ for descriptions), the text is one click away.
 * Purpose:
 *  - <Info> renders an ⓘ button that toggles a small popover with the text; Escape or a click outside closes it. The
 *    popover is drawn over the page (portal) and placed to stay on screen, so windows and footers never cut it off.
 *  - Explain once (1.36.0, DEC-187): a page or section explanation (`intro` id) opens by itself the first time the person
 *    sees it, as the same popover — nothing on the page moves, no "Got it" button; any click, Escape or 12 s closes it and
 *    it is never opened by itself again (remembered in the person's settings, key help.seen).
 *  - Long notes (p/div.cfg-note of 10 words or more, without a button or link inside) become a single ⓘ; a click shows the
 *    note in the same popover. Notes never expand in place, so buttons keep their place whether a note is read or not.
 *  - Settings › Appearance › Help text: First visit (default), Behind ⓘ only, or Always shown (training).
 * Must never: hide a warning, an error, a blocking reason or a stale-data note (those use cfg-error / role="alert" /
 * warn classes and stay visible); move the page's controls when an explanation opens or closes.
 * Dependencies: userSettings. Consumers: StageShell, Configuration (Field), Infrastructure, App (home), PaperAccounts,
 * Access and every screen through the note folding.
 * Architectural position: UI shell.
 */
import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { setSetting, setting, useSettings } from './userSettings';

export type HelpMode = 'FIRST' | 'ICON' | 'INLINE';
export const helpMode = (): HelpMode => { const m = setting<string>('workbench.help'); return m === 'INLINE' || m === 'ICON' ? m : 'FIRST'; };
export const helpInline = () => helpMode() === 'INLINE';

/* Ids of explanations that already opened by themselves once. One string in the person's settings ("a|b|c"). */
const seenList = () => String(setting<string>('help.seen') ?? '').split('|').filter(Boolean);
export const seen = (id: string) => seenList().includes(id);
function markSeen(id: string) { if (!seen(id)) setSetting('help.seen', [...seenList(), id].slice(-500).join('|')); }
export function resetSeen() { setSetting('help.seen', ''); }

function place(anchor: DOMRect, pop: DOMRect): CSSProperties {
  const m = 8;
  const below = anchor.bottom + 6 + pop.height <= window.innerHeight - m || anchor.top - 6 - pop.height < m;
  const left = Math.max(m, Math.min(anchor.left - 8, window.innerWidth - pop.width - m));
  return { position: 'fixed', left, top: below ? anchor.bottom + 6 : Math.max(m, anchor.top - 6 - pop.height), visibility: 'visible' };
}

export function Info({ children, label = 'About this page', intro }: { children: ReactNode; label?: string; intro?: string }) {
  useSettings();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<CSSProperties>({ visibility: 'hidden' });
  const ref = useRef<HTMLSpanElement>(null), pop = useRef<HTMLSpanElement>(null);
  const id = useId();
  // First visit: open by itself once (the same popover: the page does not move), then remember.
  useEffect(() => {
    if (!intro || helpMode() !== 'FIRST' || seen(intro)) return;
    const t = window.setTimeout(() => { const el = ref.current; if (el?.isConnected && !el.closest('[hidden]')) { setOpen(true); markSeen(intro); } }, 400);
    return () => window.clearTimeout(t);
  }, [intro]);
  useLayoutEffect(() => {
    if (!open || !ref.current || !pop.current) return;
    setPos(place(ref.current.getBoundingClientRect(), pop.current.getBoundingClientRect()));
  }, [open]);
  useEffect(() => {
    if (!open) { setPos({ visibility: 'hidden' }); return; }
    const close = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === 'Escape' : !ref.current?.contains(e.target as Node) && !pop.current?.contains(e.target as Node)) setOpen(false); };
    const auto = intro ? window.setTimeout(() => setOpen(false), 12_000) : 0;
    document.addEventListener('mousedown', close); document.addEventListener('keydown', close);
    return () => { window.clearTimeout(auto); document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close); };
  }, [open, intro]);
  if (helpInline()) return <span className="info-inline">{children}</span>;
  return <span className="info" ref={ref}>
    <button type="button" className="info-btn" aria-label={label} title={label} aria-expanded={open} aria-controls={id} onClick={e => { e.stopPropagation(); setOpen(o => !o); }}>i</button>
    {open && createPortal(<span className="info-pop app-pop" id={id} role="note" ref={pop} style={pos}>{children}</span>, document.body)}
  </span>;
}

/* ---- long notes become an ⓘ (no layout change when read) ---- */

const NOTE = 'p.cfg-note, div.cfg-note';
const KEEP = /(^|\s)(warn|error|danger|live|stale|mb-problem|cfg-error)(\s|$)/;
export function isTipNote(el: Element): boolean {
  if (el.closest('.info-pop, .info-inline, [role="alert"], .cfg-error')) return false;
  if (KEEP.test(el.className) || el.querySelector('button, a, input, select, textarea, [role="alert"], .warn, .live')) return false;
  const words = (el.textContent ?? '').trim().split(/\s+/).filter(Boolean).length;
  return words >= 10;
}

let popEl: HTMLElement | null = null, popFor: Element | null = null;
function closeNotePop() { popEl?.remove(); popEl = null; popFor = null; }
function openNotePop(note: Element) {
  closeNotePop();
  const p = document.createElement('span');
  p.className = 'info-pop app-pop'; p.setAttribute('role', 'note');
  p.textContent = (note.textContent ?? '').trim();
  p.style.visibility = 'hidden';
  document.body.appendChild(p);
  Object.assign(p.style, place(note.getBoundingClientRect(), p.getBoundingClientRect()));
  popEl = p; popFor = note;
}

function mark(root: ParentNode) {
  if (helpInline()) return;
  root.querySelectorAll(NOTE).forEach(n => {
    if (n.classList.contains('note-tip') || n.hasAttribute('data-note-checked')) return;
    n.setAttribute('data-note-checked', '');
    if (isTipNote(n)) { n.classList.add('note-tip'); n.setAttribute('title', 'Explanation: click to read'); n.setAttribute('tabindex', '0'); }
  });
}

/** One observer and one click listener for the whole app: long notes are folded into an ⓘ and read in a popover. */
let installed = false;
export function installNoteToggle() {
  if (installed || typeof document === 'undefined') return;
  installed = true;
  const run = () => mark(document);
  run();
  new MutationObserver(muts => { for (const m of muts) m.addedNodes.forEach(n => { if (n instanceof Element) { if (n.matches(NOTE)) mark(n.parentElement ?? document); else mark(n); } }); })
    .observe(document.body, { childList: true, subtree: true });
  document.addEventListener('click', e => {
    const t = e.target as HTMLElement | null;
    if (popEl && t && !popEl.contains(t)) { const same = t.closest('.note-tip') === popFor; closeNotePop(); if (same) return; }
    if (!t || t.closest('button, a, input, select, label, textarea')) return;
    const note = t.closest('.note-tip');
    if (note && !helpInline()) openNotePop(note);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') closeNotePop();
    const t = e.target as HTMLElement | null;
    if ((e.key === 'Enter' || e.key === ' ') && t?.classList.contains('note-tip')) { e.preventDefault(); openNotePop(t); }
  });
  window.addEventListener('scroll', closeNotePop, true);
}
