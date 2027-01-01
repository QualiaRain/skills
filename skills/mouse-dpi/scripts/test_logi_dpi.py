#!/usr/bin/env python3
"""Offline HID++ tests for logi_dpi.py: python -m unittest test_logi_dpi.

No mouse, no receiver and no `hid` package are needed. A stub `hid` module is
put in sys.modules and answers like a LIGHTSPEED receiver with one HID++ 2.0
mouse paired in slot 1, so frame building, reply matching, DPI decoding and the
--set/--yes write gate all run for real against a simulated device.
"""
import contextlib
import io
import json
import sys
import types
import unittest
from unittest import mock

import logi_dpi as L

FEATURES = {0x2202: 0x09, 0x8061: 0x0C}  # feature id -> feature index


class FakeMouse:
    """HID++ 2.0 mouse behind a receiver: slot 1 paired, slots 2+ empty."""

    def __init__(self, features=None, dpi=400, lod=0x01, dpi_list=(800, 1200, 400, 2400, 3200)):
        self.features = dict(FEATURES if features is None else features)
        self.by_index = {v: k for k, v in self.features.items()}
        self.dpi = dpi
        self.lod = lod
        self.dpi_list = list(dpi_list)
        self.writes = []  # every frame the script sent

    def reply(self, frame: bytes) -> bytes:
        self.writes.append(bytes(frame))
        _rid, dev, feat, fn_sw = frame[:4]
        p = frame[4:]
        fn = fn_sw >> 4
        if dev != 1:  # empty pairing slot: HID++ 1.0 error from the receiver
            return bytes([0x10, dev, 0x8F, feat, fn_sw, 0x08, 0])
        if feat == 0x00 and fn == 1:
            return bytes([0x10, dev, 0x00, fn_sw, 4, 2, p[2]])
        if feat == 0x00 and fn == 0:
            idx = self.features.get((p[0] << 8) | p[1], 0)
            return self._long(dev, feat, fn_sw, [idx, 0, 0])
        fid = self.by_index.get(feat)
        if fid == 0x2202 and fn == 5:
            hi, lo = self.dpi >> 8, self.dpi & 0xFF
            return self._long(dev, feat, fn_sw, [0, hi, lo, 0x01, 0x90, hi, lo, 0x01, 0x90, self.lod])
        if fid == 0x2202 and fn == 3:
            body = [0, 0]
            for v in self.dpi_list:
                body += [v >> 8, v & 0xFF]
            return self._long(dev, feat, fn_sw, body)
        if fid == 0x2202 and fn == 6:
            self.dpi = (p[1] << 8) | p[2]
            self.lod = p[5]
            return self._long(dev, feat, fn_sw, list(p[:6]))
        if fid == 0x2201 and fn == 2:
            hi, lo = self.dpi >> 8, self.dpi & 0xFF
            return self._long(dev, feat, fn_sw, [0, hi, lo, 0x03, 0x20])
        if fid == 0x2201 and fn == 3:
            self.dpi = (p[1] << 8) | p[2]
            return self._long(dev, feat, fn_sw, list(p[:3]))
        if fid == 0x8061 and fn == 1:
            return self._long(dev, feat, fn_sw, [p[0], 0x7F])
        if fid == 0x8061 and fn == 2:
            return self._long(dev, feat, fn_sw, [4])
        if fid == 0x8060 and fn == 1:
            return self._long(dev, feat, fn_sw, [1])
        return self._long(dev, 0xFF, feat, [fn_sw, 0x07])

    @staticmethod
    def _long(dev, feat, fn_sw, body):
        head = [0x11, dev, feat, fn_sw]
        return bytes((head + list(body) + [0] * 20)[:20])


class FakeTransport:
    """Stands in for L.Transport: answers each write with a queued reply."""

    def __init__(self, mouse, noise=()):
        self.mouse = mouse
        self.queue = []
        self.noise = list(noise)

    def write(self, frame):
        self.queue += self.noise
        self.queue.append(self.mouse.reply(frame))

    def read(self, _timeout_ms):
        return self.queue.pop(0) if self.queue else b""

    def close(self):
        pass


