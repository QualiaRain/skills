#!/usr/bin/env python3
"""Offline regression tests: python -m unittest discover -s this-directory."""
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import trigger_probe


class PreflightTests(unittest.TestCase):
    def preflight_with(self, stdout, stderr="", returncode=0):
        proc = Mock(returncode=returncode)
        proc.communicate.return_value = (stdout, stderr)
        proc.poll.return_value = returncode
        with patch.object(trigger_probe.subprocess, "Popen", return_value=proc):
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

    def test_hung_cli_is_stopped_with_its_children(self):
        # subprocess.run(timeout=) kills only claude.cmd and, on Windows, then waits with no limit
        # for the pipes that the real CLI behind it still holds.
        proc = Mock(returncode=None)
        proc.poll.return_value = None

        def communicate(timeout=None):
            self.assertIsNotNone(timeout, "an unbounded wait on a hung CLI")
            raise subprocess.TimeoutExpired("claude", timeout)
        proc.communicate.side_effect = communicate
        with patch.object(trigger_probe.subprocess, "Popen", return_value=proc), \
                patch.object(trigger_probe, "kill_tree") as kill_tree, \
                patch.object(trigger_probe, "neutral_cwd", return_value="."), \
                patch.object(trigger_probe, "claude_exe", return_value="claude"):
            ok, reason = trigger_probe.preflight(None)
        self.assertFalse(ok)
        self.assertIn("did not answer", reason)
        kill_tree.assert_called_once_with(proc)

    @unittest.skipUnless(os.name == "nt", "needs cmd.exe")
    def test_hung_cli_behind_a_real_cmd_shim_returns_on_time(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        shim = os.path.join(folder, "claude.cmd")
        with open(shim, "w") as fh:
            fh.write('@"%s" -c "import time; time.sleep(60)"\n' % sys.executable)
        start = time.time()
        with patch.object(trigger_probe, "claude_exe", return_value=shim), \
                patch.object(trigger_probe, "PREFLIGHT_TIMEOUT", 2):
            ok, _ = trigger_probe.preflight(None)
        self.assertFalse(ok)
        self.assertLess(time.time() - start, 30)


class ClaudeExeTests(unittest.TestCase):
    def claude_exe(self, os_name, found):
        with patch.object(trigger_probe.os, "name", os_name), \
                patch.object(trigger_probe.shutil, "which", side_effect=found.get):
            return trigger_probe.claude_exe()

    def test_windows_prefers_the_real_exe_over_the_npm_shim(self):
        found = {"claude": r"C:\npm\claude.CMD", "claude.exe": r"C:\bin\claude.exe"}
        self.assertEqual(self.claude_exe("nt", found), r"C:\bin\claude.exe")

    def test_windows_falls_back_to_the_shim(self):
        self.assertEqual(self.claude_exe("nt", {"claude": r"C:\npm\claude.CMD"}), r"C:\npm\claude.CMD")

    def test_elsewhere_plain_claude(self):
        self.assertEqual(self.claude_exe("posix", {"claude": "/usr/bin/claude"}), "/usr/bin/claude")


class ShimTests(unittest.TestCase):
    def test_batch_shim_detection(self):
        self.assertTrue(trigger_probe.batch_shim(r"C:\\npm\\claude.CMD"))
        self.assertFalse(trigger_probe.batch_shim(r"C:\\bin\\claude.exe"))
        self.assertFalse(trigger_probe.batch_shim(None))

    def test_flags_queries_cmd_would_reparse(self):
        evals = [{"query": "plain question"}, {"query": "compare A & B"},
                 {"query": "what is %PATH%"}, {"query": 'say "hi"'}]
        self.assertEqual(trigger_probe.unsafe_for_shim(evals), [2, 3, 4])

    def test_every_character_cmd_reparses_is_flagged(self):
        for ch in '&|<>^%!"\r\n':
            with self.subTest(ch=ch):
                self.assertEqual(trigger_probe.unsafe_for_shim([{"query": "a" + ch + "b"}]), [1])
        plain = "what's a (plain) question, really? #1 - 50/50; a+b=c"
        self.assertEqual(trigger_probe.unsafe_for_shim([{"query": plain}]), [])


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


class ConsultsSkillTests(unittest.TestCase):
    """Only the field that picks the target counts, and a Read must be inside the skill's folder."""

    def both_ways(self, tool, inp, name):
        """(verdict on the whole input, whether any streamed prefix already counted)."""
        text = json.dumps(inp)
        return (trigger_probe.consults_skill(tool, text, name),
                any(trigger_probe.consults_skill(tool, text[:n], name, complete=False)
                    for n in range(len(text) + 1)))

    def test_name_elsewhere_in_the_input_does_not_count(self):
        for tool, inp, name in (
                ("Skill", {"skill": "skill-creator", "args": "modelled on hook-engineering"}, "hook-engineering"),
                ("Skill", {"args": "like \"skill\": \"pdf\"", "skill": "other"}, "pdf"),
                ("Skill", {"skill": "data:analyze"}, "data"),
                ("Skill", {"skill": "hook-engineering"}, "hook"),
                ("Read", {"file_path": "/tmp/report.pdf"}, "pdf"),
                ("Read", {"file_path": "C:\\docs\\pdf"}, "pdf"),
                ("Read", {"file_path": "/s/hook-engineering/SKILL.md"}, "hook")):
            with self.subTest(inp=inp):
                self.assertEqual(self.both_ways(tool, inp, name), (False, False))

    def test_real_consults_count_whole_and_while_streaming(self):
        for tool, inp, name in (
                ("Skill", {"skill": "hook-engineering"}, "hook-engineering"),
                ("Skill", {"skill": "my-plugin:hook-engineering"}, "hook-engineering"),
                ("Skill", {"skill": "my-plugin:hook-engineering"}, "my-plugin:hook-engineering"),
                ("Skill", {"skill": "/pdf", "args": "report.pdf"}, "pdf"),
                ("Skill", {"args": "x", "skill": "pdf"}, "pdf"),
                ("Read", {"file_path": "/home/u/.claude/skills/pdf/SKILL.md"}, "pdf"),
                ("Read", {"file_path": "C:\\u\\.claude\\skills\\pdf\\references\\a.md"}, "pdf")):
            with self.subTest(inp=inp):
                self.assertEqual(self.both_ways(tool, inp, name), (True, True))


def event(**fields):
    return json.dumps(fields)


def stream(**fields):
    return event(type="stream_event", event=fields)


INIT = event(type="system", subtype="init")
MESSAGE_START = stream(type="message_start", message={})
THINKING = stream(type="content_block_start", content_block={"type": "thinking", "thinking": ""})
CLEAN_RESULT = event(type="result", subtype="success", is_error=False, result="hi")
PROSE_ANSWER = [INIT, MESSAGE_START,
                stream(type="content_block_start", content_block={"type": "text", "text": ""}),
                stream(type="content_block_delta", delta={"type": "text_delta", "text": "hi"}),
                stream(type="content_block_stop"), stream(type="message_stop"), CLEAN_RESULT]


def streamed_call(tool, inp, chunk=7):
    text = json.dumps(inp)
    return [INIT, MESSAGE_START,
            stream(type="content_block_start", content_block={"type": "tool_use", "name": tool, "input": {}})
            ] + [stream(type="content_block_delta",
                        delta={"type": "input_json_delta", "partial_json": text[i:i + chunk]})
                 for i in range(0, len(text), chunk)] + [stream(type="content_block_stop")]


def whole_call(tool, inp):
    return [INIT, event(type="assistant", message={"content": [
        {"type": "text", "text": "ok"}, {"type": "tool_use", "name": tool, "input": inp}]})]


class FakeProc:
    """Stands in for Popen: yields lines, then (with hang) stays open until killed."""
    pid = 4242

    def __init__(self, lines, hang=False, stderr=""):
        self.returncode = None
        self.killed = threading.Event()
        self.stdout = self.output(lines, hang)
        self.stderr = io.StringIO(stderr) if isinstance(stderr, str) else stderr

    def output(self, lines, hang):
        for line in lines:
            yield line + "\n"
        if hang:
            self.killed.wait(30)
        else:
            self.returncode = 0

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9
        self.killed.set()

    def wait(self, timeout=None):
        return self.returncode


class ProbeOnceTests(unittest.TestCase):
    def probe(self, lines, skill="hook-engineering", timeout=5, **proc):
        self.proc = FakeProc(lines, **proc)
        with patch.object(trigger_probe.subprocess, "Popen", return_value=self.proc) as self.popen, \
                patch.object(trigger_probe, "kill_tree", side_effect=lambda p: p.kill()) as self.kill_tree, \
                patch.object(trigger_probe, "claude_exe", return_value="claude"), \
                patch.object(trigger_probe, "neutral_cwd", return_value="/neutral"):
            return trigger_probe.probe_once("the query", skill, "m1", timeout)

    def assert_void(self, lines, reason, **kw):
        with self.assertRaises(trigger_probe.ProbeError) as cm:
            self.probe(lines, **kw)
        self.assertIn(reason, str(cm.exception))

    # A run that never showed its first action is void, never "did not trigger".

    def test_api_error_turn_is_void(self):
        text = "API Error: Rate limit reached"
        retry = event(type="system", subtype="api_retry", attempt=1, error="rate_limit")
        said = {"content": [{"type": "text", "text": text}]}
        result = event(type="result", subtype="success", is_error=True, result=text)
        self.assert_void([INIT, retry, event(type="assistant", error="rate_limit", message=said), result],
                         "rate_limit")
        self.assert_void([INIT, retry, event(type="assistant", message=said), result], text)

    def test_error_subtype_result_is_void(self):
        self.assert_void([INIT, MESSAGE_START, THINKING,
                          event(type="result", subtype="error_during_execution", errors=["it broke"])],
                         "it broke")

    def test_timeout_before_the_first_action_is_void(self):
        self.assert_void([INIT, MESSAGE_START, THINKING], "timed out", timeout=0.2, hang=True)

    def test_cli_that_dies_mid_turn_is_void(self):
        self.assert_void([INIT, MESSAGE_START, THINKING], "before its first action")

    def test_cli_that_never_answers_is_void_with_its_own_reason(self):
        expired = "Failed to authenticate: OAuth session expired"
        self.assert_void([expired], expired)
        self.assert_void([INIT, CLEAN_RESULT], expired, stderr="Warning: update available\n" + expired + "\n")
        self.assert_void([INIT, CLEAN_RESULT], "no model output")

    def test_late_stderr_still_gives_the_reason(self):
        late = (time.sleep(0.2) or "API unreachable\n" for _ in range(1))
        self.assert_void([INIT], "API unreachable", stderr=late)

    # Real negatives stay measurements.

    def test_prose_answer_is_a_valid_non_trigger(self):
        self.assertIs(self.probe(PROSE_ANSWER, stderr="Warning: update available\n"), False)
        no_partials = [INIT, event(type="assistant", message={"content": [{"type": "text", "text": "hi"}]}),
                       CLEAN_RESULT]
        self.assertIs(self.probe(no_partials), False)

    def test_acting_first_is_a_valid_non_trigger(self):
        for call in (streamed_call, whole_call):
            with self.subTest(call=call.__name__):
                self.assertIs(self.probe(call("Bash", {"command": "cat hook-engineering"}), hang=True), False)

    def test_consult_fires_and_stops_the_cli(self):
        for call in (streamed_call, whole_call):
            for tool, inp in (("Skill", {"skill": "my-plugin:hook-engineering"}),
                              ("Read", {"file_path": "/s/hook-engineering/SKILL.md"})):
                with self.subTest(call=call.__name__, tool=tool):
                    self.assertIs(self.probe(call(tool, inp), hang=True), True)
                    self.kill_tree.assert_called_once_with(self.proc)

    def test_other_targets_do_not_fire(self):
        for call in (streamed_call, whole_call):
            for tool, inp, skill in (
                    ("Skill", {"skill": "hook-engineering"}, "hook"),
                    ("Read", {"file_path": "/s/hook-engineering/SKILL.md"}, "hook"),
                    ("Skill", {"skill": "skill-creator", "args": "like hook-engineering"}, "hook-engineering"),
                    ("Read", {"file_path": "/tmp/report.pdf"}, "pdf")):
                with self.subTest(call=call.__name__, inp=inp, skill=skill):
                    self.assertIs(self.probe(call(tool, inp), skill=skill, hang=True), False)
        # a delta that ends exactly where the shorter name does
        one_by_one = streamed_call("Skill", {"skill": "hook-engineering"}, chunk=1)
        self.assertIs(self.probe(one_by_one, skill="hook", hang=True), False)

    def test_json_line_that_is_not_an_object_is_noise(self):
        call = streamed_call("Skill", {"skill": "hook-engineering"})
        for noise in ("null", "429", '"Error: overloaded"', "[]"):
            with self.subTest(noise=noise):
                self.assertIs(self.probe([noise] + call, hang=True), True)
        self.assert_void(['"Error: overloaded"'], "overloaded")

    def test_stderr_held_open_by_a_helper_does_not_delay_the_answer(self):
        release = threading.Event()
        self.addCleanup(release.set)

        class HeldOpen:
            def read(self):
                release.wait(10)
                return ""

            def __iter__(self):
                return iter(self.read, "")
        start = time.time()
        self.assertIs(self.probe(streamed_call("Skill", {"skill": "hook-engineering"}),
                                 hang=True, stderr=HeldOpen()), True)
        self.assertLess(time.time() - start, 5)

    def test_runs_in_the_neutral_cwd_without_claudecode(self):
        with patch.dict(os.environ, {"CLAUDECODE": "1"}):
            self.probe(PROSE_ANSWER)
        args, kw = self.popen.call_args
        self.assertEqual(kw["cwd"], "/neutral")
        self.assertNotIn("CLAUDECODE", kw["env"])
        self.assertEqual(args[0][:3], ["claude", "-p", "the query"])
        self.assertEqual(args[0][-2:], ["--model", "m1"])


GOOD = [{"query": "q%d" % i, "should_trigger": True} for i in (1, 2, 3)]


class EvalFileCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)

    def eval_file(self, content):
        path = os.path.join(self.folder, "eval.json")
        with open(path, "wb") as fh:
            fh.write(content if isinstance(content, bytes) else json.dumps(content).encode("utf-8"))
        return path


