#!/usr/bin/env python3
"""Regression tests for validate.py.

ValidateTest breaks a copy of the real pack once per check and expects a failure. InputFormsTest
feeds a one-skill pack the forms a skill can be written in: valid ones must pass, and broken ones
next to them must still fail.

Usage: python3 -m unittest test_validate
"""
import os, re, shutil, subprocess, sys, tempfile, unittest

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

    def write(self, rel, data):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)

    def test_crlf_shell_script(self):
        self.write(os.path.join("skills", "gh-comment-watch", "scripts", "crlf.sh"), b"#!/bin/sh\r\necho hi\r\n")
        self.assertFails("crlf.sh: has CRLF line endings")

    def test_non_ascii_ps1_needs_bom(self):
        rel = os.path.join("skills", "gh-comment-watch", "x.ps1")
        self.write(rel, "Write-Host '\u2014'\r\n".encode("utf-8"))
        self.assertFails("x.ps1: non-ASCII text without a UTF-8 BOM")
        self.write(rel, b"\xef\xbb\xbf" + "Write-Host '\u2014'\r\n".encode("utf-8"))
        self.assertEqual(self.run_validate().returncode, 0)
        self.write("install.ps1", "# caf\u00e9\r\n".encode("utf-8"))  # the pack's own root scripts too
        self.assertFails("install.ps1: non-ASCII text without a UTF-8 BOM")

    def test_missing_feedback_heading(self):
        p = os.path.join(self.root, SKILL)
        text = open(p, encoding="utf-8").read()
        text, n = re.subn(r"^(#+[ \t]+)Feedback", r"\1Notes", text, flags=re.M | re.I)
        self.assertTrue(n)
        open(p, "w", encoding="utf-8").write(text)
        self.assertFails('no "Feedback" heading')

    def test_named_script_missing(self):
        self.append(SKILL, "\nRun `python scripts/not_there.py` first.\n")
        self.assertFails("names 'scripts/not_there.py', which is not in the skill")

    def test_test_file_not_run_by_ci(self):
        self.write(os.path.join("skills", "gh-comment-watch", "scripts", "test_orphan.py"), b"")
        self.assertFails("test_orphan.py: not run by any workflow")

    def test_virtualenv_tests_are_ignored(self):
        self.write(os.path.join("myenv", "pyvenv.cfg"), b"home = /usr\n")
        self.write(os.path.join("myenv", "lib", "test_thirdparty.py"), b"")
        self.write(os.path.join("venv", "test_other.py"), b"")
        r = self.run_validate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    EVALS = os.path.join("skills", "gh-comment-watch", "evals", "trigger-evals.json")

    def test_every_skill_ships_trigger_evals(self):
        for name in os.listdir(os.path.join(HERE, "skills")):
            if os.path.isfile(os.path.join(HERE, "skills", name, "SKILL.md")):
                self.assertTrue(os.path.isfile(os.path.join(HERE, "skills", name, "evals", "trigger-evals.json")), name)

    def test_trigger_evals_schema(self):
        import json
        pos = {"query": "watch this PR", "should_trigger": True}
        neg = {"query": "list my repos", "should_trigger": False}
        for data, problem in (
                ("[", "invalid JSON"),
                (json.dumps({"query": "x", "should_trigger": True}), "trigger evals must be a non-empty JSON list"),
                ("[]", "trigger evals must be a non-empty JSON list"),
                (json.dumps([pos, "watch it"]), "case 2 is not an object"),
                (json.dumps([pos, {"prompt": "x", "should_trigger": False}]), "case 2: 'query' must be"),
                (json.dumps([pos, {"query": "x", "should_trigger": "false"}]), "case 2: 'should_trigger' must be"),
                (json.dumps([pos, {"query": "x", "expected": False}]), "case 2: 'should_trigger' must be"),
                (json.dumps([pos, {"query": "  ", "should_trigger": False}]), "case 2: 'query' must be"),
                (json.dumps([pos]), "no should-not-trigger case"),
                (json.dumps([neg]), "no should-trigger case"),
                (json.dumps([pos, neg, {"query": "Watch  this PR", "should_trigger": True}]), "case 3: duplicate query"),
                (json.dumps([pos, {"query": "fix A & B", "should_trigger": False}]), "case 2: query contains '&'"),
                (json.dumps([pos, {"query": "say \"hi\"", "should_trigger": False}]), "case 2: query contains '\"'"),
                (json.dumps([pos, {"query": "is <tag> ok", "should_trigger": False}]), "case 2: query contains '<'"),
                (json.dumps([pos, {"query": "100% done", "should_trigger": False}]), "case 2: query contains '%'"),
                (json.dumps([pos, {"query": "done!", "should_trigger": False}]), "case 2: query contains '!'"),
                (json.dumps([pos, {"query": "a | b", "should_trigger": False}]), "case 2: query contains '|'"),
                (json.dumps([pos, {"query": "line one\nline two", "should_trigger": False}]), "case 2: query contains '\\n'")):
            with self.subTest(data=data):
                self.write(self.EVALS, data.encode("utf-8"))
                self.assertFails(self.EVALS.replace(os.sep, "/") + ": " + problem)

    def test_trigger_evals_valid_forms(self):
        # Non-ASCII, apostrophes, ? and $ are fine; so is another JSON file in evals/ that is not a list.
        self.write(self.EVALS, '[{"query": "it\'s showing \u00e2\u20ac\u201d, why? $_ too", "should_trigger": true},'
                               ' {"query": "list my repos", "should_trigger": false}]'.encode("utf-8"))
        self.write(os.path.join("skills", "gh-comment-watch", "evals", "other.json"), b'{"a": 1}')
        r = self.run_validate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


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

    def verdict(self, fm=NAME + "description: Watch.", body="", env=None, feedback=True):
        # Every skill needs a Feedback heading; put it first so it is outside any fence in `body`.
        self.write("skills/demo/SKILL.md", "---\n" + fm + "\n---\n" + ("## Feedback\n" if feedback else "") + body)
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
                   self.NAME + "description: Watch.\nwhen_to_use: Use when a thread changes.\nlicense : MIT",
                   self.NAME + "description: Watch.\ncompatibility: Needs gh\ndisable-model-invocation: true",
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

    def test_unknown_keys_warn_but_pass(self):
        fm = self.NAME + 'description: Watch.\ni18n: true\nfoo.bar: 1\n"a:b": 2\nallowed_tools: Read\nlicense : MIT'
        for reader, env in self.envs.items():
            with self.subTest(reader=reader):
                out = self.verdict(fm, env=env)
                self.assertTrue(out.endswith("OK: 1 skills valid. 4 warning(s).\n"), out)
                self.assertIn("unknown frontmatter key 'i18n'", out)
                self.assertIn("unknown frontmatter key 'a:b'", out)
                self.assertIn("unknown frontmatter key 'allowed_tools'; did you mean 'allowed-tools'?", out)
                out = self.verdict(self.NAME + "description: Watch.\nwhen-to-use: x", env=env)
                self.assertIn("did you mean 'when_to_use'?", out)

    def test_length_warnings(self):
        out = self.verdict(body="line\n" * 496)  # 501 lines in all
        self.assertIn("501 lines; keep SKILL.md under 500", out)
        self.assertIn("OK", out)
        self.assertEqual(self.verdict(body="line\n" * 495), "OK: 1 skills valid.\n")
        fm = self.NAME + "description: %s\nwhen_to_use: %s" % ("d" * 1000, "w" * 537)
        for reader, env in self.envs.items():
            with self.subTest(reader=reader):
                out = self.verdict(fm, env=env)
                self.assertIn("description + when_to_use is 1537 chars", out)
                self.assertIn("OK", out)
                self.assertEqual(self.verdict(fm[:-1], env=env), "OK: 1 skills valid.\n")

    def test_compatibility_limit(self):
        for reader, env in self.envs.items():
            with self.subTest(reader=reader):
                self.assertIn("compatibility is 501 chars", self.verdict(self.NAME + "description: W.\ncompatibility: " + "x" * 501, env=env))

    def test_feedback_heading(self):
        self.assertIn('no "Feedback" heading', self.verdict(feedback=False, body="Feedback welcome.\n"))
        self.assertIn('no "Feedback" heading', self.verdict(feedback=False, body="```\n## Feedback\n```\n"))
        self.assertEqual(self.verdict(feedback=False, body="# Watch\n\n### feedback (optional)\n"), "OK: 1 skills valid.\n")

    def test_named_bundled_files(self):
        self.write("skills/demo/scripts/run.py", "print(1)\n")
        self.write("skills/other/SKILL.md", "---\nname: other\ndescription: O.\n---\n## Feedback\n")
        self.write("skills/other/scripts/probe.py", "print(1)\n")
        self.write("README.md", "`demo` `other`")
        for body in ("Run `python scripts/run.py`.\n", "```\npython scripts/run.py --x\n```\n",
                     "Use `other`'s `scripts/probe.py`.\n", "See ~/.claude/scripts/x.py and $HOME/scripts/y.sh.\n",
                     "Keep references/applies short.\n"):
            with self.subTest(body=body):
                self.assertEqual(self.verdict(body=body), "OK: 2 skills valid.\n")
        for body in ("Run scripts/gone.py.\n", "```\npwsh scripts/gone.ps1\n```\n", "Read `references/gone.md`.\n",
                     "Use `scripts/probe.py`.\n", "Use `another`'s `scripts/probe.py`.\n"):
            with self.subTest(body=body):
                self.assertIn("which is not in the skill", self.verdict(body=body))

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