def channel(mouse=None, **kw):
    mouse = mouse or FakeMouse()
    return L.HidppChannel(FakeTransport(mouse, **kw), 1, timeout_ms=50), mouse


class FrameTests(unittest.TestCase):
    def test_short_frame_layout(self):
        ch = L.HidppChannel(None, 1)
        self.assertEqual(ch._frame(0x00, 1, b"\x00\x00\x5A", long=False),
                         bytes([0x10, 0x01, 0x00, 0x11, 0x00, 0x00, 0x5A]))

    def test_long_frame_is_padded_to_20(self):
        f = L.HidppChannel(None, 2)._frame(0x09, 6, b"\x00\x06\x40", long=True)
        self.assertEqual(len(f), 20)
        self.assertEqual(f[:7], bytes([0x11, 0x02, 0x09, 0x61, 0x00, 0x06, 0x40]))
        self.assertEqual(set(f[7:]), {0})

    def test_oversize_params_truncate_to_frame(self):
        f = L.HidppChannel(None, 1)._frame(0, 0, bytes(range(30)), long=True)
        self.assertEqual(len(f), 20)
        self.assertEqual(f[4:], bytes(range(16)))

    def test_request_promotes_long_params_to_long_report(self):
        ch, mouse = channel()
        ch.request(0x09, 6, bytes([0, 1, 2, 3, 4, 5]))
        self.assertEqual(mouse.writes[-1][0], L.REPORT_LONG)

    def test_hexs(self):
        self.assertEqual(L.hexs(b"\x10\x01\xff"), "10 01 FF")


class RequestTests(unittest.TestCase):
    def test_ping_returns_protocol_version_and_echo(self):
        ch, _ = channel()
        self.assertEqual(list(ch.ping()[:3]), [4, 2, 0x5A])

    def test_unrelated_reports_are_skipped(self):
        noise = [b"\x02\x00\x01\x00\x00",          # mouse motion report
                 b"\x11\x01",                        # runt
                 bytes([0x11, 0x03, 0x09, 0x51]) + bytes(16),  # other device
                 bytes([0x11, 0x01, 0x04, 0x00]) + bytes(16)]  # notification
        ch, _ = channel(noise=noise)
        self.assertEqual(list(ch.ping()[:3]), [4, 2, 0x5A])

    def test_hidpp20_error_raises_with_name(self):
        ch, _ = channel()
        with self.assertRaises(L.HidppError) as cm:
            ch.request(0x09, 0x0E)
        self.assertEqual(cm.exception.code, 0x07)
        self.assertFalse(cm.exception.legacy)
        self.assertIn("invalid_function_id", str(cm.exception))

    def test_hidpp10_error_from_empty_slot(self):
        mouse = FakeMouse()
        ch = L.HidppChannel(FakeTransport(mouse), 3, timeout_ms=50)
        with self.assertRaises(L.HidppError) as cm:
            ch.ping()
        self.assertTrue(cm.exception.legacy)
        self.assertIn("unknown_device", str(cm.exception))

    def test_error_for_a_different_request_is_not_ours(self):
        other_err = bytes([0x11, 0x01, 0xFF, 0x05, 0x21, 0x02]) + bytes(14)
        ch, _ = channel(noise=[other_err])
        self.assertEqual(list(ch.ping()[:3]), [4, 2, 0x5A])

    def test_silence_is_timeout(self):
        t = FakeTransport(FakeMouse())
        t.write = lambda frame: None
        with self.assertRaises(TimeoutError):
            L.HidppChannel(t, 1, timeout_ms=30).ping()

    def test_get_feature_index_missing_feature_is_zero(self):
        ch, _ = channel()
        self.assertEqual(ch.get_feature_index(0x2202), 0x09)
        self.assertEqual(ch.get_feature_index(0x2201), 0)


