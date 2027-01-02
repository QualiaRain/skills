#!/usr/bin/env python3
"""Lint the skill pack. No dependencies; exits 1 on any error. Warnings are printed but do not fail.

Errors, per skills/<name>/SKILL.md:
  - frontmatter present and parseable as YAML (full parse when PyYAML is installed, as in CI;
    otherwise the common mistakes are caught: unmatched quotes, bad \\ escapes, `: ` in plain text)
  - `name` matches the folder and the Agent Skills rules (1-64 chars, a-z 0-9 and single
    hyphens, no "anthropic"/"claude"); `description` 1..1024 chars with no angle brackets;
    `compatibility` at most 500 chars
  - the frontmatter description names no skill that is missing from this pack
  - body mentions of an unshipped skill carry "(not included in this pack)"
  - relative links in every bundled .md resolve: inline links, and "[label]: target" definitions on a
    line of their own outside lists and quotes (a `#fragment` or `?query` is stripped, not skipped;
    fenced code and inline code on one line are ignored, where it is certain that they are code)
  - a `scripts/...`, `references/...` (etc.) file path the SKILL.md names exists in the skill
    (or in the pack skill named just before it)
  - the body has no bare `$` before a digit: after "/skill-name a b", Claude Code puts "a" where it says $0
  - no bundled .md shows a home folder with a person's name in it
  - the body has a "Feedback" heading (the README promises every skill ends with one; a topic such
    as "Feedback loops" is none)
  - bundled Python compiles; shell / JS scripts pass a syntax check (when the tool exists)
  - an evals/trigger-evals.json is what trigger_probe.py --eval-set reads: a list of
    {"query", "should_trigger"} with at least one case of each kind, no duplicate query, and no
    character cmd.exe re-parses (& | < > ^ % ! " or a newline; the probe refuses those through
    a Windows claude.cmd shim)
And for every script of the pack, in a skill or not:
  - a .sh file has no CRLF line endings (bash reads the CR as part of each command)
  - a .ps1 file with non-ASCII text starts with a BOM (Windows PowerShell 5.1 reads a BOM-less
    script as the ANSI code page, which garbles it)
And pack-wide: every folder under skills/ has a SKILL.md, in exactly that spelling; nothing under
skills/ is a symbolic link (a ZIP of the skill would hold what it leads to); the files that it reads
are UTF-8; every .json in a skill parses, and with PyYAML every workflow; the skill count and list in
the README and the issue-template dropdown match the folders; no query is a should-trigger case in
two skills' eval sets; and every test file is run by a workflow under .github/workflows/: a
test_*.py or *.test.js by its name in a command that runs tests (and by its folder, if another test
has that name too), a *.Tests.ps1 by name or through a Pester runner (.ps1 calling Invoke-Pester) in
its folder or one above that a workflow names by path.

Warnings, per SKILL.md:
  - a frontmatter key no surface documents (likely a typo: `allowed_tools`, `when-to-use`)
  - SKILL.md over 500 lines (Anthropic's guidance: move detail into reference files)
  - `description` + `when_to_use` over 1,536 chars (Claude Code cuts the listing there)
  - "he", "her" and the like in a bundled .md: a public skill speaks of "the owner"
And pack-wide: a .py/.sh/.ps1/.js script in a skill that no test file names.

Usage: python3 validate.py [pack-root]
"""
import difflib, json, os, posixpath, re, shutil, subprocess, sys, tempfile
from urllib.parse import unquote as unquote_url
from warnings import catch_warnings, simplefilter

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="backslashreplace")  # a Windows pipe is cp1252: show \u2192 rather than crash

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
# Frontmatter keys some surface documents: Claude Code (code.claude.com/docs/en/skills), the
# Agent Skills spec (agentskills.io/specification) and claude.ai's upload guide (`dependencies`).
KNOWN_KEYS = {
    "name", "description", "when_to_use", "argument-hint", "arguments", "disable-model-invocation",
    "user-invocable", "allowed-tools", "disallowed-tools", "model", "effort", "context", "agent",
    "background", "hooks", "paths", "shell", "metadata", "license", "compatibility", "dependencies",
}
TEXT_KEYS = ("name", "description", "when_to_use", "compatibility")  # the fields that are read as text
MAX_LINES = 500  # "Keep SKILL.md under 500 lines" (Claude Code docs and the Agent Skills spec)
LISTING_CAP = 1536  # Claude Code truncates description + when_to_use here in the skill listing
# A bundled file named in SKILL.md prose or code: `scripts/x.py`, `references/y.md`, ..., which
# "./" or "${CLAUDE_SKILL_DIR}/" before it does not change.
BUNDLED_REF = re.compile(r"(?<![\w./~$%-])(?:\./|\$\{?CLAUDE_SKILL_DIR\}?/)?((?:scripts|references|reference|assets|tools)/[\w./-]*\w"
                         r"\.(?:py|sh|ps1|psm1|js|cjs|mjs|md|json|txt))\b")

# A link's target, in <...> or without white space and with its ( ) in pairs, and a title behind it:
# in an inline link, and in a definition such as "[label]: target" ("[^label]:" is a footnote).
TARGET_TITLE = (r"""(?:<((?:\\.|[^<>\n\\])*)>|((?:\\.|\((?:\\.|[^()\s\\])*\)|[^()\s\\])+))"""
                r"""(?:\s+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\)))?""")
LINKS = (re.compile(r"\]\(\s*%s\s*\)" % TARGET_TITLE),
         re.compile(r"^ {0,3}\[(?!\^)(?:\\.|[^\[\]\\])+\]:[ \t]*%s[ \t]*$" % TARGET_TITLE, re.M))

# A public pack shows no one's home folder: what follows is a placeholder (<you>, [name], $USER) or a
# stand-in word. The places: C:\Users\; /c/Users/, //c/Users/ and /cygdrive/c/Users/ (Git Bash) or
# /mnt/c/Users/ (WSL); /home/ and /Users/. All but the first only where a path starts, so not in
# src/home/page.tsx, but in file:///home/ and -I/home/. "He" and "his" are how notes about one person got in before.
HOME_FOLDER = re.compile(r"(?:[A-Za-z]:[\\/]+(?i:users)[\\/]+|(?<![\w.~/-])(?:/mnt|/cygdrive|/)?/[A-Za-z]/(?i:users)/"
                         r"|(?:(?<![\w.~/-])|(?<=file://)|(?<=\W-[A-Za-z]))/(?:home|Users)/)"
                         r"(?!(?i:you|me|user|username|name|owner|public|default|shared|runner|linuxbrew|node|vscode|ubuntu)\b)"
                         r"[A-Za-z][\w.-]*")
ONE_PERSON = re.compile(r"\b(?:he|his|him|himself|she|her|hers|herself)\b", re.I)

errors = []
warnings = []
tmpfiles = []


def err(where, msg):
    errors.append(f"{where}: {msg}")


def warn(where, msg):
    warnings.append(f"{where}: {msg}")


