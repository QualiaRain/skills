#!/usr/bin/env python3
"""Lint the skill pack. No dependencies; exits 1 on any error.

Checks, per skills/<name>/SKILL.md:
  - frontmatter present and parseable as YAML (full parse when PyYAML is installed, as in CI;
    otherwise the common mistakes are caught: unmatched quotes, bad \\ escapes, `: ` in plain text)
  - `name` matches the folder and the Agent Skills rules (1-64 chars, a-z 0-9 and single
    hyphens, no "anthropic"/"claude"); `description` 1..1024 chars with no angle brackets
  - the frontmatter description names no skill that is missing from this pack
  - body mentions of an unshipped skill carry "(not included in this pack)"
  - relative links in every bundled .md resolve (a `#fragment` is stripped, not skipped; fenced
    code and inline code on one line are ignored, where it is certain that they are code)
  - bundled Python compiles; shell / JS scripts pass a syntax check (when the tool exists)
And pack-wide: README skill count and the issue-template dropdown match the folders.

Usage: python3 validate.py [pack-root]
"""
import json, os, re, shutil, subprocess, sys, tempfile

ROOT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.join(ROOT, "skills")
# Skill names the author has but this pack does not ship. Add to this list when a skill
# body starts pointing at a new one; the check then enforces the inline marker.
KNOWN_UNSHIPPED = {
    "game-perf-tuning-windows", "windows-audio-endpoints", "whispr-transcribe",
    "delegated-scan-scoping", "pace-check", "efficient-bug-hunt", "git-checkpoint-discipline",
    "security-review-local", "ai-authorship-disclosure", "private-systems-protocol", "handoff",
    "orchestrator-delegation-model",
}
MARKER = "(not included in this pack)"

errors = []
tmpfiles = []


def err(where, msg):
    errors.append(f"{where}: {msg}")


try:
    import yaml  # optional; CI installs it so the frontmatter gets a real YAML parse
except ImportError:
    yaml = None

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
FRONTMATTER = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n", re.S)
# For reading frontmatter without PyYAML: a key, the header of a block scalar and a quoted value
# (a comment may follow either), and what each \ escape between double quotes stands for.
KEY = re.compile(r"(?!- )([^\s#].*?)\s*:(?:\s+(.*))?")
BLOCK = re.compile(r"[>|](?:[-+]?[1-9]?|[1-9][-+])(?:\s+#.*)?")
QUOTED = re.compile(r"""("(?:[^"\\]|\\(?:[0abtnvfre\t "/\\N_LP]|x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}))*"|'(?:[^']|'')*')(?:\s*#.*)?""")
ESCAPE = re.compile(r"\\(x..|u.{4}|U.{8}|.)")
ESCAPES = dict(zip('0abtnvfre\t "/\\N_LP', '\0\a\b\t\n\v\f\r\x1b\t "/\\\x85\xa0\u2028\u2029'))
# What may stand before a value: an anchor that an alias (*name) refers back to, and the tag for
# text, in either order.
PROPERTIES = re.compile(r"(?:&([\w-]+)(?:\s+|$)(?:!!str(?:\s+|$))?|!!str(?:\s+|$)(?:&([\w-]+)(?:\s+|$))?)?", re.A)
ALIAS = re.compile(r"\*([\w-]+)(?:\s+#.*)?", re.A)
# For reading Markdown. A quote marker; a line that starts with a code fence, after any list markers.
QUOTE = re.compile(r" {0,3}> ?")
FENCE = re.compile(r"((?:[ >]|[-*+] |\d{1,9}[.)] )*)(`{3,}|~{3,})(.*)")
# List markers with text behind them, and list and quote markers of any kind. And what is not
# plain paragraph text: a list item, a heading, a rule, an underline or the ruler of a table.
ITEMS = re.compile(r"(?:(?:[-*+]|\d{1,9}[.)]) {1,4}(?! ))*")
MARKERS = re.compile(r"(?:(?:[-*+>]|\d{1,9}[.)]) *)*")
NOT_TEXT = re.compile(r"(?:[-*+]|\d{1,9}[.)])(?: |$)|#{1,6}(?: |$)|[-=_*|:][-=_*|: ]*$")
TICKS = re.compile(r"\\[\\`]|(`+)")
# How an HTML block ends that starts like this. One that starts in any other way ends at a blank line.
HTML_ENDS = (("<!--", "-->"), ("<?", "?>"), ("<![cdata[", "]]>"), ("<pre", "</pre>"), ("<script", "</script>"),
             ("<style", "</style>"), ("<textarea", "</textarea>"), ("<!", ">"))
