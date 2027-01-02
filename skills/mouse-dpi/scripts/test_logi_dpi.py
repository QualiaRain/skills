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
import os
import re
import subprocess
import sys
import tempfile
import time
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


class LossyMouse(FakeMouse):
    """A healthy mouse whose Nth replies (1 = the first) never arrive."""

    def __init__(self, lose=(), **kw):
        super().__init__(**kw)
        self.lose = set(lose)
        self.answered = 0

    def reply(self, frame):
        out = super().reply(frame)
        if frame[1] == 1:
            self.answered += 1
            if self.answered in self.lose:
                return b""
        return out


class StubbornMouse(FakeMouse):
    """Answers the 0x2202 fn6 write in one of the ways a write can go wrong."""

    def __init__(self, how, **kw):
        super().__init__(**kw)
        self.how = how

    def reply(self, frame):
        if frame[2] == 0x09 and frame[3] >> 4 == 6:
            if self.how == "ack lost":
                super().reply(frame)  # the write lands, its answer does not arrive
                return bytes([0x11, 1, 0x04, 0x00]) + bytes(16)
            self.writes.append(bytes(frame))
            if self.how == "rejected":
                return self._long(frame[1], 0xFF, frame[2], [frame[3], 0x02])
            if self.how == "ignored":  # acknowledged, but the old DPI stays
                return self._long(frame[1], frame[2], frame[3], list(frame[4:10]))
            return b""  # "silent": neither applied nor answered
        return super().reply(frame)

    @property
    def set_frames(self):
        return [w for w in self.writes if w[2] == 0x09 and w[3] >> 4 == 6]


class Slots:
    """One receiver with several paired devices, as {device index: FakeMouse}."""

    def __init__(self, devices, empty="error"):
        self.devices = devices
        self.empty = empty
        self.pinged = []

    def reply(self, frame):
        dev = frame[1]
        if frame[2] == 0x00 and frame[3] >> 4 == 1:
            self.pinged.append(dev)
        if dev in self.devices:
            out = self.devices[dev].reply(bytes([frame[0], 1]) + bytes(frame[2:]))
            return out[:1] + bytes([dev]) + out[2:] if out else out
        if self.empty == "silent":
            return b""
        return bytes([0x10, dev, 0x8F, frame[2], frame[3], 0x08, 0])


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
                 bytes([0x11, 0x03, 0x00, 0x11, 9, 9, 0x5A]) + bytes(13),  # other device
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

    def test_late_reply_is_not_taken_for_the_next_answer(self):
        # the first getFeature(0x2201) reply arrives only after it was asked again:
        # it must not become the answer to the getFeature(0x2202) that follows
        ch, mouse = channel(FakeMouse(features={0x2201: 0x07, 0x2202: 0x09}))
        late = []
        real = mouse.reply

        def reply(frame):
            out = real(frame)
            if not late:
                late.append(out)
                return b""
            ch.dev.queue += late[:1] if len(late) == 1 else []
            late.append(None)
            return out
        mouse.reply = reply
        self.assertEqual(ch.get_feature_index(0x2201), 0x07)
        self.assertEqual(ch.get_feature_index(0x2202), 0x09)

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

    def test_2202_decodes_each_axis_from_its_own_bytes(self):
        raw = bytes.fromhex("11 01 09 51 00 06 40 01 90 03 20 04 B0 02 00 00 00 00 00 00")
        ch = L.HidppChannel(None, 1)
        ch.get_feature_index = lambda fid: {0x2202: 0x09}.get(fid, 0)
        ch.request = lambda *a, **k: (setattr(ch, "last_raw", raw), raw[4:])[1]
        r = L.read_dpi(ch)
        self.assertEqual((r["dpi_x"], r["dpi_y"], r["default_dpi"], r["default_dpi_y"]),
                         (1600, 800, 400, 1200))
        self.assertTrue(r["dpi_y_independent"])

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
        for features in ({0x2201: 0x07}, {0x2201: 0x07, 0x2202: 0x09}):
            with self.subTest(features=features):
                ch, _ = channel(FakeMouse(features=features, dpi=800))
                r = L.read_dpi(ch)
                self.assertEqual((r["answered_by"], r["dpi"], r["default_dpi"]),
                                 ("0x2201", 800, 800))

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


