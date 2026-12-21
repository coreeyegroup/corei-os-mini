/* ManualText: draws one page of the manual (Markdown with a few additions) as React elements.
 *
 * Why it exists: the manual (1.44.0, DEC-208) is written in Markdown files in the repository so it changes together with
 * the code; the screen must show it clearly — headings, steps, tables, notes, flow diagrams — without a Markdown library
 * and without ever inserting raw HTML from a file.
 * Purpose: block Markdown (headings with {#section-id} anchors, paragraphs, lists, numbered steps, tables, quotes, code,
 * rules) and inline Markdown (bold, italic, code, links); additions:
 *   ```flow   one row of boxes per line, "A -> B -> C"; "Title|small text" puts a second line in a box
 *   ```tree   an indented structure, drawn with guide lines
 *   ```chart  a bar chart, one "label | value | note" per line (values may be negative); "title:" and "unit:" lines first
 *   ```levels a price ladder, highest first: "label | price | note"; label Entry, SL and TP… are coloured
 *   :::note / :::tip / :::warn / :::steps … :::   coloured call-outs
 *   :::sections   the sections of the page's screen as they are now, each marked described / not yet described
 *   links: manual:page-id#anchor (another page of the manual), app:View/section (opens the screen), https:// (new tab).
 * Must never: use dangerouslySetInnerHTML or run anything from a page; open a link that is not manual:, app:, https: or
 * a #anchor.
 * Dependencies: nav (goto, stageSections). Consumers: Manual.
 * Architectural position: UI, help.
 */
import { Fragment, type ReactNode } from 'react';
import { goto, stageSections } from './nav';
import type { View } from './layout';

export type Ctx = { view?: View | null; anchors: string[]; open: (page: string, anchor?: string) => void };

const slug = (s: string) => s.toLowerCase().replace(/[^\w]+/g, '-').replace(/^-|-$/g, '');