# Where a paragraph may hold raw text, in which a backtick is not one. HTML, from any "<": a
# comment, an instruction, CDATA (in any case) or a tag, in which a quoted value may hold a ">";
# with no end, or none near (which keeps a long run of "x<y" fast), all that follows. A link's
# target and title, from any "](": if they are not well formed, all that follows. A link's label,
# from any "][". And a web address, which GitHub's parser (cmark-gfm) reads up to the next space.
HTML = r"""<!--.*?-->|<\?.*?\?>|<!\[CDATA\[.*?\]\]>|<(?=\S)(?:"[^"]*"|'[^']*'|[^>"']){0,300}>|<(?=\S).*"""
TARGET = (r"""\]\(\s*(?:<(?:\\.|[^<>\n\\])*>|(?:\\\S|\((?:\\\S|[^()\s])*\)|[^()\s])*)"""
          r"""(?:\s+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^)\\])*\)))?\s*\)|\]\(.*""")
RAW = re.compile(r"(?=(%s|%s|\]\[(?:\\.|[^\[\]\\])*\]|(?:://|www\.)[^\s<]*))" % (HTML, TARGET), re.S | re.I)


def read(rel):
    """Return a pack file's text, or None after reporting why it can't be read."""
    try:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            return fh.read()
    except UnicodeDecodeError as e:
        err(rel, f"not UTF-8 (byte {e.object[e.start]:#04x} at offset {e.start}); re-save it as UTF-8")
    except OSError as e:
        err(rel, f"cannot read: {e.strerror}")
    return None


def escaped_end(line):
    """Return the space or TAB that ends a line if a \\ before it escapes it, else ""."""
    kept = line.rstrip()
    return line[len(kept):len(kept) + (len(kept) - len(kept.rstrip("\\"))) % 2]