class _Desk:
    """Several receivers on one PC, keyed by the first byte of their device path."""

    def __init__(self, *receivers):
        self.receivers = {bytes([r.infos[0]["path"][0]]): r for r in receivers}
        self.infos = [i for r in receivers for i in r.infos]

    def module(self):
        desk = self

        class Device:
            def open_path(self, path):
                self.dev = _StubDevice(desk.receivers[path[:1]])
                self.dev.open_path(path)

            def __getattr__(self, name):
                return getattr(self.dev, name)

        m = types.ModuleType("hid")
        m.enumerate = lambda vid=0, pid=0: [dict(i) for i in self.infos]
        m.device = Device
        return m


def second_receiver(mouse, pid=0xC541):
    return _StubReceiver(mouse, infos=[
        {"product_id": pid, "interface_number": 2, "usage_page": 0xFF00,
         "usage": u, "path": p, "product_string": "Other Receiver"}
        for u, p in ((1, b"kb-short"), (2, b"kb-long"))])


def run_main(argv, receiver):
    out = io.StringIO()
    with mock.patch.dict(sys.modules, {"hid": receiver.module()}), \
            mock.patch.object(L.HidppChannel.__init__, "__defaults__", (40,)), \
            mock.patch.object(sys, "argv", ["logi_dpi.py", *argv]), \
            contextlib.redirect_stdout(out):
        rc = L.main()
    return rc, out.getvalue()


class _BlockingHandle:
    """A collection whose read() really waits, like hidapi's, and logs the wait."""

    def __init__(self, reports=()):
        self.reports = list(reports)
        self.waited_ms = 0

    def read(self, _size, timeout_ms):
        if self.reports:
            return self.reports.pop(0)
        self.waited_ms += timeout_ms
        time.sleep(timeout_ms / 1000.0)
        return b""


class TransportReadTests(unittest.TestCase):
    def test_reply_is_not_delayed_by_the_other_collection(self):
        for reply_on in ("long", "short"):
            with self.subTest(reply_on=reply_on):
                short = _BlockingHandle([b"\x10abc"] if reply_on == "short" else [])
                long_ = _BlockingHandle([b"\x11abc"] if reply_on == "long" else [])
                t = L.Transport([(L.USAGE_SHORT, short), (L.USAGE_LONG, long_)])
                self.assertEqual(t.read(500)[1:], b"abc")
                self.assertLessEqual(short.waited_ms + long_.waited_ms, 5)

    def test_silence_still_waits_out_the_timeout(self):
        t = L.Transport([(L.USAGE_SHORT, _BlockingHandle()), (L.USAGE_LONG, _BlockingHandle())])
        t0 = time.monotonic()
        self.assertEqual(t.read(60), b"")
        self.assertGreaterEqual(time.monotonic() - t0, 0.06)


