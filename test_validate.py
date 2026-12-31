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
                   self.NAME + 'description: "%s"' % ('\\"' * 1024)):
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
                            ("description: Watch.", "does not match folder")):
            for reader, env in self.envs.items():
                with self.subTest(fm=fm[:90], reader=reader):
                    self.assertIn(problem, self.verdict(fm, env=env))

    def test_code_that_looks_like_a_link(self):
        for body in ("```powershell\n[int]($a/2)\n```\n", "~~~md\n[x](no.md)\n```\n[x](no.md)\n~~~\n",
                     "````md\n```\n[x](no.md)\n```\n[x](no.md)\n````\n", "- a\n  ```\n  [x](no.md)\n  ```\n",
                     "1. ```bash\n   [x](no.md)\n   ```\n", "> ```\n> [x](no.md)\n> ```\n",
                     "Write `[text](url)` or ``[a](`b`)``.\n", "Write `[text]\n(url) [x](no.md)` here.\n",
                     "[a]`x`(no.md)\n", "[ok](real.md) [ok](real.md#x) [up](#x) [web](https://a.b/#c)\n"):
            with self.subTest(body=body):
                self.assertEqual(self.verdict(body=body), "OK: 1 skills valid.\n")
                self.write("skills/demo/references/r.md", body.replace("real.md", "../real.md"))
                self.assertEqual(self.verdict(), "OK: 1 skills valid.\n")

    def test_broken_link_next_to_code(self):
        for body in ("```\ncode\n```\n[x](no.md)\n", "1. ```bash\n   npm i\n   ```\n\n[x](no.md)\n\n```\ncode\n```\n",
                     "````\n```\n````\n[x](no.md)\n", "```\n~~~\n```\n[x](no.md)\n",
                     "```\nnever closed\n\n[x](no.md)\n", "```\n- ```\n```\n[x](no.md)\n\n```\ncode\n```\n",
                     "`a` [x](no.md) `b`\n", "[`code`](no.md)\n", "`git\nstatus` [x](no.md) `b`\n",
                     "a stray ` here\n\n[x](no.md) `b`\n", "- a stray `\n- [x](no.md) `b`\n",
                     "\\` [x](no.md) \\`\n", "[x](no.md#part)\n"):
            with self.subTest(body=body):
                self.assertIn("broken relative link 'no.md", self.verdict(body=body))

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