class NeutralCwdTests(EvalFileCase):
    def test_one_empty_dir_that_is_gone_after_the_run(self):
        code = ("import os, trigger_probe as t; d = t.neutral_cwd(); "
                "assert d == t.neutral_cwd() and os.listdir(d) == []; print(d)")
        env = dict(os.environ, TMPDIR=self.folder, TEMP=self.folder, TMP=self.folder)
        out = subprocess.run([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, text=True,
                             check=True, cwd=os.path.dirname(os.path.abspath(trigger_probe.__file__))).stdout
        self.assertIn("skilltrig-", out)
        self.assertEqual(os.listdir(self.folder), [])


class MainTests(EvalFileCase):
    def run_main(self, evals, *argv, **kw):
        """Exit code of main() (0 on a normal return); self.out, self.probed, self.preflight are set."""
        answer = kw.get("answer", True)
        self.probed = []
        lock = threading.Lock()

        def probe_once(query, skill_name, model, timeout):
            with lock:
                self.probed.append(query)
            result = answer(query) if callable(answer) else answer
            if isinstance(result, Exception):
                raise result
            return result

        path = evals if isinstance(evals, str) else self.eval_file(evals)
        buf = io.StringIO()
        with patch.object(trigger_probe, "probe_once", side_effect=probe_once), \
                patch.object(trigger_probe, "preflight", return_value=kw.get("preflight", (True, ""))) \
                as self.preflight, \
                patch.object(trigger_probe, "claude_exe", return_value=kw.get("exe", "claude")), \
                patch.object(sys, "argv", ["trigger_probe.py", "--eval-set", path, "--skill-name", "s"]
                             + list(argv)), redirect_stdout(buf):
            try:
                trigger_probe.main()
                code = 0
            except SystemExit as ex:
                code = ex.code
        self.out = buf.getvalue()
        return code

    def summary(self):
        return json.loads(self.out[self.out.index("\n{") + 1:])

    def assert_refused_free_of_charge(self, code, *words):
        self.assertIsInstance(code, str)
        for word in words:
            self.assertIn(word, code)
        self.assertEqual(self.probed, [])
        self.preflight.assert_not_called()

    def test_bad_entry_is_refused_by_number_before_any_session(self):
        for bad in ({"query": "q", "should-trigger": False}, {"query": "q", "should_trigger": "false"},
                    {"query": "q", "should_trigger": 1}, {"prompt": "q", "should_trigger": True},
                    {"query": " ", "should_trigger": True}, {"query": 5, "should_trigger": True}, "q"):
            with self.subTest(bad=bad):
                self.assert_refused_free_of_charge(self.run_main(GOOD + [bad]), "--eval-set", "entry 4")

    def test_bad_file_is_refused_before_any_session(self):
        utf16 = json.dumps(GOOD).encode("utf-16")
        for content in (b"\x81\x82 not json", utf16, b"{oops", {"evals": GOOD}, []):
            with self.subTest(content=content):
                self.assert_refused_free_of_charge(self.run_main(content), "--eval-set")
        self.assert_refused_free_of_charge(self.run_main(os.path.join(self.folder, "nope.json")), "nope.json")

    def test_bad_counts_are_refused_before_any_session(self):
        for flag in ("--runs", "--workers"):
            with self.subTest(flag=flag):
                self.assert_refused_free_of_charge(self.run_main(GOOD, flag, "0"), flag)
        self.assert_refused_free_of_charge(self.run_main(GOOD, "--only-id", "9"), "between 1 and 3")

    def test_good_eval_set_with_or_without_bom_runs_and_scores(self):
        evals = GOOD + [{"query": "caf\u00e9", "should_trigger": False}]
        text = json.dumps(evals, ensure_ascii=False)
        for encoding in ("utf-8", "utf-8-sig"):
            with self.subTest(encoding=encoding):
                self.assertEqual(self.run_main(text.encode(encoding), "--runs", "3"), 0)
                self.assertEqual(sorted(self.probed), sorted([e["query"] for e in evals] * 3))
                got = self.summary()
                self.assertEqual((got["passed"], got["total"], got["errors"], got["valid"]), (3, 4, 0, True))
                self.assertEqual([(r["id"], r["hits"], r["fired"], r["pass"]) for r in got["results"]],
                                 [(1, 3, True, True), (2, 3, True, True), (3, 3, True, True),
                                  (4, 3, True, False)])

    def test_only_id_keeps_the_eval_sets_numbering(self):
        self.assertEqual(self.run_main(GOOD, "--runs", "1", "--only-id", "3"), 0)
        self.assertEqual(self.probed, ["q3"])
        self.assertEqual([r["id"] for r in self.summary()["results"]], [3])

    def test_half_of_the_runs_is_fired_and_less_is_not(self):
        for hits, fired in (([True, False], True), ([True, False, False], False)):
            with self.subTest(hits=hits):
                left = list(hits)
                self.run_main(GOOD[:1], "--workers", "1", "--runs", str(len(hits)),
                              answer=lambda q: left.pop(0))
                row = self.summary()["results"][0]
                self.assertEqual((row["hits"], row["fired"]), (1, fired))

    def test_void_run_exits_3(self):
        def answer(query):
            return trigger_probe.ProbeError("boom") if query in ("q2", "q4") else True
        evals = GOOD + [{"query": "q4", "should_trigger": False}]
        self.assertEqual(self.run_main(evals, "--runs", "2", answer=answer), 3)
        self.assertIn("RESULTS VOID", self.out)
        got = self.summary()
        self.assertEqual((got["valid"], got["errors"], got["first_error"]), (False, 4, "boom"))
        self.assertEqual([r["errors"] for r in got["results"]], [0, 2, 0, 2])
        # Nor is a failed run a "did not fire", which for q4 would be a pass.
        self.assertEqual([(r["fired"], r["pass"]) for r in got["results"]], [(True, True), (None, None)] * 2)
        self.assertEqual((got["passed"], self.out.count("[PASS]"), self.out.count("[VOID]")), (2, 2, 2))

    def test_low_score_is_a_measurement_and_exits_0(self):
        self.assertEqual(self.run_main(GOOD, "--runs", "1", answer=False), 0)
        self.assertNotIn("RESULTS VOID", self.out)
        self.assertEqual((self.summary()["valid"], self.summary()["passed"]), (True, 0))

    def test_failed_preflight_exits_2_and_probes_nothing(self):
        self.assertEqual(self.run_main(GOOD, preflight=(False, "login expired")), 2)
        self.assertIn("PREFLIGHT FAILED", self.out)
        self.assertIn("login expired", self.out)
        self.assertEqual(self.probed, [])

    def test_interrupt_drops_the_queued_probes(self):
        self.addCleanup(trigger_probe._STOP.clear)
        with patch.object(trigger_probe, "as_completed", side_effect=KeyboardInterrupt):
            code = self.run_main(GOOD, "--workers", "1", answer=lambda q: time.sleep(0.1) or True)
        self.assertEqual(code, 130)
        self.assertLess(len(self.probed), 9)
        self.assertNotIn('"valid"', self.out)

    def test_runs_of_one_query_use_the_idle_workers(self):
        together = threading.Barrier(3)

        def answer(query):
            try:
                together.wait(timeout=2)
            except threading.BrokenBarrierError:
                return False
            return True
        self.run_main(GOOD, "--only-id", "1", "--runs", "3", "--workers", "6", answer=answer)
        self.assertEqual(self.summary()["results"][0]["hits"], 3)

    def test_workers_is_still_the_ceiling(self):
        lock, state = threading.Lock(), {"now": 0, "peak": 0}

        def answer(query):
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.02)
            with lock:
                state["now"] -= 1
            return True
        self.run_main(GOOD, "--runs", "4", "--workers", "2", answer=answer)
        self.assertEqual((len(self.probed), state["peak"]), (12, 2))

    def test_shim_refuses_unsafe_queries_by_their_own_number(self):
        evals = GOOD[:2] + [{"query": "compare A & B", "should_trigger": False}]
        shim = r"C:\npm\claude.cmd"
        for argv in ((), ("--only-id", "3")):
            with self.subTest(argv=argv):
                self.assert_refused_free_of_charge(self.run_main(evals, *argv, exe=shim),
                                                   "batch shim", "(evals 3)")

    def test_shim_runs_plain_queries_and_the_exe_runs_any(self):
        evals = GOOD[:2] + [{"query": "compare A & B", "should_trigger": False}]
        for exe, argv, expected in ((r"C:\npm\claude.cmd", ("--only-id", "2"), ["q2"]),
                                    (r"C:\bin\claude.exe", (), ["compare A & B", "q1", "q2"])):
            with self.subTest(exe=exe):
                self.assertEqual(self.run_main(evals, "--runs", "1", *argv, exe=exe), 0)
                self.assertEqual(sorted(self.probed), expected)