class ProbeTests(unittest.TestCase):
    """Which device the script settles on, and how long it keeps asking."""

    def test_keyboard_in_slot_1_does_not_hide_mouse_in_slot_2(self):
        r = _StubReceiver(Slots({1: FakeMouse(features={}), 2: FakeMouse(dpi=1600)}))
        rc, out = run_main(["read"], r)
        self.assertEqual(rc, 0, out)
        payload = json.loads(out.splitlines()[0])
        self.assertEqual((payload["dpi"], payload["device_index"]), (1600, 2))
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: 1600 DPI"))
        self.assertEqual(r.closed, 2)

    def test_keyboard_receiver_enumerated_first(self):
        kb = second_receiver(FakeMouse(features={}))
        rx = _StubReceiver(FakeMouse(dpi=1600))
        rc, out = run_main(["read"], _Desk(kb, rx))
        self.assertEqual(rc, 0, out)
        payload = json.loads(out.splitlines()[0])
        self.assertEqual((payload["dpi"], payload["device"]["pid"]), (1600, "0xC547"))
        self.assertEqual((kb.closed, rx.closed), (2, 2))  # both, used or not

    def test_two_receivers_of_one_model(self):
        for what, other in (("keyboard", FakeMouse(features={})), ("no device", Slots({}))):
            for mouse_first in (True, False):
                for by_usage in (False, True):  # listed receiver by receiver, or all short collections first
                    with self.subTest(other=what, mouse_first=mouse_first, by_usage=by_usage):
                        rx = _StubReceiver(FakeMouse(dpi=1600))
                        twin = second_receiver(other, pid=0xC547)
                        desk = _Desk(rx, twin) if mouse_first else _Desk(twin, rx)
                        if by_usage:
                            desk.infos.sort(key=lambda i: i["usage"])
                        rc, out = run_main(["read"], desk)
                        self.assertEqual(rc, 0, out)
                        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: 1600 DPI"), out)

    def test_keyboard_alone_still_fails_and_closes_its_handles(self):
        kb = second_receiver(FakeMouse(features={}))
        empty = _StubReceiver(Slots({}))
        rc, out = run_main(["read"], _Desk(kb, empty))
        self.assertEqual(rc, 2)
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: FAIL"))
        self.assertEqual((kb.closed, empty.closed), (2, 2))

    def test_one_lost_reply_is_asked_again(self):
        for n, what in ((1, "ping"), (3, "getFeature(0x2202)"), (4, "fn5")):
            with self.subTest(lost=what):
                rc, out = run_main(["read"], _StubReceiver(LossyMouse(lose={n}, dpi=1600)))
                self.assertEqual(rc, 0, out)
                self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: 1600 DPI"))

    def test_unanswered_feature_lookup_is_an_error_not_a_missing_feature(self):
        mouse = LossyMouse(lose=range(2, 99), dpi=1600)  # answers the ping, then goes quiet
        rc, out = run_main(["read"], _StubReceiver(mouse))
        self.assertEqual(rc, 2)
        self.assertRegex(out.strip().splitlines()[-1], r"^VERDICT: FAIL .*no reply")

    def test_empty_receiver_is_pinged_once_per_index(self):
        slots = Slots({})
        rc, out = run_main(["read"], _StubReceiver(slots))
        self.assertEqual(rc, 2)
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: SKIP"))
        self.assertEqual(slots.pinged, [1, 2, 3, 4, 5, 6, 0xFF])

    def test_silent_interface_is_not_asked_again(self):
        slots = Slots({}, empty="silent")
        rc, _out = run_main(["read"], _StubReceiver(slots))
        self.assertEqual(rc, 2)
        self.assertEqual(len(slots.pinged), 7)

    def test_direct_connected_device_answers_at_0xff(self):
        rc, out = run_main(["read"], _StubReceiver(Slots({0xFF: FakeMouse(dpi=1600)})))
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out.splitlines()[0])["device_index"], 0xFF)
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: 1600 DPI"))

    def test_interface_that_refuses_writes_does_not_end_the_probe(self):
        class Refuses:
            def reply(self, _frame):
                raise OSError("The parameter is incorrect")
        bad = second_receiver(Refuses())
        rc, out = run_main(["read"], _Desk(bad, _StubReceiver(FakeMouse(dpi=800))))
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: 800 DPI"))
        self.assertEqual(bad.closed, 2)


