#!/usr/bin/env python3
"""Offline tests for ghub_dpi.py: python -m unittest test_ghub_dpi.

Each test builds a throwaway settings.db shaped like G HUB's (table `data`,
column `file`, one JSON blob) in a temp dir. tasklist is never run: the
agent probe is patched, so the tests behave the same on Linux and Windows.
"""
import contextlib
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import ghub_dpi as G


def sample_blob(active="2", preset="preset-1"):
    return {
        "profiles": {"profiles": [{"name": "Desktop", "assignments": [
            {"slotId": "g_pro_wireless_mouse_sensitivity", "cardId": "sens-1"},
            {"slotId": "g_pro_wireless_button_1", "cardId": "btn-1"},
        ]}]},
        "cards": {"cards": [
            {"id": "sens-1", "attribute": "MOUSE_SENSITIVITY",
             "mouseSensitivity": {"activeDpiIndex": active, "presetId": preset}},
            {"id": "preset-1", "name": "Mine", "attribute": "MOUSE_SETTINGS_ADVANCED",
             "readOnly": False,
             "mouseSettings": {
                 "reportRate": {"value": 1000, "wirelessRate": 2000},
                 "advancedDpiTable": {
                     "advancedEnabled": True, "defaultIndex": "1", "shiftIndex": "10",
                     "entries": {
                         "10": {"dpi": 400, "dpiX": 400, "dpiY": 400, "lod": 1},
                         "1": {"dpi": 800, "dpiX": 800, "dpiY": 800, "lod": 1},
                         "2": {"dpi": 1600, "dpiX": 3200, "dpiY": 3200, "lod": 2},
                         "3": {"dpi": 1200, "dpiX": 1200, "dpiY": 900, "disabled": True},
                     }}}},
            {"id": "prefab-1", "name": "Default", "readOnly": True,
             "mouseSettings": {"advancedDpiTable": {"entries": {"1": {"dpi": 800}}}}},
        ]},
    }


def make_db(path, blob, table="data", column="file", as_bytes=False, rows=None):
    con = sqlite3.connect(path)
    con.execute(f'CREATE TABLE "{table}" (_id INTEGER PRIMARY KEY, "{column}" BLOB)')
    for _id, b in rows or [(1, blob)]:
        raw = b if isinstance(b, (str, bytes)) else json.dumps(b)
        if as_bytes and isinstance(raw, str):
            raw = raw.encode()
        con.execute(f'INSERT INTO "{table}" VALUES (?, ?)', (_id, raw))
    con.commit()
    con.close()


def run(argv, running=True):
    out = io.StringIO()
    with mock.patch.object(G, "agent_running", return_value=running), \
            contextlib.redirect_stdout(out):
        try:
            rc = G.main(argv)
        except SystemExit as exc:  # error paths exit through SystemExit
            rc = exc.code if isinstance(exc.code, int) else 1
            if not isinstance(exc.code, int) and exc.code:
                print(exc.code)
    return rc, out.getvalue()


def last_line(out):
    return out.strip().splitlines()[-1]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "settings.db")


class DescribeTests(unittest.TestCase):
    def setUp(self):
        self.cards = G.index_cards(sample_blob())

    def test_index_cards_only_keeps_mouse_cards(self):
        self.assertEqual(set(self.cards), {"sens-1", "preset-1", "prefab-1"})

    def test_steps_sorted_numerically_and_flags_set(self):
        d = G.describe_card(*self.cards["preset-1"])
        self.assertEqual([s["index"] for s in d["steps"]], ["1", "2", "3", "10"])
        by = {s["index"]: s for s in d["steps"]}
        self.assertTrue(by["2"]["label_mismatch"])
        self.assertFalse(by["1"]["label_mismatch"])
        self.assertTrue(by["3"]["asymmetric"])
        self.assertTrue(by["3"]["disabled"])
        self.assertEqual(d["reportRate_hz"], {"value": 1000, "wirelessRate": 2000})

    def test_resolve_preset_follows_second_hop(self):
        preset, idx, pid = G.resolve_preset(self.cards["sens-1"][1], self.cards)
        self.assertEqual((preset["id"], idx, pid), ("preset-1", "2", "preset-1"))
        self.assertEqual(G.resolve_preset({"id": "x"}, self.cards), (None, None, None))

    def test_sensitivity_assignments(self):
        got = G.sensitivity_assignments(sample_blob())
        self.assertEqual([n["cardId"] for _p, n in got], ["sens-1"])

    def test_fmt_rate(self):
        self.assertEqual(G.fmt_rate({"value": 1000, "wirelessRate": 2000}),
                         "wired 1000 Hz / wireless 2000 Hz")
        self.assertEqual(G.fmt_rate(500), "500 Hz")


class LoadBlobTests(Base):
    def test_latest_row_wins_and_bytes_decode(self):
        make_db(self.db, None, as_bytes=True,
                rows=[(1, {"old": True}), (7, {"new": True})])
        blob, src = G.load_blob(self.db)
        self.assertEqual(blob, {"new": True})
        self.assertIn("_id=7", src)

    def test_other_table_with_file_column_is_found(self):
        make_db(self.db, {"x": 1}, table="blobs")
        self.assertEqual(G.load_blob(self.db)[0], {"x": 1})

    def test_awkward_path_characters(self):
        for name in ("a b", "a#b", "a?b", "100%", "x%20y"):
            with self.subTest(name=name):
                d = os.path.join(self.tmp.name, name)
                os.makedirs(d)
                p = os.path.join(d, "settings.db")
                make_db(p, {"name": name})
                self.assertEqual(G.load_blob(p)[0], {"name": name})

    def test_db_is_not_modified(self):
        make_db(self.db, sample_blob())
        before = hashlib.sha256(open(self.db, "rb").read()).hexdigest()
        run(["--db", self.db, "--all"])
        run(["--db", self.db, "--json"])
        self.assertEqual(hashlib.sha256(open(self.db, "rb").read()).hexdigest(), before)
        self.assertFalse(os.path.exists(self.db + "-journal"))


