#!/usr/bin/env python3
"""Offline tests for vtt_to_text.py: python3 -m unittest test_vtt_to_text"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vtt_to_text.py")
HEADER = "WEBVTT\nKind: captions\nLanguage: en\n\n"


def stamp(t):
    return "%02d:%02d:%06.3f" % (t // 3600, t % 3600 // 60, t % 60)


def cues(*texts):
    """Manual captions: one 2-second cue per text, no word timestamps."""
    return "".join("%s --> %s\n%s\n\n" % (stamp(i * 2), stamp(i * 2 + 2), t)
                   for i, t in enumerate(texts))


def rolling(lines, gap, copies=1):
    """YouTube auto-caption layout: each cue repeats the previous line above the new one (per-word
    tags on every word but the first), then a 10 ms cue repeats the new line plain."""
    out, t, prev = [], 0.0, " "
    for line in lines:
        words = line.split()
        start, tagged = t, words[0]
        for w in words[1:]:
            t += gap
            tagged += "<%s><c> %s</c>" % (stamp(t), w)
        t += gap
        pos = " align:start position:0%\n"
        out.append("%s --> %s%s%s\n%s\n" % (stamp(start), stamp(t), pos, prev, tagged))
        out.append("%s --> %s%s%s\n \n" % (stamp(t), stamp(t + 0.01), pos, line))
        prev = line
    return "\n".join(out * copies)


class VttToText(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vtt = os.path.join(tmp.name, "my talk.en.vtt")

    def run_script(self, body, path=None):
        with open(self.vtt, "w", encoding="utf-8") as f:
            f.write(body)
        return subprocess.run([sys.executable, SCRIPT, path or self.vtt],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def convert(self, body):
        """Return (text written, report printed)."""
        r = self.run_script(body)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.vtt[:-4] + ".txt", encoding="utf-8") as f:
            return f.read(), r.stdout

    # Frozen cases: each one lost or changed spoken words in the inline snippet this replaced.
    def test_spoken_numbers_on_their_own_line_survive(self):
        text, _ = self.convert(HEADER + cues("How many shipped?", "300", "The year was\n1969", "3", "2", "1"))
        self.assertEqual(text, "How many shipped? 300 The year was 1969 3 2 1")

    def test_header_of_any_language_stays_out(self):
        for lang in ("en-US", "en-GB", "es"):
            text, _ = self.convert(HEADER.replace("Language: en", "Language: " + lang) + cues("hello world"))
            self.assertEqual(text, "hello world")

    def test_entities_are_decoded_after_tags_are_stripped(self):
        text, _ = self.convert(HEADER + cues("&gt;&gt; AT&amp;T said x &lt; y", "type &lt;b&gt; for bold"))
        self.assertEqual(text, ">> AT&T said x < y type <b> for bold")

    def test_report_has_duration_and_an_unbiased_word_level_rate(self):
        lines = ["word%d and six more words in line" % i for i in range(60)]
        _, report = self.convert(HEADER + rolling(lines, 0.25))  # 420 words, 105 s, exactly 240 wpm
        self.assertIn("420 words, 1.8 min", report)
        rates = [int(n) for n in re.findall(r"(\d+) wpm", report)]
        self.assertEqual(len(rates), 2, report)
        for rate in rates:
            self.assertAlmostEqual(rate, 240, delta=240 * 0.03)

    # Valid controls: the snippet handled these, and so must the script.
    def test_speech_that_repeats_is_kept_in_manual_captions(self):
        text, _ = self.convert(HEADER + cues("Did you take it?", "No.", "No.", "10", "10"))
        self.assertEqual(text, "Did you take it? No. No. 10 10")

    def test_broadcast_style_captions_give_each_line_once(self):
        # No word timestamps, but each cue starts with the last line of the one before.
        text, _ = self.convert(HEADER + cues("GOOD EVENING.", "GOOD EVENING.\nOUR TOP STORY", "OUR TOP STORY\nIS THE WEATHER."))
        self.assertEqual(text, "GOOD EVENING. OUR TOP STORY IS THE WEATHER.")
        text, _ = self.convert(HEADER + cues("one\ntwo\nthree", "two\nthree\nfour", "three\nfour\nfour"))
        self.assertEqual(text, "one two three four four")

    def test_rolling_captions_give_each_line_once(self):
        lines = ["so today we look at this", "and then we try that one", "which is where it ends"]
        text, _ = self.convert(HEADER + rolling(lines, 0.3))
        self.assertEqual(text, " ".join(lines))

    def test_a_word_said_twice_is_kept_in_rolling_captions(self):
        text, _ = self.convert(HEADER + rolling(["are you sure", "yes", "yes", "yes", "then go"], 0.3))
        self.assertEqual(text, "are you sure yes yes yes then go")

    def test_numbered_cues_lose_their_numbers(self):
        text, _ = self.convert("WEBVTT\n\n1\n00:00:00.000 --> 00:00:01.000\nfirst cue\n\n"
                               "2\n00:00:01.000 --> 00:00:02.000\nsecond cue\n")
        self.assertEqual(text, "first cue second cue")

    def test_literal_markup_is_stripped(self):
        text, _ = self.convert(HEADER + cues("a <b>bold</b> word"))
        self.assertEqual(text, "a bold word")

    def test_manual_captions_report_no_word_level_rate(self):
        _, report = self.convert(HEADER + cues("no tags here", "none here"))
        self.assertIn("no word-level timestamps", report)

    def test_duplicated_text_shows_as_twice_the_word_level_rate(self):
        body = rolling(["word%d and six more words in line" % i for i in range(60)], 0.25, copies=2)
        _, report = self.convert(HEADER + body)
        overall, word_level = [int(n) for n in re.findall(r"(\d+) wpm", report)]
        self.assertAlmostEqual(overall / word_level, 2, delta=0.1)

    def test_bad_input_writes_nothing(self):
        r = self.run_script(HEADER)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no cues", r.stderr)
        r = self.run_script(HEADER + cues("hi"), path=self.vtt[:-4] + ".txt")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.vtt[:-4] + ".txt"))


if __name__ == "__main__":
    unittest.main()
