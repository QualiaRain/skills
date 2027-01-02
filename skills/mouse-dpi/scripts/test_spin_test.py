#!/usr/bin/env python3
"""Offline tests for spin_test.py: python -m unittest test_spin_test.

spin_test.py is Windows-only (SendInput) and refuses to import elsewhere, so it
is imported here with sys.platform reading "win32" and a fake user32 in place of
ctypes.WinDLL. Nothing is ever injected: SendInput is a mock that records calls.
"""
import contextlib
import ctypes
import importlib
import io
import sys
import unittest
from unittest import mock

import sens_calc


def import_spin_test():
    fake_user32 = mock.MagicMock(name="user32")
    fake_user32.SendInput.return_value = 1
    sys.modules.pop("spin_test", None)
    with mock.patch.object(sys, "platform", "win32"), \
            mock.patch.object(ctypes, "WinDLL", create=True, return_value=fake_user32):
        mod = importlib.import_module("spin_test")
    sys.modules.pop("spin_test", None)
    return mod


S = import_spin_test()


class Run:
    def __init__(self, argv, send_result=1):
        self.user32 = mock.MagicMock(name="user32")
        self.user32.SendInput.return_value = send_result
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(S, "user32", self.user32), \
                mock.patch.object(S.ctypes, "get_last_error", create=True, return_value=87), \
                mock.patch.object(S.time, "sleep") as self.sleep, \
                mock.patch.object(sys, "argv", ["spin_test.py", *argv]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                self.rc = S.main()
            except SystemExit as exc:  # argparse errors
                self.rc = exc.code
        self.out, self.err = out.getvalue(), err.getvalue()

    @property
    def dxs(self):
        return [c.args[1]._obj.u.mi.dx for c in self.user32.SendInput.call_args_list]

    @property
    def last(self):
        return self.out.strip().splitlines()[-1]


class ConsentGateTests(unittest.TestCase):
    def test_dry_run_injects_nothing(self):
        r = Run(["--game", "source", "--sens", "1.5", "--dry-run"])
        self.assertEqual(r.rc, 0)
        self.assertEqual(r.last, "VERDICT: dry run - plan built, nothing injected")
        r.user32.SendInput.assert_not_called()
        r.sleep.assert_not_called()

    def test_dry_run_wins_even_with_yes(self):
        r = Run(["--counts", "100", "--dry-run", "--yes"])
        self.assertEqual(r.rc, 0)
        r.user32.SendInput.assert_not_called()

    def test_no_yes_refuses_and_injects_nothing(self):
        r = Run(["--counts", "2667"])
        self.assertEqual(r.rc, 2)
        self.assertEqual(r.last, "VERDICT: refusing to inject without --yes")
        r.user32.SendInput.assert_not_called()

    def test_kernel_anticheat_game_is_refused_even_with_yes(self):
        for game in ("valorant", "val", "arcraiders", "arc", "ARC Raiders"):
            for flag in ("--yes", "--dry-run"):
                with self.subTest(game=game, flag=flag):
                    r = Run(["--game", game, "--sens", "0.3", "--delay", "0", flag])
                    self.assertEqual(r.rc, 2)
                    self.assertTrue(r.last.startswith("VERDICT: refusing"), r.last)
                    self.assertNotIn("plan ", r.out)
                    r.user32.SendInput.assert_not_called()

    def test_list_injects_nothing(self):
        r = Run(["--list"])
        self.assertEqual(r.rc, 0)
        self.assertIn(f"{len(sens_calc.FORMULAS)} built-in formulas", r.last)
        r.user32.SendInput.assert_not_called()


class InjectionTests(unittest.TestCase):
    def test_counts_split_into_steps_plus_remainder(self):
        r = Run(["--counts", "105", "--step", "20", "--delay", "0", "--yes"])
        self.assertEqual(r.rc, 0)
        self.assertEqual(r.dxs, [20] * 5 + [5])
        self.assertIn("injected 105 counts", r.last)

    def test_negative_counts_turn_left(self):
        r = Run(["--counts", "-45", "--step", "20", "--delay", "0", "--yes"])
        self.assertEqual(r.rc, 0)
        self.assertEqual(r.dxs, [-20, -20, -5])
        self.assertIn("injected -45 counts", r.last)
        self.assertIn("turning left", r.out)

    def test_exact_multiple_has_no_remainder_event(self):
        r = Run(["--counts", "40", "--step", "20", "--delay", "0", "--yes"])
        self.assertEqual(r.dxs, [20, 20])

    def test_countdown_sleeps_once_per_second(self):
        r = Run(["--counts", "1", "--delay", "3", "--interval-ms", "0", "--yes"])
        self.assertEqual([c.args[0] for c in r.sleep.call_args_list[:3]], [1, 1, 1])

    def test_sendinput_rejection_fails(self):
        r = Run(["--counts", "50", "--delay", "0", "--yes"], send_result=0)
        self.assertEqual(r.rc, 2)
        self.assertIn("SendInput rejected after 0 counts", r.last)
        self.assertEqual(r.user32.SendInput.call_count, 1)

    def test_formula_derives_one_full_turn(self):
        dpc = sens_calc.FORMULAS["source"][0](1.5)
        want = int(round(360.0 / dpc))
        r = Run(["--game", "source", "--sens", "1.5", "--delay", "0", "--yes"])
        self.assertEqual(r.rc, 0)
        self.assertEqual(sum(r.dxs), want)

    def test_linear_k_and_turns(self):
        r = Run(["--k", "0.022", "--sens", "2", "--turns", "2", "--dry-run"])
        self.assertEqual(r.rc, 0)
        self.assertIn(f"= {int(round(360 / 0.044 * 2))} counts", r.out)


class ArgumentTests(unittest.TestCase):
    def assertArgError(self, argv, needle):
        r = Run(argv)
        self.assertEqual(r.rc, 2)
        self.assertIn(needle, r.err)
        r.user32.SendInput.assert_not_called()

    def test_counts_with_formula_rejected(self):
        self.assertArgError(["--counts", "10", "--game", "source", "--sens", "1", "--yes"],
                            "--counts already says")

    def test_game_and_k_rejected(self):
        self.assertArgError(["--game", "source", "--k", "0.02", "--sens", "1"], "pick one")

    def test_needs_counts_or_formula(self):
        self.assertArgError(["--yes"], "give --counts")
        self.assertArgError(["--game", "source", "--yes"], "give --counts")

    def test_step_must_be_positive(self):
        self.assertArgError(["--counts", "10", "--step", "0", "--yes"], "--step must be")

    def test_bad_pause_rejected_before_injecting(self):
        for flag in ("--interval-ms", "--delay"):
            for value in ("-5", "nan", "inf"):
                for mode in ("--yes", "--dry-run"):
                    with self.subTest(flag=flag, value=value, mode=mode):
                        self.assertArgError(["--counts", "100", f"{flag}={value}", mode], flag)

    def test_zero_pause_is_legal(self):
        r = Run(["--counts", "100", "--delay", "0", "--interval-ms", "0", "--yes"])
        self.assertEqual(r.rc, 0)
        self.assertEqual(r.dxs, [20] * 5)

    def test_zero_counts_rejected(self):
        self.assertArgError(["--counts", "0", "--yes"], "non-zero")

    def test_non_positive_deg_per_count_rejected(self):
        self.assertArgError(["--k", "0", "--sens", "1", "--yes"], "non-positive")

    def test_unknown_game(self):
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()):
            S.deg_per_count("nosuchgame", None, 1.0)
        self.assertIn("unknown game", str(cm.exception.code))

    def test_out_of_range_sens_is_noted_not_refused(self):
        key = next(k for k, v in sens_calc.FORMULAS.items() if v[3][1] is not None)
        hi = sens_calc.FORMULAS[key][3][1]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            _dpc, label = S.deg_per_count(key, None, hi * 10)
        self.assertIn("outside", out.getvalue())
        self.assertTrue(label.startswith(key))


if __name__ == "__main__":
    unittest.main()
