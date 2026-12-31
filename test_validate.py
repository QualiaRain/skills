#!/usr/bin/env python3
"""Regression tests for validate.py.

ValidateTest breaks a copy of the real pack once per check and expects a failure. InputFormsTest
feeds a one-skill pack the forms a skill can be written in: valid ones must pass, and broken ones
next to them must still fail.

Usage: python3 -m unittest test_validate
"""
import os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join("skills", "gh-comment-watch", "SKILL.md")


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="validate-test-")
        for item in ("skills", "README.md", ".github"):
            src = os.path.join(HERE, item)
            dst = os.path.join(self.root, item)
            (shutil.copytree if os.path.isdir(src) else shutil.copy)(src, dst)

    def tearDown(self):
        shutil.rmtree(self.root)

    def run_validate(self, env=None):
        return subprocess.run([sys.executable, os.path.join(HERE, "validate.py"), self.root],
                              capture_output=True, text=True, env=env)

    def edit(self, rel, old, new):
        p = os.path.join(self.root, rel)
        text = open(p, encoding="utf-8").read()
        self.assertIn(old, text)
        open(p, "w", encoding="utf-8").write(text.replace(old, new, 1))

    def append(self, rel, extra):
        with open(os.path.join(self.root, rel), "a", encoding="utf-8") as fh:
            fh.write(extra)

    def assertFails(self, needle, env=None):
        r = self.run_validate(env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(needle, r.stdout)

    def test_clean_pack_passes(self):
        r = self.run_validate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_broken_link_with_fragment(self):
        self.append(SKILL, "\n[ref](references/does-not-exist.md#instructions)\n")
        self.assertFails("broken relative link")

    def test_fragment_only_link_is_fine(self):
        self.append(SKILL, "\n[up](#usage)\n")
        self.assertEqual(self.run_validate().returncode, 0)

    def test_broken_link_in_reference_file(self):
        self.append(os.path.join("skills", "loop-engineering", "references",
                                 "decompose-dogfood-results.md"), "\n[x](missing.md)\n")
        self.assertFails("broken relative link")

    def test_python_that_parses_but_does_not_compile(self):
        open(os.path.join(self.root, "skills", "gh-comment-watch", "bad.py"), "w").write("return 1\n")
        self.assertFails("syntax check failed")

    def test_unclosed_quote_in_frontmatter(self):
        p = os.path.join("skills", "youtube-transcript-captions", "SKILL.md")
        self.edit(p, 'local audio/video files."\n', "local audio/video files.\n")
        self.assertFails("not valid YAML")

    def test_unclosed_quote_without_pyyaml(self):
        stub = tempfile.mkdtemp()
        open(os.path.join(stub, "yaml.py"), "w").write("raise ImportError\n")
        p = os.path.join("skills", "youtube-transcript-captions", "SKILL.md")
        self.edit(p, 'local audio/video files."\n', "local audio/video files.\n")
        try:
            self.assertFails("not valid YAML", env=dict(os.environ, PYTHONPATH=stub))
        finally:
            shutil.rmtree(stub)

    def test_angle_brackets_in_description(self):
        p = os.path.join("skills", "mouse-dpi", "SKILL.md")
        self.edit(p, "[game]", "<game>")
        self.assertFails("contains < or >")


class InputFormsTest(unittest.TestCase):
    NAME = "name: demo\n"

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="validate-test-")
        self.addCleanup(shutil.rmtree, self.root)
        os.makedirs(os.path.join(self.root, "skills", "demo", "references"))
        self.write("README.md", "`demo`")
        self.write("skills/demo/real.md", "x")
        stub = os.path.join(self.root, "no-yaml")
        self.write("no-yaml/yaml.py", "raise ImportError\n")
        # Both frontmatter readers: PyYAML (when installed, as in CI) and the built-in one.
        self.envs = {"default": None, "without PyYAML": dict(os.environ, PYTHONPATH=stub)}

    def write(self, rel, data):
        p = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def verdict(self, fm=NAME + "description: Watch.", body="", env=None):
        self.write("skills/demo/SKILL.md", "---\n" + fm + "\n---\n" + body)
        r = subprocess.run([sys.executable, os.path.join(HERE, "validate.py"), self.root],
                           capture_output=True, text=True, env=env)
        self.assertNotIn("Traceback", r.stderr)
        return r.stdout

    def test_valid_frontmatter(self):
        for fm in ("name: demo # must match the folder\ndescription: Watch.",
                   "name: demo\n# a comment: with a colon\ndescription: Watch.",
                   self.NAME + 'description: "Watch: all of it." # keep it short',
                   self.NAME + 'description: "Watch a\n  thread."',
                   self.NAME + 'description: "Say \\"hi\\" to C:\\\\Users."',
                   self.NAME + "description: 'It''s a thread.'",
                   self.NAME + "description: 'It''s a thread.'\n  ",
                   self.NAME + "description: >+\n  Watch: a thread.",
                   self.NAME + "description: >- # folded\n  Watch.\n  # not a comment here",
                   self.NAME + "description: |2\n  Watch.\n# a comment again: here\nlicense: MIT",
                   self.NAME + "description: Use when writing a session handoff.",
                   self.NAME + "description: See http://example.com/#top and C:\\Users.",
                   self.NAME + "description: Watch.\nmetadata: # extra\n  version: 1.0",
                   self.NAME + 'description: Watch.\nallowed-tools: # list\n- "Bash(git: *)"',
                   self.NAME + 'description: Watch.\nallowed-tools: [Read, "Bash(git: *)"]',
                   self.NAME + 'description: Watch.\ni18n: true\nfoo.bar: 1\n"a:b": 2\nlicense : MIT',
                   self.NAME + "description: Old\ndescription: New",
                   self.NAME + 'description: "Old"\ndescription: New',
                   self.NAME + 'description: "%s"' % ('\\"' * 1024),
                   # Between double quotes \ escapes and '' is two characters; between single
                   # quotes it is the other way round.
                   self.NAME + 'description: "%s"' % ("\\u00e9" * 1024),
                   self.NAME + 'description: "%s"' % ("a" * 1022 + "''"),
                   self.NAME + "description: '%s'" % ("a" * 1022 + '\\"'),
                   self.NAME + 'description: "%s"' % ("\\e" * 512 + "\\x41" * 512),
                   self.NAME + 'description: "a\\\tb"',
                   # A \ at a line end joins the lines. Two of them are one \, and \ before a
                   # space is that space: the line break then counts as a space, as it always does.
                   self.NAME + 'description: "%s\\\n  %s"' % ("a" * 1000, "a" * 24),
                   self.NAME + 'description: "%s\\\\\n  %s"' % ("a" * 1000, "b" * 22),
                   self.NAME + 'description: "%s\\ \n  b"' % ("a" * 1021),
                   self.NAME + 'description: "Watch."#c',
                   self.NAME + 'description:\n  "Watch: a thread." # on the next line',
                   # An anchor, and aliases that refer back to one.
                   self.NAME + "description: &summary Watch a thread.",
                   self.NAME + "description: &d !!str >-\n  Watch: a thread.",
                   self.NAME + "description: !!str &d Watch a thread.",
                   self.NAME + "description: >-\n  [beta] Watch: a thread.",
                   self.NAME + "license: &s Watch a thread.\ndescription: *s # the same text",
                   "name: &n demo\ndescription: *n",
                   # An alias to a nested value, or to one that starts below its key, is left to PyYAML.
                   self.NAME + "metadata:\n  summary: &s Watch a thread.\ndescription: *s",
                   self.NAME + "license: &s\n  Watch a thread. # <x>\ndescription: *s",
                   "metadata:\n  id: &n demo\nname: *n\ndescription: Watch."):
            for reader, env in self.envs.items():
                with self.subTest(fm=fm[:90], reader=reader):
                    self.assertEqual(self.verdict(fm, env=env), "OK: 1 skills valid.\n")

    def test_broken_frontmatter(self):
        for fm, problem in ((self.NAME + 'description: "Watch. # note', "not valid YAML"),
                            (self.NAME + 'description: "Say "hi" now"', "not valid YAML"),
                            (self.NAME + "description: 'It's bad'", "not valid YAML"),
                            (self.NAME + 'description: "Fixes C:\\Users paths."', "not valid YAML"),
                            (self.NAME + "description: Watch it. Triggers: a, b.", "not valid YAML"),
                            (self.NAME + "description: Use when:", "not valid YAML"),
                            (self.NAME + "description: **Important**: watch.", "not valid YAML"),
                            (self.NAME + "description: [beta] Watch.", "not valid YAML"),
                            (self.NAME + "description: [beta]", "not valid YAML"),
                            (self.NAME + "description: >--\n  Watch.", "not valid YAML"),
                            (self.NAME + 'description: "Old\ndescription: New', "not valid YAML"),
                            (self.NAME + 'description: ""', "empty description"),
                            (self.NAME + "description: # todo", "empty description"),
                            (self.NAME + "description: >+\n  Watch <tag>.", "contains < or >"),
                            (self.NAME + "description: Not for audio (windows-audio-endpoints).", "unshipped skill"),
                            (self.NAME + 'description: "%s"' % ("x" * 1025), "1025 chars"),
                            ("name: other # demo\ndescription: Watch.", "does not match folder"),
                            ("description: Watch.", "does not match folder"),
                            (self.NAME + 'description: "%s"' % ("a" * 1023 + "''"), "1025 chars"),
                            (self.NAME + "description: '%s'" % ("a" * 1023 + '\\"'), "1025 chars"),
                            (self.NAME + 'description: "%s"' % ("\\u00e9" * 1025), "1025 chars"),
                            (self.NAME + 'description:\n  "%s"' % ("a" * 1025), "1025 chars"),
                            (self.NAME + 'description: >-\n  "%s\\\n  %s' % ("a" * 1000, "a" * 22), "1025 chars"),
                            (self.NAME + 'description: "%s"' % ("\\e" * 512 + "\\x41" * 513), "1025 chars"),
                            (self.NAME + 'description: "%s\\\\\n  %s"' % ("a" * 1000, "b" * 23), "1025 chars"),
                            (self.NAME + 'description: "%s\\ \n  b"' % ("a" * 1022), "1025 chars"),
                            (self.NAME + "description: >-\n  " + "a" * 1000 + "\n  # " + "b" * 22, "1025 chars"),
                            (self.NAME + 'description: "\\UFFFFFFFF"', "not valid YAML"),
                            (self.NAME + 'description: "\\x\u0663\u0663"', "not valid YAML"),
                            # A number too long to print: an error, not a traceback.
                            (self.NAME + "description: 0x" + "f" * 3600, "description"),
                            (self.NAME + "description: !!int", "not valid YAML"),
                            (self.NAME + "description: *nope", "not valid YAML"),
                            (self.NAME + "license: &summary Watch.\ndescription: *s", "not valid YAML"),
                            (self.NAME + "license: R&D\ndescription: *D", "not valid YAML"),
                            (self.NAME + "license: &s Watch.\ndescription: &t *s", "not valid YAML"),
                            (self.NAME + "license: &s Watch.\ndescription: !!str *s", "not valid YAML"),
                            (self.NAME + "license: &s <b>\ndescription: *s", "contains < or >"),
                            (self.NAME + "description: *later\nlicense: &later Watch.", "not valid YAML"),
                            (self.NAME + "description: &a &b Watch.", "not valid YAML"),
                            (self.NAME + "description: &caf\u00e9 Watch.", "not valid YAML"),
                            (self.NAME + "license: &s Watch.\nmodel: &s Again.\ndescription: Watch.", "not valid YAML"),
                            (self.NAME + "allowed-tools: &t [a, b]\ndescription: *t", "not valid YAML"),
                            ("name: &n other\ndescription: Watch.", "does not match folder")):
            for reader, env in self.envs.items():
                with self.subTest(fm=fm[:90], reader=reader):
                    self.assertIn(problem, self.verdict(fm, env=env))

    def reported(self, bodies):
        """Check each body as a file of its own. Returns, for each, whether a link in it was reported."""
        for n, body in enumerate(bodies):
            self.write("skills/demo/references/%d.md" % n, body.replace("real.md", "../real.md"))
        out = self.verdict()
        return [("references/%d.md: broken relative link 'no.md" % n) in out for n in range(len(bodies))]

    def test_code_that_looks_like_a_link(self):
        bodies = (
            # Fenced blocks, also in list items and quotes.
            "```powershell\n[int]($a/2)\n```\n", "~~~md\n[x](no.md)\n```\n[x](no.md)\n~~~\n",
            "````md\n```\n[x](no.md)\n```\n[x](no.md)\n````\n", "- a\n  ```\n  [x](no.md)\n  ```\n",
            "1. ```bash\n   [x](no.md)\n   ```\n", "> ```\n> [x](no.md)\n> ```\n",
            "1. Do this:\n    ```bash\n    [x](no.md)\n    ```\n", "1. Do this\n   and that:\n    ```\n    [x](no.md)\n    ```\n",
            "- a\n  - b:\n      ```\n      [x](no.md)\n      ```\n", "1. a\n2. ```\n   [x](no.md)\n   ```\n",
            "1. item\n\n   more\n    ```\n    [x](no.md)\n    ```\n", "- a\n\t```\n\t[x](no.md)\n\t```\n",
            "text\n1. ```\n   [x](no.md)\n   ```\n", "text\n- ```\n  [x](no.md)\n  ```\n",
            "- outer\n  1. first\n  2. ```\n     [x](no.md)\n     ```\n", "1. a\ntext\n2. ```\n   [x](no.md)\n   ```\n",
            "- a\ntext\n    ~~~\n    [x](no.md)\n    ~~~\n", "[c]: real.md\n\n- a\ntext\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "- a\n\n  b\nlazy\n    ~~~\n    [x](no.md)\n    ~~~\n", "- - a\nlazy\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "- > q\nfoo\n    ~~~\n    [x](no.md)\n    ~~~\n",
            # Indented code after a blank line. A fenced block after text that only looks like one.
            "text\n\n    ```\n    [x](no.md)\n    ```\n", "text\n    ~~~\n    x\n    ~~~\n\n```\n[x](no.md)\n```\n",
            # Inline code on one line.
            "Write `[text](url)` or ``[a](`b`)``.\n", "[a]`x`(no.md)\n", "a \\\\`[x](no.md)` b\n",
            "- Run `git status [x](no.md)` now,\n  then `git add`.\n", "> Run `git status [x](no.md)` now,\n> then `git add`.\n",
            "`[x](no.md)` and a stray `` here\n",
            # After a link, whatever the form of its target and title.
            "See [the guide](real.md \"A \\\"good\\\" guide\") and `[x](no.md)`.\n",
            "See [the guide](real.md 'A guide') and `[x](no.md)`.\n", "See [the guide](real.md\n\"A guide\") and `[x](no.md)`.\n",
            "See [the guide](<real.md> (A guide)) and `[x](no.md)`.\n", "See [wiki](https://e.x/a_(b)) and `[x](no.md)`.\n",
            "See [the guide](<my guide.md>) and `[x](no.md)`.\n",
            # What would be raw text is code when it starts inside inline code.
            "Run `curl https://e.x/` and `[x](no.md)`.\n", "Write `<br` and `[x](no.md)`.\n",
            "Write `[text](url` and `[x](no.md)`.\n",
            # Next to HTML, next to a "<" or a quote that is no HTML, and in a table.
            "Use <project>/tmp and `git status [x](no.md)` now.\n", "If a < b then `x [x](no.md)` and c > d.\n",
            "don't <b>x</b> `[x](no.md)` it's\n", "<!-- prettier-ignore -->\n```\n[x](no.md)\n```\n",
            "<details>\n<summary>S</summary>\n\n```\n[x](no.md)\n```\n\n</details>\n", "<PRE>\nx\n</PRE>\n\n```\n[x](no.md)\n```\n",
            "| a | b |\n| --- | --- |\n| `[x](no.md)` | c |\n", "| a | b |\n| --- | --- |\n| `x \\| [x](no.md)` | c |\n",
            # Links that resolve.
            "[ok](real.md) [ok](real.md#x) [up](#x) [web](https://a.b/#c)\n")
        for body, reported in zip(bodies, self.reported(bodies)):
            with self.subTest(body=body):
                self.assertFalse(reported)
        self.assertEqual(self.verdict(body=bodies[0]), "OK: 1 skills valid.\n")

    def test_broken_link_next_to_code(self):
        bodies = (
            # After a block has closed, in one that never closes, and where the closing line is no fence.
            "```\ncode\n```\n[x](no.md)\n", "1. ```bash\n   npm i\n   ```\n\n[x](no.md)\n\n```\ncode\n```\n",
            "````\n```\n````\n[x](no.md)\n", "```\n~~~\n```\n[x](no.md)\n", "```\nnever closed\n\n[x](no.md)\n",
            "```\n- ```\n```\n[x](no.md)\n\n```\ncode\n```\n", "```\n    ```\n```\n[x](no.md)\n```\n",
            "```\n``` js\n```\n[x](no.md)\n```\n", "```bash ` [x](no.md)\n```\n",
            # A block that is never closed ends with the list item or quote that it is in.
            "- ```\n  example\n\n[x](no.md)\n\n```\nanother\n```\n", "> ```\n> example\n\n[x](no.md)\n\n```\ncode\n```\n",
            "- ```\n  code `\ntext [x](no.md) `tick`\n", "- item\n\n  ```\n  code\n\n[x](no.md)\n\n```\ncode\n```\n",
            "- > ```\n    code\n\n    [x](no.md)\n    ```\n", "text\n    > ~~~\n    > [x](no.md)\n    > ~~~\n",
            "1. a\n   ```\n     ```\n     [x](no.md)\n   ```\n",
            # Straight under a paragraph, a fence far in or behind "2." is more of that paragraph.
            "text\n    ~~~\n    [x](no.md)\n    ~~~\n", "text\n2. ```\n   [x](no.md)\n   ```\n",
            "text\n    - ~~~\n      [x](no.md)\n      ~~~\n", "1. item\n\npara\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "text\n2.      ~~~\n        [x](no.md)\n        ~~~\n",
            "    ```\n[x](no.md)\n    ```\n", "- a\n        ~~~\n        [x](no.md)\n        ~~~\n",
            "1.    a\n    ~~~\n    [x](no.md)\n    ~~~\n", "- a\n  - b\n\n  text\n      ~~~\n      [x](no.md)\n      ~~~\n",
            "- outer\n  1. a\n\n  text\n  2. ~~~\n     [x](no.md)\n     ~~~\n", "1. a\n# h\ntext\n2. ```\n   [x](no.md)\n   ```\n",
            "* item\n>\n  ===\n    ```\n    > [x](no.md) `\n    > `code`\n\n    ``````\n",
            "text\n\n    2. x `\na | b\n10. ~~~\n    [x](no.md) `\n\n    ~~~~~~\n",
            "> word\ntwo words\n> 2. ```\n>        ~~~\n>    ```\n>   ```\n>   > [x](no.md)\n>   ```\n",
            # A list item is over once a line is further left that carries on no paragraph of
            # it: one that is no paragraph text, or that follows code or a heading.
            "  - a\n---\nfoo\n      ~~~\n      [x](no.md)\n      ~~~\n", "  - a\n-      x\nfoo\n      ~~~\n      [x](no.md)\n      ~~~\n",
            "1) x\n\n       b\ns\n    ~~~\n    [x](no.md)\n    ~~~\n", "- # h\nfoo\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "1) x\n   # h\n       b\ns\n    ~~~\n    [x](no.md)\n    ~~~\n", "1. # h\ntext\n2. ~~~\n   [x](no.md)\n   ~~~\n",
            # A list marker that starts no item, and what may be in a code or HTML block, say
            # nothing about list items.
            "text\n    - x\n      ~~~\n      [x](no.md)\n      ~~~\n", "- ```\n  - x\nfoo\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "<!--\n- x\n-->\nfoo\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "<!--\n - x\n   -->\n   foo\n     ~~~\n     [x](no.md)\n     ~~~\n",
            "  - a\n<!--\nx\n-->\nfoo\n      ~~~\n      [x](no.md)\n      ~~~\n",
            # Parsers differ on where a list item ends that holds a link definition.
            "- [c]: real.md\n\n\n  text\n    ~~~\n    [x](no.md)\n    ~~~\n", "1. [c]: real.md\nb\n2. ~~~\n   [x](no.md)\n   ~~~\n",
            "- a\n\n  [c\n  d]: real.md\nb\n    ~~~\n    [x](no.md)\n    ~~~\n",
            # Between pieces of inline code, not in one.
            "`a` [x](no.md) `b`\n", "[`code`](no.md)\n", "`git\nstatus` [x](no.md) `b`\n", "\\` [x](no.md) \\`\n",
            "`a [x](no.md) ``b\n", "[x](no.md#part)\n",
            # Inline code that runs over a line break is checked: where a paragraph ends is not always clear.
            "Run `git\nstatus [x](no.md)` now.\n", "[a\nb]: `x\n[x](no.md) `\n",
            "[a]:\n  real.md\n  'ti`tle'\n[x](no.md) ` and `more`\n",
            # Stray backticks in two blocks do not pair up.
            "a stray ` here\n\n[x](no.md) `b`\n", "- a stray `\n- [x](no.md) `b`\n",
            "A ` tick\n---\n[x](no.md) and another ` tick\n", "a `\n***\n[x](no.md) `\n", "a `\n> [x](no.md) `\n",
            "# h `\n[x](no.md) `\n", "1. > a\n   > ` `` [x](no.md)\n  > b ` tick\n", ">  ``\n`` [x](no.md) ``\n",
            "    `code\n[x](no.md) ` tick\n", "1. a ` [x](no.md)\n    > `\n", "[a]: `x\n[x](no.md) `\n",
            # Nor do two in different cells of a table.
            "a ` | b\n--- | ---\n[x](no.md) | `\n", "a ` | [x](no.md) `\n--- | ---\n",
            "| a | b |\n| --- | --- |\n| ` | [x](no.md) ` |\n", "text ` [x](no.md)\na ` | b\n--- | ---\n",
            "> a ` | [x](no.md) `\n> --- | ---\n", "> a ` | [x](no.md) `\n    > --- | ---\n",
            # In a link's target, title or label, a backtick is not one.
            "[a](real.md 'ti`tle') [x](no.md) ` and `more`\n", "![a](real.md \"ti`tle\") [x](no.md) ` and `more`\n",
            "[a](real.md\n\"ti`tle\") [x](no.md) ` and `more`\n", "[a](<real.md> (a\\)`b)) [x](no.md) ` and `more`\n",
            "[a](r(e(a)l).md \"`\") [x](no.md) ` and `more`\n", "[a][b`c] [x](no.md) ` and `more`\n\n[b`c]: real.md\n",
            # In HTML, a backtick or a fence is not one.
            "a `\n<!-- c -->\n[x](no.md) `\n", "text <!-- ` --> [x](no.md) `tick`\n",
            "text <!-- > ` --> [x](no.md) `tick`\n", "text <a title=\"`\"> [x](no.md) `tick`\n",
            "text <a title=\">`\"> [x](no.md) ` and `more`\n", "text <![cdata[ a > ` ]]> [x](no.md) ` and `more`\n",
            "text <?x > ` ?> [x](no.md) ` and `more`\n", "text <mailto:a'`b> [x](no.md) ` and `more`\n",
            "if x<y <!-- > ` --> [x](no.md) ` and `more`\n",
            "<!--\n```\n-->\n[x](no.md)\n```\ncode\n```\n", "1. <div>\n   tick `\n[x](no.md) `\n",
            "<pre>\n```\n</pre>\n\n```bash\ncode\n```\n[x](no.md)\n```\n",
            "<div>\n>\n```\n</div>\n\n[x](no.md)\n\n```\ncode\n```\n",
            "- <pre>\n   x\n</pre>\n   ~~~ md\n\n   [x](no.md) text\n       ~~~ md\n   ~~~~~~\n",
            "    <b>x</b>\n<!--\n\n```\n-->\n   2. two words\n     [x](no.md) `\n\n```bash\n```\n",
            "- <!--\n  ```\n  -->\n  [x](no.md)\n  ```\n  code\n  ```\n",
            "> <!--\n> ```\n> -->\n> [x](no.md)\n> ```\n> code\n> ```\n", "<!--\na > b\n```\n-->\n[x](no.md)\n```\ncode\n```\n",
            # GitHub's parser pairs no more than 80 backticks, and not all that follow a stray one.
            # It reads a web address up to the next space.
            "`" * 81 + " [x](no.md) " + "`" * 81 + "\n", "a `` b `c` and `[x](no.md)`\n",
            "see http://e.x/` [x](no.md) ` and `more`\n", "see www.e.x/` [x](no.md) ` and `more`\n")
        # These kinds of HTML block end at their own closing mark, not at a blank line.
        bodies += tuple("%s\n\n```\n%s\n[x](no.md)\n```\ncode\n```\n" % kind for kind in (
            ("<pre>", "</pre>"), ("<script>", "</script>"), ("<style>", "</style>"), ("<textarea>", "</textarea>"),
            ("<?x", "?>"), ("<![CDATA[", "]]>"), ("<!X", ">")))
        for body, reported in zip(bodies, self.reported(bodies)):
            with self.subTest(body=body):
                self.assertTrue(reported)
        self.assertIn("SKILL.md: broken relative link 'no.md", self.verdict(body=bodies[0]))

    def test_unshipped_name_that_is_also_a_word(self):
        self.assertIn("OK", self.verdict(body="Write a handoff.\n"))
        self.assertIn("'handoff' lacks", self.verdict(body="Use `handoff` first.\n"))

    def test_python_encodings(self):
        self.write("skills/demo/bom.py", b"\xef\xbb\xbfprint(1)\n")
        self.write("skills/demo/cookie.py", b"# -*- coding: cp1252 -*-\nprint('\x93')\n")
        self.assertIn("OK", self.verdict())
        self.write("skills/demo/bad.py", b"print('\x93')\n")
        self.assertIn("skills/demo/bad.py: syntax check failed", self.verdict())

    def test_unreadable_files_are_named(self):
        for rel in ("skills/demo/references/r.md", "skills/demo/x.json", "README.md",
                    ".github/ISSUE_TEMPLATE/skill-report.yml"):
            with self.subTest(rel=rel):
                self.write(rel, b"\x93quoted\x94")
                self.assertIn(rel + ": not UTF-8", self.verdict())
        self.write("skills/other/SKILL.md", b"---\nname: other\ndescription: \x93\n---\n")
        self.assertIn("skills/other/SKILL.md: not UTF-8", self.verdict())
        os.remove(os.path.join(self.root, "README.md"))
        self.assertIn("README.md: cannot read", self.verdict())


if __name__ == "__main__":
    unittest.main()