def check_link(path):
    """A ZIP of the skill takes in what a link leads to, and that can be a private file outside the pack."""
    if os.path.islink(path):
        err(os.path.relpath(path, ROOT).replace(os.sep, "/"), "is a link, and a ZIP of the skill would hold what it leads to; put the file itself here")


def check_bytes(rel):
    """Line-ending and encoding traps that a syntax check on Linux does not see."""
    try:
        with open(os.path.join(ROOT, rel), "rb") as fh:
            raw = fh.read()
    except OSError:
        return  # reported by whichever check reads the file as text
    if rel.endswith(".sh") and b"\r\n" in raw:
        err(rel, "has CRLF line endings; bash reads the CR as part of each command (save as LF)")
    if rel.endswith((".ps1", ".psm1")) and not raw.isascii() \
            and not raw.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")):  # UTF-8 or UTF-16, which 5.1 reads too
        err(rel, "non-ASCII text without a UTF-8 BOM; Windows PowerShell 5.1 reads it as ANSI "
                 "(save as UTF-8 with BOM, or use ASCII only)")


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
# For reading Markdown, whose white space is the space (tabs are expanded first) and whose digits
# are 0-9. A quote marker, a list marker, and the label of a footnote, which GitHub reads as the
# start of a block that holds what is 4 columns in below it.
QUOTE = re.compile(r" {0,3}> ?")
BULLET = r"(?:[-*+]|[0-9]{1,9}[.)])"
LABEL = r"\[\^[^\]]*\]:"
# A line that may open a fenced code block, behind any such markers. The list markers that a
# line starts with, each with text behind it. Markers of any kind. And, read from its end, a line
# that ends in a rule such as "- - -", which starts no list item.
FENCE = re.compile(r"((?:[ >]|%s |%s)*)(`{3,}|~{3,})(.*)" % (BULLET, LABEL))
ITEMS = re.compile(r"(?:%s {1,4}(?! ))*" % BULLET)
MARKERS = re.compile(r"(?:(?:>|%s(?: +|$)|%s) *)*" % (BULLET, LABEL))
RULE = re.compile(r"([-*_])(?: *\1){2,}")
# A line, tabs not yet expanded, with a tab behind two quote markers and one more marker:
# markdown-it places what follows such a tab in another column than other parsers do.
SPACED = r"(?:[ \t]|%s(?=[ \t]))" % BULLET
TABBED = re.compile(r"(?:%s*>){2}[ \t]*(?:>|%s(?=[ \t]))(?:>|%s)*\t" % (SPACED, BULLET, SPACED))
TICKS = re.compile(r"\\[\\`]|(`+)")
# How an HTML block ends that starts like this. One that starts in any other way ends at a blank line.
HTML_ENDS = (("<!--", "-->"), ("<?", "?>"), ("<![cdata[", "]]>"), ("<pre", "</pre>"), ("<script", "</script>"),
             ("<style", "</style>"), ("<textarea", "</textarea>"), ("<!", ">"))
# What else can start an HTML block, one that a blank line ends: a tag with one of these names,
# and any one tag that has the line to itself. "source" is such a name for GitHub's parser,
# "search" for markdown-it. An address like <https://e.x> or <a id="x"></a> starts none.
# One tag is a name, attributes and ">", with a "/" before it or not, or "/", a name and ">".
# An attribute is white space, a name and, behind "=" if it has one, a value: in quotes, or
# without quotes, white space, "=", "<", ">" or a backtick. Where a line has white space other
# than the space, the tab, the vertical tab and the form feed, parsers and their versions differ
# on what it divides: any text up to a ">" counts.
BLOCK_TAGS = ("address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt"
              "|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main"
              "|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|source|summary|table|tbody|td|tfoot|th"
              "|thead|title|tr|track|ul")
ATTRIBUTE = r"""[ \t\v\f]+[a-z_:][a-z0-9_.:-]*(?:[ \t\v\f]*=[ \t\v\f]*(?:[^ \t\v\f"'=<>`]+|'[^']*'|"[^"]*"))?"""
ONE_TAG = (r"""(?:[a-z][a-z0-9-]*(?:%s)*[ \t\v\f]*/?|/[a-z][a-z0-9-]*[ \t\v\f]*)>[ \t\v\f]*$"""
           r"""|(?=.*(?:[^\S \t\v\f]|\ufeff))/?[a-z][a-z0-9-]*(?=[\s\ufeff/>])(?:[^<>"']|"[^"]*"|'[^']*')*>[\s\ufeff]*$""" % ATTRIBUTE)
HTML_START = re.compile(r"<(?:/?((?:%s)(?=\s|/?>|$))|%s)" % (BLOCK_TAGS, ONE_TAG))
# What starts an HTML block for every parser, where one can start: the letters of a tag name are
# ASCII, so a Kelvin sign is no "k". And the end tags of the four raw-text tags: any of them
# ends a block that starts with any of those tags.
HTML_SURE = re.compile(r"<!--|<\?|<(?:pre|script|style|textarea)(?=[ >]|$)|</?(?:%s)(?=[ >]|/>|$)"
                       % BLOCK_TAGS.replace("|search", "").replace("|source", ""), re.I | re.A)
RAW_TEXT = ("</pre>", "</script>", "</style>", "</textarea>")
# Where a paragraph may hold raw text, in which a backtick is not one. HTML: a comment, an
# instruction, CDATA (in any case) or, from any "<" with text straight behind it, a tag, in which
# a quoted value may hold a ">". A link's target and title, from any "](". A link's label, from
# any "][", and a footnote's, from any "[^". And a web address, which GitHub's parser (cmark-gfm)
# reads up to the next space or "<". Each is read at most some 1,000 characters on, which keeps
# a long run of "x<y", "<!--" or "://" fast. Where the end is further on than that, or what is
# there is not well formed, all that follows counts as raw text. Only a label is none then:
# GitHub's parser takes one of at most 1,000 characters.
HTML = (r"""<!--(?:.{0,1000}?-->|.*)|<\?(?:.{0,1000}?\?>|.*)|<!\[CDATA\[(?:.{0,1000}?\]\]>|.*)"""
        r"""|<(?=\S)(?:(?:"[^"]*"|'[^']*'|[^>"']){0,300}>|.*)""")
TARGET = (r"""\]\(\s{0,1000}(?:<(?:\\.|[^<>\n\\]){0,1000}>|(?=\S{0,1000}(?!\S))"""
          r"""(?:\\\S|\\(?!\S)|\((?:\\\S|\\(?!\S)|[^()\s\\])*\)|[^()\s\\])*)\s{0,1000}(?:(?<=\s)"""
          r"""(?:"(?:\\.|[^"\\]){0,1000}"|'(?:\\.|[^'\\]){0,1000}'|\((?:\\.|[^)\\]){0,1000}\))\s{0,1000})?\)|\]\(.*""")
RAW = re.compile(r"(?=(%s|%s|\]\[(?:\\.|[^\[\]\\]){0,1000}\]|\[\^[^\]\n]{0,1000}\]"
                 r"|(?:://|www\.)(?:[^ \n<]{0,1000}(?![^ \n<])|.*)))" % (HTML, TARGET), re.S | re.I)


