"""Build the searchable HTML manual from the Markdown one.

The Markdown file is the single source -- it is what an LLM reads -- and the
HTML is generated from it, so the two cannot drift.  Run after editing::

    python docs/manual/build_html.py

No third-party Markdown package is needed (none is installed in the
``6idb-bits`` environment): this converts the subset the manual uses --
headings, paragraphs, fenced code, tables, lists, rules, and inline code,
bold, italics and links.  Pygments, which is installed, colours the code
blocks when it is available.
"""

import html
import re
from pathlib import Path

HERE = Path(__file__).parent
SOURCE = HERE / "6idb_bluesky_manual.md"
TARGET = HERE / "6idb_bluesky_manual.html"
TEMPLATE = HERE / "template.html"
ARTIFACT = HERE / "6idb_bluesky_manual.artifact.html"

try:
    from pygments import highlight
    from pygments.formatters import HtmlFormatter
    from pygments.lexers import get_lexer_by_name
    from pygments.util import ClassNotFound
except ImportError:  # plain code blocks without it
    highlight = None


def slug(text):
    """GitHub-style anchor: lowercase, punctuation dropped, spaces to dashes."""
    text = re.sub(r"<[^>]+>", "", text).lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.strip().replace(" ", "-")


def inline(text):
    """Inline markup.

    Code spans are swapped for placeholders first, so nothing inside them is
    touched, while bold or a link *around* a code span still matches across
    it.
    """
    spans = []

    def stash(match):
        spans.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\x00{len(spans) - 1}\x00"

    text = re.sub(r"`([^`]+)`", stash, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        lambda m: f'<a href="{html.escape(m.group(2))}">{m.group(1)}</a>',
        text,
    )
    return re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m.group(1))], text)


def code_block(lines, lang):
    """A fenced code block, coloured when Pygments is available."""
    source = "\n".join(lines)
    if highlight is not None:
        try:
            lexer = get_lexer_by_name(lang or "text")
        except ClassNotFound:
            lexer = get_lexer_by_name("text")
        body = highlight(source, lexer, HtmlFormatter(nowrap=True))
    else:
        body = html.escape(source)
    return (
        '<div class="code"><button class="copy" type="button" '
        'aria-label="Copy code">Copy</button>'
        f"<pre><code>{body}</code></pre></div>"
    )


def table(rows):
    """A pipe table; the |---| separator row is dropped."""
    cells = [
        [c.strip() for c in row.strip().strip("|").split("|")]
        for row in rows
        if not re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", row)
    ]
    head, body = cells[0], cells[1:]
    out = ['<div class="table"><table><thead><tr>']
    out += [f"<th>{inline(c)}</th>" for c in head]
    out.append("</tr></thead><tbody>")
    for row in body:
        out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def convert(markdown):
    """Return (title, body html, [(level, id, text)] headings)."""
    lines = markdown.splitlines()
    out, toc = [], []
    title = "Manual"
    i = 0
    paragraph = []

    def flush():
        if paragraph:
            out.append(f"<p>{inline(' '.join(paragraph))}</p>")
            paragraph.clear()

    while i < len(lines):
        line = lines[i]
        fence = re.match(r"^```(\w*)\s*$", line)
        if fence:
            flush()
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            out.append(code_block(block, fence.group(1)))
            i += 1
            continue
        heading = re.match(r"^(#{1,4})\s+(.*)$", line)
        if heading:
            flush()
            level, text = len(heading.group(1)), heading.group(2).strip()
            if level == 1:
                title = text
                out.append(f"<h1>{inline(text)}</h1>")
            else:
                anchor = slug(text)
                toc.append((level, anchor, text))
                out.append(
                    f'<h{level} id="{anchor}">{inline(text)}'
                    f'<a class="anchor" href="#{anchor}" aria-label="Link">#</a>'
                    f"</h{level}>"
                )
            i += 1
            continue
        if re.match(r"^---+\s*$", line):
            flush()
            out.append("<hr>")
            i += 1
            continue
        if line.lstrip().startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(lines[i])
                i += 1
            out.append(table(rows))
            continue
        bullet = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", line)
        if bullet:
            flush()
            ordered = bullet.group(2)[0].isdigit()
            items = []
            while i < len(lines):
                m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", lines[i])
                if m:
                    items.append(m.group(3))
                elif lines[i].startswith("  ") and lines[i].strip() and items:
                    items[-1] += " " + lines[i].strip()  # wrapped item
                else:
                    break
                i += 1
            tag = "ol" if ordered else "ul"
            entries = "".join(f"<li>{inline(t)}</li>" for t in items)
            out.append(f"<{tag}>{entries}</{tag}>")
            continue
        if not line.strip():
            flush()
        else:
            paragraph.append(line.strip())
        i += 1
    flush()
    return title, "\n".join(out), toc


def sectioned(body):
    """Wrap each h2 block in <section>, and each h3 block inside it in a
    <div class="block">, so the search can show or hide whole blocks."""
    chunks = re.split(r"(?=<h2 )", body)
    out = []
    for chunk in chunks:
        if not chunk.startswith("<h2 "):
            out.append(f'<div class="intro">{chunk}</div>')
            continue
        parts = re.split(r"(?=<h3 )", chunk)
        head, rest = parts[0], parts[1:]
        inner = f'<div class="block">{head}</div>' + "".join(
            f'<div class="block">{p}</div>' for p in rest
        )
        out.append(f"<section>{inner}</section>")
    return "\n".join(out)


def main():
    """Write the HTML next to the Markdown."""
    _title, body, toc = convert(SOURCE.read_text())
    nav = "".join(
        f'<a class="l{level}" href="#{anchor}">{inline(text)}</a>'
        for level, anchor, text in toc
        if level in (2, 3) and anchor != "contents"
    )
    page = (
        TEMPLATE.read_text()
        .replace("__TOC__", nav)
        .replace("__BODY__", sectioned(body))
    )
    TARGET.write_text(page)
    print(f"Wrote {TARGET} ({len(toc)} headings)")
    # The artifact host wraps a page in its own doctype/html/head/body, so the
    # published copy carries only what goes inside them.
    artifact = re.sub(
        r"<!doctype html>|</?html[^>]*>|</?head>|</?body>|<meta [^>]*>", "", page
    )
    ARTIFACT.write_text(artifact.strip() + "\n")
    print(f"Wrote {ARTIFACT}")


if __name__ == "__main__":
    main()
