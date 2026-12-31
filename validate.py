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
  - relative links in every bundled .md resolve (a `#fragment` is stripped, not skipped; code
    blocks and inline code are ignored)
  - a `scripts/...`, `references/...` (etc.) file path the SKILL.md names exists in the skill
    (or in the pack skill named just before it)
  - the body has a "Feedback" heading (the README promises every skill ends with one)
  - bundled Python compiles; shell / JS scripts pass a syntax check (when the tool exists)
  - an evals/trigger-evals.json is what trigger_probe.py --eval-set reads: a list of
    {"query", "should_trigger"} with at least one case of each kind, no duplicate query, and no
    character cmd.exe re-parses (& | < > ^ % ! " or a newline; the probe refuses those through
    a Windows claude.cmd shim)
  - a .sh file has no CRLF line endings (bash reads the CR as part of each command)
  - a .ps1 file with non-ASCII text starts with a UTF-8 BOM (Windows PowerShell 5.1 reads a
    BOM-less script as the ANSI code page, which garbles it); also the pack's own root scripts
And pack-wide: README skill count and the issue-template dropdown match the folders, and every
test_*.py in the pack is run by a workflow under .github/workflows/.

Warnings, per SKILL.md:
  - a frontmatter key no surface documents (likely a typo: `allowed_tools`, `when-to-use`)
  - SKILL.md over 500 lines (Anthropic's guidance: move detail into reference files)
  - `description` + `when_to_use` over 1,536 chars (Claude Code cuts the listing there)

Usage: python3 validate.py [pack-root]
"""
import difflib, json, os, re, shutil, subprocess, sys, tempfile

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
MAX_LINES = 500  # "Keep SKILL.md under 500 lines" (Claude Code docs and the Agent Skills spec)
LISTING_CAP = 1536  # Claude Code truncates description + when_to_use here in the skill listing
# A bundled file named in SKILL.md prose or code: `scripts/x.py`, `references/y.md`, ...
BUNDLED_REF = re.compile(r"(?<![\w./~$%-])((?:scripts|references|reference|assets|tools)/[\w./-]*\w"
                         r"\.(?:py|sh|ps1|psm1|js|cjs|mjs|md|json|txt))\b")

errors = []
warnings = []
tmpfiles = []


def err(where, msg):
    errors.append(f"{where}: {msg}")


def warn(where, msg):
    warnings.append(f"{where}: {msg}")


def check_bytes(rel):
    """Line-ending and encoding traps that a syntax check on Linux does not see."""
    try:
        with open(os.path.join(ROOT, rel), "rb") as fh:
            raw = fh.read()
    except OSError:
        return  # reported by whichever check reads the file as text
    if rel.endswith(".sh") and b"\r\n" in raw:
        err(rel, "has CRLF line endings; bash reads the CR as part of each command (save as LF)")
    if rel.endswith((".ps1", ".psm1")) and not raw.startswith(b"\xef\xbb\xbf") and any(b > 127 for b in raw):
        err(rel, "non-ASCII text without a UTF-8 BOM; Windows PowerShell 5.1 reads it as ANSI "
                 "(save as UTF-8 with BOM, or use ASCII only)")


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
    """Return (fields, problem): the text fields (name, description, when_to_use, compatibility)
    plus "keys", every top-level key; and why a YAML loader would reject the frontmatter, or None."""
    if yaml is not None:
        try:
            data = yaml.safe_load(fm_text)
        except (yaml.YAMLError, ValueError) as e:  # ValueError: an impossible date
            return {}, " ".join(str(e).split())
        if not isinstance(data, dict):
            return {}, "frontmatter is not a key: value mapping"
        fields = {"keys": [str(k) for k in data]}
        for key in ("name", "description", "when_to_use", "compatibility"):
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
    fields = {"keys": [e[0] for e in entries]}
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
        if key != "keys":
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


# skill-execution-hardening's scripts/trigger_probe.py refuses to run when claude resolves to a
# Windows batch shim (claude.cmd from npm) and a query holds a character cmd.exe re-parses.
CMD_META = re.compile(r'[&|<>^%!"\r\n]')


def check_trigger_evals(rel, data):
    """A trigger-eval set: a JSON list of {"query": text, "should_trigger": bool}, both kinds."""
    if not isinstance(data, list) or not data:
        err(rel, 'trigger evals must be a non-empty JSON list of {"query", "should_trigger"} objects')
        return
    seen = set()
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
    kinds = {c.get("should_trigger") for c in data if isinstance(c, dict)}
    for want, label in ((True, "should-trigger"), (False, "should-not-trigger")):
        if want not in kinds:
            err(rel, f"no {label} case; a trigger-eval set needs both")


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
    if len(fm.get("compatibility", "")) > 500:
        err(where, f"compatibility is {len(fm['compatibility'])} chars (max 500)")
    for key in fm.get("keys", []):
        if key not in KNOWN_KEYS:
            close = difflib.get_close_matches(key.lower().replace("_", "-"),
                                              [k.replace("_", "-") for k in KNOWN_KEYS], 1, 0.75)
            hint = f"; did you mean {close[0].replace('when-to-use', 'when_to_use')!r}?" if close else ""
            warn(where, f"unknown frontmatter key {key!r}{hint}")
    listing = len(desc) + len(fm.get("when_to_use", ""))
    if listing > LISTING_CAP:
        warn(where, f"description + when_to_use is {listing} chars; Claude Code's listing cuts it at {LISTING_CAP}")
    nlines = text.count("\n") + (not text.endswith("\n"))
    if nlines > MAX_LINES:
        warn(where, f"{nlines} lines; keep SKILL.md under {MAX_LINES} and move detail into reference files")
    if not re.search(r"^#{1,6}[ \t]+Feedback\b", without_code(body), re.M | re.I):
        err(where, 'no "Feedback" heading (the README says every skill ends with one)')
    for m in unshipped_re.finditer(desc):
        err(where, f"description names unshipped skill {m.group(1)!r}")
    offset = text[: len(text) - len(body)].count("\n")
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

    for dirpath, _, files in os.walk(folder):
        for f in files:
            p = os.path.join(dirpath, f)
            rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
            cmd = None
            check_bytes(rel)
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

for f in sorted(os.listdir(ROOT)):
    if f.endswith((".sh", ".ps1")) and os.path.isfile(os.path.join(ROOT, f)):
        check_bytes(f)

# A test file nobody runs protects nothing: every test_*.py must be named in a workflow.
wf_dir = os.path.join(ROOT, ".github", "workflows")
if os.path.isdir(wf_dir):
    workflows = "".join(read(f".github/workflows/{f}") or "" for f in sorted(os.listdir(wf_dir))
                        if f.endswith((".yml", ".yaml")))
    for dirpath, dirs, files in os.walk(ROOT):
        # Skip hidden, build and virtualenv folders: third-party tests there are not the pack's.
        dirs[:] = [d for d in dirs if not d.startswith(".")
                   and d not in ("dist", "build", "__pycache__", "node_modules", "venv", "env", "site-packages")
                   and not os.path.isfile(os.path.join(dirpath, d, "pyvenv.cfg"))]
        for f in sorted(files):
            if re.fullmatch(r"test_\w+\.py", f) and not re.search(r"\b" + re.escape(f[:-3]) + r"\b", workflows):
                rel = os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/")
                err(rel, "not run by any workflow in .github/workflows/")

for t in tmpfiles:
    os.unlink(t)

for w in warnings:
    print("warning: " + w)
if errors:
    print("\n".join(errors))
    print(f"\n{len(errors)} problem(s) in {len(names)} skills.")
    sys.exit(1)
print(f"OK: {len(names)} skills valid." + (f" {len(warnings)} warning(s)." if warnings else ""))
