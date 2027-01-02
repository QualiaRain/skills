#!/usr/bin/env python3
"""Turn a YouTube .vtt caption file into plain text and report the speaking rate.

Usage: python3 vtt_to_text.py NAME.en.vtt    (writes NAME.en.txt beside it)
"""
import html
import re
import sys

STAMP = r"(?:(\d+):)?(\d\d):(\d\d\.\d\d\d)"
TIMING = re.compile(STAMP + r"\s+-->\s+" + STAMP)


def seconds(h, m, s):
    return int(h or 0) * 3600 + int(m) * 60 + float(s)


def parse(raw):
    """Return (text, end of the last cue, start time of every word that has one)."""
    lines = raw.splitlines()
    rolling = re.search("<" + STAMP + ">", raw)
    out, starts, start, end = [], set(), None, 0.0
    for i, line in enumerate(lines):
        timing = TIMING.match(line)
        if timing:
            start, end = seconds(*timing.groups()[:3]), max(end, seconds(*timing.groups()[3:]))
            continue
        if start is None:  # still in the header (WEBVTT, Kind:, Language: xx)
            continue
        inline = re.findall("<" + STAMP + ">", line)
        if inline:  # the first word of a tagged line carries no tag: it starts with the cue
            starts.update([start], (seconds(*t) for t in inline))
        # Tags first, entities second, so an escaped "&lt;b&gt;" in speech is not taken for a tag.
        line = html.unescape(re.sub(r"<[^>]+>", "", line)).strip()
        if line.isdigit() and i + 1 < len(lines) and TIMING.match(lines[i + 1]):
            continue  # a cue number; any other bare number was spoken
        # Auto-captions (the ones with word timestamps) roll: a line shows up in up to three cues in a row.
        if line and not (rolling and out and line == out[-1]):
            out.append(line)
    return re.sub(r"\s+", " ", " ".join(out)), end, sorted(starts)


def main():
    if len(sys.argv) != 2 or not sys.argv[1].endswith(".vtt"):
        sys.exit("usage: vtt_to_text.py NAME.vtt")
    with open(sys.argv[1], encoding="utf-8") as f:
        text, end, starts = parse(f.read())
    if not text or not end:
        sys.exit("no cues with text in this file")
    with open(sys.argv[1][:-4] + ".txt", "w", encoding="utf-8") as f:
        f.write(text)
    words = len(text.split())
    print("%d words, %.1f min, %.0f wpm overall" % (words, end / 60, words * 60 / end))
    gaps = [b - a for a, b in zip(starts, starts[1:]) if b - a <= 2.0]  # over 2 s is a cut, not a pause
    if gaps:
        print("%.0f wpm by word-level timestamps" % (60 * len(gaps) / sum(gaps)))
    else:
        print("no word-level timestamps (manual captions carry none)")


if __name__ == "__main__":
    main()
