#!/usr/bin/env python3
"""Lint the skill pack. No dependencies; exits 1 on any error.

Checks, per skills/<name>/SKILL.md:
  - frontmatter present and parseable as YAML (full parse when PyYAML is installed, as in CI;
    otherwise unmatched quotes and `key: value` inside a plain one-line value are caught)
  - `name` matches the folder and the Agent Skills rules (1-64 chars, a-z 0-9 and single
    hyphens, no "anthropic"/"claude"); `description` 1..1024 chars with no angle brackets
  - the frontmatter description names no skill that is missing from this pack
  - body mentions of an unshipped skill carry "(not included in this pack)"
  - relative links in every bundled .md resolve (a `#fragment` is stripped, not skipped)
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


def yaml_problem(fm_text):
    """Return why the frontmatter would fail a YAML loader, or None."""
    if yaml is not None:
        try:
            data = yaml.safe_load(fm_text)
        except yaml.YAMLError as e:
            return " ".join(str(e).split())
        return None if isinstance(data, dict) else "frontmatter is not a key: value mapping"
    for line in fm_text.splitlines():
        km = re.match(r"^([A-Za-z_-]+):\s*(.*)$", line)
        if not km or not km.group(2):
            continue
        val = km.group(2).strip()
        if val[0] in "\"'" and (len(val) < 2 or val[-1] != val[0]):
            return f"{km.group(1)}: unmatched {val[0]} quote"
        if val[0] not in "\"'>|" and (": " in val or " #" in val):
            return f"{km.group(1)}: plain value contains ': ' or ' #'; quote it or use >-"
    return None


def frontmatter(text):
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not m:
        return None, text
    fm, fields, key = m.group(1), {}, None
    for line in fm.splitlines():
        km = re.match(r"^([A-Za-z_-]+):\s*(.*)$", line)
        if km:
            key, val = km.group(1), km.group(2).strip()
            fields[key] = "" if val in (">-", ">", "|", "|-") else val.strip('"').strip("'")
        elif key:
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields, text[m.end():]


names = sorted(d for d in os.listdir(SKILLS) if os.path.isfile(os.path.join(SKILLS, d, "SKILL.md")))
_alt = "|".join(map(re.escape, sorted(KNOWN_UNSHIPPED)))
unshipped_re = re.compile(r"\b(" + _alt + r")\b")
# In bodies only a backticked name counts as a skill pointer ("handoff" is also an English word).
unshipped_ref_re = re.compile(r"`(" + _alt + r")`")

for name in names:
    folder = os.path.join(SKILLS, name)
    where = f"skills/{name}/SKILL.md"
    text = open(os.path.join(folder, "SKILL.md"), encoding="utf-8").read()
    fm, body = frontmatter(text)
    if fm is None:
        err(where, "missing YAML frontmatter")
        continue
    raw_fm = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S).group(1)
    problem = yaml_problem(raw_fm)
    if problem:
        err(where, f"frontmatter is not valid YAML: {problem}")
        continue
    if not (len(name) <= 64 and NAME_RE.match(name)):
        err(where, f"folder/name {name!r} breaks the naming rule (a-z, 0-9, single hyphens, max 64)")
    if re.search(r"anthropic|claude", name):
        err(where, f"name {name!r} uses a reserved word (anthropic, claude)")
    if fm.get("name") != name:
        err(where, f"name {fm.get('name')!r} does not match folder {name!r}")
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
            rel = os.path.relpath(p, ROOT)
            cmd = None
            if f.endswith(".md"):
                md = open(p, encoding="utf-8").read()
                if f == "SKILL.md":
                    md = body  # frontmatter holds no links
                for target in re.findall(r"\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)", md):
                    path = target.split("#", 1)[0]
                    if not path or re.match(r"^[a-z][a-z0-9+.-]*:", path):
                        continue  # fragment-only link or URL
                    if not os.path.exists(os.path.join(dirpath, path)):
                        err(rel, f"broken relative link {target!r}")
            elif f.endswith(".py"):
                # compile(), not ast.parse(): it also rejects a top-level return or a stray break.
                cmd = [sys.executable, "-c", "import sys; compile(open(sys.argv[1],encoding='utf-8').read(), sys.argv[1], 'exec')", p]
            elif f.endswith(".sh") and shutil.which("bash"):
                cmd = ["bash", "-n", p]
            elif f.endswith(".js") and shutil.which("node"):
                src = open(p, encoding="utf-8").read()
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
                try:
                    json.load(open(p, encoding="utf-8"))
                except ValueError as e:
                    err(rel, f"invalid JSON: {e}")
            if cmd:
                r = subprocess.run(cmd, capture_output=True, text=True)
                if r.returncode:
                    lines = (r.stderr or r.stdout).strip().splitlines()
                    msg = next((l for l in lines if "Error" in l), lines[-1] if lines else "")
                    err(rel, "syntax check failed: " + msg.strip())

readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
for n in re.findall(r"\b(\d+) (?:Claude Code )?skills\b", readme):
    if int(n) != len(names):
        err("README.md", f"says {n} skills, pack has {len(names)}")
for name in names:
    if f"`{name}`" not in readme:
        err("README.md", f"skill {name!r} not listed")

tmpl = os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "skill-report.yml")
if os.path.exists(tmpl):
    m = re.search(r"options:\s*\[(.*?)\]", open(tmpl, encoding="utf-8").read())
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
