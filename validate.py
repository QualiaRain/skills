#!/usr/bin/env python3
"""Lint the skill pack. No dependencies; exits 1 on any error.

Checks, per skills/<name>/SKILL.md:
  - frontmatter present and parseable as YAML (full parse when PyYAML is installed, as in CI;
    otherwise the common mistakes are caught: unmatched quotes, bad \\ escapes, `: ` in plain text)
  - `name` matches the folder and the Agent Skills rules (1-64 chars, a-z 0-9 and single
    hyphens, no "anthropic"/"claude"); `description` 1..1024 chars with no angle brackets
  - the frontmatter description names no skill that is missing from this pack
  - body mentions of an unshipped skill carry "(not included in this pack)"
  - relative links in every bundled .md resolve (a `#fragment` is stripped, not skipped; code
    blocks and inline code are ignored)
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
# For reading frontmatter without PyYAML. A trailing " # comment" is legal after the last two.
KEY = re.compile(r"(?!- )([^\s#].*?)\s*:(?:\s+(.*))?")
BLOCK = re.compile(r"[>|](?:[-+]?[1-9]?|[1-9][-+])(?:\s+#.*)?")
QUOTED = re.compile(r"""("(?:[^"\\]|\\(?:[0abtnvfre "/\\N_LP]|x[\da-fA-F]{2}|u[\da-fA-F]{4}|U[\da-fA-F]{8}))*"|'(?:[^']|'')*')(?:\s+#.*)?""")
# A code fence, possibly in a quote or on the same line as a list marker.
FENCE = re.compile(r"((?:[ \t>]|[-*+][ \t]|\d+[.)][ \t])*)(`{3,}|~{3,})(.*)")
# Inline code can wrap onto the next line, but not into another block. \` does not open it.
INLINE_CODE = re.compile(r"(?<![\\`])(`+)(?!`)(?:[^\n]|\n(?![ \t>]*(?:\n|\||[-*+][ \t]|#+[ \t]|\d+[.)][ \t])))+?(?<!`)\1(?!`)")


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


def parse_frontmatter(fm_text):
    """Return (fields, problem): name and description as text, and why a YAML loader would reject
    the frontmatter, or None."""
    if yaml is not None:
        try:
            data = yaml.safe_load(fm_text)
        except (yaml.YAMLError, ValueError) as e:  # ValueError: an impossible date
            return {}, " ".join(str(e).split())
        if not isinstance(data, dict):
            return {}, "frontmatter is not a key: value mapping"
        fields = {}
        for key in ("name", "description"):
            val = data.get(key)
            if isinstance(val, (list, dict)):
                return {}, f"{key}: YAML reads this as a {type(val).__name__}, not text; quote it or use >-"
            fields[key] = "" if val is None else str(val).strip()
        return fields, None

    # No PyYAML: catch the common mistakes. Don't reject what a YAML loader accepts, except a plain
    # description with " #", which it would silently cut short there.
    entries = []  # [key, value, where the value starts: "block", "inline" or "below"]
    for line in fm_text.splitlines():
        m = KEY.fullmatch(line)
        if m:
            val = (m.group(2) or "").strip()
            if val.startswith("#"):
                val = ""
            kind = "block" if BLOCK.fullmatch(val) else "inline" if val else "below"
            entries.append([m.group(1).strip("\"'"), "" if kind == "block" else val, kind])
        elif entries and (not line.lstrip().startswith("#") or entries[-1][2] == "block" and line[0] in " \t"):
            entries[-1][1] = (entries[-1][1] + " " + line.strip()).strip()
    fields = {}
    for key, val, kind in entries:
        if kind == "inline" and val[0] in "\"'":
            m = QUOTED.fullmatch(val)
            if not m:
                return fields, f"{key}: unmatched {val[0]} quote or bad \\ escape"
            val = m.group(1)[1:-1].replace('\\"', '"').replace("''", "'")
        elif kind == "inline" and key in ("name", "description") and re.match(r"[\[\]{}&*!|>%@`,]|[-?:](?: |$)", val):
            return fields, f"{key}: starts with {val[0]}, which YAML reads as syntax; quote it or use >-"
        elif kind == "inline" and val[0] not in "[{&*!|>":
            if re.search(r":(?:\s|$)", val) or (key == "description" and " #" in val):
                return fields, f"{key}: plain value contains ': ' or ' #'; quote it or use >-"
            val = val.split(" #", 1)[0].rstrip()
        fields[key] = val
    return fields, None


def without_code(md):
    """Drop fenced blocks and inline code, where `[int]($x)` or a sample link is not a link."""
    lines, block, opened = [], [], None
    for line in md.split("\n"):
        m = FENCE.match(line)
        if opened is None:
            if m and not (m.group(2)[0] == "`" and "`" in m.group(3)):
                opened, block = m, [line]
            else:
                lines.append(line)
            continue
        block.append(line)
        # The closing fence is at least as long, stands alone, and is in the same quote if any.
        if (m and m.group(2).startswith(opened.group(2)) and not m.group(3).strip()
                and not m.group(1).strip(" \t>") and (">" in m.group(1)) == (">" in opened.group(1))):
            opened = None
            lines.append("")
    if opened is not None:  # never closed, so what is code is a guess: keep checking the links in it
        lines += block
    return INLINE_CODE.sub(" ", "\n".join(lines))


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
    if fm.get("name", "") != name:
        err(where, f"name {fm.get('name', '')!r} does not match folder {name!r}")
    desc = fm.get("description", "")
    if not desc:
        err(where, "empty description")
    elif len(desc) > 1024:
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
