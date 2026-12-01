/**
 * Toolbar icons (0.81.0): one small SVG set, drawn on a 16×16 grid with the current text colour.
 *
 * Why it exists: Unicode glyphs render at different sizes and weights per font, so toolbars looked uneven and some marks
 * were too small to read. MT5-style toolbars need clear, same-size icons a trader recognises at a glance.
 * Purpose: <Icon name="…" /> for chart, drawing and workspace toolbars.
 * Responsibilities: the path data of each icon; size (default 16 px) and an optional accessible title.
 * Must never: carry behaviour, colour of its own (it uses currentColor) or a brand mark.
 * Dependencies: React. Consumers: WorkspaceChart, Pickers, DeskControl.
 * Architectural position: UI primitive.
 */
const P: Record<string, string> = {
  cursor: 'M3 2l9 5-4 1 2.5 5-1.6.8L6.5 9 3 12z',
  crosshair: 'M8 1v5M8 10v5M1 8h5M10 8h5',
  vline: 'M8 1v14M6 4h4M6 12h4',
  hline: 'M1 8h14M4 6v4M12 6v4',
  trend: 'M2 13L14 3M2 13h0M14 3h0',
  ray: 'M2 12L10 6M10 6l4-3M12 2.5l2 .5-.5 2',
  rect: 'M2.5 4.5h11v7h-11z',
  text: 'M3 3h10M8 3v10M6 13h4',
  candles: 'M4 2v2M4 11v3M2.5 4h3v7h-3zM11 1v3M11 10v4M9.5 4h3v6h-3z',
  bars: 'M4 2v12M2 5h2M4 11h2M11 2v12M9 4h2M11 9h2',
  line: 'M1 12l4-5 3 3 4-6 3 3',
  area: 'M1 13l4-5 3 3 4-6 3 3v5H1z',
  zoomIn: 'M7 2a5 5 0 1 0 0 10A5 5 0 0 0 7 2zM11 11l4 4M5 7h4M7 5v4',
  zoomOut: 'M7 2a5 5 0 1 0 0 10A5 5 0 0 0 7 2zM11 11l4 4M5 7h4',
  fit: 'M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4',
  now: 'M2 8h9M8 4l4 4-4 4M14 3v10',
  grid: 'M2 2h12v12H2zM2 6h12M2 10h12M6 2v12M10 2v12',
  volume: 'M2 14V10M5 14V6M8 14V9M11 14V4M14 14V8',
  indicators: 'M1 12c2-6 4-8 6-4s4 2 7-6M2 15h12',
  trades: 'M4 2v9M1.5 8.5L4 11l2.5-2.5M12 14V5M9.5 7.5L12 5l2.5 2.5',
  drawings: 'M2 14l1-3 8-8 2 2-8 8zM10 4l2 2',
  labels: 'M2 3h7l5 5-5 5H2z M5 7h.01',
  data: 'M2 2h12v12H2zM2 5h12M6 5v9',
  layout1: 'M2 2h12v12H2z',
  layout2: 'M2 2h12v12H2zM8 2v12',
  layout2v: 'M2 2h12v12H2zM2 8h12',
  layout3: 'M2 2h12v12H2zM6 2v12M10 2v12',
  layout4: 'M2 2h12v12H2zM8 2v12M2 8h12',
  link: 'M6.5 9.5l3-3M5 8l-1.5 1.5a2.1 2.1 0 0 0 3 3L8 11M8 5l1.5-1.5a2.1 2.1 0 0 1 3 3L11 8',
  maximize: 'M3 3h10v10H3z',
  restore: 'M5 3h8v8M3 5h8v8H3z',
  close: 'M4 4l8 8M12 4l-8 8',
  trade: 'M8 1v14M5 4h4.5a2 2 0 0 1 0 4H6.5a2 2 0 0 0 0 4H11',
  search: 'M7 2a5 5 0 1 0 0 10A5 5 0 0 0 7 2zM11 11l4 4',
  chevron: 'M4 6l4 4 4-4',
  star: 'M8 1.5l2 4.2 4.5.6-3.3 3.1.8 4.5L8 11.7 4 13.9l.8-4.5L1.5 6.3 6 5.7z',
  more: 'M3 8h.01M8 8h.01M13 8h.01',
  plus: 'M8 3v10M3 8h10',
  clock: 'M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2zM8 5v3l2 2',
  height: 'M8 1v14M5 4l3-3 3 3M5 12l3 3 3-3',
};
export type IconName = keyof typeof P;
export const ICONS = Object.keys(P);

export function Icon({ name, size = 16, title }: { name: string; size?: number; title?: string }) {
  const dots = name === 'more' || name === 'labels';
  return <svg className="ico" width={size} height={size} viewBox="0 0 16 16" fill={name === 'area' || name === 'star' ? 'currentColor' : 'none'}
    fillOpacity={name === 'area' ? 0.25 : name === 'star' ? 0.9 : undefined} stroke="currentColor" strokeWidth={dots ? 2.4 : 1.4}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden={title ? undefined : true} role={title ? 'img' : undefined}>
    {title && <title>{title}</title>}<path d={P[name] ?? P.more} /></svg>;
}
