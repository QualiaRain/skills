#!/usr/bin/env python3
"""Offline tests for rawinput_dpi_test.py: python -m unittest test_rawinput_dpi_test.

The script is Windows-only, so it is imported with sys.platform reading "win32",
ctypes.WinDLL returning fakes and WINFUNCTYPE aliased to CFUNCTYPE. No window is
created and nothing is captured: the raw-input message pump is fed synthetic
WM_INPUT packets through mocked PeekMessageW / GetRawInputData.
"""
import contextlib
import ctypes
import importlib
import io
import sys
import unittest
from unittest import mock


def import_rawinput():
    sys.modules.pop("rawinput_dpi_test", None)
    with mock.patch.object(sys, "platform", "win32"), \
            mock.patch.object(ctypes, "WinDLL", create=True,
                              side_effect=lambda *a, **k: mock.MagicMock()), \
            mock.patch.object(ctypes, "WINFUNCTYPE", create=True, new=ctypes.CFUNCTYPE):
        mod = importlib.import_module("rawinput_dpi_test")
    sys.modules.pop("rawinput_dpi_test", None)
    return mod


R = import_rawinput()


def run(argv, devices=None, absolute=False):
    res = {"per_device": devices or {}, "absolute_seen": absolute}
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(R, "make_window") as mk, \
            mock.patch.object(R, "register_raw_mouse") as reg, \
            mock.patch.object(R, "collect", return_value=res) as col, \
            mock.patch.object(R.time, "sleep"), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = R.main(argv)
        except SystemExit as exc:
            rc = exc.code
    return rc, out.getvalue(), err.getvalue(), (mk, reg, col)


class ConsentGateTests(unittest.TestCase):
    def test_refuses_without_yes_and_never_arms_the_sink(self):
        rc, out, _e, (mk, reg, col) = run(["--distance-cm", "20"])
        self.assertEqual(rc, 2)
        self.assertEqual(out.strip().splitlines()[-1], "VERDICT: refusing to run without --yes")
        mk.assert_not_called()
        reg.assert_not_called()
        col.assert_not_called()

    def test_distance_is_required(self):
        rc, _o, err, (mk, _r, _c) = run(["--yes"])
        self.assertEqual(rc, 2)
        self.assertIn("--distance-cm", err)
        mk.assert_not_called()

    def test_non_positive_distance_rejected_before_capture(self):
        for argv in (["--distance-in", "0"], ["--distance-cm", "0"], ["--distance-cm", "-20"]):
            with self.subTest(argv=argv):
                rc, _o, err, (mk, _r, _c) = run(argv + ["--yes"])
                self.assertEqual(rc, 2)
                self.assertIn("must be positive", err)
                mk.assert_not_called()


