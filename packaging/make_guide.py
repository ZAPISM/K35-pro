"""Convert docs/K35-Setup-Guide.md to the styled offline guide shipped with the installer.

    python packaging/make_guide.py

Supports the small Markdown subset used by the guide: headings, paragraphs,
ordered/unordered lists, tables, fenced code, blockquotes and horizontal rules,
plus inline code, bold and links. Standard library only.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "K35-Setup-Guide.md"
TARGET = ROOT / "docs" / "K35-Setup-Guide.html"

STYLE = """
:root{--canvas:#f7f6f2;--surface:#fff;--ink:#1e1d1a;--ink2:#56534c;--ink3:#858077;--line:#e6e3db;--accent:#1f6a56;--soft:#f1efe9;--code:#faf9f6}
*{box-sizing:border-box}
html,body{margin:0;background:var(--canvas);color:var(--ink);font-family:'Manrope','Segoe UI',system-ui,-apple-system,sans-serif;line-height:1.62;font-size:15px}
.page{max-width:900px;margin:0 auto;padding:40px 28px 72px}
.brand{display:flex;align-items:center;gap:12px;margin-bottom:26px}
.mark{width:40px;height:40px;border-radius:11px;background:var(--ink);color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:13px;letter-spacing:.3px}
.brand-name{font-size:17px;font-weight:700}
.brand-sub{font-size:12px;color:var(--ink3)}
article{background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:34px 40px 40px;box-shadow:0 1px 2px rgba(30,29,26,.04),0 8px 24px rgba(30,29,26,.04)}
h1{font-size:28px;line-height:1.2;margin:0 0 14px;letter-spacing:-.3px}
h2{font-size:20px;line-height:1.3;margin:38px 0 12px;padding-top:22px;border-top:1px solid var(--line);letter-spacing:-.2px}
h1 + h2, h1 + p + h2{border-top:0;padding-top:0}
h3{font-size:16px;margin:26px 0 8px}
p{margin:0 0 12px;color:var(--ink2)}
strong{color:var(--ink)}
a{color:var(--accent);text-decoration:none;border-bottom:1px solid rgba(31,106,86,.35)}
a:hover{border-bottom-color:var(--accent)}
code{font-family:'IBM Plex Mono',Consolas,ui-monospace,monospace;font-size:.88em;background:var(--code);border:1px solid var(--line);border-radius:5px;padding:1px 5px;color:var(--ink)}
pre{background:var(--code);border:1px solid var(--line);border-radius:10px;padding:14px 16px;overflow-x:auto;margin:0 0 14px}
pre code{background:none;border:0;padding:0;font-size:.86em}
ul,ol{margin:0 0 14px;padding-left:22px;color:var(--ink2)}
li{margin:5px 0}
li strong{color:var(--ink)}
.table-wrap{overflow-x:auto;margin:0 0 18px;border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:13.5px}
th{text-align:left;font-weight:700;color:var(--ink);background:var(--code);padding:9px 12px;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top;color:var(--ink2)}
tr:last-child td{border-bottom:0}
td code{white-space:nowrap}
blockquote{margin:0 0 16px;padding:12px 16px;background:#fbf3e6;border:1px solid #f0e0c4;border-left:3px solid #9c5d15;border-radius:8px}
blockquote p{margin:0;color:#6b4310}
hr{border:0;border-top:1px solid var(--line);margin:30px 0 18px}
.foot{font-size:12px;color:var(--ink3);margin-top:20px;text-align:center}
@media print{html,body{background:#fff}.page{padding:0;max-width:none}article{border:0;box-shadow:none;padding:0}a{color:inherit;border:0}}
@media (max-width:640px){.page{padding:20px 12px 40px}article{padding:22px 18px 26px}h1{font-size:23px}}
"""

INLINE_CODE = re.compile(r"`([^`]+)`")
BOLD = re.compile(r"\*\*([^*]+)\*\*")
LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
ORDERED = re.compile(r"^\d+\.\s+")
TABLE_SEP = re.compile(r"^\|[\s:\-|]+\|?$")


def inline(text: str) -> str:
    out = html.escape(text, quote=False)
    code_spans: list[str] = []

    def keep_code(match: re.Match) -> str:
        code_spans.append(f"<code>{match.group(1)}</code>")
        return f"\x00{len(code_spans) - 1}\x00"

    out = INLINE_CODE.sub(keep_code, out)
    out = BOLD.sub(r"<strong>\1</strong>", out)
    out = LINK.sub(r'<a href="\2">\1</a>', out)
    for idx, span in enumerate(code_spans):
        out = out.replace(f"\x00{idx}\x00", span)
    return out


def split_row(line: str) -> list[str]:
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    return [cell.strip() for cell in row.split("|")]


def convert(markdown: str) -> str:
    lines = markdown.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code
        if stripped.startswith("```"):
            i += 1
            code: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
            continue

        # Horizontal rule
        if re.fullmatch(r"-{3,}", stripped):
            out.append("<hr>")
            i += 1
            continue

        # Headings
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            level = len(m.group(1))
            out.append(f"<h{level}>{inline(m.group(2).strip())}</h{level}>")
            i += 1
            continue

        # Table
        if stripped.startswith("|") and i + 1 < n and TABLE_SEP.match(lines[i + 1].strip()):
            header = split_row(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            parts = ['<div class="table-wrap"><table><thead><tr>']
            parts += [f"<th>{inline(cell)}</th>" for cell in header]
            parts.append("</tr></thead><tbody>")
            for row in rows:
                parts.append("<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in row) + "</tr>")
            parts.append("</tbody></table></div>")
            out.append("".join(parts))
            continue

        # Blockquote
        if stripped.startswith(">"):
            quoted: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                quoted.append(lines[i].strip()[1:].strip())
                i += 1
            out.append("<blockquote><p>" + inline(" ".join(quoted)) + "</p></blockquote>")
            continue

        # Lists
        if stripped.startswith("- "):
            items: list[str] = []
            while i < n and lines[i].strip().startswith("- "):
                items.append(lines[i].strip()[2:].strip())
                i += 1
            out.append("<ul>" + "".join(f"<li>{inline(item)}</li>" for item in items) + "</ul>")
            continue

        if ORDERED.match(stripped):
            items = []
            while i < n and ORDERED.match(lines[i].strip()):
                items.append(ORDERED.sub("", lines[i].strip(), count=1))
                i += 1
            out.append("<ol>" + "".join(f"<li>{inline(item)}</li>" for item in items) + "</ol>")
            continue

        # Paragraph (join continuation lines)
        para: list[str] = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if not nxt or nxt.startswith(("#", "|", ">", "- ", "```")) or ORDERED.match(nxt) or re.fullmatch(r"-{3,}", nxt):
                break
            para.append(nxt)
            i += 1
        out.append("<p>" + inline(" ".join(para)) + "</p>")
    return "\n".join(out)


def main() -> int:
    if not SOURCE.exists():
        print(f"missing guide source: {SOURCE}")
        return 1
    body = convert(SOURCE.read_text(encoding="utf-8"))
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>K35 Setup Guide</title>
<style>{STYLE}</style>
</head>
<body>
<div class="page">
  <div class="brand">
    <div class="mark">K35</div>
    <div>
      <div class="brand-name">K35</div>
      <div class="brand-sub">Setup and settings guide</div>
    </div>
  </div>
  <article>
{body}
  </article>
  <div class="foot">K35 Setup Guide - installed locally, works offline. Screenshots and labels follow K35 1.0.0.</div>
</div>
</body>
</html>
"""
    TARGET.write_text(page, encoding="utf-8")
    print(f"wrote {TARGET} ({len(page):,} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
