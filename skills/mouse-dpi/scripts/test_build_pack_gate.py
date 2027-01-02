#!/usr/bin/env python3
"""Tests for the frontmatter gate inside tools/build-pack.ps1.

    python -m unittest test_build_pack_gate        (needs PyYAML)

The gate is a Python script in a PowerShell here-string; it is lifted out of the
.ps1 and run on its own, so no PowerShell is needed. The rest of build-pack.ps1 is
covered by tests/powershell/mouse-dpi.Tests.ps1.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

try:
    import yaml  # noqa: F401
except ImportError:
    yaml = None

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@unittest.skipUnless(yaml, "needs PyYAML")
class FrontmatterGateTests(unittest.TestCase):
    def gate(self, text=None):
        with open(os.path.join(SKILL_DIR, "tools", "build-pack.ps1"), encoding="utf-8-sig") as f:
            script = re.search(r"\$py = @'\n(.*?)\n'@", f.read(), re.S).group(1)
        path = os.path.join(SKILL_DIR, "SKILL.md")
        if text is not None:
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            path = os.path.join(tmp.name, "SKILL.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        return subprocess.run([sys.executable, "-", path], input=script,
                              capture_output=True, text=True)

    def described(self, description):
        return self.gate(f"---\nname: mouse-dpi\ndescription: {description}\n---\n\n# Body\n")

    def test_dashes_inside_the_description_do_not_cut_it(self):
        text = "a" * 250 + " --- see notes"
        r = self.described(text)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"description={len(text)} chars", r.stdout)

    def test_quoted_and_continued_descriptions_pass(self):
        for text, length in (('"' + "a" * 250 + ' \\"hi\\""', 255),
                             ("'" + "a" * 250 + " it''s'", 255),
                             ("a" * 250 + "\n  more text", 260)):
            with self.subTest(text=text[-12:]):
                r = self.described(text)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(f"description={length} chars", r.stdout)

    def test_comment_mark_that_cuts_the_description_still_fails(self):
        for text in ("a" * 250 + " # lost", "a" * 250 + "\n  more # lost"):
            with self.subTest(text=text[-12:]):
                self.assertIn("description truncated", self.described(text).stderr)

    def test_the_shipped_skill_passes(self):
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("FRONTMATTER GATE PASS: name=mouse-dpi", r.stdout)


if __name__ == "__main__":
    unittest.main()
