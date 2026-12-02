/**
 * Pickers (0.81.0): dropdown, floating window and a searchable multi-select that stays tidy at 5 or 500 items.
 *
 * Why it exists: long checkbox lists inside a column (sources, instruments, accounts, strategies, indicators) made the
 * page uneven and unusable past a few dozen items. A trader working 10–12 hours a day needs the selection compact on the
 * page and a proper chooser when picking: search, groups, select shown / clear, counts.
 * Purpose: <Drop> — a button with an anchored panel (menus, small choices); <FloatWin> — a movable window for large
 * choices; <MultiSelect> — chosen items as removable chips plus "Choose…" that opens a dropdown (≤ 15 items) or a
 * floating window (more).
 * 0.86.0: a window never opens another window from inside it: <MultiSelect inline> shows the list in place; a fixed
 * height keeps a window from jumping when its content changes.
 * Responsibilities: open / close (outside click, Escape, the close button), keyboard focus on open, search and grouping,
 * the selection limit shown before it is reached, primary / backup order for ordered lists.
 * Must never: change a selection by itself, call the server, or hide what is chosen (chips stay on the page).
 * Dependencies: React, icons. Consumers: DeskControl, WorkspaceChart.
 * Architectural position: UI primitive.
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Icon } from './icons';

/** A button with a panel anchored under it; the panel closes on an outside click or Escape. */
export function Drop({ label, title, className = '', align = 'left', children, disabled }: {
  label: ReactNode; title?: string; className?: string; align?: 'left' | 'right'; disabled?: boolean;
  children: ReactNode | ((close: () => void) => ReactNode);
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const out = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', out); document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', out); document.removeEventListener('keydown', esc); };
  }, [open]);
  const close = () => setOpen(false);
  return <span className={`drop ${className}`} ref={box}>
    <button type="button" className="drop-btn" title={title} aria-label={title} aria-haspopup="true" aria-expanded={open} disabled={disabled}
      onClick={() => setOpen(v => !v)}>{label}<Icon name="chevron" size={12} /></button>
    {open && <div className={`drop-panel drop-${align}`} role="menu">{typeof children === 'function' ? children(close) : children}</div>}
  </span>;
}

/** A movable window over the page for large choices; Escape or × closes it. */
export function FloatWin({ title, onClose, children, width = 560, height, footer }: {
  title: string; onClose: () => void; children: ReactNode; width?: number; height?: number; footer?: ReactNode;
}) {
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const win = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', esc);
    win.current?.querySelector<HTMLInputElement>('input[type=search]')?.focus?.();
    return () => document.removeEventListener('keydown', esc);
  }, [onClose]);
  const down = (e: React.PointerEvent) => {
    const r = win.current?.getBoundingClientRect(); if (!r) return;
    drag.current = { dx: e.clientX - r.left, dy: e.clientY - r.top };
    const move = (ev: PointerEvent) => { if (drag.current) setPos({ x: Math.max(0, ev.clientX - drag.current.dx), y: Math.max(0, ev.clientY - drag.current.dy) }); };
    const up = () => { drag.current = null; window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
  };
  return <div className="pw-back" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
    <div ref={win} className="pw" role="dialog" aria-label={title} style={{ width: `min(${width}px, 96vw)`, ...(height ? { height: `min(${height}px, 88vh)` } : {}), ...(pos ? { left: pos.x, top: pos.y, transform: 'none' } : {}) }}>
      <header className="pw-head" onPointerDown={down}><b>{title}</b>
        <button type="button" className="pw-close icon-btn" aria-label={`Close ${title}`} title="Close (Esc)" onPointerDown={e => e.stopPropagation()} onClick={onClose}><Icon name="close" /></button></header>
      <div className="pw-body">{children}</div>
      {footer && <footer className="pw-foot">{footer}</footer>}
    </div>
  </div>;
}

export type Item = { id: string; label: string; note?: string; group?: string; disabled?: boolean };