def read_loose(rel):
    """A file's text for a name search only: never reports an error. Honours a BOM (UTF-32 is
    tried before UTF-16, whose BOM it starts with) and otherwise decodes UTF-8 with replacement,
    which keeps ASCII names intact in any ASCII-compatible encoding (a cp1252 coding cookie, say)."""
    try:
        with open(os.path.join(ROOT, rel), "rb") as fh:
            data = fh.read()
    except OSError:
        return ""
    for bom, enc in ((b"\xff\xfe\x00\x00", "utf-32-le"), (b"\x00\x00\xfe\xff", "utf-32-be"),
                     (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"), (b"\xef\xbb\xbf", "utf-8")):
        if data.startswith(bom):
            return data[len(bom):].decode(enc, "replace")
    return data.decode("utf-8", "replace")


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


CUT_SHORT = "description: plain value contains ' #', where YAML starts a comment and drops the rest; quote it or use >-"


def parse_frontmatter(fm_text):
    """Return (fields, problem): the text fields (name, description, when_to_use, compatibility;
    None where only PyYAML could work the text out) plus "keys", every top-level key; and why a
    YAML loader would reject the frontmatter, or None."""
    if yaml is not None:
        try:
            loader = yaml.SafeLoader(fm_text)
            top = loader.get_single_node()
            data = loader.construct_document(top) if top else None
        except Exception as e:  # not only YAMLError: an impossible date, a \U escape that is no character, a lone "!!int"
            return {}, " ".join(str(e).split())
        if not isinstance(data, dict):
            return {}, "frontmatter is not a key: value mapping"
        for key, val in top.value:
            # Behind a value without quotes, the rest of the line can only be a comment. An alias stands for
            # text above the key, where a comment is meant as one.
            if key.value == "description" and isinstance(val, yaml.ScalarNode) and val.style is None and val.value \
                    and val.start_mark.index > key.start_mark.index and re.match(" +#", fm_text[val.end_mark.index:]):
                return {}, CUT_SHORT
        fields = {"keys": [str(k) for k in data]}
        for key in TEXT_KEYS:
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
        elif entries and (not line.lstrip().startswith("#") or entries[-1][2] == "block" and line[0] in " \t"
                          or entries[-1][1][:1] in ('"', "'") and not QUOTED.fullmatch(entries[-1][1])):
            val = entries[-1][1]
            if line[:1] not in (" ", "\t", "") and not (val[:1] and val[0] in "\"'[{") \
                    and not (entries[-1][2] == "below" and re.match(r"-(?:\s|$)", line)):
                return {"keys": []}, f"line {n + 1} of it is no key and is not indented"
            if entries[-1][2] != "block" and val[:1] == '"' and (len(val) - len(val.rstrip("\\"))) % 2:
                val = val[:-1] + line.strip()  # a \ at the end of the line joins it to the next
            elif line.strip():
                val = (val + " " + line.strip()).lstrip()
            entries[-1][1] = val
        else:
            continue
        if entries[-1][2] != "block" and entries[-1][1][:1] == '"':
            entries[-1][1] += escaped_end(line)  # between double quotes, an escaped space ends no line
    fields, anchors = {"keys": [e[0] for e in entries]}, {}
    for key, val, kind, properties, n in entries:
        anchor = properties.group(1) or properties.group(2)
        # A quoted value may also start on the line after the key.
        if val[:1] in ('"', "'") and (kind == "inline" or kind == "below" and key in TEXT_KEYS):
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
        elif kind == "inline" and key in TEXT_KEYS and re.match(r"[\[\]{}&*!|>%@`,]|[-?:](?: |$)", val):
            return fields, f"{key}: starts with {val[0]}, which YAML reads as syntax; quote it or use >-"
        elif val and (kind == "inline" or kind == "below" and key in TEXT_KEYS) and val[0] not in "[{&*!|>":
            if key == "description" and " #" in val:
                return fields, CUT_SHORT
            val = val.split(" #", 1)[0].rstrip()
            if re.search(r":(?:[ \t]|$)", val):  # a no-break space is no space to YAML
                return fields, f"{key}: plain value contains ': '; quote it or use >-"
        elif kind != "block" and val[:1] in ("[", "{"):
            val = [] if val[0] == "[" else {}
        elif kind == "below" and key not in TEXT_KEYS:
            val = None  # text, a list or a mapping: it is not read here
        if isinstance(val, (list, dict)) and key in TEXT_KEYS:
            return fields, f"{key}: YAML reads this as a {type(val).__name__}, not text; quote it or use >-"
        if anchor in anchors:
            return fields, f"{key}: anchor &{anchor} is used twice"
        if anchor:
            anchors[anchor] = val
        if key != "keys":
            fields[key] = val.strip() if isinstance(val, str) else val
    return fields, None


def unquote(line, limit=-1):
    """Take the quote markers (up to `limit` of them) off the front of a line: the column of each, and the rest."""
    cols, at = [], 0
    while len(cols) != limit:
        m = QUOTE.match(line, at)
        if not m:
            break
        cols.append(line.index(">", at))
        at = m.end()
    return tuple(cols), line[at:]


def innermost(line):
    """Return a line's text in lower case, without the quote, list and footnote markers in front of it."""
    text = line.strip(" ")
    return text[MARKERS.match(text).end():].lower()


def ruler(line):
    """Say whether a line may be the ruler of a table, which makes the line above it the header
    row. It may stand behind quote markers, and GitHub's parser allows two more kinds of space."""
    return "-" in line and not line.strip("-|: >\x0b\x0c")


def same_columns(row, below):
    """Say whether markdown-it can read two lines that stand in no quote and no list item as the
    header row and the ruler of a table, as it does before it looks for a heading in the first.
    The ruler is at most 3 columns in and does not start like a list item. Its cells are dashes,
    with a colon at either end if any, and only the first and the last may be empty. And it has
    as many cells as the row, in which a pipe straight behind a backslash divides nothing. If
    the row starts or ends with white space other than spaces, that is unknown: not every
    version takes off the same."""
    mark, text = below.lstrip(" "), row.strip(" ")
    cells = [cell.strip(" ") for cell in mark.split("|")]
    if (len(below) - len(mark) > 3 or re.match("-(?: |$)", mark) or "" in cells[1:-1]
            or not all(re.fullmatch(":?-+:?", cell) for cell in cells if cell)):
        return False
    head = re.split(r"(?<!\\)\|", text)
    return (text != text.strip().strip("\ufeff")
            or len(head) - (head[0] == "") - (len(head) > 1 and head[-1] == "") == len([cell for cell in cells if cell]) > 0)


def html_over(entry, line, strict):
    """Say whether a line ends the HTML block that it may be in. With `strict`, a block that
    starts with a raw-text tag ends at the end tag of any of them, as it does for every parser."""
    close, depth = entry[:2]
    if not close:
        return not unquote(line, depth)[1].strip(" ")
    low = innermost(line) if close == ">" else line.lower()
    return close in low or strict and close in RAW_TEXT and any(end in low for end in RAW_TEXT)


def fenced_block(lines, i, quotes, width, fence, in_item):
    """Find the end of the fenced code block that line i opens, in the quotes whose markers are in
    the columns `quotes`. Its fence is `width` columns in behind them, straight behind a list
    marker or not. Returns (True, n) if line n closes the block, (False, n) if nothing does and
    line n is the first one outside it, and None if this reader can't tell."""
    for n in range(i + 1, len(lines)):
        cols, text = unquote(lines[n], len(quotes))
        if cols != quotes:  # the markers are fewer, or in other columns
            if len(cols) == len(quotes) or text.lstrip(" ").startswith(">"):
                return None  # this quote or another one; or what markdown-it takes for more of this one
            return False, n  # the quote has ended, and the block with it
        indent, text = len(text) - len(text.lstrip(" ")), text.strip(" ")
        if not text:
            continue
        closes = text.startswith(fence) and not text.strip(fence[0])
        if in_item:  # the item's text starts where the fence does, so less indentation ends it
            if indent < width:
                return False, n
            if closes and indent <= width + 3:
                return True, n
        elif width < 2:  # not in a list item, whose text starts at column 2 or later
            if closes and indent <= 3:
                return True, n
        else:  # in a list item or just indented: only the fence's own column is certainly inside
            if indent < width or (closes and width < indent <= width + 3):
                return None
            if closes and indent == width:
                return True, n
    return False, len(lines)


def spans(text):
    """Find the code spans in one paragraph, pairing backticks the way CommonMark does, up to the
    first ones without a partner: GitHub's parser (cmark-gfm) does not pair all of those after
    them. Nor does it pair more than 80 in a row."""
    found, at = [], 0
    while True:
        m = TICKS.search(text, at)
        if not m:
            return found
        at = m.end()
        if m.group(1):  # backticks open a span if a later run of them is exactly as long
            runs = re.compile("`+").finditer(text, at)
            at = next((c.end() for c in runs if len(c.group()) == len(m.group(1)) <= 80), 0)
            if not at:
                return found
            found.append((m.start(), at))


def without_spans(lines):
    """Blank out the inline code in lines that have no blank line between them.

    Which backticks pair up depends on things that are not always clear from here: where one
    paragraph ends and the next begins, and whether a backtick sits in raw text, where it does
    not count. So they are paired in several ways: as the text stands; with each line (and each
    cell of what may be a table) on its own; and without the backticks that may be in raw text,
    which starts outside the code spans of the first reading. Raw text can run over a line break,
    past the quote markers that the next line starts with, or end at one of them if it is none:
    so it is looked for with those markers and without. If all readings give the same code
    spans, so does every reading in between, and they are dropped. If not, nothing is: inline
    code that runs over a line break is checked like other text."""
    text, cuts, at, table = "\n".join(lines), [], 0, False
    rulers = [ruler(line) for line in lines]
    for n, line in enumerate(lines):
        if table or rulers[n] or rulers[n + 1:n + 2] == [True]:
            cuts += [at + cell.start() for cell in re.finditer(r"(?<!\\)\|", line)]
        table, at = table or rulers[n], at + len(line) + 1
        cuts.append(at - 1)
    whole, parts, start, code = spans(text), [], 0, [False] * len(text)
    for cut in cuts:
        parts += [(start + a, start + b) for a, b in spans(text[start:cut])]
        start = cut + 1
    for a, b in whole:
        code[a:b] = [True] * (b - a)
    bare = "\n".join(" " * (len(line) - len(line.lstrip(" >"))) + line.lstrip(" >") for line in lines)
    for marked in {text, bare}:
        raw = list(text)
        for found in RAW.finditer(marked):
            if not code[found.start(1)]:
                raw[found.start(1):found.end(1)] = text[found.start(1):found.end(1)].replace("`", " ")
                if found.end(1) == len(text):
                    break  # all that follows is raw text now
        if not whole == parts == spans("".join(raw)):
            return text
    pieces, at = [], 0
    for a, b in whole + [(len(text), 0)]:
        pieces.append(text[at:a])
        at = b
    return " ".join(pieces)


def without_blocks(md, strict=False):
    """Drop the fenced code blocks from a Markdown text, and return the lines that are left.

    Only what is certainly code is dropped: a link that is checked by mistake shows up as an error,
    and one that is skipped by mistake does not. After a fence that may or may not open a block,
    parsers can disagree on every later one, so from there on all is kept.

    With `strict`, the doubt goes the other way, for a caller that must not take code for text:
    what may be code, raw HTML or the header row of a table is dropped as well. Each line of `md`
    then gives one line, empty if it is dropped, up to the first one from which nothing is sure."""
    # html: for each HTML block that the lines may be in, what ends it ("" for a blank line),
    # how deep in quotes it started and, if a list item holds it, a column that is not to the
    # right of where the item's text starts. A parser that does not skip a byte order mark reads
    # the first lines as a paragraph, whatever they look like: as unknown as HTML.
    # quotes: the columns of the last line's quote markers. Behind other markers nothing is known.
    # sure: where the text starts of the list items that are certainly still open.
    # maybe: for the quote markers of a line, where the text starts of each list item under them
    # that may still be open: a fence there or up to 3 columns on would open a block. And 1 for
    # what may hold a fence in any column. count: how many of them start in each column.
    # anchored: the line follows a blank line or a dropped block, so it carries on no paragraph.
    # solid: with `strict`, what ends the HTML block that every parser has the line in: text that
    # the line holds, or a blank line if there is none. No line in it starts a block of its own.
    # above: with `strict`, what the line before is for every parser, if that is known: 1 for
    # text of a paragraph in no quote and no list item, or the header row of a table there if
    # a ruler follows it, and 2 for a heading there.
    bom = md.startswith("\ufeff")
    lines = md[bom:].split("\n")
    # From the first line on which parsers place a tab differently, all is checked.
    cut = next((n for n, line in enumerate(lines) if "\t" in line and TABBED.match(line)), len(lines))
    lines, rest = [line.expandtabs(4) for line in lines[:cut]], [line.expandtabs(4) for line in lines[cut:]]
    html = {("", 0, 0)} if bom else set()
    kept, i, quotes, sure, maybe, count, anchored, blanks, solid, above = [], 0, (), [], {}, {}, True, 0, None, 0
    while i < len(lines):
        was, above = above, 0
        if solid is not None:
            if any(end in lines[i].lower() for end in solid) if solid else not lines[i].strip(" "):
                solid = None
            html = {entry for entry in html if not html_over(entry, lines[i], strict)}
            kept.append("")
            i, anchored = i + 1, True
            continue
        cols, text = unquote(lines[i])
        body, col, inner = text.strip(" "), len(text) - len(text.lstrip(" ")), innermost(lines[i])
        blanks = 0 if body else blanks + 1
        # GitHub's parser ends a list item at the second blank line if all it holds is link definitions.
        if cols != quotes or blanks > 1:
            quotes, sure = cols, []
        left = bool(sure) and col < sure[-1]  # the line leaves a list item
        # With `strict`, an HTML block is known to end with its quote, and with its list item.
        if strict and body:
            html = {(close, depth, edge) for close, depth, edge in html if len(cols) > depth
                    or (col >= edge if len(cols) == depth else text.lstrip(" ").startswith(">"))}
        open_here = maybe.setdefault(cols, set())
        if body:  # a line further left ends a list item, unless it carries on a paragraph in it
            sure = [start for start in sure if start <= col]
            if anchored:
                for start in [start for start in open_here if start > col]:
                    open_here.remove(start)
                    count[start] -= 1
        rule = RULE.match(body[::-1])
        own = ITEMS.match(body, 0, len(body) - (rule.end() if rule else 0)).group()
        starts = [col + marker.end() for marker in re.finditer(BULLET + " +", own)]
        bare = re.match(BULLET + "(?= |$)", body[len(own):])  # an empty item, or one that starts with indented code
        # Behind a quote marker that is not at the front of the line, or a footnote's label,
        # nothing is known: what they start may hold a fence in any column.
        odd = re.search(r"[>\[]", MARKERS.match(body).group())
        new = starts + ([col + len(own) + bare.end() + 1] if bare else [])
        # markdown-it reads no more of a text once 10 lists are open, each in the one before: at
        # most the ones that this line starts and the ones that may be open and hold the line.
        if strict and not cols and new and len(new) + sum(start <= col for start in open_here) > 9:
            break
        for start in new + ([1] if odd else []):
            if start not in open_here:
                open_here.add(start)
                count[start] = count.get(start, 0) + 1
        # The markers certainly start list items if the line follows a blank line: if it starts
        # none there, it is indented code, with all that its items would hold. Or if it is where
        # a block can start and does not carry on a paragraph, which "2." would unless the line
        # leaves a list item. Not if the line may be in HTML, or is what markdown-it reads as
        # the header row of a table, or has more than 99 markers: GitHub's parser starts no list
        # item behind that many.
        table = "|" in body and ruler("\n".join(lines[i + 1:i + 2]))
        held = col < 4 or any(col <= start + 3 for start in sure)
        if html or table or len(cols) + len(starts) > 99 or not (
                anchored or held and (left or not own[:1].isdigit() or own.startswith(("1.", "1)")))):
            starts = []
        # No fence: one with a backtick behind it; one that is 5 or more columns behind a list
        # marker, which is indented code; and one that is 4 or more columns in and follows no
        # blank line, if no list item or footnote that may be open can hold it. That far in, a
        # fence opens a block only in one of those. After a blank line it is indented code: code
        # all the same, but with `strict` no fence, so that a line further left ends it.
        fence = FENCE.fullmatch(text)
        if fence and (fence.group(2)[0] == "`" and "`" in fence.group(3)
                      or not odd and not body[len(own):].startswith(fence.group(2))
                      or not (odd or held or anchored and not strict or count.get(1)
                              or any(count.get(col - n) for n in range(4)))):
            fence = None
        if fence:
            # Certainly a block: a fence straight behind the markers of list items that certainly
            # start here; one that is at most 3 columns in; and one further in that a list item
            # certainly holds or that follows a blank line, where it is indented code if none does.
            end = None
            if not (html or table or odd) and (starts if own else held or anchored):
                width, inside = len(fence.group(1)), bool(own)
                # With `strict`, more is known of where the block ends: at a fence if no list
                # item that may be open holds it, and with its list item at the latest if the
                # innermost one that may hold it is certainly open.
                holders = [start for start in open_here if start <= col]
                if strict and not own and not holders and col < 4:
                    width = 0
                elif strict and not own and holders and max(holders) in sure and 1 not in open_here and col <= max(holders) + 3:
                    width, inside = max(holders), True
                end = fenced_block(lines, i, cols, width, fence.group(2), inside)
            if not end:
                kept += [] if strict else lines[i:]
                break
            sure += starts
            if end[0]:
                kept += [""] * (end[1] + 1 - i if strict else 1)
                i, anchored = end[1] + 1, True
            else:  # a block that nothing closes is checked too
                kept += [""] * (end[1] - i) if strict else lines[i:end[1]]
                i, anchored = end[1], False
            continue
        lasting, carries = None, False
        if inner.startswith("<"):
            # A tag name ends where the name does: at the end of the line, a ">" or white space,
            # of which markdown-it knows more kinds than the space.
            ends = [close for opening, close in HTML_ENDS if inner.startswith(opening)
                    and (not opening[1:].isalpha() or inner[len(opening):len(opening) + 1].strip() in ("", ">"))]
            tag = HTML_START.match(inner)
            # With `strict`, the line must be one that can start an HTML block at all: "<!" takes
            # a letter. And one tag that is no more than that starts none under the text of a
            # paragraph, which it carries on, if no marker stands before it. Behind list markers,
            # in a list item that is certainly open and 4 or more columns in, a block is in a
            # list item if it is one.
            carries = was == 1 and tag and not tag.group(1) and not ends and lines[i].lstrip(" ").startswith("<")
            if not carries and (not strict or tag or ends and (ends != [">"] or inner[2:3].isalpha())):
                edge = col + len(own) if own and body[len(own):].startswith("<") else 2 * (col > 3 or bool(sure))
                # At the top, where the lines are in no other HTML block and no list item, every
                # parser starts a block at a tag it knows, and ends it at nothing but its end.
                if (strict and not html and not cols and col < 4 and not table and HTML_SURE.match(body)
                        and not any(start <= col for start in open_here)):
                    first = (ends + [""])[0]
                    lasting = RAW_TEXT if first in RAW_TEXT else (first,) if first else ()
                html.add(((ends + [""])[0], len(cols), edge))
        # With `strict`: the line may be in an HTML block, or be the header row of a table.
        raw = strict and (html or table and same_columns(lines[i], lines[i + 1]))
        # A ">" that ends an HTML block is not one of the line's quote markers. A byte order
        # mark that a parser does not skip is text on the first line, which so ends nothing.
        if i or not bom:
            html = {entry for entry in html if not html_over(entry, lines[i], strict)}
        if lasting is not None and html:
            solid = lasting
        kept.append("" if raw else lines[i])
        sure += starts
        # Text of a paragraph at the top starts in the first column, with a letter, where no
        # paragraph can be carried on: after a blank line, a dropped block or a heading. Each
        # line under it that starts with a letter is more of it, and so is a tag as above. A
        # ruler under such a line can make it the header row of a table, but it starts with no
        # letter, so no tag that counts stands under that row.
        if strict and not raw and not cols:
            if carries or body[:1].isalpha() and (was == 1 or not col and (anchored or was == 2)):
                above = 1
            elif not col and re.match("#{1,6}(?: |$)", body):
                above = 2
        i, anchored = i + 1, not body
    return kept if strict else kept + rest


def without_code(md):
    """Drop fenced blocks and inline code, where `[int]($x)` or a sample link is not a link."""
    out, group = [], []
    for line in without_blocks(md) + [""]:
        if unquote(line)[1].strip(" "):
            group.append(line)
        else:  # a blank line always ends a paragraph
            out += [without_spans(group), line] if group else [line]
            group = []
    return "\n".join(out)


# skill-execution-hardening's scripts/trigger_probe.py refuses to run when claude resolves to a
# Windows batch shim (claude.cmd from npm) and a query holds a character cmd.exe re-parses.
CMD_META = re.compile(r'[&|<>^%!"\r\n]')
eval_claims = {}  # normalized should-trigger query -> [(eval file, case number), ...]
TEST_LIKE = {"conftest.py"}


def check_trigger_evals(rel, data):
    """A trigger-eval set: a JSON list of {"query": text, "should_trigger": bool}, both kinds."""
    if not isinstance(data, list) or not data:
        err(rel, 'trigger evals must be a non-empty JSON list of {"query", "should_trigger"} objects')
        return
    seen, seen_claim = set(), set()
    for i, case in enumerate(data, 1):
        if not isinstance(case, dict):
            err(rel, f"case {i} is not an object")
            continue
        q, st = case.get("query"), case.get("should_trigger")
        if not isinstance(st, bool):
            err(rel, f"case {i}: 'should_trigger' must be true or false")
        if not isinstance(q, str) or not q.strip():
            err(rel, f"case {i}: 'query' must be non-empty text")
            continue
        m = CMD_META.search(q)
        if m:
            err(rel, f"case {i}: query contains {m.group()!r}, which trigger_probe.py refuses "
                     "through a Windows claude.cmd shim; rephrase it")
        key = " ".join(q.lower().split())
        if key in seen:
            err(rel, f"case {i}: duplicate query")
        seen.add(key)
        if st is True and key not in seen_claim:
            seen_claim.add(key)
            eval_claims.setdefault(key, []).append((rel, i))
    kinds = [c.get("should_trigger") for c in data if isinstance(c, dict)]
    for want, label in ((True, "should-trigger"), (False, "should-not-trigger")):
        if want not in kinds:
            err(rel, f"no {label} case; a trigger-eval set needs both")


def find_bash():
    """A bash that runs scripts. On Windows the one on PATH is mostly the WSL launcher, which fails
    where no Linux is installed; Git brings a real one and keeps it off PATH."""
    bash = shutil.which("bash")
    if os.name == "nt" and (not bash or re.search(r"system32|windowsapps", bash, re.I)):
        git = shutil.which("git")
        bash = os.path.join(os.path.dirname(os.path.dirname(git)), "bin", "bash.exe") if git else None
        return bash if bash and os.path.isfile(bash) else None
    return bash


BASH = find_bash()
names = []
for d in sorted(os.listdir(SKILLS)):
    check_link(os.path.join(SKILLS, d))
    if os.path.isdir(os.path.join(SKILLS, d)):
        if "SKILL.md" in os.listdir(os.path.join(SKILLS, d)):  # isfile() would take skill.md on Windows and macOS
            names.append(d)
        else:
            err(f"skills/{d}", "has no SKILL.md (in exactly this spelling), but the installers would ship the folder")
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
    if len(fm.get("compatibility") or "") > 500:
        err(where, f"compatibility is {len(fm['compatibility'])} chars (max 500)")
    for key in fm.get("keys", []):
        if key not in KNOWN_KEYS:
            close = difflib.get_close_matches(key.lower().replace("_", "-"),
                                              [k.replace("_", "-") for k in KNOWN_KEYS], 1, 0.75)
            hint = f"; did you mean {close[0].replace('when-to-use', 'when_to_use')!r}?" if close else ""
            warn(where, f"unknown frontmatter key {key!r}{hint}")
    listing = len(desc) + len(fm.get("when_to_use") or "")
    if listing > LISTING_CAP:
        warn(where, f"description + when_to_use is {listing} chars; Claude Code's listing cuts it at {LISTING_CAP}")
    nlines = text.count("\n") + (not text.endswith("\n"))
    if nlines > MAX_LINES:
        warn(where, f"{nlines} lines; keep SKILL.md under {MAX_LINES} and move detail into reference files")
    # The heading must be one for every Markdown reader: a sample of it in what may be code is none.
    offset = text[: len(text) - len(body)].count("\n")
    feedback = re.compile(r"#{1,6}[ \t]+Feedback\b(?!-|[ \t]+\w)", re.I)  # not "Feedback loops in hook design"
    sure = without_blocks(body, strict=True)
    if not any(feedback.match(line) for line in sure):
        looks = [offset + n for n, line in enumerate(body.split("\n"), 1) if feedback.match(line)]
        if looks:  # lines that look like the heading: the last one is named first, it is where a skill has it
            also = f" (and line{'s' * (len(looks) > 2)} {', '.join(map(str, looks[:-1]))})" if looks[:-1] else ""
            lost = ""
            if offset + len(sure) < looks[-1]:
                lost = (f" (from line {offset + len(sure) + 1} on the linter cannot tell: look there for a code fence "
                        "that it cannot place, a tab behind quote markers, or lists 10 deep)")
            err(f"{where}:{looks[-1]}", f'no "Feedback" heading that every Markdown reader shows: this line{also} may be '
                f"read as code, raw HTML or part of a table{lost}")
        else:
            err(where, 'no "Feedback" heading (the README says every skill ends with one)')
    for m in unshipped_re.finditer(desc):
        err(where, f"description names unshipped skill {m.group(1)!r}")
    for m in unshipped_ref_re.finditer(body):
        # The marker must follow within a few words ("`x` skill (not included ...)").
        tail = " ".join(body[m.end():m.end() + len(MARKER) + 20].split())
        if MARKER not in tail:
            line = offset + 1 + body.count("\n", 0, m.start())
            err(f"{where}:{line}", f"{m.group(1)!r} lacks {MARKER!r}")
    for m in BUNDLED_REF.finditer(body):
        ref = m.group(1)
        if os.path.exists(os.path.join(folder, ref)):
            continue
        # "`other-skill`'s `scripts/x.py`" points into another skill of the pack
        before = body[max(0, m.start() - 80):m.start()]
        if any(re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", before) and os.path.exists(os.path.join(SKILLS, n, ref)) for n in names):
            continue
        line = offset + 1 + body.count("\n", 0, m.start())
        err(f"{where}:{line}", f"names {ref!r}, which is not in the skill")
    for i, row in enumerate(body.split("\n"), offset + 1):
        found = re.findall(r"(?<!(?<!\\)\\)\$\d", row)
        if found:
            err(f"{where}:{i}", " ".join(found) + ": replaced by the words typed after /skill-name, if there are any; write 8 USD, "
                "${1} in shell code, $(1) in awk, or a backslash before the $")

    for dirpath, dirs, files in os.walk(folder):
        for f in dirs + files:
            check_link(os.path.join(dirpath, f))
        for f in files:
            p = os.path.join(dirpath, f)
            rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
            cmd = None
            check_bytes(rel)
            if f.endswith(".md"):
                src = text if f == "SKILL.md" else read(rel) or ""
                for m in HOME_FOLDER.finditer(src):
                    n = src.count("\n", 0, m.start()) + 1
                    err(f"{rel}:{n}", f"home folder of a person ({m.group()}); write <you> for the name")
                for m in ONE_PERSON.finditer(src):
                    n = src.count("\n", 0, m.start()) + 1
                    warn(f"{rel}:{n}", f"{m.group()!r} reads like notes about one person; write \"the owner\" or \"they\"")
                # frontmatter holds no links
                md = without_code(body if f == "SKILL.md" else src)
                for m in (m for link in LINKS for m in link.finditer(md)):
                    target = m.group(1) or m.group(2) or ""
                    path = re.split(r"[?#]", target, maxsplit=1)[0]
                    if not path or re.match(r"[a-z][a-z0-9+.-]+:", path, re.I):
                        continue  # fragment-only link or URL ("C:" is a drive, not a scheme)
                    path = unquote_url(re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", path))
                    if not os.path.exists(os.path.join(dirpath, path)):
                        err(rel, f"broken relative link {target!r}")
            elif f.endswith(".py"):
                # compile(), not ast.parse(): it also rejects a top-level return or a stray break.
                # Bytes, not text: Python itself handles a BOM or a coding cookie.
                try:
                    with open(p, "rb") as fh, catch_warnings():
                        simplefilter("ignore")  # a stray "\d" is a SyntaxWarning, not an error
                        compile(fh.read(), p, "exec")
                except Exception as e:  # SyntaxError; ValueError for a null byte; OSError
                    err(rel, f"syntax check failed: {type(e).__name__}: {getattr(e, 'msg', None) or e}")
            elif f.endswith(".sh") and BASH:
                cmd = [BASH, "-n", p]
            elif f.endswith(".js") and shutil.which("node"):
                src = read(rel)
                if src is None:
                    continue
                if re.search(r"^export const meta\b", src, re.M):
                    # Workflow script: the harness runs its body inside an async function, so
                    # top-level `return`/`await` are legal there but not in a plain module.
                    # Check it the way it runs.
                    suffix = ".cjs"
                    src = "(async () => {\n" + re.sub(r"^export (?=const meta\b)", "", src, flags=re.M) + "\n})\n"
                else:  # Node 20 and 22 pass a broken ES module unless its name says what it is
                    suffix = ".mjs" if re.search(r"^(?:export|import)\b(?!\s*[(.])", src, re.M) else ".cjs"
                with tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False, encoding="utf-8") as tmp:
                    tmp.write(src)
                tmpfiles.append(tmp.name)
                cmd = ["node", "--check", tmp.name]
            elif f.endswith(".json"):
                src = read(rel)
                try:
                    data = json.loads(src if src is not None else "null")
                except ValueError as e:
                    err(rel, f"invalid JSON: {e}")
                else:
                    if src is not None and rel.endswith("/evals/trigger-evals.json"):
                        check_trigger_evals(rel, data)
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
m = re.search(r"^## The \d+ skills\n(.*?)(?=^## |\Z)", readme or "", re.M | re.S)
listed = re.findall(r"^- `([a-z0-9-]+)`", m.group(1), re.M) if m else re.findall(r"`([^`\n]+)`", readme or "")
for name in names:
    if readme is not None and name not in listed:
        err("README.md", f"skill {name!r} not listed")
for name in listed if m else []:
    if name not in names:
        err("README.md", f"lists {name!r}, which is no skill of this pack")

tmpl = os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "skill-report.yml")
if os.path.exists(tmpl):
    m = re.search(r"options:\s*\[(.*?)\]", read(".github/ISSUE_TEMPLATE/skill-report.yml") or "")
    listed = {o.strip() for o in m.group(1).split(",")} if m else set()
    for name in names:
        if name not in listed:
            err(".github/ISSUE_TEMPLATE/skill-report.yml", f"dropdown missing {name!r}")
    for o in sorted(listed):
        if NAME_RE.match(o) and o not in names + ["other"]:
            err(".github/ISSUE_TEMPLATE/skill-report.yml", f"dropdown lists {o!r}, which is no skill of this pack")

# The pack's own files: third-party ones in hidden, build and virtualenv folders are not.
pack_files = []
for dirpath, dirs, files in os.walk(ROOT):
    dirs[:] = [d for d in dirs if not d.startswith(".")
               and d not in ("dist", "build", "__pycache__", "node_modules", "venv", "env", "site-packages")
               and not os.path.isfile(os.path.join(dirpath, d, "pyvenv.cfg"))]
    for f in sorted(files):
        pack_files.append((dirpath, f, os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/")))
for _, f, rel in pack_files:
    if not rel.startswith("skills/"):  # those are checked above
        check_bytes(rel)

# One query that two skills both claim should trigger them: the listing cannot route it to both,
# so at least one of the two eval sets is wrong, or the two descriptions overlap.
for key, owners in sorted(eval_claims.items()):
    owners = sorted(owners)
    if len(owners) > 1:
        err(owners[1][0], f"case {owners[1][1]}: {owners[0][0].split('/')[1]} also says this query "
                          "should trigger it; one query cannot route to two skills")

# A test file nobody runs protects nothing. Some step of a workflow under .github/workflows/ must run
# every test_*.py (Python unittest) and every *.test.js (node --test): a command names it and a program that
# runs tests, or a variable where the program stands, also behind sudo, timeout 60, A=1 and the like. From a
# wrong folder that command fails, so CI shows it. But where two skills have a test file of the same name, the
# path must lead to this one from a folder the step was in. If that command or folder has a variable or a
# wildcard, or xargs completes the command, the name anywhere in the step is enough.
# A *.Tests.ps1 (Pester) counts as run when a step names it, or names a .ps1 runner in its folder or a
# folder above it (Pester finds tests under the path it is given, subfolders included).
RUNS_TESTS = re.compile(r"(?<![\w-])(?:(?:python|pypy)[\w.-]*|(?<!\.)(?:py|pytest|unittest|node|(?:uv|coverage)\s+run))(?![\w/-])"
                        r"|(?:^|[(&{|!]|\b(?:do|then|else|if|elif|while|until|run:))\s*"
                        r"(?:(?:sudo|env|time|timeout|nice|nohup|exec|eval|call|bash|sh|xvfb-run|-\S+|\d[\w.]*|\w+=\S*)\s+)*"
                        r"[\"']?[$%](?![\w:]+\s*\+?=)", re.I)
ENTERS = re.compile(r"(?<![\w./-])(?:cd|chdir|sl|pushd|(?:Set|Push)-Location)(?:\s+(?:-[\w-]*|/d(?=\s)))*\s+[\"']?([^\s\"'),}]+)", re.I)
# Or, in group 1, what may hold a # or a quote and starts no comment: a quoted string, or a character behind a \.
SHELL_COMMENT = re.compile(r"""(?m)(\\.|"(?:\\.|[^"\\\n])*"|'[^'\n]*')|(?:^|(?<=[ \t]))#.*$""")


def shell(text):
    """Commands without their comments and with / in paths. A \\, ` or ^ at the end of a line joins it to the next."""
    return re.sub(r"[\\`^]\n", " ", SHELL_COMMENT.sub(lambda m: m.group(1) or "", text)).replace("\\", "/")


def at(node, *keys):
    """What YAML has at node[key][key]..., or None where a level is missing or is no mapping."""
    for key in keys:
        node = node.get(key) if isinstance(node, dict) else None
    return node


wf_dir = os.path.join(ROOT, ".github", "workflows")
if os.path.isdir(wf_dir):
    steps = []  # (the folders it may start in, its commands, what its variables may hold)
    for f in sorted(os.listdir(wf_dir)):
        if not f.endswith((".yml", ".yaml")):
            continue
        text = read(f".github/workflows/{f}") or ""
        if yaml is None:  # only an estimate: each list item is a step, and starts in any working-directory of the file
            text = shell(text)
            folders = {"", *re.findall(r"working-directory:\s*[\"']?([^\s\"'),}]+)", text)}
            for item in re.split(r"(?m)^\s*- ", text):  # its title runs nothing, and its lines are one unless a | keeps them apart
                item = re.sub(r"(?m)^\s*name:.*", "", item)
                steps.append((folders, item if re.search(r": *\|", item) else " ".join(item.split()), text))
            continue
        try:
            workflow = yaml.safe_load(text)
        except Exception as e:
            err(f".github/workflows/{f}", "not valid YAML: " + " ".join(str(e).split()))
            continue
        jobs = at(workflow, "jobs")
        for job in jobs.values() if isinstance(jobs, dict) else []:
            for step in at(job, "steps") if isinstance(at(job, "steps"), list) else []:
                folder = (at(step, "working-directory") or at(job, "defaults", "run", "working-directory")
                          or at(workflow, "defaults", "run", "working-directory") or "")
                inputs = at(step, "with")  # an action can be given a command too
                commands = "\n".join(map(str, [at(step, "run") or "", *(inputs.values() if isinstance(inputs, dict) else ())]))
                values = [at(workflow, "env"), at(job, "env"), at(step, "env"), at(job, "strategy")]
                steps.append(({shell(str(folder))}, shell(commands), str(values)))
    all_commands = "\n".join(commands + values for _, commands, values in steps)

    def named(word, text=all_commands):
        return re.search(r"(?<![\w-])" + re.escape(word) + r"(?![\w/-])", text) is not None

    def run_by_a_step(rel, *names):
        """Does a step run the file, which its folder knows by these names (test_x, test_x.py)?"""
        folder = posixpath.normpath(posixpath.dirname(rel))
        name = re.compile(r"(?<![\w-])(?:%s)(?![\w/-])" % "|".join(map(re.escape, names)))
        alone = sum(f == posixpath.basename(rel) for _, f, _ in pack_files) == 1
        for starts, commands, values in steps:
            places = set(starts)
            for command in re.split(r"\n|;|&&|\|\|", commands):
                # It enters a folder from any it was in: a popd or the end of a ( ) leads back. Each cd can double
                # their number: too many count as a wildcard, and so does what PowerShell puts together in ( ).
                for to in ENTERS.findall(command):
                    places |= {posixpath.join(p, to.replace("(", "*")) for p in places}
                    places = places if len(places) < 99 else {"*"}
                if not RUNS_TESTS.search(command):
                    continue
                if alone and name.search(command):
                    return True
                unknown = (re.search(r"[$%@*?[]|\{\S", "".join(places) + re.split("[|>]", command)[0])
                           or "xargs" in command or "PYTHONPATH" in commands + values)
                if unknown and name.search(commands + values):
                    return True
                words = set(re.findall(r"[\w./-]+", command))
                for word in filter(name.search, words):
                    path, slash, module = word[:name.search(word).start()].rpartition("/")
                    path += slash + module.replace(".", "/")  # python3 -m unittest scripts.test_x
                    # Another word can be a folder to start from: discover -s scripts -p test_x.py
                    for place in (posixpath.normpath(posixpath.join(p, w, path)) for p in places for w in ("", *words)):
                        if place == folder or folder.startswith("skills/") and place.endswith("/" + folder):  # checked out below the start
                            return True
        return False

    def pester_runner_named(dirpath):
        # A runner is a .ps1 that calls Invoke-Pester and that a workflow names by its path. The
        # pack root is not searched: its install.ps1 and zip-skills.ps1 are named in workflows
        # but run no Pester tests.
        d = os.path.abspath(dirpath)
        while os.path.normcase(d) != os.path.normcase(ROOT) and d.startswith(ROOT):
            rel_d = os.path.relpath(d, ROOT).replace(os.sep, "/")
            for f in sorted(os.listdir(d)):
                if f.endswith(".ps1") and not f.endswith(".Tests.ps1") and named(f"{rel_d}/{f}") \
                        and "invoke-pester" in read_loose(f"{rel_d}/{f}").lower():
                    return True
            d = os.path.dirname(d)
        return False

    test_files = []
    for dirpath, f, rel in pack_files:
        if re.fullmatch(r"test_\w+\.py", f):
            test_files.append(rel)
            if not run_by_a_step(rel, f[:-3], f):
                err(rel, "not run by any workflow in .github/workflows/ (name it after python3, from its folder or by its path)")
        elif f.endswith(".test.js"):
            test_files.append(rel)
            if not run_by_a_step(rel, f):
                err(rel, "not run by any workflow in .github/workflows/ (name it after node --test, from its folder or by its path)")
        elif f.endswith(".Tests.ps1"):
            test_files.append(rel)
            if not named(f) and not pester_runner_named(dirpath):
                err(rel, "not run by any workflow in .github/workflows/ (name it, or put it beside "
                         "a Pester runner script a workflow runs)")

    # A bundled script that no test file even names is untested. Warn only: the name check is a
    # heuristic (a test may load the script through a variable), and some scripts are thin wrappers.
    tests_text = ""
    for rel in test_files:
        tests_text += read_loose(rel) + "\n"
    for name in names:
        for dirpath, dirs, files in os.walk(os.path.join(SKILLS, name)):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("__pycache__", "node_modules")]
            for f in sorted(files):
                stem, ext = os.path.splitext(f)
                if ext not in (".py", ".sh", ".ps1", ".js") or f in TEST_LIKE or stem.startswith("test_") \
                        or f.endswith((".test.js", ".Tests.ps1")):
                    continue
                if not re.search(r"(?<![\w-])" + re.escape(stem) + r"(?![\w-])", tests_text):
                    rel = os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/")
                    warn(rel, "no test file names this script; add one and wire it into a workflow")

for t in tmpfiles:
    os.unlink(t)

if yaml is None:
    print("note: PyYAML is not installed, so the frontmatter was only partly checked; CI reads it in full")
for w in warnings:
    print("warning: " + w)
if errors:
    print("\n".join(errors))
    print(f"\n{len(errors)} problem(s) in {len(names)} skills.")
    sys.exit(1)
print(f"OK: {len(names)} skills valid." + (f" {len(warnings)} warning(s)." if warnings else ""))