class MeasurementTests(unittest.TestCase):
    def test_cm_distance_to_dpi(self):
        # 20 cm = 7.874 in; 12598 counts over it is 1600 DPI
        rc, out, _e, (_m, _r, col) = run(["--distance-cm", "20", "--seconds", "3", "--yes"],
                                         {0x1: {"x": 12598, "y": -40, "abs_x": 0, "packets": 900}})
        self.assertEqual(rc, 0)
        self.assertIn("implied DPI  1600", out)
        self.assertIn("consistent with the stock step 1600", out)
        self.assertEqual(col.call_args.args[1], 3.0)

    def test_inch_distance_and_left_stroke(self):
        rc, out, _e, _ = run(["--distance-in", "8", "--yes"],
                             {0x1: {"x": -6400, "y": 0, "abs_x": 0, "packets": 10}})
        self.assertEqual(rc, 0)
        self.assertIn("implied DPI  800", out)

    def test_far_from_any_stock_step(self):
        rc, out, _e, _ = run(["--distance-in", "10", "--yes"],
                             {0x1: {"x": 14000, "y": 0, "abs_x": 0, "packets": 10}})
        self.assertEqual(rc, 0)
        self.assertIn("NOT close to", out.strip().splitlines()[-1])

    def test_biggest_device_used_and_warned(self):
        rc, out, _e, _ = run(["--distance-in", "1", "--yes"],
                             {0x1: {"x": 30, "y": 0, "abs_x": 0, "packets": 2},
                              0x2: {"x": -1600, "y": 0, "abs_x": 0, "packets": 50}})
        self.assertEqual(rc, 0)
        self.assertIn("implied DPI  1600", out)
        self.assertIn("more than one pointing device", out)

    def test_no_packets_fails(self):
        rc, out, _e, _ = run(["--distance-cm", "20", "--yes"], {})
        self.assertEqual(rc, 1)
        self.assertIn("VERDICT: FAIL - no mouse packets", out)

    def test_stroke_is_measured_whatever_its_angle(self):
        # the same 20 cm on a 1600 DPI mouse, held 20 degrees off the ruler, then
        # slid away from the user
        for x, y in ((11838, 4309), (220, 12596), (0, -12598)):
            with self.subTest(x=x, y=y):
                rc, out, _e, _ = run(["--distance-cm", "20", "--yes"],
                                     {0x1: {"x": x, "y": y, "abs_x": 0, "packets": 900}})
                self.assertEqual(rc, 0)
                self.assertIn("implied DPI  1600", out)
                self.assertIn("consistent with the stock step 1600", out)

    def test_packets_without_movement_fail(self):
        rc, out, _e, _ = run(["--distance-cm", "20", "--yes"],
                             {0x1: {"x": 0, "y": 0, "abs_x": 0, "packets": 20}})
        self.assertEqual(rc, 1)
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: FAIL"))

    def test_sink_is_armed_only_after_the_countdown(self):
        order = []
        with mock.patch.object(R, "make_window"), \
                mock.patch.object(R, "register_raw_mouse",
                                  side_effect=lambda *_a: order.append("arm")), \
                mock.patch.object(R.time, "sleep", side_effect=lambda *_a: order.append("wait")), \
                mock.patch.object(R, "collect", side_effect=lambda *_a: order.append("collect") or
                                  {"per_device": {}, "absolute_seen": False}), \
                contextlib.redirect_stdout(io.StringIO()):
            R.main(["--distance-cm", "20", "--countdown", "2", "--yes"])
        self.assertEqual(order, ["wait", "wait", "arm", "collect"])

    def test_absolute_packets_warned(self):
        _rc, out, _e, _ = run(["--distance-in", "1", "--yes"],
                              {0x1: {"x": 800, "y": 0, "abs_x": 30000, "packets": 5}},
                              absolute=True)
        self.assertIn("absolute-coordinate packets", out)


class CollectTests(unittest.TestCase):
    """Drive the real message pump with synthetic WM_INPUT packets."""

    def pump(self, packets, fail_read=False):
        queue = list(packets)
        user32 = mock.MagicMock()

        def peek(pmsg, *_a):
            if not queue:
                return 0
            pmsg._obj.message = R.WM_INPUT
            pmsg._obj.lParam = len(queue)
            peek.current = queue.pop(0)
            return 1

        def get_raw(_h, _cmd, buf, _psize, _hdr):
            if fail_read:
                return 0xFFFFFFFF
            dev, flags, dx, dy = peek.current
            ri = R.RAWINPUT()
            ri.header.dwType = R.RIM_TYPEMOUSE
            ri.header.hDevice = dev
            ri.mouse.usFlags = flags
            ri.mouse.lLastX = dx
            ri.mouse.lLastY = dy
            ctypes.memmove(buf, ctypes.byref(ri), ctypes.sizeof(ri))
            return ctypes.sizeof(ri)

        user32.PeekMessageW.side_effect = peek
        user32.GetRawInputData.side_effect = get_raw
        clock = iter(range(10_000))
        with mock.patch.object(R, "user32", user32), \
                mock.patch.object(R.time, "sleep"), \
                mock.patch.object(R.time, "monotonic", side_effect=lambda: next(clock) * 0.001):
            return R.collect(None, 0.5)

    def test_relative_packets_accumulate_per_device(self):
        res = self.pump([(0x10, 0, 5, 1), (0x10, 0, 7, -1), (0x20, 0, -3, 0)])
        self.assertEqual(res["per_device"][0x10], {"x": 12, "y": 0, "abs_x": 0, "packets": 2})
        self.assertEqual(res["per_device"][0x20]["x"], -3)
        self.assertFalse(res["absolute_seen"])

    def test_absolute_packets_excluded_from_counts(self):
        res = self.pump([(0x10, R.MOUSE_MOVE_ABSOLUTE, 30000, 20000), (0x10, 0, 4, 0)])
        self.assertTrue(res["absolute_seen"])
        self.assertEqual(res["per_device"][0x10]["x"], 4)
        self.assertEqual(res["per_device"][0x10]["abs_x"], 30000)

    def test_failed_read_is_not_parsed(self):
        res = self.pump([(0x10, 0, 5, 0)], fail_read=True)
        self.assertEqual(res["per_device"], {})


if __name__ == "__main__":
    unittest.main()
