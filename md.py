"""Минимальный рендер Markdown для методички платформы.

Поддерживает заголовки, абзацы, списки, таблицы, блоки кода,
цитаты, горизонтальные линии, жирный текст, код и ссылки.
Без внешних зависимостей и без HTML из исходника.
"""

import re
from html import escape

CODE_LANGS = {"", "text", "bash", "powershell", "sql", "python", "json", "http"}


def inline(text):
    codes = []

    def stash(match):
        codes.append(f"<code>{escape(match.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    value = re.sub(r"`([^`]+)`", stash, text)
    value = escape(value)
    value = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', value)
    value = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", value)
    value = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<em>\1</em>", value)
    return re.sub(r"\x00(\d+)\x00", lambda match: codes[int(match.group(1))], value)


def _table(lines):
    rows = [line.strip().strip("|") for line in lines]
    cells = [[cell.strip() for cell in row.split("|")] for row in rows]
    head = "".join(f"<th>{inline(cell)}</th>" for cell in cells[0])
    body = "".join(
        "<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in row) + "</tr>"
        for row in cells[2:]
    )
    return f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def render(source):
    lines = source.replace("\r\n", "\n").split("\n")
    html = []
    index = 0
    while index < len(lines):
        line = lines[index]

        if not line.strip():
            index += 1
            continue

        fence = re.match(r"^```([a-zA-Z0-9_-]*)\s*$", line)
        if fence:
            language = fence[1].lower()
            block = []
            index += 1
            while index < len(lines) and not lines[index].startswith("```"):
                block.append(lines[index])
                index += 1
            index += 1
            class_name = f' class="language-{language}"' if language else ""
            html.append(f"<pre><code{class_name}>{escape(chr(10).join(block))}</code></pre>")
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            level = len(heading[1])
            html.append(f"<h{level}>{inline(heading[2])}</h{level}>")
            index += 1
            continue

        if re.match(r"^(-{3,}|\*{3,}|_{3,})\s*$", line):
            html.append("<hr>")
            index += 1
            continue

        if line.lstrip().startswith("|"):
            block = []
            while index < len(lines) and lines[index].lstrip().startswith("|"):
                block.append(lines[index])
                index += 1
            if len(block) >= 2:
                html.append(_table(block))
            else:
                html.append(f"<p>{inline(block[0].strip())}</p>")
            continue

        if line.lstrip().startswith(">"):
            block = []
            while index < len(lines) and lines[index].lstrip().startswith(">"):
                block.append(re.sub(r"^\s*>\s?", "", lines[index]))
                index += 1
            html.append(f"<blockquote>{render(chr(10).join(block))}</blockquote>")
            continue

        item = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", line)
        if item:
            ordered = item[2][0].isdigit()
            tag = "ol" if ordered else "ul"
            items = []
            while index < len(lines):
                current = lines[index]
                if not current.strip():
                    break
                bullet = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", current)
                if bullet:
                    items.append(bullet[3])
                    index += 1
                    continue
                if (re.match(r"^(#{1,6})\s+", current)
                        or current.lstrip().startswith(("|", ">", "```"))
                        or re.match(r"^(-{3,}|\*{3,}|_{3,})\s*$", current)):
                    break
                if items:
                    items[-1] = items[-1] + " " + current.strip()
                else:
                    items.append(current.strip())
                index += 1
            html.append(f"<{tag}>" + "".join(f"<li>{inline(text)}</li>" for text in items) + f"</{tag}>")
            continue

        paragraph = [line.strip()]
        index += 1
        while index < len(lines):
            following = lines[index]
            if not following.strip():
                break
            if re.match(r"^(#{1,6})\s+", following) or following.lstrip().startswith(("|", ">", "```")):
                break
            if re.match(r"^(\s*)([-*]|\d+\.)\s+", following):
                break
            paragraph.append(following.strip())
            index += 1
        html.append(f"<p>{inline(' '.join(paragraph))}</p>")

    return "\n".join(html)