def parse_frontmatter(fm_text):
    """Return (fields, problem): name and description as text (None where only PyYAML could work
    the text out), and why a YAML loader would reject the frontmatter, or None."""
    if yaml is not None:
        try:
            data = yaml.safe_load(fm_text)
        except Exception as e:  # not only YAMLError: an impossible date, a \U escape that is no character, a lone "!!int"
            return {}, " ".join(str(e).split())
        if not isinstance(data, dict):
            return {}, "frontmatter is not a key: value mapping"
        fields = {}
        for key in ("name", "description"):
            val = data.get(key)
            if isinstance(val, (list, dict)):
                return {}, f"{key}: YAML reads this as a {type(val).__name__}, not text; quote it or use >-"
            try:
                fields[key] = "" if val is None else str(val).strip()
            except ValueError:  # an integer of more than 4300 digits
                return {}, f"{key}: YAML reads this as a number; quote it"
        return fields, None

    # No PyYAML: catch the common mistakes. Don't reject what a YAML loader accepts, except a plain
    # description with " #", which it would silently cut short there, and a tag other than !!str.
    # A value that can't be worked out here (an alias to an anchor that is not on a top-level key
    # with text behind it) comes back as None, and goes unchecked.
    entries = []  # [key, value, where the value starts: "block", "inline" or "below", anchor and tag, line]
    lines = fm_text.splitlines()
    for n, line in enumerate(lines):
        m = KEY.fullmatch(line)
        if m:
            val = (m.group(2) or "").strip()
            properties = PROPERTIES.match(val)
            val = val[properties.end():]
            if val.startswith("#"):
                val = ""
            kind = "block" if BLOCK.fullmatch(val) else "inline" if val else "below"
            entries.append([m.group(1).strip("\"'"), "" if kind == "block" else val, kind, properties, n])
        elif entries and (not line.lstrip().startswith("#") or entries[-1][2] == "block" and line[0] in " \t"):
            val = entries[-1][1]
            if entries[-1][2] != "block" and val[:1] == '"' and (len(val) - len(val.rstrip("\\"))) % 2:
                val = val[:-1] + line.strip()  # a \ at the end of the line joins it to the next
            elif line.strip():
                val = (val + " " + line.strip()).lstrip()
            entries[-1][1] = val
        else:
            continue
        if entries[-1][2] != "block" and entries[-1][1][:1] == '"':
            entries[-1][1] += escaped_end(line)  # between double quotes, an escaped space ends no line
    fields, anchors = {}, {}
    for key, val, kind, properties, n in entries:
        anchor = properties.group(1) or properties.group(2)
        # A quoted value may also start on the line after the key.
        if val[:1] in ('"', "'") and (kind == "inline" or kind == "below" and key in ("name", "description")):
            m = QUOTED.fullmatch(val)
            if not m:
                return fields, f"{key}: unmatched {val[0]} quote or bad \\ escape"
            val = m.group(1)[1:-1]
            try:  # '' is a quote only between single quotes, and \ escapes only between double ones
                val = val.replace("''", "'") if m.group(1)[0] == "'" else ESCAPE.sub(
                    lambda e: ESCAPES.get(e.group(1)) or chr(int(e.group(1)[1:], 16)), val)
            except (ValueError, OverflowError):
                return fields, f"{key}: a \\U escape that is no character"
        elif kind == "inline" and ALIAS.fullmatch(val):
            alias = ALIAS.fullmatch(val).group(1)
            if properties.group():
                return fields, f"{key}: an alias (*{alias}) can have no anchor or tag of its own"
            if alias not in anchors and not re.search(r"(?<![^\s\[{,])&%s(?![\w-])" % alias, "\n".join(lines[:n])):
                return fields, f"{key}: alias *{alias} has no anchor (&{alias}) before it"
            val = anchors.get(alias)
        elif kind == "inline" and key in ("name", "description") and re.match(r"[\[\]{}&*!|>%@`,]|[-?:](?: |$)", val):
            return fields, f"{key}: starts with {val[0]}, which YAML reads as syntax; quote it or use >-"
        elif kind == "inline" and val[0] not in "[{&*!|>":
            if re.search(r":(?:\s|$)", val) or (key == "description" and " #" in val):
                return fields, f"{key}: plain value contains ': ' or ' #'; quote it or use >-"
            val = val.split(" #", 1)[0].rstrip()
        elif kind != "block" and val[:1] in ("[", "{"):
            val = [] if val[0] == "[" else {}
        elif kind == "below" and key not in ("name", "description"):
            val = None  # text, a list or a mapping: it is not read here
        if isinstance(val, (list, dict)) and key in ("name", "description"):
            return fields, f"{key}: YAML reads this as a {type(val).__name__}, not text; quote it or use >-"
        if anchor in anchors:
            return fields, f"{key}: anchor &{anchor} is used twice"
        if anchor:
            anchors[anchor] = val
        fields[key] = val.strip() if isinstance(val, str) else val
    return fields, None


def innermost(line):
    """Return a line's text in lower case, without the quote and list markers in front of it."""
    return line.strip()[MARKERS.match(line.strip()).end():].lower()


def unquote(line, limit=-1):
    """Take quote markers (up to `limit` of them) off the front of a line: how many, and the rest."""
    depth = 0
    while depth != limit and QUOTE.match(line):
        depth, line = depth + 1, line[QUOTE.match(line).end():]
    return depth, line


def items_above(kept, quotes):
    """Read upwards from the end of `kept`, in a quote `quotes` deep, for the list items that the
    next line may be in.

    Returns the columns where the text of the items that are still open starts: nothing below
    them is further left, but for the lines of the paragraph straight above after its first,
    which may hang out. And that column for the item which this paragraph began in, on the same
    line, or None. Parsers differ on where an item ends that holds a link definition
    ("[label]: target"), so none is returned from such a line upwards. Nor from more than 300
    lines up, to keep long files fast."""
    opens, nearest, low, below, hangs = [], None, None, None, True
    for line, starts, plain in reversed(kept[-300:]):
        depth, text = unquote(line)
        body, margin = text.strip(), len(text) - len(text.lstrip())
        if depth != quotes or "]:" in line:  # in another quote, or in none, the items above are over
            break
        hung = hangs and plain and not starts  # a line of the paragraph straight above
        if hangs and not hung and not (starts and plain) and below is not None:
            low = below if low is None else min(low, below)  # that paragraph began on the line below
        opens += [start for start in starts if low is None or start <= low]
        if hangs and starts and plain:
            nearest = starts[-1]
        if body and not hung:
            low = margin if low is None else min(low, margin)
        hangs, below = hung, margin if body else below
        if low is not None and low < 2 and not hangs:
            break
    return opens, nearest