class ReadDpiTests(unittest.TestCase):
    def test_2202_decodes_current_default_lod_and_stages(self):
        ch, _ = channel(FakeMouse(dpi=1600, lod=2))
        r = L.read_dpi(ch)
        self.assertEqual(r["answered_by"], "0x2202")
        self.assertEqual((r["dpi"], r["dpi_x"], r["dpi_y"]), (1600, 1600, 1600))
        self.assertEqual(r["default_dpi"], 400)
        self.assertEqual(r["lift_off_distance"], 2)
        self.assertFalse(r["dpi_y_independent"])
        self.assertEqual(r["dpi_stages"], [800, 1200, 400, 2400, 3200])

    def test_verified_live_fn5_reply_decodes_to_400(self):
        # the exact reply bytes recorded in the module docstring
        raw = bytes.fromhex("11 01 09 51 00 01 90 01 90 01 90 01 90 01 00 00 00 00 00 00")
        ch = L.HidppChannel(None, 1)
        ch.get_feature_index = lambda fid: {0x2202: 0x09}.get(fid, 0)
        ch.request = lambda *a, **k: (setattr(ch, "last_raw", raw), raw[4:])[1]
        r = L.read_dpi(ch)
        self.assertEqual((r["dpi"], r["default_dpi"], r["lift_off_distance"]), (400, 400, 1))

    def test_stage_list_stops_at_zero_terminator(self):
        raw = bytes.fromhex("11 01 09 31 00 00 03 20 04 B0 00 00 09 60 00 00 00 00 00 00")
        ch = L.HidppChannel(None, 1)
        ch.last_raw = raw
        ch.get_feature_index = lambda fid: {0x2202: 0x09}.get(fid, 0)

        def req(_idx, fn, _p=b"", long=False):
            if fn == 5:
                raise L.HidppError(0x02, b"")
            return raw[4:]
        ch.request = req
        r = L.read_dpi(ch)
        self.assertEqual(r["dpi_stages"], [800, 1200])
        self.assertIsNone(r["dpi"])
        self.assertTrue(any("0x2202 fn5" in e for e in r["errors"]))

    def test_2201_preferred_when_present(self):
        ch, _ = channel(FakeMouse(features={0x2201: 0x07}, dpi=800))
        r = L.read_dpi(ch)
        self.assertEqual((r["answered_by"], r["dpi"], r["default_dpi"]), ("0x2201", 800, 800))

    def test_no_dpi_feature_gives_none(self):
        ch, _ = channel(FakeMouse(features={}))
        r = L.read_dpi(ch)
        self.assertIsNone(r["dpi"])
        self.assertIsNone(r["answered_by"])


class ReportRateTests(unittest.TestCase):
    def test_8061_index_4_is_2000hz_with_reversed_reading_kept(self):
        ch, _ = channel()
        r = L.read_report_rate(ch)
        self.assertEqual(r["report_rate_hz"], 2000)
        self.assertEqual(r["report_rate_hz_if_ladder_reversed"], 500)
        self.assertEqual(r["report_rate_supported_hz"], [125, 250, 500, 1000, 2000, 4000, 8000])
        self.assertEqual(r["rate_list_wired_bitmap"], "0x7F")
        self.assertIn("inferred", r["report_rate_source"])

    def test_8060_period_fallback(self):
        ch, _ = channel(FakeMouse(features={0x8060: 0x0B}))
        r = L.read_report_rate(ch)
        self.assertEqual(r["report_rate_hz"], 1000)

    def test_no_rate_feature_is_not_fatal(self):
        ch, _ = channel(FakeMouse(features={}))
        self.assertIsNone(L.read_report_rate(ch)["report_rate_hz"])


