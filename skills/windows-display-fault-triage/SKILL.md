---
name: windows-display-fault-triage
description: >-
  Find WHY a Windows display looks wrong by MEASURING the colour stack instead of guessing. Triggers: colours look off, washed out, too dark, a green or purple tint, fringing on text, blurry or pixelated text, scaling looks weird, HDR looks wrong, my monitor might be dying, something looks off on my screen. Not for crashes, black screens, GPU driver resets or a whole-PC problem with no suspect (pc-health-sweep), FPS or stutter tuning, or mouse feel (mouse-dpi).
---

# Windows display fault triage

A "the screen looks wrong" report can come from any of the layers below. They are cheap to separate, and the
order below is deliberate: each step is one script, runs in seconds, needs no browser and no
screenshot, and each result rules a layer IN or OUT so the next step is smaller.

```
0 NVIDIA CAM  Color accuracy mode: Enhanced applies the Windows ICC profile to the WHOLE desktop
1 wire        what signal the GPU is actually sending (encoding, bpc, HDR)
2 LUT/ICC     is anything bending the desktop gamma right now (Windows side only, see step 0)
3 driver      NVIDIA dynamic range, colour format, vibrance
4 OS render   ClearType, subpixel order, colour filters, night light, magnifier
5 link        does a lower refresh rate make it go away
6 panel       only after 0-5 are clean
```

Scope: this skill is for a picture that looks wrong while the PC otherwise works. If the display goes
black, the driver resets (Display 4101 / nvlddmkm), the machine crashes, or the complaint is not
really about the picture, run `pc-health-sweep` (in this pack) instead; it owns event-log and
stability diagnosis.

Script paths below are relative to this skill's folder (`cd` there first). Windows only. Steps 1-4 are
read-only, unelevated and independent, so they can run in one batch; read the results in layer order.
The gamma ramp (step 2), colour format and range (step 3) and step 5 cover the PRIMARY display only: if
another screen looks wrong, clean results there rule nothing out for it. Writes, all reversible:
`set_hz.ps1` (step 5) changes the live display mode until the next sign-in; `nvapi_color.ps1
-FixRange` is the only persistent write; `display_history.ps1` writes `dxdiag.txt` into the
`-OutDir` you give it. `nvapi_color.ps1` needs PowerShell 7 (`pwsh`), not 5.1.

## Procedure

0. **NVIDIA Color accuracy mode, first, 5 seconds, no script exists for it.** NVIDIA App > System >
   Display (or NVIDIA Control Panel > Display) > "Color accuracy mode". If it reads **Enhanced**,
   have the owner tick **"Override to reference mode"** and look. Observed once (n=1): with a
   chat-assigned ICC profile associated and Enhanced on, the desktop colours were wrong and
   reference mode fixed them instantly. Working explanation, not verified from any probe: Enhanced
   has the driver apply the display's associated Windows ICC profile (matrix/TRC) to the whole
   desktop, so no vcgt tag is needed and step 2's gamma-ramp check cannot see it. Either way, if
   reference mode fixes the colours, the associated ICC profile is the cause. Fix: keep reference mode, or remove the per-user profile
   assignments so Windows falls back to the monitor's own INF profile:
   `HKCU:\Software\Microsoft\Windows NT\CurrentVersion\ICM\ProfileAssociations\Display\{4d36e96e-e325-11ce-bfc1-08002be10318}\000N`
   (back up first; `reg export` fails silently on paths over 260 chars, so export to a short path
   or dump the keys to JSON with PowerShell). Real case: a downloaded review-site profile that an
   earlier chat had assigned to every slot a week before was the whole fault, and every probe below
   was clean. No NVIDIA GPU: skip this step.

1. **Wire format, HDR, DPI** - `pwsh -NoProfile -File scripts/display_color.ps1`
   Gives per active path: monitor, output tech, refresh, colour encoding, bits per channel, HDR
   on/off, SDR white level, DPI current vs Windows-recommended.
   `YCbCr 4:2:0` or `4:2:2`, or 8 bpc where 10 is expected at 4K high refresh, means the link ran
   out of bandwidth and Windows silently fell back. That is a cable / DSC / DP-or-HDMI-version
   problem, and it looks exactly like "fringing" on red or blue text. Check the monitor OSD for its
   DisplayPort version or DSC setting before touching anything else.
   DPI current far from recommended explains "scaling looks weird" on its own.

2. **Is anything actually bending the colours** - `pwsh -NoProfile -File scripts/gamma_icc_probe.ps1`
   Reports the live GPU gamma ramp against identity, the Windows calibration toggle, and every
   candidate ICC profile parsed for its `vcgt` tag.
   Max deviation `0` means nothing is loading a calibration curve on the primary display. Non-zero means the
   Calibration Loader or a colour tool is live and is a real suspect.
   An ICC profile with **no vcgt tag cannot touch the desktop through Windows** - the loader has
   nothing to load, and only colour-managed apps read the matrix. It CAN still touch the desktop
   through NVIDIA's Enhanced color accuracy mode (step 0). Measure the LUT, but do not call a
   profile "ruled out" until step 0 is answered: in the real case, a transcript audit named an ICC
   rewrite as the cause, this script showed ramp identity and vcgt absent, the profile was declared
   harmless, and it was in fact the cause via NVIDIA Enhanced mode. A "ruled out" needs every
   consumer of the artifact listed, not one.