def fenced_block(lines, i, real):
    """Say whether lines[i] opens a fenced code block, and where that ends: ("code", n) if line n
    closes it, ("open", n) if nothing does and line n is the first one outside it, ("unsure", n) if
    this reader can't tell. None if it opens no block.

    `real` says whether a block can start on this line at all. If not, an indented fence is just
    more of the text above it, as is all up to line n: ("text", n). What to drop there is up to
    without_spans. Behind a list marker that starts no list item, the line that would close the
    block may open one instead: ("unsure", n)."""
    quotes, text = unquote(lines[i])
    m = FENCE.fullmatch(text)
    if not m or (m.group(2)[0] == "`" and "`" in m.group(3)):
        return None
    before, fence = m.group(1), m.group(2)
    if ">" in before:  # a quote inside a list item
        return "unsure", i
    width, in_item = len(before), bool(before.strip())
    if in_item and width - len(before.rstrip()) > 4:
        return None  # that far behind the list marker it is an indented code line, not a fence
    for n in range(i + 1, len(lines)):
        depth, text = unquote(lines[n], quotes)
        if depth < quotes:
            return "open", n  # the quote has ended, and the block with it
        indent, text = len(text) - len(text.lstrip()), text.strip()
        if not text:
            continue
        closes = text.startswith(fence) and not text.strip(fence[0])
        if in_item:  # the item's text starts where the fence does, so less indentation ends it
            if indent < width:
                return "open", n
            if closes and indent <= width + 3:
                return "code" if real else "unsure", n
        elif width < 2:  # not in a list item, whose text starts at column 2 or later
            if closes and indent <= 3:
                return "code", n
        else:  # in a list item or just indented: only the fence's own column is certainly inside
            if indent < width or (closes and width < indent <= width + 3):
                return "unsure", n
            if closes and indent == width:
                return "code" if real else "text", n
    return "open", len(lines)


def spans(text):
    """Find the code spans in one paragraph, pairing backticks the way CommonMark does, up to the
    first ones without a partner: GitHub's parser (cmark-gfm) does not pair all of those after
    them. Nor does it pair more than 80 in a row."""
    found, at = [], 0
    while TICKS.search(text, at):
        m = TICKS.search(text, at)
        at = m.end()
        if m.group(1):  # backticks open a span if a later run of them is exactly as long
            runs = re.compile("`+").finditer(text, at)
            at = next((c.end() for c in runs if len(c.group()) == len(m.group(1)) <= 80), 0)
            if not at:
                break
            found.append((m.start(), at))
    return found


def without_spans(lines):
    """Blank out the inline code in lines that have no blank line between them.

    Which backticks pair up depends on things that are not always clear from here: where one
    paragraph ends and the next begins, and whether a backtick sits in raw text, where it does
    not count. So they are paired three times: as the text stands, with each line (and each cell
    of what may be a table) on its own, and without the backticks that may be in raw text, which
    starts outside the code spans of the first reading. If all three give the same code spans, so
    does every reading in between, and they are dropped. If not, nothing is: inline code that runs
    over a line break is checked like other text."""
    text, cuts, at, table = "\n".join(lines), [], 0, False
    rulers = ["|" in line and "-" in line and not line.strip("-|: >") for line in lines]
    for n, line in enumerate(lines):
        if table or rulers[n] or rulers[n + 1:n + 2] == [True]:
            cuts += [at + cell.start() for cell in re.finditer(r"(?<!\\)\|", line)]
        table, at = table or rulers[n], at + len(line) + 1
        cuts.append(at - 1)
    whole, parts, start, raw, code = spans(text), [], 0, list(text), [False] * len(text)
    for cut in cuts:
        parts += [(start + a, start + b) for a, b in spans(text[start:cut])]
        start = cut + 1
    for a, b in whole:
        code[a:b] = [True] * (b - a)
    for found in RAW.finditer(text):
        if not code[found.start(1)]:
            raw[found.start(1):found.end(1)] = found.group(1).replace("`", " ")
            if found.end(1) == len(text):
                break  # all that follows is raw text now
    if not whole == parts == spans("".join(raw)):
        return text
    pieces, at = [], 0
    for a, b in whole + [(len(text), 0)]:
        pieces.append(text[at:a])
        at = b
    return " ".join(pieces)