/** Search, group and tick: the inside of a multi-select dropdown or window. */
export function ChooseList({ title, items, value, onChange, max, limit = 500 }: {
  title: string; items: Item[]; value: string[]; onChange: (v: string[]) => void; max?: number; limit?: number;
}) {
  const [q, setQ] = useState('');
  const [only, setOnly] = useState<'all' | 'chosen' | 'free'>('all');
  const f = q.trim().toLowerCase();
  const shown = useMemo(() => items.filter(i => (!f || `${i.label} ${i.note ?? ''} ${i.group ?? ''}`.toLowerCase().includes(f))
    && (only === 'all' || (only === 'chosen') === value.includes(i.id))), [items, f, only, value]);
  const full = max != null && value.length >= max;
  const groups = [...new Set(shown.map(i => i.group ?? ''))];
  const addShown = () => { const free = shown.filter(i => !i.disabled && !value.includes(i.id)).map(i => i.id);
    onChange([...value, ...free].slice(0, max ?? Infinity)); };
  return <div className="cl">
    <div className="cl-bar">
      <span className="cl-search"><Icon name="search" size={14} /><input type="search" aria-label={`Search ${title.toLowerCase()}`} placeholder={`Search ${items.length} ${title.toLowerCase()}…`}
        value={q} onChange={e => setQ(e.target.value)} /></span>
      <span className="seg" role="group" aria-label="Show">{(['all', 'chosen', 'free'] as const).map(k => <button key={k} type="button" aria-pressed={only === k} onClick={() => setOnly(k)}>
        {k === 'all' ? `All ${items.length}` : k === 'chosen' ? `Chosen ${value.length}` : 'Not chosen'}</button>)}</span>
    </div>
    <div className="cl-bar cl-sub"><small className={full ? 'dk-warn' : undefined}>{value.length}{max != null ? ` of at most ${max}` : ''} chosen · {shown.length} shown</small>
      <span className="push" />
      <button type="button" className="link" disabled={full || !shown.some(i => !value.includes(i.id))} onClick={addShown}>Tick shown</button>
      <button type="button" className="link" disabled={!value.length} onClick={() => onChange(f ? value.filter(v => !shown.some(i => i.id === v)) : [])}>{f ? 'Untick shown' : 'Clear all'}</button></div>
    <div className="cl-list">{groups.map(g => <div key={g || '_'} className="cl-group">
      {g && <div className="cl-ghead">{g} <small>{shown.filter(i => (i.group ?? '') === g).length}</small></div>}
      {shown.filter(i => (i.group ?? '') === g).slice(0, limit).map(i => { const on = value.includes(i.id); return <label key={i.id} className={`dk-radio cl-item ${on ? 'on' : ''}`} title={i.note ? `${i.label} · ${i.note}` : i.label}>
        <input type="checkbox" checked={on} disabled={(i.disabled && !on) || (full && !on)} onChange={() => onChange(on ? value.filter(v => v !== i.id) : [...value, i.id])} />
        <span className="cl-label">{i.label}</span>{i.note && <small> · {i.note}</small>}</label>; })}</div>)}
      {!shown.length && <p className="cl-empty">{items.length ? 'Nothing matches.' : 'None available.'}</p>}</div>
  </div>;
}

/** Chosen items as chips on the page; "Choose…" opens a dropdown (few items) or a floating window (many). */
export function MultiSelect({ title, items, value, onChange, max, ordered, hint, chipsShown = 12 }: {
  title: string; items: Item[]; value: string[]; onChange: (v: string[]) => void; max?: number; ordered?: boolean; hint?: string; chipsShown?: number;
}) {
  const [open, setOpen] = useState(false);
  const here = useRef<HTMLDivElement>(null);
  const nested = () => !!here.current?.closest('.pw');   // inside a window: the list opens in place, never a second window
  const byId = useMemo(() => new Map(items.map(i => [i.id, i])), [items]);
  const big = items.length > 15;
  const list = <ChooseList title={title} items={items} value={value} onChange={onChange} max={max} />;
  const tag = (id: string) => ordered ? ` · ${value.indexOf(id) === 0 ? 'primary' : `backup ${value.indexOf(id)}`}` : '';
  return <div className="ms" aria-label={title} ref={here}>
    <div className="ms-head"><b>{title}</b><small className={max != null && value.length >= max ? 'dk-warn' : undefined}>{value.length}{max != null ? `/${max}` : ''}</small>
      <span className="push" />
      <span className="drop">
        <button type="button" className="ms-open" aria-expanded={open} aria-label={`Choose ${title.toLowerCase()}`} onClick={() => setOpen(v => !v)}>
          <Icon name="plus" size={12} /> Choose…</button>
        {open && (!big || nested()) && <div className="drop-panel drop-right ms-panel">{list}<div className="ms-done"><button type="button" onClick={() => setOpen(false)}>Done</button></div></div>}
      </span></div>
    {hint && <small className="ms-hint" title={hint}>{hint}</small>}
    <div className="ms-chips">{value.slice(0, chipsShown).map(id => { const it = byId.get(id); return <span key={id} className="ms-chip" title={it?.note ? `${it.label} · ${it.note}` : it?.label ?? id}>
      <span className="ms-chip-t">{it?.label ?? id}{tag(id)}</span>{it?.note && <small>{it.note}</small>}
      <button type="button" className="ms-x" aria-label={`Remove ${it?.label ?? id}`} onClick={() => onChange(value.filter(v => v !== id))}><Icon name="close" size={10} /></button></span>; })}
      {value.length > chipsShown && <button type="button" className="link" onClick={() => setOpen(true)}>+{value.length - chipsShown} more</button>}
      {!value.length && <small className="ms-none">None chosen</small>}</div>
    {open && big && !nested() && <FloatWin title={`Choose ${title.toLowerCase()}`} onClose={() => setOpen(false)}
      footer={<><small>{value.length} chosen</small><span className="push" /><button type="button" className="primary" onClick={() => setOpen(false)}>Done</button></>}>{list}</FloatWin>}
  </div>;
}
