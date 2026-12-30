import React from 'react';

function inline(text: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g;
  let last = 0, m: RegExpExecArray | null, key = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const token = m[0];
    if (token.startsWith('**')) out.push(<strong key={key++}>{token.slice(2, -2)}</strong>);
    else if (token.startsWith('`')) out.push(<code key={key++}>{token.slice(1, -1)}</code>);
    else out.push(<em key={key++}>{token.slice(1, -1)}</em>);
    last = m.index + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function cells(line: string): string[] {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(s => s.trim());
}

export function Markdown({ text, compact = false }: { text: string; compact?: boolean }) {
  const lines = (text || '').replace(/\r\n/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0, key = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }

    // Fenced code
    if (line.trim().startsWith('```')) {
      const buf: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith('```')) buf.push(lines[i++]);
      i++;
      blocks.push(<pre key={key++} className="md-code"><code>{buf.join('\n')}</code></pre>);
      continue;
    }

    // Table
    if (line.trim().startsWith('|') && lines[i + 1] && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      const head = cells(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) rows.push(cells(lines[i++]));
      blocks.push(<div key={key++} className="md-table-wrap"><table className="md-table">
        <thead><tr>{head.map((c, j) => <th key={j}>{inline(c)}</th>)}</tr></thead>
        <tbody>{rows.map((r, rj) => <tr key={rj}>{r.map((c, cj) => <td key={cj}>{inline(c)}</td>)}</tr>)}</tbody>
      </table></div>);
      continue;
    }

    // Heading
    const h = /^(#{1,4})\s+(.+)$/.exec(line);
    if (h) {
      const lvl = h[1].length;
      const Tag = (['h1', 'h2', 'h3', 'h4'] as const)[Math.min(lvl - 1, 3)];
      blocks.push(<Tag key={key++} className={`md-h md-h${lvl}`}>{inline(h[2])}</Tag>);
      i++;
      continue;
    }

    // Horizontal rule
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) { blocks.push(<hr key={key++} className="md-hr" />); i++; continue; }

    // Quote
    if (line.trim().startsWith('>')) {
      const buf: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) buf.push(lines[i++].replace(/^\s*>\s?/, ''));
      blocks.push(<blockquote key={key++} className="md-quote">{inline(buf.join(' '))}</blockquote>);
      continue;
    }

    // Lists
    if (/^\s*[-*-]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items: string[] = [];
      while (i < lines.length && (ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*-]\s+/).test(lines[i])) {
        items.push(lines[i++].replace(ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*-]\s+/, ''));
      }
      const Tag = ordered ? 'ol' : 'ul';
      blocks.push(<Tag key={key++} className="md-list">{items.map((it, j) => <li key={j}>{inline(it)}</li>)}</Tag>);
      continue;
    }

    // Paragraph
    const buf: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|\s*[-*-]\s+|\s*\d+[.)]\s+|\||>|\s*(-{3,}|\*{3,})\s*$)/.test(lines[i])) {
      buf.push(lines[i++]);
    }
    if (buf.length) blocks.push(<p key={key++} className="md-p">{inline(buf.join(' '))}</p>);
    else i++;
  }

  return <div className={compact ? 'md md-compact' : 'md'}>{blocks}</div>;
}