def without_code(md):
    """Drop fenced blocks and inline code, where `[int]($x)` or a sample link is not a link.

    Only what is certainly code is dropped: a link that is checked by mistake shows up as an error,
    and one that is skipped by mistake does not."""
    # kept: each line that stays, where the text of the list items that it starts begins, and
    # whether it is, or as a list item starts with, plain paragraph text. Neither is known of a
    # line that may be in a code or HTML block.
    # html: for each HTML block that the lines may be in, what ends it ("" for a blank line) and
    # how deep in quotes it started.
    lines, kept, i, html = md.expandtabs(4).split("\n"), [], 0, set()
    while i < len(lines):
        quotes, text = unquote(lines[i])
        body, margin = text.strip(), len(text) - len(text.lstrip())
        markers = ITEMS.match(body).group()
        # Two kinds of line start nothing. One that is 4 or more columns in, unless a list item
        # that starts at most 3 columns to its left holds it: it is more of the text above it,
        # or else indented code. And straight under other text, a numbered item other than "1.",
        # unless it leaves the item which that text is in.
        under_text = bool(kept) and bool(unquote(kept[-1][0])[1].strip())
        opens, nearest = items_above(kept, quotes) if margin > 3 or markers[:1].isdigit() else ([], None)
        real = ((margin < 4 or any(start <= margin <= start + 3 for start in opens))
                and (not under_text or not markers[:1].isdigit() or int(re.match(r"\d+", markers).group()) == 1
                     or margin < (nearest or 0)))
        # After a blank line, what does not start a block is indented code: dropped all the same.
        kind, end = fenced_block(lines, i, real or not under_text) or ("line", i + 1)
        if kind == "code" and not html:
            kept.append(("", [], False))
            i = end + 1
            continue
        if kind in ("unsure", "code"):  # "code": inside HTML, where a fence is not one
            kind, end = "unsure", len(lines)  # where code ends is a guess from here on: check it all
        end += kind == "text"  # with the line that would have closed it
        starts = [margin + marker.end() for marker in re.finditer(r"(?:[-*+]|\d{1,9}[.)]) +", markers)] if real else []
        # What starts nothing is paragraph text only under such text. Elsewhere it is indented code.
        plain = (bool(body) and not NOT_TEXT.match(body[len(markers):] if starts else body)
                 and (real or bool(kept) and kept[-1][2]))
        for n in range(i, end):  # a block that nothing closes is checked too
            if innermost(lines[n]).startswith("<"):
                closes = next((close for opening, close in HTML_ENDS if innermost(lines[n]).startswith(opening)), "")
                html.add((closes, unquote(lines[n])[0]))
            sure = kind == "line" and not html
            kept.append((lines[n], starts if sure else [], plain and sure))
            html = {(closes, depth) for closes, depth in html
                    if not (closes in lines[n].lower() if closes else not unquote(lines[n], depth)[1].strip())}
        i = end

    out, group = [], []
    for line, _, _ in kept + [("", [], False)]:
        if unquote(line)[1].strip():
            group.append(line)
        else:  # a blank line always ends a paragraph
            out += [without_spans(group), line] if group else [line]
            group = []
    return "\n".join(out)


names = sorted(d for d in os.listdir(SKILLS) if os.path.isfile(os.path.join(SKILLS, d, "SKILL.md")))
_alt = "|".join(map(re.escape, sorted(KNOWN_UNSHIPPED)))
# "handoff" is also an English word, so only hyphenated names count in a description, and only
# backticked ones in a body.
unshipped_re = re.compile(r"\b(" + "|".join(re.escape(n) for n in sorted(KNOWN_UNSHIPPED) if "-" in n) + r")\b")
unshipped_ref_re = re.compile(r"`(" + _alt + r")`")

