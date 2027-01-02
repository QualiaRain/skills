#!/usr/bin/env python3
"""Turn a YouTube .vtt caption file into plain text and report the speaking rate.

Usage: python3 vtt_to_text.py NAME.en.vtt    (writes NAME.en.txt beside it)
"""
import html
import re
import sys

STAMP = r"(?:(\d+):)?(\d\d):(\d\d\.\d\d\d)"
TIMING = re.compile(STAMP + r"\s+-->\s+" + STAMP)
# Written without spaces between words: Thai, Lao, Tibetan, Burmese, Khmer, Japanese, Chinese.
UNSPACED = re.compile("[\u0e00-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]")


def seconds(h, m, s):
    return int(h or 0) * 3600 + int(m) * 60 + float(s)


def parse(raw):
    """Return (text, end of the last cue, start time of every word that has one)."""
    lines = raw.splitlines()
    auto = re.search("<" + STAMP + ">", raw) is not None  # only auto-captions have word timestamps
    out, starts, end = [], set(), 0.0
    cues = [i for i, line in enumerate(lines) if TIMING.match(line)]
    for at, after in zip(cues, cues[1:] + [None]):  # what comes before the first cue is the header
        timing = TIMING.match(lines[at]).groups()
        start, end = seconds(*timing[:3]), max(end, seconds(*timing[3:]))
        body = lines[at + 1:after]
        if after and body and body[-1].strip().isdigit():
            body.pop()  # the number of the next cue; any other bare number was spoken
        cue = []
        for line in body:
            inline = re.findall("<" + STAMP + ">", line)
            if inline:  # the first word of a tagged line carries no tag: it starts with the cue
                starts.update([start], (seconds(*t) for t in inline))
            # Tags first, entities second, so an escaped "&lt;b&gt;" in speech is not taken for a tag.
            cue.append(html.unescape(re.sub(r"<[^>]+>", "", line)).strip())
        cue = [line for line in cue if line]
        # Captions roll: a cue repeats the last line before its new one, or lines in taller captions.
        # A cue with no new line is a step of the rolling in auto-captions, and real speech in all others.
        most = min(len(out), 1 if auto else len(cue) - 1)
        out += cue[next((n for n in range(most, 0, -1) if cue[:n] == out[-n:]), 0):]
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
    if len(UNSPACED.findall(text)) > len(text) / 3:  # a third: the rest can be names of products and commands
        print("%d characters, %.1f min (no spaces between words, so no rate in words)" % (len(text), end / 60))
        return
    words = len(text.split())
    print("%d words, %.1f min, %.0f wpm overall" % (words, end / 60, words * 60 / end))
    gaps = [b - a for a, b in zip(starts, starts[1:]) if b - a <= 2.0]  # over 2 s is a cut, not a pause
    if gaps:
        print("%.0f wpm by word-level timestamps" % (60 * len(gaps) / sum(gaps)))
    else:
        print("no word-level timestamps (manual captions carry none)")


if __name__ == "__main__":
    main()