class SetDpiTests(unittest.TestCase):
    def test_2202_write_preserves_lod(self):
        ch, mouse = channel(FakeMouse(dpi=400, lod=2))
        info = L.read_dpi(ch)
        out = L.set_dpi(ch, 1600, info)
        self.assertEqual(out, {"wrote_via": "0x2202 fn6", "lod_preserved": 2})
        frame = mouse.writes[-1]
        self.assertEqual(frame[:10], bytes([0x11, 1, 0x09, 0x61, 0, 0x06, 0x40, 0x06, 0x40, 2]))
        self.assertEqual(mouse.dpi, 1600)

    def test_2202_write_preserves_lod_zero(self):
        ch, mouse = channel(FakeMouse(dpi=400, lod=0))
        out = L.set_dpi(ch, 800, L.read_dpi(ch))
        self.assertEqual(out["lod_preserved"], 0)
        self.assertEqual(mouse.lod, 0)

    def test_2201_write(self):
        ch, mouse = channel(FakeMouse(features={0x2201: 0x07}, dpi=800))
        L.set_dpi(ch, 3200, L.read_dpi(ch))
        self.assertEqual(mouse.writes[-1][:7], bytes([0x11, 1, 0x07, 0x31, 0, 0x0C, 0x80]))

    def test_refuses_without_a_dpi_feature(self):
        with self.assertRaises(SystemExit):
            L.set_dpi(L.HidppChannel(None, 1), 800, {"answered_by": None})


# --------------------------------------------------------------------------
# enumeration + main() through a stub `hid` module
# --------------------------------------------------------------------------
class _StubDevice:
    """hidapi-style hid.device() over one collection of the fake receiver."""

    def __init__(self, receiver):
        self.r = receiver

    def open_path(self, path):
        if path in self.r.busy:
            raise OSError("access denied")
        self.path = path

    def write(self, data):
        # a long report only goes out on the long collection, like Windows
        if data[0] == L.REPORT_LONG and not self.path.endswith(b"long"):
            raise OSError("wrong collection")
        self.r.pending.append(self.r.mouse.reply(bytes(data)))
        return len(data)

    def read(self, _size, _timeout):
        # every reply lands on the long collection, the case the Transport's
        # both-collections design exists for
        if self.path.endswith(b"long") and self.r.pending:
            return list(self.r.pending.pop(0))
        return []

    def close(self):
        self.r.closed += 1


class _StubReceiver:
    def __init__(self, mouse, infos=None, busy=()):
        self.mouse = mouse
        self.pending = []
        self.closed = 0
        self.busy = set(busy)
        self.infos = infos if infos is not None else [
            {"product_id": 0xC547, "interface_number": 2, "usage_page": 0xFF00,
             "usage": 1, "path": b"rx-short", "product_string": "USB Receiver"},
            {"product_id": 0xC547, "interface_number": 2, "usage_page": 0xFF00,
             "usage": 2, "path": b"rx-long", "product_string": "USB Receiver"},
        ]

    def module(self):
        m = types.ModuleType("hid")
        m.enumerate = lambda vid=0, pid=0: [dict(i) for i in self.infos]
        m.device = lambda: _StubDevice(self)
        return m


def run_main(argv, receiver):
    out = io.StringIO()
    with mock.patch.dict(sys.modules, {"hid": receiver.module()}), \
            mock.patch.object(sys, "argv", ["logi_dpi.py", *argv]), \
            contextlib.redirect_stdout(out):
        rc = L.main()
    return rc, out.getvalue()


