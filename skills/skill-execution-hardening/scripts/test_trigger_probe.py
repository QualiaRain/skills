#!/usr/bin/env python3
"""Offline regression tests: python -m unittest discover -s this-directory."""
import subprocess
import unittest
from unittest.mock import patch

import trigger_probe


class PreflightTests(unittest.TestCase):
    def preflight_with(self, stdout, stderr="", returncode=0):
        result = subprocess.CompletedProcess([], returncode, stdout, stderr)
        with patch.object(trigger_probe.subprocess, "run", return_value=result):
            with patch.object(trigger_probe, "neutral_cwd", return_value="."), \
                    patch.object(trigger_probe, "claude_exe", return_value="claude"):
                return trigger_probe.preflight(None)

    def test_accepts_ready_stdout(self):
        for answer in ("READY", "ready\n", "\nREADY\n", "READY.", "**READY**"):
            with self.subTest(answer=answer):
                self.assertEqual(self.preflight_with(answer), (True, ""))

    def test_benign_stderr_does_not_hide_ready_answer(self):
        self.assertEqual(
            self.preflight_with("READY\n", "Warning: update available\n"),
            (True, ""),
        )

    def test_rejects_nonzero_exit_even_with_ready_stdout(self):
        ok, _ = self.preflight_with("READY\n", returncode=1)
        self.assertFalse(ok)

    def test_stderr_cannot_supply_ready_answer(self):
        ok, reason = self.preflight_with("", "Error: model is not READY\n")
        self.assertFalse(ok)
        self.assertIn("model is not READY", reason)

    def test_missing_cli_is_reported_before_running(self):
        with patch.object(trigger_probe, "claude_exe", return_value=None):
            ok, reason = trigger_probe.preflight(None)
        self.assertFalse(ok)
        self.assertIn("not on PATH", reason)

    def test_rejects_ready_substring_in_unrelated_output(self):
        for output in ("Already running", "Model is not ready"):
            with self.subTest(output=output):
                ok, reason = self.preflight_with(output)
                self.assertFalse(ok)
                self.assertEqual(reason, output)


class ShimTests(unittest.TestCase):
    def test_batch_shim_detection(self):
        self.assertTrue(trigger_probe.batch_shim(r"C:\\npm\\claude.CMD"))
        self.assertFalse(trigger_probe.batch_shim(r"C:\\bin\\claude.exe"))
        self.assertFalse(trigger_probe.batch_shim(None))

    def test_flags_queries_cmd_would_reparse(self):
        evals = [{"query": "plain question"}, {"query": "compare A & B"},
                 {"query": "what is %PATH%"}, {"query": 'say "hi"'}]
        self.assertEqual(trigger_probe.unsafe_for_shim(evals), [2, 3, 4])


class NamesSkillTests(unittest.TestCase):
    def test_exact_name_in_skill_and_read_inputs(self):
        for text in ('{"skill": "hook-engineering"}', '{"skill":"my-plugin:hook-engineering"}',
                     '{"file_path": "/home/u/.claude/skills/hook-engineering/SKILL.md"}',
                     "hook-engineering"):
            with self.subTest(text=text):
                self.assertTrue(trigger_probe.names_skill(text, "hook-engineering"))

    def test_neighbouring_names_do_not_count(self):
        for name in ("hook", "engineering", "hook-eng"):
            with self.subTest(name=name):
                self.assertFalse(trigger_probe.names_skill('{"skill": "hook-engineering"}', name))

    def test_partial_input_waits_for_a_delimiter(self):
        self.assertFalse(trigger_probe.names_skill('{"skill": "hook', "hook", complete=False))
        self.assertTrue(trigger_probe.names_skill('{"skill": "hook"', "hook", complete=False))
        self.assertTrue(trigger_probe.names_skill('{"skill": "hook', "hook"))


if __name__ == "__main__":
    unittest.main()
