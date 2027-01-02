#!/usr/bin/env python3
"""Offline solver regressions: python -m unittest discover -s this-directory."""
import re
import subprocess
import sys
import unittest

import sens_calc


class SolverTests(unittest.TestCase):
    def test_cli_rejects_target_slower_than_minecraft_minimum(self):
        result = subprocess.run(
            [sys.executable, sens_calc.__file__, "--dpi", "800", "--game",
             "minecraft", "--target-cm360", "200"],
            capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("VERDICT: SET", result.stdout)
        self.assertIn("VERDICT: OUT OF RANGE", result.stdout)

    def test_minecraft_target_slower_than_slider_minimum_names_a_dpi_that_works(self):
        for dpi, target, want in (("3200", "30", "3175"), ("1600", "60", "1587")):
            with self.subTest(dpi=dpi, target=target):
                argv = ["--game", "minecraft", "--target-cm360", target]
                rc, output = sens_calc.run_capture(["--dpi", dpi, *argv])
                self.assertEqual(rc, 3)
                last = output.strip().splitlines()[-1]
                self.assertTrue(last.startswith("VERDICT: OUT OF RANGE"), last)
                advised = re.search(r"DPI to about (\d+)", last).group(1)
                self.assertEqual(advised, want)
                rc, output = sens_calc.run_capture(["--dpi", advised, *argv])
                self.assertEqual(rc, 0, output)

    def test_target_exactly_at_an_end_of_the_slider(self):
        for game, (fn, _, _, ends, _) in sens_calc.FORMULAS.items():
            for end in ends:
                if not end or fn(end) <= 0:
                    continue
                for dpi in range(400, 6401, 300):
                    with self.subTest(game=game, end=end, dpi=dpi):
                        target = sens_calc.cm360(dpi, fn(end))
                        rc, out = sens_calc.run_capture(["--game", game, "--dpi", str(dpi), "--target-cm360", repr(target)])
                        self.assertEqual(rc, 0, out)
                        self.assertNotIn("outside", out)

    def test_dpi_advised_for_a_target_outside_the_slider_works(self):
        for game, dpi, target in (("arc", "400", "25"), ("arc", "400", "24.7"), ("arc", "3200", "4000")):
            with self.subTest(game=game, target=target):
                argv = ["--game", game, "--target-cm360", target]
                rc, output = sens_calc.run_capture(["--dpi", dpi, *argv])
                self.assertEqual(rc, 3, output)
                advised = re.search(r"Change the DPI to about (\d+)", output).group(1)
                rc, output = sens_calc.run_capture(["--dpi", advised, *argv])
                self.assertEqual(rc, 0, output)

    def test_builtin_selftest_passes(self):
        rc, output = sens_calc.run_capture(["--selftest"])
        self.assertEqual(rc, 0, output)
        self.assertIn("VERDICT: SELFTEST PASS", output)

    def test_custom_formula_cannot_silently_return_an_unsolved_target(self):
        # 914.4 / (914.4 * (s + 1)) is at most 1 for nonnegative s.
        with self.assertRaises(SystemExit):
            sens_calc.solve_setting(lambda s: s + 1, 914.4, 2)

    def test_minecraft_minimum_setting_remains_reachable(self):
        formula = sens_calc.FORMULAS["minecraft"][0]
        for dpi in (800, 1750):  # at 1750 the wanted deg/count rounds just below s = 0
            with self.subTest(dpi=dpi):
                target = sens_calc.cm360(dpi, formula(0))
                rc, output = sens_calc.run_capture(
                    ["--dpi", str(dpi), "--game", "minecraft",
                     "--target-cm360", str(target)]
                )
                self.assertEqual(rc, 0)
                self.assertIn("VERDICT: SET s = 0 ", output)

    def test_custom_zero_endpoints_remain_reachable(self):
        for expression, target in (("s + 0.001", "1000"), ("1000*s + 1", "1")):
            with self.subTest(expression=expression):
                rc, output = sens_calc.run_capture(
                    ["--dpi", "914.4", "--formula", expression,
                     "--target-cm360", target]
                )
                self.assertEqual(rc, 0)
                self.assertIn("VERDICT: SET s = 0 ", output)

    def test_formula_undefined_at_zero_can_still_solve_positive_settings(self):
        formula, *_ = sens_calc.make_formula(None, "math.log(s)", None)
        setting = sens_calc.solve_setting(formula, 914.4, 1)
        self.assertAlmostEqual(sens_calc.cm360(914.4, formula(setting)), 1)

    def test_reachable_linear_and_nonlinear_targets_round_trip(self):
        for game in ("source", "minecraft"):
            with self.subTest(game=game):
                formula = sens_calc.FORMULAS[game][0]
                setting = sens_calc.solve_setting(formula, 800, 30)
                self.assertAlmostEqual(sens_calc.cm360(800, formula(setting)), 30)


if __name__ == "__main__":
    unittest.main()