class EnumerationTests(unittest.TestCase):
    def test_candidates_filter_vendor_pages_and_excluded_pids(self):
        infos = [
            {"product_id": 0xC547, "usage_page": 0xFF00, "usage": 1, "path": b"a"},
            {"product_id": 0xC547, "usage_page": 0xFF43, "usage": 1, "path": b"b"},
            {"product_id": 0xC547, "usage_page": 0x0001, "usage": 2, "path": b"c"},
            {"product_id": 0x0893, "usage_page": 0xFF00, "usage": 1, "path": b"d"},
        ]
        r = _StubReceiver(FakeMouse(), infos=infos)
        with mock.patch.dict(sys.modules, {"hid": r.module()}):
            got = L.list_candidates(L.HidBackend())
        self.assertEqual([i["path"] for i in got], [b"a", b"b"])

    def test_backend_style_detection(self):
        cy = types.ModuleType("hid")
        cy.device = object
        ct = types.ModuleType("hid")
        ct.Device = object
        for mod, style in ((cy, "cython"), (ct, "ctypes")):
            with mock.patch.dict(sys.modules, {"hid": mod}):
                self.assertEqual(L.HidBackend().style, style)

    def test_describe_leaks_no_path_or_serial(self):
        d = L.describe({"product_id": 0xC547, "usage_page": 0xFF00, "usage": 2,
                        "path": b"secret", "serial_number": "SN123",
                        "product_string": " USB Receiver "})
        self.assertEqual(d["product"], "USB Receiver")
        self.assertNotIn("secret", json.dumps(d))
        self.assertNotIn("SN123", json.dumps(d))

    def test_open_channel_pairs_both_collections_and_finds_slot_1(self):
        r = _StubReceiver(FakeMouse())
        with mock.patch.dict(sys.modules, {"hid": r.module()}):
            ch, desc, pong, _tried = L.open_channel(L.HidBackend(), verbose=False)
        self.assertEqual(ch.device_index, 1)
        self.assertEqual(desc["collections"], ["0x0001", "0x0002"])
        self.assertEqual(list(pong[:2]), [4, 2])

    def test_open_channel_nothing_answers(self):
        r = _StubReceiver(FakeMouse(), busy={b"rx-short", b"rx-long"})
        with mock.patch.dict(sys.modules, {"hid": r.module()}):
            ch, _d, _p, tried = L.open_channel(L.HidBackend(), verbose=False)
        self.assertIsNone(ch)
        self.assertTrue(all("open failed" in t["result"] for t in tried))


class MainTests(unittest.TestCase):
    def test_read_reports_ground_truth_verdict(self):
        rc, out = run_main(["read"], _StubReceiver(FakeMouse(dpi=400)))
        self.assertEqual(rc, 0)
        lines = out.strip().splitlines()
        payload = json.loads(lines[0])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["dpi"], 400)
        self.assertEqual(payload["hidpp_version"], "4.2")
        self.assertTrue(lines[-1].startswith("VERDICT: 400 DPI"))
        self.assertIn("report rate 2000 Hz", lines[-1])

    def test_set_without_yes_writes_nothing(self):
        mouse = FakeMouse(dpi=400)
        rc, out = run_main(["--set", "1600"], _StubReceiver(mouse))
        self.assertEqual(rc, 3)
        self.assertIn("VERDICT: refusing to write - --set needs --yes", out)
        self.assertEqual(mouse.dpi, 400)
        self.assertFalse([w for w in mouse.writes if w[2] == 0x09 and w[3] >> 4 == 6])

    def test_set_out_of_range_writes_nothing(self):
        for dpi in ("49", "32001", "-5"):
            with self.subTest(dpi=dpi):
                mouse = FakeMouse(dpi=400)
                rc, out = run_main(["--set", dpi, "--yes"], _StubReceiver(mouse))
                self.assertEqual(rc, 3)
                self.assertIn("outside the sane range", out)
                self.assertEqual(mouse.dpi, 400)

    def test_set_with_yes_writes_and_reads_back(self):
        mouse = FakeMouse(dpi=400)
        rc, out = run_main(["--set", "1600", "--yes"], _StubReceiver(mouse))
        self.assertEqual(rc, 0)
        self.assertIn("BEFORE: dpi=400", out)
        self.assertIn("AFTER:  dpi=1600", out)
        self.assertEqual(mouse.dpi, 1600)
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: 1600 DPI"))

    def test_no_device_is_skip_exit_2(self):
        rc, out = run_main([], _StubReceiver(FakeMouse(), infos=[]))
        self.assertEqual(rc, 2)
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: SKIP"))

    def test_device_without_dpi_feature_fails_exit_2(self):
        rc, out = run_main([], _StubReceiver(FakeMouse(features={})))
        self.assertEqual(rc, 2)
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: FAIL"))

    def test_handles_are_closed(self):
        r = _StubReceiver(FakeMouse())
        run_main([], r)
        self.assertEqual(r.closed, 2)


if __name__ == "__main__":
    unittest.main()
