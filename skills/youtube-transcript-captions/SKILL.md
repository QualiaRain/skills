---
name: youtube-transcript-captions
description: "Get the text of a YouTube video - yt-dlp caption download in seconds, no media download, no GPU, no browser - falling back to downloading audio plus local Whisper/WhisperX for a word-for-word, optionally DIARIZED transcript when captions are missing or speakers must be separated. Use on any YouTube URL - transcribe this video, summarize this link, what do they say in, I need to quote from this, analyze this video. Not for local audio/video files."
---

# YouTube transcript via captions

Captions beat local transcription for YouTube sources: a ~75 KB download vs. a media download plus a Whisper run. A local audio or video file has no captions to fetch: skip all of this and run `whisper` on it (the command in 2a). Needs `yt-dlp` on PATH (`yt-dlp --version`; install with `pip install -U yt-dlp` if missing, after asking). YouTube changes often, so an old yt-dlp is the most common cause of failures: update it first (`pip install -U yt-dlp`, or `yt-dlp -U` for the standalone executable).

**JavaScript runtime.** Since release 2025.11.12, yt-dlp needs an external JavaScript runtime plus its `yt-dlp-ejs` solver scripts for full YouTube support ([announcement](https://github.com/yt-dlp/yt-dlp/issues/15012), [EJS wiki](https://github.com/yt-dlp/yt-dlp/wiki/EJS)). Without one, YouTube is "deprecated": it still works to a degree, but formats are limited and the maintainers expect it to get worse. Only **Deno** is enabled by default; Node, QuickJS and Bun must be turned on with `--js-runtimes node` (or `node:/path/to/node`). The official executables bundle the solver scripts; a pip install should add `yt-dlp-ejs` (`pip install -U yt-dlp-ejs`), or pass `--remote-components ejs:github` to let yt-dlp fetch them. Check what exists (`deno --version`, `node --version`) and ask before installing a runtime.

## Steps

1. If you only have a title/description, find the video ID and VERIFY it's the right one (channel + duration), don't trust the first hit:

```
yt-dlp --encoding utf-8 "ytsearch5:SEARCH TERMS" --print "%(id)s | %(title)s | %(channel)s | %(duration)s | %(view_count)s" --no-download
```

2. Download captions only (into the session scratchpad; `OUTNAME` is any base name you pick):

```
yt-dlp --skip-download --write-subs --write-auto-subs --sub-langs ".*-orig,en.*" --extractor-args "youtube:skip=translated_subs" --sub-format vtt -o "OUTNAME" "https://www.youtube.com/watch?v=VIDEO_ID"
```

   Done when at least one `OUTNAME.*.vtt` file exists. Prefer `OUTNAME.en.vtt`, else another English one (`OUTNAME.en-orig.vtt`, `OUTNAME.en-US.vtt`), and use that name below. An `-orig` file in another language (`OUTNAME.es-orig.vtt`) means the video is not in English and the English file is a translation, usually YouTube's own machine translation: take quotes from the `-orig` file, and say so when you use the English one.

   No `.vtt` at all: read what yt-dlp printed.
   - `There are no subtitles for the requested languages`, and none of the messages below = no English captions. If the video is in another language, rerun with its code (`--sub-langs "es.*"`); otherwise go to the fallback.
   - An `ERROR`, or a warning about a missing PO token = the download failed, and captions may well exist. Fix that first (update yt-dlp, then the matching row under Edge cases); the fallback would usually hit the same error.

3. Convert it to text with this skill's bundled script (`python` instead of `python3` on Windows):

```
python3 "/path/to/youtube-transcript-captions/scripts/vtt_to_text.py" "OUTNAME.en.vtt"
```

   It writes `OUTNAME.en.txt` beside the `.vtt`, without the markup and the line repeats of rolling auto-captions, and prints the word count, the minutes, the overall rate and, for auto-captions, a second rate from the word-level timestamps.

4. Sanity-check the overall rate. **Do NOT treat a high rate as a bug.** Real ranges: 120–170 wpm unedited speech, 200–270 wpm for jump-cut tutorial/YouTube content (every pause removed in the edit). Under ~110 → captions are partial, or the video has long stretches without speech. The minutes run to the last caption, so if they stop well short of the video's length, the captions are partial whatever the rate. Japanese, Chinese, Thai and other text without spaces between words gets a character count and no rate: judge it by the minutes, and look for repeated lines.

   The word-level rate counts each spoken word once, so duplicated text cannot inflate it. Overall rate up to about 1.3x the word-level rate = the speech is genuinely fast and the text is clean; near 2x = the text is duplicated. Manual captions carry no word-level timestamps: over ~280 wpm there, compare with the auto-caption file (`OUTNAME.en-orig.vtt`).

## Fallback: audio download + local transcription

Use this when a video has no captions at all, or when you need **speaker labels**
(interviews, panels) — captions carry none. It needs a local speech-to-text tool;
check what the owner has before installing anything (`whisper --help`,
`whisperx --help`). If neither is installed, say so and ask before installing —
both pull in PyTorch and model weights (hundreds of MB to several GB).

### 1. Download audio only

```
yt-dlp -f bestaudio -x -o "downloads/%(id)s.%(ext)s" "https://www.youtube.com/watch?v=VIDEO_ID"
```

`-x` extracts audio (needs ffmpeg on PATH). The file is named after the video ID; use the
extension yt-dlp prints in place of `.m4a` below.

### 2a. Plain transcript, one speaker — openai-whisper

```
whisper "downloads/VIDEO_ID.m4a" --model small --output_dir transcripts
```

`small` is a reasonable CPU default; `medium`/`large` are more accurate and much
slower without a GPU. If step 1 failed or found only a few formats, see the
JavaScript-runtime note at the top: media downloads need it more than captions do. Add `--language en` (or the right code) to skip language
detection.

### 2b. Speakers separated — WhisperX with diarization

```
whisperx "downloads/VIDEO_ID.m4a" --model small --diarize --output_dir transcripts
```

Install is `pip install whisperx` (ffmpeg on PATH too). Diarization uses a gated
pyannote model from Hugging Face — the WhisperX README currently names
[`pyannote/speaker-diarization-community-1`](https://huggingface.co/pyannote/speaker-diarization-community-1):
the owner needs a Hugging Face access token and must accept that model's terms on
its page first ([WhisperX README](https://github.com/m-bain/whisperX)). Never ask
for the token in chat — have the owner put it in the `HF_TOKEN` environment variable
themselves. WhisperX finds it there, although it prints "No --hf_token provided".
Don't pass it with `--hf_token`: other programs can read a command line while it runs.
On a CPU-only machine (or a Mac) add `--device cpu --compute_type int8`. If the speaker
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
- **Specifics** — examples, notable quotes; timestamps only as read from the `.srt`/`.vtt`, never estimated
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
| **`Sign in to confirm you're not a bot`** (429 + this error on plain download) | **Don't reach for `--cookies-from-browser` first** — Chrome's cookie DB locks while it's running, and even closed, modern Chrome's app-bound cookie encryption makes yt-dlp's decrypt fail on Windows ([yt-dlp#10927](https://github.com/yt-dlp/yt-dlp/issues/10927)); handing a tool browser cookies also exposes the owner's logged-in sessions. What worked instead: the `bgutil-ytdlp-pot-provider` yt-dlp plugin with its script-based PO-token provider (needs Node.js — check `node --version`), plus `--js-runtimes node --extractor-args "youtube:player_client=mweb;skip=translated_subs" --extractor-args "youtubepot-bgutilscript:script_path=<path to generate_once.js>" --remote-components ejs:github`. In step 2, put these in place of its own `--extractor-args` (yt-dlp keeps only the last `youtube:` one). Follow the plugin's README for setup; the extractor-arg names change between releases. `mweb`/`web_embedded` clients worked; `tv`/`ios`/`web_safari` hit DRM or PO-token gaps. |

## Landmines

- yt-dlp prints a loud "No supported JavaScript runtime" deprecation WARNING when it finds no enabled runtime. For the captions-only step 2 it has been harmless (captions still downloaded fine on yt-dlp 2026.06.09), so don't stop for it. It is NOT ignorable for the audio fallback: missing or few formats there usually means this. Fix per the JavaScript-runtime note at the top (Node installed but not used = it needs `--js-runtimes node`).
- Official channels retitle uploads (e.g. a channel that prefixes "Article:"); a mirror/response video's duration can confirm which upload is canonical.
- **A watch page returning HTTP 429 does NOT mean the transcript is unobtainable — the captions endpoint is a separate path and often still works.** Never record "no transcript available" on the strength of a watch-page/oEmbed failure; run step 2 first. (In one case a source had been filed for days as permanently unretrievable after persistent 429s and "not indexed in any secondary source"; `yt-dlp --write-auto-subs` returned the full transcript first try. The 429 was a property of one retrieval path, not of the video.)
- No captions at all → use the fallback above (audio download + local Whisper). Also fall back when you need speaker diarization (interviews/panels) — captions carry no speaker labels.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