3. **NVIDIA driver output state** - `pwsh -NoProfile -File scripts/nvapi_color.ps1` (NVIDIA GPUs only; skip otherwise)
   Look for `dynamicRange = LIMITED` (crushed blacks, grey-looking whites - the classic "washed
   out"), a non-RGB `format`, or a digital vibrance `currentLevel` above 0 (oversaturation).
   `-FixRange` acts only when the range is Limited, and then it writes more than the range: it sets
   **Full range, RGB output format and colorimetry 0**, plus selection policy USER on struct v4+. On a
   TV or display deliberately running YCbCr, that changes the output format too. It is the only
   persistent write in this skill, so tell the owner exactly that before running it, and get a go.
   Struct-version probing is deliberate: the script tries v2, v3, v4, v5, v1 and decodes by the one
   the driver takes. Driver 616.56 takes v2, which has no bpc or policy field (shown as `n/a`).

4. **OS-level rendering and colour tampering** - `pwsh -NoProfile -File scripts/display_text_color.ps1`
   ClearType on/off and subpixel orientation (RGB vs BGR - wrong here IS colour fringing on text),
   the per-display ClearType tuner, colour filters, high contrast, a Magnifier left running (looks
   exactly like "pixelation"), night light, NVIDIA per-display registry values, NVCP profile
   database write times, monitor vendor tooling, and any running gamma-bending process.

5. **Refresh-rate A/B** - `pwsh -NoProfile -File scripts/set_hz.ps1 -Hz 120`, look, then set it back.
   The script prints the `Current:` mode and a `Restore with:` line before changing anything; run
   that line afterwards (the script does not remember the old rate for you). Use rates the monitor
   supports: the script prints `CDS_TEST ... -> 0 (0 = ok)` and a `Now: ... Hz` line when it worked;
   any other CDS_TEST value means that mode was refused and nothing changed. Primary display only. Not saved to the
   registry; also reverts at next sign-in. If the fault disappears at the lower rate the
   link is at fault (cable, DSC, negotiated version). If it is identical at both, the link is
   cleared and so is most of the PC.

6. **Only now, the monitor.** Nothing above has found it, so ask the owner for the panel side, cheapest
   first: OSD preset and any sharpness / overdrive / aspect setting, power cycle at the wall,
   factory reset in the OSD, then the same picture from another source (console, laptop, phone).
   A fault that survives a factory reset and follows the panel to another source is the monitor.

Optional, when dates matter: `pwsh -NoProfile -File scripts/display_history.ps1 -OutDir <scratch>` adds ICC
associations, the Calibration Loader task state, per-monitor DPI overrides, GPU driver events,
recent driver installs and the dxdiag Display Devices block. Slower (dxdiag up to 90 s), so use
`-SkipDxdiag` unless you need it.

## Decision table

| Result | Rules IN | Rules OUT |
|---|---|---|
| encoding YCbCr 420/422, or 8 bpc at 4K high Hz | link bandwidth fallback: cable, DSC, DP/HDMI version | PC colour stack |
| encoding RGB 4:4:4, bpc as expected, HDR as expected | - | wire format, HDR mismatch |
| DPI current != recommended | scaling complaint explained | colour complaint |
| gamma max deviation > 0 | Calibration Loader or a colour tool is live | - |
| gamma deviation 0 (primary display) | - | the Windows Calibration Loader and colour tools; NOT NVIDIA Enhanced mode |
| ICC bound but vcgt absent | desktop-wide transform if NVIDIA Color accuracy mode is Enhanced; else colour-managed apps only | the Windows loader |
| reference mode changes the picture | the associated ICC profile | everything below |
| dynamicRange LIMITED | washed out / crushed blacks explained | - |
| vibrance currentLevel > 0 | oversaturation explained | - |
| ClearType off, or orientation wrong for the panel | text fringing / blur explained | - |
| Magnifier RunningState on, colour filter Active | "pixelation" / wrong colours explained | - |
| same fault at the lower rate and the normal rate | monitor or panel | cable, DSC, link negotiation |
| all of the above clean | the monitor | the whole PC side |

The real case this came from walked steps 1-6 in this order: wire RGB 4:4:4 10 bpc
HDR off, gamma ramp identity, suspect ICC without vcgt, NVAPI Full range RGB vibrance 0, ClearType
and filters normal, 120 Hz identical to the normal rate, monitor power-cycled and factory reset. The verdict
"it is the monitor" was wrong. The owner then opened NVIDIA App, saw Color accuracy mode = Enhanced, ticked
reference mode, and the colours were fixed. That is why step 0 exists and runs first. Also: an ASUS
OLED goes dark for several minutes (status light off) after a factory reset while it runs a pixel
refresh; that is normal, not a fault.

## Two things that waste the owner's time

A full-window screenshot cannot show subpixel colour fringing - the resampling destroys the very
thing being judged. If ClearType or fringing is suspected, ask the owner for a 100% crop of a small patch
of text, not a screenshot of the desktop.

Do not narrate the layers to the owner. Run the probes, then tell them what is true now, what you
ruled out, and the one thing they do next.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