function inline(text: string, ctx: Ctx, key = ''): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)|(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])|(?<!\w)_([^_\s][^_]*)_(?!\w))/g;
  let last = 0, m: RegExpExecArray | null, i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const k = `${key}-${i++}`;
    if (m[2]) out.push(<strong key={k}>{inline(m[2], ctx, k)}</strong>);
    else if (m[3]) out.push(<code key={k}>{m[3]}</code>);
    else if (m[4]) out.push(<Link key={k} href={m[5]} ctx={ctx}>{inline(m[4], ctx, k)}</Link>);
    else if (m[6]) out.push(<em key={k}>{m[6]}</em>);
    else if (m[7]) out.push(<em key={k}>{m[7]}</em>);
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function Link({ href, ctx, children }: { href: string; ctx: Ctx; children: ReactNode }) {
  if (href.startsWith('manual:')) {
    const [page, anchor] = href.slice(7).split('#');
    return <button type="button" className="linkish man-link" onClick={() => ctx.open(page, anchor)}>{children}</button>;
  }
  if (href.startsWith('app:')) {
    const [view, section] = href.slice(4).split('/');
    return <button type="button" className="linkish man-link" title="Opens this screen" onClick={() => goto(decodeURIComponent(view) as View, section || undefined)}>{children} ↗</button>;
  }
  if (href.startsWith('#')) return <button type="button" className="linkish man-link" onClick={() => ctx.open('', href.slice(1))}>{children}</button>;
  if (/^https:\/\//.test(href)) return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
  return <>{children}</>;
}

function Flow({ src }: { src: string }) {
  const lines = src.split('\n').map(l => l.trim()).filter(Boolean);
  const title = lines[0]?.startsWith('title:') ? lines.shift()!.slice(6).trim() : '';
  return <figure className="man-flow" aria-label={title || 'Flow diagram'}>
    {title && <figcaption>{title}</figcaption>}
    {lines.map((l, r) => <div className="man-flow-row" key={r}>
      {l.split(/\s*->\s*/).map((box, i) => {
        const [head, sub] = box.split('|');
        return <Fragment key={i}>{i > 0 && <span className="man-arrow" aria-hidden="true">→</span>}
          <span className="man-box"><b>{head}</b>{sub && <small>{sub}</small>}</span></Fragment>;
      })}
    </div>)}
  </figure>;
}

function Tree({ src }: { src: string }) {
  return <ul className="man-tree" aria-label="Structure">{src.split('\n').filter(l => l.trim()).map((l, i) => {
    const depth = Math.floor((l.length - l.trimStart().length) / 2);
    return <li key={i} style={{ paddingLeft: `${depth * 16}px` }}>{depth > 0 && <span aria-hidden="true">└ </span>}{l.trim()}</li>;
  })}</ul>;
}

const head = (src: string) => {
  const o: Record<string, string> = {}; const rows: string[] = [];
  for (const l of src.split('\n').map(x => x.trim()).filter(Boolean)) {
    const m = l.match(/^(title|unit):\s*(.*)$/);
    if (m) o[m[1]] = m[2]; else rows.push(l);
  }
  return { ...o, rows: rows.map(r => r.split('|').map(c => c.trim())) } as { title?: string; unit?: string; rows: string[][] };
};

function Chart({ src }: { src: string }) {
  const { title, unit: u, rows } = head(src);
  const unit = u ? ` ${u}` : '';
  const vals = rows.map(r => Number(r[1]));
  const max = Math.max(...vals.map(Math.abs), 1e-9), signed = vals.some(v => v < 0);
  return <figure className="man-chart" role="img" aria-label={`${title || 'Chart'}: ${rows.map((r, i) => `${r[0]} ${vals[i]}${unit}`).join(', ')}`}>
    {title && <figcaption>{title}</figcaption>}
    {rows.map((r, i) => { const w = `${(Math.abs(vals[i]) / max) * (signed ? 50 : 100)}%`;
      return <div className="man-bar" key={i}><span>{r[0]}</span>
        <span className="man-track"><i className={vals[i] < 0 ? 'neg' : 'pos'} style={{ width: w, marginLeft: signed ? (vals[i] < 0 ? `calc(50% - ${w})` : '50%') : 0 }} /></span>
        <b>{r[1]}{unit}</b>{r[2] && <small>{r[2]}</small>}</div>; })}
  </figure>;
}

function Levels({ src }: { src: string }) {
  const { title, rows } = head(src);
  return <figure className="man-levels" aria-label={title || 'Price levels'}>{title && <figcaption>{title}</figcaption>}
    {rows.map((r, i) => <div key={i} className={`man-level ${/^TP/i.test(r[0]) ? 'tp' : /^SL/i.test(r[0]) ? 'sl' : /^Entry/i.test(r[0]) ? 'entry' : ''}`}><b>{r[0]}</b><span>{r[1]}</span><small>{r[2]}</small></div>)}</figure>;
}

function Sections({ ctx }: { ctx: Ctx }) {
  const list = ctx.view ? stageSections[ctx.view] : undefined;
  if (!list?.length) return <p className="cfg-note">Open <button type="button" className="linkish" onClick={() => ctx.view && goto(ctx.view)}>{ctx.view} ↗</button> once to list its sections here as they are on screen now.</p>;
  return <table className="man-table" aria-label="Sections on screen now"><thead><tr><th>Section</th><th>Group</th><th>In this manual</th></tr></thead>
    <tbody>{list.map(s => <tr key={s.id}><td><button type="button" className="linkish" onClick={() => goto(ctx.view!, s.id)}>{s.label} ↗</button></td><td>{s.group}</td>
      <td>{ctx.anchors.includes(s.id) ? <button type="button" className="linkish" onClick={() => ctx.open('', s.id)}>✓ described</button> : <span className="man-missing">not yet described</span>}</td></tr>)}</tbody></table>;
}

function table(rows: string[], ctx: Ctx, key: string) {
  const cells = (r: string) => r.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, '|'));
  const head = cells(rows[0]);
  const body = rows.slice(2).map(cells);
  return <div className="man-table-wrap" key={key}><table className="man-table"><thead><tr>{head.map((h, i) => <th key={i}>{inline(h, ctx, `${key}h${i}`)}</th>)}</tr></thead>
    <tbody>{body.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{inline(c, ctx, `${key}${i}-${j}`)}</td>)}</tr>)}</tbody></table></div>;
}