class MainTests(Base):
    def test_human_output_quotes_xy_not_stale_label(self):
        make_db(self.db, sample_blob())
        rc, out = run(["--db", self.db])
        self.assertEqual(rc, 0)
        self.assertIn("<- ACTIVE", out)
        self.assertIn("label is stale", out)
        self.assertEqual(last_line(out),
                         "VERDICT: G HUB intends 3200 DPI (X/Y; the stale `dpi` label "
                         "says 1600) - agent running, so this is probably live. INTENT ONLY.")

    def test_agent_not_running_verdict(self):
        make_db(self.db, sample_blob(active="1"))
        rc, out = run(["--db", self.db], running=False)
        self.assertEqual(rc, 0)
        self.assertIn("800 DPI - agent NOT running", last_line(out))

    def test_agent_unknown_is_not_reported_as_not_running(self):
        make_db(self.db, sample_blob(active="1"))
        rc, out = run(["--db", self.db], running=None)
        self.assertEqual(rc, 0)
        self.assertNotIn("NOT running", last_line(out))
        self.assertIn("unknown", last_line(out))

    def test_active_index_missing_from_table(self):
        make_db(self.db, sample_blob(active="9"))
        rc, out = run(["--db", self.db])
        self.assertEqual(rc, 0)
        self.assertIn("active step not in the table", last_line(out))

    def test_all_lists_prefabs(self):
        make_db(self.db, sample_blob())
        _rc, out = run(["--db", self.db])
        self.assertIn("1 other DPI cards not shown", out)
        _rc, out = run(["--db", self.db, "--all"])
        self.assertIn("prefab-1", out)

    def test_json_payload_and_trailing_verdict(self):
        make_db(self.db, sample_blob())
        rc, out = run(["--db", self.db, "--json", "--all"])
        self.assertEqual(rc, 0)
        body, verdict = out.rstrip("\n").rsplit("\n", 1)
        payload = json.loads(body)
        self.assertEqual(verdict, "VERDICT: " + payload["verdict"])
        self.assertEqual(len(payload["assigned_cards"]), 1)
        self.assertEqual(payload["assigned_cards"][0]["cardId"], "preset-1")
        self.assertEqual(payload["assigned_cards"][0]["activeDpiIndex"], "2")
        self.assertEqual([c["cardId"] for c in payload["other_cards"]], ["prefab-1"])

    def test_no_assigned_card_fails_in_both_modes(self):
        blob = sample_blob(preset="missing")
        blob["cards"]["cards"] = [c for c in blob["cards"]["cards"] if c["id"] == "sens-1"]
        make_db(self.db, blob)
        rc, out = run(["--db", self.db])
        self.assertEqual(rc, 1)
        self.assertTrue(last_line(out).startswith("VERDICT: FAIL"))
        rc, out = run(["--db", self.db, "--json"])
        self.assertEqual(rc, 1)
        self.assertTrue(last_line(out).startswith("VERDICT: FAIL"))

    def test_missing_db_is_skip(self):
        rc, out = run(["--db", os.path.join(self.tmp.name, "nope.db")])
        self.assertEqual(rc, 2)
        self.assertTrue(last_line(out).startswith("VERDICT: SKIP"))

    def test_no_localappdata_is_skip_with_verdict(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            rc, out = run([])
        self.assertEqual(rc, 2)
        self.assertTrue(last_line(out).startswith("VERDICT: SKIP"))

    def test_default_path_uses_localappdata(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp.name}):
            self.assertEqual(G.default_db_path(),
                             os.path.join(self.tmp.name, "LGHUB", "settings.db"))

    def test_not_a_database_fails_with_verdict(self):
        with open(self.db, "wb") as f:
            f.write(b"this is not sqlite" * 100)
        rc, out = run(["--db", self.db])
        self.assertEqual(rc, 1)
        self.assertTrue(last_line(out).startswith("VERDICT: FAIL"))

    def test_no_file_column_fails_with_verdict(self):
        make_db(self.db, {"x": 1}, column="other")
        rc, out = run(["--db", self.db])
        self.assertEqual(rc, 1)
        self.assertTrue(last_line(out).startswith("VERDICT: FAIL"))

    def test_bad_json_fails_with_verdict(self):
        make_db(self.db, None, rows=[(1, "{not json")])
        rc, out = run(["--db", self.db])
        self.assertEqual(rc, 1)
        self.assertTrue(last_line(out).startswith("VERDICT: FAIL"))


class AgentProbeTests(unittest.TestCase):
    def test_tasklist_missing_is_unknown(self):
        with mock.patch.object(G.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIsNone(G.agent_running())

    def test_tasklist_output_parsed(self):
        hit = mock.Mock(stdout="lghub_agent.exe   1234 Console  1  50,000 K")
        miss = mock.Mock(stdout="INFO: No tasks are running which match")
        with mock.patch.object(G.subprocess, "run", return_value=hit):
            self.assertTrue(G.agent_running())
        with mock.patch.object(G.subprocess, "run", return_value=miss):
            self.assertFalse(G.agent_running())


if __name__ == "__main__":
    unittest.main()
