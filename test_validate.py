#!/usr/bin/env python3
"""Regression tests for validate.py: each case breaks a copy of the pack and expects a failure.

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


if __name__ == "__main__":
    unittest.main()
