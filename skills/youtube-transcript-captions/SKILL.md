---
name: youtube-transcript-captions
description: "Get the text of a YouTube video - yt-dlp caption download in seconds, no media download, no GPU, no browser - falling back to downloading audio plus local Whisper/WhisperX for a word-for-word, optionally DIARIZED transcript when captions are missing or speakers must be separated. Use on any YouTube URL - transcribe this video, summarize this link, what do they say in, I need to quote from this, analyze this video. Not for local audio/video files."
---

# YouTube transcript via captions

Captions beat local transcription for YouTube sources: a ~75 KB download vs. a media download plus a Whisper run. Needs `yt-dlp` on PATH (`yt-dlp --version`; install with `pip install -U yt-dlp` if missing, after asking). YouTube changes often, so an old yt-dlp is the most common cause of failures: update it first (`pip install -U yt-dlp`, or `yt-dlp -U` for the standalone executable).

**JavaScript runtime.** Since release 2025.11.12, yt-dlp needs an external JavaScript runtime plus its `yt-dlp-ejs` solver scripts for full YouTube support ([announcement](https://github.com/yt-dlp/yt-dlp/issues/15012), [EJS wiki](https://github.com/yt-dlp/yt-dlp/wiki/EJS)). Without one, YouTube is "deprecated": it still works to a degree, but formats are limited and the maintainers expect it to get worse. Only **Deno** is enabled by default; Node, QuickJS and Bun must be turned on with `--js-runtimes node` (or `node:/path/to/node`). The official executables bundle the solver scripts; a pip install should add `yt-dlp-ejs` (`pip install -U yt-dlp-ejs`), or pass `--remote-components ejs:github` to let yt-dlp fetch them. Check what exists (`deno --version`, `node --version`) and ask before installing a runtime.

## Steps

1. If you only have a title/description, find the video ID and VERIFY it's the right one (channel + duration), don't trust the first hit:

```
yt-dlp "ytsearch5:SEARCH TERMS" --print "%(id)s | %(title)s | %(channel)s | %(duration)s | %(view_count)s" --no-download
```

2. Download captions only (into the session scratchpad; `OUTNAME` is any base name you pick):

```
yt-dlp --skip-download --write-subs --write-auto-subs --sub-langs "en.*" --sub-format vtt -o "OUTNAME" "https://www.youtube.com/watch?v=VIDEO_ID"
```

   Done when at least one `OUTNAME.*.vtt` file exists. Several can appear (`OUTNAME.en.vtt`, `OUTNAME.en-orig.vtt`, `OUTNAME.en-US.vtt`); prefer `OUTNAME.en.vtt`, else use whichever exists, and put that name in the scripts below. No `.vtt` at all = no English captions: go to the fallback.

3. Strip VTT markup to plain text (handles rolling auto-captions, which repeat each line — the consecutive-dedup is load-bearing):

```python
import re
lines = open('OUTNAME.en.vtt', encoding='utf-8').read().splitlines()
out = []
for l in lines:
    l = re.sub(r'<[^>]+>', '', l).strip()
    if not l or '-->' in l or l in ('WEBVTT','Kind: captions','Language: en') or re.match(r'^\d+$', l):
        continue
    if l != (out[-1] if out else None):
        out.append(l)
text = re.sub(r'\s+', ' ', ' '.join(out))
open('transcript.txt', 'w', encoding='utf-8').write(text)
```

4. Sanity-check: word count ÷ duration. **Do NOT treat a high rate as a bug.** Real ranges: 120–170 wpm unedited speech, 200–270 wpm for jump-cut tutorial/YouTube content (every pause removed in the edit). Under ~110 → dedup ate real content or captions are partial. Over ~280 → probably duplicated text.

   In the 170–280 band, don't guess — the word-level timestamps settle it in one command. They count each spoken word once, so duplicated text cannot inflate this rate. If it is close to the step-4 rate, the speech is genuinely fast; if the step-4 rate is well above it, the text is duplicated:

```python
import re
raw = open('OUTNAME.en.vtt', encoding='utf-8').read()
st = sorted({int(h)*3600+int(m)*60+float(s) for h,m,s in re.findall(r'<(\d\d):(\d\d):(\d\d\.\d\d\d)>', raw)})
gaps = [b-a for a, b in zip(st, st[1:]) if 0 < b-a <= 2.0]   # >2s = cut point, not a pause
if not gaps:
    print('no word-level timestamps (manual captions carry none) - use the auto-caption file, e.g. OUTNAME.en-orig.vtt')
else:
    print('%.0f wpm actual speaking rate' % (60/(sum(gaps)/len(gaps))))
```

   Measured example: a jump-cut tutorial channel at 226 wpm (0.24s median gap) vs a narration channel at 135 wpm (0.36s) — both transcripts clean. The old 120–170 band false-alarmed on five of six videos and cost several turns chasing a non-existent dedup bug.

## Fallback: audio download + local transcription

Use this when a video has no captions at all, or when you need **speaker labels**
(interviews, panels) — captions carry none. It needs a local speech-to-text tool;
check what the owner has before installing anything (`whisper --help`,
`whisperx --help`). If neither is installed, say so and ask before installing —
both pull in PyTorch and model weights (hundreds of MB to several GB).

### 1. Download audio only

```
yt-dlp -f bestaudio -x -o "downloads/%(title)s.%(ext)s" "https://www.youtube.com/watch?v=VIDEO_ID"
```

`-x` extracts audio (needs ffmpeg on PATH). Note the file name yt-dlp prints.

### 2a. Plain transcript, one speaker — openai-whisper

```
whisper "downloads/AUDIO.m4a" --model small --output_format txt --output_dir transcripts
```

`small` is a reasonable CPU default; `medium`/`large` are more accurate and much
slower without a GPU. If step 1 failed or found only a few formats, see the
JavaScript-runtime note at the top: media downloads need it more than captions do. Add `--language en` (or the right code) to skip language
detection.

### 2b. Speakers separated — WhisperX with diarization

```
whisperx "downloads/AUDIO.m4a" --model small --diarize --hf_token "$HF_TOKEN" --output_dir transcripts
```

Install is `pip install whisperx` (ffmpeg on PATH too). Diarization uses a gated
pyannote model from Hugging Face — the WhisperX README currently names
[`pyannote/speaker-diarization-community-1`](https://huggingface.co/pyannote/speaker-diarization-community-1):
the owner needs a Hugging Face access token and must accept that model's terms on
its page first ([WhisperX README](https://github.com/m-bain/whisperX)). Never ask
for the token in chat — have the owner put it in the `HF_TOKEN` environment variable
themselves; the command above reads it (in PowerShell, write `$env:HF_TOKEN` in
place of `$HF_TOKEN`). On a
CPU-only machine (or a Mac) add `--device cpu --compute_type int8`. If the speaker
count is known, `--min_speakers 2 --max_speakers 2` helps. Flags and the model name
change between releases; confirm with `whisperx --help` before relying on any of them.

On Windows, set `PYTHONIOENCODING=utf-8` (PowerShell: `$env:PYTHONIOENCODING = 'utf-8'`)
before running either tool — they print Unicode, and the default console codec can
make them crash mid-run.

### 3. Read + summarize

Read the `.txt` (or `.srt`/`.vtt`) output, not a word-level JSON — it's far larger.
Synthesize a summary:

- **What it's about** — one sentence lede
- **Key concepts** — 3–5 main ideas
- **Specifics** — examples, timestamps, notable quotes
- **Takeaway** — conclusion or call to action
- Target: **300–500 words**

If there are multiple speakers (`SPEAKER_00`, `SPEAKER_01`), identify them from
self-intros or direct address in the first few minutes and mention them in the
summary. Present the summary plus the path to the full transcript.

### Edge cases

| Situation | What to do |
|-----------|-----------|
| Download timeout | Retry once with `--socket-timeout 30` |
| Invalid / unavailable URL | Report yt-dlp's error message; don't retry |
| Video >2 hours | Warn the user that local transcription will take a while (much longer on CPU) |
| Non-English or no speech | Whisper still attempts; note in summary if output is sparse |
| Single speaker | Skip diarization (2a) — it's slower and adds nothing |
| **`Sign in to confirm you're not a bot`** (429 + this error on plain download) | **Don't reach for `--cookies-from-browser` first** — Chrome's cookie DB locks while it's running, and even closed, modern Chrome's app-bound cookie encryption makes yt-dlp's decrypt fail on Windows ([yt-dlp#10927](https://github.com/yt-dlp/yt-dlp/issues/10927)); handing a tool browser cookies also exposes the owner's logged-in sessions. What worked instead: the `bgutil-ytdlp-pot-provider` yt-dlp plugin with its script-based PO-token provider (needs Node.js — check `node --version`), plus `--js-runtimes node --extractor-args "youtube:player_client=mweb" --extractor-args "youtubepot-bgutilscript:script_path=<path to generate_once.js>" --remote-components ejs:github`. Follow the plugin's README for setup; the extractor-arg names change between releases. `mweb`/`web_embedded` clients worked; `tv`/`ios`/`web_safari` hit DRM or PO-token gaps. |

## Landmines

- yt-dlp prints a loud "No supported JavaScript runtime" deprecation WARNING when it finds no enabled runtime. For the captions-only step 2 it has been harmless (captions still downloaded fine on yt-dlp 2026.06.09), so don't stop for it. It is NOT ignorable for the audio fallback: missing or few formats there usually means this. Fix per the JavaScript-runtime note at the top (Node installed but not used = it needs `--js-runtimes node`).
- Official channels retitle uploads (e.g. a channel that prefixes "Article:"); a mirror/response video's duration can confirm which upload is canonical.
- `OUTNAME.en.vtt` (manual or best) and `OUTNAME.en-orig.vtt` (auto) may both appear; prefer `en.vtt`.
- **A watch page returning HTTP 429 does NOT mean the transcript is unobtainable — the captions endpoint is a separate path and often still works.** Never record "no transcript available" on the strength of a watch-page/oEmbed failure; run step 2 first. (In one case a source had been filed for days as permanently unretrievable after persistent 429s and "not indexed in any secondary source"; `yt-dlp --write-auto-subs` returned the full transcript first try. The 429 was a property of one retrieval path, not of the video.)
- No captions at all → use the fallback above (audio download + local Whisper). Also fall back when you need speaker diarization (interviews/panels) — captions carry no speaker labels.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