function list(lines: string[], ctx: Ctx, key: string): ReactNode {
  type Item = { text: string; kids: string[] };
  const ordered = /^\d+[.)]\s/.test(lines[0].trimStart());
  const items: Item[] = [];
  for (const l of lines) {
    const indent = l.length - l.trimStart().length;
    const m = l.trimStart().match(/^(?:[-*]|\d+[.)])\s+(.*)$/);
    if (m && indent < 2) items.push({ text: m[1], kids: [] });
    else if (items.length) items[items.length - 1].kids.push(l.slice(Math.min(indent, 3)));
  }
  const Tag = ordered ? 'ol' : 'ul';
  return <Tag key={key} className={ordered ? 'man-steps' : 'man-list'}>{items.map((it, i) => <li key={i}>{inline(it.text, ctx, `${key}${i}`)}
    {it.kids.length > 0 && (/^\s*(?:[-*]|\d+[.)])\s/.test(it.kids[0]) ? list(it.kids, ctx, `${key}${i}k`) : <p>{inline(it.kids.join(' ').trim(), ctx, `${key}${i}p`)}</p>)}</li>)}</Tag>;
}

export function blocks(src: string, ctx: Ctx): ReactNode[] {
  const lines = src.split('\n');
  const out: ReactNode[] = [];
  let i = 0, k = 0;
  const key = () => `b${k++}`;
  while (i < lines.length) {
    const line = lines[i];
    const t = line.trim();
    if (!t) { i++; continue; }
    if (t.startsWith('```')) {
      const lang = t.slice(3).trim();
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith('```')) body.push(lines[i++]);
      i++;
      const text = body.join('\n');
      out.push(lang === 'flow' ? <Flow key={key()} src={text} /> : lang === 'tree' ? <Tree key={key()} src={text} /> : lang === 'chart' ? <Chart key={key()} src={text} /> : lang === 'levels' ? <Levels key={key()} src={text} /> : <pre key={key()} className="man-code"><code>{text}</code></pre>);
      continue;
    }
    if (t.startsWith(':::')) {
      const kind = t.slice(3).trim().split(/\s+/)[0] || 'note';
      const body: string[] = [];
      let depth = 1;
      i++;
      while (i < lines.length) {
        const x = lines[i].trim();
        if (x.startsWith(':::') && x !== ':::') depth++;
        if (x === ':::' && --depth === 0) break;
        body.push(lines[i++]);
      }
      i++;
      if (kind === 'sections') { out.push(<Sections key={key()} ctx={ctx} />); continue; }
      const label = { note: 'Note', tip: 'Tip', warn: 'Careful', steps: 'Steps', example: 'Example' }[kind] ?? 'Note';
      out.push(<aside key={key()} className={`man-callout man-${kind}`} role={kind === 'warn' ? 'alert' : 'note'}><b>{label}</b>{blocks(body.join('\n'), ctx)}</aside>);
      continue;
    }
    const h = t.match(/^(#{1,4})\s+(.*?)(?:\s*\{#([\w-]+)\})?\s*$/);
    if (h) {
      const level = h[1].length, id = h[3] || slug(h[2]);
      const Tag = (`h${Math.min(level + 1, 5)}`) as 'h2';
      out.push(<Tag key={key()} id={`man-${id}`} className={`man-h${level}`}>{inline(h[2], ctx)}</Tag>);
      i++;
      continue;
    }
    if (/^(-{3,}|\*{3,})$/.test(t)) { out.push(<hr key={key()} />); i++; continue; }
    if (t.startsWith('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const rows: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) rows.push(lines[i++]);
      out.push(table(rows, ctx, key()));
      continue;
    }
    if (/^(?:[-*]|\d+[.)])\s/.test(t)) {
      const items: string[] = [];
      const isItem = (l: string) => /^\s{0,1}(?:[-*]|\d+[.)])\s/.test(l);
      const isMore = (l: string) => /^\s{2,}\S/.test(l);
      while (i < lines.length) {
        const l = lines[i];
        if (isItem(l) || isMore(l)) { items.push(l); i++; continue; }
        if (!l.trim() && i + 1 < lines.length && (isItem(lines[i + 1]) || isMore(lines[i + 1]))) { i++; continue; }
        break;
      }
      out.push(list(items, ctx, key()));
      continue;
    }
    if (t.startsWith('>')) {
      const q: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) q.push(lines[i++].trim().replace(/^>\s?/, ''));
      out.push(<blockquote key={key()} className="man-quote">{inline(q.join(' '), ctx)}</blockquote>);
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|:::|\||>|(?:[-*]|\d+[.)])\s)/.test(lines[i].trim())) para.push(lines[i++].trim());
    if (!para.length) { para.push(t); i++; }
    out.push(<p key={key()}>{inline(para.join(' '), ctx)}</p>);
  }
  return out;
}