for name in names:
    folder = os.path.join(SKILLS, name)
    where = f"skills/{name}/SKILL.md"
    text = read(where)
    if text is None:
        continue
    m = FRONTMATTER.match(text)
    if not m:
        err(where, "missing YAML frontmatter")
        continue
    body = text[m.end():]
    fm, problem = parse_frontmatter(m.group(1))
    if problem:
        err(where, f"frontmatter is not valid YAML: {problem}")
        continue
    if not (len(name) <= 64 and NAME_RE.match(name)):
        err(where, f"folder/name {name!r} breaks the naming rule (a-z, 0-9, single hyphens, max 64)")
    if re.search(r"anthropic|claude", name):
        err(where, f"name {name!r} uses a reserved word (anthropic, claude)")
    if fm.get("name", "") not in (name, None):  # None: only PyYAML could work the value out
        err(where, f"name {fm.get('name', '')!r} does not match folder {name!r}")
    desc = fm.get("description", "")
    if desc == "":
        err(where, "empty description")
    desc = desc or ""
    if len(desc) > 1024:
        err(where, f"description is {len(desc)} chars (max 1024)")
    if re.search(r"[<>]", desc):
        err(where, "description contains < or > (claude.ai upload rejects tag-like text)")
    for m in unshipped_re.finditer(desc):
        err(where, f"description names unshipped skill {m.group(1)!r}")
    offset = text[: len(text) - len(body)].count("\n")
    for m in unshipped_ref_re.finditer(body):
        # The marker must follow within a few words ("`x` skill (not included ...)").
        tail = " ".join(body[m.end():m.end() + len(MARKER) + 20].split())
        if MARKER not in tail:
            line = offset + 1 + body.count("\n", 0, m.start())
            err(f"{where}:{line}", f"{m.group(1)!r} lacks {MARKER!r}")

    for dirpath, _, files in os.walk(folder):
        for f in files:
            p = os.path.join(dirpath, f)
            rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
            cmd = None
            if f.endswith(".md"):
                # frontmatter holds no links
                md = without_code(body if f == "SKILL.md" else read(rel) or "")
                for target in re.findall(r"\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)", md):
                    path = target.split("#", 1)[0]
                    if not path or re.match(r"^[a-z][a-z0-9+.-]*:", path):
                        continue  # fragment-only link or URL
                    if not os.path.exists(os.path.join(dirpath, path)):
                        err(rel, f"broken relative link {target!r}")
            elif f.endswith(".py"):
                # compile(), not ast.parse(): it also rejects a top-level return or a stray break.
                # Bytes, not text: Python itself handles a BOM or a coding cookie.
                cmd = [sys.executable, "-c", "import sys; compile(open(sys.argv[1],'rb').read(), sys.argv[1], 'exec')", p]
            elif f.endswith(".sh") and shutil.which("bash"):
                cmd = ["bash", "-n", p]
            elif f.endswith(".js") and shutil.which("node"):
                src = read(rel)
                if src is None:
                    continue
                if re.search(r"^export const meta\b", src, re.M):
                    # Workflow script: the harness runs its body inside an async function, so
                    # top-level `return`/`await` are legal there but not in a plain module.
                    # Check it the way it runs.
                    wrapped = re.sub(r"^export (?=const meta\b)", "", src, flags=re.M)
                    tmp = tempfile.NamedTemporaryFile("w", suffix=".cjs", delete=False, encoding="utf-8")
                    tmp.write("(async () => {\n" + wrapped + "\n})\n")
                    tmp.close()
                    tmpfiles.append(tmp.name)
                    cmd = ["node", "--check", tmp.name]
                else:
                    cmd = ["node", "--check", p]
            elif f.endswith(".json"):
                src = read(rel)
                try:
                    json.loads(src if src is not None else "null")
                except ValueError as e:
                    err(rel, f"invalid JSON: {e}")
            if cmd:
                r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
                if r.returncode:
                    lines = (r.stderr or r.stdout).strip().splitlines()
                    msg = next((l for l in lines if "Error" in l), lines[-1] if lines else "")
                    err(rel, "syntax check failed: " + msg.strip())

readme = read("README.md")
for n in re.findall(r"\b(\d+) (?:Claude Code )?skills\b", readme or ""):
    if int(n) != len(names):
        err("README.md", f"says {n} skills, pack has {len(names)}")
for name in names:
    if readme is not None and f"`{name}`" not in readme:
        err("README.md", f"skill {name!r} not listed")

tmpl = os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "skill-report.yml")
if os.path.exists(tmpl):
    m = re.search(r"options:\s*\[(.*?)\]", read(".github/ISSUE_TEMPLATE/skill-report.yml") or "")
    listed = {o.strip() for o in m.group(1).split(",")} if m else set()
    for name in names:
        if name not in listed:
            err(".github/ISSUE_TEMPLATE/skill-report.yml", f"dropdown missing {name!r}")

for t in tmpfiles:
    os.unlink(t)

if errors:
    print("\n".join(errors))
    print(f"\n{len(errors)} problem(s) in {len(names)} skills.")
    sys.exit(1)
print(f"OK: {len(names)} skills valid.")