FAKE_CLAUDE = """#!%s
import os, sys, time
with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write("launch\\n")
if "--output-format" not in sys.argv:
    print("READY")
    sys.exit()
sys.stderr.write("x" * int(os.environ["FAKE_STDERR"]) + "\\n")
sys.stderr.flush()
time.sleep(float(os.environ["FAKE_SLEEP"]))
print(%r)
"""


@unittest.skipUnless(os.name == "posix", "the fake claude is a #! script")
class FakeCliTests(EvalFileCase):
    """The whole script against a fake `claude` that is first on PATH; the real CLI is never reached."""

    def start(self, lines, sleep=0, stderr=0, runs=3, query="q%d", **env_extra):
        fake = os.path.join(self.folder, "claude")
        with open(fake, "w") as fh:
            fh.write(FAKE_CLAUDE % (sys.executable, "\n".join(lines)))
        os.chmod(fake, 0o755)
        self.log = os.path.join(self.folder, "log")
        env = dict(os.environ, PATH=self.folder + os.pathsep + os.environ.get("PATH", ""),
                   TMPDIR=self.folder, FAKE_LOG=self.log, FAKE_SLEEP=str(sleep), FAKE_STDERR=str(stderr), **env_extra)
        path = self.eval_file([{"query": query % i, "should_trigger": False} for i in range(4)])
        script = os.path.abspath(trigger_probe.__file__)
        proc = subprocess.Popen(
            [sys.executable, script, "--eval-set", path, "--skill-name", "hook-engineering",
             "--runs", str(runs), "--workers", "2", "--timeout", "8"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
            # a runner started in the background ignores SIGINT, and a child would inherit that
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler))
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.kill)
        return proc

    def launches(self):
        try:
            with open(self.log) as fh:
                return len(fh.readlines())
        except OSError:
            return 0

    def test_full_run_launches_every_probe(self):
        proc = self.start(PROSE_ANSWER)
        out, _ = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("Results: 4/4 passed", out)
        self.assertIn('"valid": true', out)
        self.assertEqual(self.launches(), 13)  # 1 preflight + 4 x 3

    def test_results_are_printed_on_a_terminal_that_lacks_a_letter(self):
        proc = self.start(PROSE_ANSWER, runs=1, query="q%d \u2192", PYTHONIOENCODING="ascii", PYTHONUTF8="0")
        out, _ = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("q3 \\u2192", out)
        self.assertIn("Results: 4/4 passed", out)

    def test_ctrl_c_stops_running_and_queued_probes(self):
        proc = self.start(PROSE_ANSWER, sleep=7)
        deadline = time.time() + 30
        while self.launches() < 3 and time.time() < deadline:
            time.sleep(0.05)
        proc.send_signal(signal.SIGINT)
        out, _ = proc.communicate(timeout=6)
        self.assertEqual(proc.returncode, 130, out)
        self.assertNotIn('"valid"', out)
        self.assertLessEqual(self.launches(), 5)  # at most one more per worker; the full run is 13

    def test_noisy_stderr_does_not_block_the_cli(self):
        proc = self.start(streamed_call("Skill", {"skill": "hook-engineering"}), stderr=200000, runs=1)
        out, _ = proc.communicate(timeout=60)
        self.assertIn('"errors": 0', out)
        self.assertEqual(out.count("1/1 fired=True"), 4, out)


if __name__ == "__main__":
    unittest.main()