class PrintedCommandTests(unittest.TestCase):
    def test_rerun_command_points_at_this_script_from_any_folder(self):
        script = os.path.abspath(L.__file__)
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "hid.py"), "w") as f:  # "not installed"
                f.write("raise ImportError('no hid')\n")
            for cwd in (tmp, os.path.dirname(script), os.path.dirname(os.path.dirname(script))):
                with self.subTest(cwd=cwd):
                    r = subprocess.run([sys.executable, script, "read"], cwd=cwd,
                                       env={**os.environ, "PYTHONPATH": tmp},
                                       capture_output=True, text=True)
                    self.assertEqual(r.returncode, 1)
                    last = r.stderr.strip().splitlines()[-1]
                    self.assertTrue(last.startswith("VERDICT: FAIL"))
                    command = re.search(r"`(uv run [^`]*)`", last).group(1)
                    quoted = re.search(r'"([^"]*logi_dpi\.py)"', command).group(1)
                    self.assertTrue(os.path.samefile(os.path.join(cwd, quoted), script))

    def test_every_uv_run_stays_out_of_the_callers_project(self):
        # without --no-project, uv creates .venv and uv.lock in the project it is run from
        skill = os.path.dirname(os.path.dirname(os.path.abspath(L.__file__)))
        found, bad = 0, []
        for folder, _dirs, files in os.walk(skill):
            for name in files:
                if name.startswith("test_") or not name.endswith((".md", ".py", ".ps1")):
                    continue
                with open(os.path.join(folder, name), encoding="utf-8-sig") as f:
                    for n, line in enumerate(f, 1):
                        if re.search(r"uv run .*--with|'run',.*'--with'", line):
                            found += 1
                            if "--no-project" not in line:
                                bad.append(f"{name}:{n}")
        self.assertGreater(found, 5)
        self.assertEqual(bad, [])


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

    def assertSetNotConfirmed(self, mouse, asked, reported, receiver=None):
        rc, out = run_main(["--set", str(asked), "--yes"], receiver or _StubReceiver(mouse))
        self.assertEqual(rc, 4, out)
        self.assertIn("BEFORE: dpi=400", out)
        self.assertIn(f"AFTER:  dpi={reported}", out)
        last = out.strip().splitlines()[-1]
        self.assertTrue(last.startswith("VERDICT: FAIL"), last)
        self.assertIn(str(asked), last)
        self.assertIn(f"reports {reported} DPI", last)
        [payload] = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
        self.assertFalse(payload["ok"])
        self.assertEqual(len(mouse.set_frames), 1)
        return last

    def test_set_rejected_by_mouse_reads_back_and_fails(self):
        r = _StubReceiver(StubbornMouse("rejected", dpi=400))
        last = self.assertSetNotConfirmed(r.mouse, 1600, 400, r)
        self.assertIn("invalid_argument", last)
        self.assertEqual(r.closed, 2)

    def test_set_unanswered_and_not_applied_is_sent_once_and_fails(self):
        self.assertSetNotConfirmed(StubbornMouse("silent", dpi=400), 1600, 400)

    def test_set_acknowledged_but_not_applied_fails(self):
        self.assertSetNotConfirmed(StubbornMouse("ignored", dpi=400), 1600, 400)

    def test_set_whose_answer_is_lost_reports_what_the_mouse_now_says(self):
        mouse = StubbornMouse("ack lost", dpi=400)
        rc, out = run_main(["--set", "1600", "--yes"], _StubReceiver(mouse))
        self.assertEqual(rc, 0, out)
        self.assertIn("AFTER:  dpi=1600", out)
        self.assertIn("no reply", out)
        self.assertTrue(out.strip().splitlines()[-1].startswith("VERDICT: 1600 DPI"))
        self.assertEqual(len(mouse.set_frames), 1)

    def test_set_then_unplugged_claims_nothing_about_the_write(self):
        mouse = StubbornMouse("silent", dpi=400)
        alive = mouse.reply

        def reply(frame):
            if mouse.set_frames:
                raise OSError("device not connected")
            return alive(frame)
        mouse.reply = reply
        rc, out = run_main(["--set", "1600", "--yes"], _StubReceiver(mouse))
        self.assertEqual(rc, 4)
        last = out.strip().splitlines()[-1]
        self.assertTrue(last.startswith("VERDICT: FAIL"), last)
        self.assertIn("unknown", last)

    def test_set_without_a_dpi_feature_sends_nothing(self):
        mouse = FakeMouse(features={})
        rc, out = run_main(["--set", "1600", "--yes"], _StubReceiver(mouse))
        self.assertEqual(rc, 2)
        last = out.strip().splitlines()[-1]
        self.assertTrue(last.startswith("VERDICT: FAIL - cannot write"), last)
        self.assertFalse([w for w in mouse.writes if w[2] != 0])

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
